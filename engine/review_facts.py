"""Local, bilingual evidence checks. These return advice only and never edit a skill."""
from __future__ import annotations

import json
import re
import unicodedata


def _normalize(value):
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold()) if not unicodedata.combining(c))


# A report about a failed edit is stronger than a later pass of the *original*.
_TEST = (r"\b(?:tests?|checks?|validation|testes?|validacao|ensaio|conferencia|copia|copy|"
         r"mudanca|correcao|alteracao|versao editada|edited version|edit|change|fix)\s+"
         r"(?:(?:[nd][ao] (?:copia|original|mudanca|correcao|alteracao|versao (?:original|editada))|"
         r"(?:of|on) the (?:original|change|edit|(?:edited )?copy))\s+)?"
         r"(?:(?:was|is|has|foi|ficou)\s+)?")
_RESULT = re.compile(
    _TEST + r"(failed|did not pass|unsuccessful|falhou|reprovad[oa]|nao passou|inconclusiv\w*|"
    r"passed|succeeded|passou|aprovad[oa])\b|"
    r"\b(?:(?:failed|inconclusive) (?:test|check)|falha no teste)\b")


def test_result(text: str) -> str:
    """A successful rerun of the edit can supersede a failure. Preserve report order."""
    result = ""
    edit_failed = False
    # A leading "On the original," qualifies the following result. A comma after
    # "passed on the original" can introduce a separate result for the edit.
    normalized = re.sub(r"(^|[.!?;,])\s*(on the|na|no) ((?:versao )?original),\s+",
                        r"\1 \2 \3 ", _normalize(text))
    for clause in re.split(r"[.!?;,]|\s+(?:and|e|but|mas|while|enquanto)\s+", normalized):
        if re.search(r"\boriginal\b", clause):
            continue
        edit = bool(re.search(r"\b(?:edited|edit|change|fix|correcao|mudanca|alteracao|editada)\b", clause))
        for event in _RESULT.finditer(clause):
            if edit_failed and not edit:
                continue
            if event[1] in ("passed", "succeeded", "passou", "aprovado", "aprovada"):
                result, edit_failed = "passed", False
            elif "inconclusiv" in event[0]:
                if result != "failed":
                    result = "inconclusive"
            else:
                result, edit_failed = "failed", edit
    return result


_VALUES = {word: str(i) for sequence in (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty",
    "zero um dois tres quatro cinco seis sete oito nove dez onze doze treze quatorze quinze dezesseis "
    "dezessete dezoito dezenove vinte",
) for i, word in enumerate(sequence.split())}
_VALUES.update(uma="1", duas="2", catorze="14", nenhum="0", nenhuma="0", cem="100", mil="1000")
_NUMBER = re.compile(r"(?<![\w/-])(?<!\d[.,])(?:[0-9]{1,9}|" + "|".join(_VALUES) + r")(?![\w/-]|[.,]\d)")
_UNIQUE = r"(?:distinct|unique|distint[oa]s?|unic[oa]s?|diferentes?)"
_COUNTED = (r"(?:codes?|keys?|values?|registrations?|bookings?|identifiers?|ids?|"
            r"codigos?|valores?|inscricoes|chaves?|identificadores?)")
_DISTINCT = re.compile(r"\s+(?:(?:of them |del[ae]s )?" + _UNIQUE + r"|"
                       + r"different " + _COUNTED + r"|"
                       + _COUNTED + r" (?:confirmad[oa]s |confirmed )?" + _UNIQUE + r")\b")
_OBSERVED = re.compile(
    r"\b(?:imprim(?:iu|e)|mostr(?:ou|a)|indic(?:ou|a)|devolv(?:eu|e)|marcou|registrou|trouxe|listou|"
    r"retorn(?:ou|a|ando)|contou|apresentou|informou|emitiu|gerou|produziu|entregou|exportou|saiu|"
    r"saida(?: veio| foi)?|resultado foi|result was|output|returned|printed|counted|reported|showed|listed|"
    r"displayed|generated|produced|exported|emitted|recorded|got|actual(?: result)?)\b")
_DIRECT = re.compile(r"\b(?:instead of|rather than|versus|em (?:vez|lugar) (?:de|d[oa]s?))\b")
_EXPECTED = re.compile(
    r"\b(?:expected|should (?:be|have)|according to|the rule|recalculated|correct result|deveriam?|"
    r"esperad[oa]s?|enquanto (?:o correto|a regra)|(?:o )?recalculo|quando (?:ha|o correto|o certo)|"
    r"pelo regulamento|(?:conforme|segundo|de acordo com) a (?:regra|norma)|pela (?:regra|norma)|"
    r"(?:regra|norma) (?:define|determina|exige|preve|pede))\b")
_CONDITIONAL = re.compile(r"\b(?:if|might|could|would|suppose|maybe|se|talvez|poderia|podem)\b|^caso\b")
_NEGATED = re.compile(r"\b(?:nao(?! (?:traz|trouxe)\b)|nunca|never|not|didn't|doesn't)\s+"
                      r"(?:\w+\s+)?(?:omit\w*|ger\w*|show\w*|print\w*|return\w*|display\w*|"
                      r"report\w*|generate\w*|" + _OBSERVED.pattern + r")\b")
_UNITS = {
    "ocupada": "occupied", "livre": "free", "disponivel": "free", "disponivei": "free",
    "available": "free", "inscricoe": "inscricao", "vaga": "seat", "booking": "seat",
    "itens": "item", "linha": "row", "line": "row",
}


def _measures(text):
    """Keep a unit with each total so reordered free seats cannot become occupied ones."""
    measures = {}
    for match in _NUMBER.finditer(text):
        before = text[max(0, match.start() - 50):match.start()]
        after = text[match.end():match.end() + 60]
        label = (re.search(r'([a-z]{3,})["”]?\s*[:=]\s*$', before)
                 or re.match(r"\s+(?:vagas? (?=ocupadas?\b))?([a-z]{2,})\b", after))
        unit = label[1].rstrip("s") if label else ""
        if unit in ("em", "de", "do", "da", "in", "of", "to", "or", "as", "is", "and", "com", "was", "are", "the", "instead", "expected", "versus", "quando", "enquanto"):
            unit = ""
        if _DISTINCT.match(after):
            unit = "distinct"
        measures[_UNITS.get(unit, unit)] = _VALUES.get(match[0], match[0])
    return measures


def _different(actual, expected, direct=False):
    observed, wanted = _measures(actual), _measures(expected)
    common = observed.keys() & wanted.keys()
    if common:
        return any(observed[key] != wanted[key] for key in common)
    if "distinct" in wanted:
        for unit in ("occupied", "seat", "registration", "inscricao", "code", "codigo", "item"):
            if unit in observed:
                return observed[unit] != wanted["distinct"]
    if direct and (observed.keys() | wanted.keys()) <= {"occupied", "seat"}:
        return bool(observed and wanted and set(observed.values()) != set(wanted.values()))
    if len(observed) == len(wanted) == 1 and ("" in observed or "" in wanted):
        return next(iter(observed.values())) != next(iter(wanted.values()))
    return False


def _comparison(sentences, distinct):
    actual, expected = [], []
    for sentence in sentences:
        if marker := _DIRECT.search(sentence):
            if _different(sentence[:marker.start()], sentence[marker.end():], direct=True):
                return True
        seen, rule = _OBSERVED.search(sentence), _EXPECTED.search(sentence)
        if seen:
            result = sentence[seen.end():]
            if rule and rule.start() > seen.end():
                expected.append(sentence[rule.end():])
                result = sentence[seen.end():rule.start()]
            elif rule and rule.start() < seen.start():
                expected.append(sentence[:seen.start()])
            actual.append(result)
            if count := re.search(r"\b(\d{1,6}) (?:of|de) (\d{1,6}) (?:required fields|campos obrigatorios)\b", result):
                if int(count[1]) < int(count[2]):
                    return True
        elif rule or "distinct" in _measures(sentence):
            expected.append(sentence)
    if len(actual) == 1 and any(_different(actual[0], target) for target in expected):
        return True
    if len(distinct) == 1:
        count = next(iter(distinct))
        for result in actual:
            totals = _measures(result)
            if "occupied" in totals and totals["occupied"] != count:
                return True
    return False


def _names(text):
    """Read just the enumeration, stopping before qualifiers such as 'on the form'."""
    match = re.match(r"\w+(?:(?:\s*,\s*(?:and )?|\s+(?:e|and) )\w+)*", text.lstrip(" :("))
    return set(re.findall(r"\w+", match[0])) - {"e", "and"} if match else set()


_REQUIRED = re.compile(
    r"\b(?:exige|obriga a informar|campos? (?:json )?obrigatorios?|requires?|"
    r"(?:required|mandatory) (?:json )?fields?)\b"
    r"(?:(?:[\s:]+)(?:os?|a|the|are|com|with|campos?|fields?|json|obrigatorios?|required|"
    r"(?:\d+|\w+) (?=campos?\b|fields?\b))\b)*")
_MISSING = re.compile(
    r"\b(?:sem|omitiu|omite|omitindo|nao (?:traz|trouxe|incluiu|imprimiu|retornou)|"
    r"omitted|omits|missing|without|did not include) (?:[oa] |the )?"
    r"(?:(?:campo |field )?(?:obrigatorio |required )?(?:field )?)(\w+)\b")


def _missing_field(sentences, action):
    """Require the same field in the contract, actual omission and proposed addition."""
    adding = (r"\b(?:inclu\w+|acrescent\w+|adicion\w+|preench\w+|imprimir|emit\w+|inser\w+|"
              r"retorn\w+|adds?|print|return|supply)\b")
    if not re.search(adding, action) or re.search(r"\b(?:nao|nunca|sem|not|never|don't|without)\s+" + adding, action):
        return ""
    required, missing, present = set(), set(), set()
    outputs = []
    for sentence in sentences:
        plain = re.sub(r'[`"“”*]', "", sentence)
        for match in _REQUIRED.finditer(plain):
            if not re.search(r"\b(?:nao|nunca|not|never|optional|opcional)\b", plain[:match.start()]):
                required.update(_names(plain[match.end():]))
        required.update(re.findall(r"\bcampo (\w+)(?:,? que [^;]{1,45}? declara| e) obrigatorio\b", plain))
        required.update(re.findall(r"\b(\w+) (?:field )?is (?:required|mandatory)\b", plain))
        if re.search(r"\b(?:deveria|esperad[oa]|should|expected|sem omitir)\b", plain):
            continue
        observed = _OBSERVED.search(sentence)
        if observed or re.search(r"\b(?:resultado|programa|script|boletim|omitiu|omitted|result|program)\b", plain):
            missing.update(_MISSING.findall(plain))
        if observed:
            rest = sentence[observed.end():].strip()
            if only := re.match(r"(?:somente|apenas|so|only) (.+)", rest):
                outputs.append(_names(only[1]))
            # Decode the outer value once. Never turn a nested or truncated object into a result.
            if start := re.search(r"[\[{]", rest):
                try:
                    value, _ = json.JSONDecoder().raw_decode(rest[start.start():start.start() + 4096])
                except (ValueError, RecursionError):
                    continue
                if isinstance(value, dict):
                    outputs.append(set(value))
    targets = set(re.findall(r"\b(?:campo|field) (\w+)\b", action))
    if re.search(r"\b(?:esses|estes) (?:\w+ )?campos obrigatorios\b", action):
        required.update(targets)
    if complete := re.search(r"\b(?:complet[oa],? com|complete,? with) (.+)", action):
        required.update(_names(complete[1]) if targets else set())
    for keys in outputs:
        if keys & required:
            present.update(keys)
            missing.update(required - keys)
    return min((required & missing & set(re.findall(r"\w+", action))) - present, default="")


def assess(fields: dict, observed_distinct, pt: bool) -> dict:
    """Match concrete outcomes and preventive benefits independently of the headings."""
    action = _normalize(fields.get("what", ""))
    report = " ".join(fields.get(key, "") for key in ("when", "why", "proof", "plain"))
    sentences = [s for s in re.split(r"(?<=[.;!?])\s+", _normalize(report))
                 if not _CONDITIONAL.search(s) and not _NEGATED.search(s)]
    distinct = {_VALUES.get(q[0], q[0]) for s in sentences for q in _NUMBER.finditer(s)
                if _DISTINCT.match(s[q.end():q.end() + 80])}
    recorded = str(observed_distinct)
    if re.fullmatch(r"[0-9]{1,9}", recorded) and len(distinct) > 1:
        return {"conflict": (
            f"Por enquanto, a proposta cita contagens diferentes. Confira qual corresponde aos {recorded} "
            "valores distintos da execução." if pt else
            f"For now, the proposal gives several counts. Check which one matches the {recorded} "
            "distinct values in this run."
        )}
    if re.fullmatch(r"[0-9]{1,9}", recorded) and len(distinct) == 1 and recorded not in distinct:
        claimed = next(iter(distinct))
        reason = (f"Por enquanto, a execução indica {recorded} valores distintos e a proposta cita {claimed}. "
                  "Confira o exemplo antes de decidir." if pt else
                  f"For now, the run shows {recorded} distinct values but the proposal reports {claimed}. "
                  "Check the example before deciding.")
        return {"conflict": reason}
    if not fields.get("when") or not action:
        return {}
    if field := _missing_field(sentences, action):
        why = (f"O campo obrigatório {field} ficou fora do resultado." if pt else
               f"The result omitted the required field {field}.")
        return {"comparison": True, "why": why, "reason": why}
    duplicates = r"\b(?:repeti\w+|duplic\w+|repeated)\b"
    examples = [s for s in sentences if re.search(duplicates, s)
                and not re.search(r"\b(?:nao|sem|nenhum[a]?|not|no|without|never)\b", s)]
    warning = r"\b(?:avis|alert|sinaliz|imprim|list|mostr|warn|show|flag)\w*\b"
    if (fields.get("benefit") and any(_NUMBER.search(s) for s in examples)
            and re.search(duplicates, action) and re.search(warning, action)):
        reason = ("O aviso permite conferir as repetições observadas antes da entrega." if pt else
                  "The warning lets you check the duplicate entries before delivery.")
        return {"comparison": True, "reason": reason, "why": reason}
    context = _normalize(fields.get("when", "") + " " + fields.get("why", ""))
    rows = r"\b(?:total de linhas|conta (?:cada linha|todas as linhas)|counts? (?:every|each|all) rows?)\b"
    if (re.search(rows, context)
            and re.search(r"\b(?:regra de unicidade|codigo unico|uniqueness rule|unique code)\b", context)
            and re.search(_UNIQUE, action)
            and any(re.search(r"\b(?:possuem|contem|ha|contains?|has|have) " + duplicates, s) for s in examples)):
        reason = ("A lista tem repetições. Contar cada código uma vez evita inflar o total." if pt else
                  "The list contains duplicates. Counting each code once prevents an inflated total.")
        return {"comparison": True, "reason": reason, "why": reason}
    if _comparison(sentences, distinct):
        return {"comparison": True, "reason": (
            "O resultado relatado difere do esperado. O teste da mudança deve confirmar a correção." if pt else
            "The reported result differs from the expected one. Testing the change should confirm the fix.")}
    return {}
