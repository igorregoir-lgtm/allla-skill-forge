# ADR-001 · Follow installed changes into later work

Accepted on 2026-12-28 for Skill-Forge 3.0.0.

A passing installation check answers one question about one example. A weekly report needs fresh evidence to tell whether the failure returned.

Record the skill version at use and carry it into the review. Retain old entries as written. Match the installation to observations of the same script, check, agent and store on the relevant versions. Count distinct tasks, including a failure even if a retry succeeds. Show both failures and denominators. Keep missing evidence explicit. Never count silence or praise as a passing check.

A verified recurrence may motivate a single linked proposal as soon as it happens. Leave the vote to the user and keep unrelated proposals moving. The three-task signal describes observations and never controls permissions. See [status definitions](../observed-effects.md).

The normal test suite exercises the review, installation, subsequent tasks, proposal queue and weekly report. Record future policy changes in a new decision, index them and run their tests in the same change.

## Regression coverage

- [test_later_effects.Monitoring.test_version_pinned_and_no_data_without_a_comparable_case](../../tests/test_later_effects.py)
- [test_effect_tracking.Trajectory.test_excludes_unknown_legacy_control_and_different_version_rule_agent_or_store](../../tests/test_effect_tracking.py)
- [test_later_effects.Monitoring.test_application_recovery_and_later_recurrence](../../tests/test_later_effects.py)
