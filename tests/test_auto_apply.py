"""An acceptance applies the exact reviewed files once. No agent or external command is started."""
import json
import os
import subprocess
import sys
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import session_learning as learning  # noqa: E402

BODY = "---\nname: invoices\ndescription: Check every invoice before importing a batch of payments.\n---\n# Invoices\n"
LINE = "Count each confirmed invoice once even if a connection drops."
DECISION = ("--decision", "accepted", "--by", "Ana Souza", "--reason", "Avoid duplicate payments")


class Automatic(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.root = self.home / "My skills"
        self.file = self.root / "invoices/SKILL.md"
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(BODY.encode())
        self.log = self.data / "SKILL-LOG.md"
        self.env.update(SKILLFORGE_STORE=str(self.root), SKILLFORGE_LOG=str(self.log))

    def run_engine(self, *args, code=0):
        result = self.run_py("session_learning.py", *args)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, code, (args, result.stdout, result.stderr))
        return result.stdout

    def propose(self, *args, code=0, kind="improve"):
        out = self.run_engine("--propose", "--skill", "invoices", "--kind", kind, "--title", "Retries",
                              "--text", "Prevent double counting.", *(args or ("--instruction", LINE)), code=code)
        if not code:
            self.slug = out.split("proposal saved: ")[1].split(" ")[0]
            self.record = self.data / "state" / "proposals" / (self.slug + ".json")
        return out

    def change(self, files):
        spec = self.home / "change.json"
        spec.write_text(json.dumps({"files": files}), encoding="utf-8")
        return "--change-from", str(spec)

    def stored(self):
        return json.loads(self.record.read_text(encoding="utf-8"))

    def events(self):
        return [json.loads(r)["body"]["event"] for r in
                (self.data / "state/ledger.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_one_approval(self):
        self.file.write_bytes(BODY.replace("\n", "\r\n").encode())
        mode = self.file.stat().st_mode
        self.log.write_bytes(b"prior\r\n")
        self.assertIn(LINE, self.propose())
        self.assertIn(LINE, self.run_engine("--show", self.slug))
        self.assertNotIn(LINE, self.run_engine("--pending", "--json"))
        self.assertNotIn(LINE, self.file.read_text())
        self.run_engine("--retry", self.slug, code=2)
        self.run_engine("--decide", self.slug, *DECISION)
        self.assertEqual(self.events(), ["created", "accepted", "applied"])
        self.assertTrue(self.stored()["applied"])
        self.assertIn("checks", self.stored()["application"])
        self.assertIn(LINE.encode()+b"\r\n", self.file.read_bytes())
        self.assertEqual(self.file.stat().st_mode, mode)
        self.assertTrue(self.log.read_bytes().startswith(b"prior\r\n"))
        self.assertNotIn(LINE, (self.data / "state/ledger.jsonl").read_text())
        self.run_engine("--decide", self.slug, *DECISION, code=2)
        self.run_engine("--retry", self.slug, code=2)
        self.assertEqual(self.file.read_text().count(LINE), 1)
        self.assertEqual(self.log.read_text().count(self.slug), 1)
        self.assertEqual(json.loads(self.run_engine("--pending", "--json"))["accepted_unapplied"], 0)
        self.run_engine("--verify-chain")

    def test_log_changes_are_detected_even_with_the_right_slug(self):
        self.propose()
        self.run_engine("--decide", self.slug, *DECISION)
        self.log.write_bytes(self.log.read_bytes().replace(b"Validated", b"Unchecked"))
        self.run_engine("--verify-chain", code=2)

    def test_rejection_and_agent_never_write(self):
        self.propose()
        self.run_engine("--decide", self.slug, *DECISION, "--by", "Codex", code=2)
        self.run_engine("--decide", self.slug, *DECISION, "--decision", "rejected")
        self.run_engine("--retry", self.slug, code=2)
        self.assertEqual(self.file.read_text(), BODY)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.events(), ["created", "rejected"])

    def test_edit_tamper_and_changed_store(self):
        self.propose()
        raw = self.record.read_text(encoding="utf-8")
        self.record.write_text(raw.replace(LINE, "Unexpected"), encoding="utf-8")
        self.run_engine("--decide", self.slug, *DECISION, code=2)
        self.run_engine("--verify-chain", code=2)
        self.record.write_text(raw, encoding="utf-8")
        alt = self.home / "elsewhere"
        other = alt / "invoices/SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_bytes(BODY.encode())
        self.env["SKILLFORGE_STORE"] = str(alt)
        self.run_engine("--decide", self.slug, *DECISION, code=2)
        self.assertEqual(other.read_text(), BODY)
        self.assertFalse(self.stored()["applied"])

    def test_stale_retry(self):
        self.propose()
        self.file.write_bytes(b"Someone else's change")
        self.run_engine("--decide", self.slug, *DECISION, code=2)
        self.assertEqual(self.events(), ["created", "accepted", "application_failed"])
        self.assertEqual(self.stored()["status"], "accepted")
        self.assertFalse(self.stored()["applied"])
        self.assertIn("changed", self.run_engine("--pending"))
        self.assertFalse(self.log.exists())
        self.assertEqual(self.file.read_bytes(), b"Someone else's change")
        self.run_engine("--verify-chain")
        self.file.write_bytes(BODY.encode())
        self.run_engine("--retry", self.slug)
        self.assertTrue(self.stored()["applied"])
        self.assertEqual(self.events().count("accepted"), 1)
        self.run_engine("--verify-chain")

    def test_bundle_and_no_execution(self):
        helper = self.file.parent / "scripts/check.py"
        marker = self.home / "unsafe"
        script = "from pathlib import Path\nPath(%r).touch()\n" % str(marker)
        self.propose(*self.change({"SKILL.md": BODY + "Run python3 scripts/check.py\n",
                                   "scripts/check.py": script, "evals/case.json": '{"id":1}'}))
        self.run_engine("--decide", self.slug, *DECISION)
        self.assertEqual(helper.read_text(), script)
        self.assertFalse(marker.exists())
        self.assertIn("scripts/check.py", self.log.read_text())
        self.run_engine("--verify-chain")

    def test_invalid_candidate_keeps_files(self):
        for invalid in ({"SKILL.md": "no header"}, {"SKILL.md": BODY + "python3 scripts/missing.py"},
                        {"SKILL.md": BODY + "Other", "scripts/a.py": "if :"},
                        {"evals/d.json": "{broken"}):
            with self.subTest(invalid=invalid):
                self.propose(*self.change(invalid))
                self.run_engine("--decide", self.slug, *DECISION, code=2)
                self.assertFalse(self.stored()["applied"])
                self.assertEqual(self.file.read_text(), BODY)
                self.assertEqual(list(self.file.parent.iterdir()), [self.file])
                self.assertFalse(self.log.exists())
                self.run_engine("--applied", self.slug, code=2)
                self.run_engine("--verify-chain")

    def test_log_failure_rolls_back(self):
        self.propose(*self.change({"SKILL.md": BODY + "Change", "references/details.md": "Notes"}))
        original = learning.kit_io.atomic_write_text
        def fail(path, *args, **kwargs):
            if path == self.log.resolve():
                raise OSError("no space")
            return original(path, *args, **kwargs)
        with mock.patch.dict(os.environ, self.env), mock.patch.object(learning.kit_io, "atomic_write_text", fail):
            self.assertEqual(learning.main(["--decide", self.slug, *DECISION]), 1)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])
        self.assertEqual(self.file.read_text(), BODY)
        self.assertFalse(self.stored()["applied"])
        self.run_engine("--verify-chain")
        self.run_engine("--retry", self.slug)
        self.run_engine("--verify-chain")

    def test_path_escape(self):
        for path in ("../SKILL.md", "scripts/../SKILL.md", "../outside", ".git/config", "/etc/profile",
                     "scripts\\other.py", "scripts/con.py", "scripts/archive.py:extra"):
            self.propose(*self.change({path: "overwritten"}), code=2)
        self.run_engine("--propose", "--skill", "../escape", "--title", "test", "--text", LINE,
                        "--instruction", LINE, code=2)
        self.assertEqual(self.file.read_text(), BODY)

    def test_link_replaced_after_proposal(self):
        self.propose(*self.change({"references/details.md": "Notes"}))
        outside = self.home / "outside"
        outside.mkdir()
        try:
            (self.file.parent / "references").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("host cannot make directory symlinks")
        self.run_engine("--decide", self.slug, *DECISION, code=2)
        self.assertEqual(list(outside.iterdir()), [])

    def test_failed_receipt_restores_the_log_and_skill(self):
        self.propose()
        self.log.write_bytes(b"# Prior log\r\n")
        original = learning.ledger.append
        def fail(path, body):
            if body["event"] == "applied":
                raise OSError("disk full")
            return original(path, body)
        with mock.patch.dict(os.environ, self.env), mock.patch.object(learning.ledger, "append", fail):
            self.assertEqual(learning.main(["--decide", self.slug, *DECISION]), 1)
        self.assertEqual(self.file.read_bytes(), BODY.encode())
        self.assertEqual(self.log.read_bytes(), b"# Prior log\r\n")
        self.assertFalse(self.stored()["applied"])
        self.assertEqual(self.events(), ["created", "accepted", "application_failed"])
        self.run_engine("--verify-chain")

    def test_no_substituting_a_new_change_on_retry_or_on_acceptance(self):
        self.propose()
        self.run_engine("--decide", self.slug, *DECISION, "--instruction", "Something else", code=2)
        self.assertEqual(self.events(), ["created"])
        self.run_engine("--retry", self.slug, "--instruction", "Something else", code=2)
        self.assertEqual(self.file.read_bytes(), BODY.encode())

    def test_failed_approval_can_be_withdrawn(self):
        self.propose()
        self.file.write_bytes(b"concurrent change")
        self.run_engine("--decide", self.slug, *DECISION, code=2)
        self.run_engine("--decide", self.slug, *DECISION, "--decision", "rejected")
        self.file.write_bytes(BODY.encode())
        self.run_engine("--retry", self.slug, code=2)
        self.assertEqual(self.file.read_text(), BODY)
        self.run_engine("--verify-chain")

    def test_new_skill(self):
        self.file.unlink()
        self.file.parent.rmdir()
        self.propose(*self.change({"SKILL.md": BODY}), kind="new")
        self.assertFalse(self.file.exists())
        self.run_engine("--decide", self.slug, *DECISION)
        self.assertEqual(self.file.read_text(), BODY)
        self.run_engine("--verify-chain")

    def test_competing_decisions(self):
        self.propose()
        jobs = [subprocess.Popen([sys.executable, str(KIT_ROOT/"engine/session_learning.py"),
                                  "--decide", self.slug, *DECISION], env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        for job in jobs:
            job.communicate(timeout=30)
        self.assertEqual(sorted(p.returncode for p in jobs), [0, 2])
        self.assertEqual(self.file.read_text().count(LINE), 1)
        self.assertEqual(self.log.read_text().count(self.slug), 1)
        self.run_engine("--verify-chain")

    def link(self):
        r = self.run_py("skills_link.py")
        if r.returncode and os.name == "nt" and "privilege" in r.stderr:
            self.skipTest("symlink permission required")
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.home / ".codex/skills/invoices"

    def test_short_form_freezes_and_previews_the_instruction(self):
        out = self.run_engine("--propose", "--skill", "invoices", "--title", "Retries", "--text", LINE)
        self.assertIn("Append", out)
        slug = out.split("proposal saved: ")[1].split(" ")[0]
        self.assertEqual(self.file.read_text(), BODY)
        self.run_engine("--decide", slug, *DECISION)
        self.assertEqual(self.file.read_text().count(LINE), 1)
        self.assertEqual(self.events(), ["created", "accepted", "applied"])
        self.run_engine("--verify-chain")

    def test_verified_agent_example_and_automatic_content_checks(self):
        case = "Two confirmed rows with ID A gave one invoice."
        out = self.propose("--instruction", LINE, "--tested", case, "--must-contain", "confirmed invoice",
                           "--must-not-contain", "Count all rows")
        self.assertIn(case, out)
        self.run_engine("--decide", self.slug, *DECISION)
        p = self.stored()
        self.assertEqual(p["change"]["tested"], case)
        self.assertNotIn(case, (self.data / "state/ledger.jsonl").read_text())
        self.assertIn("content assertions", p["application"]["checks"])
        self.assertIn("search index", p["application"]["checks"])
        self.assertEqual(p["application"]["links"], [])
        index = json.loads((self.data/"skill-match-index.json").read_text())
        self.assertEqual(index["docs"][0]["dir"], "invoices")
        self.assertFalse((self.home / ".codex/skills").exists())
        self.run_engine("--verify-chain")

    def test_failed_expectation_keeps_acceptance_and_never_publishes(self):
        for flag, phrase in (("--must-contain", "not in the new skill"), ("--must-not-contain", "Count each")):
            self.propose("--instruction", LINE, flag, phrase)
            self.run_engine("--decide", self.slug, *DECISION, code=2)
            self.assertEqual(self.stored()["status"], "accepted")
            self.assertFalse(self.stored()["applied"])
            self.assertEqual(self.file.read_text(), BODY)
            self.assertFalse(self.log.exists())
            self.run_engine("--retry", self.slug, "--tested", "Replace the original check", code=2)
            self.run_engine("--verify-chain")

    def test_sync_restores_only_the_approved_skills_links(self):
        link = self.link()
        link.unlink()
        other = link.parent / "unrelated"
        other.symlink_to(self.root / "missing", target_is_directory=True)
        self.propose()
        self.run_engine("--decide", self.slug, *DECISION)
        self.assertEqual(link.resolve(), self.file.parent.resolve())
        self.assertTrue(other.is_symlink())
        self.assertIn("Codex", self.stored()["application"]["links"])
        self.assertIn(LINE, (link/"SKILL.md").read_text())
        self.run_engine("--verify-chain")

    def test_collision_preserves_local_copy_and_retry_reuses_acceptance(self):
        link = self.link()
        link.unlink()
        link.mkdir()
        local = link/"SKILL.md"
        local.write_text("private")
        self.propose()
        self.run_engine("--decide", self.slug, *DECISION, code=2)
        self.assertEqual(local.read_text(), "private")
        self.assertEqual(self.file.read_text(), BODY)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.events(), ["created", "accepted", "application_failed"])
        link.rename(link.with_name("personal"))
        self.run_engine("--retry", self.slug)
        self.assertEqual(self.events().count("accepted"), 1)
        self.assertEqual(self.log.read_text().count(self.slug), 1)
        self.assertIn(LINE, (link/"SKILL.md").read_text())

    def test_sync_undoes_links_and_index_on_receipt_failure(self):
        link = self.link()
        link.unlink()
        index = self.data/"skill-match-index.json"
        index.write_bytes(b'{"old": true}\n')
        self.propose()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(
                learning, "_record_attempt", side_effect=[OSError("disk full"), None]):
            self.assertEqual(learning.main(["--decide", self.slug, *DECISION]), 1)
        self.assertFalse(link.is_symlink())
        self.assertEqual(index.read_bytes(), b'{"old": true}\n')
        self.assertEqual(self.file.read_text(), BODY)
        self.assertFalse(self.log.exists())

    def test_index_write_failure_is_not_success(self):
        self.propose()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(
                learning.skill_match, "build_index", side_effect=OSError("disk full")):
            self.assertEqual(learning.main(["--decide", self.slug, *DECISION]), 1)
        self.assertEqual(self.file.read_text(), BODY)
        self.assertEqual(self.events(), ["created", "accepted", "application_failed"])
        self.run_engine("--retry", self.slug)
        self.run_engine("--verify-chain")

    def test_short_form_does_not_duplicate_a_windows_paragraph(self):
        paragraph = "Check the count.\nCompare each ID."
        self.file.write_bytes((BODY + paragraph + "\n").replace("\n", "\r\n").encode())
        before = self.file.read_bytes()
        proposed = self.home / "paragraph.txt"
        proposed.write_text(paragraph)
        out = self.run_engine("--propose", "--skill", "invoices", "--title", "Check IDs",
                              "--text-from", str(proposed))
        slug = out.split("proposal saved: ")[1].split(" ")[0]
        self.run_engine("--decide", slug, *DECISION, code=2)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertFalse(self.log.exists())

    def test_old_suggestions_and_explicit_notes_do_not_turn_into_instructions(self):
        self.propose("--suggestion-only")
        self.run_engine("--decide", self.slug, *DECISION)
        self.assertNotIn("change", self.stored())
        self.assertFalse(self.stored()["applied"])
        self.assertEqual(self.file.read_text(), BODY)

    def test_new_skill_linked_to_configured_tools_only(self):
        self.link()
        spec = self.change({"SKILL.md": BODY.replace("invoices", "orders")})
        out = self.run_engine("--propose", "--kind", "new", "--skill", "orders", "--title", "Orders",
                              "--text", "Inspect the whole batch.", *spec)
        slug = out.split("proposal saved: ")[1].split(" ")[0]
        self.run_engine("--decide", slug, *DECISION)
        self.assertTrue((self.home / ".codex/skills/orders/SKILL.md").samefile(self.root/"orders/SKILL.md"))
        self.run_engine("--verify-chain")
