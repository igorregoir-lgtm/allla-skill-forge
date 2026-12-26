"""A rehearsal can record proposals. It must not call a reviewer or interrupt the desktop."""
from __future__ import annotations

import os
import subprocess
import sys
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import mac_notice  # noqa: E402
import paths  # noqa: E402
import second_opinion  # noqa: E402
import session_learning as engine  # noqa: E402


class FollowUpIsolation(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.env.update(SKILLFORGE_NOTICE="on", SKILLFORGE_SECOND_OPINION="on")
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        # Block the OS boundary even when testing a version that has the bug.
        block = mock.patch.object(engine.subprocess, "Popen", side_effect=AssertionError("real subprocess"))
        block.start()
        self.addCleanup(block.stop)

    def save(self):
        with mock.patch("builtins.print"), mock.patch.object(engine, "_detach") as start:
            self.assertEqual(engine.main(["--propose", "--skill", "exemplo", "--title", "Teste isolado",
                                          "--text", "Gatilho de teste ao registrar a inscrição.",
                                          "--suggestion-only", "--language", "pt-BR"]), 0)
        pending = engine._pending_intact()
        self.assertEqual([p["skill"] for p in pending], ["exemplo"])
        return start

    def test_saving_and_reopening_a_test_queue_never_start_the_worker(self):
        start = self.save()
        with mock.patch.object(engine, "_detach", start), mock.patch.object(engine, "_read_stdin_json", return_value={}), \
                mock.patch("builtins.print"):
            for _ in range(3):
                self.assertEqual(engine.main(["--cc-start"]), 0)
        start.assert_not_called()

    def test_direct_follow_up_with_only_the_temporary_state_inherited(self):
        self.save()
        before = engine._pending_intact()
        # The child may have lost the test switches and be using the owner's preferences.
        os.environ.pop("SKILLFORGE_REHEARSAL", None)
        os.environ["SKILLFORGE_STATE"] = str(paths.state_dir().resolve())
        with mock.patch.object(second_opinion, "ask_due", return_value=[]) as send, \
                mock.patch.object(mac_notice, "show") as show:
            self.assertEqual(engine.main(["--follow-up"]), 0)
        send.assert_not_called()
        show.assert_not_called()
        self.assertEqual(engine._pending_intact(), before)

    def test_notice_rejects_a_test_queue_before_reading_it_or_taking_a_lock(self):
        with mock.patch.object(mac_notice.sys, "platform", "darwin"), mock.patch.object(mac_notice, "_cycle") as cycle:
            self.assertFalse(mac_notice.show(lambda: self.fail("read the queue")))
        cycle.assert_not_called()
        self.assertFalse(mac_notice._lock_file().exists())

    def test_notice_rechecks_the_queue_after_taking_the_lock(self):
        self.save()
        with mock.patch.object(mac_notice.sys, "platform", "darwin"), \
                mock.patch.object(paths, "follow_up_allowed", side_effect=[True, False]), \
                mock.patch.object(mac_notice, "ask", side_effect=AssertionError("showed a test card")):
            self.assertTrue(mac_notice.show(engine._pending_intact))

    def test_no_second_opinion_even_when_called_separately(self):
        self.save()
        with mock.patch.object(second_opinion, "challenge", return_value={}) as challenge:
            self.assertEqual(second_opinion.ask_due(engine._pending_intact()), [])
        challenge.assert_not_called()

    def test_rehearsal_outside_system_temp_stays_quiet(self):
        self.assertEqual(self.env.get("SKILLFORGE_REHEARSAL"), "1")
        with mock.patch.object(paths, "_temporary_roots", return_value=()):
            self.save().assert_not_called()

    def test_custom_store_data_and_state_work_outside_temp_even_for_exemplo(self):
        os.environ.pop("SKILLFORGE_REHEARSAL", None)
        os.environ["SKILLFORGE_STATE"] = str(self.home / "history")
        with mock.patch.object(paths, "_temporary_roots", return_value=(self.home / "history-old",)), \
                mock.patch.object(mac_notice.sys, "platform", "darwin"), \
                mock.patch.object(mac_notice, "ask", return_value="expired") as window, \
                mock.patch.object(second_opinion, "challenge", return_value={"slug": "s", "reviewer": "r", "state": "done"}) as send, \
                mock.patch("builtins.print"):
            self.save().assert_called_once_with("--follow-up")
            self.assertEqual(engine.main(["--follow-up"]), 0)
            send.assert_called_once()
            window.assert_called_once()
            self.assertIn("exemplo", window.call_args.args[0]["title"])
            self.assertEqual(len(engine._pending_intact()), 1)

    def test_check_data_and_state_independently_including_plugin_profiles(self):
        os.environ.pop("SKILLFORGE_REHEARSAL", None)
        os.environ.pop("SKILLFORGE_DATA")
        os.environ["SKILLFORGE_STATE"] = str(self.home / "alternate")
        for folder in (self.home, self.data):
            with self.subTest(folder=folder), mock.patch.object(paths, "_temporary_roots", return_value=(folder.resolve(),)):
                self.assertFalse(paths.follow_up_allowed())

    def test_origin_errors_do_not_prevent_local_proposals(self):
        with mock.patch.object(paths, "_temporary_roots", side_effect=OSError):
            os.environ.pop("SKILLFORGE_REHEARSAL", None)
            self.save().assert_not_called()
            self.assertEqual(engine.main(["--follow-up"]), 0)


class FollowUpProcesses(KitEnvCase):
    def test_fresh_processes_without_the_rehearsal_flag(self):
        # Each entry point starts with fresh imports. Refuse and record any attempt to
        # start the follow-up, an external reviewer or a desktop program, even on failure.
        probe = """
import sys
def audit(event, args):
    if event == 'subprocess.Popen':
        print('unexpected child', file=sys.stderr)
        raise RuntimeError('no subprocesses in this test')
sys.addaudithook(audit)
import session_learning
sys.exit(session_learning.main(sys.argv[1:]))
"""
        self.env.pop("SKILLFORGE_REHEARSAL", None)
        self.env.update(SKILLFORGE_NOTICE="on", SKILLFORGE_SECOND_OPINION="on")
        for args in (["--propose", "--skill", "exemplo", "--title", "Test", "--text", "Test the registration.",
                      "--suggestion-only"], ["--cc-start"], ["--follow-up"], ["--pending", "--json"]):
            result = subprocess.run([sys.executable, "-B", "-c", probe, *args], cwd=KIT_ROOT / "engine",
                                    env=self.env, input="{}", capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("unexpected child", result.stderr)
        self.assertIn("exemplo", result.stdout)
        self.assertFalse((self.data / "state" / "second-opinions").exists())
        self.assertFalse((self.data / "state" / ".notice.lock").exists())
