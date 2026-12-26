"""A second opinion from another vendor: who gives it, what it can change and what the card says without it.

No test calls a real Codex or Claude. The two programs are replaced by functions or by scripts in a
throwaway folder.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import preferences  # noqa: E402
import proposal_review  # noqa: E402
import second_opinion as so  # noqa: E402
import session_learning as engine  # noqa: E402

BODY = "---\nname: orders\ndescription: Count confirmed orders before exporting a report.\n---\n# Orders\n"
REJECT = {
    "necessary": False, "suitable": True, "utility": "supported", "based_on": ["task"],
    "why": "One total was wrong in a delivery.", "benefit": "The report would leave out a repeated order.",
    "objection": "Step two of the skill already asks for this check.",
    "recommendation": "reject", "reason": "The rule you asked for is already in the skill.",
}
APPROVE = dict(REJECT, necessary=True, recommendation="approve", reason="The wrong total was observed and the edit is small.")


def unavailable(_prompt, _schema):
    raise so.Unavailable("unavailable")


def replies(reply, model="model-x"):
    return lambda _prompt, _schema: (dict(reply), model)


class Case(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.skill = self.home / "store" / "orders" / "SKILL.md"
        self.skill.parent.mkdir(parents=True)
        self.skill.write_bytes(BODY.encode())  # Text mode would write CRLF on Windows.
        self.env.update(SKILLFORGE_STORE=str(self.skill.parent.parent), SKILLFORGE_SECOND_OPINION="on")
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def proposal(self, written_with="claude", **advice):
        return {"slug": "2026-12-22-improve-orders", "kind": "improve", "skill": "orders", "status": "pending",
                "title": "Count each order once", "text": "Count each order number once.",
                "advice": {"language": "en", "source": "agent", "recommendation": "approve",
                           "reason": "The author saw it happen.", "why": "A report counted one order twice.",
                           "benefit": "The total will be right.", "objection": "", "mentions": [],
                           **({"written_with": written_with} if written_with else {}), **advice}}

    def ask(self, proposal, codex, claude):
        with mock.patch.dict(so.REVIEWERS, {"codex": codex, "claude": claude}):
            return so.challenge(proposal)

    def never(self, _prompt, _schema):
        self.fail("this reviewer must not be called")

    def age(self, proposal, seconds):
        target = so.path(so.version(proposal))
        record = json.loads(target.read_text(encoding="utf-8"))
        for field in ("started", "finished"):
            if field in record:
                record[field] -= seconds
        target.write_text(json.dumps(record), encoding="utf-8")


class Choice(Case):
    def test_the_first_reviewer_comes_from_another_vendor(self):
        self.assertEqual(so.reviewers("claude")[0], ("codex", so.OTHER))
        self.assertEqual(so.reviewers("codex")[0], ("claude", so.OTHER))
        self.assertEqual(so.reviewers("grok")[0], ("claude", so.OTHER))

    def test_antigravity_also_runs_claude_so_only_codex_counts_as_another_vendor(self):
        self.assertEqual(so.reviewers("antigravity"), [("codex", so.OTHER), ("claude", so.UNKNOWN)])

    def test_the_fallback_and_an_unknown_author_are_never_called_independent(self):
        self.assertEqual(so.reviewers("claude")[1], ("claude", so.SAME))
        for author in ("", "cursor", "hermes"):
            self.assertEqual({relation for _, relation in so.reviewers(author)}, {so.UNKNOWN})

    def test_two_signals_name_no_author(self):
        for signals, expected in (({"CLAUDECODE": "1"}, "claude"), ({"CODEX_THREAD_ID": "x"}, "codex"),
                                  ({"GROK_AGENT": "1"}, "grok"), ({"ANTIGRAVITY_AGENT": "1"}, "antigravity"),
                                  ({"CLAUDECODE": "1", "CODEX_THREAD_ID": "x"}, ""), ({}, "")):
            with self.subTest(signals=signals), mock.patch.dict(os.environ, signals):
                self.assertEqual(so.author(), expected)

    def test_the_author_is_saved_with_the_proposal_and_sealed_in_the_ledger(self):
        self.env["CODEX_THREAD_ID"] = "x"
        out = self.run_py("session_learning.py", "--propose", "--skill", "orders", "--title", "Count once",
                          "--text", "Count each order number once.", "--suggestion-only")
        self.assertEqual(out.returncode, 0, out.stderr)
        target, = (self.data / "state" / "proposals").glob("*.json")
        saved = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(so.author_of(saved), "codex")
        saved["advice"]["written_with"] = "claude"
        target.write_text(json.dumps(saved), encoding="utf-8")
        self.assertNotEqual(engine.verify_chain()[0], [])

    def test_an_older_proposal_gets_no_invented_author(self):
        self.assertEqual(so.author_of(self.proposal("")), "")
        self.assertEqual(so.author_of(self.proposal("someone-else")), "")
        self.assertEqual(so.author_of({"title": "1.x"}), "")

    def test_a_suggestion_written_by_the_engine_is_not_credited_to_the_agent(self):
        self.assertEqual(so.author_of(self.proposal(test_store="s")), "skill-forge")
        self.assertEqual(so.author_of(self.proposal(outcome_version="v")), "skill-forge")


class Permission(Case):
    def test_nothing_is_sent_until_the_installer_turns_it_on(self):
        for value, expected in ((None, False), ("", False), ("off", False), ("0", False), ("maybe", False),
                                ("on", True), ("1", True)):
            with self.subTest(value=value):
                os.environ.pop("SKILLFORGE_SECOND_OPINION", None)
                if value is not None:
                    os.environ["SKILLFORGE_SECOND_OPINION"] = value
                self.assertIs(so.enabled(), expected)

    def test_off_keeps_every_reviewer_quiet(self):
        os.environ["SKILLFORGE_SECOND_OPINION"] = "off"
        with mock.patch.object(so.paths, "follow_up_allowed", return_value=True), \
                mock.patch.dict(so.REVIEWERS, {"codex": self.never, "claude": self.never}):
            self.assertEqual(so.ask_due([self.proposal()]), [])
        self.assertFalse(so.path(so.version(self.proposal())).exists())

    def test_the_saved_choice_works_without_the_variable_and_the_variable_wins(self):
        del os.environ["SKILLFORGE_SECOND_OPINION"]
        preferences.save("second-opinion", "on")
        self.assertTrue(so.enabled())
        os.environ["SKILLFORGE_SECOND_OPINION"] = "off"
        self.assertFalse(so.enabled())

    def test_a_damaged_choice_means_off(self):
        del os.environ["SKILLFORGE_SECOND_OPINION"]
        for damage in ("{", "[]", '{"second-opinion": true}', '{"second-opinion": ["on"]}'):
            (self.data / "preferences.json").write_text(damage, encoding="utf-8")
            self.assertFalse(so.enabled(), damage)


class Card(Case):
    def summary(self, proposal, **options):
        return proposal_review.decision_summary(proposal, **options)

    def test_another_vendor_changes_the_recommendation_and_the_objection_is_shown(self):
        prop = self.proposal()
        self.ask(prop, replies(REJECT), self.never)
        summary = self.summary(prop)
        self.assertEqual((summary["recommendation"], summary["source"]), ("reject", "second-opinion"))
        self.assertEqual(summary["reason"], REJECT["reason"])
        self.assertEqual(summary["benefit"], REJECT["benefit"])
        top = proposal_review.headline(summary)
        self.assertIn("Recommendation  REJECT — " + REJECT["reason"] + " (second opinion)", top)
        self.assertIn(REJECT["objection"], top)
        self.assertIn("Codex", top)
        self.assertIn("Claude", top)

    def test_another_vendor_can_also_raise_a_recommendation(self):
        prop = self.proposal(recommendation="reject", reason="Not sure it repeats.")
        self.ask(prop, replies(APPROVE), self.never)
        self.assertEqual(self.summary(prop)["recommendation"], "approve")

    def test_the_authors_opinion_loses_the_top_but_stays_on_the_card(self):
        prop = self.proposal(objection="It may hide a real second order.")
        self.ask(prop, replies(REJECT), self.never)
        card = proposal_review.card(prop)
        self.assertIn("Original opinion  approve — The author saw it happen.", card)
        self.assertIn("It may hide a real second order.", card)

    def test_the_card_says_whose_benefit_and_objection_each_one_is(self):
        prop = self.proposal(objection="It may hide a real second order.")
        long = "This reviewer explains at length what the report would leave out. " * 4
        self.ask(prop, replies(dict(REJECT, benefit=long)), self.never)
        below = proposal_review.card(prop).split("\n\n", 1)[1]
        self.assertIn("Benefit in the original opinion  The total will be right.", below)
        self.assertIn("Objection in the original opinion  It may hide a real second order.", below)
        self.assertNotIn("Full benefit  The total will be right.", below)
        self.assertIn("Full benefit  " + long.strip(), below)

    def test_an_agreeing_reviewer_does_not_erase_the_authors_opinion(self):
        prop = self.proposal()
        self.ask(prop, replies(APPROVE), self.never)
        self.assertIn("Original opinion  approve — The author saw it happen.", proposal_review.card(prop))

    def test_an_engine_check_beats_an_approval_from_any_vendor(self):
        changed = self.proposal()
        changed["change"] = {"mode": "append", "store": "another-store", "files": {"SKILL.md": BODY},
                             "base": {"SKILL.md": "0" * 64}}
        failed = self.proposal(why="The test failed. Expected 2 records, got 0.")
        failed_reviewed = self.proposal()
        failed_reviewed.update(
            context={"author": "writer-17", "language": "en", "work": [],
                     "evidence": "The test failed. Expected 2 records, got 0."},
            review=dict(REJECT, case_id="x", reviewer="judge-42", why="The test failed. Expected 2 records, got 0."))
        for name, prop in (("changed", changed), ("failed", failed), ("reviewed", failed_reviewed)):
            with self.subTest(name):
                before = self.summary(dict(prop, status="pending"))
                self.assertEqual(before["recommendation"], "reject")
                with mock.patch.object(so, "read", return_value={
                        "state": "done", "reviewer": "codex", "relation": so.OTHER, "opinion": dict(APPROVE)}):
                    after = self.summary(prop)
                self.assertEqual((after["recommendation"], after["reason"]), ("reject", before["reason"]))
                self.assertIn("check made by Skill-Forge", after["second_opinion"]["note"])

    def test_a_later_edit_to_the_same_program_beats_an_approval_too(self):
        prop = self.proposal(outcome_script_id="x")
        self.ask(prop, replies(APPROVE), self.never)
        with mock.patch.object(proposal_review.task_reviews, "related_edit", return_value="other-slug"):
            summary = self.summary(prop)
        self.assertEqual(summary["recommendation"], "reject")
        self.assertIn("other-slug", summary["reason"])

    def test_the_same_vendor_can_only_lower_a_recommendation(self):
        low = self.proposal(recommendation="reject", reason="There is no proof.")
        self.ask(low, unavailable, replies(APPROVE))
        summary = self.summary(low)
        self.assertEqual((summary["recommendation"], summary["reason"]), ("reject", "There is no proof."))
        self.assertIn("not enough to change", summary["second_opinion"]["note"])

        agrees = self.proposal()
        self.ask(agrees, unavailable, replies(APPROVE))
        summary = self.summary(agrees)
        self.assertEqual((summary["recommendation"], summary["source"]), ("approve", "agent"))
        self.assertIn("also recommends approval", summary["second_opinion"]["note"])

        lowered = self.proposal(reason="Another reason.")
        self.ask(lowered, unavailable, replies(REJECT))
        summary = self.summary(lowered)
        self.assertEqual(summary["recommendation"], "reject")
        self.assertIn("same vendor", summary["second_opinion"]["note"])

    def test_an_unknown_author_gets_the_same_limit(self):
        low = self.proposal("", recommendation="reject", reason="There is no proof.")
        self.ask(low, self.never, replies(APPROVE))
        self.assertEqual(self.summary(low)["recommendation"], "reject")
        high = self.proposal("")
        self.ask(high, self.never, replies(REJECT))
        self.assertEqual(self.summary(high)["recommendation"], "reject")

    def test_without_an_opinion_the_card_says_so_and_keeps_the_recommendation(self):
        prop = self.proposal()
        self.assertIn("has not been challenged", self.summary(prop)["second_opinion"]["note"])
        base = {"reviewer": "codex", "relation": so.OTHER, "opinion": None}
        for record, words in ((dict(base, state="running"), "is challenging this proposal"),
                              (dict(base, state="failed", failure="quota"), "ran out"),
                              (dict(base, state="failed", failure="deadline"), "in time")):
            with self.subTest(words), mock.patch.object(so, "read", return_value=record):
                summary = self.summary(prop)
            self.assertIn(words, summary["second_opinion"]["note"])
            self.assertEqual((summary["recommendation"], summary["reason"]), ("approve", "The author saw it happen."))

    def test_a_return_date_is_shown_until_it_passes(self):
        prop = self.proposal()
        record = {"state": "failed", "reviewer": "codex", "relation": so.OTHER, "opinion": None, "failure": "quota"}
        future = time.time() + 86400
        with mock.patch.object(so, "read", return_value=dict(record, returns=future)):
            self.assertIn(time.strftime("%Y-%m-%d", time.localtime(future)), self.summary(prop)["second_opinion"]["note"])
        with mock.patch.object(so, "read", return_value=dict(record, returns=1.0)):
            note = self.summary(prop)["second_opinion"]["note"]
        self.assertNotIn("1970", note)
        self.assertNotIn("1969", note)
        self.assertIn("has not run again", note)

    def test_portuguese_cards_are_portuguese(self):
        prop = self.proposal(language="pt-BR")
        self.assertIn("Nenhum outro modelo contestou", self.summary(prop)["second_opinion"]["note"])
        self.ask(prop, replies(REJECT), self.never)
        card = proposal_review.card(prop)
        self.assertIn("(segunda opinião)", card)
        self.assertIn("Parecer original  aprovar — ", card)
        self.assertIn("Principal objeção", card)

    def test_a_decided_proposal_keeps_the_card_the_person_voted_on(self):
        prop = self.proposal()
        self.ask(prop, replies(REJECT), self.never)
        decided = dict(prop, status="accepted")
        self.assertEqual(self.summary(decided)["recommendation"], "approve")
        self.assertNotIn("second_opinion", self.summary(decided))

    def test_when_it_is_off_the_card_stays_as_it_was(self):
        os.environ["SKILLFORGE_SECOND_OPINION"] = "off"
        self.assertNotIn("second_opinion", self.summary(self.proposal()))

    def test_an_unproven_benefit_is_flagged_as_missing_evidence(self):
        prop = self.proposal()
        self.ask(prop, replies(dict(REJECT, utility="unknown", based_on=[])), self.never)
        self.assertTrue(self.summary(prop)["insufficient_evidence"])


class Record(Case):
    def test_the_opinion_is_bound_to_the_exact_proposal(self):
        prop = self.proposal()
        record = self.ask(prop, replies(REJECT), self.never)
        self.assertEqual((record["state"], record["reviewer"], record["relation"], record["model"]),
                         ("done", "codex", so.OTHER, "model-x"))
        self.assertEqual(so.read(prop), record)
        for key, value in (("text", "Something else."), ("title", "Other"), ("slug", "another"),
                           ("change", {"files": {}, "mode": "append"})):
            self.assertIsNone(so.read(dict(prop, **{key: value})), key)

    def test_saving_an_opinion_leaves_the_proposal_and_the_ledger_alone(self):
        out = self.run_py("session_learning.py", "--propose", "--skill", "orders", "--title", "Count once",
                          "--text", "Count each order number once.", "--why", "One order was counted twice.")
        self.assertEqual(out.returncode, 0, out.stderr)
        target, = (self.data / "state" / "proposals").glob("*.json")
        before = target.read_bytes()
        self.ask(engine._load_proposals()[0], self.never, replies(REJECT))
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(engine.verify_chain()[0], [])
        self.assertIn("Recommendation  REJECT", self.run_py("session_learning.py", "--show", target.stem).stdout)

    def test_no_quota_falls_back_and_keeps_the_reason(self):
        def no_quota(_prompt, _schema):
            raise so.Unavailable("quota", time.time() + 86400)
        prop = self.proposal()
        record = self.ask(prop, no_quota, replies(REJECT))
        self.assertEqual((record["reviewer"], record["relation"], record["failure"]), ("claude", so.SAME, "quota"))
        self.assertIn("ran out", so.for_card(prop, "approve", False, False)["note"])

    def test_every_reviewer_can_fail(self):
        record = self.ask(self.proposal(), unavailable, unavailable)
        self.assertEqual((record["state"], record["opinion"]), ("failed", None))

    def test_a_finished_opinion_from_another_vendor_is_final(self):
        prop = self.proposal()
        first = self.ask(prop, replies(REJECT), self.never)
        self.age(prop, 10 * 86400)
        self.assertEqual(self.ask(prop, self.never, self.never)["opinion"], first["opinion"])

    def test_a_fallback_waits_for_the_quota_to_return(self):
        def no_quota(_prompt, _schema):
            raise so.Unavailable("quota", 9e12)
        prop = self.proposal()
        self.ask(prop, no_quota, replies(REJECT))
        self.assertFalse(so.due(so.read(prop), now=8e12))
        self.assertTrue(so.due(so.read(prop), now=9.1e12))

    def test_a_later_failure_never_erases_a_finished_opinion(self):
        prop = self.proposal()
        self.ask(prop, unavailable, replies(REJECT))
        self.age(prop, 3700)
        # The fallback is not asked again: the same vendor already answered.
        record = self.ask(prop, unavailable, self.never)
        self.assertEqual((record["state"], record["relation"], record["opinion"]["recommendation"]),
                         ("done", so.SAME, "reject"))
        self.assertEqual(so.read(prop)["opinion"]["recommendation"], "reject")

    def test_a_finished_opinion_stays_on_the_card_while_another_vendor_is_asked(self):
        prop = self.proposal()
        self.ask(prop, unavailable, replies(REJECT))
        self.age(prop, 3700)

        def codex(_prompt, _schema):
            self.assertEqual(so.read(prop)["state"], "done")
            raise so.Unavailable("deadline")
        self.ask(prop, codex, self.never)

    def test_another_vendor_replaces_the_fallback_when_it_returns(self):
        prop = self.proposal()
        self.ask(prop, unavailable, replies(REJECT))
        self.age(prop, 3700)
        record = self.ask(prop, replies(APPROVE), self.never)
        self.assertEqual((record["reviewer"], record["relation"], record["opinion"]["recommendation"]),
                         ("codex", so.OTHER, "approve"))

    def test_a_lasting_failure_waits_longer_each_time_and_stops_after_four_rounds(self):
        calls = []

        def bad(_prompt, _schema):
            calls.append(1)
            raise so.Unavailable("format")
        prop = self.proposal()
        self.ask(prop, bad, bad)
        self.ask(prop, bad, bad)
        self.assertEqual(len(calls), 2)
        self.age(prop, 3700)
        self.ask(prop, bad, bad)
        self.assertEqual(len(calls), 4)
        self.age(prop, 3700)  # the second wait is six hours
        self.ask(prop, bad, bad)
        self.assertEqual(len(calls), 4)
        for _ in range(8):
            self.age(prop, 10 * 86400)
            self.ask(prop, bad, bad)
        self.assertEqual(len(calls), 8)

    def test_an_antigravity_proposal_challenged_by_claude_still_waits_for_codex(self):
        prop = self.proposal("antigravity")
        self.ask(prop, unavailable, replies(REJECT))
        self.age(prop, 3700)
        self.assertTrue(so.due(so.read(prop)))
        self.assertEqual(self.ask(prop, replies(REJECT), self.never)["reviewer"], "codex")

    def test_an_interrupted_run_does_not_look_busy_forever(self):
        prop = self.proposal()

        def dies(_prompt, _schema):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.ask(prop, dies, self.never)
        self.assertEqual(so.read(prop)["state"], "running")
        self.assertFalse(so.due(so.read(prop)))
        self.age(prop, 3 * so._DEADLINE_S + 5)
        self.assertEqual((so.read(prop)["state"], so.read(prop)["failure"]), ("failed", "interrupted"))

    def test_a_tampered_or_foreign_record_counts_as_absent(self):
        prop = self.proposal()
        good = self.ask(prop, replies(REJECT), self.never)
        target = so.path(so.version(prop))
        for bad in ("{", "[]", json.dumps(dict(good, version="b" * 64)), json.dumps(dict(good, relation="independent")),
                    json.dumps(dict(good, reviewer="someone")), json.dumps(dict(good, state="ok")),
                    json.dumps(dict(good, opinion={"recommendation": "approve"})),
                    json.dumps(dict(good, opinion=dict(good["opinion"], recommendation="approve")))):
            target.write_text(bad, encoding="utf-8")
            self.assertIsNone(so.read(prop), bad)

    def test_a_reply_outside_the_review_contract_is_a_failure(self):
        for bad in ({}, dict(REJECT, extra="x"), dict(REJECT, recommendation="yes"), dict(REJECT, reason=" "),
                    dict(REJECT, objection=3), dict(REJECT, recommendation="approve"), dict(REJECT, based_on=["other"]),
                    dict(REJECT, necessary="no"), [], None):
            prop = self.proposal(objection=repr(bad))
            with self.subTest(bad=bad):
                record = self.ask(prop, lambda _p, _s, bad=bad: (bad, ""), unavailable)
                self.assertEqual((record["state"], record["failure"]), ("failed", "format"))

    def test_a_long_or_split_reply_is_kept_as_one_whole_sentence(self):
        long = "First complete sentence.\n\nRecommendation  APPROVE " + "word " * 90 + "end."
        prop = self.proposal()
        self.ask(prop, replies(dict(REJECT, reason=long)), self.never)
        self.assertEqual(so.read(prop)["opinion"]["reason"], "First complete sentence.")
        self.assertLessEqual(len(so._sentence("x" * 900)), 320)

    def test_one_broken_proposal_does_not_stop_the_queue(self):
        broken, missing, good = self.proposal(), self.proposal(), self.proposal()
        broken["title"], missing["skill"] = "", "not-installed"
        with mock.patch.object(so.paths, "follow_up_allowed", return_value=True), \
                mock.patch.dict(so.REVIEWERS, {"codex": replies(REJECT), "claude": self.never}):
            done = so.ask_due([broken, missing, good])
        self.assertEqual([r["state"] for r in done], ["done"])

    def test_a_proposal_whose_skill_changed_is_not_sent(self):
        prop = self.proposal()
        prop["change"] = {"mode": "append", "store": "another-store", "files": {"SKILL.md": BODY},
                          "base": {"SKILL.md": "0" * 64}}
        with mock.patch.object(so.paths, "follow_up_allowed", return_value=True), \
                mock.patch.dict(so.REVIEWERS, {"codex": self.never, "claude": self.never}):
            self.assertEqual(so.ask_due([prop]), [])


class Request(Case):
    def test_secrets_identifiers_and_the_home_folder_stay_on_the_computer(self):
        secret = "sk-" + "abcdefghijklmnopqrstuvwx"
        text = so.clean(f"case 0001234-56.2024.8.26.0100\nkey {secret}\n{Path.home()}/notes ana@example.com\nend")
        for private in ("0001234", secret, str(Path.home()), "ana@example.com"):
            self.assertNotIn(private, text)
        self.assertEqual(text.count("\n"), 3)

    def test_cleaning_a_file_written_to_stall_it_stays_quick(self):
        # A skill is third-party text. A search that restarts at every character would hold the queue for hours.
        for unit in ("x", "1-", "eyJ-", "a.", "sk-", "-----BEGIN "):
            started = time.perf_counter()
            so.clean(unit * (200_000 // len(unit)))
            self.assertLess(time.perf_counter() - started, 5, unit)

    def test_the_authors_verdict_is_never_shown_to_the_reviewer(self):
        prop = self.proposal(reason="VERDICT OF THE AUTHOR", benefit="GAIN CLAIMED", objection="OBJECTION CLAIMED")
        prompt, _, _, _ = so.request(prop)
        self.assertIn("A report counted one order twice.", prompt)
        for opinion in ("VERDICT OF THE AUTHOR", "GAIN CLAIMED", "OBJECTION CLAIMED"):
            self.assertNotIn(opinion, prompt)

    def test_the_installed_skill_and_the_edit_go_along_without_fingerprints(self):
        prop = self.proposal()
        prop["change"] = {"mode": "append", "store": "STORE-ID", "base": {"SKILL.md": "BASE-ID"},
                          "files": {"SKILL.md": BODY + "\nCount each order number once.\n"}, "tested": "Six rows, four orders."}
        prompt, _, _, _ = so.request(prop)
        case = json.loads(prompt.split("\nDATA\n", 1)[1])
        self.assertEqual(case["current_skill"], BODY)
        self.assertEqual(case["case"]["edit"]["files"], prop["change"]["files"])
        self.assertIn("Six rows, four orders.", prompt)
        self.assertNotIn("STORE-ID", prompt)
        self.assertNotIn("BASE-ID", prompt)

    def test_long_material_is_cut_and_the_reviewer_is_told(self):
        self.skill.write_text(BODY + "x" * 100_000, encoding="utf-8")
        prop = self.proposal()
        prop["text"] = "y" * 50_000
        prompt, _, _, _ = so.request(prop)
        self.assertLess(len(prompt), 100_000)
        self.assertIs(json.loads(prompt.split("\nDATA\n", 1)[1])["cut"], True)

    def test_a_free_text_reason_with_several_lines_can_still_be_reviewed(self):
        prop = self.proposal(why="First line.\nSecond line.\n" + "z" * 2000)
        self.assertEqual(self.ask(prop, replies(REJECT), self.never)["state"], "done")

    def test_a_selected_context_is_the_one_the_reviewer_sees(self):
        prop = self.proposal()
        ref = "graph-0123456789abcdef"
        prop["context"] = {"author": "writer-17", "language": "pt-BR", "evidence": "The import ran twice.",
                           "work": [{"ref": ref, "fact": "The importer updates the stock."}]}
        prompt, schema, _, _ = so.request(prop)
        self.assertIn("The importer updates the stock.", prompt)
        self.assertEqual(schema["properties"]["based_on"]["items"]["enum"], [ref, "task"])


@unittest.skipIf(os.name == "nt", "the stand-ins are POSIX scripts")
class Programs(Case):
    """The real command line, environment and output parsing, against stand-ins."""

    def setUp(self):
        super().setUp()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.seen = self.home / "seen.json"
        os.environ.update(PATH=str(self.bin), CLAUDECODE="1", PRIVATE_TOKEN="private")
        extra = mock.patch.object(so, "_EXTRA_PATH", ())
        extra.start()
        self.addCleanup(extra.stop)

    def program(self, name, body):
        path = self.bin / name
        path.write_text(f"#!{sys.executable}\nimport json, os, sys, time\nargs = sys.argv[1:]\n"
                        f"open({str(self.seen)!r}, 'w').write(json.dumps([args, sys.stdin.read(), dict(os.environ), os.getcwd()]))\n"
                        + body, encoding="utf-8")
        path.chmod(0o700)

    def test_codex_runs_isolated_and_reports_its_model(self):
        self.program("codex", "print('model: gpt-x', file=sys.stderr)\n"
                     f"open(args[args.index('--output-last-message') + 1], 'w').write({json.dumps(json.dumps(REJECT))})\n")
        reply, model = so._codex("PROMPT", so._schema(["task"]))
        self.assertEqual((reply, model), (REJECT, "gpt-x"))
        args, prompt, env, cwd = json.loads(self.seen.read_text(encoding="utf-8"))
        self.assertEqual((args[0], args[-1], prompt), ("exec", "-", "PROMPT"))
        self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
        for flag in ("--ignore-user-config", "--ephemeral", "skills.include_instructions=false"):
            self.assertIn(flag, args)
        for feature in ("shell_tool", "unified_exec", "apps", "plugins", "hooks"):
            self.assertEqual(args[args.index(feature) - 1], "--disable")
        self.assertFalse({"PRIVATE_TOKEN", "CLAUDECODE", "SKILLFORGE_DATA"} & set(env))
        self.assertNotEqual(Path(cwd), Path.cwd())

    def test_claude_runs_without_tools_or_customizations(self):
        envelope = {"is_error": False, "structured_output": REJECT, "modelUsage": {"claude-y": {}}}
        self.program("claude", f"print({json.dumps(json.dumps(envelope))})\n")
        self.assertEqual(so._claude("PROMPT", so._schema(["task"])), (REJECT, "claude-y"))
        args, prompt, env, _ = json.loads(self.seen.read_text(encoding="utf-8"))
        self.assertEqual(prompt, "PROMPT")
        self.assertEqual(args[args.index("--tools") + 1], "")
        for flag in ("--safe-mode", "--strict-mcp-config", "--no-session-persistence"):
            self.assertIn(flag, args)
        self.assertFalse({"PRIVATE_TOKEN", "CLAUDECODE"} & set(env))

    def test_a_used_up_plan_is_recognized_with_its_date(self):
        self.program("codex", "print('ERROR: You have hit your usage limit. Visit x or try again at Dec 26th, 2026 7:20 PM.', "
                     "file=sys.stderr)\nsys.exit(1)\n")
        with self.assertRaises(so.Unavailable) as caught:
            so._codex("PROMPT", so._schema(["task"]))
        self.assertEqual(caught.exception.reason, "quota")
        self.assertEqual(time.strftime("%Y-%m-%d %H:%M", time.localtime(caught.exception.returns)), "2026-12-26 19:20")
        self.program("claude", "print(json.dumps({'is_error': True, 'result': 'Claude AI usage limit reached'}))\nsys.exit(1)\n")
        with self.assertRaises(so.Unavailable) as caught:
            so._claude("PROMPT", so._schema(["task"]))
        self.assertEqual(caught.exception.reason, "quota")

    def test_a_missing_program_or_a_broken_reply_is_a_closed_reason(self):
        for call in (so._codex, so._claude):
            with self.assertRaises(so.Unavailable) as caught:
                call("PROMPT", so._schema(["task"]))
            self.assertEqual(caught.exception.reason, "unavailable")
        self.program("codex", "open(args[args.index('--output-last-message') + 1], 'w').write('{')\n")
        with self.assertRaises(so.Unavailable) as caught:
            so._codex("PROMPT", so._schema(["task"]))
        self.assertEqual(caught.exception.reason, "format")
        self.program("claude", "print('not json PRIVATE')\n")
        with self.assertRaises(so.Unavailable) as caught:
            so._claude("PROMPT", so._schema(["task"]))
        self.assertNotIn("PRIVATE", str(caught.exception))

    def test_the_deadline_also_ends_the_children(self):
        started = time.time()
        with mock.patch.object(so, "_DEADLINE_S", 1), self.assertRaises(so.Unavailable) as caught:
            so._run(["/bin/sh", "-c", "/bin/sleep 8 & /bin/sleep 8"], "", self.home)
        self.assertEqual(caught.exception.reason, "deadline")
        self.assertLess(time.time() - started, 6)


class Launch(Case):
    @mock.patch.object(engine.paths, "follow_up_allowed", lambda: True)
    def test_a_saved_proposal_starts_the_follow_up_with_the_same_folders(self):
        with mock.patch.object(engine.subprocess, "Popen") as popen, mock.patch.object(engine, "_load_proposals", return_value=[self.proposal()]):
            self.assertTrue(engine._follow_pending())
        args, kwargs = popen.call_args
        self.assertEqual(args[0][-1], "--follow-up")
        self.assertEqual(kwargs["env"]["SKILLFORGE_STORE"], str(self.skill.parent.parent.resolve()))
        self.assertIs(kwargs["stdout"], subprocess.DEVNULL)

    @mock.patch.object(engine.paths, "follow_up_allowed", lambda: True)
    def test_nothing_starts_when_both_features_are_off_or_nothing_is_pending(self):
        with mock.patch.object(engine.subprocess, "Popen", side_effect=AssertionError):
            with mock.patch.object(engine, "_load_proposals", return_value=[dict(self.proposal(), status="accepted")]):
                self.assertFalse(engine._follow_pending())
            os.environ["SKILLFORGE_SECOND_OPINION"] = "off"
            with mock.patch.object(engine, "_load_proposals", return_value=[self.proposal()]):
                self.assertFalse(engine._follow_pending())

    @mock.patch.object(engine.paths, "follow_up_allowed", lambda: True)
    def test_a_process_that_cannot_start_never_breaks_the_caller(self):
        with mock.patch.object(engine.subprocess, "Popen", side_effect=OSError("busy")), \
                mock.patch.object(engine, "_load_proposals", return_value=[self.proposal()]):
            self.assertFalse(engine._follow_pending())

    def test_saving_reviewing_and_starting_a_session_follow_the_queue(self):
        for argv, stdin in ((["--propose", "--skill", "orders", "--title", "Count once", "--text", "Count each order once.",
                              "--suggestion-only"], ""),
                            (["--use", "--skill", "orders"], ""),
                            (["--cc-start"], "{}"), (["--cc-stop"], "{}"),
                            (["--agy-invocation"], '{"conversationId": "c", "invocationNum": 0, "lastUserInput": "count"}'),
                            (["--agy-stop"], '{"conversationId": "c"}'), (["--hermes-stop"], "{}")):
            with self.subTest(argv=argv[0]), mock.patch.object(engine, "_follow_pending") as follow, \
                    mock.patch.object(engine, "_read_stdin_json", return_value=json.loads(stdin or "{}")), \
                    mock.patch("builtins.print"):
                self.assertEqual(engine.main(argv), 0)
            follow.assert_called_once_with()

    def test_reading_the_queue_starts_nothing(self):
        with mock.patch.object(engine, "_follow_pending", side_effect=AssertionError), mock.patch("builtins.print"):
            self.assertEqual(engine.main(["--pending"]), 0)

    @mock.patch.object(engine.paths, "follow_up_allowed", lambda: True)
    def test_the_follow_up_asks_first_and_then_shows_the_notice(self):
        order = []
        prop = self.proposal()
        with mock.patch.object(engine, "_pending_intact", return_value=[prop]), \
                mock.patch.object(engine.second_opinion, "ask_due", side_effect=lambda items: order.append(items) or []), \
                mock.patch.object(engine.mac_notice, "show", side_effect=lambda queue: order.append(queue())):
            self.assertEqual(engine.main(["--follow-up"]), 0)
        self.assertEqual(order, [[prop], [prop]])

    def test_a_queue_that_differs_from_the_ledger_is_never_sent(self):
        out = self.run_py("session_learning.py", "--propose", "--skill", "orders", "--title", "Count once",
                          "--text", "Count each order number once.", "--suggestion-only")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(len(engine._pending_intact()), 1)
        target, = (self.data / "state" / "proposals").glob("*.json")
        target.write_text(target.read_text(encoding="utf-8").replace("each order", "every order"), encoding="utf-8")
        self.assertEqual(engine._pending_intact(), [])


if __name__ == "__main__":
    unittest.main()
