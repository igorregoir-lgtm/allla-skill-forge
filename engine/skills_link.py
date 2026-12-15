#!/usr/bin/env python3
"""Safe per-skill global symlinker across Claude Code, Codex, Grok CLI, Antigravity, and Hermes.

Never replaces whole tool directories, never overwrites a user's own local skill on name collision,
and always surfaces collisions and pruned broken symlinks visibly.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import List, Optional

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
from exitcodes import EXIT_ERROR, EXIT_OK, EXIT_REFUSED  # noqa: E402


def _points_into(link_path: Path, store_real: str, expected_name: Optional[str] = None) -> bool:
    if not link_path.is_symlink():
        return False
    try:
        raw_target = os.readlink(str(link_path))
    except OSError:
        return False
    if os.path.isabs(raw_target):
        target_abs = os.path.normpath(raw_target)
    else:
        target_abs = os.path.normpath(os.path.join(str(link_path.parent), raw_target))
    parent_real = os.path.realpath(os.path.dirname(target_abs))
    if parent_real != store_real:
        return False
    if expected_name is not None and os.path.basename(target_abs) != expected_name:
        return False
    return True


def _skills_in(store: Path) -> List[str]:
    if not store.is_dir():
        return []
    return sorted(
        d.name for d in store.iterdir()
        if d.is_dir() and not d.name.startswith((".", "_")) and (d / "SKILL.md").is_file()
    )


def run_link(store: Path, dry_run: bool = False, remove: bool = False, check_only: bool = False) -> int:
    if not store.is_dir():
        print("skills_link: store not found: %s" % store, file=sys.stderr)
        return EXIT_ERROR
    store_real = os.path.realpath(str(store))
    skills = _skills_in(store)
    dry = dry_run or check_only
    total_collisions = 0
    total_broken = 0

    print("store: %d skills (%s)" % (len(skills), store))
    if dry:
        print("*** DRY RUN / CHECK — no filesystem changes ***")

    for target, label in paths.global_tool_targets():
        parent = target.parent
        if not parent.exists() and not target.exists():
            print("  %-13s skipped (tool directory %s not present)" % (label, parent))
            continue
        if target.is_symlink():
            print("  %-13s SKIPPED: %s is itself a symlink — resolve manually" % (label, target))
            total_collisions += 1
            continue
        if target.exists() and not target.is_dir():
            print("  %-13s SKIPPED: %s exists as a non-directory — resolve manually" % (label, target))
            total_collisions += 1
            continue
        if remove:
            removed = 0
            if target.is_dir():
                for child in sorted(target.iterdir()):
                    if _points_into(child, store_real):
                        if not dry:
                            child.unlink()
                        removed += 1
            print("  %-13s %d symlink(s) removed" % (label, removed))
            continue

        if not dry:
            target.mkdir(parents=True, exist_ok=True)

        broken: List[str] = []
        if target.is_dir():
            for child in sorted(target.iterdir()):
                if child.is_symlink() and not child.exists() and _points_into(child, store_real):
                    if not dry:
                        child.unlink()
                    broken.append(child.name)

        existing = {p.name for p in target.iterdir()} - set(broken) if target.is_dir() else set()
        made, already, collided = [], [], []
        for name in skills:
            dst = target / name
            if _points_into(dst, store_real, expected_name=name):
                already.append(name)
                continue
            if name in existing:
                collided.append(name)
                continue
            if not dry:
                try:
                    os.symlink(str(store / name), str(dst))
                except FileExistsError:
                    if _points_into(dst, store_real, expected_name=name):
                        already.append(name)
                    else:
                        collided.append(name)
                    continue
            made.append(name)

        own = sorted(
            n for n in existing
            if n not in skills and not n.startswith(".") and (target / n).is_dir()
        )
        total_collisions += len(collided)
        total_broken += len(broken)
        print("  %-13s %3d new | %3d linked | %3d collisions | %3d own" % (
            label, len(made), len(already), len(collided), len(own)
        ))
        if broken:
            print("      broken symlinks (%d): %s" % (len(broken), ", ".join(broken)))
        if collided:
            print("      COLLISIONS (local wins, no link): %s" % ", ".join(collided))

    if check_only and (total_collisions > 0 or total_broken > 0):
        print("check failed: %d collision(s), %d broken symlink(s)" % (total_collisions, total_broken), file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_OK


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Link Skill-Forge skills into installed coding agents.")
    p.add_argument("--store", help="Path to skills store")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--check", action="store_true", help="Read-only check; exit 2 on collisions or broken symlinks")
    p.add_argument("--remove", action="store_true", help="Remove only symlinks pointing into this store")
    args = p.parse_args(argv)
    return run_link(paths.store_dir(args.store), dry_run=args.dry_run, remove=args.remove, check_only=args.check)


if __name__ == "__main__":
    sys.exit(main())
