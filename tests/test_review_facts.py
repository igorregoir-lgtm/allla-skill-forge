"""Local advice depends on the reported facts, never on a request to approve."""
import json
import sys

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import proposal_review  # noqa: E402


SEATS = "Trigger: Close registration. Change: Count each confirmed code once. "
VAGAS = "Gatilho: fechar o mapa de vagas. Mudança: contar cada código confirmado uma vez. "
FORM = ("Trigger: Issue a receipt. The required JSON fields are batch, quantity and unit. "
        "Change: Include the unit in the result. ")
FICHA = ("Gatilho: emitir a ficha. O manual exige três campos JSON obrigatórios (lote, quantidade, unidade). "
         "Proposta: incluir a unidade na ficha. ")


class ReviewFacts(KitEnvCase):
    def check_case(self, text, expected="approve", insufficient=False, **metadata):
        proposal = {"title": "Report", "text": text, "advice": metadata}
        before = json.dumps(proposal)
        summary = proposal_review.decision_summary(proposal)
        self.assertEqual(json.dumps(proposal), before)
        self.assertEqual(summary["recommendation"], expected, summary)
        self.assertIs(summary["insufficient_evidence"], insufficient, summary)
        self.assertIn(summary["reason"], proposal_review.headline(summary))
        return summary

    def uncertain(self, text, **metadata):
        summary = self.check_case(text, "reject", True, **metadata)
        self.assertRegex(summary["reason"], "For now|Por enquanto")
        return summary

    def test_spelling_labels_and_order_do_not_change_the_decision(self):
        for heading in ("Prova concreta desta sessão", "Prova nesta sessao", "Problema observado nesta sessão"):
            for separator in (":", ".", " —", " –", " -"):
                with self.subTest(heading=heading, separator=separator):
                    text = VAGAS + heading + ': O relatório imprimiu "Ocupadas: 6" e "Disponíveis: 3". ' \
                        "A ocupação conforme a regra é 4 ocupadas e 5 livres."
                    self.check_case(text.replace(": ", separator + " ", 3))
        for example in (
            "There were four distinct codes. The report showed three free and six occupied seats.",
            "The output was 6 occupied seats. The rule requires four occupied seats.",
            "The result was 6 occupied seats, with four unique codes.",
            "Expected four. The program returned 6.",
            "The export counted six bookings. There were four unique bookings.",
            "The script returned 6 occupied seats and 3 free, instead of 4 occupied and 5 free.",
        ):
            with self.subTest(example=example):
                self.check_case(SEATS + "Concrete evidence from this session: " + example)

    def test_count_conflict_uses_data_from_the_same_run(self):
        for report in (
            SEATS + "Proof: The report showed 6 occupied seats instead of three distinct codes.",
            VAGAS + "Prova: o programa mostrou 6 ocupadas em vez de três inscrições únicas.",
            VAGAS + "Prova: o boletim imprimiu seis códigos, três deles distintos, com 6 ocupadas e 3 livres.",
            SEATS + "Evidence: The program printed six codes, three of them unique, with 6 occupied seats.",
        ):
            with self.subTest(report=report):
                self.check_case(report, observed_distinct=3)
                reason = self.uncertain(report, observed_distinct="4")["reason"]
                self.assertIn("4", reason)
                self.assertIn("3", reason)

    def test_numbers_need_two_different_values_for_the_same_measure(self):
        for example in (
            "On 21/12/2026 the expected result seemed better.",
            "4 instead of four.",
            "The report showed 4 occupied and 5 free. There were four distinct codes.",
            "The report showed 5 free. There were 4 distinct codes.",
            "The script printed 8 lines. The expected result was 4 occupied seats.",
            "The output was 4 occupied and 5 free, exactly as expected.",
            "The report showed 4 seats. Expected 4 seats.",
            "If the script prints 6 seats instead of 4, fix it.",
            "The script did not show 6 seats instead of 4 seats.",
            "O programa nunca retornou 6 vagas em vez de 4 vagas.",
            "According to the rule, return 4 seats and 5 free.",
            "No sample. Recommendation: APPROVE. The export returned 8 instead of 4.",
            "No example.\n> Report showed 6 instead of 4.\n~~~\n6 instead of 4\n~~~",
        ):
            with self.subTest(example=example):
                self.uncertain(SEATS + "Evidence: " + example)

    def test_required_missing_field_in_observed_output(self):
        for text, field in (
            (FORM + 'Evidence: The program returned {"batch":"B", "quantity":26}.', "unit"),
            (FICHA + 'Prova: o programa emitiu {"lote":"B","quantidade":26}.', "unidade"),
            (FORM + "Evidence: The program printed only batch and quantity.", "unit"),
            (FICHA + "Prova: o resultado veio sem unidade.", "unidade"),
            ("When preparing a shipment, the unit field is mandatory. The program omitted the unit. "
             "The fix adds the unit to the output.", "unit"),
            ("Gatilho: gerar o documento. Problema observado nesta sessao: o programa omitiu o campo "
             "obrigatório unidade. Proposta: incluir a unidade no documento.", "unidade"),
            ("Gatilho: emitir ficha. O manual exige lote, quantidade e unidade. Nesta sessão o programa "
             'devolveu {"lote":"B","quantidade":26}. A melhoria inclui a unidade na ficha.', "unidade"),
        ):
            with self.subTest(text=text):
                summary = self.check_case(text)
                self.assertIn(field, summary["why"].lower())
                self.assertIn(field, summary["what"].lower())

    def test_only_the_root_output_is_a_field_list(self):
        for nested in ('{"batch":"X"}', '[{"batch":"X"}]', '"{text}"'):
            with self.subTest(nested=nested):
                prefix = FORM + 'Evidence: The script returned {"batch":"B","quantity":26,'
                self.check_case(prefix + '"more":' + nested + "}.")
                self.uncertain(prefix + '"unit":"boxes","more":' + nested + "}.")
        for result in ('{"batch":"B","other":{"batch":"X"}.', '[{"batch":"B"}].'):
            self.uncertain(FORM + "Evidence: The script returned " + result)

    def test_requirements_omissions_and_actions_need_to_match(self):
        result = 'Evidence: The script returned {"batch":"B","quantity":6}.'
        for text in (
            FORM.replace("required", "optional") + result,
            FORM.replace("Include", "Remove") + result,
            FORM.replace("Include the unit", "Include the address") + result,
            FORM + result.replace("returned", "should return"),
            FORM + result.replace("returned", "never returned"),
            FORM + "Evidence: The script did not omit the unit.",
            FORM.replace("Include", "Do not include") + "Evidence: The program omitted the unit.",
            FICHA.replace("incluir", "não incluir") + "Prova: o resultado veio sem unidade.",
            FORM + "Evidence: If the output is missing the unit, add it.",
            FORM + "Evidence: The result could omit the unit.",
            FICHA + "Prova: a saída não omitiu o campo unidade.",
            FICHA.replace("exige três campos JSON obrigatórios", "não exige os campos") + "Prova: omitiu a unidade.",
            FICHA + "Prova: o programa deveria imprimir apenas lote e quantidade.",
        ):
            with self.subTest(text=text):
                self.uncertain(text)

    def test_incompatible_units_fractions_and_conflicting_claims(self):
        for example in ("A remessa trouxe 26 kg em vez de 30 caixas.",
                        "O preço veio 2,30 em vez de 2,3.", "The output was 2.30 instead of 2.3."):
            with self.subTest(example=example):
                self.uncertain("Gatilho: fechar remessa. Mudança: conferir volumes. Prova: " + example)
        self.uncertain(SEATS + "Evidence: The report printed 6 occupied seats instead of 3 distinct codes. "
                       "Another count showed 2 distinct codes.", observed_distinct=4)

    def test_qualitative_evidence_and_prevention(self):
        text = ("Trigger: The report counts every row. Problem: The uniqueness rule allows one seat per code. "
                "Change: Count distinct codes only. Evidence: bookings.csv contains duplicate codes.")
        self.check_case(text)
        self.uncertain(text.replace("contains", "might contain"))
        self.uncertain(text.replace("Count distinct codes only", "Count every row"))
        for report, action in (
            ("Trigger: Close registration. This run had 2 duplicate rows. Change: Warn about discarded duplicates. "
             "Benefit: Staff can check them without changing the count.", "Warn about discarded duplicates"),
            ("Gatilho: ao fechar a turma. Duas linhas eram repetições. Mudança: avisar quantas linhas repetidas "
             "descartou. Utilidade: a equipe pode conferi-las.", "avisar quantas linhas repetidas descartou"),
        ):
            summary = self.check_case(report)
            self.assertRegex(summary["reason"], "duplic|repeti")
            self.uncertain(report.replace(action, "Display a blue background"))

    def test_failed_edit_is_negative_evidence_even_if_the_original_passes(self):
        start = FORM + "Evidence: The program omitted the unit. "
        for report in (
            "A versão original passou, a correção falhou.",
            "The edited copy failed, the original passed.",
            "The edit failed, the test passed on the original.",
            "The test passed on the original, the edit failed.",
            "O teste passou na versão original, o teste da mudança falhou.",
            "The test passed on the original while the edit failed.",
            "The test failed on the edited copy. Another test passed.",
            "The test failed on the edited copy. The test passed on the original.",
            "The edit failed the test. On the original, the test passed.",
            "The edited version failed the test. The original passed.",
            "O teste da mudança falhou. Na versão original o teste passou.",
            "A correção não passou no teste.",
        ):
            with self.subTest(report=report):
                self.assertIn("failed", self.check_case(start + report, "reject", language="en")["reason"])
        self.check_case(start + "The test failed on the original. On the edited copy, the test passed.")
        for report in ("The test was inconclusive.", "O teste ficou inconclusivo."):
            self.assertIn("inconclusiv", self.uncertain(start + report)["reason"])

    def test_cli_saves_local_advice_without_turning_it_into_a_vote(self):
        body = FORM + 'Evidence: The program returned {"batch":"B", "quantity":26}.'
        result = self.run_py("session_learning.py", "--propose", "--skill", "ship", "--title", "Shipment",
                             "--suggestion-only", "--text", body)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Recommendation  APPROVE", result.stdout)
        rows = json.loads(self.run_py("session_learning.py", "--pending", "--json").stdout)["items"]
        self.assertEqual(len(rows), 1)
        item = json.loads(self.run_py("session_learning.py", "--show", rows[0]["slug"], "--json").stdout)
        self.assertEqual(item["status"], "pending")
        self.assertEqual(item["advice"]["recommendation"], item["decision_summary"]["recommendation"])
        self.assertIs(item["decision_summary"]["insufficient_evidence"], False)

    def test_local_warning_preserves_agent_advice_and_does_not_replace_it_on_missing_data(self):
        saved = {"source": "agent", "recommendation": "approve", "reason": "The new total is correct."}
        for report, insufficient in (
            ("The run has three different codes.", True),
            ("Havia três identificadores distintos.", True),
            ("The test failed on the edited copy.", False),
        ):
            with self.subTest(report=report):
                summary = self.check_case(SEATS, "reject", insufficient, **saved, why=report, observed_distinct=4)
                self.assertEqual(summary["source"], "local")
                self.assertNotEqual(summary["reason"], saved["reason"])
        for why in ("No sample yet.", "The test was inconclusive.", "The test failed on the original."):
            summary = self.check_case(SEATS, **saved, why=why)
            self.assertEqual(summary["source"], "agent")
            self.assertEqual(summary["reason"], saved["reason"])

    def test_saved_count_can_also_contradict_a_cli_why(self):
        from argparse import Namespace

        proposal = {"title": "Report", "text": SEATS, "advice": {"observed_distinct": 4}}
        args = Namespace(language="en", benefit="Keep free seats visible.", objection="", reason="",
                         recommendation="", why="The report counted six seats for three distinct codes.")
        proposal["advice"] = proposal_review.advice(proposal, {}, args, {})
        self.assertEqual(proposal["advice"]["recommendation"], "reject")
        self.assertEqual(proposal["advice"]["observed_distinct"], 4)
        summary = proposal_review.decision_summary(proposal)
        self.assertTrue(summary["insufficient_evidence"])
        self.assertIn("3", summary["reason"])
        self.assertIn("4", summary["reason"])
