"""Local, bounded checks on the result of one installed script. Never run skill code."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import unicodedata

import auto_apply
import paths

CONTRAST = re.compile(
    r"\b(?:i (?:had to |manually )?(?:fixed|corrected|adjusted|supplemented|recalculated)|"
    r"workaround|inconsistent|discrepancy|overcounted|corrigi|complementei|recalculei|"
    r"precisei (?:corrigir|ajustar|complementar)|divergiu|contraria|inconsistente|"
    r"(?:script|skill|comando) (?:failed|falhou|errou|ignorou|omitted|missed))\b",
    re.I,
)
SCRIPT = re.compile(r"scripts/[\w.-]{1,100}")
REF = re.compile(r"(?:\x60|\]\()([\w.-]+(?:/[\w.-]+)*\.md)(?:\x60|\))")
FIELDS = re.compile(
    r"^(?:required json fields|campos (?:json obrigatorios|obrigatorios (?:do |no )?json))"
    r"[ \t]*:[ \t]*([a-z0-9_,. \x60-]{1,300})$",
    re.M,
)
DUPLICATES_ALLOWED = re.compile(
    r"(?:allow|permit|admit|pode|may|can)\w*.{0,45}(?:duplic|repeat|repet)|"
    r"(?:duplic|repeat|repet)\w*.{0,45}(?:allowed|permitted|permitid|admitid|valid|legitim)"
)


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sources(skill, script):
    folder = paths.store_dir() / skill
    if (
        not auto_apply.NAME.fullmatch(skill)
        or not SCRIPT.fullmatch(script)
        or any(x.startswith(".") for x in script.split("/"))
    ):
        raise ValueError("Invalid script")

    def read(rel):
        raw = auto_apply._snapshot(folder, rel)
        if not raw or len(raw) > 128 * 1024:
            raise ValueError("Unavailable source")
        return raw.decode("utf-8-sig")

    doc = read("SKILL.md")
    rules = [doc]
    for ref in list(dict.fromkeys(REF.findall(doc)))[:6]:
        if any(part.startswith(".") for part in ref.split("/")) or ":" in ref:
            continue
        try:
            rules.append(read(ref))
        except (ValueError, OSError):
            continue
    code = read(script)
    return "\n".join(rules), code, _digest(json.dumps([script, code, *rules]))


def _measurements(text, task):
    # Compare labelled totals within one task. Keep neither labels nor literal values.
    seen = {}
    for line in text[:16384].splitlines()[:90]:
        line = line.replace("*", "").replace("\x60", "").strip(" -|")
        match = re.fullmatch(r"([^\W\d_][\w -]{1,48})\s*[:=|]\s*(-?\d{1,9}(?:[.,]\d{1,4})?)\s*%?\.?", line)
        if match:
            name, value = match.groups()
            key = _digest(task + name.strip().casefold())[:24]
            seen.setdefault(key, set()).add(_digest(key + value.replace(",", "."))[:24])
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def _limited_scope(statement):
    # A citation or a universal rule does not partition the records into groups.
    statement = re.sub(
        r"\b(?:n[oa]|em|in the) (?:regulamento|manual|documentacao|norma|specification)\b"
        r"|\bem tod[oa]s? [oa]s? (?:sistema|base|arquivo|conjunto|grupos|lotes|registros)\b"
        r"|\bn[oa] (?:sistema|base|arquivo|conjunto) inteir[oa]\b",
        "",
        statement,
    )
    return re.search(r"\b(?:per|within|by|for each|in|inside|only|por|em|n[oa]s?|numa?s?|"
                     r"(?:de|para|a) cada|dentro|apenas|somente)\b", statement)


def _duplicate_total(code, rules, text, *, measurements=None, script=""):
    """Match the printed list AND total to the same literal unique key in the rule."""
    if len(code) > 32000 or DUPLICATES_ALLOWED.search(rules):
        return None
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return None
    # Ignore nested functions and branches. Partial data flow is not proof.
    stmts = []
    for node in tree.body:
        stmts.extend(node.body if isinstance(node, ast.With) else [node])
    columns, lists, counts = {}, {}, {}
    for node in stmts:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            value = node.value
            if (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id == "sorted"
                and value.args
                and isinstance(value.args[0], ast.Name)
                and value.args[0].id == name
            ):
                continue
            columns.pop(name, None)
            lists.pop(name, None)
            counts.pop(name, None)
            if (
                isinstance(value, ast.ListComp)
                and isinstance(value.elt, ast.Subscript)
                and isinstance(value.elt.slice, ast.Constant)
            ):
                key = value.elt.slice.value
                if isinstance(key, str) and re.fullmatch(r"[a-zA-Z_][\w-]{1,48}", key):
                    columns[name] = _fold(key)
        if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
            continue
        call = node.value
        if not (isinstance(call.func, ast.Name) and call.func.id == "print"):
            continue
        if len(call.args) == 2 and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
            label = call.args[0].value.strip()
        elif len(call.args) == 1:
            label = ""
        else:
            continue
        arg = call.args[-1]
        # Only an output consistent with the declared count proves its result.
        distinct_count = (isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name)
                and arg.func.id == "len" and len(arg.args) == 1 and not arg.keywords
                and isinstance(arg.args[0], ast.Call) and isinstance(arg.args[0].func, ast.Name)
                and arg.args[0].func.id == "set" and not arg.args[0].keywords
                and len(arg.args[0].args) == 1 and isinstance(arg.args[0].args[0], ast.Name))
        if distinct_count:
            arg = ast.Call(func=arg.func, args=arg.args[0].args, keywords=[])
        if not (isinstance(arg, ast.Call) and len(arg.args) == 1 and isinstance(arg.args[0], ast.Name)):
            continue
        name = arg.args[0].id
        if label and isinstance(arg.func, ast.Name) and arg.func.id == "len":
            counts[name] = label, distinct_count
        elif (
            isinstance(arg.func, ast.Attribute)
            and arg.func.attr == "join"
            and isinstance(arg.func.value, ast.Constant)
            and isinstance(arg.func.value.value, str)
            and arg.func.value.value.strip() in (",", ";", "|")
        ):
            lists[name] = (label, arg.func.value.value)

    def field(label):
        values = [line[len(label) :].strip() for line in text.splitlines() if line.startswith(label)]
        return values[0] if len(values) == 1 else ""

    for name in sorted(set(lists) & set(counts) & set(columns)):
        key = re.escape(columns[name])
        pattern = (
            r"\b" + key + r"\s+(?:(?:e|deve ser|is|must be)\s+)?(?:(?:o|a|the)\s+)?"
            r"(?:(?:chave|identificador|id)\s+)?(?:unic[oa]|unique)\b"
        )
        # A key unique within a batch can repeat legitimately across the printed list.
        statements = [line for line in re.split(r"[.?!;\n]", rules) if re.search(pattern, line)]
        if not statements or any(_limited_scope(line) for line in statements):
            continue
        label, sep = lists[name]
        count_label, distinct_count = counts[name]
        if label:
            values = field(label).split(sep)
        else:
            candidates = [line.strip() for line in text.splitlines() if sep in line]
            if len(candidates) != 1:
                continue
            values = candidates[0].split(sep)
        if not all(re.fullmatch(r"[\w.@/-]{1,90}", v) for v in values):
            continue
        if (
            1 < len(values) <= 512
            and len(set(values)) < len(values)
            and field(count_label) == str(len(set(values)) if distinct_count else len(values))
        ):
            if measurements is not None:
                import effect_tracking

                measurements["observed_effect"] = effect_tracking.measure(
                    "unique", script, columns[name], distinct_count
                )
            if distinct_count:
                continue
            return {"kind": "unique", "actual": len(values), "expected": len(set(values))}
    return None


def _missing_fields(rules, text):
    # Only a complete JSON object and an explicit list. No inference from a prose example.
    matches = FIELDS.findall(rules)
    if len(matches) != 1:
        return None
    fields = [s.strip(" .\x60") for s in matches[0].split(",")]
    if not all(re.fullmatch(r"[a-z_][a-z0-9_-]*", s) for s in fields):
        return None
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if isinstance(doc, dict):
        missing = set(fields) - {key.casefold() for key in doc}
        if missing:
            return {"kind": "fields", "actual": len(set(fields)) - len(missing), "expected": len(set(fields))}
    return None


def observe(task, skill, event):
    text = event.get("output") or ""
    if not isinstance(text, str) or len(text) > 16384:
        text = ""
    facts = {"measures": _measurements(text, task)}
    if event.get("individual_status_unknown"):
        facts["individual_status_unknown"] = True
    if event.get("code") not in (None, 0, "0") or re.search(
        r"(?im)^\s*(?:traceback \(|error:|erro:|exception:|assertionerror|failed:)", text
    ):
        facts["failure"] = True
        return facts
    if not text.strip():
        return facts
    try:
        script = event["script"]
        rules, code, version = _sources(skill, script)
        rules = _fold(rules).replace("\r\n", "\n")
        import effect_tracking

        eligible = not facts.get("individual_status_unknown") and event.get("code") in (0, "0")
        outcome = effect_tracking.fields(rules, text, script) if eligible else {}
        if outcome:
            facts["observed_effect"] = outcome
        finding = _missing_fields(rules, text)
        if not finding and script.endswith(".py"):
            finding = _duplicate_total(code, rules, text, measurements=facts if eligible else None, script=script)
        if finding:
            facts.update(finding=finding, script_id=_digest(script), version=version)
            if finding["kind"] == "unique" and not facts.get("individual_status_unknown"):
                facts.update(observed_items=finding["actual"], observed_distinct=finding["expected"])
    except (OSError, ValueError, RuntimeError, RecursionError):
        pass
    return facts


def current(skill, facts):
    return bool(current_script(skill, facts))


def current_script(skill, facts):
    # The observation never stores file names or the user's command.
    try:
        folder = paths.store_dir() / skill
        if not auto_apply._regular(folder, directory=True) or not auto_apply._regular(
            folder / "scripts", directory=True
        ):
            return ""
        for path in (folder / "scripts").iterdir():
            script = "scripts/" + path.name
            if _digest(script) == facts["script_id"]:
                return script if _sources(skill, script)[2] == facts["version"] else ""
    except (OSError, ValueError, RuntimeError):
        pass
    return ""


def inconsistent(row, response, single):
    facts = row.get("_observation", {})
    if facts.get("failure") or CONTRAST.search(row.get("reason", "")):
        return True
    if not isinstance(response, str):
        return False
    if single or re.search(r"(?<![\w-])" + re.escape(row["skill"]) + r"(?![\w-])", response[:16000]):
        if CONTRAST.search(response[:16000]):
            return True
    if single and facts.get("measures"):
        final = _measurements(response, row["task"])
        return any(k in final and final[k] != v for k, v in facts["measures"].items())
    return False


def suggestion(row, store, language):
    """A suggestion for human review. Never turn an analysis of code into executable code."""
    facts = row["_observation"]
    finding = facts["finding"]
    actual, expected = finding["actual"], finding["expected"]
    pt = language == "pt-BR"
    if finding["kind"] == "unique":
        if pt:
            title = "Contar cada código uma única vez"
            why = f"A regra exige uma chave única. O programa contou {actual} registros, mas havia {expected} códigos distintos."
            text = "Agrupe os registros pela chave indicada na regra antes de contar. Preserve os registros com códigos diferentes."
            benefit = "Uma ficha repetida deixa de aumentar o total apresentado."
            risk = "Itens parecidos com códigos diferentes ainda devem contar separadamente."
        else:
            title = "Count each unique identifier once"
            why = f"The rule requires a unique key. The program counted {actual} records for {expected} distinct identifiers."
            text = "Group records by the documented key before counting. Keep records with different identifiers separate."
            benefit = "A repeated record will no longer inflate the reported total."
            risk = "Similar items with different identifiers must still count separately."
    elif pt:
        title = "Incluir todos os campos obrigatórios no resultado"
        why = f"O resultado continha {actual} dos {expected} campos que a instrução exige."
        text = "Confira os campos obrigatórios antes de entregar o resultado e indique quando faltar um dado."
        benefit = "Quem recebe os dados consegue identificar uma entrega incompleta antes de usá-la."
        risk = "Um campo opcional pode ficar ausente. Nunca invente um valor."
    else:
        title = "Include every required field in the result"
        why = f"The result contained {actual} of the {expected} fields required by the instructions."
        text = "Check the required fields before returning the result and report missing data."
        benefit = "People can catch incomplete records before using them."
        risk = "Optional fields may be absent. Never invent a value."
    reason = (
        "A execução mostrou a diferença prevista pela regra. A correção ainda precisa ser preparada e testada."
        if pt
        else "The run shows a concrete gap against the rule. The fix still needs to be prepared and tested."
    )
    return {
        "kind": "improve",
        "skill": row["skill"],
        "title": title,
        "text": text,
        "advice": {
            "source": "local",
            "why": why,
            "benefit": benefit,
            "objection": risk,
            "reason": reason,
            "language": language,
            "recommendation": "approve",
            "mentions": [],
            "outcome_script_id": facts["script_id"],
            "outcome_store": store,
            "outcome_version": facts["version"],
            "outcome_kind": finding["kind"],
        },
    }
