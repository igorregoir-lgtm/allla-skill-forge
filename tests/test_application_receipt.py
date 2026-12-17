"""End-to-end approval, installed tests, evidence and bounded recovery."""
import errno
import json
import os
import sys
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import session_learning as sf

YES = ("--decision", "accepted", "--by", "Ana Souza", "--reason", "Prevent duplicate reservations")
BODY = "---\nname: seats\ndescription: Count occupied seats in the workshop registration report.\n---\n# Seats\n"
CHECK = """from pathlib import Path
import sys
doc = Path(sys.argv[1])
assert doc.name == "SKILL.md" and doc.parent.name == "seats"
assert "Unique codes only." in doc.read_text(encoding="utf-8")
with Path("visits").open("a", encoding="utf-8") as out:
    print(doc.resolve(), file=out)
print("do not put this in the ledger")
"""


class Receipt(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "test store"
        self.file = self.store / "seats/SKILL.md"
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(BODY.encode())
        self.log = self.data / "SKILL-LOG.md"
        self.test = self.home / "check.py"
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_LOG=str(self.log))
        self.patch = mock.patch.dict(os.environ, self.env, clear=True)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        out = self.cli("--propose", "--skill", "seats", "--title", "Duplicates", "--text", "Unique codes only.",
                       "--tested", "Agent says the copy passed.", "--must-contain", "Unique codes only.")
        self.slug = out.split("proposal saved: ")[1].split()[0]

    def cli(self, *args, code=0):
        result = self.run_py("session_learning.py", *args)
        self.assertEqual(result.returncode, code, (args, result.stdout, result.stderr))
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout

    def register(self, tail="", name="occupancy"):
        self.test.write_text(CHECK + tail, encoding="utf-8")
        self.cli("--register-test", str(self.test), "--skill", "seats", "--test-name", name, "--test-timeout", "10")

    def receipt(self):
        return json.loads(self.cli("--receipt", self.slug, "--json"))

    def events(self):
        return [json.loads(row)["body"]["event"] for row in
                (self.data / "state/ledger.jsonl").read_text(encoding="utf-8").splitlines()]

    def visits(self):
        return (self.home / "visits").read_text(encoding="utf-8").splitlines()

    def test_no_test_still_applies_without_false_success(self):
        out = self.cli("--decide", self.slug, *YES)
        self.assertIn("not_configured", out)
        r = self.receipt()
        self.assertTrue(r["applied"])
        self.assertEqual(r["integrity"]["status"], "passed")
        self.assertEqual(r["application"]["functional"]["status"], "not_configured")
        self.assertFalse(r["functional_verified"])
        self.assertIn("Unique codes only.", self.file.read_text())

    def test_installed_test_receipt_and_integrity(self):
        self.register()
        self.assertEqual(len(json.loads(self.cli("--list-tests", "--skill", "seats", "--json"))), 1)
        self.assertFalse((self.home / "visits").exists())
        r = json.loads(self.cli("--decide", self.slug, *YES, "--json"))
        self.assertEqual(r, self.receipt())
        self.assertTrue(r["functional_verified"])
        self.assertEqual(r["application"]["functional"]["tests"][0]["name"], "occupancy")
        self.assertEqual(self.visits(), [str(self.file.resolve())])
        self.assertEqual(self.events(), ["created", "accepted", "applied"])
        self.assertNotIn("do not put", (self.data / "state/ledger.jsonl").read_text())
        self.assertNotIn(str(self.home), json.dumps(r))
        self.log.write_text("unrelated\n", encoding="utf-8")
        bad = json.loads(self.cli("--receipt", self.slug, "--json", code=2))
        self.assertFalse(bad["functional_verified"])
        self.assertEqual(bad["integrity"]["status"], "failed")

    def test_functional_failure_rolls_back_and_preserves_acceptance(self):
        self.register("sys.exit(1)\n")
        result = json.loads(self.cli("--decide", self.slug, *YES, "--json", code=2))
        self.assertFalse(result["applied"])
        self.assertEqual(result["application"]["functional"]["status"], "failed")
        self.assertEqual(result["application"]["functional"]["tests"][0]["exit_code"], 1)
        self.assertEqual(self.visits(), [str(self.file.resolve())])
        self.assertEqual(self.file.read_bytes(), BODY.encode())
        self.assertFalse(self.log.exists())
        self.assertEqual(self.events(), ["created", "accepted", "application_failed"])
        self.register()
        self.cli("--retry", self.slug)
        self.assertTrue(self.receipt()["functional_verified"])
        self.assertEqual(self.events().count("accepted"), 1)
        self.assertEqual(self.log.read_text().count(self.slug), 1)

    def test_retry_once_on_temporary_failure(self):
        self.register("sys.exit(75 if len(Path('visits').read_text().splitlines()) == 1 else 0)\n")
        self.cli("--decide", self.slug, *YES)
        app = self.receipt()["application"]
        self.assertEqual([a["functional"]["tests"][0]["exit_code"] for a in app["attempts"]], [75, 0])
        self.assertEqual(self.visits(), [str(self.file.resolve())] * 2)
        self.assertEqual(self.events(), ["created", "accepted", "applied"])
        self.assertEqual(self.file.read_text().count("Unique codes only."), 1)
        self.assertEqual(self.log.read_text().count(self.slug), 1)

    def test_exhausted_transient_error_and_rejected_vote(self):
        self.register("sys.exit(75)\n")
        self.cli("--decide", self.slug, *YES, code=2)
        r = self.receipt()
        self.assertFalse(r["applied"])
        self.assertFalse(r["functional_verified"])
        self.assertEqual(len(r["application"]["attempts"]), 2)
        self.assertEqual(self.file.read_bytes(), BODY.encode())
        self.cli("--decide", self.slug, "--decision", "rejected", *YES[2:])
        self.assertEqual(len(self.visits()), 2)

    def test_changed_trusted_script_is_not_silently_executed(self):
        self.register()
        self.test.write_text(CHECK + "sys.exit(0)\n", encoding="utf-8")
        self.cli("--decide", self.slug, *YES, code=2)
        app = self.receipt()["application"]
        self.assertEqual(app["functional"]["status"], "error")
        self.assertEqual(app["functional"]["tests"][0]["status"], "not_run")
        self.assertFalse((self.home / "visits").exists())
        self.assertEqual(self.file.read_bytes(), BODY.encode())

    def test_transient_sync_is_recovered_without_duplicate_log(self):
        self.register()
        real_sync = sf.auto_apply._sync
        count = []
        def flaky(*args):
            count.append(1)
            if len(count) == 1:
                raise OSError(errno.EBUSY, "busy")
            return real_sync(*args)
        with mock.patch.object(sf.auto_apply, "_sync", side_effect=flaky):
            self.assertEqual(sf.main(["--decide", self.slug, *YES]), 0)
        self.assertEqual(len(count), 2)
        self.assertEqual(len(self.receipt()["application"]["attempts"]), 2)
        self.assertEqual(self.log.read_text().count(self.slug), 1)

    def test_missing_registry_cannot_turn_retry_into_unchecked_success(self):
        registry = self.data / "functional-tests.json"
        self.register("Path(%r).unlink()\nsys.exit(75)\n" % str(registry))
        self.cli("--decide", self.slug, *YES, code=2)
        r = self.receipt()
        self.assertFalse(r["applied"])
        self.assertEqual(r["application"]["functional"]["reason"], "configuration_changed")
        self.assertEqual(self.file.read_bytes(), BODY.encode())

    def test_background_worker_and_no_test_registration_by_proposal(self):
        self.register()
        self.cli("--propose", "--register-test", str(self.test), "--skill", "seats", code=2)
        with mock.patch.object(sf, "_ask_review", return_value=("accepted", YES[3], YES[5])), \
                mock.patch.object(sf, "_launch_worker"):
            self.assertEqual(sf.main(["--review", self.slug]), 0)
        self.assertFalse(self.receipt()["functional_verified"])
        self.cli("--resume")
        self.assertTrue(self.receipt()["functional_verified"])
        self.assertEqual(self.visits(), [str(self.file.resolve())])
        self.cli("--unregister-test", "occupancy", "--skill", "seats")
        self.assertEqual(json.loads(self.cli("--list-tests", "--skill", "seats", "--json")), [])
