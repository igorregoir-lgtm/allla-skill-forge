"""A disposable Hermes installation and its approval window can have different homes."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import session_learning as engine

HEADER = "---\nname: seats\ndescription: Reserve or release workshop seats for an order.\n---\n"
TABLE = "| Status | Action |\n| --- | --- |\n| confirmed | reserve |\n| cancelled | release |\n"
VOTE = ("accepted", "Ana Reviewer", "Check the reservation before releasing seats.")


class HermesRecovery(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "test store"
        self.doc = self.store / "seats" / "SKILL.md"
        self.doc.parent.mkdir(parents=True)
        self.doc.write_text(HEADER + TABLE, encoding="utf-8")
        installed = self.home / "installation"
        self.target = installed / ".hermes" / "skills" / "skill-forge"
        self.target.parent.mkdir(parents=True)
        self.window = self.home / "review window"
        self.window.mkdir()
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_HIGH_IMPACT="seats",
                        HOME=str(installed), USERPROFILE=str(installed), HERMES_HOME=str(installed / ".hermes"))
        linked = self.run_py("skills_link.py")
        self.assertEqual(linked.returncode, 0, linked.stdout + linked.stderr)
        self.assertTrue((self.target / "seats" / "SKILL.md").samefile(self.doc))

    def cli(self, *args, event=None):
        result = self.run_py("session_learning.py", *args, stdin_text=json.dumps(event or {}))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def suggest(self):
        event = {"session_id": "session", "turn_id": "order", "skill": "seats", "via": "invoke"}
        notice = self.cli("--hermes-tool", event=event)
        proposal, = json.loads(self.cli("--pending", "--json"))["items"]
        self.assertTrue(proposal["test_suggestion"])
        self.assertIn(proposal["slug"], notice)
        self.env.update(HOME=str(self.window), USERPROFILE=str(self.window),
                        HERMES_HOME=str(self.window / ".hermes"))
        return proposal["slug"]

    def check_once(self, slug):
        receipt = json.loads(self.cli("--receipt", slug, "--json", "--language", "en"))
        pt = json.loads(self.cli("--receipt", slug, "--json", "--language", "pt-BR"))
        for result, message in ((receipt, "Test registered"), (pt, "Teste cadastrado")):
            self.assertIn(message, result["summary"])
            self.assertIn("Hermes", result["summary"])
            self.assertNotIn(self.home.parent.name, json.dumps(result))
        self.assertTrue(receipt["applied"] and receipt["functional_verified"], receipt)
        self.assertEqual(receipt["application"]["links"], ["Hermes"])
        self.assertEqual(receipt["application"]["recovered_links"], ["Hermes"])
        self.assertEqual(receipt["application"]["controls"], {"empty": "detected", "broken": "detected"})
        check, = json.loads(self.cli("--list-tests", "--skill", "seats", "--json"))
        self.assertEqual(check["sha256"], receipt["application"]["functional"]["tests"][0]["sha256"])
        self.assertTrue((self.target / "seats" / "SKILL.md").samefile(self.doc))
        self.assertEqual((self.data / "SKILL-LOG.md").read_text(encoding="utf-8").count(slug), 1)
        events = [row["event"] for row in json.loads(self.cli("--show", slug, "--json"))["history"]]
        self.assertEqual(events.count("accepted"), 1)
        self.assertEqual(events.count("applied"), 1)
        if receipt["application"].get("test_author") == "codex":
            self.assertEqual(events.count("test_prepared"), 1)
        self.cli("--verify-chain")

    def review(self):
        slug = self.suggest()
        # Wait for the actual detached worker to exit, including on Windows.
        children = []
        popen = subprocess.Popen

        def launch(*args, **kwargs):
            children.append(popen(*args, **kwargs))
            return children[-1]

        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(engine, "_ask_review", return_value=VOTE) as ask, \
                mock.patch.object(subprocess, "Popen", side_effect=launch):
            self.assertEqual(engine.main(["--review", slug]), 0)
        ask.assert_called_once()
        child, = children
        status = child.wait(timeout=30)
        if status:
            self.fail(self.cli("--receipt", slug, "--json"))
        self.assertFalse((self.window / ".hermes" / "skills" / "skill-forge" / "seats").is_symlink())
        self.check_once(slug)
        self.assertEqual(json.loads(self.cli("--run-tests", "--skill", "seats", "--json"))["status"], "passed")

    def test_review_outside_installed_home_finishes_without_another_request(self):
        self.review()
        self.assertEqual(list(self.window.iterdir()), [])

    def test_review_does_not_link_into_another_valid_hermes_home(self):
        other = self.window / ".hermes" / "skills" / "skill-forge"
        other.mkdir(parents=True)
        local = other / "local"
        local.write_bytes(b"private")
        self.review()
        self.assertEqual(list(other.iterdir()), [local])
        self.assertEqual(local.read_bytes(), b"private")

    def author_suggestion(self):
        self.env["SKILLFORGE_TEST_AUTHOR"] = "codex"
        self.doc.write_text(HEADER + "Release the seat on cancellation.\n", encoding="utf-8")
        return self.suggest()

    def accept_blocked(self, slug):
        self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                         "--reason", VOTE[2]]), 0)
        pending = json.loads(self.cli("--receipt", slug, "--json"))
        self.assertEqual(pending["status"], "accepted")
        self.assertFalse(pending["applied"])
        self.assertIn("Hermes", pending["application"]["error"])
        self.assertNotIn("needs_test_case", pending)
        self.assertEqual(pending["next_action"], "--retry " + slug)
        self.assertNotIn(self.home.parent.name, json.dumps(pending))
        self.assertEqual(json.loads(self.cli("--list-tests", "--skill", "seats", "--json")), [])
        self.assertEqual(list(self.target.iterdir()), [])
        self.cli("--verify-chain")

    def test_replaced_target_stops_before_authorship_and_keeps_the_vote(self):
        slug = self.author_suggestion()
        self.target.rename(self.target.with_name("original"))
        self.target.mkdir()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch("test_author.generate", side_effect=AssertionError("invalid target reached author")) as author:
            self.accept_blocked(slug)
            author.assert_not_called()
        self.cli("--decide", slug, "--decision", "rejected", "--by", VOTE[1], "--reason", "Withdraw my vote.")
        self.assertNotIn("next_action", json.loads(self.cli("--receipt", slug, "--json")))

    def test_conflicting_local_copy_never_calls_the_author(self):
        slug = self.author_suggestion()
        self.env["HERMES_HOME"] = str(self.target.parent.parent)
        link = self.target / "seats"
        link.unlink()
        link.mkdir()
        own = link / "SKILL.md"
        own.write_bytes(b"My copy")
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch("test_author.generate") as author:
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
            author.assert_not_called()
        self.assertEqual(own.read_bytes(), b"My copy")
        result = json.loads(self.cli("--receipt", slug, "--json", "--language", "pt-BR"))
        self.assertNotIn("needs_test_case", result)
        self.assertIn("Hermes", result["summary"])

    def test_target_changes_during_authorship_retry_reuses_the_sealed_case(self):
        slug = self.author_suggestion()
        other = self.window / ".hermes" / "skills" / "skill-forge"
        other.mkdir(parents=True)
        moved = self.target.with_name("original")
        case = b"def check(document, module):\n    return 'Release the seat' in document\n"

        def author_case(*args):
            self.target.rename(moved)
            self.target.mkdir()
            return case, ""

        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch("test_author.generate", side_effect=author_case) as author, \
                mock.patch.object(engine.functional_cases, "execute", wraps=engine.functional_cases.execute) as execute:
            if self.env.get("SF_EXERCISE_DOCKER") != "1":
                execute.side_effect = lambda *args, **kw: int(bool(kw.get("control")))
            self.accept_blocked(slug)
            sealed, = self.data.glob("functional-*.case")
            self.assertEqual(sealed.read_bytes(), case)
            self.target.rmdir()
            moved.rename(self.target)
            self.assertEqual(engine.main(["--retry", slug]), 0)
            author.assert_called_once()
            self.assertEqual(sealed.read_bytes(), case)
        self.assertEqual(list(other.iterdir()), [])
        self.check_once(slug)
