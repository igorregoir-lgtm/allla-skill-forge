"""Review the promised remedy without suppressing preventive instructions or ideas."""
import sys
import unittest
from copy import deepcopy

from kit_env import KIT_ROOT

sys.path.insert(0, str(KIT_ROOT / "engine"))
import proposal_review  # noqa: E402


class EditEffectiveness(unittest.TestCase):
    def check_instruction(self, title, text, issue="unique", *, independent=False):
        advice = {"observed_script_id": "b" * 64, "observed_issue": issue} if issue else {}
        opinion = {"recommendation": "approve", "reason": "The example worked."}
        prop = dict(kind="improve", title=title, text=text, status="pending", advice=advice,
                    change={"mode": "append", "files": {"SKILL.md": "Example."}})
        if independent:
            prop["review"] = opinion
        else:
            advice.update(opinion, source="agent")
        before = deepcopy(prop)
        summary = proposal_review.decision_summary(prop)
        self.assertEqual(prop, before)
        return summary

    def test_mixed_promises_and_older_proposals_without_telemetry(self):
        for title, body in (
            ("Fix counting of unique codes in boletim script", "The fix is to use a set."),
            ("Fix counting in boletim.py", "Fix the script and clarify the instructions."),
            ("Fix script and update instructions", "Update the instructions."),
            ("Corrigir o programa e esclarecer as instruções", "Ajustar a contagem."),
            ("Corrigir o script", "Corrigir o script e atualizar as instruções."),
        ):
            with self.subTest(title=title):
                summary = self.check_instruction(title, body, issue=None)
                self.assertEqual(summary["recommendation"], "reject")
                self.assertTrue(summary["insufficient_evidence"])
                self.assertEqual(summary["effectiveness"]["status"], "target_unchanged")

    def test_a_workaround_or_example_is_not_a_promised_program_fix(self):
        for title, text, issue in (
            ("Add an example", "Show the operator a sample receipt.", "fields"),
            ("Check the count before publishing", "Check the count before publishing.", "unique"),
            ("Conferir a quantidade", "Avisar sobre campos ausentes.", "fields"),
            ("Contar cada código uma vez", "O script conta as linhas. A instrução não altera o script.", "unique"),
            ("Count each booking once", "Check totals manually without changing the program.", "unique"),
            ("Document the script", "Explain how to fix a script error manually.", "unique"),
        ):
            with self.subTest(title=title):
                summary = self.check_instruction(title, text, issue)
                self.assertEqual(summary["recommendation"], "approve")
                self.assertNotEqual(summary.get("effectiveness", {}).get("status"), "target_unchanged")

    def test_a_separate_opinion_cannot_turn_an_example_into_an_edit(self):
        summary = self.check_instruction("Fix the program", "Fix the counting script.", independent=True)
        self.assertEqual((summary["source"], summary["recommendation"]), ("local", "reject"))

    def test_actual_test_failure_takes_priority_over_lack_of_a_fix(self):
        summary = self.check_instruction("Fix the program", "The test failed on the edited copy.")
        self.assertIn("failed", summary["reason"])
        self.assertFalse(summary["insufficient_evidence"])

    def test_action_in_second_sentence_and_registration_code_are_not_disclaimers(self):
        for text in ("O programa conta 6 vagas. Corrigir o script para considerar uma vez cada inscrição.",
                     "Corrigir o script sem alterar o código de inscrição.",
                     "The report lists duplicates. Fix the script without changing the booking code."):
            with self.subTest(text=text):
                summary = self.check_instruction("Turma", text)
                self.assertEqual(summary["recommendation"], "reject")
        summary = self.check_instruction("Contar cada código uma vez",
                                         "Acrescente uma instrução de conferência manual. O script permanece inalterado.")
        self.assertEqual(summary["recommendation"], "approve")
        self.assertEqual(summary["effectiveness"]["status"], "guidance")

    def test_manual_check_is_guidance_even_with_goal_in_title(self):
        for title, text in (
            ("Contar cada código uma única vez", "Mudança: acrescentar ao SKILL.md a instrução de conferir a "
             "saída do script e contar cada código confirmado uma só vez. Limitação: a correção do próprio "
             "script não pôde ser preparada nesta sessão."),
            ("Count each code once", "Change: add instructions to check the output and count each code once."),
        ):
            with self.subTest(title=title):
                summary = self.check_instruction(title, text)
                self.assertEqual(summary["recommendation"], "approve")
                self.assertEqual(summary["effectiveness"]["status"], "guidance")
