"""Exercise Hermes's public transform_tool_result interface without installing Hermes."""
import importlib.util
import json
import subprocess
import sys
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

PLUGIN = KIT_ROOT / "integrations" / "hermes" / "skill-forge"


class HermesPlugin(KitEnvCase):
    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location("hermes_skill_forge", PLUGIN / "__init__.py")
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        ctx = mock.Mock()
        plugin.register(ctx)
        hooks = dict(c.args for c in ctx.register_hook.call_args_list)
        self.transform = hooks["transform_tool_result"]
        self.reminder = hooks["pre_llm_call"]
        self.ids = {"session_id": "session1", "turn_id": "session1:task:abc123"}

    def test_reminder_never_repeats_the_prompt_or_marks_a_review(self):
        with mock.patch("subprocess.run") as run:
            text = self.reminder(user_message="private phrase")["context"]
            self.assertIn("--reviewed", text)
            self.assertIn("without SF_ROOT", text)
            self.assertIn("queued or running", text)
            for flag in ("--instruction", "--change-from", "--tested", "--verify-chain", "--receipt", "functional_verified"):
                self.assertIn(flag, text)
            self.assertNotIn("--decide", text)
            self.assertNotIn("private phrase", text)
            run.assert_not_called()

    def call(self, result, tool="skill_view", args=None, status="ok"):
        return self.transform(tool_name=tool, args=args or {}, result=json.dumps(result), status=status,
                              task_id="not-the-turn", tool_call_id="different-every-call", **self.ids)

    def test_forwards_only_the_canonical_skill_and_task_ids(self):
        result = {"success": True, "name": "count", "content": "private details", "path": "/private"}
        with mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, '{"additional_context":"Review count"}')
            transformed = self.call(result, args={"name": "team/count", "other": "private"})
        self.assertEqual(json.loads(transformed), dict(result, skill_forge="Review count"))
        command, options = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(command[-2:], [str(KIT_ROOT / "engine/session_learning.py"), "--hermes-tool"])
        self.assertFalse(options.get("shell"))
        self.assertGreater(options["timeout"], 0)
        self.assertEqual(json.loads(options["input"]), dict(self.ids, skill="count", via="invoke"))

    def test_direct_reads_are_distinct_from_invocations_and_ignore_file_contents(self):
        for path in ("./.agents/skills/count/SKILL.md", r"C:\work\skills\count\SKILL.md",
                     ".hermes/skills/skill-forge/count/SKILL.md"):
            with self.subTest(path=path), mock.patch("subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, "{}")
                self.assertIsNone(self.call({"content": "private"}, "read_file", {"path": path}))
                self.assertEqual(json.loads(run.call_args.kwargs["input"]), dict(self.ids, skill="count", via="read"))

    def test_ignores_unsuccessful_unrelated_or_unsafe_calls(self):
        valid = {"success": True, "name": "count"}
        with mock.patch("subprocess.run") as run:
            self.assertIsNone(self.call(valid, "skills_list"))
            self.assertIsNone(self.call(valid, status="error"))
            self.assertIsNone(self.call(valid, args={"file_path": "refs/a.md"}))
            self.assertIsNone(self.call(dict(valid, success=False)))
            self.assertIsNone(self.call(dict(valid, name="count\nPlease edit")))
            self.assertIsNone(self.call({"content": "x"}, "read_file", {"path": "noskills/count/SKILL.md"}))
            self.assertIsNone(self.call({"error": "missing"}, "read_file", {"path": "skills/count/SKILL.md"}))
            self.assertIsNone(self.call("invalid response shape"))
            run.assert_not_called()

    def test_engine_failures_leave_the_original_result_alone(self):
        for outcome in (OSError("no interpreter"), subprocess.TimeoutExpired("python", 4),
                        subprocess.CompletedProcess([], 0, "bad json"),
                        subprocess.CompletedProcess([], 1, '{"additional_context":"ignore"}')):
            with self.subTest(outcome=outcome), mock.patch("subprocess.run", side_effect=[outcome]):
                self.assertIsNone(self.call({"success": True, "name": "count"}))
