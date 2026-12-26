"""Share a version's four-hour postponement across desktop and terminal reminders."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import kit_io
import paths
import second_opinion

SNOOZE_S = 4 * 3600


def snoozed_file() -> Path:
    # Preserve existing macOS postponements.
    return paths.state_dir() / "notice.json"


def _read(path: Path) -> dict:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, RecursionError):
        return {}
    if not isinstance(saved, dict):
        return {}
    return {key: until for key, until in saved.items()
            if type(until) is int or (isinstance(until, float) and math.isfinite(until))}


def available(proposals, *, clock=None) -> list:
    """Preserve queue order. A different version of the same proposal is a new notice."""
    path = snoozed_file()
    if not path.exists():
        return list(proposals)
    # Avoid replacing a file open for reading on Windows. This lock never spans a user decision.
    with kit_io.exclusive_lock(path.with_suffix(".lock"), read_only=True):
        saved = _read(path)
    now = (clock or time.time)()
    return [p for p in proposals if saved.get(second_opinion.version(p), 0) <= now]


def snooze(proposal: dict, *, clock=None) -> None:
    """Update one deadline without losing a concurrent postponement or changing a vote."""
    version = second_opinion.version(proposal)
    path = snoozed_file()
    # .notice.lock can be held by an open Mac card waiting for this very review.
    with kit_io.exclusive_lock(path.with_suffix(".lock")):
        now = (clock or time.time)()
        kept = {key: until for key, until in _read(path).items() if until > now}
        kit_io.atomic_write_text(path, json.dumps({**kept, version: now + SNOOZE_S}))
