"""Bounded, bilingual summaries. Suggestions are data, never votes or executable instructions."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import auto_apply
import edit_effectiveness
import outcome_review
import paths
import review_facts

_LABELS = {
    "when": ("trigger", "when", "gatilho", "quando"),
    "what": ("change", "proposal", "suggestion", "proposta", "alteração", "sugestão", "proposed change",
             "what changes", "mudança", "mudança proposta", "mudança sugerida", "alteração sugerida", "o que muda"),
    "why": ("issue", "problem", "gap", "lacuna", "why", "reason", "motivo", "why change", "problema", "por que mudar"),
    "benefit": ("benefit", "purpose", "impact", "how it helps", "benefício", "utilidade", "como ajuda", "impacto"),
    "proof": ("evidence", "proof", "observed result", "test result", "prova", "evidência", "prova concreta",
              "evidência e verificação", "resultado", "resultado observado", "evidência concreta",
              "problema observado", "concrete evidence", "observed problem"),
    "test": ("verification", "how to test", "como testar", "conferência", "verificação"),
    "ignore": ("recommendation", "recomendação", "risk", "risco", "objection", "objeção"),
}
_KEYS = {k: field for field, aliases in _LABELS.items() for k in aliases}
for _base in ("prova", "prova concreta", "evidência", "evidência concreta", "resultado", "problema observado"):
    for _suffix in ("desta sessão", "da sessão", "nesta sessão", "na sessão"):
        _KEYS[_base + " " + _suffix] = "proof"
for _base in ("evidence", "concrete evidence", "proof", "observed result", "observed problem"):
    for _suffix in ("in this session", "from this session", "this session"):
        _KEYS[_base + " " + _suffix] = "proof"
_KEYS.update({unicodedata.normalize("NFD", k).encode("ascii", "ignore").decode(): v for k, v in _KEYS.items()})
_NAMES = "|".join(map(re.escape, sorted(_KEYS, key=len, reverse=True)))
_MARK = r"(?:\*\*)?(?:[:?]|\.(?!\w)|\s+[–—-]\s+|$)(?:\*\*)?\s*"
_LABEL = re.compile(r"^(?:#{1,6}\s+|[-*]\s+)?(?:\*\*)?(" + _NAMES + ")" + _MARK + r"(.*)$", re.I)
_BREAK = re.compile(r"(?<=[.;!?])\s+(?=(?:\*\*)?(?:" + _NAMES + ")" + _MARK + ")", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_ACTION = re.compile(r"^(?:a mudan[çc]a|a proposta|a melhoria|a corre[çc][ãa]o|proponho|"
                     r"the change|the proposal|the fix|i propose)\s+(.+)", re.I)
# Agents often put the remedy in the title and use the body to describe the incident.
_INCIDENT = re.compile(
    r"^(?:(?:o|a|the) (?:script|programa|comando|agente|relatório|resultado|skill|saída|"
    r"program|command|agent|report|result|output)|atualmente|antes da mudança|currently|"
    r"before the change)\b", re.I)
_INSTRUCTION = re.compile(
    r"\b(?:deve(?:m|rá|rão)?|precisa(?:m)?|passa(?:m)? a|vai|irá|should|must|will|shall|needs? to)\b", re.I)


def _fields(text: str) -> dict:
    """Read common headings, inline labels and plain sentences. Ignore fenced code and advice."""
    items, field, fence = {}, "", ""
    for original in text[:16384].splitlines():
        line = original.strip()
        opening = re.match(r"(\x60{3,}|~{3,})", line)
        if opening:
            if not fence:
                fence, field = opening[1], ""
            elif line.startswith(fence) and line == opening[1]:
                fence = ""
            continue
        if fence or not line or original.startswith(("    ", "\t")) or line.startswith((">", "<")):
            continue
        for part in _BREAK.split(line):
            label = _LABEL.match(part)
            if label:
                field, part = _KEYS[label[1].lower()], label[2]
            elif part.startswith("#"):
                field = ""
                continue
            if field == "ignore" or not part:
                continue
            if field not in ("benefit", "what"):
                items.setdefault("report", []).append(part)
            if field:
                if field in ("when", "why", "proof"):
                    for sentence in _SENTENCE.split(part):
                        if change := _ACTION.match(sentence):
                            items.setdefault("what", [change[1]])
                            part = part.replace(sentence, "")
                items.setdefault(field, []).append(part)
                continue
            for sentence in _SENTENCE.split(part):
                if re.match(r"^(?:ao |quando |o gatilho |when |during |on )", sentence, re.IGNORECASE):
                    items.setdefault("when", [sentence])
                elif change := _ACTION.match(sentence):
                    items.setdefault("what", [change[1]])
                elif re.match(r"^(?:nesta sess[ãa]o|na rodada|in this session|no teste|o teste|"
                              r"na execu[çc][ãa]o|o ensaio|na pr[áa]tica|in the test|the test|in this run|the report)\b", sentence, re.IGNORECASE):
                    items.setdefault("proof", []).append(sentence)
                elif re.match(r"^(?:isso |com isso\b|assim\b|evita |ajuda |this |it |to avoid )", sentence, re.IGNORECASE):
                    items.setdefault("benefit", [sentence])
                elif not re.match(r"^(?:recomendo|recomenda[çc][ãa]o|recommendation|i recommend)\b", sentence, re.IGNORECASE):
                    items.setdefault("plain", [sentence])
                    items.setdefault("unlabelled", []).append(sentence)
    return {k: " ".join(values) for k, values in items.items()}


def short(value: str, limit: int = 165) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    if len(text) <= limit:
        return text
    return (text[:limit].rsplit(" ", 1)[0] or text[:limit]).rstrip("., ") + "…"


def _plain(value: str) -> str:
    text = re.sub(r"\x60[^\x60]*[=({\[][^\x60]*\x60", "", value).replace("\x60", "").replace("**", "")
    text = re.sub(r"\bdeduplicar(?=\s+\w)", "remover duplicatas de", text, flags=re.IGNORECASE)
    text = re.sub(r"\bdeduplicate\b", "remove duplicates from", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcodigo(s?)\b", r"código\1", text)
    text = short(text)
    return text[:1].upper() + text[1:]


def proof_result(proposal: dict, why: str = "") -> str:
    report = _fields(str(proposal.get("text", ""))).get("report", "")
    tested = proposal.get("change", {}).get("tested", "")
    return review_facts.test_result(". ".join((why, report, tested)))


def failed_proof(proposal: dict, why: str = "") -> bool:
    return proof_result(proposal, why) in ("failed", "inconclusive")


def describe(proposal: dict, pt: bool, why: str = "") -> dict:
    """Extract a change and its effect even when there is no saved review."""
    plan = proposal.get("change", {})
    case = plan.get("acceptance", {})
    if plan.get("mode") == "functional-test" or proposal.get("advice", {}).get("test_store"):
        skill = proposal.get("skill", "")
        return {
            "what": f"Criar um teste funcional para {skill}." if pt else f"Create a functional test for {skill}.",
            "benefit": ("Você poderá conferir o resultado da tarefa após cada atualização." if pt else
                        "You can check the task result after each update."),
        }
    if case.get("kind") == "routing" and "routing.json" in plan.get("files", {}) and case.get("preserve"):
        prompt, target = case["input"], case["expected"]
        other, keep = next(iter(case["preserve"].items()))
        return {
            "what": (f'Indicar {target} para pedidos como “{prompt}”.' if pt else
                     f'Suggest {target} for requests like “{prompt}”.'),
            "benefit": (f'Evita indicar a skill errada e preserva {keep} para “{other}”.' if pt else
                        f'Helps select the right skill while keeping {keep} for “{other}”.'),
            "proof": ("O caso inclui pedidos para corrigir e outros que devem manter a indicação atual." if pt else
                      "The case covers requests to fix and others that should keep the same suggestion."),
            "comparison": True,
        }
    fields = _fields(str(proposal.get("text", "")))
    title = str(proposal.get("title", "")).strip()
    fallback = ("A proposta pede uma alteração na skill." if pt else "The proposal requests a skill change.")
    plain = fields.get("plain", "")
    incident = _INCIDENT.match(plain) and not _INSTRUCTION.search(plain)
    choice = (fields.get("what") or (title if incident else "")
              or (plain if len(plain) < 180 else "") or title or plain)
    technical = r"[/{}=]|\.py\b|\.md\b"
    if title and re.search(technical, choice) and not re.search(technical, title):
        # Keep the exact edit in the details. A concise action fits above the decision buttons.
        if (not fields.get("what") and not _INSTRUCTION.search(choice)) or (
                len(choice) > 165 and 3 <= len(title.split()) and len(title) <= 100):
            choice = title
    proof = fields.get("proof") or plan.get("tested", "")
    if not fields.get("proof") and proof:
        fields["proof"] = proof
    if why and why not in fields.get("report", ""):
        fields["why"] = (fields.get("why", "") + " " + why).strip()
    facts = review_facts.assess(fields, proposal.get("advice", {}).get("observed_distinct"), pt)
    facts["effectiveness"] = edit_effectiveness.assess(proposal, fields, pt)
    concrete = bool(facts.get("comparison"))
    if concrete and not proof:
        proof = fields.get("when", "")
    if facts.get("why"):
        fields["why"] = facts["why"]
    benefit = fields.get("benefit", "")
    if not benefit and fields.get("why"):
        benefit = ("Ajuda a evitar este problema. " if pt else "Helps prevent this problem. ") + fields["why"]
    if not benefit and concrete:
        benefit = ("Veja o efeito no caso relatado. " if pt else "The reported example shows the effect. ") + proof
    return {"what": _plain(choice) or fallback, "proof": short(proof), "why": short(fields.get("why", "")),
            "benefit": _plain(benefit), "comparison": concrete, **facts}


def changed(proposal: dict) -> bool:
    """Compare only the files the kit bound to a pending edit. No links or commands."""
    if proposal.get("status") != "pending":
        return False
    plan, advice = proposal.get("change", {}), proposal.get("advice", {})
    base, store_id = plan.get("base"), plan.get("store")
    if not base and advice.get("test_base"):
        base, store_id = {"SKILL.md": advice["test_base"]}, advice.get("test_store")
    if not base and not advice.get("outcome_version"):
        return False
    try:
        store = paths.store_dir()
        if advice.get("outcome_version"):
            facts = {"version": advice["outcome_version"], "script_id": advice.get("outcome_script_id", "")}
            return (auto_apply._store_id(store) != advice.get("outcome_store")
                    or not auto_apply.NAME.fullmatch(proposal.get("skill", ""))
                    or not outcome_review.current(proposal["skill"], facts))
        if auto_apply._store_id(store) != store_id:
            return True
        folder = auto_apply._folder(store, proposal["skill"], proposal["kind"])
        for rel, expected in base.items():
            if not auto_apply.FILE.fullmatch(rel) or auto_apply.DEVICE.fullmatch(Path(rel).stem):
                return True
            data = auto_apply._snapshot(folder, rel)
            if (auto_apply.digest(data) if data is not None else None) != expected:
                return True
    except (ValueError, OSError, RuntimeError):
        return True
    return False
