"""Per-task skill use and explicit assessments, independent of human proposal decisions.

The review journal uses the kit's local tamper-evident chain. It can detect damaged
records, not prove the quality of a review or detect a host that reported nothing.
Callers serialize changes with the state lock, including use/review ordering.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import ledger
import paths
import usage
import work_sources

SAFE_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
TASK = re.compile(r"[a-f0-9]{32}")


def journal() -> Path:
    return paths.state_dir() / "reviews.jsonl"


def _checked_journal() -> Path:
    path = journal()
    for file in (path, ledger.anchor_path(path), path.with_name(path.name + ".lock")):
        if file.is_symlink() or (file.exists() and not file.is_file()):
            raise ledger.LedgerError("Expected regular review history files.")
    return path


def interrupted() -> bool:
    """A hint, read without a lock, that finish_interrupted() has something to do."""
    return ledger.has_unanchored_tail(journal())


def finish_interrupted() -> bool:
    """Finishes a use or an assessment whose append wrote its line and stopped before its anchor:
    the anchor is brought up to that line (ledger.reanchor). Returns whether it was. The caller
    holds the exclusive state lock, as every writer of the journal does. Linked or irregular files
    are left alone, as every writer leaves them: the reader then reports them."""
    try:
        return ledger.reanchor(_checked_journal())
    except ledger.LedgerError:
        return False


def check_names(task: str, skill: str) -> None:
    if not TASK.fullmatch(task) or not SAFE_SKILL_NAME_RE.fullmatch(skill):
        raise ValueError(
            "Use a valid --skill and the --task ID returned for this task."
        )


def record_use(
    task: str, skill: str, session: str, harness: str, via: str, ts: str, *, store: str = "", observation: dict | None = None, observed_by_hook: bool = False
) -> dict:
    import effect_tracking

    check_names(task, skill)
    event = {
        "event": "use",
        "skill_version": effect_tracking.snapshot(paths.store_dir() / skill) if store else "",
        "task": task,
        "skill": skill,
        "session": session,
        "harness": harness,
        "via": via,
        "ts": ts,
    }
    if observed_by_hook:
        event["observed_by_hook"] = True
    if observation is not None:
        event["observation"] = observation
    # Pre-existing records have no store identity. Never attribute them to a new installation.
    ledger.append(_checked_journal(), dict(event, store=store) if store else event)
    return event


def _rows(*, store: str = "") -> dict:
    # Sequence in the journal, rather than wall-clock precision, determines which
    # assessment follows which use. A later use reopens just that skill.
    rows = {}
    audits = set()
    excluded = set()
    for event in ledger.read_bodies(_checked_journal()):
        key = task, skill = event["task"], event["skill"]
        if event["event"] == "use":
            if skill in usage.AUDIT_SKILLS:
                audits.add(task)
            if store and event.get("store") != store:
                excluded.add(key)
                continue
            excluded.discard(key)
            previous = rows.pop(key, None)
            if (
                previous
                and event["via"] != "declared"
                and (previous.get("_store") == event.get("store", "")
                     or (event["via"] == "read" and not event.get("store")))
                and previous["session"] == event["session"]
                and previous["harness"] == event["harness"]
                and (previous["status"] == "proposed" or event["via"] == "read"
                     or (previous["_observation"] and "observation" not in event))
                and event.get("observed_by_hook")
            ):
                # Keep the original evidence for the linked proposal. A later proposal
                # must use its own run, even when it uses the same skill and script.
                if previous["status"] == "proposed" and "observation" in event and event["via"] != "read":
                    previous["_latest_run"] = event["observation"]
                rows[key] = previous
                continue
            row = {
                "task": task,
                "skill": skill,
                "session": event["session"],
                "harness": event["harness"],
                "via": event["via"],
                "used_at": event["ts"],
                "skill_version": event.get("skill_version",""),
                "status": "missing",
                "_store": event.get("store", ""),
                "_observation": event.get("observation", {}),
            }
            if previous and previous["via"] != "read" and row["via"] == "read":
                row["via"] = previous["via"]
            rows[key] = row
        elif event["event"] == "review" and key in excluded:
            continue
        elif event["event"] == "review" and key in rows:
            rows[key].update(
                reviewed_at=event["ts"],
                status=event["status"],
                reason=event["reason"],
                proposal=event.get("proposal", ""),
            )
            for field in ("registration", "outcome", "observed"):
                if field in event:
                    rows[key][field] = event[field]
                else:
                    rows[key].pop(field, None)
            if event.get("reviewer"):
                rows[key]["reviewer"] = event["reviewer"]
            else:
                rows[key].pop("reviewer", None)
        else:
            raise ledger.LedgerError("Unexpected review record.")
    return {
        key: row
        for key, row in rows.items()
        if not (row["task"] in audits and row["via"] == "read" and row["skill"] not in usage.AUDIT_SKILLS)
    }


def confirmed_tasks(task: str, skill: str, store: str) -> int:
    """Count a read only after an explicit review, and never count stocktake browsing."""
    if not store:
        return 0
    tasks = {
        r["task"]
        for r in _rows(store=store).values()
        if r["skill"] == skill
        and r["session"]
        and (r["via"] in ("invoke", "declared") or r["status"] != "missing")
    }
    return len(tasks) if task in tasks else 0


def task_context(task: str, session: str) -> tuple:
    if not TASK.fullmatch(task):
        raise ValueError("Use the task ID returned by --use.")
    context = next((r for r in _rows().values() if r["task"] == task), None)
    if not context or (session and session != context["session"]):
        raise ValueError("Unknown task or session mismatch.")
    return context["session"], context["harness"]


def safe_reason(reason: str) -> bool:
    return (10 <= len(reason) <= 500 and any(c.isalpha() for c in reason)
            and reason.casefold() != "specific check and observed result"
            and not work_sources.SENSITIVE.search(reason.replace("=", " "))
            and not re.search(r"[\x00-\x1f\x7f]", reason))


def assess(
    task: str, skill: str, session: str, reason: str, proposal: str, ts: str, *, plan: dict | None = None
) -> dict:
    check_names(task, skill)
    reason = " ".join(reason.split())
    if not safe_reason(reason):
        raise ValueError(
            "Give a concrete --reason (10 to 500 characters), without private details."
        )
    row = _rows().get((task, skill))
    if not row or (session and row["session"] != session):
        raise ValueError(
            "No matching use for this task, skill and session. Check --reviews."
        )
    if row["status"] == "proposed" and not proposal:
        raise ValueError("A proposal already records the assessment for this use.")
    if row.get("registration") and not proposal:
        # An agent's later all-clear cannot stand in for the missing proposal.
        return {k: v for k, v in row.items() if not k.startswith("_")}
    entry = {
        "event": "review",
        "skill_version": row["skill_version"],
        "ts": ts,
        "task": task,
        "skill": skill,
        "status": "proposed" if proposal else "no_change",
        "reason": reason,
        "proposal": proposal,
    }
    # A host can emit Stop while an independent reviewer is still preparing an edit.
    # Link overlapping work for display. Never change what an existing ID would authorize.
    if (plan and plan.get("tested") and row.get("reviewer") == "local" and row.get("proposal")
            and row["_store"] and plan.get("store") == row["_store"]):
        script_id = row["_observation"].get("script_id")
        if any(hashlib.sha256(rel.encode()).hexdigest() == script_id for rel in plan["files"]):
            entry["related_idea"] = row["proposal"]
    ledger.append(_checked_journal(), entry)
    return entry


def related_edit(slug: str) -> str:
    """Report the later edit without using the journal to grant or transfer a vote."""
    if not slug or not journal().exists():
        return ""
    try:
        return next((event["proposal"] for event in reversed(ledger.read_bodies(_checked_journal()))
                     if event.get("related_idea") == slug), "")
    except (ledger.LedgerError, OSError, ValueError, KeyError):
        return ""


def record_interruption(attempt: dict, ts: str, *, pt: bool = False) -> None:
    """Preserve a reported write failure for this use, without replaying the command."""
    row = _rows().get((attempt["task"], attempt["skill"]))
    status = attempt["status"]
    if (not row or row["status"] == "proposed" or not attempt["store"]
            or row["_store"] != attempt["store"] or row["session"] != attempt["session"]
            or row["harness"] != attempt["harness"] or status not in ("blocked", "interrupted")
            or row.get("registration") in (status, "blocked")):
        return
    if status == "blocked":
        reason = ("O Grok bloqueou o registro da proposta. A avaliação ficou inconclusiva."
                  if pt else "Grok blocked the proposal. The review is inconclusive.")
    else:
        reason = ("O registro da proposta foi interrompido. A avaliação ficou inconclusiva."
                  if pt else "Proposal registration was interrupted. The review is inconclusive.")
    event = dict(event="review", ts=ts, skill_version=row["skill_version"], task=row["task"], skill=row["skill"], reviewer="local",
                 status="missing", registration=status, outcome="inconclusive", reason=reason, proposal="")
    facts = row["_observation"]
    finding = facts.get("finding")
    if finding and not facts.get("individual_status_unknown"):
        event["observed"] = {key: finding[key] for key in ("kind", "actual", "expected")}
    ledger.append(_checked_journal(), event)


def record_check(row: dict, ts: str, reason: str, proposal: str = "") -> dict:
    """Caller holds the queue lock. An unverified outcome remains missing for coverage."""
    event = dict(event="review", ts=ts, skill_version=row["skill_version"], task=row["task"], skill=row["skill"], reviewer="local",
                 status="proposed" if proposal else "missing", reason=reason, proposal=proposal)
    ledger.append(_checked_journal(),event)
    return event


def report(session: str = "", task: str = "", skill: str = "") -> dict:
    rows = list(reversed(_rows().values()))
    items = [
        {k:v for k,v in r.items() if not k.startswith("_")}
        for r in rows
        if (not session or r["session"] == session)
        and (not task or r["task"] == task)
        and (not skill or r["skill"] == skill)
    ]
    missing = sum(r["status"] == "missing" for r in items)
    return {
        "status": "no_data" if not items else "incomplete" if missing else "complete",
        "total": len(items),
        "reviewed": len(items) - missing,
        "missing": missing,
        "items": items,
    }


def render(result: dict, language: str) -> str:
    pt = language == "pt-BR"
    if not result["items"]:
        return (
            "Sem dados de uso. Não é possível confirmar a avaliação."
            if pt
            else "No usage data. Cannot confirm any assessment."
        )
    labels = (
        {
            "missing": "sem avaliação registrada",
            "no_change": "avaliada, sem melhoria sugerida",
            "proposed": "avaliada, com proposta",
        }
        if pt
        else {
            "missing": "no review recorded",
            "no_change": "reviewed, no change suggested",
            "proposed": "reviewed, proposal saved",
        }
    )
    title = "Avaliações registradas" if pt else "Recorded reviews"
    sources = {"read": "leitura", "invoke": "invocação", "declared": "uso declarado"} if pt else {}
    lines = [f"{title}  {result['reviewed']}/{result['total']}"]
    for r in result["items"]:
        lines.append(
            f"{r['used_at']}  {r['skill']}  ·  {labels[r['status']]}  ·  "
            f"{r['harness']} ({sources.get(r['via'], r['via'])})  ·  {r['task']}"
        )
        if "reason" in r:
            lines.append(
                f"  {r['reviewed_at']}  {r['reason']}  {r['proposal']}".rstrip()
            )
    return "\n".join(lines)
