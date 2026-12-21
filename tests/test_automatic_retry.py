"""A temporary functional outage can clear after the approving process exits."""
import json
import subprocess
import sys
import time

from kit_env import KIT_ROOT, KitEnvCase, read_json_while_replaced

BODY = "---\nname: seats\ndescription: Count occupied seats in the workshop registration report.\n---\n# Seats\n"
INSTRUCTION = "Count each registration code only once."
LOG = (
    b"# SKILL-LOG\n\n| Date | Skill | Kind | Reason | Summary |\n"
    b"|---|---|---|---|---|\n"
    b"| 2026-01-01 | seats | improve | Initial entry | Existing history |\n"
)
DECISION = ("--decision", "accepted", "--by", "Ana Souza", "--reason", "Prevent duplicate registrations")
CHECK = """from pathlib import Path
import sys

doc = Path(sys.argv[1])
assert doc.resolve() == Path({installed!r}).resolve()
assert doc.read_text(encoding="utf-8").count({instruction!r}) == 1
code = 0 if Path({available!r}).is_file() else 75
with Path({visits!r}).open("a", encoding="utf-8") as log:
    print(code, file=log)
sys.exit(code)
"""


class AutomaticRetry(KitEnvCase):
    def setUp(self):
        super().setUp()
        store = self.home / "test store"
        self.file = store / "seats" / "SKILL.md"
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(BODY.encode())
        self.log = self.data / "SKILL-LOG.md"
        self.log.write_bytes(LOG)
        self.state = self.data / "state"
        self.available = self.home / "service available"
        self.visits = self.home / "test exit codes"
        scratch = self.home / "tmp"
        scratch.mkdir()
        self.env.update(
            SKILLFORGE_STORE=str(store), SKILLFORGE_STATE=str(self.state), SKILLFORGE_LOG=str(self.log),
            CODEX_HOME=str(self.home / ".codex"), HERMES_HOME=str(self.home / ".hermes"),
            TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch),
        )
        test = self.home / "check.py"
        test.write_text(CHECK.format(
            installed=str(self.file), instruction=INSTRUCTION, available=str(self.available), visits=str(self.visits),
        ), encoding="utf-8")
        self.cli("--register-test", str(test), "--skill", "seats", "--test-name", "occupancy", "--test-timeout", "10")
        output = self.cli("--propose", "--skill", "seats", "--title", "Unique registrations",
                          "--text", "Prevent double counting.", "--instruction", INSTRUCTION)
        self.slug = output.split("proposal saved: ")[1].split()[0]
        self.proposal = self.state / "proposals" / (self.slug + ".json")

    def run_engine(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(KIT_ROOT / "engine" / "session_learning.py"), *args],
            cwd=self.home, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=25,
        )

    def cli(self, *args):
        result = self.run_engine(*args)
        self.assertEqual(result.returncode, 0, (args, result.stdout, result.stderr))
        return result.stdout

    @staticmethod
    def queued_retry(prop):
        app = prop.get("application", {})
        return app.get("state") == "queued" and (app.get("retry") or {}).get("number") == 1

    @staticmethod
    def terminal(prop):
        app = prop.get("application", {})
        return prop.get("applied") or (app.get("error") and app.get("state") not in ("queued", "running"))

    def wait_for_proposal(self, condition):
        deadline = time.monotonic() + 25
        while True:
            prop = read_json_while_replaced(self.proposal)
            if condition(prop) or self.terminal(prop) or time.monotonic() >= deadline:
                return prop
            time.sleep(0.05)

    def assert_retry_after_approval(self, *options):
        result = self.run_engine("--decide", self.slug, *DECISION, *options, "--json")
        try:
            queued = self.wait_for_proposal(self.queued_retry)
            self.assertTrue(self.queued_retry(queued), (queued["application"], result.returncode, result.stderr))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(queued["status"], "accepted")
            self.assertFalse(queued.get("applied"))
            self.assertEqual(self.visits.read_text(encoding="utf-8").splitlines(), ["75", "75"])
            self.assertEqual(self.file.read_bytes(), BODY.encode())
            self.assertEqual(self.log.read_bytes(), LOG)
        finally:
            # Restore availability even if an assertion fails so the isolated worker can finish.
            self.available.touch()
            finished = self.wait_for_proposal(self.terminal)
        self.assertTrue(finished.get("applied"), finished["application"])

        receipt = json.loads(self.cli("--receipt", self.slug, "--json"))
        self.assertEqual(receipt["status"], "accepted")
        self.assertTrue(receipt["applied"], receipt)
        self.assertTrue(receipt["functional_verified"], receipt)
        attempts = receipt["application"]["attempts"]
        self.assertEqual([a["number"] for a in attempts], [1, 2, 3])
        self.assertEqual([a["rollback"] for a in attempts[:2]], ["restored", "restored"])
        self.assertEqual(attempts[-1]["retry_number"], 1)
        self.assertEqual(len({a["installed_sha256"] for a in attempts}), 1)
        self.assertEqual(receipt["integrity"]["status"], "passed")
        self.cli("--verify-chain")
        self.assertEqual(self.visits.read_text(encoding="utf-8").splitlines(), ["75", "75", "0"])
        self.assertEqual(self.file.read_text(encoding="utf-8").count(INSTRUCTION), 1)
        self.assertTrue(self.log.read_bytes().startswith(LOG))
        self.assertEqual(self.log.read_text(encoding="utf-8").count(self.slug), 1)

        events = [
            json.loads(row)["body"]["event"]
            for row in (self.state / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(events.count("accepted"), 1)
        self.assertEqual(events.count("applied"), 1)

    def test_inline_decision_schedules_detached_retry(self):
        self.assert_retry_after_approval()

    def test_background_decision_schedules_detached_retry(self):
        self.assert_retry_after_approval("--background")
