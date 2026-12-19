"""A proposal step that stopped half-way is finished or discarded by the next command.

Two states used to stop the queue for good, with no command to repair them (audit of 2026-12-16):
the event reached the ledger and the proposal file never did, and the ledger held one sound record
more than its anchor. Every test here stops a real command at a chosen point, the way a killed
process or a full disk does, and then runs the next command.
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

ENGINE = KIT_ROOT / "engine"
sys.path.insert(0, str(ENGINE))
import ledger  # noqa: E402
from exitcodes import EXIT_REFUSED  # noqa: E402

PROPOSE = ("--propose", "--suggestion-only", "--kind", "improve", "--skill", "skill-stocktake",
           "--title", "Tighten the stocktake", "--text", "Root cause and the exact change.")

# Runs one engine command with a fault planted in it. The first three end the process, with no
# clean-up, at the chosen point of a write. The last one is a state folder that takes no writer,
# as a read-only copy does, and lets the command run to its end.
FAULTY_RUN = """
import os
import sys

sys.path.insert(0, sys.argv[1])
import session_learning as engine

real_append = engine.ledger.append


def dies(*_args):
    os._exit(70)


def append_then_die(path, body):
    real_append(path, body)
    os._exit(70)


real_lock = engine.kit_io.exclusive_lock


def no_writers(lock_path, *, read_only=False):
    if not read_only:
        raise PermissionError(13, "the state cannot be written", str(lock_path))
    return real_lock(lock_path, read_only=True)


fault = sys.argv[2]
if fault == "the-state-cannot-be-written":
    engine.kit_io.exclusive_lock = no_writers
elif fault == "before-the-ledger":
    engine.ledger.append = dies
elif fault == "before-the-anchor":
    engine.ledger._write_anchor = dies
elif fault == "after-the-ledger":
    engine.ledger.append = append_then_die
else:
    raise SystemExit("unknown fault %r" % fault)
sys.exit(engine.main(sys.argv[3:]))
"""


def decision(slug: str, verdict: str) -> tuple:
    return ("--decide", slug, "--decision", verdict, "--by", "Ana Reviewer", "--reason", "Reviewed and agreed.")


class Reanchor(unittest.TestCase):
    """engine/ledger.py: the anchor is brought up to a line an append left without one, and only then."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="skill-forge-reanchor-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ledger.jsonl"
        self.anchor = ledger.anchor_path(self.path)

    def fill(self, n: int) -> None:
        for i in range(n):
            ledger.append(self.path, {"event": "e%d" % i, "slug": "s"})

    def one_behind(self, n: int = 3) -> None:
        """n records, the anchor holding n - 1: what an append leaves when it stops after its line."""
        self.fill(n - 1)
        stale = self.anchor.read_bytes()
        ledger.append(self.path, {"event": "e%d" % (n - 1), "slug": "s"})
        self.anchor.write_bytes(stale)

    def test_the_anchor_is_brought_up_to_the_line_an_append_left_without_one(self):
        self.one_behind(3)
        self.assertNotEqual(ledger.verify(self.path), [])
        self.assertTrue(ledger.has_unanchored_tail(self.path))
        self.assertTrue(ledger.reanchor(self.path))
        self.assertEqual(ledger.verify(self.path), [])
        last = json.loads(self.path.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(json.loads(self.anchor.read_text(encoding="utf-8")), {"count": 3, "head_hash": last["hash"]})
        self.assertFalse(ledger.has_unanchored_tail(self.path))
        self.assertFalse(ledger.reanchor(self.path), "nothing is left to anchor")

    def test_a_sound_ledger_is_left_untouched(self):
        self.fill(3)
        before = self.anchor.read_bytes()
        self.assertFalse(ledger.has_unanchored_tail(self.path))
        self.assertFalse(ledger.reanchor(self.path))
        self.assertEqual(self.anchor.read_bytes(), before)
        self.assertFalse(ledger.reanchor(self.path.with_name("never-written.jsonl")))
        self.assertFalse(self.path.with_name("never-written.jsonl.lock").exists(), "a reading created a file")

    def test_a_cut_or_edited_tail_is_never_anchored(self):
        def damaged(label: str, damage) -> None:
            with self.subTest(label):
                with tempfile.TemporaryDirectory(prefix="skill-forge-reanchor-") as tmp:
                    self.path = Path(tmp) / "ledger.jsonl"
                    self.anchor = ledger.anchor_path(self.path)
                    damage()
                    anchor_before = self.anchor.read_bytes() if self.anchor.exists() else None
                    problems = ledger.verify(self.path)
                    self.assertNotEqual(problems, [])
                    self.assertFalse(ledger.has_unanchored_tail(self.path))
                    self.assertFalse(ledger.reanchor(self.path))
                    self.assertEqual(self.anchor.read_bytes() if self.anchor.exists() else None, anchor_before)
                    self.assertEqual(ledger.verify(self.path), problems)

        def lines() -> list:
            return self.path.read_text(encoding="utf-8").splitlines()

        def cut_tail():
            self.fill(3)
            self.path.write_text("\n".join(lines()[:2]) + "\n", encoding="utf-8")

        def two_behind():
            self.fill(1)
            stale = self.anchor.read_bytes()
            self.fill(2)
            self.anchor.write_bytes(stale)

        def edited_last_line():
            self.one_behind(3)
            kept = lines()
            self.path.write_text("\n".join(kept[:2] + [kept[2].replace('"e2"', '"forged"')]) + "\n", encoding="utf-8")

        def no_anchor(records: int):
            self.fill(records)
            self.anchor.unlink()

        damaged("a cut tail", cut_tail)
        damaged("an anchor two records behind", two_behind)
        damaged("an edited last line", edited_last_line)
        damaged("three records and no anchor", lambda: no_anchor(3))
        # The first record of all is the one case this does not reach: with no anchor at all,
        # nothing says the ledger ever had more than one record.
        damaged("a first record and no anchor", lambda: no_anchor(1))

    def test_an_append_anchors_the_line_it_found_before_it_writes_its_own(self):
        # Otherwise two appends that both fail at the anchor leave it two records behind, a gap
        # nothing closes.
        self.one_behind(3)
        before = self.path.read_bytes()
        with mock.patch.object(ledger.kit_io, "atomic_write_text", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                ledger.append(self.path, {"event": "late", "slug": "s"})
        self.assertEqual(self.path.read_bytes(), before, "a line was written past an anchor that could not follow")
        ledger.append(self.path, {"event": "e3", "slug": "s"})
        self.assertEqual(ledger.verify(self.path), [])
        self.assertEqual([b["event"] for b in ledger.read_bodies(self.path)], ["e0", "e1", "e2", "e3"])


class InterruptedWrites(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.state = self.data / "state"
        self.ledger_file = self.state / "ledger.jsonl"
        self.proposals = self.state / "proposals"

    def cli(self, *args: str) -> subprocess.CompletedProcess:
        return self.run_py("session_learning.py", *args)

    def propose(self) -> str:
        res = self.cli(*PROPOSE)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout.split("proposal saved: ", 1)[1].split(" ", 1)[0]

    def install_skill(self) -> tuple:
        """A skill in a disposable store, marked so that one use suggests a test for it, and the
        arguments that hand over the case an agent wrote for that test."""
        store = self.home / "store"
        doc = store / "oficina" / "SKILL.md"
        (doc.parent / "scripts").mkdir(parents=True)
        doc.write_text("---\nname: oficina\ndescription: Reserve or release workshop seats for an order.\n---\n"
                       "Count distinct confirmations with scripts/seats.py.\n", encoding="utf-8")
        (doc.parent / "scripts" / "seats.py").write_text("def seats(ids): return len(set(ids))\n", encoding="utf-8")
        case = self.home / "case.py"
        case.write_text("def check(document, module):\n"
                        "    return hasattr(module, 'seats') and module.seats(['A', 'A', 'B']) == 2\n",
                        encoding="utf-8")
        self.env.update(SKILLFORGE_STORE=str(store), SKILLFORGE_HIGH_IMPACT="oficina")
        return "--case-from", str(case), "--test-script", "scripts/seats.py"

    def suggestion(self) -> tuple:
        """A pending test suggestion, as a use of the skill leaves it, and the case arguments."""
        case = self.install_skill()
        used = self.cli("--use", "--skill", "oficina", "--json")
        self.assertEqual(used.returncode, 0, used.stderr)
        return json.loads(used.stdout)["test_suggestion"], case

    def run_with(self, fault: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", FAULTY_RUN, str(ENGINE), fault] + list(args),
                              env=self.env, capture_output=True, text=True, check=False)

    def interrupted(self, fault: str, *args: str) -> None:
        res = self.run_with(fault, *args)
        self.assertEqual(res.returncode, 70, "the command was not stopped where the test meant: "
                         + res.stdout + res.stderr)

    def queue(self) -> dict:
        res = self.cli("--pending", "--json")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return json.loads(res.stdout)

    def staged(self) -> list:
        return sorted(p.name for p in self.proposals.glob(".staged-*")) if self.proposals.is_dir() else []

    def saved(self, slug: str) -> dict:
        return json.loads((self.proposals / (slug + ".json")).read_text(encoding="utf-8"))

    def events(self) -> list:
        return [b["event"] for b in ledger.read_bodies(self.ledger_file)]

    def rewind_anchor(self) -> None:
        """Leaves the anchor one record behind the ledger, as an append does when it stops after its line."""
        lines = self.ledger_file.read_text(encoding="utf-8").splitlines()
        ledger.anchor_path(self.ledger_file).write_text(
            json.dumps({"count": len(lines) - 1, "head_hash": json.loads(lines[-2])["hash"]}) + "\n",
            encoding="utf-8")
        self.assertNotEqual(ledger.verify(self.ledger_file), [])

    # The event is in the ledger and the file is not: the step happened, so it is finished.

    def test_a_proposal_whose_file_never_arrived_is_finished_by_the_next_command(self):
        self.interrupted("after-the-ledger", *PROPOSE)
        self.assertEqual(self.events(), ["created"])
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"]), (1, 1))
        slug = queue["items"][0]["slug"]
        self.assertEqual(self.saved(slug)["status"], "pending")
        self.assertEqual(self.staged(), [])
        checked = self.cli("--verify-chain")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertEqual(self.decide(slug, "rejected").returncode, 0)

    def test_a_decision_whose_file_never_arrived_is_finished_by_the_next_command(self):
        slug = self.propose()
        self.interrupted("after-the-ledger", *decision(slug, "rejected"))
        self.assertEqual(self.events(), ["created", "rejected"])
        # The next command is one that writes: it settles what it found before its own step.
        second = self.propose()
        saved = self.saved(slug)
        self.assertEqual((saved["status"], saved.get("decided_by")), ("rejected", "Ana Reviewer"),
                         "the decision is in the ledger and never reached the file")
        self.assertEqual(saved["history"][-1]["event"], "rejected")
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"], queue["rejected"]), (2, 1, 1))
        self.assertEqual(queue["items"][0]["slug"], second)
        self.assertEqual(self.staged(), [])

    def test_an_application_mark_whose_file_never_arrived_is_finished_by_the_next_command(self):
        slug = self.propose()
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        self.log_change(slug)
        self.interrupted("after-the-ledger", "--applied", slug, "--reason", "done by hand")
        checked = self.cli("--verify-chain")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("3 events", checked.stdout)
        saved = self.saved(slug)
        self.assertEqual((saved["applied"], saved["applied_note"]), (True, "done by hand"))
        self.assertEqual(self.staged(), [])

    def test_a_prepared_test_whose_file_never_arrived_is_finished_by_the_next_command(self):
        slug, case = self.suggestion()
        self.interrupted("after-the-ledger", "--prepare-test", slug, *case)
        self.assertEqual(self.events(), ["created", "test_prepared"])
        self.assertEqual(self.staged(), [".staged-%s.json" % slug])
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"]), (1, 1))
        saved = self.saved(slug)
        self.assertIn("change", saved, "the case is in the ledger and never reached the file")
        self.assertEqual(saved["history"][-1]["event"], "test_prepared")
        self.assertEqual(self.staged(), [])
        checked = self.cli("--verify-chain")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_a_line_without_its_anchor_and_its_file_are_finished_together(self):
        first = self.propose()
        self.interrupted("before-the-anchor", *PROPOSE)
        self.assertNotEqual(ledger.verify(self.ledger_file), [])
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"]), (2, 2))
        self.assertEqual(sorted(item["slug"] for item in queue["items"]), [first, first + "-2"])
        self.assertEqual(ledger.verify(self.ledger_file), [])
        self.assertEqual(self.staged(), [])

    # The event never reached the ledger: the step did not happen, so what it staged is dropped.

    def test_a_step_that_never_reached_the_ledger_is_discarded(self):
        slug = self.propose()
        self.interrupted("before-the-ledger", *decision(slug, "accepted"))
        self.assertEqual(self.saved(slug)["status"], "pending", "the file changed before the ledger did")
        self.assertEqual(self.staged(), [".staged-%s.json" % slug],
                         "a step waits under a staged name until its event is in the ledger")
        # The next command drops the decision that never happened, then leaves its own step behind.
        self.interrupted("before-the-ledger", *PROPOSE)
        self.assertEqual(self.staged(), [".staged-%s-2.json" % slug])
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"], queue["accepted"]), (1, 1, 0))
        self.assertEqual(self.staged(), [])
        self.assertEqual(self.events(), ["created"])
        self.assertEqual(sorted(p.name for p in self.proposals.iterdir()), [slug + ".json"])

    def test_a_prepared_test_that_never_reached_the_ledger_is_discarded(self):
        slug, case = self.suggestion()
        before = self.saved(slug)
        self.interrupted("before-the-ledger", "--prepare-test", slug, *case)
        self.assertEqual(self.saved(slug), before, "the file took the case before the ledger did")
        self.assertEqual(self.staged(), [".staged-%s.json" % slug])
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"]), (1, 1))
        self.assertEqual(self.staged(), [])
        self.assertEqual(self.events(), ["created"])
        # The step never happened, so it can still be taken.
        again = self.cli("--prepare-test", slug, *case)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(self.events(), ["created", "test_prepared"])
        self.assertIn("change", self.saved(slug))

    def test_a_use_that_suggests_a_test_settles_what_it_finds_first(self):
        self.interrupted("after-the-ledger", *PROPOSE)
        self.assertEqual(len(self.staged()), 1)
        self.install_skill()
        used = self.cli("--use", "--skill", "oficina", "--json")
        self.assertEqual(used.returncode, 0, used.stderr)
        self.assertEqual(self.staged(), [], "the use left the interrupted step where it found it")
        self.assertIn("test_suggestion", json.loads(used.stdout),
                      "an interrupted proposal kept the use from suggesting a test")
        self.assertEqual(self.events(), ["created", "created"])
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"]), (2, 2))

    def test_the_readers_settle_what_they_find_too(self):
        slug = self.propose()
        for reader in (("--show", slug), ("--verify-chain",)):
            with self.subTest(reader[0]):
                self.interrupted("after-the-ledger", *PROPOSE)
                self.assertEqual(len(self.staged()), 1)
                res = self.cli(*reader)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertEqual(self.staged(), [])

    # A staged file is never a way around the ledger.

    def test_a_staged_file_the_ledger_never_recorded_is_never_promoted(self):
        slug = self.propose()
        forged = dict(self.saved(slug), status="accepted", decided_by="Ana Reviewer",
                      decision_reason="Never reviewed by anyone.")
        (self.proposals / (".staged-%s.json" % slug)).write_text(json.dumps(forged), encoding="utf-8")
        invented = dict(self.saved(slug), slug="2026-12-17-improve-invented", title="Invented")
        (self.proposals / ".staged-2026-12-17-improve-invented.json").write_text(json.dumps(invented), encoding="utf-8")
        (self.proposals / ".staged-not-a-proposal.json").write_text("{ half a file", encoding="utf-8")
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"], queue["accepted"]), (1, 1, 0))
        self.assertEqual(self.saved(slug)["status"], "pending")
        self.assertEqual(sorted(p.name for p in self.proposals.iterdir()), [slug + ".json"])

    def test_a_staged_file_cannot_take_the_name_of_another_proposal(self):
        # Two proposals with the same words are the same thing to the ledger except for their name.
        first = self.propose()
        second = self.propose()
        self.assertEqual(second, first + "-2")
        twin = (self.proposals / (second + ".json")).read_bytes()
        (self.proposals / (".staged-%s.json" % first)).write_bytes(twin)
        queue = self.queue()
        self.assertEqual((queue["total"], queue["pending"]), (2, 2))
        self.assertEqual(self.saved(first)["slug"], first)
        self.assertEqual(self.staged(), [])

    def test_a_damaged_ledger_settles_nothing(self):
        slug = self.propose()
        self.interrupted("after-the-ledger", *decision(slug, "rejected"))
        staged = self.staged()
        self.assertEqual(len(staged), 1)
        lines = self.ledger_file.read_text(encoding="utf-8").splitlines()
        self.ledger_file.write_text("\n".join([lines[0].replace("Tighten", "Loosen"), lines[1]]) + "\n",
                                    encoding="utf-8")
        for command in (("--pending",), PROPOSE):
            res = self.cli(*command)
            self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
            self.assertIn("damaged", res.stderr)
        self.assertEqual(self.staged(), staged, "the evidence of the interrupted step was removed")
        self.assertEqual(self.saved(slug)["status"], "pending")

    def test_a_state_that_cannot_be_written_is_reported_and_left_alone(self):
        self.propose()
        self.propose()
        self.rewind_anchor()
        anchor = ledger.anchor_path(self.ledger_file)
        before = anchor.read_bytes()
        res = self.run_with("the-state-cannot-be-written", "--pending")
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertIn("did not finish", res.stderr)
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(anchor.read_bytes(), before)

    # The anchor is one record behind: every command of the queue brings it up, whichever runs first.

    def test_every_queue_command_brings_a_late_anchor_up_before_its_own_work(self):
        open_one = self.propose()
        accepted = self.propose()
        self.assertEqual(self.decide(accepted, "accepted").returncode, 0)
        self.log_change(accepted)
        used = self.cli("--use", "--skill", "skill-stocktake", "--json")
        self.assertEqual(used.returncode, 0, used.stderr)
        task = json.loads(used.stdout)["task"]
        commands = (
            ("--pending", ("--pending",), 0, ""),
            ("--show", ("--show", open_one), 0, ""),
            ("--verify-chain", ("--verify-chain",), 0, ""),
            ("--receipt", ("--receipt", accepted), 0, "History verified"),
            ("--reviewed", ("--reviewed", "--task", task, "--skill", "skill-stocktake", "--proposal", open_one,
                            "--reason", "Compared the steps with the result of this task."), 0, ""),
            ("--retry", ("--retry", accepted), EXIT_REFUSED, "Expected an accepted, unapplied edit"),
            ("--resume", ("--resume",), 0, ""),
            ("--applied", ("--applied", accepted, "--reason", "done"), 0, ""),
            ("--decide", decision(open_one, "rejected"), 0, ""),
            # In a terminal and for a proposal nobody made: this command must never reach the point
            # where it opens the review window, whatever a broken engine left in the queue.
            ("--review", ("--review", "2026-12-17-improve-nobody-proposed-this", "--terminal"), EXIT_REFUSED,
             "Choose each full pending ID once"),
            ("--propose", PROPOSE, 0, ""),
        )
        for name, argv, expected, says in commands:
            with self.subTest(name):
                self.rewind_anchor()
                res = self.cli(*argv)
                output = res.stdout + res.stderr
                self.assertNotIn("damaged", output)
                self.assertNotIn("intact", output)
                self.assertEqual(res.returncode, expected, output)
                self.assertIn(says, output)
                self.assertEqual(ledger.verify(self.ledger_file), [], "%s left the anchor behind" % name)


    def test_preparing_a_test_brings_a_late_anchor_up_before_its_own_work(self):
        # Apart from the table above: this command needs a store of its own.
        slug, case = self.suggestion()
        self.propose()
        self.rewind_anchor()
        res = self.cli("--prepare-test", slug, *case)
        output = res.stdout + res.stderr
        self.assertNotIn("damaged", output)
        self.assertEqual(res.returncode, 0, output)
        self.assertEqual(ledger.verify(self.ledger_file), [], "--prepare-test left the anchor behind")
        self.assertEqual(self.events(), ["created", "created", "test_prepared"])


class OneWayIn(unittest.TestCase):
    """A command that changes the queue enters through the lock that settles interrupted writes first."""

    def test_the_plain_state_lock_is_taken_only_where_the_queue_is_not_touched(self):
        tree = ast.parse((ENGINE / "session_learning.py").read_text(encoding="utf-8"))
        plain = set()

        def visit(node: ast.AST, owner: str) -> None:
            for child in ast.iter_child_nodes(node):
                inner = owner
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    inner = child.name if not owner else "%s.%s" % (owner, child.name)
                if (isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
                        and child.func.id == "_state_lock" and not child.keywords):
                    plain.add(owner)
                visit(child, inner)

        visit(tree, "")
        # Telemetry, the review journal and the purge write no proposal and no ledger line, and
        # a use that goes on to suggest a test settles inside _suggest_test_locked before it does.
        # _queue_lock is the one place that wraps the plain lock for everything else.
        self.assertEqual(sorted(plain), ["_append_jsonl", "_note_use", "_queue_lock", "cmd_purge_prompts",
                                         "cmd_reviews"])


if __name__ == "__main__":
    unittest.main()
