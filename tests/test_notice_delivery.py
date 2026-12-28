"""Exercise the real opening hooks with an isolated queue. No window, votes or external services."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import paths  # noqa: E402
import session_learning as engine  # noqa: E402


class DeliveryCase(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.env.update(SKILLFORGE_SECOND_OPINION="off", SKILLFORGE_NOTICE="off")
        self.env.pop("SKILLFORGE_REHEARSAL")
        for patcher in (mock.patch.dict(os.environ, self.env, clear=True),
                        mock.patch.object(paths, "_temporary_roots", return_value=())):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.propose("invoices")

    def run_hook(self, *args, **payload):
        stream = io.StringIO()
        with mock.patch.object(engine, "_read_stdin_json", return_value=payload), contextlib.redirect_stdout(stream):
            self.assertEqual(engine.main(list(args)), 0)
        return stream.getvalue()

    def propose(self, name):
        self.run_hook("--propose", "--skill", name, "--title", "Private title", "--text", "Private body",
                      "--suggestion-only")

    def history(self):
        return json.loads(self.run_hook("--notice-history", "--json"))["deliveries"]

    def hermes(self, sid="a"):
        with mock.patch.dict(os.environ, SKILLFORGE_HERMES_SESSION=sid * 64):
            return json.loads(self.run_hook("--agent-reminder", "--agent", "hermes"))

    def receipt(self, token, outcome):
        return json.loads(self.run_hook("--notice-receipt", token, "--channel", "hermes",
                                        "--outcome", outcome))["recorded"]

    def agy(self, number=0, **extra):
        return json.loads(self.run_hook("--agy-invocation", conversationId="private-session",
                                        lastUserInput="Private prompt", invocationNum=number, **extra))["injectSteps"]


class Delivery(DeliveryCase):
    def test_opening_in_antigravity_has_a_user_channel_once_and_keeps_reviewing(self):
        steps = self.agy()
        [message] = [s["systemMessage"] for s in steps if "metadata" in s["systemMessage"]]
        self.assertIn("invoices", message["metadata"]["user_markdown"])
        self.assertNotIn("Private", str(message))
        self.assertNotIn("invoices", str(self.agy(1)))
        again = self.agy()
        self.assertNotIn("invoices", str(again))
        self.assertIn("--reviewed", str(again))
        self.propose("receipts")
        fresh = str(self.agy())
        self.assertIn("receipts", fresh)
        self.assertNotIn("invoices", fresh)
        self.assertEqual(self.history()[0]["state"], "emitted")

    def test_hermes_receipts_distinguish_forwarded_from_displayed(self):
        one = self.hermes()
        self.assertRegex(one["delivery"], "^[a-f0-9]{32}$")
        self.assertIn("invoices", one["reminder"])
        self.assertEqual(self.history()[0]["state"], "forwarded")
        self.assertTrue(self.receipt(one["delivery"], "displayed"))
        self.assertFalse(self.receipt(one["delivery"], "failed"))
        self.assertEqual(self.hermes()["count"], 0)
        [row] = self.history()
        self.assertEqual([event["state"] for event in row["events"]],
                         ["identified", "forwarded", "displayed"])
        for hidden in [one["delivery"], "a" * 64, "Private", "session", "prompt"]:
            self.assertNotIn(hidden, str(row))

    def test_claude_and_grok_are_separate_and_no_window_is_inferred(self):
        for event in (dict(hook_event_name="SessionStart", session_id="session"),
                      dict(hookEventName="SessionStart", sessionId="session")):
            self.assertIn("invoices", json.loads(self.run_hook("--cc-start", **event))["systemMessage"])
            again = self.run_hook("--cc-start", **event)
            self.assertNotIn("invoices", again)
            self.assertIn("--reviewed", again)
        self.assertEqual({x["agent"]: x["state"] for x in self.history()},
                         {"claude-code": "emitted", "grok": "emitted"})

    def test_multiple_active_sessions_share_a_snooze_but_not_a_version_change(self):
        import notice_state

        a = self.hermes()
        self.receipt(a["delivery"], "displayed")
        [original] = engine._pending_intact()
        now = time.time()
        notice_state.snooze(original, clock=lambda: now)
        self.propose("shipments")
        for sid in ("a", "b"):
            text = self.hermes(sid)["reminder"]
            self.assertNotIn("invoices", text)
            self.assertIn("shipments", text)
        with mock.patch.object(time, "time", return_value=now + 14400):
            self.assertIn("invoices", self.hermes("a")["reminder"])

    def test_queued_receipt_cannot_trigger_an_action_or_escape_its_channel(self):
        token = self.hermes()["delivery"]
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_hook("--notice-receipt", token, "--channel", "desktop", "--outcome", "displayed")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_hook("--notice-receipt", token, "--channel", "hermes", "--outcome", "displayed", "--review")
        self.assertFalse(self.receipt("f" * 32, "displayed"))
        with mock.patch.object(time, "time", return_value=time.time() + 31):
            self.assertFalse(self.receipt(token, "failed"))
        self.assertEqual(self.history()[0]["state"], "forwarded")

    def test_concurrent_hooks_deduplicate_without_blocking_new_versions(self):
        import notice_delivery

        pending = engine._pending_intact()

        def reserve(_):
            return notice_delivery.reserve("hermes", "same", pending, engine._notice_id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = list(pool.map(reserve, (1, 2)))
        self.assertEqual(sum(bool(token) for token, items in calls), 1)
        self.assertEqual(sum(len(items) for token, items in calls), 1)
        changed = dict(pending[0], text="New version")
        self.assertEqual(notice_delivery.reserve("hermes", "same", [changed], engine._notice_id)[1], [changed])

    def test_read_only_history_rehearsals_and_unwritable_receipt_store(self):
        import notice_delivery

        self.assertEqual(self.history(), [])
        with mock.patch.dict(os.environ, SKILLFORGE_REHEARSAL="1"):
            self.assertEqual(self.hermes()["count"], 0)
            self.assertIn("--reviewed", str(self.agy()))
        self.assertFalse(notice_delivery._file().exists())
        with mock.patch.object(notice_delivery, "_database", side_effect=PermissionError):
            notice = self.hermes()
            self.assertIn("invoices", notice["reminder"])
            self.assertIsNone(notice["delivery"])
            self.assertIn("--reviewed", str(self.agy()))
            self.assertIn("invoices", self.run_hook("--cc-start", session_id="x"))
            self.propose("new-idea")
        self.assertEqual(self.hermes()["count"], 2)
        self.assertEqual(json.loads(self.run_hook("--pending", "--json"))["pending"], 2)

    def test_terminal_write_is_independent_of_model_and_not_in_the_hook_json_metadata(self):
        with mock.patch("notice_channels.terminal", return_value="displayed") as terminal:
            output = self.agy(transcriptPath="home/antigravity-cli/sessions/trajectory.json")
            self.assertIn("--reviewed", str(output))
            self.assertNotIn("user_markdown", str(output))
            terminal.assert_called_once()
            self.assertIn("invoices", terminal.call_args.args[0])
            self.assertEqual(self.history()[0]["state"], "displayed")

    def test_failed_terminal_records_the_attempt_to_use_client_metadata_when_desktop_is_off(self):
        with mock.patch("notice_channels.terminal", return_value="failed"):
            output = self.agy(transcriptPath="home/antigravity-cli/sessions/trajectory.json")
        self.assertIn("user_markdown", str(output))
        [row] = self.history()
        self.assertEqual([(e["channel"], e["state"]) for e in row["events"]][-3:],
                         [("terminal", "failed"), ("user_markdown", "forwarded"), ("user_markdown", "emitted")])

    def test_no_automatic_retry_on_missing_or_redirected_receipt_or_disabled_desktop(self):
        token = self.hermes()["delivery"]
        with mock.patch.object(engine, "_detach") as worker:
            self.run_hook("--recover-notice", token)
            self.assertTrue(self.receipt(token, "emitted"))
            self.assertFalse(self.receipt(token, "failed"))
            self.assertTrue(self.receipt(self.hermes("b")["delivery"], "failed"))
            worker.assert_not_called()

    def test_explicit_failure_recovers_once_without_accepting_a_vote(self):
        token = self.hermes()["delivery"]
        with mock.patch.object(engine, "_detach") as worker, mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"):
            self.assertTrue(self.receipt(token, "failed"))
            self.assertFalse(self.receipt(token, "failed"))
            worker.assert_called_once_with("--recover-notice=" + token)

            def show(line, current, displayed):
                self.assertIn("invoices", line)
                self.assertNotIn("Private", line)
                self.assertTrue(current())
                displayed()
                return "displayed"

            with mock.patch("desktop_notice.show", side_effect=show) as desktop:
                self.run_hook("--recover-notice", token)
                self.run_hook("--recover-notice", token)
                desktop.assert_called_once()
        self.assertEqual([v["state"] for v in self.history()[0]["events"]],
                         ["identified", "forwarded", "failed", "recovering", "displayed"])
        self.assertEqual(len(engine._pending_intact()), 1)

    def test_snoozed_between_channels_or_while_visible(self):
        import notice_state

        self.propose("receipts")
        token = self.hermes()["delivery"]
        [one, two] = engine._pending_intact()
        self.receipt(token, "failed")
        notice_state.snooze(one)

        def show(line, current, displayed):
            self.assertNotIn(one["slug"], line)
            self.assertIn(two["slug"], line)
            self.assertTrue(current())
            notice_state.snooze(two)
            self.assertFalse(current())
            return "superseded"

        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), mock.patch("desktop_notice.show", side_effect=show):
            self.run_hook("--recover-notice", token)
        self.assertEqual(self.history()[0]["state"], "superseded")

    def test_tampered_or_decided_proposal_does_not_reappear(self):
        token = self.hermes()["delivery"]
        self.receipt(token, "failed")
        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), mock.patch("desktop_notice.show") as desktop, \
                mock.patch.object(engine, "_pending_intact", return_value=[]):
            self.run_hook("--recover-notice", token)
            desktop.assert_not_called()
        self.assertEqual(self.history()[0]["state"], "superseded")

    def test_two_simultaneous_failures_count_from_recovery_not_opening(self):
        one = self.hermes()["delivery"]
        with mock.patch.object(time, "time", return_value=time.time() + 15):
            two = self.hermes("b")["delivery"]
            self.receipt(one, "failed")
            self.receipt(two, "failed")
            with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), \
                    mock.patch("desktop_notice.show", return_value="displayed") as show:
                self.run_hook("--recover-notice", one)
                self.run_hook("--recover-notice", two)
                show.assert_called_once()
        self.assertEqual({item["state"] for item in self.history()}, {"displayed", "grouped"})

    def test_grouping_waits_for_evidence_and_only_covers_the_versions_actually_shown(self):
        import notice_delivery

        self.propose("orders")
        a, b = (self.hermes(s)["delivery"] for s in "ab")
        for token in (a, b):
            self.receipt(token, "failed")
        pending = engine._pending_intact()
        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"):
            def during():
                self.run_hook("--recover-notice", b)
                return True, pending[:1]

            with mock.patch("desktop_notice.show", return_value="displayed") as show:
                notice_delivery.recover(a, during, engine._notice_id, engine._notice_text)
                show.assert_called_once()
        with mock.patch.object(time, "time", return_value=time.time() + 90):
            reminder = self.hermes("b")["reminder"]
            self.assertNotIn(pending[0]["slug"], reminder)
            self.assertIn(pending[1]["slug"], reminder)

    def test_partially_shared_versions_stay_reserved_while_both_workers_are_active(self):
        import notice_delivery

        a = self.hermes()["delivery"]
        self.propose("orders")
        b = self.hermes("b")["delivery"]
        for token in (a, b):
            self.receipt(token, "failed")
        self.assertEqual(len(notice_delivery._claim(a)[1]), 1)
        self.assertEqual(len(notice_delivery._claim(b)[1]), 1)
        self.assertEqual(self.hermes("b")["count"], 0)
        with mock.patch.object(time, "time", return_value=time.time() + 90):
            self.assertEqual(self.hermes("b")["count"], 2)

    def test_failed_shared_alert_does_not_hide_proposals_from_later_openings(self):
        a, b = (self.hermes(s)["delivery"] for s in "ab")
        for token in (a, b):
            self.receipt(token, "failed")

        def unavailable(*args):
            self.run_hook("--recover-notice", b)
            return "unavailable"

        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), \
                mock.patch("desktop_notice.show", side_effect=unavailable) as show:
            self.run_hook("--recover-notice", a)
            show.assert_called_once()
        with mock.patch.object(time, "time", return_value=time.time() + 90):
            self.assertIn("invoices", self.hermes("b")["reminder"])

    def test_queue_lookup_cannot_extend_a_recovery_deadline(self):
        import notice_delivery

        token = self.hermes()["delivery"]
        self.receipt(token, "failed")
        pending = engine._pending_intact()
        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), \
                mock.patch("desktop_notice.show") as show, mock.patch.object(time, "time", return_value=time.time()) as now:
            def slow():
                now.return_value += notice_delivery.RECEIPT_SECONDS + 1
                return True, pending

            notice_delivery.recover(token, slow, engine._notice_id, engine._notice_text)
            show.assert_not_called()
            self.assertEqual(self.history()[0]["state"], "expired")

    def test_detached_cli_keeps_host_output_if_recovery_did_not_start(self):
        path = "home/antigravity-cli/sessions/trajectory.json"
        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), \
                mock.patch("notice_channels.terminal", return_value="failed"), \
                mock.patch.object(engine, "_follow_pending"), mock.patch.object(engine, "_detach", side_effect=OSError):
            steps = self.agy(transcriptPath=path)
            self.assertIn("user_markdown", str(steps))
            self.assertEqual(self.history()[0]["state"], "emitted")
            self.propose("orders")
            with mock.patch("notice_delivery._advance", return_value=False):
                self.assertIn("user_markdown", str(self.agy(transcriptPath=path)))

    def test_desktop_failure_never_repeats_or_suppresses_learning(self):
        token = self.hermes()["delivery"]
        self.receipt(token, "failed")
        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), mock.patch.object(engine, "_detach") as worker, \
                mock.patch("desktop_notice.show", return_value="unconfirmed") as desktop:
            self.run_hook("--recover-notice", token)
            self.run_hook("--recover-notice", token)
            desktop.assert_called_once()
            worker.assert_not_called()
        self.assertEqual(self.history()[0]["state"], "unconfirmed")
        self.assertIn("--reviewed", self.run_hook("--cc-start", session_id="go"))
