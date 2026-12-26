"""Shared isolated environment for the kit's tests (never touches the real user HOME)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Optional

KIT_ROOT = Path(__file__).resolve().parent.parent


def _find_bash() -> str:
    """Git's bash on Windows. A plain "bash" there is often WSL's launcher in System32, which
    answers in UTF-16 that no Linux distribution is installed and never runs install.sh."""
    if os.name != "nt":
        return "bash"
    git = shutil.which("git")
    if git:
        for candidate in (Path(git).parent / "bash.exe", Path(git).parent.parent / "bin" / "bash.exe"):
            if candidate.is_file():
                return str(candidate)
    return "bash"


BASH = _find_bash()


def read_json_while_replaced(path: Path, *, attempts: int = 40, pause: float = 0.05) -> dict:
    """Reads a JSON file that another process may be replacing right now. os.replace gives a reader
    the old file or the new one, but on Windows opening the file at the instant of the swap is
    refused with PermissionError. That refusal passes on its own, so the read is tried again, a
    bounded number of times. A file that stays refused is still an error, and nothing else is
    tried again."""
    left = max(attempts, 1)
    while True:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            left -= 1
            if left <= 0:
                raise
            time.sleep(pause)

# Settings of the machine that runs the suite. SKILLFORGE_LOG would point the engine at the owner's
# real SKILL-LOG.md, and git exports GIT_DIR to the hooks it runs, which would send every
# `git init` of a test to the real repository. None of them reaches a test.
MACHINE_PREFIXES = ("SKILLFORGE_", "PLUGIN_", "CLAUDE_PLUGIN_", "GIT_", "HERMES_HOME")
# A suite started by an agent would credit that agent with every proposal the tests write.
MACHINE_PREFIXES += ("CLAUDECODE", "CLAUDE_CODE_", "CODEX_", "ANTIGRAVITY_", "GROK_", "CURSOR_", "HERMES_SESSION")


class KitEnvCase(unittest.TestCase):
    """Runs every engine script against a throwaway HOME and data directory."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="skill-forge-test-")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.data = Path(self.tmp.name) / "data"
        self.home.mkdir()
        self.data.mkdir()
        for rel in (".claude", ".codex", ".grok", ".gemini/config", ".hermes/skills"):
            (self.home / rel).mkdir(parents=True, exist_ok=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(MACHINE_PREFIXES)}
        self.env["HOME"] = str(self.home)
        # Python reads the home folder from USERPROFILE on Windows and ignores HOME there.
        self.env["USERPROFILE"] = str(self.home)
        self.env["SKILLFORGE_ROOT"] = str(KIT_ROOT)
        self.env["SKILLFORGE_DATA"] = str(self.data)
        # Keep the queue local even if a test switches both features on.
        self.env["SKILLFORGE_REHEARSAL"] = "1"
        # Disposable suites must never start a developer's authenticated test author.
        self.env["SKILLFORGE_TEST_AUTHOR"] = "off"
        # Nor open a notice on the screen of whoever runs them.
        self.env["SKILLFORGE_NOTICE"] = "off"
        self.env["SKILLFORGE_STORE"] = str(KIT_ROOT / "skills")
        self.env["PLUGIN_ROOT"] = str(KIT_ROOT)
        self.env["PLUGIN_DATA"] = str(self.data)
        # git reads its user settings from HOME, which is the throwaway one, or from XDG_CONFIG_HOME.
        self.env.pop("XDG_CONFIG_HOME", None)
        self.env["GIT_CONFIG_NOSYSTEM"] = "1"

    def run_py(self, script: str, *args: str, stdin_text: str = "",
               cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(KIT_ROOT / "engine" / script)] + list(args),
            input=stdin_text,
            cwd=cwd,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def invoice_repository(self) -> Path:
        """The application under review lives outside both the kit and its data files."""
        project = Path(self.tmp.name) / "invoice-app"
        if not project.exists():
            (project / ".git").mkdir(parents=True)
            (project / "tests").mkdir()
            (project / "README.md").write_text("# Invoice import and validation\n", encoding="utf-8")
            (project / "tests" / "test_invoices.py").write_text(
                "def test_import_invoices():\n    pass\n", encoding="utf-8")
        return project

    def invoice_reference(self) -> str:
        result = self.run_py("session_learning.py", "--work-context", "--repository", str(self.invoice_repository()))
        self.assertEqual(result.returncode, 0, result.stderr)
        items = json.loads(result.stdout)["items"]
        matches = [item for item in items if item["source"] == "repository" and "test_invoices" in item["hint"]]
        self.assertTrue(matches, result.stdout)
        ref = matches[0]["ref"]
        self.assertRegex(ref, r"^repository-[0-9a-f]{16}$")
        return ref

    def decide(
        self, slug: str, decision: str, reason: str = "Reviewed and agreed.", by: str = "Ana Reviewer"
    ) -> subprocess.CompletedProcess:
        """Records a complete decision; tests about missing parts call run_py themselves."""
        return self.run_py(
            "session_learning.py", "--decide", slug, "--decision", decision, "--by", by, "--reason", reason
        )

    def log_change(self, slug: str, skill: str = "skill-stocktake") -> None:
        """Appends the SKILL-LOG.md row that --applied requires before it marks a proposal applied."""
        log = self.data / "SKILL-LOG.md"
        if not log.exists():
            log.write_text("# SKILL-LOG\n\n| Date | Skill | Kind | Reason | Summary |\n|---|---|---|---|---|\n",
                           encoding="utf-8")
        with open(log, "a", encoding="utf-8") as fh:
            fh.write("| 2026-12-15 | %s | improve | applies %s | tested change |\n" % (skill, slug))

    def run_install(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [BASH, str(KIT_ROOT / "install.sh")] + list(args),
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
