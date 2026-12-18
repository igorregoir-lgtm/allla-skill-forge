"""Parity guards: files that describe the same thing must say the same thing.

Each test reads the second copy from its real source (the other manifest, the engine's own
parser, the bot's TypeScript) instead of repeating a literal here, so a change on one side
fails the suite until the other side follows.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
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


NEVER_BLOCK_RE = re.compile(r'f="([^"]+)"; \[ -f "\$f" \] && exec python3 "\$f" ((?:--[a-z-]+ ?)+)\|\| exit 0')


class CiTriggers(unittest.TestCase):
    """Branch protection requires the CI jobs by name; a skipped copy would satisfy it."""

    def test_every_pull_request_runs_every_job_and_none_is_skipped_by_event(self):
        ci = (KIT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertRegex(ci, r"(?m)^  pull_request:\s*$", "pull requests must trigger the workflow")
        self.assertRegex(ci, r"(?m)^  push:\n    branches: \[main\]$", "main must be checked after each merge")
        self.assertIsNone(re.search(r"(?m)^    if: .*github\.event", ci), "a job skipped by event reads as passing")


class StorefrontParity(unittest.TestCase):
    """What a plugin store shows and what the README leads with say the same thing."""

    def test_every_description_leads_with_the_readme_headline(self):
        readme = (KIT_ROOT / "README.md").read_text(encoding="utf-8")
        headline = re.search(r"<strong>([^<]+)</strong><br />", readme).group(1)
        market = _json(".claude-plugin/marketplace.json")
        descriptions = [
            _json("plugin.json")["description"],
            _json(".claude-plugin/plugin.json")["description"],
            market["plugins"][0]["description"],
        ]
        self.assertEqual(len(set(descriptions)), 1, "the three plugin descriptions differ")
        self.assertTrue(descriptions[0].startswith(headline), descriptions[0])
        self.assertIn(headline[0].lower() + headline[1:], market["description"])


class ClaudeHooksNeverBlock(unittest.TestCase):
    """RF-36: with the plugin root gone mid-session, every Claude Code hook exits 0."""

    # T-36, applied on 2026-12-15: every command runs through `sh -c` and exits 0 when the engine file is
    # missing, so a plugin root removed mid-session never blocks a prompt.
    def test_every_claude_hook_exits_0_when_the_plugin_root_is_gone(self):
        env = dict(os.environ, CLAUDE_PLUGIN_ROOT="/nonexistent/skill-forge-root")
        for command in _hook_commands(_json(".claude-plugin/hooks.json")):
            res = subprocess.run(["sh", "-c", command], input="{}", env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, command)

    @unittest.skipIf(os.name == "nt", "the hook runs python3, which Git Bash on Windows may not have")
    def test_a_plugin_folder_with_quotes_or_shell_characters_neither_blocks_nor_runs_anything(self):
        # Claude Code pastes ${CLAUDE_PLUGIN_ROOT} into the command text before the shell reads it,
        # and also exports the variable. With the folder pasted, a name such as O'Neil broke the
        # quoting of every hook (exit 2, which blocks the prompt) and `$(...)` in a name would run.
        with tempfile.TemporaryDirectory(prefix="skill-forge-hook-") as tmp:
            root = Path(tmp) / "o'neil plugin $(touch pwned)"
            (root / "engine").mkdir(parents=True)
            (root / "engine" / "session_learning.py").write_text(
                "import pathlib, sys\npathlib.Path(__file__).with_name('ran').write_text(' '.join(sys.argv[1:]))\n",
                encoding="utf-8")
            ran = root / "engine" / "ran"
            env = dict(os.environ, CLAUDE_PLUGIN_ROOT=str(root))
            for command in _hook_commands(_json(".claude-plugin/hooks.json")):
                pasted = command.replace("${CLAUDE_PLUGIN_ROOT}", str(root))
                if ran.exists():
                    ran.unlink()
                res = subprocess.run(["sh", "-c", pasted], input="{}", env=env, cwd=tmp,
                                     capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, pasted + "\n" + res.stderr)
                self.assertTrue(ran.is_file(), "the engine did not run: " + pasted)
            self.assertEqual(list(Path(tmp).rglob("pwned")), [], "a folder name was run as a command")


class HookParity(unittest.TestCase):
    def setUp(self):
        self.files = {
            "agy": _hook_commands(_json("hooks.json")),
            "cc": _hook_commands(_json(".claude-plugin/hooks.json")),
        }

    def _parse(self, command: str):
        argv = shlex.split(command)
        if argv[:2] == ["sh", "-c"] and len(argv) == 3:
            # The form that exits 0 when the plugin root is gone (RF-36, T-36).
            m = NEVER_BLOCK_RE.fullmatch(argv[2])
            self.assertIsNotNone(m, command)
            argv = ["python3", m.group(1)] + m.group(2).split()
        self.assertEqual(argv[0], "python3", command)
        script = re.sub(r"^(?:\./|\$CLAUDE_PLUGIN_ROOT/)", "", argv[1])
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

    def test_bot_and_engine_share_the_exit_codes(self):
        source = (BOT_LIB / "doctor.ts").read_text(encoding="utf-8")
        engine = (ENGINE / "exitcodes.py").read_text(encoding="utf-8")
        for name in ("EXIT_ERROR", "EXIT_REFUSED"):
            ts = re.search(r"export const %s = (\d+);" % name, source)
            py = re.search(r"^%s = (\d+)" % name, engine, re.M)
            self.assertIsNotNone(ts, "%s not found in doctor.ts" % name)
            self.assertIsNotNone(py, "%s not found in exitcodes.py" % name)
            self.assertEqual(ts.group(1), py.group(1), name)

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


DOC_FILES = (
    "README.md", "README.pt-BR.md", "rules/AGENTS.md", "steward-bot/AGENTS.md",
    "steward-bot/bot/instructions.md", "steward-bot/bot/tools/run_stocktake_audit.ts",
)


def _doc_texts():
    for rel in DOC_FILES:
        yield rel, (KIT_ROOT / rel).read_text(encoding="utf-8")
    for path in sorted((KIT_ROOT / "skills").glob("*/SKILL.md")):
        yield str(path.relative_to(KIT_ROOT)), path.read_text(encoding="utf-8")


class RuleParity(unittest.TestCase):
    """A rule the doctor enforces is quoted in many places; every quote must be the rule."""

    def _doctor_number(self, pattern: str) -> str:
        found = re.search(pattern, (ENGINE / "skills_doctor.py").read_text(encoding="utf-8"), re.M)
        self.assertIsNotNone(found, pattern)
        return found.group(1)

    def test_the_line_limit_is_one_number_everywhere(self):
        limit = self._doctor_number(r"^MAX_RECOMMENDED_LINES = (\d+)")
        ts = re.search(r"const MAX_RECOMMENDED_LINES = (\d+);",
                       (KIT_ROOT / "steward-bot/bot/tools/run_stocktake_audit.ts").read_text(encoding="utf-8"))
        self.assertEqual(ts.group(1) if ts else None, limit, "run_stocktake_audit.ts")
        quoted = []
        for rel, text in _doc_texts():
            for n in re.findall(r"\b(\d{3})`?\s*(?:lines|linhas)\b", text):
                quoted.append((rel, n))
        self.assertTrue(quoted, "no document quotes the line limit")
        self.assertEqual([q for q in quoted if q[1] != limit], [], "limit is %s" % limit)

    def test_the_description_minimum_is_one_number_everywhere(self):
        minimum = self._doctor_number(r"if len\(desc\) < (\d+):")
        quoted = [(rel, n) for rel, text in _doc_texts() for n in re.findall(r"description`?\s*\(?`?>=\s*(\d+)", text)]
        self.assertTrue(quoted, "no document quotes the description minimum")
        self.assertEqual([q for q in quoted if q[1] != minimum], [], "minimum is %s" % minimum)

    def test_the_readmes_publish_the_schedule_the_bot_runs(self):
        cron = re.search(r'cron: "([^"]+)"', (KIT_ROOT / "steward-bot/bot/schedules/weekly-stocktake.ts").read_text(encoding="utf-8"))
        self.assertIsNotNone(cron)
        for readme in ("README.md", "README.pt-BR.md"):
            self.assertIn("(`%s`)" % cron.group(1), (KIT_ROOT / readme).read_text(encoding="utf-8"), readme)


class ReadmeParity(unittest.TestCase):
    def test_both_readmes_publish_the_exit_codes_the_engine_defines(self):
        engine = (ENGINE / "exitcodes.py").read_text(encoding="utf-8")
        codes = sorted(set(re.findall(r"^EXIT_[A-Z]+ = (\d+)", engine, re.M)))
        self.assertEqual(codes, ["0", "1", "2"])
        for readme in ("README.md", "README.pt-BR.md"):
            text = (KIT_ROOT / readme).read_text(encoding="utf-8")
            published = re.findall(r"^\| `(\d+)` \|", text, re.M)
            self.assertEqual(published, codes, readme)


class LockfileGuard(unittest.TestCase):
    def test_the_bot_lockfile_is_present_and_no_gitignore_hides_it(self):
        self.assertTrue((KIT_ROOT / "steward-bot" / "package-lock.json").is_file())
        for ignore in (KIT_ROOT / ".gitignore", KIT_ROOT / "steward-bot" / ".gitignore"):
            lines = [ln.strip() for ln in ignore.read_text(encoding="utf-8").splitlines()]
            self.assertFalse(
                [ln for ln in lines if ln.endswith("package-lock.json")],
                "%s ignores the lockfile CI installs from" % ignore.relative_to(KIT_ROOT),
            )

    # Floors set by security advisories that the SDK's own ranges do not reach yet; the
    # `overrides` block in steward-bot/package.json is what holds them. A lockfile rebuilt
    # without it would bring the old copy back with no error, so the check reads what npm
    # resolved, not what package.json asks for.
    SECURITY_FLOORS = {
        "@opentelemetry/core": ((2, 8, 0), "GHSA-8988-4f7v-96qf"),
        "minimatch": ((11, 0, 8), "GHSA-g3hv-75wg-m249, GHSA-c859-jr93-m5j4"),
    }

    def test_no_resolved_copy_is_below_a_security_floor(self):
        lock = json.loads((KIT_ROOT / "steward-bot" / "package-lock.json").read_text(encoding="utf-8"))
        for name, (floor, advisory) in self.SECURITY_FLOORS.items():
            copies = {
                path: entry["version"]
                for path, entry in lock["packages"].items()
                if path == "node_modules/" + name or path.endswith("/node_modules/" + name)
            }
            self.assertTrue(copies, "%s left the lockfile: drop its floor here and in overrides" % name)
            low = {
                path: version
                for path, version in copies.items()
                if tuple(int(part) for part in version.split("-")[0].split(".")) < floor
            }
            self.assertFalse(
                low, "%s below %s (%s): %s" % (name, ".".join(map(str, floor)), advisory, low)
            )


SF_ROOT_RE = re.compile(r"^SF_ROOT=.*$", re.M)


def _env_order(function: str) -> list:
    """The environment variables a resolver of engine/paths.py reads, in the order it reads them."""
    source = (ENGINE / "paths.py").read_text(encoding="utf-8")
    body = re.search(r"^def %s\(.*?(?=^def |\Z)" % function, source, re.S | re.M).group(0)
    return re.findall(r'os\.environ\.get\("([A-Z_]+)"\)', body)


class KitRootSnippet(unittest.TestCase):
    """The shell line an agent copies to find the kit reads what engine/paths.py reads, in the same
    order, wherever it is printed. Two skills used to look only in ~/.skillforge/root, so a data
    folder set by SKILLFORGE_DATA or by the plugin host sent them to the wrong kit or to none."""

    def lines(self) -> dict:
        files = sorted((KIT_ROOT / "skills").glob("*/SKILL.md")) + [KIT_ROOT / "rules" / "AGENTS.md"]
        found = {}
        for path in files:
            matches = SF_ROOT_RE.findall(path.read_text(encoding="utf-8"))
            self.assertEqual(len(matches), 1, "%s: expected one SF_ROOT line" % path)
            found[path.relative_to(KIT_ROOT).as_posix()] = matches[0]
        return found

    def test_every_copy_reads_the_variables_of_the_engine_in_its_order(self):
        expected = _env_order("kit_root") + _env_order("data_dir")
        self.assertEqual(len(expected), 5, "engine/paths.py no longer reads three roots and two data folders")
        for where, line in self.lines().items():
            self.assertEqual(re.findall(r"\$\{([A-Z_]+):-", line), expected, where)
            self.assertIn('$HOME/.skillforge}}/root"', line, where)

    def test_the_four_skills_print_the_same_line(self):
        skills = {where: line for where, line in self.lines().items() if where.startswith("skills/")}
        self.assertEqual(len(skills), 4)
        self.assertEqual(len(set(skills.values())), 1, skills)

    def test_no_instruction_places_the_log_in_a_fixed_folder(self):
        # The log lives in the data folder, which SKILLFORGE_DATA or the plugin host can move.
        for where in list(self.lines()):
            self.assertNotIn("~/.skillforge/SKILL-LOG.md", (KIT_ROOT / where).read_text(encoding="utf-8"), where)


class SingleSource(unittest.TestCase):
    def _engine_files_matching(self, pattern: str) -> list:
        rx = re.compile(pattern, re.M)
        return sorted(p.name for p in ENGINE.glob("*.py") if rx.search(p.read_text(encoding="utf-8")))

    def test_exit_codes_are_defined_once(self):
        self.assertEqual(self._engine_files_matching(r"^EXIT_[A-Z]+\s*="), ["exitcodes.py"])

    def test_the_frontmatter_pattern_is_defined_once(self):
        self.assertEqual(self._engine_files_matching(r"^FM_RE\s*="), ["kit_io.py"])
        self.assertEqual(self._engine_files_matching(r're\.compile\(r"\\A---'), ["kit_io.py"])


if __name__ == "__main__":
    unittest.main()
