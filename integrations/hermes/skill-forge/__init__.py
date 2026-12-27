"""Optional Hermes adapter. Link this directory into the profile's plugins directory."""
# ruff: noqa: N999 -- Hermes loads plugins by their manifest's directory name.
import hashlib
import importlib.util
import json
import logging
import os
import re
import shlex
import stat
import subprocess
import sys
from pathlib import Path
from threading import Lock

# Follow the plugin link back to the kit. Never execute a project-supplied script.
_ENGINE = Path(__file__).resolve().parents[3] / "engine" / "session_learning.py"
_SKILL_FILE = re.compile(r"(?:^|/)skills/(?:skill-forge/)?([^/]+)/SKILL\.md\Z")


def _kit_module(name):
    # Resolve trusted, stdlib-only helpers without putting the kit or project on Hermes's sys.path.
    spec = importlib.util.spec_from_file_location("_skillforge_" + name, _ENGINE.with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_paths = _kit_module("paths")
_events = _kit_module("tool_events")
_lock = Lock()
_turns = {}
_openings = {}
_SKILL = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def _send(flag, event, *args, timeout=5, cwd=None, session_digest=None):
    env = None
    if flag in ("--agent-reminder", "--notice-receipt"):
        env = os.environ.copy()
        for key in ("HERMES_SESSION_ID", "HERMES_TURN_ID", "HERMES_USER_MESSAGE", "SKILLFORGE_HERMES_SESSION"):
            env.pop(key, None)
        if flag == "--agent-reminder" and session_digest:
            env["SKILLFORGE_HERMES_SESSION"] = session_digest
    try:
        response = subprocess.run(
            [sys.executable or "python3", "-I", "-X", "utf8", str(_ENGINE), flag, *args],
            input=json.dumps(event) if event is not None else "", capture_output=True, encoding="utf-8",
            timeout=timeout, cwd=cwd, check=False, env=env,
        )
        if response.returncode == 0:
            record = json.loads(response.stdout or "{}")
            if isinstance(record, dict):
                return record
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        pass
    return None


def _cwd():
    return Path(os.environ.get("TERMINAL_CWD") or os.getcwd()).expanduser().resolve()


def _folder(path):
    """Resolve both the original location and a profile link to the selected store."""
    if not path:
        return None
    root = Path(path).expanduser().resolve()
    if (root.parent == _paths.store_dir() and _SKILL.fullmatch(root.name)
            and (root / "SKILL.md").is_file() and not (root / "SKILL.md").is_symlink()):
        return root
    return None


def _command(command, base):
    """Use the shared literal-command parser. Never execute client input."""
    read, files = _events.operands(command, base)
    if len(files) != 1 or not files[0]:
        return None
    if files[0].is_symlink() or (not read and files[0].parent.is_symlink()):
        return None
    file = files[0].resolve(strict=True)
    if read:
        if file.name.casefold() == "skill.md" and (root := _folder(file.parent)):
            return root, None
    elif file.is_file() and file.parent.name == "scripts" and (root := _folder(file.parent.parent)):
        return root, file
    return None


def _terminal(args, data, status):
    output, code = data.get("output"), data.get("exit_code")
    total = data.get("total_bytes")
    if (not isinstance(output, str) or type(code) is not int
            or (total is not None and (type(total) is not int or total != len(output.encode("utf-8"))))
            or (status != "ok" and not (status == "error" and code > 0))):
        return None
    # Preserve a failure in the nested result before reducing it to an engine event.
    code = _events._status(data, data.get("metadata"))
    base = _cwd()
    if args.get("workdir"):
        base = (base / Path(args["workdir"]).expanduser()).resolve()
    found = _command(args.get("command"), base)
    if not found:
        return None
    root, script = found
    if not script:
        return (root, {"skill": root.name, "via": "read"}) if output.strip() and code == 0 else None
    # The engine only needs the target, exit code and a bounded sample. Drop all arguments.
    return root, {"command": shlex.quote(script.as_posix()), "cwd": str(base),
                  "output": output[:8000] if code or len(output) <= 8000 else "", "exit_code": code}


def _location(root, content):
    """Give Hermes local paths, never read or forward the referenced files."""
    hint = f"Resolve relative paths from the installed skill folder {root} unless instructed otherwise."
    if not isinstance(content, str):
        return hint
    refs = re.findall(r"(?:\x60|\]\()([\w-][\w./-]{1,160}\.\w{1,10})(?:\x60|\))", content[:32768])
    paths = []
    for ref in list(dict.fromkeys(refs))[:16]:
        if any(part.startswith(".") for part in ref.split("/")):
            continue
        file = root / ref
        try:
            if file.resolve(strict=True) == file and file.is_file():
                paths.append(str(file))
        except (OSError, RuntimeError):
            continue
    if paths:
        hint += " Available files include " + ", ".join(paths) + "."
    return hint


def _transform(tool_name, args, result, *, status="", session_id="", turn_id="", **kwargs):
    """Track reported skill uses and actual executions. Hermes keeps the original result on None."""
    if (tool_name not in ("skill_view", "read_file", "terminal") or not isinstance(args, dict)
            or not all(isinstance(v, str) and v.strip() for v in (session_id, turn_id))):
        return None
    try:
        data = json.loads(result)
        if not isinstance(data, dict) or _events.incomplete({}, args, data, read=tool_name != "terminal"):
            return None
        if tool_name == "terminal":
            found = _terminal(args, data, status)
            if not found:
                return None
            root, fields = found
        elif status != "ok":
            return None
        elif tool_name == "skill_view":
            skill = data.get("name")
            if (args.get("file_path") or data.get("success") is not True
                    or not isinstance(skill, str) or not _SKILL.fullmatch(skill)):
                return None
            directory = data.get("skill_dir")
            root = _folder(directory)
            if directory and (not root or root.name != skill) and (_paths.store_dir() / skill / "SKILL.md").is_file():
                return None
            fields = {"skill": skill, "via": "invoke"}
        else:
            path = data.get("path") or args.get("path")
            if not isinstance(path, str) or not data.get("content") or data.get("is_binary"):
                return None
            match = _SKILL_FILE.search(path.replace("\\", "/"))
            doc = _cwd() / Path(path).expanduser()
            if doc.is_symlink():
                return None
            doc = doc.resolve()
            root = _folder(doc.parent) if doc.name.casefold() == "skill.md" else None
            skill = root.name if root else match.group(1) if match else ""
            if not _SKILL.fullmatch(skill):
                return None
            if not root and doc.is_file() and (_paths.store_dir() / skill / "SKILL.md").is_file():
                return None
            fields = {"skill": skill, "via": "read"}

        key = session_id, turn_id
        with _lock:
            active = _turns.pop(key, set())
            # A read can be an inventory or intentional maintenance. Protect real use only.
            if root and fields.get("via") != "read":
                active.add(root)
            _turns[key] = active
            if len(_turns) > 128:
                _turns.pop(next(iter(_turns)))
        record = _send("--hermes-tool", dict(fields, session_id=session_id, turn_id=turn_id))
        notice = record.get("additional_context") if record else None
        if isinstance(notice, str) and notice:
            if record.get("automatic_notices") is False:
                notice += (" automatic_notices=false. Continue the assessment and preparation. "
                           "Do not announce the proposal or ask for a decision.")
            if root and "skill" in fields:
                content = data.get("output") if tool_name == "terminal" else data.get("content")
                notice = _location(root, content) + " " + notice
            data["skill_forge"] = notice
            return json.dumps(data, ensure_ascii=False)
    except (OSError, RuntimeError, ValueError, TypeError):
        pass
    return None


def _finish(session_id="", turn_id="", assistant_response="", **kwargs):
    """A normal reply and the shutdown callbacks can refer to the same turn."""
    if not isinstance(session_id, str) or not session_id:
        return
    with _lock:
        keys = [k for k in _turns if k[0] == session_id and (not turn_id or k[1] == turn_id)]
        for key in keys:
            del _turns[key]
    for _, turn in keys:
        response = assistant_response[:8000] if turn_id and isinstance(assistant_response, str) else ""
        sent = _send("--hermes-stop", dict(session_id=session_id, turn_id=turn, response=response))
        if sent is None and turn_id:
            # An interrupted transport can recover at session end. Never retain the response.
            with _lock:
                _turns.setdefault((session_id, turn), set())


def _targets(tool, args, task):
    """Use Hermes's own name, category and workspace resolution, including batch operations."""
    if tool == "skill_manage":
        from tools.skill_manager_tool import _find_skill

        operations = args.get("operations") or [args]
        for op in operations:
            if not isinstance(op, dict) or op.get("action") not in ("edit", "patch", "delete", "write_file", "remove_file"):
                continue
            name = op.get("name") or args.get("name")
            if isinstance(name, str) and name and (candidate := _find_skill(name)):
                yield Path(candidate["path"]).resolve()
        return

    from tools.file_tools import _resolve_or_none

    path = args.get("path")
    if isinstance(path, str) and path and (real := _resolve_or_none(path, task)):
        yield Path(real)
    if tool == "patch" and args.get("mode") == "patch" and isinstance(args.get("patch"), str):
        from tools.file_tools import _collect_v4a_header_paths

        paths = _collect_v4a_header_paths(args["patch"])
        if isinstance(paths, tuple):
            _, contents, entries = paths
            for group, entry in ((contents, False), (entries, True)):
                for path in group:
                    if real := _resolve_or_none(path, task, entry=entry):
                        yield Path(real)


def _guard(tool_name, args, *, task_id="", session_id="", turn_id="", **kwargs):
    if tool_name not in ("patch", "write_file", "skill_manage") or not isinstance(args, dict):
        return None
    try:
        with _lock:
            active = tuple(_turns.get((session_id, turn_id), ()))
        if active:
            for path in _targets(tool_name, args, task_id):
                for root in active:
                    if path.is_relative_to(root):
                        return {"action": "block", "message": (
                            f"Keep the installed skill {root.name} unchanged during this task. "
                            "Correct the deliverable, test on a disposable copy and submit the change "
                            "with --propose --task using the Skill-Forge notice. Only a person can approve it."
                        )}
    except (ImportError, TypeError, ValueError, RuntimeError, OSError, KeyError):
        # Unavailable host APIs must not disable unrelated edits in an older client.
        pass
    return None


def _safe_line(text, count):
    """Accept only the engine's count and public IDs, never free text or terminal escapes."""
    if len(text) > 512 or not 1 <= count <= 999999999:
        return False
    item = r"(?:[A-F0-9]{8}|\d{4}-\d\d-\d\d-(?:new|improve|retire)-[a-z0-9][a-z0-9-]{0,47}(?:-\d+)?)"
    ids = ", ".join([item] * min(count, 3))
    extra = f" and {count - 3} more" if count > 3 else ""
    noun = "proposal" if count == 1 else "proposals"
    pattern = (rf"\[skill-forge\] {count} pending skill {noun} for review\. {ids}{extra}\. "
               r"Use --pending to see the full list\. Only the person decides\.")
    return bool(re.fullmatch(pattern, text, re.ASCII))


def _discarded_or_merged(fd, interactive):
    """Check the actual descriptors. A redirect may still be named '<stderr>'."""
    if os.name == "nt":
        # Windows pipes can all report the same inode. NUL can look like a terminal.
        import ctypes
        import msvcrt

        handle = ctypes.c_void_p(msvcrt.get_osfhandle(fd))
        if stat.S_ISCHR(os.fstat(fd).st_mode):
            return not ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(ctypes.c_ulong()))
        if sys.stdout is None:
            return False
        output = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdout.fileno()))
        return handle.value == output.value or bool(ctypes.windll.kernelbase.CompareObjectHandles(handle, output))
    return not interactive and (os.path.samefile(fd, os.devnull)
                                or sys.stdout is not None and os.path.samefile(fd, sys.stdout.fileno()))


def _emit_pipe(fd, text):
    """Bound a blocking pipe write without changing Hermes's descriptor or leaving a late writer."""
    writer = """
import os, sys
data = sys.stdin.buffer.read()
try:
    written = os.write(1, data)
except OSError:
    sys.exit(2)
sys.exit(0 if written == len(data) else 3)
"""
    try:
        result = subprocess.run(
            [sys.executable or "python3", "-I", "-S", "-B", "-c", writer],
            input=(text + "\n").encode("utf-8"), stdout=fd, stderr=subprocess.DEVNULL,
            timeout=0.6, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.SubprocessError:
        # run() kills and waits for the writer on timeout. It may already have written the line.
        return "unconfirmed"
    except (OSError, ValueError):
        return "failed"
    return {0: "emitted", 2: "failed"}.get(result.returncode, "unconfirmed")


def _background_write_blocked(fd):
    if os.name == "nt":
        return False
    import termios

    try:
        return bool(termios.tcgetattr(fd)[3] & termios.TOSTOP and os.tcgetpgrp(fd) != os.getpgrp())
    except (OSError, termios.error):
        return True


def _log_opening(outcome):
    # Never let an INFO handler write back into a blocked stream, even on an empty queue.
    logger = logging.getLogger(__name__)
    if not logger.isEnabledFor(logging.INFO):
        return
    current = logger
    while current:
        for handler in current.handlers:
            if handler.level > logging.INFO or not isinstance(handler, logging.StreamHandler):
                continue
            try:
                fd = handler.stream.fileno()
                if not stat.S_ISREG(os.fstat(fd).st_mode) and (
                        not os.isatty(fd) or _background_write_blocked(fd)):
                    return
            except (AttributeError, OSError, TypeError, ValueError):
                return
        current = current.parent if current.propagate else None
    logger.info("Skill-Forge opening pid=%d result=%s", os.getpid(), outcome)


def _emit(text):
    """Keep stdout valid for stream-json. A successful pipe write proves emission only."""
    stream = sys.stderr
    if stream is None or stream is sys.stdout:
        return "failed"
    try:
        interactive = stream.isatty() is True
    except (AttributeError, OSError, ValueError, TypeError, RuntimeError):
        interactive = False
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError, TypeError, RuntimeError):
        fd = None  # A text stream supplied by the host may have no descriptor.
    if fd is not None:
        try:
            if _discarded_or_merged(fd, interactive):
                return "failed"
            if interactive and _background_write_blocked(fd):
                return "failed"
            mode = os.fstat(fd).st_mode
            if stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode):
                return _emit_pipe(fd, text)
        except (AttributeError, OSError, ValueError, TypeError, RuntimeError):
            return "unconfirmed"
    try:
        line = text + "\n"
        written = stream.write(line)
        stream.flush()
        if written != len(line):
            return "failed"
    except (AttributeError, OSError, ValueError, TypeError, RuntimeError):
        return "failed"
    return "displayed" if interactive else "emitted"


def _opening(session_id, turn_id, event):
    """Check once on a local CLI session's first turn, without forwarding the conversation."""
    if (event.get("platform") != "cli" or event.get("is_first_turn") is not True
            or event.get("parent_session_id")
            or not all(isinstance(v, str) and v.strip() for v in (session_id, turn_id))):
        return ""
    # Reserve the session before contacting the engine. Other hooks never wait for its reply.
    with _lock:
        if session_id in _openings:
            return ""
        _openings[session_id] = None
        if len(_openings) > 128:
            del _openings[next(iter(_openings))]
    try:
        cwd = _cwd()
    except (OSError, RuntimeError, ValueError):
        return ""
    digest = hashlib.sha256(session_id.encode("utf-8", "surrogatepass")).hexdigest()
    record = _send("--agent-reminder", None, "--agent", "hermes", timeout=2, cwd=cwd, session_digest=digest) or {}
    enabled, count, text = record.get("automatic_notices"), record.get("count"), record.get("reminder")
    valid = type(enabled) is bool and type(count) is int and count >= 0 and isinstance(text, str)
    reminder = text.strip() if valid and enabled and count else ""
    # Older engines provide model context only. A null token still authorizes direct output
    # when the history store is unavailable, but there is no receipt to acknowledge.
    outcome = "context" if reminder else "silent" if valid else "unavailable"
    if reminder and "delivery" in record:
        token = record["delivery"]
        if ((token is None or isinstance(token, str) and re.fullmatch(r"[a-f0-9]{32}", token))
                and _safe_line(text, count)):
            outcome = _emit(text)
            if token and outcome != "unconfirmed":
                _send("--notice-receipt", None, token, "--channel", "hermes", "--outcome", outcome,
                      timeout=2, cwd=cwd)
            reminder += (" Skill-Forge handles the opening reminder separately. Do not repeat it unprompted. "
                         "If asked about the opening, use only the IDs above.")
        else:
            reminder, outcome = "", "unavailable"
    # No session, proposal, skill, receipt token or user message in the log.
    if outcome not in ("failed", "unconfirmed"):  # The logger may share the broken or blocked pipe.
        _log_opening(outcome)
    return reminder


def _reminder(session_id="", turn_id="", **kwargs):
    context = (
        "Skill-Forge project workflow. If you use a skill, check it against the project and actual results. "
        "Run each script separately when possible so its output and exit status can be checked. "
        "Assess EACH skill after checking the actual result. Revisit an earlier conclusion after "
        "a new execution. If you corrected or supplemented the result, look for a reusable change. "
        "Before answering, use the terminal to record the assessment for EACH skill. "
        "Read the response: an existing proposal ID from the engine supersedes an earlier assessment. "
        "When automatic_notices is false, continue reviewing and preparing improvements silently. "
        "Otherwise show that ID, the everyday change, benefit and recommendation. Do not duplicate a proposal. "
        "The skill_forge field in the tool result gives the task ID and exact command. "
        "Use that complete command, including its root lookup, for every step. Each terminal can start "
        "without SF_ROOT. If the path resolves to /engine/session_learning.py, retry using the full "
        "command in skill_forge. If skill_forge or test_suggestion "
        "reports a pending functional test, read --receipt SLUG --json before presenting it. "
        "If the application is queued or running, leave authorship and registration to the kit. "
        "If a receipt says needs_test_case=true and you have permission to write a case, finish preparing it "
        "in this same task. Write case.py outside the skills store. Define check(document, module) "
        "using synthetic inputs and expected results. For each required function, first check "
        "callable(getattr(module, 'function_name', None)) with the real name. Return False for "
        "missing functions, None or wrong results and True on success. Never execute the case on the host. Run "
        'python3 "${SKILLFORGE_ROOT:-$(cat "${SKILLFORGE_DATA:-$HOME/.skillforge}/root")}'
        '/engine/session_learning.py" --prepare-test SLUG --case-from '
        '"/absolute/path/case.py" --json with the actual paths and ID. Add --test-script scripts/name.py '
        "only for a bundled Python module. Use the existing filename relative to the skill, starting "
        "at scripts/ with no directory prefix. On a path error correct the argument and retry now "
        "without renaming files. After acceptance the engine runs it in local Docker. "
        "Verify the receipt without asking again. When notices are enabled, show any pending test in your final "
        "reply with the full proposal ID, what it checks, why it helps and the recommendation. "
        "A no_change review leaves the test proposal pending until the person decides. "
        "If the instructions are sufficient, use --reviewed with a concrete reason. "
        "Test useful edits on a disposable copy with a concrete case. Use --propose --task with "
        "--instruction or --change-from and report the result with --tested. For measurable effects attach "
        "--acceptance-from or --acceptance-python. If preparation fails, "
        "use --suggestion-only and explain why. Only a person can approve. Keep the live skill "
        "unchanged until approval. The engine applies prepared edits on acceptance. Verify with "
        "--receipt SLUG --json or read the receipt returned by the decision. Only functional_verified=true "
        "confirms functional tests passed on installation. Check effect_verified separately for the specific case. "
        "State missing tests or errors. "
        "Never run a proposed command. One approval covers the test, both negative controls, "
        "registration and a rerun. "
        "For older kits run --show and --verify-chain separately. "
        "For an accepted suggestion without an attached edit, follow "
        "skill-creator in the same task. If recording fails, say so."
    )
    reminder = _opening(session_id, turn_id, kwargs)
    return {"context": context + "\n\n" + (reminder or (
        "No opening reminder was supplied in this call. If asked about the opening, use only the IDs "
        "Skill-Forge supplied at session start. If none were supplied, say you received no reminder. "
        "Never infer pending proposals from memory, the skill catalog or examples. The queue may still have items."
    ))}


def register(ctx):
    ctx.register_hook("pre_llm_call", _reminder)
    ctx.register_hook("pre_tool_call", _guard)
    ctx.register_hook("transform_tool_result", _transform)
    ctx.register_hook("post_llm_call", _finish)
    ctx.register_hook("on_session_end", _finish)
    ctx.register_hook("on_session_finalize", _finish)
