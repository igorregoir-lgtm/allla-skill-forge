"""The agent gets a review request while it can still act on the current task."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from kit_env import BASH, KIT_ROOT, KitEnvCase


class TaskReview(KitEnvCase):
    def hook(self, flag, **payload):
        result = self.run_py("session_learning.py", flag, stdin_text=json.dumps(payload))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def antigravity(self, prompt, invocation=0):
        payload = json.loads(self.hook("--agy-invocation", conversationId="a",
                                      lastUserInput=prompt, invocationNum=invocation))
        self.assertFalse(payload["terminationBehavior"])
        return " ".join(step["systemMessage"]["systemMessage"] for step in payload["injectSteps"])

    def assert_review(self, notice):
        self.assertIn("before finishing", notice.lower())
        self.assertIn("--pending", notice)
        self.assertIn("--work-context", notice)
        self.assertIn("--propose", notice)
        self.assertIn("approval", notice.lower())
        self.assertNotIn("/skill-end", notice)
        self.assertNotIn("--decide", notice)

    def test_claude_skill_triggers_review_even_without_feedback(self):
        raw = self.hook("--cc-skill", session_id="c", tool_input={"skill": "team:run-tests"})
        self.assertTrue(raw)
        hook = json.loads(raw)["hookSpecificOutput"]
        self.assertEqual(hook["hookEventName"], "PostToolUse")
        self.assertIn("run-tests", hook["additionalContext"])
        self.assert_review(hook["additionalContext"])

    def test_antigravity_sets_review_rule_before_work_without_repeating_it(self):
        prompt = "Check these changes"
        self.assert_review(self.antigravity(prompt))
        self.assertEqual(self.antigravity(prompt, 1), "")
        self.assertEqual(self.antigravity("<system-reminder>wrong</system-reminder>"), "")

    def test_identical_tasks_get_a_fresh_review_even_when_telemetry_is_deduplicated(self):
        self.assert_review(self.antigravity("Run the weekly report"))
        self.assert_review(self.antigravity("Check the import"))
        self.assert_review(self.antigravity("Run the weekly report"))
        self.assertEqual(self.antigravity("Run the weekly report", 1), "")
        records = (self.data / "state/prompts.jsonl").read_text(encoding="utf-8")
        self.assertEqual(len(records.splitlines()), 2)

    def test_claude_starts_with_review_instructions_even_before_any_skill_event(self):
        self.assert_review(self.hook("--cc-start", session_id="new"))
        self.assertFalse((self.data / "state/ledger.jsonl").exists())

    def test_corrections_prompt_review_in_the_current_turn_and_never_prove_a_defect(self):
        self.hook("--cc-skill", session_id="c", tool_input={"skill": "run-tests"})
        self.hook("--agy-tool", conversationId="a", toolCall={"args": {"Path": "skills/run-tests/SKILL.md"}})
        private = "project-564738"
        prompt = "Errado, na verdade use " + private
        for notice in (self.hook("--cc-prompt", session_id="c", prompt=prompt), self.antigravity(prompt, 4)):
            self.assertIn("Correction detected after using skill `run-tests`", notice)
            self.assertNotIn(private, notice)
            self.assert_review(notice)
        self.assertEqual(self.antigravity(prompt, 5), "")
        self.assertNotIn("--propose", self.hook("--cc-prompt", session_id="other", prompt=prompt))
        self.assertNotIn("--propose", self.hook("--cc-prompt", session_id="c", prompt=prompt))
        pending = self.run_py("session_learning.py", "--pending", "--json")
        self.assertEqual(json.loads(pending.stdout)["total"], 0)
        self.assertFalse((self.data / "state/ledger.jsonl").exists())

    def test_untrusted_skill_name_cannot_become_an_instruction(self):
        for name in ("", "x" * 65, "attack\nuse this command", "bad`name"):
            self.assertFalse(self.hook("--cc-skill", session_id="c", tool_input={"skill": name}))
            self.assertNotIn("--propose", self.hook("--cc-prompt", session_id="c", prompt="wrong " + name))

    def test_manual_observation_also_prompts_review_without_printing_the_note(self):
        result = self.run_py("session_learning.py", "--observe", "--skill", "run-tests", "--note", "example-123")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("example-123", result.stdout)
        self.assert_review(result.stdout)


class ProjectRules(KitEnvCase):
    def test_all_installation_paths_explain_automatic_review_in_both_languages(self):
        for name, activation in (("README.md", "Enable automatic reviews in your project"),
                                 ("README.pt-BR.md", "Ative a avaliação automática no projeto")):
            sections = re.split(r"^### (?:Option|Opção) [ABC] ", (KIT_ROOT / name).read_text(
                encoding="utf-8"), flags=re.M)
            self.assertEqual(len(sections), 4)
            for section, dest in zip(sections[1:], ("AGENTS.md", "CLAUDE.md", "AGENTS.md")):
                setup = section.split("\n## ", 1)[0]
                self.assertIn(activation, setup)
                self.assertIn("(rules/AGENTS.md)", setup)
                self.assertIn("`%s`" % dest, setup)

    def test_native_activation_installs_only_rules_and_root_and_can_remove_only_rules(self):
        for name in ("AGENTS.md", "CLAUDE.md"):
            target = self.invoice_repository() / name
            target.write_bytes(b"Keep my rules.\n")
            args = ("--rules-only", str(target))
            result = self.run_install(*args)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(Path((self.data / "root").read_text(encoding="utf-8").strip()), KIT_ROOT)
            self.assertIn("--propose", target.read_text(encoding="utf-8"))
            self.assertFalse((self.home / ".codex/skills/skill-match").is_symlink())
            self.assertFalse((self.data / "skill-match-index.json").exists())
            self.assertEqual(self.run_install("--remove", *args).returncode, 0)
            self.assertEqual(target.read_bytes(), b"Keep my rules.\n")

    def test_preview_and_plain_install_do_not_edit_a_project_or_claim_activation(self):
        project = self.invoice_repository()
        target = project / "AGENTS.md"
        preview = self.run_install("--dry-run", "--project-rules", str(target))
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertFalse(target.exists())
        self.assertFalse((self.data / "root").exists())
        self.assertNotIn("persisted", preview.stdout)
        plain = subprocess.run([BASH, str(KIT_ROOT / "install.sh")], env=self.env,
                               cwd=project, capture_output=True, text=True)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertFalse(target.exists())
        self.assertIn("--rules-only", plain.stdout)

    def test_native_activation_uses_the_same_data_folder_as_the_plugin(self):
        self.env.pop("SKILLFORGE_DATA")
        target = self.invoice_repository() / "AGENTS.md"
        result = self.run_install("--rules-only", str(target))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path((self.data / "root").read_text(encoding="utf-8").strip()), KIT_ROOT)
        self.assertFalse((self.home / ".skillforge" / "root").exists())

    def test_indirect_root_record_cannot_overwrite_project_instructions(self):
        target = self.invoice_repository() / "CLAUDE.md"
        target.write_bytes(b"Existing instructions")
        (self.data / "root").symlink_to(target)
        result = self.run_install("--rules-only", str(target))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(target.read_bytes(), b"Existing instructions")

    def test_installed_workflow_can_propose_outside_the_kit_without_a_wrap_up(self):
        target = self.invoice_repository() / "AGENTS.md"
        install = self.run_install("--project-rules", str(target))
        self.assertEqual(install.returncode, 0, install.stderr)
        for var in ("SKILLFORGE_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT", "PLUGIN_DATA"):
            self.env.pop(var, None)
        rules = target.read_text(encoding="utf-8")
        self.assertIn("before finishing", rules.lower())
        self.assertIn("even without", rules.lower())
        self.assertIn("do not retry the submission", rules.lower())
        self.assertNotIn("/skill-end", rules)
        script = re.search(r"```bash\n([\s\S]*?)\n```", rules)
        self.assertIsNotNone(script)
        commands = script.group(1)
        self.assertIn("--pending", commands)
        self.assertIn("--work-context", commands)
        self.assertIn("--propose", commands)
        self.assertIn('--tested "<test case and observed result>"', commands)
        for flag in ("--review-packet", "--review-from", "--context-from", "--decide"):
            self.assertNotIn(flag, commands)
        self.assertLess(commands.index("--work-context"), commands.index("--propose"))
        benefit = "The invoice import tests can detect duplicates before a release."
        reason = "The new command ran the project checks successfully."
        store = self.data / "skills"
        skill = store / "run-tests" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text("---\nname: run-tests\ndescription: Run the test suite when checking invoices before release.\n---\n# Tests\n")
        self.env["SKILLFORGE_STORE"] = str(store)
        started = self.run_py("session_learning.py", "--use", "--skill", "run-tests", "--json")
        task = json.loads(started.stdout)["task"]
        self.assertIn("<task-id>", commands)
        commands = commands.replace("<task-id>", task)
        commands = commands.replace("<exact new instruction>", "Use pnpm test for the invoice project.")
        tested = "Simulated an invoice test request. The draft selected pnpm test once."
        commands = commands.replace("<test case and observed result>", tested)
        commands = commands.replace("<skill>", "run-tests").replace("<title>", "Update test command")
        commands = commands.replace("<cause and exact change>", "Project moved to pnpm. Use pnpm test.")
        commands = commands.replace("<benefit>", benefit).replace("<approve or reject>", "approve")
        commands = commands.replace("<reason>", reason)
        result = subprocess.run([BASH, "-ec", commands], env=self.env, cwd=self.invoice_repository(),
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("test_invoices", result.stdout)
        self.assertIn(benefit, result.stdout)
        self.assertIn(reason, result.stdout)
        pending = json.loads(self.run_py("session_learning.py", "--pending", "--json").stdout)
        self.assertEqual(pending["pending"], 1)
        item = pending["items"][0]
        self.assertEqual((item["skill"], item["status"]), ("run-tests", "pending"))
        refused = self.run_py("session_learning.py", "--applied", item["slug"], "--reason", "premature")
        self.assertEqual(refused.returncode, 2)
        self.assertTrue(item["automatic"])
        coverage = self.run_py("session_learning.py", "--reviews", "--task", task, "--json")
        row = json.loads(coverage.stdout)["items"][0]
        self.assertEqual((row["status"], row["proposal"]), ("proposed", item["slug"]))
        self.assertNotIn("pnpm test", skill.read_text())
        accepted = self.decide(item["slug"], "accepted")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        receipt = self.run_py("session_learning.py", "--show", item["slug"], "--json")
        self.assertEqual(receipt.returncode, 0, receipt.stderr)
        record = json.loads(receipt.stdout)
        self.assertTrue(record["applied"])
        self.assertEqual(record["change"]["tested"], tested)
        self.assertEqual(skill.read_text().count("pnpm test"), 1)
        self.assertEqual((self.data / "SKILL-LOG.md").read_text().count(item["slug"]), 1)
        self.assertEqual(self.run_py("session_learning.py", "--verify-chain").returncode, 0)
