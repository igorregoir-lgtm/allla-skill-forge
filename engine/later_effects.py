"""Read the two verified journals. No votes or queue writes from a report."""

from __future__ import annotations

import auto_apply
import effect_tracking as tracking
import ledger
import paths
import task_reviews


def events(store, skill=""):
    result = []
    uses = {}
    for row in ledger.read_bodies(task_reviews._checked_journal()):
        if skill and row["skill"] != skill:
            continue
        key = row["task"], row["skill"]
        review = row["event"] == "review"
        if not review:
            uses[key] = row
        use = uses.get(key, {})
        if use.get("store") != store:
            continue
        facts = use.get("observation", {}) if not review else {}
        outcome = (
            {}
            if facts.get("individual_status_unknown") or facts.get("failure")
            else facts.get("observed_effect", {})
        )
        result.append(
            dict(
                store=store,
                skill=row["skill"],
                task=row["task"],
                agent=use["harness"],
                session=use["session"],
                version=row.get("skill_version", ""),
                ts=use["ts"],
                outcome=outcome,
                review=review,
                assessment={"proposed": "suggested", "no_change": "no_change"}.get(
                    row.get("status"), "unknown"
                ),
            )
        )
    return result


def changes(learning, items, store, skill=""):
    result = []
    for item in items:
        name = item["skill"]
        change = item.get("change") or {}
        if (
            not item.get("applied")
            or item.get("kind") != "improve"
            or change.get("store") != store
            or change.get("mode") == "functional-test"
            or (skill and name != skill)
        ):
            continue
        app = item.get("application") or {}
        pair = app.get("observed_versions") or {}
        link = dict(
            skill=name,
            proposal=item["slug"],
            store=store,
            at=pair.get("at", item.get("applied_at")),
            before="",
            after="",
        )
        if pair and app.get("log_sha") and learning._skill_log_names(item["slug"], app["log_sha"])[0]:
            link.update(
                targets=tracking.targets(app.get("files", {})), before=pair["before"], after=pair["after"]
            )
        result.append(link)
    return result


def report(learning, skill="", items=None):
    if items is None:
        items, unreadable = learning._scan_proposals()
        states, _, problems = learning._ledger_view(start=False)
        if problems or unreadable or learning._queue_problems(items, unreadable, states):
            raise ValueError("Cannot verify application history")
    store = auto_apply._store_id(paths.store_dir())
    return tracking.compare(changes(learning, items, store, skill), events(store, skill))


def annotate(learning, items, row, suggestion, pt):
    try:
        store = row["_store"]
        links = changes(learning, items, store, row["skill"])
        if not links:
            return
        history = events(store, row["skill"])
        current = next(
            (
                e
                for e in reversed(history)
                if e["task"] == row["task"]
                and e["agent"] == row["harness"]
                and e["session"] == row["session"]
                and not e["review"]
            ),
            None,
        )
        if not current or current["version"] != tracking.snapshot(paths.store_dir() / row["skill"]):
            return
        match = tracking.follow_up(links, history, current)
        if match:
            note = tracking.note(match, pt)
            suggestion["advice"]["why"] += " " + note
            suggestion["text"] += " " + note
    except (ValueError, OSError, RuntimeError, ledger.LedgerError, TypeError, KeyError, AttributeError):
        return  # Missing history must not block an independently supported proposal.
