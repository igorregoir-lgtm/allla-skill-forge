"""Desktop delivery evidence and cancellation. No proposals, user choices or browser calls."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from kit_env import KIT_ROOT

sys.path.insert(0, str(KIT_ROOT / "engine"))
import desktop_notice as notice  # noqa: E402

CHECK = "Delivery check. No action needed."


class Evidence(unittest.TestCase):
    def setUp(self):
        self.seen = mock.Mock()

    def test_headless_without_a_display_does_not_start_any_channel(self):
        with mock.patch.object(sys, "platform", "linux"), mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(notice, "_x11") as x11, mock.patch.object(subprocess, "run") as notify:
            self.assertEqual(notice.show(CHECK, lambda: True, self.seen), "unavailable")
            x11.assert_not_called()
            notify.assert_not_called()
        self.seen.assert_not_called()

    def test_no_invalid_or_obsolete_line(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(subprocess, "Popen") as start:
            for bad in ("", "  ", "new\nline", None, "x" * 4096):
                self.assertEqual(notice.show(bad, lambda: True, self.seen), "unavailable")
            self.assertEqual(notice.show(CHECK, lambda: False, self.seen), "superseded")
            self.assertEqual(notice.show(CHECK, mock.Mock(side_effect=OSError()), self.seen), "unavailable")
            start.assert_not_called()

    def test_linux_notification_submission_is_not_visual_evidence(self):
        line = "--flag <a href='file:///not-an-action'> &"
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0", "DBUS_SESSION_BUS_ADDRESS": "local"}, clear=True), \
                mock.patch.object(subprocess, "run") as notify:
            notify.return_value.returncode = 0
            self.assertEqual(notice.show(line, lambda: True, self.seen), "emitted")
            cmd = notify.call_args.args[0]
            self.assertEqual(cmd[0], "/usr/bin/notify-send")
            self.assertIn("--", cmd[:-1])
            self.assertIn("&lt;a", cmd[-1])
            self.assertNotIn("<a", cmd[-1])
            self.assertFalse(notify.call_args.kwargs.get("shell"))
            notify.return_value.returncode = 1
            self.assertEqual(notice.show(line, lambda: True, self.seen), "unavailable")
            notify.side_effect = subprocess.TimeoutExpired(cmd, 1)
            self.assertEqual(notice.show(line, lambda: True, self.seen), "unconfirmed")
        self.seen.assert_not_called()

    def test_no_fallback_when_an_x11_window_may_have_appeared_or_was_cancelled(self):
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"DISPLAY": ":0", "DBUS_SESSION_BUS_ADDRESS": "local"}), \
                mock.patch.object(notice, "_x11") as x11, mock.patch.object(subprocess, "run") as notify:
            for result in ("superseded", "unconfirmed", "displayed"):
                x11.return_value = result
                self.assertEqual(notice.show(CHECK, lambda: True, self.seen), result)
            notify.assert_not_called()

    def test_continuous_visibility_required(self):
        with mock.patch.object(notice.time, "monotonic", side_effect=[0, 0, .15, .29, .4, .56, 5]), \
                mock.patch.object(notice.time, "sleep"):
            visible = mock.Mock(side_effect=[True, True, False, True, True])
            self.assertEqual(notice._watch(visible, lambda: True, self.seen), "unconfirmed")
        self.seen.assert_not_called()

    def test_no_duplicate_or_late_callback(self):
        with mock.patch.object(notice.time, "monotonic", side_effect=[0, 0, .2, .35, .5, 5]), \
                mock.patch.object(notice.time, "sleep"):
            self.assertEqual(notice._watch(lambda: True, lambda: True, self.seen), "displayed")
        self.seen.assert_called_once_with()
        self.seen.reset_mock()
        self.assertEqual(notice._watch(lambda: True, lambda: False, self.seen), "superseded")
        self.seen.assert_not_called()


class Windows(unittest.TestCase):
    def setUp(self):
        self.seen = mock.Mock()
        platform = mock.patch.object(sys, "platform", "win32")
        desktop = mock.patch.object(notice, "_interactive_desktop", return_value=True)
        window = mock.patch.object(notice, "_win32_window")
        platform.start()
        self.interactive = desktop.start()
        self.create = window.start()
        for patch in (platform, desktop, window):
            self.addCleanup(patch.stop)
        self.present = mock.Mock()
        self.visible = mock.Mock(return_value=True)
        self.create.return_value.__enter__.return_value = (self.present, self.visible)

    def test_service_sessions_never_create_a_window(self):
        self.interactive.return_value = False
        self.assertEqual(notice.show(CHECK, lambda: True, self.seen), "unavailable")
        self.create.assert_not_called()
        self.seen.assert_not_called()

    def test_stale_window_is_disposed_before_presentation(self):
        active = mock.Mock(side_effect=[True, False])
        self.assertEqual(notice.show(CHECK, active, self.seen), "superseded")
        self.create.return_value.__exit__.assert_called_once()
        self.present.assert_not_called()
        self.seen.assert_not_called()

    def test_lost_interactive_desktop_is_not_a_receipt(self):
        self.interactive.side_effect = [True, True, False, False]
        with mock.patch.object(notice.time, "monotonic", side_effect=[0, 0, .2, .35, 5]), \
                mock.patch.object(notice.time, "sleep"):
            self.assertEqual(notice.show(CHECK, lambda: True, self.seen), "unconfirmed")
        self.present.assert_called_once_with()
        self.create.return_value.__exit__.assert_called_once()
        self.seen.assert_not_called()


class Mac(unittest.TestCase):
    def setUp(self):
        self.seen = mock.Mock()
        for patch in (mock.patch.object(sys, "platform", "darwin"), mock.patch.object(subprocess, "Popen")):
            self.open = patch.start()
            self.addCleanup(patch.stop)
        self.proc = self.open.return_value
        self.proc.poll.return_value = 0

    def test_script_has_no_decision_or_focus_and_receives_text_as_json(self):
        line = "Skill-Forge '); unsafe_command(); //"
        self.proc.communicate.return_value = (b"displayed\n", None)
        self.assertEqual(notice.show(line, lambda: True, self.seen), "displayed")
        args = self.open.call_args.args[0]
        self.assertEqual(args[:4], ["/usr/bin/osascript", "-l", "JavaScript", "-e"])
        self.assertNotIn("unsafe_command", " ".join(args))
        self.assertEqual(json.loads(self.proc.communicate.call_args.kwargs["input"])["line"], line)
        self.assertIn("NSApplicationActivationPolicyProhibited", args[-1])
        self.assertIn("NSWindowStyleMaskNonactivatingPanel", args[-1])
        self.assertIn("ignoresMouseEvents = true", args[-1])
        self.assertNotIn("runModal", args[-1])
        self.assertNotIn("activateIgnoringOtherApps", args[-1])
        self.assertIn("Number(j.kCGWindowNumber) === Number(panel.windowNumber)", args[-1])
        self.assertIn("kCGWindowOwnerPID", args[-1])
        self.seen.assert_called_once_with()

    def test_exit_code_zero_without_evidence_never_confirms(self):
        for out in (b"", b"ok\n", b"displayed", b"displayed\nmore"):
            self.proc.communicate.return_value = (out, None)
            self.assertEqual(notice.show(CHECK, lambda: True, self.seen), "unconfirmed")
        self.open.side_effect = OSError()
        self.assertEqual(notice.show(CHECK, lambda: True, self.seen), "unavailable")
        self.seen.assert_not_called()

    def test_rechecks_before_confirming_and_cancels_stale_window(self):
        self.proc.poll.return_value = None
        self.proc.communicate.side_effect = [subprocess.TimeoutExpired([], 1, output=b"displayed\n"), (b"", None)]
        self.assertEqual(notice.show(CHECK, mock.Mock(side_effect=[True, False]), self.seen), "superseded")
        self.proc.kill.assert_called_once_with()
        self.seen.assert_not_called()

    def test_waiting_for_child_exit_does_not_duplicate_the_receipt(self):
        partial = subprocess.TimeoutExpired([], 1, output=b"displayed\n")
        self.proc.communicate.side_effect = [partial, partial, (b"displayed\n", None)]
        self.assertEqual(notice.show(CHECK, lambda: True, self.seen), "displayed")
        self.seen.assert_called_once_with()


class Native(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux") and os.environ.get("CI") and os.environ.get("DISPLAY"),
                         "Run on the CI virtual desktop")
    def test_x11_in_ci(self):
        seen = mock.Mock()
        with mock.patch.object(notice, "_LIFETIME", 1.1):
            self.assertEqual(notice.show(CHECK, lambda: True, seen), "displayed")
        seen.assert_called_once_with()

    @unittest.skipUnless(sys.platform == "win32" and os.environ.get("CI"), "Run in Windows CI")
    def test_win32_in_ci(self):
        seen = mock.Mock()
        # Exercise actual Win32 creation and teardown even on a service runner.
        with notice._win32_window(CHECK) as (_, visible):
            self.assertFalse(visible())
        with mock.patch.object(notice, "_LIFETIME", 1.1):
            if notice._interactive_desktop():
                self.assertEqual(notice.show(CHECK, lambda: True, seen), "displayed")
                seen.assert_called_once_with()
            else:
                self.assertEqual(notice.show(CHECK, lambda: True, seen), "unavailable")
                seen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
