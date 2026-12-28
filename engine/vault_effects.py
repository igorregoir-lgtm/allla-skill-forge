"""Data-only reader of the vault's receipts for weekly reporting. Never load vault code."""

from __future__ import annotations

import hashlib
import json
import re

import effect_tracking


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _receipt(path, slug, allowed):
    if not allowed(path) or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Receipt unavailable")
    previous = ""
    last = {}
    with path.open("rb") as stream:
        for index, line in enumerate(stream, 1):
            entry = json.loads(line)
            if (
                not line.endswith(b"\n")
                or entry["previous"] != previous
                or entry["number"] != index
                or entry["slug"] != slug
            ):
                raise ValueError("Incomplete receipt")
            previous = entry.pop("sha256")
            if previous != _digest(
                json.dumps(entry, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            ):
                raise ValueError("Changed receipt")
            last = entry
    return previous, last


def summary(state, records, allowed, header):
    lines = state.parent.parent / "SKILL-LOG.md"
    if not allowed(lines) or not lines.is_file():
        return None
    with lines.open("rb") as stream:
        hashes = {_digest(line) for line in stream if line.startswith(b"|")}
    links = []
    for path in (state / "propostas").glob("*.md"):
        if not allowed(path) or not path.is_file() or not re.fullmatch("[a-z0-9][a-z0-9-]*", path.stem):
            continue
        meta = header(path)
        if (
            meta.get("aplicacao") != "aplicada"
            or meta.get("status") != "aceita"
            or meta.get("tipo") != "melhoria"
            or meta.get("objetivo") == "teste-funcional"
            or meta.get("store", "acervo") != "acervo"
        ):
            continue
        link = dict(
            skill=meta["skill"],
            store="acervo",
            proposal=path.stem,
            before="",
            after="",
            at=meta.get("aplicacao_em"),
        )
        links.append(link)
        if not meta.get("aplicacao_comprovante"):
            continue
        h, event = _receipt(state / "comprovantes" / (path.stem + ".jsonl"), path.stem, allowed)
        text = path.read_text(encoding="utf-8").replace("\naplicacao_comprovante: " + h + "\n", "\n", 1)
        app = event["application"]
        if (
            not event["applied"]
            or event["skill"] != link["skill"]
            or h != meta["aplicacao_comprovante"]
            or _digest(text.encode()) != event["registro"]
            or app.get("log_sha") not in hashes
        ):
            raise ValueError("Application not verified")
        if app.get("resolution") == "already_satisfied":
            continue
        before = app.get("append", {}).get("base") if app.get("appended_onto") else meta.get("skill_antes")
        if app.get("resolution") == "consolidated":
            before = app["continuity"]["base"]
        link.update(
            targets=effect_tracking.targets(app.get("files", {})),
            at=event["ts"],
            before=before or "",
            after=app.get("skill_sha256", ""),
        )
    events = []
    for row in records:
        if row.get("store", "acervo") != "acervo" or row.get("origem_incerta") or row.get("acervo") is False:
            continue
        facts = row.get("execucao") or {}
        check = (
            facts.get("observed_effect", {})
            if not any(facts.get(k) for k in ("codigo", "falha", "sem_status_individual"))
            else {}
        )
        events.append(
            dict(
                store="acervo",
                skill=row["skill"],
                task=row.get("tarefa"),
                session=row["sessao"],
                agent=row.get("agente"),
                ts=row["ts"],
                version=row.get("skill_version", ""),
                outcome=check,
                test=bool(row.get("ensaio")),
                review=row.get("origem") == "avaliacao",
                assessment={"melhoria": "suggested", "sem-melhoria": "no_change"}.get(
                    row.get("resultado"), "unknown"
                ),
            )
        )
    return effect_tracking.compare(links, events)
