#!/usr/bin/env python3
"""Portable session telemetry, correction detection, proposal queue, and hook adapters.

Supports both Antigravity (PreInvocation / PostToolUse / Stop, camelCase stdin JSON)
and Claude Code (SessionStart / UserPromptSubmit / PostToolUse / SessionEnd).
Zero external dependencies; pure Python 3.9+ stdlib (POSIX + Windows lock fallback).
"""
from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, ContextManager, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_apply  # noqa: E402
import approval_continuity  # noqa: E402
import edit_effectiveness  # noqa: E402
import failure_evidence  # noqa: E402
import functional_cases  # noqa: E402
import functional_tests  # noqa: E402
import kit_io  # noqa: E402
import ledger  # noqa: E402
import mac_notice  # noqa: E402
import notice_state  # noqa: E402
import outcome_review  # noqa: E402
import paths  # noqa: E402
import preferences  # noqa: E402
import proposal_acceptance  # noqa: E402
import proposal_review  # noqa: E402
import review_hooks  # noqa: E402
import second_opinion  # noqa: E402
import skill_match  # noqa: E402
import skills_link  # noqa: E402
import task_reviews  # noqa: E402
import test_preparation  # noqa: E402
import usage  # noqa: E402
import work_sources  # noqa: E402
from review_window import ask as _ask_review, ask_application as _ask_application  # noqa: E402
from exitcodes import EXIT_ERROR, EXIT_REFUSED  # noqa: E402

# Telemetry growth (RF-31): a prompt reads only the end of a file, and a file rotates past this size.
TELEMETRY_ROTATE_BYTES = 4 * 1024 * 1024
TAIL_BYTES = 256 * 1024

# Prompt text (RF-30) stays off the disk unless the user sets this variable to exactly "1".
LOG_PROMPTS_ENV = "SKILLFORGE_LOG_PROMPTS"
# What a hook may have kept of a prompt, by file: the field, and which records carry it.
PROMPT_TEXT_FIELDS: Tuple[Tuple[str, str, Callable[[Dict[str, Any]], bool]], ...] = (
    ("observations.jsonl", "note", lambda rec: rec.get("source") == "correction_hook"),
    ("skill-match-gaps.jsonl", "prompt_preview", lambda rec: True),
)

CORRECTION_RE = re.compile(
    r"\b(wrong|incorrect|no,\s+do|instead\s+of|that\s+failed|stop\s+doing|don't\s+do|"
    r"errado|nao\s+e\s+isso|não\s+é\s+isso|em\s+vez\s+de|na\s+verdade|quebrou|falhou)\b",
    re.IGNORECASE,
)
SKILL_PATH_RE = re.compile(r"(?:^|/)skills/([a-z0-9][a-z0-9_-]*)/SKILL\.md\Z", re.IGNORECASE)
# A skill name is third-party text. Only a name of this shape is echoed into a hook notice,
# because the host agent reads hook output as part of its own context.
SAFE_SKILL_NAME_RE = task_reviews.SAFE_SKILL_NAME_RE

# The agent can assess any useful change. The engine can also check a bounded set of outcomes.
TASK_REVIEW = (
    "Before finishing each task, review every skill actually used, even when the task succeeded without feedback. "
    "Wait for the result. Compare it with the instructions and your actual answer. "
    "If you corrected or supplemented an output, check whether the skill needs a reusable fix. "
    "Ignore incidental reads. Never substitute a correction to the answer for a review of the skill. "
    "If no use was captured, run --use --skill NAME and keep the returned task ID. "
    "For each used skill record --reviewed --task ID --skill NAME --reason with a specific check and result "
    "when no improvement is needed. For suggestions include --task ID on --propose. "
    "If you find a useful, repeatable improvement, propose it now without waiting for a request. "
    "Check --pending --json with Skill-Forge's engine/session_learning.py to avoid duplicates. "
    "Consult --work-context for the project graph, repository and relevant sessions. Explain the change in "
    "plain language and what a real task gains. Challenge the idea, using a second agent when available. "
    "Test an isolated candidate and include the case and result in --tested. Prepare the exact edit with "
    "--instruction or --change-from for automatic checks, application and sync after human approval. "
    "Include its reproducible acceptance case via --acceptance-from (decision, steps, routing) or "
    "--acceptance-python with a failing example and an unchanged control. Check effect_verified separately. "
    "Use --propose with --benefit, --recommendation approve or reject and --reason for human approval. "
    "If sources or a second agent are unavailable, use the current task and still save the suggestion. "
    "When automatic_notices is false, continue assessing skills and preparing changes silently. "
    "Do not announce proposals from this queue unless asked. "
    "Omit private details. Never approve or edit skills during review. Use --suggestion-only for ideas "
    "without an edit. After acceptance read --receipt SLUG --json. Only functional_verified=true proves a functional test passed on installation. Never repeat a completed edit."
)

# Blocks a host pastes into the prompt (T-32): reminders and messages from the host or from other
# sessions, and automatic notices. None of it is what the user asked, so none of it routes or reads as
# a correction. A tag name ends at a space, ">" or "/", so "<system-reminder-x>" is not one of them.
HOST_BLOCK_TAGS = (
    r"system-reminder|cross-session-message|task-notification|ci-monitor[\w-]*|side-sessions-event|"
    r"agent-message|local-command[\w-]*|bash-input|bash-stdout|bash-stderr|scheduled-task|"
    r"create-pr-command|command-message|command-name|heartbeat"
)
# Pasted text routes (a paste can be the whole request), but a correction is only what the user wrote.
PASTED_TAGS = "pasted_content"
COMMAND_ARGS_TAG_RE = re.compile(r"</?command-args(?=[\s>/])[^>]*>", re.IGNORECASE)
NOTICE_PREFIXES = ("[system notification",)


def _block_rules(tags: str) -> Tuple["re.Pattern[str]", "re.Pattern[str]", "re.Pattern[str]"]:
    end = r"(?=[\s>/])"
    return (
        re.compile(r"<(%s)%s[^>]*>.*?</\1%s[^>]*>" % (tags, end, end), re.S | re.I),  # a whole block
        re.compile(r"^.*?</(?:%s)%s[^>]*>" % (tags, end), re.S | re.I),  # a closing tag alone: all before it
        # An opening tag alone counts only at the start of a line: "explain the <tag> tag" is a request.
        re.compile(r"(?:\A|\n)[ \t]*<(?:%s)%s[^>]*>.*\Z" % (tags, end), re.S | re.I),
    )


_HOST_BLOCK_RULES = _block_rules(HOST_BLOCK_TAGS)
_PASTED_RULES = _block_rules(PASTED_TAGS)


def _strip_blocks(text: str, rules: Tuple["re.Pattern[str]", ...]) -> str:
    for rule in rules:
        text = rule.sub("", text)
    return text.strip()


def user_text(prompt: str) -> Tuple[str, str]:
    """(the text to route, the words the user wrote themself). Both empty for a prompt made only of
    host blocks or a system notice."""
    routed = COMMAND_ARGS_TAG_RE.sub("", _strip_blocks(prompt, _HOST_BLOCK_RULES)).strip()
    if routed.lower().startswith(NOTICE_PREFIXES):
        routed = ""
    return routed, _strip_blocks(routed, _PASTED_RULES)


# Proposal lifecycle: the decisions each status may still receive. A proposal that was
# already applied is final whatever this table says (see cmd_decide).
DECISION_TRANSITIONS: Dict[str, frozenset] = {
    "pending": frozenset({"accepted", "rejected"}),
    # An acceptance can be withdrawn until it is applied. A rejection is final: whoever wants
    # the idea back makes a new proposal, so one record never swings back and forth.
    "accepted": frozenset({"rejected"}),
    "rejected": frozenset(),
}
# The table is also the list of statuses a proposal file may carry: anything else is damage.
KNOWN_STATUSES = frozenset(DECISION_TRANSITIONS)
# A step of a proposal waits under this name, next to its final one, until its event is in the ledger.
STAGED_PREFIX = ".staged-"

# A decision carries the name of a person and a reason. The command line cannot prove who typed
# them: these checks stop the honest mistakes (no name, a placeholder copied from the docs, an
# agent signing as itself). The gate an agent cannot pass is a human review enforced by the
# git host, see templates/CODEOWNERS.
MIN_REASON_CHARS = 10
PLACEHOLDER_RE = re.compile(r"<[^>]*>|[\W_]*")
NOT_A_PERSON_WORDS = frozenset({
    "agent", "agente", "ai", "anthropic", "antigravity", "assistant", "bot", "chatgpt", "claude", "cli", "code",
    "codex", "copilot", "cursor", "devin", "fable", "gemini", "gpt", "grok", "haiku", "jules", "hermes", "llm", "model", "claudecode",
    "openai", "opus", "skill", "forge", "sonnet", "steward",
    "admin", "anonymous", "gestor", "human", "maintainer", "me", "nobody", "owner", "reviewer", "someone", "the",
    "unknown", "user", "usuario",
})

# What each Antigravity hook must print for the host to carry on when the hook itself fails.
_HOOK_FALLBACK_OUTPUT = {
    "agy_invocation": '{"injectSteps": [], "terminationBehavior": ""}',
    "agy_tool": "{}",
    "cursor_tool": "{}",
    "hermes_tool": "{}",
    "agy_stop": '{"decision": "allow"}',
}


RETRY_DELAYS = (5, 30, 120, 600)


def _retry_now():
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:48] or "proposal"


def _state_lock(*, read_only: bool = False) -> ContextManager[None]:
    """The lock every writer of the state folder holds: telemetry, proposals and the ledger."""
    return kit_io.exclusive_lock(paths.state_dir() / ".lock", read_only=read_only)


@contextlib.contextmanager
def _queue_lock():
    """The state lock for a command that changes the queue. What an interrupted command left is
    finished or discarded first, so the command starts from a ledger and files that agree."""
    with _state_lock():
        _settle_interrupted()
        yield


def _application_lock():
    # Installers acquire this before the state lock. Reviewing another card never needs it.
    return kit_io.exclusive_lock(paths.state_dir() / ".application.lock")


def _atomic_write_json(target: Path, payload: Dict[str, Any]) -> None:
    kit_io.atomic_write_text(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _rotate(target: Path) -> None:
    """Shifts name -> name.1 -> name.2 ...; the oldest generation past the kept count is replaced."""
    for i in range(paths.ROTATED_GENERATIONS, 0, -1):
        newer = target if i == 1 else target.with_name("%s.%d" % (target.name, i - 1))
        if newer.exists():
            os.replace(newer, target.with_name("%s.%d" % (target.name, i)))


def _append_jsonl(filename: str, record: Dict[str, Any]) -> None:
    with _state_lock():
        _append_locked(filename, record)


def _append_locked(filename: str, record: dict) -> None:
    line = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
    target = paths.state_dir() / filename
    size = target.stat().st_size if target.is_file() else 0
    if size and size + len(line) > TELEMETRY_ROTATE_BYTES:
        _rotate(target)
    with open(target, "ab") as fh:
        fh.write(line)


def _parse_jsonl(text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                out.append(obj)
        except ValueError:
            continue
    return out


def _read_jsonl(filename: str) -> List[Dict[str, Any]]:
    """Every record of a telemetry file, its rotated generations first. For commands, not hooks."""
    out: List[Dict[str, Any]] = []
    for path in paths.telemetry_files(filename):
        out.extend(_parse_jsonl(path.read_text(encoding="utf-8", errors="replace")))
    return out


def _read_jsonl_tail(filename: str) -> List[Dict[str, Any]]:
    """The newest records of a telemetry file: at most TAIL_BYTES read from the end, across a rotation.

    A hook runs on every prompt, so it never reads a whole file that only grows."""
    budget = TAIL_BYTES
    chunks: List[bytes] = []
    for path in reversed(paths.telemetry_files(filename)):
        if budget <= 0:
            break
        with open(path, "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            start = max(0, size - budget)
            fh.seek(start)
            data = fh.read()
        budget -= len(data)
        if start > 0:
            # The window opened in the middle of a line: that partial line is not a record.
            data = data.split(b"\n", 1)[1] if b"\n" in data else b""
        chunks.append(data)
    return _parse_jsonl(b"\n".join(reversed(chunks)).decode("utf-8", "replace"))


def _proposals_dir(create: bool = False) -> Path:
    d = paths.state_dir() / "proposals"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def _read_stdin_json() -> Dict[str, Any]:
    if sys.stdin.isatty():
        return {}
    # Host JSON arrives as UTF-8, even when a Windows console uses a legacy code page.
    raw = getattr(sys.stdin, "buffer", sys.stdin).read().strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _recent_skill_for_session(session_id: str, harness: str = "") -> Optional[str]:
    if not session_id:
        return None
    for rec in reversed(_read_jsonl_tail("skills-used.jsonl")):
        if harness and rec.get("harness") not in (None, "", harness):
            continue
        if rec.get("session") == session_id and rec.get("skill"):
            return str(rec["skill"])
    return None


def _scan_proposals() -> Tuple[List[Dict[str, Any]], List[str]]:
    """Returns the readable proposals and the names of the files that could not be read as one.

    A damaged file is reported, never skipped in silence: a proposal that vanishes from the
    queue would look exactly like a proposal nobody ever made.
    """
    items: List[Dict[str, Any]] = []
    unreadable: List[str] = []
    pdir = _proposals_dir(create=False)
    if not pdir.is_dir():
        return items, unreadable
    for p in sorted(pdir.glob("*.json")):
        if p.name.startswith("."):
            continue  # a staged step (see _commit), or a temporary file an atomic write left
        try:
            obj = ledger.loads(p.read_text(encoding="utf-8"))
            ledger.canon(obj)
        except (OSError, ValueError, RecursionError):
            unreadable.append(p.name)
            continue
        if (not isinstance(obj, dict) or not isinstance(obj.get("slug", ""), str)
                or not isinstance(obj.get("applied", False), bool)
                or not isinstance(obj.get("status"), str)
                or obj["status"] not in KNOWN_STATUSES):
            # No valid status means nobody can say where the proposal stands: it is damage,
            # not a pending proposal that the queue would then hide and --decide would accept.
            unreadable.append(p.name)
            continue
        obj["slug"] = obj.get("slug") or p.stem
        obj["_file"] = str(p)
        items.append(obj)
    return items, unreadable


def _load_proposals() -> List[Dict[str, Any]]:
    return _scan_proposals()[0]


def _find_single_proposal(slug_query: str) -> Optional[Dict[str, Any]]:
    if not slug_query:
        print("expected non-empty proposal slug", file=sys.stderr)
        return None
    # A missing file for X must never redirect a human decision to X-2.
    matches = [p for p in _load_proposals() if p["slug"] == slug_query]
    if len(matches) != 1:
        print("expected 1 exact match for %r, found %d. Use the full proposal ID" %
              (slug_query, len(matches)), file=sys.stderr)
        return None
    return matches[0]


def _has_advice(prop: dict) -> bool:
    return any(k in prop for k in ("review", "context", "advice", "change", "application"))


def _test_suggestion_store(prop: dict) -> str:
    advice = prop.get("advice")
    return advice.get("test_store", "") if isinstance(advice, dict) else ""


def _job(prop: dict) -> dict:
    """A direct vote reserves a turn before it has an application receipt.
    Both --retry and --resume may finish it under the installation lock.
    A worker job, including a scheduled retry, belongs to --resume alone.
    """
    return prop.get("inline_job", prop.get("application", {}))


def _projection(prop: Dict[str, Any]) -> Dict[str, Any]:
    """What a proposal file says, in the terms the ledger records. The text is kept as its hash."""
    state = {
        "kind": str(prop.get("kind") or ""),
        "skill": str(prop.get("skill") or ""),
        "title": str(prop.get("title") or ""),
        "text_sha": hashlib.sha256(str(prop.get("text") or "").encode("utf-8")).hexdigest(),
        "status": prop.get("status"),
        "applied": prop.get("applied") is True,
        "decided_by": str(prop.get("decided_by") or ""),
        "decision_reason": str(prop.get("decision_reason") or ""),
    }
    # Preserve the original projection for 1.x. Never copy personal evidence into ledger lines.
    if _has_advice(prop):
        details = {k: prop[k] for k in ("context", "review", "advice") if k in prop}
        state["review_sha"] = hashlib.sha256(ledger.canon(details)).hexdigest()
    if "change" in prop:
        state["change_sha"] = hashlib.sha256(ledger.canon({"change": prop["change"]})).hexdigest()
    # Bind the kind as well as the destination. Substituting a direct job for a
    # queued one must fail verification. Existing receipts keep the same digest.
    job = {key: prop[key] for key in ("application", "inline_job") if key in prop}
    if job:
        state["application_sha"] = hashlib.sha256(ledger.canon(job)).hexdigest()
    return state


def _replay(bodies: List[Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, Any]], List[str], List[str]]:
    """Each proposal's state as the ledger tells it, the slugs applied under the ledger, and problems."""
    states: Dict[str, Dict[str, Any]] = {}
    applied: List[str] = []
    problems: List[str] = []
    for number, body in enumerate(bodies):
        event, slug = body.get("event"), body.get("slug")
        if event in ("created", "adopted"):
            if slug in states or not isinstance(body.get("state"), dict):
                problems.append("ledger event %d records proposal %s a second time or without a state" % (number, slug))
                continue
            states[slug] = dict(body["state"])
        elif slug not in states:
            problems.append("ledger event %d (%s) names proposal %s, which it never created" % (number, event, slug))
        elif event == "test_prepared":
            if states[slug]["status"] not in ("pending", "accepted") or "change_sha" in states[slug]:
                problems.append("invalid test preparation for " + slug)
            states[slug]["change_sha"] = body.get("change_sha", "")
            if "application_sha" in body:
                states[slug]["application_sha"] = body["application_sha"]
        elif event in ("accepted", "rejected"):
            states[slug].update(status=event, decided_by=body.get("by", ""), decision_reason=body.get("reason", ""))
            if "application_sha" in body:
                states[slug]["application_sha"] = body["application_sha"]
            if body.get("withdrawn_job"):
                states[slug].pop("application_sha", None)
        elif event in ("applied", "application_failed", "application_started"):
            if "change_sha" in states[slug] or "application_sha" in states[slug]:
                states[slug]["application_sha"] = body.get("application_sha", "")
            if event == "applied":
                states[slug]["applied"] = True
                applied.append(str(slug))
        else:
            problems.append("ledger event %d has an unknown kind %r" % (number, event))
    return states, applied, problems


def _ledger_view(start: bool) -> Tuple[Dict[str, Dict[str, Any]], List[str], List[str]]:
    """Verifies and replays the ledger. With `start`, and only while no ledger exists, starts it by
    adopting legacy proposal files. Reviewed proposals always require their original ledger."""
    lpath = paths.ledger_path()
    if start and not lpath.exists() and not ledger.anchor_path(lpath).exists():
        items = _load_proposals()
        if any(_has_advice(prop) for prop in items):
            return {}, [], ["reviewed proposals are missing their ledger. Restore the matching backup"]
        if len({prop["slug"] for prop in items}) != len(items):
            return {}, [], ["duplicate proposal identifiers. Check the files before adoption"]
        for prop in items:
            slug = prop["slug"]
            ledger.append(lpath, {"event": "adopted", "slug": slug, "ts": _now_iso(), "state": _projection(prop)})
    problems = ledger.verify(lpath)
    if problems:
        return {}, [], ["the ledger is damaged: %s" % p for p in problems]
    return _replay(ledger.read_bodies(lpath))


def _differences(prop: Dict[str, Any], state: Dict[str, Any]) -> List[str]:
    """The fields in which a proposal file and the state the ledger tells for it disagree."""
    actual = _projection(prop)
    return sorted(k for k in state.keys() | actual.keys() if state.get(k) != actual.get(k))


def _ledger_refusal(prop: Dict[str, Any], states: Dict[str, Dict[str, Any]]) -> str:
    """Why this proposal file cannot be trusted as the ledger's projection; empty when it can."""
    slug = str(prop.get("slug") or "")
    state = states.get(slug)
    if state is None:
        return "proposal %s is not in the ledger. Check the files and restore the matching backup" % slug
    differs = _differences(prop, state)
    if differs:
        return "proposal %s differs from the ledger in %s: its file was edited by hand" % (
            slug, ", ".join(field.replace("_sha", "") for field in differs))
    return _review_refusal(prop)


def _review_refusal(prop: dict) -> str:
    if "review" in prop:
        try:
            digest = proposal_review.packet(prop, prop["context"])["case_id"]
            proposal_review.validate(prop["context"], prop["review"], digest)
        except (KeyError, ValueError, TypeError):
            return "proposal %s has an invalid independent review" % prop.get("slug", "")
    return ""


def _skill_log_names(slug: str, log_sha: str = "") -> Tuple[Optional[bool], str]:
    """Whether SKILL-LOG.md names the proposal (None when the log cannot be read), and why not."""
    log = paths.skill_log_path()
    try:
        text = log.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, "SKILL-LOG.md not found at %s" % log
    except (OSError, UnicodeDecodeError) as exc:
        return None, "SKILL-LOG.md cannot be read (%s)" % exc.__class__.__name__
    if log_sha:
        matches = sum(auto_apply.digest((line + "\n").encode()) == log_sha for line in text.splitlines())
        if matches != 1:
            return False, "proposal %s must have exactly one matching row in SKILL-LOG.md" % slug
    # A whole slug only: "...-x" must not count as logged because "...-x-2" is.
    if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(slug), text):
        return True, ""
    return False, "proposal %s was applied, but SKILL-LOG.md has no row naming it" % slug


def _queue_problems(items: list, unreadable: list, states: dict) -> List[str]:
    """Check each projection, including missing or duplicated files. Report unreadable files separately."""
    problems = []
    seen = set()
    check_ledger = ledger_started()
    for prop in items:
        slug = prop["slug"]
        if slug in seen:
            problems.append("duplicate proposal %s" % slug)
        seen.add(slug)
        if check_ledger:
            refusal = _ledger_refusal(prop, states)
            if refusal:
                problems.append(refusal)
    missing = set(states) - seen - {Path(name).stem for name in unreadable}
    problems.extend("proposal %s is in the ledger, but its file is missing" % s for s in sorted(missing))
    return problems


def _verified_snapshot():
    """Problems, ledger events and proposal files checked. Read-only: it never starts the ledger."""
    with _state_lock(read_only=True):
        states, applied, problems = _ledger_view(start=False)
        events = 0 if problems else len(ledger.read_bodies(paths.ledger_path()))
        items, unreadable = _scan_proposals()
        if not problems:
            problems.extend(_queue_problems(items, unreadable, states))
    problems += ["proposal file %s cannot be read as a proposal" % name for name in unreadable]
    if events:
        expected = {item["slug"]: item["application"].get("log_sha", "") for item in items
                    if isinstance(item.get("application"), dict)}
        for slug in applied:
            logged, why = _skill_log_names(slug, expected.get(slug, ""))
            if not logged:
                problems.append(why)
                if logged is None:
                    break
    return problems, events, items, len(unreadable)


def verify_chain() -> Tuple[List[str], int, int]:
    problems, events, items, unreadable = _verified_snapshot()
    return problems, events, len(items) + unreadable


def ledger_started() -> bool:
    """A reviewed file is itself evidence of a ledger, even after a partial restore."""
    lpath = paths.ledger_path()
    return (lpath.exists() or ledger.anchor_path(lpath).exists()
            or any(_has_advice(prop) for prop in _load_proposals()))


def cmd_verify_chain(args: argparse.Namespace) -> int:
    _settle_if_torn()
    if not ledger_started():
        waiting = len(_load_proposals())
        print("nothing to verify: no ledger yet%s" % (
            " (the next proposal or decision starts it and adopts %d proposal files)" % waiting if waiting else ""))
        return EXIT_ERROR
    try:
        problems, events, files = verify_chain()
    except OSError as exc:
        print("--verify-chain: cannot read the state (%s)" % exc.__class__.__name__, file=sys.stderr)
        return EXIT_ERROR
    print("ledger: %d events, %d proposal files, %d problems" % (events, files, len(problems)))
    for problem in problems:
        print("  [ERROR] %s" % problem)
    return EXIT_REFUSED if problems else 0


def _staged_path(target: Path) -> Path:
    return target.with_name(STAGED_PREFIX + target.name)


def _commit(target: Path, obj: Dict[str, Any], event: Dict[str, Any]) -> None:
    """One step of a proposal. The new file is staged next to its final name, the event goes to the
    ledger, and only then the staged file takes the name. The ledger line is the point of no
    return: whatever stops this half-way, _settle_interrupted finishes the step when the line is
    there and drops it when it is not."""
    staged = _staged_path(target)
    _atomic_write_json(staged, obj)
    ledger.append(paths.ledger_path(), event)
    os.replace(staged, target)


def _staged_step_is_recorded(staged: Path, slug: str, states: Dict[str, Dict[str, Any]]) -> bool:
    """Whether the ledger holds exactly the step this staged file describes, under this name."""
    try:
        obj = ledger.loads(staged.read_text(encoding="utf-8"))
        return (isinstance(obj, dict) and obj.get("slug") == slug and slug in states
                and not _differences(obj, states[slug]))
    except (ValueError, TypeError, RecursionError):
        return False


def _finishes_application(staged: Path, target: Path) -> str:
    """The command that finishes the application a staged receipt describes, or nothing when the
    staged file is no such receipt. One the ledger never recorded was staged after the effect was
    in place and checked, by a process that then died: a job of the worker goes back to the
    worker, any other one is finished by --retry, and both find the effect in place. The worker
    never replays an automatic retry that stopped half-way: it records the stop, and only then
    does --retry take the application."""
    try:
        obj = ledger.loads(staged.read_text(encoding="utf-8"))
        if not (isinstance(obj, dict) and obj.get("applied") is True and "application" in obj):
            return ""
        current = ledger.loads(target.read_text(encoding="utf-8"))
        progress = current.get("application") if isinstance(current, dict) else None
        retry = "--retry %s" % target.stem
        if isinstance(progress, dict) and progress.get("state") in ("queued", "running"):
            return "--resume and then " + retry if "retry" in progress else "--resume"
        return retry
    except (OSError, ValueError, RecursionError):
        return ""


def _settle_interrupted() -> None:
    """Runs with the exclusive state lock held. A command that stopped half-way leaves one of
    three things, and each is finished or discarded here:

    - a ledger line without its anchor: the anchor is brought up to it (ledger.reanchor);
    - a line of the review journal without its anchor: the same (task_reviews.finish_interrupted);
    - a staged proposal file (see _commit and _record_attempt): it takes its final name when the
      ledger holds exactly the step it describes, and is deleted when it does not, because then
      the step never happened. The ledger decides. A staged file is never a way around it, and
      that holds for the receipt of an application too: one the ledger never recorded is dropped,
      and the person is told that the effect may be in place.

    A damaged ledger settles nothing: the files stay as they are, for a person to look at."""
    try:
        if ledger.reanchor(paths.ledger_path()):
            print("[skill-forge] finished an interrupted write: the ledger anchor now holds its last record",
                  file=sys.stderr)
        if task_reviews.finish_interrupted():
            print("[skill-forge] finished an interrupted write: the review journal's anchor now holds its "
                  "last record", file=sys.stderr)
        pdir = _proposals_dir()
        staged = sorted(pdir.glob(STAGED_PREFIX + "*.json")) if pdir.is_dir() else []
        if not staged:
            return
        states, _, problems = _ledger_view(start=False)
        if problems:
            return
        for path in staged:
            target = path.with_name(path.name[len(STAGED_PREFIX):])
            if _staged_step_is_recorded(path, target.stem, states):
                os.replace(path, target)
                print("[skill-forge] finished an interrupted write: proposal %s" % target.stem, file=sys.stderr)
            else:
                finish = _finishes_application(path, target)
                path.unlink()
                if finish:
                    print("[skill-forge] the application of proposal %s was interrupted before its record: its "
                          "effect may already be in place. Run %s to finish it." % (target.stem, finish),
                          file=sys.stderr)
                else:
                    print("[skill-forge] discarded a step the ledger never recorded: proposal %s" % target.stem,
                          file=sys.stderr)
    except OSError as exc:
        print("[skill-forge] an interrupted write could not be settled (%s)" % exc.__class__.__name__,
              file=sys.stderr)


def _settle_if_torn() -> None:
    """For a command that only reads. When an interrupted write is waiting, the writers' lock is
    taken once so it is settled before the reading starts. A state that cannot be written, such as
    a read-only copy, is left alone: the reader then reports what it sees."""
    pdir = _proposals_dir()
    try:
        if ((pdir.is_dir() and any(pdir.glob(STAGED_PREFIX + "*.json")))
                or ledger.has_unanchored_tail(paths.ledger_path())
                or task_reviews.interrupted()):
            with _queue_lock():
                pass
    except OSError:
        pass


def _refuse_on_ledger(problems: List[str], command: str) -> int:
    for problem in problems:
        print("%s: %s" % (command, problem), file=sys.stderr)
    print("%s: nothing was changed; run --verify-chain for the whole report" % command, file=sys.stderr)
    return EXIT_REFUSED


def _work_context(args: argparse.Namespace, *, brief: bool = True) -> dict:
    """Read hints only on request, outside the prompt hooks. Keep raw sources out of the review."""
    rows, warnings = work_sources.inspect_projects(args.repository, args.graph)
    def telemetry(filename: str) -> list:
        if not args.skill and not args.session:
            return []
        try:
            current = paths.state_dir() / filename
            if ((current.exists() and not current.is_file())
                    or any(path.is_symlink() for path in paths.telemetry_files(filename))):
                raise OSError("Expected a regular telemetry file")
            records = _read_jsonl(filename)
        except (OSError, RecursionError):
            warnings.append(f"Session evidence unavailable from {filename}.")
            return []
        return [r for r in records if not args.session or r.get("session") == args.session]

    used = telemetry("skills-used.jsonl")
    observations = telemetry("observations.jsonl")
    skill = usage.skill_name({"skill": args.skill})
    for row in reversed(observations):
        if row.get("source") != "agent" or (skill and usage.skill_name(row) != skill):
            continue
        note = row.get("note")
        if not isinstance(note, str) or not note.strip() or work_sources.SENSITIVE.search(note):
            continue
        hint = " ".join(note.split())[:320]
        if not hint.isprintable():
            continue
        key = hashlib.sha256(ledger.canon({"skill": usage.skill_name(row), "hint": hint})).hexdigest()
        rows.append(("session", key, hint))
    items = {}
    for source, key, hint in rows:
        ref = source + "-" + key[:16]
        items[ref] = {"ref": ref, "source": source, "hint": hint}
    candidates = list(items.values())
    if brief:
        query = set(skill_match.tokenize(args.skill + " " + args.title, expand_bridge=True))
        def relevance(item):
            return len(query.intersection(skill_match.tokenize(item["hint"])))
        # Reserve space for each source. A busy repository must not bury the user's task notes.
        candidates = [item for source in ("graph", "repository", "session")
                      for item in sorted((i for i in candidates if i["source"] == source),
                                         key=relevance, reverse=True)[:24]]
    return {"items": candidates, "uses": usage.count_uses(used)[skill] if skill else 0, "warnings": warnings}


def _work_mentions(args: argparse.Namespace, proposal: dict) -> dict:
    """Older clients give only title and text. Keep only words already present in their suggestion."""
    words = re.findall(r"[^\W\d_]{4,}", proposal["title"] + " " + proposal["text"][:800])
    generic = {"skill", "skills", "test", "tests", "teste", "testes", "project", "projeto"}
    terms = {word: set(skill_match.tokenize(word)) for word in dict.fromkeys(words) if word.lower() not in generic}
    mentions = {}
    for item in _work_context(args)["items"]:
        if item["source"] in mentions:
            continue
        tokens = set(skill_match.tokenize(item["hint"]))
        for word, roots in terms.items():
            if roots & tokens:
                mentions[item["source"]] = word
                break
    return mentions


def _observed_evidence(args: argparse.Namespace, proposal: dict) -> dict:
    """Limit optional corroboration to the current execution of the same installed skill."""
    if not args.task or not args.skill or not task_reviews.journal().exists():
        return {}
    try:
        with _state_lock(read_only=True):
            row = task_reviews._rows().get((args.task, args.skill))
            if (not row or not row["_store"] or (args.session and row["session"] != args.session)
                    or row["_store"] != _test_target(args.skill)[0]):
                return {}
            facts = row.get("_latest_run", row["_observation"])
            count = facts.get("observed_distinct")
            issue = facts.get("finding", {}).get("kind")
            if issue not in ("unique", "fields") or facts.get("individual_status_unknown") or facts.get("failure"):
                return {}
            script = outcome_review.current_script(args.skill, facts)
            if not script:
                return {}
            target = edit_effectiveness.linked_script(proposal, script)
            if not target:
                return {}
            evidence = {"observed_script_id": auto_apply.digest(target.encode()), "observed_issue": issue}
            if type(count) is int and count >= 0:
                evidence["observed_distinct"] = count
            return evidence
    except (OSError, ValueError, KeyError, ledger.LedgerError):
        # As with the optional review link, a journal problem cannot prevent saving an idea.
        pass
    return {}


def _proposal_details(args: argparse.Namespace, proposal: dict) -> dict:
    context = {}
    if args.context_from:
        try:
            candidate = proposal_review.read_object(args.context_from, "--context-from")
            available = {item["ref"] for item in _work_context(args, brief=False)["items"]}
            proposal_review.check_context(candidate, available)
            context = candidate
        except (ValueError, OSError) as exc:
            if args.review_packet or args.review_from:
                raise
            print(f"Optional context unavailable ({type(exc).__name__}). Using the current task.", file=sys.stderr)
    if not args.review_packet and not args.review_from:
        mentions = {}
        if not context and not args.benefit.strip():
            try:
                mentions = _work_mentions(args, proposal)
            except (OSError, ValueError, RecursionError):
                print("Project hints unavailable. Using the current task.", file=sys.stderr)
        evidence = _observed_evidence(args, proposal)
        candidate = dict(proposal, advice=evidence) if evidence else proposal
        details = {"advice": proposal_review.advice(candidate, context, args, mentions)}
        if context:
            details["context"] = context
        return _with_author(details)
    if not context:
        context = {"author": "working-agent", "language": proposal_review.language(proposal, args.language),
                   "evidence": args.why or proposal_review.NO_OBSERVATION, "work": []}
    packet = proposal_review.packet(proposal, context)
    if args.review_packet:
        return packet
    review = proposal_review.read_object(args.review_from, "--review-from")
    proposal_review.validate(context, review, packet["case_id"])
    # Local corroboration stays outside the independent reviewer's sealed response.
    evidence = _observed_evidence(args, proposal)
    return _with_author({"context": context, "review": review, **({"advice": evidence} if evidence else {})})


def _with_author(details: dict) -> dict:
    """Name the agent that wrote the proposal, inside the part the ledger seals. An unknown one stays unnamed."""
    author = second_opinion.author()
    return dict(details, advice=dict(details.get("advice", {}), written_with=author)) if author else details


def _save_proposal_locked(proposal: dict, states: dict) -> tuple:
    """One queue and ledger writer for agent proposals and local test suggestions."""
    slug = "%s-%s-%s" % (_today(), _slugify(proposal["kind"]), _slugify(proposal["skill"] or proposal["title"]))
    pdir = _proposals_dir(create=True)
    target = pdir / (slug + ".json")
    n = 2
    while target.exists() or target.stem in states:
        target = pdir / ("%s-%d.json" % (slug, n))
        n += 1
    now = _now_iso()
    obj = {
        "slug": target.stem,
        "created_at": now,
        **proposal,
        "status": "pending",
        "applied": False,
        "history": [{"ts": now, "event": "created"}],
    }
    # The file is the ledger's projection, never the other way round.
    _commit(target, obj, {"event": "created", "slug": obj["slug"], "ts": now, "state": _projection(obj)})
    return obj, target


def cmd_propose(args: argparse.Namespace) -> int:
    body = args.text
    if args.text_from:
        try:
            body = Path(args.text_from).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print("--propose: cannot read the --text-from file (%s)" % exc.__class__.__name__, file=sys.stderr)
            return 1
    if not (body or "").strip():
        print("--propose: the proposal text is empty", file=sys.stderr)
        return EXIT_REFUSED
    proposal = {"kind": args.kind, "skill": args.skill, "title": args.title, "text": body}
    try:
        instruction = args.instruction
        # The short form is a literal paragraph, previewed and bound to the original skill
        # before the vote. Never reinterpret prose from a previously saved proposal.
        if (not args.suggestion_only and instruction is None and args.change_from is None
                and args.kind == "improve" and auto_apply.NAME.fullmatch(args.skill)
                and (paths.store_dir() / args.skill / "SKILL.md").is_file()):
            instruction = body
        if instruction is not None or args.change_from is not None:
            plan = auto_apply.prepare(args.skill, args.kind, instruction, args.change_from)
            if args.acceptance_from is not None:
                plan["acceptance"] = proposal_acceptance.from_json(args.acceptance_from)
            elif args.acceptance_python is not None:
                plan["acceptance"] = proposal_acceptance.from_python(
                    args.acceptance_python, args.acceptance_target or "", plan)
            if "routing.json" in plan["files"]:
                proposal_acceptance.validate_rule(plan, args.skill, args.kind)
            proposal["change"] = plan
            if args.tested is not None:
                case = " ".join(args.tested.split())
                if not case or len(case) > 1000 or not case.isprintable():
                    raise ValueError("provide a short test case and observed result in --tested")
                plan["tested"] = case
            for key in ("must_contain", "must_not_contain"):
                values = getattr(args, key)
                if values:
                    if len(values) > 32 or any(not v.strip() or len(v) > 1024 for v in values):
                        raise ValueError("expected up to 32 nonempty checks of at most 1024 characters each")
                    plan[key] = values
        elif (args.must_contain or args.must_not_contain or args.tested is not None
              or args.acceptance_from is not None or args.acceptance_python is not None):
            raise ValueError("checks require an edit to an existing skill or --change-from")
        details = _proposal_details(args, proposal)
        if args.review_packet:
            print(json.dumps(details, ensure_ascii=False, indent=2))
            return 0
    except OSError as exc:
        print(f"Cannot read review input ({type(exc).__name__})", file=sys.stderr)
        return EXIT_ERROR
    except (ValueError, RecursionError) as exc:
        print(f"Review refused. {exc}", file=sys.stderr)
        return EXIT_REFUSED
    with _queue_lock():
        states, _, problems = _ledger_view(start=True)
        if problems:
            return _refuse_on_ledger(problems, "--propose")
        obj, target = _save_proposal_locked({**proposal, **details}, states)
        if args.task:
            _attach_review(args, obj)
    print("proposal saved: %s (%s)" % (obj["slug"], target))
    print(proposal_review.card(obj))
    if not paths.follow_up_allowed():
        print("automatic_notices=false. Keep this record for manual review. Do not request a vote.")
    _follow_pending()
    return 0


def _decision_problems(by: str, reason: str) -> List[str]:
    """Why a decision cannot be recorded. An empty list means it names a person and a reason."""
    problems: List[str] = []
    # "claude-code", "ClaudeCode" and "gpt-4o" are the same claim as "Claude Code" and "GPT": split on
    # punctuation, digits and inner capitals, and compare without accents or full-width forms. A lone
    # Latin letter is an initial or a version, not a name.
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", by)
    words = [w for w in re.split(r"[\W\d_]+", skill_match._norm(spaced)) if w and not (len(w) == 1 and w.isascii())]
    if not by or PLACEHOLDER_RE.fullmatch(by):
        problems.append("--by must name the person who decided")
    elif all(w in NOT_A_PERSON_WORDS for w in words):
        problems.append(
            "--by %r is not a person: give the full name of the human who decided; an agent never decides" % by
        )
    if len(reason) < MIN_REASON_CHARS or PLACEHOLDER_RE.fullmatch(reason):
        problems.append("--reason must say why, in %d characters or more" % MIN_REASON_CHARS)
    return problems


def _lane_busy(prop: dict, states: dict, *, earlier=None) -> bool:
    """Read under the queue lock. Only an active job in this store and skill owns the turn.

    Inline votes and explicit retries join behind existing jobs. While draining, only earlier
    votes count, in ledger order. Never infer that an older job finished from a missing file.
    """
    store = prop.get("change", {}).get("store") or _test_suggestion_store(prop)
    for slug, state in states.items():
        if (slug == prop["slug"] or (earlier is not None and slug not in earlier)
                or state.get("skill") != prop["skill"] or state.get("status") != "accepted"
                or state.get("applied") or "application_sha" not in state):
            continue
        prior = _find_single_proposal(slug)
        if not prior or _ledger_refusal(prior, states):
            return True
        prior_store = prior.get("change", {}).get("store") or _test_suggestion_store(prior)
        if prior_store == store and _job(prior).get("state") in ("queued", "running"):
            return True
    return False


def cmd_decide(args: argparse.Namespace, *, batch="", shown=None) -> int:
    by = " ".join(args.by.split())
    reason = args.reason.strip()
    problems = _decision_problems(by, reason)
    if problems:
        for problem in problems:
            print("--decide: %s" % problem, file=sys.stderr)
        return EXIT_REFUSED
    # Not proof of a human, only a fact worth keeping: agents usually run without a terminal.
    via = "terminal" if sys.stdin is not None and sys.stdin.isatty() else "non-interactive"
    if shown is not None:
        via = "interactive-review"
    detached = bool(batch or getattr(args, "background", False))
    inline = args.decision == "accepted" and not detached
    result = 0
    wakeups = []
    # Record votes in ledger order even while the installer is checking an earlier one.
    with _queue_lock():
        states, _, problems = _ledger_view(start=True)
        if problems:
            return _refuse_on_ledger(problems, "--decide")
        prop = _find_single_proposal(args.slug)
        if prop is None:
            return 1
        slug = prop.get("slug", args.slug)
        refusal = _ledger_refusal(prop, states)
        if refusal:
            return _refuse_on_ledger([refusal], "--decide")
        if shown is not None and (prop != shown or prop["status"] != "pending"):
            print("The displayed proposal changed. No decision recorded for %s." % slug, file=sys.stderr)
            return EXIT_REFUSED
        current = str(prop["status"])
        if prop.get("applied"):
            print("proposal %s was already applied; its decision is final" % slug, file=sys.stderr)
            return EXIT_REFUSED
        if args.decision not in DECISION_TRANSITIONS.get(current, frozenset()):
            print("proposal %s is %s and cannot be decided as %s" % (slug, current, args.decision), file=sys.stderr)
            return EXIT_REFUSED
        fpath = Path(prop.pop("_file"))
        now = _now_iso()
        prop["status"] = args.decision
        prop["decided_at"] = now
        # Always overwritten: a withdrawal must not keep the name or the reason of the acceptance.
        prop["decided_by"] = by
        prop["decided_via"] = via
        prop["decision_reason"] = reason
        prop.setdefault("history", []).append(
            {"ts": now, "event": args.decision, "by": by, "via": via, "reason": reason}
        )
        event = {"event": args.decision, "slug": slug, "ts": now, "by": by, "via": via, "reason": reason}
        # An unprepared test also needs a durable job. Only new suggestions that
        # disclosed the author can request one. A prepared case always takes priority.
        author = test_preparation.requested(prop) and test_preparation.enabled()
        waiting = inline and (author or "change" in prop) and _lane_busy(prop, states)
        queued = args.decision == "accepted" and (waiting or author or (detached and "change" in prop))
        if getattr(args, "background", False) and not queued:
            print("--background requires a prepared edit or authorized test", file=sys.stderr)
            return EXIT_REFUSED
        # Save the job with the vote even when this process will run it immediately.
        # An interruption between the ledger write and the first check must not lose its turn.
        if queued or (inline and "change" in prop):
            store = prop.get("change", {}).get("store") or _test_suggestion_store(prop)
            key = "application" if queued else "inline_job"
            prop[key] = {"state": "queued" if queued else "running",
                         "batch": batch, "destination": _destination(store)}
            event["application_sha"] = _projection(prop)["application_sha"]
        elif args.decision == "rejected" and _job(prop).get("state") in ("queued", "running"):
            prop.pop("inline_job", None)
            prop.pop("application", None)
            event["withdrawn_job"] = True
        _commit(fpath, prop, event)
    if not getattr(args, "as_json", False):
        print("proposal %s -> %s by %s" % (prop["slug"], args.decision, by))
    if queued:
        if not inline and not getattr(args, "as_json", False):
            print("Queued for background checks. Use --pending to follow progress.", flush=True)
        if inline and not waiting:
            result = cmd_resume(only=slug)
    elif args.decision == "accepted" and "change" in prop:
        # A worker might have finished first, or the reviewer withdrawn the vote.
        # Hold the installation lock alone during checks, just like --resume.
        with _application_lock():
            with _queue_lock():
                current = _find_single_proposal(slug)
                states, _, problems = _ledger_view(start=False)
                if problems or not current or _ledger_refusal(current, states):
                    return _refuse_on_ledger(problems or ["Missing or changed approval: " + slug], "--decide")
            if current == dict(prop, _file=str(fpath)):
                result = _apply_accepted(fpath, prop, background=True, wakeups=wakeups)
            elif not current["applied"] and current.get("application", {}).get("state") != "queued":
                result = EXIT_REFUSED
    elif args.decision == "accepted" and not getattr(args, "as_json", False):
        if _test_suggestion_store(prop):
            if prop["advice"].get("test_base"):
                print("Agent: finish this approved test now using --prepare-test " + slug + " --case-from FILE.")
            else:
                print("Legacy test suggestion. No automatic registration authorized.")
        else:
            print("No file edit attached. The active agent should implement, test and record this decision now.")
    if (queued and (not inline or waiting)) or wakeups:
        try:
            _launch_worker()
        except (OSError, subprocess.SubprocessError) as exc:
            print("Approval saved. Could not start the worker (%s). Run --resume." % type(exc).__name__, file=sys.stderr)
            if getattr(args, "as_json", False):
                cmd_receipt(slug, True, args.language)
            return EXIT_ERROR
    if inline and (queued or "change" in prop):
        receipt_code = cmd_receipt(slug, getattr(args, "as_json", False), getattr(args, "language", ""))
        return result or receipt_code
    if getattr(args, "as_json", False):
        return cmd_receipt(slug, True, args.language)
    return 0


def _retryable_test(prop, attempt, selection):
    """Delay only a rolled-back improvement with explicit transient test results."""
    tests = attempt.get("functional", {}).get("tests", [])
    failures = [t for t in tests if t["status"] != "passed"]
    return (prop["kind"] == "improve" and prop["change"]["mode"] != "functional-test"
            and attempt.get("stage") == "functional" and attempt.get("rollback") == "restored"
            and attempt["functional"].get("retryable") is True and bool(selection.get("tests"))
            and bool(failures) and all(t.get("reason") == "timeout" or t.get("exit_code") == 75 for t in failures))


def _record_attempt(fpath: Path, prop: dict, now: str, report: dict, success: Optional[bool], *,
                    recorded: Optional[Callable[[], None]] = None) -> dict:
    """One step of an application: started, applied or failed. Staged, recorded and named like any
    step (see _commit), and its ledger line is the point of no return for the effect too, the edit
    to the skill or the registered test. `recorded` is called as soon as the line is there, so the
    caller stops undoing. A line that is there stays a success whatever failed after it, its anchor
    or the new name of the file: the next command finishes both. A line that never got there takes
    its staged file with it, and the failure goes on to undo the effect."""
    event = "application_started" if success is None else "applied" if success else "application_failed"
    updated = dict(prop, application=report)
    updated.pop("inline_job", None)
    if success:
        updated.update(applied=True, applied_at=now, applied_note="Applied automatically")
    updated["history"] = prop.get("history", []) + [{"ts": now, "event": event, **report}]
    body = {"event": event, "slug": prop["slug"], "ts": now,
            "application_sha": _projection(updated)["application_sha"]}
    if success is False:
        body["error"] = report["error"]
    elif success:
        body.update(report)
    staged = _staged_path(fpath)
    _atomic_write_json(staged, updated)
    try:
        ledger.append(paths.ledger_path(), body)
    except BaseException as exc:
        if not ledger.ends_with(paths.ledger_path(), body):
            with contextlib.suppress(OSError):
                staged.unlink()
            raise
        if recorded:
            recorded()
        if not isinstance(exc, (OSError, ledger.LedgerError)):
            raise  # an interruption goes on; it no longer undoes anything
    else:
        if recorded:
            recorded()
    with contextlib.suppress(OSError):
        os.replace(staged, fpath)
    return updated


def _apply_accepted(fpath: Path, prop: dict, *, background=False, previous=None, wakeups=None) -> int:
    author = test_preparation.requested(prop)
    if (prop["status"] != "accepted" or prop.get("applied") or ("change" not in prop and not author)
            or _decision_problems(prop.get("decided_by", ""), prop.get("decision_reason", ""))):
        print("Expected an accepted, unapplied edit with a named decision", file=sys.stderr)
        return EXIT_REFUSED
    def check_decision(*, verify_prior=False):
        current = _find_single_proposal(prop["slug"])
        states, applied, problems = _ledger_view(start=False)
        if problems or current != dict(prop, _file=str(fpath)) or _ledger_refusal(prop, states):
            raise ledger.LedgerError("proposal changed during application")
        if verify_prior and lineage.prior:
            checked = _approved_lineage(prop, states, applied)
            if not checked.valid or checked.prior != lineage.prior:
                raise ledger.LedgerError("previous approval changed during application")

    def record(report, success, failure=None, recorded=None):
        # Nothing is committed until the original, still active acceptance is verified.
        with (_queue_lock() if background else contextlib.nullcontext()):
            check_decision(verify_prior=success)
            batch = _job(prop).get("batch")
            if batch:
                report = dict(report, batch=batch)
                if not success:
                    report["previous_append"] = previous
            if prop.get("change", {}).get("test_author") == "codex":
                report = dict(report, test_author="codex")
            if not success and "destination" in _job(prop):
                report = dict(report, destination=_job(prop)["destination"])
            if not success and report.get("attempts") and "acceptance" in report["attempts"][-1]:
                report["acceptance"] = report["attempts"][-1]["acceptance"]
            if isinstance(failure, skills_link.DestinationError):
                report["unverified_link"] = failure.label
                if failure.conflict:
                    report["link_conflict"] = True
            return _record_attempt(fpath, prop, _now_iso(), report, success, recorded=recorded)

    before_author = None
    if author:
        if not background or not _at_destination(prop.get("application", {})):
            print("Use the original installation to prepare this test.", file=sys.stderr)
            return EXIT_REFUSED
        started = _now_iso()
        try:
            before_author = auto_apply.check_destinations(paths.store_dir() / prop["skill"])
            source, target = test_preparation.generate(prop)
            with _queue_lock():
                check_decision()
                plan = test_preparation.plan(prop, source, target, generated=True)
                prop = _seal_test(fpath, prop, plan)
        except (ValueError, OSError, ledger.LedgerError, RecursionError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else type(exc).__name__
            attempt = {"number": 1, "stage": "prepare" if before_author is None else "author",
                       "status": "failed", "error": reason,
                       "started_at": started, "finished_at": _now_iso(), "checks": [],
                       "functional": {"status": "not_run", "tests": []}}
            try:
                record({"error": reason, "attempts": [attempt], "functional": attempt["functional"]}, False, exc)
            except (OSError, ledger.LedgerError):
                print("Approval changed or unavailable during test preparation.", file=sys.stderr)
                return EXIT_ERROR
            print("Test not prepared. " + reason, file=sys.stderr)
            return EXIT_REFUSED

    # Read once: the application lock keeps every other installation out until this one ends.
    with (_queue_lock() if background else contextlib.nullcontext()):
        states, applied, _ = _ledger_view(start=False)
        lineage = _approved_lineage(prop, states, applied)
        answered = _answered_files(prop, states, applied)
    progress = _job(prop)
    retry = progress.get("retry")
    attempts = list(progress["attempts"]) if retry else []
    selection = {"binding": progress["retry_binding"]} if retry else {}
    for number in ((len(attempts) + 1,) if retry else (1, 2)):
        attempt = {"number": number, "started_at": _now_iso()}
        if retry:
            attempt["retry_number"] = retry["number"]
        attempts.append(attempt)
        rejection = {}
        in_ledger = []  # filled once the ledger holds this attempt's `applied` line
        try:
            if number > 1:
                with (_queue_lock() if background else contextlib.nullcontext()):
                    check_decision()
            import effect_tracking

            folder = paths.store_dir() / prop["skill"]
            before = effect_tracking.snapshot(folder)
            with auto_apply.apply(prop, attempt["started_at"], previous=previous, attempt=attempt,
                                  selection=selection, before_author=before_author, rejection=rejection,
                                  lineage=lineage, durable=lambda: bool(in_ledger), answered=answered) as report:
                attempt.update(status="passed", finished_at=_now_iso())
                after = effect_tracking.snapshot(folder)
                if before and after and before != after:
                    report["observed_versions"] = dict(before=before, after=after,
                                                       at=datetime.now(timezone.utc).isoformat())
                record(dict(report, attempts=attempts), True, recorded=lambda: in_ledger.append(True))
            # Outside the application: a stumble here can no longer undo the installed edit.
            _prune_failure_evidence()
            return 0
        except (ValueError, OSError, ledger.LedgerError, RecursionError) as exc:
            reason = (str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError)
                      else "restoration incomplete, inspect files" if "restoration incomplete" in str(exc)
                      else type(exc).__name__)
            attempt.update(status="failed", error=reason, finished_at=_now_iso())
            if number == 1 and _transient_failure(exc, attempt):
                # apply() has unwound. Retry the exact same sealed bytes, never the vote.
                time.sleep(0.2)
                continue
            report = {"error": reason, "attempts": attempts, "checks": attempt.get("checks", []),
                      "functional": attempt.get("functional", {"status": "not_run", "tests": []})}
            if wakeups is not None and _retryable_test(prop, attempt, selection):
                used = retry["number"] if retry else 0
                if used < len(RETRY_DELAYS):
                    due = _retry_now() + timedelta(seconds=RETRY_DELAYS[used])
                    report.update(state="queued", destination=_destination(), batch=progress.get("batch", ""),
                                  retry_binding=selection["binding"],
                                  retry={"number": used + 1, "limit": len(RETRY_DELAYS), "due_at": due.isoformat()})
                else:
                    report["retry_exhausted"] = True
            try:
                recorded = record(report, False, exc)
            except (OSError, ledger.LedgerError):
                print("Could not record the failure. Check --verify-chain.", file=sys.stderr)
                return EXIT_ERROR
            if "retry" in report:
                wakeups.append(due)
                return 0
            print("Accepted, application failed: %s. Check the files before --retry %s" % (reason, prop["slug"]),
                  file=sys.stderr)
            if rejection.get("outputs"):
                _keep_failure_evidence(recorded, attempt, rejection)
            return EXIT_ERROR if isinstance(exc, (OSError, ledger.LedgerError)) else EXIT_REFUSED


def _keep_failure_evidence(prop: dict, attempt: dict, rejection: dict) -> None:
    """After the rollback and the receipt. It never changes the result, the message or the receipt:
    any stumble becomes a notice with no path and no text of the case."""
    try:
        failure_evidence.keep(paths.state_dir(), prop["slug"], prop["skill"], attempt, rejection["candidate"],
                              rejection["changes"], rejection["before"], rejection["outputs"],
                              len(prop["history"]), _projection(prop)["application_sha"])
    except Exception:
        with contextlib.suppress(Exception):
            print("Notice: could not keep the local evidence of this rejection.", file=sys.stderr)


def _prune_failure_evidence() -> None:
    """An approved application also drops old rejection evidence. Silent, never part of the result."""
    try:
        failure_evidence.prune(paths.state_dir())
    except Exception:
        pass


def _transient_failure(exc, attempt):
    # A validation error, a collision or ambiguous durable state must never be retried.
    if attempt.get("stage") == "receipt" or attempt.get("rollback") == "incomplete":
        return False
    if isinstance(exc, OSError):
        return (exc.errno in (errno.EBUSY, errno.EAGAIN, errno.EINTR, errno.ETIMEDOUT)
                or getattr(exc, "winerror", None) in (32, 33))
    return (attempt.get("stage") == "functional"
            and attempt.get("functional", {}).get("retryable") is True)


def _destination(store_id=None):
    # The proposal names the store. A vote from another installation must never
    # redirect the job there or prevent a retry at the reviewed store.
    return auto_apply.digest(ledger.canon({"store": store_id or auto_apply._store_id(paths.store_dir()),
                              "paths": [os.path.normcase(str(path)) for path in
                                        (paths.data_dir(), paths.skill_log_path())]}))


def _at_destination(app):
    if app.get("destination") == _destination():
        return True
    # Older jobs bound all three paths in a single digest. Do not loosen that binding.
    return app.get("destination") == auto_apply.digest(ledger.canon({"paths": [
        os.path.normcase(str(path)) for path in (paths.store_dir(), paths.data_dir(), paths.skill_log_path())]}))


def _launch_worker():
    _detach("--resume")


def _detach(flag, *, hermes_pid=None):
    # A transient project checkout can close as soon as the reviewer votes.
    # Pin the caller's resolved paths before changing the child's working directory.
    env = dict(os.environ, SKILLFORGE_ROOT=str(paths.kit_root()), SKILLFORGE_DATA=str(paths.data_dir()),
               SKILLFORGE_STATE=str(paths.state_dir()), SKILLFORGE_STORE=str(paths.store_dir()))
    env.pop("SKILLFORGE_HERMES_PID", None)
    if hermes_pid:
        env["SKILLFORGE_HERMES_PID"] = str(hermes_pid)
    # The default log follows DATA. Preserve an override's last component so
    # auto_apply can still reject a symlink instead of writing through it.
    if env.get("SKILLFORGE_LOG"):
        log = Path(env["SKILLFORGE_LOG"]).expanduser()
        env["SKILLFORGE_LOG"] = str(log.parent.resolve() / log.name)
    for key in ("HOME", "USERPROFILE", "CODEX_HOME", "TMPDIR", "TEMP", "TMP"):
        if env.get(key) and not Path(env[key]).is_absolute():
            env[key] = str(Path(env[key]).resolve())
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
               if os.name == "nt" else {"start_new_session": True})
    subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), flag],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     cwd=Path(__file__).resolve().parent.parent, env=env, close_fds=True, **options)


def _previous_append(prop, states, applied):
    """Only an authenticated receipt from this review may extend an append's base."""
    if prop.get("change", {}).get("mode") != "append":
        return None
    for slug in reversed(applied):
        if states[slug]["skill"] != prop["skill"]:
            continue
        prior = _find_single_proposal(slug)
        if not prior or _ledger_refusal(prior, states):
            return None
        plan, receipt = prior.get("change", {}), prior.get("application", {})
        if (receipt.get("batch") == _job(prop)["batch"] and plan.get("mode") == "append"
                and plan["store"] == prop["change"]["store"] and plan["base"] == prop["change"]["base"]):
            return receipt["installed_sha256"]
        return None
    return None


def _approved_lineage(prop, states, applied):
    """Only checked approvals from this named skill and store can explain intervening edits."""
    plan = prop.get("change", {})
    lineage = approval_continuity.Lineage(plan.get("base", {}).get("SKILL.md"))
    if prop["kind"] != "improve" or not applied:
        return lineage
    records = {}
    for item in _load_proposals():
        slug = item["slug"]
        records[slug] = None if slug in records else item
    for done in applied:
        if states[done]["skill"] != prop["skill"]:
            continue
        prior = records.get(done)
        if not prior or _ledger_refusal(prior, states):
            lineage.valid = False
            continue
        earlier, receipt = prior.get("change", {}), prior.get("application", {})
        if earlier.get("store") != plan.get("store"):
            continue
        if not _skill_log_names(done, receipt.get("log_sha", ""))[0]:
            lineage.valid = False
            continue
        if earlier.get("mode") == "functional-test":
            continue  # The installed test registry runs these checks.
        lineage.prior.append(prior)
        lineage.latest = receipt.get("installed_sha256")
        if earlier.get("mode") == "append" or approval_continuity.scoped(earlier):
            lineage.add(prior)
    return lineage


def _answered_files(prop, states, applied):
    """The files the ledger says each other application put in this skill. What one of them accounts
    for was not left by an interrupted application of this proposal. The event does not name its
    store, so the same files approved for this skill in another store count too: that is a refusal,
    never a false record."""
    others = {slug for slug in applied if states[slug]["skill"] == prop["skill"]}
    bodies = ledger.read_bodies(paths.ledger_path()) if others else []
    return [set(body.get("files", {}).items()) for body in bodies
            if body.get("event") == "applied" and body["slug"] in others]


def cmd_resume(*, only=None):
    """The verified acceptances are the durable queue. A wake-up never carries an edit."""
    result = 0
    while True:
        wakeups = []
        result = _drain_once(only, wakeups) or result
        if not wakeups:
            return result
        # Other approvals, withdrawals and installations proceed during the wait.
        time.sleep(max(0, (min(wakeups) - _retry_now()).total_seconds()))


def _drain_once(only, wakeups):
    result = 0
    with _application_lock():
        with _queue_lock():
            problems = ledger.verify(paths.ledger_path())
            if problems:
                return _refuse_on_ledger(problems, "--resume")
            # Only the ledger can exclude a job. An inline approval can join the queue
            # later, and a missing or altered proposal must still be reported.
            bodies = ledger.read_bodies(paths.ledger_path())
            states, _, problems = _replay(bodies)
            if problems:
                return _refuse_on_ledger(problems, "--resume")
            jobs = [b["slug"] for b in bodies if b.get("event") == "accepted"]
            pending = {slug for slug, state in states.items() if state.get("status") == "accepted"
                       and not state.get("applied") and "application_sha" in state}
        earlier = set()
        for slug in jobs:
            earlier.add(slug)
            if slug not in pending or (only is not None and slug != only):
                continue
            with _queue_lock():
                states, applied, problems = _ledger_view(start=False)
                if problems:
                    return _refuse_on_ledger(problems, "--resume")
                prop = _find_single_proposal(slug)
                if not prop or _ledger_refusal(prop, states):
                    result = _refuse_on_ledger(["Missing or changed approval: " + slug], "--resume")
                    continue
                progress = _job(prop)
                if (prop["status"] != "accepted" or prop.get("applied")
                        or ("change" not in prop and not test_preparation.requested(prop))
                        or progress.get("state") not in ("queued", "running")):
                    continue
                if not _at_destination(progress):
                    print("Use the original data folder, store and log for " + slug, file=sys.stderr)
                    result = EXIT_REFUSED
                    continue
                if _lane_busy(prop, states, earlier=earlier):
                    # A preceding retry has its own wake-up. Keep this job queued and let
                    # the next independent skill run before the worker goes to sleep.
                    continue
                path = Path(prop.pop("_file"))
                if "retry" in progress:
                    if progress["state"] == "running":
                        # A crash may have happened after installation. Never replay an uncertain write.
                        stopped = {k: v for k, v in progress.items() if k not in ("state", "retry", "retry_binding")}
                        stopped["error"] = "automatic retry interrupted, inspect the installation"
                        _record_attempt(path, prop, _now_iso(), stopped, False)
                        result = EXIT_REFUSED
                        continue
                    due = datetime.fromisoformat(progress["retry"]["due_at"])
                    if due > _retry_now():
                        wakeups.append(due)
                        continue
                    previous = progress.get("previous_append")
                else:
                    previous = _previous_append(prop, states, applied)
                if progress["state"] == "queued":
                    prop = _record_attempt(path, prop, _now_iso(), dict(progress, state="running"), None)
            # No queue lock across file checks, synchronization, log I/O or rollback.
            code = _apply_accepted(path, prop, background=True, previous=previous, wakeups=wakeups)
            result = code or result
    return result


def _follow_pending(*, hermes=False) -> bool:
    """Start the second opinion and the macOS notice in a process of their own. The caller never waits or fails."""
    try:
        if not paths.follow_up_allowed():
            return False
        if not (second_opinion.enabled() or mac_notice.enabled()):
            return False
        if not any(p["status"] == "pending" for p in _load_proposals()):
            return False
        if hermes:
            _detach("--follow-up", hermes_pid=os.getppid())
        else:
            _detach("--follow-up")
        return True
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return False


def _pending_intact() -> List[Dict[str, Any]]:
    """Pending proposals that match the ledger. Nothing else goes to a model or to the notice."""
    if not paths.state_dir().exists():
        return []
    with _state_lock(read_only=True):
        items, unreadable = _scan_proposals()
        states, _, problems = _ledger_view(start=False)
        if problems or unreadable or _queue_problems(items, unreadable, states):
            return []
    return [p for p in items if p["status"] == "pending"]


def _notice_candidates(pending=None):
    """Filter only what is volunteered. Never alter the review queue or its workers."""
    if not paths.follow_up_allowed():
        return False, []
    try:
        return True, notice_state.available(_pending_intact() if pending is None else pending)
    except (OSError, ValueError, RuntimeError, ledger.LedgerError):
        return False, []


def _notice_id(prop: dict) -> str:
    # A nameless proposal can derive its slug from the title. Never inject free text.
    name = prop.get("skill")
    if isinstance(name, str) and SAFE_SKILL_NAME_RE.fullmatch(name):
        pattern = r"\d{4}-\d{2}-\d{2}-(?:new|improve|retire)-" + re.escape(_slugify(name)) + r"(?:-\d+)?"
        if re.fullmatch(pattern, prop["slug"], re.ASCII):
            return prop["slug"]
    return second_opinion.version(prop)[:8].upper()


def _notice_text(items: list, *, grok=False) -> str:
    if not items:
        return ""
    count = len(items)
    if grok:
        # Grok's native annotation must distinguish revisions with the same public name.
        from notice_channels import grok_id
        ids = ", ".join(grok_id(p, _notice_id) for p in items[:3])
    else:
        ids = ", ".join(_notice_id(p) for p in items[:3])
    extra = f" and {count - 3} more" if count > 3 else ""
    noun = "proposal" if count == 1 else "proposals"
    return (f"[skill-forge] {count} pending skill {noun} for review. {ids}{extra}. "
            "Use --pending to see the full list. Only the person decides.")


def _opening_notice(agent="", session="") -> dict:
    allowed, items = _notice_candidates()
    token = None
    if items and session and agent == "grok":
        # Native annotations can survive a read-only hook or a Python build without SQLite.
        from notice_channels import filter_grok
        items = filter_grok(session, items, _notice_id, time.time(), notice_state.SNOOZE_S)
    if items and session:
        try:
            import notice_delivery
            token, items = notice_delivery.reserve(agent, session, items, _notice_id)
        except ImportError:
            pass  # Keep direct delivery on minimal Python builds without SQLite.
    result = {"automatic_notices": allowed, "count": len(items),
              "reminder": _notice_text(items, grok=agent == "grok")}
    if session and items:
        result["delivery"] = token
    return result


def _publish_opening(data, token, agent, channel, *, plain=False):
    """A successful hook write confirms emission only. The client controls rendering."""
    if token:
        import notice_delivery
        notice_delivery.forward(token, agent, channel)
    try:
        print(data if plain else json.dumps(data), flush=True)
    except (OSError, ValueError):
        if token:
            notice_delivery.complete(token, agent, channel, "failed", _detach)
        return
    if token:
        notice_delivery.complete(token, agent, channel, "emitted", _detach)


def cmd_agent_reminder() -> int:
    session = os.environ.get("SKILLFORGE_HERMES_SESSION", "")
    notice = _opening_notice("hermes", session if re.fullmatch("[a-f0-9]{64}", session) else "")
    if notice["count"]:
        _follow_pending(hermes=True)
    if notice.get("delivery"):
        import notice_delivery
        notice_delivery.forward(notice["delivery"], "hermes", "plugin")
    print(json.dumps(notice))
    return 0


def _notice_command(args) -> int:
    try:
        import notice_delivery
    except ImportError:
        print("Notice history is unavailable on this Python installation.", file=sys.stderr)
        return EXIT_ERROR
    try:
        if args.notice_receipt:
            recorded, _ = notice_delivery.complete(args.notice_receipt, "hermes", "stderr", args.outcome, _detach)
            print(json.dumps({"recorded": recorded}))
        elif args.recover_notice:
            notice_delivery.recover(args.recover_notice, _notice_candidates, _notice_id, _notice_text)
        else:
            if args.grok_session is not None:
                import notice_channels
                items = notice_channels.grok_annotations(args.grok_session)
            else:
                items = notice_delivery.history()
            if args.as_json:
                print(json.dumps({"deliveries": items}))
            elif not items:
                print("No matching delivery records.")
            else:
                for item in items:
                    timestamp = datetime.fromtimestamp(item["started"], timezone.utc).isoformat(timespec="seconds")
                    print(timestamp, item["agent"], item["events"][-1]["channel"],
                          item["state"], ", ".join(item["ids"]))
        return 0
    except (ImportError, *notice_delivery.ERRORS):
        print("Cannot access the selected notice records. The review queue is separate.", file=sys.stderr)
        return EXIT_ERROR


def cmd_follow_up() -> int:
    # The child can also be started directly or inherit only the resolved paths.
    if not paths.follow_up_allowed():
        return 0
    for record in second_opinion.ask_due(_pending_intact()):
        print("%s  %s  %s" % (record["slug"], record["reviewer"], record["state"]))
    mac_notice.show(_pending_intact)
    return 0


def _retry_action(prop):
    """A stopped installation can reuse its approval. Jobs in flight belong to the worker."""
    app = _job(prop)
    if (prop["status"] != "accepted" or prop.get("applied") or not app.get("error")
            or app.get("state") in ("queued", "running") or app.get("retry")
            or ("destination" in app and not _at_destination(app))):
        return ""
    if "change" not in prop:
        if not (test_preparation.requested(prop) and test_preparation.enabled() and app.get("destination")):
            return ""
    # A copied command must show the current failure before the person chooses to retry it.
    return "--review " + prop["slug"]


def _application_actions(prop, *, panel=False):
    """Keep existing non-interactive receipt instructions alongside a protected review."""
    action = _retry_action(prop)
    if panel and not action:
        return {}
    app, slug = prop.get("application", {}), prop["slug"]
    result = {}
    if (prop["status"] == "accepted" and not prop.get("applied")
            and (app.get("unverified_link") or app.get("retry_exhausted"))):
        result["next_action"] = "--retry " + slug
    elif (prop.get("advice", {}).get("test_base") and "change" not in prop
            and prop["status"] != "rejected" and app.get("state") not in ("queued", "running")):
        result["needs_test_case"] = True
        result["next_action"] = _case_action(slug)
    if action:
        result["review_action" if "next_action" in result else "next_action"] = action
    return result


def cmd_review(args):
    with _queue_lock():
        items, unreadable = _scan_proposals()
        states, _, problems = _ledger_view(start=False)
        problems += _queue_problems(items, unreadable, states)
        if problems or unreadable:
            return _refuse_on_ledger(problems + unreadable, "--review")
        pending = {p["slug"]: p for p in items if p["status"] == "pending"}
        approved = {p["slug"]: p for p in items if p["status"] == "accepted" and not p.get("applied")}
    # Review only this snapshot. Never offer a retry for a decision made in this same window.
    ids = args.review or [slug for group in (pending, approved) for slug in (states or group) if slug in group]
    if len(set(ids)) != len(ids) or not all(slug in pending or slug in approved for slug in ids):
        print("Choose each full pending ID once, including any pending installations. See --pending.", file=sys.stderr)
        return EXIT_REFUSED
    if not ids:
        print("Nenhuma proposta pendente." if args.language == "pt-BR" else "No pending proposals.")
        return 0
    # Asked once on each computer. A saved name goes through the same check as a typed one.
    known = args.by or preferences.reviewer()
    name = "" if _decision_problems(known, "x" * MIN_REASON_CHARS) else known
    batch, result = uuid.uuid4().hex, 0
    for number, slug in enumerate(ids, 1):
        prop = pending.get(slug) or approved[slug]
        language = proposal_review.language(prop, args.language)
        try:
            if slug in approved:
                action = _retry_action(prop)
                reply = _ask_application(prop, number, len(ids), language, args.terminal, action)
                if reply == "quit":
                    break
                if action and reply == "retry":
                    try:
                        result = cmd_retry(slug, language=language, shown=prop) or result
                    except (KeyboardInterrupt, EOFError):
                        message = ("Retomada interrompida. Confira " if language == "pt-BR" else
                                   "Retry interrupted. Check ")
                        print(message + "--receipt " + slug, file=sys.stderr)
                        return EXIT_ERROR
                continue
            reply = _ask_review(prop, number, len(ids), name, language, args.terminal, _decision_problems)
        except (KeyboardInterrupt, EOFError):
            break
        except (OSError, RuntimeError) as exc:
            print("Review stopped. %s" % exc, file=sys.stderr)
            return EXIT_ERROR
        if reply == "quit":
            break
        if reply is None:
            try:
                notice_state.snooze(prop)
            except (OSError, ValueError, RuntimeError):
                print("Não foi possível adiar o lembrete." if language == "pt-BR" else
                      "Could not postpone the reminder.", file=sys.stderr)
            continue
        decision, name, reason = reply
        if name != known and not _decision_problems(name, reason):
            known = name
            with contextlib.suppress(OSError):
                preferences.save_reviewer(name)
        vote = argparse.Namespace(slug=slug, decision=decision, by=name, reason=reason)
        result = cmd_decide(vote, batch=batch, shown=prop) or result
    print("Revisão encerrada. Confira o andamento em --pending." if args.language == "pt-BR" else
          "Review closed. Check --pending for progress.")
    return result


def cmd_retry(slug: str, as_json=False, language="", *, shown=None) -> int:
    with _application_lock():
        if shown is not None:
            problems, _, _ = verify_chain()
            if problems:
                return _refuse_on_ledger(problems, "--review")
        with _queue_lock():
            states, applied, problems = _ledger_view(start=False)
            if problems:
                return _refuse_on_ledger(problems, "--retry")
            prop = _find_single_proposal(slug)
            if prop is None:
                return EXIT_ERROR
            refusal = _ledger_refusal(prop, states)
            if refusal:
                return _refuse_on_ledger([refusal], "--retry")
            if shown is not None and (shown != prop or not _retry_action(prop)):
                print("Application changed. Check --pending before retrying " + slug, file=sys.stderr)
                return EXIT_REFUSED
            if prop.get("application", {}).get("state") in ("queued", "running"):
                print("Already queued. Use --resume to continue interrupted work.", file=sys.stderr)
                return EXIT_REFUSED
            # A direct job reached the head of the lane before it reserved its
            # turn. Later waiting votes must not prevent it from finishing.
            if "inline_job" not in prop and _lane_busy(prop, states):
                print("Another approval for this skill is pending. Use --resume first.", file=sys.stderr)
                return EXIT_REFUSED
            app = _job(prop)
            if "destination" in app and not _at_destination(app):
                print("Use the original data folder, store and log for " + slug, file=sys.stderr)
                return EXIT_REFUSED
            previous = app.get("previous_append")
            if previous:
                # Later votes can finish after a terminal failure. Pin this retry to the
                # current tip only if it descends from the exact installation we used.
                lineage = _approved_lineage(prop, states, applied)
                prefix = lineage.paths.get(previous)
                if (not app.get("batch") or prefix is None or lineage.latest not in lineage
                        or lineage.paths[lineage.latest][:len(prefix)] != prefix):
                    print("The preceding approved edit changed. Check the skill before retrying.", file=sys.stderr)
                    return EXIT_REFUSED
                previous = lineage.latest
            fpath = Path(prop.pop("_file"))
            if (test_preparation.requested(prop) and prop["status"] == "accepted"
                    and not prop.get("applied") and app.get("error") and app.get("destination")):
                progress = {"state": "running", "batch": app.get("batch", ""), "destination": app["destination"]}
                prop = _record_attempt(fpath, prop, _now_iso(), progress, None)
        result = _apply_accepted(fpath, prop, previous=previous, background=True)
    receipt_code = cmd_receipt(slug, as_json, language)
    return result or receipt_code


def cmd_applied(args: argparse.Namespace) -> int:
    with _queue_lock():
        states, _, problems = _ledger_view(start=True)
        if problems:
            return _refuse_on_ledger(problems, "--applied")
        prop = _find_single_proposal(args.slug)
        if prop is None:
            return 1
        refusal = _ledger_refusal(prop, states)
        if refusal:
            return _refuse_on_ledger([refusal], "--applied")
        if prop.get("applied"):
            print(
                "proposal %s was already applied; the first record stands" % prop.get("slug", args.slug),
                file=sys.stderr,
            )
            return EXIT_REFUSED
        if prop.get("status") != "accepted":
            print(
                "proposal %s cannot be marked applied while status=%r (accept it first with --decide)"
                % (prop.get("slug", args.slug), prop.get("status")),
                file=sys.stderr,
            )
            return EXIT_REFUSED
        if prop.get("advice", {}).get("test_base") and "change" not in prop:
            print("Use --prepare-test. A log entry cannot substitute for running the case.", file=sys.stderr)
            return EXIT_REFUSED
        if "change" in prop:
            print("Use --retry for reviewed file changes. Manual completion is unavailable.", file=sys.stderr)
            return EXIT_REFUSED
        logged, why = _skill_log_names(str(prop.get("slug")))
        if not logged:
            print("--applied: %s; add its row first (skill-creator, step 3)" % (
                why if logged is None else "SKILL-LOG.md has no row naming proposal %s" % prop.get("slug")),
                file=sys.stderr)
            return EXIT_ERROR if logged is None else EXIT_REFUSED
        if not prop.get("decided_by"):
            print(
                "warning: proposal %s was accepted before decisions carried a name; it has no name on record"
                % prop.get("slug", args.slug),
                file=sys.stderr,
            )
        fpath = Path(prop.pop("_file"))
        now = _now_iso()
        prop["applied"] = True
        prop["applied_at"] = now
        prop["applied_note"] = args.reason or ""
        prop.setdefault("history", []).append({"ts": now, "event": "applied", "reason": args.reason or ""})
        _commit(fpath, prop, {"event": "applied", "slug": prop["slug"], "ts": now, "note": args.reason or ""})
    print("proposal %s marked applied" % prop["slug"])
    return 0


def _seal_test(fpath, prop, plan):
    """Under both locks, attach exactly one case to the verified proposal. A step like the others:
    the file takes the case only once the ledger holds it (see _commit)."""
    slug = prop["slug"]
    stamp = _now_iso()
    current = dict(prop, change=plan, history=prop["history"] + [{"event": "test_prepared", "ts": stamp}])
    # An accepted case becomes executable at this step. Keep it resumable if the
    # agent stops before applying it. A background author already owns a job.
    job = {}
    if prop["status"] == "accepted" and prop.get("application", {}).get("state") != "running":
        current.pop("application", None)
        current["inline_job"] = {"state": "running", "batch": prop.get("application", {}).get("batch", ""),
                                 "destination": _destination()}
        job["application_sha"] = _projection(current)["application_sha"]
    _commit(fpath, current, {"event": "test_prepared", "ts": stamp, "slug": slug,
                             "change_sha": _projection(current)["change_sha"], **job})
    return current


def cmd_prepare_test(args) -> int:
    """Seal a case outside the skill. Never give old, manual suggestions new authority."""
    with _application_lock(), _queue_lock():
        states, _, problems = _ledger_view(start=False)
        if problems:
            return _refuse_on_ledger(problems, "--prepare-test")
        prop = _find_single_proposal(args.prepare_test)
        if not prop:
            return EXIT_ERROR
        refusal = _ledger_refusal(prop, states)
        if refusal:
            return _refuse_on_ledger([refusal], "--prepare-test")
        slug = prop["slug"]
        store = paths.store_dir()
        advice = prop.get("advice", {})
        if (slug != args.prepare_test or prop["status"] not in ("pending", "accepted") or prop["applied"]
                or _test_suggestion_store(prop) != auto_apply._store_id(store) or "test_base" not in advice
                or "change" in prop):
            print("Expected an intact, unprepared test suggestion in this installation.", file=sys.stderr)
            return EXIT_REFUSED
        app = prop.get("application", {})
        if app.get("state") in ("queued", "running"):
            print("Already preparing this test. Check --receipt or use --resume.", file=sys.stderr)
            return EXIT_REFUSED
        if prop["status"] == "accepted" and _lane_busy(prop, states):
            print("Another approval for this skill is pending. Use --resume first.", file=sys.stderr)
            return EXIT_REFUSED
        if "destination" in app and not _at_destination(app):
            print("Use the original data folder, store and log for " + slug, file=sys.stderr)
            return EXIT_REFUSED
        plan = test_preparation.from_file(prop, args.case_from, args.test_script or "")
        fpath = Path(prop.pop("_file"))
        current = _seal_test(fpath, prop, plan)
        if prop["status"] == "accepted":
            result = _apply_accepted(fpath, current)
        else:
            result = 0
    return cmd_receipt(slug, args.as_json, args.language) or result


def cmd_tests(args):
    """Test selection is a separate local operation, never a proposal option."""
    try:
        if args.register_test is not None:
            row = functional_tests.register(args.skill, args.register_test,
                                            args.test_name if args.test_name is not None else "default",
                                            args.test_timeout if args.test_timeout is not None else 30)
            value = row
            message = "Registered %s for %s (%s)." % (row["name"], args.skill, row["sha256"])
        elif args.run_tests:
            folder = auto_apply._folder(paths.store_dir(), args.skill, "improve")
            value = functional_tests.run(folder)
            message = value["status"] + " · " + str(len(value["tests"])) + " test(s)"
        elif args.unregister_test is not None:
            functional_tests.unregister(args.skill, args.unregister_test)
            value = {"removed": args.unregister_test}
            message = "Removed test %s for %s." % (args.unregister_test, args.skill)
        else:
            value = functional_tests.list_tests(args.skill)
            message = "\n".join("%s  %s  %ss  %s" % (r["name"], r.get("script", "generated"), r["timeout"], r["sha256"])
                                for r in value) or "No functional tests registered."
    except (ValueError, OSError, RuntimeError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else type(exc).__name__
        print("Test configuration: %s" % detail, file=sys.stderr)
        return EXIT_ERROR if isinstance(exc, OSError) else EXIT_REFUSED
    print(json.dumps(value, ensure_ascii=False, indent=2) if args.as_json else message)
    return EXIT_REFUSED if args.run_tests and value["status"] != "passed" else 0


def cmd_receipt(slug, as_json=False, language=""):
    """One verified local snapshot. Never present unverified success from an edited file."""
    _settle_if_torn()
    try:
        problems, events, items, unreadable = _verified_snapshot()
    except (OSError, ValueError, ledger.LedgerError) as exc:
        problems, events, items, unreadable = [type(exc).__name__], 0, [], 0
    prop = next((p for p in items if p["slug"] == slug), None)
    if not events and not problems:
        problems.append("No recorded history")
    if not prop and not problems:
        print("Unknown proposal. Use its full identifier.", file=sys.stderr)
        return EXIT_ERROR
    integrity = {"status": "failed" if problems else "passed", "events": events,
                 "proposals": len(items) + unreadable, "problems": len(problems)}
    result = {"slug": slug, "integrity": integrity, "functional_verified": False,
              "effect_verified": False}
    if problems:
        if as_json:
            print(json.dumps(result))
        print("Cannot verify this receipt. Check --verify-chain before taking further action.", file=sys.stderr)
        return EXIT_REFUSED
    app = prop.get("application", {})
    applied = prop.get("applied") is True
    verified = proposal_review.functional_verified(prop)
    pt = proposal_review.language(prop, language) == "pt-BR"
    summary = proposal_review.application_summary(prop, pt)
    result.update(skill=prop.get("skill"), status=prop["status"], applied=applied,
                  functional_verified=verified, application=app, summary=summary,
                  effect_verified=applied and proposal_acceptance.verified(app))
    result.update(_application_actions(prop))
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("%s — %s" % (slug, summary))
        for attempt in app.get("attempts", []):
            print("  %s %d  %s  %s  %s" % ("Tentativa" if pt else "Attempt", attempt["number"],
                  attempt["stage"], attempt["status"], attempt.get("rollback", "")))
            outcome = attempt["functional"]
            for test in outcome["tests"]:
                print("    %s  %s  %s" % (test["name"], test["status"], test.get("reason", "")))
            if "reason" in outcome:
                print("    " + outcome["reason"])
        if applied and "files" in app:
            if app["files"]:
                print(("Arquivos atualizados" if pt else "Updated files") + " — " + ", ".join(app["files"]))
            print(("Destinos verificados" if pt else "Verified destinations") + " — %d" % len(app.get("links", [])))
        print(("Histórico verificado" if pt else "History verified") + " (%d)." % events)
    return 0


def _console(text: str) -> str:
    """A console that cannot show a character gets a replacement, never an encoding error."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return text.encode(encoding, "replace").decode(encoding)


def cmd_failure_output(slug: str, as_json=False) -> int:
    """Read only. The evidence stays in the local state and never passes through the receipt."""
    try:
        found = failure_evidence.read(paths.state_dir(), slug)
    except (OSError, ValueError) as exc:
        print("Cannot read the local evidence: " + (str(exc) if isinstance(exc, ValueError) else type(exc).__name__),
              file=sys.stderr)
        return EXIT_REFUSED
    if as_json:
        print(json.dumps({"slug": slug, "notice": failure_evidence.NOTICE, "evidence": found}, indent=2))
        return 0
    if not found:
        print("No failure evidence kept for %s." % slug)
        return 0
    lines = [failure_evidence.NOTICE]
    for item in found:
        lines.append("Event %s - attempt %s - %s - rollback %s" % (
            item["event"], item["attempt"], item["finished_at"], item["rollback"]))
        candidate = item["candidate"]
        lines.append("  Candidate (%s): %s" % (candidate.get("scope"), candidate.get("folder") or "not kept"))
        for test in item["tests"]:
            lines.append("  %s - %s %s - output %s bytes%s" % (
                test.get("name"), test.get("status"), test.get("reason") or "exit %s" % test.get("exit_code"),
                test.get("output_total"), " (cut)" if test.get("output_cut") else ""))
        for name, text in item["outputs"].items():
            lines.append("----- output of %s (case data) -----" % name)
            # Every line of the case starts with "| ": a line of output never passes for the delimiter.
            lines.extend("| " + line for line in text.splitlines())
            lines.append("----- end -----")
    print(_console("\n".join(lines)))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    if not paths.state_dir().exists():
        print("No proposals yet", file=sys.stderr)
        return EXIT_ERROR
    _settle_if_torn()
    with _state_lock(read_only=True):
        prop = _find_single_proposal(args.show)
        if prop is None:
            return EXIT_ERROR
        states, _, problems = _ledger_view(start=False)
        if problems:
            return _refuse_on_ledger(problems, "--show")
        refusal = _ledger_refusal(prop, states) if ledger_started() else _review_refusal(prop)
        if refusal:
            return _refuse_on_ledger([refusal], "--show")
    prop.pop("_file", None)
    if args.as_json:
        print(json.dumps(dict(prop, decision_summary=proposal_review.decision_summary(prop, args.language)),
                         ensure_ascii=False, indent=2))
    else:
        print(f"[{prop['status']}] {prop['slug']} — {prop.get('title', '')}")
        print(proposal_review.card(prop, args.language))
    return 0


def cmd_pending(args: argparse.Namespace) -> int:
    # On a first read a missing directory already gives a complete empty snapshot.
    all_p, unreadable = [], []
    if paths.state_dir().exists():
        _settle_if_torn()
        with _state_lock(read_only=True):
            all_p, unreadable = _scan_proposals()
            states, _, problems = _ledger_view(start=False)
            if not problems:
                problems.extend(_queue_problems(all_p, unreadable, states))
            if problems:
                return _refuse_on_ledger(problems, "--pending")
    pending = [p for p in all_p if p.get("status") == "pending"]
    accepted_unapplied = [p for p in all_p if p.get("status") == "accepted" and not p.get("applied")]
    allowed, visible = _notice_candidates(pending)
    summary = {
        "automatic_notices": allowed,
        "notice_count": len(visible),
        "total": len(all_p),
        "pending": len(pending),
        "accepted_unapplied": len(accepted_unapplied),
        "accepted": sum(1 for p in all_p if p.get("status") == "accepted"),
        "rejected": sum(1 for p in all_p if p.get("status") == "rejected"),
        "items": [
            {
                "slug": str(p.get("slug") or Path(str(p.get("_file", "unknown"))).stem),
                "kind": str(p.get("kind") or "improve"),
                "skill": str(p.get("skill") or ""),
                "title": str(p.get("title") or ""),
                "status": str(p.get("status") or "pending"),
                "decided_by": str(p.get("decided_by") or ""),
                **({"recommendation": proposal_review.decision_summary(p, args.language)["recommendation"]}
                   if args.as_json and p.get("status") == "pending" else {}),
                **({"automatic": True} if "change" in p or
                   (test_preparation.requested(p) and test_preparation.enabled()) else {}),
                **({"test_suggestion": True} if _test_suggestion_store(p) else {}),
                **({"background": p["application"]["state"]} if "state" in p.get("application", {}) else {}),
                **({"retry": p["application"]["retry"]} if "retry" in p.get("application", {}) else
                   {"application_error": p["application"]["error"]}
                   if "error" in p.get("application", {}) else {}),
            }
            for p in pending + accepted_unapplied
        ],
        "unreadable": unreadable,
    }
    for item, prop in zip(summary["items"][len(pending):], accepted_unapplied):
        pt = proposal_review.language(prop, args.language) == "pt-BR"
        item["application_summary"] = proposal_review.application_summary(prop, pt)
        if not unreadable:
            item.update(_application_actions(prop, panel=True))
    if unreadable:
        print(
            "[skill-forge] %d proposal file(s) could not be read: %s" % (len(unreadable), ", ".join(unreadable)),
            file=sys.stderr,
        )
    # The counts above cover only the files that could be read, so a damaged queue is an error.
    status = 1 if unreadable else 0
    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return status
    print("proposals: total=%d pending=%d accepted_unapplied=%d rejected=%d unreadable=%d" % (
        summary["total"], summary["pending"], summary["accepted_unapplied"], summary["rejected"], len(unreadable)
    ))
    for item, proposal in zip(summary["items"], pending + accepted_unapplied):
        print("  [%s] %s (%s): %s" % (item["status"], item["slug"], item["skill"] or "new", item["title"]))
        print(proposal_review.card(proposal, args.language))
        if "next_action" in item:
            pt = proposal_review.language(proposal, args.language) == "pt-BR"
            print(("Após corrigir a causa, retome com o mesmo aceite via " if pt else
                   "After fixing the cause, reuse the approval with ") + item.get("review_action", item["next_action"]))
    return status


def cmd_observe(args: argparse.Namespace) -> int:
    _append_jsonl("observations.jsonl", {
        "ts": _now_iso(),
        "session": args.session or "",
        "skill": args.skill,
        "note": args.note,
        "source": "agent",
    })
    print(f"observation recorded for {args.skill}" if SAFE_SKILL_NAME_RE.fullmatch(args.skill) else "observation recorded")
    print(TASK_REVIEW)
    return 0


def _test_target(skill: str, observed: str = "", language: str = "") -> tuple:
    """Scope usage to a real installed skill. Keep only the store digest and a language code."""
    try:
        if not auto_apply.NAME.fullmatch(skill) or auto_apply.DEVICE.fullmatch(skill):
            return "", ""
        store = paths.store_dir()
        folder = store / skill
        if observed and Path(observed).resolve() != folder / "SKILL.md":
            return "", ""
        raw = auto_apply._snapshot(folder, "SKILL.md")
        header = kit_io.read_frontmatter((raw or b"").decode("utf-8-sig"))
        if not header or header.get("name") != skill:
            return "", ""
        lang = proposal_review.language({"text": header.get("description") or ""}, language)
        return auto_apply._store_id(store), lang
    except (OSError, ValueError, RuntimeError):
        return "", ""


def _case_action(slug: str) -> str:
    return ("Working agent: prepare this test now without another user request. Write case.py outside "
            "the store with def check(document, module) returning True for expected synthetic results "
            "and False for missing functions, inert behavior or wrong results. Check callable(getattr(module, "
            "'function_name', None)) before using a bundled function. Never run the test on the host. "
            f"Use the same Skill-Forge command as before with --prepare-test {slug} --case-from case.py "
            "and add --test-script scripts/<filename>.py for the actual bundled Python file if needed. "
            "Use the original filename relative to the skill folder. "
            "An existing acceptance starts isolated execution and registration. Otherwise only stage the test.")


def _with_test(entry: dict, prop: dict) -> dict:
    _, visible = _notice_candidates([prop])
    result = dict(entry, test_suggestion=prop["slug"], automatic_notices=bool(visible))
    if prop.get("advice", {}).get("test_base") and "change" not in prop:
        result.update(needs_test_case=True, next_action=_case_action(prop["slug"]))
    return result


def _suggest_test_locked(entry: dict, store: str, language: str) -> dict:
    """Best effort under the state lock. Never infer a review, a vote or a runnable edit."""
    if not store:
        return entry
    skill = entry["skill"]
    try:
        if functional_tests.list_tests(skill):
            return entry
        urgent = skill in {s.strip() for s in os.environ.get("SKILLFORGE_HIGH_IMPACT", "").split(",")}
        count = task_reviews.confirmed_tasks(entry["task"], skill, store)
        if count < (1 if urgent else 3) or _proposals_dir().is_symlink():
            return entry
        # This use may add a proposal, so what an interrupted command left is settled first.
        _settle_interrupted()
        items, unreadable = _scan_proposals()
        if unreadable:
            return entry
        for prop in items:
            scope = _test_suggestion_store(prop)
            if scope == store and prop["skill"] == skill and prop["status"] == "pending":
                states, _, problems = _ledger_view(start=False)
                if not problems and not _ledger_refusal(prop, states):
                    return _with_test(entry, prop)
                return entry
            # Keep a rejection or acceptance final for this skill in this store.
            if scope and (prop["status"] == "pending" or (scope == store and prop["skill"] == skill)):
                return entry
        states, _, problems = _ledger_view(start=False)
        if problems or _queue_problems(items, unreadable, states):
            return entry
        if items and not ledger_started():
            return entry  # Only an explicit proposal operation may adopt old records.
        suggestion = proposal_review.test_suggestion(skill, store, count, urgent, language)
        raw = auto_apply._snapshot(paths.store_dir() / skill, "SKILL.md")
        if not raw:
            return entry
        case = functional_cases.decision_case(raw)
        if case:
            suggestion["change"] = {"mode": "functional-test", "store": store, "files": {},
                                    "base": {"SKILL.md": auto_apply.digest(raw)},
                                    "case_sha256": functional_cases.fingerprint(case)}
            suggestion["text"] = (
                "Ao aprovar, você autoriza o kit a testar as ações da tabela de decisão. "
                "Ele simula a falta das regras e a troca de duas ações. Só cadastra o teste se ele detectar "
                "os dois erros. A skill permanece intacta." if language == "pt-BR" else
                "Approval tests the actions in the decision table. Skill-Forge removes the rules and swaps "
                "two actions in separate copies. It registers the test only if it catches both errors. "
                "The skill stays unchanged.")
        else:
            suggestion["advice"]["test_base"] = auto_apply.digest(raw)
            if test_preparation.offer(suggestion["advice"], paths.store_dir() / skill, raw):
                suggestion["text"] += (
                    " Se faltar o teste, seu aceite autoriza o Codex CLI a criá-lo. O provedor do Codex "
                    "pode receber o SKILL.md e os módulos Python da skill citados nele." if language == "pt-BR" else
                    " If the test is missing, approval authorizes Codex CLI to write it. The Codex provider "
                    "may receive SKILL.md and the bundled Python modules it references.")
            suggestion["text"] += (
                " O agente prepara um caso isolado. Ao aprovar, o kit usa Docker local e só cadastra "
                "o teste se passar na versão instalada e detectar duas falhas simuladas." if language == "pt-BR" else
                " The agent prepares an isolated case. On approval the kit uses local Docker and registers "
                "the test only if it passes on the installed version and detects two simulated failures.")
        saved, _ = _save_proposal_locked(suggestion, states)
        return _with_test(entry, saved)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError, ledger.LedgerError) as exc:
        print(f"Functional test suggestion skipped ({type(exc).__name__}).", file=sys.stderr)
        return entry


def _test_notice(entry: dict, *, manual: bool = False) -> str:
    if "test_suggestion" not in entry:
        return ""
    if entry.get("automatic_notices") is False:
        reference = f" Functional test record {entry['test_suggestion']}." if manual else ""
        return (reference + " automatic_notices=false. Keep the record for manual review. "
                + entry.get("next_action", "")).rstrip()
    return (f" Skill-Forge suggested a functional test ({entry['test_suggestion']}). "
            "This test proposal is awaiting a human decision even if the skill needs no edits. "
            "Show its ID and recommendation separately in your answer. Do not approve it. "
            + entry.get("next_action", "")).rstrip()


def _note_use(task: str, skill: str, session: str, harness: str, via: str, *,
              language: str = "", observed: str = "", qualified_name: str = "",
              execution: Optional[dict] = None) -> dict:
    task_reviews.check_names(task, skill)
    with _state_lock():
        now = datetime.now(timezone.utc).isoformat()
        # Keep the existing telemetry independent of journal availability.
        _append_locked("skills-used.jsonl", {
            "ts": now, "harness": harness, "session": session, "task": task, "skill": skill, "via": via,
        })
        foreign = ":" in qualified_name and qualified_name != f"allla-skill-forge:{skill}"
        store, lang = ("", "") if foreign else _test_target(skill, observed, language)
        facts = (outcome_review.observe(task,skill,execution)
                 if store and execution and execution.get("script") else None)
        entry = task_reviews.record_use(task, skill, session, harness, via, now, store=store,
                                        observation=facts,observed_by_hook=execution is not None)
        return entry if via == "read" or not session else _suggest_test_locked(entry, store, lang)


def _review_notice(task: str, skill: str, harness: str = "") -> str:
    command = '"${SKILLFORGE_ROOT:-$(cat "${SKILLFORGE_DATA:-$HOME/.skillforge}/root")}/engine/session_learning.py"'
    # A headless Grok Build run may permit the engine but cannot authorize nested shell commands.
    if harness == "grok":
        import shlex
        command = shlex.quote(Path(__file__).resolve().as_posix())
    return (
        f"Skill-Forge recorded {skill}. Wait until the work is done. If you assessed it before running it, "
        "review it again. Compare the tool output with your answer and check any manual corrections. "
        "Before answering, compare the exact steps in this skill with "
        "the project requirements and the steps that actually worked. Did you need a workaround? "
        "A successful result can still reveal a reusable fix. Record the outcome in the user's language. "
        f"For a useful fix, follow the project rules and run --propose --task {task} --skill {skill} "
        "with the evidence, change, benefit, recommendation and reason. Prepare the exact edit with "
        "--instruction or --change-from and report the test in --tested. Attach a reproducible case "
        "with --acceptance-from or --acceptance-python when possible. Check effect_verified in the receipt. "
        "Use --suggestion-only for ideas. "
        f"Only if the skill needs no improvement, run python3 {command} "
        f"--reviewed --skill {skill} --task {task} --reason \"<what you checked and why it suffices>\". "
        "For an existing matching proposal add --proposal SLUG to --reviewed. "
        "Never approve or edit the skill during review. Omit private data."
    )


def _attach_review(args: argparse.Namespace, proposal: dict) -> None:
    # The proposal is durable and the writer still holds the state lock.
    # A broken review journal must not stop a suggestion or invite a duplicate retry.
    try:
        reason = args.reason if task_reviews.safe_reason(args.reason) else "See the linked proposal for the verified finding."
        entry = task_reviews.assess(args.task, args.skill, args.session, reason, proposal["slug"], _now_iso(),
                                    plan=proposal.get("change"))
        store, lang = _test_target(args.skill, language=args.language)
        notice = _test_notice(_suggest_test_locked(entry, store, lang))
        if notice:
            print(notice.strip())
    except (OSError, ValueError, ledger.LedgerError) as exc:
        print(f"Proposal saved, review NOT recorded ({type(exc).__name__}). "
              "Check --reviews and link this proposal with --reviewed --proposal.", file=sys.stderr)


def _review_report(args: argparse.Namespace) -> dict:
    _settle_if_torn()
    if not (paths.state_dir() / ".lock").exists():
        return task_reviews.report(args.session, args.task, args.skill)
    with _state_lock(read_only=True):
        result = task_reviews.report(args.session, args.task, args.skill)
        try:
            store = auto_apply._store_id(paths.store_dir())
            items, unreadable = _scan_proposals()
            pending = [p for p in items if _test_suggestion_store(p) == store and p["status"] == "pending"]
            if pending and not unreadable:
                states, _, problems = _ledger_view(start=False)
                for prop in pending:
                    if problems or _ledger_refusal(prop, states):
                        continue
                    if any(r["skill"] == prop["skill"] and task_reviews.confirmed_tasks(r["task"], r["skill"], store)
                           for r in result["items"]):
                        return _with_test(result, prop)
        except (OSError, ValueError, RuntimeError, ledger.LedgerError):
            pass  # Queue problems must not hide the independent assessment.
        return result


def _record_review(args: argparse.Namespace) -> dict:
    with _queue_lock():
        if args.proposal:
            proposal = _find_single_proposal(args.proposal)
            states, _, problems = _ledger_view(start=False)
            if (not proposal or proposal["slug"] != args.proposal or problems
                    or proposal.get("skill") != args.skill or proposal["status"] != "pending"
                    or _ledger_refusal(proposal, states)):
                raise ValueError("Use the full ID of a matching, intact, pending proposal.")
        entry = task_reviews.assess(args.task, args.skill, args.session, args.reason, args.proposal, _now_iso(),
                                    plan=proposal.get("change") if args.proposal else None)
        store, lang = _test_target(args.skill, language=args.language)
        if not args.proposal and store:
            row = task_reviews._rows().get((args.task,args.skill))
            if row:
                entry = _second_look_locked(row, final=False) or entry
        return _suggest_test_locked(entry, store, lang)


def cmd_reviews(args: argparse.Namespace) -> int:
    try:
        if args.reviews:
            entry = _review_report(args)
            if not args.as_json:
                print(task_reviews.render(entry, args.language) + _test_notice(entry, manual=True))
                return 0
        elif args.use:
            if args.task:
                task = args.task
                with _queue_lock():
                    session, harness = task_reviews.task_context(task, args.session)
            else:
                task = uuid.uuid4().hex
                session, harness = args.session or task, "agent"
            entry = _note_use(task, args.skill, session, harness, "declared", language=args.language)
        else:
            entry = _record_review(args)
        if "proposal" in entry and not paths.follow_up_allowed():
            entry = dict(entry, automatic_notices=False)
        if args.as_json:
            print(json.dumps(entry, ensure_ascii=False, indent=2))
        elif args.use:
            print(_review_notice(entry["task"], entry["skill"]) + _test_notice(entry, manual=True))
        else:
            print(f"Review recorded for {entry['skill']} ({entry['status']}) in task {entry['task']}."
                  + _test_notice(entry, manual=True))
            if entry.get("reviewer")=="local":
                print(entry["reason"], entry.get("proposal", ""))
                if entry.get("automatic_notices") is False:
                    print("automatic_notices=false. Keep this record for manual review.")
        if not args.reviews:
            _follow_pending()
        return 0
    except ValueError as exc:
        print(f"Review refused. {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except (OSError, ledger.LedgerError) as exc:
        print(f"Review history unavailable ({type(exc).__name__}). Check the journal and its anchor.", file=sys.stderr)
        return EXIT_ERROR


def _second_look_locked(row: dict, response: str = "", single: bool = False, *, final=True) -> Optional[dict]:
    """Review the latest use under the state lock. No model call, vote, or application."""
    if row["status"] == "proposed" or row.get("reviewer") == "local":
        return None
    skill = row["skill"]
    store, language = _test_target(skill)
    if not store or row.get("_store") != store:
        return None
    facts = row["_observation"]
    pt = language == "pt-BR"
    if facts.get("individual_status_unknown"):
        reason = (
            "Falta confirmar o resultado individual do comando. Execute o programa separadamente."
            if pt else "The individual command result is unknown. Run the program separately to check it."
        )
    elif facts.get("finding"):
        if not outcome_review.current(skill, facts):
            reason = (
                "A fonte mudou depois da execução. Confira a nova versão."
                if pt
                else "The source changed after the run. Check the new version."
            )
        else:
            suggestion = outcome_review.suggestion(row, store, language)
            items, unreadable = _scan_proposals()
            states, _, problems = _ledger_view(start=False)
            reason = (
                "Há uma divergência. Confira a integridade da fila antes de propor."
                if pt
                else "The result conflicts with the rule. Check queue integrity before proposing."
            )
            if (
                not problems
                and not unreadable
                and not _proposals_dir().is_symlink()
                and (not items or ledger_started())
                and not _queue_problems(items, unreadable, states)
            ):
                # The queue is shared across sessions and potentially across stores.
                matching = [
                    p
                    for p in items
                    if p["skill"] == skill
                    and all(
                        (p.get("advice") or {}).get(k) == suggestion["advice"][k]
                        for k in ("outcome_store", "outcome_version", "outcome_kind")
                    )
                ]
                prop = next((p for p in matching if p["status"] == "pending"), None)
                if not matching:
                    import later_effects

                    later_effects.annotate(sys.modules[__name__], items, row, suggestion, pt)
                    prop, _ = _save_proposal_locked(suggestion, states)
                if prop:
                    return task_reviews.record_check(
                        row, _now_iso(), suggestion["advice"]["why"], prop["slug"]
                    )
                reason = (
                    "A mesma sugestão já teve uma decisão. Confira o resultado atual."
                    if pt
                    else "The same suggestion already has a decision. Check the current outcome."
                )
    elif not final:
        return None
    elif outcome_review.inconsistent(row, response, single):
        reason = (
            "A entrega ou execução exige conferência. Ainda falta comprovar a causa."
            if pt
            else "The delivery or execution needs another check. The cause is unconfirmed."
        )
    elif row["status"] == "missing":
        reason = (
            "Falta uma avaliação conclusiva deste uso."
            if pt
            else "There is not enough evidence to assess this use."
        )
    else:
        return None
    return task_reviews.record_check(row, _now_iso(), reason)


def _finish_reviews(harness: str, session: str, task: str, response: str) -> None:
    if not session or not task or not task_reviews.journal().exists():
        return
    with _queue_lock():
        rows = [
            row
            for row in task_reviews._rows().values()
            if (row["session"], row["task"], row["harness"]) == (session, task, harness)
        ]
        executed = sum(bool(row["_observation"]) for row in rows)
        for row in rows:
            _second_look_locked(
                row, response, single=len(rows) == 1 or (executed == 1 and bool(row["_observation"]))
            )


def _record_tools(harness: str, session: str, task: str, events: list) -> str:
    notices = []
    for event in events:
        skill = event["skill"]
        entry = _note_use(task, skill, session, harness, event["via"], execution=event)
        facts = entry.get("observation", {})
        notice = _review_notice(task, skill, harness) + _test_notice(entry)
        if facts.get("individual_status_unknown"):
            notice = "Run the program separately to confirm its individual result. " + notice
        elif facts.get("finding"):
            f = facts["finding"]
            issue = (
                f"The script counted {f['actual']} entries, but the rule requires one per key "
                f"and only {f['expected']} are distinct."
                if f["kind"] == "unique"
                else f"The result includes {f['actual']} of {f['expected']} required fields."
            )
            notice = issue + " Check the source, correct the delivery and propose a reusable fix. " + notice
        elif facts.get("failure"):
            notice = "Check whether the execution failure came from this skill. " + notice
        notices.append(notice)
    return "\n".join(notices)


def _hermes_turn(payload):
    session, turn = payload.get("session_id"), payload.get("turn_id")
    if not all(isinstance(k, str) and k.strip() for k in (session, turn)):
        return "", ""
    return session, review_hooks.external_task("hermes", session, turn)


def cmd_hermes_stop() -> int:
    payload = _read_stdin_json()
    session, task = _hermes_turn(payload)
    _finish_reviews("hermes", session, task, payload.get("response", ""))
    print("{}")
    _follow_pending()
    return 0


def _external_tool(harness: str) -> int:
    payload = _read_stdin_json()
    if harness == "hermes" and "command" in payload:
        session, task = _hermes_turn(payload)
        notice = (
            _record_tools(harness, session, task, review_hooks.tool_events(harness, payload)) if task else ""
        )
        print(json.dumps({"additional_context": notice, "automatic_notices": paths.follow_up_allowed()}
                         if notice else {}))
        return 0
    event = review_hooks.external(harness, payload)
    notice = {}
    if event:
        session, task, skill, via = event
        args = payload["tool_input"] if harness == "cursor" else {}
        observed = (args.get("file_path") or args.get("path") or "") if via == "read" else ""
        name = (args.get("skill") or args.get("name") or "") if via == "invoke" else ""
        entry = _note_use(task, skill, session, harness, via, observed=observed, qualified_name=name,
                          execution={} if harness == "hermes" else None)
        notice["additional_context"] = _review_notice(task, skill) + _test_notice(entry)
        if harness == "hermes":
            notice["automatic_notices"] = entry.get("automatic_notices", paths.follow_up_allowed())
            if "test_suggestion" in entry:
                # Workflow metadata stays available even when there is no case left to prepare.
                notice["test_suggestion"] = entry["test_suggestion"]
    print(json.dumps(notice))
    return 0


def cmd_evidence(args: argparse.Namespace) -> int:
    used = _read_jsonl("skills-used.jsonl")
    obs = _read_jsonl("observations.jsonl")
    unmatched = _read_jsonl("skill-match-gaps.jsonl")
    if args.session:
        used = [r for r in used if r.get("session") == args.session]
        obs = [r for r in obs if r.get("session") == args.session]
        unmatched = [r for r in unmatched if r.get("session") == args.session]
    counts = usage.count_uses(used)
    proposals, unreadable = _scan_proposals()
    panel = {
        "generated_at": _now_iso(),
        "session": args.session or "all",
        "skills_used": dict(counts.most_common(20)),
        "observations": obs[-20:],
        "unmatched_prompts": unmatched[-20:],
        "pending_proposals": len([p for p in proposals if p.get("status") == "pending"]),
        "unreadable_proposals": len(unreadable),
    }
    try:
        panel["reviews"] = {key: value for key, value in _review_report(args).items() if key != "items"}
    except (OSError, ledger.LedgerError):
        panel["reviews"] = {"status": "unavailable"}
    print(json.dumps(panel, ensure_ascii=False, indent=2))
    return 0


def _already_recorded_prompt(session_id: str, prompt_hash: str, harness: str = "") -> bool:
    if not session_id:
        return False
    for rec in reversed(_read_jsonl_tail("prompts.jsonl")[-50:]):
        if harness and rec.get("harness") not in (None, "", harness):
            continue
        if rec.get("session") == session_id and rec.get("prompt_sha") == prompt_hash:
            return True
    return False


def _log_prompt_text() -> bool:
    """Prompt text is kept only on an explicit "1": a typo or "true" keeps the default, which is off."""
    return os.environ.get(LOG_PROMPTS_ENV) == "1"


def cmd_purge_prompts(args: argparse.Namespace) -> int:
    """Removes the prompt text hooks kept, current file and rotated generations. Agent notes stay."""
    purged = dropped = files = 0
    with _state_lock():
        for name, field, carries_prompt in PROMPT_TEXT_FIELDS:
            for path in paths.telemetry_files(name):
                kept: List[str] = []
                changed = False
                for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not raw.strip():
                        continue
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        rec = None
                    if not isinstance(rec, dict):
                        # Nothing can tell what an unreadable line holds, so it goes too.
                        dropped += 1
                        changed = True
                        continue
                    if field in rec and carries_prompt(rec):
                        del rec[field]
                        rec["purged"] = True
                        purged += 1
                        changed = True
                        kept.append(json.dumps(rec, ensure_ascii=False))
                    else:
                        kept.append(raw)
                if changed:
                    kit_io.atomic_write_text(path, "".join(line + "\n" for line in kept))
                    files += 1
    print("purged prompt text from %d records in %d files (%d unreadable line%s dropped)"
          % (purged, files, dropped, "" if dropped == 1 else "s"))
    return 0


def _handle_prompt(session_id: str, prompt_text: str, harness: str, *, first_invocation: bool = False) -> list[str]:
    notices: List[str] = []
    prompt_text, own_words = user_text(prompt_text)
    if not prompt_text:
        return notices
    prompt_sha = hashlib.sha256(prompt_text.encode("utf-8", "replace")).hexdigest()[:16]
    if _already_recorded_prompt(session_id, prompt_sha, harness):
        # A later task can have exactly the same wording. Deduplicate telemetry,
        # not the first review notice of a new Antigravity turn.
        return ["[skill-forge] " + TASK_REVIEW] if first_invocation else notices
    _append_jsonl("prompts.jsonl", {
        "ts": _now_iso(),
        "harness": harness,
        "session": session_id,
        "chars": len(prompt_text),
        "prompt_sha": prompt_sha,
    })
    keep_text = _log_prompt_text()
    last_skill = _recent_skill_for_session(session_id, harness)
    if last_skill and CORRECTION_RE.search(own_words):
        correction: Dict[str, Any] = {
            "ts": _now_iso(),
            "harness": harness,
            "session": session_id,
            "skill": last_skill,
            "prompt_sha": prompt_sha,
            "chars": len(prompt_text),
            "source": "correction_hook",
        }
        if keep_text:
            correction["note"] = own_words[:200]
        _append_jsonl("observations.jsonl", correction)
        if SAFE_SKILL_NAME_RE.fullmatch(last_skill):
            notices.append(
                f"[skill-forge] Correction detected after using skill `{last_skill}`. "
                f"Check now whether the skill caused the problem. {TASK_REVIEW}"
            )
    # Antigravity can inject context before inference. PostToolUse records the operation.
    # Host-only input and repeated invocations already returned above.
    if first_invocation and not notices:
        notices.append("[skill-forge] " + TASK_REVIEW)
    try:
        hits = skill_match.query_index(prompt_text, paths.store_dir(), top=3)
    except (OSError, ValueError, RecursionError):
        notices.append("[skill-forge] Cannot verify routing. Check the store and skill-match/routing.json.")
        return notices
    if not hits and skill_match._engine_request(prompt_text):
        notices.append("[skill-forge] Compare the release with the installed engine and reproduce the gap in a copy.")
    if not hits and len(prompt_text.split()) >= 5:
        gap: Dict[str, Any] = {
            "ts": _now_iso(),
            "harness": harness,
            "session": session_id,
            "prompt_sha": prompt_sha,
            "chars": len(prompt_text),
        }
        if keep_text:
            gap["prompt_preview"] = prompt_text[:160]
        _append_jsonl("skill-match-gaps.jsonl", gap)
    elif hits:
        suggested = skill_match.suggestions(hits)
        if suggested:
            notices.append(
                "[skill-forge] Top skill candidates: %s (use `skill-match` to confirm)." % ", ".join(suggested)
            )
    return notices


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _task_notice(task: str) -> str:
    return (f" Use --task {task} for captured skills. Check --reviews --task {task} "
            "before recording a use manually. Skip --use if this skill is already listed.")


def cmd_agy_invocation() -> int:
    payload = _read_stdin_json()
    session_id = str(payload.get("conversationId") or "")
    prompt_text = str(payload.get("lastUserInput") or "")
    inv_num = _safe_int(payload.get("invocationNum"), default=0)

    notices: List[str] = []
    # Deduplicate across repeated PreInvocation calls within the same turn.
    notices.extend(_handle_prompt(session_id, prompt_text, "antigravity", first_invocation=inv_num == 0))
    if inv_num == 0 and user_text(prompt_text)[0]:
        task = review_hooks.begin("antigravity", session_id)
        if notices:
            notices[0] += _task_notice(task)
    steps = [{"systemMessage": {"systemMessage": msg}} for msg in notices]
    token = None
    if inv_num == 0 and (payload.get("rootConversationId") or session_id) == session_id:
        notice = _opening_notice("antigravity", session_id)
        if notice["reminder"]:
            text = notice["reminder"]
            message = {"systemMessage": text + " Skill-Forge handles this notice. Do not repeat it unprompted."}
            steps.append({"systemMessage": message})
            token = notice.get("delivery")
            try:
                import notice_channels
                if notice_channels.is_agy_cli(payload):
                    if token:
                        import notice_delivery
                        notice_delivery.forward(token, "antigravity", "terminal")
                    outcome = notice_channels.terminal(text)
                    recovering = False
                    if token:
                        _, recovering = notice_delivery.complete(token, "antigravity", "terminal", outcome, _detach)
                    if outcome == "failed" and not recovering:
                        message["metadata"] = {"user_markdown": text}
                    else:
                        token = None
                else:
                    message["metadata"] = {"user_markdown": text}
            except (OSError, ValueError, RuntimeError, ImportError):
                # A missing adapter must never erase the task review in the other steps.
                message["metadata"] = {"user_markdown": text}
    _publish_opening({"injectSteps": steps, "terminationBehavior": ""}, token, "antigravity", "user_markdown")
    if inv_num == 0:
        _follow_pending()
    return 0


def cmd_agy_tool() -> int:
    import tool_events

    payload = _read_stdin_json()
    session_id = str(payload.get("conversationId") or "")
    tc = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    t_args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
    raw_path = str(t_args.get("Path") or t_args.get("AbsolutePath") or t_args.get("path") or "")
    m = SKILL_PATH_RE.search(raw_path.replace("\\", "/"))
    events = review_hooks.tool_events("antigravity",payload)
    if events:
        task = review_hooks.current("antigravity", session_id)
        _record_tools("antigravity",session_id,task,events)
    elif (m and SAFE_SKILL_NAME_RE.fullmatch(m.group(1)) and not payload.get("error")
          and not tool_events.incomplete(payload, t_args, {}, read=True)
          and not any(k in payload for k in ("result", "toolResult", "toolResponse", "tool_response"))
          and tc.get("name", "") in ("", "view_file", "read_file")):
        # Preserve legacy telemetry for outside reads, never credit them to an installed namesake.
        task = review_hooks.current("antigravity", session_id)
        _note_use(task, m.group(1), session_id, "antigravity", "read", observed=raw_path, execution={})
    print("{}")
    return 0


def cmd_agy_stop() -> int:
    payload = _read_stdin_json()
    _native_finish(payload,"antigravity")
    review_hooks.end("antigravity", str(payload.get("conversationId") or ""))
    _append_jsonl("sessions-end.jsonl", {
        "ts": _now_iso(),
        "harness": "antigravity",
        "session": str(payload.get("conversationId") or ""),
        "reason": str(payload.get("terminationReason") or ""),
    })
    print(json.dumps({"decision": "allow"}))
    _follow_pending()
    return 0


def cmd_cc_start() -> int:
    # Skills can also be read as files, without a PostToolUse(Skill) event.
    payload = _read_stdin_json()
    agent = review_hooks.native_harness(payload)
    notice = _opening_notice(agent, review_hooks.native_session(payload))
    reminder = notice["reminder"]
    context = "[skill-forge] " + TASK_REVIEW
    if reminder:
        context += "\n" + reminder
    if (payload.get("hook_event_name") == "SessionStart" or payload.get("hookEventName") == "SessionStart"
            or os.environ.get("GROK_HOOK_EVENT") == "session_start"):
        # Grok reads only the top-level systemMessage on SessionStart. Claude also accepts
        # additionalContext. Keep the review instructions out of the user-facing message.
        if reminder:
            context += "\nSkill-Forge handles this notice. Do not repeat the reminder or its IDs unless asked."
        result = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}
        if reminder:
            result["systemMessage"] = reminder
        _publish_opening(result, notice.get("delivery"), agent, "systemMessage")
    else:
        _publish_opening(context, notice.get("delivery"), agent, "context", plain=True)
    _follow_pending()
    return 0


def cmd_cc_prompt() -> int:
    payload = _read_stdin_json()
    harness, session_id = review_hooks.native_harness(payload), review_hooks.native_session(payload)
    prompt_text = str(payload.get("prompt") or "")
    task = review_hooks.begin(harness, session_id) if user_text(prompt_text)[0] else ""
    notices = _handle_prompt(session_id, prompt_text, harness)
    if notices and task and session_id:
        notices[0] += _task_notice(task)
    for msg in notices:
        print(msg)
    return 0


def cmd_cc_skill() -> int:
    payload = _read_stdin_json()
    harness, session_id = review_hooks.native_harness(payload), review_hooks.native_session(payload)
    if review_hooks.is_interruption(payload):
        attempt = review_hooks.interruption(harness, payload)
        if attempt and task_reviews.journal().exists():
            with _queue_lock():
                _, lang = _test_target(attempt["skill"])
                task_reviews.record_interruption(attempt, _now_iso(), pt=lang == "pt-BR")
        return 0
    name = payload.get("tool_name") or payload.get("toolName")
    if name and name not in ("Skill", "skill"):
        events = review_hooks.tool_events(harness, payload)
        if not events:
            return 0
        notice = _record_tools(harness, session_id, review_hooks.current(harness, session_id), events)
    else:
        tool_in = payload.get("tool_input") or payload.get("toolInput") or {}
        if not isinstance(tool_in, dict) or payload.get("is_error") or payload.get("success") is False:
            return 0
        raw_name = str(tool_in.get("skill") or tool_in.get("name") or "").strip()
        skill_name = raw_name.split(":")[-1].strip()
        if not SAFE_SKILL_NAME_RE.fullmatch(skill_name):
            return 0
        task = review_hooks.current(harness, session_id)
        entry = _note_use(
            task, skill_name, session_id, harness, "invoke", qualified_name=raw_name, execution={}
        )
        notice = f"[skill-forge] Used skill `{skill_name}`. Task {task}. {TASK_REVIEW}" + _test_notice(entry)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": notice}}))
    return 0


def _native_finish(payload, harness):
    session = review_hooks.native_session(payload)
    if session and task_reviews.journal().exists():
        answer = payload.get("last_assistant_message") or payload.get("lastAssistantMessage") or ""
        _finish_reviews(harness, session, review_hooks.current(harness, session), answer)


def cmd_cc_stop() -> int:
    payload = _read_stdin_json()
    _native_finish(payload, review_hooks.native_harness(payload))
    _follow_pending()
    return 0


def cmd_cc_end() -> int:
    payload = _read_stdin_json()
    harness, session = review_hooks.native_harness(payload), review_hooks.native_session(payload)
    _native_finish(payload, harness)
    review_hooks.end(harness,session)
    _append_jsonl("sessions-end.jsonl", {
        "ts": _now_iso(),
        "harness": harness,
        "session": session,
        "reason": str(payload.get("reason") or "session_end"),
    })
    return 0


def _run_hook(name: str, handler: Callable[[], int]) -> int:
    """Telemetry hooks observe a session; they must never break it or block a prompt."""
    try:
        return handler()
    except Exception as exc:  # noqa: BLE001 - any failure here must stay out of the user's way
        print("[skill-forge] %s hook skipped: %s" % (name.replace("_", "-"), exc.__class__.__name__), file=sys.stderr)
        fallback = _HOOK_FALLBACK_OUTPUT.get(name)
        if fallback is not None:
            print(fallback)
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Skill-Forge portable session learning engine.")
    sub = p.add_mutually_exclusive_group(required=True)
    sub.add_argument("--propose", action="store_true")
    sub.add_argument("--work-context", action="store_true", help="Look up local work hints for this task")
    sub.add_argument("--review-packet", action="store_true", help="Prepare an independent review without saving a proposal")
    sub.add_argument("--show", metavar="SLUG", help="Show one proposal and its local review")
    sub.add_argument("--decide", metavar="SLUG")
    sub.add_argument("--receipt", metavar="SLUG", help="Verify the application receipt and history together")
    p.add_argument("--failure-output", action="store_true",
                   help="With --receipt: show the local evidence of a rejected application, read only")
    sub.add_argument("--register-test", metavar="FILE", help="Pin an independently trusted Python test for --skill")
    sub.add_argument("--unregister-test", metavar="NAME", help="Remove a local test registration for --skill")
    sub.add_argument("--prepare-test", metavar="SLUG", help="Attach an isolated case to a test suggestion")
    p.add_argument("--case-from", metavar="FILE", help="Standalone local Python test for --prepare-test")
    p.add_argument("--test-script", metavar="scripts/name.py", help="Optional subject for --prepare-test")
    sub.add_argument("--run-tests", action="store_true", help="Run the registered tests for --skill now")
    sub.add_argument("--list-tests", action="store_true", help="List locally trusted tests for --skill")
    p.add_argument("--test-name", help="Test name for --register-test (default: default)")
    p.add_argument("--test-timeout", type=int, help="Time limit in seconds for --register-test (default: 30)")
    sub.add_argument("--review", nargs="*", metavar="SLUG", help="Review pending votes and approved installations, retry failed applications individually")
    sub.add_argument("--resume", action="store_true", help="Drain queued and interrupted background applications")
    sub.add_argument("--follow-up", action="store_true",
                     help="Ask for the second opinions that are due, if turned on, then show the macOS notice")
    sub.add_argument("--applied", metavar="SLUG")
    sub.add_argument("--retry", metavar="SLUG", help="Retry the original, already accepted change")
    sub.add_argument("--pending", action="store_true")
    sub.add_argument("--notice-history", action="store_true", help="Inspect recent opening reminder deliveries")
    p.add_argument("--grok-session", metavar="UUID", help="Check one Grok session for its own notification")
    sub.add_argument("--notice-receipt", metavar="TOKEN", help=argparse.SUPPRESS)
    sub.add_argument("--recover-notice", metavar="TOKEN", help=argparse.SUPPRESS)
    p.add_argument("--channel", choices=("hermes",), help=argparse.SUPPRESS)
    p.add_argument("--outcome", choices=("displayed", "emitted", "failed"), help=argparse.SUPPRESS)
    sub.add_argument("--agent-reminder", action="store_true", help="Get a session opening reminder as JSON")
    p.add_argument("--agent", choices=("hermes",), help="Local client for --agent-reminder")
    sub.add_argument("--observe", action="store_true")
    sub.add_argument("--use", action="store_true", help="Record use of a skill and return its task ID")
    sub.add_argument("--reviewed", action="store_true", help="Record an assessment for a used skill")
    sub.add_argument("--effectiveness", action="store_true", help="Compare verified cases before and after installed changes")
    sub.add_argument("--reviews", action="store_true", help="Check review coverage for observed skill uses")
    sub.add_argument("--cursor-tool", action="store_true")
    sub.add_argument("--hermes-tool", action="store_true")
    sub.add_argument("--hermes-stop", action="store_true")
    sub.add_argument("--evidence", action="store_true")
    sub.add_argument("--verify-chain", action="store_true",
                     help="Recompute the proposal ledger and check the proposal files and SKILL-LOG.md against it")
    sub.add_argument("--purge-prompts", action="store_true",
                     help="Remove the prompt text that hooks kept (see %s)" % LOG_PROMPTS_ENV)
    sub.add_argument("--agy-invocation", action="store_true")
    sub.add_argument("--agy-tool", action="store_true")
    sub.add_argument("--agy-stop", action="store_true")
    sub.add_argument("--cc-start", action="store_true")
    sub.add_argument("--cc-prompt", action="store_true")
    sub.add_argument("--cc-skill", action="store_true")
    sub.add_argument("--cc-stop", action="store_true")
    sub.add_argument("--cc-end", action="store_true")

    p.add_argument("--kind", choices=("new", "improve", "retire"), default="improve")
    p.add_argument("--skill", default="")
    p.add_argument("--title", default="")
    p.add_argument("--text", default="", help="Exact paragraph for an existing skill, or explanation with an explicit edit or --suggestion-only")
    p.add_argument("--text-from", default="")
    edits = p.add_mutually_exclusive_group()
    edits.add_argument("--instruction", help="Exact new paragraph to append to SKILL.md upon approval")
    edits.add_argument("--change-from", metavar="FILE", help="JSON containing the proposed files and their full text")
    edits.add_argument("--suggestion-only", action="store_true", help="Save an idea without a file edit")
    p.add_argument("--tested", help="Agent-reported example and observed result for the proposed edit")
    cases = p.add_mutually_exclusive_group()
    cases.add_argument("--acceptance-from", metavar="FILE", help="One scenario in JSON, sealed before review")
    cases.add_argument("--acceptance-python", metavar="FILE", help="External check(document, module) in offline Docker")
    p.add_argument("--acceptance-target", help="Changed scripts/name.py for --acceptance-python")
    p.add_argument("--background", action="store_true", help="Queue a prepared --decide acceptance immediately")
    p.add_argument("--must-contain", action="append", default=[], help="Required SKILL.md text, repeatable")
    p.add_argument("--must-not-contain", action="append", default=[], help="Forbidden SKILL.md text, repeatable")
    p.add_argument("--repository", action="append", default=[], metavar="PATH", help="Project to consult (repeatable)")
    p.add_argument("--graph", action="append", default=[], metavar="FILE", help="Local project graph (repeatable)")
    p.add_argument("--language", choices=("en", "pt-BR"), default="")
    p.add_argument("--why", default="", help="Why the change is needed")
    p.add_argument("--benefit", default="", help="What the person's project or task gains")
    p.add_argument("--objection", default="", help="Main downside or counterexample")
    p.add_argument("--recommendation", choices=("approve", "reject"), default="")
    p.add_argument("--context-from", default="", metavar="FILE", help="Verified observations and work references (JSON)")
    p.add_argument("--review-from", default="", metavar="FILE", help="Separate reviewer's assessment (JSON)")
    p.add_argument("--decision", choices=("accepted", "rejected"), default=None)
    p.add_argument("--by", default="", help="Full name of the person who decided (required by --decide)")
    p.add_argument("--reason", default="")
    p.add_argument("--note", default="")
    p.add_argument("--session", default="")
    p.add_argument("--task", default="", help="Task ID from the use record or hook")
    p.add_argument("--proposal", default="", help="Full ID of an existing matching proposal for --reviewed")
    p.add_argument("--json", action="store_true", dest="as_json")
    p.add_argument("--terminal", action="store_true", help="Review in an interactive terminal instead of a window")
    args = p.parse_args(argv)

    if args.agent_reminder != bool(args.agent):
        p.error("use --agent-reminder and --agent hermes together")
    if args.grok_session is not None and not args.notice_history:
        p.error("--grok-session requires --notice-history")
    if args.notice_receipt is not None:
        if not (args.channel and args.outcome and re.fullmatch("[0-9a-f]{32}", args.notice_receipt)):
            p.error("invalid delivery receipt")
    elif args.channel or args.outcome:
        p.error("--channel and --outcome require --notice-receipt")
    if args.recover_notice is not None and not re.fullmatch("[0-9a-f]{32}", args.recover_notice):
        p.error("invalid delivery token")
    if args.notice_history or args.notice_receipt or args.recover_notice:
        return _notice_command(args)
    if args.agent_reminder:
        return cmd_agent_reminder()
    if args.background and (not args.decide or args.decision != "accepted"):
        p.error("--background belongs to --decide with --decision accepted")
    for flag, value in (("--acceptance-from", args.acceptance_from), ("--acceptance-python", args.acceptance_python),
                        ("--acceptance-target", args.acceptance_target)):
        if value is not None and not value.strip():
            p.error(f"{flag} requires a nonempty path")
    if args.acceptance_target and not args.acceptance_python:
        p.error("--acceptance-target requires --acceptance-python")
    if args.terminal and args.review is None:
        p.error("--terminal belongs to --review")
    if (args.review is not None or args.resume) and (args.decision or args.reason or args.as_json):
        p.error("The interactive review takes decisions only from the person reviewing each card")

    if (args.instruction is not None or args.change_from is not None or args.suggestion_only
            or args.acceptance_from is not None or args.acceptance_python is not None
            or args.tested is not None or args.must_contain or args.must_not_contain) and not (args.propose or args.review_packet):
        p.error("attach the change before the decision using --propose or --review-packet")
    if args.proposal and not args.reviewed:
        p.error("--proposal belongs to --reviewed")
    if (args.test_name is not None or args.test_timeout is not None) and args.register_test is None:
        p.error("--test-name and --test-timeout belong to --register-test")
    if args.prepare_test is not None:
        if not args.case_from:
            p.error("--prepare-test requires --case-from")
        try:
            return cmd_prepare_test(args)
        except (OSError, RuntimeError, ValueError, ledger.LedgerError) as exc:
            print("Test preparation failed: " + (str(exc) if isinstance(exc, ValueError) else type(exc).__name__),
                  file=sys.stderr)
            return EXIT_REFUSED
    if args.case_from is not None or args.test_script is not None:
        p.error("--case-from and --test-script belong to --prepare-test")
    if args.register_test is not None or args.unregister_test is not None or args.list_tests or args.run_tests:
        if not args.skill:
            p.error("test registration requires --skill")
        with (_application_lock() if args.register_test is not None or args.unregister_test is not None
              else contextlib.nullcontext()):
            return cmd_tests(args)
    if args.failure_output and args.receipt is None:
        p.error("--failure-output belongs to --receipt")
    if args.receipt is not None:
        if args.failure_output:
            return cmd_failure_output(args.receipt, args.as_json)
        return cmd_receipt(args.receipt, args.as_json, args.language)
    if args.review is not None:
        return cmd_review(args)
    if args.resume:
        return cmd_resume()
    if args.follow_up:
        return cmd_follow_up()
    if args.effectiveness:
        import later_effects

        try:
            with _state_lock(read_only=True):
                data = later_effects.report(sys.modules[__name__], args.skill)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        except (OSError, ValueError, RuntimeError, ledger.LedgerError, KeyError, TypeError):
            print("Could not verify application or review history.",file=sys.stderr)
            return EXIT_ERROR
    if args.use or args.reviewed or args.reviews:
        return cmd_reviews(args)
    if args.retry is not None:
        return cmd_retry(args.retry, args.as_json, args.language)
    if args.work_context:
        print(json.dumps(_work_context(args), ensure_ascii=False, indent=2))
        return 0
    if args.propose or args.review_packet:
        if not args.title.strip() or not (args.text.strip() or args.text_from):
            p.error("--propose and --review-packet require --title and --text (or --text-from)")
        return cmd_propose(args)
    if args.show is not None:
        return cmd_show(args)
    if args.decide is not None:
        if args.decision is None:
            # No default on purpose: an approval gate must never be passed by leaving a flag out.
            p.error("--decide requires an explicit --decision accepted|rejected")
        args.slug = args.decide
        return cmd_decide(args)
    if args.applied is not None:
        args.slug = args.applied
        return cmd_applied(args)
    if args.pending:
        return cmd_pending(args)
    if args.observe:
        return cmd_observe(args)
    if args.evidence:
        return cmd_evidence(args)
    if args.verify_chain:
        return cmd_verify_chain(args)
    if args.purge_prompts:
        return cmd_purge_prompts(args)
    hooks = (
        ("cursor_tool", lambda: _external_tool("cursor")),
        ("hermes_tool", lambda: _external_tool("hermes")),
        ("agy_invocation", cmd_agy_invocation),
        ("agy_tool", cmd_agy_tool),
        ("agy_stop", cmd_agy_stop),
        ("cc_start", cmd_cc_start),
        ("cc_prompt", cmd_cc_prompt),
        ("cc_skill", cmd_cc_skill),
        ("cc_stop", cmd_cc_stop),
        ("hermes_stop", cmd_hermes_stop),
        ("cc_end", cmd_cc_end),
    )
    for flag, handler in hooks:
        if getattr(args, flag):
            return _run_hook(flag, handler)
    return 0


if __name__ == "__main__":
    sys.exit(main())
