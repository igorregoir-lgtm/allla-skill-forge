"""An application that stopped half-way: the ledger line decides whether it happened.

The receipt of an application (`application_started`, `applied`, `application_failed`) was written
to the proposal file first and to the ledger after it. Measured on 2.10.0:

- a process killed between the two left the file ahead of the ledger, and `--pending`, `--retry`
  and `--verify-chain` answered `differs from the ledger ... its file was edited by hand`;
- an append that wrote its line and failed at its anchor undid the edit, and the next command
  anchored the line: the ledger said `applied` over a skill that had been restored.

Every test here stops a real command at a chosen point, the way a killed process or a full disk
does, and then runs the next command. Both kinds of application are covered: an approved edit to a
skill, and an approved functional test, which changes the registry and leaves the skill alone.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

ENGINE = KIT_ROOT / "engine"
sys.path.insert(0, str(ENGINE))
import ledger  # noqa: E402
import session_learning as sf  # noqa: E402
from exitcodes import EXIT_ERROR, EXIT_REFUSED  # noqa: E402

YES = ("--decision", "accepted", "--by", "Ana Souza", "--reason", "Prevent duplicate reservations")
BODY = "---\nname: seats\ndescription: Count occupied seats in the workshop registration report.\n---\n# Seats\n"
LINE = "Unique codes only."
CHECK = """from pathlib import Path
import sys
doc = Path(sys.argv[1])
assert "Unique codes only." in doc.read_text(encoding="utf-8")
with Path("visits").open("a", encoding="utf-8") as out:
    print(doc.name, file=out)
"""
TABLE_SKILL = ("---\nname: oficina\ndescription: Reserve or release workshop seats for an order.\n---\n"
               "| Status | Ação |\n| --- | --- |\n| confirmada | reservar |\n| cancelada | liberar |\n")
INTERRUPTED = "was interrupted before its record"
ORDERS = "| Status | Action |\n| --- | --- |\n| confirmed | reserve |\n| cancelled | release |"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Runs one engine command with a fault planted in it: `<action>:<event>` acts on the append of that
# ledger event (`<action>:<event>:2` on the second one of the process), the other names end the
# process inside the installation.
#   dies-before / dies-after      the process ends, with no clean-up, before or after the append
#   raises-before                 the append fails before its line, as a full disk does
#   anchor-fails                  the line is written and its anchor is not, as a full disk does
#   anchor-interrupted            the same, by an interruption (Ctrl-C) instead of an error
#   rename-fails                  the line and the anchor are written; the receipt cannot take its name
#   rename-interrupted            the same, by an interruption instead of an error
#   sync-fails                    the installation fails after its checks, with the process alive
FAULTY_RUN = """
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import session_learning as engine

fault = sys.argv[2]
action, _, rest = fault.partition(":")
event, _, nth = rest.partition(":")
seen = []
real_append = engine.ledger.append
real_anchor = engine.ledger._write_anchor
real_replace = os.replace
state = {"appending": False, "rename": False}


def append(path, body):
    hit = body.get("event") == event and Path(path) == engine.paths.ledger_path()
    if hit:
        seen.append(1)
        hit = len(seen) == int(nth or 1)
    if hit and action == "dies-before":
        os._exit(70)
    if hit and action == "raises-before":
        raise OSError(28, "No space left on device")
    state["appending"] = hit
    try:
        record = real_append(path, body)
    finally:
        state["appending"] = False
    if hit and action == "dies-after":
        os._exit(70)
    state["rename"] = hit and action in ("rename-fails", "rename-interrupted")
    return record


def anchor(path, count, head):
    if state["appending"] and action in ("anchor-fails", "anchor-interrupted"):
        state["appending"] = False
        if action == "anchor-interrupted":
            raise KeyboardInterrupt()
        raise OSError(28, "No space left on device")
    return real_anchor(path, count, head)


def replace(src, dst):
    if state["rename"] and Path(src).name.startswith(".staged-"):
        state["rename"] = False
        if action == "rename-interrupted":
            raise KeyboardInterrupt()
        raise PermissionError(13, "the file is in use", str(src))
    return real_replace(src, dst)


def dies(*_args, **_kwargs):
    os._exit(70)


if event:
    engine.ledger.append = append
    engine.ledger._write_anchor = anchor
    os.replace = replace
elif fault == "dies-during-functional-tests":
    engine.auto_apply.functional_tests.run = dies
elif fault == "dies-before-the-receipt":
    engine._record_attempt = dies
elif fault == "sync-fails":
    def no_sync(*_args, **_kwargs):
        raise ValueError("could not verify the skill in the search index")

    engine.auto_apply._sync = no_sync
elif fault == "dies-after-the-registration":
    real_install = engine.auto_apply.functional_tests.install_generated

    def install_then_die(folder, case):
        real_install(folder, case)
        os._exit(70)

    engine.auto_apply.functional_tests.install_generated = install_then_die
else:
    raise SystemExit("unknown fault %r" % fault)
sys.exit(engine.main(sys.argv[3:]))
"""


class ReceiptCase(KitEnvCase):
    """A disposable store, a proposal with an approved edit, and commands that can be stopped."""

    def setUp(self):
        super().setUp()
        self.store = self.home / "test store"
        self.file = self.store / "seats/SKILL.md"
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(BODY.encode())
        self.log = self.data / "SKILL-LOG.md"
        self.check = self.home / "check.py"
        self.proposals = self.data / "state" / "proposals"
        self.ledger_file = self.data / "state" / "ledger.jsonl"
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_LOG=str(self.log))
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.slug = self.propose()

    def raw(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(ENGINE / "session_learning.py")] + list(args), env=self.env,
                              capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, timeout=120)

    def cli(self, *args: str) -> str:
        res = self.raw(*args)
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(res.returncode, 0, (args, res.stdout, res.stderr))
        return res.stdout

    def run_with(self, fault: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", FAULTY_RUN, str(ENGINE), fault] + list(args), env=self.env,
                              capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, timeout=120)

    def killed(self, fault: str, *args: str) -> None:
        res = self.run_with(fault, *args)
        self.assertEqual(res.returncode, 70, "the command was not stopped where the test meant: "
                         + res.stdout + res.stderr)

    def propose(self) -> str:
        out = self.cli("--propose", "--skill", "seats", "--title", "Duplicates", "--text", LINE,
                       "--tested", "Agent says the copy passed.", "--must-contain", LINE)
        return out.split("proposal saved: ")[1].split()[0]

    def register(self, tail: str = "") -> None:
        self.check.write_text(CHECK + tail, encoding="utf-8")
        self.cli("--register-test", str(self.check), "--skill", "seats", "--test-name", "occupancy",
                 "--test-timeout", "10")

    def queue_for_the_worker(self) -> None:
        """Accepted in the review window: the edit waits for `--resume`."""
        with mock.patch.object(sf, "_ask_review", return_value=("accepted", YES[3], YES[5])), \
                mock.patch.object(sf, "_launch_worker"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sf.main(["--review", self.slug]), 0)

    def events(self) -> list:
        return [json.loads(row)["body"]["event"] for row in
                self.ledger_file.read_text(encoding="utf-8").splitlines()]

    def saved(self) -> dict:
        return json.loads((self.proposals / (self.slug + ".json")).read_text(encoding="utf-8"))

    def staged(self) -> list:
        return sorted(p.name for p in self.proposals.glob(".staged-*"))

    def queue(self) -> dict:
        return json.loads(self.cli("--pending", "--json"))

    def receipt(self) -> dict:
        return json.loads(self.cli("--receipt", self.slug, "--json"))

    def edits(self) -> int:
        return self.file.read_text(encoding="utf-8").count(LINE)

    def log_rows(self) -> int:
        return self.log.read_text(encoding="utf-8").count(self.slug) if self.log.exists() else 0

    def visits(self) -> int:
        """How many times the registered functional test ran."""
        trail = self.home / "visits"
        return len(trail.read_text(encoding="utf-8").splitlines()) if trail.exists() else 0

    def refused(self, *args: str) -> subprocess.CompletedProcess:
        res = self.raw(*args)
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(res.returncode, EXIT_REFUSED, (args, res.stdout, res.stderr))
        return res

    def applied_and_sound(self) -> dict:
        """The receipt says applied, the ledger agrees, and the edit and its log row are there once."""
        receipt = self.receipt()
        self.assertTrue(receipt["applied"], receipt)
        self.assertEqual(receipt["integrity"]["status"], "passed")
        self.assertEqual(self.events()[-1], "applied")
        self.assertEqual((self.edits(), self.log_rows()), (1, 1))
        self.assertEqual(self.staged(), [])
        self.cli("--verify-chain")
        return receipt


class TheLedgerLineDecides(ReceiptCase):
    """The receipt is staged, the event goes to the ledger, and only then the file takes the name."""

    # The line never reached the ledger: no command is stopped by what was staged.

    def test_a_receipt_that_never_reached_the_ledger_stops_no_command(self):
        self.killed("dies-before:applied", "--decide", self.slug, *YES)
        self.assertEqual(self.events(), ["created", "accepted"])
        first = self.raw("--pending", "--json")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn(INTERRUPTED, first.stderr)
        self.assertIn("--retry %s" % self.slug, first.stderr)
        self.assertEqual(json.loads(first.stdout)["accepted"], 1)
        saved = self.saved()
        self.assertEqual((saved["status"], saved["applied"], "application" in saved), ("accepted", False, False))
        self.assertEqual(self.staged(), [])
        self.assertEqual(self.events(), ["created", "accepted"], "a staged receipt reached the ledger")
        self.cli("--verify-chain")

    def test_a_started_job_whose_line_never_arrived_is_started_again(self):
        self.queue_for_the_worker()
        self.killed("dies-before:application_started", "--resume")
        self.assertEqual(self.events(), ["created", "accepted"])
        first = self.raw("--pending", "--json")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertNotIn(INTERRUPTED, first.stderr, "nothing was installed: there is nothing to finish")
        self.assertEqual(self.saved()["application"]["state"], "queued")
        self.cli("--resume")
        self.applied_and_sound()

    def test_a_failure_whose_line_never_arrived_is_dropped(self):
        self.register("sys.exit(1)\n")
        self.killed("dies-before:application_failed", "--decide", self.slug, *YES)
        self.assertEqual(self.edits(), 0, "the edit was undone before the failure was recorded")
        first = self.raw("--pending", "--json")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertNotIn("application", self.saved())
        self.register()
        self.cli("--retry", self.slug)
        self.applied_and_sound()

    def test_a_line_that_never_arrived_undoes_the_edit(self):
        res = self.run_with("raises-before:applied", "--decide", self.slug, *YES)
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertEqual((self.edits(), self.log_rows()), (0, 0))
        self.assertEqual(self.events(), ["created", "accepted", "application_failed"])
        self.assertFalse(self.saved()["applied"])
        self.assertEqual(self.staged(), [])
        self.cli("--verify-chain")

    def test_a_worker_whose_line_never_arrived_raises_no_false_alarm(self):
        # The edit was undone by the live process: nobody is told to finish it.
        self.queue_for_the_worker()
        res = self.run_with("raises-before:applied", "--resume")
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertNotIn(INTERRUPTED, res.stderr)
        self.assertEqual(self.events(), ["created", "accepted", "application_started", "application_failed"])
        self.assertEqual((self.edits(), self.log_rows()), (0, 0))

    # The line is in the ledger: the edit stays, whatever failed after it.

    def test_a_failed_anchor_after_the_line_keeps_the_edit(self):
        res = self.run_with("anchor-fails:applied", "--decide", self.slug, *YES)
        self.assertEqual(self.edits(), 1, "the ledger holds `applied` and the edit was undone")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("application failed", res.stderr)
        self.applied_and_sound()

    def test_an_interruption_after_the_line_keeps_the_edit(self):
        res = self.run_with("anchor-interrupted:applied", "--decide", self.slug, *YES)
        self.assertNotEqual(res.returncode, 0, "the interruption goes on")
        self.assertEqual(self.edits(), 1, "the ledger holds `applied` and the edit was undone")
        self.applied_and_sound()

    def test_an_interruption_while_the_receipt_takes_its_name_keeps_the_edit(self):
        res = self.run_with("rename-interrupted:applied", "--decide", self.slug, *YES)
        self.assertNotEqual(res.returncode, 0, "the interruption goes on")
        self.assertEqual(self.edits(), 1, "the ledger holds `applied` and the edit was undone")
        self.applied_and_sound()

    def test_a_receipt_that_cannot_take_its_name_keeps_the_edit(self):
        res = self.run_with("rename-fails:applied", "--decide", self.slug, *YES)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.edits(), 1)
        self.applied_and_sound()

    def test_a_receipt_whose_file_never_took_its_name_is_finished_by_the_next_command(self):
        self.killed("dies-after:applied", "--decide", self.slug, *YES)
        self.assertEqual(self.events(), ["created", "accepted", "applied"])
        first = self.raw("--pending", "--json")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertNotIn(INTERRUPTED, first.stderr)
        self.assertTrue(self.saved()["applied"])
        self.applied_and_sound()

    # A staged receipt is never a way around the ledger.

    def test_a_forged_receipt_is_never_promoted(self):
        self.cli("--decide", self.slug, "--decision", "rejected", *YES[2:])
        forged = dict(self.saved(), status="accepted", applied=True, application={"files": {}, "log_sha": "0" * 64})
        (self.proposals / (".staged-%s.json" % self.slug)).write_text(json.dumps(forged), encoding="utf-8")
        self.assertEqual(self.queue()["rejected"], 1)
        saved = self.saved()
        self.assertEqual((saved["status"], saved["applied"]), ("rejected", False))
        self.assertEqual(self.events(), ["created", "rejected"])
        self.assertEqual(self.staged(), [])


class RetryFinishesWhatItFindsInPlace(ReceiptCase):
    """A process that died after installing and before its record left the approved edit in the
    skill. `--retry` and `--resume` recognise it, check it again and record it; nothing is written
    to the skill a second time. An edit that is not exactly the approved one is refused as before."""

    def retried(self) -> dict:
        res = self.raw("--retry", self.slug)
        self.assertEqual((self.edits(), self.log_rows()), (1, 1), "the edit or its row was written a second time")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        receipt = self.applied_and_sound()
        self.assertIs(receipt["application"].get("resumed"), True, "the receipt hides that the edit was found")
        self.assertIn("found in place", receipt["summary"])
        return receipt

    def propose_edit(self, title: str, *edit: str) -> str:
        out = self.cli("--propose", "--skill", "seats", "--title", title, "--text", "Change the page.", *edit)
        return out.split("proposal saved: ")[1].split()[0]

    def propose_files(self, title: str, files: dict, *more: str) -> str:
        spec = self.home / "change.json"
        spec.write_text(json.dumps({"files": files}), encoding="utf-8")
        return self.propose_edit(title, "--change-from", str(spec), *more)

    def propose_replacement(self) -> None:
        self.slug = self.propose_files("Rewrite", {"SKILL.md": BODY + LINE + "\n", "references/notes.md": "Notes.\n"})

    def test_an_edit_installed_before_its_record_is_finished_by_retry(self):
        self.register()
        self.killed("dies-before:applied", "--decide", self.slug, *YES)
        self.assertEqual((self.edits(), self.log_rows(), self.visits()), (1, 1, 1))
        receipt = self.retried()
        self.assertTrue(receipt["functional_verified"])
        self.assertEqual(self.visits(), 2, "the functional test did not run again on what was found")
        self.assertEqual(self.events().count("accepted"), 1)

    def test_an_edit_installed_before_its_log_row_is_finished_by_retry(self):
        self.killed("dies-during-functional-tests", "--decide", self.slug, *YES)
        self.assertEqual((self.edits(), self.log_rows()), (1, 0))
        self.retried()

    def test_a_replacement_installed_before_its_record_is_finished_by_retry(self):
        self.propose_replacement()
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.assertEqual((self.file.parent / "references/notes.md").read_text(encoding="utf-8"), "Notes.\n")
        receipt = self.retried()
        self.assertEqual(sorted(receipt["application"]["files"]), ["SKILL.md", "references/notes.md"])
        self.assertIn("references/notes.md", self.log.read_text(encoding="utf-8"))

    def test_a_new_skill_installed_before_its_record_is_finished_by_retry(self):
        page = "---\nname: tickets\ndescription: Issue one ticket for each confirmed workshop registration.\n---\n"
        spec = self.home / "new.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": page + LINE + "\n"}}), encoding="utf-8")
        out = self.cli("--propose", "--skill", "tickets", "--kind", "new", "--title", "Tickets",
                       "--text", "A skill for tickets.", "--change-from", str(spec))
        self.slug = out.split("proposal saved: ")[1].split()[0]
        self.file = self.store / "tickets/SKILL.md"
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.assertTrue(self.file.is_file())
        self.retried()

    def test_a_worker_job_installed_before_its_record_is_finished_by_resume(self):
        self.queue_for_the_worker()
        self.killed("dies-before:applied", "--resume")
        first = self.raw("--pending", "--json")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("Run --resume to finish it", first.stderr)
        self.assertEqual(self.saved()["application"]["state"], "running")
        self.cli("--resume")
        self.assertIs(self.applied_and_sound()["application"].get("resumed"), True)

    def test_the_second_edit_of_a_review_is_finished_on_top_of_the_first(self):
        second_line = "Refund once per code."
        first = self.slug
        out = self.cli("--propose", "--skill", "seats", "--title", "Refunds", "--text", second_line)
        second = out.split("proposal saved: ")[1].split()[0]
        with mock.patch.object(sf, "_ask_review", return_value=("accepted", YES[3], YES[5])), \
                mock.patch.object(sf, "_launch_worker"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sf.main(["--review"]), 0)
        self.killed("dies-before:applied:2", "--resume")
        page = self.file.read_text(encoding="utf-8")
        self.assertEqual((page.count(LINE), page.count(second_line)), (1, 1))
        self.cli("--resume")
        self.assertEqual(self.file.read_text(encoding="utf-8"), page, "the skill was written again")
        self.slug = second
        self.assertIs(json.loads(self.cli("--receipt", second, "--json"))["application"].get("resumed"), True)
        self.assertTrue(json.loads(self.cli("--receipt", first, "--json"))["applied"])
        self.assertEqual(self.events().count("applied"), 2)
        self.cli("--verify-chain")

    def test_the_second_edit_of_a_review_is_not_found_where_the_first_is_gone(self):
        second_line = "Refund once per code."
        self.propose_edit("Refunds", "--instruction", second_line)
        with mock.patch.object(sf, "_ask_review", return_value=("accepted", YES[3], YES[5])), \
                mock.patch.object(sf, "_launch_worker"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sf.main(["--review"]), 0)
        self.killed("dies-before:applied:2", "--resume")
        self.file.write_bytes((BODY + "\n" + second_line + "\n").encode())
        res = self.refused("--resume")
        self.assertIn("target changed after the preceding approved append", res.stderr)
        self.assertEqual(self.events().count("applied"), 1)

    def test_an_edit_is_finished_on_top_of_one_approved_apart(self):
        second_line = "Refund once per code."
        second = self.propose_edit("Refunds", "--instruction", second_line)
        self.cli("--decide", self.slug, *YES)
        first_page = self.file.read_bytes()
        self.killed("dies-before-the-receipt", "--decide", second, *YES)
        page = self.file.read_bytes()
        self.assertEqual(page.count(second_line.encode()), 1)
        self.cli("--retry", second)
        self.assertEqual(self.file.read_bytes(), page, "the skill was written again")
        application = json.loads(self.cli("--receipt", second, "--json"))["application"]
        self.assertIs(application.get("resumed"), True)
        self.assertEqual(application.get("appended_onto"), sha(first_page))

    def test_an_edit_found_on_its_own_base_claims_no_chain(self):
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.assertNotIn("appended_onto", self.retried()["application"])

    def test_a_replacement_beside_an_untouched_page_is_finished_by_retry(self):
        self.slug = self.propose_files("Notes", {"references/notes.md": "Notes.\n"})
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.cli("--retry", self.slug)
        application = self.receipt()["application"]
        self.assertIs(application.get("resumed"), True)
        self.assertEqual(application["files"], {"references/notes.md": sha(b"Notes.\n")})
        self.assertEqual((self.file.read_bytes(), self.log_rows()), (BODY.encode(), 1))

    # The case of the proposal is measured on what the page was before the interrupted edit. When
    # that content is gone, the receipt says there was nothing to compare with.

    def propose_with_case(self, *edit: str) -> None:
        case = self.home / "case.json"
        case.write_text(json.dumps({"kind": "decision", "input": "cancelled", "expected": "release"}),
                        encoding="utf-8")
        self.slug = self.propose_edit("Outcomes", *edit, "--acceptance-from", str(case))

    def verdicts(self) -> tuple:
        receipt = self.receipt()
        self.assertIs(receipt["application"].get("resumed"), True)
        case = receipt["application"]["acceptance"]
        return receipt["effect_verified"], case["before"], case["candidate"], case["installed"]

    def test_the_effect_is_measured_on_the_page_before_the_interrupted_edit(self):
        self.propose_with_case("--instruction", ORDERS)
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.cli("--retry", self.slug)
        self.assertEqual(self.verdicts(), (True, "failed", "passed", "passed"))

    def test_a_replaced_page_leaves_no_earlier_version_to_compare(self):
        spec = self.home / "table.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": BODY + ORDERS + "\n"}}), encoding="utf-8")
        self.propose_with_case("--change-from", str(spec))
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.cli("--retry", self.slug)
        self.assertEqual(self.verdicts(), (False, "absent", "passed", "passed"))
        self.assertIn("without a previous version to compare", self.receipt()["summary"])

    def test_what_was_found_is_not_written_again(self):
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        before = self.file.stat()
        self.cli("--retry", self.slug)
        after = self.file.stat()
        self.assertEqual((after.st_mtime_ns, after.st_ino), (before.st_mtime_ns, before.st_ino))
        self.applied_and_sound()

    def test_a_first_installation_is_never_marked_as_found(self):
        self.cli("--decide", self.slug, *YES)
        receipt = self.applied_and_sound()
        self.assertNotIn("resumed", receipt["application"])
        self.assertNotIn("found in place", receipt["summary"])

    # What was found is checked again, and a check that fails undoes nothing it did not write.

    def test_a_retry_that_fails_its_checks_leaves_what_it_found(self):
        self.register()
        self.killed("dies-before:applied", "--decide", self.slug, *YES)
        self.register("sys.exit(1)\n")
        self.refused("--retry", self.slug)
        receipt = self.receipt()
        self.assertFalse(receipt["applied"])
        self.assertEqual(receipt["application"]["error"], "functional test failed")
        self.assertEqual(receipt["application"]["attempts"][-1]["rollback"], "left as found")
        self.assertEqual((self.edits(), self.log_rows()), (1, 1))
        self.assertEqual(self.events()[-1], "application_failed")
        kept, = (self.data / "state" / "failures" / self.slug).glob("*/meta.json")
        self.assertEqual(json.loads(kept.read_text(encoding="utf-8"))["skill_before"], sha(BODY.encode()))
        self.register()
        self.retried()

    def test_a_temporary_failure_of_what_was_found_schedules_no_retry(self):
        self.register("sys.exit(75 if len(Path('visits').read_text().splitlines()) > 1 else 0)\n")
        self.queue_for_the_worker()
        self.killed("dies-before:applied", "--resume")
        self.refused("--resume")
        application = self.receipt()["application"]
        self.assertNotIn("retry", application)
        self.assertEqual(application["attempts"][-1]["rollback"], "left as found")
        self.assertEqual(self.edits(), 1)

    def test_an_automatic_retry_that_stopped_is_finished_by_resume_and_then_retry(self):
        self.register("sys.exit(75 if len(Path('visits').read_text().splitlines()) <= 2 else 0)\n")
        with mock.patch.object(sf, "RETRY_DELAYS", (0,)), mock.patch.object(sf, "_launch_worker"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sf.main(["--decide", self.slug, *YES]), 0)
        self.assertEqual(self.receipt()["application"]["retry"]["number"], 1)
        self.killed("dies-before:applied", "--resume")
        self.assertEqual((self.edits(), self.log_rows()), (1, 1))
        first = self.raw("--pending", "--json")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("Run --resume and then --retry %s to finish it" % self.slug, first.stderr)
        self.refused("--resume")
        self.assertIn("automatic retry interrupted", self.receipt()["application"]["error"])
        self.retried()

    # Only the approved result counts as found, and only when no other application answers for it.

    def test_interrupted_combination_uses_the_verified_installation(self):
        original = BODY + "Check.\n\nCount.\n"
        self.file.write_bytes(original.encode())
        first = self.propose_files("Check the order", {"SKILL.md": original.replace("Check.", "Check number.")})
        self.slug = self.propose_files("Count once", {"SKILL.md": original.replace("Count.", "Count once.")})
        self.cli("--decide", first, *YES)
        self.killed("dies-before:applied", "--decide", self.slug, *YES)
        combined = self.file.read_bytes()
        self.assertEqual(combined, (BODY + "Check number.\n\nCount once.\n").encode())
        stamp = self.file.stat().st_mtime_ns
        self.cli("--retry", self.slug)
        restored = self.receipt()
        self.assertTrue(restored["applied"])
        self.assertEqual(restored["integrity"]["status"], "passed")
        self.cli("--verify-chain")
        receipt = restored["application"]
        self.assertTrue(receipt["resumed"])
        self.assertEqual(receipt["integrated_with"], [first])
        self.assertEqual((self.file.read_bytes(), self.file.stat().st_mtime_ns), (combined, stamp))
        self.assertEqual(self.log_rows(), 1)

    def test_stopped_receipt_for_an_already_satisfied_edit(self):
        again = self.propose_edit("Same requirement", "--instruction", LINE)
        self.cli("--decide", self.slug, *YES)
        self.killed("dies-before:applied", "--decide", again, *YES)
        self.slug = again
        self.cli("--retry", again)
        receipt = self.applied_and_sound()["application"]
        self.assertEqual(receipt["resolution"], "already_satisfied")
        self.assertFalse(receipt.get("resumed"))
        self.assertEqual((self.edits(), self.log_rows()), (1, 1))

    def test_the_text_another_approval_installed_is_not_an_interrupted_edit(self):
        again = self.propose_edit("Duplicates again", "--instruction", LINE)
        self.cli("--decide", self.slug, *YES)
        installed = self.file.stat().st_mtime_ns
        self.cli("--decide", again, *YES)
        receipt = json.loads(self.cli("--receipt", again, "--json"))
        self.assertTrue(receipt["applied"])
        app = receipt["application"]
        self.assertEqual(app["resolution"], "already_satisfied")
        self.assertEqual(app["integrated_with"], [self.slug])
        self.assertFalse(app.get("resumed"))
        self.assertEqual(app["files"], {})
        self.assertFalse(receipt["effect_verified"])
        self.refused("--retry", again)
        self.assertEqual(self.file.stat().st_mtime_ns, installed)
        self.assertEqual((self.edits(), self.events().count("applied")), (1, 2))
        self.cli("--verify-chain")

    def test_the_files_another_approval_installed_are_not_an_interrupted_edit(self):
        files = {"SKILL.md": BODY + LINE + "\n"}
        first = self.propose_files("Rewrite", dict(files, **{"references/notes.md": "Notes.\n"}))
        again = self.propose_files("Rewrite again", files)
        self.cli("--decide", first, *YES)
        for command in (("--decide", again, *YES), ("--retry", again)):
            res = self.refused(*command)
            self.assertIn("target changed since proposal", res.stderr)
        self.assertFalse(json.loads(self.cli("--receipt", again, "--json"))["applied"])

    def altered(self, content: bytes) -> None:
        """Dies with the edit installed, then someone changes the page: `--retry` refuses."""
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.assertEqual(self.file.read_bytes(), (BODY + "\n" + LINE + "\n").encode(), "not the approved result")
        self.file.write_bytes(content)
        res = self.refused("--retry", self.slug)
        self.assertIn("target changed since proposal", res.stderr)
        self.assertFalse(self.receipt()["applied"])
        self.assertEqual(self.file.read_bytes(), content)

    def test_a_page_with_more_than_the_approved_edit_is_refused(self):
        self.altered((BODY + "\n" + LINE + "\nOne more rule.\n").encode())

    def test_an_approved_edit_on_top_of_another_base_is_refused(self):
        wrong = (BODY.replace("# Seats", "# Chairs") + "\n" + LINE + "\n").encode()
        plan = self.saved()["change"]
        self.assertIsNone(sf.auto_apply._found_installed(plan, {"SKILL.md": wrong}, {plan["base"]["SKILL.md"]}))
        self.altered(wrong)

    def test_an_approved_edit_set_apart_differently_is_refused(self):
        self.altered((BODY + "\n\n" + LINE + "\n").encode())

    def test_a_replacement_installed_in_part_is_refused(self):
        self.propose_replacement()
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.file.write_bytes(BODY.encode())
        res = self.refused("--retry", self.slug)
        self.assertIn("target changed since proposal", res.stderr)
        self.assertFalse(self.receipt()["applied"])

    def test_a_replacement_beside_a_page_that_changed_is_refused(self):
        spec = self.home / "notes.json"
        spec.write_text(json.dumps({"files": {"references/notes.md": "Notes.\n"}}), encoding="utf-8")
        out = self.cli("--propose", "--skill", "seats", "--title", "Notes", "--text", "Add the notes.",
                       "--change-from", str(spec))
        self.slug = out.split("proposal saved: ")[1].split()[0]
        self.killed("dies-during-functional-tests", "--decide", self.slug, *YES)
        self.file.write_bytes((BODY + "Another rule.\n").encode())
        res = self.refused("--retry", self.slug)
        self.assertIn("target changed since proposal", res.stderr)
        self.assertFalse(self.receipt()["applied"])

    def test_a_plan_that_changes_nothing_is_refused_as_before(self):
        spec = self.home / "same.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": BODY}}), encoding="utf-8")
        out = self.cli("--propose", "--skill", "seats", "--title", "Same", "--text", "The same page.",
                       "--change-from", str(spec))
        self.slug = out.split("proposal saved: ")[1].split()[0]
        res = self.refused("--decide", self.slug, *YES)
        self.assertIn("no change to apply", res.stderr)
        self.assertFalse(self.receipt()["applied"])
        self.assertEqual(self.log_rows(), 0)

    def test_a_new_skill_whose_folder_appeared_is_refused_as_before(self):
        page = "---\nname: tickets\ndescription: Issue one ticket for each confirmed workshop registration.\n---\n"
        spec = self.home / "new.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": page + LINE + "\n"}}), encoding="utf-8")
        out = self.cli("--propose", "--skill", "tickets", "--kind", "new", "--title", "Tickets",
                       "--text", "A skill for tickets.", "--change-from", str(spec))
        self.slug = out.split("proposal saved: ")[1].split()[0]
        (self.store / "tickets").mkdir()
        (self.store / "tickets/SKILL.md").write_text(page + "Someone else's rule.\n", encoding="utf-8")
        res = self.refused("--decide", self.slug, *YES)
        self.assertIn("new skill directory already exists", res.stderr)
        self.assertFalse(self.receipt()["applied"])

    def test_a_second_row_for_the_proposal_is_refused(self):
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.assertEqual(self.log_rows(), 1)
        with open(self.log, "a", encoding="utf-8") as log:
            log.write("| 2026-12-18 | another | improve | %s | by hand |\n" % self.slug)
        res = self.refused("--retry", self.slug)
        self.assertIn("proposal already in change log", res.stderr)
        self.assertFalse(self.receipt()["applied"])

    def test_a_row_another_hand_wrote_for_the_proposal_is_refused(self):
        self.killed("dies-during-functional-tests", "--decide", self.slug, *YES)
        self.log.write_text("# SKILL-LOG\n\n| 2026-12-18 | another | improve | %s | by hand |\n" % self.slug,
                            encoding="utf-8")
        res = self.refused("--retry", self.slug)
        self.assertIn("proposal already in change log", res.stderr)
        self.assertFalse(self.receipt()["applied"])

    def test_a_row_without_the_edit_is_refused_as_before(self):
        self.log.write_text("# SKILL-LOG\n\n| 2026-12-18 | seats | improve | %s | Validated SKILL.md |\n" % self.slug,
                            encoding="utf-8")
        res = self.refused("--decide", self.slug, *YES)
        self.assertIn("proposal already in change log", res.stderr)
        self.assertEqual(self.edits(), 0)


    def test_the_same_file_approved_for_another_skill_answers_for_nothing(self):
        other = self.store / "rooms/SKILL.md"
        other.parent.mkdir()
        other.write_text(BODY.replace("seats", "rooms"), encoding="utf-8")
        spec = self.home / "notes.json"
        spec.write_text(json.dumps({"files": {"references/notes.md": "Notes.\n"}}), encoding="utf-8")
        out = self.cli("--propose", "--skill", "rooms", "--title", "Room notes", "--text", "Add the notes.",
                       "--change-from", str(spec))
        self.cli("--decide", out.split("proposal saved: ")[1].split()[0], *YES)
        self.slug = self.propose_files("Notes", {"references/notes.md": "Notes.\n"})
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.cli("--retry", self.slug)
        self.assertIs(self.receipt()["application"].get("resumed"), True)


class ARegisteredTestIsAnApplicationToo(KitEnvCase):
    """Since 2.8.0 an approval may register a functional test. Its effect is in the registry."""

    def setUp(self):
        super().setUp()
        self.store = self.home / "Store with spaces"
        doc = self.store / "oficina" / "SKILL.md"
        doc.parent.mkdir(parents=True)
        doc.write_bytes(TABLE_SKILL.encode())
        self.log = self.data / "SKILL-LOG.md"
        self.ledger_file = self.data / "state" / "ledger.jsonl"
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_HIGH_IMPACT="oficina")
        used = self.raw("--use", "--skill", "oficina", "--json")
        self.assertEqual(used.returncode, 0, used.stderr)
        self.slug = json.loads(used.stdout)["test_suggestion"]
        self.vote = ("--decide", self.slug, "--decision", "accepted", "--by", "Marina Teste",
                     "--reason", "Check both order outcomes.")

    def raw(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(ENGINE / "session_learning.py")] + list(args), env=self.env,
                              capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, timeout=120)

    def cli(self, *args: str) -> str:
        res = self.raw(*args)
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(res.returncode, 0, (args, res.stdout, res.stderr))
        return res.stdout

    def run_with(self, fault: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", FAULTY_RUN, str(ENGINE), fault] + list(args), env=self.env,
                              capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, timeout=120)

    def registered(self) -> int:
        return len(json.loads(self.cli("--list-tests", "--skill", "oficina", "--json")))

    def events(self) -> list:
        return [json.loads(row)["body"]["event"] for row in
                self.ledger_file.read_text(encoding="utf-8").splitlines()]

    def applied_and_sound(self) -> dict:
        receipt = json.loads(self.cli("--receipt", self.slug, "--json"))
        self.assertTrue(receipt["applied"] and receipt["functional_verified"], receipt)
        self.assertEqual(receipt["integrity"]["status"], "passed")
        self.assertEqual(self.events()[-1], "applied")
        self.assertEqual(self.registered(), 1)
        self.assertEqual(self.log.read_text(encoding="utf-8").count(self.slug), 1)
        self.cli("--verify-chain")
        return receipt

    def retried(self) -> None:
        res = self.raw("--retry", self.slug)
        self.assertEqual(self.registered(), 1)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIs(self.applied_and_sound()["application"].get("resumed"), True)

    def test_a_test_registered_before_its_record_is_finished_by_retry(self):
        res = self.run_with("dies-before:applied", *self.vote)
        self.assertEqual(res.returncode, 70, res.stdout + res.stderr)
        self.retried()

    def test_a_test_registered_before_its_log_row_is_finished_by_retry(self):
        res = self.run_with("dies-after-the-registration", *self.vote)
        self.assertEqual(res.returncode, 70, res.stdout + res.stderr)
        self.assertEqual(self.registered(), 1)
        self.assertFalse(self.log.exists())
        self.retried()

    def test_a_retry_that_fails_leaves_the_registered_test_it_found(self):
        res = self.run_with("dies-before:applied", *self.vote)
        self.assertEqual(res.returncode, 70, res.stdout + res.stderr)
        failed = self.run_with("sync-fails", "--retry", self.slug)
        self.assertEqual(failed.returncode, EXIT_REFUSED, failed.stdout + failed.stderr)
        self.assertEqual(self.registered(), 1, "a test this run did not register was removed")
        receipt = json.loads(self.cli("--receipt", self.slug, "--json"))
        self.assertFalse(receipt["applied"])
        self.assertEqual(receipt["application"]["attempts"][-1]["rollback"], "left as found")
        self.retried()

    def test_a_test_another_hand_registered_is_still_refused(self):
        script = self.home / "manual.py"
        script.write_text("import sys\n", encoding="utf-8")
        self.cli("--register-test", str(script), "--skill", "oficina", "--test-name", "manual")
        res = self.raw(*self.vote)
        self.assertIn("a test was already registered for this skill", res.stderr)
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertEqual([t["name"] for t in json.loads(self.cli("--list-tests", "--skill", "oficina", "--json"))],
                         ["manual"])

    def test_an_entry_that_is_no_test_is_still_refused_as_before(self):
        script = self.home / "manual.py"
        script.write_text("import sys\n", encoding="utf-8")
        self.cli("--register-test", str(script), "--skill", "oficina", "--test-name", "manual")
        registry = self.data / "functional-tests.json"
        content = json.loads(registry.read_text(encoding="utf-8"))
        (key,) = content["stores"]
        content["stores"][key]["oficina"] = {"generated": {"script": "no such test"}}
        registry.write_text(json.dumps(content), encoding="utf-8")
        res = self.raw(*self.vote)
        self.assertIn("a test was already registered for this skill", res.stderr)
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertNotIn("Traceback", res.stderr)

    def test_a_failed_anchor_after_the_line_keeps_the_registered_test(self):
        res = self.run_with("anchor-fails:applied", *self.vote)
        self.assertEqual(self.registered(), 1, "the ledger holds `applied` and the test is not registered")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.applied_and_sound()

    def test_a_receipt_that_never_reached_the_ledger_stops_no_command(self):
        res = self.run_with("dies-before:applied", *self.vote)
        self.assertEqual(res.returncode, 70, res.stdout + res.stderr)
        first = self.raw("--pending", "--json")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn(INTERRUPTED, first.stderr)
        self.assertEqual(self.events(), ["created", "accepted"])
        self.cli("--verify-chain")


class ARoutingRuleFoundInPlace(ReceiptCase):
    """The store routes requests with the rule already in it: nothing earlier is left to measure."""

    def propose(self) -> str:
        for name, about in (("skill-match", "Route incoming requests to the best local guide."),
                            ("manifest", "Count arrivals and count sales for weekly reports."),
                            ("invoices", "Pay invoices and check receipts before import."),
                            ("skill-creator", "Create skills for frequently repeated tasks.")):
            page = self.store / name / "SKILL.md"
            page.parent.mkdir()
            page.write_text("---\nname: %s\ndescription: %s\n---\n# Guide\n" % (name, about), encoding="utf-8")
        rule = {"target": "invoices", "groups": [["count"], ["arrivals", "sales"]], "exclude": ["ignore"]}
        spec, case = self.home / "rule.json", self.home / "routes.json"
        spec.write_text(json.dumps({"files": {"routing.json": json.dumps({"version": 1, "rules": [rule]})}}),
                        encoding="utf-8")
        case.write_text(json.dumps({"kind": "routing", "input": "count arrivals", "expected": "invoices",
                                    "preserve": {"create skills": "skill-creator"}}), encoding="utf-8")
        out = self.cli("--propose", "--skill", "skill-match", "--title", "Count once", "--text", "Use invoices.",
                       "--change-from", str(spec), "--acceptance-from", str(case))
        return out.split("proposal saved: ")[1].split()[0]

    def test_a_rule_found_in_place_claims_no_earlier_answer(self):
        self.killed("dies-before-the-receipt", "--decide", self.slug, *YES)
        self.assertTrue((self.store / "skill-match/routing.json").is_file())
        self.cli("--retry", self.slug)
        receipt = self.receipt()
        self.assertIs(receipt["application"].get("resumed"), True)
        case = receipt["application"]["acceptance"]
        self.assertEqual([case[k] for k in ("before", "candidate", "installed")], ["absent", "passed", "passed"])
        self.assertFalse(receipt["effect_verified"])
        self.assertIn("without a previous version to compare", receipt["summary"])


class TheLastBodyOfTheLedger(unittest.TestCase):
    """engine/ledger.py: what a caller asks after an append that raised."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory(prefix="skill-forge-ends-with-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ledger.jsonl"

    def test_it_is_the_line_an_append_wrote_whether_or_not_its_anchor_followed(self):
        self.assertFalse(ledger.ends_with(self.path, {"event": "a"}), "an empty ledger holds nothing")
        ledger.append(self.path, {"event": "a", "n": [1, 2]})
        self.assertTrue(ledger.ends_with(self.path, {"event": "a", "n": (1, 2)}))
        self.assertFalse(ledger.ends_with(self.path, {"event": "b"}))
        stale = ledger.anchor_path(self.path).read_bytes()
        ledger.append(self.path, {"event": "b"})
        ledger.anchor_path(self.path).write_bytes(stale)
        self.assertTrue(ledger.ends_with(self.path, {"event": "b"}), "the line is there, one record past its anchor")
        self.assertFalse(ledger.ends_with(self.path, {"event": "a", "n": [1, 2]}))

    def test_a_tail_the_anchor_does_not_vouch_for_holds_nothing(self):
        ledger.append(self.path, {"event": "a"})
        stale = ledger.anchor_path(self.path).read_bytes()
        ledger.append(self.path, {"event": "b"})
        ledger.append(self.path, {"event": "c"})
        ledger.anchor_path(self.path).write_bytes(stale)
        self.assertFalse(ledger.ends_with(self.path, {"event": "c"}), "two records past the anchor is damage")


if __name__ == "__main__":
    unittest.main()
