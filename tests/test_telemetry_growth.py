"""Telemetry files are read from the tail on each prompt and rotate past a size limit (RF-31)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, MACHINE_PREFIXES, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import paths  # noqa: E402
import session_learning  # noqa: E402


def _line(**fields) -> str:
    return json.dumps(fields) + "\n"


class InProcess(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="skill-forge-growth-")
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        self.state.mkdir()
        # Nothing of the machine, and a data folder of its own: a prompt rebuilds the router index
        # there, which used to land in the real ~/.skillforge.
        env = {k: v for k, v in os.environ.items() if not k.startswith(MACHINE_PREFIXES)}
        env.update(SKILLFORGE_STATE=str(self.state), SKILLFORGE_DATA=str(Path(tmp.name) / "data"))
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)


class TailReads(InProcess):
    def write_used(self, head: str, filler_lines: int, tail: str = "") -> None:
        filler = _line(session="other", skill="filler-skill", pad="x" * 200) * filler_lines
        (self.state / "skills-used.jsonl").write_text(head + filler + tail, encoding="utf-8")

    def test_a_record_older_than_the_tail_window_is_not_read_on_a_prompt(self):
        self.write_used(_line(session="s-1", skill="old-skill"), filler_lines=2000)
        self.assertGreater((self.state / "skills-used.jsonl").stat().st_size, session_learning.TAIL_BYTES)
        self.assertIsNone(session_learning._recent_skill_for_session("s-1"))

    def test_the_latest_record_of_the_session_is_found_in_the_tail(self):
        self.write_used(_line(session="s-1", skill="old-skill"), 2000, _line(session="s-1", skill="new-skill"))
        self.assertEqual(session_learning._recent_skill_for_session("s-1"), "new-skill")

    def test_the_tail_continues_into_the_rotated_file(self):
        (self.state / "skills-used.jsonl.1").write_text(_line(session="s-1", skill="before-rotation"), encoding="utf-8")
        (self.state / "skills-used.jsonl").write_text(_line(session="s-2", skill="other"), encoding="utf-8")
        self.assertEqual(session_learning._recent_skill_for_session("s-1"), "before-rotation")

    def test_a_repeated_prompt_is_recognised_from_the_tail(self):
        filler = _line(session="x", prompt_sha="f" * 16, pad="y" * 200) * 2000
        (self.state / "prompts.jsonl").write_text(filler + _line(session="s-1", prompt_sha="a" * 16), encoding="utf-8")
        self.assertTrue(session_learning._already_recorded_prompt("s-1", "a" * 16))
        self.assertFalse(session_learning._already_recorded_prompt("s-1", "b" * 16))


class NoWholeReadOnAPrompt(InProcess):
    def test_a_prompt_never_reads_a_whole_telemetry_file(self):
        os.environ["SKILLFORGE_STORE"] = str(KIT_ROOT / "skills")
        (self.state / "skills-used.jsonl").write_text(_line(session="s-1", skill="skill-end"), encoding="utf-8")
        (self.state / "prompts.jsonl").write_text(_line(session="s-1", prompt_sha="0" * 16), encoding="utf-8")
        whole_read = AssertionError("a hook read a whole telemetry file")
        with mock.patch.object(session_learning, "_read_jsonl", side_effect=whole_read):
            notices = session_learning._handle_prompt("s-1", "errado, that failed instead of working", "claude-code")
        self.assertTrue(any("Correction detected" in n for n in notices), notices)


class Rotation(InProcess):
    def test_a_file_past_the_limit_rotates_and_keeps_only_the_set_generations(self):
        with mock.patch.object(session_learning, "TELEMETRY_ROTATE_BYTES", 2048):
            for i in range(200):
                session_learning._append_jsonl("skills-used.jsonl", {"n": i, "skill": "s", "pad": "z" * 40})
        names = sorted(p.name for p in self.state.iterdir() if p.name.startswith("skills-used"))
        expected = ["skills-used.jsonl"] + ["skills-used.jsonl.%d" % i for i in range(1, paths.ROTATED_GENERATIONS + 1)]
        self.assertEqual(names, sorted(expected))
        for p in self.state.glob("skills-used.jsonl*"):
            self.assertLessEqual(p.stat().st_size, 2048, p.name)
        kept = [json.loads(ln)["n"] for f in paths.telemetry_files("skills-used.jsonl")
                for ln in f.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(kept, list(range(kept[0], 200)), "the kept records must be the newest, in order")

    def test_telemetry_files_lists_oldest_first(self):
        for name in ("skills-used.jsonl.2", "skills-used.jsonl", "skills-used.jsonl.1"):
            (self.state / name).write_text("", encoding="utf-8")
        self.assertEqual(
            [p.name for p in paths.telemetry_files("skills-used.jsonl")],
            ["skills-used.jsonl.2", "skills-used.jsonl.1", "skills-used.jsonl"],
        )


class RotatedUsage(KitEnvCase):
    def test_stocktake_and_evidence_count_uses_kept_in_a_rotated_file(self):
        state = self.data / "state"
        state.mkdir(parents=True)
        ts = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        # Two sessions, one in each file: one use per session, and both files are read.
        (state / "skills-used.jsonl.1").write_text(_line(ts=ts, session="r-1", skill="skill-end"), encoding="utf-8")
        (state / "skills-used.jsonl").write_text(_line(ts=ts, session="r-2", skill="skill-end"), encoding="utf-8")
        scan = self.run_py("stocktake.py", "scan", "--json")
        self.assertEqual(scan.returncode, 0, scan.stderr)
        row = next(s for s in json.loads(scan.stdout) if s["name"] == "skill-end")
        self.assertEqual((row["use_7d"], row["use_30d"]), (2, 2))
        evidence = json.loads(self.run_py("session_learning.py", "--evidence").stdout)
        self.assertEqual(evidence["skills_used"].get("skill-end"), 2)


if __name__ == "__main__":
    unittest.main()
