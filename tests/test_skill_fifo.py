"""Approval order is local to a store and a skill, including a sleeping retry."""
import json
import os
from unittest import mock

import test_sequential_review as seq

engine = seq.engine
YES = ("accepted", seq.PERSON, seq.REASON)


class SkillFIFO(seq.KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "store"
        self.log = self.data / "SKILL-LOG.md"
        self.state = self.data / "state"
        self.skill = self.add_skill(self.store, "orders")
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_LOG=str(self.log))
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)

    @staticmethod
    def add_skill(store, name):
        skill = store / name / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_bytes(seq.BODY.replace("name: orders", "name: " + name).encode())
        return skill

    propose = seq.Sequence.propose
    review = seq.Sequence.review
    read = seq.Sequence.read

    def accept_inline(self, slug):
        with mock.patch.object(engine, "_launch_worker") as launch:
            code = engine.main(["--decide", slug, "--decision", "accepted",
                                "--by", seq.PERSON, "--reason", seq.REASON])
        self.assertEqual(code, 0)
        return launch.call_count

    def test_inline_vote_joins_queued_approval_instead_of_overtaking_it(self):
        second = self.propose(seq.SECOND)
        first = self.propose(seq.FIRST)
        self.review([YES], first)
        self.assertEqual(self.accept_inline(second), 1)
        self.assertEqual(self.read(second)["application"].get("state"), "queued")
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(self.skill.read_bytes(),
                         (seq.BODY + "\n" + seq.FIRST + "\n\n" + seq.SECOND + "\n").encode())
        self.assertEqual(self.log.read_text(encoding="utf-8").count("| Validated "), 2)
        self.assertEqual(engine.verify_chain()[0], [])

    def test_inline_approval_keeps_its_turn_after_an_interruption(self):
        first, second = self.propose(), self.propose(seq.SECOND)
        with mock.patch.object(engine, "_apply_accepted", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.decide_code(first)
        self.assertEqual(self.read(first)["status"], "accepted")
        self.assertEqual(self.accept_inline(second), 1)
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(self.skill.read_bytes(),
                         (seq.BODY + "\n" + seq.FIRST + "\n\n" + seq.SECOND + "\n").encode())
        self.assertEqual(engine.verify_chain()[0], [])

    def test_interrupted_direct_vote_can_finish_by_retry_before_the_next_job(self):
        first, second = self.propose(), self.propose(seq.SECOND)
        with mock.patch.object(engine, "_apply_accepted", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.decide_code(first)
        self.assertNotIn("application", self.read(first))
        self.assertEqual(self.accept_inline(second), 1)
        self.assertEqual(engine.cmd_retry(second), 2)
        with mock.patch.dict(os.environ, SKILLFORGE_LOG=str(self.home / "different.md")):
            self.assertEqual(engine.cmd_retry(first), 2)
        self.assertEqual(engine.cmd_retry(first), 0)
        self.assertEqual(self.skill.read_bytes(), (seq.BODY + "\n" + seq.FIRST + "\n").encode())
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(self.log.read_text(encoding="utf-8").count("| Validated "), 2)
        self.assertEqual(self.skill.read_bytes(),
                         (seq.BODY + "\n" + seq.FIRST + "\n\n" + seq.SECOND + "\n").encode())
        self.assertEqual(engine.verify_chain()[0], [])

    def test_queued_approval_cannot_be_turned_into_a_direct_job(self):
        slug = self.propose()
        self.review([YES], slug)
        prop = self.read(slug)
        prop["inline_job"] = prop.pop("application")
        path = self.state / "proposals" / (slug + ".json")
        path.write_text(json.dumps(prop), encoding="utf-8")
        self.assertEqual(engine.cmd_retry(slug), 2)
        self.assertEqual(engine.cmd_resume(), 2)
        self.assertTrue(engine.verify_chain()[0])
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())

    def test_wrong_store_at_decision_does_not_strand_the_accepted_edit(self):
        slug = self.propose()
        other_store = self.home / "second store"
        other = self.add_skill(other_store, "orders")
        with mock.patch.dict(os.environ, SKILLFORGE_STORE=str(other_store)):
            self.assertEqual(self.decide_code(slug), 2)
            self.assertEqual(self.read(slug)["status"], "accepted")
            self.assertIn("target store changed", self.read(slug)["application"]["error"])
            self.assertEqual(engine.cmd_retry(slug), 2)
        with mock.patch.dict(os.environ, SKILLFORGE_LOG=str(self.home / "different.md")):
            self.assertEqual(engine.cmd_retry(slug), 2)
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())
        self.assertEqual(engine.cmd_retry(slug), 0)
        self.assertEqual(other.read_bytes(), seq.BODY.encode())
        self.assertEqual(self.skill.read_bytes(), (seq.BODY + "\n" + seq.FIRST + "\n").encode())
        self.assertEqual(sum(event["event"] == "accepted" for event in self.read(slug)["history"]), 1)
        self.assertEqual(engine.verify_chain()[0], [])

    def test_inline_vote_while_installing_precedes_the_next_review(self):
        third = "Report final totals."
        a, b, c = self.propose(), self.propose(seq.SECOND), self.propose(third)
        self.review([YES], a)
        apply = engine._apply_accepted

        def while_installing(path, prop, **kwargs):
            self.assertEqual(self.read(a)["application"]["state"], "running")
            # Stop the test immediately if the second vote would wait for this
            # very installer's lock. The worker keeps it during the checks.
            with mock.patch.object(engine, "_application_lock", side_effect=AssertionError("blocked vote")):
                self.assertEqual(self.accept_inline(b), 1)
                self.assertEqual(self.read(b)["application"]["state"], "queued")
                self.assertEqual(self.review([YES], c)[0], 0)
            return apply(path, prop, **kwargs)

        with mock.patch.object(engine, "_apply_accepted", side_effect=while_installing):
            self.assertEqual(engine.cmd_resume(only=a), 0)
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(self.skill.read_bytes(),
                         (seq.BODY + "\n" + seq.FIRST + "\n\n" + seq.SECOND + "\n\n" + third + "\n").encode())
        self.assertEqual(engine.verify_chain()[0], [])

    def test_legacy_queued_approval_keeps_its_original_destination(self):
        slug = self.propose()
        legacy = engine.auto_apply.digest(engine.ledger.canon({"paths": [
            os.path.normcase(str(path)) for path in
            (engine.paths.store_dir(), engine.paths.data_dir(), engine.paths.skill_log_path())]}))
        with mock.patch.object(engine, "_destination", return_value=legacy):
            self.review([YES], slug)
        with mock.patch.dict(os.environ, SKILLFORGE_LOG=str(self.home / "different.md")):
            self.assertEqual(engine.cmd_resume(), 2)
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertTrue(self.read(slug)["applied"])
        self.assertEqual(engine.verify_chain()[0], [])

    def test_withdrawal_while_waiting_for_installation_stops_direct_edit(self):
        slug = self.propose()
        lock = engine._application_lock

        def withdraw_before_installing():
            self.assertEqual(self.read(slug)["status"], "accepted")
            self.assertEqual(self.decide(slug, "rejected").returncode, 0)
            return lock()

        with mock.patch.object(engine, "_application_lock", side_effect=withdraw_before_installing), \
                mock.patch.object(engine, "_apply_accepted") as apply:
            self.assertEqual(self.decide_code(slug), 2)
            apply.assert_not_called()
        self.assertEqual(self.read(slug)["status"], "rejected")
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())
        self.assertEqual(engine.verify_chain()[0], [])

    def approved_case(self):
        self.env["SKILLFORGE_HIGH_IMPACT"] = "orders"
        use = self.run_py("session_learning.py", "--use", "--skill", "orders", "--json")
        self.assertEqual(use.returncode, 0, use.stderr)
        slug = json.loads(use.stdout)["test_suggestion"]
        self.assertEqual(self.decide_code(slug), 0)
        case = self.home / "case.py"
        case.write_text("def check(document, module): return '# Orders' in document\n", encoding="utf-8")
        return ["--prepare-test", slug, "--case-from", str(case)]

    def test_case_waits_before_sealing_when_another_approval_owns_the_turn(self):
        first = self.propose()
        self.review([YES], first)
        args = self.approved_case()
        before = self.read(args[1])
        with mock.patch.object(engine.functional_cases, "execute", side_effect=[0, 1, 1, 0]) as run:
            self.assertEqual(engine.main(args), 2)
            run.assert_not_called()
            self.assertEqual(self.read(args[1]), before)
            self.assertFalse(list(self.data.glob("functional-*.case")))
            self.assertEqual(self.decide(first, "rejected").returncode, 0)
            self.assertEqual(engine.main(args), 0)
        self.assertTrue(self.read(args[1])["applied"])
        self.assertEqual(engine.verify_chain()[0], [])

    def test_prepared_approval_resumes_after_an_interruption(self):
        args = self.approved_case()
        with mock.patch.object(engine, "_apply_accepted", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            engine.main(args)
        self.assertIn("change", self.read(args[1]))
        with mock.patch.object(engine.functional_cases, "execute", side_effect=[0, 1, 1, 0]):
            self.assertEqual(engine.cmd_resume(), 0)
        self.assertTrue(self.read(args[1])["applied"])
        self.assertEqual(engine.verify_chain()[0], [])

    def test_selected_resume_waits_for_same_skill_and_honors_withdrawal(self):
        first, second = self.propose(), self.propose(seq.SECOND)
        self.review([YES, YES], first, second)
        self.assertEqual(engine.cmd_resume(only=second), 0)
        self.assertEqual(self.read(second)["application"].get("state"), "queued")
        self.assertEqual(self.decide(first, "rejected").returncode, 0)
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(self.skill.read_bytes(), (seq.BODY + "\n" + seq.SECOND + "\n").encode())

    def test_duplicate_in_a_batch_keeps_the_next_approval_executable(self):
        first, covered, last = self.propose(), self.propose(), self.propose(seq.SECOND)
        self.review([YES] * 3, first, covered, last)
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(self.read(covered)["application"]["resolution"], "already_satisfied")
        for slug in (first, covered, last):
            self.assertTrue(self.read(slug)["applied"])
        self.assertEqual(self.skill.read_bytes(),
                         (seq.BODY + "\n" + seq.FIRST + "\n\n" + seq.SECOND + "\n").encode())
        self.assertEqual(engine.verify_chain()[0], [])
        receipt = self.run_py("session_learning.py", "--receipt", covered, "--language", "pt-BR")
        self.assertEqual(receipt.returncode, 0, receipt.stderr)
        self.assertIn("Destinos verificados", receipt.stdout)
        self.assertNotIn("Arquivos atualizados", receipt.stdout)

    def test_no_op_at_own_base_is_a_valid_retry_prefix(self):
        first = self.propose()
        self.review([YES], first)
        self.assertEqual(engine.cmd_resume(), 0)
        duplicate, change = self.propose(), self.propose(seq.SECOND)
        script = self.home / "functional.py"
        script.write_text("from pathlib import Path\nimport sys\n"
                          "sys.exit(int(%r in Path(sys.argv[1]).read_text()))\n" % seq.SECOND, encoding="utf-8")
        register = ["--register-test", str(script), "--skill", "orders"]
        self.assertEqual(engine.main(register), 0)
        self.review([YES] * 2, duplicate, change)
        self.assertEqual(engine.cmd_resume(), 2)
        self.assertEqual(self.read(duplicate)["application"]["resolution"], "already_satisfied")
        self.assertEqual(self.read(change)["application"]["previous_append"],
                         self.read(first)["application"]["installed_sha256"])
        script.write_text("raise SystemExit(0)\n", encoding="utf-8")
        self.assertEqual(engine.main(register), 0)
        self.assertEqual(engine.cmd_retry(change), 0)
        self.assertTrue(self.read(change)["applied"])

    def test_retry_after_a_later_append_preserves_the_verified_chain(self):
        third = "List the reviewed order numbers."
        a, b, c = self.propose(), self.propose(seq.SECOND), self.propose(third)
        script = self.home / "functional.py"
        script.write_text("from pathlib import Path\nimport sys\n"
                          "sys.exit(int(%r in Path(sys.argv[1]).read_text()))\n" % seq.SECOND, encoding="utf-8")
        register = ["--register-test", str(script), "--skill", "orders"]
        self.assertEqual(engine.main(register), 0)
        self.review([YES] * 3, a, b, c)
        self.assertEqual(engine.cmd_resume(), 2)
        self.assertEqual(self.read(b)["application"]["previous_append"],
                         self.read(a)["application"]["installed_sha256"])
        self.assertTrue(self.read(c)["applied"])
        script.write_text("raise SystemExit(0)\n", encoding="utf-8")
        self.assertEqual(engine.main(register), 0)
        current = self.skill.read_bytes()
        self.skill.write_bytes(current + b"External edit.\n")
        self.assertEqual(engine.cmd_retry(b), 2)
        self.assertEqual(self.skill.read_bytes(), current + b"External edit.\n")
        self.skill.write_bytes(current)
        self.assertEqual(engine.cmd_retry(b), 0)
        self.assertEqual(self.skill.read_bytes(),
                         (seq.BODY + "\n" + seq.FIRST + "\n\n" + third + "\n\n" + seq.SECOND + "\n").encode())
        self.assertEqual(self.read(b)["application"]["integrated_with"], [a, c])
        self.assertEqual(engine.verify_chain()[0], [])

    def test_delayed_retry_holds_only_its_own_lane(self):
        other = self.add_skill(self.store, "invoices")
        a, b = self.propose(), self.propose(seq.SECOND)
        p = self.run_py("session_learning.py", "--propose", "--skill", "invoices", "--title", "Invoices",
                        "--text", seq.SECOND)
        self.assertEqual(p.returncode, 0, p.stderr)
        c = p.stdout.split("proposal saved: ")[1].split()[0]
        ready = self.home / "ready"
        script = self.home / "retry.py"
        script.write_text("from pathlib import Path\nimport sys\n"
                          "sys.exit(75 if %r in Path(sys.argv[1]).read_text() and not Path(%r).exists() else 0)\n"
                          % (seq.FIRST, str(ready)), encoding="utf-8")
        self.assertEqual(engine.main(["--register-test", str(script), "--skill", "orders"]), 0)
        self.review([YES] * 3, a, b, c)
        wakeups = []
        self.assertEqual(engine._drain_once(None, wakeups), 0)
        self.assertEqual(self.read(a)["application"]["retry"]["number"], 1)
        self.assertTrue(self.read(c)["applied"])
        self.assertIn(seq.SECOND, other.read_text(encoding="utf-8"))
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())
        self.assertEqual(self.read(b)["application"].get("state"), "queued")
        ready.touch()
        with mock.patch.object(engine, "_retry_now", return_value=wakeups[0]):
            self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(self.read(a)["application"]["attempts"][-1]["retry_number"], 1)
        self.assertTrue(self.read(b)["applied"])
        self.assertEqual(self.skill.read_bytes(),
                         (seq.BODY + "\n" + seq.FIRST + "\n\n" + seq.SECOND + "\n").encode())
        self.assertEqual(engine.verify_chain()[0], [])

    def test_manual_retry_cannot_jump_a_live_approval(self):
        earlier, current = self.propose(), self.propose(seq.SECOND)
        with mock.patch.object(engine.auto_apply, "_check", side_effect=ValueError("test interruption")):
            self.assertEqual(self.decide_code(earlier), 2)
        self.review([YES], current)
        self.assertEqual(engine.cmd_retry(earlier), 2)
        self.assertFalse(self.read(earlier)["applied"])
        self.assertEqual(engine.cmd_resume(), 0)
        self.assertEqual(engine.cmd_retry(earlier), 0)
        self.assertEqual(engine.verify_chain()[0], [])

    def decide_code(self, slug):
        return engine.main(["--decide", slug, "--decision", "accepted",
                            "--by", seq.PERSON, "--reason", seq.REASON])

    def test_unverifiable_predecessor_does_not_free_the_slot(self):
        first, second = self.propose(), self.propose(seq.SECOND)
        self.review([YES, YES], first, second)
        (self.state / "proposals" / (first + ".json")).unlink()
        self.assertEqual(engine.cmd_resume(), 2)
        self.assertFalse(self.read(second)["applied"])
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())

    def test_same_skill_name_in_another_store_is_independent(self):
        first = self.propose()
        self.review([YES], first)
        other_store = self.home / "second store"
        other = self.add_skill(other_store, "orders")
        with mock.patch.dict(self.env, SKILLFORGE_STORE=str(other_store)), \
                mock.patch.dict(os.environ, SKILLFORGE_STORE=str(other_store)):
            second = self.propose(seq.SECOND)
            self.assertEqual(self.accept_inline(second), 0)
            self.assertTrue(self.read(second)["applied"])
        self.assertEqual(other.read_bytes(), (seq.BODY + "\n" + seq.SECOND + "\n").encode())
        self.assertEqual(self.skill.read_bytes(), seq.BODY.encode())
