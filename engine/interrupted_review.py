"""Recognize literal attempts to register a suggestion. Never replay a command or open its inputs."""
from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

import auto_apply
import paths
import task_reviews
from tool_events import _SHELL, _path


_FLAGS = {"--propose", "--json", "--suggestion-only"}
_REPEATABLE = {"--must-contain", "--must-not-contain", "--repository", "--graph"}
_VALUES = _REPEATABLE | {
    "--task", "--skill", "--session", "--kind", "--title", "--text", "--text-from",
    "--instruction", "--change-from", "--tested", "--acceptance-from", "--acceptance-python",
    "--acceptance-target", "--language", "--why", "--benefit", "--objection",
    "--recommendation", "--context-from", "--review-from", "--reason",
}


def _proposal(command: str, cwd: Path) -> dict | None:
    if (not isinstance(command, str) or len(command) > 32768 or "--propose" not in command
            or "\0" in command):
        return None
    # Grok may submit a Python check and a proposal in one denied tool call.
    # Discard the entire literal here-document, even if it contains a sample command.
    first, _, rest = command.replace("\r\n", "\n").partition("\n")
    header = re.fullmatch(r"""python3? +- +<< *(['"])([A-Za-z_]\w{0,31})\1 *""", first)
    if header:
        lines = rest.split("\n")
        if header[2] not in lines:
            return None
        command = "\n".join(lines[lines.index(header[2]) + 1:])
        if not command.startswith(("python3 ", "python ", "py ", "SKILLFORGE_STORE=")):
            return None
    # A client may restate its current store before the submission. Only compare
    # literal paths and the known working directory. Never expand shell input.
    if command.startswith("SKILLFORGE_STORE="):
        match = re.match(r'SKILLFORGE_STORE=(?:"([^"\r\n]+)"|([^\s\x60\'"]+))[ \t]+', command)
        if not match:
            return None
        value = match[1] or match[2]
        for here in ("$(pwd)/", "$PWD/", "${PWD}/"):
            if value.startswith(here):
                value = "./" + value[len(here):]
                break
        store = _path(cwd, value)
        if not store or store.resolve(strict=True) != paths.store_dir():
            return None
        command = command[match.end():]
    # Bash examples wrap before options. A bare newline still separates commands.
    command = re.sub(r"(?<=[ \t])\\\r?\n[ \t]*(?=--[a-z])", " ", command)
    lex = shlex.shlex(command.strip(), posix=True, punctuation_chars="|&;<>\x60()\r\n")
    lex.whitespace_split = True
    lex.whitespace = " \t"
    if os.name == "nt" or re.search(r"(?:[A-Za-z]:|\.)\\", command):
        lex.escape = ""
    argv = list(lex)
    if "&&" in argv:
        # Some agents prepare a text file or change directory before calling the engine.
        i = argv.index("&&")
        prefix, argv = argv[:i], argv[i + 1:]
        if len(prefix) == 2 and prefix[0].lower() == "cd":
            cwd = _path(cwd, prefix[1])
            if not cwd or not cwd.is_dir():
                return None
        elif len(prefix) != 3 or prefix[:2] not in (["python3", "-c"], ["python", "-c"]):
            return None
    if argv[:1] == ["&"]:  # PowerShell call operator
        argv = argv[1:]
    if not argv or any(re.fullmatch(r"[|&;<>\x60()\r\n]+", arg) for arg in argv):
        return None
    exe = argv[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    if not re.fullmatch(r"(?:python(?:3(?:\.\d+)?)?|py)(?:\.exe)?", exe):
        return None
    args = iter(argv[1:])
    script = next(args, "")
    if exe in ("py", "py.exe") and re.fullmatch(r"-3(?:\.\d{1,2})?", script):
        script = next(args, "")
    while script in ("-B", "-u", "-I", "-E", "-s", "-S", "-O", "-OO"):
        script = next(args, "")
    candidate = _path(cwd, script)
    if (not candidate or candidate.is_symlink()
            or candidate.resolve(strict=True) != Path(__file__).resolve().with_name("session_learning.py")):
        return None

    options = {}
    for arg in args:
        if arg in _FLAGS and arg not in options:
            options[arg] = True
            continue
        key, eq, value = arg.partition("=")
        if key not in _VALUES or (key in options and key not in _REPEATABLE):
            return None
        if not eq:
            value = next(args, "")
        if not value.strip() or value.startswith("--"):
            return None
        options[key] = value
    if (options.get("--propose") and options.get("--kind", "improve") == "improve"
            and options.get("--title") and (options.get("--text") or options.get("--text-from"))):
        return options
    return None


def target(payload: dict, session: str, task: str) -> tuple[str, str] | None:
    """Return only the skill name and active store digest for the caller to match to a prior use."""
    tool = payload.get("tool_name") or payload.get("toolName")
    args = payload.get("tool_input") or payload.get("toolInput")
    if (str(tool).lower() not in _SHELL or not isinstance(args, dict)
            or payload.get("toolInputTruncated") or payload.get("tool_input_truncated")):
        return None
    try:
        cwd = _path(Path.cwd(), payload.get("cwd")) if "cwd" in payload else Path.cwd()
        override = args.get("workdir") or args.get("Cwd") or args.get("cwd")
        if cwd and override:
            cwd = _path(cwd, override)
        if not cwd:
            return None
        options = _proposal(args.get("command") or args.get("cmd") or args.get("CommandLine"), cwd)
        if (not options or options.get("--task") != task or options.get("--session", session) != session
                or not task_reviews.SAFE_SKILL_NAME_RE.fullmatch(options.get("--skill", ""))):
            return None
        return options["--skill"], auto_apply._store_id(paths.store_dir())
    except (OSError, RuntimeError, ValueError):
        return None
