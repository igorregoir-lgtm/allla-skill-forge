#!/usr/bin/env python3
"""Canonical path resolver for Skill-Forge Kit (zero hardcoded user paths)."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple


def kit_root() -> Path:
    env_root = os.environ.get("SKILLFORGE_ROOT") or os.environ.get("PLUGIN_ROOT") or os.environ.get("CLAUDE_PLUGIN_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    env_data = os.environ.get("SKILLFORGE_DATA") or os.environ.get("PLUGIN_DATA")
    if env_data:
        return Path(env_data).expanduser().resolve()
    return (Path.home() / ".skillforge").resolve()


def state_dir() -> Path:
    env_state = os.environ.get("SKILLFORGE_STATE")
    if env_state:
        return Path(env_state).expanduser().resolve()
    return data_dir() / "state"


def _temporary_roots():
    # On macOS gettempdir() normally points into /var/folders, but a shell
    # rehearsal can also use /tmp. Resolve aliases on both sides of the check.
    roots = [Path(tempfile.gettempdir())]
    if os.name == "nt":
        roots.extend(Path(os.environ[k]) for k in ("TEMP", "TMP") if os.environ.get(k))
    else:
        roots.extend((Path("/tmp"), Path("/var/tmp")))
    return {p.resolve() for p in roots if p.is_absolute() and p.parent != p}


def follow_up_allowed() -> bool:
    """Only persistent queues may send automatic notices or ask for a second opinion."""
    if os.environ.get("SKILLFORGE_REHEARSAL", "").strip().lower() in ("1", "on", "yes", "true"):
        return False
    try:
        # STATE can point elsewhere even when DATA contains the user's saved preferences.
        # A plugin or custom installation need not have an installer record.
        state = state_dir().resolve()
        folders = (data_dir(), state, (state / "proposals").resolve())
        return not any(folder.is_relative_to(root) for root in _temporary_roots() for folder in folders)
    except (OSError, RuntimeError, ValueError):
        return False


def _installed_store() -> Optional[Path]:
    """A universal installation selects one store. Other kit roots retain their own defaults."""
    record = data_dir() / "active-store.json"
    try:
        info = record.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 65536:
        raise ValueError("Unsafe active-store.json. Run install.sh again with --store.")
    saved = json.loads(record.read_text(encoding="utf-8"))
    if (not isinstance(saved, dict) or set(saved) != {"root", "store"}
            or not all(isinstance(v, str) and Path(v).is_absolute() for v in saved.values())):
        raise ValueError("Invalid active-store.json. Run install.sh again with --store.")
    if Path(saved["root"]) != kit_root():
        return None
    store = Path(saved["store"])
    # A missing store is still the intended destination. Never fall through to another one.
    if store.resolve() != store:
        raise ValueError("The installed store was redirected. Run install.sh again with --store.")
    return store


def store_dir(explicit: Optional[str] = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_store = os.environ.get("SKILLFORGE_STORE")
    if env_store:
        return Path(env_store).expanduser().resolve()
    installed = _installed_store()
    if installed is not None:
        return installed
    user_store = data_dir() / "skills"
    if user_store.is_dir() and any((user_store / d / "SKILL.md").is_file() for d in os.listdir(user_store)):
        return user_store.resolve()
    return (kit_root() / "skills").resolve()


# How many older generations of a telemetry file are kept once it rotates (RF-31).
ROTATED_GENERATIONS = 2


def telemetry_files(name: str) -> List[Path]:
    """The telemetry file `name` and its rotated generations that exist, oldest first."""
    base = state_dir() / name
    older = [base.with_name("%s.%d" % (base.name, i)) for i in range(ROTATED_GENERATIONS, 0, -1)]
    return [p for p in older + [base] if p.is_file()]


def ledger_path() -> Path:
    """The hash-chained ledger of proposal events (RF-29); its anchor sits next to it."""
    return state_dir() / "ledger.jsonl"


def skill_log_path() -> Path:
    env_log = os.environ.get("SKILLFORGE_LOG")
    if env_log:
        return Path(env_log).expanduser().resolve()
    return data_dir() / "SKILL-LOG.md"


def results_path(explicit: Optional[str] = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_res = os.environ.get("SKILLFORGE_RESULTS")
    if env_res:
        return Path(env_res).expanduser().resolve()
    return data_dir() / "stocktake-results.json"


def linked_stores_path() -> Path:
    """The stores skills_link.py has linked from on this machine, so a moved kit can be relinked (RF-34)."""
    return data_dir() / "linked-stores.json"


def match_index_path() -> Path:
    return data_dir() / "skill-match-index.json"


TOOL_SKILL_DIRS = {
    "Claude Code": Path(".claude/skills"),
    "Codex": Path(".codex/skills"),
    "Grok CLI": Path(".grok/skills"),
    "Antigravity": Path(".gemini/config/skills"),
    "Hermes": Path("skills/skill-forge"),  # Relative to the selected Hermes profile.
}


def global_tool_targets(home: Optional[Path] = None) -> List[Tuple[Path, str]]:
    h = (home or Path.home()).expanduser().resolve()
    profile = os.environ.get("HERMES_HOME") if home is None else None
    hermes = Path(profile).expanduser() if profile else h / ".hermes"
    if not hermes.is_absolute() or ".." in hermes.parts:
        raise ValueError("Use an absolute path for HERMES_HOME.")
    # macOS aliases for the system temporary directories, including profiles under /var/folders.
    if sys.platform == "darwin" and hermes.parts[1:2] in (("var",), ("tmp",)):
        hermes = Path("/private").joinpath(*hermes.parts[1:])
    return [((hermes if name == "Hermes" else h) / suffix, name) for name, suffix in TOOL_SKILL_DIRS.items()]


if __name__ == "__main__":
    # install.sh passes native arguments on Windows too. Record the canonical directory only
    # after a successful installation, independently of the linker's multi-store history.
    import argparse
    import kit_io

    parser = argparse.ArgumentParser(description="Remember the store selected by install.sh.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--select", metavar="STORE")
    action.add_argument("--forget", metavar="STORE")
    action.add_argument("--forget-all", action="store_true")
    args = parser.parse_args()
    target = data_dir() / "active-store.json"
    if args.select == "" or args.forget == "":
        parser.error("Supply a nonempty store path.")
    try:
        if target.is_symlink():
            parser.error("Refusing to change a linked active-store.json.")
        if args.select:
            store = store_dir(args.select)
            if not store.is_dir():
                parser.error("Cannot save the selected store. Check the directory and active-store.json.")
            kit_io.atomic_write_text(target, json.dumps({"root": str(kit_root()), "store": str(store)}) + "\n")
        elif args.forget_all or _installed_store() == store_dir(args.forget):
            target.unlink(missing_ok=True)
    except (OSError, ValueError) as exc:
        parser.error("Cannot update active-store.json (%s)" % exc)
