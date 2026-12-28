#!/usr/bin/env python3
"""The engine's shared file primitives (INV-08): one lock, one atomic write, one frontmatter reader.

Every engine file that locks, writes a file in place or reads a SKILL.md header calls these;
tests/test_single_source.py fails when a copy appears anywhere else. Not _io.py, as the spec
first named it: _io is a module built into Python, and the import would never reach this file.
"""
from __future__ import annotations

import contextlib
import errno
import os
import re
import tempfile
from pathlib import Path
from typing import Dict, Iterator, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

# What msvcrt.locking raises when LK_LOCK runs out of retries (Windows names it EDEADLOCK).
_EDEADLOCK = getattr(errno, "EDEADLOCK", errno.EDEADLK)

# [ \t] and not \s: \s also matches line breaks, and then a file of blank lines is retried from
# every position. The steward bot reads files written by strangers, so that is a way to stall it.
FM_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
_NAME_RE = re.compile(r"^name:[ \t]*(.+)$", re.M)
_DESCRIPTION_RE = re.compile(r"^description:(.*?)(?=^[a-zA-Z0-9_-]+:|\Z)", re.S | re.M)
_BLOCK_MARKERS = frozenset({">", ">-", "|", "|-", ">+", "|+"})


@contextlib.contextmanager
def exclusive_lock(lock_path: Path, *, read_only: bool = False) -> Iterator[None]:
    """Exclude writers for the duration of the block. POSIX readers may share a lock.
    Windows locks the first byte. Elsewhere the block runs unlocked."""
    if not read_only:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = open(lock_path, "rb" if read_only and lock_path.exists() else "a+b")
    except OSError as exc:
        # A read-only snapshot may omit the lock file. Never bypass a lock that exists.
        if not read_only or exc.errno not in (errno.EROFS, errno.EACCES) or lock_path.exists():
            raise
        yield
        return
    with handle as fh:
        if fcntl is not None:
            if read_only:
                fcntl.flock(fh.fileno(), fcntl.LOCK_SH)
            else:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        elif msvcrt is not None:
            while True:
                # LK_LOCK gives up with EDEADLOCK after ten one-second retries; flock waits for as
                # long as the holder needs, so ask again until the lock is ours.
                fh.seek(0)
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError as exc:
                    if exc.errno != _EDEADLOCK:
                        raise
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            yield


@contextlib.contextmanager
def try_lock(lock_path: Path) -> Iterator[bool]:
    """Like exclusive_lock, but it never waits: False when another process already holds the lock.
    Only POSIX is covered, which is where its one caller runs."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as fh:
        try:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True  # Closing the file releases the lock.


@contextlib.contextmanager
def try_notice_lock(state: Path) -> Iterator[bool]:
    """Serialize receipt writers, including those with only read access to the queue.

    POSIX locks the directory, independently of the queue file. On Windows the
    existing state lock uses byte zero. Byte one is reserved for notices.
    """
    if fcntl is not None:
        fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    elif msvcrt is not None and (state / ".lock").is_file() and not (state / ".lock").is_symlink():
        fd = os.open(state / ".lock", os.O_RDONLY | os.O_BINARY)
    else:
        yield True  # Only SQLite's transaction lock is available.
        return
    try:
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                os.lseek(fd, 1, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def read_link(link: Path) -> str:
    r"""The target a symlink names, as a plain path. Windows hands it back as an extended path
    (\\?\C:\..., or \\?\UNC\server\... for a share), a form no other path the engine builds
    carries, so a link of this store would never compare equal to the store."""
    target = os.readlink(str(link))
    if target.startswith("\\\\?\\UNC\\"):
        return "\\\\" + target[len("\\\\?\\UNC\\"):]
    if target.startswith("\\\\?\\"):
        return target[len("\\\\?\\"):]
    return target


def atomic_write_text(target: Path, text: str, *, newline: Optional[str] = None,
                      mode: Optional[int] = None) -> None:
    """Writes `text` to a temporary file next to `target`, forces it to disk, then renames it over
    `target`. A reader sees the old file or the new one, never half of one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp-", suffix=target.suffix or ".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as fh:
            fh.write(text)
            fh.flush()
            if mode is not None:
                os.chmod(tmp_name, mode & 0o777)
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def read_frontmatter(raw: str) -> Optional[Dict[str, Optional[str]]]:
    """The name and description of a SKILL.md header, or None when the file has no header.
    A field the header does not have is None, never an empty string."""
    m = FM_RE.match(raw)
    if not m:
        return None
    block = m.group(1)
    name_match = _NAME_RE.search(block)
    desc_match = _DESCRIPTION_RE.search(block)
    description: Optional[str] = None
    if desc_match:
        kept = []
        for line in desc_match.group(1).splitlines():
            s = line.strip()
            if s and not s.startswith("#") and s not in _BLOCK_MARKERS:
                kept.append(s)
        description = " ".join(kept).strip().strip("\"'")
    return {
        "name": name_match.group(1).strip().strip("\"'") if name_match else None,
        "description": description,
    }
