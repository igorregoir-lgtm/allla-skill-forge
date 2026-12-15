#!/usr/bin/env python3
"""Canonical path resolver for Skill-Forge Kit (zero hardcoded user paths)."""
from __future__ import annotations

import os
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


def store_dir(explicit: Optional[str] = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_store = os.environ.get("SKILLFORGE_STORE")
    if env_store:
        return Path(env_store).expanduser().resolve()
    user_store = data_dir() / "skills"
    if user_store.is_dir() and any((user_store / d / "SKILL.md").is_file() for d in os.listdir(user_store)):
        return user_store
    return kit_root() / "skills"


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


def global_tool_targets(home: Optional[Path] = None) -> List[Tuple[Path, str]]:
    h = (home or Path.home()).expanduser().resolve()
    return [
        (h / ".claude" / "skills", "Claude Code"),
        (h / ".codex" / "skills", "Codex"),
        (h / ".grok" / "skills", "Grok CLI"),
        (h / ".gemini" / "config" / "skills", "Antigravity"),
        (h / ".hermes" / "skills" / "skill-forge", "Hermes"),
    ]
