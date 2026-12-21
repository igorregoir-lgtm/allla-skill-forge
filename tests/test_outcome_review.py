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
