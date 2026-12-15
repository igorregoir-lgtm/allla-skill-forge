"""Guards for behaviour that predates the 2026-12-12 audit and that no test pinned down.

Nine mutants were planted in that older code with the suite green; eight survived (RF-28).
Each test below is named for the behaviour it pins, and tools/mutants.py lists the mutant
(O1 to O9) that it kills.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from kit_env import KIT_ROOT, KitEnvCase

try:
    import fcntl
except ImportError:  # Windows: the engine locks the first byte with msvcrt instead
    fcntl = None
    import msvcrt


def _hold(fh) -> None:
    """Takes the lock the way the engine does on this platform, without going through it."""
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    else:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)


def _release(fh) -> None:
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    else:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


def _skill(store: Path, folder: str, description: str, name: str = "") -> None:
    (store / folder).mkdir(parents=True, exist_ok=True)
    (store / folder / "SKILL.md").write_text(
        "---\nname: %s\ndescription: %s\n---\nBody.\n" % (name or folder, description), encoding="utf-8"
    )


class RouterRanking(KitEnvCase):
    def ranked(self, store: Path, query: str) -> list:
        res = self.run_py("skill_match.py", "--store", str(store), "--json", "--top", "10", query)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return [hit["name"] for hit in json.loads(res.stdout)]

    def test_a_rare_query_word_outweighs_a_word_every_skill_has(self):
        # O1: with a constant IDF the skill that repeats "workflow" wins; the rare "invoice" must.
        store = self.home / "router-store"
        for letter in "cdefghij":
            _skill(store, "filler-%s" % letter, "Workflow filler number %s keeps the workflow tidy." % letter)
        _skill(store, "alpha-runner", "Workflow workflow workflow runner for steps and tasks.")
        _skill(store, "beta-billing", "Invoice workflow helper for billing steps and tasks.")
        self.assertEqual(self.ranked(store, "invoice workflow")[0], "beta-billing")

    def test_equal_scores_are_ordered_by_skill_name_not_by_folder(self):
        # O7: the folders sort one way, the names the other; a tie is broken by the name.
        store = self.home / "tie-store"
        _skill(store, "a-dir", "Ledger reconciliation for month end close.", name="zeta-skill")
        _skill(store, "b-dir", "Ledger reconciliation for month end close.", name="alpha-skill")
        self.assertEqual(self.ranked(store, "ledger reconciliation"), ["alpha-skill", "zeta-skill"])


class StocktakeWindows(KitEnvCase):
    def test_a_change_inside_references_is_a_change(self):
        # O2: references/ is part of a skill; editing it alone must show in quick-diff.
        store = self.home / "store"
        shutil.copytree(KIT_ROOT / "skills", store)
        names = sorted(p.name for p in store.iterdir() if (p / "SKILL.md").is_file())
        saved = self.run_py(
            "stocktake.py", "save-results", "--store", str(store), "--mode", "full",
            stdin_text=json.dumps({n: {"verdict": "Keep", "reason": "Verified."} for n in names}),
        )
        self.assertEqual(saved.returncode, 0, saved.stderr)
        refs = store / "skill-end" / "references"
        refs.mkdir(exist_ok=True)
        note = refs / "notes.md"
        note.write_text("changed after the verdict\n", encoding="utf-8")
        future = time.time() + 120
        os.utime(note, (future, future))
        changed = self.run_py("stocktake.py", "quick-diff", "--store", str(store))
        self.assertEqual(json.loads(changed.stdout), ["skill-end"], changed.stderr)

    def test_usage_older_than_thirty_days_leaves_the_thirty_day_count(self):
        # O6: one use 40 days ago and one 3 days ago count once in 30 days and once in 7.
        state = self.data / "state"
        state.mkdir(parents=True)
        now = datetime.now(timezone.utc)
        uses = [now - timedelta(days=40), now - timedelta(days=3)]
        (state / "skills-used.jsonl").write_text(
            "".join(json.dumps({"ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "skill": "skill-end"}) + "\n" for t in uses),
            encoding="utf-8",
        )
        res = self.run_py("stocktake.py", "scan", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        row = next(s for s in json.loads(res.stdout) if s["name"] == "skill-end")
        self.assertEqual((row["use_7d"], row["use_30d"]), (1, 1))


class DoctorNames(KitEnvCase):
    def test_a_frontmatter_name_that_is_not_the_folder_is_an_error(self):
        # O4
        store = self.home / "store"
        _skill(store, "folder-name", "A description long enough for the doctor to accept it.", name="other-name")
        res = self.run_py("skills_doctor.py", "--store", str(store), "--no-globals")
        self.assertIn("folder-name: frontmatter name mismatch", res.stdout)
        self.assertNotEqual(res.returncode, 0)


class TelemetryLock(KitEnvCase):
    def test_telemetry_waits_for_the_state_lock(self):
        # O5: while another process holds the lock, a hook must not write; once freed, it must.
        state = self.data / "state"
        state.mkdir(parents=True)
        used = state / "skills-used.jsonl"
        with open(state / ".lock", "a+b") as held:
            _hold(held)
            hook = subprocess.Popen(
                [sys.executable, str(KIT_ROOT / "engine" / "session_learning.py"), "--cc-skill"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env,
            )
            hook.stdin.write(json.dumps({"session_id": "s-1", "tool_input": {"skill": "skill-end"}}).encode())
            hook.stdin.close()
            time.sleep(1.5)  # far longer than the hook needs when nothing blocks it
            self.assertFalse(used.exists() and used.read_text(encoding="utf-8").strip(), "wrote under a held lock")
            _release(held)
        self.assertEqual(hook.wait(timeout=20), 0, hook.stderr.read().decode())
        hook.stdout.close()
        hook.stderr.close()
        self.assertIn('"skill-end"', used.read_text(encoding="utf-8"))


class CorrectionWords(KitEnvCase):
    def test_errado_alone_is_a_correction(self):
        # O8: the Portuguese word for "wrong", with no other cue in the prompt.
        self.run_py("session_learning.py", "--cc-skill",
                    stdin_text=json.dumps({"session_id": "pt-1", "tool_input": {"skill": "skill-end"}}))
        res = self.run_py("session_learning.py", "--cc-prompt",
                          stdin_text=json.dumps({"session_id": "pt-1", "prompt": "isso ficou errado"}))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Correction detected after using skill `skill-end`", res.stdout)


class LinkRemoval(KitEnvCase):
    def test_remove_keeps_a_link_that_points_somewhere_else(self):
        # O9: --remove takes back this store's links and nothing else.
        store = self.home / "store"
        _skill(store, "own-skill", "A skill that this store links into the agent folders.")
        elsewhere = self.home / "someone-else" / "their-skill"
        elsewhere.mkdir(parents=True)
        codex = self.home / ".codex" / "skills"
        codex.mkdir(parents=True, exist_ok=True)
        os.symlink(str(elsewhere), str(codex / "their-skill"))
        self.assertEqual(self.run_py("skills_link.py", "--store", str(store)).returncode, 0)
        self.assertTrue((codex / "own-skill").is_symlink())
        res = self.run_py("skills_link.py", "--store", str(store), "--remove")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse((codex / "own-skill").exists() or (codex / "own-skill").is_symlink())
        self.assertTrue((codex / "their-skill").is_symlink(), "a link of someone else was removed")
