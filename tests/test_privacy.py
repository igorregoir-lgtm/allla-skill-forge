"""Prompt text stays off the disk unless the user turns it on, and can be purged (RF-30)."""
from __future__ import annotations

import json
import unittest

from kit_env import KitEnvCase

SECRET = "zanzibar-quartz-7781"
CORRECTION = "errado, the %s step failed and instead of that use the other one" % SECRET
UNMATCHED = "please reconcile the %s ledger with the vendor statement today" % SECRET


class PromptText(KitEnvCase):
    def hook(self, prompt: str, session: str = "p-1"):
        res = self.run_py("session_learning.py", "--cc-prompt",
                          stdin_text=json.dumps({"session_id": session, "prompt": prompt}))
        self.assertEqual(res.returncode, 0, res.stderr)
        return res

    def use_skill(self, session: str = "p-1") -> None:
        self.run_py("session_learning.py", "--cc-skill",
                    stdin_text=json.dumps({"session_id": session, "tool_input": {"skill": "skill-end"}}))

    def state_text(self) -> str:
        state = self.data / "state"
        return "".join(p.read_text(encoding="utf-8") for p in sorted(state.rglob("*")) if p.is_file())

    def records(self, name: str) -> list:
        return [json.loads(ln) for ln in (self.data / "state" / name).read_text(encoding="utf-8").splitlines()]

    def test_by_default_a_correction_keeps_length_and_hash_only(self):
        self.use_skill()
        res = self.hook(CORRECTION)
        self.assertIn("Correction detected", res.stdout)
        obs = self.records("observations.jsonl")[-1]
        self.assertNotIn("note", obs)
        self.assertEqual(obs["chars"], len(CORRECTION))
        self.assertRegex(obs["prompt_sha"], r"^[0-9a-f]{16}$")
        self.assertNotIn(SECRET, self.state_text())

    def test_by_default_an_unmatched_prompt_keeps_no_preview(self):
        self.hook(UNMATCHED)
        gap = self.records("skill-match-gaps.jsonl")[-1]
        self.assertNotIn("prompt_preview", gap)
        self.assertEqual(gap["chars"], len(UNMATCHED))
        self.assertNotIn(SECRET, self.state_text())
        evidence = self.run_py("session_learning.py", "--evidence")
        self.assertNotIn(SECRET, evidence.stdout)

    def test_the_text_is_kept_only_when_the_variable_is_exactly_1(self):
        for value in ("true", "yes", "0", " 1"):
            self.env["SKILLFORGE_LOG_PROMPTS"] = value
            self.hook(UNMATCHED, session="v-%s" % value.strip())
        self.assertNotIn(SECRET, self.state_text())
        self.env["SKILLFORGE_LOG_PROMPTS"] = "1"
        self.use_skill("on")
        self.hook(CORRECTION, session="on")
        self.hook(UNMATCHED, session="on")
        self.assertIn(SECRET, self.records("observations.jsonl")[-1]["note"])
        self.assertIn(SECRET, self.records("skill-match-gaps.jsonl")[-1]["prompt_preview"])

    def test_purge_removes_hook_text_and_keeps_agent_notes(self):
        self.env["SKILLFORGE_LOG_PROMPTS"] = "1"
        self.use_skill()
        self.hook(CORRECTION)
        self.hook(UNMATCHED, session="p-2")
        self.run_py("session_learning.py", "--observe", "--skill", "skill-end", "--note", "agent wrote this on purpose")
        state = self.data / "state"
        rotated = state / "skill-match-gaps.jsonl.1"
        rotated.write_text(
            json.dumps({"ts": "2026-12-01T00:00:00Z", "session": "old", "prompt_preview": SECRET}) + "\n"
            + "a broken line with %s inside\n" % SECRET,
            encoding="utf-8",
        )
        del self.env["SKILLFORGE_LOG_PROMPTS"]
        res = self.run_py("session_learning.py", "--purge-prompts")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("3 records", res.stdout)
        self.assertIn("1 unreadable line", res.stdout)
        self.assertNotIn(SECRET, self.state_text())
        notes = [r.get("note") for r in self.records("observations.jsonl")]
        self.assertIn("agent wrote this on purpose", notes)
        again = self.run_py("session_learning.py", "--purge-prompts")
        self.assertIn("0 records", again.stdout)

    def test_purge_with_no_telemetry_does_nothing(self):
        res = self.run_py("session_learning.py", "--purge-prompts")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("0 records", res.stdout)
        self.assertFalse((self.data / "state" / "observations.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
