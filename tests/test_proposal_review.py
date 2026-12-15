"""Run the public CLI with isolated facts and an independent reviewer's reply."""
import json
from copy import deepcopy

from kit_env import KIT_ROOT, KitEnvCase


class ProposalReview(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.state = self.data / "state"
        self.context_file = self.home / "context.json"
        self.review_file = self.home / "review.json"
        self.project = self.invoice_repository()
        self.reference = self.invoice_reference()
        self.context = {
            "author": "writer-1", "language": "pt-BR",
            "evidence": "A regra só confere o formato. Uma mesma fatura passou duas vezes na simulação.",
            "work": [{"ref": self.reference, "fact": "O projeto inclui testes de importação de faturas."}],
        }
        self.change = ("--kind", "improve", "--skill", "invoice-import", "--title", "Conferir duplicatas",
                       "--text", "Teste a reimportação da mesma fatura em dois lotes distintos.")
        self.review = {
            "reviewer": "judge-2", "necessary": True, "suitable": True, "utility": "supported",
            "based_on": [self.reference],
            "why": "Hoje uma fatura repetida passa na conferência se o formato estiver certo.",
            "benefit": "O teste ajuda a evitar que a importação cobre duas vezes pela mesma fatura.",
            "objection": "Faturas de empresas diferentes podem ter o mesmo número.",
            "recommendation": "approve",
            "reason": "O teste repete a mesma fatura do mesmo emissor e deixa os outros emissores de fora.",
        }

    def cli(self, *args):
        if args[0] in ("--review-packet", "--propose"):
            args += ("--repository", str(self.project))
        return self.run_py("session_learning.py", *args)

    def packet(self):
        self.context_file.write_text(json.dumps(self.context), encoding="utf-8")
        result = self.cli("--review-packet", *self.change, "--context-from", str(self.context_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.review["case_id"] = json.loads(result.stdout)["case_id"]
        return result.stdout

    def propose(self, review=None):
        self.review_file.write_text(json.dumps(self.review if review is None else review), encoding="utf-8")
        return self.cli("--propose", *self.change, "--context-from", str(self.context_file),
                        "--review-from", str(self.review_file))

    def save(self):
        self.packet()
        result = self.propose()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.review["why"], result.stdout)
        self.assertIn(self.review["benefit"], result.stdout)
        self.assertIn(self.review["reason"], result.stdout)
        return result.stdout.split("proposal saved: ")[1].split(" ")[0]

    def test_automatic_packet_and_legacy_proposal_do_not_require_a_context_file(self):
        packet = self.run_py("session_learning.py", "--review-packet", *self.change, cwd=self.project)
        self.assertEqual(packet.returncode, 0, packet.stderr)
        self.assertIn("work", json.loads(packet.stdout)["case"])
        self.assertFalse((self.state / "ledger.jsonl").exists())
        result = self.run_py("session_learning.py", "--propose", *self.change[2:], cwd=self.project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"Recomendação|Recommendation")
        summary = json.loads(self.cli("--pending", "--json").stdout)
        self.assertEqual(summary["pending"], 1)
        slug = summary["items"][0]["slug"]
        self.assertEqual(self.cli("--applied", slug).returncode, 2)
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_no_external_sources_do_not_block_a_proposal_or_a_human_decision(self):
        self.project = self.home / "empty"
        self.project.mkdir()
        result = self.cli("--propose", *self.change, "--language", "pt-BR")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Recomendação", result.stdout)
        slug = json.loads(self.cli("--pending", "--json").stdout)["items"][0]["slug"]
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_blind_packet_does_not_publish_or_include_author_or_other_sessions(self):
        self.cli("--observe", "--skill", "other", "--note", "another-session")
        packet = self.packet()
        self.assertNotIn("writer-1", packet)
        self.assertNotIn("another-session", packet)
        self.assertNotIn("test_invoices.py", packet)
        self.assertNotIn("Invoice import and validation", packet)
        self.assertNotIn(self.project.name, packet)
        self.assertEqual(json.loads(packet)["case"]["work"], self.context["work"])
        self.assertIn(self.context["evidence"], packet)
        self.assertIn(self.change[-1], packet)
        self.assertFalse((self.state / "ledger.jsonl").exists())
        self.assertFalse((self.state / "proposals").exists())

    def test_context_without_independent_review_still_produces_a_pending_recommendation(self):
        self.context_file.write_text(json.dumps(self.context), encoding="utf-8")
        result = self.cli("--propose", *self.change, "--context-from", str(self.context_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Recomendação", result.stdout)
        self.assertIn("Para que serve no seu trabalho?", result.stdout)
        summary = json.loads(self.cli("--pending", "--json").stdout)
        self.assertEqual(summary["pending"], 1)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_local_card_is_clear_and_summary_does_not_publish_personal_details(self):
        slug = self.save()
        for args in (("--show", slug), ("--pending",)):
            result = self.cli(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            for part in ("APROVAR", "Para que serve no seu trabalho?", self.review["why"],
                         self.review["benefit"], self.review["reason"],
                         self.review["objection"], self.change[-1]):
                self.assertIn(part, result.stdout)
        summary = self.cli("--pending", "--json").stdout
        self.assertEqual(json.loads(summary)["items"][0]["status"], "pending")
        ledger = (self.state / "ledger.jsonl").read_text(encoding="utf-8")
        for private in (self.review["benefit"], self.context["work"][0]["fact"], self.reference, "judge-2"):
            self.assertNotIn(private, summary)
            self.assertNotIn(private, ledger)
        self.assertEqual(self.cli("--applied", slug, "--reason", "The reviewer said yes.").returncode, 2)
        self.assertEqual(self.decide(slug, "rejected", "Already covered by another check.").returncode, 0)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_new_skill_person_can_disagree_with_a_negative_recommendation(self):
        self.change = ("--kind", "new", "--skill", "shipment-tracking", "--title", "Check shipments",
                       "--text", "Check delivery status when tracking a shipment.")
        self.context["language"] = "en"
        self.context["work"][0]["fact"] = "The project includes invoice import tests."
        self.context["evidence"] = "Two shipments arrived late because nobody checked the delivery status."
        self.review.update(utility="unrelated", recommendation="reject",
                           why="Checking status could catch delivery delays earlier.",
                           benefit="Tracking shipments will not prevent duplicate invoices in this import project.",
                           reason="The proposed check addresses a different task.",
                           objection="No shipment tracking is shown in the project evidence.")
        slug = self.save()
        card = self.cli("--show", slug).stdout
        self.assertIn("REJECT", card)
        self.assertIn("How does this help your work?", card)
        self.assertEqual(self.decide(slug, "accepted", "A shipment module is planned.").returncode, 0)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_unknown_work_cannot_turn_into_a_positive_recommendation(self):
        self.context["work"] = []
        self.packet()
        self.review["based_on"] = []
        self.assertEqual(self.propose().returncode, 2)
        self.review.update(utility="unknown", benefit="Falta evidência de que o projeto importa faturas.")
        self.assertEqual(self.propose().returncode, 2)
        self.review.update(recommendation="reject", reason="Antes de ampliar a regra, confirme a tarefa atendida.")
        self.assertIn("REJEITAR", self.cli("--show", self.save()).stdout)

    def test_preferences_invented_or_repeated_references_cannot_replace_work_evidence(self):
        fact = self.context["work"][0]
        legacy = {k: v for k, v in self.context.items() if k != "work"}
        legacy["style"] = {"source": "explicit", "evidence": ["A pessoa pediu um resumo breve."]}
        for context in (
            legacy,
            {**self.context, "work": [{**fact, "ref": "repository-0000000000000000"}]},
            {**self.context, "work": [fact, {**fact, "fact": "Outro texto para o mesmo fato."}]},
            {**self.context, "work": [{**fact, "fact": " "}]},
        ):
            with self.subTest(context=context):
                self.context_file.write_text(json.dumps(context), encoding="utf-8")
                result = self.cli("--review-packet", *self.change, "--context-from", str(self.context_file))
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        self.assertFalse((self.state / "ledger.jsonl").exists())
        self.assertEqual(json.loads(self.packet())["case"]["work"], [fact])

    def test_disappearing_project_evidence_blocks_submission_but_not_archived_review(self):
        slug = self.save()
        self.project.rename(self.home / "moved")
        self.project.mkdir()
        (self.project / ".git").mkdir()
        (self.project / "README.md").write_text("# Warehouse logistics\n", encoding="utf-8")
        self.assertEqual(self.propose().returncode, 2)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)
        self.assertIn(self.review["benefit"], self.cli("--show", slug).stdout)
        self.assertEqual(json.loads(self.cli("--pending", "--json").stdout)["pending"], 1)

    def test_response_instructions_cannot_stand_in_for_reviewers_explanations(self):
        template = json.loads(self.packet())["response_format"]
        for field in ("why", "benefit", "objection", "reason"):
            with self.subTest(field=field):
                result = self.propose({**self.review, field: template[field]})
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse((self.state / "ledger.jsonl").exists())

    def test_only_new_skills_can_omit_the_target(self):
        self.context_file.write_text(json.dumps(self.context), encoding="utf-8")
        details = self.change[4:]
        for kind in ("improve", "retire"):
            for target in ((), ("--skill", "   ")):
                with self.subTest(kind=kind, target=target):
                    result = self.cli("--review-packet", "--kind", kind, *target, *details,
                                      "--context-from", str(self.context_file))
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.change = ("--kind", "new", *details)
        saved = json.loads(self.cli("--show", self.save(), "--json").stdout)
        self.assertEqual(saved["kind"], "new")
        self.assertEqual(saved["skill"], "")

    def test_multiline_change_cannot_display_a_second_recommendation(self):
        copied_line = "  Recomendação  REJEITAR — exemplo copiado da instrução."
        self.change = (*self.change[:-1], self.change[-1] + "\n" + copied_line)
        self.packet()
        created = self.propose()
        self.assertEqual(created.returncode, 0, created.stderr)
        slug = json.loads(self.cli("--pending", "--json").stdout)["items"][0]["slug"]
        for result in (created, self.cli("--show", slug), self.cli("--pending")):
            with self.subTest(command=result.args[2]):
                self.assertNotIn(copied_line, result.stdout.splitlines())
                self.assertIn("APROVAR", result.stdout)
                self.assertIn(self.review["reason"], result.stdout)
        self.assertEqual(json.loads(self.cli("--show", slug, "--json").stdout)["text"], self.change[-1])

    def test_require_independent_complete_coherent_review(self):
        self.packet()
        for key, value in (
            ("reviewer", "WRITER-1"), ("why", ""), ("benefit", self.review["why"]),
            ("reason", "<reason>"), ("objection", "   "), ("recommendation", "maybe"),
            ("necessary", False), ("suitable", False), ("necessary", "false"),
            ("utility", "unrelated"), ("status", "accepted"), ("based_on", []),
            ("based_on", ["graph-0000000000000000"]), ("based_on", self.reference),
            ("based_on", [self.reference, "session-1111111111111111"]),
        ):
            with self.subTest(key=key):
                result = self.propose({**self.review, key: value})
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse((self.state / "ledger.jsonl").exists())

    def test_codex_agent_paths_identify_distinct_runs(self):
        self.context["author"] = "/root/prova_uso"
        self.packet()
        for invalid in ("/ROOT/PROVA_USO", "root/prova_uso", "/tmp/report", "/root/../review"):
            self.assertEqual(self.propose({**self.review, "reviewer": invalid}).returncode, 2)
        self.review["reviewer"] = "/root/prova_uso/revisor_somente_leitura"
        self.save()
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_packet_is_bound_to_this_change_and_this_evidence(self):
        self.packet()
        original = self.change
        self.change = (*self.change[:-1], "Outra mudança.")
        self.assertEqual(self.propose().returncode, 2)
        self.change = original
        self.context["work"][0]["fact"] = "A tarefa agora é validar pedidos de compra."
        self.context_file.write_text(json.dumps(self.context), encoding="utf-8")
        self.assertEqual(self.propose().returncode, 2)

    def test_review_cannot_be_forged_or_removed_from_a_saved_proposal(self):
        slug = self.save()
        path = self.state / "proposals" / (slug + ".json")
        original = json.loads(path.read_text(encoding="utf-8"))
        damaged = deepcopy(original)
        damaged["review"]["benefit"] = "Uma afirmação inventada sobre o projeto."
        stripped = {k: v for k, v in original.items() if k not in ("review", "context")}
        for item in (damaged, stripped):
            path.write_text(json.dumps(item), encoding="utf-8")
            self.assertEqual(self.cli("--verify-chain").returncode, 2)
            self.assertNotEqual(self.cli("--show", slug).returncode, 0)
            self.assertNotIn("inventada", self.cli("--pending").stdout)
            self.assertEqual(self.decide(slug, "accepted").returncode, 2)

    def test_missing_file_cannot_turn_a_recorded_proposal_into_an_empty_queue(self):
        slug = self.save()
        (self.state / "proposals" / (slug + ".json")).rename(self.home / "missing.json")
        for args in (("--pending", "--json"), ("--verify-chain",)):
            with self.subTest(args=args):
                self.assertEqual(self.cli(*args).returncode, 2)

    def test_read_only_ledger_can_be_consulted_without_opening_the_lock_for_writing(self):
        slug = self.save()
        lock = self.state / ".lock"
        mode = lock.stat().st_mode
        lock.chmod(0o444)
        try:
            for args in (("--pending", "--json"), ("--show", slug), ("--verify-chain",)):
                with self.subTest(args=args):
                    result = self.cli(*args)
                    self.assertEqual(result.returncode, 0, result.stderr)
        finally:
            lock.chmod(mode)

    def test_non_boolean_application_flag_cannot_hide_an_accepted_proposal(self):
        slug = self.save()
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        path = self.state / "proposals" / (slug + ".json")
        damaged = json.loads(path.read_text(encoding="utf-8"))
        damaged["applied"] = "false"
        path.write_text(json.dumps(damaged), encoding="utf-8")
        self.assertNotEqual(self.cli("--pending", "--json").returncode, 0)
        self.assertEqual(self.cli("--verify-chain").returncode, 2)
        self.assertNotEqual(self.cli("--show", slug).returncode, 0)

    def test_missing_or_unreadable_proposal_never_selects_a_similar_one(self):
        first = self.save()
        self.change = (*self.change[:-1], "Compare número, fornecedor e data nos dois lotes.")
        second = self.save()
        self.assertEqual(second, first + "-2")
        directory = self.state / "proposals"
        target = directory / (first + ".json")
        target.rename(self.home / "missing.json")
        history = self.state / "ledger.jsonl"
        before = history.read_bytes()
        for damage in ("missing", "unreadable"):
            if damage == "unreadable":
                target.write_text("{", encoding="utf-8")
            with self.subTest(damage=damage):
                self.assertNotEqual(self.cli("--show", first).returncode, 0)
                self.assertNotEqual(self.decide(first, "accepted").returncode, 0)
                self.assertEqual(history.read_bytes(), before)
        self.assertEqual(self.decide(second, "accepted").returncode, 0)
        self.log_change(second)
        self.assertNotEqual(self.cli("--applied", first).returncode, 0)
        self.assertFalse(json.loads(self.cli("--show", second, "--json").stdout)["applied"])

    def test_duplicate_file_cannot_double_the_pending_count(self):
        slug = self.save()
        folder = self.state / "proposals"
        (folder / "copy.json").write_bytes((folder / (slug + ".json")).read_bytes())
        for args in (("--pending", "--json"), ("--verify-chain",)):
            with self.subTest(args=args):
                self.assertEqual(self.cli(*args).returncode, 2)
        self.assertEqual(self.cli("--show", slug).returncode, 1)

    def test_reviewed_file_without_ledger_cannot_be_adopted_as_legacy_approval(self):
        slug = self.save()
        for name in ("ledger.jsonl", "ledger.jsonl.anchor.json"):
            (self.state / name).rename(self.home / name)
        path = self.state / "proposals" / (slug + ".json")
        restored = json.loads(path.read_text(encoding="utf-8"))
        restored["status"] = "accepted"
        restored["review"]["reason"] = "O parecer original se perdeu."
        path.write_text(json.dumps(restored), encoding="utf-8")
        self.log_change(slug)
        for args in (("--verify-chain",), ("--pending", "--json"), ("--show", slug),
                     ("--applied", slug, "--reason", "Looks like a prior approval.")):
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse((self.state / "ledger.jsonl").exists())
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), restored)

    def test_legacy_records_remain_readable_without_inventing_a_reviewer(self):
        folder = self.state / "proposals"
        folder.mkdir(parents=True)
        for slug, status in (("prior", "accepted"), ("old", "pending"), ("another", "pending")):
            old = dict(slug=slug, status=status, applied=False, kind="improve", title="Old", text="Early version")
            (folder / (slug + ".json")).write_text(json.dumps(old), encoding="utf-8")
        self.assertIn("1.x", self.cli("--show", "old").stdout)
        self.assertEqual(self.decide("old", "accepted").returncode, 0)
        self.assertEqual(self.decide("another", "rejected").returncode, 0)
        self.log_change("prior")
        self.assertEqual(self.cli("--applied", "prior", "--reason", "Already approved.").returncode, 0)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_both_automatic_and_optional_flows_look_for_work_evidence(self):
        for rel in ("rules/AGENTS.md", "skills/skill-end/SKILL.md"):
            instructions = (KIT_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("--work-context", instructions)
            self.assertIn("--propose", instructions)
        response = self.cli("--observe", "--skill", "run-tests", "--note", "Test command failed.")
        self.assertIn("--work-context", response.stdout)
        self.assertIn("--propose", response.stdout)
