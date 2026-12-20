"""Portable generated checks. Never evaluate skill contents in the host interpreter."""
from __future__ import annotations

import ast
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

import failure_evidence
import kit_io
import ledger
import paths

_INPUT = {"status", "state", "estado", "situação", "situacao", "input", "entrada", "event", "evento",
          "condição", "condicao", "condition"}
_OUTPUT = {"ação", "acao", "action", "resultado", "result", "output", "saída", "saida", "decision", "decisão"}


def _pair(line):
    parts = [s.strip() for s in line.strip().strip("|").split("|")]
    return parts if len(parts) == 2 and all(parts) else []


def _table(document):
    """One unambiguous decision table. Avoid code blocks, arbitrary catalogs and duplicate keys."""
    lines = document.splitlines()
    rows = {}
    fence = ""
    seen = False
    for i, line in enumerate(lines):
        marker = line.lstrip()[:3]
        if marker in ("~~~", "```") and (not fence or marker == fence):
            fence = "" if fence else marker
        if fence or i + 1 >= len(lines):
            continue
        header = _pair(line.casefold())
        if not header or header[0] not in _INPUT or header[1] not in _OUTPUT:
            continue
        rule = _pair(lines[i + 1])
        if not rule or not all(re.fullmatch(r":?-{3,}:?", part) for part in rule):
            continue
        if seen:
            return {}
        seen = True
        for j in range(i + 2, len(lines)):
            if "|" not in lines[j]:
                break
            pair = _pair(lines[j])
            if not pair or pair[0] in rows or max(map(len, pair)) > 256 or len(rows) >= 128:
                return {}
            rows[pair[0]] = (pair[1], j)
    return rows


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def decision_case(raw):
    """Freeze the current mapping, not the document. New entries and row order are immaterial."""
    rows = _table(raw.decode("utf-8-sig"))
    if len({action for action, _ in rows.values()}) < 2:
        return None
    return {"type": "decision-table", "expected": {_hash(k): _hash(v) for k, (v, _) in rows.items()}}


def _swapped(raw):
    text = raw.decode("utf-8-sig")
    rows = _table(text)
    lines = text.splitlines(keepends=True)
    first, _ = next(iter(rows.values()))
    second = next(action for action, _ in rows.values() if action != first)
    for action, i in rows.values():
        if action in (first, second):
            left, sep, right = lines[i].rpartition(action)
            lines[i] = left + (second if sep == first else first) + right
    return "".join(lines).encode()


def fingerprint(case):
    return hashlib.sha256(ledger.canon(case)).hexdigest()


def execute(case, raw, *, control="", script=None, read=None, output=None):
    """`output` (a failure_evidence.Output) receives the case's output on a plain run only."""
    if case.get("type") == "isolated-python":
        return _isolated(case, raw, script, control, read, output)
    if case.get("type") == "decision-table":
        expected = case.get("expected")
        if not isinstance(expected, dict) or len(set(expected.values())) < 2:
            raise ValueError("invalid decision test")
        if control == "broken":
            raw = _swapped(raw)
        current = decision_case(b"" if control == "empty" else raw)
        return 0 if current and expected.items() <= current["expected"].items() else 1
    raise ValueError("unknown generated test type")


def prove(case, raw, script=None, read=None):
    """A setup failure is never evidence that a check caught a regression."""
    controls = {}
    for variant in ("", "empty", "broken"):
        result = execute(case, raw, control=variant, script=script, read=read)
        if result != (1 if variant else 0):
            if variant:
                raise ValueError("test did not detect the " + variant + " control")
            raise ValueError("test failed on the installed skill")
        if variant:
            controls[variant] = "detected"
    return controls


# A separate, optional runner for a case authored by the working agent. This
# is an immutable Linux image, not a command, interpreter or tag from a proposal.
IMAGE = "python@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7"
_SCRIPT = re.compile(r"scripts/[a-zA-Z0-9_-]+\.py")
_CHECK = """import sys, json, os, types
reply = os.dup(1)
os.dup2(2, 1)
data = json.load(sys.stdin)
module = None
if data['script'] is not None:
    module = types.ModuleType('subject')
    module.__file__ = '/tmp/subject.py'
    sys.modules[module.__name__] = module
    exec(compile(data['script'], module.__file__, 'exec'), vars(module))
scope = {}
exec(compile(data['test'], '/tmp/case.py', 'exec'), scope)
try:
    result = scope['check'](data['document'], module)
except AssertionError:
    result = False
if result is True or result is False:
    os.write(reply, b'pass' if result else b'fail')
"""
# Only the supervisor inside the container assigns the two verdict codes.
# An early exit from the module, the test file or check() leaves no reply,
# even if its exit code happens to be 10 or 11. Ordinary output goes to
# stderr, never to the reply: the host discards it unless it keeps the
# evidence of a rejection, and it never reads a verdict from it.
_BOOT = """import subprocess, sys
child = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', %r],
                       stdin=sys.stdin.buffer, stdout=subprocess.PIPE, stderr=None)
sys.exit({(0, b'pass'): 11, (0, b'fail'): 10}.get((child.returncode, child.stdout), 3))
""" % _CHECK


def source_path(case):
    key = case.get("source_sha256")
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("invalid generated source digest")
    return paths.data_dir() / ("functional-" + key + ".case")


def prepare_python(source, target):
    if not source.strip() or len(source) > 65536:
        raise ValueError("expected a nonempty case up to 64 KiB")
    if target and not _SCRIPT.fullmatch(target):
        raise ValueError("select a single scripts/name.py file")
    try:
        tree = ast.parse(source.decode("utf-8-sig"), "case.py")
        compile(tree, "case.py", "exec", dont_inherit=True)
    except (SyntaxError, OverflowError, RecursionError) as exc:
        raise ValueError("invalid Python test") from exc
    # A syntactically valid draft with the wrong entry point must not occupy
    # the only case slot and suppress authorship after the user's approval.
    checks = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
              and node.name == "check"]
    if len(checks) != 1 or isinstance(checks[0], ast.AsyncFunctionDef):
        raise ValueError("define a standalone def check(document, module)")
    args = checks[0].args
    positional = len(args.posonlyargs) + len(args.args)
    if (positional - len(args.defaults) > 2 or (positional < 2 and not args.vararg)
            or None in args.kw_defaults):
        raise ValueError("check must be callable with two positional arguments")
    case = {"type": "isolated-python", "source_sha256": hashlib.sha256(source).hexdigest(), "target": target}
    path = source_path(case)
    if path == paths.skill_log_path() or paths.store_dir() in path.parents or path.is_symlink():
        raise ValueError("unsafe test location")
    if not path.exists():
        kit_io.atomic_write_text(path, source.decode("utf-8"), newline="", mode=0o600)
    return case


def _isolated(case, raw, script, control, read, output=None):
    """Stream three bounded inputs to a local, offline container. No host mounts."""
    source = read(source_path(case))
    if hashlib.sha256(source).hexdigest() != case["source_sha256"]:
        raise ValueError("the agent-written test changed")
    if bool(case.get("target")) != (script is not None):
        raise ValueError("expected the selected script")
    doc = raw.decode("utf-8-sig")
    program = script.decode("utf-8-sig") if script is not None else None
    if control == "empty":
        doc, program = "", "" if program is not None else None
    elif control == "broken":
        if program is None:
            # Keep the vocabulary but remove structure, order and repetitions.
            doc = " ".join(sorted(set(doc.split())))
        else:
            program = "def __getattr__(name): return lambda *args, **kwargs: None"
    payload = ledger.canon({"document": doc, "script": program, "test": source.decode("utf-8-sig")})
    host = "npipe:////./pipe/docker_engine" if os.name == "nt" else "unix:///var/run/docker.sock"
    # Do not inherit a remote Docker endpoint or a project-specific executable.
    client = shutil.which("docker")
    if not client or not Path(client).is_absolute() or Path(client).resolve().parent == Path.cwd():
        raise ValueError("local Docker is required for this agent-written test")
    command = [client, "--host", host, "run", "-i", "--rm", "--pull=never", "--network=none",
               "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=65534:65534",
               "--memory=128m", "--cpus=1", "--pids-limit=32", "--log-driver=none",
               "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m", "-w", "/tmp", IMAGE,
               "timeout", "-k", "1", "10", "python", "-I", "-B", "-S", "-c", _BOOT]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DOCKER_")}
    try:
        if output is None or control:
            proc = subprocess.run(command, input=payload, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=30, check=False, env=env)
        else:
            proc = failure_evidence.run_capturing(command, output, 30, stdin_bytes=payload, env=env)
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError("isolated runner unavailable or timed out") from exc
    # A normal exit before check() (for instance sys.exit(0) in an imported
    # subject) must count as an error, never as a passed case.
    if proc.returncode not in (11, 10):
        raise ValueError("isolated test error, check Docker, the pinned image and the test")
    return int(proc.returncode == 10)
