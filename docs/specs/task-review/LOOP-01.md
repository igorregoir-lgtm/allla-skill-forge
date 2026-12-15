# Review skills during the task

## 1. Observation

The correction hook deferred review until a session recap. A skill that caused
an avoidable retry could go unexamined when the user never requested a recap.

## 2. Plan

The working agent should check each skill it actually used before finishing a
task, even without feedback. A possible correction warrants an immediate check.
Only a confirmed, reusable change warrants a proposal. Approval remains human.

## 3. Changes

| Entry point | Review trigger | Check in the CI test suite |
|---|---|---|
| Claude Code | Context after a skill invocation | `test_task_review.TaskReview`, mutation AR2 |
| Antigravity | Initial invocation on user input | `test_task_review.TaskReview`, mutation AR3 |
| Both native integrations | Possible correction on a later prompt | `test_task_review.TaskReview`, mutation AR1 |
| Agents using project instructions | [Project rules](../../../rules/AGENTS.md) and recorded observations | `test_task_review.ProjectRules`, mutation AR4 |

The optional recap checks open proposals before adding a missed improvement.
These checks run through unittest discovery and the existing mutation job.

## 4. Verification

Five of the six new tests failed on `238ba8b`. The control for untrusted
skill names already passed. All six passed after the change. The suite
detected all four mutations listed above.

In a temporary project, an agent used a skill with an obsolete positional
argument. It verified the required `--file` argument and saved one pending
proposal without a correction or recap. Repeating the task left one open
proposal and the original skill intact.

## 5. Rationale

The agent has the instructions, retries and verified result. The hook has
only a signal. Creating a proposal from a keyword alone would treat unrelated
feedback as a defect. The tests check delivery of review guidance and the
approval boundary. Actual assessment quality still depends on the agent.
Revisit delivery if a host stops passing review context to the active agent.
