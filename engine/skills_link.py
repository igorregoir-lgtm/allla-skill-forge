#!/usr/bin/env python3
"""Safe per-skill global symlinker across Claude Code, Codex, Grok CLI, Antigravity, and Hermes.

Never replaces whole tool directories, never overwrites a user's own local skill on name collision,
and always surfaces collisions and pruned broken symlinks visibly.
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path
from typing import List, Optional, Tuple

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
    if Path(parent_real) != Path(store_real):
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


def _load_remembered():
    """Accept both older registries. Never fall back to guessed paths on a damaged record."""
    record = paths.linked_stores_path()
    try:
        try:
            info = record.lstat()
        except FileNotFoundError:
            return [], {}, {}, ""
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1024 * 1024
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise ValueError("unsafe registry")
        data = json.loads(record.read_text(encoding="utf-8"))
        stores = data.get("stores") if isinstance(data, dict) else None
        if (not isinstance(stores, list) or not all(isinstance(s, str) and Path(s).is_absolute() for s in stores)
                or len(set(map(Path, stores))) != len(stores)):
            raise ValueError("not {stores: [...]}")
        targets = data.get("targets", {})
        if not isinstance(targets, dict) or set(targets).difference(stores) or any(
                not isinstance(labels, list) or not all(isinstance(v, str) and v in paths.TOOL_SKILL_DIRS for v in labels)
                or len(set(labels)) != len(labels) for labels in targets.values()):
            raise ValueError("invalid installation targets")
        saved = data.get("destinations", {})
        if not isinstance(saved, dict) or any(
                not isinstance(pins, dict) or key not in targets or set(pins) != set(targets[key])
                for key, pins in saved.items()):
            raise ValueError("invalid installation folders")
        return stores, targets, saved, ""
    except (OSError, ValueError) as exc:
        return None, {}, {}, "%s cannot be read (%s): check the installation record before relinking" % (
            record, exc.__class__.__name__)


def _save_remembered(stores, targets, saved):
    registry = {"stores": stores, "targets": {k: v for k, v in targets.items() if k in stores},
                "destinations": {k: v for k, v in saved.items() if k in stores}}
    kit_io.atomic_write_text(paths.linked_stores_path(), json.dumps(registry, indent=2) + "\n", mode=0o600)


def _directory(path: Path) -> list[int]:
    """Reject redirects, including Windows junctions, before resolving or creating anything."""
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise ValueError("expected a local absolute path")
    for entry in (*reversed(path.parents), path):
        info = entry.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("redirected folder")
    return [info.st_dev, info.st_ino]


def _pin(target: Path, store: Path) -> dict:
    return {"path": str(target), "directory": _directory(target), "store": _directory(store)}


def _live_link(target: Path, key: str) -> bool:
    return any(_points_into(child, key, child.name) and (child / "SKILL.md").is_file()
               and (child / "SKILL.md").samefile(Path(key) / child.name / "SKILL.md")
               for child in target.iterdir())


class DestinationError(ValueError):
    """Only fixed tool names and messages may reach an application receipt."""

    def __init__(self, label, problem="cannot verify the installed folder"):
        self.label = label
        self.conflict = problem in ("local skill collision", "unexpected skill link")
        super().__init__(f"{label}: {problem}. Check the original installation")


def _verified_folder(label, current, key, pin, *, removing=False):
    try:
        if pin is None and current is not None:  # A legacy label cannot vouch for an empty folder.
            _directory(current)
            if _live_link(current, key):
                return current
        elif isinstance(pin, dict) and isinstance(pin.get("path"), str):
            target = Path(pin["path"])
            suffix = paths.TOOL_SKILL_DIRS[label]
            if (Path(*target.parts[-len(suffix.parts):]) == suffix
                    and pin.get("directory") == _directory(target)):
                # Uninstall only unlinks exact symlinks. Their old store may have moved.
                if removing and not Path(key).exists():
                    return target
                if pin.get("store") == _directory(Path(key)) and (target == current or _live_link(target, key)):
                    return target
    except (OSError, ValueError, RuntimeError):
        pass
    raise DestinationError(label)


def _installed_folders(key, targets, saved, recovered=None, *, removing=False):
    try:
        current = {label: folder for folder, label in paths.global_tool_targets()}
    except (OSError, RuntimeError, ValueError):
        # A review window may not have a usable home. Only verified installations qualify.
        current = {}
    if key not in targets:  # Earliest versions recorded only the store.
        result = []
        for label, folder in current.items():
            if folder.is_dir() and not folder.is_symlink():
                _directory(folder)
                if _live_link(folder, key):
                    result.append((folder, label))
        return result
    result = []
    for label in targets[key]:
        pin = saved.get(key, {}).get(label)
        if key in saved and pin is None:
            raise DestinationError(label)
        target = _verified_folder(label, current.get(label), key, pin, removing=removing)
        if recovered is not None and current.get(label) != target:
            recovered.append(label)
        result.append((target, label))
    return result


def linked_destinations(store: Path, recovered=None) -> List[Tuple[Path, str]]:
    """Resolve only the selected store. Never search other profiles or change process settings."""
    stores, targets, saved, error = _load_remembered()
    if error:
        raise ValueError("cannot verify linked-stores.json")
    key = next((s for s in stores if Path(s) == store), None)
    if key is None:
        return []  # Native plugins and unlinked stores have no global links to create.
    return _installed_folders(key, targets, saved, recovered)


def run_link(
    store: Path, dry_run: bool = False, remove: bool = False, check_only: bool = False, every_store: bool = False
) -> int:
    if not store.is_dir():
        print("skills_link: store not found: %s" % store, file=sys.stderr)
        return EXIT_ERROR
    store_real = os.path.realpath(str(store))
    skills = _skills_in(store)
    dry = dry_run or check_only
    remembered, targets, saved, record_problem = _load_remembered()
    # A reinstall from a process that cannot see all the agents must not forget them.
    pins = saved.get(store_real, {}).copy()
    if record_problem:
        print("skills_link: %s" % record_problem, file=sys.stderr)
        return EXIT_REFUSED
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

    # Preflight every registered location before removing even the first link.
    keys = [k for k in remembered if every_store or Path(k) == Path(store_real) or k in stale]
    if remove and keys:
        tools = list(dict.fromkeys(pair for k in keys
                                   for pair in _installed_folders(k, targets, saved, removing=True)))
    else:
        tools = paths.global_tool_targets()

    for target, label in tools:
        parent = target.parent.parent if label == "Hermes" and not target.parent.exists() else target.parent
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
        try:
            _directory(target if target.exists() else parent)
        except (OSError, ValueError):
            print("  %-13s SKIPPED: unsafe or unavailable folder" % label)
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
                    os.symlink(str(Path(store_real) / name), str(dst), target_is_directory=True)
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

        # A failed replacement must not displace a working profile in the registry.
        if not dry and (label not in pins or not (collided or unlinked)):
            pins[label] = _pin(target.resolve(strict=True), Path(store_real))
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

    if remove and total_collisions:
        return EXIT_REFUSED
    if not dry:
        if remove:
            keep = [] if every_store else [s for s in remembered if s != store_real and s not in stale]
        else:
            keep = [s for s in remembered if s not in stale and s != store_real] + [store_real]
        if keep != remembered or (not remove and saved.get(store_real) != pins):
            if not remove:
                targets[store_real] = list(pins)
                saved[store_real] = pins
            _save_remembered(keep, targets, saved)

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
    try:
        return run_link(paths.store_dir(args.store), dry_run=args.dry_run, remove=args.remove,
                        check_only=args.check, every_store=args.every_store)
    except (ValueError, OSError) as exc:
        print("skills_link: %s" % exc, file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
