"""End-to-end, with a temporary store and simulated human decision only."""

import json
import subprocess
import sys
import test_outcome_review as original
from kit_env import KitEnvCase


class Monitoring(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.root = self.data / "skills"
        self.env.update(SKILLFORGE_STORE=str(self.root), SKILLFORGE_LOG=str(self.data / "SKILL-LOG.md"))
        self.folder = self.root / "dispatch"
        self.script = self.folder / "scripts/daily.py"
        self.script.parent.mkdir(parents=True)
        self.script.write_text('print("prepared")', encoding="utf-8")
        self.rules = self.folder / "policy.md"
        self.rules.write_text("Prepare a record.", encoding="utf-8")
        (self.folder / "SKILL.md").write_text(
            "---\nname: dispatch\ndescription: List dispatched parcels and check delivery dates.\n---\nRead `policy.md` and run `scripts/daily.py`.",
            encoding="utf-8",
        )
        self.turn = dict(session_id="first", turn_id="begin")
        self.execution = dict(
            self.turn, cwd=str(self.folder), command=str(self.script), output="prepared", exit_code=0
        )

    cli = original.OutcomeReview.cli
    stop = original.OutcomeReview.stop
    pending = original.OutcomeReview.pending
    run_tool = original.OutcomeReview.run_tool

    def test_version_pinned_and_no_data_without_a_comparable_case(self):
        self.run_tool()
        self.script.write_text('print("updated")', encoding="utf-8")
        self.stop()
        events = [
            json.loads(l)["body"]
            for l in (self.data / "state/reviews.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        version = events[0]["skill_version"]
        self.assertTrue(version)
        self.assertEqual(events[-1]["skill_version"], version)
        self.assertEqual(json.loads(self.cli("--effectiveness", "--json"))["items"], [])

    def test_application_recovery_and_later_recurrence(self):
        self.rules.write_text("Required JSON fields: parcel, date", encoding="utf-8")
        self.script.write_text("print('{\"parcel\":7}')", encoding="utf-8")

        def run(n):
            self.turn = dict(session_id="delivery" + str(n), turn_id="turn" + str(n))
            output = subprocess.check_output([sys.executable, "-B", str(self.script), str(n)], text=True)
            self.run_tool(**self.turn, output=output)

        def report():
            return json.loads(self.cli("--effectiveness", "--json"))["items"][0]

        run(0)
        change = self.home / "update.json"
        change.write_text(
            json.dumps(
                {
                    "files": {
                        "scripts/daily.py": 'import sys\nprint(\'{"parcel":7,"date":1}\' if int(sys.argv[1])<4 else \'{"parcel":7}\')\n'
                    }
                }
            ),
            encoding="utf-8",
        )
        out = self.cli(
            "--propose",
            "--kind",
            "improve",
            "--skill",
            "dispatch",
            "--title",
            "Complete records",
            "--text",
            "Add missing shipment date to the daily output.",
            "--change-from",
            str(change),
        )
        initial = out.split("proposal saved: ")[1].split(" ")[0]
        self.cli(
            "--decide",
            initial,
            "--decision",
            "accepted",
            "--by",
            "Test operator",
            "--reason",
            "Simulated vote for test data",
        )
        for i in range(1, 4):
            run(i)
        self.assertEqual(report()["status"], "improved")
        for i in (4, 5):
            run(i)
            self.stop()
        self.assertEqual(report()["after"], [2, 5])
        self.assertEqual(report()["status"], "partial")
        queue = [json.loads(p.read_text(encoding="utf-8")) for p in self.pending()]
        pending = [p for p in queue if p["status"] == "pending" and p.get("advice", {}).get("outcome_kind")]
        self.assertEqual(len(pending), 1)
        self.assertIn(initial, pending[0]["advice"]["why"])
        self.assertNotIn("parcel", json.dumps(report()))
        self.assertIn("skill_version", self.cli("--reviews", "--json"))
        result = self.run_py("local_steward.py", "--language", "pt-BR", "--store", str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        from pathlib import Path

        page = Path(result.stdout.strip()).read_text(encoding="utf-8")
        self.assertIn("Melhora parcial", page)
        self.assertIn("2 de 5", page)
        self.assertIn("Tarefas com avaliação por versão", page)
        self.assertIn(initial, page)
        self.assertNotIn("parcel", page)

    def test_distinct_count_requires_actual_repetitions(self):
        self.rules.write_text("Reference is the unique key for a shipment.", encoding="utf-8")
        self.script.write_text(
            'rows = [r["reference"] for r in items]\nprint("References:", ", ".join(rows))\nprint("Count:", len(set(rows)))\n',
            encoding="utf-8",
        )
        self.run_tool(output="References: A, A, B\nCount: 2")
        self.stop()
        events = [
            json.loads(l)["body"]
            for l in (self.data / "state/reviews.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertTrue(events[0]["observation"]["observed_effect"]["passed"])
        self.assertFalse(self.pending())
