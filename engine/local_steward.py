"""Create a private skill health report, with optional weekly desktop delivery."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_io
import paths
import skills_doctor
import steward_desktop as desktop
import steward_report
import steward_sources as sources
import stocktake
from exitcodes import EXIT_ERROR, EXIT_OK

WEEK = timedelta(days=7)


def cycle(now: datetime) -> str:
    monday = (now - timedelta(days=now.weekday())).replace(hour=9, minute=0, second=0, microsecond=0)
    return (monday if now >= monday else monday - WEEK).date().isoformat()


def report_dir(store: Path, source="auto", legacy=False) -> Path:
    if legacy:
        return paths.data_dir() / "local-steward" / "reports"
    history = (store.parent / sources.FOLDER if sources.source_for(store, source) == "allla"
               else paths.state_dir())
    # Treat different stores and telemetry directories as independent histories.
    key = hashlib.sha256(os.fsencode(store) + b"\0" + os.fsencode(history)).hexdigest()[:16]
    return paths.data_dir() / "local-steward" / key


def _members(folder: Path, skipped: list) -> list:
    """Prune links before descending, but still check the rest of this skill."""
    def fail(exc):
        raise exc

    files = []
    for root, dirs, names in os.walk(folder, onerror=fail):
        def include(name, root=root):
            if name.startswith(".") or name in stocktake._SKIPPED_TREE_PARTS:
                return False
            path = Path(root) / name
            if not sources.allowed(path):
                skipped.append(path.relative_to(folder.parent).as_posix())
                return False
            return True

        dirs[:] = [name for name in dirs if include(name)]
        files.extend(Path(root) / n for n in names if include(n) and (Path(root) / n).is_file())
    return files


def inspect(store: Path, *, legacy=False, trust=False, projects=()) -> tuple:
    if not sources.allowed(store):
        raise ValueError("Choose the original skills directory.")
    entries, items, skipped, report_files = [], {}, [], set()
    for folder in sorted(store.iterdir()):
        if folder.name.startswith((".", "_")):
            continue
        if not sources.allowed(folder):
            skipped.append(folder.name)
            continue
        if not folder.is_dir():
            continue
        md = folder / "SKILL.md"
        if not sources.allowed(md):
            skipped.append(folder.name)
            continue
        files = _members(folder, skipped)
        report_files.update(files)
        lines = len(md.read_text(encoding="utf-8-sig", errors="replace").splitlines()) if md in report_files else None
        digest = sources.legacy_hash(folder, files) if legacy else stocktake._skill_sha256(folder, files=files)
        items[folder.name] = {"hash": digest, "lines": lines}
        entries.append(folder)
    if not any(s["lines"] is not None for s in items.values()):
        raise ValueError("No readable SKILL.md in the store. Use --store with the original skills folder.")
    errors, warnings, locations = skills_doctor.inspect_skills(entries, report_files=report_files)
    found, locations = sources.projects(locations, projects)
    if trust:
        issues, notices, checked = sources.diagnose(store, items)
        errors = list(dict.fromkeys(errors + issues))
        warnings = list(dict.fromkeys(warnings + notices))
        found = sorted(set(found + checked))
        locations = [loc for loc in locations if loc not in found]
    return items, errors, warnings, skipped, locations, found


def _history(state, store):
    if state.is_symlink():
        raise ValueError("Linked history")
    if not state.exists():
        return None
    last = json.loads(state.read_text(encoding="utf-8"))
    if (not isinstance(last, dict) or not isinstance(last.get("items"), dict) or not last["items"]
            or not isinstance(last.get("delivered"), bool) or not isinstance(last.get("cycle"), str)
            or last.get("store", str(store)) != str(store)):
        raise ValueError("Invalid weekly history. Restore the last report state.")
    for item in last["items"].values():
        if (not isinstance(item, dict) or not re.fullmatch("[a-f0-9]{64}", str(item.get("hash")))
                or "lines" not in item or (item["lines"] is not None and type(item["lines"]) is not int)):
            raise ValueError("Invalid weekly item")
    if (not isinstance(last.get("at"), str) or cycle(datetime.fromisoformat(last["at"])) != last["cycle"]
            or not all(type(last.get(k)) is int for k in ("errors", "large"))
            or not isinstance(last.get("skipped", []), list)):
        raise ValueError("Invalid weekly comparison")
    last.setdefault("skipped", [])
    return last


def summary(data, language):
    pt = language == "pt-BR"
    queue = data.get("pending")
    if queue is None:
        label = "fila indisponível" if pt else "queue unavailable"
    elif queue == 1:
        label = "1 proposta pendente" if pt else "1 pending proposal"
    else:
        label = f"{queue} propostas pendentes" if pt else f"{queue} pending proposals"
    errors = "erro" if pt else "error"
    size = len(data["items"])
    return f"{size} skill{'s' if size != 1 else ''} · {data['errors']} {errors}{'s' if data['errors'] != 1 else ''} · {label}"


def run(store: Path, now: datetime, *, language="en", preview=False, deliver=False,
        source="auto", legacy=False, trust=False, projects=()) -> Path:
    source = sources.source_for(store, source)
    if (legacy or trust) and (source != "allla" or store.name != "skills"):
        raise ValueError("Use the original allla skills directory for this option.")
    home = report_dir(store, source, legacy)
    if store == home or store in home.parents or home in store.parents or not sources.allowed(home):
        raise ValueError("Use separate, unlinked skills and report directories.")
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = cycle(now)
    state = home / "state.json"
    target = home / ("preview.html" if preview else "week-" + key + ".html")
    if not sources.allowed(home / ".lock"):
        raise ValueError("Refusing to follow a linked report lock")
    with kit_io.exclusive_lock(home / ".lock"):
        last = _history(state, store)
        if last and last["cycle"] > key:
            raise ValueError("Last report is in the future. Check the system clock.")
        if preview or not last or last["cycle"] != key:
            items, errors, warnings, skipped, locations, found = inspect(
                store, legacy=legacy, trust=trust, projects=projects)
            info = sources.activity(now, store, source)
            info["found"] = found
            info["trusted"] = trust
            data = {"cycle": key, "items": items, "at": now.isoformat(), "errors": len(errors),
                    "large": sum((s["lines"] or 0) >= skills_doctor.MAX_RECOMMENDED_LINES for s in items.values()),
                    "pending": len(info["queue"]["pending"]) if info["queue"] and not info["invalid"] else None,
                    "delivered": False, "skipped": skipped, "store": str(store), "language": language}
            page = steward_report.render(language, data, last, errors, warnings, locations, info,
                                         skills_doctor.MAX_RECOMMENDED_LINES)
            kit_io.atomic_write_text(target, page)
            if preview:
                return target
            kit_io.atomic_write_text(home / "latest.html", page)
            if legacy:
                kit_io.atomic_write_text(home / "ultimo.html", page)
        else:
            data = last
            if legacy and "file" in data:
                if not re.fullmatch(r"\d{4}-\d\d-\d\d\.html", data["file"]):
                    raise ValueError("Invalid legacy filename")
                target = home / data["file"]
            if not target.is_file() or target.is_symlink():
                raise ValueError("Missing weekly report. Restore it or generate a preview.")
            if not deliver or data["delivered"]:
                return target

        def save():
            kit_io.atomic_write_text(state, json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")

        save()
        if deliver:
            desktop.deliver(target, language, data.get("summary") or summary(data, language))
            data["delivered"] = True
            save()
        return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", help="Original skills directory (defaults to Skill-Forge's store)")
    parser.add_argument("--language", choices=("en", "pt-BR"), default="en")
    parser.add_argument("--source", choices=("auto", "kit", "allla"), default="auto",
                        help="Auto selects allla for .agents/skills with allla session records")
    parser.add_argument("--project", action="append", default=[], help="Project root for relative scripts (repeatable)")
    parser.add_argument("--trust-allla-doctor", action="store_true",
                        help="Run your trusted allla bin/skills-doctor.py to inspect projects and shortcuts")
    parser.add_argument("--legacy-mac", action="store_true",
                        help="Adopt the original allla Mac report directory and schedule")
    for key in ("data", "state", "log"):
        parser.add_argument("--" + key + "-path", help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--weekly", action="store_true", help="Save one snapshot per week instead of a preview")
    mode.add_argument("--install", action="store_true", help="Schedule weekly reports for the current user")
    mode.add_argument("--remove", action="store_true", help="Remove the schedule and keep reports")
    parser.add_argument("--deliver", action="store_true", help="Open the weekly report and notify once")
    args = parser.parse_args(argv)
    if args.deliver and not args.weekly:
        parser.error("--deliver requires --weekly")
    if args.legacy_mac and sys.platform != "darwin":
        parser.error("--legacy-mac requires macOS")
    for key in ("data", "state", "log"):
        value = getattr(args, key + "_path")
        if value:
            os.environ[f"SKILLFORGE_{key.upper()}"] = value
    now = datetime.now().astimezone()
    home = None
    try:
        store = paths.store_dir(args.store)
        source = sources.source_for(store, args.source)
        home = report_dir(store, source, args.legacy_mac)
        if (args.legacy_mac or args.trust_allla_doctor) and (source != "allla" or store.name != "skills"):
            raise ValueError("Select an allla store first")
        if args.legacy_mac:
            from zoneinfo import ZoneInfo
            now = datetime.now(ZoneInfo("America/Sao_Paulo"))
        projects = [Path(p).expanduser().absolute() for p in args.project]
        opts = {"legacy": args.legacy_mac, "trust": args.trust_allla_doctor, "projects": projects}
        if args.install or args.remove:
            if args.install:
                run(store, now, language=args.language, preview=True, source=source, **opts)
            extra = ["--source", source]
            for project in projects:
                extra.extend(["--project", str(project)])
            if args.trust_allla_doctor:
                extra.append("--trust-allla-doctor")
            if args.legacy_mac:
                extra.append("--legacy-mac")
            desktop.configure(store, args.language, args.remove, extra, args.legacy_mac)
            if args.language == "pt-BR":
                print("Agenda removida. Relatórios preservados." if args.remove else "Agendado às segundas, às 9h.")
            else:
                print("Schedule removed. Reports retained." if args.remove else "Scheduled Mondays at 09:00.")
        else:
            target = run(store, now, language=args.language, preview=not args.weekly,
                         deliver=args.deliver, source=source, **opts)
            if args.deliver:
                with contextlib.suppress(OSError):
                    (home / "falha.txt").unlink(missing_ok=True)
            if sys.stdout:
                print(target)
        return EXIT_OK
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError, subprocess.SubprocessError) as exc:
        if (args.deliver and home and sources.allowed(home) and store not in home.parents
                and home not in store.parents and home != store):
            with contextlib.suppress(OSError, ValueError):
                desktop.failure(home, now, args.language)
        if sys.stderr:
            label = "Relatório local do Skill-Forge" if args.language == "pt-BR" else "Skill-Forge local report"
            print(f"{label}: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
