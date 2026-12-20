"""An approved append lands after other approved appends, whenever they were decided.

Two proposals written against the same text of a skill used to work only when both were approved
in one review. Decided apart, the second one failed with "target changed since proposal", every
--retry failed the same way, and the approval could never be used. The skill had not been edited
by anyone: it had only received the other approved append.

What these tests fix in place: an approved append lands on what the skill became through approved
appends alone, as the ledger tells it. A replacement, an edit from outside, another store, another
skill or a receipt the ledger does not vouch for never count.
"""
from __future__ import annotations

import hashlib
import json
import os
from unittest import mock

from kit_env import KitEnvCase

PERSON = "Ana Souza"
REASON = "Avoid counting the same order twice."
FIRST = "Check each confirmed order number once."
SECOND = "Recheck the total after a retry."
THIRD = "Report the count before exporting."
BODY = "---\nname: orders\ndescription: Count confirmed orders before exporting a report.\n---\n# Orders\n"
REFUSAL = "target changed since proposal"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AppendChain(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "Store with spaces"
        self.skill = self.add_skill(self.store, "orders")
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_LOG=str(self.data / "SKILL-LOG.md"))
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    @staticmethod
    def add_skill(store, name, body=BODY):
        doc = store / name / "SKILL.md"
        doc.parent.mkdir(parents=True)
        doc.write_bytes(body.encode())
        return doc

    def engine(self, *args, env=None):
        kept, self.env = self.env, env or self.env
        try:
            return self.run_py("session_learning.py", *args)
        finally:
            self.env = kept

    def propose(self, line, *extra, skill="orders", env=None):
        out = self.engine("--propose", "--skill", skill, "--title", "Orders", "--text", line, *extra, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.split("proposal saved: ")[1].split()[0]

    def append(self, line, **where):
        return self.propose(line, **where)

    def decide(self, slug, env=None):
        out = self.engine("--decide", slug, "--decision", "accepted", "--by", PERSON, "--reason", REASON,
                          "--json", env=env)
        self.said = out.stderr
        return out.returncode, json.loads(out.stdout)

    def text(self):
        return self.skill.read_text(encoding="utf-8")

    def refused(self, slug, **where):
        """The decision is kept, the change is not applied and the reason is the changed target."""
        before = self.text()
        code, receipt = self.decide(slug, **where)
        self.assertNotEqual(code, 0)
        self.assertFalse(receipt["applied"])
        self.assertEqual(receipt["application"]["error"], REFUSAL)
        self.assertEqual(self.text(), before)

    def test_an_append_approved_apart_lands_on_the_approved_append_that_came_first(self):
        a, b = self.append(FIRST), self.append(SECOND)
        self.assertEqual(self.decide(a)[0], 0)
        after_first = self.text()
        code, receipt = self.decide(b)
        self.assertEqual(code, 0, receipt)
        self.assertTrue(receipt["applied"])
        self.assertEqual(self.text(), BODY + "\n" + FIRST + "\n\n" + SECOND + "\n")
        # The receipt says the change did not land on the text the proposal was written for.
        self.assertEqual(receipt["application"].get("appended_onto"), sha(after_first))
        self.assertEqual(self.engine("--verify-chain").returncode, 0)

    def test_an_append_on_its_own_base_does_not_claim_a_chain(self):
        code, receipt = self.decide(self.append(FIRST))
        self.assertEqual(code, 0, receipt)
        self.assertNotIn("appended_onto", receipt["application"])

    def test_approved_appends_written_at_different_moments_still_form_one_chain(self):
        a, b = self.append(FIRST), self.append(SECOND)
        self.assertEqual(self.decide(a)[0], 0)
        c = self.append(THIRD)  # written for the text the first append left
        self.assertEqual(self.decide(c)[0], 0)
        code, receipt = self.decide(b)
        self.assertEqual(code, 0, receipt)
        self.assertEqual(self.text(), BODY + "\n" + FIRST + "\n\n" + THIRD + "\n\n" + SECOND + "\n")

    def test_an_edit_from_outside_after_the_approved_append_still_refuses(self):
        a, b = self.append(FIRST), self.append(SECOND)
        self.assertEqual(self.decide(a)[0], 0)
        self.skill.write_text(self.text() + "\nEdited by hand.\n", encoding="utf-8")
        self.refused(b)

    def test_an_approved_replacement_in_between_still_refuses(self):
        spec = self.home / "replacement.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": BODY + "Count each order once.\n"}}), encoding="utf-8")
        a, b = self.propose("Replace the instructions.", "--change-from", str(spec)), self.append(SECOND)
        self.assertEqual(self.decide(a)[0], 0)
        self.refused(b)

    def test_a_replacement_never_lands_on_approved_appends(self):
        spec = self.home / "replacement.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": BODY + "Count each order once.\n"}}), encoding="utf-8")
        a, b = self.append(FIRST), self.propose("Replace the instructions.", "--change-from", str(spec))
        self.assertEqual(self.decide(a)[0], 0)
        self.refused(b)

    def test_a_receipt_the_ledger_does_not_vouch_for_is_no_link(self):
        a, b = self.append(FIRST), self.append(SECOND)
        self.assertEqual(self.decide(a)[0], 0)
        self.skill.write_text(self.text() + "\nEdited by hand.\n", encoding="utf-8")
        # Someone rewrites the first receipt so that it names the hand-edited text as its output.
        record = self.data / "state" / "proposals" / (a + ".json")
        forged = json.loads(record.read_text(encoding="utf-8"))
        forged["application"]["files"]["SKILL.md"] = sha(self.text())
        record.write_text(json.dumps(forged), encoding="utf-8")
        before = self.text()
        code, receipt = self.decide(b)
        self.assertNotEqual(code, 0)
        self.assertIn(REFUSAL, self.said)
        self.assertEqual(self.text(), before)
        self.assertEqual(receipt["integrity"]["status"], "failed")

    def test_another_skills_approved_append_does_not_vouch_for_this_one(self):
        # A second folder with the very same bytes: its name does not match, so nothing could be
        # installed in it either way. What is measured is why the engine refuses.
        twin = self.add_skill(self.store, "orders-twin")
        a = self.append(FIRST)
        b = self.append(SECOND, skill="orders-twin")
        self.assertEqual(self.decide(a)[0], 0)
        twin.write_bytes(self.skill.read_bytes())
        code, receipt = self.decide(b)
        self.assertNotEqual(code, 0)
        self.assertEqual(receipt["application"]["error"], REFUSAL)

    def test_an_approved_append_in_another_store_does_not_vouch_for_this_one(self):
        other = self.home / "Other store"
        elsewhere = self.add_skill(other, "orders")
        there = dict(self.env, SKILLFORGE_STORE=str(other))
        a = self.append(FIRST, env=there)
        b = self.append(SECOND)
        self.assertEqual(self.decide(a, env=there)[0], 0)
        self.skill.write_bytes(elsewhere.read_bytes())
        self.refused(b)
