"""Map native hook events to opaque task IDs without retaining prompts, paths or tool results."""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from pathlib import Path

import kit_io
import paths
import task_reviews


def native_harness(payload: dict) -> str:
    """Grok Build also reads Claude-compatible hook definitions."""
    if ((os.getenv("GROK_HOOK_EVENT") and not payload.get("hook_event_name"))
            or (payload.get("hookEventName") and ("promptId" in payload or "sessionId" in payload))):
        return "grok"
    return "claude-code"


def native_session(payload: dict) -> str:
    sid = payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId")
    return sid if isinstance(sid, str) else ""


def tool_events(harness: str, payload: dict) -> list[dict]:
    # Avoid loading a shell parser on the prompt path.
    from tool_events import tool_events as extract
    return extract(harness, payload)


def _digest(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts).encode("ascii")).hexdigest()


def _pointer(harness: str, session: str) -> Path:
    return paths.state_dir() / "review-tasks" / _digest(harness, session)


def _native_task(harness: str, session: str, *, fresh: bool, create: bool = True) -> str:
    # Without a session ID there is no safe way to share a pointer across calls.
    if not session:
        return uuid.uuid4().hex if create else ""
    pointer = _pointer(harness, session)
    if not create and not pointer.parent.is_dir():
        return ""
    with kit_io.exclusive_lock(pointer.parent / ".lock"):
        if not fresh and pointer.is_file() and not pointer.is_symlink():
            task = pointer.read_text(encoding="ascii", errors="replace")
            if task_reviews.TASK.fullmatch(task):
                return task
        if not create:
            return ""
        task = uuid.uuid4().hex
        kit_io.atomic_write_text(pointer, task)
        return task


def _interruption_status(payload: dict) -> str:
    event = payload.get("hookEventName") or payload.get("hook_event_name") or os.getenv("GROK_HOOK_EVENT")
    return {"permissiondenied": "blocked", "posttoolusefailure": "interrupted"}.get(
        str(event).lower().replace("_", ""), ""
    )


def is_interruption(payload: dict) -> bool:
    """Never count a refused operation as a tool use, even if it cannot be attributed."""
    return bool(_interruption_status(payload))


def interruption(harness: str, payload: dict) -> dict | None:
    """Bind a Grok refusal to an existing task, without opening or resuming a session."""
    status = _interruption_status(payload)
    session = native_session(payload)
    if not status or harness != "grok" or not session:
        return None
    task = _native_task(harness, session, fresh=False, create=False)
    if not task:
        return None
    from interrupted_review import target
    match = target(payload, session, task)
    if not match:
        return None
    skill, store = match
    return dict(harness=harness, session=session, task=task, skill=skill, store=store, status=status)


def begin(harness: str, session: str) -> str:
    """Start a fresh task even when a prompt repeats within the same session."""
    return _native_task(harness, session, fresh=True)


def current(harness: str, session: str) -> str:
    """A session may start with a skill call and no prompt event."""
    return _native_task(harness, session, fresh=False)


def end(harness: str, session: str) -> None:
    if session:
        pointer = _pointer(harness, session)
        if pointer.parent.is_dir():
            with kit_io.exclusive_lock(pointer.parent / ".lock"):
                pointer.unlink(missing_ok=True)


def external_task(harness: str, session: str, turn: str) -> str:
    return _digest(harness, session, turn)[:32]


def external(harness: str, payload: dict) -> tuple[str, str, str, str] | None:
    """Extract session, task, skill and source from a successful Cursor or Hermes tool call."""
    if not isinstance(payload, dict):
        return None
    if harness == "hermes":
        session, turn = payload.get("session_id"), payload.get("turn_id")
        skill, via = payload.get("skill"), payload.get("via")
    elif harness == "cursor":
        session, turn = payload.get("conversation_id"), payload.get("generation_id")
        tool, args = payload.get("tool_name"), payload.get("tool_input")
        if not isinstance(args, dict):
            return None
        if tool == "Read":
            path = args.get("file_path") or args.get("path")
            if not isinstance(path, str):
                return None
            parts = path.replace("\\", "/").split("/")
            if len(parts) < 3 or parts[-3].lower() != "skills" or parts[-1].lower() != "skill.md":
                return None
            skill, via = parts[-2], "read"
        elif tool == "Skill":
            name = args.get("skill") or args.get("name")
            if not isinstance(name, str):
                return None
            skill, via = name.rsplit(":", 1)[-1], "invoke"
        else:
            return None
    else:
        return None
    if not all(isinstance(value, str) and value.strip() for value in (session, turn, skill)):
        return None
    if via not in ("read", "invoke") or not task_reviews.SAFE_SKILL_NAME_RE.fullmatch(skill):
        return None
    return session, external_task(harness, session, turn), skill, via
