"""Isolated end-to-end tests for Skill-Forge Kit (never touches real user HOME)."""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
HOME_LEAK_RE = re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+")


class SkillForgeKitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="skill-forge-test-")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.data = Path(self.tmp.name) / "data"
        self.home.mkdir()
        self.data.mkdir()
        for rel in (".claude", ".codex", ".grok", ".gemini/config", ".hermes/skills"):
            (self.home / rel).mkdir(parents=True, exist_ok=True)
        self.env = dict(os.environ)
        self.env["HOME"] = str(self.home)
        self.env["SKILLFORGE_ROOT"] = str(KIT_ROOT)
        self.env["SKILLFORGE_DATA"] = str(self.data)
        self.env["SKILLFORGE_STORE"] = str(KIT_ROOT / "skills")
        self.env["PLUGIN_ROOT"] = str(KIT_ROOT)
        self.env["PLUGIN_DATA"] = str(self.data)
        self.env.pop("SKILLFORGE_STATE", None)
        self.env.pop("SKILLFORGE_RESULTS", None)

    def run_py(self, script: str, *args: str, stdin_text: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(KIT_ROOT / "engine" / script)] + list(args),
            input=stdin_text,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_manifests_and_hooks_valid_and_zero_private_leaks(self):
        self.assertTrue((KIT_ROOT / "LICENSE").is_file())
        plugin = json.loads((KIT_ROOT / "plugin.json").read_text(encoding="utf-8"))
        allowed_keys = {
            "name", "displayName", "description", "version", "logo",
            "suggestedPrompts", "author", "homepage", "repository", "disabled",
        }
        self.assertTrue(set(plugin.keys()).issubset(allowed_keys), set(plugin.keys()) - allowed_keys)
        self.assertEqual(plugin["name"], "allla-skill-forge")
        self.assertEqual(plugin.get("logo"), "assets/allla-skill-forge-light.png")

        agy_hooks = json.loads((KIT_ROOT / "hooks.json").read_text(encoding="utf-8"))
        self.assertIn("skill-forge-learning", agy_hooks)
        self.assertIn("PreInvocation", agy_hooks["skill-forge-learning"])
        self.assertIn("PostToolUse", agy_hooks["skill-forge-learning"])
        self.assertIn("Stop", agy_hooks["skill-forge-learning"])

        cc_plugin = json.loads((KIT_ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(cc_plugin["name"], "allla-skill-forge")
        self.assertEqual(cc_plugin.get("license"), "MIT")
        self.assertEqual(cc_plugin.get("hooks"), "./.claude-plugin/hooks.json")
        self.assertEqual(cc_plugin.get("icon"), "./assets/allla-skill-forge-light.png")

        marketplace = json.loads((KIT_ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        self.assertTrue(marketplace.get("plugins"))
        self.assertEqual(marketplace["plugins"][0]["name"], "allla-skill-forge")
        self.assertTrue((KIT_ROOT / "README.md").is_file())
        self.assertTrue((KIT_ROOT / "README.pt-BR.md").is_file())

        for stem in ("allla-skill-forge", "allla-skill-forge-light"):
            svg_icon = KIT_ROOT / ("assets/%s.svg" % stem)
            png_icon = KIT_ROOT / ("assets/%s.png" % stem)
            self.assertTrue(svg_icon.is_file(), "missing %s" % svg_icon)
            self.assertTrue(png_icon.is_file(), "missing %s" % png_icon)
            png_bytes = png_icon.read_bytes()
            self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertLess(len(png_bytes), 2 * 1024 * 1024)
            width, height = struct.unpack(">II", png_bytes[16:24])
            self.assertEqual(width, height)
            self.assertGreaterEqual(width, 512)
            self.assertLessEqual(width, 2048)

        cc_hooks = json.loads((KIT_ROOT / ".claude-plugin/hooks.json").read_text(encoding="utf-8"))
        self.assertIn("SessionStart", cc_hooks["hooks"])
        self.assertIn("UserPromptSubmit", cc_hooks["hooks"])
        self.assertFalse((KIT_ROOT / "hooks/hooks.json").exists())

        extra_forbidden = [
            t.strip() for t in os.environ.get("SKILLFORGE_FORBIDDEN_TERMS", "").split(",") if t.strip()
        ]
        skip_dirs = {
            ".git", "node_modules", ".agent-sdk", ".agent-serve", ".state",
            "memory", "dist", "__pycache__", ".ruff_cache", ".pytest_cache", ".venv",
        }
        checked = 0
        for p in KIT_ROOT.rglob("*"):
            if not p.is_file():
                continue
            rel_parts = set(p.relative_to(KIT_ROOT).parts)
            if skip_dirs & rel_parts:
                continue
            checked += 1
            txt = p.read_text(encoding="utf-8", errors="replace")
            self.assertIsNone(HOME_LEAK_RE.search(txt), "%s leaked local home path" % p)
            for bad in extra_forbidden:
                self.assertNotIn(bad, txt, "%s leaked %r" % (p, bad))
        self.assertGreaterEqual(checked, 20)

    def test_install_collision_visibility_symlinked_store_and_remove(self):
        # Missing --store value must fail loudly with exit 2
        bad_arg = subprocess.run(
            ["bash", str(KIT_ROOT / "install.sh"), "--store"],
            env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_arg.returncode, 2)

        # Colliding local directory in Codex must be surfaced loudly
        codex_skills = self.home / ".codex/skills"
        codex_skills.mkdir(parents=True, exist_ok=True)
        local_collision = codex_skills / "skill-match"
        local_collision.mkdir()
        (local_collision / "SKILL.md").write_text(
            "---\nname: skill-match\ndescription: Local user copy that must be preserved.\n---\n",
            encoding="utf-8",
        )

        # Regular file occupying a tool target must not crash skills_link
        (self.home / ".grok/skills").write_text("not a dir", encoding="utf-8")

        dry = subprocess.run(
            ["bash", str(KIT_ROOT / "install.sh"), "--dry-run"],
            env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertIn("COLLISIONS (local wins, no link): skill-match", dry.stdout)
        self.assertIn("exists as a non-directory", dry.stdout)
        (self.home / ".grok/skills").unlink()

        live = subprocess.run(
            ["bash", str(KIT_ROOT / "install.sh")],
            env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(live.returncode, 0, live.stdout + live.stderr)
        self.assertTrue((self.data / "SKILL-LOG.md").is_file())
        self.assertEqual((self.data / "root").read_text(encoding="utf-8").strip(), str(KIT_ROOT))
        self.assertFalse(local_collision.is_symlink())
        self.assertTrue((self.home / ".gemini/config/skills/skill-stocktake").is_symlink())

        # --check must fail when collision exists, then pass once resolved
        chk_fail = self.run_py("skills_link.py", "--check")
        self.assertNotEqual(chk_fail.returncode, 0)
        (local_collision / "SKILL.md").unlink()
        local_collision.rmdir()
        relink = self.run_py("skills_link.py")
        self.assertEqual(relink.returncode, 0, relink.stdout + relink.stderr)
        chk_ok = self.run_py("skills_link.py", "--check")
        self.assertEqual(chk_ok.returncode, 0, chk_ok.stdout + chk_ok.stderr)

        # Symlinked skill inside a custom store must NOT self-collide on --check or survive --remove
        ext_skill = Path(self.tmp.name) / "external-skill"
        ext_skill.mkdir()
        (ext_skill / "SKILL.md").write_text(
            "---\nname: linked-skill\ndescription: External symlinked skill inside custom store for portability check.\n---\n",
            encoding="utf-8",
        )
        custom_store = Path(self.tmp.name) / "custom-store"
        custom_store.mkdir()
        os.symlink(str(ext_skill), str(custom_store / "linked-skill"))
        self.assertEqual(self.run_py("skills_link.py", "--store", str(custom_store)).returncode, 0)
        chk_sym = self.run_py("skills_link.py", "--store", str(custom_store), "--check")
        self.assertEqual(chk_sym.returncode, 0, chk_sym.stdout + chk_sym.stderr)
        self.assertEqual(self.run_py("skills_link.py", "--store", str(custom_store), "--remove").returncode, 0)
        self.assertFalse((self.home / ".claude/skills/linked-skill").exists())

        doc = self.run_py("skills_doctor.py")
        self.assertEqual(doc.returncode, 0, doc.stdout + doc.stderr)
        self.assertIn("4 skills (0 errors, 0 warnings)", doc.stdout)

        rem = subprocess.run(
            ["bash", str(KIT_ROOT / "install.sh"), "--remove"],
            env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(rem.returncode, 0, rem.stdout + rem.stderr)
        self.assertFalse((self.home / ".gemini/config/skills/skill-stocktake").exists())

    def test_router_hooks_proposals_and_stocktake_flow(self):
        # --pending and --evidence must be strictly read-only on an empty state dir
        self.assertEqual(self.run_py("session_learning.py", "--pending", "--json").returncode, 0)
        self.assertEqual(self.run_py("session_learning.py", "--evidence").returncode, 0)
        self.assertFalse((self.data / "state").exists(), "read-only commands must not create state dirs")

        # Router auto-invalidates cache on store changes and ignores hidden .backup dirs
        tmp_store = Path(self.tmp.name) / "router-store"
        shutil.copytree(KIT_ROOT / "skills", tmp_store)
        hidden = tmp_store / ".backup-secret"
        hidden.mkdir()
        (hidden / "SKILL.md").write_text(
            "---\nname: backup-secret\ndescription: Hidden backup unicorn secret token that must never be indexed.\n---\n",
            encoding="utf-8",
        )
        self.env["SKILLFORGE_STORE"] = str(tmp_store)
        q_hidden = self.run_py("skill_match.py", "--json", "unicorn secret token")
        self.assertEqual(json.loads(q_hidden.stdout), [])

        q = self.run_py("skill_match.py", "--json", "audit skill inventory and retire stale skills")
        self.assertEqual(q.returncode, 0, q.stdout + q.stderr)
        hits = json.loads(q.stdout)
        self.assertTrue(hits and hits[0]["name"] == "skill-stocktake", hits)

        # Removing a skill must invalidate cache automatically without --rebuild
        shutil.rmtree(tmp_store / "skill-stocktake")
        q_after_rm = self.run_py("skill_match.py", "--json", "audit skill inventory and retire stale skills")
        names_after_rm = [h["name"] for h in json.loads(q_after_rm.stdout)]
        self.assertNotIn("skill-stocktake", names_after_rm)
        self.env["SKILLFORGE_STORE"] = str(KIT_ROOT / "skills")

        # Antigravity PostToolUse records skill read -> PreInvocation detects correction & dedupes repeats
        t_res = self.run_py(
            "session_learning.py", "--agy-tool",
            stdin_text=json.dumps({
                "conversationId": "conv-1",
                "toolCall": {"name": "read_file", "args": {"Path": str(KIT_ROOT / "skills/skill-stocktake/SKILL.md")}},
            }),
        )
        self.assertEqual(t_res.returncode, 0, t_res.stderr)
        self.assertEqual(json.loads(t_res.stdout), {})

        corr_payload = {
            "conversationId": "conv-1",
            "invocationNum": "not-an-int",
            "lastUserInput": "No, that failed — wrong command instead of quick-diff",
        }
        inv1 = self.run_py("session_learning.py", "--agy-invocation", stdin_text=json.dumps(corr_payload))
        self.assertEqual(inv1.returncode, 0, inv1.stderr)
        joined = " ".join(s["systemMessage"]["systemMessage"] for s in json.loads(inv1.stdout)["injectSteps"])
        self.assertIn("Correction detected after using skill `skill-stocktake`", joined)

        # Repeated PreInvocation on the same prompt must deduplicate
        corr_payload["invocationNum"] = 2
        inv2 = self.run_py("session_learning.py", "--agy-invocation", stdin_text=json.dumps(corr_payload))
        self.assertEqual(inv2.returncode, 0, inv2.stderr)
        self.assertEqual(json.loads(inv2.stdout)["injectSteps"], [])

        # Claude Code hooks strip plugin namespace prefix
        cc_sk = self.run_py(
            "session_learning.py", "--cc-skill",
            stdin_text=json.dumps({"session_id": "cc-1", "tool_input": {"skill": "skill-forge-kit:skill-creator"}}),
        )
        self.assertEqual(cc_sk.returncode, 0)
        cc_pr = self.run_py(
            "session_learning.py", "--cc-prompt",
            stdin_text=json.dumps({"session_id": "cc-1", "prompt": "errado, em vez de editar direto faça proposta"}),
        )
        self.assertEqual(cc_pr.returncode, 0)
        self.assertIn("skill-creator", cc_pr.stdout)

        # Proposal lifecycle: two same-day proposals (<slug> and <slug>-2), exact match, approval gate, empty slug
        self.assertEqual(self.run_py(
            "session_learning.py", "--propose", "--kind", "improve", "--skill", "skill-stocktake",
            "--title", "First proposal", "--text", "First change.",
        ).returncode, 0)
        self.assertEqual(self.run_py(
            "session_learning.py", "--propose", "--kind", "improve", "--skill", "skill-stocktake",
            "--title", "Second proposal", "--text", "Second change.",
        ).returncode, 0)
        pend = json.loads(self.run_py("session_learning.py", "--pending", "--json").stdout)
        self.assertEqual(pend["pending"], 2)
        slug1 = pend["items"][0]["slug"]
        slug2 = pend["items"][1]["slug"]

        # Empty slug must fail; --applied on pending must fail
        self.assertNotEqual(self.run_py("session_learning.py", "--decide", "").returncode, 0)
        self.assertNotEqual(self.run_py("session_learning.py", "--applied", slug1, "--reason", "bypass").returncode, 0)

        # Exact-match priority allows deciding slug1 even when slug2 starts with slug1
        self.assertEqual(self.run_py("session_learning.py", "--decide", slug1, "--decision", "accepted", "--reason", "ok").returncode, 0)
        self.assertEqual(self.run_py("session_learning.py", "--applied", slug1, "--reason", "done").returncode, 0)
        self.assertEqual(self.run_py("session_learning.py", "--decide", slug2, "--decision", "rejected", "--reason", "dup").returncode, 0)
        pend_after = json.loads(self.run_py("session_learning.py", "--pending", "--json").stdout)
        self.assertEqual(pend_after["pending"], 0)
        self.assertEqual(pend_after["accepted_unapplied"], 0)

        # Stocktake: malformed JSONL line survival + full vs quick-diff detection after real edit
        with open(self.data / "state/skills-used.jsonl", "a", encoding="utf-8") as fh:
            fh.write("[]\nnull\nnot-json\n")
        edit_store = Path(self.tmp.name) / "stocktake-store"
        shutil.copytree(KIT_ROOT / "skills", edit_store)
        inv_json = json.loads(self.run_py("stocktake.py", "scan", "--store", str(edit_store), "--json").stdout)
        self.assertEqual(len(inv_json), 4)
        verdicts = {s["name"]: {"verdict": "Keep", "reason": "Verified core skill."} for s in inv_json}
        save = self.run_py("stocktake.py", "save-results", "--store", str(edit_store), "--mode", "full", stdin_text=json.dumps(verdicts))
        self.assertEqual(save.returncode, 0, save.stderr)
        self.assertEqual(json.loads(self.run_py("stocktake.py", "quick-diff", "--store", str(edit_store)).stdout), [])

        # Editing a bundled script must trigger quick-diff
        scripts_dir = edit_store / "skill-creator" / "scripts"
        scripts_dir.mkdir()
        (scripts_dir / "check.sh").write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
        qd_changed = json.loads(self.run_py("stocktake.py", "quick-diff", "--store", str(edit_store)).stdout)
        self.assertEqual(qd_changed, ["skill-creator"])

        # Partial --mode full must report status=partial (never inherit stale verdicts as completed)
        partial = self.run_py(
            "stocktake.py", "save-results", "--store", str(edit_store), "--mode", "full",
            stdin_text=json.dumps({"skill-creator": {"verdict": "Keep", "reason": "Only one evaluated"}}),
        )
        self.assertEqual(partial.returncode, 0, partial.stderr)
        saved_doc = json.loads((self.data / "stocktake-results.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_doc["batch_progress"]["status"], "partial")
        self.assertEqual(saved_doc["batch_progress"]["evaluated"], 1)

    def test_skills_doctor_edge_cases(self):
        store = Path(self.tmp.name) / "doc-store"
        store.mkdir()

        # 1. Comment-only description must fail < 40 chars; nested missing script must fail
        bad = store / "bad-skill"
        bad.mkdir()
        (bad / "SKILL.md").write_text(
            "---\nname: bad-skill\ndescription: >-\n  # this is a very long yaml comment that is not a real description at all\n---\n"
            "Run `python3 scripts/sub/missing.py`\n",
            encoding="utf-8",
        )
        res_bad = self.run_py("skills_doctor.py", "--store", str(store), "--no-globals")
        self.assertEqual(res_bad.returncode, 1)
        self.assertIn("description too short", res_bad.stdout)
        self.assertIn("missing bundled script 'scripts/sub/missing.py'", res_bad.stdout)

        # 2. Good skill with UTF-8 BOM, ssh scripts/..., bash builtins (local), and EOF frontmatter-free body
        shutil.rmtree(bad)
        good = store / "good-skill"
        good.mkdir()
        (good / "SKILL.md").write_bytes(
            b"\xef\xbb\xbf---\nname: good-skill\n"
            b"description: Valid skill description with more than forty characters for doctor checks.\n---\n"
            b"```bash   \nssh scripts/remote.sh\nlocal a=1\nlocal b=2\nlocal c=3\nlocal d=4\nlocal e=5\n```\n"
        )
        res_good = self.run_py("skills_doctor.py", "--store", str(store), "--no-globals")
        self.assertEqual(res_good.returncode, 0, res_good.stdout + res_good.stderr)
        self.assertIn("1 skills (0 errors, 0 warnings)", res_good.stdout)

        # 3. Broken root symlink at ~/.claude/skills must be flagged as an error
        os.symlink("/nonexistent-target-for-test", str(self.home / ".claude/skills"))
        res_broken = self.run_py("skills_doctor.py", "--store", str(store))
        self.assertEqual(res_broken.returncode, 1)
        self.assertIn("broken symlink:", res_broken.stdout)

    def test_separar_append_stages_only_own_lines_and_preserves_crlf(self):
        repo = Path(self.tmp.name) / "repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Tester"], check=True)
        log = repo / "SKILL-LOG.md"
        log.write_bytes(b"# Log\r\n| base |\r\n")
        subprocess.run(["git", "-C", str(repo), "add", "SKILL-LOG.md"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

        # Simulate concurrent session + our session appending to CRLF SKILL-LOG.md
        log.write_bytes(b"# Log\r\n| base |\r\n| other-session-line |\r\n| my-session-line |\r\n")
        mine = Path(self.tmp.name) / "mine.txt"
        mine.write_text("| my-session-line |\n", encoding="utf-8")

        prep = self.run_py("separar.py", "--append", "--prepare", str(repo), "SKILL-LOG.md", str(mine))
        self.assertEqual(prep.returncode, 0, prep.stdout + prep.stderr)
        staged_blob = subprocess.check_output(["git", "-C", str(repo), "show", ":SKILL-LOG.md"])
        self.assertEqual(staged_blob, b"# Log\r\n| base |\r\n| my-session-line |\r\n")
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "mine only"], check=True)
        wt_diff = subprocess.check_output(["git", "-C", str(repo), "diff", "SKILL-LOG.md"], text=True)
        self.assertIn("+| other-session-line |", wt_diff)

        # Modifying a line before HEAD EOF must be rejected cleanly
        log.write_bytes(b"# Modified Header\r\n| base |\r\n| my-session-line |\r\n| next |\r\n")
        mine2 = Path(self.tmp.name) / "mine2.txt"
        mine2.write_text("| next |\n", encoding="utf-8")
        bad_prefix = self.run_py("separar.py", "--append", str(repo), "SKILL-LOG.md", str(mine2))
        self.assertNotEqual(bad_prefix.returncode, 0)
        self.assertIn("modified before HEAD EOF", bad_prefix.stderr)

    def test_phase2_steward_bot_layout_and_manifest(self):
        bot_dir = KIT_ROOT / "steward-bot"
        expected = [
            "package.json",
            "tsconfig.json",
            "bot/agent.ts",
            "bot/instructions.md",
            "bot/lib/engine.ts",
            "bot/tools/run_skills_doctor.ts",
            "bot/tools/run_stocktake_audit.ts",
            "bot/tools/list_pending_proposals.ts",
            "bot/tools/post_slack_digest.ts",
            "bot/tools/open_stocktake_pr.ts",
            "bot/tools/submit_skill_pr_review.ts",
            "bot/channels/github.ts",
            "bot/channels/slack.ts",
            "bot/schedules/weekly-stocktake.ts",
            "evals/evals.config.ts",
            "evals/smoke.eval.ts",
        ]
        for rel in expected:
            self.assertTrue((bot_dir / rel).is_file(), "missing %s" % rel)
        self.assertFalse((bot_dir / "bot/tools/echo.ts").exists(), "demo echo.ts should be removed")
        self.assertFalse(
            (bot_dir / "bot/hooks/memory.ts").exists(),
            "shared cross-channel memoryHook should remain disabled",
        )

        pkg = json.loads((bot_dir / "package.json").read_text(encoding="utf-8"))
        self.assertIn("@grok/agent-sdk", pkg.get("dependencies", {}))
        self.assertIn("zod", pkg.get("dependencies", {}))

        if (bot_dir / "node_modules").is_dir() and shutil.which("npm"):
            tsc = subprocess.run(
                ["npm", "run", "check"],
                cwd=str(bot_dir), capture_output=True, text=True, check=False,
            )
            self.assertEqual(tsc.returncode, 0, tsc.stdout + tsc.stderr)


if __name__ == "__main__":
    unittest.main()
