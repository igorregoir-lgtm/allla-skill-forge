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


def _status(*sources):
    """A reported failure takes precedence over a conflicting success."""
    code = None
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in ("exit_code", "exitCode", "returncode"):
            value = source.get(key)
            if value is None:
                continue
            if isinstance(value, str) and re.fullmatch(r"-?\d{1,9}", value):
                value = int(value)
            if type(value) is not int:
                raise ValueError("Malformed exit status")
            code = code or value
    return code


def incomplete(payload, args, result, *, read=False, hermes=False):
    """Reject interrupted and partial results before any host-specific fallback."""
    details = result if isinstance(result, dict) else {}
    metadata = details.get("metadata")
    envelope = payload.get("metadata")
    sources = (payload, envelope if isinstance(envelope, dict) else {},
               details, metadata if isinstance(metadata, dict) else {})
    if (args.get("run_in_background") or args.get("background")
            or (not hermes and details.get("session_id"))):
        return True
    flags = ("tool_input_truncated", "tool_result_truncated", "output_truncated",
             "toolInputTruncated", "toolResultTruncated", "truncated", "outputTruncated",
             "isBackgrounded", "isBackground", "interrupted", "timed_out", "background",
             "is_error", "isError", "error", "signal")
    for source in sources:
        if (source.get("success") is False or any(source.get(k) for k in flags)
                or source.get("status") in ("pending", "running", "background", "cancelled", "canceled")
                or (source.get("status") in ("failed", "error") and source.get("exit_code") in (None, 0, "0"))):
            return True
    if read:
        try:
            return bool(_status(*sources))
        except ValueError:
            return True
    return False


def _output(result: object, harness: str) -> tuple[str, int | None]:
    """Strip only documented client framing. Never hunt for JSON in arbitrary text."""
    if isinstance(result, str):
        result = {"stdout": result}
    code = _status(result, result.get("metadata"))
    text = result.get("stdout")
    if text is None:
        text = result.get("output")
    summary = result.get("output_for_prompt")
    if harness == "grok" and isinstance(summary, str):
        header = re.match(r"^exit: (-?\d{1,9})\r?\n", summary)
        if header:
            code = code or int(header[1])
            summary = summary[header.end():]
    # Even empty or malformed program output overrides the model-facing summary.
    if text is None:
        text = summary
    if isinstance(text, list):
        if len(text) > 4 * _MAX_OUTPUT or not all(type(n) is int and 0 <= n < 256 for n in text):
            return "", code
        try:
            text = bytes(text).decode("utf-8")
        except UnicodeDecodeError:
            return "", code
    total = result.get("total_bytes")
    if total is not None and (type(total) is not int or not isinstance(text, str)
                              or len(text) > _MAX_OUTPUT or len(text.encode("utf-8")) != total):
        return "", code
    if not text and code:
        text = result.get("stderr")
    if not isinstance(text, str):
        return "", code
    if harness == "antigravity":
        header = re.match(r"^Command exited with code (-?\d{1,9})\.\s*", text)
        if header:
            code = code or int(header[1])
            text = re.sub(r"^Command output:[ \t]*\r?\n", "", text[header.end():], count=1)
    return text, code


# Only these two literal sequences have attributable output. Do not parse shell code.
_LITERAL = r'(?:[\w./\\][\w./\\:-]*|"[\w./\\ :\-]+")'
_PYTHON = r"(?:python3?(?:\.exe)?|py(?:\.exe)?(?: -3)?)"
_CHECK = re.compile(
    rf'echo "(---[\w .:-]{{1,70}})"; (?:cat {_LITERAL}|{_PYTHON} -c "[^"\x00$\x60\\]+")(?=; |$)'
)


def _compound(command, output, cwd, store):
    if not isinstance(command, str) or len(command) > 16384 or len(output) > _MAX_OUTPUT:
        return None
    command = command.strip()
    listing = re.fullmatch(rf"ls -la ({_LITERAL}) && (cat ({_LITERAL}))", command)
    if listing:
        directory = _path(cwd, listing[1].strip('"'))
        doc = _path(cwd, listing[3].strip('"'))
        if not doc or doc.parent != directory or not _installed(store, doc, True):
            return None
        if doc.stat().st_size > _MAX_OUTPUT:
            return None
        original = doc.read_text(encoding="utf-8").rstrip("\n")
        if original and output.replace("\r\n", "\n").rstrip("\n").endswith("\n" + original):
            return listing[2], output
        return None

    start = re.match(rf"((?:cd {_LITERAL} && )?{_PYTHON} {_LITERAL}); ", command)
    if not start or not start[1].rstrip('"').endswith(".py"):
        return None
    # Every later check must have its own unique marker, in command order.
    lines = output.splitlines()
    marks = []
    pos = start.end()
    while pos < len(command) and len(marks) < 8:
        block = _CHECK.match(command, pos)
        if not block or lines.count(block[1]) != 1:
            return None
        index = lines.index(block[1])
        if marks and index <= marks[-1]:
            return None
        marks.append(index)
        pos = block.end()
        if pos == len(command):
            break
        pos += 2
    if not marks or pos != len(command):
        return None
    first = "\n".join(lines[:marks[0]])
    if not first.strip() or re.search(r"(?i)\b(?:error|erro|exception|traceback|failed|falhou)\b", first):
        return None
    return start[1], first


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
            or tool not in _SHELL | _READ
            or incomplete(payload, args, result, read=tool in _READ, hermes=harness == "hermes")):
        return []
    output, code = _output(result, harness)
    external_code = _status(payload, payload.get("metadata"))
    if external_code or code is None:
        code = external_code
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
    import paths
    store = paths.store_dir()
    compound = False
    if tool in _READ:
        read = True
        target = next((args[k] for k in ("file_path", "target_file", "path", "Path", "AbsolutePath") if args.get(k)), None)
        files = [_path(cwd, target)]
    else:
        command = args.get("command") or args.get("cmd") or args.get("CommandLine")
        read, files = operands(command, cwd)
        if not files and not code and not (isinstance(result, dict) and result.get("stderr")):
            part = _compound(command, output, cwd, store)
            if part:
                command, output = part
                # The last process's exit status says nothing about the first one.
                code, compound = None, True
                read, files = operands(command, cwd)
    if not files or (read and (code or (tool in _SHELL and not output.strip()))):
        return []
    events = []
    for file in files:
        entry = _installed(store, file, read)
        if entry and entry not in events:
            if not read:
                # A clipped prefix could still be valid JSON. Do not treat it as a complete result.
                entry.update(output=output if len(output) <= _MAX_OUTPUT else "", code=code)
                if compound:
                    entry["individual_status_unknown"] = True
            events.append(entry)
    return events


def tool_events(harness: str, payload: dict) -> list[dict]:
    if not isinstance(payload, dict) or harness not in ("claude-code", "grok", "antigravity", "hermes"):
        return []
    try:
        return _extract(harness, payload)
    except (ValueError, OSError, RuntimeError):
        return []
