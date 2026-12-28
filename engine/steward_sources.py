"""Read-only adapters for Skill-Forge and allla. Never discover executable plugins."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path

import kit_io
import ledger
import paths
import session_learning as learning
import task_reviews
import usage
import work_sources

WEEK = timedelta(days=7)
FOLDER = Path(".estado") / "aprendizado-sessao"


def allowed(path):
    return not any(
        term in part.casefold() for part in path.parts for term in work_sources.PROTECTED
    ) and work_sources._safe_path(path)


def source_for(store, source):
    if source == "auto":
        history = store.parent / FOLDER
        return (
            "allla"
            if (
                store.name == "skills"
                and store.parent.name == ".agents"
                and (not allowed(history) or history.is_dir())
            )
            else "kit"
        )
    return source


def legacy_hash(folder, files):
    """Match weekly.py exactly: root files before child directories, then sorted siblings."""
    digest = hashlib.sha256()
    for p in sorted(files, key=lambda f: (f.parent.relative_to(folder).parts, f.name)):
        digest.update(os.fsencode(p.relative_to(folder)) + b"\0")
        content = hashlib.sha256()
        with p.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                content.update(block)
        digest.update(bytes([bool(p.stat().st_mode & 0o100)]) + content.digest())
    return digest.hexdigest()


def diagnose(store, items):
    """Opt-in only. This checker is a trusted part of the user's own allla installation."""
    checker = store.parent / "bin" / "skills-doctor.py"
    if checker.is_symlink():
        canonical = store.parent.parent / "allla-skills" / "bin" / "skills-doctor.py"
        if checker.resolve() != canonical:
            raise ValueError("Unexpected allla checker link")
        checker = canonical
    if not allowed(checker) or not checker.is_file():
        raise ValueError("Missing trusted allla checker")
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(checker), "--store", str(store)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    count = re.search(r"^skills-doctor: (\d+) skills", result.stdout, re.MULTILINE)
    errors = re.findall(r"^ *\[ERRO\] (.+)$", result.stdout, re.MULTILINE)
    warnings = re.findall(r"^ *\[AVISO\] (.+)$", result.stdout, re.MULTILINE)
    if (
        not count
        or int(count[1]) != sum(i["lines"] is not None for i in items.values())
        or result.returncode != int(bool(errors))
    ):
        raise ValueError("The allla checker did not confirm store coverage.")
    found = re.findall(r"^ *\[INFO\] (.+?) e do projeto, nao do bundle ", result.stdout, re.MULTILINE)
    return errors, warnings, [entry.replace(": '", " · ").rstrip("'") for entry in found]


def projects(locations, roots):
    """Check only a specific, already validated relative path, never scan whole projects."""
    found, missing = [], []
    for location in locations:
        ref = Path(location.rsplit(" · ", 1)[-1])
        if (
            not ref.is_absolute()
            and ".." not in ref.parts
            and any(allowed(root / ref) and (root / ref).is_file() for root in roots)
        ):
            found.append(location)
        else:
            missing.append(location)
    return found, missing


def _stamp(text, now):
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=now.tzinfo)


def _header(path):
    fields = {}
    with path.open(encoding="utf-8-sig") as stream:
        if stream.readline().strip() != "---":
            raise ValueError()
        for line in stream:
            if line.strip() == "---":
                return fields
            key, _, value = line.partition(":")
            if key in ("skill", "status", "aplicacao", "criada", "aplicacao_em", "tipo", "objetivo", "store", "aplicacao_comprovante", "skill_antes"):
                if key in fields:
                    raise ValueError()
                fields[key] = value.strip().strip("\"'")
    raise ValueError()


def _markdown(folder, now, result):
    if not allowed(folder) or not folder.is_dir():
        result["unavailable"] = True
        return
    queue = {"pending": [], "waiting": [], "created": 0, "applied": 0}
    valid = 0
    for path in sorted(folder.iterdir()):
        if path.name.startswith(".") or path.suffix != ".md":
            continue
        try:
            if not allowed(path) or not path.is_file():
                raise ValueError()
            values = _header(path)
            status, app = values["status"], values.get("aplicacao")
            if status not in ("aceita", "pendente", "rejeitada"):
                raise ValueError()
            created = _stamp(values["criada"], now)
            applied = _stamp(values["aplicacao_em"], now) if status == "aceita" and app == "aplicada" else None
            entry = (values.get("skill") or "", path.as_uri())
            if status == "pendente":
                queue["pending"].append(entry)
            if status == "aceita" and app not in ("aplicada", "dispensada"):
                queue["waiting"].append(entry)
            queue["created"] += int(timedelta() <= now - created < WEEK)
            queue["applied"] += int(applied is not None and timedelta() <= now - applied < WEEK)
            valid += 1
        except (OSError, ValueError, KeyError, OverflowError):
            result["invalid"] += 1
    if valid or not result["invalid"]:
        result["queue"] = queue


def _native(now, result):
    folder = paths.state_dir() / "proposals"
    if not allowed(folder) or (
        folder.exists() and any(not allowed(p) or not p.is_file() for p in folder.glob("*.json"))
    ):
        result["damaged"] = True
        return
    proposals, unreadable = learning._scan_proposals()
    states, applied, problems = learning._ledger_view(start=False)
    if (
        problems
        or unreadable
        or learning._queue_problems(proposals, unreadable, states)
        or any(not learning._skill_log_names(slug)[0] for slug in applied)
    ):
        result["damaged"] = True
    elif proposals:

        def recent(key):
            stamps = [usage.parse_ts(str(p[key])) for p in proposals if p.get(key)]
            return sum(bool(ts and timedelta() <= now - ts < WEEK) for ts in stamps)

        def link(p):
            return (str(p.get("skill") or ""), Path(p["_file"]).as_uri())

        result["queue"] = {
            "pending": [link(p) for p in proposals if p["status"] == "pending"],
            "waiting": [link(p) for p in proposals if p["status"] == "accepted" and not p.get("applied")],
            "created": recent("created_at"),
            "applied": recent("applied_at"),
        }


def _weekly_reviews(now):
    """Read under the kit state lock. Pass only per-skill counts to the renderer."""
    journal = task_reviews.journal()
    counts = {}
    try:
        if any(not allowed(p) or (p.exists() and not p.is_file()) for p in (journal, ledger.anchor_path(journal))):
            return None
        for row in task_reviews.report()["items"]:
            if now - WEEK <= _stamp(row["used_at"], now) <= now:
                by_status = counts.setdefault(row["skill"], {"no_change": 0, "proposed": 0, "missing": 0})
                by_status[row["status"]] += 1
    except (ledger.LedgerError, OSError, ValueError, KeyError, TypeError, OverflowError, AttributeError, RecursionError):
        return None
    return counts


def activity(now, store, source):
    allla = source == "allla"
    state = store.parent / FOLDER if allla else paths.state_dir()
    result = {
        "source": source,
        "usage": None,
        "reviews": {},
        "incomplete": 0,
        "invalid": 0,
        "queue": None,
        "damaged": False,
        "unavailable": False,
    }
    if not allowed(state) or not state.is_dir():
        result["unavailable"] = allla
        result["damaged"] = not allla and not allowed(state)
        if result["damaged"]:
            result["reviews"] = None
        return result
    if not allla and not all(
        allowed(path)
        for path in (
            state / ".lock",
            paths.ledger_path(),
            ledger.anchor_path(paths.ledger_path()),
            paths.skill_log_path(),
        )
    ):
        result["damaged"] = True
        result["reviews"] = None
        return result
    lock = state / "propostas.lock"
    if allla:
        if not allowed(lock):
            result["unavailable"] = True
            return result
        guard = kit_io.exclusive_lock(lock, read_only=True) if lock.is_file() else nullcontext()
    else:
        # On a fresh installation or a read-only snapshot there may be no lock
        # yet. The report must not create one. Writers create it before use.
        guard = learning._state_lock(read_only=True) if (state / ".lock").exists() else nullcontext()
    with guard:
        records = []
        name = "skills-usadas.jsonl" if allla else "skills-used.jsonl"
        for generation in range(paths.ROTATED_GENERATIONS, -1, -1):
            path = state / (name + (f".{generation}" if generation else ""))
            if not allowed(path):
                result["incomplete"] += 1
                continue
            if not path.is_file():
                continue
            with path.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                        if not isinstance(rec.get("skill"), str) or not usage.skill_name(rec):
                            raise ValueError()
                        if allla:
                            if not isinstance(rec.get("sessao"), str) or not rec["sessao"]:
                                raise ValueError()
                            rec["session"] = rec["sessao"]
                            rec["ts"] = _stamp(rec["ts"], now).isoformat()
                        ts = usage.parse_ts(str(rec.get("ts") or ""))
                        if not ts:
                            raise ValueError()
                        if ts <= now:
                            records.append(rec)
                    except (KeyError, TypeError, OverflowError, ValueError, AttributeError, RecursionError):
                        result["incomplete"] += 1
        if records:
            result["usage"] = [
                usage.count_uses(records, since=now - WEEK),
                usage.count_uses(records, since=now - 2 * WEEK, until=now - WEEK),
            ]
        if allla:
            _markdown(state / "propostas", now, result)
        else:
            result["reviews"] = _weekly_reviews(now)
            _native(now, result)
        if not result["damaged"] and not result["invalid"] and not result["unavailable"]:
            try:
                if allla:
                    import vault_effects
                    result["effects"] = vault_effects.summary(state, records, allowed, _header)
                elif result["reviews"] is not None:
                    import later_effects
                    result["effects"] = later_effects.report(learning)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError,
                    RecursionError, ImportError, ledger.LedgerError):
                result["effects"] = None
    return result
