"""Write Antigravity CLI reminders locally and check receipts in a single Grok session."""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import date
from pathlib import Path


def is_agy_cli(payload) -> bool:
    """Antigravity uses separate trajectory directories for CLI, app and IDE."""
    if not isinstance(payload, dict):
        return False
    for key in ("transcriptPath", "artifactDirectoryPath"):
        path = payload.get(key)
        if isinstance(path, str) and path.isprintable() and "antigravity-cli" in re.split(r"[\\/]", path):
            return True
    return False


def _foreground(fd: int) -> bool:
    if not os.isatty(fd):
        return False
    foreground = os.tcgetpgrp(fd)
    if foreground == os.getpgrp():
        return True
    # A background write with TOSTOP set would suspend the hook before it replies.
    import termios

    try:
        if termios.tcgetattr(fd)[3] & termios.TOSTOP:
            return False
    except termios.error:
        return False
    # Antigravity can put a hook in its own process group.
    parent = os.getppid()
    return parent > 1 and os.getsid(parent) == os.getsid(0) and os.getpgid(parent) == foreground


def _posix_terminal(line: str) -> bool:
    fd = os.open("/dev/tty", os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        data = (line + "\n").encode("utf-8")
        return _foreground(fd) and os.write(fd, data) == len(data)
    finally:
        os.close(fd)


def _windows_console(line: str) -> bool:
    """CONOUT$ selects the calling process's attached console even if stdout is a pipe."""
    import ctypes
    from ctypes import wintypes as win

    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateFileW.argtypes = (win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID,
                                   win.DWORD, win.DWORD, win.HANDLE)
    kernel.CreateFileW.restype = win.HANDLE
    kernel.GetConsoleMode.argtypes = (win.HANDLE, win.LPDWORD)
    kernel.GetConsoleProcessList.argtypes = (win.LPDWORD, win.DWORD)
    kernel.GetConsoleProcessList.restype = win.DWORD
    kernel.WriteConsoleW.argtypes = (win.HANDLE, win.LPCWSTR, win.DWORD, win.LPDWORD, win.LPVOID)
    kernel.CloseHandle.argtypes = (win.HANDLE,)
    # GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, OPEN_EXISTING.
    handle = kernel.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)
    if handle in (None, win.HANDLE(-1).value):
        return False
    try:
        if not kernel.GetConsoleMode(handle, ctypes.byref(win.DWORD())):
            return False
        processes = (win.DWORD * 128)()
        count = kernel.GetConsoleProcessList(processes, len(processes))
        if count > len(processes) or os.getpid() not in processes[:count]:
            return False
        text = line + "\r\n"
        units = len(text.encode("utf-16-le")) // 2
        written = win.DWORD()
        return bool(kernel.WriteConsoleW(handle, text, units, ctypes.byref(written), None)
                    and written.value == units)
    finally:
        kernel.CloseHandle(handle)


def terminal(line: str) -> str:
    """Never write to a hook's streams, attach to a different console or open a window."""
    if not isinstance(line, str) or not line or not line.isprintable() or len(line) > 512:
        return "failed"
    try:
        write = _windows_console if os.name == "nt" else _posix_terminal
        return "displayed" if write(line) else "failed"
    except (OSError, ImportError, AttributeError):
        return "failed"


_SESSION = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
_PUBLIC_ID = re.compile(r"[A-F0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2}-(?:new|improve|retire)-"
                        r"[a-z0-9][a-z0-9-]{0,47}(?:-[0-9]{1,9})?(?:#[A-F0-9]{8})?")
_REMINDER = re.compile(
    r"\[skill-forge\] ([1-9][0-9]{0,8}) pending skill (proposals?) for review\. "
    r"([A-Za-z0-9#, -]+?)((?: and [0-9]+ more)?)\. "
    r"Use --pending to see the full list\. Only the person decides\."
)


def grok_id(item, identify) -> str:
    """The public slug can survive a revision. Bind its annotation to the current version."""
    import second_opinion

    label = identify(item)
    return label if len(label) == 8 else label + "#" + second_opinion.version(item)[:8].upper()


def _notice_ids(message) -> list[str]:
    """Accept only the complete public opening reminder, including its exact count."""
    if not isinstance(message, str) or len(message) > 512:
        return []
    match = _REMINDER.fullmatch(message)
    if not match:
        return []
    number, noun, listing, extra = match.groups()
    count = int(number)
    ids = listing.split(", ")
    if (noun != ("proposal" if count == 1 else "proposals")
            or extra != (f" and {count - 3} more" if count > 3 else "")
            or len(ids) != min(3, count) or len(ids) != len(set(ids))
            or not all(_PUBLIC_ID.fullmatch(item) for item in ids)):
        return []
    try:
        for item in ids:
            if len(item) > 8:
                date.fromisoformat(item[:10])
    except ValueError:
        return []
    return ids


def _annotations(session_id: str, *, recent: bool):
    """Parse only complete annotations in the opening and optionally the latest 256 KiB."""
    if not isinstance(session_id, str) or not _SESSION.fullmatch(session_id):
        raise ValueError("Invalid Grok session ID.")
    home = Path(os.environ.get("GROK_HOME") or Path.home() / ".grok")
    root = home.resolve(strict=True) / "sessions"
    matches = list(root.glob(f"*/{session_id}/updates.jsonl"))
    if len(matches) != 1 or matches[0].resolve(strict=True) != matches[0] or not matches[0].is_file():
        raise ValueError("Missing or ambiguous Grok session log.")
    with matches[0].open("rb") as log:
        limit = 256 * 1024
        size = os.fstat(log.fileno()).st_size
        if recent and size > 2 * limit:
            # Ignore both incomplete records at the edges of the skipped middle.
            head = log.read(limit).rpartition(b"\n")[0]
            log.seek(size - limit - 1)
            opening = head + b"\n" + log.read(limit + 1).partition(b"\n")[2]
        else:
            opening = log.read(2 * limit if recent else limit)
    for line in opening.splitlines():
        if b"hook_annotation" not in line or b"[skill-forge]" not in line:
            continue
        try:
            record = json.loads(line)
            if "method" in record and record["method"] not in ("_x.ai/session/update", "session/update"):
                continue
            params = record["params"]
            update = params["update"]
            if params["sessionId"] != session_id or update["sessionUpdate"] != "hook_annotation":
                continue
            ids = _notice_ids(update["message"])
            micros = record["timestamp_us"]
        except (ValueError, TypeError, KeyError, RecursionError):
            continue
        # The history command formats UTC dates. Reject values beyond year 9999.
        if not ids or type(micros) is not int or not 0 < micros < 253402300799000000:
            continue
        yield micros / 1_000_000, ids


def grok_annotations(session_id: str) -> list[dict]:
    """Expose only the opening and the usual public identifiers in the history command."""
    return [{"agent": "grok", "started": at, "state": "annotated",
             "ids": [label.partition("#")[0] for label in ids],
             "events": [{"at": at, "channel": "hook_annotation", "state": "annotated"}]}
            for at, ids in _annotations(session_id, recent=False)]


def filter_grok(session, items, identify, now, ttl):
    """A recent native annotation can stand in for a local receipt on a read-only launch."""
    try:
        seen = {label for at, ids in _annotations(session, recent=True)
                if 0 <= now - at < ttl for label in ids}
    except (OSError, ValueError, RuntimeError):
        return items
    if not seen:
        return items
    # Legacy slugs without a version tag cannot prove which revision was announced.
    labels = [grok_id(item, identify) for item in items]
    counts = Counter(labels)
    return [item for item, label in zip(items, labels) if label not in seen or counts[label] != 1]
