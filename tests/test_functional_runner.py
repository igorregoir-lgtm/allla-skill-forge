"""Only locally registered, unchanged tests may run against the installed skill."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import functional_tests as runner  # noqa: E402


class FunctionalRunner(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home.resolve() / "skills"
        self.skill = self.store / "workshop"
        self.skill.mkdir(parents=True)
        self.doc = self.skill / "SKILL.md"
        self.doc.write_text("Count each registration once.", encoding="utf-8")
        self.project = self.home.resolve() / "My project"
        self.project.mkdir()
        self.test_script = self.project / "check seats.py"
        self.marker = self.project / "observed"
        self.registry = self.data.resolve() / "functional-tests.json"
        self.env["SKILLFORGE_STORE"] = str(self.store)
        self.env["PRIVATE_VALUE"] = "keep-me-private"
        self.env.pop("SKILLFORGE_LOG", None)
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def register(self, code, name="default", timeout=30):
        script = self.test_script if name == "default" else self.project / (name + ".py")
        script.write_text(code, encoding="utf-8")
        return runner.register("workshop", str(script), name, timeout)

    def test_absence_is_explicit_and_has_no_effects(self):
        self.assertEqual(runner.run(self.skill), {"status": "not_configured", "tests": [], "retryable": False})
        self.assertFalse(self.registry.exists())
        self.assertFalse(self.registry.with_suffix(".json.lock").exists())

    def test_isolated_python_gets_the_exact_installed_file_without_agent_secrets(self):
        saved = self.register("""import sys, os
from pathlib import Path
assert sys.flags.isolated and sys.dont_write_bytecode
assert not os.getenv("PRIVATE_VALUE")
assert Path(__file__) == Path(sys.argv[0]) == Path.cwd() / "check seats.py"
assert len(sys.argv) == 2 and Path(sys.argv[1]).is_absolute()
assert Path(sys.argv[1]).read_text() == "Count each registration once."
assert __name__ == "__main__"
print("private output")
print("private error", file=sys.stderr)
Path("observed").write_text(sys.argv[1])
""")
        self.assertEqual(saved["sha256"], hashlib.sha256(self.test_script.read_bytes()).hexdigest())
        self.assertEqual(saved["name"], "default")
        self.assertEqual(saved["timeout"], 30)
        self.assertEqual(saved["script"], str(self.test_script))
        self.assertEqual(runner.list_tests("workshop"), [saved])
        report = runner.run(self.skill)
        self.assertEqual(Path(self.marker.read_text()), self.doc)
        self.assertEqual(report["status"], "passed")
        self.assertFalse(report["retryable"])
        test, = report["tests"]
        self.assertEqual((test["status"], test["exit_code"], test["sha256"]), ("passed", 0, saved["sha256"]))
        self.assertGreaterEqual(test["duration_ms"], 0)
        for secret in ("private output", "private error", "keep-me-private", "My project", "check seats.py"):
            self.assertNotIn(secret, json.dumps(report))

    def test_scope_and_removal(self):
        self.register("raise SystemExit(1)")
        self.register("raise SystemExit(0)", "second")
        self.assertEqual(runner.list_tests("another-skill"), [])
        other = self.home.resolve() / "other"
        with mock.patch.dict(os.environ, {"SKILLFORGE_STORE": str(other)}):
            self.assertEqual(runner.list_tests("workshop"), [])
        runner.unregister("workshop", "default")
        self.assertEqual([t["name"] for t in runner.list_tests("workshop")], ["second"])
        runner.unregister("workshop", "second")
        self.assertEqual(runner.run(self.skill)["status"], "not_configured")

    def test_registration_expands_native_temp_name_but_refuses_linked_parent(self):
        # Use the original TEMP spelling, including Windows short names, before resolve().
        original = self.home / "My project" / self.test_script.name
        original.write_text("raise SystemExit(0)", encoding="utf-8")
        saved = runner.register("workshop", str(original))
        self.assertEqual(Path(saved["script"]), original.resolve(strict=True))
        self.assertEqual(runner.run(self.skill)["status"], "passed")
        alias = self.home / "linked project"
        alias.symlink_to(self.project, target_is_directory=True)
        with self.assertRaises(ValueError):
            runner.register("workshop", str(alias / original.name))
        self.assertEqual(runner.list_tests("workshop"), [saved])

    def test_expansion_cannot_change_the_test_file(self):
        self.test_script.write_text("raise SystemExit(0)", encoding="utf-8")
        with mock.patch.object(Path, "resolve", return_value=self.doc), self.assertRaises(ValueError):
            runner._windows_script_path(self.test_script)

    def test_collect_every_result_but_do_not_retry_a_functional_failure(self):
        self.register("raise SystemExit(1)")
        self.register("raise SystemExit(75)", "temporary")
        self.register("raise SystemExit(0)", "success")
        report = runner.run(self.skill)
        self.assertEqual(report["status"], "failed")
        self.assertEqual({t["name"]: (t["status"], t["exit_code"]) for t in report["tests"]},
                         {"default": ("failed", 1), "temporary": ("error", 75), "success": ("passed", 0)})
        self.assertFalse(report["retryable"])

    def test_timeout_and_temporary_exit_are_retryable(self):
        self.register("import time\ntime.sleep(30)", timeout=1)
        self.register("raise SystemExit(75)", "temporary")
        report = runner.run(self.skill)
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["retryable"])
        self.assertEqual({t["exit_code"] for t in report["tests"]}, {None, 75})
        self.assertIn("timeout", [t["reason"] for t in report["tests"]])

    def test_unpinned_code_is_never_executed(self):
        self.register("raise SystemExit(0)")
        self.test_script.write_text("from pathlib import Path\nPath('observed').touch()", encoding="utf-8")
        for missing in (False, True):
            if missing:
                self.test_script.unlink()
            report = runner.run(self.skill)
            self.assertEqual(report["status"], "error")
            self.assertFalse(report["retryable"])
            self.assertEqual(report["tests"][0]["status"], "not_run")
            self.assertNotIn("My project", json.dumps(report))
            self.assertFalse(self.marker.exists())

    def test_invalid_path_is_reported_without_leaking_it_or_skipping_other_checks(self):
        self.register("raise SystemExit(0)")
        self.register("raise SystemExit(0)", "second")
        data = json.loads(self.registry.read_text(encoding="utf-8"))
        entries = next(iter(data["stores"].values()))["workshop"]
        entries["default"]["script"] = str(self.project / "private\0check.py")
        self.registry.write_text(json.dumps(data), encoding="utf-8")
        report = runner.run(self.skill)
        self.assertEqual(report["status"], "error")
        self.assertFalse(report["retryable"])
        self.assertEqual([t["status"] for t in report["tests"]], ["not_run", "passed"])
        self.assertNotIn("private", json.dumps(report))
        self.assertNotIn("My project", json.dumps(report))

    def test_launch_errors_are_sanitized_and_only_transient_errors_can_retry(self):
        self.register("raise SystemExit(0)")
        for error, retry in ((OSError(errno.EAGAIN, "private"), True), (ValueError("private"), False)):
            with self.subTest(error=error), mock.patch.object(subprocess, "run", side_effect=error):
                report = runner.run(self.skill)
                self.assertEqual(report["status"], "error")
                self.assertIs(report["retryable"], retry)
                self.assertEqual(report["tests"][0]["status"], "not_run")
                self.assertNotIn("private", json.dumps(report))

    def test_lock_and_log_cannot_redirect_registration(self):
        lock = self.registry.with_suffix(".json.lock")
        self.marker.write_bytes(b"unchanged")
        lock.symlink_to(self.marker)
        with self.assertRaises(ValueError):
            self.register("raise SystemExit(0)")
        self.assertEqual(self.marker.read_bytes(), b"unchanged")
        lock.unlink()
        for log in (self.registry, lock, self.test_script):
            with mock.patch.dict(os.environ, {"SKILLFORGE_LOG": str(log)}), self.assertRaises(ValueError):
                self.register("raise SystemExit(0)")
        self.assertFalse(self.registry.exists())

    def test_swapping_file_between_validation_and_process_start_does_not_run_new_bytes(self):
        self.register("raise SystemExit(42)")
        real = subprocess.run

        def swap(*args, **kwargs):
            self.test_script.write_text("from pathlib import Path\nPath('observed').touch()", encoding="utf-8")
            return real(*args, **kwargs)

        with mock.patch.object(subprocess, "run", side_effect=swap) as called:
            report = runner.run(self.skill)
            called.assert_called_once()
        self.assertEqual(report["tests"][0]["exit_code"], 42)
        self.assertFalse(self.marker.exists())

    def test_store_paths_invalid_names_timeouts_and_links_are_refused(self):
        source = self.skill / "check.py"
        source.write_text("raise SystemExit(0)", encoding="utf-8")
        self.test_script.write_bytes(source.read_bytes())
        for name in ("../escape", "", "bad\nname", "a" * 65):
            with self.subTest(name=name), self.assertRaises(ValueError):
                runner.register("workshop", str(self.test_script), name)
        for timeout in (0, 301, True, "60", 1.5):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                runner.register("workshop", str(self.test_script), timeout=timeout)
        alias = self.project / "alias.py"
        alias.symlink_to(source)
        hardlink = self.project / "other.py"
        os.link(source, hardlink)
        for script in (source, alias, hardlink, self.doc):
            with self.subTest(script=script), self.assertRaises(ValueError):
                runner.register("workshop", str(script))
        self.assertFalse(self.registry.exists())

    def test_linked_or_malformed_registry_is_not_a_missing_configuration(self):
        other = self.project / "test file"
        other.write_text('{"version":1,"stores":{}}', encoding="utf-8")
        self.registry.symlink_to(other)
        self.assertEqual(runner.run(self.skill)["status"], "error")
        with self.assertRaises(ValueError):
            self.register("raise SystemExit(0)")
        self.registry.unlink()
        for malformed in ('{"bad":', '{"version":1,"stores":{},"stores":{}}', '[]'):
            self.registry.write_text(malformed, encoding="utf-8")
            self.assertEqual(runner.run(self.skill)["status"], "error")
            with self.assertRaises(ValueError):
                self.register("raise SystemExit(0)")
            self.assertEqual(self.registry.read_text(), malformed)

    def test_a_link_substituted_after_registration_is_not_trusted_even_with_equal_bytes(self):
        self.register("from pathlib import Path\nPath('observed').touch()")
        other = self.test_script.rename(self.project / "different.py")
        self.test_script.symlink_to(other)
        report = runner.run(self.skill)
        self.assertEqual(report["status"], "error")
        self.assertEqual(report["tests"][0]["status"], "not_run")
        self.assertFalse(self.marker.exists())
