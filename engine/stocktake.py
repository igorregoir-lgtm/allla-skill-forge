#!/usr/bin/env python3
"""Fast (< 0.1s) skill stocktake engine: scan, quick-diff, and atomic save-results."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set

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
from exitcodes import EXIT_REFUSED  # noqa: E402

# The only verdicts save-results stores. A missing or unknown one is refused, never read as "Keep".
PLAIN_VERDICTS = ("Keep", "Improve", "Update", "Retire")
MERGE_VERDICT_RE = re.compile(r"^Merge into (\S+)$")
_SKIPPED_TREE_PARTS = frozenset({"__pycache__", "node_modules"})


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


def _skill_files(skill_dir: Path) -> Iterator[Path]:
    """Every path that belongs to the skill: hidden files, caches and dependencies stay out."""
    for child in skill_dir.rglob("*"):
        rel_parts = child.relative_to(skill_dir).parts
        if not any(part.startswith(".") or part in _SKIPPED_TREE_PARTS for part in rel_parts):
            yield child


def _skill_sha256(skill_dir: Path) -> str:
    """Hash of the names, run permission and contents of the skill's files. Unlike a date, it
    survives a fresh clone."""
    digest = hashlib.sha256()
    for child in sorted(_skill_files(skill_dir), key=lambda p: p.relative_to(skill_dir).as_posix()):
        name = child.relative_to(skill_dir).as_posix()
        try:
            if not child.is_file():
                continue
            runnable = "x" if child.stat().st_mode & 0o100 else "-"
            content = hashlib.sha256()
            with open(child, "rb") as fh:
                for block in iter(lambda: fh.read(1024 * 1024), b""):
                    content.update(block)
            line = "%s\0%s\0%s\n" % (name, runnable, content.hexdigest())
        except OSError:
            line = "%s\0unreadable\n" % name
        digest.update(line.encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def _skill_mtime_utc(skill_dir: Path, skill_md: Path) -> str:
    """Newest mtime of any file of the skill, so an edit anywhere in it reopens its verdict."""
    max_ns = skill_md.stat().st_mtime_ns
    for child in _skill_files(skill_dir):
        try:
            if child.is_file():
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


def scan_store(store: Path, with_hash: bool = False) -> List[Dict[str, Any]]:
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
        if with_hash:
            items[-1]["sha256"] = _skill_sha256(d)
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
    inv = scan_store(paths.store_dir(args.store), with_hash=args.with_hash)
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


def _verdict_problems(
    incoming: Dict[str, Any], inv: Dict[str, Dict[str, Any]], removed: Set[str]
) -> List[str]:
    """Everything that makes a batch unacceptable. An empty list means every entry can be saved.

    `removed` holds the names that still have a saved verdict although their folder left the
    store. Such a skill can only be closed (retired or merged), which clears it from the
    baseline; any other name that is not in the store is a typo and is refused.
    """
    problems: List[str] = []
    if not incoming:
        problems.append("the input has no verdicts")
    retiring = {
        name for name, entry in incoming.items()
        if isinstance(entry, dict) and isinstance(entry.get("verdict"), str) and entry["verdict"].strip() == "Retire"
    }
    for name, entry in incoming.items():
        if name not in inv and name not in removed:
            problems.append("%s: unknown skill (not in the store)" % name)
            continue
        if not isinstance(entry, dict):
            problems.append("%s: expected an object with 'verdict' and 'reason'" % name)
            continue
        verdict = entry.get("verdict")
        if not isinstance(verdict, str) or not verdict.strip():
            problems.append("%s: missing verdict" % name)
            continue
        verdict = verdict.strip()
        if "reason" in entry and not isinstance(entry["reason"], str):
            problems.append("%s: reason must be text" % name)
            continue
        merge = MERGE_VERDICT_RE.match(verdict)
        if merge is not None:
            target = merge.group(1)
            if target == name or target not in inv:
                problems.append("%s: merge target %r is not another skill in the store" % (name, target))
            elif target in retiring:
                problems.append("%s: merge target %r is retired by this same batch" % (name, target))
            continue
        if verdict not in PLAIN_VERDICTS:
            problems.append(
                "%s: unknown verdict %r (use %s, or 'Merge into <skill>')"
                % (name, verdict, ", ".join(PLAIN_VERDICTS))
            )
        elif name in removed and verdict != "Retire":
            problems.append(
                "%s: its folder is no longer in the store; close it with 'Retire' or 'Merge into <skill>'" % name
            )
    return problems


def _refuse(problems: List[str]) -> int:
    print("save-results: batch refused, nothing was saved (%d problem(s)):" % len(problems), file=sys.stderr)
    for problem in problems:
        print("  - %s" % problem, file=sys.stderr)
    return EXIT_REFUSED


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
        listed: Dict[str, Any] = {}
        for pos, item in enumerate(incoming):
            item_name = item.get("name") if isinstance(item, dict) else None
            if not isinstance(item_name, str) or not item_name.strip():
                return _refuse(["item %d of the list has no skill name" % pos])
            if item_name in listed:
                # The last entry used to win in silence and hide an earlier invalid one.
                return _refuse(["%s appears more than once in the list" % item_name])
            listed[item_name] = item
        incoming = listed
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
        prev_skills: Dict[str, Any] = dict(prev_raw) if isinstance(prev_raw, dict) else {}
        removed = set(prev_skills) - set(inv)
        # All or nothing: one bad entry refuses the whole batch, so a typo can never wipe or
        # half-write the saved verdicts.
        problems = _verdict_problems(incoming, inv, removed)
        if problems:
            return _refuse(problems)
        # In full mode, start fresh so stale verdicts are never silently carried over as completed.
        skills: Dict[str, Any] = {} if args.mode == "full" else prev_skills
        saved_count = 0
        cleared_count = 0
        for name, v in incoming.items():
            if name in removed:
                cleared_count += 1  # closed: the filter below drops it from the baseline
                continue
            meta = inv[name]
            skills[name] = {
                "path": meta["path"],
                "verdict": v["verdict"].strip(),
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
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, res_p)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    print("%s: %d verdict(s) saved, %d removed skill(s) closed, %d/%d skills (%s)" % (
        res_p, saved_count, cleared_count, fresh_evals, total, args.mode
    ))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Fast Skill-Forge stocktake CLI.")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--store")
    p_scan.add_argument("--json", action="store_true", dest="as_json")
    p_scan.add_argument("--hash", action="store_true", dest="with_hash", help="Add a content hash (with --json)")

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
