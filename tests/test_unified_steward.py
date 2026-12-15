"""Acceptance tests exercise the real entry point with isolated personal histories."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import local_steward as bot
import steward_macos as mac


class Unified(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.agent = self.home / ".agents"
        self.store = self.agent / "skills"
        self.folder = self.store / "orders"
        self.folder.mkdir(parents=True)
        self.md = self.folder / "SKILL.md"
        self.md.write_text(
            "---\nname: orders\ndescription: Check the state of the order after a retry.\n---\n", encoding="utf-8"
        )
        self.records = self.agent / ".estado" / "aprendizado-sessao"
        self.queue = self.records / "propostas"
        self.queue.mkdir(parents=True)
        self.env["SKILLFORGE_STORE"] = str(self.store)
        context = patch.dict(os.environ, self.env, clear=True)
        context.start()
        self.addCleanup(context.stop)
        self.now = datetime(2026, 12, 15, 9, tzinfo=timezone.utc)
        self.doctor = self.agent / "bin" / "skills-doctor.py"
        self.doctor.parent.mkdir()
        self.doctor.write_text("raise RuntimeError('never discovered and executed')")

    def proposal(self, name="one & two.md", status="pendente", extra=""):
        path = self.queue / name
        path.write_text(
            f"---\nskill: orders\ncriada: 2026-12-14\nstatus: {status}\n{extra}---\nSECRET", encoding="utf-8"
        )
        return path

    def page(self, *args):
        run = self.run_py("local_steward.py", *args)
        self.assertEqual(run.returncode, 0, run.stderr)
        return Path(run.stdout.strip()).read_text(encoding="utf-8")

    def test_auto_and_explicit_sources_and_links(self):
        prop = self.proposal()
        self.proposal("two.md", "aceita")
        self.proposal("done.md", "aceita", "aplicacao: aplicada\naplicacao_em: 2026-12-14\n")
        self.proposal("skip.md", "aceita", "aplicacao: dispensada\n")
        out = bot.run(self.store, self.now).read_text(encoding="utf-8")
        self.assertIn("Awaiting a decision · 1", out)
        self.assertIn("Approved, awaiting application · 1", out)
        self.assertIn("Applied · 1", out)
        self.assertIn(prop.as_uri(), out)
        self.assertNotIn("SECRET", out)
        self.assertIn("Aguardam decisão · 1", self.page("--language", "pt-BR"))
        self.assertIn("No proposal history", self.page("--source", "kit"))
        self.assertIn("allla", self.page("--source", "allla"))

    def test_kit_proposal_link_is_local(self):
        result = self.run_py(
            "session_learning.py", "--propose", "--skill", "orders", "--title", "Test", "--text", "PRIVATE BODY"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        path = next((self.data / "state" / "proposals").glob("*.json"))
        page = self.page("--source", "kit")
        self.assertIn(path.resolve().as_uri(), page)
        self.assertNotIn("PRIVATE BODY", page)
        self.assertNotIn(path.resolve().as_uri(), self.page("--source", "allla"))

    def test_partial_and_unavailable_are_not_zero(self):
        (self.queue / "bad.md").write_text("bad")
        self.assertIn("incomplete", self.page())
        self.assertNotIn("Awaiting a decision · 0", self.page())
        self.proposal()
        self.assertIn("Awaiting a decision · 1", self.page())
        self.queue.rename(self.records / "old")
        self.assertIn("unavailable", self.page())

    def test_usage_by_session_and_rotations(self):
        def row(days, sid):
            return json.dumps(
                {"sessao": sid, "skill": "cc:orders", "ts": (self.now - timedelta(days=days)).isoformat()}
            )

        (self.records / "skills-usadas.jsonl.1").write_text(row(1, "x") + "\n" + row(8, "y") + "\n")
        (self.records / "skills-usadas.jsonl").write_text(
            "\n".join([row(2, "x"), row(2, "b"), row(-1, "z"), row(15, "z"), "{"])
        )
        out = bot.run(self.store, self.now).read_text(encoding="utf-8")
        self.assertIn("<td>orders</td><td>2</td><td>1</td>", out)
        self.assertIn("incomplete", out)

    def test_project_resolution_and_separate_doctor_trust(self):
        with self.md.open("a") as f:
            f.write("python3 scripts/check.py\n")
        proj = self.home / "my project"
        (proj / "scripts").mkdir(parents=True)
        (proj / "scripts" / "check.py").write_text("raise RuntimeError()")
        self.assertIn("Check script locations · 1", self.page())
        page = self.page("--project", str(proj))
        self.assertIn("Found in projects · 1", page)
        self.assertNotIn("Check script locations", page)
        self.doctor.write_text("print('skills-doctor: 2 skills')")
        self.assertEqual(self.run_py("local_steward.py", "--trust-allla-doctor").returncode, 1)
        self.doctor.write_text("print('skills-doctor: 1 skills')\nprint('  [AVISO] check this')")
        self.assertIn("check this", self.page("--trust-allla-doctor"))

    def test_legacy_history_is_retained_without_false_changes(self):
        home = self.data / "local-steward" / "reports"
        home.mkdir(parents=True)
        digest = hashlib.sha256(b"SKILL.md\0\0" + hashlib.sha256(self.md.read_bytes()).digest()).hexdigest()
        last = {
            "items": {"orders": {"hash": digest, "lines": 4}},
            "at": self.now.isoformat(),
            "errors": 0,
            "large": 0,
            "cycle": "2026-12-14",
            "file": "2026-12-15.html",
            "delivered": True,
        }
        (home / "state.json").write_text(json.dumps(last))
        (home / last["file"]).write_text("previous")
        with patch.object(bot.desktop, "deliver") as send:
            bot.run(self.store, self.now, legacy=True, deliver=True)
            send.assert_not_called()
        page = bot.run(self.store, self.now, legacy=True, preview=True).read_text(encoding="utf-8")
        self.assertIn("Changed · 0", page)
        (self.folder / "helper.py").write_text("change")
        body = bot.run(self.store, self.now + timedelta(days=7), legacy=True).read_bytes()
        self.assertIn(b"Changed", body)
        self.assertIn("Changed · 1", body.decode())
        self.assertEqual(body, (home / "ultimo.html").read_bytes())
        self.assertEqual(body, (home / "latest.html").read_bytes())
        self.assertEqual((home / last["file"]).read_text(), "previous")

    def test_weekly_target_retries_with_localized_counts(self):
        self.proposal()
        with patch.object(bot.desktop, "deliver", side_effect=OSError("offline")), self.assertRaises(OSError):
            bot.run(self.store, self.now, deliver=True, language="pt-BR")
        with patch.object(bot.desktop, "deliver") as send:
            for _ in range(2):
                bot.run(self.store, self.now, deliver=True, language="pt-BR")
        self.assertEqual(send.call_count, 1)
        self.assertIn("1 proposta pendente", send.call_args.args[2])
        self.assertIn("0 erros", send.call_args.args[2])

    def test_no_checker_execution_unless_explicit_and_no_unrelated_link(self):
        check = self.home / "other.py"
        check.write_text("print('skills-doctor: 1 skills')")
        self.doctor.unlink()
        try:
            self.doctor.symlink_to(check)
            (self.folder / "templates").symlink_to(self.home, target_is_directory=True)
            (self.queue / "link.md").symlink_to(self.md)
        except OSError:
            self.skipTest("links unavailable")
        page = self.page()
        self.assertNotIn(self.md.as_uri(), page)
        self.assertIn("incomplete", page)
        self.assertEqual(self.run_py("local_steward.py", "--trust-allla-doctor").returncode, 1)
        self.assertIn("incomplete", self.page())
        (self.queue / "link.md").unlink()
        self.proposal()
        self.assertIn("Review the open proposals", self.page())

    def test_failure_of_linux_install_restores_files(self):
        import steward_desktop as desktop

        folder = self.home / "units"
        with patch.object(desktop, "systemctl"):
            desktop.linux(folder, ["original"], False)
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        with (
            patch.object(desktop, "systemctl", side_effect=[None, OSError("failure"), None]),
            self.assertRaises(OSError),
        ):
            desktop.linux(folder, ["changed"], False)
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)

    def test_bad_state_rejected_even_for_completed_week(self):
        edition = bot.run(self.store, self.now)
        state = edition.parent / "state.json"
        data = json.loads(state.read_text())
        data["items"] = {"orders": {}}
        state.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            bot.run(self.store, self.now)

    def test_damaged_links_do_not_silently_disable_kit_check(self):
        state = self.data / "state"
        state.mkdir()
        try:
            (state / "ledger.jsonl").symlink_to(self.home / "missing")
        except OSError:
            self.skipTest("links unavailable")
        self.assertIn("Could not verify", self.page("--source", "kit"))

    def test_plain_agents_store_does_not_lose_kit_history(self):
        self.records.rename(self.home / "elsewhere")
        self.assertIn("No proposal history", self.page())
        self.assertIn("queue unavailable", self.page("--source", "allla"))

    def test_bilingual_diagnosis_and_no_raw_content(self):
        self.md.write_text("broken", encoding="utf-8")
        page = self.page("--language", "pt-BR")
        self.assertIn("cabeçalho YAML", page)
        self.assertNotIn("missing YAML frontmatter", page)
        self.assertIn("missing YAML frontmatter", self.page())

    def test_full_entry_point_keeps_schedule_arguments_and_on_failure_alerts(self):
        with patch.object(bot.desktop, "configure") as configure:
            self.assertEqual(
                bot.main(
                    ["--install", "--store", str(self.store), "--language", "pt-BR", "--project", str(self.home)]
                ),
                0,
            )
            args = configure.call_args.args
            self.assertEqual(args[0], self.store.resolve())
            self.assertEqual(args[1], "pt-BR")
            self.assertEqual(args[3], ["--source", "allla", "--project", str(self.home)])
        with patch.object(bot.desktop, "notify") as alert, patch.object(bot.desktop, "deliver") as deliver:
            for _ in range(2):
                self.assertEqual(bot.main(["--weekly", "--deliver", "--store", str(self.home / "absent")]), 1)
            self.assertEqual(alert.call_count, 1)
            deliver.assert_not_called()

    def test_daily_failure_and_retry(self):
        import steward_desktop as desktop

        with patch.object(desktop, "notify") as alert:
            desktop.failure(self.data, self.now, "pt-BR")
            desktop.failure(self.data, self.now, "pt-BR")
            self.assertEqual(alert.call_count, 1)
            desktop.failure(self.data, self.now + timedelta(days=1), "en")
            self.assertEqual(alert.call_count, 2)
            self.assertIn("hora", alert.call_args_list[0].args[0])

    def test_mac_adoption_is_explicit_and_reversible(self):
        home = self.data.resolve() / "local-steward"
        plist = self.home / "job.plist"
        previous = {
            "Label": mac.LABEL,
            "ProgramArguments": [
                sys.executable,
                "-B",
                "-I",
                str(home / "weekly.py"),
                "--agents",
                str(self.agent),
                "--reports",
                str(home / "reports"),
                "--deliver",
            ],
            "EnvironmentVariables": {"TZ": "America/Sao_Paulo"},
        }
        plist.write_bytes(plistlib.dumps(previous))
        with patch.object(mac, "launch") as launch:
            with self.assertRaises(ValueError):
                mac.configure(plist, self.store, "pt-BR", False)
            launch.assert_not_called()
            mac.configure(plist, self.store, "pt-BR", False, extra=["--legacy-mac"], migrate=True)
        current = plistlib.loads(plist.read_bytes())
        self.assertIn("--legacy-mac", current["ProgramArguments"])
        self.assertEqual(current["EnvironmentVariables"]["TZ"], "America/Sao_Paulo")
        self.assertEqual(plistlib.loads(plist.with_suffix(".plist.bak").read_bytes()), previous)

    def test_linux_escaping_and_foreign_job(self):
        import steward_desktop as desktop

        folder = self.home / "systemd"
        argv = ["/path with space/python", 'a% $HOME "b"', "--weekly"]
        with patch.object(desktop, "systemctl") as ctl:
            desktop.linux(folder, argv, False)
            text = next(folder.glob("*.service")).read_text()
            self.assertIn('"/path with space/python"', text)
            self.assertIn('a%% $$HOME \\"b\\"', text)
            self.assertIn("Mon", next(folder.glob("*.timer")).read_text())
            desktop.linux(folder, argv, True)
            self.assertFalse(list(folder.glob("*.timer")))
            (folder / "skill-forge-weekly.service").write_text("personal")
            ctl.reset_mock()
            with self.assertRaises(ValueError):
                desktop.linux(folder, argv, False)
            ctl.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("systemd-analyze"), "systemd tools on Linux")
    def test_real_systemd_parser(self):
        import steward_desktop as desktop

        folder = self.home / "units"
        with patch.object(desktop, "systemctl"):
            desktop.linux(folder, [sys.executable, "a file % $", "--weekly"], False)
        result = subprocess.run(
            ["systemd-analyze", "verify", *map(str, folder.glob("*.service")), *map(str, folder.glob("*.timer"))],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Failed to parse", result.stderr)

    @unittest.skipUnless(sys.platform == "win32", "Windows task construction")
    def test_native_windows_definition(self):
        import steward_desktop as desktop

        desktop.windows(
            [sys.executable, "-I", "-B", str(mac.SCRIPT), "--weekly", "--deliver", "--store", str(self.store)],
            False,
            validate=True,
        )

    def test_windows_injection_resistance_and_trigger_definition(self):
        import steward_desktop as desktop

        with patch.object(desktop, "powershell") as call:
            desktop.windows(["python.exe", "C:\\a b\\x'; $env:TEMP"], False)
        script, data = call.call_args.args
        self.assertNotIn("$env:TEMP", script)
        self.assertIn("$env:TEMP", data["SF_ARGUMENTS"])
        self.assertIn("Monday", script)
        self.assertIn("AtLogOn", script)
        self.assertIn("RepetitionInterval", script)
