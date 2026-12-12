#!/usr/bin/env python3
"""Fast (< 0.1s) skill stocktake engine: scan, quick-diff, and atomic save-results."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import skill_match  # noqa: E402


@contextlib.contextmanager
def _results_lock(res_path: Path) -> Iterator[None]:
    res_path.parent.mkdir(parents=True, exist_ok=True)
    lock_file = res_path.parent / ".stocktake.lock"
    with open(lock_file, "a+b") as lf:
        if fcntl is not None:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        elif msvcrt is not None:
            lf.seek(0)
            msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lf.seek(0)
                msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            yield


def _skill_mtime_utc(skill_dir: Path, skill_md: Path) -> str:
    max_ns = skill_md.stat().st_mtime_ns
    for sub in ("scripts", "references"):
        sub_dir = skill_dir / sub
        if sub_dir.is_dir():
            for child in sub_dir.rglob("*"):
                if child.is_file():
                    try:
                        ns = child.stat().st_mtime_ns
                        if ns > max_ns:
                            max_ns = ns
                    except OSError:
                        continue
    dt = datetime.fromtimestamp(max_ns / 1_000_000_000.0, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_iso_utc(ts_raw: str) -> Optional[datetime]:
    if not ts_raw:
        return None
    try:
        dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _usage_counts() -> Dict[str, Dict[str, int]]:
    used_file = paths.state_dir() / "skills-used.jsonl"
    now = datetime.now(timezone.utc)
    c7: Counter = Counter()
    c30: Counter = Counter()
    if used_file.is_file():
        for ln in used_file.read_text(encoding="utf-8", errors="replace").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            sk = str(rec.get("skill") or "").split(":")[-1].strip()
            ts = _parse_iso_utc(str(rec.get("ts") or ""))
            if not sk or ts is None:
                continue
            delta = now - ts
            if delta <= timedelta(days=30):
                c30[sk] += 1
            if delta <= timedelta(days=7):
                c7[sk] += 1
    return {"7d": dict(c7), "30d": dict(c30)}


def _load_results_dict(res_p: Path) -> Dict[str, Any]:
    if not res_p.is_file():
        return {}
    try:
        parsed = json.loads(res_p.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except (OSError, ValueError):
        return {}


def scan_store(store: Path) -> List[Dict[str, Any]]:
    usage = _usage_counts()
    items: List[Dict[str, Any]] = []
    if not store.is_dir():
        return items
    for d in sorted(store.iterdir()):
        sm = d / "SKILL.md"
        if not d.is_dir() or d.name.startswith((".", "_")) or d.name == "__pycache__" or not sm.is_file():
            continue
        name, desc = skill_match.parse_frontmatter(sm)
        items.append({
            "name": name,
            "dir": d.name,
            "path": str(sm),
            "mtime": _skill_mtime_utc(d, sm),
            "lines": len(sm.read_text(encoding="utf-8-sig", errors="replace").splitlines()),
            "use_7d": usage["7d"].get(name, 0),
            "use_30d": usage["30d"].get(name, 0),
            "description": desc,
        })
    return items


def _index_inventory(items: List[Dict[str, Any]]) -> Optional[Dict[str, Dict[str, Any]]]:
    inv: Dict[str, Dict[str, Any]] = {}
    dups: List[str] = []
    for s in items:
        name = str(s["name"])
        if name in inv:
            dups.append(name)
        inv[name] = s
    if dups:
        print("stocktake: duplicate skill frontmatter name(s): %s" % ", ".join(sorted(set(dups))), file=sys.stderr)
        return None
    return inv


def cmd_scan(args: argparse.Namespace) -> int:
    inv = scan_store(paths.store_dir(args.store))
    if args.as_json:
        print(json.dumps(inv, ensure_ascii=False, indent=2))
        return 0
    print("stocktake scan: %d skills" % len(inv))
    for s in inv:
        print("  %-26s %4dL  7d=%-3d 30d=%-3d  %s" % (s["name"], s["lines"], s["use_7d"], s["use_30d"], s["mtime"]))
    return 0


def cmd_quick_diff(args: argparse.Namespace) -> int:
    inv = _index_inventory(scan_store(paths.store_dir(args.store)))
    if inv is None:
        return 1
    res_p = paths.results_path(args.results)
    prev = _load_results_dict(res_p)
    prev_raw = prev.get("skills")
    prev_skills = prev_raw if isinstance(prev_raw, dict) else {}
    changed: List[str] = []
    for name, meta in inv.items():
        old = prev_skills.get(name)
        if not isinstance(old, dict) or old.get("mtime") != meta["mtime"]:
            changed.append(name)
    for name in prev_skills:
        if name not in inv:
            changed.append(name)
    print(json.dumps(sorted(set(changed)), ensure_ascii=False))
    return 0


def cmd_save_results(args: argparse.Namespace) -> int:
    try:
        raw = Path(args.input_file).read_text(encoding="utf-8") if args.input_file else sys.stdin.read()
    except OSError as exc:
        print("save-results: failed reading input: %s" % exc, file=sys.stderr)
        return 1
    raw = raw.strip()
    if not raw:
        print("save-results: empty input", file=sys.stderr)
        return 1
    try:
        incoming = json.loads(raw)
    except ValueError as exc:
        print("save-results: invalid JSON input: %s" % exc, file=sys.stderr)
        return 1
    if isinstance(incoming, list):
        incoming = {d["name"]: d for d in incoming if isinstance(d, dict) and "name" in d}
    if not isinstance(incoming, dict):
        print("save-results: expected object or list", file=sys.stderr)
        return 1

    inv = _index_inventory(scan_store(paths.store_dir(args.store)))
    if inv is None:
        return 1
    res_p = paths.results_path(args.results)

    with _results_lock(res_p):
        prev = _load_results_dict(res_p)
        prev_raw = prev.get("skills")
        # In full mode, start fresh so stale verdicts are never silently carried over as completed.
        skills: Dict[str, Any] = {} if args.mode == "full" else (dict(prev_raw) if isinstance(prev_raw, dict) else {})
        saved_count = 0
        for name, v in incoming.items():
            if not isinstance(v, dict) or name not in inv:
                continue
            meta = inv[name]
            skills[name] = {
                "path": meta["path"],
                "verdict": v.get("verdict", "Keep"),
                "reason": v.get("reason", ""),
                "mtime": meta["mtime"],
            }
            saved_count += 1
        skills = {k: v for k, v in skills.items() if k in inv and isinstance(v, dict)}
        total = len(inv)
        fresh_evals = sum(1 for k, v in skills.items() if v.get("mtime") == inv[k]["mtime"])
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        out = {
            "evaluated_at": now,
            "mode": args.mode,
            "batch_progress": {
                "total": total,
                "evaluated": fresh_evals,
                "status": "completed" if fresh_evals >= total else "partial",
            },
            "skills": dict(sorted(skills.items())),
        }
        fd, tmp_name = tempfile.mkstemp(dir=str(res_p.parent), prefix=".tmp-res-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
            os.replace(tmp_name, res_p)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    print("%s: %d verdict(s) saved, %d/%d skills (%s)" % (res_p, saved_count, fresh_evals, total, args.mode))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Fast Skill-Forge stocktake CLI.")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--store")
    p_scan.add_argument("--json", action="store_true", dest="as_json")

    p_qd = sub.add_parser("quick-diff")
    p_qd.add_argument("--store")
    p_qd.add_argument("--results")

    p_save = sub.add_parser("save-results")
    p_save.add_argument("--store")
    p_save.add_argument("--results")
    p_save.add_argument("--mode", choices=("quick", "full"), default="quick")
    p_save.add_argument("--input-file")

    args = p.parse_args(argv)
    if args.cmd == "scan":
        return cmd_scan(args)
    if args.cmd == "quick-diff":
        return cmd_quick_diff(args)
    if args.cmd == "save-results":
        return cmd_save_results(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
