"""The notice for Codex, Antigravity and Grok on macOS. No test shows a window or asks for a decision."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import kit_io  # noqa: E402
import mac_notice as notice  # noqa: E402
import second_opinion  # noqa: E402

OPINION = {"necessary": False, "suitable": True, "utility": "supported", "based_on": ["task"],
           "why": "One total was wrong.", "benefit": "Totals stay right.", "objection": "It repeats step two.",
           "recommendation": "reject", "reason": "The rule already exists."}


def proposal(slug="a", **extra):
    return {"slug": slug, "kind": "improve", "skill": "orders", "status": "pending", "title": "Count each order once",
            "text": "Count each order number once.",
            "advice": {"language": "en", "source": "agent", "recommendation": "approve", "reason": "It was seen.",
                       "why": "A report counted one order twice.", "benefit": "Right totals.", "objection": "",
                       "mentions": [], "written_with": "claude"}, **extra}


class Case(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.env.update(SKILLFORGE_NOTICE="on", SKILLFORGE_SECOND_OPINION="on")
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def opinion(self, prop, **changes):
        return mock.patch.object(second_opinion, "read", return_value={
            "state": "done", "reviewer": "codex", "relation": second_opinion.OTHER, "opinion": OPINION, **changes})


class Text(Case):
    def test_it_says_what_changes_why_the_recommendation_and_the_objection(self):
        with self.opinion(proposal()):
            blocks = notice.content(proposal())["blocks"]
        self.assertEqual([title for title, _ in blocks],
                         ["What changes", "Why", "Recommendation: reject", "Second opinion", "Strongest objection"])
        texts = dict(blocks)
        self.assertIn("Count each order", texts["What changes"])
        self.assertEqual(texts["Recommendation: reject"], "The rule already exists.")
        self.assertEqual(texts["Strongest objection"], "It repeats step two.")

    def test_a_missing_opinion_is_said(self):
        self.assertIn("has not been challenged", dict(notice.content(proposal())["blocks"])["Second opinion"])

    def test_portuguese_proposals_get_a_portuguese_notice(self):
        prop = proposal()
        prop["advice"]["language"] = "pt-BR"
        shown = notice.content(prop)
        self.assertEqual((shown["title"], shown["later"], shown["decide"]),
                         ("Melhoria de skill: orders", "Adiar", "Ler e decidir"))
        self.assertEqual(shown["blocks"][2][0], "Recomendação: aprovar")

    def test_the_notice_can_never_become_the_active_app(self):
        # Under the accessory policy a window opened by a child of the front app took the keyboard from it.
        self.assertIn("app.setActivationPolicy($.NSApplicationActivationPolicyProhibited)", notice._WINDOW)
        self.assertNotIn("PolicyAccessory", notice._WINDOW)
        self.assertNotIn("activateIgnoringOtherApps", notice._WINDOW)

    def test_proposal_text_never_enters_the_code_of_the_window(self):
        with mock.patch.object(notice.subprocess, "Popen") as popen:
            popen.return_value.communicate.return_value = ("later\n", "")
            popen.return_value.returncode = 0
            self.assertEqual(notice.ask(notice.content(proposal(skill="'); danger(")), lambda: True), "later")
        self.assertNotIn("danger", " ".join(popen.call_args.args[0]))
        self.assertIn("danger", popen.return_value.communicate.call_args.kwargs["input"])

    def test_every_agent_with_a_window_or_a_program_of_its_own_gets_the_same_card(self):
        for app in ("com.openai.codex", "com.google.antigravity", "com.google.antigravity-ide",
                    "com.anthropic.claudefordesktop", "com.todesktop.230313mzl4w4u92"):
            self.assertIn(app, notice.AGENTS)
        self.assertEqual(set(notice.PROGRAMS), {"codex", "agy", "grok", "claude", "cursor-agent", "hermes"})

    def test_a_python_hermes_launcher_needs_a_specific_pid(self):
        self.assertNotIn("python", notice.PROGRAMS)
        for raw, expected in (("", 0), ("234", 234), ("12x", 0), ("-7", 0), ("2" * 5000, 0)):
            with mock.patch.dict(os.environ, SKILLFORGE_HERMES_PID=raw):
                self.assertEqual(notice.content(proposal())["hermesPid"], expected)
        self.assertIn("Number(parts[0]) === d.hermesPid", notice._WINDOW)
        self.assertIn("parts[1].startsWith('?')", notice._WINDOW)

    def test_the_card_and_the_review_use_the_same_word_for_postponing(self):
        import review_window
        for language in ("en", "pt-BR"):
            prop = proposal()
            prop["advice"]["language"] = language
            self.assertEqual(notice.content(prop)["later"], review_window._screen(prop, 1, 1, "", language)["later"])


class Window(Case):
    def fake(self, *results, code=0):
        window = mock.Mock(returncode=code)
        window.communicate.side_effect = results
        return mock.patch.object(notice.subprocess, "Popen", return_value=window), window

    def test_a_proposal_decided_elsewhere_closes_the_window(self):
        patch, window = self.fake(subprocess.TimeoutExpired("x", 5), ("", ""))
        with patch:
            self.assertEqual(notice.ask({}, lambda: False), "superseded")
        window.terminate.assert_called_once_with()

    def test_any_other_answer_or_exit_is_a_failure(self):
        for out, code in (("approve\n", 0), ("", 0), ("decide\n", 1)):
            patch, _ = self.fake((out, ""), code=code)
            with patch:
                self.assertEqual(notice.ask({}, lambda: True), "failed")
        with mock.patch.object(notice.subprocess, "Popen", side_effect=OSError):
            self.assertEqual(notice.ask({}, lambda: True), "failed")

    @unittest.skipUnless(sys.platform == "darwin", "the window needs macOS")
    def test_the_real_window_builds_and_expires_without_being_shown(self):
        # With no app to follow it never leaves the hidden state, and a life of zero ends it at once.
        payload = dict(notice.content(proposal()), agents=[], terminals=[], life=0)
        self.assertEqual(notice.ask(payload, lambda: True), "expired")
        alone = dict(payload, decide="")
        self.assertEqual(notice.ask(alone, lambda: True), "expired")


class Cycle(Case):
    def setUp(self):
        super().setUp()
        self.queue = [proposal("a"), proposal("b")]
        self.decided = []

    def run_cycle(self, answers, now=1000.0, decide=None):
        answers, seen = iter(answers), []

        def ask(payload, _valid):
            seen.append(payload["slug"])
            return next(answers)

        with mock.patch.object(notice, "ask", ask):
            notice._cycle(lambda: list(self.queue), decide or self.decide, lambda: now)
        return seen

    def decide(self, prop):
        self.decided.append(prop["slug"])
        self.queue = [p for p in self.queue if p["slug"] != prop["slug"]]
        return True

    def test_each_proposal_is_shown_once(self):
        self.assertEqual(self.run_cycle(["later", "later"]), ["a", "b"])
        self.assertEqual(self.run_cycle([]), [])

    def test_later_returns_after_the_wait(self):
        self.run_cycle(["later", "later"])
        self.assertEqual(self.run_cycle([], now=1000.0 + notice.SNOOZE_S - 1), [])
        self.assertEqual(self.run_cycle(["later", "later"], now=1000.0 + notice.SNOOZE_S + 1), ["a", "b"])

    def test_a_changed_proposal_is_shown_again(self):
        self.run_cycle(["later", "later"])
        self.queue[0] = proposal("a", text="Another change.")
        self.assertEqual(self.run_cycle(["later"]), ["a"])

    def test_read_and_decide_opens_the_review_of_the_proposal_shown(self):
        self.run_cycle(["decide", "later"])
        self.assertEqual(self.decided, ["a"])

    def test_postponing_in_the_review_window_does_not_reopen_the_notice(self):
        self.assertEqual(self.run_cycle(["decide", "later"], decide=lambda prop: True), ["a", "b"])

    def test_a_review_window_that_did_not_open_is_explained(self):
        seen = []

        def ask(payload, _valid):
            seen.append(payload)
            return "decide" if len(seen) == 1 else "later"

        self.queue = self.queue[:1]
        with mock.patch.object(notice, "ask", ask):
            notice._cycle(lambda: list(self.queue), lambda prop: False, lambda: 1000.0)
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[1]["decide"], "")
        self.assertIn("--review a --terminal", json.dumps(seen[1]["blocks"]))
        # Acknowledging an error is not a request to postpone the proposal.
        self.assertEqual(self.run_cycle(["later"]), ["a"])

    def test_a_vote_that_was_saved_is_not_reported_as_a_window_failure(self):
        def decide(prop):
            self.decide(prop)
            return False  # The vote is in, a later step failed. --pending shows it.
        self.assertEqual(self.run_cycle(["decide", "later"], decide=decide), ["a", "b"])

    def test_an_expired_or_failed_window_ends_without_counting_as_seen(self):
        for end in ("expired", "failed"):
            self.assertEqual(self.run_cycle([end]), ["a"])
        self.assertEqual(self.run_cycle(["later", "later"]), ["a", "b"])

    def test_a_proposal_still_being_challenged_waits(self):
        def read(prop):
            return {"state": "running", "reviewer": "codex", "relation": second_opinion.OTHER} if prop["slug"] == "a" else None
        with mock.patch.object(second_opinion, "read", read):
            self.assertEqual(self.run_cycle(["later"]), ["b"])

    def test_postponing_elsewhere_closes_an_open_notice(self):
        self.queue = self.queue[:1]

        def ask(_payload, valid):
            self.assertTrue(valid())
            target = notice._snoozed_file()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps({second_opinion.version(self.queue[0]): 2000}), encoding="utf-8")
            self.assertFalse(valid())
            return "superseded"

        with mock.patch.object(notice, "ask", ask):
            notice._cycle(lambda: list(self.queue), self.decide, lambda: 1000)
        self.assertEqual(self.decided, [])

    def test_a_storage_failure_does_not_loop_or_ignore_a_possible_postponement(self):
        with mock.patch.object(notice.notice_state, "available", side_effect=PermissionError):
            self.assertEqual(self.run_cycle([]), [])
        with mock.patch.object(notice.notice_state, "snooze", side_effect=PermissionError):
            self.assertEqual(self.run_cycle(["later"]), ["a"])
        self.assertEqual(self.decided, [])

    def test_a_damaged_state_file_does_not_stop_the_notice(self):
        target = notice._snoozed_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        for damage in ("{", "[]", '{"x": "y"}'):
            target.write_text(damage, encoding="utf-8")
            self.assertEqual(self.run_cycle(["failed"]), ["a"], damage)


class Show(Case):
    def test_outside_macos_there_is_no_window_and_no_error(self):
        for platform in ("linux", "win32"):
            with mock.patch.object(notice.sys, "platform", platform), \
                    mock.patch.object(notice.subprocess, "Popen", side_effect=AssertionError):
                self.assertFalse(notice.enabled())
                self.assertFalse(notice.show(lambda: self.fail("read the queue")))

    def test_it_is_on_by_default_on_macos_and_off_when_asked(self):
        with mock.patch.object(notice.sys, "platform", "darwin"):
            for value, expected in ((None, True), ("", True), ("off", False), ("0", False), ("on", True)):
                os.environ.pop("SKILLFORGE_NOTICE", None)
                if value is not None:
                    os.environ["SKILLFORGE_NOTICE"] = value
                self.assertIs(notice.enabled(), expected, value)

    def test_an_empty_queue_opens_nothing(self):
        with mock.patch.object(notice.paths, "follow_up_allowed", return_value=True), \
                mock.patch.object(notice.sys, "platform", "darwin"), \
                mock.patch.object(notice, "_cycle", side_effect=AssertionError):
            self.assertFalse(notice.show(lambda: []))

    @unittest.skipIf(os.name == "nt", "the notice runs on macOS")
    def test_only_one_notice_at_a_time(self):
        with mock.patch.object(notice.paths, "follow_up_allowed", return_value=True), \
                mock.patch.object(notice.sys, "platform", "darwin"), mock.patch.object(notice.time, "sleep"), \
                mock.patch.object(notice, "_cycle") as cycle:
            with kit_io.exclusive_lock(notice._lock_file()):
                self.assertFalse(notice.show(lambda: [proposal()]))
            cycle.assert_not_called()
            self.assertTrue(notice.show(lambda: [proposal()]))
            cycle.assert_called_once()


class Vote(Case):
    def test_the_notice_only_opens_the_review_and_leaves_the_agents_identity_behind(self):
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "x", "CLAUDECODE": "1", "SKILLFORGE_HERMES_PID": "10"}), \
                mock.patch.object(notice.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            self.assertTrue(notice.review(proposal()))
        argv, env = run.call_args.args[0], run.call_args.kwargs["env"]
        self.assertEqual(argv[2:], [str(KIT_ROOT / "engine" / "session_learning.py"), "--review", "a", "--language", "en"])
        self.assertFalse({"CODEX_THREAD_ID", "CLAUDECODE", "SKILLFORGE_HERMES_PID"} & set(env))
        self.assertEqual(env["SKILLFORGE_DATA"], self.env["SKILLFORGE_DATA"])
        self.assertIn("/usr/local/bin", env["PATH"])

    def test_no_line_of_the_module_records_a_decision(self):
        source = Path(notice.__file__).read_text(encoding="utf-8")
        for vote in ("--decide", "--decision", "cmd_decide", "accepted", "rejected"):
            self.assertNotIn(vote, source)


if __name__ == "__main__":
    unittest.main()
