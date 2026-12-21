"""Check a specific change independently of the skill's general test registry.

The case belongs to the approved change. Only digests and verdicts enter the
receipt. Installation of a paragraph alone cannot prove an agent's behaviour.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import approval_continuity
import functional_cases
import functional_tests
import kit_io
import ledger
import paths
import routing_rules
import skill_match


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _body(raw):
    text = (raw or b"").decode("utf-8-sig")
    header = kit_io.FM_RE.match(text)
    text = text[header.end():] if header else text
    return re.sub(r"<!--.*?(?:-->|\Z)", "\n", text, flags=re.DOTALL)


def _mapping(raw):
    return {k: v for k, (v, _) in functional_cases._table(_body(raw)).items()}


def _ordered_steps(raw, case):
    """Do not assemble a procedure from unrelated headings or fenced examples."""
    position = 0
    fence = ""
    steps = [case["input"], *case["ordered"]]
    for line in _body(raw).splitlines():
        line = line.strip()
        if fence:
            if line.startswith(fence) and not line.strip(fence[0]):
                fence = ""
            continue
        opening = re.match(r"(`{3,}|~{3,})", line)
        if opening:
            fence = opening.group(1)
            continue
        if re.match(r"^#{1,6}\s", line) or line == steps[0].strip():
            position = 0
        if line == steps[position].strip():
            position += 1
            if position == len(steps):
                return True
    return False


def _literal(value):
    return isinstance(value, str) and value.strip() and value.isprintable() and len(value) <= 512


def _path(source):
    path = Path(source).expanduser()
    return path.parent.resolve(strict=True) / path.name


def from_json(source):
    raw = functional_tests._read(_path(source))
    if len(raw) > 16384:
        raise ValueError("acceptance case too large")
    case = ledger.loads(raw.decode("utf-8-sig"))
    if isinstance(case, dict) and _literal(case.get("input")):
        if (
            case.get("kind") == "decision"
            and set(case) == {"kind", "input", "expected"}
            and _literal(case["expected"])
        ):
            return case
        if (
            case.get("kind") == "steps"
            and set(case) == {"kind", "input", "ordered"}
            and isinstance(case["ordered"], list)
            and 2 <= len(case["ordered"]) <= 16
            and all(_literal(x) for x in case["ordered"])
        ):
            return case
        if (
            case.get("kind") == "routing"
            and set(case) - {"also"} == {"kind", "input", "expected", "preserve"}
            and _literal(case["expected"])
            and isinstance(case.get("also", []), list)
            and len(case.get("also", [])) <= 4
            and all(_literal(p) for p in case.get("also", []))
            and isinstance(case["preserve"], dict)
            and 1 <= len(case["preserve"]) <= 5
            and all(_literal(k) and _literal(v) for k, v in case["preserve"].items())
        ):
            prompts = [case["input"], *case.get("also", []), *case["preserve"]]
            if len(set(prompts)) == len(prompts):
                return case
    raise ValueError("expected a decision, ordered steps or routing case with a control")


def from_python(source, target, plan):
    if target and target not in plan["files"]:
        raise ValueError("the acceptance script must be part of this edit")
    raw = functional_tests._source(_path(source), paths.store_dir())
    return dict(functional_cases.prepare_python(raw, target), kind="isolated-python")


def _file_digest(files):
    return functional_cases.fingerprint({k: _digest(v) for k, v in files.items() if v is not None})


def validate_rule(plan, name, kind):
    """One reviewed rule, with both the inputs to change and those to preserve."""
    case = plan["acceptance"]
    if (name != "skill-match" or kind != "improve" or set(plan["files"]) != {"routing.json"}
            or case["kind"] != "routing"):
        raise ValueError("routing.json requires a separate skill-match improvement and a routing case")
    current = skill_match.installed_rules(paths.store_dir())
    proposed = routing_rules.parse(plan["files"]["routing.json"].encode())
    if proposed[:-1] != current or proposed[-1]["target"] != case["expected"]:
        raise ValueError("append one routing rule for the expected skill without replacing existing rules")


def _routes(case, files, name, stage, result, *, earlier=False):
    store = paths.store_dir()
    rules = (routing_rules.parse(files["routing.json"]) if "routing.json" in files
             else skill_match.installed_rules(store))
    verify_rule = "routing.json" in files and stage != "before"
    if stage == "candidate":
        index = skill_match._index(store, replace_name=name, document=files["SKILL.md"])
    prompts = [case["input"], *case.get("also", [])]
    observations = result.setdefault("routes", [])
    passed = True
    for i, prompt in enumerate([*prompts, *case["preserve"]]):
        control = prompt in case["preserve"]
        target = case["preserve"].get(prompt, case["expected"])
        if len(observations) == i:
            observations.append({"input_sha256": _digest(prompt.encode()), "expected": target, "control": control})
        hits = (skill_match.rank(prompt, index, 3, rules=rules) if stage == "candidate"
                else skill_match.query_index(prompt, store, 3))
        choices = skill_match.suggestions(hits)
        actual = choices[0] if choices else None
        source = next((h.get("intent", "lexical") for h in hits if h["name"] == actual), "none")
        observations[i][stage] = {"skill": actual, "source": source}
        if control and actual != target:
            raise ValueError("routing control failed")
        if actual != target:
            passed = False
        if verify_rule and not control and (source != "approved-rule" or
                                            (not earlier and routing_rules.pick(prompt, rules[-1:]) != target)):
            passed = False
    return passed


def automatic(plan, original):
    """Freeze expectations from the submitted edit, before showing it for approval."""
    files = plan["files"]
    if set(files) == {"SKILL.md"}:
        old = _mapping(original)
        new = _mapping(files["SKILL.md"].encode())
        changes = {k: v for k, v in new.items() if old.get(k) != v}
        if changes and not (old.keys() - new.keys()) and not (old and plan["mode"] == "append"):
            return {"kind": "decision", "pairs": changes}
    # The approved fragment can still be checked after another append in the same batch.
    return {"kind": "content", "edit_sha256": functional_cases.fingerprint(files)}


def _matches(case, files, name, plan):
    raw = files["SKILL.md"]
    kind = case["kind"]
    if kind == "decision":
        mapping = _mapping(raw)
        pairs = case.get("pairs") or {case["input"]: case["expected"]}
        return all(mapping.get(k) == v for k, v in pairs.items())
    if kind == "steps":
        return _ordered_steps(raw, case)
    if kind == "content":
        if plan["mode"] == "append" or approval_continuity.scoped(plan):
            return approval_continuity.retained(plan, raw)
        return all(files[k] == v.encode() for k, v in plan["files"].items())
    if kind != "isolated-python":
        raise ValueError("unknown acceptance case")
    rc = functional_cases.execute(case, raw, script=files.get(case["target"]), read=functional_tests._read)
    if rc not in (0, 1):
        raise ValueError("acceptance test could not run")
    return rc == 0


def preserved(case, plan, contents, folder, stage, snapshot):
    """Recheck a prior acceptance, including its controls, without claiming a new effect."""
    kind = case.get("kind")
    if kind in (None, "content"):
        return True  # The caller checks the exact reviewed fragment.
    files = dict(contents)
    target = "routing.json" if kind == "routing" and "routing.json" in plan["files"] else case.get("target")
    if target and target not in files:
        files[target] = snapshot(folder, target)
        if files[target] is None:
            return False
    if kind == "routing":
        return _routes(case, files, folder.name, stage, {}, earlier=True)
    if kind == "isolated-python":
        functional_cases.prove(case, files["SKILL.md"], files.get(target), functional_tests._read)
        return True
    return _matches(case, files, folder.name, plan)


def start(plan, before, candidate, attempt, name):
    case = plan.get("acceptance") or automatic(plan, before["SKILL.md"])
    result = {
        "kind": case["kind"],
        "case_sha256": functional_cases.fingerprint(case),
        "before_sha256": _file_digest(before),
        "candidate_sha256": _file_digest(candidate),
        "before": "not_run",
        "candidate": "not_run",
        "installed": "not_run",
    }
    attempt.update(stage="acceptance", acceptance=result)
    for stage, files in (("before", before), ("candidate", candidate)):
        if (
            stage == "before"
            and (files["SKILL.md"] is None or (case.get("target") and files.get(case["target"]) is None))
        ):
            result[stage] = "absent"
            continue
        result[stage] = "error"
        passed = (_routes(case, files, name, stage, result) if case["kind"] == "routing"
                  else _matches(case, files, name, plan))
        result[stage] = "passed" if passed else "failed"
    if result["candidate"] != "passed":
        raise ValueError("acceptance case failed on the candidate")
    return case


def finish(case, actual, attempt, name, plan):
    attempt["stage"] = "acceptance"
    result = attempt["acceptance"]
    result["installed"] = "error"
    result["installed_sha256"] = _file_digest(actual)
    if case["kind"] == "isolated-python":
        result["controls"] = functional_cases.prove(
            case, actual["SKILL.md"], actual.get(case["target"]), functional_tests._read
        )
        passed = True
    elif case["kind"] == "routing":
        passed = _routes(case, actual, name, "installed", result)
    else:
        passed = _matches(case, actual, name, plan)
    result["installed"] = "passed" if passed else "failed"
    if not passed or result["installed_sha256"] != result["candidate_sha256"]:
        raise ValueError("acceptance case failed on the installed edit")
    if case["kind"] == "routing":
        result["controls"] = {"preserved": len(case["preserve"])}
    attempt["checks"].append("approved content" if case["kind"] == "content" else "proposal acceptance")


def verified(report):
    result = report.get("acceptance") or {}
    controls = result.get("controls") or {}
    if result.get("kind") == "isolated-python" and controls != {"empty": "detected", "broken": "detected"}:
        return False
    if result.get("kind") == "routing" and not controls.get("preserved"):
        return False
    return (
        result.get("kind") in ("decision", "steps", "routing", "isolated-python")
        and result.get("before") == "failed"
        and result.get("candidate") == result.get("installed") == "passed"
        and bool(result.get("case_sha256") and result.get("before_sha256") and result.get("candidate_sha256"))
        and result["before_sha256"] != result["candidate_sha256"]
        and result["candidate_sha256"] == result.get("installed_sha256")
    )
