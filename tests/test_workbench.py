"""Disposable test workspaces. No desktop API is invoked."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import workbench as wb


class Workbench(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.src = self.base / "original"
        self.src.mkdir()
        self.log = self.base / "results"
        self.pool = self.base / "private"

    def run_case(self):
        return wb.workspace("test", evidence=self.log, pool=self.pool)

    def test_scoped_flags_and_clean_exit(self):
        before = os.environ.copy()
        with self.run_case() as run:
            env = wb.environment()
            self.assertEqual(env["SKILLFORGE_REHEARSAL"], "1")
            self.assertEqual(env["SKILLFORGE_PAINEL"], "off")
            self.assertEqual(env["SKILLFORGE_NOTICE"], "off")
            self.assertTrue(run.root.is_dir())
            run.record(result="OK")
        self.assertEqual(os.environ.copy(), before)
        self.assertFalse(run.root.exists())
        self.assertIn("OK", run.log.read_text())

    def test_interrupted_and_failed(self):
        for error in (KeyboardInterrupt, RuntimeError):
            with self.assertRaises(error):
                with self.run_case() as run:
                    (run.root / "partial").write_text("temporary")
                    run.record(result="partial")
                    raise error()
            self.assertFalse(run.root.exists())
            self.assertIn("partial", run.log.read_text())
            self.assertIn(error.__name__, run.log.read_text())

    def test_omit_unused_and_protect_only_exact_matches(self):
        panel = self.src / "painel_propostas.py"
        legacy = b'import os, subprocess\nsubprocess.Popen(["/usr/bin/osascript", "-l"])\n'
        panel.write_bytes(legacy)
        (self.src / "keep").write_text("ok")
        with self.run_case() as run, patch.dict(wb.LEGACY, {wb.digest(legacy): panel.name}):
            run.copy(self.src, run.root / "without")
            self.assertFalse((run.root / "without" / panel.name).exists())
            self.assertEqual((run.root / "without/keep").read_text(), "ok")
            run.copy(self.src, run.root / "with", panels=True)
            self.assertNotIn(b'osascript', (run.root / "with" / panel.name).read_bytes())
            self.assertEqual(panel.read_bytes(), legacy)
            panel.write_bytes(legacy + b"# custom")
            run.copy(self.src, run.root / "custom", panels=True)
            self.assertEqual((run.root / "custom" / panel.name).read_bytes(), panel.read_bytes())

    def test_unknown_and_active_directories_survive(self):
        with self.run_case() as first:
            unrelated = self.pool / "run-unknown"
            unrelated.mkdir()
            with self.run_case():
                self.assertTrue(first.root.is_dir())
                self.assertTrue(unrelated.is_dir())
            with self.assertRaises(ValueError):
                first.copy(self.src, self.base / "outside")

    @unittest.skipUnless(os.name == "posix", "POSIX locks")
    def test_abandoned_tree_is_cleaned_on_next_run(self):
        code = ("import workbench as w, os, sys; from pathlib import Path; "
                "c=w.workspace('lost',evidence=Path(sys.argv[1]),pool=Path(sys.argv[2])); "
                "r=c.__enter__();print(r.root,flush=True);os._exit(7)")
        result = subprocess.run([sys.executable, "-B", "-c", code, str(self.log), str(self.pool)],
                                cwd=TOOLS, capture_output=True, text=True)
        self.assertEqual(result.returncode, 7, result.stderr)
        path = Path(result.stdout.strip())
        self.assertTrue(path.exists())
        with self.run_case():
            self.assertFalse(path.exists())

    def test_failed_command_keeps_output_and_does_not_modify_source(self):
        (self.src / "mac_notice.py").write_text("raise AssertionError")
        code = ("from pathlib import Path; import os,sys; "
                "assert not Path('mac_notice.py').exists(); "
                "assert os.environ['SKILLFORGE_NOTICE']=='off'; "
                "(Path(os.environ['SKILLFORGE_BENCH_EVIDENCE']) / 'report').write_text('kept'); "
                "Path('scratch').touch(); print('partial result'); sys.exit(17)")
        home = self.base / "home"
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                   TMPDIR=str(self.base), SKILLFORGE_NOTICE="on")
        result = subprocess.run([sys.executable, "-B", str(TOOLS / "workbench.py"),
                                 str(self.src), "--", sys.executable, "-c", code],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertEqual(result.stdout.strip(), "partial result")
        self.assertFalse((self.src / "scratch").exists())
        self.assertFalse(list(self.base.glob("sf-work-*/run-*")))
        log, = home.rglob("run.jsonl")
        self.assertEqual((log.parent / "report").read_text(), "kept")
        self.assertIn("partial result", log.read_text())
        self.assertIn('"code": 17', log.read_text())

    @unittest.skipUnless(os.name == "posix", "POSIX links")
    def test_links_cannot_redirect_cleanup_or_copy(self):
        self.pool.mkdir(mode=0o700)
        (self.pool / "run-alias").symlink_to(self.src)
        (self.src / "keep").write_text("in use")
        (self.src / "link").symlink_to(self.src / "keep")
        with self.run_case() as run:
            run.copy(self.src, run.root / "copy")
            self.assertFalse((run.root / "copy/link").exists())
        self.assertEqual((self.src / "keep").read_text(), "in use")
