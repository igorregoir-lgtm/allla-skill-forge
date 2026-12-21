"""Real hook shapes mapped to the installed store without inferring a use from a mention."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from unittest import mock

from kit_env import BASH, KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import review_hooks as hooks


class NativeEvents(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = (self.home / "My skills").resolve()
        self.skill = self.store / "reports"
        self.script = self.skill / "scripts" / "run.py"
        self.script.parent.mkdir(parents=True)
        self.script.write_text('raise AssertionError("must never execute")\n')
        self.doc = self.skill / "SKILL.md"
        self.doc.write_text("---\nname: reports\ndescription: sample\n---\nRead a file.")
        patch = mock.patch.dict(os.environ, {"SKILLFORGE_STORE": str(self.store)})
        patch.start()
        self.addCleanup(patch.stop)

    def test_identifies_grok_including_compatibility_events(self):
        with mock.patch.dict(os.environ, {"GROK_HOOK_EVENT": "post_tool_use"}):
            self.assertEqual(hooks.native_harness({"session_id": "s"}), "grok")
            self.assertEqual(hooks.native_harness({"hook_event_name": "PostToolUse"}), "claude-code")
        with mock.patch.dict(os.environ, {"GROK_HOOK_EVENT": ""}):
            self.assertEqual(hooks.native_harness({"hookEventName": "Stop", "sessionId": "s"}), "grok")
            self.assertEqual(hooks.native_harness({"session_id": "s"}), "claude-code")
        for k in ("sessionId", "session_id", "conversationId"):
            self.assertEqual(hooks.native_session({k: "s"}), "s")
            self.assertEqual(hooks.native_session({k: []}), "")

    def test_direct_file_reads_use_real_paths_and_discard_body(self):
        for host, payload in (
            ("claude-code", {"tool_name": "Read", "tool_input": {"file_path": str(self.doc)},
                             "tool_response": {"file": {"content": "private"}}}),
            ("grok", {"toolName": "read_file", "toolInput": {"target_file": str(self.doc)},
                      "toolResult": {"type": "Read", "content": "private"}}),
            ("antigravity", {"toolCall": {"name": "view_file", "args": {"AbsolutePath": str(self.doc)}},
                             "result": "private"}),
            ("hermes", {"command": f'cat "{self.doc.as_posix()}"', "output": "private", "exit_code": 0}),
        ):
            with self.subTest(host=host):
                self.assertEqual(hooks.tool_events(host, payload), [{"skill": "reports", "via": "read"}])
                self.assertFalse(hooks.tool_events(host, dict(payload, is_error=True)))

    def test_grok_byte_output_and_antigravity_command(self):
        command = 'python3 "My skills/reports/scripts/run.py" --quiet'
        output = "Total: 3\nLotes: A, A, B"
        grok = {"cwd": str(self.home), "tool_name": "bash", "tool_input": {"command": command},
                "tool_response": {"stdout": list(output.encode()), "exit_code": 0}}
        agy = {"workspacePaths": [str(self.home)],
               "toolCall": {"name": "run_command", "args": {"CommandLine": command}},
               "result": "Command exited with code 0.\n" + output}
        claude = {"cwd": str(self.home), "tool_name": "Bash", "tool_input": {"command": command},
                  "tool_response": {"stdout": output, "exitCode": 0}}
        hermes = {"cwd": str(self.home), "command": command, "output": output, "exit_code": 0}
        for host, payload in (("grok", grok), ("antigravity", agy), ("claude-code", claude), ("hermes", hermes)):
            with self.subTest(host=host):
                self.assertEqual(hooks.tool_events(host, payload), [
                    {"skill": "reports", "via": "invoke", "script": "scripts/run.py",
                     "output": output, "code": 0}
                ])
        self.assertEqual(list(self.data.iterdir()), [])

    def shell(self, command, **extra):
        return hooks.tool_events("claude-code", {
            "tool_name": "Bash", "tool_input": {"command": command},
            "cwd": str(self.skill), "tool_response": {"stdout": "OK", "exit_code": 0}, **extra,
        })

    def test_literal_commands_and_working_directory(self):
        for cmd in ("python3 -B scripts/run.py", 'cd "scripts" && python run.py', "./scripts/run.py",
                    r'py -3 .\scripts\run.py', r'& "python.exe" -I ".\scripts\run.py"'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.shell(cmd)[0]["script"], "scripts/run.py")
        for cmd in ("cat SKILL.md", "sed -n '1,80p' SKILL.md", r"Get-Content -LiteralPath .\SKILL.md"):
            self.assertEqual(self.shell(cmd), [{"skill": "reports", "via": "read"}], cmd)
        failed = self.shell("python3 scripts/run.py", tool_response={"exit_code": 2, "stderr": "error"})
        self.assertEqual((failed[0]["code"], failed[0]["output"]), (2, "error"))
        self.assertFalse(self.shell("cat SKILL.md", tool_response={"exit_code": 2, "stderr": "error"}))

    def test_ignores_mentions_truncation_compound_commands_and_incomplete_execution(self):
        for cmd in ("echo scripts/run.py", "cat scripts/run.py", "python3 -c 'print(\"scripts/run.py\")'",
                    "echo python3 scripts/run.py", "echo SKILL.md", "python scripts/run.py; echo OK",
                    "python scripts/run.py | sort", "python scripts/run.py || true", "head -15 SKILL.md",
                    "python scripts/missing.py", "python3 scripts/run.py > file", 'cat "SKILL.md'):
            self.assertFalse(self.shell(cmd), cmd)
        for values in ({"toolResultTruncated": True}, {"isBackgrounded": True}, {"tool_response": None},
                       {"tool_response": {"session_id": "still running"}}, {"tool_response": {"timed_out": True}},
                       {"tool_response": {"interrupted": True}}, {"toolInputTruncated": True}):
            self.assertFalse(self.shell("python scripts/run.py", **values), values)
        for payload in ([], None, {"tool_input": []}, {"toolCall": [1]}, {"workspacePaths": {}}):
            self.assertFalse(hooks.tool_events("grok", payload))

    def test_hermes_reduced_payload_and_quoted_folder(self):
        quoted = self.home / "editor's skills"
        self.store.rename(quoted)
        with mock.patch.dict(os.environ, {"SKILLFORGE_STORE": str(quoted)}):
            script = quoted / "reports/scripts/run.py"
            event = {"session_id": "s", "turn_id": "t", "command": shlex.quote(script.as_posix()),
                     "output": "3 totals", "exit_code": 0, "cwd": str(quoted)}
            self.assertEqual(hooks.tool_events("hermes", event), [
                {"skill": "reports", "via": "invoke", "script": "scripts/run.py",
                 "output": "3 totals", "code": 0}
            ])

    def test_native_path_and_git_bash_drive(self):
        self.assertEqual(self.shell(f'python "{self.script}"')[0]["script"], "scripts/run.py")
        if os.name == "nt":
            path = self.script.as_posix()
            git_bash = "/" + path[0].lower() + path[2:]
            self.assertEqual(self.shell(f'python3 "{git_bash}"')[0]["script"], "scripts/run.py")

    def test_ignore_pending_shell_status_and_clipped_headers(self):
        self.assertFalse(self.shell("head -n 10 SKILL.md"))
        self.assertFalse(self.shell("python scripts/run.py", tool_response={"type": "pending"}))
        self.assertFalse(self.shell("python scripts/run.py", tool_response="Process running with session ID 2"))
        self.assertFalse(self.shell("python scripts/run.py", tool_response={"exit_code": "oops", "output": "ok"}))

    def test_clipped_result_cannot_be_evidence_for_a_finding(self):
        # A first JSON document may itself be valid, even though the output continued.
        raw = '{"items":[]}' + " " * 16400 + '{"total":0}'
        for data in (raw, {"stdout": list(raw.encode()), "exit_code": 0}, {"stdout":raw}):
            outcome = self.shell("python scripts/run.py", tool_response=data)
            self.assertEqual(len(outcome), 1)
            self.assertFalse(outcome[0]["output"])

    def test_wrong_store_and_retargeted_files(self):
        other = self.home / "other" / "skills" / "reports"
        (other / "scripts").mkdir(parents=True)
        (other / "SKILL.md").write_text("same name")
        (other / "scripts" / "run.py").write_text("not installed")
        self.assertFalse(self.shell(f'cat "{other}/SKILL.md"'))
        self.assertFalse(self.shell(f'python "{other}/scripts/run.py"'))
        link = self.home / "shortcut"
        try:
            link.symlink_to(self.skill, target_is_directory=True)
        except OSError:
            self.skipTest("Creating directory links is unavailable")
        self.assertEqual(self.shell(f'cat "{link}/SKILL.md"')[0]["skill"], "reports")
        self.assertEqual(self.shell(f'python "{link}/scripts/run.py"')[0]["skill"], "reports")
        self.script.unlink()
        self.script.symlink_to(other / "scripts" / "run.py")
        self.assertFalse(self.shell(f'python "{link}/scripts/run.py"'))
        other.rename(self.store / "other")
        self.script.unlink()
        self.script.symlink_to(self.store / "other/scripts/run.py")
        self.assertFalse(self.shell(f'python "{link}/scripts/run.py"'))

    def test_installed_hook_matchers_and_grok_root_lookup(self):
        agy = json.loads((KIT_ROOT / "hooks.json").read_text())["skill-forge-learning"]
        self.assertRegex("run_command", agy["PostToolUse"][0]["matcher"])
        for source in (".claude-plugin", "integrations/grok"):
            manifest = json.loads((KIT_ROOT / source / "hooks.json").read_text())["hooks"]
            for tool in ("Skill", "Read", "Bash", "read_file", "bash"):
                self.assertTrue(re.fullmatch(manifest["PostToolUse"][0]["matcher"], tool))
            self.assertIn("--cc-stop", manifest["Stop"][0]["hooks"][0]["command"])
        root = self.home / "kit's root"
        (root / "engine").mkdir(parents=True)
        (root / "engine" / "session_learning.py").write_text(
            "import sys\nprint(sys.argv[1])\n", encoding="utf-8")
        (self.data / "root").write_bytes((root.as_posix() + "\r\n").encode("utf-8"))
        env = {k: v for k, v in self.env.items() if k != "SKILLFORGE_ROOT"}
        env["SKILLFORGE_DATA"] = self.data.as_posix()
        for event in manifest.values():
            command = event[0]["hooks"][0]["command"]
            got = subprocess.run([BASH, "-c", command], capture_output=True, text=True, cwd=self.home, env=env, check=False)
            self.assertEqual(got.returncode, 0)
            self.assertEqual(got.stdout.strip(), re.search(r"--cc-[a-z-]+", command)[0])


class HostJournal(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.data / "skills"
        self.env["SKILLFORGE_STORE"] = str(self.store)
        self.env.pop("GROK_HOOK_EVENT", None)
        self.skill = self.store / "reports"
        self.script = self.skill / "scripts" / "daily.py"
        self.script.parent.mkdir(parents=True)
        self.script.write_text('print("{\\"items\\":[]}")', encoding="utf-8")
        self.doc = self.skill / "SKILL.md"
        # Exercise Windows line endings on every runner.
        self.doc.write_bytes(b"---\r\nname: reports\r\ndescription: A sample report\r\n---\r\n"
                             b"Required JSON fields: items, total.\r\n")

    def call(self, *args, **params):
        response = self.run_py("session_learning.py", *args, stdin_text=json.dumps(params))
        self.assertEqual(response.returncode, 0, response.stderr)
        self.assertNotIn("hook skipped", response.stderr)
        return response.stdout

    def rows(self):
        rows = json.loads(self.call("--reviews", "--json"))["items"]
        return {r["harness"]: r for r in rows}

    def test_same_session_id_distinct_clients_and_stop_events(self):
        common = {"sessionId": "shared", "hookEventName": "user_prompt_submit", "promptId": "first"}
        task_hint = self.call("--cc-prompt", prompt="Run the report", **common)
        self.call("--cc-prompt", session_id="shared", prompt="Run the report")
        self.call("--cc-skill", session_id="shared", tool_name="Read", tool_input={"file_path": str(self.doc)},
                  tool_response={"file": {"content": "private content"}})
        grok_hint = self.call("--cc-skill", **dict(common, hookEventName="post_tool_use"),
                  toolName="read_file", toolInput={"target_file": str(self.doc)},
                  toolResult={"content": "private content"})
        rows = self.rows()
        self.assertEqual(set(rows), {"claude-code", "grok"})
        self.assertIn("--reviews --task " + rows["grok"]["task"], task_hint)
        self.assertNotIn("$(", grok_hint)
        self.assertIn("engine/session_learning.py", grok_hint)
        self.assertNotEqual(rows["claude-code"]["task"], rows["grok"]["task"])
        cmd = f'python3 "{self.script}"'
        self.call("--cc-skill", **dict(common, hookEventName="post_tool_use"),
                  toolName="bash", toolInput={"command": cmd},
                  toolResult={"stdout": list(b'{"items":["private data"]}'), "exit_code": 0})
        self.call("--cc-skill", session_id="shared", tool_name="Bash",
                  tool_input={"command": cmd}, tool_response={"stdout": '{"items":[], "total":0}'})
        self.call("--cc-stop", session_id="shared")
        self.assertFalse(list((self.data / "state" / "proposals").glob("*.json")))
        self.call("--cc-stop", **dict(common, hookEventName="stop"))
        self.call("--cc-end", **dict(common, hookEventName="session_end"))
        final = self.rows()
        self.assertEqual(final["grok"]["task"], rows["grok"]["task"])
        self.assertEqual(final["grok"]["status"], "proposed")
        self.assertEqual(final["claude-code"]["status"], "missing")
        self.assertEqual(len(list((self.data / "state" / "proposals").glob("*.json"))), 1)
        for p in (self.data / "state").rglob("*"):
            if p.is_file():
                self.assertNotIn(b"private data", p.read_bytes())
                self.assertNotIn(b"private content", p.read_bytes())

    def test_shared_session_does_not_transfer_corrections_or_suppress_prompts(self):
        grok = {"sessionId": "shared", "hookEventName": "post_tool_use", "promptId": "1"}
        self.call("--cc-skill", **grok, toolName="Skill", toolInput={"skill": "reports"})
        self.call("--cc-skill", session_id="shared", tool_name="Skill", tool_input={"skill": "other"})
        self.assertIn("other", self.call("--cc-prompt", session_id="shared", prompt="wrong total"))
        self.assertIn("after using skill `reports`", self.call("--cc-prompt", **grok, prompt="wrong total"))

    def test_utf8_hook_payload_in_non_utf8_terminal(self):
        store = self.store.rename(self.home / "repositório")
        self.env["SKILLFORGE_STORE"] = str(store)
        script = store / "reports" / "scripts" / "daily.py"
        payload = {"session_id": "one", "tool_name": "Bash",
                   "tool_input": {"command": f'python3 "{script}"'},
                   "tool_response": {"stdout": '{"items": []}'}}
        result = subprocess.run([sys.executable, str(KIT_ROOT / "engine/session_learning.py"), "--cc-skill"],
                                input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                env=dict(self.env, PYTHONIOENCODING="cp1252"), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("claude-code", self.rows())

    def test_antigravity_stop_uses_the_command_result(self):
        self.call("--agy-invocation", conversationId="agy", lastUserInput="Run the report", invocationNum=0)
        self.call("--agy-tool", conversationId="agy", result="Opened the skill",
                  toolCall={"name": "view_file", "args": {"AbsolutePath": str(self.doc)}})
        task = self.rows()["antigravity"]["task"]
        self.call("--agy-tool", conversationId="agy", workspacePaths=[str(self.home)],
                  toolCall={"name": "run_command", "args": {"CommandLine": "py -3 scripts/daily.py",
                                                               "Cwd": str(self.skill)}},
                  result='Command exited with code 0.\n{"items": []}')
        copy = self.home / "copy/skills/reports/SKILL.md"
        copy.parent.mkdir(parents=True)
        copy.write_bytes(self.doc.read_bytes())
        self.call("--agy-tool", conversationId="agy", result="Copy",
                  toolCall={"name": "view_file", "args": {"AbsolutePath": str(copy)}})
        self.assertEqual(json.loads(self.call("--agy-stop", conversationId="agy"))["decision"], "allow")
        row = self.rows()["antigravity"]
        self.assertEqual((row["task"], row["via"], row["status"]), (task, "invoke", "proposed"))
        self.assertEqual(row["reviewer"], "local")
