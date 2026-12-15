"""The task itself can justify a proposal. Extra sources improve the explanation."""
import json

from kit_env import KitEnvCase


class WorkContext(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "checkout"
        self.repo.mkdir()
        self.state = self.data / "state"
        self.change = ("--skill", "orders", "--title", "Evitar pedidos duplicados",
                       "--text", "Confira se o pedido já foi importado antes de gravar outro.")

    def cli(self, action, *args):
        return self.run_py("session_learning.py", action, *args, "--repository", str(self.repo))

    def hints(self, *args):
        result = self.cli("--work-context", "--skill", "orders", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_current_task_is_enough_even_without_any_other_source(self):
        self.assertEqual(self.hints()["items"], [])
        benefit = "Evita que o estoque seja reduzido duas vezes na reimportação do mesmo pedido."
        reason = "O teste reproduziu o problema com dois lotes do mesmo dia."
        result = self.cli("--propose", *self.change, "--language", "pt-BR", "--benefit", benefit,
                          "--recommendation", "approve", "--reason", reason)
        self.assertEqual(result.returncode, 0, result.stderr)
        queue = json.loads(self.cli("--pending", "--json").stdout)
        self.assertEqual(queue["pending"], 1)
        slug = queue["items"][0]["slug"]
        for view in (result, self.cli("--show", slug), self.cli("--pending")):
            for value in (self.change[-1], benefit, reason, "APROVAR"):
                self.assertIn(value, view.stdout)
        self.assertNotIn(benefit, json.dumps(queue, ensure_ascii=False))
        self.assertNotIn("reviewer", self.cli("--show", slug, "--json").stdout)
        self.assertEqual(self.decide(slug, "rejected").returncode, 0)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_suggestion_survives_unavailable_sources_and_rejection_is_advisory(self):
        result = self.cli("--propose", *self.change, "--graph", str(self.home / "missing.json"),
                          "--benefit", "Não há indicação de que o processo reimporte pedidos.",
                          "--recommendation", "reject", "--reason", "Ainda não vimos lotes repetidos.",
                          "--language", "pt-BR")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("REJEITAR", result.stdout)
        slug = json.loads(self.cli("--pending", "--json").stdout)["items"][0]["slug"]
        self.assertEqual(self.decide(slug, "accepted", "A reimportação entra neste mês.").returncode, 0)

    def test_graph_drives_private_lookup_and_stale_citations_are_detected(self):
        graph = self.repo / "graph.json"
        graph.write_text(json.dumps({"nodes": [{"id": "a", "label": "Order import pipeline"}]}))
        (self.repo / "process_orders.py").touch()
        items = self.hints()["items"]
        self.assertEqual({item["source"] for item in items}, {"graph"})
        self.assertIn("Order import pipeline", items[0]["hint"])
        context = self.home / "context.json"
        context.write_text(json.dumps({
            "author": "agent-1", "language": "en", "evidence": "An order was processed twice.",
            "work": [{"ref": items[0]["ref"], "fact": "This project imports orders."}],
        }))
        args = (*self.change, "--context-from", str(context))
        packet = self.cli("--review-packet", *args)
        self.assertEqual(packet.returncode, 0, packet.stderr)
        self.assertNotIn("Order import pipeline", packet.stdout)
        self.assertNotIn(str(self.repo), packet.stdout)
        graph.write_text("invalid")
        report = self.hints()
        self.assertTrue(report["warnings"])
        self.assertEqual(report["items"][0]["source"], "repository")
        self.assertEqual(self.cli("--review-packet", *args).returncode, 2)
        self.assertFalse((self.state / "proposals").exists())

    def test_observations_are_task_specific_and_usage_does_not_reveal_prompts(self):
        self.state.mkdir()
        records = [
            {"source": "agent", "session": "s1", "skill": "orders", "note": "Order retries doubled stock changes."},
            {"source": "agent", "session": "s2", "skill": "orders", "note": "Other-session task"},
            {"source": "agent", "session": "s1", "skill": "shipping", "note": "Unrelated shipping problem"},
            {"source": "correction_hook", "session": "s1", "skill": "orders", "note": "Raw correction text"},
        ]
        (self.state / "observations.jsonl.1").write_text("\n".join(map(json.dumps, records)))
        use = {"session": "s1", "skill": "orders", "via": "invoke"}
        (self.state / "skills-used.jsonl").write_text((json.dumps(use) + "\n") * 2)
        (self.state / "prompts.jsonl").write_text('{"prompt_preview":"Private words"}')
        result = self.hints("--session", "s1")
        self.assertEqual(result["uses"], 1)
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertEqual(item["source"], "session")
        self.assertIn("stock changes", item["hint"])
        for private in ("Other-session", "Unrelated", "Raw correction", "Private words"):
            self.assertNotIn(private, str(result))
        self.assertEqual(len(self.hints()["items"]), 2)

    def test_no_extra_reviewer_is_needed_for_an_old_client_or_a_new_idea(self):
        result = self.cli("--propose", "--title", "Catch duplicates", "--text", "Compare order IDs.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Recommendation", result.stdout)
        self.assertIn("How does this help your work?", result.stdout)
        self.assertIn("Compare order IDs.", result.stdout)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_missing_usage_cannot_hide_observations_or_prevent_submission(self):
        self.state.mkdir()
        (self.state / "skills-used.jsonl").mkdir()
        item = {"source": "agent", "skill": "orders", "note": "Order import changed stock twice."}
        (self.state / "observations.jsonl").write_text(json.dumps(item))
        result = self.hints()
        self.assertTrue(result["warnings"])
        self.assertEqual(result["items"][0]["source"], "session")
        self.assertEqual(self.cli("--propose", *self.change).returncode, 0)

    def test_a_lost_optional_source_does_not_block_a_direct_suggestion(self):
        result = self.cli("--propose", *self.change, "--context-from", str(self.repo / "moved.json"),
                          "--benefit", "A segunda tentativa não deve gerar outra cobrança.",
                          "--recommendation", "approve", "--reason", "A duplicidade foi reproduzida.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("APROVAR", result.stdout)
        self.assertIn("context", result.stderr.lower())
        self.assertEqual(self.cli("--verify-chain").returncode, 0)

    def test_old_command_finds_a_related_project_without_repeating_private_labels(self):
        (self.repo / "graph.json").write_text(json.dumps({
            "nodes": [{"label": "Importar pedidos da Loja Exemplo"}]}))
        result = self.cli("--propose", *self.change)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("grafo", result.stdout.lower())
        self.assertIn("pedidos", result.stdout)
        self.assertNotIn("Loja Exemplo", result.stdout)
        self.assertNotIn("Loja Exemplo", self.cli("--pending").stdout)

    def test_optional_review_can_use_an_observation_from_the_task_itself(self):
        change = (*self.change, "--why", "Na última importação, o mesmo pedido reduziu o estoque duas vezes.")
        packet = json.loads(self.cli("--review-packet", *change).stdout)
        feedback = {
            "case_id": packet["case_id"], "reviewer": "second-opinion", "necessary": True, "suitable": True,
            "utility": "supported", "based_on": ["task"], "recommendation": "approve",
            "why": "A conferência atual deixou passar um reenvio.",
            "benefit": "O teste de importação pode evitar uma segunda baixa de estoque.",
            "objection": "Pedidos iguais podem ser legítimos.",
            "reason": "O teste distingue dois pedidos de duas tentativas de importar o mesmo pedido.",
        }
        path = self.home / "review.json"
        path.write_text(json.dumps(feedback))
        result = self.cli("--propose", *change, "--review-from", str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("APROVAR", result.stdout)
        self.assertIn("revisão independente", result.stdout)
        self.assertEqual(self.cli("--verify-chain").returncode, 0)
