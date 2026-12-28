"""tools/mutants.py judges mutants side by side. Splitting the work must not change a verdict."""
from __future__ import annotations

import io
import sys
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT

sys.path.insert(0, str(KIT_ROOT / "tools"))
import mutants  # noqa: E402

TARGET = "engine/exitcodes.py"
TEXT = (KIT_ROOT / TARGET).read_text(encoding="utf-8")
LINE = next(line for line in TEXT.splitlines() if TEXT.count(line) == 1 and "=" in line)


def mutant(name, old=LINE):
    return mutants.Mutant(name, "breaks " + name, TARGET, old, "BROKEN = '%s'" % name, ["test_%s" % name])


class SideBySide(unittest.TestCase):
    def run_tool(self, planted, *argv, alive=(), red=()):
        """The verdict of each test comes from what is planted in the copy it receives."""
        self.seen, lock = [], threading.Lock()

        def passes(kit, tests, run, label):
            text = (Path(kit) / TARGET).read_text(encoding="utf-8")
            broken = [m.id for m in planted if "'%s'" % m.id in text]
            with lock:
                self.seen.append((str(kit), tuple(tests), tuple(broken)))
            return broken[0] in alive if broken else not set(tests) & {"test_%s" % r for r in red}

        out = io.StringIO()
        with mock.patch.object(mutants, "MUTANTS", planted), mock.patch.object(mutants, "_passes", passes), \
                redirect_stdout(out), redirect_stderr(out):
            code = mutants.main(list(argv))
        return code, out.getvalue()

    def test_every_mutant_is_judged_once_alone_in_its_copy(self):
        planted = [mutant("A%d" % n) for n in range(9)]
        for jobs in ("1", "3", "20"):
            with self.subTest(jobs=jobs):
                code, text = self.run_tool(planted, "--jobs", jobs)
                self.assertEqual(code, 0, text)
                self.assertIn("killed 9 of 9; survived: none; not applied: none", text)
                judged = [(tests, broken) for _, tests, broken in self.seen if broken]
                self.assertEqual(sorted(judged), sorted((("test_%s" % m.id,), (m.id,)) for m in planted))
        self.assertEqual((KIT_ROOT / TARGET).read_text(encoding="utf-8"), TEXT)

    def test_a_survivor_or_a_mutant_that_does_not_apply_is_found_in_any_worker(self):
        planted = [mutant("A%d" % n) for n in range(5)] + [mutant("B1", old="not in the file")]
        code, text = self.run_tool(planted, "--jobs", "3", alive=("A1", "A4"))
        self.assertEqual(code, 2)
        self.assertIn("killed 3 of 6; survived: A1, A4; not applied: B1", text)
        self.assertEqual(self.run_tool(planted, "--jobs", "3")[0], 1)

    def test_a_red_baseline_in_one_worker_decides_nothing(self):
        planted = [mutant("A%d" % n) for n in range(4)]
        code, text = self.run_tool(planted, "--jobs", "2", red=("A3",))
        self.assertEqual(code, 1)
        self.assertIn("baseline: RED", text)
        self.assertNotIn("killed 4 of 4", text)


if __name__ == "__main__":
    unittest.main()
