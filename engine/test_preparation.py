"""Prepare a single external test against the approved skill snapshot."""
from __future__ import annotations

import os
import re
from pathlib import Path

import auto_apply
import functional_cases
import functional_tests
import ledger
import paths
import test_author

# Only explicit, relative references are eligible. Never enumerate the skills directory.
_REFERENCE = re.compile(r"(?<![\w./\\-])scripts/[a-zA-Z0-9_-]+\.py(?![\w/\\-]|\.[\w.-])")


def enabled():
    return os.environ.get("SKILLFORGE_TEST_AUTHOR", "codex").strip().lower() == "codex"


def requested(prop):
    advice = prop.get("advice", {})
    return ("change" not in prop and advice.get("test_author") == "codex"
            and bool(advice.get("test_base") and advice.get("test_store") and advice.get("test_inputs_sha256")))


def _scripts(folder, raw):
    scripts = {}
    size = len(raw)
    for name in sorted(set(_REFERENCE.findall(raw.decode("utf-8-sig")))):
        if auto_apply.DEVICE.fullmatch(Path(name).stem):
            raise ValueError("invalid test target")
        data = auto_apply._snapshot(folder, name)
        if data is None:
            continue
        size += len(data)
        if size > auto_apply.LIMIT:
            raise ValueError("test author input exceeds 1 MiB")
        scripts[name] = data
    return scripts


def _fingerprint(scripts):
    return auto_apply.digest(ledger.canon({name: auto_apply.digest(data) for name, data in scripts.items()}))


def offer(advice, folder, raw):
    """Bind the disclosure and the exact author inputs to the proposal's ledger entry."""
    if not enabled():
        return False
    try:
        fingerprint = _fingerprint(_scripts(folder, raw))
    except (OSError, ValueError):
        return False  # The active agent can still prepare a test without external authorship.
    advice.update(test_author="codex", test_inputs_sha256=fingerprint)
    return True


def _snapshot(prop):
    advice = prop["advice"]
    store = paths.store_dir()
    if advice.get("test_store") != auto_apply._store_id(store):
        raise ValueError("test suggestion belongs to another installation")
    folder = auto_apply._folder(store, prop["skill"], "improve")
    raw = auto_apply._snapshot(folder, "SKILL.md")
    if not raw or auto_apply.digest(raw) != advice["test_base"]:
        raise ValueError("skill changed since suggestion")
    return folder, raw


def _inputs(prop):
    folder, raw = _snapshot(prop)
    scripts = _scripts(folder, raw)
    if _fingerprint(scripts) != prop["advice"]["test_inputs_sha256"]:
        raise ValueError("referenced scripts changed since suggestion")
    if functional_tests.list_tests(folder.name):
        raise ValueError("the skill already has a registered test")
    return raw, scripts


def generate(prop):
    if not enabled() or not requested(prop):
        raise ValueError("Codex test author disabled. Supply a case with --prepare-test.")
    return test_author.generate(*_inputs(prop))


def from_file(prop, filename, target):
    folder, _ = _snapshot(prop)
    if target:
        target = target.replace("\\", "/")
        # Accept a full path only when it names the same file in this installation.
        supplied = Path(target)
        if not functional_cases._SCRIPT.fullmatch(target) and ".." not in supplied.parts:
            expected = folder / "scripts" / supplied.name
            if (not supplied.drive.startswith("\\") and not target.startswith("//")
                    and supplied.absolute().resolve() == expected):
                target = "scripts/" + supplied.name
    path = Path(filename).expanduser().absolute()
    if not auto_apply._regular(path) or paths.store_dir() in path.resolve().parents:
        raise ValueError("write the case outside the skill store")
    return plan(prop, functional_tests._read(path.resolve(strict=True)), target)


def plan(prop, source, target, *, generated=False):
    folder, _ = _snapshot(prop)
    base = {"SKILL.md": prop["advice"]["test_base"]}
    if generated:
        # The provider may have taken minutes. Recheck every input before sealing.
        _, scripts = _inputs(prop)
        if target and target not in scripts:
            raise ValueError("test author selected an unapproved target")
    if target:
        if not functional_cases._SCRIPT.fullmatch(target) or auto_apply.DEVICE.fullmatch(Path(target).stem):
            raise ValueError("Pass only scripts/<filename>.py relative to the skill. "
                             "Remove the directory prefix and retry. Keep the original filename.")
        content = scripts[target] if generated else auto_apply._snapshot(folder, target)
        if not content:
            raise ValueError("missing target script")
        base[target] = auto_apply.digest(content)
    case = functional_cases.prepare_python(source, target)
    if functional_tests._read(functional_cases.source_path(case)) != source:
        raise ValueError("could not verify the isolated case")
    return {"mode": "functional-test", "store": prop["advice"]["test_store"], "files": {},
            "base": base, "case": case, "case_sha256": functional_cases.fingerprint(case),
            **({"test_author": "codex"} if generated else {})}
