"""Parity guards: files that describe the same thing must say the same thing.

Each test reads the second copy from its real source (the other manifest, the engine's own
parser, the bot's TypeScript) instead of repeating a literal here, so a change on one side
fails the suite until the other side follows.
"""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

from kit_env import KIT_ROOT, KitEnvCase

ENGINE = KIT_ROOT / "engine"
BOT_LIB = KIT_ROOT / "steward-bot" / "bot" / "lib"
HOOK_SCRIPT = "engine/session_learning.py"
HOOK_FLAG_RE = re.compile(r"--(?:agy|cc)-[a-z]+")


def _json(rel: str) -> dict:
    return json.loads((KIT_ROOT / rel).read_text(encoding="utf-8"))


def _author(manifest: dict) -> str:
    author = manifest.get("author")
    return author.get("name", "") if isinstance(author, dict) else str(author or "")


def _hook_commands(node) -> list:
    """Every `command` string in a hooks file, whatever the agent's nesting."""
    found = []
    if isinstance(node, dict):
        if isinstance(node.get("command"), str):
            found.append(node["command"])
        for value in node.values():
            found.extend(_hook_commands(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_hook_commands(value))
    return found


def _engine_hook_flags() -> set:
    out = subprocess.run(
        [sys.executable, str(ENGINE / "session_learning.py"), "--help"],
        capture_output=True, text=True, check=True,
    ).stdout
    return set(HOOK_FLAG_RE.findall(out))


class ManifestParity(unittest.TestCase):
    def test_both_manifests_and_the_marketplace_name_one_plugin(self):
        agy = _json("plugin.json")
        cc = _json(".claude-plugin/plugin.json")
        market = _json(".claude-plugin/marketplace.json")
        self.assertEqual(agy["name"], cc["name"])
        self.assertEqual([p["name"] for p in market["plugins"]], [cc["name"]])
        self.assertEqual(agy["version"], cc["version"])
        self.assertRegex(cc["version"], r"^\d+\.\d+\.\d+$")
        for key in ("homepage", "repository"):
            self.assertEqual(agy[key], cc[key], key)
        self.assertEqual(_author(agy), _author(cc))


class HookParity(unittest.TestCase):
    def setUp(self):
        self.files = {
            "agy": _hook_commands(_json("hooks.json")),
            "cc": _hook_commands(_json(".claude-plugin/hooks.json")),
        }

    def _parse(self, command: str):
        argv = shlex.split(command)
        self.assertEqual(argv[0], "python3", command)
        script = re.sub(r"^(?:\./|\$\{CLAUDE_PLUGIN_ROOT\}/)", "", argv[1])
        return script, argv[2:]

    def test_every_hook_runs_the_engine_with_one_flag_it_defines(self):
        defined = _engine_hook_flags()
        self.assertTrue(defined, "the engine's --help lists no hook flags")
        wired = []
        for agent, commands in self.files.items():
            self.assertTrue(commands, "%s hooks file has no command" % agent)
            for command in commands:
                script, args = self._parse(command)
                self.assertEqual(script, HOOK_SCRIPT, command)
                self.assertTrue((KIT_ROOT / script).is_file(), script)
                self.assertEqual(len(args), 1, command)
                self.assertTrue(args[0].startswith("--%s-" % agent), "%s flag in the %s file" % (args[0], agent))
                wired.append(args[0])
        self.assertEqual(len(wired), len(set(wired)), "a hook flag is wired twice: %s" % wired)
        self.assertEqual(set(wired), defined, "wired and defined hook flags differ")


class BotEngineParity(KitEnvCase):
    def test_bot_and_engine_default_to_one_data_directory(self):
        py = re.search(r'Path\.home\(\)\s*/\s*"(\.[\w-]+)"', (ENGINE / "paths.py").read_text(encoding="utf-8"))
        ts = re.search(r'os\.homedir\(\),\s*"(\.[\w-]+)"', (BOT_LIB / "engine.ts").read_text(encoding="utf-8"))
        self.assertIsNotNone(py, "default data directory not found in paths.py")
        self.assertIsNotNone(ts, "default data directory not found in engine.ts")
        self.assertEqual(py.group(1), ts.group(1))

    def test_bot_reads_the_summary_line_doctor_prints(self):
        source = (BOT_LIB / "doctor.ts").read_text(encoding="utf-8")
        literal = re.search(r"const SUMMARY_RE =\s*/(.+)/;", source)
        self.assertIsNotNone(literal, "SUMMARY_RE not found in doctor.ts")
        summary_re = re.compile(literal.group(1))

        store = self.home / "store"
        (store / "good-skill").mkdir(parents=True)
        (store / "good-skill" / "SKILL.md").write_text(
            "---\nname: good-skill\ndescription: A valid skill used to check the doctor summary line.\n---\n"
            + "line\n" * 600,
            encoding="utf-8",
        )
        (store / "bad-skill").mkdir()
        (store / "bad-skill" / "SKILL.md").write_text(
            "---\nname: other-name\ndescription: A skill whose frontmatter name does not match.\n---\n",
            encoding="utf-8",
        )
        run = self.run_py("skills_doctor.py", "--store", str(store), "--no-globals")
        match = summary_re.search(run.stdout + run.stderr)
        self.assertIsNotNone(match, run.stdout + run.stderr)
        self.assertEqual(match.groups(), ("2", "1", "1"))
        for prefix in re.findall(r'startsWith\("(\[[A-Z]+\])"\)', source):
            self.assertIn("\n  " + prefix, run.stdout, prefix)


class LockfileGuard(unittest.TestCase):
    def test_the_bot_lockfile_is_present_and_no_gitignore_hides_it(self):
        self.assertTrue((KIT_ROOT / "steward-bot" / "package-lock.json").is_file())
        for ignore in (KIT_ROOT / ".gitignore", KIT_ROOT / "steward-bot" / ".gitignore"):
            lines = [ln.strip() for ln in ignore.read_text(encoding="utf-8").splitlines()]
            self.assertFalse(
                [ln for ln in lines if ln.endswith("package-lock.json")],
                "%s ignores the lockfile CI installs from" % ignore.relative_to(KIT_ROOT),
            )


class SingleSource(unittest.TestCase):
    def _engine_files_matching(self, pattern: str) -> list:
        rx = re.compile(pattern, re.M)
        return sorted(p.name for p in ENGINE.glob("*.py") if rx.search(p.read_text(encoding="utf-8")))

    def test_exit_codes_are_defined_once(self):
        self.assertEqual(self._engine_files_matching(r"^EXIT_[A-Z]+\s*="), ["exitcodes.py"])

    def test_the_frontmatter_pattern_is_defined_once(self):
        self.assertEqual(self._engine_files_matching(r"^FM_RE\s*="), ["skill_match.py"])
        self.assertEqual(self._engine_files_matching(r're\.compile\(r"\\A---'), ["skill_match.py"])


if __name__ == "__main__":
    unittest.main()
