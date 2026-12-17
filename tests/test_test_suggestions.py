"""Exercise the real use hooks and the human queue with a disposable installation."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from kit_env import KitEnvCase


class FunctionalTestSuggestions(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "skills"
        self.env["SKILLFORGE_STORE"] = str(self.store)
        self.skill = "invoice-import"
        self.document = self.install(self.skill)

    def install(self, skill, store=None):
        doc = (store or self.store) / skill / "SKILL.md"
        doc.parent.mkdir(parents=True)
        doc.write_text(f"---\nname: {skill}\ndescription: Importar uma cobrança sem duplicar o lançamento.\n---\n"
                       "Never copy secret-test-123.\n", encoding="utf-8")
        return doc

    def cli(self, *args, event=None):
        r = self.run_py("session_learning.py", *args, stdin_text=json.dumps(event or {}))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def use(self, *args, skill=None):
        return json.loads(self.cli("--use", "--skill", skill or self.skill, "--json", *args))

    def pending(self):
        return json.loads(self.cli("--pending", "--json"))

    def one(self):
        queue = self.pending()
        self.assertEqual(queue["pending"], 1)
        item = next(i for i in queue["items"] if i["status"] == "pending")
        self.assertTrue(item["test_suggestion"])
        return item["slug"]

    def test_three_distinct_tasks_create_one_idea_without_assessing_or_applying(self):
        before = self.document.read_bytes()
        task = self.use()["task"]
        self.use("--task", task)
        self.use()
        self.assertEqual(self.pending()["total"], 0)
        output = self.use("--language", "pt-BR")
        slug = self.one()
        self.assertEqual(output["test_suggestion"], slug)
        prop = json.loads((self.data / f"state/proposals/{slug}.json").read_text(encoding="utf-8"))
        self.assertNotIn("change", prop)
        self.assertNotIn("secret-test-123", json.dumps(prop))
        self.assertNotIn(str(self.store), json.dumps(prop))
        self.assertEqual(prop["advice"]["recommendation"], "approve")
        self.assertTrue(all(prop["advice"][field] for field in ("why", "benefit", "objection", "reason")))
        card = self.cli("--show", slug)
        for word in ("teste funcional", "3 tarefas", "APROVAR"):
            self.assertIn(word, card)
        self.assertEqual(json.loads(self.cli("--reviews", "--json"))["missing"], 3)
        self.assertEqual(self.decide(slug, "accepted").returncode, 0)
        self.use()
        self.assertEqual(self.pending()["total"], 1)
        self.assertEqual(self.pending()["accepted_unapplied"], 1)
        self.assertEqual(self.document.read_bytes(), before)
        self.assertEqual(self.cli("--list-tests", "--skill", self.skill, "--json").strip(), "[]")
        self.assertFalse((self.data / "SKILL-LOG.md").exists())
        self.cli("--verify-chain")

    def test_high_impact_hermes_hook_and_cursor_invoke_need_no_feedback_or_wrap_up(self):
        self.env["SKILLFORGE_HIGH_IMPACT"] = "other, invoice-import, deploy"
        event = {"session_id": "private-s", "turn_id": "private-t", "skill": self.skill,
                 "via": "invoke", "tool_output": "secret-response"}
        notice = self.cli("--hermes-tool", event=event)
        slug = self.one()
        self.assertIn(slug, notice)
        self.assertNotIn("secret-response", self.cli("--show", slug))
        self.assertEqual(self.decide(slug, "rejected").returncode, 0)
        for i in range(4):
            self.cli("--hermes-tool", event=dict(event, turn_id=str(i)))
        self.assertEqual(self.pending()["total"], 1)
        self.install("deploy")
        notice = self.cli("--cursor-tool", event={"conversation_id": "s", "generation_id": "t",
                                                "tool_name": "Skill", "tool_input": {"skill": "deploy"}})
        self.assertIn(self.one(), notice)
        self.assertIn("deploy", self.one())
        self.cli("--verify-chain")

    def test_no_trigger_on_reads_alone_audit_or_outside_store(self):
        self.env["SKILLFORGE_HIGH_IMPACT"] = self.skill
        def read(session, path):
            self.cli("--agy-tool", event={"conversationId": session, "toolCall": {"args": {"Path": str(path)}}})
        read("a", self.document)
        read("a", self.store / "skill-stocktake" / "SKILL.md")
        self.assertEqual(self.pending()["total"], 0)
        read("b", self.install(self.skill, self.home / "other" / "skills"))
        task = json.loads(self.cli("--reviews", "--session", "b", "--json"))["items"][0]["task"]
        self.cli("--reviewed", "--task", task, "--skill", self.skill, "--reason", "The import was correct.")
        self.assertEqual(self.pending()["total"], 0)
        read("c", self.document)
        task = json.loads(self.cli("--reviews", "--session", "c", "--json"))["items"][0]["task"]
        self.assertEqual(self.pending()["total"], 0)
        self.cli("--reviewed", "--task", task, "--skill", self.skill, "--reason", "The import was correct.")
        self.one()
        self.assertEqual(json.loads(self.cli("--reviews", "--task", task, "--json"))["items"][0]["status"],
                         "no_change")

    def test_uses_are_isolated_per_store_and_missing_or_redirected_skills_do_not_count(self):
        self.use()
        self.use()
        other = self.home / "second" / "skills"
        self.env["SKILLFORGE_STORE"] = str(other)
        self.install(self.skill, other)
        self.use()
        self.assertEqual(self.pending()["total"], 0)
        self.env["SKILLFORGE_HIGH_IMPACT"] = "unknown,alias"
        self.use(skill="unknown")
        (other / "alias").symlink_to(self.document.parent, target_is_directory=True)
        self.use(skill="alias")
        self.assertEqual(self.pending()["total"], 0)
        self.env["SKILLFORGE_STORE"] = str(self.store)
        self.use()
        self.one()

    def test_registered_check_is_never_run_or_duplicated_on_use_or_bad_registry(self):
        self.env["SKILLFORGE_HIGH_IMPACT"] = self.skill
        script = self.home / "check.py"
        script.write_text("from pathlib import Path\nPath('executed').touch()", encoding="utf-8")
        self.cli("--register-test", str(script), "--skill", self.skill)
        self.use()
        self.assertFalse((self.home / "executed").exists())
        self.assertEqual(self.pending()["total"], 0)
        (self.data / "functional-tests.json").write_text("{", encoding="utf-8")
        self.use()
        self.assertEqual(self.pending()["total"], 0)
        self.assertEqual(json.loads(self.cli("--reviews", "--json"))["total"], 2)

    def test_foreign_plugin_with_same_name_does_not_trigger_local_suggestion(self):
        self.env["SKILLFORGE_HIGH_IMPACT"] = self.skill
        tool = {"skill": "third-party:" + self.skill}
        self.cli("--cc-skill", event={"session_id": "a", "tool_input": tool})
        self.cli("--cursor-tool", event={"conversation_id": "b", "generation_id": "c",
                                         "tool_name": "Skill", "tool_input": tool})
        self.assertEqual(self.pending()["total"], 0)
        self.assertEqual(json.loads(self.cli("--reviews", "--json"))["total"], 2)

    def test_an_edit_review_can_confirm_a_read_without_turning_the_test_into_an_edit(self):
        self.env["SKILLFORGE_HIGH_IMPACT"] = self.skill
        self.cli("--cursor-tool", event={"conversation_id": "b", "generation_id": "c",
                                         "tool_name": "Read", "tool_input": {"file_path": str(self.document)}})
        task = json.loads(self.cli("--reviews", "--json"))["items"][0]["task"]
        self.assertEqual(self.pending()["total"], 0)
        self.cli("--propose", "--task", task, "--skill", self.skill, "--title", "Skip empty batches",
                 "--text", "Do not import empty batches.", "--language", "en")
        items = self.pending()["items"]
        self.assertEqual(len(items), 2)
        edit = next(item for item in items if item.get("automatic"))
        idea = next(item for item in items if item.get("test_suggestion"))
        self.assertIn("APPROVE", self.cli("--show", idea["slug"]))
        self.assertEqual(json.loads(self.cli("--reviews", "--json"))["items"][0]["proposal"], edit["slug"])
        self.cli("--verify-chain")

    def test_concurrent_hooks_and_independent_improvement_share_queue_without_blocking(self):
        self.install("deploy")
        self.env["SKILLFORGE_HIGH_IMPACT"] = "deploy,invoice-import"
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda s: self.cli("--cc-skill", event={"session_id": s,
                          "tool_input": {"skill": self.skill}}), map(str, range(6))))
        self.one()
        self.use(skill="deploy")
        self.assertEqual(self.pending()["total"], 1)
        self.cli("--propose", "--skill", self.skill, "--title", "Skip empty batches",
                 "--text", "Do not import empty batches.")
        self.assertEqual(self.pending()["total"], 2)
        edit, = [i for i in self.pending()["items"] if i.get("automatic")]
        decision = self.decide(edit["slug"], "accepted")
        self.assertEqual(decision.returncode, 0, decision.stderr)
        self.assertIn("Do not import empty batches.", self.document.read_text(encoding="utf-8"))
        self.assertIn(edit["slug"], (self.data / "SKILL-LOG.md").read_text(encoding="utf-8"))
        self.one()
        self.cli("--verify-chain")

    def test_broken_queue_does_not_block_use_or_create_an_unverified_idea(self):
        self.env["SKILLFORGE_HIGH_IMPACT"] = self.skill
        bad = self.data / "state/proposals/bad.json"
        bad.parent.mkdir(parents=True)
        bad.write_text("{", encoding="utf-8")
        self.use()
        self.assertEqual(list(bad.parent.iterdir()), [bad])
        self.assertFalse((self.data / "state/ledger.jsonl").exists())
        self.assertEqual(json.loads(self.cli("--reviews", "--json"))["total"], 1)
