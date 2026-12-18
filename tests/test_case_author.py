"""Probe the optional test author without consulting a real Codex installation."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import test_author

DOC = "Reenvios não ocupam vagas. Private fixture: \n--output-schema other.json".encode()
MODULE = "scripts/seats.py"
SCRIPTS = {MODULE: b"def seats(ids): return len(set(ids))"}
CODE = "def check(document, module):\n    return module.seats(['A', 'A']) == 1\n"
REPLY = {"ready": True, "target": MODULE, "code": CODE}


class Author(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.bin = self.home / "Aplicações locais"
        self.bin.mkdir()
        self.cli = self.program("codex.exe" if os.name == "nt" else "codex")
        env = mock.patch.dict(os.environ, {"PATH": str(self.bin), "UNRELATED": "private"})
        env.start()
        self.addCleanup(env.stop)
        self.real_run = subprocess.run
        runner = mock.patch.object(test_author.subprocess, "run")
        self.run_author = runner.start()
        self.addCleanup(runner.stop)

    def program(self, name):
        path = self.bin / name
        path.touch()
        path.chmod(0o700)
        return path

    def respond(self, contents):
        def run(argv, *, cwd, **kwargs):
            dst = Path(cwd) / argv[argv.index("--output-last-message") + 1]
            dst.write_bytes(contents)
            return subprocess.CompletedProcess(argv, 0)
        self.run_author.side_effect = run

    def test_fixed_command_only_input_on_stdin_and_output_never_executed(self):
        source = "raise RuntimeError('must not execute')\n" + CODE
        self.respond(json.dumps(dict(REPLY, code=source)).encode())
        self.assertEqual(test_author.generate(DOC, SCRIPTS), (source.encode(), MODULE))
        self.run_author.assert_called_once()
        args, kwargs = self.run_author.call_args
        argv, = args
        self.assertEqual(argv[:2], [str(self.cli), "exec"])
        self.assertEqual(argv[-1], "-")
        self.assertEqual(argv[argv.index("--sandbox") + 1], "read-only")
        self.assertTrue({"--ignore-user-config", "--ephemeral", "--skip-git-repo-check"} <= set(argv))
        self.assertNotIn("other.json", repr(argv))
        self.assertNotIn(MODULE, repr(argv))
        self.assertFalse(kwargs.get("shell", False))
        self.assertNotIn("UNRELATED", kwargs["env"])
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertGreater(kwargs["timeout"], 0)
        self.assertFalse(Path(kwargs["cwd"]).exists())
        payload = json.loads(kwargs["input"].decode())
        self.assertEqual(payload["document"], DOC.decode())
        self.assertEqual(payload["scripts"], {MODULE: SCRIPTS[MODULE].decode()})

    def test_real_child_reads_utf8_and_writes_schema_reply_without_shell_or_account(self):
        stub = self.bin / "Autoria local.py"
        stub.write_text(
            """import json, sys
from pathlib import Path

def option(flag):
    return Path(sys.argv[sys.argv.index(flag) + 1])

assert sys.argv[1] == 'exec' and sys.argv[-1] == '-'
payload = json.loads(sys.stdin.buffer.read())
assert 'não ocupam' in payload['document']
schema = json.loads(option('--output-schema').read_bytes())
assert not schema['additionalProperties']
assert set(schema['required']) == {'ready', 'code', 'target'}
target, = payload['scripts']
assert target in schema['properties']['target']['enum']
case = {'ready': True, 'code': 'def check(document, module): return module.seats([]) == 0', 'target': target}
option('--output-last-message').write_text(json.dumps(case), encoding='utf-8')
""", encoding="utf-8")
        self.run_author.side_effect = self.real_run
        with mock.patch.object(test_author, "_command", return_value=[sys.executable, "-I", "-B", str(stub)]):
            source, target = test_author.generate(DOC, SCRIPTS)
        self.assertIn(b"module.seats([]) == 0", source)
        self.assertEqual(target, MODULE)

    def test_reject_redirected_reply(self):
        def redirect(argv, *, cwd, **kwargs):
            root = Path(cwd)
            target = root / argv[argv.index("--output-last-message") + 1]
            private = root / "private"
            private.write_bytes(json.dumps(REPLY).encode())
            os.link(private, target)
            return subprocess.CompletedProcess(argv, 0)
        self.run_author.side_effect = redirect
        with self.assertRaises(ValueError):
            test_author.generate(DOC, SCRIPTS)

    def test_no_script_needed_for_prose(self):
        self.respond(json.dumps(dict(REPLY, target="")).encode())
        self.assertEqual(test_author.generate(DOC, {}), (CODE.encode(), ""))

    def test_reject_unlisted_targets_ambiguous_bad_or_empty_replies(self):
        for answer in (dict(REPLY, target="scripts/other.py"), dict(REPLY, target="../seats.py"),
                       dict(REPLY, target=[]), dict(REPLY, ready=1), dict(REPLY, ready=False),
                       dict(REPLY, code=" "), dict(REPLY, code="x" * 65537),
                       dict(REPLY, private="unexpected"), [], "private"):
            self.respond(json.dumps(answer).encode())
            with self.subTest(answer=answer), self.assertRaises(ValueError) as error:
                test_author.generate(DOC, SCRIPTS)
            self.assertNotIn("private", str(error.exception))
        for raw in (b'{"private":1,"private":2}', b"\xff", b"bad", b"x" * 500000,
                    b'{"private":' + b"[" * 3000 + b"]" * 3000 + b"}"):
            self.respond(raw)
            with self.assertRaises(ValueError) as error:
                test_author.generate(DOC, SCRIPTS)
            self.assertNotIn("private", str(error.exception))

    def test_no_output_failed_process_timeout_and_unavailable_do_not_expose_diagnostics(self):
        for result in (subprocess.CompletedProcess([], 1, stderr=b"private"), subprocess.CompletedProcess([], 0),
                       OSError("private"), subprocess.TimeoutExpired("private", 1)):
            self.run_author.side_effect = [result]
            with self.assertRaisesRegex(ValueError, "Codex") as error:
                test_author.generate(DOC, SCRIPTS)
            self.assertNotIn("private", str(error.exception))
        self.run_author.reset_mock()
        self.cli.unlink()
        with self.assertRaisesRegex(ValueError, "Codex"):
            test_author.generate(DOC, SCRIPTS)
        self.run_author.assert_not_called()

    def test_reject_cwd_even_when_explicit_in_path(self):
        with mock.patch.object(Path, "cwd", return_value=self.bin.resolve()), self.assertRaises(ValueError):
            test_author.generate(DOC, SCRIPTS)
        self.run_author.assert_not_called()

    def test_lookup_errors_do_not_include_paths(self):
        for failure in (OSError("private"), RuntimeError("private"), ValueError("private")):
            with mock.patch.object(os, "get_exec_path", side_effect=failure), self.assertRaises(ValueError) as error:
                test_author.generate(DOC, SCRIPTS)
            self.assertNotIn("private", str(error.exception))
        self.run_author.assert_not_called()

    def test_windows_prefers_exe_then_launches_npm_via_node_without_cmd(self):
        exe = self.program("codex.exe")
        self.program("codex.cmd")
        self.assertEqual(test_author._command(windows=True), [str(exe)])
        exe.unlink()
        with self.assertRaises(ValueError):
            test_author._command(windows=True)
        node = self.program("node.exe")
        script = self.bin / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        script.parent.mkdir(parents=True)
        script.touch()
        self.assertEqual(test_author._command(windows=True), [str(node), str(script)])
