"""Only the requested project's managed block belongs to the installer."""
from __future__ import annotations

import os
import shutil
import stat

from kit_env import KIT_ROOT, KitEnvCase


class ProjectRules(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.project = self.home / "test project"
        self.project.mkdir()
        self.target = self.project / "AGENTS.md"
        self.source = KIT_ROOT / "rules" / "AGENTS.md"
        self.rules = self.source.read_text(encoding="utf-8").rstrip("\n")

    def apply(self, *flags, target=None, expected=0):
        result = self.run_py("project_rules.py", *flags, str(target or self.target))
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_new_file_is_reversible_and_dry_run_never_writes(self):
        self.apply("--dry-run")
        self.assertEqual(list(self.project.iterdir()), [])
        self.apply()
        content = self.target.read_text(encoding="utf-8")
        self.assertIn(self.rules, content)
        self.assertNotIn(str(KIT_ROOT), content)
        for flags in ((), ("--remove", "--dry-run")):
            self.apply(*flags)
            self.assertEqual(self.target.read_text(encoding="utf-8"), content)
        self.apply("--remove")
        self.apply("--remove")
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual(list(self.data.iterdir()), [])

    def test_round_trip_preserves_existing_bytes_and_permissions(self):
        self.target = self.project / "CLAUDE.md"
        for original in (b"", b"No final newline", b"# Team\r\n\r\nUTF-8 \xc3\xa9\r\n"):
            with self.subTest(original=original):
                self.target.write_bytes(original)
                if os.name == "posix":
                    self.target.chmod(0o640)
                mode = stat.S_IMODE(self.target.stat().st_mode)
                self.apply()
                added = self.target.read_bytes()
                self.assertTrue(added.startswith(original))
                self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), mode)
                if b"\r\n" in original:
                    self.assertNotIn(b"\n", added.replace(b"\r\n", b""))
                self.apply()
                self.assertEqual(self.target.read_bytes(), added)
                self.apply("--remove")
                self.assertEqual(self.target.read_bytes(), original)
                self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), mode)

    def test_local_edits_outside_the_managed_block_survive(self):
        self.apply()
        self.target.write_bytes(b"Before\n" + self.target.read_bytes() + b"After\n")
        self.apply()
        self.apply("--remove")
        self.assertEqual(self.target.read_bytes(), b"Before\nAfter\n")

    def test_new_kit_updates_only_a_pristine_managed_block(self):
        self.apply()
        self.target.write_bytes(b"Team\n" + self.target.read_bytes() + b"Office\n")
        kit = self.home / "new kit"
        (kit / "engine").mkdir(parents=True)
        (kit / "rules").mkdir()
        for name in ("project_rules.py", "kit_io.py", "exitcodes.py"):
            shutil.copyfile(KIT_ROOT / "engine" / name, kit / "engine" / name)
        (kit / "rules" / "AGENTS.md").write_text(self.rules + "\nNew rule.\n", encoding="utf-8")
        result = self.run_py(str(kit / "engine" / "project_rules.py"), str(self.target))
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.target.read_text(encoding="utf-8")
        self.assertEqual(text.count(self.rules), 1)
        self.assertIn("New rule.", text)
        self.apply("--remove")
        self.assertEqual(self.target.read_bytes(), b"Team\nOffice\n")

    def test_manual_copy_is_neither_duplicated_nor_removed(self):
        content = ("# Team\r\n" + self.rules.replace("\n", "\r\n")).encode()
        self.target.write_bytes(content)
        for flags in ((), ("--remove",)):
            self.apply(*flags)
            self.assertEqual(self.target.read_bytes(), content)

    def test_changed_truncated_and_ambiguous_blocks_are_refused(self):
        self.apply()
        installed = self.target.read_bytes()
        for broken in (installed.replace(b"--propose", b"--custom"),
                       installed + installed,
                       installed.split(b"<!-- skill-forge:end")[0]):
            self.target.write_bytes(broken)
            for flags in ((), ("--remove",)):
                self.apply(*flags, expected=2)
                self.assertEqual(self.target.read_bytes(), broken)

    def test_invalid_targets_are_never_modified(self):
        self.apply(target=self.source, expected=2)
        self.apply(target=self.project / "config.json", expected=2)
        self.apply(target=self.project / "missing" / "AGENTS.md", expected=1)
        self.assertEqual(list(self.project.iterdir()), [])
        self.target.mkdir()
        self.apply(expected=2)
        self.assertTrue(self.target.is_dir())

    def test_unreadable_text_is_not_replaced(self):
        self.target.write_bytes(b"\xff\xff")
        self.apply(expected=1)
        self.assertEqual(self.target.read_bytes(), b"\xff\xff")

    def test_broken_and_live_symlinks_are_refused(self):
        other = self.home / "other.md"
        self.target.symlink_to(other)
        self.apply(expected=2)
        self.assertFalse(other.exists())
        other.write_bytes(b"Keep me")
        self.apply(expected=2)
        self.apply("--remove", expected=2)
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(other.read_bytes(), b"Keep me")
