"""A Grok shell refusal is a review gap. Never rerun or persist the rejected command."""
from __future__ import annotations

import json
import os
import re
import sys
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import auto_apply
import review_hooks as hooks


class InterruptedReview(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.data / "skills"
        skill = self.store / "reports"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: reports\ndescription: Sample\n---\nRun the report.")
        self.env.update(SKILLFORGE_STORE=str(self.store), GROK_HOOK_EVENT="")
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.task = hooks.begin("grok", "sample")
        self.cmd = (
            f"python3 engine/session_learning.py --propose --task {self.task} --skill reports "
            "--title 'private-title' --text 'private-body' --suggestion-only"
        )

    def event(self, cmd=None, **extra):
        payload = dict(sessionId="sample", hookEventName="permission_denied", cwd=str(KIT_ROOT),
                       toolName="run_terminal_command", toolInput={"command": cmd or self.cmd})
        return dict(payload, **extra)

    def target(self, *args, **kw):
        event = self.event(*args, **kw)
        return hooks.interruption(hooks.native_harness(event), event)

    def test_identifies_attempt_without_command_or_error_details(self):
        expected = dict(task=self.task, skill="reports", harness="grok", session="sample",
                        store=auto_apply._store_id(self.store.resolve()), status="blocked")
        self.assertEqual(self.target(), expected)
        self.assertEqual(self.target(hookEventName="PostToolUseFailure", error="private-error"),
                         dict(expected, status="interrupted"))
        with mock.patch.dict(os.environ, GROK_HOOK_EVENT="PermissionDenied"):
            event = dict(session_id="sample", tool_name="bash", tool_input={"command": self.cmd}, cwd=str(KIT_ROOT))
            self.assertEqual(hooks.interruption(hooks.native_harness(event), event), expected)
        self.assertIsNone(self.target(hookEventName="PostToolUse"))
        self.assertIsNone(hooks.interruption("claude-code", self.event()))

    def test_relative_engine_path_from_a_subfolder(self):
        attempted = self.cmd.replace("engine/", "../engine/")
        self.assertEqual(self.target(attempted, cwd=str(KIT_ROOT / "tests"))["status"], "blocked")

    def test_documented_line_continuations_between_options(self):
        for eol in ("\n", "\r\n"):
            broken = self.cmd.replace(" --", " " + eol + "  --")
            continued = self.cmd.replace(" --", " \\" + eol + "  --")
            self.assertIsNone(self.target(broken))
            self.assertEqual(self.target(continued)["status"], "blocked")

    def test_literal_paths_preparation_and_python_launchers(self):
        for command in (
            f'cd "{KIT_ROOT.as_posix()}" && ' + self.cmd,
            "python3 -c 'print(42)' && " + self.cmd,
            self.cmd.replace("python3 engine/session_learning.py",
                             f'python3 -B "{KIT_ROOT.as_posix()}/engine/session_learning.py"'),
            self.cmd.replace("python3 engine/session_learning.py",
                             r'& "C:\Program Files\Python\py.exe" -3 -B .\engine\session_learning.py'),
            self.cmd.replace("--skill reports", "--skill=reports --kind improve --session sample"),
            self.cmd.replace("--text 'private-body'", "--text-from missing.txt --json"),
        ):
            with self.subTest(command=command):
                self.assertEqual(self.target(command)["status"], "blocked")

    def test_ambiguous_commands_foreign_engines_or_wrong_scope_never_count(self):
        for cmd in (
            "echo " + self.cmd, "echo hi && " + self.cmd, self.cmd + " && true",
            self.cmd + " | cat", self.cmd + "; echo ok", self.cmd + " --skill reports",
            self.cmd + " --session someone-else", self.cmd + " --kind new",
            self.cmd + " --store elsewhere", self.cmd + " --decision accepted",
            self.cmd.replace("--propose", "--reviewed"), self.cmd.replace("engine/", "other/"),
            self.cmd.replace(self.task, "b" * 32), self.cmd.replace("reports", "../reports"),
            self.cmd.replace("--title", "--other"), self.cmd.replace("python3", "ruby"),
            self.cmd + " '", self.cmd + "x" * 33000,
        ):
            with self.subTest(cmd=cmd[:120]):
                self.assertIsNone(self.target(cmd))
        for kwargs in (dict(cwd=str(self.home)), dict(toolName="Read"), dict(sessionId="another"),
                       dict(toolInputTruncated=True), dict(toolInput=[]), dict(toolInput={"command": []})):
            self.assertIsNone(self.target(**kwargs))
        hooks.end("grok", "sample")
        self.assertIsNone(self.target())
        self.assertFalse(hooks._pointer("grok", "sample").exists())

    def test_grok_subscribes_to_shell_failures(self):
        manifest = json.loads((KIT_ROOT / "integrations/grok/hooks.json").read_text())["hooks"]
        for event in ("PermissionDenied", "PostToolUseFailure"):
            entry, = manifest[event]
            for name in ("run_terminal_command", "Bash", "bash", "PowerShell"):
                self.assertTrue(re.fullmatch(entry["matcher"], name))
            self.assertIn("--cc-skill", entry["hooks"][0]["command"])

    def call(self, *args, **payload):
        result = self.run_py("session_learning.py", *args, stdin_text=json.dumps(payload))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("hook skipped", result.stderr)
        return result.stdout

    def report(self):
        item, = json.loads(self.call("--reviews", "--json"))["items"]
        return item

    def use(self):
        skill = self.store / "reports"
        script = skill / "scripts" / "run.py"
        script.parent.mkdir(exist_ok=True)
        script.write_text("print('{}')\n")
        (skill / "SKILL.md").write_text("---\nname: reports\ndescription: Sample\n---\n"
                                       "Required JSON fields: items, total.\n")
        self.call("--cc-skill", **self.event(f'python3 "{script.as_posix()}"', hookEventName="post_tool_use",
                                           toolResult={"stdout": '{"items":["private-value"]}', "exit_code": 0}))

    def test_refusal_of_preparation_and_submission_in_one_tool_call(self):
        self.use()
        for eol in ("\n", "\r\n"):
            prepare = eol.join(["python3 - << 'PY'", "print('private-data')", "PY", ""])
            self.assertEqual(self.target(prepare + self.cmd)["status"], "blocked")
            self.assertIsNone(self.target(prepare + "echo other" + eol + self.cmd))
            self.assertIsNone(self.target(prepare.replace("PY" + eol, "OTHER" + eol) + self.cmd))
            self.assertIsNone(self.target(eol.join(["python3 - << 'PY'", self.cmd, "PY", "echo done"])))
        self.call("--cc-skill", **self.event(prepare + self.cmd))
        self.call("--cc-stop", sessionId="sample", hookEventName="stop")
        self.assertEqual(self.report()["registration"], "blocked")
        self.assertFalse(list((self.data / "state/proposals").glob("*.json")))
        self.assertNotIn(b"private-data", (self.data / "state/reviews.jsonl").read_bytes())

    def test_preparation_files_are_data_even_when_they_contain_a_command_example(self):
        self.use()
        setup = ("python3 - << 'PY'\nprint('private-data')\nPY\nmkdir -p /tmp/sf-example\n"
                 "cat > /tmp/sf-example/change.json << 'EOF'\n{}\nEOF\n"
                 "cat > /tmp/sf-example/case.py << 'EOF'\n" + self.cmd + "\nEOF\n")
        for eol in ("\n", "\r\n"):
            block = setup.replace("\n", eol)
            self.assertIsNone(self.target(block))
            self.assertIsNone(self.target(block + "echo other" + eol + self.cmd))
            self.assertIsNone(self.target(block.replace("mkdir -p", "cd") + self.cmd))
            self.assertIsNone(self.target(block.replace("cat >", "cat >>") + self.cmd))
            self.assertIsNone(self.target(block.replace("change.json", "$(variable)") + self.cmd))
            self.assertIsNone(self.target(block + self.cmd.replace("reports", "../reports")))
            self.assertEqual(self.target(block + self.cmd)["status"], "blocked")
        self.call("--cc-skill", **self.event(setup + self.cmd))
        self.call("--cc-stop", sessionId="sample", hookEventName="stop")
        self.assertEqual(self.report()["registration"], "blocked")
        self.assertFalse(list((self.data / "state/proposals").glob("*.json")))

    def test_store_assignment_must_resolve_to_the_same_store_without_running_the_shell(self):
        self.use()
        prefix = "python3 - << 'PY'\nprint('private-data')\nPY\n"
        submit = self.cmd.replace("engine/session_learning.py",
                                  f'"{KIT_ROOT.as_posix()}/engine/session_learning.py"')
        for value in ('"$(pwd)/skills"', '"$PWD/skills"', '"${PWD}/skills"', f'"{self.store.as_posix()}"'):
            command = prefix + "SKILLFORGE_STORE=" + value + " " + submit
            self.assertEqual(self.target(command, cwd=str(self.data))["status"], "blocked")
        for value in ('"$(pwd)/other"', '"$(other)/skills"', '"$UNKNOWN/skills"', "'$(pwd)/skills'"):
            self.assertIsNone(self.target(prefix + "SKILLFORGE_STORE=" + value + " " + submit, cwd=str(self.data)))
        attempt = prefix + 'SKILLFORGE_STORE="$(pwd)/skills" ' + submit
        self.call("--cc-skill", **self.event(attempt, cwd=str(self.data)))
        self.call("--cc-stop", sessionId="sample", hookEventName="stop")
        self.assertEqual(self.report()["registration"], "blocked")
        self.assertFalse(list((self.data / "state/proposals").glob("*.json")))

    def test_denial_never_retried_or_counted_as_no_change(self):
        self.use()
        for event, expected in (("PostToolUseFailure", "interrupted"), ("PermissionDenied", "blocked"),
                                ("permission_denied", "blocked"), ("post_tool_use_failure", "blocked")):
            self.assertFalse(self.call("--cc-skill", **self.event(hookEventName=event, error="private-error")))
            self.assertEqual(self.report()["registration"], expected)
        self.call("--reviewed", "--task", self.task, "--skill", "reports", "--reason",
                  "The report was checked and the total was present.")
        self.call("--cc-stop", sessionId="sample", hookEventName="stop")
        self.call("--cc-end", sessionId="sample", hookEventName="session_end")
        item = self.report()
        self.assertEqual(item["status"], "missing")
        self.assertEqual(item["outcome"], "inconclusive")
        self.assertEqual(item["registration"], "blocked")
        self.assertEqual(item["observed"], {"kind": "fields", "actual": 1, "expected": 2})
        state = self.data / "state"
        self.assertFalse(list((state / "proposals").glob("*.json")))
        self.assertEqual((state / "reviews.jsonl").read_bytes().count(b'"blocked"'), 1)
        for path in state.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"private-", path.read_bytes())
                self.assertNotIn(b"--propose", path.read_bytes())

    def test_unmatched_skill_store_or_client_cannot_block_a_review(self):
        self.use()
        self.call("--cc-skill", **self.event(self.cmd.replace("reports", "invoices")))
        with mock.patch.dict(self.env, SKILLFORGE_STORE=str(self.home)):
            self.call("--cc-skill", **self.event())
        self.call("--cc-skill", session_id="sample", hook_event_name="PermissionDenied",
                  tool_name="Bash", tool_input={"command": self.cmd}, cwd=str(KIT_ROOT))
        self.assertNotIn("registration", self.report())

    def test_fresh_execution_can_lead_to_a_proposal_which_a_late_denial_cannot_erase(self):
        self.use()
        self.call("--cc-skill", **self.event())
        self.assertEqual(self.report()["registration"], "blocked")
        self.use()
        self.call("--cc-stop", sessionId="sample", hookEventName="stop")
        proposal = self.report()["proposal"]
        self.assertTrue(proposal)
        self.call("--cc-skill", **self.event())
        item = self.report()
        self.assertEqual(item["proposal"], proposal)
        self.assertEqual(item["status"], "proposed")
        self.assertNotIn("registration", item)

    def test_explicit_proposal_can_resolve_a_blocked_registration(self):
        self.use()
        self.call("--cc-skill", **self.event())
        self.assertEqual(self.report()["registration"], "blocked")
        self.call("--propose", "--task", self.task, "--skill", "reports", "--title", "Check the report",
                  "--text", "Check for both required fields before delivery.", "--suggestion-only")
        item = self.report()
        self.assertEqual(item["status"], "proposed")
        self.assertNotIn("registration", item)
        self.assertNotIn("outcome", item)

    def test_literal_multiline_preparation_is_not_a_saved_edit(self):
        self.use()
        setup = ("python3 - << 'PY'\nprint('sample')\nPY\n"
                 "python3 -c '\nfrom pathlib import Path\nprint(\"private-data\")\n'\n")
        for eol in ("\n", "\r\n"):
            block = setup.replace("\n", eol)
            self.assertIsNone(self.target(block + "echo example" + eol + self.cmd))
            self.assertIsNone(self.target(block.replace("private-data", "unknown'quote") + self.cmd))
            self.assertIsNone(self.target("python3 -c '\n" + self.cmd + "\n'"))
            self.assertEqual(self.target(block + self.cmd)["status"], "blocked")
        self.call("--cc-skill", **self.event(setup + self.cmd))
        self.call("--cc-stop", sessionId="sample", hookEventName="stop")
        self.assertEqual(self.report()["registration"], "blocked")
        self.assertFalse(list((self.data / "state/proposals").glob("*.json")))
        self.assertNotIn(b"private-data", (self.data / "state/reviews.jsonl").read_bytes())
