"""Exercise native openings across turns without a window, network, or client account."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import time
import uuid
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import notice_state  # noqa: E402
import paths  # noqa: E402
import second_opinion  # noqa: E402
import session_learning as engine  # noqa: E402


class ClientResume(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.env.pop("SKILLFORGE_REHEARSAL")
        self.env["SKILLFORGE_SECOND_OPINION"] = "off"
        self.start = time.time()
        self.now = self.start
        for patcher in (mock.patch.dict(os.environ, self.env, clear=True),
                        mock.patch.object(paths, "_temporary_roots", return_value=()),
                        mock.patch.object(time, "time", side_effect=lambda: self.now),
                        mock.patch.object(engine, "_detach", side_effect=AssertionError("unexpected worker"))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.sid, self.other = str(uuid.uuid4()), str(uuid.uuid4())
        self.turn = 0
        self.propose("invoices")
        [self.original] = engine._pending_intact()

    def call(self, *args, **payload):
        stream = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(stream):
            self.assertEqual(engine.main(list(args)), 0)
        return stream.getvalue()

    def propose(self, name):
        self.call("--propose", "--skill", name, "--title", "Private title", "--text", "Private body",
                  "--suggestion-only")

    def start_event(self, agent, sid):
        event = (dict(sessionId=sid, hookEventName="SessionStart") if agent == "grok"
                 else dict(session_id=sid, hook_event_name="SessionStart"))
        return json.loads(self.call("--cc-start", **event))

    def opening(self, agent, sid):
        if agent == "hermes":
            key = hashlib.sha256(sid.encode()).hexdigest()
            with mock.patch.dict(os.environ, SKILLFORGE_HERMES_SESSION=key):
                notice = json.loads(self.call("--agent-reminder", "--agent", agent))
            if notice["reminder"]:
                receipt = self.call("--notice-receipt", notice["delivery"], "--channel", agent,
                                    "--outcome", "displayed")
                self.assertTrue(json.loads(receipt)["recorded"])
            return notice["reminder"]
        if agent == "antigravity":
            self.turn += 1
            output = self.call("--agy-invocation", conversationId=sid, invocationNum=0,
                               lastUserInput=f"Question {self.turn}")
            self.assertIn("--reviewed", output)
            return "".join(step["systemMessage"].get("metadata", {}).get("user_markdown", "")
                           for step in json.loads(output)["injectSteps"])
        event = self.start_event(agent, sid)
        self.assertIn("--reviewed", event["hookSpecificOutput"]["additionalContext"])
        return event.get("systemMessage", "")

    def check_clients(self, sid, expected=None):
        for agent in ("grok", "claude-code", "hermes", "antigravity"):
            with self.subTest(agent=agent, session=sid, elapsed=self.now - self.start):
                line = self.opening(agent, sid)
                if expected is None:
                    self.assertEqual(line, "")
                else:
                    self.assertIn("1 pending skill proposal for review.", line)
                    self.assertIn(expected["slug"], line)
                    self.assertNotIn("Private", line)

    def test_resume_after_reservation_and_a_different_conversation(self):
        self.check_clients(self.sid, self.original)
        self.now += 31  # A temporary reservation can no longer mask a missed receipt.
        self.check_clients(self.sid)
        self.check_clients(self.other, self.original)

    def test_changed_version_surfaces_once_even_with_the_same_slug(self):
        self.check_clients(self.sid, self.original)
        revised = dict(self.original, text="Revised steps")
        # Supply an already verified revision without editing any file sealed by the ledger.
        with mock.patch.object(engine, "_pending_intact", return_value=[revised]):
            self.check_clients(self.sid, revised)
            self.now += 31
            self.check_clients(self.sid)

    def test_one_shared_postponement_expires_at_four_hours_without_hiding_another_item(self):
        notice_state.snooze(self.original)
        self.propose("shipments")
        [other] = [p for p in engine._pending_intact() if p["slug"] != self.original["slug"]]
        self.now += 300
        self.check_clients(self.sid, other)
        self.now = self.start + 14399.999
        self.check_clients(self.sid)
        self.check_clients(self.other, other)
        self.now = self.start + 14400
        for sid in (self.sid, self.other):
            self.check_clients(sid, self.original)
            self.check_clients(sid)

    def test_only_the_model_gets_the_instruction_not_to_echo_the_notice(self):
        for agent in ("claude-code", "grok"):
            with self.subTest(agent=agent):
                event = self.start_event(agent, self.sid)
                line = event["systemMessage"]
                context = event["hookSpecificOutput"]["additionalContext"]
                self.assertIn(self.original["slug"], line)
                self.assertNotIn("Do not repeat", line)
                self.assertIn("Do not repeat the reminder or its IDs unless asked", context)
                self.assertIn("--reviewed", context)
                self.assertNotIn("systemMessage", self.start_event(agent, self.sid))

    def test_grok_displays_the_version_alongside_a_stable_name(self):
        line = self.opening("grok", self.sid)
        self.assertIn(self.original["slug"] + "#" + second_opinion.version(self.original)[:8].upper(), line)

    def test_grok_can_resume_from_the_actual_hook_message_without_receipt_writes(self):
        log = self.home / ".grok" / "sessions" / "project" / self.sid / "updates.jsonl"
        log.parent.mkdir(parents=True)
        with mock.patch("notice_delivery._database", side_effect=PermissionError):
            line = self.opening("grok", self.sid)
            event = {"method": "_x.ai/session/update", "timestamp_us": int(self.now * 1e6),
                     "params": {"sessionId": self.sid,
                                "update": {"sessionUpdate": "hook_annotation", "message": line}}}
            log.write_text(json.dumps(event) + "\n", encoding="utf-8")
            self.now += 31
            self.assertEqual(self.opening("grok", self.sid), "")
            self.assertEqual(self.opening("grok", self.other), line)
            with mock.patch.dict(sys.modules, {"notice_delivery": None}):
                self.assertEqual(self.opening("grok", self.sid), "")
                self.assertEqual(self.opening("grok", self.other), line)
            self.propose("shipments")
            fresh = self.opening("grok", self.sid)
            self.assertIn("shipments", fresh)
            self.assertNotIn("invoices", fresh)
