"""The router's scale, floor, hyphenated words and saved index (RF-32), and what it reads (T-32).

LABELLED and UNRELATED are the evidence behind MIN_SCORE and SUGGEST_SCORE in engine/skill_match.py:
every labelled prompt must put its skill first and clear the suggestion cut, and no unrelated prompt
may name a skill. A change that moves a prompt across either line fails here.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import paths  # noqa: E402
import skill_match  # noqa: E402

STORE = KIT_ROOT / "skills"

LABELLED = [
    ("audit skill inventory and retire stale skills", "skill-stocktake"),
    ("run a stocktake of my skills and merge the duplicates", "skill-stocktake"),
    ("auditar o inventario de skills e aposentar as antigas", "skill-stocktake"),
    ("which skills are stale and should be retired", "skill-stocktake"),
    ("run the quick diff on the store", "skill-stocktake"),
    ("apply the approved improvement proposal to the skill", "skill-creator"),
    ("refine the frontmatter and progressive disclosure of a skill", "skill-creator"),
    ("wrap up the session and capture what we learned", "skill-end"),
    ("encerrar a sessao e registrar o que aprendemos", "skill-end"),
    ("end of session: review the evidence and corrections", "skill-end"),
    ("which skill matches this task before I start coding", "skill-match"),
    ("rotear a tarefa para a skill certa antes de codar", "skill-match"),
    # Word roots (1.7.0): each needs a word in another form than the skill's description has.
    ("create a new skill from this workflow", "skill-creator"),
    ("consolidating duplicated skills in the store", "skill-stocktake"),
    ("evaluated the stale skills and retiring two of them", "skill-stocktake"),
    ("routes this task to the matching skill", "skill-match"),
    ("ended the session, registering the corrections", "skill-end"),
    ("auditing my skill library", "skill-stocktake"),
]
UNRELATED = [
    "what is the weather in Lisbon tomorrow",
    "fix the failing unit test in the payment module",
    "please reconcile the ledger with the vendor statement today",
    "summarize this pdf contract for me",
    "deploy the api to production after the migration",
    "obrigado, pode seguir",
]


class Roots(unittest.TestCase):
    def test_forms_of_one_word_share_a_root(self):
        for group in (("create", "creating", "created", "creates"),
                      ("consolidating", "consolidation", "consolidated"),
                      ("retire", "retiring", "retired"),
                      ("skill", "skills"),
                      ("auditar", "auditando", "audit")):
            with self.subTest(group=group):
                self.assertEqual(len({skill_match.root(word) for word in group}), 1, group)

    def test_short_words_and_hyphenated_names_stay_whole(self):
        for word in ("diff", "test", "quick-diff", "skill_end", "2026"):
            with self.subTest(word=word):
                self.assertEqual(skill_match.root(word), word)

    def test_a_portuguese_form_reaches_the_bridge(self):
        self.assertIn("review", skill_match.tokenize("revisando", expand_bridge=True))


class InProcessRouter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="skill-forge-router-")
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"SKILLFORGE_DATA": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def hits(self, prompt: str, store: Path = STORE) -> list:
        return skill_match.query_index(prompt, store, top=10)


class Scale(InProcessRouter):
    def test_every_labelled_prompt_ranks_its_skill_first_and_clears_the_suggestion_cut(self):
        for prompt, skill in LABELLED:
            with self.subTest(prompt=prompt):
                hits = self.hits(prompt)
                self.assertTrue(hits, "nothing matched")
                self.assertEqual(hits[0]["name"], skill)
                self.assertGreaterEqual(hits[0]["score"], skill_match.SUGGEST_SCORE)

    def test_an_unrelated_prompt_names_no_skill(self):
        for prompt in UNRELATED:
            with self.subTest(prompt=prompt):
                self.assertEqual(self.hits(prompt), [])

    def test_no_hit_below_the_floor_is_returned(self):
        # "skills" alone links this prompt to skill-match, at a score under the floor.
        hits = self.hits("auditar o inventario de skills e aposentar as antigas")
        self.assertTrue(hits)
        self.assertTrue(all(h["score"] >= skill_match.MIN_SCORE for h in hits), hits)
        self.assertNotIn("skill-match", [h["name"] for h in hits])

    def test_scores_are_cosines_from_0_to_1(self):
        for prompt, _ in LABELLED:
            for hit in self.hits(prompt):
                self.assertGreater(hit["score"], 0.0)
                self.assertLessEqual(hit["score"], 1.0)
        name, desc = skill_match.parse_frontmatter(STORE / "skill-end" / "SKILL.md")
        self_match = self.hits(name + " " + desc)[0]
        self.assertEqual(self_match["name"], "skill-end")
        self.assertGreater(self_match["score"], 0.9)

    def test_words_no_skill_uses_do_not_dilute_the_score(self):
        short = self.hits("stocktake")[0]["score"]
        chatty = self.hits("stocktake zebra quokka lantern meridian obsidian")[0]["score"]
        self.assertAlmostEqual(short, chatty, places=6)


class HyphenatedWords(InProcessRouter):
    def test_the_parts_of_a_hyphenated_word_match(self):
        self.assertEqual(self.hits("quick diff")[0]["name"], "skill-stocktake")
        self.assertEqual(self.hits("quick-diff")[0]["name"], "skill-stocktake")

    def test_tokenize_keeps_the_word_and_adds_its_parts(self):
        self.assertEqual(skill_match.tokenize("quick-diff"), ["quick-diff", "quick", "diff"])
        # A word without a hyphen is one token, reduced to its root.
        self.assertEqual(skill_match.tokenize("stocktake"), ["stocktak"])


class SavedIndex(InProcessRouter):
    def test_an_index_saved_by_another_version_is_rebuilt(self):
        self.hits("stocktake")
        saved = paths.match_index_path()
        data = json.loads(saved.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], skill_match.INDEX_VERSION)
        data["version"] = skill_match.INDEX_VERSION - 1
        for doc in data["docs"]:
            doc["name"] = "stale-%s" % doc["name"]
        saved.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.hits("stocktake")[0]["name"], "skill-stocktake")
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["version"], skill_match.INDEX_VERSION)


class Documented(unittest.TestCase):
    def test_the_published_floor_and_cut_are_the_engine_values(self):
        for readme in ("README.md", "README.pt-BR.md"):
            text = (KIT_ROOT / readme).read_text(encoding="utf-8")
            with self.subTest(readme=readme):
                self.assertIn("`%.2f`" % skill_match.MIN_SCORE, text)
                self.assertIn("`%.2f`" % skill_match.SUGGEST_SCORE, text)


class HostBlocks(KitEnvCase):
    """T-32: what a host pastes into the prompt is not what the user asked."""

    def prompt(self, text: str, session: str = "h-1"):
        res = self.run_py("session_learning.py", "--cc-prompt",
                          stdin_text=json.dumps({"session_id": session, "prompt": text}))
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def use_skill(self, session: str = "h-1") -> None:
        self.run_py("session_learning.py", "--cc-skill",
                    stdin_text=json.dumps({"session_id": session, "tool_input": {"skill": "skill-end"}}))

    def test_system_blocks_do_not_route(self):
        out = self.prompt("<system-reminder>audit skill inventory and retire stale skills</system-reminder>\nok")
        self.assertNotIn("Top skill candidates", out)

    def test_system_blocks_leave_the_text_after_them_to_route(self):
        out = self.prompt("<system-reminder>\nunrelated host text\n</system-reminder>\n"
                          "audit skill inventory and retire stale skills")
        self.assertIn("skill-stocktake", out)

    def test_system_blocks_do_not_count_as_a_correction(self):
        self.use_skill()
        out = self.prompt("<system-reminder>the last step was wrong, instead of that use X</system-reminder>\n"
                          "please carry on")
        self.assertNotIn("Correction detected", out)

    def test_system_blocks_from_another_session_do_not_count_as_a_correction(self):
        self.use_skill()
        out = self.prompt('<cross-session-message from="other">errado, falhou</cross-session-message>')
        self.assertNotIn("Correction detected", out)

    def test_system_blocks_without_a_closing_tag_are_dropped_from_the_line_they_open(self):
        self.use_skill()
        out = self.prompt("thanks\n<system-reminder>\nthat failed, wrong command")
        self.assertNotIn("Correction detected", out)

    def test_system_blocks_pasted_text_routes_but_is_never_a_correction(self):
        self.use_skill()
        out = self.prompt('<pasted_content id="1">errado: audit skill inventory and retire stale skills</pasted_content id="1">')
        self.assertNotIn("Correction detected", out)
        self.assertIn("skill-stocktake", out)

    def test_system_blocks_alone_are_not_recorded_as_a_prompt(self):
        self.prompt("<task-notification><status>done</status></task-notification>")
        self.assertFalse((self.data / "state" / "prompts.jsonl").exists())

    def test_system_blocks_around_a_command_keep_its_arguments(self):
        out = self.prompt("<command-name>/goal</command-name>\n<command-message>goal</command-message>\n"
                          "<command-args>audit skill inventory and retire stale skills</command-args>")
        self.assertIn("skill-stocktake", out)

    def test_system_blocks_a_system_notice_is_not_the_user(self):
        self.use_skill()
        out = self.prompt("[SYSTEM NOTIFICATION - NOT USER INPUT] a background task failed with the wrong code")
        self.assertNotIn("Correction detected", out)

    def test_the_hook_suggests_only_skills_from_the_cut_up(self):
        # skill-match shares "skill" with this prompt, between the floor and the cut: shown by the
        # router, never suggested by the hook.
        listed = [h["name"] for h in json.loads(self.run_py(
            "skill_match.py", "--json", "audit skill inventory and retire stale skills").stdout)]
        self.assertIn("skill-match", listed)
        out = self.prompt("audit skill inventory and retire stale skills", session="cut-1")
        self.assertIn("Top skill candidates: skill-stocktake (", out)
        self.assertNotIn("skill-match,", out)

    def test_system_blocks_the_user_writes_about_are_kept(self):
        self.use_skill()
        out = self.prompt("explain the <system-reminder> tag: is it wrong to strip it?")
        self.assertIn("Correction detected", out)


if __name__ == "__main__":
    unittest.main()
