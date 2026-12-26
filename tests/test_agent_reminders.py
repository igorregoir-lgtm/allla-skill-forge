"""Public launch paths, including what the agent and the person actually receive."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import time
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import paths  # noqa: E402
import session_learning as engine  # noqa: E402


class AgentReminders(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.env.update(SKILLFORGE_SECOND_OPINION="off", SKILLFORGE_NOTICE="off")
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        block = mock.patch.object(engine.subprocess, "Popen", side_effect=AssertionError("unexpected child"))
        block.start()
        self.addCleanup(block.stop)
        self.save("invoice-import")

    def call(self, *args, **payload):
        stream = io.StringIO()
        with mock.patch.object(engine, "_read_stdin_json", return_value=payload), contextlib.redirect_stdout(stream):
            self.assertEqual(engine.main(list(args)), 0)
        return stream.getvalue()

    def save(self, name):
        self.call("--propose", "--skill", name, "--title", "Free title forbidden",
                  "--text", "Free body forbidden", "--suggestion-only")

    def persistent(self):
        os.environ.pop("SKILLFORGE_REHEARSAL", None)
        return mock.patch.object(paths, "_temporary_roots", return_value=())

    def start(self):
        return self.call("--cc-start", session_id="s", hook_event_name="SessionStart")

    def grok(self):
        return self.call("--cc-start", sessionId="s", hookEventName="SessionStart")

    def agy(self, number=0):
        return self.call("--agy-invocation", conversationId="s", lastUserInput="Help", invocationNum=number)

    def hermes(self):
        return json.loads(self.call("--agent-reminder", "--agent", "hermes"))

    def test_isolation_silences_all_three_existing_openings_without_losing_the_review(self):
        for fn in (self.start, self.grok, self.agy):
            with self.subTest(agent=fn.__name__):
                text = fn()
                self.assertNotIn("pending skill proposal", text)
                self.assertNotIn("invoice-import", text)
                if fn == self.start:
                    self.assertNotIn("systemMessage", json.loads(text))
                self.assertIn("--reviewed", text)

    def test_grok_reads_only_a_top_level_system_message_even_with_both_event_spellings(self):
        fields = dict(sessionId="s", session_id="s", hookEventName="SessionStart", hook_event_name="SessionStart")
        self.assertNotIn("systemMessage", json.loads(self.call("--cc-start", **fields)))
        with self.persistent():
            message = json.loads(self.call("--cc-start", **fields))["systemMessage"]
            self.assertIn("invoice-import", message)
            self.assertNotIn("Free title", message)
            self.assertNotIn("Free body", message)

    def test_manual_count_and_rehearsal_count_are_separate(self):
        manual = json.loads(self.call("--pending", "--json"))
        self.assertEqual(manual["pending"], 1)
        self.assertEqual(manual["items"][0]["skill"], "invoice-import")
        self.assertIs(manual["automatic_notices"], False)
        self.assertEqual(manual["notice_count"], 0)

    def test_temporary_folder_alone_suppresses_opening_even_without_rehearsal_flag(self):
        os.environ.pop("SKILLFORGE_REHEARSAL", None)
        with mock.patch.object(engine, "_pending_intact", side_effect=AssertionError("read test queue")):
            for text in (self.grok(), self.start(), self.agy()):
                self.assertNotIn("pending skill proposal", text)
                self.assertNotIn("invoice-import", text)
            self.assertEqual(self.hermes(), {"count": 0, "reminder": "", "automatic_notices": False})

    def test_only_the_eligible_count_and_safe_identifiers_reach_the_agent(self):
        with self.persistent():
            for name in ("orders", "inventory", "warehouse"):
                self.save(name)
            first = json.loads(self.start())
            self.assertEqual(first["hookSpecificOutput"]["hookEventName"], "SessionStart")
            self.assertIn("--reviewed", first["hookSpecificOutput"]["additionalContext"])
            self.assertIn("4 pending skill proposals", first["systemMessage"])
            h = self.hermes()
            self.assertTrue(h["automatic_notices"])
            self.assertEqual(h["count"], 4)
            for text in (first["systemMessage"], first["hookSpecificOutput"]["additionalContext"],
                         self.grok(), self.agy(), h["reminder"]):
                self.assertIn("invoice-import", text)
                self.assertNotIn("warehouse", text)
                self.assertNotIn("Free title", text)
                self.assertNotIn("Free body", text)
                self.assertIn("4 pending skill proposals", text)
            self.assertNotIn("invoice-import", self.agy(1))

    def test_later_is_shared_across_clients_manual_access_survives_and_version_returns(self):
        with self.persistent():
            with mock.patch.object(engine, "_ask_review", return_value=None):
                self.call("--review")
            self.save("orders")
            for text in (self.start(), self.grok(), self.agy(), self.hermes()["reminder"]):
                self.assertIn("orders", text)
                self.assertNotIn("invoice-import", text)
            manual = json.loads(self.call("--pending", "--json"))
            self.assertEqual((manual["pending"], manual["notice_count"]), (2, 1))
            self.assertTrue(manual["automatic_notices"])
            with mock.patch.object(time, "time", return_value=time.time() + 4 * 3600 + 1):
                self.assertEqual(self.hermes()["count"], 2)
                self.assertIn("invoice-import", self.grok())

    def test_integrity_failure_does_not_announce_or_block_reviews(self):
        with self.persistent():
            prop = next((paths.state_dir() / "proposals").glob("*.json"))
            prop.write_text(prop.read_text(encoding="utf-8").replace("invoice-import", "altered"), encoding="utf-8")
            for text in (self.start(), self.grok(), self.agy()):
                self.assertNotIn("altered", text)
                self.assertNotIn("pending skill proposal", text)
                self.assertIn("--reviewed", text)
            self.assertFalse(self.hermes()["reminder"])

    def test_hermes_passes_only_parent_identity_and_keeps_the_existing_worker(self):
        with self.persistent(), mock.patch.object(engine.subprocess, "Popen") as popen, \
                mock.patch.dict(os.environ, SKILLFORGE_SECOND_OPINION="on"):
            self.assertEqual(self.hermes()["count"], 1)
            popen.assert_called_once()
            self.assertEqual(popen.call_args.args[0][-1], "--follow-up")
            self.assertEqual(popen.call_args.kwargs["env"]["SKILLFORGE_HERMES_PID"], str(os.getppid()))

    def test_functional_suggestion_survives_silence_and_can_still_be_prepared(self):
        store = self.home / "skills"
        doc = store / "orders" / "SKILL.md"
        doc.parent.mkdir(parents=True)
        doc.write_text("---\nname: orders\ndescription: Import orders.\n---\nImport one order.", encoding="utf-8")
        os.environ.update(SKILLFORGE_HIGH_IMPACT="orders", SKILLFORGE_STORE=str(store))
        event = dict(session_id="s", turn_id="t", skill="orders", via="invoke")
        notice = self.call("--hermes-tool", **event)
        self.assertIn("--prepare-test", notice)
        self.assertIn("--reviewed", notice)
        self.assertNotIn("Show its ID", notice)
        self.assertNotIn("awaiting a human decision", notice)
        row = json.loads(self.call("--use", "--skill", "orders", "--json"))
        self.assertTrue(row["test_suggestion"])
        self.assertEqual(json.loads(notice)["test_suggestion"], row["test_suggestion"])
        self.assertIs(row["automatic_notices"], False)
        self.assertEqual(json.loads(self.call("--pending", "--json"))["pending"], 2)
        with self.persistent():
            self.assertIn("Show its ID", self.call("--hermes-tool", **dict(event, turn_id="other")))

    def test_manual_result_retains_the_id_without_asking_for_a_vote_or_another_case(self):
        entry = {"test_suggestion": "prepared-case", "automatic_notices": False}
        automatic = engine._test_notice(entry)
        manual = engine._test_notice(entry, manual=True)
        self.assertNotIn("prepared-case", automatic)
        self.assertIn("prepared-case", manual)
        for result in (automatic, manual):
            self.assertIn("automatic_notices=false", result)
            self.assertNotIn("Show its ID", result)
            self.assertNotIn("Prepare the case", result)

    def test_following_a_temporary_proposals_link_does_not_make_a_real_queue(self):
        root = paths.state_dir()
        dest = self.home / "temporary"
        (root / "proposals").rename(dest)
        (root / "proposals").symlink_to(dest, target_is_directory=True)
        os.environ.pop("SKILLFORGE_REHEARSAL", None)
        with mock.patch.object(paths, "_temporary_roots", return_value=(dest.resolve(),)):
            self.assertFalse(paths.follow_up_allowed())
            self.assertNotIn("pending skill proposal", self.start())
