"""Saved choices: a person turns sending on, anyone can turn it off."""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import preferences  # noqa: E402


class Preferences(KitEnvCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def run_cli(self, *argv, terminal=True, answer="yes"):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out), mock.patch("builtins.input", return_value=answer) as ask, \
                mock.patch.object(sys.stdin, "isatty", return_value=terminal):
            code = preferences.main(list(argv))
        return code, out.getvalue(), ask.call_count

    def test_turning_the_second_opinion_on_says_what_leaves_and_needs_a_yes(self):
        code, text, asked = self.run_cli("second-opinion", "on")
        self.assertEqual((code, asked), (0, 1))
        for word in ("SKILL.md", "OpenAI", "Anthropic", "quota"):
            self.assertIn(word, text)
        self.assertEqual(preferences.choice("second-opinion", None), "on")

    def test_any_other_answer_changes_nothing(self):
        for answer in ("", "no", "y"):
            self.assertEqual(self.run_cli("second-opinion", "on", answer=answer)[0], 2)
            self.assertEqual(preferences.choice("second-opinion", None), "")

    def test_an_agent_without_a_terminal_cannot_turn_it_on(self):
        code, _, asked = self.run_cli("second-opinion", "on", terminal=False)
        self.assertEqual((code, asked), (2, 0))
        self.assertEqual(preferences.choice("second-opinion", None), "")

    def test_turning_off_never_asks(self):
        self.run_cli("second-opinion", "on")
        for name in ("second-opinion", "notice"):
            self.assertEqual(self.run_cli(name, "off", terminal=False)[::2], (0, 0))
            self.assertEqual(preferences.choice(name, None), "off")

    def test_one_choice_keeps_the_other(self):
        self.run_cli("notice", "off")
        self.run_cli("second-opinion", "on")
        self.assertEqual(json.loads((self.data / "preferences.json").read_text(encoding="utf-8")),
                         {"notice": "off", "second-opinion": "on"})

    def test_desktop_preference_also_applies_outside_macos(self):
        os.environ.pop("SKILLFORGE_NOTICE", None)
        with mock.patch.object(sys, "platform", "linux"):
            self.assertIn("notice  on", self.run_cli("notice", "on")[1])
            self.assertIn("notice  off", self.run_cli("notice", "off")[1])

    def test_without_arguments_it_shows_the_current_choices(self):
        code, text, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("second-opinion  off", text)

    def test_the_disclosure_is_available_in_portuguese(self):
        _, text, _ = self.run_cli("second-opinion", "on", "--language", "pt-BR", answer="sim")
        self.assertIn("cota", text)
        self.assertEqual(preferences.choice("second-opinion", None), "on")


if __name__ == "__main__":
    unittest.main()
