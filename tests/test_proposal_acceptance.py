"""Prove the requested outcome independently of the general test registry."""

import json
import os
import time
from unittest import mock

import test_auto_apply as auto
from kit_env import KitEnvCase, read_json_while_replaced

skill_match = auto.learning.skill_match

EXAMPLE = {"kind": "decision", "input": "cancelled", "expected": "exclude"}
TABLE = "\n| State | Action |\n| --- | --- |\n| confirmed | count |\n| cancelled | exclude |\n"


class ProposalAcceptance(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.root = self.home / "test store"
        self.file = self.root / "invoices/SKILL.md"
        self.file.parent.mkdir(parents=True)
        self.file.write_text(auto.BODY, encoding="utf-8")
        self.log = self.data / "SKILL-LOG.md"
        self.env.update(SKILLFORGE_STORE=str(self.root), SKILLFORGE_LOG=str(self.log))
        self.case = self.home / "example.json"
        self.case.write_text(json.dumps(EXAMPLE), encoding="utf-8")

    run_engine = auto.Automatic.run_engine
    propose = auto.Automatic.propose
    stored = auto.Automatic.stored

    def test_acceptance_preview_is_printable_on_windows_legacy_pipes(self):
        # Redirected stdout on Windows can use cp1252 even when the console supports UTF-8.
        cases = [
            (EXAMPLE, ["cancelled", "exclude"]),
            ({"kind": "steps", "input": "Antes", "ordered": ["Revisar", "Registrar"]},
             ["Antes", "Revisar", "Registrar"]),
            ({"kind": "routing", "input": "vendas", "also": ["pedidos"], "expected": "invoices",
              "preserve": {"criar": "skill-creator"}}, ["vendas", "pedidos", "invoices", "criar", "skill-creator"]),
        ]
        for case, labels in cases:
            for pt in (True, False):
                with self.subTest(kind=case["kind"], pt=pt):
                    preview = auto.learning.proposal_review._acceptance_text(case, pt)
                    printed = preview.encode("cp1252").decode("cp1252")
                    for label in labels:
                        self.assertIn(label, printed)

    def test_before_candidate_installed_and_human_vote(self):
        self.file.write_text(auto.BODY + TABLE.replace("exclude", "count"), encoding="utf-8")
        spec = self.home / "change.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": auto.BODY + TABLE}}), encoding="utf-8")
        self.propose("--change-from", str(spec), "--acceptance-from", str(self.case))
        self.assertIn("cancelled", self.run_engine("--show", self.slug))
        self.case.unlink()
        self.run_engine("--decide", self.slug, *auto.DECISION)
        r = json.loads(self.run_engine("--receipt", self.slug, "--json"))
        self.assertTrue(r["effect_verified"])
        self.assertFalse(r["functional_verified"])
        a = r["application"]["acceptance"]
        self.assertEqual([a[k] for k in ("before", "candidate", "installed")], ["failed", "passed", "passed"])
        self.assertNotIn("cancelled", (self.data / "state/ledger.jsonl").read_text())
        self.run_engine("--verify-chain")

    def test_wrong_outcome_and_false_positive_do_not_install(self):
        self.propose("--instruction", TABLE.replace("exclude", "count"), "--acceptance-from", str(self.case))
        self.run_engine("--decide", self.slug, *auto.DECISION, code=2)
        self.assertFalse(self.stored()["applied"])
        self.assertEqual(self.stored()["application"]["acceptance"]["candidate"], "failed")
        self.assertFalse(self.log.exists())
        self.assertEqual(self.file.read_text(), auto.BODY)

    def test_already_passed_is_not_a_proven_effect(self):
        self.file.write_text(auto.BODY + TABLE, encoding="utf-8")
        self.propose("--instruction", auto.LINE, "--acceptance-from", str(self.case))
        self.run_engine("--decide", self.slug, *auto.DECISION)
        self.assertFalse(json.loads(self.run_engine("--receipt", self.slug, "--json"))["effect_verified"])
        self.assertEqual(self.stored()["application"]["acceptance"]["before"], "passed")
        self.assertIn(auto.LINE, self.file.read_text())

    def test_automatic_specific_case_and_background_json(self):
        self.propose("--instruction", TABLE)
        # The app can disappear as soon as its vote returns. Resolve even relative
        # store paths before starting the worker in the kit's own directory.
        project = self.home / "temporary checkout"
        project.mkdir()
        with mock.patch.dict(self.env, SKILLFORGE_STORE=os.path.relpath(self.root, project)):
            run = self.run_py(
                "session_learning.py", "--decide", self.slug, *auto.DECISION, "--background", "--json", cwd=project
            )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["status"], "accepted")
        project.rmdir()
        end = time.monotonic() + 20
        while time.monotonic() < end:
            p = read_json_while_replaced(self.record)
            if p.get("applied") or p.get("application", {}).get("error"):
                break
            time.sleep(0.05)
        self.assertTrue(p["applied"], p.get("application"))
        self.assertEqual(p["application"]["acceptance"]["kind"], "decision")
        self.assertEqual(self.log.read_text().count(self.slug), 1)
        self.run_engine("--verify-chain")

    def test_text_scope_is_not_marked_as_behavioral(self):
        self.propose()
        self.run_engine("--decide", self.slug, *auto.DECISION)
        a = self.stored()["application"]["acceptance"]
        self.assertEqual((a["kind"], a["installed"]), ("content", "passed"))
        self.assertFalse(json.loads(self.run_engine("--receipt", self.slug, "--json"))["effect_verified"])

    def test_no_commands_as_cases(self):
        self.case.write_text(json.dumps(dict(EXAMPLE, command="anything")), encoding="utf-8")
        self.propose("--instruction", TABLE, "--acceptance-from", str(self.case), code=2)
        self.assertFalse(self.log.exists())

    def test_router_handles_engine_not_skill_creation(self):
        for name, desc in [
            ("skill-creator", "Create skills for Skill-Forge users"),
            ("allla-defeitos-loop", "Reproduce and correct defects with tests"),
        ]:
            folder = self.root / name
            folder.mkdir()
            (folder / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: {desc}\n---\n# Example", encoding="utf-8"
            )
        with mock.patch.dict(os.environ, self.env, clear=True):
            for text in (
                "confira se a versão publicada 2.10.0 do Skill-Forge já funciona no ambiente local e complete o que falta",
                "Compare the installed Skill Forge engine with the release and fix the differences",
            ):
                hit = skill_match.query_index(text, self.root, top=1)[0]
                self.assertEqual(hit["name"], "allla-defeitos-loop")
                self.assertEqual(hit["intent"], "engine-maintenance")
                notices = auto.learning._handle_prompt("engine", text, "claude")
                self.assertIn("Top skill candidates: allla-defeitos-loop", " ".join(notices))
            for text in (
                "Create a skill for Skill-Forge",
                "Skill-Forge",
                "Compare two payment schedules",
                "Crie uma skill para verificar a versão do Skill-Forge",
                "Update the Skill-Forge README",
            ):
                self.assertNotIn(
                    "allla-defeitos-loop", [r["name"] for r in skill_match.query_index(text, self.root)]
                )
            (self.root / "allla-defeitos-loop/SKILL.md").unlink()
            text = "Check the installed Skill-Forge version"
            self.assertEqual(skill_match.query_index(text, self.root), [])
            fallback = self.root / "systematic-debugging"
            fallback.mkdir()
            (fallback / "SKILL.md").write_text(
                "---\nname: systematic-debugging\ndescription: Investigate defects.\n---\n", encoding="utf-8"
            )
            self.assertEqual(skill_match.query_index(text, self.root)[0]["name"], "systematic-debugging")

    change = auto.Automatic.change

    def test_steps_must_be_in_approved_order(self):
        case = {
            "kind": "steps",
            "input": "Before dispatch",
            "ordered": ["Check isolated dependencies", "Record skipped tests"],
        }
        self.case.write_text(json.dumps(case), encoding="utf-8")
        for order, expected in [(case["ordered"][::-1], False), (case["ordered"], True)]:
            self.propose("--instruction", "\n".join([case["input"], *order]), "--acceptance-from", str(self.case))
            self.run_engine("--decide", self.slug, *auto.DECISION, code=0 if expected else 2)
            receipt = json.loads(self.run_engine("--receipt", self.slug, "--json"))
            self.assertEqual((receipt["effect_verified"], receipt["applied"]), (expected, expected))

    def test_routing_uses_real_competition_and_guard_prompt(self):
        other = self.root / "skill-creator"
        other.mkdir()
        (other / "SKILL.md").write_text(
            "---\nname: skill-creator\ndescription: Create skills.\n---\n", encoding="utf-8"
        )
        case = {
            "kind": "routing",
            "input": "reconcile receipts",
            "expected": "invoices",
            "preserve": {"create skills": "skill-creator"},
        }
        self.case.write_text(json.dumps(case), encoding="utf-8")
        self.propose(
            *self.change({"SKILL.md": auto.BODY.replace("Check every invoice", "Reconcile receipts")}),
            "--acceptance-from",
            str(self.case),
        )
        self.run_engine("--decide", self.slug, *auto.DECISION)
        receipt = json.loads(self.run_engine("--receipt", self.slug, "--json"))
        self.assertTrue(receipt["effect_verified"])
        self.assertEqual(receipt["application"]["acceptance"]["controls"], {"preserved": 1})
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(skill_match.query_index(case["input"], self.root)[0]["name"], "invoices")

    def test_case_cannot_be_substituted_after_review(self):
        self.propose("--instruction", TABLE, "--acceptance-from", str(self.case))
        data = self.stored()
        data["change"]["acceptance"]["expected"] = "wrong"
        self.record.write_text(json.dumps(data), encoding="utf-8")
        self.run_engine("--decide", self.slug, *auto.DECISION, code=2)
        self.assertEqual(self.file.read_text(), auto.BODY)
        self.assertFalse(self.log.exists())

    def test_failed_start_keeps_exact_queued_vote_for_one_resume(self):
        self.propose("--instruction", TABLE)
        engine = auto.learning
        with (
            mock.patch.dict(os.environ, self.env, clear=True),
            mock.patch.object(engine, "_launch_worker", side_effect=OSError("busy")),
        ):
            code = engine.main(["--decide", self.slug, *auto.DECISION, "--background", "--json"])
        self.assertEqual(code, 1)
        self.assertEqual(self.stored()["application"]["state"], "queued")
        self.assertEqual(self.file.read_text(), auto.BODY)
        self.run_engine("--resume")
        self.run_engine("--resume")
        self.assertEqual(self.log.read_text().count(self.slug), 1)
        self.run_engine("--verify-chain")

    def test_installed_case_failure_rolls_back_before_log(self):
        self.propose("--instruction", TABLE, "--acceptance-from", str(self.case))
        engine = auto.learning
        with (
            mock.patch.dict(os.environ, self.env, clear=True),
            mock.patch.object(engine.proposal_acceptance, "_matches", side_effect=[False, True, False]),
        ):
            self.assertEqual(engine.main(["--decide", self.slug, *auto.DECISION]), 2)
        self.assertFalse(self.stored()["applied"])
        self.assertEqual(self.stored()["application"]["acceptance"]["installed"], "failed")
        self.assertEqual(self.file.read_text(), auto.BODY)
        self.assertFalse(self.log.exists())
        self.run_engine("--verify-chain")

    def script_case(self):
        script = self.file.parent / "scripts/count.py"
        script.parent.mkdir()
        script.write_text("def count(ids): return len(ids)\n", encoding="utf-8")
        case = self.home / "accept.py"
        case.write_text(
            "def check(document, module):\n"
            "    return hasattr(module, 'count') and module.count(['A','A','B']) == 2 and module.count([]) == 0\n",
            encoding="utf-8",
        )
        self.propose(
            *self.change({"scripts/count.py": "def count(ids): return len(set(ids))\n"}),
            "--acceptance-python",
            str(case),
            "--acceptance-target",
            "scripts/count.py",
        )
        case.unlink()
        return script

    def test_runner_failure_never_counts_as_reproduction(self):
        script = self.script_case()
        with (
            mock.patch.dict(os.environ, self.env, clear=True),
            mock.patch("functional_cases.execute", side_effect=ValueError("runner unavailable")),
        ):
            self.assertEqual(auto.learning.main(["--decide", self.slug, *auto.DECISION]), 2)
        self.assertEqual(self.stored()["application"]["acceptance"]["before"], "error")
        self.assertNotIn("set(", script.read_text())
        self.assertFalse(self.log.exists())

    def test_isolated_script_red_green_and_controls(self):
        if os.environ.get("SF_EXERCISE_DOCKER") != "1":
            self.skipTest("optional pinned local Docker image")
        self.script_case()
        self.run_engine("--decide", self.slug, *auto.DECISION)
        result = json.loads(self.run_engine("--receipt", self.slug, "--json"))
        self.assertTrue(result["effect_verified"])
        self.assertEqual(
            result["application"]["acceptance"]["controls"], {"empty": "detected", "broken": "detected"}
        )
        self.run_engine("--verify-chain")

    def test_no_proof_when_the_real_hook_would_remain_silent(self):
        other = self.root / "skill-creator"
        other.mkdir()
        (other / "SKILL.md").write_text(
            "---\nname: skill-creator\ndescription: Create skills.\n---\n", encoding="utf-8"
        )
        case = {"kind": "routing", "input": "reconcile", "expected": "invoices",
                "preserve": {"create skills": "skill-creator"}}
        self.case.write_text(json.dumps(case), encoding="utf-8")
        desc = "reconcile " + "invoices " * 6
        self.propose(*self.change({"SKILL.md": auto.BODY.replace("Check every invoice", desc)}),
                     "--acceptance-from", str(self.case))
        self.run_engine("--decide", self.slug, *auto.DECISION, code=2)
        self.assertFalse(self.stored()["applied"])
        self.assertEqual(self.file.read_text(), auto.BODY)

    def test_steps_do_not_cross_sections_or_use_hidden_examples(self):
        check = auto.learning.proposal_acceptance
        case = {"kind": "steps", "input": "Before dispatch", "ordered": ["Check dependencies", "Record skips"]}
        valid = "Before dispatch\nCheck dependencies\nRecord skips"
        for fragment in ("~~~text\n" + valid + "\n~~~", "<!--\n" + valid + "\n-->",
                         valid.replace("Record skips", "## Unrelated\nRecord skips")):
            with self.subTest(fragment=fragment):
                self.assertFalse(check._matches(case, {"SKILL.md": (auto.BODY + fragment).encode()}, "invoices", {}))
        self.assertTrue(check._matches(case, {"SKILL.md": (auto.BODY + valid).encode()}, "invoices", {}))

    def test_missing_original_does_not_count_as_a_failed_prediction(self):
        check = auto.learning.proposal_acceptance
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.file.unlink()
            other = self.root / "skill-creator"
            other.mkdir()
            (other / "SKILL.md").write_text(
                "---\nname: skill-creator\ndescription: Create skills.\n---\n", encoding="utf-8"
            )
            plan = {"acceptance": {"kind": "routing", "input": "reconcile receipts", "expected": "invoices",
                                   "preserve": {"create skills": "skill-creator"}}}
            candidate = {"SKILL.md": auto.BODY.replace("Check every invoice", "Reconcile receipts").encode()}
            attempt = {"checks": []}
            case = check.start(plan, {"SKILL.md": None}, candidate, attempt, "invoices")
            self.file.write_bytes(candidate["SKILL.md"])
            skill_match.build_index(self.root)
            check.finish(case, candidate, attempt, "invoices", plan)
            self.assertEqual(attempt["acceptance"]["before"], "absent")
            self.assertFalse(check.verified(attempt))

    def test_python_receipt_must_contain_both_negative_controls(self):
        check = auto.learning.proposal_acceptance
        case = {"kind": "isolated-python", "case_sha256": "e" * 64, "before": "failed",
                "before_sha256": "a" * 64, "candidate": "passed", "installed": "passed",
                "candidate_sha256": "b" * 64, "installed_sha256": "b" * 64}
        self.assertFalse(check.verified({"acceptance": case}))
        case["controls"] = {"empty": "detected", "broken": "detected"}
        self.assertTrue(check.verified({"acceptance": case}))
        case["installed_sha256"] = "c" * 64
        self.assertFalse(check.verified({"acceptance": case}))
