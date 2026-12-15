"""Shared isolated environment for the kit's tests (never touches the real user HOME)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
        self.env = dict(os.environ)
        self.env["HOME"] = str(self.home)
        # Python reads the home folder from USERPROFILE on Windows and ignores HOME there.
        self.env["USERPROFILE"] = str(self.home)
        self.env["SKILLFORGE_ROOT"] = str(KIT_ROOT)
        self.env["SKILLFORGE_DATA"] = str(self.data)
        self.env["SKILLFORGE_STORE"] = str(KIT_ROOT / "skills")
        self.env["PLUGIN_ROOT"] = str(KIT_ROOT)
        self.env["PLUGIN_DATA"] = str(self.data)
        self.env.pop("SKILLFORGE_STATE", None)
        self.env.pop("SKILLFORGE_RESULTS", None)

    def run_py(self, script: str, *args: str, stdin_text: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(KIT_ROOT / "engine" / script)] + list(args),
            input=stdin_text,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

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
