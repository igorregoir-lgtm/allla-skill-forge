"""A test that reads a file while another process replaces it has to survive the swap.

os.replace gives a reader the old file or the new one, never half of one. On Windows there is a
third answer: opening the file at the very instant of the swap is refused with PermissionError.
A test that polls a proposal while the background worker rewrites it met that answer on CI
(2026-12-19, `main` at 5e5eae8) and failed on a kit that was working.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kit_env import read_json_while_replaced


class ReplacedReads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="skill-forge-test-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "proposal.json"
        self.path.write_text('{"applied": true}\n', encoding="utf-8")
        self.calls = []

    def reading(self, refusals: int, error: type = PermissionError):
        """Path.read_text, refused the first `refusals` times the way Windows refuses during a swap."""
        real = Path.read_text

        def read_text(path, *args, **kwargs):
            self.calls.append(path)
            if len(self.calls) <= refusals:
                raise error(13, "Permission denied", str(path))
            return real(path, *args, **kwargs)

        return mock.patch.object(Path, "read_text", read_text)

    def test_a_read_refused_while_the_file_is_swapped_is_tried_again(self):
        with self.reading(refusals=2):
            try:
                seen = read_json_while_replaced(self.path, pause=0)
            except PermissionError:
                self.fail("the read gave up at the first refusal")
        self.assertEqual((seen, len(self.calls)), ({"applied": True}, 3))

    def test_a_read_that_stays_refused_is_an_error_after_a_bounded_number_of_tries(self):
        with self.reading(refusals=50):
            with self.assertRaises(PermissionError):
                read_json_while_replaced(self.path, attempts=3, pause=0)
        self.assertEqual(len(self.calls), 3)

    def test_nothing_but_the_refusal_of_a_swap_is_tried_again(self):
        for error in (FileNotFoundError, IsADirectoryError):
            with self.subTest(error.__name__):
                self.calls.clear()
                with self.reading(refusals=50, error=error):
                    with self.assertRaises(error):
                        read_json_while_replaced(self.path, attempts=3, pause=0)
                self.assertEqual(len(self.calls), 1, "an error that does not pass on its own was waited for")
        self.path.write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            read_json_while_replaced(self.path, pause=0)


if __name__ == "__main__":
    unittest.main()
