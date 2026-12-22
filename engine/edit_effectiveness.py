"""Check the scope of a proposed program fix. Never import or run the candidate."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import auto_apply
import paths
import review_facts

_PROGRAM = re.compile(r"\b(?:script|programa?|[\w-]+\.py)\b")
_FIX = re.compile(r"\b(?:fix(?:es|ed|ing)?|correct(?:s|ed|ing)?|repair|update|replace|change|"
                  r"corrig\w*|correcao|consert\w*|ajust\w*|alter\w*|substitu\w*|modific\w*|"
                  r"deduplic\w*|remove duplicates|remover duplicatas|passa a|now (?:counts|returns))\b")
_GUIDANCE = re.compile(r"\b(?:document\w*|clarify|remind\w*|manual\w*|warn\w*|explain|instructions?|"
                       r"orient\w*|lembr\w*|avis\w*|instru\w*|esclarec\w*|explic\w*|alert\w*|"
                       r"preventiv\w*|checklist)\b")
_ACTIONS = {
    "unique": re.compile(r"\b(?:deduplic\w*|(?:remove|eliminar?|remover?) (?:as )?(?:repeti\w*|duplic\w*)|"
                         r"(?:count|contar|conte|contabilizar)\b.{0,80}\b(?:once|unique|distinct|"
                         r"uma vez|unic\w*|distint\w*)|(?:corrigir|ajustar) (?:a )?contagem|"
                         r"(?:fix|correct) (?:the )?count\w*)\b"),
    "fields": re.compile(r"\b(?:add|include|return|emit|incluir|adicionar|retornar|emitir)\b.{0,72}"
                         r"\b(?:campo\w*|fields?|saida|output|json|obrigatori\w*|required)\b"),
}
_WORKAROUND = re.compile(
    r"\b(?:(?:nao (?:altera|modifica|muda)|sem (?:alterar|modificar|mudar)|"
    r"does not (?:change|modify)|without (?:changing|modifying)) "
    r"(?:(?:o|the) )?(?:programa?|script|codigo[ -]fonte|source code)|"
    r"(?:programa?|script) (?:permanece inalterado|continua igual|remains unchanged|stays the same))\b"
)


def _names(text):
    return set(re.findall(r"\b([\w-]+\.py)\b", text))


def linked_script(proposal, script):
    """Use the edited spelling only when the store identifies the same file."""
    plan = proposal.get("change", {})
    folder = paths.store_dir() / proposal["skill"]
    for rel in plan.get("files", {}):
        if (rel != script and rel.casefold() == script.casefold() and plan["base"].get(rel)
                and (folder / rel).samefile(folder / script)):
            return rel
    # A skill can run several programs. A specific fix to a different named
    # program must not inherit the count from the last observation.
    names = _names(proposal["title"][:320] + " " + proposal["text"][:1024])
    if len(names) == 1 and Path(script).name not in names:
        return ""
    return script


def _promises_fix(intent, issue):
    # "Fix the program and document it" makes two promises. A reminder to
    # check the result of the program makes neither a code nor a test claim.
    action = _ACTIONS.get(issue)
    for clause in re.split(r"[;!\n]|\.\s+|\b(?:and|e)\b", intent):
        if _GUIDANCE.search(clause) or re.search(r"\b(?:nao|nunca|never|not|without) (?:fix|correct|corrigir|alterar|change)\b", clause):
            continue
        if (_PROGRAM.search(clause) and _FIX.search(clause)) or (action and action.search(clause)):
            return True
    return False


def _same_program(proposal, rel):
    """Only inspect a bounded, matching original. Formatting and comments do not change the code."""
    plan = proposal["change"]
    new = plan["files"][rel].encode("utf-8")
    expected = plan.get("base", {}).get(rel)
    if auto_apply.digest(new) == expected:
        return True
    if not expected or len(new) > 32000 or auto_apply.DEVICE.fullmatch(Path(rel).stem):
        return None
    try:
        store = paths.store_dir()
        if auto_apply._store_id(store) != plan.get("store"):
            return None
        folder = auto_apply._folder(store, proposal["skill"], "improve")
        old = auto_apply._snapshot(folder, rel)
        if not old or auto_apply.digest(old) != expected or len(old) > 32000:
            return None
        return ast.dump(ast.parse(old.decode("utf-8-sig"))) == ast.dump(ast.parse(new.decode("utf-8-sig")))
    except (ValueError, SyntaxError, OSError, RuntimeError, OverflowError):
        return None


def assess(proposal: dict, fields: dict, pt: bool) -> dict:
    """Distinguish a proposed edit from a reported result and a future test."""
    plan = proposal.get("change", {})
    advice = proposal.get("advice", {})
    if (proposal.get("kind") != "improve" or proposal.get("status", "pending") != "pending"
            or plan.get("mode") == "functional-test" or advice.get("test_store")
            or plan.get("acceptance", {}).get("kind") == "routing"):
        return {}
    if not plan:
        return {"status": "idea", "message": (
            "A ideia ainda precisa de uma edição e de um teste." if pt else
            "No edit attached. The idea still needs implementation and testing.")}

    # The promise must concern a program. Mentioning a past failure in a
    # preventive instruction does not make that instruction a program fix.
    title = proposal.get("title", "")[:320]
    action = (fields.get("what") or fields.get("unlabelled", ""))[:1600]
    intent = review_facts._normalize(title + "\n" + action)
    observed = advice.get("observed_script_id")
    files = plan.get("files", {})
    scripts = [rel for rel in files if rel.startswith("scripts/") and auto_apply.FILE.fullmatch(rel)]
    case = plan.get("acceptance", {})
    tested = case.get("target") if case.get("kind") == "isolated-python" else None
    # The title can describe the desired total while the actual remedy is
    # an explicit manual check. Keep a separate promise to fix code visible.
    remedy = re.split(r"\b(?:limitacao|limitation):", review_facts._normalize(action))[0]
    manual = (_GUIDANCE.search(remedy) and re.search(r"\b(?:conferir|verificar|check|verify)\b", remedy)
              and not _promises_fix(review_facts._normalize(title) + "\n" + remedy, None))
    disclaimer = _WORKAROUND.search(review_facts._normalize(fields.get("report", "") + " " + intent))
    if not scripts and (manual or disclaimer):
        return {"status": "guidance", "message": (
            "A orientação muda a conferência. O programa continua igual." if pt else
            "The guidance changes how to check the result. The program stays the same.")}
    claim = _promises_fix(intent, advice.get("observed_issue"))
    names = _names(title + " " + action)
    if not (claim or (scripts and (observed or tested or names))):
        return {}
    if observed:
        targets = [rel for rel in scripts if auto_apply.digest(rel.encode()) == observed]
    elif len(names) == 1:
        targets = [rel for rel in scripts if Path(rel).name in names]
    elif tested in scripts:
        targets = [tested]
    elif scripts:
        return {"status": "unconfirmed", "message": (
            "Confira qual programa causou o problema e se a edição o altera." if pt else
            "Check which program caused the problem and whether the edit changes it.")}
    else:
        targets = []

    same = _same_program(proposal, targets[0]) if targets else True
    if same is None:
        return {"status": "unconfirmed", "message": (
            "Não foi possível comparar o código. Confira a edição com o mesmo exemplo." if pt else
            "The code could not be compared. Check the edit with the same example.")}
    if same:
        if not claim:
            return {}
        if files and all(name.endswith(".md") for name in files):
            message = ("Por enquanto, a edição só muda as instruções. O programa fica igual. "
                       "Inclua a correção no programa e repita o exemplo." if pt else
                       "For now, the edit only changes the instructions. The program stays the same. "
                       "Include the program fix and rerun the example.")
        else:
            message = ("Por enquanto, a edição deixa intacta a lógica do programa. "
                       "Mostre como ela resolve o problema repetindo o exemplo." if pt else
                       "For now, the edit leaves the program logic unchanged. "
                       "Repeat the example to show how the edit resolves the problem.")
        return {"status": "target_unchanged", "message": message}

    targeted = tested == targets[0]
    if targeted:
        message = ("A edição altera o programa e inclui um teste para ele. O resultado ainda precisa de confirmação."
                   if pt else "The edit changes the program and includes a test for it. The result is still unverified.")
    else:
        message = ("A edição altera o programa. Falta um teste anexado que confira o resultado dele."
                   if pt else "The edit changes the program. No test of its output is attached.")
    return {"status": "target_changed", "message": message, "targeted_test": targeted}
