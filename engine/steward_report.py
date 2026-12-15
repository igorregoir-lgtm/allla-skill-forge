"""Render standalone HTML. No external resources, scripts, raw telemetry or proposal bodies."""
from __future__ import annotations

import base64
import hashlib
import html
from datetime import datetime

CSS = """
*{box-sizing:border-box}
 body{background:#f4f6f5;color:#18352f;margin:0;font:16px/1.55 -apple-system,BlinkMacSystemFont,sans-serif}

main{margin:auto;max-width:980px;padding:40px 24px}
header{background:#103a33;color:white;border-radius:20px;padding:32px}

header small{color:#a7e7ce;font-weight:700;letter-spacing:.1em}
h1{font-size:clamp(28px,5vw,44px);line-height:1.14;letter-spacing:-.04em;margin:18px 0 12px}

h2{font-size:22px;letter-spacing:-.02em;margin:0 0 12px}
h3{font-size:16px;margin:14px 0 6px}

.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0}

article,section{background:white;border:1px solid #dfe8e4;border-radius:16px;padding:20px}
article b{display:block;font-size:36px;line-height:1.4}

article span,th{font-size:14px;font-weight:600}
small,footer,p{color:#49655f}
section{margin:12px 0;padding:24px}
p,ul{margin:8px 0}
ul{padding-left:20px}

a{color:#006657}
table{width:100%;border-collapse:collapse}
td,th{border-bottom:1px solid #e4ece8;padding:9px;text-align:right;font-variant-numeric:tabular-nums}

td:first-child,th:first-child{text-align:left;width:56%;overflow-wrap:anywhere}
td:nth-child(2){font-weight:700}
th{background:#edf5f1}

footer{padding:16px 0;font-size:13px}
li{overflow-wrap:anywhere}
.focus{background:#e2f5eb;border-color:#c5e9d7}

@media(max-width:820px){.grid{grid-template-columns:1fr 1fr}
main{padding:14px}
article,section,header{padding:16px}
td,th{padding:6px}
}

@media print{body{background:white}
header,header small{background:white;color:#16382c}
main{padding:0}
tr,h2,article{break-inside:avoid}
}

"""


def esc(text):
    return html.escape(str(text), quote=True)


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
             metric(tr("Pending proposals", "Propostas pendentes"), len(queue["pending"]) if queue else "—"))

    if errors or warnings or locations or data["skipped"]:
        focus = tr("Review the technical findings and scan coverage first.",
                   "Confira primeiro os problemas técnicos e a cobertura da verificação.")
    elif activity["damaged"]:
        focus = tr("Check the proposal history before deciding.", "Confira o histórico antes de decidir.")
    elif queue and (queue["pending"] or queue["waiting"]):
        focus = tr("Review the open proposals. You decide what to apply.",
                   "Revise as propostas em aberto. Você decide o que aplicar.")
    elif long_files:
        focus = tr("Start with the long skills you use most.", "Comece pelas skills longas que você mais usa.")
    else:
        focus = tr("No technical issues found in the skills checked.",
                   "O verificador não encontrou problemas técnicos nas skills examinadas.")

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

    health = group(tr("Errors", "Erros"), errors) + group(tr("Warnings", "Avisos"), warnings)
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
    elif not queue:
        proposals = tr("No proposal history in this data folder.", "Sem histórico de propostas nesta pasta de dados.")
    else:
        proposals = (f'<p>{tr("Created in seven days", "Criadas nos últimos sete dias")} · {queue["created"]}'
                     f' &nbsp; {tr("Applied", "Aplicadas")} · {queue["applied"]}</p>')
        proposals += group(tr("Awaiting a decision", "Aguardam decisão"), queue["pending"])
        proposals += group(tr("Approved, awaiting application", "Aprovadas e ainda por aplicar"), queue["waiting"])
        proposals += "<p>" + tr("To review the proposals, run", "Para consultar as propostas, execute")
        proposals += " <code>python3 engine/session_learning.py --pending</code>.</p>"

    days = tr("Last 7 days", "Últimos 7 dias")
    if ranking:
        total = sum(recent[n] for n in ranking)
        activity_text = (f'<p>{len(ranking)} skills · {total} {tr("recorded uses", "usos registrados")}. '
                         + tr("Each skill counts once per session in each period.",
                              "Cada skill conta uma vez por sessão em cada período.") + "</p>")
        activity_text += table(["Skill", days, tr("Previous 7", "7 anteriores")],
                               [(n, recent[n], prior.get(n, 0) if prior else "—") for n in ranking[:8]])
    else:
        activity_text = tr("No usage records for these skills in the last seven days. Check that tracking is enabled.",
                           "Sem uso registrado para essas skills nos últimos sete dias. Confira se a coleta está ativa.")
    if activity["incomplete"]:
        activity_text += "<p>" + tr("Some records were incomplete. Totals may be partial.",
                                    "Há registros incompletos. As contagens podem ser parciais.") + "</p>"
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
    return f"""<!doctype html>
<html lang="{esc(language)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<title>Skill-Forge · {title}</title><style>{CSS}</style></head>
<body><main><header><small>ALLLA · SKILL-FORGE · {tr("WEEKLY", "SEMANAL")}</small>
<h1>{title}</h1>{date(data["at"])} · {tr("local time", "hora local")}</header>
<div class="grid">{cards}</div>{body}
<footer>{tr("Local report. Your skills and decisions are unchanged.",
            "Relatório local. Suas skills e decisões permanecem intactas.")}</footer></main></body></html>"""
