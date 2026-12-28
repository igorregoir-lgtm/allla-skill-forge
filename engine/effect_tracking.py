"""Pure comparison of recorded observations. No votes, installations or model calls."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections import defaultdict
from datetime import datetime
from pathlib import Path

VERSION = re.compile(r"[a-f0-9]{64}")
FIELDS = re.compile(
    r"^(?:required json fields|campos (?:json obrigatorios|obrigatorios (?:do |no )?json))"
    r"[ \t]*:[ \t]*([a-z0-9_,. `-]{1,300})$",
    re.M,
)


def snapshot(folder):
    """Same digest as the allla installer. Never follow links or read special files."""

    def fail(exc):
        raise exc

    try:
        if (
            not folder
            or folder.is_symlink()
            or getattr(folder.lstat(), "st_file_attributes", 0) & 1024
            or not (folder / "SKILL.md").is_file()
        ):
            return ""
        hashes = {}
        remaining = 32 * 1024 * 1024
        for base, dirs, files in os.walk(folder, onerror=fail):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
            for name in dirs + files:
                if name.startswith(".") or name.endswith(".pyc"):
                    continue
                path = Path(base) / name
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                    return ""
                if name in dirs:
                    continue
                if not stat.S_ISREG(info.st_mode) or info.st_size > remaining or len(hashes) >= 4096:
                    return ""
                remaining -= info.st_size
                with path.open("rb") as stream:
                    raw = stream.read(info.st_size + 1)
                if len(raw) != info.st_size:
                    return ""
                hashes[path.relative_to(folder)] = (info.st_mode & 0o777, hashlib.sha256(raw).digest())
        result = hashlib.sha256()
        for name, (mode, digest) in sorted(hashes.items()):
            result.update(os.fsencode(name) + b"\0" + mode.to_bytes(2, "big") + digest)
        return result.hexdigest() if Path("SKILL.md") in hashes else ""
    except (OSError, ValueError, RuntimeError, OverflowError):
        return ""


def targets(files):
    # Restrict attribution to programs actually changed in the installed receipt.
    return {
        hashlib.sha256(Path(name).as_posix().encode()).hexdigest()
        for name in files
        if Path(name).parent in (Path("."), Path("scripts"))
    }


def measure(kind, script, rule, passed):
    # Neither the content of a rule nor the output or command leaves the observer.
    # Bare script identifiers from old adapters refer to the default scripts directory.
    program = Path(script).as_posix() if "/" in script else "scripts/" + script
    signature = json.dumps([kind, program, rule], sort_keys=True)
    return dict(
        kind=kind,
        program=hashlib.sha256(program.encode()).hexdigest(),
        case=hashlib.sha256(signature.encode()).hexdigest(),
        passed=passed,
    )


def fields(rules, output, script):
    matches = FIELDS.findall(rules)
    if len(matches) != 1 or not isinstance(output, str) or len(output) > 16384:
        return {}
    keys = sorted(set(s.strip(" .`") for s in matches[0].split(",")))
    if not all(re.fullmatch("[a-z_][a-z0-9_-]*", key) for key in keys):
        return {}

    def reject(_):
        raise ValueError()

    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError()
        return data

    try:
        obj = json.loads(output, parse_constant=reject, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(obj, dict):
        return {}
    return measure("fields", script, keys, set(keys).issubset(k.casefold() for k in obj))


def _stamp(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError, TypeError, OSError, OverflowError):
        return None


def _id(event):
    return event.get("agent"), event.get("session"), event.get("task")


def _evidence(event):
    evidence = event.get("outcome") or {}
    if (
        isinstance(evidence, dict)
        and type(evidence.get("passed")) is bool
        and evidence.get("kind") in ("fields", "unique")
        and VERSION.fullmatch(str(evidence.get("case", "")))
    ):
        return evidence
    return {}


def _summary(rows):
    return [sum(not passed for passed in rows.values()), len(rows)]


def _status(before, after):
    if not before[0]:
        return "no_evidence"
    if after[0]:
        return "partial" if after[0] * before[1] < before[0] * after[1] else "recurring"
    # A descriptive minimum for a positive signal only. Never gates a proposal.
    return "improved" if after[1] >= 3 else "observing"


def _windows(links, events):
    groups = defaultdict(list)
    for event in events:
        if event.get("test") or not all(isinstance(value, str) and value for value in _id(event)):
            continue
        stamp = _stamp(event.get("ts"))
        if stamp is not None:
            groups[event.get("store"), event.get("skill")].append((stamp, event))
    timeline = defaultdict(list)
    for link in links:
        stamp = _stamp(link.get("at"))
        if stamp is not None and link.get("store") and link.get("skill"):
            timeline[link["store"], link["skill"]].append((stamp, link))
    for group, changes in timeline.items():
        changes.sort(key=lambda pair: pair[0])
        for i, (stamp, link) in enumerate(changes):
            low = changes[i - 1][0] if i else float("-inf")
            high = changes[i + 1][0] if i + 1 < len(changes) else float("inf")
            valid = (
                low < stamp < high
                and link.get("before") != link.get("after")
                and all(VERSION.fullmatch(str(link.get(k, ""))) for k in ("before", "after"))
            )
            cases = defaultdict(lambda: ({}, {}))
            exposure = [set(), set()]
            legacy = set()
            reviews = defaultdict(lambda: ({}, {}))
            for time, event in groups[group]:
                if not low < time < high or time == stamp:
                    continue
                key = _id(event)
                side = int(time > stamp)
                if not event.get("version"):
                    legacy.add(key)
                    continue
                if not valid or event.get("version") != link["after" if side else "before"]:
                    continue
                exposure[side].add(key)
                if event.get("review"):
                    reviews[key[0]][side][key] = event.get("assessment", "unknown")
                evidence = _evidence(event)
                if evidence and ("targets" not in link or evidence.get("program") in link["targets"]):
                    target = cases[key[0], evidence["kind"], evidence["case"]][side]
                    target[key] = target.get(key, True) and evidence["passed"]
            # Never treat a second run of the original task as a later task.
            for side in (cases, reviews):
                for before, after in side.values():
                    for key in exposure[0].intersection(after):
                        del after[key]
            exposure[1].difference_update(exposure[0])
            counters = {}
            for agent, sides in reviews.items():
                counters[agent] = []
                for side in sides:
                    counts = {"suggested": 0, "no_change": 0, "unknown": 0}
                    for value in side.values():
                        counts[value if value in counts else "unknown"] += 1
                    counters[agent].append(counts)
            yield link, cases, [len(x) for x in exposure], len(legacy), counters


def compare(links, events):
    """Only the same rule, script, store, agent and adjacent installed versions qualify."""
    items = []
    for link, cases, exposure, legacy, counters in _windows(links, events):
        base = dict(
            skill=link["skill"],
            proposal=link["proposal"],
            at=link["at"],
            versions=[link.get("before", ""), link.get("after", "")],
            tasks=exposure,
            unversioned=legacy,
            reviews=counters,
        )
        for (agent, kind, case), (prior, later) in cases.items():
            before, after = _summary(prior), _summary(later)
            if before[0]:
                items.append(
                    dict(
                        base,
                        agent=agent,
                        kind=kind,
                        case=case,
                        before=before,
                        after=after,
                        status=_status(before, after),
                    )
                )
        if not any(_summary(prior)[0] for prior, _ in cases.values()):
            items.append(dict(base, before=[0, 0], after=[0, 0], status="no_evidence"))
    return dict(
        items=sorted(items, key=lambda r: _stamp(r["at"]), reverse=True),
        unversioned_reviews=sum(bool(e.get("review") and not e.get("version") and not e.get("test")) for e in events),
    )


def follow_up(links, events, current):
    """Decorate an independently verified finding. Never propose just because of a low score."""
    ev = _evidence(current)
    if ev.get("passed") is not False:
        return None
    if not current.get("version") or current.get("test"):
        return None
    for link, cases, _, _, _ in _windows(links, events):
        if (link["skill"], link["store"], link["after"]) != (
            current["skill"],
            current["store"],
            current["version"],
        ):
            continue
        before, after = cases.get((current["agent"], ev["kind"], ev["case"]), ({}, {}))
        if _summary(before)[0] and after.get(_id(current)) is False:
            return dict(proposal=link["proposal"], before=_summary(before), after=_summary(after))
    return None


def note(match, pt=True):
    a, b = match["before"]
    x, y = match["after"]
    if pt:
        return (
            f"Complemento de {match['proposal']}. A mesma regra voltou a falhar. "
            f"Antes, falhou em {a} de {b} tarefas comparáveis. Depois, em {x} de {y}. "
            "Cubra o novo caso no teste e preserve os que já funcionam."
        )
    return (
        f"Follow-up to {match['proposal']}. The same check failed again. "
        f"It failed in {a} of {b} comparable tasks before the change and {x} of {y} after it. "
        "Test the new case and preserve the cases that already work."
    )
