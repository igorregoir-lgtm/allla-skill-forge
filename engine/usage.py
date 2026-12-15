#!/usr/bin/env python3
"""How skill use is counted (RF-33), for stocktake.py and session_learning.py --evidence alike.

One use per skill per session: three reads of one SKILL.md in a session are one use. And reading
a SKILL.md during a stocktake is the audit at work, not a use of that skill.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Optional, Set, Tuple

# Skills whose workflow reads every other SKILL.md. In a session that used one of them, a read of
# another skill does not count; an explicit invocation of it still does.
AUDIT_SKILLS = frozenset({"skill-stocktake"})


def skill_name(rec: Dict[str, Any]) -> str:
    return str(rec.get("skill") or "").split(":")[-1].strip()


def seen_via(rec: Dict[str, Any]) -> str:
    """"invoke" when the agent called the skill, "read" when it opened SKILL.md. Records written
    before this field existed are told apart by harness: the Antigravity hook only ever saw reads."""
    via = rec.get("via")
    if via in ("invoke", "read"):
        return str(via)
    return "read" if rec.get("harness") == "antigravity" else "invoke"


def parse_ts(raw: str) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def count_uses(records: Iterable[Dict[str, Any]], since: Optional[datetime] = None,
               until: Optional[datetime] = None) -> Counter:
    """Uses per skill name. With `since`, only records at or after it count (a record without a
    readable time then counts for nothing). An optional end is exclusive. A record without a
    session counts on its own. Audit sessions are identified before filtering the time window."""
    rows = list(records)
    audit_sessions = {
        str(rec.get("session")) for rec in rows if rec.get("session") and skill_name(rec) in AUDIT_SKILLS
    }
    seen: Set[Tuple[str, str]] = set()
    counts: Counter = Counter()
    for number, rec in enumerate(rows):
        skill = skill_name(rec)
        if not skill:
            continue
        if since is not None or until is not None:
            ts = parse_ts(str(rec.get("ts") or ""))
            if ts is None or (since is not None and ts < since) or (until is not None and ts >= until):
                continue
        session = str(rec.get("session") or "")
        if session in audit_sessions and seen_via(rec) == "read" and skill not in AUDIT_SKILLS:
            continue
        key = (skill, session or "#%d" % number)
        if key in seen:
            continue
        seen.add(key)
        counts[skill] += 1
    return counts
