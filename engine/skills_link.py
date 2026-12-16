#!/usr/bin/env python3
"""Safe per-skill global symlinker across Claude Code, Codex, Grok CLI, Antigravity, and Hermes.

Never replaces whole tool directories, never overwrites a user's own local skill on name collision,
and always surfaces collisions and pruned broken symlinks visibly.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_io  # noqa: E402
import paths  # noqa: E402
from exitcodes import EXIT_ERROR, EXIT_OK, EXIT_REFUSED  # noqa: E402


def _points_into(link_path: Path, store_real: str, expected_name: Optional[str] = None) -> bool:
    if not link_path.is_symlink():
        return False
    try:
        raw_target = kit_io.read_link(link_path)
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


def _load_remembered() -> Tuple[Optional[List[str]], Dict[str, List[str]], str]:
    """The stores linked from before, or None and why when the record cannot be read. An unreadable
    record recognises nothing: a link it would have named stays where it is, as a collision."""
    record = paths.linked_stores_path()
    if not record.exists():
        return [], {}, ""
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        stores = data.get("stores") if isinstance(data, dict) else None
        if not isinstance(stores, list) or not all(isinstance(s, str) for s in stores):
            raise ValueError("not {stores: [...]}")
        targets = data.get("targets", {})
        if not isinstance(targets, dict) or any(
                not isinstance(labels, list) or not all(isinstance(v, str) for v in labels)
                for labels in targets.values()):
            raise ValueError("invalid installation targets")
        return stores, targets, ""
    except (OSError, ValueError) as exc:
        return None, {}, "%s cannot be read (%s): fix or delete it; until then no link left at a previous location is recognised" % (
            record, exc.__class__.__name__)


def _save_remembered(stores: List[str], targets: Dict[str, List[str]]) -> None:
    registry = {"stores": stores, "targets": {k: v for k, v in targets.items() if k in stores}}
    kit_io.atomic_write_text(paths.linked_stores_path(), json.dumps(registry, indent=2) + "\n")


def linked_destinations(store: Path) -> List[Tuple[Path, str]]:
    """Use only linked hosts. A registry label never supplies a filesystem path."""
    stores, targets, error = _load_remembered()
    if error:
        raise ValueError("cannot verify linked-stores.json")
    key = os.path.realpath(str(store))
    if key not in stores:
        return []  # Native plugins and unlinked stores have no global links to create.
    destinations = []
    for target, label in paths.global_tool_targets():
        if key in targets:
            if label in targets[key]:
                destinations.append((target, label))
        elif (not target.is_symlink() and target.is_dir()
              and any(_points_into(child, key) for child in target.iterdir())):
            # A previous version recorded the store but not the tools. Require a live link.
            destinations.append((target, label))
    return destinations


def run_link(
    store: Path, dry_run: bool = False, remove: bool = False, check_only: bool = False, every_store: bool = False
) -> int:
    if not store.is_dir():
        print("skills_link: store not found: %s" % store, file=sys.stderr)
        return EXIT_ERROR
    store_real = os.path.realpath(str(store))
    skills = _skills_in(store)
    dry = dry_run or check_only
    remembered, targets, record_problem = _load_remembered()
    installed = []
    if record_problem:
        print("skills_link: %s" % record_problem, file=sys.stderr)
    # A store this machine linked from that is gone from the disk was moved or deleted: its links are
    # this kit's to fix. A remembered store that still exists is another store in use and is left alone.
    stale = [s for s in (remembered or []) if s != store_real and not os.path.isdir(s)]
    total_collisions = 0
    total_broken = 0
    total_moved = 0
    refused: List[str] = []  # why the system would not create a link, one entry per skill and tool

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
            reach = [store_real] + stale + ([s for s in (remembered or []) if s not in stale] if every_store else [])
            removed = 0
            if target.is_dir():
                for child in sorted(target.iterdir()):
                    if any(_points_into(child, s) for s in reach):
                        if not dry:
                            child.unlink()
                        removed += 1
            print("  %-13s %d symlink(s) removed" % (label, removed))
            continue

        if not dry:
            target.mkdir(parents=True, exist_ok=True)
            installed.append(label)

        broken: List[str] = []
        moved: List[str] = []
        if target.is_dir():
            for child in sorted(target.iterdir()):
                if child.is_symlink() and not child.exists() and _points_into(child, store_real):
                    if not dry:
                        child.unlink()
                    broken.append(child.name)
                elif child.is_symlink() and any(_points_into(child, s) for s in stale):
                    if not dry:
                        child.unlink()
                    moved.append(child.name)

        existing = {p.name for p in target.iterdir()} - set(broken) - set(moved) if target.is_dir() else set()
        made, already, collided, unlinked = [], [], [], []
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
                except OSError as exc:
                    # Windows without Developer Mode or administrator rights, a read-only folder,
                    # a full disk. The other skills and tools are still linked.
                    unlinked.append(name)
                    refused.append(exc.strerror or exc.__class__.__name__)
                    continue
            made.append(name)

        own = sorted(
            n for n in existing
            if n not in skills and not n.startswith(".") and (target / n).is_dir()
        )
        relinked = [n for n in made if n in moved]
        total_collisions += len(collided)
        total_broken += len(broken)
        total_moved += len(moved)
        print("  %-13s %3d new | %3d linked | %3d relinked | %3d collisions | %3d own" % (
            label, len(made) - len(relinked), len(already), len(relinked), len(collided), len(own)
        ))
        if broken:
            print("      broken symlinks (%d): %s" % (len(broken), ", ".join(broken)))
        if moved:
            print("      links at a previous location of the store (%d): %s" % (len(moved), ", ".join(moved)))
        if collided:
            print("      COLLISIONS (local wins, no link): %s" % ", ".join(collided))
        if unlinked:
            print("      NOT LINKED (the system refused the link): %s" % ", ".join(unlinked))

    if not dry and remembered is not None:
        if remove:
            keep = [] if every_store else [s for s in remembered if s != store_real and s not in stale]
        else:
            keep = [s for s in remembered if s not in stale and s != store_real] + [store_real]
        if keep != remembered or (not remove and targets.get(store_real) != installed):
            if not remove:
                targets[store_real] = installed
            _save_remembered(keep, targets)

    if check_only and (total_collisions or total_broken or total_moved):
        print("check failed: %d collision(s), %d broken symlink(s), %d link(s) at a previous location of the store "
              "(run install.sh to relink them)" % (total_collisions, total_broken, total_moved), file=sys.stderr)
        return EXIT_REFUSED
    if refused:
        hint = " On Windows, turn on Developer Mode or run as administrator." if os.name == "nt" else ""
        print("skills_link: %d link(s) could not be created (%s).%s Fix the cause and run install.sh again."
              % (len(refused), "; ".join(sorted(set(refused))), hint), file=sys.stderr)
        return EXIT_ERROR
    if not dry and not remove and total_collisions:
        print("skills_link: %d collision(s) remain; those skills were not linked" % total_collisions, file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_OK


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Link Skill-Forge skills into installed coding agents.")
    p.add_argument("--store", help="Path to skills store")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--check", action="store_true",
                   help="Read-only check; exit 2 on collisions, broken symlinks or links left at a previous location")
    p.add_argument("--remove", action="store_true", help="Remove only symlinks pointing into this store")
    p.add_argument("--all", action="store_true", dest="every_store",
                   help="With --remove: also remove the links of every other store this machine linked from")
    args = p.parse_args(argv)
    if args.every_store and not args.remove:
        p.error("--all only goes with --remove")
    return run_link(paths.store_dir(args.store), dry_run=args.dry_run, remove=args.remove,
                    check_only=args.check, every_store=args.every_store)


if __name__ == "__main__":
    sys.exit(main())
