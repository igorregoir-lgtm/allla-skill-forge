"""Replay the public proposal and decision path against a disposable shared store."""
import json
import os
import unittest
from unittest import mock

import test_append_chain as chain
import test_auto_apply as auto
from kit_env import KitEnvCase


ORIGINAL = chain.BODY + "## Intake\nCheck the order.\n\n## Export\nPublish it.\n"
FIRST = ORIGINAL.replace("Check the order.", "Check the order number.")
SECOND = ORIGINAL.replace("Publish it.", "Publish the total.")
BOTH = FIRST.replace("Publish it.", "Publish the total.")


class Continuity(KitEnvCase):
    engine = chain.AppendChain.engine
    decide = chain.AppendChain.decide
    propose = chain.AppendChain.propose

    def setUp(self):
        super().setUp()
        self.store = self.home / "Store"
        self.skill = chain.AppendChain.add_skill(self.store, "orders", ORIGINAL)
        self.log = self.data / "SKILL-LOG.md"
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_LOG=str(self.log))

    def change(self, text, *args):
        spec = self.home / "change.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": text}}), encoding="utf-8")
        return self.propose("Revise order processing.", "--change-from", str(spec), *args)

    def installed(self, slug):
        code, result = self.decide(slug)
        self.assertEqual(code, 0, self.said)
        self.assertTrue(result["applied"])
        self.assertEqual(result["integrity"]["status"], "passed")
        return result["application"]

    def blocked(self, slug):
        before = self.skill.read_bytes(), self.log.read_bytes()
        code, result = self.decide(slug)
        self.assertNotEqual(code, 0)
        self.assertEqual(result["status"], "accepted")
        self.assertFalse(result["applied"])
        self.assertEqual((self.skill.read_bytes(), self.log.read_bytes()), before)

    def test_independent_body_edits_land_once_and_keep_both_votes(self):
        a, b, c = self.change(FIRST), self.change(SECOND), self.propose("Confirm the final count.")
        self.installed(a)
        second = self.installed(b)
        self.assertEqual(second["resolution"], "consolidated")
        self.assertEqual(second["integrated_with"], [a])
        self.assertEqual(second["preserved"][a], {"candidate": "passed", "installed": "passed"})
        self.assertEqual(self.skill.read_bytes(), BOTH.encode())
        third = self.installed(c)
        self.assertEqual(third["integrated_with"], [a, b])
        self.assertEqual(self.skill.read_bytes(), (BOTH + "\nConfirm the final count.\n").encode())
        self.assertEqual(self.engine("--verify-chain").returncode, 0)

    def test_identical_edit_is_covered_without_rewriting_the_document(self):
        a, b, c = self.change(FIRST), self.change(FIRST), self.change(SECOND)
        self.installed(a)
        stamp = self.skill.stat().st_mtime_ns
        duplicate = self.installed(b)
        self.assertEqual(duplicate["resolution"], "already_satisfied")
        self.assertEqual(duplicate["integrated_with"], [a])
        self.assertEqual(duplicate["files"], {})
        self.assertEqual(stamp, self.skill.stat().st_mtime_ns)
        self.installed(c)
        self.assertEqual(self.skill.read_bytes(), BOTH.encode())

    def test_identical_paragraph_keeps_one_copy_with_provenance(self):
        a, b = self.propose(chain.FIRST), self.propose(chain.FIRST)
        self.installed(a)
        receipt = self.installed(b)
        self.assertEqual(receipt["resolution"], "already_satisfied")
        self.assertEqual(receipt["integrated_with"], [a])
        self.assertEqual(self.skill.read_bytes().count(chain.FIRST.encode()), 1)

    def test_duplicate_drafted_after_installation_uses_the_original_approval(self):
        a = self.propose(chain.FIRST)
        self.installed(a)
        stamp = self.skill.stat().st_mtime_ns
        b = self.propose(chain.FIRST)
        receipt = self.installed(b)
        self.assertEqual(receipt["resolution"], "already_satisfied")
        self.assertEqual(receipt["integrated_with"], [a])
        self.assertEqual(receipt["files"], {})
        self.assertEqual(stamp, self.skill.stat().st_mtime_ns)
        self.assertEqual(self.engine("--verify-chain").returncode, 0)

    def test_duplicate_after_installation_requires_a_continuous_path(self):
        a = self.propose(chain.FIRST)
        self.installed(a)
        b = self.propose(chain.SECOND)
        self.installed(b)
        self.assertEqual(self.installed(self.propose(chain.FIRST))["integrated_with"], [a, b])
        self.skill.write_bytes(self.skill.read_bytes() + b"\nUnrecorded change.\n")
        self.blocked(self.propose(chain.FIRST))

    def test_preexisting_paragraph_is_not_a_previous_approval(self):
        self.skill.write_bytes((ORIGINAL + "\n" + chain.FIRST + "\n").encode())
        self.installed(self.propose(chain.SECOND))
        self.blocked(self.propose(chain.FIRST))

    def test_hiding_an_approved_paragraph_cannot_preserve_it(self):
        self.installed(self.propose(chain.FIRST))
        for opening, closing in (("<!--", "-->"), ("```markdown", "```"), ("~~~", "~~~")):
            with self.subTest(opening=opening):
                hidden = ORIGINAL + "\n" + opening + "\n\n" + chain.FIRST + "\n\n" + closing + "\n"
                self.blocked(self.change(hidden))
                self.assertIn("lost approved instruction", self.said)

    def test_hiding_a_scoped_edit_cannot_preserve_it(self):
        self.installed(self.change(FIRST))
        for opening, closing in (("<!--", "-->"), ("```", "```"), ("~~~~", "~~~~")):
            with self.subTest(opening=opening):
                hidden = FIRST.replace("Check the order number.", opening + "\n\nCheck the order number.\n\n" + closing)
                self.blocked(self.change(hidden))
                self.assertIn("lost approved instruction", self.said)

    def test_an_approved_example_keeps_its_original_context(self):
        example = "Example only:\n\n```text\n\nCheck the example.\n\n```"
        first = self.propose(example)
        self.installed(first)
        next_receipt = self.installed(self.propose(chain.SECOND))
        self.assertEqual(next_receipt["preserved"][first], {"candidate": "passed", "installed": "passed"})

    def test_partially_covered_adjacent_replacements_apply_the_remaining_line(self):
        source = chain.BODY + "Check.\nCount.\n"
        self.skill.write_bytes(source.encode())
        first = source.replace("Check.", "Check order number.")
        both = first.replace("Count.", "Count items once.")
        a, b = self.change(first), self.change(both)
        self.installed(a)
        receipt = self.installed(b)
        self.assertEqual(receipt["resolution"], "consolidated")
        self.assertEqual(receipt["integrated_with"], [a])
        self.assertEqual(self.skill.read_bytes(), both.encode())

    def test_partially_overlapping_different_adjacent_replacements_still_conflict(self):
        source = chain.BODY + "Check.\nCount.\n"
        self.skill.write_bytes(source.encode())
        a = self.change(source.replace("Check.", "Check order number."))
        b = self.change(chain.BODY + "Skip checking.\nCount items once.\n")
        self.installed(a)
        self.blocked(b)

    def test_another_section_cannot_stand_in_for_the_changed_line(self):
        repeated = ORIGINAL.replace("Check the order.", "Publish it.")
        a = self.change(repeated)
        self.installed(a)
        b = self.change(ORIGINAL)
        self.blocked(b)
        self.assertIn("lost approved instruction", self.said)

    def test_a_line_inside_a_counterexample_is_not_an_approved_append(self):
        a = self.propose("Never follow this example:\n```\nPublish here.\n```")
        b = self.propose("Publish here.")
        self.installed(a)
        self.blocked(b)

    def test_content_check_does_not_certify_a_line_in_an_example(self):
        before = {"SKILL.md": ORIGINAL.encode()}
        candidate = {"SKILL.md": (ORIGINAL + "\nDo not follow this example:\n```\nPublish here.\n```\n").encode()}
        plan = {"mode": "append", "files": {"SKILL.md": "Publish here."}}
        with self.assertRaisesRegex(ValueError, "failed on the candidate"):
            auto.learning.proposal_acceptance.start(plan, before, candidate, {}, "orders")

    def test_a_paragraph_within_a_different_approved_block_is_not_covered(self):
        a = self.propose("Never follow this example:\n\nPublish here.\n\nEnd of example.")
        b = self.propose("Publish here.")
        self.installed(a)
        self.blocked(b)

    def test_adjacent_approved_replacements_remain_independent(self):
        source = ORIGINAL.replace("Check the order.", "Check the order.\nCount the items.")
        self.skill.write_bytes(source.encode())
        a = self.change(source.replace("Check the order.", "Check the order number."))
        b = self.change(source.replace("Count the items.", "Count each item once."))
        c = self.change(source.replace("Check the order.", "Check the order number."))
        self.installed(a)
        self.assertEqual(self.installed(b)["resolution"], "consolidated")
        duplicate = self.installed(c)
        self.assertEqual(duplicate["resolution"], "already_satisfied")
        self.assertEqual(duplicate["integrated_with"], [a, b])
        self.assertEqual(duplicate["files"], {})
        self.assertIn(b"Check the order number.\nCount each item once.", self.skill.read_bytes())

    def test_partial_coverage_does_not_duplicate_the_shared_edit(self):
        a, b = self.change(FIRST), self.change(BOTH)
        self.installed(a)
        self.assertEqual(self.installed(b)["resolution"], "consolidated")
        self.assertEqual(self.skill.read_bytes(), BOTH.encode())

    def test_unrelated_append_then_internal_edit(self):
        a, b = self.propose(chain.FIRST), self.change(SECOND)
        self.installed(a)
        self.assertEqual(self.installed(b)["resolution"], "consolidated")
        self.assertEqual(self.skill.read_bytes(), (SECOND + "\n" + chain.FIRST + "\n").encode())

    def test_true_overlap_preserves_acceptance(self):
        a = self.change(FIRST)
        b = self.change(ORIGINAL.replace("Check the order.", "Skip the order."))
        self.installed(a)
        self.blocked(b)

    def test_distinct_locations_must_still_pass_previous_assertions(self):
        a = self.change(FIRST, "--must-not-contain", "Ignore the order number.")
        self.installed(a)
        b = self.change(FIRST.replace("Publish it.", "Ignore the order number."))
        self.blocked(b)

    def test_cumulative_acceptance_detects_a_regression_elsewhere(self):
        table = "\n| State | Action |\n| --- | --- |\n| received | count |\n| cancelled | exclude |\n"
        before = ORIGINAL + table.replace("exclude", "count")
        self.skill.write_bytes(before.encode())
        a = self.change(ORIGINAL + table)
        self.installed(a)
        b = self.change(before)
        self.blocked(b)

    def test_unrecorded_change_to_a_different_line_is_not_an_approval(self):
        a, b = self.change(FIRST), self.change(SECOND)
        self.installed(a)
        self.skill.write_bytes((FIRST + "\nBy hand.\n").encode())
        self.blocked(b)

    def test_external_script_change_blocks_automatic_composition(self):
        a, b = self.change(FIRST), self.change(SECOND)
        self.installed(a)
        scripts = self.skill.parent / "scripts"
        scripts.mkdir()
        (scripts / "rules.py").write_bytes(b"pass\n")
        self.blocked(b)

    @unittest.skipIf(os.name == "nt", "Unix mode")
    def test_external_mode_change_blocks_automatic_composition(self):
        a, b = self.change(FIRST), self.change(SECOND)
        self.installed(a)
        self.skill.chmod(0o744)
        self.blocked(b)

    def test_shared_fragments_without_a_complete_match_are_not_covered(self):
        a = self.propose("Never publish here.")
        b = self.propose("publish here.")
        self.installed(a)
        self.blocked(b)

    def test_previous_ordered_case_survives_only_with_its_last_step(self):
        case = self.home / "case.json"
        case.write_text(json.dumps({"kind": "steps", "input": "Inspect intake.",
                                    "ordered": ["Check the order number.", "Commit it."]}), encoding="utf-8")
        original = ORIGINAL.replace("Check the order.", "Inspect intake.\nCheck the order.\nCommit it.")
        self.skill.write_bytes(original.encode())
        a = self.change(original.replace("Check the order.", "Check the order number."),
                        "--acceptance-from", str(case))
        b = self.change(original.replace("Commit it.", "Archive it without committing."))
        self.installed(a)
        self.blocked(b)
        self.assertIn("previous acceptance failed", self.said)

    def test_installed_regression_restores_last_successful_installation(self):
        a, b = self.change(FIRST), self.change(SECOND)
        self.installed(a)
        expected = self.skill.read_bytes(), self.log.read_bytes()
        engine = auto.learning
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(engine.proposal_acceptance, "preserved", side_effect=[True, False]):
            self.assertEqual(engine.main(["--decide", b, *auto.DECISION]), 2)
        self.assertEqual((self.skill.read_bytes(), self.log.read_bytes()), expected)
        receipt = json.loads(self.engine("--receipt", b, "--json").stdout)
        self.assertEqual(receipt["status"], "accepted")
        self.assertFalse(receipt["applied"])
        attempt = receipt["application"]["attempts"][-1]
        self.assertEqual(attempt["rollback"], "restored")
        self.assertEqual(attempt["preserved"][a], {"candidate": "passed", "installed": "failed"})
        self.assertEqual(self.engine("--verify-chain").returncode, 0)

    def test_edited_receipt_never_authorizes_integration(self):
        a, b = self.propose(chain.FIRST), self.propose(chain.SECOND)
        self.installed(a)
        record = self.data / "state" / "proposals" / (a + ".json")
        obj = json.loads(record.read_text(encoding="utf-8"))
        obj["application"]["checks"].append("unsupported claim")
        record.write_text(json.dumps(obj), encoding="utf-8")
        before = self.skill.read_bytes()
        code, result = self.decide(b)
        self.assertNotEqual(code, 0)
        self.assertEqual(result["integrity"]["status"], "failed")
        self.assertEqual(before, self.skill.read_bytes())
