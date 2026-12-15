#!/usr/bin/env python3
"""Append-only, hash-chained event ledger with a tail anchor.

One JSON object per line: {"v": 1, "seq": n, "prev_hash": "<64 hex>", "body": {...}, "hash": "<64 hex>"}.
hash = SHA-256 of the canonical JSON of {v, seq, prev_hash, body}; the first prev_hash is 64 zeros.
The anchor file next to the ledger holds the record count and the last hash: the chain protects the
middle of the file, the anchor is what notices a tail that was cut off.

Declared level: tamper-evident against accidents, truncation and careless edits. Whoever controls the
directory can rewrite the ledger and its anchor together; this module does not resist that.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

VERSION = 1
GENESIS_HASH = "0" * 64
RECORD_KEYS = frozenset({"v", "seq", "prev_hash", "body", "hash"})
# The last record is found by reading this much of the end of the file; a longer record is read whole.
TAIL_WINDOW = 64 * 1024


class LedgerError(Exception):
    """The ledger cannot be read as a chain, or cannot take a new record."""


def canon(record: Dict[str, Any]) -> bytes:
    """JSON with sorted keys, no spaces, UTF-8. One byte sequence per value, so two different
    records can never produce the same input to the hash."""
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode(
        "utf-8"
    )


def record_hash(v: Any, seq: Any, prev_hash: Any, body: Any) -> str:
    return hashlib.sha256(canon({"v": v, "seq": seq, "prev_hash": prev_hash, "body": body})).hexdigest()


def anchor_path(ledger: Path) -> Path:
    return ledger.with_name(ledger.name + ".anchor.json")


def _no_duplicate_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            # Two values for one key: the hash would cover whichever one the parser kept.
            raise ValueError("duplicate key %r" % key)
        out[key] = value
    return out


def _reject_constant(name: str) -> Any:
    raise ValueError("%s is not JSON" % name)


def _loads(text: str) -> Any:
    return json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant)


def _check_record(line: str, seq: int, prev_hash: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Returns the record, or None and why it cannot be the record number `seq` of this chain."""
    try:
        rec = _loads(line)
    except ValueError as exc:
        return None, "not a JSON record (%s)" % exc
    if not isinstance(rec, dict) or set(rec) != RECORD_KEYS:
        return None, "not a ledger record (fields must be %s)" % ", ".join(sorted(RECORD_KEYS))
    if rec["v"] != VERSION:
        return None, "unknown record version %r" % (rec["v"],)
    if type(rec["seq"]) is not int or rec["seq"] != seq:
        return None, "sequence %r where %d was expected" % (rec["seq"], seq)
    if rec["prev_hash"] != prev_hash:
        return None, "does not link to the record before it"
    if not isinstance(rec["body"], dict):
        return None, "its body is not an object"
    if rec["hash"] != record_hash(rec["v"], rec["seq"], rec["prev_hash"], rec["body"]):
        return None, "its hash does not match its content"
    return rec, ""


def _load_anchor(ledger: Path) -> Optional[Dict[str, Any]]:
    """The anchor, or None when there is none. Raises LedgerError when it exists but cannot be used."""
    path = anchor_path(ledger)
    if not path.exists():
        return None
    try:
        anchor = _loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise LedgerError("the anchor cannot be read (%s)" % exc.__class__.__name__) from exc
    if (
        not isinstance(anchor, dict)
        or type(anchor.get("count")) is not int
        or anchor["count"] < 0
        or not isinstance(anchor.get("head_hash"), str)
    ):
        raise LedgerError("the anchor is not {count, head_hash}")
    return anchor


def _read_lines(ledger: Path) -> List[str]:
    try:
        text = ledger.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise LedgerError("the ledger is not UTF-8 text") from exc
    if text and not text.endswith("\n"):
        raise LedgerError("the last line is cut: the file does not end with a line break")
    return text.split("\n")[:-1] if text else []


def verify(ledger: Path) -> List[str]:
    """Recomputes every hash and link and compares the tail with the anchor.

    Returns the problems found; an empty list means the chain is intact. An unreadable line is a
    problem, never a skipped line; the check stops at the first one, since nothing after it links.
    """
    try:
        anchor = _load_anchor(ledger)
    except LedgerError as exc:
        return [str(exc)]
    if not ledger.exists():
        if anchor is None:
            return []
        return ["the ledger is missing, but its anchor records %d events" % anchor["count"]]
    try:
        lines = _read_lines(ledger)
    except (OSError, LedgerError) as exc:
        return [str(exc) if isinstance(exc, LedgerError) else "the ledger cannot be read (%s)" % exc.__class__.__name__]
    prev = GENESIS_HASH
    for number, line in enumerate(lines, start=1):
        rec, why = _check_record(line, number - 1, prev)
        if rec is None:
            return ["line %d: %s" % (number, why)]
        prev = rec["hash"]
    if anchor is None:
        return [] if not lines else ["%d records and no anchor" % len(lines)]
    if anchor["count"] != len(lines):
        return [
            "the anchor records %d events and the ledger holds %d (a cut tail, or an append that did not finish)"
            % (anchor["count"], len(lines))
        ]
    if anchor["head_hash"] != prev:
        return ["the anchor's last hash is not the hash of the last record"]
    return []


def read_bodies(ledger: Path) -> List[Dict[str, Any]]:
    """The body of every record, in order. Raises LedgerError on any problem verify() would report."""
    problems = verify(ledger)
    if problems:
        raise LedgerError(problems[0])
    if not ledger.exists():
        return []
    return [_loads(line)["body"] for line in _read_lines(ledger)]


def _last_line(ledger: Path) -> Optional[str]:
    size = ledger.stat().st_size
    if size == 0:
        return None
    with open(ledger, "rb") as fh:
        start = max(0, size - TAIL_WINDOW)
        fh.seek(start)
        data = fh.read()
        if not data.endswith(b"\n"):
            raise LedgerError("the last line is cut: the file does not end with a line break")
        body = data[:-1]
        if b"\n" not in body and start > 0:
            fh.seek(0)
            body = fh.read()[:-1]
    try:
        return body.rsplit(b"\n", 1)[-1].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise LedgerError("the last record is not UTF-8 text") from exc


def _write_anchor(ledger: Path, count: int, head_hash: str) -> None:
    target = anchor_path(ledger)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"count": count, "head_hash": head_hash}) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def _is_anchored_tail(line: str, anchor: Dict[str, Any]) -> bool:
    """Whether `line` is a sound record whose place and hash are the ones the anchor holds."""
    try:
        claimed = _loads(line)
    except ValueError:
        return False
    if not isinstance(claimed, dict) or set(claimed) != RECORD_KEYS:
        return False
    rec, _ = _check_record(line, anchor["count"] - 1, claimed["prev_hash"])
    return rec is not None and rec["hash"] == anchor["head_hash"]


def _tail_state(ledger: Path) -> Tuple[int, str]:
    """The count and last hash a new record must extend. Raises LedgerError when the tail and the
    anchor disagree, so a cut or edited tail is never covered over by a new record."""
    anchor = _load_anchor(ledger)
    last = _last_line(ledger) if ledger.exists() else None
    if last is None:
        if anchor is None or anchor["count"] == 0:
            return 0, GENESIS_HASH
        raise LedgerError("the ledger is empty or missing, but its anchor records %d events" % anchor["count"])
    if anchor is None:
        raise LedgerError("the ledger has records and no anchor")
    if _is_anchored_tail(last, anchor):
        return anchor["count"], anchor["head_hash"]
    # An append that wrote its line and stopped before the anchor leaves a line that extends the
    # anchored chain by exactly one. The new record goes after it, and its anchor covers both.
    rec, _ = _check_record(last, anchor["count"], anchor["head_hash"])
    if rec is None:
        raise LedgerError(
            "the last record does not match the anchor (%d events): the tail was cut or edited" % anchor["count"]
        )
    return anchor["count"] + 1, rec["hash"]


@contextlib.contextmanager
def _locked(ledger: Path) -> Iterator[None]:
    with open(ledger.with_name(ledger.name + ".lock"), "a+b") as fh:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        elif msvcrt is not None:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            yield


def append(ledger: Path, body: Dict[str, Any]) -> Dict[str, Any]:
    """Under an exclusive file lock: read the tail, check it against the anchor, write the line,
    fsync, then rewrite the anchor atomically. Returns the stored record."""
    if not isinstance(body, dict):
        raise TypeError("a ledger body is a JSON object")
    canon(body)  # refuses NaN and values JSON cannot hold, before anything is written
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with _locked(ledger):
        count, head = _tail_state(ledger)
        rec = {"v": VERSION, "seq": count, "prev_hash": head, "body": body}
        rec["hash"] = record_hash(VERSION, count, head, body)
        with open(ledger, "ab") as fh:
            fh.write(canon(rec) + b"\n")
            fh.flush()
            os.fsync(fh.fileno())
        _write_anchor(ledger, count + 1, rec["hash"])
    return rec
