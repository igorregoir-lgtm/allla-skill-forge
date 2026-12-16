"""Verify an explicit assessment of each used skill, independently of the proposal queue."""

import json
from concurrent.futures import ThreadPoolExecutor

from kit_env import KitEnvCase


class ReviewCoverage(KitEnvCase):
    def cli(self, *args, payload=None, code=0):
        result = self.run_py(
            "session_learning.py", *args, stdin_text=json.dumps(payload or {})
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout

    def report(self, *args):
        return json.loads(self.cli("--reviews", "--json", *args))

    def use(self, name, *args):
        return json.loads(self.cli("--use", "--skill", name, "--json", *args))["task"]

    def finish(self, task, name, *args, code=0):
        return self.cli(
            "--reviewed",
            "--skill",
            name,
            "--task",
            task,
            "--reason",
            "The documented command verified all four rows.",
            *args,
            code=code,
        )

    def test_empty_is_not_an_assessment_and_does_not_create_state(self):
        self.assertEqual(self.report()["status"], "no_data")
        self.assertFalse((self.data / "state").exists())
        self.assertIn("Sem dados", self.cli("--reviews", "--language", "pt-BR"))
        self.cli(
            "--reviewed",
            "--skill",
            "report",
            "--reason",
            "Reviewed all four rows",
            code=2,
        )
        self.cli("--use", "--skill", "../x", code=2)

    def test_two_skills_one_missing_later_use_reopens_only_that_skill(self):
        task = self.use("report", "--session", "s")
        self.use("check", "--task", task)
        self.cli("--reviewed", "--task", task, "--skill", "report", code=2)
        self.finish(task, "other", code=2)
        self.finish(task, "report", "--session", "other", code=2)
        self.finish(task, "report")
        rows = self.report("--session", "s")
        self.assertEqual((rows["total"], rows["reviewed"], rows["missing"]), (2, 1, 1))
        per_skill = {i["skill"]: i for i in rows["items"]}
        self.assertEqual(per_skill["report"]["status"], "no_change")
        self.assertIn("four rows", per_skill["report"]["reason"])
        self.assertEqual(per_skill["check"]["status"], "missing")
        self.assertEqual(self.report("--session", "other")["status"], "no_data")
        self.finish(task, "check")
        self.assertEqual(self.report("--task", task)["status"], "complete")
        self.assertIn("sem melhoria", self.cli("--reviews", "--language", "pt-BR"))
        self.use("report", "--task", task)
        self.assertEqual(self.report()["missing"], 1)
        panel = json.loads(self.cli("--evidence", "--session", "s"))
        self.assertEqual(panel["reviews"]["missing"], 1)
        self.assertEqual(json.loads(self.cli("--pending", "--json"))["total"], 0)
        self.assertFalse((self.data / "state/ledger.jsonl").exists())

    def test_only_saved_and_matching_proposal_counts(self):
        task = self.use("report")
        args = (
            "--task",
            task,
            "--skill",
            "report",
            "--title",
            "Use exact statuses",
            "--text",
            "Count unique confirmed participants and report cancellations separately.",
        )
        self.cli("--review-packet", *args)
        self.assertEqual(self.report()["missing"], 1)
        self.cli("--propose", *args)
        item = json.loads(self.cli("--pending", "--json"))["items"][0]
        self.assertEqual(item["status"], "pending")
        row = self.report()["items"][0]
        self.assertEqual((row["status"], row["proposal"]), ("proposed", item["slug"]))
        self.finish(task, "report", code=2)
        self.assertEqual(self.report()["items"][0]["proposal"], item["slug"])
        task2 = self.use("report")
        self.assertEqual(self.report("--task", task2)["missing"], 1)
        self.finish(task2, "report", "--proposal", item["slug"][:-1], code=2)
        self.finish(self.use("other"), "other", "--proposal", item["slug"], code=2)
        self.finish(task2, "report", "--proposal", item["slug"])
        self.assertEqual(
            self.report("--task", task2)["items"][0]["proposal"], item["slug"]
        )
        self.assertEqual(json.loads(self.cli("--pending", "--json"))["pending"], 1)
        self.cli("--verify-chain")

    def test_native_hooks_separate_identical_tasks_and_ignore_inventory(self):
        for i in range(2):
            self.cli(
                "--cc-prompt",
                payload={"session_id": "s", "prompt": "weekly workshop report"},
            )
            notice = self.cli(
                "--cc-skill",
                payload={"session_id": "s", "tool_input": {"skill": "local:report"}},
            )
            task = self.report("--session", "s")["items"][0]["task"]
            self.assertIn(task, notice)
            if i == 0:
                self.finish(task, "report")
        self.assertEqual(self.report()["missing"], 1)
        self.assertEqual(self.report()["total"], 2)
        for name in ("report", "skill-stocktake"):
            self.cli(
                "--agy-tool",
                payload={
                    "conversationId": "a",
                    "toolCall": {"args": {"Path": f"skills/{name}/SKILL.md"}},
                },
            )
        self.assertEqual(
            [i["skill"] for i in self.report("--session", "a")["items"]],
            ["skill-stocktake"],
        )

    def test_external_usage_cannot_invent_a_review_or_copy_tool_output(self):
        for host, payload in (
            (
                "cursor",
                {
                    "conversation_id": "cursor-id",
                    "generation_id": "turn",
                    "tool_name": "Read",
                    "tool_input": {"file_path": "/tmp/.agents/skills/report/SKILL.md"},
                },
            ),
            (
                "hermes",
                {
                    "session_id": "hermes-id",
                    "turn_id": "turn",
                    "skill": "report",
                    "via": "invoke",
                },
            ),
        ):
            notice = json.loads(
                self.cli(
                    "--" + host + "-tool",
                    payload=dict(payload, tool_output="private-data"),
                )
            )
            row = self.report("--session", host + "-id")["items"][0]
            self.assertEqual(row["status"], "missing")
            self.assertIn(row["task"], notice["additional_context"])
            self.assertIn("--reviewed", notice["additional_context"])
            self.finish(row["task"], "report")
        self.assertEqual(self.report()["reviewed"], 2)
        self.assertNotIn(
            "private-data", (self.data / "state/reviews.jsonl").read_text()
        )
        self.assertEqual(
            self.cli("--cursor-tool", payload={"tool_name": "Shell"}).strip(), "{}"
        )

    def test_concurrent_writers_and_damaged_review_log_do_not_affect_proposals(self):
        with ThreadPoolExecutor(4) as pool:
            tasks = list(pool.map(self.use, ["report"] * 8))
        self.assertEqual(len(set(tasks)), 8)
        self.assertEqual(self.report()["missing"], 8)
        log = self.data / "state/reviews.jsonl"
        log.write_bytes(log.read_bytes().replace(b"report", b"edited", 1))
        self.cli("--reviews", code=1)
        self.cli(
            "--propose",
            "--skill",
            "report",
            "--title",
            "Fix count",
            "--text",
            "Count confirmations only.",
        )
        self.assertEqual(json.loads(self.cli("--pending", "--json"))["pending"], 1)

    def test_reason_privacy_and_read_only_report(self):
        task = self.use("invoice")
        for reason in ["<what you checked>", "specific check and observed result", "a@private.example confirmed",
                       "See https://example.org/private", "sensitive\x1b[0m"]:
            self.cli("--reviewed", "--task", task, "--skill", "invoice", "--reason", reason, code=2)
        self.finish(task, "invoice")
        self.assertNotIn("four rows", self.cli("--evidence"))
        self.assertIn("four rows", self.cli("--reviews", "--task", task))
        self.assertFalse(self.report("--skill", "unseen")["items"])

    def test_symlink_is_not_an_empty_journal_or_a_write_target(self):
        state = self.data / "state"
        state.mkdir()
        other = self.home / "other"
        other.touch()
        (state / "reviews.jsonl").symlink_to(other)
        self.cli("--use", "--skill", "report", code=1)
        self.cli("--reviews", code=1)
        self.assertEqual(other.read_bytes(), b"")

    def test_recording_a_use_does_not_depend_on_a_healthy_review_journal(self):
        task = self.use("report")
        log = self.data / "state/reviews.jsonl"
        log.write_bytes(log.read_bytes()[:-8])
        self.cli("--cc-skill", payload={"session_id": "s", "tool_input": {"skill": "run-tests"}})
        panel = json.loads(self.cli("--evidence", "--session", "s"))
        self.assertEqual(panel["skills_used"], {"run-tests": 1})
        self.assertEqual(panel["reviews"]["status"], "unavailable")
        self.cli("--propose", "--task", task, "--skill", "report", "--title", "Fix count",
                 "--text", "Count confirmed rows only.")
        self.assertEqual(json.loads(self.cli("--pending", "--json"))["pending"], 1)
        self.cli("--verify-chain")

    def test_sessionless_agent_uses_count_once_per_task(self):
        task = self.use("report")
        self.use("report", "--task", task)
        self.assertEqual(json.loads(self.cli("--evidence"))["skills_used"], {"report": 1})
        self.assertEqual(self.report()["total"], 1)

    def test_cursor_example_finds_the_kit_and_never_copies_a_tool_result(self):
        import subprocess

        from kit_env import BASH, KIT_ROOT

        config = (KIT_ROOT / "integrations/cursor/hooks.json").read_text()
        command = json.loads(config)["hooks"]["postToolUse"][0]["command"]
        self.assertEqual(self.run_install("--rules-only", str(self.home / "AGENTS.md")).returncode, 0)
        env = self.env.copy()
        env.pop("SKILLFORGE_ROOT")
        payload = {"tool_name": "Read", "conversation_id": "cursor", "generation_id": "turn",
                   "tool_input": {"file_path": ".agents/skills/report/SKILL.md"}, "tool_output": "private-data"}
        result = subprocess.run([BASH, "-c", command], input=json.dumps(payload), env=env, cwd=self.home,
                                capture_output=True, text=True, check=True)
        notice = json.loads(result.stdout)["additional_context"]
        self.assertNotIn("private-data", notice)
        self.assertIn(self.report()["items"][0]["task"], notice)
