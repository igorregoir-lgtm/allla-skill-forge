#!/usr/bin/env python3
"""Portable session telemetry, correction detection, proposal queue, and hook adapters.

Supports both Antigravity (PreInvocation / PostToolUse / Stop, camelCase stdin JSON)
and Claude Code (SessionStart / UserPromptSubmit / PostToolUse / SessionEnd).
Zero external dependencies; pure Python 3.9+ stdlib (POSIX + Windows lock fallback).
"""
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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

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

CORRECTION_RE = re.compile(
    r"\b(wrong|incorrect|no,\s+do|instead\s+of|that\s+failed|stop\s+doing|don't\s+do|"
    r"errado|nao\s+e\s+isso|não\s+é\s+isso|em\s+vez\s+de|na\s+verdade|quebrou|falhou)\b",
    re.IGNORECASE,
)
SKILL_PATH_RE = re.compile(r"skills/([a-z0-9][a-z0-9_-]*)/SKILL\.md$", re.IGNORECASE)
# A skill name is third-party text. Only a name of this shape is echoed into a hook notice,
# because the host agent reads hook output as part of its own context.
SAFE_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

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
    "agy_stop": '{"decision": "allow"}',
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:48] or "proposal"


@contextlib.contextmanager
def _state_lock() -> Iterator[None]:
    sdir = paths.state_dir()
    sdir.mkdir(parents=True, exist_ok=True)
    lock_file = sdir / ".lock"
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


def _atomic_write_json(target: Path, payload: Dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _append_jsonl(filename: str, record: Dict[str, Any]) -> None:
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with _state_lock():
        target = paths.state_dir() / filename
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(line)


def _read_jsonl(filename: str) -> List[Dict[str, Any]]:
    target = paths.state_dir() / filename
    if not target.is_file():
        return []
    out: List[Dict[str, Any]] = []
    for ln in target.read_text(encoding="utf-8", errors="replace").splitlines():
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


def _proposals_dir(create: bool = False) -> Path:
    d = paths.state_dir() / "proposals"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def _read_stdin_json() -> Dict[str, Any]:
    if sys.stdin.isatty():
        return {}
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _recent_skill_for_session(session_id: str) -> Optional[str]:
    if not session_id:
        return None
    for rec in reversed(_read_jsonl("skills-used.jsonl")):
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
            continue  # a temporary file left by an interrupted atomic write
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            unreadable.append(p.name)
            continue
        if not isinstance(obj, dict) or obj.get("status") not in KNOWN_STATUSES:
            # No valid status means nobody can say where the proposal stands: it is damage,
            # not a pending proposal that the queue would then hide and --decide would accept.
            unreadable.append(p.name)
            continue
        obj["_file"] = str(p)
        items.append(obj)
    return items, unreadable


def _load_proposals() -> List[Dict[str, Any]]:
    return _scan_proposals()[0]


def _find_single_proposal(slug_query: str) -> Optional[Dict[str, Any]]:
    if not slug_query:
        print("expected non-empty proposal slug", file=sys.stderr)
        return None
    all_p = _load_proposals()
    exact = [p for p in all_p if p.get("slug") == slug_query]
    if len(exact) == 1:
        return exact[0]
    matches = [p for p in all_p if slug_query in str(p.get("slug", ""))]
    if len(matches) != 1:
        print("expected 1 match for %r, found %d" % (slug_query, len(matches)), file=sys.stderr)
        return None
    return matches[0]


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
    with _state_lock():
        slug = "%s-%s-%s" % (_today(), _slugify(args.kind), _slugify(args.skill or args.title))
        pdir = _proposals_dir(create=True)
        target = pdir / (slug + ".json")
        n = 2
        while target.exists():
            target = pdir / ("%s-%d.json" % (slug, n))
            n += 1
        now = _now_iso()
        obj = {
            "slug": target.stem,
            "created_at": now,
            "kind": args.kind,
            "skill": args.skill or "",
            "title": args.title,
            "text": body or "",
            "status": "pending",
            "applied": False,
            "history": [{"ts": now, "event": "created"}],
        }
        _atomic_write_json(target, obj)
    print("proposal saved: %s (%s)" % (obj["slug"], target))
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


def cmd_decide(args: argparse.Namespace) -> int:
    by = " ".join(args.by.split())
    reason = args.reason.strip()
    problems = _decision_problems(by, reason)
    if problems:
        for problem in problems:
            print("--decide: %s" % problem, file=sys.stderr)
        return EXIT_REFUSED
    # Not proof of a human, only a fact worth keeping: agents usually run without a terminal.
    via = "terminal" if sys.stdin is not None and sys.stdin.isatty() else "non-interactive"
    with _state_lock():
        prop = _find_single_proposal(args.slug)
        if prop is None:
            return 1
        slug = prop.get("slug", args.slug)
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
        _atomic_write_json(fpath, prop)
    print("proposal %s -> %s by %s" % (prop["slug"], args.decision, by))
    return 0


def cmd_applied(args: argparse.Namespace) -> int:
    with _state_lock():
        prop = _find_single_proposal(args.slug)
        if prop is None:
            return 1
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
        _atomic_write_json(fpath, prop)
    print("proposal %s marked applied" % prop["slug"])
    return 0


def cmd_pending(args: argparse.Namespace) -> int:
    all_p, unreadable = _scan_proposals()
    pending = [p for p in all_p if p.get("status") == "pending"]
    accepted_unapplied = [p for p in all_p if p.get("status") == "accepted" and not p.get("applied")]
    summary = {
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
            }
            for p in pending + accepted_unapplied
        ],
        "unreadable": unreadable,
    }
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
    for item in summary["items"]:
        print("  [%s] %s (%s): %s" % (item["status"], item["slug"], item["skill"] or "new", item["title"]))
    return status


def cmd_observe(args: argparse.Namespace) -> int:
    _append_jsonl("observations.jsonl", {
        "ts": _now_iso(),
        "session": args.session or "",
        "skill": args.skill,
        "note": args.note,
        "source": "agent",
    })
    print("observation recorded for %s" % args.skill)
    return 0


def cmd_evidence(args: argparse.Namespace) -> int:
    used = _read_jsonl("skills-used.jsonl")
    obs = _read_jsonl("observations.jsonl")
    unmatched = _read_jsonl("skill-match-gaps.jsonl")
    if args.session:
        used = [r for r in used if r.get("session") == args.session]
        obs = [r for r in obs if r.get("session") == args.session]
        unmatched = [r for r in unmatched if r.get("session") == args.session]
    counts = Counter(str(r.get("skill", "")).split(":")[-1].strip() for r in used if r.get("skill"))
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
    print(json.dumps(panel, ensure_ascii=False, indent=2))
    return 0


def _already_recorded_prompt(session_id: str, prompt_hash: str) -> bool:
    if not session_id:
        return False
    for rec in reversed(_read_jsonl("prompts.jsonl")[-50:]):
        if rec.get("session") == session_id and rec.get("prompt_sha") == prompt_hash:
            return True
    return False


def _handle_prompt(session_id: str, prompt_text: str, harness: str) -> List[str]:
    notices: List[str] = []
    if not prompt_text.strip():
        return notices
    prompt_sha = hashlib.sha256(prompt_text.encode("utf-8", "replace")).hexdigest()[:16]
    if _already_recorded_prompt(session_id, prompt_sha):
        return notices
    _append_jsonl("prompts.jsonl", {
        "ts": _now_iso(),
        "harness": harness,
        "session": session_id,
        "chars": len(prompt_text),
        "prompt_sha": prompt_sha,
    })
    last_skill = _recent_skill_for_session(session_id)
    if last_skill and CORRECTION_RE.search(prompt_text):
        _append_jsonl("observations.jsonl", {
            "ts": _now_iso(),
            "harness": harness,
            "session": session_id,
            "skill": last_skill,
            "note": prompt_text[:200],
            "source": "correction_hook",
        })
        if SAFE_SKILL_NAME_RE.fullmatch(last_skill):
            notices.append(
                "[skill-forge] Correction detected after using skill `%s`. "
                "If the skill caused the error, capture a proposal during `/skill-end`." % last_skill
            )
    hits = skill_match.query_index(prompt_text, paths.store_dir(), top=3)
    if not hits and len(prompt_text.split()) >= 5:
        _append_jsonl("skill-match-gaps.jsonl", {
            "ts": _now_iso(),
            "harness": harness,
            "session": session_id,
            "prompt_preview": prompt_text[:160],
        })
    elif hits and hits[0]["score"] >= 0.4:
        suggested = [
            str(h["name"]) for h in hits[:3]
            if h.get("described") and SAFE_SKILL_NAME_RE.fullmatch(str(h["name"]))
        ]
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


def cmd_agy_invocation() -> int:
    payload = _read_stdin_json()
    session_id = str(payload.get("conversationId") or "")
    prompt_text = str(payload.get("lastUserInput") or "")
    inv_num = _safe_int(payload.get("invocationNum"), default=0)

    notices: List[str] = []
    # Deduplicate across repeated PreInvocation calls within the same turn.
    notices.extend(_handle_prompt(session_id, prompt_text, "antigravity"))
    if inv_num == 0:
        pending_n = len([p for p in _load_proposals() if p.get("status") == "pending"])
        if pending_n:
            notices.append(
                "[skill-forge] %d pending skill proposal(s). Run `session_learning.py --pending` to review."
                % pending_n
            )
    steps = [{"systemMessage": {"systemMessage": msg}} for msg in notices]
    print(json.dumps({"injectSteps": steps, "terminationBehavior": ""}, ensure_ascii=False))
    return 0


def cmd_agy_tool() -> int:
    payload = _read_stdin_json()
    session_id = str(payload.get("conversationId") or "")
    tc = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    t_args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
    raw_path = str(t_args.get("Path") or t_args.get("AbsolutePath") or t_args.get("path") or "")
    m = SKILL_PATH_RE.search(raw_path.replace("\\", "/"))
    if m:
        _append_jsonl("skills-used.jsonl", {
            "ts": _now_iso(),
            "harness": "antigravity",
            "session": session_id,
            "skill": m.group(1),
        })
    print("{}")
    return 0


def cmd_agy_stop() -> int:
    payload = _read_stdin_json()
    _append_jsonl("sessions-end.jsonl", {
        "ts": _now_iso(),
        "harness": "antigravity",
        "session": str(payload.get("conversationId") or ""),
        "reason": str(payload.get("terminationReason") or ""),
    })
    print(json.dumps({"decision": "allow"}))
    return 0


def cmd_cc_start() -> int:
    pending_n = len([p for p in _load_proposals() if p.get("status") == "pending"])
    if pending_n:
        print("[skill-forge] %d pending skill proposal(s). Run `/skill-end` or `session_learning.py --pending`." % pending_n)
    return 0


def cmd_cc_prompt() -> int:
    payload = _read_stdin_json()
    session_id = str(payload.get("session_id") or "")
    prompt_text = str(payload.get("prompt") or "")
    for msg in _handle_prompt(session_id, prompt_text, "claude-code"):
        print(msg)
    return 0


def cmd_cc_skill() -> int:
    payload = _read_stdin_json()
    session_id = str(payload.get("session_id") or "")
    tool_in = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    raw_name = str(tool_in.get("skill") or tool_in.get("name") or "").strip()
    skill_name = raw_name.split(":")[-1].strip()
    if skill_name:
        _append_jsonl("skills-used.jsonl", {
            "ts": _now_iso(),
            "harness": "claude-code",
            "session": session_id,
            "skill": skill_name,
        })
    return 0


def cmd_cc_end() -> int:
    payload = _read_stdin_json()
    _append_jsonl("sessions-end.jsonl", {
        "ts": _now_iso(),
        "harness": "claude-code",
        "session": str(payload.get("session_id") or ""),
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
    sub.add_argument("--decide", metavar="SLUG")
    sub.add_argument("--applied", metavar="SLUG")
    sub.add_argument("--pending", action="store_true")
    sub.add_argument("--observe", action="store_true")
    sub.add_argument("--evidence", action="store_true")
    sub.add_argument("--agy-invocation", action="store_true")
    sub.add_argument("--agy-tool", action="store_true")
    sub.add_argument("--agy-stop", action="store_true")
    sub.add_argument("--cc-start", action="store_true")
    sub.add_argument("--cc-prompt", action="store_true")
    sub.add_argument("--cc-skill", action="store_true")
    sub.add_argument("--cc-end", action="store_true")

    p.add_argument("--kind", choices=("new", "improve", "retire"), default="improve")
    p.add_argument("--skill", default="")
    p.add_argument("--title", default="")
    p.add_argument("--text", default="")
    p.add_argument("--text-from", default="")
    p.add_argument("--decision", choices=("accepted", "rejected"), default=None)
    p.add_argument("--by", default="", help="Full name of the person who decided (required by --decide)")
    p.add_argument("--reason", default="")
    p.add_argument("--note", default="")
    p.add_argument("--session", default="")
    p.add_argument("--json", action="store_true", dest="as_json")
    args = p.parse_args(argv)

    if args.propose:
        if not args.title.strip() or not (args.text.strip() or args.text_from):
            p.error("--propose requires --title and --text (or --text-from)")
        return cmd_propose(args)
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
    hooks = (
        ("agy_invocation", cmd_agy_invocation),
        ("agy_tool", cmd_agy_tool),
        ("agy_stop", cmd_agy_stop),
        ("cc_start", cmd_cc_start),
        ("cc_prompt", cmd_cc_prompt),
        ("cc_skill", cmd_cc_skill),
        ("cc_end", cmd_cc_end),
    )
    for flag, handler in hooks:
        if getattr(args, flag):
            return _run_hook(flag, handler)
    return 0


if __name__ == "__main__":
    sys.exit(main())
