"""Keep the observed-effect decision linked to discoverable behavioral tests."""

import unittest
from pathlib import Path


def t01_observed_effect(case):
    root = Path(__file__).resolve().parents[1]
    decisions = root / "docs/decisions"
    index = (decisions / "INDEX.md").read_text(encoding="utf-8")
    case.assertIn("[ADR-001](ADR-001-observed-effects.md)", index)
    case.assertIn("[T01](../../tests/test_observed_decision.py)", index)
    decision = (decisions / "ADR-001-observed-effects.md").read_text(encoding="utf-8")
    for name in (
        "test_later_effects.Monitoring.test_version_pinned_and_no_data_without_a_comparable_case",
        "test_effect_tracking.Trajectory.test_excludes_unknown_legacy_control_and_different_version_rule_agent_or_store",
        "test_later_effects.Monitoring.test_application_recovery_and_later_recurrence",
    ):
        module, suite, method = name.split(".")
        case.assertIn(f"[{name}](../../tests/{module}.py)", decision)
        cls = getattr(__import__(module), suite)
        case.assertTrue(issubclass(cls, unittest.TestCase))
        case.assertIn(method, unittest.defaultTestLoader.getTestCaseNames(cls))


class ObservedDecision(unittest.TestCase):
    def test_t01_decision_links_live_checks(self):
        t01_observed_effect(self)
