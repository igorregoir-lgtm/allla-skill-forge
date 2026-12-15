#!/usr/bin/env python3
"""Create a private skill health report, with optional weekly delivery on macOS."""
# ruff: noqa: E402  -- add this script directory for isolated Python launches first.
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_io
import paths
import session_learning as learning
import skills_doctor
import stocktake
import steward_macos
import steward_report
import usage
import work_sources
from exitcodes import EXIT_ERROR, EXIT_OK

WEEK = timedelta(days=7)


def cycle(now: datetime) -> str:
    monday = (now - timedelta(days=now.weekday())).replace(hour=9, minute=0, second=0, microsecond=0)
    return (monday if now >= monday else monday - WEEK).date().isoformat()


def report_dir(store: Path) -> Path:
    # Treat different stores and telemetry directories as independent histories.
    key = hashlib.sha256(os.fsencode(store) + b"\0" + os.fsencode(paths.state_dir())).hexdigest()[:16]
    return paths.data_dir() / "local-steward" / key


def _members(folder: Path, skipped: list) -> list:
    """Prune links before descending, but still check the rest of this skill."""
    def fail(exc):
        raise exc

    files = []
    for root, dirs, names in os.walk(folder, onerror=fail):
        def include(name):
            if name.startswith(".") or name in stocktake._SKIPPED_TREE_PARTS:
                return False
            path = Path(root) / name
            if (name.casefold() in work_sources.PROTECTED or path.is_symlink()
                    or getattr(path, "is_junction", lambda: False)()):
                skipped.append(path.relative_to(folder.parent).as_posix())
                return False
            return True

        dirs[:] = [name for name in dirs if include(name)]
        files.extend(Path(root) / n for n in names if include(n) and (Path(root) / n).is_file())
    return files


def inspect(store: Path) -> tuple:
    entries, items, skipped, report_files = [], {}, [], set()
    for folder in sorted(store.iterdir()):
        if folder.name.startswith((".", "_")):
            continue
        if not work_sources._safe_path(folder):
            skipped.append(folder.name)
            continue
        if not folder.is_dir():
            continue
        md = folder / "SKILL.md"
        if md.is_symlink():
            skipped.append(folder.name)
            continue
        files = _members(folder, skipped)
        report_files.update(files)
        lines = len(md.read_text(encoding="utf-8-sig", errors="replace").splitlines()) if md in report_files else None
        items[folder.name] = {"hash": stocktake._skill_sha256(folder, files=files), "lines": lines}
        entries.append(folder)
    if not any(s["lines"] is not None for s in items.values()):
        raise ValueError("No readable SKILL.md in the store. Use --store with the original skills folder.")
    errors, warnings, locations = skills_doctor.inspect_skills(entries, report_files=report_files)
    return items, errors, warnings, skipped, locations


def activity(now: datetime) -> dict:
    result = {"usage": None, "incomplete": False, "queue": None, "damaged": False}
    if not paths.state_dir().is_dir():
        return result
    with learning._state_lock(read_only=True):
        logs = paths.telemetry_files("skills-used.jsonl")
        records = []
        for path in logs:
            if path.is_symlink():
                result["incomplete"] = True
                continue
            with path.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                        ts = usage.parse_ts(str(rec.get("ts") or ""))
                        if not ts or not usage.skill_name(rec):
                            raise ValueError()
                        if ts <= now:
                            records.append(rec)
                    except (ValueError, AttributeError, RecursionError):
                        result["incomplete"] = True
        if records:
            result["usage"] = [usage.count_uses(records, since=now - WEEK),
                               usage.count_uses(records, since=now - 2 * WEEK, until=now - WEEK)]

        # Same read lock and consistency checks as --pending. Never render proposal text.
        proposals, unreadable = learning._scan_proposals()
        states, applied, problems = learning._ledger_view(start=False)
        if (problems or unreadable or learning._queue_problems(proposals, unreadable, states)
                or any(not learning._skill_log_names(slug)[0] for slug in applied)):
            result["damaged"] = True
        elif proposals:
            def recent(key):
                stamps = [usage.parse_ts(str(p[key])) for p in proposals if p.get(key)]
                return sum(bool(ts and timedelta() <= now - ts < WEEK) for ts in stamps)

            result["queue"] = {
                "pending": [str(p.get("skill") or "—") for p in proposals if p["status"] == "pending"],
                "waiting": [str(p.get("skill") or "—") for p in proposals
                            if p["status"] == "accepted" and not p.get("applied")],
                "created": recent("created_at"), "applied": recent("applied_at"),
            }
    return result


def run(store: Path, now: datetime, *, language="en", preview=False, deliver=False) -> Path:
    home = report_dir(store)
    if store == home or store in home.parents or home in store.parents:
        raise ValueError("Use separate skills and report directories.")
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = cycle(now)
    state = home / "state.json"
    target = home / ("preview.html" if preview else "week-" + key + ".html")
    with kit_io.exclusive_lock(home / ".lock"):
        last = json.loads(state.read_text(encoding="utf-8")) if state.exists() else None
        if state.exists() and (not isinstance(last, dict) or not last.get("items")):
            raise ValueError("Invalid weekly history. Restore the last report state.")
        if last and last["cycle"] > key:
            raise ValueError("Last report is in the future. Check the system clock.")
        if preview or not last or last["cycle"] != key:
            items, errors, warnings, skipped, locations = inspect(store)
            data = {"cycle": key, "items": items, "at": now.isoformat(), "errors": len(errors),
                    "large": sum((s["lines"] or 0) >= skills_doctor.MAX_RECOMMENDED_LINES for s in items.values()),
                    "delivered": False, "skipped": skipped}
            page = steward_report.render(language, data, last, errors, warnings, locations, activity(now),
                                         skills_doctor.MAX_RECOMMENDED_LINES)
            kit_io.atomic_write_text(target, page)
            if preview:
                return target
            kit_io.atomic_write_text(home / "latest.html", page)
        else:
            data = last
            if not target.is_file() or target.is_symlink():
                raise ValueError("Missing weekly report. Restore it or generate a preview.")
            if not deliver or data["delivered"]:
                return target

        def save():
            kit_io.atomic_write_text(state, json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")

        save()
        if deliver:
            steward_macos.deliver(target, language)
            data["delivered"] = True
            save()
        return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", help="Original skills directory (defaults to Skill-Forge's store)")
    parser.add_argument("--language", choices=("en", "pt-BR"), default="en")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--weekly", action="store_true", help="Save one snapshot per week instead of a preview")
    mode.add_argument("--install", action="store_true", help="Schedule weekly reports for the current macOS user")
    mode.add_argument("--remove", action="store_true", help="Remove the macOS schedule and keep the reports")
    parser.add_argument("--deliver", action="store_true", help="Open the weekly report on macOS and notify once")
    args = parser.parse_args(argv)
    if args.deliver and not args.weekly:
        parser.error("--deliver requires --weekly")
    if (args.install or args.remove or args.deliver) and sys.platform != "darwin":
        parser.error("Automatic delivery requires macOS. Run without --install or --deliver for an HTML file.")
    try:
        store = paths.store_dir(args.store)
        if args.install or args.remove:
            if args.install:
                inspect(store)
            plist = Path.home() / "Library" / "LaunchAgents" / (steward_macos.LABEL + ".plist")
            steward_macos.configure(plist, store, args.language, args.remove)
            print("Schedule removed. Reports retained." if args.remove else "Scheduled Mondays at 09:00 local time.")
        else:
            print(run(store, datetime.now().astimezone(), language=args.language,
                      preview=not args.weekly, deliver=args.deliver))
        return EXIT_OK
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print("Skill-Forge local report: %s" % exc, file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
