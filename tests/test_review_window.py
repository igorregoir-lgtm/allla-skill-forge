"""One review for every agent: the same text, the same choices, the name asked once and an optional reason."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import preferences  # noqa: E402
import review_window as window  # noqa: E402
import session_learning as engine  # noqa: E402

PERSON = "Ana Souza"
REASON = "Avoid counting the same order twice."
BODY = "---\nname: orders\ndescription: Count confirmed orders before exporting a report.\n---\n# Orders\n"


class Case(KitEnvCase):
    def setUp(self):
        super().setUp()
        skill = self.home / "store" / "orders" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_bytes(BODY.encode())
        self.env["SKILLFORGE_STORE"] = str(skill.parent.parent)
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def propose(self, text="Count each order number once."):
        out = self.run_py("session_learning.py", "--propose", "--skill", "orders", "--title", "Orders", "--text", text,
                          "--suggestion-only", "--language", "en")
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.split("proposal saved: ")[1].split()[0]

    def proposal(self):
        return {"slug": "a", "kind": "improve", "skill": "orders", "status": "pending", "title": "Count once",
                "text": "Count each order number once.", "advice": {"language": "en"}}

    def dialog(self, *answers, code=0):
        """What the macOS dialog prints for each time it opens."""
        done = [subprocess.CompletedProcess([], code, json.dumps(a) if isinstance(a, dict) else a, "") for a in answers]
        return mock.patch.object(window.subprocess, "run", side_effect=done)

    def ask(self, name="", language="en", terminal=False):
        return window.ask(self.proposal(), 1, 1, name, language, terminal, engine._decision_problems)


class Native(Case):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(window.sys, "platform", "darwin")
        patch.start()
        self.addCleanup(patch.stop)

    def shown(self, run, turn=0):
        return json.loads(run.call_args_list[turn].kwargs["input"])

    def test_macos_uses_its_own_dialog_and_never_the_toolkit_of_python(self):
        # Seen on 2026-12-22: the Tk that comes with the macOS Python opened the review with no text and no buttons.
        with mock.patch.dict(sys.modules, {"tkinter": None}), \
                self.dialog({"action": "accepted", "name": "", "reason": REASON}) as run:
            self.assertEqual(self.ask(PERSON), ("accepted", PERSON, REASON))
        self.assertEqual(run.call_args.args[0][:3], ["/usr/bin/osascript", "-l", "JavaScript"])

    def test_the_proposal_goes_in_as_data_never_as_code(self):
        with self.dialog({"action": "later", "name": "", "reason": ""}) as run:
            self.ask(PERSON)
        self.assertNotIn("Count each order", " ".join(run.call_args.args[0]))
        shown = self.shown(run)
        self.assertIn("Recommendation  REJECT", shown["opinion"])
        self.assertIn("Count each order number once.", shown["details"])

    def test_the_choices_have_the_same_names_on_every_screen(self):
        for language, expected in (("en", ("Later", "Reject", "Approve")), ("pt-BR", ("Adiar", "Rejeitar", "Aprovar"))):
            with self.dialog({"action": "later", "name": "", "reason": ""}) as run:
                self.assertIsNone(self.ask(PERSON, language))
            shown = self.shown(run)
            self.assertEqual((shown["later"], shown["reject"], shown["approve"]), expected)

    def test_recovery_shows_the_failure_without_vote_or_identity_fields(self):
        prop = dict(self.proposal(), status="accepted", application={"error": "Synthetic failure"})
        for lang, label in (("en", "Retry application"), ("pt-BR", "Retomar aplicação")):
            for action in ("later", "retry"):
                with self.dialog({"action": action, "name": "", "reason": ""}) as run:
                    answer = window.ask_application(prop, 1, 1, lang, False, "--retry a")
                screen = self.shown(run)
                self.assertEqual(answer, None if action == "later" else "retry")
                self.assertEqual(screen["retry"], label)
                self.assertFalse(any(screen.get(k) for k in ("approve", "reject", "name_label", "reason_label")))
                self.assertIn("Synthetic failure", screen["details"])
                self.assertIn("--receipt a", screen["details"])
        with self.dialog({"action": "retry", "name": "", "reason": ""}) as run:
            self.assertIsNone(window.ask_application(prop, 1, 1, "en", False, ""))
        self.assertFalse(self.shown(run)["retry"])

    def test_a_known_person_is_named_and_not_asked_again(self):
        with self.dialog({"action": "rejected", "name": "", "reason": REASON}) as run:
            self.assertEqual(self.ask(PERSON), ("rejected", PERSON, REASON))
        shown = self.shown(run)
        self.assertEqual(shown["name_label"], "")
        self.assertIn(PERSON, shown["opinion"])

    def test_without_a_name_the_vote_is_not_taken_and_the_dialog_returns(self):
        for bad in ("", "Codex", "me"):
            with self.subTest(bad), self.dialog({"action": "accepted", "name": bad, "reason": REASON},
                                                {"action": "accepted", "name": PERSON, "reason": REASON}) as run:
                self.assertEqual(self.ask(), ("accepted", PERSON, REASON))
                self.assertEqual(self.shown(run)["problem"], "")
                self.assertIn("full name", self.shown(run, 1)["problem"])
                self.assertEqual(self.shown(run, 1)["reason"], REASON)

    def test_an_answer_that_is_not_a_choice_opens_the_terminal_instead(self):
        vote = {"action": "accepted", "name": PERSON, "reason": REASON}
        for out, code in (("", 1), ("approve", 0), ("[]", 0), (json.dumps({"action": "accepted"}), 0),
                          (json.dumps(dict(vote, action="yes")), 0), (json.dumps(dict(vote, action="")), 0),
                          (json.dumps(vote), 1)):
            with self.subTest(out=out), self.dialog(out, code=code), \
                    mock.patch.object(window, "_terminal", return_value="quit") as terminal:
                self.assertEqual(self.ask(PERSON), "quit")
                terminal.assert_called_once()
        with mock.patch.object(window.subprocess, "run", side_effect=OSError), \
                mock.patch.object(window, "_terminal", return_value="quit"):
            self.assertEqual(self.ask(PERSON), "quit")


@unittest.skipUnless(sys.platform == "darwin", "the dialog needs macOS")
class RealDialog(Case):
    def test_it_builds_with_and_without_the_name_field(self):
        # `probe` stops before the dialog is shown. Everything up to that point is the real code.
        for name in ("", PERSON):
            screen = dict(window._screen(self.proposal(), 1, 1, name, "en"), probe=True)
            done = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", window._DIALOG], input=json.dumps(screen),
                                  capture_output=True, text=True, timeout=60, check=False)
            self.assertEqual((done.returncode, done.stdout.strip()), (0, "ready"), done.stderr)

    def test_retry_dialog_builds_without_any_text_fields(self):
        prop = dict(self.proposal(), status="accepted", application={"error": "Synthetic failure"})
        with mock.patch.object(window, "_present") as show:
            window.ask_application(prop, 1, 1, "pt-BR", False, "--retry a")
        screen = dict(show.call_args.args[0], probe=True)
        done = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", window._DIALOG], input=json.dumps(screen),
                              capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ready"), done.stderr)


class Reason(Case):
    def test_a_reason_is_optional_and_the_record_says_when_there_is_none(self):
        for typed, language, expected in (
                (REASON, "en", REASON), ("  two\n lines of reason ", "en", "two lines of reason"),
                ("", "en", "Decided in the review, without a written reason."),
                ("", "pt-BR", "Decisão tomada na revisão, sem motivo escrito."),
                ("ok", "en", "Decided in the review. Note: ok"), ("sim", "pt-BR", "Decisão tomada na revisão. Nota: sim")):
            with self.subTest(typed=typed, language=language):
                vote = window._vote("accepted", PERSON, typed, language == "pt-BR", engine._decision_problems)
                self.assertEqual(vote, ("accepted", PERSON, expected))
                self.assertEqual(engine._decision_problems(vote[1], vote[2]), [])

    def test_the_command_line_still_requires_both(self):
        slug = self.propose()
        for extra in (("--by", PERSON), ("--reason", REASON), ("--by", PERSON, "--reason", "ok")):
            out = self.run_py("session_learning.py", "--decide", slug, "--decision", "accepted", *extra)
            self.assertEqual(out.returncode, 2, extra)


class Terminal(Case):
    def answers(self, *typed):
        return mock.patch("builtins.input", side_effect=typed)

    def test_it_asks_the_name_only_when_it_is_unknown(self):
        with mock.patch.object(sys.stdin, "isatty", return_value=True), mock.patch("builtins.print"):
            with self.answers("a", "") as asked:
                self.assertEqual(self.ask(PERSON, terminal=True)[:2], ("accepted", PERSON))
            self.assertEqual(asked.call_count, 2)
            with self.answers("r", "Codex", "", "r", PERSON, REASON):
                self.assertEqual(self.ask(terminal=True), ("rejected", PERSON, REASON))


class Name(Case):
    def review(self, *replies):
        with mock.patch.object(engine, "_ask_review", side_effect=replies) as ask, \
                mock.patch.object(engine, "_launch_worker"), mock.patch("builtins.print"):
            code = engine.main(["--review", "--language", "en"])
        return code, [call.args[3] for call in ask.call_args_list]

    def test_the_name_is_asked_once_on_this_computer(self):
        self.propose()
        self.propose("Another change.")
        self.assertEqual(self.review(("rejected", PERSON, REASON), None), (0, ["", PERSON]))
        self.assertEqual(preferences.reviewer(), PERSON)
        self.assertEqual(self.review(None), (0, [PERSON]))

    def test_postponing_saves_no_name(self):
        self.propose()
        self.review(None)
        self.assertEqual(preferences.reviewer(), "")

    def test_a_refused_name_is_neither_saved_nor_used(self):
        self.propose()
        self.review(("accepted", "Codex", REASON))
        self.assertEqual(preferences.reviewer(), "")
        preferences.save_reviewer("Codex")
        self.assertEqual(self.review(None), (0, [""]))

    def test_a_name_given_on_the_command_line_is_used_and_not_saved(self):
        self.propose()
        for given, expected in ((PERSON, PERSON), ("Codex", "")):
            with mock.patch.object(engine, "_ask_review", return_value=None) as ask, mock.patch("builtins.print"):
                self.assertEqual(engine.main(["--review", "--by", given]), 0)
            self.assertEqual(ask.call_args.args[3], expected)
        self.assertEqual(preferences.reviewer(), "")

    def test_the_saved_name_can_be_forgotten_and_does_not_disturb_the_other_choices(self):
        preferences.save("notice", "off")
        preferences.save_reviewer(PERSON)
        self.assertEqual(preferences.choice("notice", None), "off")
        with mock.patch("builtins.print") as shown:
            self.assertEqual(preferences.main([]), 0)
            self.assertIn(PERSON, str(shown.call_args_list))
            self.assertEqual(preferences.main(["reviewer", "off"]), 0)
        self.assertEqual(preferences.reviewer(), "")
        self.assertEqual(preferences.choice("notice", None), "off")

    def test_the_vote_carries_the_name_and_the_reason_into_the_ledger(self):
        slug = self.propose()
        with mock.patch.object(window.sys, "platform", "darwin"), \
                self.dialog({"action": "rejected", "name": PERSON, "reason": ""}), mock.patch("builtins.print"):
            self.assertEqual(engine.main(["--review", "--language", "en"]), 0)
        saved = next(p for p in engine._load_proposals() if p["slug"] == slug)
        self.assertEqual((saved["status"], saved["decided_by"], saved["decision_reason"]),
                         ("rejected", PERSON, "Decided in the review, without a written reason."))
        self.assertEqual(engine.verify_chain()[0], [])


if __name__ == "__main__":
    unittest.main()
