"""Review an isolated store. No real dialogs, skills or agent processes."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase, read_json_while_replaced

sys.path.insert(0, str(KIT_ROOT / "engine"))
import kit_io
import review_window
import session_learning as engine

PERSON = "Ana Souza"
REASON = "Avoid counting the same order twice."
FIRST = "Check each confirmed order number once."
SECOND = "Recheck the total after a retry."
BODY = "---\nname: orders\ndescription: Count confirmed orders before exporting a report.\n---\n# Orders\n"


class Sequence(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "Store with spaces"
        self.skill = self.store / "orders" / "SKILL.md"
        self.skill.parent.mkdir(parents=True)
        self.skill.write_bytes(BODY.encode())
        self.log = self.data / "SKILL-LOG.md"
        self.env.update(SKILLFORGE_STORE=str(self.store), SKILLFORGE_LOG=str(self.log))
        self.state = self.data / "state"
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def propose(self, line=FIRST, *extra):
        out = self.run_py("session_learning.py", "--propose", "--skill", "orders", "--title", "Orders",
                          "--text", line, *extra)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.split("proposal saved: ")[1].split()[0]

    def read(self, slug):
        # The detached worker may be rewriting this file at the same instant.
        return read_json_while_replaced(self.state / "proposals" / (slug + ".json"))

    def review(self, replies, *ids):
        with mock.patch.object(engine, "_ask_review", side_effect=replies) as ask, \
                mock.patch.object(engine, "_launch_worker") as launch:
            result = engine.main(["--review", *ids, "--language", "pt-BR"])
        return result, ask.call_count, launch.call_count

    def test_review_and_resume_in_vote_order_once(self):
        b, a = self.propose(SECOND), self.propose()
        c, d = self.propose("Rejected instruction."), self.propose("Deferred instruction.")
        vote = ("accepted", PERSON, REASON)
        result, shown, starts = self.review([vote, vote, ("rejected", PERSON, REASON), None], a, b, c, d)
        self.assertEqual((result, shown), (0, 4))
        self.assertGreater(starts, 0)
        self.assertEqual(self.skill.read_bytes(), BODY.encode())
        self.assertEqual([self.read(s)["status"] for s in (a, b, c, d)], ["accepted", "accepted", "rejected", "pending"])
        self.assertEqual(self.read(a)["application"]["state"], "queued")
        self.assertEqual(engine.main(["--resume"]), 0)
        self.assertEqual(engine.main(["--resume"]), 0)
        self.assertEqual(self.skill.read_bytes(), (BODY + "\n" + FIRST + "\n\n" + SECOND + "\n").encode())
        self.assertEqual(self.log.read_text(encoding="utf-8").count("| Validated "), 2)
        self.assertTrue(self.read(b)["application"]["checks"])
        self.assertEqual(engine.verify_chain()[0], [])

    def test_failure_does_not_stop_next_or_auto_retry(self):
        a, b = self.propose(FIRST, "--must-contain", "absent"), self.propose(SECOND)
        self.review([("accepted", PERSON, REASON)] * 2, a, b)
        self.assertNotEqual(engine.main(["--resume"]), 0)
        self.assertIn("error", self.read(a)["application"])
        self.assertTrue(self.read(b)["applied"])
        self.assertNotIn(FIRST, self.skill.read_text(encoding="utf-8"))
        self.assertEqual(engine.main(["--resume"]), 0)
        self.assertEqual(sum(h["event"] == "application_failed" for h in self.read(a)["history"]), 1)
        self.assertEqual(engine.verify_chain()[0], [])

    def test_retry_second_append_uses_first_verified_result(self):
        a, b = self.propose(), self.propose(SECOND)
        script = self.home / "functional.py"
        script.write_text("from pathlib import Path\nimport sys\n"
                          "sys.exit(int(%r in Path(sys.argv[1]).read_text()))\n" % SECOND, encoding="utf-8")
        register = ["--register-test", str(script), "--skill", "orders"]
        self.assertEqual(engine.main(register), 0)
        self.review([("accepted", PERSON, REASON)] * 2, a, b)
        self.assertNotEqual(engine.main(["--resume"]), 0)
        self.assertTrue(self.read(a)["applied"])
        self.assertEqual(self.read(b)["application"]["functional"]["status"], "failed")
        self.assertNotEqual(engine.main(["--retry", b]), 0)
        self.assertEqual(self.read(b)["application"]["functional"]["status"], "failed")
        script.write_text("raise SystemExit(0)\n", encoding="utf-8")
        self.assertEqual(engine.main(register), 0)
        self.assertEqual(engine.main(["--retry", b]), 0)
        self.assertEqual(self.read(b)["application"]["batch"], self.read(a)["application"]["batch"])
        self.assertEqual(self.skill.read_bytes(), (BODY + "\n" + FIRST + "\n\n" + SECOND + "\n").encode())
        self.assertEqual(engine.verify_chain()[0], [])

    def test_delayed_job_defers_next_edit_and_cannot_change_its_own_base(self):
        a, b = self.propose(), self.propose(SECOND)
        script = self.home / "temporary.py"
        script.write_text("from pathlib import Path\nimport sys\n"
                          "sys.exit(75 if %r in Path(sys.argv[1]).read_text() else 0)\n" % FIRST, encoding="utf-8")
        self.assertEqual(engine.main(["--register-test", str(script), "--skill", "orders"]), 0)
        self.review([("accepted", PERSON, REASON)] * 2, a, b)
        wakeups = []
        self.assertEqual(engine._drain_once(None, wakeups), 0)
        self.assertFalse(self.read(b)["applied"])
        self.assertEqual(self.read(b)["application"]["state"], "queued")
        self.assertEqual(self.read(a)["application"]["retry"]["number"], 1)
        changed = BODY.encode() + b"Unrelated local change.\n"
        self.skill.write_bytes(changed)
        with mock.patch.object(engine, "_retry_now", return_value=wakeups[0]):
            self.assertEqual(engine.main(["--resume"]), 2)
        self.assertIn("changed", self.read(a)["application"]["error"])
        self.assertFalse(self.read(b)["applied"])
        self.assertEqual(self.skill.read_bytes(), changed)
        self.assertEqual(engine.verify_chain()[0], [])

    def test_default_review_uses_creation_order_instead_of_filename_order(self):
        ids = [self.propose(line) for line in (FIRST, SECOND, "A third condition.")]
        seen = []
        self.review(lambda prop, *_: seen.append(prop["slug"]))
        self.assertEqual(seen, ids)

    def test_changed_target_or_withdrawn_acceptance_never_writes(self):
        a, b = self.propose(), self.propose(SECOND)
        self.review([("accepted", PERSON, REASON)] * 2)
        self.assertEqual(self.decide(a, "rejected").returncode, 0)
        self.skill.write_bytes(BODY.encode() + b"External edit")
        self.assertNotEqual(engine.main(["--resume"]), 0)
        self.assertIn("changed", self.read(b)["application"]["error"])
        self.assertEqual(self.read(a)["status"], "rejected")
        self.assertFalse(self.log.exists())
        self.assertEqual(engine.verify_chain()[0], [])

    def test_a_read_refused_while_the_worker_swaps_the_file_is_tried_again(self):
        # What Windows answers when a file is opened at the instant os.replace swaps it. The
        # test below polls a proposal while the worker rewrites it, and met this on CI.
        slug = self.propose()
        target = self.state / "proposals" / (slug + ".json")
        real, refusals = Path.read_text, [PermissionError(13, "Permission denied", str(target))]

        def swapping(path, *args, **kwargs):
            if path == target and refusals:
                raise refusals.pop()
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", swapping):
            try:
                seen = self.read(slug)
            except PermissionError:
                self.fail("one refused read of a file being swapped ended the test")
        self.assertEqual((seen["status"], refusals), ("pending", []))

    def test_worker_outlives_review_and_does_not_block_next_decision(self):
        a, b = self.propose(), self.propose(SECOND)
        ready = self.home / "ready"
        # Only the UI is replaced. Wait for the detached worker to reach the real write lock.
        probe = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import session_learning as app
def ask(*args, **kwargs):
    ready = Path.home() / "ready"
    if not ready.exists():
        ready.touch()
    else:
        deadline = time.monotonic() + 12
        # A proposal the worker is rewriting at this instant can be missing from one scan on Windows.
        while (app._find_single_proposal(sys.argv[2]) or {}).get("application", {}).get("state") != "running":
            if time.monotonic() > deadline:
                raise RuntimeError("first approval did not start")
            time.sleep(.03)
    return "accepted", "Ana Souza", "Check the confirmed orders."
app._ask_review = ask
raise SystemExit(app.main(["--review", *sys.argv[2:]]))
"""
        with kit_io.exclusive_lock(self.log.with_name(self.log.name + ".lock")):
            # A detached worker inherits cwd and can still be exiting after the final
            # receipt. Windows locks its cwd. Keep all writes in the disposable HOME.
            run = subprocess.run([sys.executable, "-c", probe, str(KIT_ROOT / "engine"), a, b], cwd=KIT_ROOT,
                                 env=self.env, capture_output=True, text=True, timeout=20)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(ready.exists())
            self.assertEqual(self.read(a)["application"]["state"], "running")
            self.assertEqual(self.read(b)["application"]["state"], "queued")
            self.assertFalse(self.log.exists())
        deadline = time.monotonic() + 25
        while not self.read(b)["applied"] and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(self.read(b)["applied"], self.read(b).get("application"))
        self.assertEqual(self.log.read_text(encoding="utf-8").count("| Validated "), 2)
        self.assertEqual(engine.verify_chain()[0], [])

    def test_launch_failure_does_not_lose_a_vote_or_skip_a_card(self):
        a, b = self.propose(), self.propose(SECOND)
        with mock.patch.object(engine, "_launch_worker", side_effect=OSError("no process")), \
                mock.patch.object(engine, "_ask_review", side_effect=[("accepted", PERSON, REASON), None]):
            self.assertNotEqual(engine.main(["--review", a, b]), 0)
        result = self.run_py("session_learning.py", "--pending", "--json")
        items = {p["slug"]: p for p in json.loads(result.stdout)["items"]}
        self.assertEqual(items[b]["status"], "pending")
        self.assertEqual(items[a]["background"], "queued")
        self.assertEqual(self.run_py("session_learning.py", "--retry", a).returncode, 2)
        self.assertEqual(engine.main(["--resume"]), 0)
        self.assertTrue(self.read(a)["applied"])

    def test_resume_after_interruption_leaves_unrelated_approvals_alone(self):
        a, b = self.propose(), self.propose(SECOND, "--suggestion-only")
        self.review([("accepted", PERSON, REASON)] * 2)
        with mock.patch.object(engine.auto_apply, "apply", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            engine.main(["--resume"])
        self.assertEqual(self.read(a)["application"]["state"], "running")
        with mock.patch.dict(os.environ, SKILLFORGE_LOG=str(self.home / "elsewhere.md")):
            self.assertEqual(engine.main(["--resume"]), 2)
        self.assertFalse(self.read(a)["applied"])
        self.assertEqual(engine.main(["--resume"]), 0)
        self.assertTrue(self.read(a)["applied"])
        self.assertNotIn("application", self.read(b))
        self.assertEqual(engine.verify_chain()[0], [])

    def test_no_implicit_vote_stale_selection_or_agent_approval(self):
        a, b = self.propose(), self.propose(SECOND)
        self.assertEqual(self.review([], a, a), (2, 0, 0))
        self.assertEqual(self.review([], a, "missing"), (2, 0, 0))
        self.assertEqual(self.review([("accepted", "Codex", REASON), "quit"], a, b), (2, 2, 0))
        with mock.patch.object(sys.stdin, "isatty", return_value=False):
            self.assertEqual(engine.main(["--review", "--terminal"]), 1)
        self.assertEqual(self.read(a)["status"], "pending")
        self.assertEqual(self.read(b)["status"], "pending")
        def concurrent(*_args):
            self.assertEqual(self.decide(a, "rejected").returncode, 0)
            return "accepted", PERSON, REASON
        self.assertEqual(self.review(concurrent, a), (2, 1, 0))
        self.assertEqual(self.read(a)["status"], "rejected")
        self.assertFalse(self.log.exists())

    def test_terminal_requires_explicit_vote_and_reason(self):
        a, b = self.propose(), self.propose(SECOND)
        with mock.patch.object(engine, "_launch_worker"), mock.patch.object(sys.stdin, "isatty", return_value=True), \
                mock.patch("builtins.input", side_effect=["a", PERSON, "short", "a", PERSON, REASON, ""]):
            self.assertEqual(engine.main(["--review", a, b, "--terminal", "--language", "pt-BR"]), 0)
        self.assertEqual(self.read(a)["decided_by"], PERSON)
        self.assertEqual(self.read(a)["decision_reason"], REASON)
        self.assertEqual(self.read(b)["status"], "pending")

    def test_replacement_never_overwrites_an_earlier_append(self):
        a = self.propose()
        spec = self.home / "replacement.json"
        spec.write_text(json.dumps({"files": {"SKILL.md": BODY + SECOND}}), encoding="utf-8")
        b = self.propose("Replace instructions.", "--change-from", str(spec))
        self.review([("accepted", PERSON, REASON)] * 2, a, b)
        self.assertEqual(engine.main(["--resume"]), 2)
        self.assertEqual(self.skill.read_bytes(), (BODY + "\n" + FIRST + "\n").encode())
        self.assertIn("changed", self.read(b)["application"]["error"])
        self.assertEqual(engine.verify_chain()[0], [])

    def test_ledger_detects_job_tampering_before_installation(self):
        a = self.propose()
        self.review([("accepted", PERSON, REASON)])
        path = self.state / "proposals" / (a + ".json")
        path.write_bytes(path.read_bytes().replace(b'"queued"', b'"running"'))
        self.assertNotEqual(engine.main(["--resume"]), 0)
        self.assertTrue(engine.verify_chain()[0])
        self.assertFalse(self.log.exists())

    def test_the_old_macos_toolkit_that_draws_an_empty_window_is_never_used(self):
        # Seen on 2026-12-22: Python 3.9 from macOS (Tk 8.5) opened the review with no text and no buttons.
        for platform, version, draws in (("darwin", 8.5, False), ("darwin", 8.6, True), ("darwin", 9.0, True),
                                         ("linux", 8.5, True), ("win32", 8.6, True)):
            with mock.patch.object(review_window.sys, "platform", platform):
                self.assertIs(review_window.draws(version), draws, (platform, version))
        prop = self.read(self.propose())
        toolkit = mock.Mock(TkVersion=8.5)
        with mock.patch.dict(sys.modules, {"tkinter": toolkit, "tkinter.ttk": mock.Mock(), "tkinter.scrolledtext": mock.Mock()}), \
                mock.patch.object(review_window.sys, "platform", "darwin"), \
                mock.patch.object(review_window, "_terminal", return_value="quit") as terminal:
            self.assertEqual(review_window.ask(prop, 1, 1, PERSON, "en", False, engine._decision_problems), "quit")
        terminal.assert_called_once()
        toolkit.Tk.assert_not_called()

    def test_a_window_opened_from_the_notice_comes_to_the_front(self):
        for state, raised in (("normal", True), ("withdrawn", False)):
            root = mock.Mock()
            root.state.return_value = state
            review_window._bring_forward(root)
            self.assertEqual(root.lift.called, raised)
            self.assertEqual(mock.call("-topmost", True) in root.attributes.call_args_list, raised)
            if raised:
                # Only for a moment: it must not cover the other windows until the vote.
                root.after.call_args.args[1]()
                root.attributes.assert_called_with("-topmost", False)

    def test_window_actions_in_both_languages(self):
        # Exercise hidden Tk windows with synthetic text only. Never open a user's queue.
        if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
            self.skipTest("Desktop test runs under Xvfb in CI")
        try:
            import tkinter as tk
            from tkinter import ttk
        except ImportError:
            if os.environ.get("CI"):
                raise
            self.skipTest("Optional Tk unavailable")
        if not review_window.draws(tk.TkVersion):
            self.skipTest("This Python cannot draw the window")
        prop = self.read(self.propose())
        for language, label, expected in (("pt-BR", "Adiar", None), ("en", "Reject", ("rejected", PERSON, REASON)),
                                          ("pt-BR", "Aprovar e aplicar", ("accepted", PERSON, REASON))):
            root = tk.Tk()
            root.withdraw()
            def exercise():
                box, = root.winfo_children()
                controls = box.winfo_children()
                fields = [widget for widget in controls if isinstance(widget, ttk.Entry)]
                fields[1].insert(0, REASON)
                for button in controls[-1].winfo_children():
                    if button.cget("text") == label:
                        button.invoke()
                        return
                root.quit()
            root.after(15, exercise)
            root.after(3000, root.quit)
            with mock.patch.object(tk, "Tk", return_value=root):
                result = review_window.ask(prop, 1, 3, PERSON, language, False, engine._decision_problems)
            self.assertEqual(result, expected)
        self.assertEqual(self.read(prop["slug"])["status"], "pending")
