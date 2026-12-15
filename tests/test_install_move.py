"""A moved kit is relinked, collisions fail the install, and --remove reaches every store (RF-34)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import sys

from kit_env import BASH, KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import kit_io  # noqa: E402  (read_link: os.readlink adds \\?\ on Windows)

EXIT_REFUSED = 2
TOOL_DIRS = (".claude/skills", ".codex/skills", ".gemini/config/skills")


class MovedStore(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store_a = self.home / "kit-a" / "skills"
        shutil.copytree(KIT_ROOT / "skills", self.store_a)
        self.skills = sorted(p.name for p in self.store_a.iterdir() if (p / "SKILL.md").is_file())

    def link(self, store: Path, *flags: str):
        return self.run_py("skills_link.py", "--store", str(store), *flags)

    def targets(self) -> dict:
        out = {}
        for rel in TOOL_DIRS:
            for name in self.skills:
                link = self.home / rel / name
                out["%s/%s" % (rel, name)] = kit_io.read_link(link) if link.is_symlink() else None
        return out

    def move_a_to_b(self) -> Path:
        self.assertEqual(self.link(self.store_a).returncode, 0)
        (self.home / "kit-a").rename(self.home / "kit-b")
        return self.home / "kit-b" / "skills"

    def test_a_moved_store_is_relinked(self):
        store_b = self.move_a_to_b()
        res = self.link(store_b)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("relinked", res.stdout)
        for where, target in self.targets().items():
            self.assertEqual(os.path.realpath(os.path.dirname(target)), os.path.realpath(store_b), where)
        self.assertEqual(self.link(store_b, "--check").returncode, 0)

    def test_check_names_links_left_at_the_old_location(self):
        store_b = self.move_a_to_b()
        res = self.link(store_b, "--check")
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertIn("previous location", res.stdout + res.stderr)

    def test_a_dry_run_after_a_move_changes_nothing(self):
        store_b = self.move_a_to_b()
        before = self.targets()
        self.assertEqual(self.link(store_b, "--dry-run").returncode, 0)
        self.assertEqual(self.targets(), before)

    def test_a_store_that_still_exists_is_never_taken_over(self):
        self.assertEqual(self.link(self.store_a).returncode, 0)
        copy = self.home / "kit-copy" / "skills"
        shutil.copytree(self.store_a, copy)
        res = self.link(copy)
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        for where, target in self.targets().items():
            self.assertEqual(os.path.realpath(os.path.dirname(target)), os.path.realpath(self.store_a), where)

    def test_a_link_to_an_unknown_place_is_never_touched(self):
        elsewhere = self.home / "someone-else" / "skill-end"
        elsewhere.mkdir(parents=True)
        mine = self.home / ".claude" / "skills" / "skill-end"
        mine.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(str(elsewhere), str(mine))
        res = self.link(self.store_a)
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertEqual(kit_io.read_link(mine), str(elsewhere))

    def test_an_unreadable_record_is_reported_and_nothing_is_relinked(self):
        store_b = self.move_a_to_b()
        (self.data / "linked-stores.json").write_text("{not json", encoding="utf-8")
        before = self.targets()
        res = self.link(store_b)
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertIn("linked-stores.json", res.stderr)
        self.assertEqual(self.targets(), before)


class Removal(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.custom = self.home / "custom" / "skills"
        (self.custom / "team-skill").mkdir(parents=True)
        (self.custom / "team-skill" / "SKILL.md").write_text(
            "---\nname: team-skill\ndescription: A team skill kept in a second store for the removal tests.\n---\n",
            encoding="utf-8",
        )
        for store in (KIT_ROOT / "skills", self.custom):
            self.assertEqual(self.run_py("skills_link.py", "--store", str(store)).returncode, 0)

    def linked(self, name: str) -> bool:
        return (self.home / ".claude" / "skills" / name).is_symlink()

    def test_removing_one_store_leaves_the_other(self):
        res = self.run_py("skills_link.py", "--store", str(self.custom), "--remove")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse(self.linked("team-skill"))
        self.assertTrue(self.linked("skill-end"))

    def test_install_remove_without_a_store_reaches_every_store_it_linked(self):
        res = self.run_install("--remove")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse(self.linked("team-skill"))
        self.assertFalse(self.linked("skill-end"))


class InstallCollisions(KitEnvCase):
    def test_install_fails_while_a_collision_remains_and_still_finishes(self):
        own = self.home / ".claude" / "skills" / "skill-end"
        own.mkdir(parents=True)
        (own / "SKILL.md").write_text(
            "---\nname: skill-end\ndescription: The user's own copy, which the installer must keep.\n---\n",
            encoding="utf-8",
        )
        res = self.run_install()
        self.assertEqual(res.returncode, EXIT_REFUSED, res.stdout + res.stderr)
        self.assertIn("Rebuilding", res.stdout)
        self.assertIn("skills_doctor:", res.stdout)
        self.assertIn("collision", res.stderr)
        self.assertFalse(own.is_symlink())
        shutil.rmtree(own)
        again = self.run_install()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertTrue(own.is_symlink())

    def test_a_dry_run_reports_collisions_without_failing(self):
        own = self.home / ".claude" / "skills" / "skill-end"
        own.mkdir(parents=True)
        res = subprocess.run([BASH, str(KIT_ROOT / "install.sh"), "--dry-run"], env=self.env,
                             capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("COLLISIONS", res.stdout)


if __name__ == "__main__":
    import unittest
    unittest.main()
