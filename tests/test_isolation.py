"""The suite never reads a setting of the machine that runs it (tests/kit_env.py).

The owner of a real installation exports SKILLFORGE_LOG, and git exports GIT_DIR to the hooks
it runs. Either one, inherited by a test, sends the engine or `git init` to real files.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

# What KitEnvCase sets itself; anything else with these prefixes came from the machine.
OWNED = {"SKILLFORGE_ROOT", "SKILLFORGE_DATA", "SKILLFORGE_STORE", "SKILLFORGE_TEST_AUTHOR",
         "SKILLFORGE_REHEARSAL", "SKILLFORGE_NOTICE", "PLUGIN_ROOT", "PLUGIN_DATA"}
ENGINE_PREFIXES = ("SKILLFORGE_", "PLUGIN_", "CLAUDE_PLUGIN_")


class Isolation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="skill-forge-machine-")
        self.addCleanup(self.tmp.cleanup)
        self.machine = Path(self.tmp.name)

    def case_started_with(self, settings: dict) -> KitEnvCase:
        case = KitEnvCase("run_py")
        with mock.patch.dict(os.environ, settings):
            case.setUp()
        self.addCleanup(case.doCleanups)
        return case

    def test_engine_settings_of_the_machine_do_not_reach_the_tests(self):
        real_log = self.machine / "SKILL-LOG.md"
        real_log.write_text("# the owner's real log\n", encoding="utf-8")
        case = self.case_started_with({
            "SKILLFORGE_LOG": str(real_log),
            "SKILLFORGE_LOG_PROMPTS": "1",
            "SKILLFORGE_PYTHON": "/elsewhere/python",
            "SKILLFORGE_TEST_AUTHOR": "codex",
            "CLAUDE_PLUGIN_ROOT": "/elsewhere/plugin",
            "CLAUDE_PLUGIN_DATA": "/elsewhere/plugin-data",
            "PLUGIN_OPTION_TEAM": "private",
            "HERMES_HOME": str(self.machine / "private-profile"),
        })
        leaked = sorted(k for k in case.env if k.startswith(ENGINE_PREFIXES) and k not in OWNED)
        self.assertEqual(leaked, [], "settings of this machine reached the tests")
        self.assertEqual(case.env["SKILLFORGE_TEST_AUTHOR"], "off")
        self.assertNotIn("HERMES_HOME", case.env)
        res = subprocess.run(
            [sys.executable, "-c", "import paths; print(paths.skill_log_path())"],
            cwd=str(KIT_ROOT / "engine"), env=case.env, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(Path(res.stdout.strip()), (case.data / "SKILL-LOG.md").resolve())
        self.assertEqual(real_log.read_text(encoding="utf-8"), "# the owner's real log\n")

    def test_a_repository_exported_by_a_git_hook_is_never_touched(self):
        without_git = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        real = self.machine / "real-repository"
        subprocess.run(["git", "init", "-q", str(real)], env=without_git, check=True)
        before = (real / ".git" / "config").read_bytes()
        case = self.case_started_with({"GIT_DIR": str(real / ".git"), "GIT_WORK_TREE": str(real)})
        repo = case.home / "repo"
        repo.mkdir()
        for args in (["init", "-q"], ["config", "user.name", "Tester"]):
            subprocess.run(["git", "-C", str(repo)] + args, env=case.env, check=True, capture_output=True)
        self.assertTrue((repo / ".git").is_dir(), "the test repository was created somewhere else")
        self.assertEqual((real / ".git" / "config").read_bytes(), before, "a test wrote to the real repository")

    def test_the_tests_that_run_inside_this_process_write_nothing_on_the_machine(self):
        # They do not start from KitEnvCase: one of them used to rebuild the router index in the
        # real data folder, ~/.skillforge or the plugin's, pointing it at a throwaway store.
        home = self.machine / "home"
        plugin_data = self.machine / "plugin-data"
        home.mkdir()
        plugin_data.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith(ENGINE_PREFIXES)}
        env.update(HOME=str(home), USERPROFILE=str(home), PLUGIN_DATA=str(plugin_data))
        res = subprocess.run([sys.executable, "-m", "unittest", "-q", "test_telemetry_growth", "test_router_ranking"],
                             cwd=str(KIT_ROOT / "tests"), env=env, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        self.assertEqual(sorted(p.name for p in plugin_data.iterdir()), [], "written to the plugin's data folder")
        self.assertFalse((home / ".skillforge").exists(), "written under the home folder")


if __name__ == "__main__":
    unittest.main()
