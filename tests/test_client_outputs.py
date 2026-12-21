"""Replay client responses against a disposable store. No client or script runs."""

import importlib.util
import json
import os
import sys
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import outcome_review
import tool_events


class ClientOutputs(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = (self.home / "My skills").resolve()
        self.folder = self.store / "dispatch"
        self.script = self.folder / "scripts" / "daily.py"
        self.script.parent.mkdir(parents=True)
        self.script.write_text("raise AssertionError('must never run')", encoding="utf-8")
        self.rules = "Required JSON fields: package, count, unit.\n"
        (self.folder / "SKILL.md").write_bytes(self.rules.encode())
        self.env.update(SKILLFORGE_STORE=str(self.store), TERMINAL_CWD=str(self.store))
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.text = '{"package":"ç-private","count":3}\n'
        self.raw = list(self.text.encode())
        self.command = "python3 dispatch/scripts/daily.py"

    def events(self, result, client="grok", command=None, **extra):
        command = command or self.command
        if client == "grok":
            body = {"toolName": "run_terminal_command", "toolInput": {"command": command}, "toolResult": result}
        elif client == "antigravity":
            body = {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}, "result": result}
        else:
            body = {"tool_name": "Bash", "tool_input": {"command": command}, "tool_response": result}
        return tool_events.tool_events(client, dict(body, cwd=str(self.store), **extra))

    def check_fields(self, events, code=0):
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["code"], code)
        facts = outcome_review.observe("task", "dispatch", events[0])
        self.assertEqual(facts.get("finding"), {"kind": "fields", "actual": 2, "expected": 3})
        self.assertNotIn("private", str(facts))

    def test_grok_raw_output_wins_even_when_empty_or_malformed(self):
        result = {
            "output": self.raw,
            "total_bytes": len(self.raw),
            "output_for_prompt": "exit: 0\nother",
            "exit_code": 0,
        }
        self.check_fields(self.events(result))
        result.update(output_for_prompt="exit: 0\n" + self.text)
        for raw in (
            [],
            self.raw[:5] + [500],
            list(self.text.replace("ç", "\xff").encode("latin1")),
            list(b'{"package":1,"count":2,"unit":"kg"}'),
        ):
            with self.subTest(raw=raw):
                events = self.events(dict(result, output=raw, total_bytes=len(raw)))
                self.assertNotIn("finding", outcome_review.observe("task", "dispatch", events[0]))

    def test_grok_counts_utf8_bytes_without_summary_header(self):
        text = json.dumps(json.loads(self.text), ensure_ascii=False, indent=2)
        total = len(text.encode())
        for header in ("", "exit: 0\r\n"):
            result = {"output_for_prompt": header + text, "total_bytes": total}
            if not header:
                result["exit_code"] = 0
            self.check_fields(self.events(result))
            self.assertFalse(self.events(dict(result, total_bytes=len(text)))[0]["output"])
        for output in (self.text, self.raw):
            self.assertFalse(
                self.events({"output": output, "total_bytes": len(self.raw) + 1, "exit_code": 0})[0]["output"]
            )

    def test_antigravity_removes_only_its_own_frame(self):
        frame = "Command exited with code 0.\r\n\r\nCommand output:\r\n"
        self.check_fields(self.events(frame + self.text, "antigravity"))
        self.check_fields(self.events({"stdout": self.text}, "claude-code"), None)
        for text in ("warning\n" + self.text, self.text + self.text, "Command output:\n" + self.text):
            event = self.events(frame + text, "antigravity")[0]
            self.assertNotIn("finding", outcome_review.observe("task", "dispatch", event))

    def test_failure_status_wins_over_success(self):
        for result in (
            {"output": self.raw, "exit_code": 0, "output_for_prompt": "exit: 1\n" + self.text},
            {"exit_code": 7, "output_for_prompt": "exit: 0\n" + self.text},
        ):
            event = self.events(result)[0]
            self.assertTrue(outcome_review.observe("task", "dispatch", event).get("failure"))

    def test_no_observation_for_unfinished_output_or_failed_read(self):
        for extra in (
            {"truncated": True},
            {"outputTruncated": True},
            {"signal": 9},
            {"isBackground": True},
            {"status": "running"},
            {"status": "pending"},
            {"status": "failed"},
            {"status": "error"},
            {"status": "cancelled"},
        ):
            with self.subTest(extra=extra):
                result = {"output": self.raw, "exit_code": 0}
                self.assertFalse(self.events(dict(result, **extra)))
                self.assertFalse(self.events(result, **extra))
        body = {"cwd": str(self.store), "tool_name": "Read", "tool_input": {"file_path": "dispatch/SKILL.md"}}
        for extra in ({"exit_code": 2}, {"metadata": {"exitCode": 1}}, {"signal": 9}):
            self.assertFalse(tool_events.tool_events("claude-code", dict(body, tool_response=extra)))

    def test_directory_listing_must_end_in_the_installed_document(self):
        command = "ls -la dispatch/ && cat dispatch/SKILL.md"
        text = "SKILL.md\r\nscripts\r\n" + self.rules.rstrip()
        self.assertEqual(
            self.events({"stdout": text}, "claude-code", command), [{"skill": "dispatch", "via": "read"}]
        )
        for value in (text[:-1], text + "more", self.rules):
            self.assertFalse(self.events({"stdout": value}, "claude-code", command))

    def test_isolate_first_output_without_inheriting_final_status(self):
        for client, command, tail in (
            (
                "claude-code",
                'cd dispatch && python3 scripts/daily.py; echo "--- verify:"; python3 -c "\nprint(3)"',
                "--- verify:\n3",
            ),
            (
                "grok",
                self.command + '; echo "---CSV---"; cat rows.csv; echo "---code"; cat source',
                "---CSV---\n3\n---code\nsource",
            ),
            (
                "claude-code",
                r'py -3 .\dispatch\scripts\daily.py; echo "---CSV---"; cat rows.csv',
                "---CSV---\r\n3",
            ),
        ):
            with self.subTest(client=client, command=command):
                result = {"stdout": self.text + tail, "exit_code": 0}
                events = self.events(result, client, command)
                self.check_fields(events, None)
                self.assertTrue(outcome_review.observe("task", "dispatch", events[0])["individual_status_unknown"])

    def test_envelope_metadata_and_hermes_status_must_agree(self):
        body = {"output": self.text, "exit_code": 0}
        for extra in ({"metadata": {"truncated": True}}, {"tool_result_truncated": True},
                      {"tool_input_truncated": True}, {"metadata": {"exit_code": 2}}):
            with self.subTest(extra=extra):
                for event in self.events(body, **extra):
                    self.assertNotIn("finding", outcome_review.observe("task", "dispatch", event))
        plugin = self.hermes()
        data = dict(body, metadata={"exitCode": 2})
        with mock.patch.object(plugin, "_command", return_value=(self.folder, self.script)):
            found = plugin._terminal({"command": self.command}, data, "ok")
            self.assertTrue(not found or found[1]["exit_code"] == 2)
        with mock.patch.object(plugin, "_command", return_value=(self.folder, None)):
            self.assertIsNone(plugin._terminal({"command": "cat dispatch/SKILL.md"}, data, "ok"))

    def test_no_ambiguous_compound_commands(self):
        cmd = self.command + '; echo "---CSV---"; cat rows.csv'
        text = self.text + "---CSV---\n3"
        for command, output, extra in (
            (cmd, text + "\n---CSV---\nx", {}),
            (cmd, text, {"stderr": "error"}),
            (cmd, text, {"exit_code": 1}),
            (cmd, "Error: failed\n" + text, {}),
            (cmd, self.text, {}),
            (cmd.replace("; echo", " & echo"), text, {}),
            (cmd + " && other", text, {}),
            (cmd.replace("rows.csv", "$(echo rows.csv)"), text, {}),
            (cmd + '; echo "---other"; cat rows.csv', "---other\n" + text, {}),
            ("ls; " + cmd, text, {}),
        ):
            with self.subTest(command=command):
                self.assertFalse(self.events(dict(stdout=output, **extra), "claude-code", command))

    def test_verified_count_only_for_global_uniqueness(self):
        self.script.write_text(
            'rows = [r["reference"] for r in items]\n'
            'print("References:", ", ".join(rows))\nprint("Count:", len(rows))',
            encoding="utf-8",
        )
        event = self.events({"stdout": "References: A, B, A\nCount: 3", "exit_code": 0})[0]
        rules = self.folder / "SKILL.md"
        rules.write_text("Reference is unique.", encoding="utf-8")
        facts = outcome_review.observe("task", "dispatch", event)
        self.assertEqual((facts["observed_items"], facts["observed_distinct"]), (3, 2))
        self.assertTrue(outcome_review.current("dispatch", facts))
        for rule in (
            "Reference is unique in the class.",
            "Na região, reference é única.",
            "Reference é única. Códigos repetidos são permitidos.",
            "No rule for the list.",
        ):
            with self.subTest(rule=rule):
                rules.write_text(rule, encoding="utf-8")
                self.assertFalse(outcome_review.current("dispatch", facts))
                observed = outcome_review.observe("task", "dispatch", event)
                self.assertNotIn("observed_distinct", observed)
                self.assertNotIn("finding", observed)

    def test_unlabelled_list_requires_single_unambiguous_source_and_output(self):
        (self.folder / "SKILL.md").write_text("Reference is unique.", encoding="utf-8")
        program = 'rows = [r["reference"] for r in items]\nprint(", ".join(rows))\nprint("Count:", len(rows))'
        event = self.events({"stdout": "A, B, A\nCount: 3", "exit_code": 0})[0]
        self.script.write_text(program, encoding="utf-8")
        self.assertEqual(outcome_review.observe("task", "dispatch", event)["observed_distinct"], 2)
        two_lists = dict(event, output="X, X, X\n" + event["output"])
        self.assertNotIn("finding", outcome_review.observe("task", "dispatch", two_lists))
        program = program.replace('print("Count:', 'rows = [r["reference"] for r in others]\nprint("Count:')
        self.script.write_text(program, encoding="utf-8")
        self.assertNotIn("finding", outcome_review.observe("task", "dispatch", event))

    def hermes(self):
        path = KIT_ROOT / "integrations/hermes/skill-forge/__init__.py"
        spec = importlib.util.spec_from_file_location("hermes_forge", path)
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        return plugin

    def test_hermes_hints_only_existing_references_inside_the_skill(self):
        plugin = self.hermes()
        (self.folder / "policy.md").write_text("file contents never requested", encoding="utf-8")
        (self.store / "outside.md").write_text("private", encoding="utf-8")
        content = (
            "See [policy](policy.md), \x60scripts/daily.py\x60, \x60../outside.md\x60 and \x60missing.md\x60."
        )
        for name, result in (
            (
                "skill_view",
                {"skill_dir": str(self.folder), "success": True, "name": "dispatch", "content": content},
            ),
            ("read_file", {"path": str(self.folder / "SKILL.md"), "content": content}),
        ):
            with mock.patch.object(plugin, "_send", return_value={"additional_context": "Review"}) as send:
                output = plugin._transform(name, {}, json.dumps(result), status="ok", session_id="s", turn_id="t")
                hint = json.loads(output)["skill_forge"]
                self.assertIn(str(self.script), hint)
                self.assertIn(str(self.folder / "policy.md"), hint)
                for token in ("outside.md", "missing.md", "file contents"):
                    self.assertNotIn(token, hint)
                self.assertNotIn("policy.md", repr(send.call_args))

    def test_hermes_does_not_drop_truncation_markers_in_forwarding(self):
        plugin = self.hermes()
        with mock.patch.object(plugin, "_send") as send:
            for extra in ({"truncated": True}, {"signal": 9}, {"total_bytes": len(self.raw) + 1}):
                result = json.dumps(dict(output=self.text, exit_code=0, **extra))
                plugin._transform(
                    "terminal", {"command": self.command}, result, status="ok", session_id="s", turn_id="t"
                )
            send.assert_not_called()
