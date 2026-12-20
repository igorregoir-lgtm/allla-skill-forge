"""A routing edit must change the real first suggestion without stealing unrelated work."""
import json
import os
from unittest import mock

import test_auto_apply as auto
from kit_env import KitEnvCase

RULE = {"target": "invoices", "groups": [["count"], ["arrivals", "sales"]], "exclude": ["ignore"]}
CASE = {"kind": "routing", "input": "count arrivals", "also": ["count sales"], "expected": "invoices",
        "preserve": {"create skills": "skill-creator"}}


class RoutingChange(KitEnvCase):
    run_engine = auto.Automatic.run_engine
    change = auto.Automatic.change

    def setUp(self):
        super().setUp()
        self.root = self.home / "test skills"
        self.rules = self.root / "skill-match/routing.json"
        self.log = self.data / "SKILL-LOG.md"
        self.env.update(SKILLFORGE_STORE=str(self.root), SKILLFORGE_LOG=str(self.log))
        for name, desc in (("skill-match", "Route incoming requests to the best local guide."),
                           ("manifest", "Count arrivals and count sales for weekly reports."),
                           ("invoices", "Pay invoices and check receipts before import."),
                           ("skill-creator", "Create skills for frequently repeated tasks.")):
            folder = self.root / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n# Guide\n", encoding="utf-8")

    def propose(self, rule=RULE, case=CASE, skill="skill-match", refusal=None):
        change = self.change({"routing.json": json.dumps({"version": 1, "rules": [rule]})})
        args = []
        if case is not None:
            source = self.home / "routing case.json"
            source.write_text(json.dumps(case), encoding="utf-8")
            args = ["--acceptance-from", str(source)]
        run = self.run_py("session_learning.py", "--propose", "--kind", "improve", "--skill", skill,
                          "--title", "Count once", "--text", "Use invoices for these counts.", *change, *args)
        self.assertEqual(run.returncode, 2 if refusal else 0, run.stderr)
        if refusal:
            self.assertIn(refusal, run.stderr)
            return
        return run.stdout.split("proposal saved: ")[1].split()[0]

    def assert_pick(self, prompt, name, intent=None):
        result = self.run_py("skill_match.py", prompt, "--top", "1", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        first = json.loads(result.stdout)[0]
        self.assertEqual((first["name"], first.get("intent")), (name, intent))
        hook = self.run_py("session_learning.py", "--cc-prompt",
                           stdin_text=json.dumps({"session_id": name, "prompt": prompt}))
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertIn("Top skill candidates: " + name, hook.stdout)

    def test_approved_rule_changes_the_cli_and_hook_for_both_examples(self):
        for prompt in ("count arrivals", "count sales"):
            self.assert_pick(prompt, "manifest")
        slug = self.propose()
        self.assertFalse(self.rules.exists())
        self.run_engine("--decide", slug, *auto.DECISION)
        receipt = json.loads(self.run_engine("--receipt", slug, "--json"))
        self.assertTrue(receipt["effect_verified"], receipt)
        proof = receipt["application"]["acceptance"]
        self.assertEqual([proof[k] for k in ("before", "candidate", "installed")], ["failed", "passed", "passed"])
        self.assertEqual(proof["controls"]["preserved"], 1)
        first, second, control = proof["routes"]
        for route in (first, second):
            self.assertEqual(route["before"]["skill"], "manifest")
            self.assertEqual(route["installed"], {"skill": "invoices", "source": "approved-rule"})
        self.assertEqual(control["before"]["skill"], control["installed"]["skill"])
        for prompt in ("count arrivals", "count sales"):
            self.assert_pick(prompt, "invoices", "approved-rule")
        self.assert_pick("create skills", "skill-creator")
        self.assert_pick("ignore count arrivals", "manifest")
        self.assertEqual(self.log.read_text(encoding="utf-8").count(slug), 1)
        self.run_engine("--verify-chain")

    def test_invalid_rule_missing_case_or_other_skill_cannot_request_an_edit(self):
        self.propose(rule=dict(RULE, groups=[]), refusal="routing groups")
        self.propose(case=None, refusal="routing case")
        self.propose(skill="invoices", refusal="skill-match improvement")
        self.assertFalse((self.data / "state/ledger.jsonl").exists())

    def test_python_query_reads_rules_from_a_relative_store(self):
        self.rules.write_text(json.dumps({"version": 1, "rules": [RULE]}), encoding="utf-8")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.home)
        with mock.patch.dict(os.environ, self.env, clear=True):
            hits = auto.learning.skill_match.query_index("count arrivals", self.root.relative_to(self.home))
        self.assertEqual((hits[0]["name"], hits[0]["intent"]), ("invoices", "approved-rule"))

    def assert_not_installed(self, slug, reason):
        self.run_engine("--decide", slug, *auto.DECISION, code=2)
        receipt = json.loads(self.run_engine("--receipt", slug, "--json"))
        self.assertFalse(receipt["applied"] or receipt["effect_verified"])
        self.assertIn(reason, receipt["application"]["error"])
        self.assertEqual(receipt["application"]["acceptance"]["before"], "failed")
        self.assertFalse(self.rules.exists())
        self.assertFalse(self.log.exists())

    def test_rule_breaking_the_control_is_not_installed(self):
        rule = dict(RULE, groups=[["count", "create"], ["arrivals", "sales", "skills"]])
        case = {key: value for key, value in CASE.items() if key != "also"}
        self.assert_not_installed(self.propose(rule, case), "routing control failed")
        self.assert_pick("create skills", "skill-creator")

    def test_an_existing_match_cannot_stand_in_for_the_rule_on_a_second_example(self):
        self.assert_pick("pay invoices", "invoices")
        slug = self.propose(case=dict(CASE, also=["pay invoices"]))
        self.assert_not_installed(slug, "acceptance case failed on the candidate")
