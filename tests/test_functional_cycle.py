"""Real kit entry points, disposable stores and synthetic decisions only."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from io import StringIO
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import session_learning as engine

HEADER = "---\nname: oficina\ndescription: Reserve or release workshop seats for an order.\n---\n"
TABLE = ("| Status | Ação |\n| --- | --- |\n"
         "| confirmada | reservar |\n| cancelada | liberar |\n")
SWAP = TABLE.replace("reservar", "x").replace("liberar", "reservar").replace("x", "liberar")
VOTE = ("accepted", "Marina Teste", "Check both order outcomes.")


class Cycle(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "Store with spaces"
        self.doc = self.store / "oficina" / "SKILL.md"
        self.doc.parent.mkdir(parents=True)
        self.doc.write_bytes((HEADER + TABLE).replace("\n", "\r\n").encode())
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_HIGH_IMPACT="oficina")
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def cli(self, *args, ok=True):
        result = self.run_py("session_learning.py", *args)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def use(self):
        return json.loads(self.cli("--use", "--skill", "oficina", "--json"))["test_suggestion"]

    def vote(self, slug, ok=True):
        return json.loads(self.cli("--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                   "--reason", VOTE[2], "--json", ok=ok))

    def registered(self):
        return json.loads(self.cli("--list-tests", "--skill", "oficina", "--json"))

    def check(self, ok=True):
        return json.loads(self.cli("--run-tests", "--skill", "oficina", "--json", ok=ok))

    def test_one_approval_checks_two_controls_registers_and_runs_again(self):
        original = self.doc.read_bytes()
        slug = self.use()
        self.assertEqual(self.registered(), [])
        self.assertNotIn("reservar", self.cli("--show", slug, "--json"))
        receipt = self.vote(slug)
        self.assertTrue(receipt["applied"] and receipt["functional_verified"], receipt)
        self.assertNotIn("reservar", json.dumps(receipt))
        self.assertEqual(self.doc.read_bytes(), original)
        check, = self.registered()
        self.assertEqual(check["sha256"], receipt["application"]["functional"]["tests"][0]["sha256"])
        self.assertEqual(receipt["application"]["controls"], {"empty": "detected", "broken": "detected"})
        self.assertIn(slug, (self.data / "SKILL-LOG.md").read_text(encoding="utf-8"))
        self.cli("--verify-chain")
        self.cli("--retry", slug, ok=False)
        self.doc.write_text(HEADER + SWAP, encoding="utf-8")
        self.assertEqual(self.check(False)["status"], "failed")
        self.doc.write_text(HEADER + TABLE + "Extra unrelated instruction.\n", encoding="utf-8")
        self.assertEqual(self.check()["status"], "passed")
        self.assertEqual(len(self.registered()), 1)

    def test_later_approved_edit_must_pass_and_wrong_change_rolls_back(self):
        self.vote(self.use())
        original = self.doc.read_bytes()
        spec = self.home / "edit.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": HEADER + SWAP}}), encoding="utf-8")
        out = self.cli("--propose", "--title", "Invert actions", "--skill", "oficina", "--text",
                       "Exchange both actions.", "--change-from", str(spec))
        receipt = self.vote(out.split("proposal saved: ")[1].split()[0], ok=False)
        self.assertFalse(receipt["applied"])
        self.assertEqual(receipt["application"]["functional"]["status"], "failed")
        self.assertEqual(self.doc.read_bytes(), original)
        self.assertEqual(self.check()["status"], "passed")
        self.cli("--verify-chain")

    def test_queued_vote_resumes_once(self):
        slug = self.use()
        with mock.patch.object(engine, "_ask_review", return_value=VOTE), mock.patch.object(engine, "_launch_worker"):
            self.assertEqual(engine.main(["--review", slug]), 0)
        self.assertEqual(self.registered(), [])
        self.cli("--resume")
        self.cli("--resume")
        self.assertEqual(len(self.registered()), 1)
        self.assertTrue(json.loads(self.cli("--receipt", slug, "--json"))["functional_verified"])
        self.assertEqual((self.data / "SKILL-LOG.md").read_text(encoding="utf-8").count(slug), 1)

    def test_stale_or_new_registration_never_replaced(self):
        slug = self.use()
        original = self.doc.read_bytes()
        self.doc.write_text(HEADER + SWAP, encoding="utf-8")
        self.assertFalse(self.vote(slug, ok=False)["applied"])
        self.assertEqual(self.registered(), [])
        self.doc.write_bytes(original)
        file = self.home / "local.py"
        file.write_text("raise SystemExit(2)", encoding="utf-8")
        self.cli("--register-test", str(file), "--skill", "oficina")
        self.cli("--retry", slug, ok=False)
        self.assertEqual([t["name"] for t in self.registered()], ["default"])
        self.cli("--unregister-test", "default", "--skill", "oficina")
        self.cli("--retry", slug)
        self.assertTrue(self.registered())

    def test_newly_pending_case_is_visible_after_review_and_not_after_rejection(self):
        usage = json.loads(self.cli("--use", "--skill", "oficina", "--json"))
        slug = usage["test_suggestion"]
        task = usage["task"]
        out = self.cli("--reviewed", "--skill", "oficina", "--task", task, "--reason",
                       "The cancellation releases one seat.")
        self.assertIn(slug, out)
        self.assertIn(slug, self.cli("--reviews", "--task", task))
        self.assertEqual(json.loads(self.cli("--reviews", "--task", task, "--json"))["test_suggestion"], slug)
        self.assertEqual(self.decide(slug, "rejected").returncode, 0)
        self.assertNotIn(slug, self.cli("--reviews", "--task", task))
        self.assertEqual(self.registered(), [])
        self.assertEqual(self.check(False)["status"], "not_configured")
        self.assertNotIn("test_suggestion", self.cli("--use", "--skill", "oficina", "--json"))

    def test_both_controls_are_mandatory_and_setup_errors_do_not_count(self):
        slug = self.use()
        for control, result in (("empty", 0), ("broken", 0), ("empty", 2), ("broken", 2)):
            def fake(case, raw, **kwargs):
                variant = kwargs["control"]
                return result if variant == control else int(bool(variant))

            with mock.patch.object(engine.functional_cases, "execute", side_effect=fake):
                first = json.loads(self.cli("--receipt", slug, "--json"))["status"] == "pending"
                args = (["--decide", slug, "--decision", "accepted", "--by", VOTE[1], "--reason", VOTE[2]]
                        if first else ["--retry", slug])
                self.assertNotEqual(engine.main(args), 0)
            self.assertEqual(self.registered(), [])
        self.cli("--retry", slug)
        self.assertEqual(len(self.registered()), 1)

    def test_log_failure_removes_only_the_new_registration_and_allows_retry(self):
        slug = self.use()
        log = self.data / "SKILL-LOG.md"
        write = engine.auto_apply._write

        def fail_log(path, data, mode):
            if path == log.resolve():
                raise OSError("cannot write log")
            return write(path, data, mode)

        with mock.patch.object(engine.auto_apply, "_write", side_effect=fail_log):
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
        self.assertFalse(log.exists())
        self.assertEqual(self.registered(), [])
        self.cli("--retry", slug)
        self.cli("--verify-chain")

    def test_altered_registry_and_ambiguous_data_never_count_as_verified(self):
        slug = self.use()
        self.vote(slug)
        registry = self.data / "functional-tests.json"
        data = json.loads(registry.read_text(encoding="utf-8"))
        entry = next(iter(data["stores"].values()))["oficina"]["generated"]
        entry["case"]["expected"].clear()
        registry.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.check(False)["status"], "error")
        for text in (TABLE * 2, TABLE + "| confirmada | aguardar |\n", TABLE.replace("liberar", "reservar"),
                     "```\n" + TABLE + "```\n", TABLE.replace("Ação", "Descrição")):
            self.assertIsNone(engine.functional_cases.decision_case(text.encode()))

    def custom(self):
        self.doc.write_text(HEADER + "Count distinct confirmations with scripts/seats.py.\n", encoding="utf-8")
        script = self.doc.parent / "scripts" / "seats.py"
        script.parent.mkdir()
        script.write_text("def seats(ids): return len(set(ids))\n", encoding="utf-8")
        file = self.home / "case.py"
        file.write_text("def check(document, module):\n"
                        "    return hasattr(module, 'seats') and module.seats(['A','A','B']) == 2\n",
                        encoding="utf-8")
        return self.use(), script, file

    def unprepared(self):
        self.env.pop("SKILLFORGE_TEST_AUTHOR")
        os.environ.pop("SKILLFORGE_TEST_AUTHOR", None)
        return self.custom()

    def test_hermes_draft_is_refused_before_sealing_without_executing_it(self):
        slug, _, file = self.unprepared()
        for invalid in ("# SCRIPT\ndef test_seats(): pass", "def check(document): return True",
                        "async def check(doc, mod): return True"):
            file.write_text(invalid, encoding="utf-8")
            self.cli("--prepare-test", slug, "--case-from", str(file), ok=False)
        self.assertTrue(json.loads(self.cli("--receipt", slug, "--json"))["needs_test_case"])
        self.assertEqual(list(self.data.glob("functional-*.case")), [])
        self.cli("--verify-chain")

    def test_review_without_a_case_starts_author_once_and_registers_the_result(self):
        slug, script, file = self.unprepared()
        (script.parent / "unrelated.py").write_text("PRIVATE = 42", encoding="utf-8")
        before = self.doc.read_bytes()
        self.assertIn("Codex", self.cli("--show", slug))
        with mock.patch.object(engine, "_ask_review", return_value=VOTE), \
                mock.patch.object(engine, "_launch_worker") as launch:
            self.assertEqual(engine.main(["--review", slug]), 0)
        launch.assert_called_once()
        waiting = json.loads(self.cli("--receipt", slug, "--json"))
        self.assertEqual(waiting["application"]["state"], "queued")
        self.assertNotIn("needs_test_case", waiting)
        with mock.patch("test_author.generate", return_value=(file.read_bytes(), "scripts/seats.py")) as author, \
                mock.patch.object(engine.functional_cases, "execute", side_effect=[0, 1, 1, 0]) as execute:
            self.assertEqual(engine.main(["--resume"]), 0)
            self.assertEqual(engine.main(["--resume"]), 0)
        author.assert_called_once_with(before, {"scripts/seats.py": script.read_bytes()})
        self.assertEqual(execute.call_count, 4)
        receipt = json.loads(self.cli("--receipt", slug, "--json"))
        self.assertTrue(receipt["applied"] and receipt["functional_verified"], receipt)
        self.assertEqual(receipt["application"]["controls"], {"empty": "detected", "broken": "detected"})
        self.assertEqual(receipt["application"]["test_author"], "codex")
        self.assertEqual(len(self.registered()), 1)
        self.assertEqual(self.doc.read_bytes(), before)
        self.assertEqual((self.data / "SKILL-LOG.md").read_text(encoding="utf-8").count(slug), 1)
        self.cli("--verify-chain")

    def test_author_failure_keeps_approval_for_retry_without_a_second_decision(self):
        slug, _, file = self.unprepared()
        with mock.patch("test_author.generate", side_effect=ValueError("Codex is unavailable")):
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
        outcome = json.loads(self.cli("--receipt", slug, "--json"))
        self.assertTrue(outcome["needs_test_case"])
        item, = json.loads(self.cli("--pending", "--json"))["items"]
        for view in (outcome, item):
            self.assertIn("--prepare-test " + slug, view["next_action"])
            self.assertEqual(view["review_action"], "--review " + slug)
        self.assertEqual(item["next_action"], outcome["next_action"])
        self.assertIn("--review " + slug, self.cli("--pending"))
        self.assertEqual(outcome["status"], "accepted")
        self.assertFalse(outcome["functional_verified"])
        self.assertIn("Codex", outcome["application"]["error"])
        self.assertEqual(self.registered(), [])
        with mock.patch.dict(os.environ, SKILLFORGE_LOG=str(self.home / "wrong-log.md")):
            self.assertNotEqual(engine.main(["--prepare-test", slug, "--case-from", str(file),
                                             "--test-script", "scripts/seats.py"]), 0)

        def recovered(*_):
            running = json.loads(self.cli("--receipt", slug, "--json"))
            self.assertEqual(running["application"]["state"], "running")
            self.assertNotIn("needs_test_case", running)
            return file.read_bytes(), "scripts/seats.py"

        with mock.patch("test_author.generate", side_effect=recovered) as author, \
                mock.patch.object(engine.functional_cases, "execute", side_effect=[0, 1, 1, 0]):
            self.assertEqual(engine.main(["--retry", slug]), 0)
        author.assert_called_once()
        self.assertEqual(len(self.registered()), 1)
        self.cli("--verify-chain")

    def test_interrupting_a_retry_is_not_a_deferred_question(self):
        slug, _, file = self.unprepared()
        with mock.patch("test_author.generate", side_effect=ValueError("Codex is unavailable")):
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
        before = self.cli("--receipt", slug, "--json")
        with mock.patch.object(engine, "_ask_application", side_effect=KeyboardInterrupt):
            self.assertEqual(engine.main(["--review", slug]), 0)
        self.assertEqual(self.cli("--receipt", slug, "--json"), before)
        with mock.patch.object(engine, "_ask_application", return_value="retry"), \
                mock.patch("test_author.generate", side_effect=KeyboardInterrupt), \
                mock.patch("sys.stderr", new_callable=StringIO) as err:
            self.assertEqual(engine.main(["--review", slug]), engine.EXIT_ERROR)
        self.assertIn("--receipt " + slug, err.getvalue())
        running = json.loads(self.cli("--receipt", slug, "--json"))
        self.assertEqual((running["status"], running["application"]["state"]), ("accepted", "running"))
        self.assertNotIn("review_action", running)
        with mock.patch("test_author.generate", return_value=(file.read_bytes(), "scripts/seats.py")), \
                mock.patch.object(engine.functional_cases, "execute", side_effect=[0, 1, 1, 0]):
            self.assertEqual(engine.main(["--resume"]), 0)
        self.assertTrue(json.loads(self.cli("--receipt", slug, "--json"))["functional_verified"])
        self.cli("--verify-chain")

    def test_changed_module_before_approval_does_not_reach_author(self):
        slug, script, _ = self.unprepared()
        script.write_text("def seats(ids): return 42\n", encoding="utf-8")
        with mock.patch("test_author.generate") as author:
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
        author.assert_not_called()
        self.assertEqual(self.registered(), [])
        self.cli("--verify-chain")

    def test_withdrawal_while_writing_does_not_seal_or_run_a_case(self):
        slug, _, file = self.unprepared()

        def revoke(*_):
            self.assertEqual(engine.main(["--decide", slug, "--decision", "rejected",
                                          "--by", VOTE[1], "--reason", "Changed my mind."]), 0)
            return file.read_bytes(), "scripts/seats.py"

        with mock.patch("test_author.generate", side_effect=revoke) as author, \
                mock.patch.object(engine.functional_cases, "execute") as execute:
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
        author.assert_called_once()
        execute.assert_not_called()
        self.assertEqual(json.loads(self.cli("--receipt", slug, "--json"))["status"], "rejected")
        self.assertFalse(list(self.data.glob("functional-*.case")))
        self.cli("--verify-chain")

    def test_direct_acceptance_retries_only_the_sealed_test_after_runner_failure(self):
        slug, _, file = self.unprepared()
        with mock.patch("test_author.generate", return_value=(file.read_bytes(), "scripts/seats.py")) as author, \
                mock.patch.object(engine.functional_cases, "execute", side_effect=[2, 0, 1, 1, 0]):
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
            receipt = json.loads(self.cli("--receipt", slug, "--json"))
            self.assertNotIn("needs_test_case", receipt)
            item, = json.loads(self.cli("--pending", "--json"))["items"]
            self.assertEqual(item["next_action"], "--review " + slug)
            self.assertEqual(receipt["next_action"], item["next_action"])
            self.assertEqual(receipt["application"]["test_author"], "codex")
            with mock.patch.dict(os.environ, SKILLFORGE_LOG=str(self.home / "wrong-log.md")):
                self.assertNotEqual(engine.main(["--retry", slug]), 0)
            self.assertEqual(engine.main(["--retry", slug]), 0)
        author.assert_called_once()
        self.assertEqual(len(self.registered()), 1)
        self.cli("--verify-chain")

    def test_opt_out_or_prepared_test_never_calls_author(self):
        slug, _, file = self.unprepared()
        with mock.patch.dict(os.environ, SKILLFORGE_TEST_AUTHOR="off"), mock.patch("test_author.generate") as author:
            self.assertEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                          "--reason", VOTE[2]]), 0)
            author.assert_not_called()
        self.assertTrue(json.loads(self.cli("--receipt", slug, "--json"))["needs_test_case"])
        with mock.patch("test_author.generate") as author, \
                mock.patch.object(engine.functional_cases, "execute", side_effect=[0, 1, 1, 0]):
            self.assertEqual(engine.main(["--prepare-test", slug, "--case-from", str(file),
                                          "--test-script", "scripts/seats.py"]), 0)
            author.assert_not_called()
        self.cli("--verify-chain")

    def test_older_suggestion_without_disclosure_cannot_trigger_author(self):
        slug, _, _ = self.custom()  # author disabled when suggested
        os.environ.pop("SKILLFORGE_TEST_AUTHOR", None)
        with mock.patch("test_author.generate") as author:
            self.assertEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                          "--reason", VOTE[2]]), 0)
            self.assertNotEqual(engine.main(["--retry", slug]), 0)
            author.assert_not_called()
        self.assertTrue(json.loads(self.cli("--receipt", slug, "--json"))["needs_test_case"])
        self.cli("--verify-chain")

    def test_fallback_does_not_send_partial_filename_matches(self):
        self.env.pop("SKILLFORGE_TEST_AUTHOR")
        os.environ.pop("SKILLFORGE_TEST_AUTHOR", None)
        folder = self.doc.parent / "scripts"
        folder.mkdir()
        (folder / "secret.py").write_text("PRIVATE = 42", encoding="utf-8")
        self.doc.write_text(HEADER + "Do not use scripts/secret.py.bak or ../scripts/secret.py", encoding="utf-8")
        slug = self.use()
        with mock.patch("test_author.generate", side_effect=ValueError("no usable case")) as author:
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
        author.assert_called_once_with(self.doc.read_bytes(), {})
        self.cli("--verify-chain")

    def test_author_fallback_with_real_docker(self):
        if os.environ.get("SF_EXERCISE_DOCKER") != "1":
            self.skipTest("optional pinned local Docker image")
        slug, script, file = self.unprepared()
        with mock.patch("test_author.generate", return_value=(file.read_bytes(), "scripts/seats.py")) as author:
            self.assertEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                          "--reason", VOTE[2]]), 0)
        author.assert_called_once()
        receipt = json.loads(self.cli("--receipt", slug, "--json"))
        self.assertTrue(receipt["applied"] and receipt["functional_verified"])
        self.assertEqual(receipt["application"]["test_author"], "codex")
        self.assertEqual(receipt["application"]["controls"], {"empty": "detected", "broken": "detected"})
        script.write_text("def seats(ids): return len(ids)\n", encoding="utf-8")
        self.assertEqual(self.check(False)["status"], "failed")
        self.cli("--verify-chain")

    def test_prepare_pins_case_and_target_never_runs_python_at_registration_or_on_host(self):
        slug, script, file = self.custom()
        self.cli("--prepare-test", slug, "--case-from", str(file), "--test-script", "../other.py", ok=False)
        self.cli("--prepare-test", slug, "--case-from", str(file), "--test-script", str(script.absolute()))
        self.assertEqual(self.registered(), [])
        self.assertNotIn("len(set", self.cli("--show", slug, "--json"))
        self.cli("--prepare-test", slug, "--case-from", str(file), ok=False)
        script.write_text("def seats(ids): return len(ids)\n", encoding="utf-8")
        receipt = self.vote(slug, ok=False)
        self.assertIn("changed since proposal", receipt["application"]["error"])
        script.write_text("def seats(ids): return len(set(ids))\n", encoding="utf-8")
        sealed, = self.data.glob("functional-*.case")
        sealed.write_text("raise SystemExit(0)", encoding="utf-8")
        self.assertIn("agent-written test changed", self.cli("--retry", slug, "--json", ok=False))
        self.assertEqual(self.registered(), [])
        self.cli("--verify-chain")

    def test_standalone_python_after_acceptance_runs_all_four_times_with_isolation(self):
        slug, script, file = self.custom()
        vote = self.vote(slug)
        self.assertTrue(vote["needs_test_case"])
        self.assertIn("--prepare-test " + slug, vote["next_action"])
        results = [mock.Mock(returncode=code) for code in (11, 10, 10, 11)]
        with mock.patch.object(engine.functional_cases.shutil, "which", return_value=str(self.home / "docker")), \
                mock.patch.object(engine.functional_cases.subprocess, "run", side_effect=results) as run:
            self.assertEqual(engine.main(["--prepare-test", slug, "--case-from", str(file),
                                          "--test-script", "scripts/seats.py"]), 0)
        self.assertEqual(run.call_count, 4)
        for call in run.call_args_list:
            args = call.args[0]
            for flag in ("--network=none", "--cap-drop=ALL", "--read-only", "--pull=never",
                         "--security-opt=no-new-privileges", "--user=65534:65534"):
                self.assertIn(flag, args)
            self.assertNotIn(str(self.store), repr(args))
            self.assertNotIn("len(set", repr(args))
            self.assertNotIn("DOCKER_HOST", call.kwargs["env"])
        self.assertEqual(len(self.registered()), 1)
        self.cli("--verify-chain")

    def test_isolated_python_with_real_local_runner(self):
        if os.environ.get("SF_EXERCISE_DOCKER") != "1":
            self.skipTest("optional pinned local Docker image")
        slug, script, file = self.custom()
        self.cli("--prepare-test", slug, "--case-from", str(file), "--test-script", "scripts/seats.py")
        self.assertTrue(self.vote(slug)["functional_verified"])
        script.write_text("raise SystemExit(0)\n", encoding="utf-8")
        self.assertEqual(self.check(False)["status"], "error")
        script.write_text("def seats(ids): return len(ids)\n", encoding="utf-8")
        self.assertEqual(self.check(False)["status"], "failed")
        script.write_text("def seats(ids): return len(set(ids))\n", encoding="utf-8")
        self.assertEqual(self.check()["status"], "passed")
        self.cli("--verify-chain")

    def test_runner_requires_a_completed_check_not_just_an_exit_code(self):
        # Fixed test fixtures only. Never pass data from a skill or a proposal to the host.
        good = "def check(document, module): return True"
        for subject, source, expected in (
            ("raise SystemExit(10)", good, 3),
            ("raise SystemExit(11)", good, 3),
            ("import os; os._exit(11)", good, 3),
            ("", "raise SystemExit(10)\n" + good, 3),
            ("", "def check(document, module): raise SystemExit(11)", 3),
            ("", "def check(document, module): return None", 3),
            ("print('extra output')", good, 11),
            ("", "def check(document, module): return False", 10),
            ("", "def check(document, module): assert False", 10),
        ):
            with self.subTest(subject=subject, source=source):
                payload = json.dumps(dict(document="Example", script=subject, test=source))
                run = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", "-c", engine.functional_cases._BOOT],
                    input=payload.encode(), env=self.env, cwd=self.home, capture_output=True, timeout=10,
                )
                self.assertEqual(run.returncode, expected, run.stderr)

    def test_docker_does_not_count_early_exit_as_proof_or_control(self):
        if os.environ.get("SF_EXERCISE_DOCKER") != "1":
            self.skipTest("optional pinned local Docker image")
        cases = engine.functional_cases
        for subject, check in (
            (b"raise SystemExit(10)", b"return True"),
            (b"import os; os._exit(11)", b"return True"),
            (b"", b"raise SystemExit(11)"),
        ):
            with self.subTest(subject=subject, check=check):
                case = cases.prepare_python(b"def check(document, module): " + check, "scripts/seats.py")
                with self.assertRaisesRegex(ValueError, "isolated test error"):
                    cases.execute(case, b"Example", script=subject, read=engine.functional_tests._read)

    def test_an_approved_case_cannot_be_closed_with_only_a_log_entry(self):
        slug, _, _ = self.custom()
        self.assertTrue(self.vote(slug)["needs_test_case"])
        self.log_change(slug, "oficina")
        self.cli("--applied", slug, ok=False)
        receipt = json.loads(self.cli("--receipt", slug, "--json"))
        self.assertFalse(receipt["applied"])
        self.assertFalse(receipt["functional_verified"])

    def test_prose_test_detects_lost_structure_but_word_search_fails_controls(self):
        if os.environ.get("SF_EXERCISE_DOCKER") != "1":
            self.skipTest("optional pinned local Docker image")
        self.doc.write_text(HEADER + "On cancellation, release the seat.\n", encoding="utf-8")
        file = self.home / "case.py"
        file.write_text("def check(document, module):\n"
                        "    return 'release' in document and 'seat.' in document\n", encoding="utf-8")
        slug = self.use()
        self.cli("--prepare-test", slug, "--case-from", str(file))
        self.assertIn("broken control", self.vote(slug, ok=False)["application"]["error"])
        self.assertEqual(self.registered(), [])
        self.assertFalse((self.data / "SKILL-LOG.md").exists())
        self.cli("--verify-chain")

    def test_no_docker_means_no_host_execution_no_registration(self):
        slug, _, file = self.custom()
        self.cli("--prepare-test", slug, "--case-from", str(file), "--test-script", r"scripts\seats.py")
        with mock.patch.object(engine.functional_cases.shutil, "which", return_value=None), \
                mock.patch.object(engine.functional_cases.subprocess, "run") as run:
            self.assertNotEqual(engine.main(["--decide", slug, "--decision", VOTE[0], "--by", VOTE[1],
                                             "--reason", VOTE[2]]), 0)
            run.assert_not_called()
        self.assertEqual(self.registered(), [])
        receipt = json.loads(self.cli("--receipt", slug, "--json"))
        self.assertEqual(receipt["status"], "accepted")
        self.assertIn("Docker", receipt["application"]["error"])
        self.assertFalse(receipt["functional_verified"])
