import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import effect_tracking as t


class Trajectory(unittest.TestCase):
    def setUp(self):
        self.link = dict(
            store="s",
            skill="orders",
            proposal="fix",
            before="a" * 64,
            after="b" * 64,
            at="2026-12-15T00:00:00",
        )
        self.events = []

    def run_case(self, n, result=None, **kw):
        before = n < 0
        event = dict(
            store="s",
            skill="orders",
            agent="hermes",
            session="s",
            task=str(n),
            ts="2026-12-%02dT01:00:00" % (15 + n),
            version=("a" if before else "b") * 64,
            outcome=t.measure("fields", "daily.py", ["x", "y"], result) if result is not None else {},
        )
        self.events.append(dict(event, **kw))

    def report(self):
        return t.compare([self.link], self.events)["items"][0]

    def test_before_after_and_recurrence(self):
        self.run_case(-1, False)
        self.run_case(1, True)
        self.assertEqual(self.report()["status"], "observing")
        self.run_case(2, True)
        self.run_case(3, True)
        self.assertEqual(self.report()["status"], "improved")
        self.run_case(4, False)
        row = self.report()
        self.assertEqual((row["status"], row["before"], row["after"]), ("partial", [1, 1], [1, 4]))
        self.assertEqual(t.follow_up([self.link], self.events, self.events[-1])["proposal"], "fix")
        self.assertIsNone(t.follow_up([self.link], self.events, self.events[1]))

    def test_excludes_unknown_legacy_control_and_different_version_rule_agent_or_store(self):
        self.run_case(-1, False)
        for kw in [
            dict(version=""),
            dict(version="a" * 64),
            dict(store="elsewhere"),
            dict(agent="codex"),
            dict(skill="other"),
            dict(test=True),
            dict(ts="2026-12-14T00:00:00"),
            dict(outcome=t.measure("fields", "other.py", ["x", "y"], True)),
            dict(outcome=t.measure("fields", "daily.py", ["z", "y"], True)),
        ]:
            self.run_case(len(self.events), True, **kw)
        self.run_case(12)
        self.assertEqual(self.report()["after"], [0, 0])
        self.assertNotEqual(self.report()["status"], "improved")

    def test_multiple_runs_in_task_do_not_inflate_success(self):
        self.run_case(-1, False)
        self.run_case(1, False)
        for _ in range(4):
            self.run_case(1, True)
        self.assertEqual(self.report()["after"], [1, 1])
        self.assertEqual(self.report()["status"], "recurring")
        self.assertIsNone(t.follow_up([self.link], self.events, self.events[-1]))

    def test_no_baseline_or_only_praise_is_no_proof(self):
        for i in range(1, 6):
            self.run_case(i, True)
        self.assertEqual(self.report()["status"], "no_evidence")
        self.run_case(6, False)
        self.assertIsNone(t.follow_up([self.link], self.events, self.events[-1]))

    def test_missing_is_not_a_success(self):
        rule = "Required JSON fields: code, date".lower()
        self.assertTrue(t.fields(rule, '{"code":1,"date":3}', "x")["passed"])
        self.assertFalse(t.fields(rule, '{"code":1}', "x")["passed"])
        for raw in ["bad", "[]", '{"code":1,"code":2}', '{"date": NaN}']:
            self.assertFalse(t.fields(rule, raw, "x"))
        self.assertFalse(t.fields(rule + "\n" + rule, "{}", "x"))

    def test_generic_review_is_descriptive_only(self):
        self.run_case(-1, review=True, assessment="suggested")
        for j in range(1, 5):
            self.run_case(j, review=True, assessment="no_change")
        self.run_case(1, review=True, assessment="unknown")
        item = self.report()
        self.assertEqual(item["status"], "no_evidence")
        self.assertEqual(item["reviews"]["hermes"][0]["suggested"], 1)
        self.assertEqual(item["reviews"]["hermes"][1]["no_change"], 3)
        self.assertEqual(item["reviews"]["hermes"][1]["unknown"], 1)

    def test_new_installation_closes_previous_window(self):
        self.run_case(-1, False)
        self.run_case(1, False)
        self.run_case(3, False)
        other = dict(self.link, proposal="later", at="2026-12-17T00:00:00", before="b" * 64, after="c" * 64)
        report = t.compare([other, self.link], self.events)
        self.assertEqual(report["items"][1]["after"], [1, 1])
        self.assertIsNone(t.follow_up([other, self.link], self.events, self.events[-1]))

    def test_other_program_cannot_claim_credit(self):
        self.link["targets"] = t.targets(["scripts/other.py"])
        self.run_case(-1, False)
        self.run_case(1, False)
        self.assertEqual(self.report()["status"], "no_evidence")
        self.assertIsNone(t.follow_up([self.link], self.events, self.events[-1]))
        self.link["targets"] = t.targets(["scripts/daily.py"])
        self.assertEqual(self.report()["status"], "recurring")

    def test_same_task_even_without_prior_outcome_is_not_a_follow_up(self):
        self.run_case(-2, False)
        self.run_case(-1, task="running")
        self.run_case(1, False, task="running")
        self.assertEqual(self.report()["after"], [0, 0])
        self.assertIsNone(t.follow_up([self.link], self.events, self.events[-1]))

    def test_identical_filename_outside_scripts_cannot_claim_a_change(self):
        self.link["targets"] = t.targets(["references/daily.py"])
        self.run_case(-1, False)
        self.run_case(1, False)
        self.assertEqual(self.report()["status"], "no_evidence")

    def test_unversioned_rehearsal_is_not_a_real_missing_review(self):
        self.run_case(-1, review=True, version="", test=True)
        self.assertEqual(t.compare([self.link], self.events)["unversioned_reviews"], 0)
