"""Apply reviewed file contents. No proposal can supply a command to run."""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Optional

import approval_continuity
import functional_cases
import functional_tests
import kit_io
import ledger
import paths
import proposal_acceptance
import skill_match
import skills_link

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
FILE = re.compile(r"SKILL\.md|routing\.json|(?:scripts/[a-zA-Z0-9_-]+\.py|references/[a-zA-Z0-9_-]+\.md|evals/[a-zA-Z0-9_-]+\.json)")
DEVICE = re.compile(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", re.IGNORECASE)
LIMIT = 1024 * 1024


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _store_id(store: Path) -> str:
    return digest(os.fsencode(os.path.normcase(str(store))))


def _regular(path: Path, *, directory=False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (getattr(info, "st_file_attributes", 0) & 0x400 or
            not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode) or
            (not directory and info.st_nlink != 1)):
        raise ValueError("unsafe link or file type")
    return True


def _snapshot(folder: Path, rel: str) -> Optional[bytes]:
    target = folder / rel
    _regular(folder, directory=True)
    _regular(target.parent, directory=True)
    if not _regular(target):
        return None
    if target.stat().st_size > LIMIT:
        raise ValueError("file too large")
    raw = target.read_bytes()
    raw.decode("utf-8")
    return raw


def _folder(store: Path, name: str, kind: str, *, may_exist: bool = False) -> Path:
    if kind not in ("improve", "new") or not NAME.fullmatch(name) or DEVICE.fullmatch(name):
        raise ValueError("expected a single skill name and an improvement or new skill")
    folder = store / name
    exists = _regular(folder, directory=True)
    if kind == "new" and exists and not may_exist:
        raise ValueError("new skill directory already exists")
    if kind == "improve" and (not exists or _snapshot(folder, "SKILL.md") is None):
        raise ValueError("skill missing from the selected store")
    return folder


def _validate_files(files: dict) -> None:
    if not isinstance(files, dict) or not 1 <= len(files) <= 32:
        raise ValueError("expected 1 to 32 files")
    if len(set(k.lower() for k in files)) != len(files):
        raise ValueError("duplicate target names")
    for rel, text in files.items():
        if not FILE.fullmatch(rel) or DEVICE.fullmatch(Path(rel).stem):
            raise ValueError("file outside the allowed skill paths")
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError("expected nonempty UTF-8 file contents")
    if len(ledger.canon(files)) > LIMIT:
        raise ValueError("change too large")


def prepare(name: str, kind: str, instruction: Optional[str], source: Optional[str]) -> dict:
    folder = _folder(paths.store_dir(), name, kind)
    if instruction is not None:
        if kind != "improve" or not instruction.strip():
            raise ValueError("provide a nonempty instruction for an existing skill")
        files = {"SKILL.md": instruction.strip()}
    else:
        source_path = Path(source)
        if not _regular(source_path) or source_path.stat().st_size > LIMIT:
            raise ValueError("expected a regular change file up to 1 MiB")
        spec = ledger.loads(source_path.read_text(encoding="utf-8"))
        if not isinstance(spec, dict) or set(spec) != {"files"}:
            raise ValueError("expected a JSON object containing only files")
        files = spec["files"]
    _validate_files(files)
    if kind == "new" and "SKILL.md" not in files:
        raise ValueError("new skills require SKILL.md")
    base = {}
    original = None
    for rel in sorted(set(files) | {"SKILL.md"}):
        data = _snapshot(folder, rel)
        if rel == "SKILL.md":
            original = data
        base[rel] = None if data is None else digest(data)
    plan = {"store": _store_id(folder.parent), "base": base, "files": files,
            "mode": "append" if instruction is not None else "replace"}
    approval_continuity.freeze(folder, plan, original)
    plan["acceptance"] = proposal_acceptance.automatic(plan, original)
    return plan


def _check(folder: Path, contents: dict) -> list:
    # Run the same structural tests before publication and after rereading the installed files.
    import skills_doctor

    checks = ["name", "description", "length", "script references", "file contents"]
    with tempfile.TemporaryDirectory(prefix="skill-forge-check-") as tmp:
        sample = Path(tmp) / folder.name
        sample.mkdir()
        for rel, data in contents.items():
            target = sample / rel
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)
            if rel.endswith(".py"):
                try:
                    compile(data.decode("utf-8"), rel, "exec", dont_inherit=True)
                except (ValueError, SyntaxError, OverflowError) as exc:
                    raise ValueError("Python syntax check failed in " + rel) from exc
                checks.append("syntax " + rel)
            elif rel.endswith(".json"):
                try:
                    ledger.loads(data.decode("utf-8"))
                except ValueError as exc:
                    raise ValueError("JSON check failed in " + rel) from exc
                checks.append("JSON " + rel)
        raw = contents["SKILL.md"].decode("utf-8-sig")
        if len(raw.splitlines()) >= skills_doctor.MAX_RECOMMENDED_LINES:
            raise ValueError("move detail into references before applying")
        # Resolve existing dependencies in the actual skill without copying or executing its scripts.
        known = {sample / k for k in contents}
        for ref in skills_doctor.LOCAL_SCRIPT_RE.findall(raw):
            if ".." in Path(ref).parts or Path(ref).as_posix() != ref or len(Path(ref).parts) < 2:
                raise ValueError("unsafe script reference")
            if ref not in contents:
                parent = folder
                for segment in Path(ref).parts[:-1]:
                    parent = parent / segment
                    _regular(parent, directory=True)
                if not _regular(folder / ref):
                    raise ValueError("missing bundled script")
                known.add(sample / ref)
        errors, _, missing = skills_doctor.inspect_skills([sample], report_files=known)
        if errors or missing:
            raise ValueError("skill validation failed: " + (errors or missing)[0])
        header = kit_io.read_frontmatter(raw)
        if len(header["description"]) > 1024:
            raise ValueError("description too long")
    return checks


def _check_assertions(plan: dict, contents: dict) -> list:
    """Literal checks are part of the approved plan. No expressions or commands."""
    text = contents["SKILL.md"].decode("utf-8-sig").replace("\r\n", "\n")
    required, forbidden = plan.get("must_contain", []), plan.get("must_not_contain", [])
    for key, values, expected in (("--must-contain", required, True), ("--must-not-contain", forbidden, False)):
        for n, value in enumerate(values, 1):
            if (value.replace("\r\n", "\n") in text) != expected:
                raise ValueError("SKILL.md failed %s check %d" % (key, n))
    return ["content assertions"] if required or forbidden else []


def check_destinations(folder: Path, recovered=None) -> list:
    """Check the installed folders and any local copy before writing or asking an author."""
    destinations = skills_link.linked_destinations(folder.parent, recovered)
    for target, label in destinations:
        link = target / folder.name
        if link.is_symlink():
            if not skills_link._points_into(link, str(folder.parent), folder.name):
                raise skills_link.DestinationError(label, "unexpected skill link")
        elif link.exists():
            raise skills_link.DestinationError(label, "local skill collision")
    return destinations


def _sync(folder: Path, created_links: list, originals: dict, expected: list) -> list:
    """Refresh discovery and check only the approved skill in already linked tools."""
    store = folder.parent
    labels = []
    if skills_link.linked_destinations(store) != expected:
        raise ValueError("linked destinations changed during application")
    for target, label in expected:
        if not _regular(target, directory=True) or target.resolve() != target:
            raise skills_link.DestinationError(label)
        link = target / folder.name
        if not link.is_symlink():
            if link.exists():
                raise skills_link.DestinationError(label, "local skill collision")
            link.symlink_to(folder, target_is_directory=True)
            created_links.append(link)
        if (not skills_link._points_into(link, str(store), folder.name)
                or not (link / "SKILL.md").samefile(folder / "SKILL.md")):
            raise skills_link.DestinationError(label, "unexpected skill link")
        labels.append(label)
    index = paths.match_index_path()
    previous = index.read_bytes() if _regular(index) else None
    if previous is not None:
        previous.decode("utf-8")  # Rollback must be able to restore the previous bytes.
    mode = _mode(index)
    built = skill_match.build_index(store, strict=True)
    written = skill_match.serialize_index(built).encode("utf-8")
    originals[index] = previous, mode, written
    if (not _regular(index) or index.read_bytes() != written
            or not any(d["dir"] == folder.name and d["name"] == folder.name for d in built["docs"])):
        raise ValueError("could not verify the skill in the search index")
    return labels


def _result(plan: dict, before: dict) -> dict:
    result = dict(before)
    if plan["mode"] == "append":
        raw = before["SKILL.md"]
        line = plan["files"]["SKILL.md"].encode().replace(b"\r\n", b"\n")
        if line in raw.replace(b"\r\n", b"\n"):
            raise ValueError("instruction already present")
        newline = b"\r\n" if b"\r\n" in raw else b"\n"
        result["SKILL.md"] = (raw + (newline if raw.endswith(b"\n") else newline * 2)
                              + line.replace(b"\n", newline) + newline)
    elif plan["mode"] == "replace":
        result.update({k: v.encode() for k, v in plan["files"].items()})
    else:
        raise ValueError("unknown application mode")
    if before == result:
        raise ValueError("no change to apply")
    return result


def _found_installed(plan: dict, found: dict, bases) -> Optional[dict]:
    """What the files held before this plan, when they already are exactly what it produces from a
    content it was approved for: what an application leaves when it stops after its last file and
    before its record. A file whose earlier content is gone comes back as None. There is no answer
    for anything else: a part of the files, or one byte more, is a target that changed."""
    if plan["mode"] == "replace":
        origin = dict(found)
        for rel, data in found.items():
            wanted = plan["files"].get(rel)
            if wanted is not None and data != wanted.encode():
                return None
            if (None if data is None else digest(data)) != plan["base"][rel]:
                if wanted is None:
                    return None
                origin[rel] = None
        return origin if origin != found else None
    if plan["mode"] != "append" or set(found) != {"SKILL.md"} or found["SKILL.md"] is None:
        return None
    page = found["SKILL.md"]
    line = plan["files"]["SKILL.md"].encode().replace(b"\r\n", b"\n")
    for newline in (b"\r\n", b"\n"):
        for gap in (newline, newline * 2):
            ending = gap + line.replace(b"\n", newline) + newline
            if not page.endswith(ending):
                continue
            base = page[:-len(ending)]
            if digest(base) not in bases:
                continue
            try:
                if _result(plan, {"SKILL.md": base})["SKILL.md"] == page:
                    return {"SKILL.md": base}
            except ValueError:
                pass
    return None


def _same_row(line: str, row: str) -> bool:
    """Whether a line of the change log is the row this application writes, whatever its date."""
    return line.split(" | ", 1)[1:] == row.rstrip("\n").split(" | ", 1)[1:]


def _write(path: Path, data: bytes, mode: int) -> None:
    kit_io.atomic_write_text(path, data.decode("utf-8"), newline="", mode=mode)


def _mode(file: Path) -> int:
    return file.stat().st_mode if file.exists() else 0o600


def _log_path(folder: Path) -> Path:
    log = paths.skill_log_path()
    if log.name.lower() == "skill.md" or folder in log.parents or paths.state_dir() in log.parents:
        raise ValueError("change log overlaps the skill or queue")
    override = os.environ.get("SKILLFORGE_LOG")
    if override and Path(override).expanduser().is_symlink():
        raise ValueError("linked change log")
    _regular(log)
    return log


def _retry_binding(base, candidate, destinations, tests):
    # Only the fingerprint crosses processes. The registered paths and case stay local.
    return digest(ledger.canon({
        "base": base,
        "candidate": {rel: digest(content) for rel, content in candidate.items()},
        "links": [(os.path.normcase(str(path)), label) for path, label in destinations],
        "tests": tests,
    }))


def _check_retry_sources(folder, tests):
    for test in tests:
        if "script" in test:
            raw = functional_tests._source(Path(test["script"]), folder.parent)
            if digest(raw) != test["sha256"]:
                raise ValueError("registered test changed during automatic retry")


@contextlib.contextmanager
def apply(proposal: dict, now: str, *, previous=None, attempt=None, selection=None, before_author=None,
          rejection=None, lineage=frozenset(), durable=None, answered=()):
    """Caller serializes installations. Keep originals until the application event is durable:
    `durable()` says so when a failure reaches the block, and from then on nothing is undone.

    When a registered test rejects the edit, `rejection` (a dict) receives the candidate bytes and
    the bounded case output, in memory, for the caller to keep after the rollback. Never `attempt`
    nor the receipt fields this function yields: both become the receipt.

    An application that stopped after installing and before its record is found in place: the
    approved files already on disk, or the approved test already in the registry. Nothing of it is
    written again. The checks and the functional tests run on what was found, the row it left in
    the change log is kept, and the receipt says `resumed`. A failure then undoes only what this
    run wrote, and what was found stays as it was found. Files that the receipt of another
    application answers for (`answered`) were not left by this one: the target changed."""
    if attempt is None:
        attempt = {}
    attempt.update(stage="prepare", checks=[], functional={"status": "not_run", "tests": []})
    plan = proposal["change"]
    store = paths.store_dir()
    if plan["store"] != _store_id(store):
        raise ValueError("target store changed since proposal")
    folder = _folder(store, proposal["skill"], proposal["kind"], may_exist=True)
    recovered = []
    destinations = check_destinations(folder, recovered)
    if before_author is not None and destinations != before_author:
        raise ValueError("linked destinations changed during test preparation")
    testing = plan["mode"] == "functional-test"
    if testing:
        target_script = plan.get("case", {}).get("target")
        if (plan["store"] != proposal.get("advice", {}).get("test_store") or plan["files"]
                or (target_script and not functional_cases._SCRIPT.fullmatch(target_script))
                or set(plan["base"]) != ({"SKILL.md", target_script} if target_script else {"SKILL.md"})):
            raise ValueError("invalid test request")
    else:
        _validate_files(plan["files"])
    before = {rel: _snapshot(folder, rel) for rel in plan["base"]}
    # A stopped append may follow its original text or the latest verified version.
    # A preceding append in the same review narrows recovery to that exact version.
    bases = {previous} if previous else {plan["base"].get("SKILL.md"), *lineage}
    origin = None if testing else _found_installed(plan, before, bases)
    combination = (not testing and approval_continuity.scoped(plan)
                   and getattr(lineage, "valid", False)
                   and lineage.found_combination(plan, before["SKILL.md"]))
    if combination:
        # The recovered document is exact. Never claim a before/after test
        # against a prior version for which only the fingerprints remain.
        origin = {"SKILL.md": None}
    if origin is not None:
        effect = {(rel, digest(data)) for rel, data in before.items() if data != origin[rel]}
        if any(effect <= files for files in answered):
            origin = None
    in_place = origin is not None
    found = {k: None if v is None else digest(v) for k, v in before.items()}
    if not in_place:
        origin = before
        if proposal["kind"] == "new" and _regular(folder, directory=True):
            raise ValueError("new skill directory already exists")
        if previous and digest(before["SKILL.md"]) != previous:
            raise ValueError("target changed after the preceding approved append")
    if testing:
        case = plan.get("case") or functional_cases.decision_case(before["SKILL.md"])
        in_place = (bool(case) and functional_cases.fingerprint(case) == plan["case_sha256"]
                    and functional_tests.has_generated(folder, case))
    # Reconstruct only an approved update. Never reinterpret proposal prose.
    binding = plan.get("continuity")
    if binding and approval_continuity.workspace(folder) != binding["workspace"]:
        raise ValueError("target changed since proposal")
    if not getattr(lineage, "valid", True):
        raise ValueError("target changed since proposal")
    integrated = []
    if (testing or not in_place) and found != plan["base"]:
        if (plan["mode"] != "append" and not approval_continuity.scoped(plan)) or (
                set(before) != {"SKILL.md"} or found["SKILL.md"] not in lineage):
            raise ValueError("target changed since proposal")
        integrated = lineage.paths.get(found["SKILL.md"], [])
    guards = getattr(lineage, "prior", [])
    if binding and binding.get("already_present") and plan["mode"] == "append":
        integrated = lineage.earlier_append(plan, found["SKILL.md"]) if found["SKILL.md"] in lineage else []
        if not integrated:
            raise ValueError("instruction already present")
    if in_place:
        candidate = before
        if combination:
            integrated = lineage.paths[lineage.latest]
        elif plan["mode"] == "append" and digest(origin["SKILL.md"]) != plan["base"]["SKILL.md"]:
            integrated = lineage.paths.get(digest(origin["SKILL.md"]), [])
            if not integrated:
                raise ValueError("target changed since proposal")
    elif (integrated and binding
            and approval_continuity.same_edit(plan, guards, integrated)
            and approval_continuity.retained(plan, before["SKILL.md"])):
        candidate = before
    elif integrated and approval_continuity.scoped(plan):
        candidate = {"SKILL.md": approval_continuity.combine(plan, before["SKILL.md"])}
    else:
        candidate = before if testing else _result(plan, before)
    covered = bool(integrated and not in_place and candidate == before)
    resuming = "retry_number" in attempt
    if resuming:
        tests = functional_tests.list_tests(folder.name)
        if not tests or _retry_binding(found, candidate, destinations, tests) != selection["binding"]:
            raise ValueError("approved retry inputs changed")
        _check_retry_sources(folder, tests)
        selection["tests"] = tests
    attempt["checks"] = _check(folder, candidate) + _check_assertions(plan, candidate)
    if not testing:
        # A request is routed by the live store, which already holds an edit found in place: there is
        # no earlier answer to measure, and the receipt says so.
        routed = (plan.get("acceptance") or {}).get("kind") == "routing"
        acceptance = proposal_acceptance.start(plan, dict.fromkeys(origin) if in_place and routed else origin,
                                               candidate, attempt, folder.name)
        _preserve(guards, candidate, folder, attempt, "candidate")
    changed = {k: v for k, v in candidate.items() if v != origin[k]}
    log = _log_path(folder)
    if log in (paths.match_index_path(), paths.linked_stores_path(), paths.data_dir() / "active-store.json",
               paths.data_dir() / "functional-tests.json", paths.data_dir() / "functional-tests.json.lock"):
        raise ValueError("change log overlaps an installation file")
    with kit_io.exclusive_lock(log.with_name(log.name + ".lock")):
        prior = log.read_bytes() if _regular(log) else None
        log_mode = _mode(log)
        previous = (prior or b"").decode("utf-8")
        if not previous:
            previous = "# SKILL-LOG\n\n| Date | Skill | Kind | Reason | Summary |\n|---|---|---|---|---|\n"
        slug = proposal["slug"]
        summary = "Registered functional test" if testing else "Validated " + ", ".join(sorted(changed))
        if covered:
            summary = "Verified prior application"
        row = "| %s | %s | %s | %s | %s |\n" % (
            now[:10], folder.name, proposal["kind"], slug, summary)
        updated = (previous + ("" if previous.endswith("\n") else "\n") + row).encode()
        named = [text for text in previous.splitlines()
                 if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(slug), text)]
        if named:
            # A verified no-op may also have written its own exact row before a crash.
            if not (in_place or covered) or len(named) != 1 or not _same_row(named[0], row):
                raise ValueError("proposal already in change log")
            row, updated = named[0] + "\n", None
        originals = {}
        created = []
        created_links = []
        registration = None
        # The receipt says when the change did not land on the text the proposal was written for.
        start_digest = plan["base"]["SKILL.md"] if origin["SKILL.md"] is None else digest(origin["SKILL.md"])
        if in_place and combination:
            start_digest = lineage.latest
        evidence = {"based_on": start_digest}
        if binding and not covered and (plan["mode"] == "append" or approval_continuity.scoped(plan)):
            fingerprints = approval_continuity.installed_lines(candidate["SKILL.md"])
            if fingerprints:
                evidence["installed_lines"] = fingerprints
        if integrated:
            evidence.update(resolution="already_satisfied" if covered else "consolidated",
                            integrated_with=integrated)
            if plan["mode"] == "append" and not covered:
                evidence["appended_onto"] = start_digest
        try:
            attempt["stage"] = "install"
            # The lock serializes engine writes. Recheck for an editor outside this process.
            if binding and approval_continuity.workspace(folder) != binding["workspace"]:
                raise ValueError("target changed during checks")
            if not folder.exists():
                folder.mkdir(mode=0o700)
                created.append(folder)
            for rel in () if in_place else sorted(changed, key=lambda n: n == "SKILL.md"):
                target = folder / rel
                if _snapshot(folder, rel) != before[rel]:
                    raise ValueError("target changed during checks")
                if not target.parent.exists():
                    target.parent.mkdir(mode=0o700)
                    created.append(target.parent)
                mode = _mode(target)
                _write(target, changed[rel], mode)
                originals[target] = before[rel], mode, changed[rel]
            actual = {k: _snapshot(folder, k) for k in candidate}
            if actual != candidate:
                raise ValueError("installed content differs from the proposal")
            checks = _check(folder, actual) + _check_assertions(plan, actual)
            attempt.update(stage="functional", checks=checks, installed_sha256=digest(actual["SKILL.md"]))
            if testing:
                raw = actual["SKILL.md"]
                case = plan.get("case") or functional_cases.decision_case(raw)
                if not case or functional_cases.fingerprint(case) != plan["case_sha256"]:
                    raise ValueError("expected the same functional case")
                evidence["controls"] = functional_cases.prove(case, raw, actual.get(target_script), functional_tests._read)
                checks.extend(["installed case", "empty control", "broken control"])
                if in_place:
                    entry = functional_tests.generated_entry(case)  # in the registry already, and left there
                else:
                    entry = registration = functional_tests.install_generated(folder, case)
                selection = {"tests": [dict(entry, name="generated")]}
            elif acceptance["kind"] != "routing":
                proposal_acceptance.finish(acceptance, actual, attempt, folder.name, plan)
                evidence["acceptance"] = attempt["acceptance"]
                attempt["stage"] = "functional"
            outputs = [] if rejection is not None and not testing else None
            functional = functional_tests.run(folder, selection=selection, evidence=outputs)
            attempt["functional"] = functional
            if testing and (len(functional["tests"]) != 1 or functional["tests"][0]["sha256"] != entry["sha256"]):
                raise ValueError("generated test registration changed")
            if functional["status"] not in ("passed", "not_configured"):
                if not testing and selection is not None and selection.get("tests") and functional.get("retryable"):
                    selection.setdefault("binding", _retry_binding(found, candidate, destinations, selection["tests"]))
                if outputs:
                    rejection.update(candidate=dict(candidate), changes=dict(changed), outputs=outputs,
                                    before=None if origin["SKILL.md"] is None else digest(origin["SKILL.md"]))
                raise ValueError("functional test " + functional["status"])
            if any(_snapshot(folder, rel) != content for rel, content in candidate.items()):
                raise ValueError("skill changed during functional tests")
            attempt["stage"] = "sync"
            links = _sync(folder, created_links, originals, destinations)
            if recovered:
                evidence["recovered_links"] = recovered
            checks.append("search index")
            if links:
                checks.append("linked destinations")
            if any(_snapshot(folder, rel) != content for rel, content in candidate.items()):
                raise ValueError("skill changed during synchronization")
            if not testing and acceptance["kind"] == "routing":
                # Exercise the same public query and refreshed index as the next prompt.
                proposal_acceptance.finish(acceptance, actual, attempt, folder.name, plan)
                evidence["acceptance"] = attempt["acceptance"]
            if not testing:
                _preserve(guards, actual, folder, attempt, "installed")
                if guards:
                    evidence["preserved"] = attempt["preserved"]
            if binding and (approval_continuity.workspace(folder) != binding["workspace"]
                            or _snapshot(folder, "SKILL.md") != actual["SKILL.md"]):
                raise ValueError("skill changed during checks")
            attempt["stage"] = "log"
            if (log.read_bytes() if _regular(log) else None) != prior:
                raise ValueError("change log changed during application")
            if updated is not None:
                _write(log, updated, log_mode)
                originals[log] = prior, log_mode, updated
                if log.read_bytes() != updated:
                    raise ValueError("change log verification failed")
            if (testing or resuming) and functional_tests.list_tests(folder.name) != selection["tests"]:
                raise ValueError("registration no longer matches the tested case")
            if resuming:
                _check_retry_sources(folder, selection["tests"])
            if in_place:
                evidence["resumed"] = True
            attempt["stage"] = "receipt"
            yield {"checks": checks, "functional": functional, "links": links,
                   "installed_sha256": attempt["installed_sha256"],
                   "files": ({"functional-tests.json": digest(functional_tests._read(functional_tests._registry()))}
                             if testing else {k: digest(v) for k, v in changed.items()}), **evidence,
                   "log_sha": digest(row.encode())}
        except BaseException as failure:
            if durable is not None and durable():
                raise  # the ledger holds the application: what failed after it undoes nothing
            incomplete = False
            if registration:
                try:
                    functional_tests.undo_generated(folder, registration)
                except (ValueError, OSError):
                    incomplete = True
            for link in reversed(created_links):
                try:
                    if skills_link._points_into(link, str(folder.parent), folder.name):
                        link.unlink()
                    else:
                        incomplete = True
                except OSError:
                    incomplete = True
            for file, (old, mode, written) in reversed(list(originals.items())):
                try:
                    if not _regular(file) or file.read_bytes() != written:
                        incomplete = True
                    elif old is None:
                        file.unlink()
                    else:
                        _write(file, old, mode)
                except (ValueError, OSError):
                    incomplete = True
            for path in reversed(created):
                try:
                    path.rmdir()
                except OSError:
                    incomplete = True
            if incomplete:
                attempt["rollback"] = "incomplete"
                raise OSError("restoration incomplete, inspect files before retry") from failure
            attempt["rollback"] = "left as found" if in_place else "restored"
            raise


def _preserve(prior, contents, folder, attempt, phase):
    """Replay checks attached to verified approvals, independently of registered tests."""
    if not prior:
        return
    reports = attempt.setdefault("preserved", {})
    for proposal in prior:
        plan = proposal["change"]
        slug = proposal["slug"]
        case = plan.get("acceptance", {})
        kind = case.get("kind")
        fragment = plan["mode"] == "append" or approval_continuity.scoped(plan)
        if (not fragment and kind in (None, "content")
                and not plan.get("must_contain") and not plan.get("must_not_contain")):
            continue  # A whole-file digest is not a repeatable behavior test.
        result = reports.setdefault(slug, {})
        result[phase] = "failed"
        _check_assertions(plan, contents)
        if fragment and not approval_continuity.retained(plan, contents["SKILL.md"]):
            raise ValueError("lost approved instruction: " + slug)
        if not proposal_acceptance.preserved(case, plan, contents, folder, phase, _snapshot):
            raise ValueError("previous acceptance failed: " + slug)
        result[phase] = "passed"
