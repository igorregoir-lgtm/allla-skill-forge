"""A disposable review process may close as soon as its decision returns."""
import json
import os
import sys
import time
from pathlib import Path
from unittest import mock

import test_auto_apply as auto
from kit_env import KIT_ROOT, KitEnvCase, read_json_while_replaced

sys.path.insert(0, str(KIT_ROOT / "engine"))
import kit_io
import session_learning as engine


class BackgroundPaths(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "other store"
        self.file = self.store / "invoices/SKILL.md"
        self.file.parent.mkdir(parents=True)
        self.file.write_text(auto.BODY, encoding="utf-8")
        self.project = self.home / "temporary checkout"
        self.project.mkdir()
        self.state = self.home / "custom state"
        self.log = self.home / "logs/history.md"
        self.log.parent.mkdir()
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_STATE=str(self.state),
                        SKILLFORGE_LOG=str(self.log))
        self.case = {"kind": "steps", "input": "Before import", "ordered": ["Check order IDs", auto.LINE]}
        self.args = ("--propose", "--skill", "invoices", "--title", "Count once",
                     "--text", "Avoid repeated orders.", "--instruction",
                     "\n".join([self.case["input"], *self.case["ordered"]]))

    def test_missing_case_argument_never_falls_back_to_a_content_check(self):
        for flag in ("--acceptance-from", "--acceptance-python", "--acceptance-target"):
            with self.subTest(flag=flag):
                r = self.run_py("session_learning.py", *self.args, flag, "")
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(flag, r.stderr)
        self.assertFalse((self.state / "ledger.jsonl").exists())

    def test_worker_pins_profiles_and_temp_but_keeps_hermes_absolute_only(self):
        keys = ("HOME", "USERPROFILE", "CODEX_HOME", "TMPDIR", "TEMP", "TMP")
        self.env.update(dict.fromkeys(keys, ".."), HERMES_HOME="relative")
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(engine.subprocess, "Popen") as popen:
            engine._launch_worker()
        child = popen.call_args.kwargs["env"]
        for key in keys:
            self.assertEqual(Path(child[key]), Path.cwd().parent.resolve(), key)
        with mock.patch.dict(os.environ, child, clear=True), self.assertRaisesRegex(ValueError, "HERMES_HOME"):
            engine.paths.global_tool_targets()

    def test_default_log_link_does_not_strand_the_job_as_a_destination_mismatch(self):
        self.env.pop("SKILLFORGE_LOG")
        self.log.touch()
        (self.data / "SKILL-LOG.md").symlink_to(self.log)
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(engine.subprocess, "Popen") as popen:
            destination = engine._destination()
            engine._launch_worker()
        with mock.patch.dict(os.environ, popen.call_args.kwargs["env"], clear=True):
            self.assertEqual(engine._destination(), destination)
            with self.assertRaisesRegex(ValueError, "unsafe link"):
                engine.auto_apply._log_path(self.file.parent)

    def start(self):
        case = self.project / "acceptance case.json"
        case.write_text(json.dumps(self.case), encoding="utf-8")
        r = self.run_py("session_learning.py", *self.args, "--acceptance-from", case.name, cwd=self.project)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.slug = r.stdout.split("proposal saved: ")[1].split()[0]
        # Simulate a review app launched in a disposable folder with relative settings.
        keys = ("SKILLFORGE_STORE", "SKILLFORGE_STATE", "SKILLFORGE_DATA", "SKILLFORGE_LOG",
                "HOME", "USERPROFILE")
        relative = {k: os.path.relpath(self.env[k], self.project) for k in keys}
        # Hold the installer's lock so no check can run before the folder disappears.
        with kit_io.exclusive_lock(self.state / ".application.lock"), mock.patch.dict(self.env, relative):
            r = self.run_py("session_learning.py", "--decide", self.slug, *auto.DECISION, "--background",
                            "--json", cwd=self.project)
            self.assertEqual(r.returncode, 0, r.stderr)
            receipt = json.loads(r.stdout)
            self.assertEqual(receipt["status"], "accepted")
            self.assertEqual(receipt["application"]["state"], "queued")
            case.unlink()
            self.project.rmdir()

    def result(self):
        end = time.monotonic() + 25
        while time.monotonic() < end:
            prop = read_json_while_replaced(self.state / "proposals" / (self.slug + ".json"))
            if prop.get("applied") or prop.get("application", {}).get("error"):
                break
            time.sleep(0.05)
        else:
            self.fail("detached process did not finish")
        r = self.run_py("session_learning.py", "--receipt", self.slug, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_closing_project_keeps_installed_profiles_data_store_state_and_log(self):
        linked = self.run_py("skills_link.py")
        self.assertEqual(linked.returncode, 0, linked.stderr + linked.stdout)
        self.start()
        receipt = self.result()
        self.assertTrue(receipt["applied"], receipt)
        self.assertTrue(receipt["effect_verified"], receipt)
        self.assertNotIn("recovered_links", receipt["application"])
        self.assertEqual(len(receipt["application"]["links"]), 5)
        self.assertTrue((self.home / ".hermes/skills/skill-forge/invoices/SKILL.md").samefile(self.file))
        self.assertEqual(self.log.read_text(encoding="utf-8").count(self.slug), 1)
        self.assertTrue((self.data / "skill-match-index.json").exists())
        self.assertEqual(self.file.read_text(encoding="utf-8").count(auto.LINE), 1)

    def test_background_preserves_the_linked_log_refusal(self):
        other = self.home / "other.md"
        other.write_text("unchanged", encoding="utf-8")
        self.log.symlink_to(other)
        self.start()
        receipt = self.result()
        self.assertFalse(receipt["applied"])
        self.assertIn("linked change log", receipt["application"]["error"])
        self.assertEqual(other.read_text(encoding="utf-8"), "unchanged")
        self.assertEqual(self.file.read_text(encoding="utf-8"), auto.BODY)
