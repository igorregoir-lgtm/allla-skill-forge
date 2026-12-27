"""Short-lived delivery receipts for opening reminders. Never used to authorize a review or a vote."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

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


@contextmanager
def _database(*, read_only=False):
    file = _file()
    if file.parent.is_symlink() or file.is_symlink() or file.parent.resolve() != file.parent:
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
        yield db
        db.commit()
    finally:
        db.close()


def _record(db, token, channel, state):
    events = json.loads(db.execute("SELECT events FROM deliveries WHERE token=?", (token,)).fetchone()[0])
    events.append({"at": time.time(), "channel": channel, "state": state})
    db.execute("UPDATE deliveries SET events=?, state=? WHERE token=?", (json.dumps(events), state, token))


def reserve(agent, session, items, identify):
    """One reservation per conversation and version. Keep only opaque session fingerprints."""
    if not items or not session:
        return None, items
    if not paths.follow_up_allowed():
        return None, []
    fingerprint = hashlib.sha256(session.encode("utf-8", "replace")).hexdigest()
    try:
        with _database() as db:
            now = time.time()
            # Active records coordinate concurrent openings. Keep the latest 50 for diagnostics.
            db.execute("""DELETE FROM deliveries WHERE started<? AND token NOT IN
                          (SELECT token FROM deliveries ORDER BY started DESC LIMIT 50)""",
                       (now - notice_state.SNOOZE_S,))
            seen = set()
            for row in db.execute("""SELECT token, versions, state, started FROM deliveries
                                     WHERE agent=? AND session=? AND started>?""",
                                  (agent, fingerprint, now - notice_state.SNOOZE_S)):
                reserved = now - row["started"] < RECEIPT_SECONDS
                if reserved or row["state"] in ("emitted", "displayed"):
                    seen.update(json.loads(row["versions"]))
                # A concurrent worker may have failed or shown only a subset after a vote.
                # Only its final, demonstrably delivered versions count beyond the short lease.
                for shared in db.execute("""SELECT s.version, d.versions, d.state FROM shared s
                        JOIN deliveries d ON d.token=s.leader
                        WHERE s.follower=?""", (row["token"],)):
                    if reserved or (shared["state"] in ("displayed", "emitted")
                                    and shared["version"] in json.loads(shared["versions"])):
                        seen.add(shared["version"])
            fresh = [item for item in items if second_opinion.version(item) not in seen]
            if not fresh:
                return None, []
            token = secrets.token_hex(16)
            db.execute("INSERT INTO deliveries VALUES (?,?,?,?,?,?,?,?)", (
                token, agent, fingerprint, json.dumps([second_opinion.version(item) for item in fresh]),
                json.dumps([identify(item) for item in fresh[:3]]), now, "identified", "[]"))
            _record(db, token, "queue", "identified")
        return token, fresh
    except ERRORS:
        return None, items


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
        if not paths.follow_up_allowed() or not _file().is_file():
            return False
        with _database() as db:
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
    with _database() as db:
        row = _live(db, token, None, "failed")
        if not row:
            return None
        versions = json.loads(row["versions"])
        since = time.time() - GROUP_SECONDS
        for other in db.execute("SELECT token,versions,events FROM deliveries WHERE started>? AND token<>?",
                                (since - RECEIPT_SECONDS, token)):
            last = json.loads(other["events"])[-1]
            if (last["channel"] == "desktop" and last["at"] >= since
                    and last["state"] in ("recovering", "displayed", "emitted")):
                covered = set(json.loads(other["versions"]))
                db.executemany("INSERT INTO shared VALUES (?,?,?)",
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
    if not re.fullmatch("[a-f0-9]{32}", token) or not desktop_enabled() or not _file().is_file():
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
    if not _file().exists():
        return []
    with _database(read_only=True) as db:
        return [dict(agent=r["agent"], started=r["started"], state=r["state"],
                     ids=json.loads(r["ids"]), events=json.loads(r["events"]))
                for r in db.execute("SELECT * FROM deliveries ORDER BY started DESC LIMIT 50")]
