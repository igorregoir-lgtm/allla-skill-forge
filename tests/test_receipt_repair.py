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
from exitcodes import EXIT_ERROR  # noqa: E402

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

# Runs one engine command with a fault planted in it: `<action>:<event>` acts on the append of that
# ledger event, the other names end the process inside the installation.
#   dies-before / dies-after      the process ends, with no clean-up, before or after the append
#   raises-before                 the append fails before its line, as a full disk does
#   anchor-fails                  the line is written and its anchor is not, as a full disk does
#   anchor-interrupted            the same, by an interruption (Ctrl-C) instead of an error
#   rename-fails                  the line and the anchor are written; the receipt cannot take its name
#   rename-interrupted            the same, by an interruption instead of an error
FAULTY_RUN = """
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import session_learning as engine

fault = sys.argv[2]
action, _, event = fault.partition(":")
real_append = engine.ledger.append
real_anchor = engine.ledger._write_anchor
real_replace = os.replace
state = {"appending": False, "rename": False}


def append(path, body):
    hit = body.get("event") == event and Path(path) == engine.paths.ledger_path()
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
