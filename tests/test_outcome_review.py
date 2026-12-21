"""Exercise the real queue, task journal and adapters with no user correction or vote."""

import json
from concurrent.futures import ThreadPoolExecutor

from kit_env import KitEnvCase


class OutcomeReview(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.root = self.data / "skills"
        self.env["SKILLFORGE_STORE"] = str(self.root)
        self.folder = self.root / "dispatch"
        self.script = self.folder / "scripts" / "daily.py"
        self.script.parent.mkdir(parents=True)
        self.script.write_text(
            'rows = [r["reference"] for r in items]\nrows = sorted(rows)\n'
            'print("References:", ", ".join(rows))\nprint("Count:", len(rows))\n',
            encoding="utf-8",
        )
        self.rules = self.folder / "policy.md"
        self.rules.write_text("Reference is the unique key for a shipment.", encoding="utf-8")
        (self.folder / "SKILL.md").write_text(
            "---\nname: dispatch\ndescription: List dispatched parcels\n---\n"
            "Read `policy.md` and run `scripts/daily.py`.",
            encoding="utf-8",
        )
        self.turn = dict(session_id="one", turn_id="t")
        self.execution = dict(
            self.turn,
            cwd=str(self.folder),
            command=str(self.script),
            output="References: privateA, privateB, privateA\nCount: 3",
            exit_code=0,
        )

    def cli(self, *args, body=None):
        r = self.run_py("session_learning.py", *args, stdin_text=json.dumps(body or {}))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        return r.stdout

    def run_tool(self, **changes):
        return json.loads(self.cli("--hermes-tool", body=dict(self.execution, **changes)))

    def stop(self, response=""):
        self.cli("--hermes-stop", body=dict(self.turn, response=response))

    def row(self):
        rows = json.loads(self.cli("--reviews", "--json"))["items"]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def review(self, reason="I checked the output against the stated rule."):
        return json.loads(
            self.cli(
                "--reviewed",
                "--json",
                "--task",
                self.row()["task"],
                "--skill",
                "dispatch",
                "--reason",
                reason,
            )
        )

    def pending(self):
        return list((self.data / "state/proposals").glob("*.json"))

    def test_reopen_recover_once_and_keep_private_material_out(self):
        self.cli("--hermes-tool", body=dict(self.turn, skill="dispatch", via="invoke"))
        self.review()
        self.assertIn("additional_context", self.run_tool())
        self.assertEqual(self.row()["status"], "missing")
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(self.stop, ["Count: 2", "Count: 2"]))
        row = self.row()
        self.assertEqual(row["status"], "proposed")
        self.assertEqual(row["reviewer"], "local")
        self.assertEqual(len(self.pending()), 1)
        prop = json.loads(self.pending()[0].read_text(encoding="utf-8"))
        self.assertEqual((prop["slug"], prop["status"]), (row["proposal"], "pending"))
        self.assertNotIn("change", prop)
        self.assertIn("3", prop["advice"]["why"])
        self.assertIn("2", prop["advice"]["why"])
        self.assertEqual(prop["advice"]["recommendation"], "approve")
        self.run_tool()
        self.stop()
        self.assertEqual(self.row()["proposal"], row["proposal"])
        self.cli("--verify-chain")
        for file in (self.data / "state").rglob("*"):
            if file.is_file():
                self.assertNotIn(b"privateA", file.read_bytes())
                self.assertNotIn(str(self.folder).encode(), file.read_bytes())

    def test_inconsistent_assessment_gets_immediate_receipt_without_new_prompt(self):
        self.run_tool()
        rec = self.review()
        self.assertEqual(rec["status"], "proposed")
        self.assertEqual(self.row()["proposal"], rec["proposal"])
        self.stop()
        self.assertEqual(len(self.pending()), 1)

    def test_explicit_proposal_is_preserved(self):
        self.run_tool()
        self.cli(
            "--propose",
            "--task",
            self.row()["task"],
            "--skill",
            "dispatch",
            "--title",
            "Group distinct parcels",
            "--text",
            "Count each reference once.",
            "--suggestion-only",
        )
        self.stop()
        self.assertEqual(self.row()["status"], "proposed")
        self.assertEqual(len(self.pending()), 1)

    def propose_count(self, **options):
        self.cli(
            "--propose", "--task", self.row()["task"], "--skill", "dispatch",
            "--title", "Count distinct references",
            "--text", "Trigger: Close registration. Change: Count each confirmed code once. "
                      "Proof: The report showed 3 occupied seats instead of one distinct code.",
            "--suggestion-only", *[arg for k, v in options.items() for arg in ("--" + k, v)],
        )
        return json.loads(self.pending()[0].read_text(encoding="utf-8"))

    def test_count_attached_only_to_matching_current_execution(self):
        self.run_tool()
        prop = self.propose_count()
        self.assertEqual(prop["advice"]["observed_distinct"], 2)
        self.assertEqual(prop["status"], "pending")
        self.assertNotIn("privateA", json.dumps(prop))
        self.assertEqual(self.row()["proposal"], prop["slug"])
        self.cli("--verify-chain")

    def test_later_proposal_does_not_inherit_counts_from_a_previous_run(self):
        self.run_tool()
        first = self.propose_count()
        self.run_tool(output="References: a, b, c, a\nCount: 4")
        self.assertEqual(self.row()["proposal"], first["slug"])
        self.propose_count()
        second, = [p for p in self.pending() if p.stem != first["slug"]]
        self.assertEqual(json.loads(second.read_text(encoding="utf-8"))["advice"]["observed_distinct"], 3)

    def test_stale_count_not_attached_to_new_proposal(self):
        self.run_tool()
        self.rules.write_text("A changed contract.", encoding="utf-8")
        self.assertNotIn("observed_distinct", self.propose_count()["advice"])

    def test_other_session_cannot_borrow_count(self):
        self.run_tool()
        self.assertNotIn("observed_distinct", self.propose_count(session="other")["advice"])

    def test_compound_result_without_individual_status_does_not_prove_a_defect(self):
        body = dict(sessionId="abc", cwd=str(self.folder), hookEventName="post_tool_use",
                    toolName="run_terminal_command",
                    toolInput={"command": 'python3 scripts/daily.py; echo "---CSV---"; cat rows.csv'},
                    toolResult={"stdout": self.execution["output"] + "\n---CSV---\nother", "exit_code": 0})
        self.cli("--cc-skill", body=body)
        self.cli("--cc-stop", body=dict(sessionId="abc", hookEventName="stop"))
        self.assertEqual(self.row()["status"], "missing")
        self.assertIn("individual", self.row()["reason"])
        self.assertFalse(self.pending())

    def test_no_defect_no_proposal(self):
        self.run_tool(output="References: privateA, privateB\nCount: 2")
        self.review()
        self.stop("Count: 2")
        self.assertEqual(self.row()["status"], "no_change")
        self.assertFalse(self.pending())

    def test_divergent_total_reopens_review_without_inventing_a_cause(self):
        self.run_tool(output="Count: 12")
        self.review()
        self.stop("**Count:** 9\nPrivate note")
        self.assertEqual(self.row()["status"], "missing")
        self.assertIn("reason", self.row())
        self.assertFalse(self.pending())

    def test_repetitions_can_be_legitimate(self):
        self.rules.write_text(
            "Reference is unique per batch. Duplicates are allowed across batches.", encoding="utf-8"
        )
        self.run_tool()
        self.review()
        self.stop()
        self.assertFalse(self.pending())
        self.assertEqual(self.row()["status"], "no_change")

    def test_changed_source_or_wrong_turn_cannot_receive_proposal(self):
        self.run_tool()
        self.cli("--hermes-stop", body=dict(self.turn, turn_id="other"))
        self.assertFalse(self.pending())
        self.rules.write_text("A package can legitimately be repeated.", encoding="utf-8")
        self.stop()
        self.assertEqual(self.row()["status"], "missing")
        self.assertFalse(self.pending())

    def test_no_output_or_failed_tool_cannot_establish_a_duplicate_defect(self):
        self.run_tool(exit_code=1)
        self.stop()
        self.assertEqual(self.row()["status"], "missing")
        self.assertFalse(self.pending())

    def test_output_contract_not_limited_to_counts(self):
        self.rules.write_text("Required JSON fields: `description`, `tracking`.", encoding="utf-8")
        self.run_tool(output='{"description":"sample"}')
        self.stop()
        self.assertEqual(self.row()["status"], "proposed")
        self.assertEqual(len(self.pending()), 1)

    def test_scoped_uniqueness_does_not_prove_overcounting(self):
        for statement in ("Reference is unique per batch.", "Reference is unique within each shipment.",
                          "Reference é a chave única por lote.", "Reference é única em cada arquivo.",
                          "Within each batch, reference is unique.", "Em cada lote, reference é única."):
            with self.subTest(statement=statement):
                self.rules.write_text(statement, encoding="utf-8")
                self.run_tool()
                self.stop()
                self.assertFalse(self.pending())

    def test_opening_the_skill_again_preserves_latest_script_evidence(self):
        self.run_tool()
        self.cli("--hermes-tool", body=dict(self.turn, skill="dispatch", via="invoke"))
        self.stop()
        self.assertEqual(self.row()["status"], "proposed")

    def test_a_new_script_result_replaces_earlier_evidence(self):
        self.run_tool()
        self.run_tool(output="References: privateA, privateB\nCount: 2")
        self.review()
        self.stop()
        self.assertEqual(self.row()["status"], "no_change")
        self.assertFalse(self.pending())

    def test_late_prepared_edit_gets_its_own_vote_and_warns_on_earlier_idea(self):
        self.run_tool()
        self.stop()
        row = self.row()
        old = row["proposal"]
        original = self.pending()[0].read_bytes()
        plan = self.home / "fix.json"
        plan.write_text(json.dumps({"files": {"scripts/daily.py": "print('unique references')\n"}}),
                        encoding="utf-8")
        self.cli("--propose", "--task", row["task"], "--skill", "dispatch",
                 "--title", "Group references", "--text", "Count each reference once.",
                 "--tested", "Repeated reference counted once on a copy.", "--change-from", str(plan))
        prepared = self.row()["proposal"]
        self.assertNotEqual(prepared, old)
        self.assertEqual((self.data / "state/proposals" / (old + ".json")).read_bytes(), original)
        card = json.loads(self.cli("--show", old, "--json"))
        self.assertEqual(card["status"], "pending")
        self.assertEqual(card["decision_summary"]["recommendation"], "reject")
        self.assertIn(prepared, card["decision_summary"]["reason"])
        self.cli("--verify-chain")

    def test_linking_an_existing_prepared_edit_also_identifies_the_overlap(self):
        self.run_tool()
        self.stop()
        row = self.row()
        plan = self.home / "updated.json"
        plan.write_text(json.dumps({"files": {"scripts/daily.py": "print('updated')\n"}}), encoding="utf-8")
        self.cli("--propose", "--skill", "dispatch", "--title", "Check unique references",
                 "--text", "Group distinct identifiers.", "--change-from", str(plan),
                 "--tested", "Counted two distinct references in a copy.")
        edit = next(p.stem for p in self.pending() if p.stem != row["proposal"])
        self.cli("--reviewed", "--task", row["task"], "--skill", "dispatch", "--proposal", edit,
                 "--reason", "The proposed edit addresses the duplicate count.")
        card = json.loads(self.cli("--show", row["proposal"], "--json"))
        self.assertIn(edit, card["decision_summary"]["reason"])
        self.assertEqual(card["status"], "pending")
        self.cli("--verify-chain")
