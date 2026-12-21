"""Bounded, bilingual summaries. Suggestions are data, never votes or executable instructions."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import auto_apply
import outcome_review
import paths

_LABELS = {
    "when": ("trigger", "when", "gatilho", "quando"),
    "what": ("change", "proposed change", "what changes", "mudança", "mudança proposta", "mudança sugerida",
             "alteração sugerida", "o que muda"),
    "why": ("issue", "problem", "why change", "problema", "por que mudar"),
    "benefit": ("benefit", "purpose", "impact", "how it helps", "benefício", "utilidade", "como ajuda", "impacto"),
    "proof": ("evidence", "proof", "observed result", "test result", "prova", "evidência", "prova concreta",
              "evidência e verificação", "prova na sessão", "prova nesta sessão", "resultado"),
    "ignore": ("recommendation", "recomendação", "risk", "risco", "objection", "objeção"),
}
_KEYS = {k: field for field, aliases in _LABELS.items() for k in aliases}
_KEYS.update({unicodedata.normalize("NFD", k).encode("ascii", "ignore").decode(): v for k, v in _KEYS.items()})
_NAMES = "|".join(map(re.escape, sorted(_KEYS, key=len, reverse=True)))
_LABEL = re.compile(r"^(?:#{1,6}\s+|[-*]\s+)?(?:\*\*)?(" + _NAMES +
                    r")(?:\*\*)?(?:[:?]|\.(?!\w)|\s+[–—-]\s+|$)(?:\*\*)?\s*(.*)$", re.IGNORECASE)
_BREAK = re.compile(r"(?<=[.;!?])\s+(?=(?:\*\*)?(?:" + _NAMES + r")(?:\*\*)?[:?])", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_COMPARE = re.compile(r"\b(?:instead of|rather than|expected|should have|should be|versus|"
                      r"em vez (?:de|d[oa]s?)|deveria|esperad[oa]s?|enquanto o correto|"
                      r"o rec[áa]lculo|quando (?:h[áa]|o correto)|pelo regulamento|pela regra)\b", re.IGNORECASE)
# Agents often put the remedy in the title and use the body to describe the incident.
_INCIDENT = re.compile(
    r"^(?:(?:o|a|the) (?:script|programa|comando|agente|relatório|resultado|skill|saída|"
    r"program|command|agent|report|result|output)|atualmente|antes da mudança|currently|"
    r"before the change)\b", re.I)
_INSTRUCTION = re.compile(
    r"\b(?:deve(?:m|rá|rão)?|precisa(?:m)?|passa(?:m)? a|vai|irá|should|must|will|shall|needs? to)\b", re.I)
_QUANTITY = re.compile(r"\b(?:\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|"
                       r"um|uma|dois|duas|tr[eê]s|quatro|cinco|seis|sete|oito|nove|dez)\b", re.IGNORECASE)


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
            if field:
                if part and field != "ignore":
                    items.setdefault(field, []).append(part)
                continue
            for sentence in _SENTENCE.split(part):
                if re.match(r"^(?:ao |quando |o gatilho |when |during |on )", sentence, re.IGNORECASE):
                    items.setdefault("when", [sentence])
                elif change := re.match(
                        r"^(?:a mudan[çc]a|a proposta|a melhoria|a corre[çc][ãa]o|proponho|"
                        r"the change|the proposal|the fix|i propose)\s+(.+)", sentence, re.IGNORECASE):
                    items.setdefault("what", [change[1]])
                elif re.match(r"^(?:no teste|o teste|na execu[çc][ãa]o|o ensaio|na pr[áa]tica|"
                              r"in the test|the test|in this run|the report)\b", sentence, re.IGNORECASE):
                    items.setdefault("proof", []).append(sentence)
                elif re.match(r"^(?:isso |com isso\b|assim\b|evita |ajuda |this |it |to avoid )", sentence, re.IGNORECASE):
                    items.setdefault("benefit", [sentence])
                elif not re.match(r"^(?:recomendo|recomenda[çc][ãa]o|recommendation|i recommend)\b", sentence, re.IGNORECASE):
                    items.setdefault("plain", [sentence])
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


_FAILED_TEST = re.compile(
    r"\b(?:(?:tests?|checks?|validation|testes?|valida[cç][aã]o|ensaio)\s+(?:(?:was|is|has|foi|ficou)\s+)?"
    r"(?:failed|inconclusive|unsuccessful|falhou|reprovad[oa]|n[aã]o passou|inconclusiv[oa])|"
    r"(?:failed|inconclusive) (?:test|check)|falha no teste)\b", re.I)


_PASSED_TEST = re.compile(
    r"\b(?:(?:test|check|validation) (?:has )?(?:passed|succeeded)|"
    r"(?:teste|ensaio|valida[cç][aã]o) (?:passou|foi aprovad[oa]))\b", re.I)


def failed_proof(proposal: dict, why: str = "") -> bool:
    evidence = _fields(str(proposal.get("text", ""))).get("proof", "")
    tested = proposal.get("change", {}).get("tested", "")
    # In a before/after report the original may fail while the proposed edit passes.
    report = " ".join((why, evidence, tested))
    failed = list(_FAILED_TEST.finditer(report))
    return bool(failed and not _PASSED_TEST.search(report, failed[-1].end()))


def describe(proposal: dict, pt: bool) -> dict:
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
    concrete = (len(fields.get("when", "")) >= 10 and len(fields.get("what", "")) >= 10
                and _COMPARE.search(proof) and len(set(_QUANTITY.findall(proof.casefold()))) >= 2)
    benefit = fields.get("benefit", "")
    if not benefit and fields.get("why"):
        benefit = ("Ajuda a evitar este problema. " if pt else "Helps prevent this problem. ") + fields["why"]
    if not benefit and concrete:
        benefit = ("Veja o efeito no caso relatado. " if pt else "The reported example shows the effect. ") + proof
    return {"what": _plain(choice) or fallback, "proof": short(proof), "why": short(fields.get("why", "")),
            "benefit": _plain(benefit), "comparison": bool(concrete)}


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
