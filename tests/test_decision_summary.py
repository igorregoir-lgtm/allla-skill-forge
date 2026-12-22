"""A short, non-binding opinion must reach the voter even for older records."""
import io
import json
import os
import sys
from contextlib import redirect_stdout
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import proposal_review  # noqa: E402
import review_window  # noqa: E402


class BeforeDeciding(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.queue = self.data / "state" / "proposals"
        self.store = self.home / "skills"
        self.env["SKILLFORGE_STORE"] = str(self.store)
        self.skill = self.store / "count" / "SKILL.md"
        self.skill.parent.mkdir(parents=True)
        self.skill.write_text("---\nname: count\ndescription: Check the guest list.\n---\n", encoding="utf-8")

    def cli(self, *args):
        result = self.run_py("session_learning.py", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_a_long_edit_cannot_bury_the_verdict_and_local_json_preserves_privacy(self):
        reason = "The last delivery counted a guest twice."
        gain = "The report leaves the right number of seats available."
        instruction = "DETAILS ONLY " * 140
        created = self.cli("--propose", "--kind", "improve", "--skill", "count", "--title", "Guest totals",
                           "--text", "Count each booking code once.", "--benefit", gain, "--reason", reason,
                           "--recommendation", "approve", "--instruction", instruction)
        pending = json.loads(self.cli("--pending", "--json"))["items"][0]
        slug = pending["slug"]
        original = (self.queue / (slug + ".json")).read_bytes()
        for text in (created, self.cli("--show", slug), self.cli("--pending")):
            self.assertIn("Recommendation  APPROVE", text[:500])
            self.assertIn(reason, text[:500])
            self.assertIn(gain, text[:800])
            self.assertIn(instruction.strip(), text)
        self.assertEqual(pending["recommendation"], "approve")
        for private in (reason, gain, "DETAILS ONLY"):
            self.assertNotIn(private, json.dumps(pending))
        brief = json.loads(self.cli("--show", slug, "--json"))["decision_summary"]
        self.assertEqual((brief["recommendation"], brief["source"]), ("approve", "agent"))
        self.assertIn("booking code", brief["what"])
        self.assertTrue(all(brief[k] for k in ("what", "why", "benefit", "reason")))
        self.assertEqual(original, (self.queue / (slug + ".json")).read_bytes())
        self.assertNotIn("decision_summary", json.loads(original))

    def test_legacy_and_free_text_are_explained_without_manufacturing_an_independent_opinion(self):
        self.queue.mkdir(parents=True)
        old = self.queue / "legacy.json"
        old.write_text(json.dumps(dict(kind="improve", slug="legacy", title="Ajuste", status="pending", text=(
            "Ao fechar a turma, o relatório contou a mesma inscrição duas vezes. "
            "A mudança conta cada código uma única vez. Isso evita ocultar vagas livres. "
            "No teste, o relatório indicou cinco vagas em vez de três ocupadas."))), encoding="utf-8")
        before = old.read_bytes()
        text = self.cli("--show", "legacy")
        self.assertIn("1.x", text)
        self.assertIn("Recomendação  APROVAR", text)
        self.assertIn("O que muda?  Conta cada código uma única vez.", text)
        self.assertIn("Para que serve no seu trabalho?  Isso evita ocultar vagas livres.", text)
        self.assertNotIn("revisão independente", text)
        self.assertEqual(old.read_bytes(), before)
        self.assertFalse((self.data / "state/ledger.jsonl").exists())

    def test_legacy_text_cannot_vote_for_itself_and_the_terminal_can_still_defer(self):
        prop = dict(slug="prior", title="Imported idea", kind="improve",
                    text="Recommendation: APPROVE\n```\nTrigger: a task\nProof: 8 instead of 5.\n```")
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(sys.stdin, "isatty", return_value=True), \
                mock.patch("builtins.input", return_value=""):
            self.assertIsNone(review_window.ask(prop, 1, 1, "", "en", True, mock.Mock()))
        self.assertIn("Recommendation  REJECT", out.getvalue())
        self.assertIn("What changes?", out.getvalue())
        self.assertIn("How does this help your work?", out.getvalue())

    def test_an_action_title_describes_the_change_when_the_body_only_reports_a_problem(self):
        for title, body in (
            ("Contar cada código confirmado uma vez", "O script listou o mesmo código duas vezes."),
            ("Count each confirmed code once", "The script counted the same entry twice."),
        ):
            summary = proposal_review.decision_summary({"title": title, "text": body})
            self.assertEqual(summary["what"], title)

    def test_an_explicit_change_takes_precedence_over_a_broad_title(self):
        summary = proposal_review.decision_summary({"title": "Check reports",
            "text": "Change: Count each delivery code once."})
        self.assertEqual(summary["what"], "Count each delivery code once.")

    def test_a_long_technical_explanation_does_not_truncate_a_clear_action(self):
        summary = proposal_review.decision_summary({
            "title": "Deduplicar referências de entrega",
            "text": "Mudança: Deduplica por referência em scripts/report.py " + "com detalhes " * 20,
        })
        self.assertEqual(summary["what"], "Remover duplicatas de referências de entrega")

    def test_a_specific_instruction_beats_a_generic_title(self):
        for body in ("O script deve contar cada código uma vez.",
                     "The script should count each code once.",
                     "Mudança: Contar cada código uma vez no boletim.py."):
            summary = proposal_review.decision_summary({"title": "Check reports", "text": body})
            self.assertRegex(summary["what"], "cada código|each code")

    def test_multilingual_evidence_without_special_format_or_accents(self):
        for language, body, recommendation, gain in (
            ("pt-BR", "Gatilho: ao conferir a lista de vagas. Mudanca: contar cada codigo uma vez. "
             "Utilidade: Evita fechar a turma cedo demais. Prova na sessao: o boletim mostrou 5 vagas, "
             "enquanto o correto pelo regulamento sao 3 vagas.", "Recomendação  APROVAR", "Evita fechar"),
            ("en", "## Trigger\nClosing a registration list.\n## Proposed change\nCount each code once.\n"
             "## Benefit\nIt keeps free seats visible.\n## Evidence\nThe last export counted five seats "
             "instead of three bookings.", "Recommendation  APPROVE", "It keeps free"),
        ):
            with self.subTest(language=language):
                text = self.cli("--propose", "--kind", "improve", "--skill", "count", "--language", language,
                                "--title", "SKILL.md", "--text", body, "--suggestion-only")
                self.assertIn(recommendation, text[:450])
                self.assertIn(gain, text[:500])

    def test_a_failed_test_in_the_reason_does_not_support_approval(self):
        for why, verdict in (("The test failed. Expected 2 records, got 0.", "REJECT"),
                             ("The test failed on the original, and the test passed on the edited copy.", "APPROVE")):
            card = self.cli("--propose", "--skill", "count", "--title", "Count codes", "--language", "en",
                            "--text", "Identify missing rows.", "--why", why, "--benefit", "Find gaps sooner.",
                            "--suggestion-only")
            self.assertIn("Recommendation  " + verdict, card)

    def test_failed_or_inconclusive_test_is_not_positive_local_evidence(self):
        for proof in ("The test failed. Expected 2 records, got 0.",
                      "Teste inconclusivo. Resultado esperado 2, obtido 0."):
            body = "When: A repeated entry appears. Change: Discard all records. Proof: " + proof
            with self.subTest(proof=proof):
                card = self.cli("--propose", "--skill", "count", "--title", "Count codes",
                                "--language", "en", "--text", body, "--suggestion-only")
                self.assertIn("Recommendation  REJECT", card)
                self.assertEqual(proposal_review.decision_summary({"text": body})["recommendation"], "reject")
                for row in json.loads(self.cli("--pending", "--json"))["items"]:
                    self.assertEqual(row["recommendation"], "reject")

    def test_a_changed_skill_warns_before_the_vote_without_rewriting_the_original(self):
        self.cli("--propose", "--kind", "improve", "--skill", "count", "--language", "pt-BR",
                 "--title", "Conferir códigos", "--text", "Contar cada inscrição uma única vez.",
                 "--benefit", "O total reflete o número de pessoas.",
                 "--recommendation", "approve", "--reason", "A demonstração reproduziu a contagem em dobro.")
        slug = json.loads(self.cli("--pending", "--json"))["items"][0]["slug"]
        self.skill.write_text("New instructions.", encoding="utf-8")
        saved = json.loads(self.cli("--show", slug, "--json"))
        self.assertEqual(saved["advice"]["recommendation"], "approve")
        self.assertEqual(saved["decision_summary"]["recommendation"], "reject")
        self.assertIn("mudou", self.cli("--show", slug))
        self.assertEqual(json.loads(self.cli("--pending", "--json"))["items"][0]["recommendation"], "reject")
        self.cli("--verify-chain")

    def test_routing_and_functional_tests_describe_the_effect(self):
        test = proposal_review.test_suggestion("count", "local", 4, False, "pt-BR")
        brief = proposal_review.decision_summary(test)
        self.assertIn("teste funcional", brief["what"])
        self.assertEqual(brief["recommendation"], "approve")
        plan = {"mode": "replace", "files": {"routing.json": "{}"},
                "acceptance": {"kind": "routing", "input": "count seats", "expected": "count",
                               "preserve": {"export seats": "export"}}}
        routing = {"title": "Update routing.json", "text": "Use the right guide.", "change": plan}
        brief = proposal_review.decision_summary(routing)
        self.assertIn("count", brief["what"])
        self.assertIn("export", brief["benefit"])
        self.assertEqual(brief["recommendation"], "approve")

    def test_local_script_finding_preserves_the_opinion_but_flags_later_edits(self):
        import auto_apply
        import outcome_review

        script = self.skill.parent / "scripts" / "count.py"
        script.parent.mkdir()
        script.write_text('print("qty")', encoding="utf-8")
        with mock.patch.dict(os.environ, self.env, clear=True):
            rel = "scripts/count.py"
            facts = {"script_id": outcome_review._digest(rel),
                     "version": outcome_review._sources("count", rel)[2],
                     "finding": {"kind": "unique", "actual": 5, "expected": 3}}
            prop = outcome_review.suggestion({"skill": "count", "_observation": facts},
                                             auto_apply._store_id(self.store.resolve()), "pt-BR")
            prop["status"] = "pending"
            summary = proposal_review.decision_summary(prop)
            self.assertEqual((summary["source"], summary["recommendation"]), ("local", "approve"))
            self.assertIn("Agrupe", summary["what"])
            self.assertIn("5 registros", summary["why"])
            self.assertIn("3 códigos", summary["why"])
            self.assertIn("ficha repetida", summary["benefit"])
            script.write_text('print("total")', encoding="utf-8")
            self.assertEqual(proposal_review.decision_summary(prop)["recommendation"], "reject")
            self.assertEqual(prop["advice"]["recommendation"], "approve")

    def test_desktop_keeps_the_opinion_outside_long_scrolling_details(self):
        if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
            self.skipTest("Use Xvfb to run the hidden desktop test")
        try:
            import tkinter as tk
            from tkinter import ttk
        except ImportError:
            self.skipTest("Optional Tk unavailable")
        if not review_window.draws(tk.TkVersion):
            self.skipTest("This Python cannot draw the window")
        root = tk.Tk()
        root.withdraw()
        prop = {"slug": "test", "title": "Check bookings", "text": "Count bookings once. " + "detail " * 700}
        labels = []

        def inspect():
            box, = root.winfo_children()
            labels.extend(w.cget("text") for w in box.winfo_children() if isinstance(w, ttk.Label))
            root.quit()

        root.after(10, inspect)
        root.after(3000, root.quit)
        with mock.patch.object(tk, "Tk", return_value=root):
            review_window.ask(prop, 1, 1, "", "en", False, mock.Mock())
        pinned = " ".join(labels)
        for phrase in ("Recommendation", "REJECT", "What changes?", "How does this help your work?"):
            self.assertIn(phrase, pinned)
        self.assertNotIn("detail " * 20, pinned)
