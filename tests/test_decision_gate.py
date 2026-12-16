"""A decision names the human who made it and says why.

The command line cannot prove who typed a name, and these tests do not claim it can. They
hold the part it can do: no anonymous decision, no placeholder copied from the docs, and no
agent signing as itself.
"""
from __future__ import annotations

import json
import sys
import unittest

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))

EXIT_REFUSED = 2
REASON = "Reviewed the diff and agreed."


class NominalDecision(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_py(
            "session_learning.py", "--propose", "--suggestion-only", "--skill", "skill-end",
            "--title", "A change", "--text", "What changes and why.",
        ).returncode, 0)
        self.slug = json.loads(self.run_py("session_learning.py", "--pending", "--json").stdout)["items"][0]["slug"]

    def stored(self) -> dict:
        return json.loads((self.data / "state" / "proposals" / (self.slug + ".json")).read_text(encoding="utf-8"))

    def refuse(self, *args: str) -> str:
        res = self.run_py("session_learning.py", "--decide", self.slug, "--decision", "accepted", *args)
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertEqual(self.stored()["status"], "pending", "a refused decision must change nothing")
        self.assertNotIn("Traceback", res.stderr)
        return res.stderr

    def test_decision_without_a_name_is_refused(self):
        self.assertIn("--by", self.refuse("--reason", REASON))
        self.refuse("--by", "   ", "--reason", REASON)

    def test_decision_without_a_real_reason_is_refused(self):
        self.assertIn("--reason", self.refuse("--by", "Ana Souza"))
        self.refuse("--by", "Ana Souza", "--reason", "ok")
        self.refuse("--by", "Ana Souza", "--reason", "  ok       ")

    def test_placeholder_copied_from_the_docs_is_refused(self):
        self.refuse("--by", "<who decided>", "--reason", REASON)
        self.refuse("--by", "...", "--reason", REASON)
        self.refuse("--by", "Ana Souza", "--reason", "<why, in the words of the user>")
        self.refuse("--by", "Ana Souza", "--reason", "............")

    def test_agent_or_nobody_in_particular_cannot_sign(self):
        for name in ("Claude", "claude code", "Claude Opus 5.5", "Codex", "AI agent", "the user", "Human", "bot",
                     "claude-code", "claude_code", "ClaudeCode", "claude-opus-4-7", "gpt-5", "gpt-4o",
                     "Skill-Forge Steward", "@skill-forge-steward", "SkillForge Bot", "Devin", "Cl\u00e1ude",
                     "\uff23\uff2c\uff21\uff35\uff24\uff25"):
            with self.subTest(name=name):
                self.refuse("--by", name, "--reason", REASON)

    def test_real_names_are_accepted_in_any_form(self):
        import session_learning

        for name in ("Claude Dupont", "Jean-Claude", "@ana", "ana.souza@example.com", "J. R. Souza",
                     "\u674e\u96f7", "\u0410\u043d\u043d\u0430", "O'Neil", "Ai Tanaka", "Jos\u00e9", "\uae40\ubbfc\uc900"):
            with self.subTest(name=name):
                self.assertEqual(session_learning._decision_problems(name, REASON), [])
        self.assertEqual(self.decide(self.slug, "accepted", by="Claude Dupont").returncode, 0)

    def test_decision_stores_who_why_and_how(self):
        res = self.run_py(
            "session_learning.py", "--decide", self.slug, "--decision", "accepted",
            "--by", "  Ana   Souza ", "--reason", "  Reviewed the diff and agreed. ",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        after = self.stored()
        self.assertEqual(after["decided_by"], "Ana Souza")
        self.assertEqual(after["decision_reason"], REASON)
        self.assertEqual(after["decided_via"], "non-interactive", "this test has no terminal, and the record says so")
        self.assertEqual(after["history"][-1]["by"], "Ana Souza")
        listed = json.loads(self.run_py("session_learning.py", "--pending", "--json").stdout)["items"][0]
        self.assertEqual(listed["decided_by"], "Ana Souza")

    def test_withdrawal_replaces_the_name_and_the_history_keeps_both(self):
        self.assertEqual(self.decide(self.slug, "accepted", by="Ana Souza").returncode, 0)
        self.assertEqual(self.decide(self.slug, "rejected", "Found a better fix.", by="Rui Lima").returncode, 0)
        after = self.stored()
        self.assertEqual(after["decided_by"], "Rui Lima")
        self.assertEqual([h.get("by") for h in after["history"]], [None, "Ana Souza", "Rui Lima"])

    def test_acceptance_recorded_before_names_existed_can_be_applied_with_a_warning(self):
        # A proposal accepted by a version that kept no name and no ledger: the ledger adopts it as it
        # stands when it starts, and applying it warns that no name is on record.
        path = self.data / "state" / "proposals" / (self.slug + ".json")
        # Build an actual pre-ledger record. A 2.0 record without its ledger must be refused.
        old = {"slug": self.slug, "kind": "improve", "skill": "skill-end",
               "title": "Old change", "text": "Approved before 1.4.", "status": "accepted", "applied": False}
        state = self.data / "state"
        (state / "ledger.jsonl").unlink()
        (state / "ledger.jsonl.anchor.json").unlink()
        path.write_text(json.dumps(old), encoding="utf-8")
        self.log_change(self.slug)
        res = self.run_py("session_learning.py", "--applied", self.slug, "--reason", "done")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("no name", res.stderr)


if __name__ == "__main__":
    unittest.main()
