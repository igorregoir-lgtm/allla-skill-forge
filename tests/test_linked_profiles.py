"""A review window can have a different home from the installer."""
import json
import ntpath
import os
import subprocess
import sys
import unittest
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import skills_link


class InstalledProfiles(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.other = self.home.parent / "Other profile"
        self.hermes = self.home / ".hermes/skills/skill-forge"
        self.other_target = self.other / ".hermes/skills/skill-forge"
        self.other_target.mkdir(parents=True)
        self.record = self.data / "linked-stores.json"
        self.store = Path(self.env["SKILLFORGE_STORE"]).resolve()
        self.env.pop("HERMES_HOME", None)

    def install(self):
        result = self.run_py("skills_link.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def destinations(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            return {label: path for path, label in skills_link.linked_destinations(self.store)}

    def change_home(self):
        self.env.update(HOME=str(self.other), USERPROFILE=str(self.other))

    def test_existing_wrong_home_is_ignored_even_if_it_has_a_hermes_folder(self):
        self.install()
        before = self.destinations()
        self.change_home()
        self.assertEqual(self.destinations(), before)
        self.assertEqual(list(self.other_target.iterdir()), [])

    def test_profile_change_alone_does_not_redirect_the_installation(self):
        self.install()
        self.env["HERMES_HOME"] = str(self.other / ".hermes")
        self.assertEqual(self.destinations()["Hermes"], self.hermes.resolve())
        self.assertFalse(any(self.other_target.iterdir()))

    def test_windows_profile_and_case_insensitive_suffix_on_any_host(self):
        with mock.patch.dict(os.environ, USERPROFILE=r"C:\People\Another", HOME=r"C:\People\First"):
            other = PureWindowsPath(ntpath.expanduser(r"~\.hermes\skills\skill-forge"))
        self.assertEqual(other.parts[2], "Another")
        target = PureWindowsPath(r"C:\People\First\.hermes\Skills\Skill-Forge")
        pin = {"path": str(target), "directory": [5, 10], "store": [5, 11]}
        with mock.patch.object(skills_link, "Path", PureWindowsPath), \
                mock.patch.dict(skills_link.paths.TOOL_SKILL_DIRS, Hermes=PureWindowsPath("skills/skill-forge")), \
                mock.patch.object(skills_link, "_directory", side_effect=[[5, 10], [5, 11]]), \
                mock.patch.object(skills_link, "_live_link", return_value=True):
            self.assertEqual(skills_link._verified_folder("Hermes", other, r"C:\skills", pin), target)

    def test_windows_reparse_flag_on_an_ancestor_prevents_recovery_on_any_host(self):
        self.install()
        lookup = Path.lstat
        parent = self.hermes.resolve().parent

        def junction(path):
            info = lookup(path)
            if path == parent:
                return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
            return info

        with mock.patch.object(Path, "lstat", junction), self.assertRaisesRegex(ValueError, "Hermes"):
            self.destinations()

    def test_explicit_profile_and_removal_from_another_home(self):
        profile = self.home.parent / "Work Hermes"
        profile.mkdir()
        self.env["HERMES_HOME"] = str(profile)
        self.install()
        link = profile / "skills/skill-forge/skill-match"
        self.assertTrue(link.is_symlink())
        self.assertFalse(self.hermes.exists())
        self.change_home()
        self.env["HERMES_HOME"] = str(self.other / ".hermes")
        self.assertEqual(self.destinations()["Hermes"], link.parent.resolve())
        self.assertEqual(self.run_py("skills_link.py", "--remove").returncode, 0)
        self.assertFalse(link.is_symlink())
        self.assertEqual(list(self.other_target.iterdir()), [])

    def test_substitution_by_another_physical_directory_is_not_recovery(self):
        self.install()
        self.hermes.rename(self.hermes.with_name("saved"))
        self.hermes.mkdir()
        (self.hermes / "skill-end").symlink_to(self.store / "skill-end", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Hermes"):
            self.destinations()

    def test_reinstall_without_detected_tools_preserves_installed_folders(self):
        self.install()
        before = self.destinations()
        self.change_home()
        self.other_target.rmdir()
        self.other_target.parent.rmdir()
        self.other_target.parent.parent.rmdir()
        self.install()
        self.assertEqual(self.destinations(), before)
        self.assertEqual(self.run_py("skills_link.py", "--remove").returncode, 0)
        self.assertFalse((self.hermes / "skill-match").is_symlink())

    def test_remove_all_can_clean_broken_links_to_a_moved_store(self):
        custom = self.home / "custom"
        (custom / "example").mkdir(parents=True)
        (custom / "example/SKILL.md").write_text("Owned skill", encoding="utf-8")
        self.assertEqual(self.run_py("skills_link.py", "--store", str(custom)).returncode, 0)
        custom.rename(self.home / "moved")
        self.change_home()
        self.assertEqual(self.run_py("skills_link.py", "--remove", "--all").returncode, 0)
        self.assertFalse((self.hermes / "example").is_symlink())

    def test_inconsistent_registry_cannot_silently_skip_sync(self):
        self.install()
        data = json.loads(self.record.read_text(encoding="utf-8"))
        data["stores"] = []
        self.record.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "linked-stores"):
            self.destinations()

    def test_an_invalid_window_setting_is_never_used_as_a_path(self):
        self.install()
        self.change_home()
        self.env["HERMES_HOME"] = "relative/profile"
        self.assertEqual(self.destinations()["Hermes"], self.hermes.resolve())

    def test_legacy_removal_refuses_redirected_parent_and_keeps_the_record(self):
        self.install()
        old = json.loads(self.record.read_text(encoding="utf-8"))
        self.record.write_text(json.dumps({k: old[k] for k in ("stores", "targets")}), encoding="utf-8")
        before = self.record.read_bytes()
        parent = self.hermes.parent
        moved = parent.rename(parent.with_name("original"))
        parent.symlink_to(moved, target_is_directory=True)
        self.assertNotEqual(self.run_py("skills_link.py", "--remove").returncode, 0)
        self.assertTrue((moved / "skill-forge/skill-match").is_symlink())
        self.assertEqual(self.record.read_bytes(), before)

    def test_label_only_migration_needs_a_live_link_then_records_the_installation(self):
        self.install()
        old = json.loads(self.record.read_text(encoding="utf-8"))
        self.record.write_text(json.dumps({k: old[k] for k in ("stores", "targets")}), encoding="utf-8")
        self.assertEqual(self.destinations()["Hermes"], self.hermes.resolve())
        original = self.env.copy()
        self.change_home()
        with self.assertRaises(ValueError):
            self.destinations()
        self.env = original
        self.install()
        self.change_home()
        self.assertEqual(self.destinations()["Hermes"], self.hermes.resolve())

    def test_parent_redirection_is_refused_even_if_the_link_points_to_the_right_store(self):
        self.install()
        parent = self.hermes.parent
        moved = parent.with_name("original")
        parent.rename(moved)
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(parent), str(moved)],
                           capture_output=True, check=True)
        else:
            parent.symlink_to(moved, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Hermes"):
            self.destinations()

    @unittest.skipUnless(os.name == "nt", "Windows reads USERPROFILE independently of HOME")
    def test_windows_userprofile_only(self):
        self.install()
        self.env["USERPROFILE"] = str(self.other)
        self.assertEqual(self.destinations()["Hermes"], self.hermes.resolve())
