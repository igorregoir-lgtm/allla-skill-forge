"""Short-lived delivery receipts for opening reminders. Never used to authorize a review or a vote."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import kit_io
import notice_state
import paths
import preferences
import second_opinion

# Bound both the handoff to a local client and the lifetime of a detached retry.
RECEIPT_SECONDS = 30
GROUP_SECONDS = 12
ERRORS = (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError, sqlite3.Error)


def _file() -> Path:
    return paths.state_dir() / "notices" / "delivery.sqlite3"


def _private_dir():
    # Windows TEMP may be shared. Use a directory inheriting the local user's profile ACL.
    if os.name == "nt":
        root = Path(os.environ["LOCALAPPDATA"]).resolve(strict=True)
        if not root.is_relative_to(Path.home().resolve(strict=True)):
            raise ValueError("No private profile")
        root = root / "Temp"
    else:
        root = Path(tempfile.gettempdir()).resolve(strict=True)
        info = root.stat()
        if info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX:
            raise ValueError("Unsafe temporary parent")
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(paths.state_dir())))).hexdigest()
    return root / ("skill-forge-notices-" + key)


def _fallback(*, create=False):
    """An optional per-user, per-queue scratch area. Read-only lookups never create it."""
    try:
        folder = _private_dir()
        if folder.parent.resolve(strict=True) != folder.parent:
            return None
        if create:
            folder.mkdir(mode=0o700, exist_ok=True)
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or folder.resolve(strict=True) != folder:
            return None
        if os.name == "nt":
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return None
        elif info.st_uid != os.getuid() or info.st_mode & 0o077:
            return None
        return folder / "delivery.sqlite3"
    except ERRORS:
        return None


def _denied(error):
    if isinstance(error, OSError):
        return isinstance(error, PermissionError) or error.errno == errno.EROFS
    # A transaction may open successfully but reject the first DELETE or INSERT.
    return isinstance(error, sqlite3.OperationalError) and any(
        reason in str(error).lower() for reason in ("readonly", "unable to open database file", "permission denied"))


@contextmanager
def _coordinate(wait=0.35):
    # No queue reader, model or UI shares this lock.
    deadline = time.monotonic() + wait
    while True:
        with kit_io.try_notice_lock(paths.state_dir()) as acquired:
            if acquired:
                yield
                return
        if time.monotonic() >= deadline:
            raise TimeoutError("Busy notice queue")
        time.sleep(0.01)


@contextmanager
def _database(file=None, *, read_only=False):
    file = file or _file()
    if (file.parent.is_symlink() or file.is_symlink() or file.parent.resolve() != file.parent
            or (file.exists() and (not file.is_file() or file.stat().st_nlink != 1 or file.resolve() != file))):
        raise ValueError("Redirected notice store")
    if not read_only:
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A busy or unwritable receipt store must not hold up the opening or the task.
    db = sqlite3.connect(file.as_uri() + ("?mode=ro" if read_only else "?mode=rwc"), uri=True, timeout=0.2)
    try:
        db.row_factory = sqlite3.Row
        if not read_only:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
                token TEXT PRIMARY KEY, agent TEXT, session TEXT, versions TEXT, ids TEXT,
                started REAL, state TEXT, events TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS recent ON deliveries(started)")
            db.execute("""CREATE TABLE IF NOT EXISTS shared (
                follower TEXT REFERENCES deliveries(token) ON DELETE CASCADE,
                leader TEXT REFERENCES deliveries(token) ON DELETE CASCADE,
                version TEXT, PRIMARY KEY(follower, version))""")
            # A cross-store leader cannot have a foreign key in the local database.
            db.execute("""CREATE TABLE IF NOT EXISTS external_shared (
                follower TEXT REFERENCES deliveries(token) ON DELETE CASCADE,
                leader TEXT, version TEXT, PRIMARY KEY(follower, version))""")
        yield db
        db.commit()
    finally:
        db.close()


def _record(db, token, channel, state):
    events = json.loads(db.execute("SELECT events FROM deliveries WHERE token=?", (token,)).fetchone()[0])
    events.append({"at": time.time(), "channel": channel, "state": state})
    db.execute("UPDATE deliveries SET events=?, state=? WHERE token=?", (json.dumps(events), state, token))


def _reader(stack, file):
    try:
        if file is not None and file.is_file():
            db = stack.enter_context(_database(file, read_only=True))
            db.execute("SELECT token, agent, session, versions, ids, started, state, events FROM deliveries LIMIT 0")
            return db
    except ERRORS:
        pass  # An empty or inaccessible peer must not disable the working store.
    return None


def _locate(token):
    for file in (_file(), _fallback()):
        with ExitStack() as stack:
            db = _reader(stack, file)
            if db is not None and db.execute("SELECT 1 FROM deliveries WHERE token=?", (token,)).fetchone():
                return file
    return None


@contextmanager
def _writer(file):
    with ExitStack() as stack:
        db = stack.enter_context(_database(file))
        peer = _reader(stack, _fallback() if file == _file() else _file())
        yield db, peer


def _versions(raw):
    try:
        values = json.loads(raw)
        if isinstance(values, list) and all(isinstance(v, str) for v in values):
            return set(values)
    except (ValueError, TypeError, RecursionError):
        pass
    return set()


def _covered(db, peer, agent, fingerprint, now):
    seen = set()
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for row in db.execute("""SELECT token, versions, state, started FROM deliveries
                             WHERE agent=? AND session=? AND started>? AND started<=?""",
                          (agent, fingerprint, now - notice_state.SNOOZE_S, now)):
        reserved = now - row["started"] < RECEIPT_SECONDS
        if reserved or row["state"] in ("emitted", "displayed"):
            seen.update(_versions(row["versions"]))
        # After the reservation expires, only versions on the leader's final receipt count.
        for table, source in (("shared", db), ("external_shared", peer)):
            if table not in tables:
                continue
            for leader, version in db.execute(f"SELECT leader, version FROM {table} WHERE follower=?", (row["token"],)):
                if reserved:
                    seen.add(version)
                elif source is not None:
                    proof = source.execute("""SELECT versions FROM deliveries WHERE token=?
                                              AND state IN ('emitted', 'displayed')""", (leader,)).fetchone()
                    if proof and version in _versions(proof[0]):
                        seen.add(version)
    return seen


def reserve(agent, session, items, identify):
    """One reservation per conversation and version. Keep only opaque session fingerprints."""
    if not items or not session:
        return None, items
    if not paths.follow_up_allowed():
        return None, []
    fingerprint = hashlib.sha256(session.encode("utf-8", "replace")).hexdigest()
    try:
        with _coordinate():
            items = notice_state.available(items)
            if not items:
                return None, []
            try:
                return _reserve_in(_file(), agent, fingerprint, items, identify)
            except ERRORS as error:
                if not _denied(error) or not paths.follow_up_allowed():
                    raise
                fallback = _fallback(create=True)
                if fallback is None:
                    raise
                return _reserve_in(fallback, agent, fingerprint, items, identify)
    except ERRORS:
        # A timed-out reservation must not resurrect a snooze or an existing receipt.
        try:
            if not paths.follow_up_allowed():
                return None, []
            items = notice_state.available(items)
            with ExitStack() as stack:
                db, peer = _reader(stack, _file()), _reader(stack, _fallback())
                items = _fresh(db, peer, agent, fingerprint, items, time.time())
        except ERRORS:
            pass  # Retain direct delivery when both stores are unavailable.
        return None, items


def _fresh(db, peer, agent, fingerprint, items, now):
    seen = set()
    for source, other in ((db, peer), (peer, db)):
        if source is not None:
            seen.update(_covered(source, other, agent, fingerprint, now))
    return [item for item in items if second_opinion.version(item) not in seen]


def _reserve_in(file, agent, fingerprint, items, identify):
    with _writer(file) as (db, peer):
        now = time.time()
        # Keep the latest 50 and retain leaders until their last possible follower expires.
        db.execute("""DELETE FROM deliveries WHERE started<? AND token NOT IN
                      (SELECT token FROM deliveries ORDER BY started DESC LIMIT 50)""",
                   (now - notice_state.SNOOZE_S - RECEIPT_SECONDS - GROUP_SECONDS,))
        fresh = _fresh(db, peer, agent, fingerprint, items, now)
        if not fresh:
            return None, []
        token = secrets.token_hex(16)
        db.execute("INSERT INTO deliveries VALUES (?,?,?,?,?,?,?,?)", (
            token, agent, fingerprint, json.dumps([second_opinion.version(item) for item in fresh]),
            json.dumps([identify(item) for item in fresh[:3]]), now, "identified", "[]"))
        _record(db, token, "queue", "identified")
    return token, fresh


def _live(db, token, agent, state):
    row = db.execute("SELECT * FROM deliveries WHERE token=?", (token,)).fetchone()
    if (row and (agent is None or row["agent"] == agent) and row["state"] == state
            and (state == "recovering" or 0 <= time.time() - row["started"] < RECEIPT_SECONDS)):
        # Only the claimed desktop worker can finish after expiry. External receipts
        # always require "forwarded" and remain subject to the deadline.
        return row
    return None


def _advance(token, agent, channel, previous, state, *, shown=None):
    if not token or not re.fullmatch("[0-9a-f]{32}", token):
        return False
    try:
        if not paths.follow_up_allowed() or not (file := _locate(token)):
            return False
        with _database(file) as db:
            if not _live(db, token, agent, previous):
                return False
            if shown:
                # A vote or snooze may have removed just one item since the first attempt.
                db.execute("UPDATE deliveries SET versions=?,ids=? WHERE token=?",
                           (json.dumps(list(shown)), json.dumps(list(shown.values())[:3]), token))
            _record(db, token, channel, state)
        return True
    except ERRORS:
        return False


def forward(token, agent, channel):
    if _advance(token, agent, channel, "identified", "forwarded"):
        return True
    # A detached CLI can still use host metadata if no desktop worker started.
    return (agent == "antigravity" and channel == "user_markdown" and
            any(_advance(token, agent, channel, old, "forwarded") for old in ("failed", "unavailable")))


def desktop_enabled():
    return (paths.follow_up_allowed()
            and preferences.choice("notice", os.environ.get("SKILLFORGE_NOTICE")) != "off")


def complete(token, agent, channel, outcome, detach):
    """Return (receipt recorded, desktop worker launched). Silence never launches a retry."""
    if outcome not in ("displayed", "emitted", "failed"):
        return False, False
    if not _advance(token, agent, channel, "forwarded", outcome):
        return False, False
    if outcome == "failed" and desktop_enabled():
        try:
            detach("--recover-notice=" + token)
            return True, True
        except (subprocess.SubprocessError, *ERRORS):
            _advance(token, agent, "desktop", "failed", "unavailable")
    return True, False


def _claim(token):
    # Compare times of recovery, not the time each agent started. Never hold the lock over UI.
    file = _locate(token)
    if file is None:
        return None
    with _coordinate(wait=RECEIPT_SECONDS), _writer(file) as (db, peer):
        row = _live(db, token, None, "failed")
        if not row:
            return None
        versions = json.loads(row["versions"])
        since = time.time() - GROUP_SECONDS
        for table, source in (("shared", db), ("external_shared", peer)):
            if source is None:
                continue
            for other in source.execute("SELECT token,versions,events FROM deliveries WHERE started>? AND token<>?",
                                        (since - RECEIPT_SECONDS, token)):
                try:
                    last = json.loads(other["events"])[-1]
                    if (last["channel"] != "desktop" or not since <= last["at"] <= time.time()
                            or last["state"] not in ("recovering", "displayed", "emitted")):
                        continue
                except (ValueError, IndexError, KeyError, TypeError, RecursionError):
                    continue
                covered = _versions(other["versions"])
                if covered:
                    db.executemany(f"INSERT INTO {table} VALUES (?,?,?)",
                                   [(token, other["token"], v) for v in versions if v in covered])
                    versions = [v for v in versions if v not in covered]
        if not versions:
            _record(db, token, "desktop", "grouped")
            return None
        # Later workers must not attribute another worker's versions to this one.
        db.execute("UPDATE deliveries SET versions=? WHERE token=?", (json.dumps(versions), token))
        _record(db, token, "desktop", "recovering")
        return row["agent"], versions, row["started"] + RECEIPT_SECONDS


def recover(token, candidates, identify, reminder):
    """Rebuild the short message from the intact queue. Never display text read from a receipt."""
    if not re.fullmatch("[a-f0-9]{32}", token) or not desktop_enabled():
        return
    claim = _claim(token)
    if not claim:
        return
    agent, versions, deadline = claim
    shown = {}

    def available():
        if not desktop_enabled():
            return {}
        allowed, items = candidates()
        return {second_opinion.version(p): p for p in items} if allowed else {}

    def current():
        return time.time() < deadline and shown.keys() <= available().keys() and time.time() < deadline

    def finish(state):
        _advance(token, agent, "desktop", "recovering", state,
                 shown=shown if state in ("displayed", "emitted") else None)

    try:
        import desktop_notice

        queue = available()
        items = [queue[v] for v in versions if v in queue]
        if time.time() >= deadline:
            finish("expired")
            return
        if not items:
            finish("superseded")
            return
        shown = {second_opinion.version(p): identify(p) for p in items}
        state = desktop_notice.show(reminder(items), current, lambda: finish("displayed"))
        finish(state if state in ("displayed", "emitted", "unavailable", "superseded") else "unconfirmed")
    except (ImportError, *ERRORS):
        finish("unavailable")


def history():
    """No database creation, tokens, raw session IDs, prompts or proposal bodies."""
    recent = []
    for file in (_file(), _fallback()):
        with ExitStack() as stack:
            db = _reader(stack, file)
            if db is not None:
                recent.extend(dict(agent=r["agent"], started=r["started"], state=r["state"],
                                   ids=json.loads(r["ids"]), events=json.loads(r["events"]))
                              for r in db.execute("SELECT * FROM deliveries ORDER BY started DESC LIMIT 50"))
    return sorted(recent, key=lambda row: row["started"], reverse=True)[:50]
