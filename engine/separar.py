#!/usr/bin/env python3
"""Stage only your own appended lines of a shared append-only file (such as SKILL-LOG.md)
without sweeping uncommitted lines written concurrently by another session.

Usage:
  python3 engine/separar.py --append [--prepare] <repo> <relpath> <my_lines.txt>

After --prepare succeeds, run `git -C <repo> commit -m "..."` WITHOUT pathspecs.
"""
from __future__ import annotations

import argparse
import contextlib
import subprocess
import sys
from pathlib import Path
from typing import Iterator, List, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from exitcodes import EXIT_ERROR, EXIT_REFUSED  # noqa: E402


class Refused(Exception):
    """The input or the index breaks a rule of append-only staging; nothing was staged."""


class CouldNotRun(Exception):
    """git or the lines file could not be read; nothing was decided."""


@contextlib.contextmanager
def _lock_file(lock_path: Path) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as lf:
        if fcntl is not None:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        elif msvcrt is not None:
            lf.seek(0)
            msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lf.seek(0)
                msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            yield


def _git(repo: Path, *args: str, stdin_bytes: Optional[bytes] = None) -> bytes:
    r = subprocess.run(
        ["git", "-C", str(repo)] + list(args),
        input=stdin_bytes,
        capture_output=True,
        check=False,
    )
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip()
        raise CouldNotRun("git %s failed: %s" % (" ".join(args[:2]), err))
    return r.stdout


def _split_lines_preserving_eol(text: str, eol: str) -> List[str]:
    if not text:
        return []
    stripped = text[:-len(eol)] if text.endswith(eol) else text
    return stripped.split(eol) if stripped != "" else []


def stage_appended_lines(repo: Path, relpath: str, my_lines_file: Path, prepare: bool = False) -> int:
    try:
        raw_mine = my_lines_file.read_bytes().decode("utf-8")
    except OSError as exc:
        raise CouldNotRun("cannot read %s (%s)" % (my_lines_file, exc.__class__.__name__))
    except UnicodeDecodeError:
        raise Refused("%s is not UTF-8 text" % my_lines_file)
    mine_eol = "\r\n" if "\r\n" in raw_mine else "\n"
    mine = _split_lines_preserving_eol(raw_mine, mine_eol)
    if not mine or not any(ln.strip() for ln in mine):
        raise Refused("no lines provided in %s" % my_lines_file)

    git_dir_raw = _git(repo, "rev-parse", "--git-dir").decode("utf-8").strip()
    git_dir = Path(git_dir_raw) if Path(git_dir_raw).is_absolute() else (repo / git_dir_raw)
    lock_path = git_dir / "separar.lock"

    with _lock_file(lock_path):
        if prepare:
            cached = _git(repo, "diff", "--cached", "--name-only").decode("utf-8").split()
            if cached:
                raise Refused("index is not empty (%s); aborting" % ", ".join(cached[:5]))

        head_oid = _git(repo, "rev-parse", "HEAD").decode("utf-8").strip()
        head_blob = _git(repo, "rev-parse", "HEAD:" + relpath).decode("utf-8").strip()
        try:
            wt_bytes = (repo / relpath).read_bytes()
        except OSError as exc:
            raise CouldNotRun("cannot read %s (%s)" % (relpath, exc.__class__.__name__))
        try:
            head_text = _git(repo, "show", head_blob).decode("utf-8")
            wt_text = wt_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused("%s is not UTF-8 text" % relpath)

        eol = "\r\n" if "\r\n" in head_text or ("\r\n" in wt_text and "\n" not in head_text) else "\n"
        head_lines = _split_lines_preserving_eol(head_text, eol)
        wt_lines = _split_lines_preserving_eol(wt_text, eol)

        # Walk the working tree in its own order. Keep the line that is next in HEAD and the
        # lines of this session; any other line is pending from another session and stays out.
        # HEAD only has to survive in order (a subsequence), not as a prefix: a session can
        # still stage its line after another session committed one written below it.
        pending_mine = list(mine)
        staged_lines: List[str] = []
        left_out = 0
        head_pos = 0
        for ln in wt_lines:
            if head_pos < len(head_lines) and ln == head_lines[head_pos]:
                staged_lines.append(ln)
                head_pos += 1
            elif ln in pending_mine:
                pending_mine.remove(ln)
                staged_lines.append(ln)
            else:
                left_out += 1
        if head_pos != len(head_lines):
            raise Refused(
                "%s was modified before HEAD EOF (HEAD line %d is changed or missing); "
                "--append only supports pure appended lines" % (relpath, head_pos + 1)
            )
        if pending_mine:
            raise Refused(
                "line not found in appended working tree tail: %r" % (pending_mine[0][:80],)
            )

        trailing = eol if (wt_text.endswith(eol) or head_text.endswith(eol)) else ""
        staged_text = eol.join(staged_lines) + trailing
        print("  %s: staging +%d own line(s) | leaving %d concurrent line(s) unstaged" % (
            relpath, len(mine), left_out
        ))

        if prepare:
            meta = _git(repo, "ls-files", "-s", "--", relpath).decode("utf-8").split()
            if len(meta) < 2:
                raise Refused("%s is not tracked in git" % relpath)
            if meta[0] not in ("100644", "100755"):
                raise Refused("unsupported git mode %s for %s" % (meta[0], relpath))
            if meta[1] != head_blob:
                raise Refused(
                    "index blob for %s does not match HEAD (%s != %s); aborting"
                    % (relpath, meta[1][:12], head_blob[:12])
                )
            if _git(repo, "rev-parse", "HEAD").decode("utf-8").strip() != head_oid:
                raise Refused("HEAD moved during preparation; retry safely")
            sha = _git(
                repo, "hash-object", "-w", "--stdin", stdin_bytes=staged_text.encode("utf-8")
            ).decode("utf-8").strip()
            _git(repo, "update-index", "--cacheinfo", "%s,%s,%s" % (meta[0], sha, relpath))
            print("  staged in git index (commit WITHOUT pathspecs!)")
        else:
            print("  (dry run: index untouched)")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Stage only your own lines of an append-only file.")
    p.add_argument("--append", action="store_true", required=True, help="Append-only line selection mode")
    p.add_argument("--prepare", action="store_true", help="Write computed blob into git index")
    p.add_argument("repo", help="Path to git repository root")
    p.add_argument("relpath", help="Tracked file path relative to repo root")
    p.add_argument("lines_file", help="File containing your exact added lines, one per line")
    args = p.parse_args(argv)
    try:
        return stage_appended_lines(Path(args.repo), args.relpath, Path(args.lines_file), prepare=args.prepare)
    except Refused as exc:
        print("separar: refused, nothing staged: %s" % exc, file=sys.stderr)
        return EXIT_REFUSED
    except CouldNotRun as exc:
        print("separar: %s" % exc, file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
