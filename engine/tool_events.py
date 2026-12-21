"""Recognize literal operations on installed skills, never run client input.

Only script events return tool output, for in-memory comparison by the caller.
Do not persist this object. A string mentioning a script does not count as use.
"""
from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

_SHELL = {"bash", "shell", "shell_command", "exec_command", "terminal", "powershell",
          "run_command", "run_terminal_command"}
_READ = {"read", "read_file", "view_file"}
_INTERPRETER = re.compile(r"(?:python(?:3(?:\.\d+)?)?|py|bash|sh|zsh|node|ruby|perl|php|pwsh|powershell)(?:\.exe)?")
_MAX_OUTPUT = 16384


def _path(base: Path, value: object) -> Path | None:
    if not isinstance(value, str) or not value or any(c in value for c in "\x00\r\n$*?"):
        return None
    if os.name == "nt" and re.match(r"^/[a-zA-Z]/", value):  # Git Bash drive
        value = value[1] + ":" + value[2:]
    return base / Path(value.replace("\\", "/")).expanduser()


def _installed(store: Path, file: Path | None, read: bool) -> dict | None:
    import task_reviews

    if not file or (read and file.name.lower() != "skill.md"):
        return None
    # A profile may link the whole skill. Redirecting a file or scripts directory
    # to another skill must never transfer the result to that skill.
    if file.is_symlink() or (not read and file.parent.is_symlink()):
        return None
    try:
        real = file.resolve(strict=True)
        parts = real.relative_to(store).parts
    except (OSError, RuntimeError, ValueError):
        return None
    if not parts or not task_reviews.SAFE_SKILL_NAME_RE.fullmatch(parts[0]):
        return None
    skill = parts[0]
    doc = store / skill / "SKILL.md"
    if not doc.is_file() or doc.resolve() != doc or not real.is_file():
        return None
    if read:
        if real == doc:
            return {"skill": skill, "via": "read"}
    elif len(parts) == 3 and parts[1] == "scripts" and re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", parts[2]):
        return {"skill": skill, "via": "invoke", "script": "scripts/" + parts[2]}
    return None


def _operands(cmd: str, cwd: Path) -> tuple[bool, list[Path | None]]:
    """One operation, optionally after a literal cd. A pipeline has no attributable output."""
    if not isinstance(cmd, str) or len(cmd) > 16384 or any(c in cmd.strip() for c in "\r\n\x00"):
        return False, []
    lex = shlex.shlex(cmd.strip(), posix=True, punctuation_chars="|&;<>\x60()")
    lex.whitespace_split = True
    if os.name == "nt" or re.search(r"(?:[A-Za-z]:|\.)\\", cmd):
        lex.escape = ""  # A Windows path separator is not a shell escape.
    args = list(lex)
    if len(args) >= 4 and args[0].lower() == "cd" and args[2] == "&&":
        cwd = _path(cwd, args[1])
        if not cwd or not cwd.is_dir():
            return False, []
        args = args[3:]
    if args[:1] == ["&"]:  # PowerShell call operator
        args = args[1:]
    if not args or any(re.fullmatch(r"[|&;<>\x60()]+", a) for a in args):
        return False, []
    exe = args[0].replace("\\", "/").split("/")[-1].lower()
    if exe in ("cat", "get-content", "head", "tail", "type", "sed"):
        args = args[1:]
        if exe == "type" and os.name != "nt":
            return False, []
        if exe == "sed":
            if len(args) < 3 or args[0] != "-n" or not re.fullmatch(r"[\d,$ ]+p", args[1]):
                return False, []
            args = args[2:]
        elif exe in ("head", "tail"):
            # The router inspects only a header. It has not used the skill yet.
            if args[:1] == ["-n"] and len(args) > 1:
                args = ["-" + args[1], *args[2:]]
            if not args or not re.fullmatch(r"-\d{1,7}", args[0]) or int(args[0][1:]) <= 15:
                return False, []
            args = args[1:]
        elif exe == "get-content":
            args = [a for a in args if a.lower() not in ("-literalpath", "-path", "-raw")]
        return True, [_path(cwd, a) for a in args if not a.startswith("-")]
    if _INTERPRETER.fullmatch(exe):
        args = args[1:]
        if exe in ("py", "py.exe") and args and re.fullmatch(r"-3(?:\.\d{1,2})?", args[0]):
            args = args[1:]
        while args and args[0] in ("-B", "-u", "-I", "-E", "-s", "-S", "-O", "-OO", "--", "-File"):
            args = args[1:]
    elif "/" not in args[0] and "\\" not in args[0]:
        return False, []
    if not args or args[0].startswith("-"):
        return False, []
    return False, [_path(cwd, args[0])]


def operands(cmd: str, cwd: Path) -> tuple[bool, list[Path | None]]:
    """Return (is_read, literal_paths). Can also be loaded directly by the Hermes plugin."""
    try:
        return _operands(cmd, cwd)
    except (ValueError, OSError, RuntimeError):
        return False, []


def _output(result: object) -> tuple[str, int | None]:
    if isinstance(result, str):
        match = re.match(r"Command exited with code (-?\d{1,5})\.\s*", result)
        if match:
            return result[match.end():], int(match[1])
        return result, None
    code = result.get("exit_code", result.get("exitCode", result.get("returncode")))
    text = result.get("stdout") or result.get("output_for_prompt") or result.get("output") or result.get("stderr")
    if isinstance(text, list):
        limit = 4 * _MAX_OUTPUT + 1
        if not all(type(n) is int and 0 <= n < 256 for n in text[:limit]):
            raise ValueError("Malformed byte output")
        text = bytes(text[:limit]).decode("utf-8", "replace")
    if isinstance(code, str) and re.fullmatch(r"-?\d{1,9}", code):
        code = int(code)
    if code is not None and type(code) is not int:
        raise ValueError("Malformed exit status")
    return text if isinstance(text, str) else "", code


def _extract(harness: str, payload: dict) -> list[dict]:
    call = payload.get("toolCall") or {}
    if not isinstance(call, dict):
        return []
    if harness == "hermes":
        tool, args, result = "terminal", payload, payload
    else:
        tool = str(payload.get("tool_name") or payload.get("toolName") or call.get("name") or "").lower()
        args = payload.get("tool_input") or payload.get("toolInput") or call.get("args")
        result = payload.get("tool_response", payload.get("toolResult", payload.get("toolResponse", payload.get("result"))))
    if (not isinstance(args, dict) or not isinstance(result, (dict, str)) or not result
            or tool not in _SHELL | _READ or payload.get("toolInputTruncated") or payload.get("toolResultTruncated")):
        return []
    details = result if isinstance(result, dict) else {}
    if (any(payload.get(k) or details.get(k) for k in ("isBackgrounded", "interrupted", "timed_out", "background"))
            or args.get("run_in_background") or (harness != "hermes" and details.get("session_id"))):
        return []
    if any(d.get("is_error") or d.get("isError") or d.get("error") or d.get("success") is False
           for d in (details, payload)):
        return []
    output, code = _output(result)
    if tool in _SHELL and (not output.strip() and code is None
                           or output.startswith("Process running with session ID ")):
        return []
    roots = payload.get("workspacePaths")
    base = payload.get("cwd") or (roots[0] if isinstance(roots, list) and roots else None)
    cwd = _path(Path.cwd(), base) if base else Path.cwd()
    if not cwd:
        return []
    override = args.get("workdir") or args.get("Cwd") or args.get("cwd")
    if override and harness != "hermes":
        cwd = _path(cwd, override)
    if not cwd:
        return []
    if tool in _READ:
        read = True
        target = next((args[k] for k in ("file_path", "target_file", "path", "Path", "AbsolutePath") if args.get(k)), None)
        files = [_path(cwd, target)]
    else:
        read, files = operands(args.get("command") or args.get("cmd") or args.get("CommandLine"), cwd)
    if not files or (read and (code or (tool in _SHELL and not output.strip()))):
        return []
    import paths
    store = paths.store_dir()
    events = []
    for file in files:
        entry = _installed(store, file, read)
        if entry and entry not in events:
            if not read:
                # A clipped prefix could still be valid JSON. Do not treat it as a complete result.
                entry.update(output=output if len(output) <= _MAX_OUTPUT else "", code=code)
            events.append(entry)
    return events


def tool_events(harness: str, payload: dict) -> list[dict]:
    if not isinstance(payload, dict) or harness not in ("claude-code", "grok", "antigravity", "hermes"):
        return []
    try:
        return _extract(harness, payload)
    except (ValueError, OSError, RuntimeError):
        return []
