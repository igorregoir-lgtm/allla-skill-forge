"""Render standalone HTML. No external resources, scripts, raw telemetry or proposal bodies."""
from __future__ import annotations

import base64
import hashlib
import html
from datetime import datetime

CSS = """
:root{--ink:#0e1f30;--muted:#394f67;--paper:#fff;--soft:#f4f6f8;--line:#d8dde3;--primary:#1e3a5f;--link:#135082;--deep:#14283d}
@media(prefers-color-scheme:dark){:root{--ink:#edf3f9;--muted:#c1d1e0;--paper:#16283c;--soft:#0c1b2c;--line:#38526b;--link:#92d6ff;--primary:#b4e3fa}}
*{box-sizing:border-box}
body{margin:0;background:var(--soft);color:var(--ink);font:17px/1.55 system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:1040px;margin:auto;padding:32px 24px}
header{background:var(--deep);color:#fff;padding:30px 32px 68px;border-radius:19px}
header small{color:#cde6fa;font-size:14px;font-weight:700;letter-spacing:.1em}
header small:before{content:"";display:inline-block;width:.65em;height:.65em;background:#14b8a6;border-radius:50%;margin-right:.6em}
h1{font-size:clamp(29px,5vw,46px);line-height:1.15;letter-spacing:-.035em;margin:14px 0 10px}
h2{font-size:23px;line-height:1.3;color:var(--primary);margin:0 0 12px}
h3{font-size:18px;margin:16px 0 6px}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:-44px 18px 18px;border:1px solid var(--line);border-radius:14px;background:var(--paper)}
article{display:flex;flex-direction:column;justify-content:space-between;padding:18px;color:var(--muted)}
article b{font-size:38px;line-height:1.3;font-variant-numeric:tabular-nums;color:var(--primary)}
article+article{border-left:1px solid var(--line)}
section{background:var(--paper);padding:24px 28px;border:1px solid var(--line);border-radius:14px;margin:14px 0}
.focus{border-left:5px solid #14b8a6}
.focus h2{font-size:19px;margin:0 0 4px}
p,ul{margin:8px 0}
ul{padding-left:22px}
a{color:var(--link);text-underline-offset:.22em}
a:focus-visible{outline:3px solid var(--link);outline-offset:3px}
.proposals{padding:0;list-style:none}
.proposals a{display:flex;align-items:center;min-height:48px;border-bottom:1px solid var(--line);padding:8px 0}
.proposals a:after{content:"↗";margin-left:auto;padding-left:12px}
table{border-collapse:collapse;width:100%;table-layout:fixed;margin-top:12px}
td,th{border-bottom:1px solid var(--line);padding:10px 8px;text-align:right;font-variant-numeric:tabular-nums}
td:first-child,th:first-child{text-align:left;width:48%}
td:nth-child(2){font-weight:700}
th{background:var(--soft)}
footer{padding:14px 0;font-size:15px;color:var(--muted)}
@media(max-width:800px){.grid{grid-template-columns:1fr 1fr;margin:-28px 8px 12px}
article:nth-child(odd){border-left:none}article:nth-child(n+3){border-top:1px solid var(--line)}
main{padding:12px}article,section{padding:14px}header{padding:18px 18px 46px}td,th{padding:8px 4px}body{font-size:16px}}
@media(max-width:400px){main{padding:8px}section{padding:12px}article{padding:10px}th{font-size:14px}th:first-child,td:first-child{width:44%}}
@media print{:root{--ink:#0e1f30;--muted:#394f67;--primary:#1e3a5f;--paper:white;--soft:white;--link:#14283d;--line:#d8dde3}
header,header small{background:white;color:#14283d}main{padding:0}a{color:inherit}tr,article,li{break-inside:avoid}h2,h3{break-after:avoid}}
"""


def esc(text):
    return html.escape(str(text), quote=True)


def diagnostic(text, pt):
    # Translate the stock checker's messages while keeping paths and identifiers verbatim.
    labels = {
        "directory name must match [a-z0-9-]": "use letras minúsculas, números e hífens na pasta",
        "missing SKILL.md": "falta o arquivo SKILL.md",
        "unreadable SKILL.md": "não foi possível ler SKILL.md",
        "missing YAML frontmatter": "falta o cabeçalho YAML",
        "frontmatter name mismatch": "o nome no cabeçalho difere da pasta",
        "missing description": "falta a descrição",
        "description too short": "descrição curta demais",
        " chars < 40": " caracteres, mínimo de 40",
        "unsafe relative script reference": "referência insegura a script",
        "missing bundled script": "falta o script",
        "lacks +x permission": "sem permissão de execução",
        "invokes '": "chama '",
        "but binary is not on PATH": "mas o comando não está no PATH",
    } if pt else {
        "sem frontmatter YAML": "missing YAML frontmatter",
        "sem description (nao dispara por descoberta)": "missing description for discovery",
        "sem bit de execucao": "missing execute permission",
        "symlink quebrado": "broken symlink",
        "script ausente": "missing script",
        "a skill dispara e falha no meio": "the skill may fail during execution",
        "frontmatter diz name=": "frontmatter specifies name=",
        "invoca '": "invokes '",
        "e o binario nao esta no PATH": "but the binary is not on PATH",
        "instale ou a skill falha no meio": "install it before running this skill",
        "description com ": "description has ",
        "chars — curta demais para disparar": "characters, too short for discovery",
    }
    name, sep, detail = text.partition(": ")
    if not sep or name == "symlink quebrado":
        name, sep, detail = "", "", text
    for key, value in labels.items():
        detail = detail.replace(key, value)
    return name + sep + detail


def render(language, data, last, errors, warnings, locations, activity, limit):
    pt = language == "pt-BR"

    def tr(en, br):
        return br if pt else en

    def date(stamp):
        return datetime.fromisoformat(stamp).strftime(tr("%Y-%m-%d %H:%M", "%d/%m/%Y às %Hh%M"))

    def metric(label, value):
        return f"<article><span>{esc(label)}</span><b>{esc(value)}</b></article>"

    def group(label, names):
        values = "".join(f"<li>{esc(n)}</li>" for n in sorted(names))
        return f"<h3>{esc(label)} · {len(names)}</h3>" + (f"<ul>{values}</ul>" if values else "")

    def links(label, entries):
        rows = "".join(f'<li><a href="{esc(uri)}">{esc(name or tr("New skill", "Nova skill"))}</a></li>'
                       for name, uri in sorted(entries))
        return f'<h3>{label} · {len(entries)}</h3>' + (f'<ul class="proposals">{rows}</ul>' if rows else "")

    def table(headings, rows):
        head = "".join(f"<th>{esc(label)}</th>" for label in headings)
        body = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in rows)
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    items = data["items"]
    recent, prior = activity["usage"] or ({}, {})
    ranking = sorted((n for n in items if recent.get(n)), key=lambda n: (-recent[n], n))
    long_files = sorted((n for n in items if (items[n]["lines"] or 0) >= limit),
                        key=lambda n: (-recent.get(n, 0), -items[n]["lines"], n))
    queue = activity["queue"]
    cards = (metric(tr("Skills checked", "Skills verificadas"), len(items)) +
             metric(tr("Technical errors", "Erros técnicos"), len(errors)) +
             metric(tr("Long skills", "Skills longas"), len(long_files)) +
             metric(tr("Pending proposals", "Propostas pendentes"), len(queue["pending"]) if queue and not activity["invalid"] else "—"))

    if errors or warnings or locations:
        focus = tr("Review the technical findings and scan coverage first.",
                   "Confira primeiro os problemas técnicos e a cobertura da verificação.")
    elif activity["unavailable"] or activity["invalid"]:
        focus = tr("Proposal records are unavailable or incomplete. Check the selected source.",
                   "Faltam registros de propostas. Confira a fonte selecionada.")
    elif activity["damaged"]:
        focus = tr("Check the proposal history before deciding.", "Confira o histórico antes de decidir.")
    elif queue and (queue["pending"] or queue["waiting"]):
        focus = tr("Review the open proposals. You decide what to apply.",
                   "Revise as propostas em aberto. Você decide o que aplicar.")
    elif data["skipped"]:
        focus = tr("Some links or folders were skipped. See technical health for details.",
                   "O robô ignorou alguns atalhos ou pastas. Confira os detalhes em Saúde técnica.")
    elif long_files:
        focus = tr("Start with the long skills you use most.", "Comece pelas skills longas que você mais usa.")
    else:
        focus = tr("No technical issues found in the skills checked.",
                   "O verificador não encontrou problemas técnicos nas skills examinadas.")

    if long_files and recent.get(long_files[0]):
        focus += "<p>" + tr("Most used long skill", "Skill longa mais usada") + " · <strong>" + esc(long_files[0]) + "</strong></p>"

    if last:
        before = last["items"]
        comparable = (items.keys() & before.keys())
        added = items.keys() - before.keys() - set(last["skipped"])
        removed = before.keys() - items.keys() - set(data["skipped"])
        changed = [n for n in comparable if items[n]["hash"] != before[n]["hash"]]
        delta = f'<p>{tr("Since", "Desde")} {date(last["at"])}</p>'
        delta += group(tr("Added", "Entraram"), added) + group(tr("Changed", "Mudaram"), changed)
        delta += group(tr("Removed", "Saíram"), removed)
        delta += (f'<p>{tr("Change in errors", "Variação de erros")} · {len(errors)-last["errors"]:+d} '
                  f'&nbsp; {tr("Change in long skills", "Variação de skills longas")} · '
                  f'{len(long_files)-last["large"]:+d}</p>')
    else:
        delta = tr("First report. The next weekly report will show which skills were added, changed or removed.",
                   "Primeiro relatório. A próxima edição semanal mostrará quais skills entraram, mudaram ou saíram.")

    health = group(tr("Errors", "Erros"), [diagnostic(x, pt) for x in errors])
    health += group(tr("Warnings", "Avisos"), [diagnostic(x, pt) for x in warnings])
    if activity["source"] == "allla":
        health += "<p>" + (tr("Includes project and shortcut checks by the trusted allla checker.",
                              "Inclui a conferência de projetos e atalhos pelo verificador da allla.")
                           if activity["trusted"] else
                           tr("The optional allla checker was not run.", "O verificador opcional da allla não foi usado.")) + "</p>"
    if activity["found"]:
        health += group(tr("Found in projects", "Localizados nos projetos"), activity["found"])
    if locations:
        health += group(tr("Check script locations", "Confira onde estão os scripts"), locations)
        health += "<p>" + tr("The skill folder does not contain these scripts. Check the project before using them.",
                             "Estes scripts não foram encontrados na pasta da skill. Confira se estão no projeto.") + "</p>"
    if data["skipped"]:
        health += group(tr("Skipped links or excluded folders", "Atalhos ou pastas excluídas da análise"), data["skipped"])
    health += "<p>" + tr("Static checks only. No skill scripts were executed.",
                         "A verificação é estática. Nenhum script das skills foi executado.") + "</p>"
    if activity["damaged"]:
        proposals = tr("Could not verify the proposal history. Run", "Não foi possível validar o histórico. Execute")
        proposals += " <code>python3 engine/session_learning.py --verify-chain</code>."
    elif activity["unavailable"]:
        proposals = tr("Proposal queue unavailable. Check the selected folder.",
                       "Fila de propostas indisponível. Confira a pasta escolhida.")
    elif not queue:
        proposals = tr("No proposal history in this data folder.", "Sem histórico de propostas nesta pasta de dados.")
    else:
        proposals = (f'<p>{tr("Created in seven days", "Criadas nos últimos sete dias")} · {queue["created"]}'
                     f' &nbsp; {tr("Applied", "Aplicadas")} · {queue["applied"]}</p>')
        proposals += links(tr("Awaiting a decision", "Aguardam decisão"), queue["pending"])
        proposals += links(tr("Approved, awaiting application", "Aprovadas e ainda por aplicar"), queue["waiting"])
        if queue["pending"] or queue["waiting"]:
            proposals += "<p>" + tr("Open a name to read the local proposal. You decide what to apply.",
                                     "Abra o nome para ler a proposta local. Você decide o que aplicar.") + "</p>"
        if activity["source"] == "kit":
            proposals += "<code>python3 engine/session_learning.py --pending</code>"
    if activity["invalid"]:
        proposals = ("<p>" + tr("Unreadable or incomplete proposals", "Propostas incompletas ou ilegíveis")
                     + f' · {activity["invalid"]}. ' + tr("Counts may be partial.", "A contagem pode ser parcial.")
                     + "</p>" + (proposals if queue else ""))

    days = tr("Last 7 days", "Últimos 7 dias")
    if ranking:
        total = sum(recent[n] for n in ranking)
        uses = tr("recorded use", "uso registrado") if total == 1 else tr("recorded uses", "usos registrados")
        activity_text = (f'<p>{len(ranking)} skill{"s" if len(ranking) != 1 else ""} · {total} {uses}. '
                         + tr("Each skill counts once per session in each period.",
                              "Cada skill conta uma vez por sessão em cada período.") + "</p>")
        activity_text += table(["Skill", days, tr("Previous 7", "7 anteriores")],
                               [(n, recent[n], prior.get(n, 0) if prior else "—") for n in ranking[:8]])
    else:
        activity_text = tr("No usage records for these skills in the last seven days. Check that tracking is enabled.",
                           "Sem uso registrado para essas skills nos últimos sete dias. Confira se a coleta está ativa.")
    if activity["incomplete"]:
        activity_text += "<p>" + tr("Some records were incomplete. Totals may be partial.",
                                    "Há registros incompletos. As contagens podem ser parciais.") + f' · {activity["incomplete"]}</p>'
    if activity["source"] == "kit":
        activity_text += "<h3>" + tr("Skill reviews in the last 7 days", "Avaliações de skills nos últimos 7 dias") + "</h3>"
        reviews = activity["reviews"]
        if reviews is None:
            activity_text += tr("Could not verify the review history. Check the local records.",
                                "Não foi possível verificar o histórico de avaliações. Confira os registros locais.")
        elif not items.keys() & reviews.keys():
            activity_text += tr("No task records for these skills. Review coverage is unknown.",
                                "Não há registros de tarefas para essas skills. Não é possível confirmar as avaliações.")
        else:
            activity_text += "<p>" + tr("Each skill counts once per recorded task. Missing reviews appear first.",
                                       "Cada skill conta uma vez por tarefa registrada. As que têm avaliações em aberto aparecem primeiro.") + "</p>"
            headings = ["Skill", tr("No change suggested", "Sem melhoria sugerida"),
                        tr("With proposal", "Com proposta"), tr("No review recorded", "Sem avaliação registrada")]
            names = sorted(items.keys() & reviews.keys(), key=lambda n: (-reviews[n]["missing"], n))
            rows = [(n, reviews[n]["no_change"], reviews[n]["proposed"], reviews[n]["missing"]) for n in names]
            activity_text += table(headings, rows[:8])
            if len(rows) > 8:
                activity_text += ("<details><summary>" + tr("Other skills", "Outras skills")
                                  + f" · {len(rows) - 8}</summary>" + table(headings, rows[8:]) + "</details>")
    if "effects" in activity:
        activity_text += "<h3>" + tr("What happened after changes?", "O que aconteceu depois das melhorias?") + "</h3>"
        report = activity["effects"]
        if report is None:
            activity_text += tr("History unavailable for comparison.", "Histórico indisponível para comparação.")
        else:
            labels = {
                "improved": tr("Improvement observed", "Melhora observada"),
                "observing": tr("Observing", "Em observação"),
                "partial": tr("Partial improvement", "Melhora parcial"),
                "recurring": tr("Issue recurred", "Problema recorrente"),
            }
            effects = [r for r in report["items"] if r["skill"] in items and r["status"] in labels]
            if effects:
                activity_text += "<p>" + tr(
                    "Failures in comparable tasks for each installed change, across the available history.",
                    "Falhas em tarefas comparáveis por alteração instalada, em todo o histórico disponível."
                ) + "</p>"
                def rate(values):
                    return tr(f"{values[0]} of {values[1]}", f"{values[0]} de {values[1]}") if values[1] else "—"
                rows = [(r["skill"] + " · " + r["proposal"], r["agent"], rate(r["before"]),
                         rate(r["after"]), labels[r["status"]]) for r in effects]
                headings = ["Skill", tr("Agent","Agente"), tr("Before","Antes"), tr("After","Depois"), tr("Finding","Resultado")]
                activity_text += table(headings,rows[:8])
                if len(rows)>8:
                    activity_text += "<details><summary>" + tr("More checks","Mais verificações") + "</summary>" + table(headings,rows[8:]) + "</details>"
            else:
                activity_text += tr("No comparable failures yet. Use alone does not establish improvement.",
                                    "Ainda não há falhas comparáveis. O uso por si só não comprova melhora.")
            changes = {r["proposal"]: r for r in report["items"]
                       if r["skill"] in items and any(r["tasks"])}
            if changes:
                def usage_cell(row, idx):
                    reviewed = sum(sum(pair[idx].values()) for pair in row["reviews"].values())
                    return tr(f'{reviewed} of {row["tasks"][idx]}', f'{reviewed} de {row["tasks"][idx]}')
                headings = [tr("Installed change", "Melhoria instalada"),
                            tr("Previous version", "Versão anterior"), tr("New version", "Versão nova")]
                rows = [(r["proposal"], usage_cell(r, 0), usage_cell(r, 1)) for r in changes.values()]
                activity_text += ("<details><summary>" +
                                  tr("Tasks with a review by version", "Tarefas com avaliação por versão") +
                                  "</summary><p>" +
                                  tr("Only identified versions count. These are activity figures.",
                                     "Só entram versões identificadas. Os números mostram a atividade.") +
                                  "</p>" + table(headings, rows) + "</details>")
            unknown = sum(r["status"] == "no_evidence" and r["skill"] in items for r in report["items"])
            activity_text += "<p>" + tr(f"Changes without a comparable baseline: {unknown}.",
                                         f"Melhorias sem referência comparável: {unknown}.") + "</p>"
    lengths = tr(f"Review files with {limit} lines or more. Length alone does not indicate a defect.",
                 f"Revise arquivos com {limit} linhas ou mais. O tamanho por si só não indica defeito.")
    if long_files:
        lengths += table(["Skill", tr("Lines", "Linhas"), days],
                         [(n, items[n]["lines"], recent.get(n, 0) if recent else "—") for n in long_files])
    sections = [(tr("What to review first", "Por onde começar"), focus),
                (tr("Changes in this collection", "Evolução do acervo"), delta),
                (tr("Proposal queue", "Fila de propostas"), proposals),
                (tr("Technical health", "Saúde técnica"), health),
                (tr("Most used skills", "Skills mais usadas"), activity_text),
                (tr("Length review", "Revisão de tamanho"), lengths)]
    body = "".join(f'<section class="{"focus" if i == 0 else ""}"><h2>{label}</h2>{content}</section>'
                   for i, (label, content) in enumerate(sections))
    digest = base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()
    title = tr("Skill health and changes", "Saúde e evolução das skills")
    source = "allla" if activity["source"] == "allla" else "Skill-Forge"
    return f"""<!doctype html>
<html lang="{esc(language)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<title>Skill-Forge · {title}</title><style>{CSS}</style></head>
<body><main><header><small>ALLLA · SKILL-FORGE · {tr("WEEKLY", "SEMANAL")}</small>
<h1>{title}</h1>{date(data["at"])} · {tr("Source", "Fonte")} · {source}</header>
<div class="grid">{cards}</div>{body}
<footer>{tr("Local report. Your skills and decisions are unchanged.",
            "Relatório local. Suas skills e decisões permanecem intactas.")}</footer></main></body></html>"""
