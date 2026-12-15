"""Shared isolated environment for the kit's tests (never touches the real user HOME)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent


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

    def run_install(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(KIT_ROOT / "install.sh")] + list(args),
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
