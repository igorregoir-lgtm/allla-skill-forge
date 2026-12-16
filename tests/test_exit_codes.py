"""Every command answers with one of three exit codes (engine/exitcodes.py):

0  it ran and approved;
1  it could not run (missing store, unreadable input, git failure, nothing to inspect);
2  it ran and refused the input by rule.

A caller can then tell "fix your skills" (2) from "fix the environment" (1).
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import skills_link  # noqa: E402

EXIT_OK, EXIT_ERROR, EXIT_REFUSED = 0, 1, 2


def _write_skill(store: Path, folder: str, name: str = "") -> None:
    (store / folder).mkdir(parents=True, exist_ok=True)
    (store / folder / "SKILL.md").write_text(
        "---\nname: %s\ndescription: A skill written by the exit code tests of the kit.\n---\nBody.\n"
        % (name or folder),
        encoding="utf-8",
    )


class DoctorExitCodes(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "store"
        _write_skill(self.store, "good-skill")

    def doctor(self, *extra: str):
        return self.run_py("skills_doctor.py", "--store", str(self.store), "--no-globals", *extra)

    def test_a_healthy_store_is_approved(self):
        res = self.doctor()
        self.assertEqual(res.returncode, EXIT_OK, res.stdout + res.stderr)

    def test_a_rule_broken_by_a_skill_is_a_refusal(self):
        _write_skill(self.store, "bad-skill", name="other-name")
        res = self.doctor()
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertIn("frontmatter name mismatch", res.stdout)

    def test_a_broken_link_of_this_store_is_a_refusal(self):
        os.symlink(str(self.store / "gone"), str(self.home / ".claude" / "skills"))
        res = self.run_py("skills_doctor.py", "--store", str(self.store))
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)

    def test_a_missing_store_could_not_be_checked(self):
        res = self.run_py("skills_doctor.py", "--store", str(self.home / "nowhere"), "--no-globals")
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)

    def test_an_empty_store_could_not_be_checked(self):
        empty = self.home / "empty"
        empty.mkdir()
        res = self.run_py("skills_doctor.py", "--store", str(empty), "--no-globals")
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertIn("0 skills", res.stdout, "the bot reads 0 skills as no_data")

    def test_a_named_skill_that_is_not_there_could_not_be_checked(self):
        res = self.doctor("--skill", "absent-skill")
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)


class LinkCheckExitCodes(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "store"
        _write_skill(self.store, "linked-skill")

    def check(self):
        return self.run_py("skills_link.py", "--store", str(self.store), "--check")

    def test_a_clean_install_is_approved(self):
        self.assertEqual(self.run_py("skills_link.py", "--store", str(self.store)).returncode, EXIT_OK)
        res = self.check()
        self.assertEqual(res.returncode, EXIT_OK, res.stdout + res.stderr)

    def test_a_collision_is_a_refusal(self):
        _write_skill(self.home / ".codex" / "skills", "linked-skill")
        res = self.check()
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)

    def test_a_missing_store_could_not_be_checked(self):
        res = self.run_py("skills_link.py", "--store", str(self.home / "nowhere"), "--check")
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)


class SepararExitCodes(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        for args in (
            ["init", "-q"],
            ["config", "user.email", "test@example.com"],
            ["config", "user.name", "Tester"],
            ["config", "commit.gpgsign", "false"],
        ):
            subprocess.run(["git", "-C", str(self.repo)] + args, env=self.env, check=True)
        self.log = self.repo / "SKILL-LOG.md"
        self.log.write_text("# Log\n| base |\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "SKILL-LOG.md"], env=self.env, check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "init"], env=self.env, check=True)
        self.mine = self.home / "mine.txt"

    def separar(self, repo: Path = None, lines: Path = None):
        return self.run_py(
            "separar.py", "--append", str(repo or self.repo), "SKILL-LOG.md", str(lines or self.mine)
        )

    def test_own_appended_lines_are_approved(self):
        self.log.write_text("# Log\n| base |\n| mine |\n", encoding="utf-8")
        self.mine.write_text("| mine |\n", encoding="utf-8")
        res = self.separar()
        self.assertEqual(res.returncode, EXIT_OK, res.stdout + res.stderr)

    def test_a_changed_committed_line_is_a_refusal(self):
        self.log.write_text("# Changed\n| base |\n| mine |\n", encoding="utf-8")
        self.mine.write_text("| mine |\n", encoding="utf-8")
        res = self.separar()
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertIn("modified before HEAD EOF", res.stderr)

    def test_a_line_that_is_not_in_the_file_is_a_refusal(self):
        self.mine.write_text("| never written |\n", encoding="utf-8")
        res = self.separar()
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)

    def test_an_empty_lines_file_is_a_refusal(self):
        self.mine.write_text("\n", encoding="utf-8")
        res = self.separar()
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)

    def test_a_missing_lines_file_could_not_be_read(self):
        res = self.separar(lines=self.home / "absent.txt")
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertNotIn("Traceback", res.stderr)

    def test_a_tracked_file_deleted_from_the_working_tree_could_not_be_read(self):
        self.log.unlink()
        self.mine.write_text("| mine |\n", encoding="utf-8")
        res = self.separar()
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertNotIn("Traceback", res.stderr)

    def test_a_file_that_is_not_utf8_is_a_refusal(self):
        self.log.write_bytes(b"# Log\n| base |\n| \xff\xfe |\n")
        self.mine.write_text("| mine |\n", encoding="utf-8")
        res = self.separar()
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertNotIn("Traceback", res.stderr)

    def test_a_folder_that_is_not_a_repository_could_not_be_read(self):
        plain = self.home / "plain"
        plain.mkdir()
        self.mine.write_text("| mine |\n", encoding="utf-8")
        res = self.separar(repo=plain)
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)


class SaveResultsExitCodes(KitEnvCase):
    def save(self, text: str):
        return self.run_py("stocktake.py", "save-results", stdin_text=text)

    def test_input_that_is_not_a_batch_is_a_refusal(self):
        for text in ("", "not json", "[1, 2", '"a string"', "42"):
            with self.subTest(text=text):
                res = self.save(text)
                self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)

    def test_an_input_file_that_cannot_be_read_could_not_run(self):
        res = self.run_py("stocktake.py", "save-results", "--input-file", str(self.home / "absent.json"))
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)


class StocktakeExitCodes(KitEnvCase):
    """A store or a verdict file that cannot be read is not an empty one."""

    KEEP = {"verdict": "Keep", "reason": "Checked against the current tooling."}

    def setUp(self):
        super().setUp()
        self.store = self.home / "store"
        _write_skill(self.store, "kept-skill")
        _write_skill(self.store, "other-skill")
        self.results = self.data / "stocktake-results.json"
        self.nowhere = self.home / "nowhere"

    def stocktake(self, *args: str, stdin_text: str = ""):
        return self.run_py("stocktake.py", *args, stdin_text=stdin_text)

    def save(self, store: Path, verdicts: dict):
        return self.stocktake("save-results", "--store", str(store), "--results", str(self.results),
                              stdin_text=json.dumps(verdicts))

    def saved_names(self):
        return sorted(json.loads(self.results.read_text(encoding="utf-8"))["skills"])

    def test_a_missing_store_could_not_be_scanned(self):
        for command in (["scan"], ["scan", "--json"], ["quick-diff"]):
            with self.subTest(command=command):
                res = self.stocktake(*command, "--store", str(self.nowhere))
                self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
                self.assertIn("store not found", res.stderr)
                self.assertEqual(res.stdout, "", "an answer about a store that was never read")

    def test_a_missing_store_never_clears_the_saved_verdicts(self):
        first = self.save(self.store, {"kept-skill": self.KEEP, "other-skill": self.KEEP})
        self.assertEqual(first.returncode, EXIT_OK, first.stdout + first.stderr)
        before = self.results.read_bytes()
        # A mistyped --store used to read as "every folder left the store": one Retire closed its
        # skill and dropped the verdict of every other one.
        res = self.save(self.nowhere, {"kept-skill": {"verdict": "Retire", "reason": "No longer needed."}})
        self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
        self.assertEqual(self.results.read_bytes(), before)
        self.assertEqual(self.saved_names(), ["kept-skill", "other-skill"])

    def test_verdicts_that_cannot_be_read_are_not_replaced(self):
        first = self.save(self.store, {"kept-skill": self.KEEP, "other-skill": self.KEEP})
        self.assertEqual(first.returncode, EXIT_OK, first.stdout + first.stderr)
        for damaged in (b'{"skills": {"kept-skill": {"verd', b'["a list, not the saved object"]\n'):
            with self.subTest(damaged=damaged):
                self.results.write_bytes(damaged)
                res = self.save(self.store, {"kept-skill": self.KEEP})
                self.assertEqual(res.returncode, EXIT_ERROR, res.stdout + res.stderr)
                self.assertIn("cannot be read", res.stderr)
                self.assertEqual(self.results.read_bytes(), damaged, "the damaged file is the only copy left")
                diff = self.stocktake("quick-diff", "--store", str(self.store), "--results", str(self.results))
                self.assertEqual(diff.returncode, EXIT_ERROR, diff.stdout + diff.stderr)
                self.assertEqual(diff.stdout, "")

    def test_an_empty_verdict_file_holds_no_verdicts(self):
        for empty in (b"", b"\n", b"\xef\xbb\xbf"):
            with self.subTest(empty=empty):
                self.results.write_bytes(empty)
                diff = self.stocktake("quick-diff", "--store", str(self.store), "--results", str(self.results))
                self.assertEqual(diff.returncode, EXIT_OK, diff.stdout + diff.stderr)
                self.assertEqual(json.loads(diff.stdout), ["kept-skill", "other-skill"])
                res = self.save(self.store, {"kept-skill": self.KEEP})
                self.assertEqual(res.returncode, EXIT_OK, res.stdout + res.stderr)
                self.assertEqual(self.saved_names(), ["kept-skill"])

    def test_a_scan_without_usage_records_says_the_counts_are_unknown(self):
        res = self.stocktake("scan", "--store", str(self.store))
        self.assertEqual(res.returncode, EXIT_OK, res.stdout + res.stderr)
        self.assertIn("no usage records", res.stderr)
        as_json = self.stocktake("scan", "--store", str(self.store), "--json")
        self.assertIn("no usage records", as_json.stderr)
        self.assertEqual(len(json.loads(as_json.stdout)), 2, "the notice must stay out of the JSON")
        state = self.data / "state"
        state.mkdir(exist_ok=True)
        (state / "skills-used.jsonl").write_text("", encoding="utf-8")
        recorded = self.stocktake("scan", "--store", str(self.store))
        self.assertNotIn("no usage records", recorded.stderr)


class LinkFailureExitCodes(KitEnvCase):
    """A link the system refuses to create (Windows without the symlink privilege) is reported and
    the run could not finish: no traceback, and the store is still remembered."""

    def test_a_refused_link_is_reported_and_the_run_exits_1(self):
        store = self.home / "store"
        _write_skill(store, "linked-skill")
        refusal = OSError(1, "A required privilege is not held by the client")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(skills_link.os, "symlink", side_effect=refusal), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = skills_link.run_link(store)
        self.assertEqual(code, EXIT_ERROR, out.getvalue() + err.getvalue())
        self.assertIn("A required privilege is not held by the client", err.getvalue())
        self.assertEqual("Windows" in err.getvalue(), os.name == "nt", "advice for another system")
        self.assertIn("NOT LINKED", out.getvalue())
        self.assertIn("linked-skill", out.getvalue())
        remembered = json.loads((self.data / "linked-stores.json").read_text(encoding="utf-8"))
        self.assertEqual(remembered["stores"], [os.path.realpath(str(store))])
