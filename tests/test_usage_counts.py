"""Usage is counted by distinct session, and a stocktake's reads are not uses (RF-33)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from kit_env import KIT_ROOT, KitEnvCase


def _ts(days_ago: float = 1) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class UsageCounts(KitEnvCase):
    def read(self, skill: str, conversation: str) -> None:
        """Antigravity reports a skill only as a read of its SKILL.md."""
        res = self.run_py("session_learning.py", "--agy-tool", stdin_text=json.dumps({
            "conversationId": conversation,
            "toolCall": {"name": "read_file", "args": {"Path": str(KIT_ROOT / "skills" / skill / "SKILL.md")}},
        }))
        self.assertEqual(res.returncode, 0, res.stderr)

    def invoke(self, skill: str, session: str) -> None:
        res = self.run_py("session_learning.py", "--cc-skill",
                          stdin_text=json.dumps({"session_id": session, "tool_input": {"skill": skill}}))
        self.assertEqual(res.returncode, 0, res.stderr)

    def counts(self) -> dict:
        res = self.run_py("stocktake.py", "scan", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        return {row["name"]: (row["use_7d"], row["use_30d"]) for row in json.loads(res.stdout)}

    def evidence(self) -> dict:
        return json.loads(self.run_py("session_learning.py", "--evidence").stdout)["skills_used"]

    def test_three_reads_in_one_session_are_one_use(self):
        for _ in range(3):
            self.read("skill-end", "conv-1")
        self.assertEqual(self.counts()["skill-end"], (1, 1))
        self.assertEqual(self.evidence().get("skill-end"), 1)

    def test_two_sessions_are_two_uses(self):
        self.read("skill-end", "conv-1")
        self.invoke("skill-end", "cc-2")
        self.invoke("skill-end", "cc-2")
        self.assertEqual(self.counts()["skill-end"], (2, 2))

    def test_reads_during_a_stocktake_are_not_uses(self):
        self.read("skill-stocktake", "audit-1")
        for skill in ("skill-end", "skill-match", "skill-creator"):
            self.read(skill, "audit-1")
        counts = self.counts()
        self.assertEqual(counts["skill-stocktake"], (1, 1))
        for skill in ("skill-end", "skill-match", "skill-creator"):
            self.assertEqual(counts[skill], (0, 0), skill)
        self.assertNotIn("skill-end", self.evidence())

    def test_an_invocation_during_a_stocktake_session_is_still_a_use(self):
        self.invoke("skill-stocktake", "cc-audit")
        self.invoke("skill-end", "cc-audit")
        self.assertEqual(self.counts()["skill-end"], (1, 1))

    def test_records_written_before_the_via_field_are_read_by_their_harness(self):
        state = self.data / "state"
        state.mkdir(parents=True)
        lines = [
            {"ts": _ts(), "harness": "antigravity", "session": "old-audit", "skill": "skill-stocktake"},
            {"ts": _ts(), "harness": "antigravity", "session": "old-audit", "skill": "skill-end"},
            {"ts": _ts(), "harness": "claude-code", "session": "old-cc", "skill": "skill-match"},
            {"ts": _ts(), "harness": "claude-code", "session": "old-cc", "skill": "skill-stocktake"},
        ]
        (state / "skills-used.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
        counts = self.counts()
        self.assertEqual(counts["skill-end"], (0, 0))
        self.assertEqual(counts["skill-match"], (1, 1))
        self.assertEqual(counts["skill-stocktake"], (2, 2))

    def test_records_without_a_session_each_count(self):
        state = self.data / "state"
        state.mkdir(parents=True)
        lines = [{"ts": _ts(), "skill": "skill-end"}, {"ts": _ts(2), "skill": "skill-end"}]
        (state / "skills-used.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
        self.assertEqual(self.counts()["skill-end"], (2, 2))

    def test_a_session_counts_in_each_window_it_reaches(self):
        state = self.data / "state"
        state.mkdir(parents=True)
        lines = [{"ts": _ts(20), "session": "s", "skill": "skill-end", "via": "invoke"},
                 {"ts": _ts(1), "session": "s", "skill": "skill-end", "via": "invoke"}]
        (state / "skills-used.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
        self.assertEqual(self.counts()["skill-end"], (1, 1))

    def test_the_hooks_say_how_the_use_was_seen(self):
        self.read("skill-end", "conv-1")
        self.invoke("skill-match", "cc-1")
        records = [json.loads(ln) for ln in
                   (self.data / "state" / "skills-used.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(r["skill"], r["via"]) for r in records], [("skill-end", "read"), ("skill-match", "invoke")])


if __name__ == "__main__":
    import unittest
    unittest.main()
