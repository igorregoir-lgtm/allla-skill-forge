"""Local checks for an installed skill. A proposal never selects the program to run.

Registration pins the trusted Python source outside the store. The interpreter gets
those verified bytes on stdin, so a later rename cannot substitute a different test.
Tests run with the user's OS permissions. Use only reviewed, repeatable checks.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

import failure_evidence
import functional_cases
import kit_io
import ledger
import paths

_SKILL = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_MAX_BYTES = 1024 * 1024
_TRANSIENT = {errno.EAGAIN, errno.EBUSY, errno.EINTR, errno.ETIMEDOUT}

# Use a fixed bootstrap, never interpolate file contents or a path into Python code.
# __file__ and argv match running the original script, including paths with spaces.
_BOOTSTRAP = """import sys
sys.argv.pop(0)
__file__ = sys.argv[0]
exec(compile(sys.stdin.buffer.read(), __file__, 'exec'))
"""


def _registry() -> Path:
    return paths.data_dir() / "functional-tests.json"


def _regular(path: Path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ValueError("expected an ordinary file with no links")
    return info


def _read(path: Path) -> bytes:
    info = _regular(path)
    if path.resolve(strict=True) != path:
        raise ValueError("redirected path")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("file changed while opening")
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("file exceeds 1 MiB")
    return raw


def _load(path: Path) -> dict:
    try:
        raw = _read(path)
    except FileNotFoundError:
        return {"version": 1, "stores": {}}
    try:
        data = ledger.loads(raw.decode("utf-8"))
        if (isinstance(data, dict) and set(data) == {"version", "stores"}
                and type(data["version"]) is int and data["version"] == 1
                and isinstance(data["stores"], dict)):
            return data
    except (ValueError, RecursionError):
        pass
    raise ValueError("invalid functional test registry")


def _validate(name: str, timeout: int) -> None:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("use a test name of 1 to 64 letters, digits, underscores, dots or hyphens")
    if type(timeout) is not int or not 1 <= timeout <= 300:
        raise ValueError("test timeout must be an integer from 1 to 300 seconds")


def _entries(data: dict, store: Path, skill: str) -> dict:
    if not isinstance(skill, str) or not _SKILL.fullmatch(skill):
        raise ValueError("invalid skill name")
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(store)))).hexdigest()
    skills = data["stores"].setdefault(key, {})
    if isinstance(skills, dict) and isinstance(skills.setdefault(skill, {}), dict):
        return skills[skill]
    raise ValueError("invalid functional test registry")


def _source(path: Path, store: Path) -> bytes:
    if (not path.is_absolute() or path.suffix != ".py" or path.drive.startswith("\\\\")
            or (os.name == "nt" and ":" in path.name) or path == paths.skill_log_path()
            or store in path.parents
            or (paths.kit_root() / "skills") in path.parents):
        raise ValueError("select a local Python test outside the skills store")
    raw = _read(path)
    # On case-insensitive volumes, a differently cased path can denote the same store.
    if store.exists() and any(parent.samefile(store) for parent in path.parents):
        raise ValueError("select a test outside the skills store")
    if not raw.strip():
        raise ValueError("empty test script")
    return raw


def _edit(store: Path, skill: str, name: str, entry: dict | None, *, create=False, expected=None) -> None:
    path = _registry()
    lock = path.with_suffix(".json.lock")
    if paths.skill_log_path() in (path, lock) or store in path.parents:
        raise ValueError("functional test registry overlaps store or change log")
    if lock.exists() or lock.is_symlink():
        _regular(lock)
    with kit_io.exclusive_lock(lock):
        data = _load(path)
        items = _entries(data, store, skill)
        if create and items:
            raise ValueError("a test was already registered for this skill")
        if expected is not None and items.get(name) != expected:
            raise ValueError("registration changed during application")
        if entry is None:
            if name not in items:
                raise ValueError("unknown test name for this skill")
            del items[name]
        else:
            items[name] = entry
        text = json.dumps(data, sort_keys=True, indent=2) + "\n"
        if len(text) > _MAX_BYTES:
            raise ValueError("functional test registry exceeds 1 MiB")
        kit_io.atomic_write_text(path, text, newline="", mode=0o600)


def _windows_script_path(path: Path) -> Path:
    """Expand local 8.3 names only after rejecting links and junctions on the input path."""
    if path.drive.startswith("\\\\") or ":" in path.name:
        raise ValueError("select a local Python test outside the skills store")
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("redirected path")
    original = _regular(path)
    expanded = path.resolve(strict=True)
    if not os.path.samestat(original, _regular(expanded)):
        raise ValueError("file changed during registration")
    return expanded


def register(skill: str, script: str, name: str = "default", timeout: int = 30) -> dict:
    """A deliberate second registration of the same name replaces its pin."""
    _validate(name, timeout)
    path = Path(os.path.abspath(Path(script).expanduser()))
    # macOS uses these aliases for its default temporary directory.
    if sys.platform == "darwin" and path.parts[1:2] in (("var",), ("tmp",)):
        path = Path("/private").joinpath(*path.parts[1:])
    if os.name == "nt":
        # Windows can supply a short user directory in TEMP, e.g. RUNNER~1.
        path = _windows_script_path(path)
    store = paths.store_dir()
    raw = _source(path, store)
    entry = {"script": str(path), "sha256": hashlib.sha256(raw).hexdigest(), "timeout": timeout}
    _edit(store, skill, name, entry)
    return dict(entry, name=name)


def generated_entry(case: dict) -> dict:
    return {"case": case, "sha256": functional_cases.fingerprint(case), "timeout": 30}


def install_generated(folder: Path, case: dict) -> dict:
    entry = generated_entry(case)
    _edit(folder.parent, folder.name, "generated", entry, create=True)
    return entry


def has_generated(folder: Path, case: dict) -> bool:
    """Whether the registry already holds exactly this generated test, and no other test, for the
    skill: what an approval leaves when it stops after registering and before its record. A
    registry that cannot be read as tests holds nothing that can be recognised."""
    try:
        return _configured(folder.parent, folder.name) == [dict(generated_entry(case), name="generated")]
    except ValueError:
        return False


def undo_generated(folder: Path, entry: dict) -> None:
    _edit(folder.parent, folder.name, "generated", None, expected=entry)


def unregister(skill: str, name: str) -> None:
    _edit(paths.store_dir(), skill, name, None)


def list_tests(skill: str) -> list[dict]:
    """The local configuration command may display paths. Receipts never contain them."""
    return _configured(paths.store_dir(), skill)


def _configured(store: Path, skill: str) -> list[dict]:
    entries = _entries(_load(_registry()), store, skill)
    result = []
    for name, row in sorted(entries.items()):
        if (not isinstance(row, dict) or not (
                (set(row) == {"script", "sha256", "timeout"} and isinstance(row["script"], str))
                or (set(row) == {"case", "sha256", "timeout"} and isinstance(row["case"], dict)
                    and name == "generated" and functional_cases.fingerprint(row["case"]) == row["sha256"]))
                or not isinstance(row["sha256"], str)
                or not _DIGEST.fullmatch(row["sha256"])):
            raise ValueError("invalid functional test entry")
        _validate(name, row["timeout"])
        result.append(dict(row, name=name))
    return result


def _run_one(row: dict, folder: Path, output=None) -> dict:
    report = {"name": row["name"], "sha256": row["sha256"], "exit_code": None, "status": "not_run"}
    try:
        if "case" in row:
            started = time.monotonic()
            target = row["case"].get("target")
            if target and not functional_cases._SCRIPT.fullmatch(target):
                raise ValueError("invalid target")
            program = _read(folder / target) if target else None
            code = functional_cases.execute(row["case"], _read(folder / "SKILL.md"), script=program, read=_read,
                                            output=output)
            return dict(report, exit_code=code, status="passed" if code == 0 else "failed",
                        duration_ms=round((time.monotonic() - started) * 1000))
        path = Path(row["script"])
        raw = _source(path, folder.parent)
    except OSError as exc:
        return dict(report, reason="temporary" if _transient(exc) else "unavailable")
    except (TypeError, ValueError, RuntimeError):
        return dict(report, reason="unavailable")
    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
        return dict(report, reason="changed")
    started = time.monotonic()
    try:
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "LANG", "TMPDIR", "TMP", "TEMP")
               if k in os.environ}
        command = [sys.executable, "-I", "-B", "-c", _BOOTSTRAP, str(path), str(folder / "SKILL.md")]
        if output is None:
            result = subprocess.run(command, input=raw, cwd=path.parent, timeout=row["timeout"], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        else:
            # A pipe with a bound, never a file: a case printing in a loop fills a disk fast.
            result = failure_evidence.run_capturing(command, output, row["timeout"], stdin_bytes=raw,
                                                    cwd=path.parent, env=env)
    except subprocess.TimeoutExpired:
        report.update(status="error", reason="timeout")
    except OSError as exc:
        report["reason"] = "temporary" if _transient(exc) else "launch_failed"
    except (ValueError, RuntimeError, subprocess.SubprocessError):
        report["reason"] = "launch_failed"
    else:
        report["exit_code"] = result.returncode
        if result.returncode == 75:
            report.update(status="error", reason="temporary")
        else:
            report["status"] = "passed" if result.returncode == 0 else "failed"
    report["duration_ms"] = round((time.monotonic() - started) * 1000)
    return report


def _observed(row: dict, folder: Path, evidence) -> dict:
    """Without `evidence` the output is discarded as before. With it, a rejection or a timeout
    adds the bounded output of its case to the list. The report is the same either way."""
    if evidence is None:
        return _run_one(row, folder)
    output = failure_evidence.Output()
    report = _run_one(row, folder, output)
    if (report["status"] == "failed" and report["exit_code"]) or report.get("reason") == "timeout":
        evidence.append({"test": dict(report), "output": output})
    return report


def _transient(exc: OSError) -> bool:
    return exc.errno in _TRANSIENT or getattr(exc, "winerror", None) in (32, 33)


def run(folder: Path, *, selection=None, evidence=None) -> dict:
    """Run each registered check once. Only the caller can retry an approved edit."""
    try:
        if folder.parent != paths.store_dir() or folder.resolve(strict=True) != folder:
            raise ValueError("wrong skill folder")
        tests = _configured(folder.parent, folder.name)
        # A transient failure must not silently drop or substitute checks on retry.
        # Keep the selection in memory only. The paths never enter a receipt.
        if selection is not None and selection.setdefault("tests", tests) != tests:
            return {"status": "error", "tests": [], "retryable": False, "reason": "configuration_changed"}
        if not tests:
            return {"status": "not_configured", "tests": [], "retryable": False}
        _regular(folder / "SKILL.md")
    except OSError as exc:
        return {"status": "error", "tests": [], "retryable": _transient(exc), "reason": "unavailable"}
    except (ValueError, RuntimeError):
        return {"status": "error", "tests": [], "retryable": False, "reason": "invalid_configuration"}
    reports = [_observed(row, folder, evidence) for row in tests]
    errors = [t for t in reports if t["status"] != "passed"]
    status = "failed" if any(t["status"] == "failed" for t in errors) else "error" if errors else "passed"
    retry = bool(errors) and all(t.get("reason") in ("timeout", "temporary") for t in errors)
    return {"status": status, "tests": reports, "retryable": retry}
