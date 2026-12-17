"""Local weekly reporting is separate from both personal approvals and the team bot."""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import local_steward as bot
import steward_macos as mac


class Weekly(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "custom collection"
        self.env["SKILLFORGE_STORE"] = str(self.store)
        env = patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.now = datetime(2026, 12, 15, 9, tzinfo=timezone.utc)
        self.skill("orders")

    def skill(self, name):
        directory = self.store / name
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Verify inventory changes after retrying a purchase order.\n---\n", encoding="utf-8")
        return directory

    def report(self, now=None, **kw):
        return bot.run(self.store, now or self.now, **kw)

    def test_first_report_preview_and_content_history(self):
        path = self.report()
        self.assertIn("First report", path.read_text(encoding="utf-8"))
        first = path.read_bytes()
        (self.store / "orders" / "extra.py").write_text("raise RuntimeError('never run me')")
        self.skill("invoices")
        preview = self.report(preview=True, language="pt-BR")
        self.assertIn("Mudaram · 1", preview.read_text(encoding="utf-8"))
        self.assertEqual(self.report().read_bytes(), first)
        new = self.report(self.now + timedelta(days=7)).read_text(encoding="utf-8")
        self.assertIn("Added · 1", new)
        self.assertIn("Changed · 1", new)
        self.assertNotIn("never run me", new)
        self.assertEqual(path.read_bytes(), first)
        self.assertNotIn("Changed · 1", self.report(self.now + timedelta(days=14)).read_text(encoding="utf-8"))
        self.assertFalse((self.data / "stocktake-results.json").exists())

    def test_no_data_and_unavailable_store_do_not_erase_history(self):
        path = self.report()
        self.assertIn("No usage records", path.read_text(encoding="utf-8"))
        self.assertIn("No proposal history", path.read_text(encoding="utf-8"))
        before = (path.parent / "state.json").read_bytes()
        (self.store / "orders").rename(self.home / "aside")
        with self.assertRaises(ValueError):
            self.report(self.now + timedelta(days=7))
        self.assertEqual(before, (path.parent / "state.json").read_bytes())
        self.skill("invoices")
        self.assertIn("Removed · 1", self.report(self.now + timedelta(days=7)).read_text(encoding="utf-8"))

    def test_errors_long_files_and_escaped_output(self):
        md = self.store / "orders" / "SKILL.md"
        md.write_text("No header\n" * 450, encoding="utf-8")
        self.skill("other & more")
        out = self.report().read_text(encoding="utf-8")
        self.assertIn("missing YAML frontmatter", out)
        self.assertIn("other &amp; more", out)
        self.assertIn("450", out)
        self.assertIn("style-src 'sha256-", out)
        self.assertNotIn("unsafe-inline", out)
        self.assertNotIn("<script", out)
        self.assertNotIn("No header", out)

    def test_rotated_usage_windows_and_audit_reads(self):
        state = self.data / "state"
        state.mkdir()
        def row(session, days, skill="orders", via="invoke"):
            return json.dumps({"session": session, "ts": (self.now - timedelta(days=days)).isoformat(),
                                   "skill": skill, "via": via, "note": "SECRET"}) + "\n"
        (state / "skills-used.jsonl.1").write_text(row("s1", 2) + row("s2", 8) + row("s3", 14))
        (state / "skills-used.jsonl").write_text(row("s1", 1) + row("s4", 1, "skill-stocktake")
                                                 + row("s4", 1, via="read") + row("s5", -1) + row("s6", 8, "skill-stocktake")
                                                 + row("s6", 3, via="read") + row("s7", 7) + "broken\n")
        report = self.report().read_text(encoding="utf-8")
        self.assertIn("<td>orders</td><td>2</td><td>2</td>", report)
        self.assertIn("incomplete", report)
        self.assertNotIn("SECRET", report)

    def test_real_proposal_and_damaged_history(self):
        result = self.run_py("session_learning.py", "--propose", "--skill", "orders",
                             "--title", "SECRET TITLE", "--text", "SECRET BODY")
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.data / "state"
        original = {p: p.read_bytes() for p in state.rglob("*") if p.is_file()}
        out = self.report(datetime.now(timezone.utc)).read_text(encoding="utf-8")
        self.assertIn("Awaiting a decision · 1", out)
        self.assertIn("Created in seven days · 1", out)
        self.assertNotIn("SECRET", out)
        self.assertEqual(original, {p: p.read_bytes() for p in state.rglob("*") if p.is_file()})
        (state / "ledger.jsonl").write_text("broken")
        out = self.report(datetime.now(timezone.utc), preview=True).read_text(encoding="utf-8")
        self.assertIn("Could not verify", out)
        self.assertNotIn("Awaiting a decision · 0", out)

    def test_store_and_history_are_isolated(self):
        path = self.report()
        other = self.home / "second-store"
        other.mkdir()
        (self.store / "orders").rename(other / "orders")
        page = bot.run(other, self.now)
        self.assertNotEqual(page.parent, path.parent)
        self.assertIn("First report", page.read_text(encoding="utf-8"))

    def test_linked_skill_is_not_a_second_copy(self):
        alias = self.store / "alias"
        try:
            alias.symlink_to(self.store / "orders", target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks unavailable")
        page = self.report()
        state = json.loads((page.parent / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(list(state["items"]), ["orders"])
        self.assertEqual(state["skipped"], ["alias"])

    def test_project_script_is_an_open_check_not_a_confirmed_failure(self):
        md = self.store / "orders" / "SKILL.md"
        md.write_text(md.read_text() + "Run python3 scripts/project.py from the project.")
        path = self.report()
        page = path.read_text(encoding="utf-8")
        self.assertIn("Check script locations · 1", page)
        self.assertIn("orders · scripts/project.py", page)
        self.assertIn("Errors · 0", page)
        # A strict bundle check from the standalone doctor still catches a missing file.
        self.assertEqual(self.run_py("skills_doctor.py", "--no-globals").returncode, 2)

    def test_inner_links_do_not_hide_a_valid_skill_or_follow_external_files(self):
        outside = self.home / "unrelated"
        outside.mkdir()
        note = outside / "note.txt"
        note.write_text("private text")
        try:
            (self.store / "orders" / "templates").symlink_to(outside, target_is_directory=True)
            (self.store / "orders" / "reference").symlink_to(note)
        except OSError:
            self.skipTest("symlinks unavailable")
        path = self.report()
        state = json.loads((path.parent / "state.json").read_text(encoding="utf-8"))
        self.assertIn("orders", state["items"])
        note.write_text("updated private text")
        out = self.report(self.now + timedelta(days=7)).read_text(encoding="utf-8")
        self.assertIn("Changed · 0", out)
        self.assertIn("orders/templates", out)
        self.assertNotIn("private text", out)

    def test_reinstall_failure_restores_old_schedule(self):
        plist = self.home / "agent.plist"
        with patch.object(mac, "launch"):
            mac.configure(plist, self.store, "en", False)
        before = plist.read_bytes()
        with patch.object(mac, "launch", side_effect=[None, OSError("failed"), None]) as calls:
            with self.assertRaises(OSError):
                mac.configure(plist, self.store, "pt-BR", False)
            self.assertEqual([c.args[0] for c in calls.call_args_list], ["bootout", "bootstrap", "bootstrap"])
        self.assertEqual(before, plist.read_bytes())

    def test_week_boundary_retry_and_single_delivery(self):
        day = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
        self.assertEqual(bot.cycle(day), "2026-12-21")
        self.assertEqual(bot.cycle(day - timedelta(seconds=1)), "2026-12-14")
        with patch.object(bot.desktop, "deliver", side_effect=OSError), self.assertRaises(OSError):
            self.report(deliver=True)
        with patch.object(bot.desktop, "deliver") as send:
            path = self.report(deliver=True)
            self.report(deliver=True)
            send.assert_called_once()
            self.assertTrue(path.is_file())
        self.assertEqual(len(list(path.parent.glob("week-*.html"))), 1)

    def test_cli_custom_store_and_language(self):
        result = self.run_py("local_steward.py", "--language", "pt-BR", "--store", str(self.store))
        self.assertEqual(result.returncode, 0, result.stderr)
        path = Path(result.stdout.strip())
        self.assertIn("Saúde e evolução", path.read_text(encoding="utf-8"))
        self.assertFalse((path.parent / "state.json").exists())
        missing = self.run_py("local_steward.py", "--store", str(self.home / "missing"))
        self.assertEqual(missing.returncode, 1)

    def test_mac_job_preserves_paths_and_no_secrets(self):
        with patch.dict(os.environ, {"SKILLFORGE_SLACK_BOT_TOKEN": "SECRET"}):
            data = mac.job(self.store, "pt-BR")
        self.assertNotIn(b"SECRET", plistlib.dumps(data))
        self.assertEqual(data["StartCalendarInterval"], {"Weekday": 1, "Hour": 9, "Minute": 0})
        self.assertTrue(data["RunAtLoad"])
        argv = data["ProgramArguments"]
        self.assertIn(str(self.store), argv)
        self.assertIn("--weekly", argv)
        self.assertIn("--deliver", argv)
        self.assertIn("pt-BR", argv)
        self.assertEqual(data["EnvironmentVariables"]["SKILLFORGE_DATA"], str(self.data.resolve()))

    def test_mac_refuses_unrelated_service_and_recovers_failed_bootstrap(self):
        plist = self.home / "agent.plist"
        other = plistlib.dumps({"Label": mac.LABEL, "ProgramArguments": ["/other"]})
        plist.write_bytes(other)
        with patch.object(mac, "launch") as call:
            for remove in (True, False):
                with self.assertRaises(ValueError):
                    mac.configure(plist, self.store, "en", remove)
            call.assert_not_called()
        self.assertEqual(plist.read_bytes(), other)
        plist.unlink()
        with patch.object(mac, "launch", side_effect=subprocess.CalledProcessError(1, "launchctl")), self.assertRaises(subprocess.CalledProcessError):
            mac.configure(plist, self.store, "en", False)
        self.assertFalse(plist.exists())

    def test_schedule_is_optional_and_removal_keeps_reports(self):
        path = self.report()
        plist = self.home / "agent.plist"
        with patch.object(mac, "launch"):
            mac.configure(plist, self.store, "en", False)
            self.assertTrue(plist.exists())
            mac.configure(plist, self.store, "en", True)
            self.assertFalse(plist.exists())
        self.assertTrue(path.exists())



class MacSchedule(unittest.TestCase):
    """Removing or replacing the schedule works from any state launchd can be in, and a file the
    kit cannot read is left alone."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="skill-forge-mac-")
        self.addCleanup(self.tmp.cleanup)
        self.plist = Path(self.tmp.name) / "agent.plist"
        self.store = Path(self.tmp.name) / "skills"
        with patch.object(mac, "launch"):
            mac.configure(self.plist, self.store, "en", False)
        self.installed = self.plist.read_bytes()

    def launchctl(self, codes):
        """Stands in for /bin/launchctl: `codes` maps a subcommand to its exit code."""
        calls = []

        def run(argv, **kwargs):
            calls.append(argv[1])
            code = codes.get(argv[1], 0)
            if code and kwargs.get("check"):
                raise subprocess.CalledProcessError(code, argv)
            return subprocess.CompletedProcess(argv, code)

        user = patch.object(mac.os, "getuid", return_value=501, create=True)
        user.start()
        self.addCleanup(user.stop)
        runner = patch.object(mac.subprocess, "run", side_effect=run)
        runner.start()
        self.addCleanup(runner.stop)
        return calls

    def test_a_schedule_that_is_not_loaded_can_still_be_removed(self):
        # `launchctl bootout` exits 5 for a job that is not loaded: the state it was asked for.
        calls = self.launchctl({"bootout": 5, "print": 113})
        mac.configure(self.plist, self.store, "en", True)
        self.assertFalse(self.plist.exists())
        self.assertEqual(calls, ["bootout", "print"])

    def test_a_job_that_stays_loaded_after_a_failed_bootout_stops_the_change(self):
        self.launchctl({"bootout": 5, "print": 0})
        for remove in (True, False):
            with self.subTest(remove=remove), self.assertRaises(subprocess.CalledProcessError):
                mac.configure(self.plist, self.store, "pt-BR", remove)
            self.assertEqual(self.plist.read_bytes(), self.installed)

    def test_a_schedule_file_that_cannot_be_read_is_refused_and_left_untouched(self):
        truncated = self.installed[: len(self.installed) // 2]
        binary = plistlib.dumps(plistlib.loads(self.installed), fmt=plistlib.FMT_BINARY)
        for damaged in (truncated, plistlib.dumps([mac.LABEL]), binary):
            self.plist.write_bytes(damaged)
            with patch.object(mac, "launch") as call:
                for remove in (True, False):
                    with self.subTest(remove=remove), self.assertRaisesRegex(ValueError, "cannot be read"):
                        mac.configure(self.plist, self.store, "en", remove)
                call.assert_not_called()
            self.assertEqual(self.plist.read_bytes(), damaged)


if __name__ == "__main__":
    unittest.main()
