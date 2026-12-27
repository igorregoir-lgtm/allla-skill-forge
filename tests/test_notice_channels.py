"""Native notice channels, exercised with a private terminal and synthetic Grok records."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import notice_channels as channels  # noqa: E402


class Antigravity(KitEnvCase):
    def test_client_is_determined_by_a_whole_path_component(self):
        self.assertTrue(channels.is_agy_cli({"transcriptPath": "/tmp/antigravity-cli/log"}))
        self.assertTrue(channels.is_agy_cli({"artifactDirectoryPath": r"C:\tmp\antigravity-cli\artifacts"}))
        for value in ("antigravity", "antigravity-ide", "my-antigravity-cli", "antigravity-cli.bak",
                      "antigravity-cli/\x00bad", [], {"antigravity-cli": True}, None):
            self.assertFalse(channels.is_agy_cli({"transcriptPath": value}))
        self.assertFalse(channels.is_agy_cli(["antigravity-cli"]))

    def test_bad_lines_never_reach_either_device(self):
        with mock.patch.object(channels, "_windows_console") as win, \
                mock.patch.object(channels, "_posix_terminal") as posix:
            for value in ("", None, b"notice", "\x1b[2J", "notice\nspoof", "x" * 513):
                self.assertEqual(channels.terminal(value), "failed")
            win.assert_not_called()
            posix.assert_not_called()

    def child(self, expected, *, prepare="", verify="", **options):
        # Neither a success nor a failure may send a notice into the hook's JSON pipes.
        script = (prepare + "\nimport notice_channels\n"
                  "print(notice_channels.terminal('test notice'))\n" + verify)
        result = subprocess.run([sys.executable, "-E", "-s", "-B", "-c", script],
                                cwd=KIT_ROOT / "engine", env=self.env, capture_output=True,
                                text=True, timeout=15, **options)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), expected)
        self.assertEqual(result.stderr, "")

    @unittest.skipIf(os.name == "nt", "POSIX controlling terminal")
    def test_private_controlling_terminal_and_detached_hook(self):
        # On Darwin the child may wait for the terminal to drain before exiting.
        # Read the master inside that child so neither process waits for the other.
        self.child("displayed", start_new_session=True, prepare="""
import fcntl, os, select, termios, tty
master, slave = os.openpty()
tty.setraw(slave)
fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
""", verify=r"""
if not select.select([master], [], [], 2)[0] or os.read(master, 1024) != b"test notice\n":
    raise RuntimeError("No matching terminal output")
""")
        self.child("failed", start_new_session=True)

    @unittest.skipIf(os.name == "nt", "POSIX job control")
    def test_only_the_foreground_group_or_direct_parent_in_the_same_session(self):
        import termios

        with mock.patch.object(termios, "tcgetattr", return_value=[0] * 7) as flags, \
                mock.patch.object(os, "open", return_value=7), mock.patch.object(os, "close"), \
                mock.patch.object(os, "write", return_value=4) as write, \
                mock.patch.object(os, "isatty", return_value=True) as tty, \
                mock.patch.object(os, "tcgetpgrp", return_value=42), \
                mock.patch.object(os, "getpgrp", return_value=10), \
                mock.patch.object(os, "getppid", return_value=15), \
                mock.patch.object(os, "getsid", return_value=8) as session, \
                mock.patch.object(os, "getpgid", return_value=42) as parent:
            self.assertEqual(channels.terminal("abc"), "displayed")
            parent.assert_called_with(15)
            write.assert_called_once_with(7, b"abc\n")
            write.reset_mock()
            flags.return_value[3] = termios.TOSTOP
            self.assertEqual(channels.terminal("abc"), "failed")
            write.assert_not_called()
            flags.return_value[3] = 0
            parent.return_value = 45
            self.assertEqual(channels.terminal("abc"), "failed")
            parent.return_value = 42
            session.side_effect = lambda pid: pid
            self.assertEqual(channels.terminal("abc"), "failed")
            session.side_effect = None
            tty.return_value = False
            self.assertEqual(channels.terminal("abc"), "failed")
            write.assert_not_called()
            tty.return_value = True
            write.return_value = 1
            self.assertEqual(channels.terminal("abc"), "failed")

    def test_windows_console_rejects_a_foreign_process_list_and_partial_write(self):
        import ctypes

        kernel = mock.Mock()
        kernel.CreateFileW.return_value = 7
        kernel.GetConsoleMode.return_value = 1
        kernel.GetConsoleProcessList.return_value = 1
        with mock.patch.object(ctypes, "WinDLL", return_value=kernel, create=True):
            self.assertFalse(channels._windows_console("abc"))
            kernel.WriteConsoleW.assert_not_called()
            kernel.CloseHandle.assert_called_once_with(7)

            def own_console(pids, size):
                pids[0] = os.getpid()
                return 1

            kernel.GetConsoleProcessList.side_effect = own_console
            kernel.WriteConsoleW.return_value = 1  # reports success but zero code units
            self.assertFalse(channels._windows_console("abc"))
            self.assertEqual(kernel.WriteConsoleW.call_args.args[:3], (7, "abc\r\n", 5))
            self.assertEqual(kernel.CloseHandle.call_count, 2)

    @unittest.skipUnless(os.name == "nt", "Windows native console")
    def test_private_windows_console_and_detached_hook(self):
        # A hidden console in a disposable process. Never use the test runner's console.
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = subprocess.SW_HIDE
        self.child("displayed", creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=info)
        self.child("failed", creationflags=subprocess.DETACHED_PROCESS)


class GrokAnnotations(KitEnvCase):
    session = "d7edf486-bdea-4e9a-9579-7a99f3205cc9"
    slug = "2026-12-26-improve-invoice-import-2"
    message = (f"[skill-forge] 1 pending skill proposal for review. {slug}. "
               "Use --pending to see the full list. Only the person decides.")

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.sessions = self.home / ".grok" / "sessions"
        self.log = self.sessions / "project" / self.session / "updates.jsonl"
        self.log.parent.mkdir(parents=True)

    def record(self, message=None, *, session=None, kind="hook_annotation", micros=1798335395384048):
        return json.dumps({"timestamp_us": micros, "method": "_x.ai/session/update",
                           "params": {"sessionId": session or self.session,
                                      "update": {"sessionUpdate": kind, "message": message or self.message}}})

    def test_receipt_exposes_only_safe_fields(self):
        self.log.write_text(self.record() + "\n", encoding="utf-8")
        at = 1798335395384048 / 1_000_000
        self.assertEqual(channels.grok_annotations(self.session), [
            {"agent": "grok", "started": at, "state": "annotated", "ids": [self.slug],
             "events": [{"at": at, "channel": "hook_annotation", "state": "annotated"}]}])

    def test_public_history_command_copies_no_session_or_log_text(self):
        self.log.write_text(self.record() + "\n", encoding="utf-8")
        result = self.run_py("session_learning.py", "--notice-history", "--grok-session", self.session, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["deliveries"][0]["ids"], [self.slug])
        self.assertNotIn(self.session, result.stdout)
        self.assertNotIn(self.message, result.stdout)
        self.assertFalse((self.data / "state").exists())

    def test_accepts_the_actual_public_reminder_including_short_ids_and_truncation(self):
        import session_learning
        items = [{"slug": self.slug, "skill": "invoice-import"}, {"slug": "private", "text": "note"},
                 {"slug": "2026-12-26-retire-old", "skill": "old"}, {"slug": "not-shown"}]
        with mock.patch.object(session_learning, "_notice_candidates", return_value=(True, items)):
            reminder = session_learning._opening_notice()["reminder"]
        expected = [session_learning._notice_id(prop) for prop in items[:3]]
        self.assertIn(" and 1 more.", reminder)
        self.assertRegex(expected[1], "^[0-9A-F]{8}$")
        self.log.write_text(self.record(reminder), encoding="utf-8")
        os.environ["GROK_HOME"] = str(self.home / ".grok")
        self.assertEqual(channels.grok_annotations(self.session)[0]["ids"], expected)

    def test_no_receipts_from_unrelated_or_malformed_input(self):
        records = [self.record(kind="message"), self.record(session="different"),
                   self.record(micros=True), self.record(micros=0), self.record(micros=1e309),
                   self.record(micros=2**62), self.record().replace("_x.ai/session/update", "other"),
                   self.record(self.message.replace("2026-12-26", "2026-99-99")),
                   self.record(micros="not-a-time"), self.record(message=[self.message]),
                   self.record(self.message + " extra"), self.record(self.message.replace(self.slug, "private")),
                   self.record(self.message.replace("1 pending", "2 pending")),
                   self.record(self.message.replace(self.slug, "FEEDCAFE, CAFE0001")),
                   self.record(self.message.replace(self.slug, "FEEDCAFE and 1 more")),
                   json.dumps({"params": None, "message": self.message, "kind": "hook_annotation"}),
                   self.record()[:-5], self.record().replace('"params"', '"other"')]
        self.log.write_text("\n".join(records), encoding="utf-8")
        self.assertEqual(channels.grok_annotations(self.session), [])

    def test_no_scan_beyond_the_session_opening(self):
        self.log.write_bytes(b" " * (256 * 1024) + b"\n" + self.record().encode())
        self.assertEqual(channels.grok_annotations(self.session), [])

    def test_session_must_be_unambiguous_and_selected_by_uuid(self):
        self.log.write_text(self.record(), encoding="utf-8")
        for bad in ("*", "../" + self.session, self.session + "\n", "abc", [], None):
            with self.assertRaises(ValueError):
                channels.grok_annotations(bad)
        other = self.sessions / "other" / self.session / "updates.jsonl"
        other.parent.mkdir(parents=True)
        other.write_text(self.record(), encoding="utf-8")
        with self.assertRaises(ValueError):
            channels.grok_annotations(self.session)

    def test_redirected_session_logs_are_rejected(self):
        outside = self.data / "other.jsonl"
        outside.write_text(self.record(), encoding="utf-8")
        try:
            self.log.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"symlink creation unavailable: {exc}")
        with self.assertRaises((ValueError, OSError)):
            channels.grok_annotations(self.session)


if __name__ == "__main__":
    unittest.main()
