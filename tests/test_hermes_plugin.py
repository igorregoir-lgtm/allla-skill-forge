"""Exercise Hermes's public transform_tool_result interface without installing Hermes."""
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

PLUGIN = KIT_ROOT / "integrations" / "hermes" / "skill-forge"
TOKEN = "a0" * 16
LINE = ("[skill-forge] 1 pending skill proposal for review. 2026-12-04-improve-import-orders-2. "
        "Use --pending to see the full list. Only the person decides.")


class HermesPlugin(KitEnvCase):
    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location("hermes_skill_forge", PLUGIN / "__init__.py")
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        ctx = mock.Mock()
        plugin.register(ctx)
        hooks = dict(c.args for c in ctx.register_hook.call_args_list)
        self.hooks = hooks
        self.plugin = plugin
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

    def opening(self, **kwargs):
        event = dict(self.ids, platform="cli", is_first_turn=True, parent_session_id="",
                     user_message="private request", conversation_history=["private history"])
        return self.reminder(**dict(event, **kwargs))["context"]

    @staticmethod
    def response(**overrides):
        fields = {"automatic_notices": True, "count": 1, "reminder": "A1B2C3D4 · sample", "title": "private title"}
        return subprocess.CompletedProcess([], 0, json.dumps(dict(fields, **overrides)))

    def test_only_the_engine_can_supply_an_opening_reminder(self):
        self.install_sample()
        with mock.patch("subprocess.run", return_value=self.response()) as run, \
                self.assertLogs(self.plugin.__name__, level="INFO") as logs:
            first = self.opening()
            self.assertIn("A1B2C3D4 · sample", first)
            self.assertNotIn("private", first)
            self.assertIn("--reviewed", first)
            cmd, opts = run.call_args.args[0], run.call_args.kwargs
            self.assertEqual(cmd, [sys.executable, "-I", "-X", "utf8", str(KIT_ROOT / "engine/session_learning.py"),
                                   "--agent-reminder", "--agent", "hermes"])
            self.assertLessEqual(opts["timeout"], 3)
            self.assertEqual(opts["cwd"], self.home.resolve())
            self.assertEqual(opts["input"], "")
            for secret in ("private request", "private history", "session1:task:abc123"):
                self.assertNotIn(secret, repr(run.call_args))
            self.assertNotIn("A1B2C3D4", self.opening())
            self.assertNotIn("A1B2C3D4", self.opening(is_first_turn=False, turn_id="next"))
            self.assertIn("A1B2C3D4", self.opening(session_id="another session"))
            self.assertEqual(run.call_count, 2)
            self.hooks["on_session_finalize"](session_id="another session")
            self.assertEqual(run.call_count, 2)
        for word in ("sample", "private", "session1", "A1B2C3D4"):
            self.assertNotIn(word, str(logs.output))

        self.assertNotIn("delivered", str(logs.output))
        self.assertIn("result=context", str(logs.output))

    def test_direct_opening_checks_once_and_receipts_after_the_write_and_flush(self):
        self.install_sample()
        os.environ["HERMES_SESSION_ID"] = self.ids["session_id"]
        stream = io.StringIO()
        response = self.response(reminder=LINE, delivery=TOKEN)
        with mock.patch.object(sys, "stderr", stream), mock.patch.object(stream, "isatty", return_value=True), \
                mock.patch.object(stream, "flush", wraps=stream.flush) as flush, \
                mock.patch("subprocess.run") as run, self.assertLogs(self.plugin.__name__, level="INFO") as logs:
            def answer(cmd, **kwargs):
                if "--agent-reminder" in cmd:
                    return response
                self.assertEqual(stream.getvalue(), LINE + "\n")
                flush.assert_called_once()
                return subprocess.CompletedProcess([], 0, "{}")

            run.side_effect = answer
            context = self.opening()
            self.assertIn("--reviewed", context)
            self.assertIn("Do not repeat", context)
            self.assertNotIn(TOKEN, context)
            self.assertNotIn("private title", context)
            self.assertNotIn(LINE, self.opening())
            self.assertEqual(run.call_count, 2)
            lookup, receipt = run.call_args_list
            digest = hashlib.sha256(b"session1").hexdigest()
            key = "SKILLFORGE_HERMES_SESSION"
            self.assertEqual(lookup.kwargs["env"][key], digest)
            self.assertNotIn(key, os.environ)
            self.assertNotIn(key, receipt.kwargs.get("env") or {})
            self.assertEqual(lookup.args[0][-3:], ["--agent-reminder", "--agent", "hermes"])
            self.assertEqual(receipt.args[0][-6:], ["--notice-receipt", TOKEN, "--channel", "hermes",
                                                    "--outcome", "displayed"])
            for call in (lookup, receipt):
                self.assertEqual(call.kwargs["input"], "")
                self.assertEqual(call.kwargs["cwd"], self.home.resolve())
                self.assertLessEqual(call.kwargs["timeout"], 2)
                for secret in ("session1", "private request", "private history", LINE):
                    self.assertNotIn(secret, repr(call))
        self.assertIn("result=displayed", str(logs.output))
        for secret in (TOKEN, digest, "session1", "import-orders"):
            self.assertNotIn(secret, str(logs.output))

    def test_disconnected_history_still_prints_the_exact_summary_without_a_receipt(self):
        self.install_sample()
        line = ("[skill-forge] 4 pending skill proposals for review. 2026-12-04-new-orders, "
                "ABC12345, 2026-12-06-retire-old and 1 more. "
                "Use --pending to see the full list. Only the person decides.")
        with mock.patch.object(sys, "stderr", io.StringIO()) as stream, \
                mock.patch("subprocess.run", return_value=self.response(reminder=line, count=4, delivery=None)) as run:
            self.assertIn("--prepare-test", self.opening())
            self.opening()
            self.assertEqual(stream.getvalue(), line + "\n")
            run.assert_called_once()

    def test_silence_or_invalid_direct_notice_never_writes_or_sends_a_receipt(self):
        self.install_sample()
        for i, fields in enumerate((
            {"automatic_notices": False}, {"count": True}, {"count": 0}, {"count": 2},
            {"delivery": TOKEN.upper()}, {"delivery": ""}, {"delivery": []},
            {"reminder": LINE + "\nextra"}, {"reminder": LINE + "\x1b[2J"},
            {"reminder": LINE.replace("import-orders", "private title")},
            {"reminder": "private title", "delivery": None},
        )):
            reply = self.response(**dict({"delivery": TOKEN, "reminder": LINE}, **fields))
            with self.subTest(case=i), mock.patch.object(sys, "stderr", io.StringIO()) as stream, \
                    mock.patch("subprocess.run", return_value=reply) as run:
                context = self.opening(session_id=str(i))
                self.assertNotIn("private title", context)
                self.assertNotIn("import-orders", context)
                self.assertIn("--propose", context)
                self.assertEqual(stream.getvalue(), "")
                run.assert_called_once()

    def test_short_write_or_stdio_error_is_a_failure_and_never_breaks_assessment(self):
        self.install_sample()
        for index, failure in enumerate(("missing", "short", "error", "flush")):
            stream = mock.Mock(spec=io.StringIO)
            stream.isatty.return_value = True
            stream.fileno.side_effect = io.UnsupportedOperation()
            stream.write.return_value = len(LINE) if failure == "short" else len(LINE) + 1
            if failure == "error":
                stream.write.side_effect = BrokenPipeError()
            if failure == "flush":
                stream.flush.side_effect = OSError()
            if failure == "missing":
                stream = None
            with self.subTest(case=failure), mock.patch.object(sys, "stderr", stream), \
                    mock.patch("subprocess.run", side_effect=[self.response(reminder=LINE, delivery=TOKEN),
                                                              subprocess.TimeoutExpired("receipt", 2)]) as run:
                for _ in range(2):
                    self.assertIn("--reviewed", self.opening(session_id=str(index)))
                self.assertEqual(run.call_count, 2)
                self.assertEqual(run.call_args.args[0][-2:], ["--outcome", "failed"])

    def pipe_probe(self, target, timeout=10, *, silent=False):
        probe = """
import importlib.util, json, logging, sys, time
if len(sys.argv) > 2:
    logging.basicConfig(level=logging.INFO)
spec = importlib.util.spec_from_file_location("plugin", sys.argv[1])
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
record = json.load(sys.stdin)
receipts = []
def send(flag, event, *args, **kwargs):
    if flag == "--agent-reminder":
        return record
    if flag == "--notice-receipt":
        receipts.append(args[-1])
    return {}
plugin._send = send
start = time.monotonic()
result = plugin._reminder(session_id="probe", turn_id="test", platform="cli", is_first_turn=True)
print(json.dumps({"receipts": receipts, "seconds": time.monotonic() - start,
                  "review": "--reviewed" in result["context"]}))
"""
        record = self.response(reminder=LINE, delivery=TOKEN) if not silent else self.response(count=0, reminder="")
        flags = ["log-to-stderr"] if hasattr(target, "fileno") else []
        return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", probe, str(PLUGIN / "__init__.py"), *flags],
                              env=self.env, cwd=self.home, input=record.stdout,
                              stdout=subprocess.PIPE, stderr=target, encoding="utf-8", check=True, timeout=timeout)

    def test_real_stderr_pipe_merge_and_discard_keep_stream_json_intact(self):
        self.install_sample()
        for target, expected in ((subprocess.PIPE, "emitted"), (subprocess.STDOUT, "failed"),
                                 (subprocess.DEVNULL, "failed")):
            with self.subTest(target=target):
                result = self.pipe_probe(target)
                self.assertEqual(json.loads(result.stdout)["receipts"], [expected])
                if target == subprocess.PIPE:
                    self.assertEqual(result.stderr, LINE + "\n")

    @unittest.skipIf(os.name == "nt", "POSIX job control")
    def test_background_terminal_with_tostop_never_receives_a_write(self):
        import termios

        self.install_sample()
        stream = mock.Mock()
        stream.isatty.return_value = True
        stream.fileno.return_value = 55
        with mock.patch.object(sys, "stderr", stream), mock.patch.object(os, "tcgetpgrp", return_value=5), \
                mock.patch.object(os, "getpgrp", return_value=10), \
                mock.patch.object(os, "fstat", return_value=mock.Mock(st_mode=0o020000)), \
                mock.patch.object(termios, "tcgetattr", return_value=[0, 0, 0, termios.TOSTOP]):
            self.assertEqual(self.plugin._emit(LINE), "failed")
            stream.write.assert_not_called()

    def test_broken_pipe_is_a_confirmed_failure(self):
        self.install_sample()
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as sink:
            result = self.pipe_probe(sink)
        self.assertEqual(json.loads(result.stdout)["receipts"], ["failed"])

    def test_full_stderr_pipe_never_stalls_the_turn_or_triggers_a_second_notice(self):
        self.install_sample()
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as source:
            with os.fdopen(writer, "wb") as sink:
                # Fill only the fixture. Give the plugin a normal blocking pipe with no active reader.
                if os.name == "nt":
                    import ctypes
                    import msvcrt

                    size = ctypes.c_ulong()
                    handle = ctypes.c_void_p(msvcrt.get_osfhandle(reader))
                    self.assertTrue(ctypes.windll.kernel32.GetNamedPipeInfo(handle, None, None,
                                                                            ctypes.byref(size), None))
                    self.assertGreater(size.value, 0)
                    filled = os.write(writer, b"x" * size.value)
                else:
                    os.set_blocking(writer, False)
                    filled = 0
                    try:
                        while True:
                            filled += os.write(writer, b"x" * 4096)
                    except BlockingIOError:
                        os.set_blocking(writer, True)
                self.assertGreater(filled, 0)
                result = self.pipe_probe(sink, timeout=4)
                empty = self.pipe_probe(sink, timeout=4, silent=True)
                self.assertTrue(json.loads(empty.stdout)["review"])
                if os.name != "nt" or sys.version_info >= (3, 12):
                    self.assertTrue(os.get_blocking(writer))
            report = json.loads(result.stdout)
            self.assertTrue(report["review"])
            self.assertLess(report["seconds"], 2)
            self.assertEqual(report["receipts"], [])
            self.assertEqual(source.read(), b"x" * filled)

    def test_skip_subagents_nonlocal_clients_resumes_and_incomplete_events(self):
        self.install_sample()
        with mock.patch("subprocess.run", return_value=self.response()) as run:
            for kwargs in ({"platform": "telegram"}, {"platform": ""}, {"parent_session_id": "parent"},
                           {"turn_id": ""}, {"session_id": []}, {"is_first_turn": "false"}, {"is_first_turn": False}):
                self.assertIn("--propose", self.opening(**kwargs))
            run.assert_not_called()
            self.assertIn("A1B2C3D4", self.opening())

    def test_simultaneous_first_calls_share_one_lookup(self):
        self.install_sample()
        started, release = Event(), Event()

        def lookup(*args, **kwargs):
            started.set()
            release.wait(5)
            return self.response()

        with mock.patch("subprocess.run", side_effect=lookup) as run, ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.opening)
            try:
                self.assertTrue(started.wait(2))
                self.assertNotIn("A1B2C3D4", pool.submit(self.opening).result(timeout=2))
            finally:
                release.set()
            self.assertIn("A1B2C3D4", first.result(timeout=2))
            run.assert_called_once()

    def test_empty_suppressed_or_unavailable_reminder_cannot_be_filled_from_memory(self):
        self.install_sample()
        for i, outcome in enumerate((
            self.response(count=0, reminder=""), self.response(automatic_notices=False),
            self.response(automatic_notices="false"), self.response(count=0), self.response(count=True),
            self.response(reminder=["A1B2C3D4"]), self.response(reminder=" "),
            subprocess.CompletedProcess([], 0, "bad json"), subprocess.CompletedProcess([], 0, "{}"),
            subprocess.TimeoutExpired("engine", 2), OSError("unavailable"),
        )):
            with self.subTest(case=i), mock.patch("subprocess.run", side_effect=[outcome]) as run:
                for _ in range(2):
                    context = self.opening(session_id=str(i))
                    self.assertNotIn("A1B2C3D4", context)
                    self.assertIn("memory", context)
                    self.assertIn("catalog", context)
                    self.assertIn("--propose", context)
                    self.assertIn("--prepare-test", context)
                run.assert_called_once()

    def test_silent_use_preserves_review_and_test_preparation(self):
        self.install_sample()
        record = {"automatic_notices": False, "additional_context": "Review this result and prepare a test."}
        with mock.patch.object(self.plugin, "_send", return_value=record):
            result = self.call({"success": True, "name": "count", "skill_dir": str(self.skill)})
            context = json.loads(result)["skill_forge"]
            self.assertIn(record["additional_context"], context)
            self.assertIn("automatic_notices", context)
            self.assertIn("automatic_notices", self.reminder()["context"])
            self.assertIn("--reviewed", self.reminder()["context"])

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

    def install_sample(self):
        self.store = (self.home / "custom catalog").resolve()
        self.skill = self.store / "count"
        self.script = self.skill / "scripts" / "count.py"
        self.script.parent.mkdir(parents=True)
        self.script.write_text("raise AssertionError('never execute observed code')", encoding="utf-8")
        (self.skill / "SKILL.md").write_text("---\nname: count\ndescription: count seats\n---\n", encoding="utf-8")
        self.env.update(SKILLFORGE_STORE=str(self.store), TERMINAL_CWD=str(self.home.resolve()))
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_only_uses_of_the_installed_script_reach_the_engine(self):
        self.install_sample()
        with mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, '{"additional_context":"Check the totals"}')
            result = {"output": "Total: 4", "exit_code": 0}
            for args in ({"command": f'python3 -B "{self.script}" --private="omit me"'},
                         {"command": 'cd "custom catalog/count" && python3 scripts/count.py'},
                         {"command": 'python3 scripts/count.py', "workdir": str(self.skill)}):
                transformed = self.call(result, "terminal", args)
                self.assertEqual(json.loads(transformed), dict(result, skill_forge="Check the totals"))
                cmd, opts = run.call_args.args[0], run.call_args.kwargs
                self.assertEqual(cmd[-1], "--hermes-tool")
                payload = json.loads(opts["input"])
                self.assertEqual(set(payload), {"session_id", "turn_id", "command", "cwd", "output", "exit_code"})
                self.assertIn(self.script.as_posix(), payload["command"])
                self.assertEqual(payload["turn_id"], self.ids["turn_id"])
                self.assertEqual(payload["output"], result["output"])
                self.assertNotIn("omit me", repr(run.call_args))
            failure = {"exit_code": 1, "output": "Error: " + "a" * 25000}
            self.call(failure, "terminal", args, status="error")
            payload = json.loads(run.call_args.kwargs["input"])
            self.assertEqual(payload["exit_code"], 1)
            self.assertLessEqual(len(payload["output"]), 8000)
            self.assertTrue(payload["output"].startswith("Error: "))
            self.call({"exit_code": 0, "output": "a" * 8001}, "terminal", args)
            self.assertEqual(json.loads(run.call_args.kwargs["input"])["output"], "")
            run.reset_mock()
            for cmd in ("echo scripts/count.py", "cat scripts/count.py", "python3 scripts/count.py | sort",
                        "python3 scripts/count.py; echo hello", "python3 scripts/missing.py",
                        "python3 -c 'print(5)'", "python3 scripts/count.py && true"):
                self.assertIsNone(self.call(result, "terminal", dict(args, command=cmd)))
            self.assertIsNone(self.call(result, "terminal", dict(args, background=True)))
            self.assertIsNone(self.call(dict(result, session_id="active"), "terminal", args))
            self.assertIsNone(self.call(dict(result, exit_code=True), "terminal", args))
            run.assert_not_called()

    def test_post_turn_and_shutdown_only_review_the_relevant_turn_once(self):
        self.install_sample()
        with mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "{}")
            stop = self.hooks["post_llm_call"]
            stop(**self.ids, assistant_response="never forwarded")
            run.assert_not_called()
            self.call({"success": True, "name": "count", "skill_dir": str(self.skill)})
            stop(session_id="unrelated", turn_id=self.ids["turn_id"], assistant_response="other")
            stop(**self.ids, user_message="private", conversation_history=["private"], assistant_response="Corrected")
            self.hooks["on_session_end"](**self.ids)
            self.hooks["on_session_finalize"](session_id=self.ids["session_id"])
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.args[0][-1], "--hermes-stop")
            self.assertEqual(json.loads(run.call_args.kwargs["input"]), dict(self.ids, response="Corrected"))

    def test_interruption_without_turn_id_still_delivers_the_execution(self):
        self.install_sample()
        for name in ("on_session_end", "on_session_finalize"):
            with self.subTest(hook=name), mock.patch("subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, "{}")
                self.call({"output": "Total: 4", "exit_code": 0}, "terminal",
                          {"command": 'python3 scripts/count.py', "workdir": str(self.skill)})
                self.hooks[name](session_id=self.ids["session_id"], interrupted=True)
                self.assertEqual(run.call_count, 2)
                self.assertEqual(json.loads(run.call_args.kwargs["input"]), dict(self.ids, response=""))

    def test_direct_writes_protect_the_used_skill_and_allow_copies(self):
        self.install_sample()
        guard = self.hooks["pre_tool_call"]
        resolver = SimpleNamespace(_resolve_or_none=lambda path, task_id, **kw: path,
                                   _collect_v4a_header_paths=lambda patch: ([], [], [str(self.script)]))
        copy = self.home / "scratch" / "count" / "scripts" / "count.py"
        manager = SimpleNamespace(_find_skill=lambda name: {
            "path": self.skill if name == "skill-forge/count" else copy.parent.parent})
        with mock.patch.dict(sys.modules, {"tools.file_tools": resolver, "tools.skill_manager_tool": manager}), \
                mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "{}")
            self.assertIsNone(guard("patch", {"path": str(self.script)}, **self.ids))
            self.call({"success": True, "name": "count", "skill_dir": str(self.skill)})
            for tool, args in (("patch", {"path": str(self.script)}),
                               ("write_file", {"path": str(self.skill / "new.md")}),
                               ("patch", {"mode": "patch", "patch": "move"}),
                               ("skill_manage", {"operations": [{"action": "edit", "name": "skill-forge/count"}]})):
                with self.subTest(tool=tool, args=args):
                    veto = guard(tool, args, **self.ids)
                    self.assertEqual(veto["action"], "block")
                    self.assertIn("--propose", veto["message"])
                    self.assertIn("copy", veto["message"])
            self.assertIsNone(guard("write_file", {"path": str(copy)}, **self.ids))
            self.assertIsNone(guard("skill_manage", {"name": "count", "action": "patch"}, **self.ids))
            self.assertIsNone(guard("patch", {"path": str(self.script)}, **dict(self.ids, turn_id="other")))
            self.assertIsNone(guard("terminal", {"command": "python3 script.py"}, **self.ids))
            self.hooks["post_llm_call"](**self.ids)
            self.assertIsNone(guard("patch", {"path": str(self.script)}, **self.ids))

    def test_direct_read_by_command_never_transmits_the_document(self):
        self.install_sample()
        with mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "{}")
            args = {"command": 'cat "custom catalog/count/SKILL.md"'}
            self.call({"output": "private document", "exit_code": 0}, "terminal", args)
            self.assertEqual(json.loads(run.call_args.kwargs["input"]), dict(self.ids, skill="count", via="read"))
            self.assertNotIn("private document", repr(run.call_args))

    def test_windows_command_shapes_and_interpreter_relative_script(self):
        self.install_sample()
        with mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "{}")
            for command, cwd in ((r'& "python.exe" -B ".\scripts\count.py"', self.skill),
                                 (r'py -3 .\scripts\count.py', self.skill),
                                 ('cd scripts && python count.py', self.skill),
                                 ('python count.py', self.script.parent)):
                run.reset_mock()
                with self.subTest(command=command):
                    self.call({"output": "Total: 4", "exit_code": 0}, "terminal",
                              {"command": command, "workdir": str(cwd)})
                    self.assertEqual(run.call_count, 1)
                    self.assertIn(self.script.as_posix(), json.loads(run.call_args.kwargs["input"])["command"])

    def test_same_name_in_a_working_copy_never_becomes_the_installed_skill(self):
        self.install_sample()
        copy = self.home / "tmp" / "skills" / "count"
        copy.mkdir(parents=True)
        (copy / "SKILL.md").write_text("Disposable copy", encoding="utf-8")
        with mock.patch("subprocess.run") as run:
            self.call({"success": True, "name": "count", "skill_dir": str(copy)})
            self.call({"content": "Disposable copy"}, "read_file", {"path": str(copy / "SKILL.md")})
            self.hooks["on_session_end"](**self.ids)
            run.assert_not_called()

    def test_browsing_does_not_freeze_maintenance_and_execution_does_protect_active_skill(self):
        self.install_sample()
        guard = self.hooks["pre_tool_call"]
        resolver = SimpleNamespace(_resolve_or_none=lambda path, task_id: path)
        patch = {"path": str(self.script)}
        with mock.patch.dict(sys.modules, {"tools.file_tools": resolver}), mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "{}")
            self.call({"content": "text"}, "read_file", {"path": str(self.skill / "SKILL.md")})
            self.assertIsNone(guard("patch", patch, **self.ids))
            self.call({"output": "Total: 4", "exit_code": 0}, "terminal",
                      {"command": 'python3 scripts/count.py', "workdir": str(self.skill)})
            self.assertEqual(guard("patch", patch, **self.ids)["action"], "block")

    def test_regular_stop_failure_allows_one_shutdown_recovery(self):
        self.install_sample()
        with mock.patch("subprocess.run") as run:
            ok = subprocess.CompletedProcess([], 0, "{}")
            run.side_effect = [ok, subprocess.TimeoutExpired("local", 5), subprocess.CompletedProcess([], 0, "")]
            self.call({"success": True, "name": "count", "skill_dir": str(self.skill)})
            self.hooks["post_llm_call"](**self.ids, assistant_response="a" * 10000)
            self.hooks["on_session_end"](**self.ids)
            self.hooks["on_session_finalize"](session_id=self.ids["session_id"])
            self.assertEqual(run.call_count, 3)
            self.assertLessEqual(len(json.loads(run.call_args_list[1].kwargs["input"])["response"]), 8000)
            self.assertEqual(json.loads(run.call_args.kwargs["input"]), dict(self.ids, response=""))
