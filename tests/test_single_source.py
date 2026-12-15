"""One lock, one atomic write, one frontmatter reader (INV-08, T-34).

Four engine files used to carry their own copy of the file lock and of the atomic write, and two
their own frontmatter parser. A copy drifts: one of the writes never called fsync. These tests keep
every copy in engine/kit_io.py and pin what the shared versions do.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT

ENGINE = KIT_ROOT / "engine"
sys.path.insert(0, str(ENGINE))
import kit_io  # noqa: E402


def _engine_files_matching(pattern: str) -> list:
    rx = re.compile(pattern, re.M)
    return sorted(p.name for p in ENGINE.glob("*.py") if rx.search(p.read_text(encoding="utf-8")))


class OneCopy(unittest.TestCase):
    def test_the_file_lock_lives_in_io_only(self):
        self.assertEqual(_engine_files_matching(r"fcntl\.flock\("), ["kit_io.py"])
        self.assertEqual(_engine_files_matching(r"msvcrt\.locking\("), ["kit_io.py"])

    def test_reading_a_link_lives_in_io_only(self):
        self.assertEqual(_engine_files_matching(r"os\.readlink\("), ["kit_io.py"])

    def test_the_atomic_write_lives_in_io_only(self):
        self.assertEqual(_engine_files_matching(r"tempfile\.mkstemp\("), ["kit_io.py"])

    def test_the_frontmatter_reader_lives_in_io_only(self):
        self.assertEqual(_engine_files_matching(r"^FM_RE\s*="), ["kit_io.py"])
        self.assertEqual(_engine_files_matching(r'r"\^description:'), ["kit_io.py"])
        self.assertEqual(_engine_files_matching(r'r"\^name:'), ["kit_io.py"])


class AtomicWrite(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="skill-forge-io-")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def leftovers(self) -> list:
        return sorted(p.name for p in self.dir.iterdir() if p.name.startswith(".tmp-"))

    def test_it_replaces_the_file_and_leaves_no_temporary(self):
        target = self.dir / "sub" / "out.json"
        kit_io.atomic_write_text(target, "first\n")
        kit_io.atomic_write_text(target, "second\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "second\n")
        self.assertEqual(sorted(p.name for p in target.parent.iterdir()), ["out.json"])

    def test_a_failed_write_keeps_the_old_file_and_removes_the_temporary(self):
        target = self.dir / "out.json"
        target.write_text("kept\n", encoding="utf-8")
        with mock.patch.object(kit_io.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                kit_io.atomic_write_text(target, "lost\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "kept\n")
        self.assertEqual(self.leftovers(), [])

    def test_the_bytes_reach_the_disk_before_the_rename(self):
        target = self.dir / "out.json"
        calls = []
        real_fsync = os.fsync
        with mock.patch.object(kit_io.os, "fsync", side_effect=lambda fd: (calls.append(fd), real_fsync(fd))):
            kit_io.atomic_write_text(target, "durable\n")
        self.assertEqual(len(calls), 1)


@unittest.skipIf(sys.platform.startswith("win"), "the blocking probe below uses POSIX file locks")
class ExclusiveLock(unittest.TestCase):
    def test_a_second_process_waits_until_the_lock_is_released(self):
        with tempfile.TemporaryDirectory(prefix="skill-forge-lock-") as tmp:
            lock = Path(tmp) / "deep" / ".lock"
            marker = Path(tmp) / "marker"
            probe = (
                "import sys; sys.path.insert(0, %r); import kit_io, pathlib; "
                "lock = pathlib.Path(%r); marker = pathlib.Path(%r)\n"
                "with kit_io.exclusive_lock(lock):\n    marker.write_text('in')\n"
            ) % (str(ENGINE), str(lock), str(marker))
            with kit_io.exclusive_lock(lock):
                child = subprocess.Popen([sys.executable, "-c", probe])
                time.sleep(1.0)
                self.assertFalse(marker.exists(), "the second process entered a held lock")
            self.assertEqual(child.wait(timeout=20), 0)
            self.assertEqual(marker.read_text(), "in")

    @unittest.skipUnless(sys.platform == "win32", "only msvcrt gives up: LK_LOCK stops after ten 1 s retries")
    def test_on_windows_the_wait_outlasts_the_ten_second_retry_limit(self):
        with tempfile.TemporaryDirectory(prefix="skill-forge-lock-") as tmp:
            lock = Path(tmp) / ".lock"
            marker = Path(tmp) / "marker"
            probe = (
                "import sys; sys.path.insert(0, %r); import kit_io, pathlib; "
                "lock = pathlib.Path(%r); marker = pathlib.Path(%r)\n"
                "with kit_io.exclusive_lock(lock):\n    marker.write_text('in')\n"
            ) % (str(ENGINE), str(lock), str(marker))
            with kit_io.exclusive_lock(lock):
                child = subprocess.Popen([sys.executable, "-c", probe])
                time.sleep(12.0)
                self.assertFalse(marker.exists(), "the second process entered a held lock")
            self.assertEqual(child.wait(timeout=30), 0, "the waiting process gave up instead of waiting")
            self.assertEqual(marker.read_text(), "in")


class ReadLink(unittest.TestCase):
    """What os.readlink returns on Windows, simulated so every platform checks the conversion."""

    def target_of(self, raw: str) -> str:
        with mock.patch.object(kit_io.os, "readlink", return_value=raw):
            return kit_io.read_link(Path("link"))

    def test_an_extended_windows_path_loses_its_prefix(self):
        self.assertEqual(self.target_of("\\\\?\\D:\\kit\\skills\\skill-end"),
                         "D:\\kit\\skills\\skill-end")

    def test_an_extended_share_path_becomes_a_share_path(self):
        self.assertEqual(self.target_of("\\\\?\\UNC\\server\\kit\\skills"), "\\\\server\\kit\\skills")

    def test_a_posix_target_is_returned_as_is(self):
        self.assertEqual(self.target_of("/srv/kit/skills/skill-end"), "/srv/kit/skills/skill-end")


class Frontmatter(unittest.TestCase):
    def test_no_frontmatter_is_none(self):
        self.assertIsNone(kit_io.read_frontmatter("# Title\nBody.\n"))

    def test_name_and_a_folded_description(self):
        raw = ("---\nname: \"skill-end\"\ndescription: >-\n  Wraps up a session\n  # a comment\n"
               "  and captures what it taught.\nlicense: MIT\n---\nBody\n")
        self.assertEqual(kit_io.read_frontmatter(raw),
                         {"name": "skill-end", "description": "Wraps up a session and captures what it taught."})

    def test_a_missing_field_is_none_not_empty(self):
        self.assertEqual(kit_io.read_frontmatter("---\nname: x\n---\n"), {"name": "x", "description": None})
        self.assertEqual(kit_io.read_frontmatter("---\ndescription: d\n---\n"), {"name": None, "description": "d"})


if __name__ == "__main__":
    unittest.main()
