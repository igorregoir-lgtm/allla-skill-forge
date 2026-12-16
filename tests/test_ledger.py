"""The proposal ledger: a hash chain with a tail anchor, and the proposal files checked against it (RF-29)."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import ledger  # noqa: E402
from exitcodes import EXIT_ERROR, EXIT_REFUSED  # noqa: E402


class LedgerChain(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="skill-forge-ledger-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ledger.jsonl"

    def fill(self, n: int = 3) -> None:
        for i in range(n):
            ledger.append(self.path, {"event": "e%d" % i, "slug": "s"})

    def lines(self) -> list:
        return self.path.read_text(encoding="utf-8").splitlines()

    def test_an_intact_chain_verifies_and_links_from_zeros(self):
        self.fill()
        self.assertEqual(ledger.verify(self.path), [])
        first = json.loads(self.lines()[0])
        self.assertEqual((first["seq"], first["prev_hash"]), (0, "0" * 64))
        self.assertEqual([b["event"] for b in ledger.read_bodies(self.path)], ["e0", "e1", "e2"])
        anchor = json.loads(ledger.anchor_path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(anchor, {"count": 3, "head_hash": json.loads(self.lines()[-1])["hash"]})

    def test_an_edited_record_in_the_middle_is_named(self):
        self.fill()
        lines = self.lines()
        lines[1] = lines[1].replace('"e1"', '"forged"')
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        problems = ledger.verify(self.path)
        self.assertEqual(len(problems), 1)
        self.assertIn("line 2", problems[0])

    def test_a_record_rehashed_after_an_edit_breaks_the_next_link(self):
        # A careful forger recomputes the edited record's own hash: the record after it still
        # points at the old one.
        self.fill()
        lines = self.lines()
        rec = json.loads(lines[1])
        rec["body"]["event"] = "forged"
        rec["hash"] = ledger.record_hash(rec["v"], rec["seq"], rec["prev_hash"], rec["body"])
        lines[1] = ledger.canon(rec).decode("utf-8")
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        problems = ledger.verify(self.path)
        self.assertEqual(len(problems), 1)
        self.assertIn("line 3", problems[0])
        self.assertIn("does not link", problems[0])

    def test_a_cut_tail_is_caught_by_the_anchor(self):
        self.fill()
        self.path.write_text("\n".join(self.lines()[:2]) + "\n", encoding="utf-8")
        problems = ledger.verify(self.path)
        self.assertTrue(problems and "anchor records 3" in problems[0], problems)

    def test_records_without_an_anchor_are_a_problem(self):
        self.fill()
        ledger.anchor_path(self.path).unlink()
        self.assertEqual(ledger.verify(self.path), ["3 records and no anchor"])

    def test_a_deleted_ledger_with_its_anchor_left_is_a_problem(self):
        self.fill()
        self.path.unlink()
        self.assertIn("missing", ledger.verify(self.path)[0])

    def test_an_unreadable_line_fails_and_is_never_skipped(self):
        self.fill()
        lines = self.lines()
        self.path.write_text("\n".join([lines[0], "not json at all", lines[1], lines[2]]) + "\n", encoding="utf-8")
        self.assertIn("line 2", ledger.verify(self.path)[0])

    def test_a_record_with_a_duplicated_key_is_refused(self):
        self.fill(1)
        rec = json.loads(self.lines()[0])
        doubled = '{"v":1,"seq":0,"prev_hash":"%s","body":{"event":"x"},"body":%s,"hash":"%s"}' % (
            rec["prev_hash"], json.dumps(rec["body"]), rec["hash"])
        self.path.write_text(doubled + "\n", encoding="utf-8")
        self.assertIn("duplicate key", ledger.verify(self.path)[0])

    def test_a_last_line_without_a_line_break_is_cut(self):
        self.fill(2)
        text = self.path.read_text(encoding="utf-8")
        self.path.write_text(text[:-1], encoding="utf-8")
        self.assertIn("cut", ledger.verify(self.path)[0])
        with self.assertRaises(ledger.LedgerError):
            ledger.append(self.path, {"event": "late"})

    def test_append_refuses_to_cover_a_cut_tail(self):
        self.fill()
        self.path.write_text("\n".join(self.lines()[:2]) + "\n", encoding="utf-8")
        before = self.path.read_bytes()
        with self.assertRaises(ledger.LedgerError):
            ledger.append(self.path, {"event": "covers the cut"})
        self.assertEqual(self.path.read_bytes(), before)

    def test_append_finishes_an_append_that_stopped_before_its_anchor(self):
        self.fill(2)
        stale_anchor = ledger.anchor_path(self.path).read_bytes()
        ledger.append(self.path, {"event": "e2"})
        ledger.anchor_path(self.path).write_bytes(stale_anchor)
        self.assertNotEqual(ledger.verify(self.path), [], "an unfinished append must show until it is finished")
        ledger.append(self.path, {"event": "e3"})
        self.assertEqual(ledger.verify(self.path), [])
        self.assertEqual([b["event"] for b in ledger.read_bodies(self.path)], ["e0", "e1", "e2", "e3"])

    def test_a_value_json_cannot_hold_is_refused_before_writing(self):
        with self.assertRaises(ValueError):
            ledger.append(self.path, {"event": "x", "amount": float("nan")})
        self.assertFalse(self.path.exists())

    def test_canon_is_one_byte_sequence_per_value(self):
        self.assertEqual(ledger.canon({"b": 1, "a": "é"}), '{"a":"é","b":1}'.encode("utf-8"))


class ProposalLedger(KitEnvCase):
    def propose(self, title: str = "Tighten the stocktake") -> str:
        res = self.run_py(
            "session_learning.py", "--propose", "--suggestion-only", "--kind", "improve", "--skill", "skill-stocktake",
            "--title", title, "--text", "Root cause and the exact change.",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout.split("proposal saved: ", 1)[1].split(" ", 1)[0]

    @property
    def ledger_path(self) -> Path:
        return self.data / "state" / "ledger.jsonl"

    def proposal_file(self, slug: str) -> Path:
        return self.data / "state" / "proposals" / (slug + ".json")

    def events(self) -> list:
        return [(b["event"], b["slug"]) for b in ledger.read_bodies(self.ledger_path)]

    def edit(self, slug: str, **fields) -> None:
        path = self.proposal_file(slug)
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(fields)
        path.write_text(json.dumps(data), encoding="utf-8")

    def verify_chain(self):
        return self.run_py("session_learning.py", "--verify-chain")

    def test_each_step_of_a_proposal_is_one_ledger_event(self):
        slug = self.propose()
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        self.log_change(slug)
        applied = self.run_py("session_learning.py", "--applied", slug, "--reason", "done")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(self.events(), [("created", slug), ("accepted", slug), ("applied", slug)])
        res = self.verify_chain()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("3 events", res.stdout)

    def test_a_status_edited_by_hand_cannot_reach_applied(self):
        slug = self.propose()
        self.edit(slug, status="accepted", decided_by="Ana Reviewer")
        self.log_change(slug)
        res = self.run_py("session_learning.py", "--applied", slug, "--reason", "skips the gate")
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertIn("differs from the ledger", res.stderr)
        self.assertFalse(json.loads(self.proposal_file(slug).read_text(encoding="utf-8"))["applied"])
        checked = self.verify_chain()
        self.assertEqual(checked.returncode, EXIT_REFUSED)
        self.assertIn(slug, checked.stdout)
        self.assertIn("status", checked.stdout)

    def test_a_text_edited_after_the_decision_is_caught(self):
        slug = self.propose()
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        self.edit(slug, text="A different change than the one accepted.")
        checked = self.verify_chain()
        self.assertEqual(checked.returncode, EXIT_REFUSED, checked.stdout)
        self.assertIn("text", checked.stdout)

    def test_a_proposal_file_added_after_the_ledger_started_is_not_decidable(self):
        slug = self.propose()
        forged = json.loads(self.proposal_file(slug).read_text(encoding="utf-8"))
        forged.update(slug="2026-12-15-improve-forged", title="Forged")
        self.proposal_file("2026-12-15-improve-forged").write_text(json.dumps(forged), encoding="utf-8")
        res = self.decide("2026-12-15-improve-forged", "accepted")
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertIn("not in the ledger", res.stderr)
        self.assertIn("not in the ledger", self.verify_chain().stdout)

    def test_proposals_made_before_the_ledger_are_adopted_when_it_starts(self):
        pdir = self.data / "state" / "proposals"
        pdir.mkdir(parents=True)
        old = {
            "slug": "2026-11-01-improve-old", "created_at": "2026-11-01T10:00:00Z", "kind": "improve",
            "skill": "skill-end", "title": "Old one", "text": "Written by 1.3.0.", "status": "pending",
            "applied": False, "history": [{"ts": "2026-11-01T10:00:00Z", "event": "created"}],
        }
        (pdir / "2026-11-01-improve-old.json").write_text(json.dumps(old), encoding="utf-8")
        new_slug = self.propose()
        self.assertEqual(self.events(), [("adopted", "2026-11-01-improve-old"), ("created", new_slug)])
        self.assertEqual(self.decide("2026-11-01-improve-old", "rejected", "No longer needed.").returncode, 0)
        self.assertEqual(self.verify_chain().returncode, 0)

    def test_applied_needs_the_slug_in_the_skill_log(self):
        slug = self.propose()
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        missing_log = self.run_py("session_learning.py", "--applied", slug, "--reason", "done")
        self.assertEqual(missing_log.returncode, EXIT_ERROR, missing_log.stderr)
        self.log_change("some-other-proposal")
        unlogged = self.run_py("session_learning.py", "--applied", slug, "--reason", "done")
        self.assertEqual(unlogged.returncode, EXIT_REFUSED, unlogged.stderr)
        self.assertIn("SKILL-LOG.md", unlogged.stderr)
        self.assertFalse(json.loads(self.proposal_file(slug).read_text(encoding="utf-8"))["applied"])
        self.log_change(slug)
        self.assertEqual(self.run_py("session_learning.py", "--applied", slug, "--reason", "done").returncode, 0)

    def test_a_slug_that_only_prefixes_a_logged_one_is_not_logged(self):
        first = self.propose("Same title")
        second = self.propose("Same title")
        self.assertEqual(second, first + "-2")
        self.assertEqual(self.decide(first, "accepted").returncode, 0)
        self.log_change(second)
        res = self.run_py("session_learning.py", "--applied", first, "--reason", "done")
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stderr)

    def test_a_log_row_removed_after_applying_is_reported(self):
        slug = self.propose()
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        self.log_change(slug)
        self.assertEqual(self.run_py("session_learning.py", "--applied", slug, "--reason", "done").returncode, 0)
        log = self.data / "SKILL-LOG.md"
        log.write_text(log.read_text(encoding="utf-8").replace(slug, "something else"), encoding="utf-8")
        checked = self.verify_chain()
        self.assertEqual(checked.returncode, EXIT_REFUSED)
        self.assertIn("SKILL-LOG.md", checked.stdout)

    def test_a_damaged_ledger_stops_every_decision(self):
        slug = self.propose()
        lines = self.ledger_path.read_text(encoding="utf-8").splitlines()
        self.ledger_path.write_text(lines[0].replace("Tighten", "Loosen") + "\n", encoding="utf-8")
        res = self.decide(slug, "accepted")
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertEqual(json.loads(self.proposal_file(slug).read_text(encoding="utf-8"))["status"], "pending")
        refused = self.run_py("session_learning.py", "--propose", "--title", "More", "--text", "Another change.")
        self.assertEqual(refused.returncode, EXIT_REFUSED, refused.stdout + refused.stderr)
        self.assertIn("ledger", refused.stderr)

    def test_nothing_to_verify_is_missing_data(self):
        res = self.verify_chain()
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertIn("nothing to verify", res.stdout + res.stderr)

    def test_doctor_reports_the_ledger_only_when_it_checks_this_machine(self):
        slug = self.propose()
        self.edit(slug, status="accepted")
        store = self.home / "store"
        shutil.copytree(KIT_ROOT / "skills", store)
        full = self.run_py("skills_doctor.py", "--store", str(store))
        self.assertEqual(full.returncode, EXIT_REFUSED, full.stdout)
        self.assertIn("[ERROR] ledger:", full.stdout)
        tree_only = self.run_py("skills_doctor.py", "--store", str(store), "--no-globals")
        self.assertEqual(tree_only.returncode, 0, tree_only.stdout)
        self.assertNotIn("ledger", tree_only.stdout)


if __name__ == "__main__":
    unittest.main()
