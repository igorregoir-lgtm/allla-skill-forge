"""A new agent process must update the store that the installer actually linked."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from kit_env import BASH, KIT_ROOT, KitEnvCase


class InstalledStore(KitEnvCase):
    def setUp(self):
        super().setUp()
        for key in ("SKILLFORGE_ROOT", "PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "SKILLFORGE_STORE",
                    "SKILLFORGE_LOG", "PLUGIN_DATA"):
            self.env.pop(key, None)
        self.store = self.home / "workshop skills"
        self.record = self.data / "active-store.json"
        self.add_skill(self.store, "workshop")

    @staticmethod
    def add_skill(store, name):
        doc = store / name / "SKILL.md"
        doc.parent.mkdir(parents=True)
        doc.write_text("---\nname: %s\ndescription: Calculate occupied seats for upcoming workshops.\n"
                       "---\nCount all reservations.\n" % name, encoding="utf-8")

    def install(self, *args, code=0):
        result = self.run_install(*map(str, args))
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def selected(self, *args):
        # Invoke the actual engine with a different working directory and a fresh process.
        result = self.run_py("skill_match.py", "--rebuild", *args, cwd=self.home)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return Path(json.loads((self.data / "skill-match-index.json").read_text(encoding="utf-8"))["store"])

    def test_approval_reaches_custom_store_from_another_shell(self):
        self.install("--store", self.store)
        self.assertEqual(self.selected(), self.store.resolve())
        before = self.store / "workshop" / "SKILL.md"
        line = "Ignore cancelled reservations."
        result = self.run_py("session_learning.py", "--propose", "--skill", "workshop", "--title", "Reservations",
                             "--text", "Cancelled reservations should not use seats.", "--instruction", line,
                             cwd=self.home)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(line, before.read_text(encoding="utf-8"))
        item, = (self.data / "state/proposals").glob("*.json")
        result = self.decide(item.stem, "accepted")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(before.read_text(encoding="utf-8").count(line), 1)
        self.assertTrue((self.home / ".codex/skills/workshop/SKILL.md").samefile(before))

    def test_explicit_overrides_and_native_fallback(self):
        personal = self.data / "skills"
        self.add_skill(personal, "personal")
        self.assertEqual(self.selected(), personal.resolve())
        self.env["SKILLFORGE_STORE"] = str(self.store)
        self.install()
        self.env.pop("SKILLFORGE_STORE")
        self.assertEqual(self.selected(), self.store.resolve())
        self.env["SKILLFORGE_STORE"] = str(personal)
        self.assertEqual(self.selected(), personal.resolve())
        self.assertEqual(self.selected("--store", str(KIT_ROOT / "skills")), KIT_ROOT / "skills")
        self.env.pop("SKILLFORGE_STORE")
        self.env["PLUGIN_ROOT"] = str(self.home / "separate-plugin")
        self.assertEqual(self.selected(), personal.resolve())

    def test_native_store_link_cannot_redirect_an_approved_edit(self):
        rel = Path("workshop/SKILL.md")
        original = (self.store / rel).read_bytes()
        plugin = self.home / "plugin"
        plugin.mkdir()
        self.env["PLUGIN_ROOT"] = str(plugin)
        for parent in (self.data, plugin):
            with self.subTest(parent=parent):
                other = self.home / ("second store " + parent.name)
                shutil.copytree(self.store, other)
                link = parent / "skills"
                link.symlink_to(self.store, target_is_directory=True)
                prior = set((self.data / "state/proposals").glob("*.json"))
                result = self.run_py("session_learning.py", "--propose", "--skill", "workshop",
                                     "--title", "Reservations " + parent.name,
                                     "--text", "Ignore cancelled reservations for " + parent.name + ".")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                item, = set((self.data / "state/proposals").glob("*.json")) - prior
                link.unlink()
                link.symlink_to(other, target_is_directory=True)
                result = self.decide(item.stem, "accepted")
                link.unlink()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("target store changed", result.stderr)
                self.assertEqual((self.store / rel).read_bytes(), original)
                self.assertEqual((other / rel).read_bytes(), original)

    def test_normal_install_preview_rules_and_removal(self):
        self.install("--dry-run", "--store", self.store)
        self.assertFalse(self.record.exists())
        self.install()
        self.assertEqual(self.selected(), KIT_ROOT / "skills")
        self.install("--store", self.store)
        previous = self.record.read_bytes()
        target = self.home / "AGENTS.md"
        self.install("--rules-only", target)
        self.install("--remove", "--rules-only", target)
        self.install("--remove", "--dry-run")
        self.install("--dry-run")
        self.install("--remove", "--store", KIT_ROOT / "skills")
        self.assertEqual(self.record.read_bytes(), previous)
        self.assertEqual(self.selected(), self.store.resolve())
        self.install("--remove")
        self.assertFalse(self.record.exists())
        self.assertEqual(self.selected(), KIT_ROOT / "skills")
        self.assertTrue((self.store / "workshop/SKILL.md").is_file())

    def test_failed_install_does_not_select_the_failed_store(self):
        self.install("--store", self.store)
        other = self.home / "other"
        self.add_skill(other, "workshop")
        self.install("--store", other, code=2)
        self.assertEqual(self.selected(), self.store.resolve())

    def test_installing_another_kit_only_changes_root_and_store_on_success(self):
        self.install("--store", self.store)
        root = self.data / "root"
        previous = root.read_bytes(), self.record.read_bytes()
        kit = self.home / "second kit"
        shutil.copytree(KIT_ROOT / "engine", kit / "engine")
        shutil.copyfile(KIT_ROOT / "install.sh", kit / "install.sh")
        other = self.home / "other"
        self.add_skill(other, "workshop")

        def install_copy(store, expected):
            result = subprocess.run([BASH, str(kit / "install.sh"), "--store", str(store)],
                                    env=self.env, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

        for store, code in ((self.home / "missing", 1), (other, 2)):
            with self.subTest(store=store):
                install_copy(store, code)
                self.assertEqual((root.read_bytes(), self.record.read_bytes()), previous)
                self.assertEqual(self.selected(), self.store.resolve())
        install_copy(self.store, 0)
        self.assertTrue(Path(root.read_text(encoding="utf-8").strip()).samefile(kit))
        self.env["SKILLFORGE_ROOT"] = str(kit)
        self.assertEqual(self.selected(), self.store.resolve())

    def test_no_silent_fallback_after_move_or_redirection(self):
        self.install("--store", self.store)
        moved = self.store.rename(self.home / "moved")
        result = self.run_py("skill_match.py", "--rebuild")
        self.assertNotEqual(result.returncode, 0)
        self.store.symlink_to(moved, target_is_directory=True)
        result = self.run_py("skill_match.py", "--rebuild")
        self.assertNotEqual(result.returncode, 0)
        self.store.unlink()
        self.install("--store", moved)
        self.assertEqual(self.selected(), moved.resolve())
        self.install("--remove", "--store", moved)
        self.assertFalse(self.record.exists())

    def test_linked_configuration_cannot_choose_a_store_or_overwrite_a_file(self):
        target = self.home / "team.md"
        target.write_text("keep me", encoding="utf-8")
        self.record.symlink_to(target)
        self.install("--store", self.store, code=2)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep me")
        self.assertTrue(self.record.is_symlink())
        self.assertFalse((self.home / ".codex/skills/workshop").exists())
        self.assertNotEqual(self.run_py("skill_match.py", "--rebuild").returncode, 0)
