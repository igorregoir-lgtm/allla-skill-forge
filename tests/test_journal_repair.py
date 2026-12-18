"""The review journal finishes an append that stopped before its anchor.

`state/reviews.jsonl` is a chain of its own, with its own anchor. A recorded use of a skill that
wrote its line and stopped before the anchor left every reader of the journal answering "Review
history unavailable": `--reviews`, `--reviewed`, `--use --task` and the review a proposal links.
Only a use that reads nothing first, such as one a hook records, happened to close it.

Every reproduction here stops a real `--use` at its anchor, the way a killed process does, and
then runs the next command.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from kit_env import KIT_ROOT, KitEnvCase

ENGINE = KIT_ROOT / "engine"
sys.path.insert(0, str(ENGINE))
import ledger  # noqa: E402
from exitcodes import EXIT_ERROR  # noqa: E402

SKILL = "skill-stocktake"
SETTLED = "finished an interrupted write: the review journal"
UNAVAILABLE = "Review history unavailable"

# Runs one engine command with a fault planted in it. The first ends the process, with no clean-up,
# after the journal line and before its anchor. The second is a state folder that takes no writer,
# as a read-only copy does, and lets the command run to its end.
FAULTY_RUN = """
import os
import sys

sys.path.insert(0, sys.argv[1])
import session_learning as engine


def dies(*_args):
    os._exit(70)


real_lock = engine.kit_io.exclusive_lock


def no_writers(lock_path, *, read_only=False):
    if not read_only:
        raise PermissionError(13, "the state cannot be written", str(lock_path))
    return real_lock(lock_path, read_only=True)


fault = sys.argv[2]
if fault == "before-the-anchor":
    engine.ledger._write_anchor = dies
elif fault == "the-state-cannot-be-written":
    engine.kit_io.exclusive_lock = no_writers
else:
    raise SystemExit("unknown fault %r" % fault)
sys.exit(engine.main(sys.argv[3:]))
"""


class ReviewJournal(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.journal = self.data / "state" / "reviews.jsonl"
        self.anchor = ledger.anchor_path(self.journal)

    def raw(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(ENGINE / "session_learning.py")] + list(args), env=self.env,
                              capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, timeout=60)

    def cli(self, *args: str) -> subprocess.CompletedProcess:
        res = self.raw(*args)
        self.assertNotIn("Traceback", res.stderr)
        return res

    def run_with(self, fault: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", FAULTY_RUN, str(ENGINE), fault] + list(args), env=self.env,
                              capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, timeout=60)

    def use(self, *args: str) -> str:
        res = self.cli("--use", "--skill", SKILL, "--json", *args)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return json.loads(res.stdout)["task"]

    def a_use_that_stopped_before_its_anchor(self) -> str:
        """One use recorded whole, then a second one of the same task killed between its line and
        its anchor. Returns the task."""
        task = self.use()
        res = self.run_with("before-the-anchor", "--use", "--skill", SKILL, "--task", task, "--json")
        self.assertEqual(res.returncode, 70, "the command was not stopped where the test meant: "
                         + res.stdout + res.stderr)
        self.assertEqual(self.lines(), 2)
        self.assertNotEqual(ledger.verify(self.journal), [], "the anchor already holds the last line")
        return task

    def lines(self) -> int:
        return len(self.journal.read_text(encoding="utf-8").splitlines())

    def events(self) -> list:
        return [body["event"] for body in ledger.read_bodies(self.journal)]

    # The line is in the journal and its anchor is not: the use was recorded, so it is finished.

    def test_the_report_reads_past_a_use_that_stopped_before_its_anchor(self):
        task = self.a_use_that_stopped_before_its_anchor()
        res = self.cli("--reviews", "--json")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        report = json.loads(res.stdout)
        self.assertEqual((report["status"], report["total"], report["missing"]), ("incomplete", 1, 1))
        self.assertEqual(report["items"][0]["task"], task)
        self.assertIn(SETTLED, res.stderr)
        self.assertEqual(ledger.verify(self.journal), [])
        again = self.cli("--reviews")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertNotIn(SETTLED, again.stderr, "a sound journal was settled a second time")

    def test_the_evidence_panel_reads_past_it_too(self):
        self.a_use_that_stopped_before_its_anchor()
        res = self.cli("--evidence")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(json.loads(res.stdout)["reviews"]["status"], "incomplete")

    def test_an_assessment_is_recorded_past_a_use_that_stopped_before_its_anchor(self):
        task = self.a_use_that_stopped_before_its_anchor()
        res = self.cli("--reviewed", "--task", task, "--skill", SKILL,
                       "--reason", "Compared the steps with the result of this task.")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("Review recorded", res.stdout)
        self.assertEqual(self.events(), ["use", "use", "review"])

    def test_a_later_use_of_the_same_task_is_recorded(self):
        task = self.a_use_that_stopped_before_its_anchor()
        res = self.cli("--use", "--skill", SKILL, "--task", task, "--json")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(json.loads(res.stdout)["task"], task)
        self.assertEqual(self.events(), ["use", "use", "use"])

    def test_a_proposal_links_its_review_past_a_use_that_stopped_before_its_anchor(self):
        task = self.a_use_that_stopped_before_its_anchor()
        res = self.cli("--propose", "--suggestion-only", "--task", task, "--skill", SKILL, "--kind", "improve",
                       "--title", "Tighten the stocktake", "--text", "Root cause and the exact change.")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("review NOT recorded", res.stderr)
        self.assertEqual(self.events(), ["use", "use", "review"])

    # What is damage stays damage: it is reported as before and nothing is written.

    def test_a_damaged_journal_is_still_refused_and_left_alone(self):
        def kept() -> list:
            return self.journal.read_text(encoding="utf-8").splitlines()

        def cut_tail():
            self.journal.write_text("\n".join(kept()[:2]) + "\n", encoding="utf-8")

        def two_behind():
            first = json.loads(kept()[0])
            self.anchor.write_text(json.dumps({"count": 1, "head_hash": first["hash"]}) + "\n", encoding="utf-8")

        def edited_last_line():
            lines = kept()
            before_last = json.loads(lines[1])
            self.anchor.write_text(json.dumps({"count": 2, "head_hash": before_last["hash"]}) + "\n",
                                   encoding="utf-8")
            self.journal.write_text("\n".join(lines[:2] + [lines[2].replace('"declared"', '"forged"')]) + "\n",
                                    encoding="utf-8")

        def no_anchor():
            self.anchor.unlink()

        for label, damage in (("a cut tail", cut_tail), ("an anchor two records behind", two_behind),
                              ("an edited last line", edited_last_line), ("records and no anchor", no_anchor)):
            with self.subTest(label):
                shutil.rmtree(self.data / "state", ignore_errors=True)
                task = self.use()
                self.use("--task", task)
                self.use("--task", task)
                damage()
                journal = self.journal.read_bytes()
                anchor = self.anchor.read_bytes() if self.anchor.exists() else None
                for command in (("--reviews",), ("--reviewed", "--task", task, "--skill", SKILL,
                                                 "--reason", "Compared the steps with the result of this task.")):
                    res = self.cli(*command)
                    self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
                    self.assertIn(UNAVAILABLE, res.stderr)
                    self.assertNotIn(SETTLED, res.stderr)
                self.assertEqual(self.journal.read_bytes(), journal)
                self.assertEqual(self.anchor.read_bytes() if self.anchor.exists() else None, anchor)

    def test_a_state_that_cannot_be_written_is_reported_and_left_alone(self):
        self.a_use_that_stopped_before_its_anchor()
        before = self.anchor.read_bytes()
        res = self.run_with("the-state-cannot-be-written", "--reviews")
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertIn(UNAVAILABLE, res.stderr)
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(self.anchor.read_bytes(), before)

    def test_a_linked_anchor_is_never_written_through(self):
        # Every writer of the journal refuses linked files. The repair is a writer.
        self.a_use_that_stopped_before_its_anchor()
        elsewhere = Path(self.tmp.name) / "elsewhere.json"
        self.anchor.replace(elsewhere)
        try:
            self.anchor.symlink_to(elsewhere)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        before = elsewhere.read_bytes()
        res = self.cli("--reviews")
        self.assertTrue(self.anchor.is_symlink(), "the repair replaced a linked anchor")
        self.assertEqual(elsewhere.read_bytes(), before)
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertIn(UNAVAILABLE, res.stderr)
        # The proposal queue is another matter: a journal it cannot repair never stops it.
        queue = self.raw("--pending", "--json")
        self.assertEqual(queue.returncode, 0, queue.stdout + queue.stderr)
        self.assertTrue(self.anchor.is_symlink())
        self.assertEqual(elsewhere.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
