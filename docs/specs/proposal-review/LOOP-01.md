# Explain the value of every skill improvement

## 1. Observation

Skill-Forge 1.8 could suggest a change during a task. The person deciding
needed a short explanation of the change, its practical contribution to the
work they develop, and a reason to approve or reject it.

## 2. Plan

Keep the existing path for proposing, deciding and applying changes. Use the
active project's graph, related repositories and observations from sessions
to find concrete tasks that benefit. One result from the current task can
suffice. Treat a second opinion as optional. See the
[proposal walkthrough](../../proposal-review.md).

## 3. Changes

| Behavior | Implementation | Tests |
|---|---|---|
| Consult graph relationships, then repository hints when needed | `work_sources.inspect_projects` | `test_work_sources` |
| Combine private local hints with skill uses and agent observations | `session_learning.py --work-context` | `test_work_context` |
| Explain a proposal and recommend a decision in the same turn | Project rules and `--propose` | `test_task_review`, `test_work_context` |
| Check optional independent advice against the submitted facts | `proposal_review.packet` and `validate` | `test_proposal_review` |
| Let humans decide either way and retain earlier pending proposals | `--decide`, proposal ledger | `test_decision_gate`, `test_ledger`, `test_proposal_review` |
| Keep project facts out of team reports | Steward bot and global diagnostics | `weekly.test.ts` |

## 4. Verification

An isolated exercise used an order import graph, a separate inventory
reconciliation repository and a simulated session where retrying the same
order deducted stock twice. The agent proposed checking that stock went
from ten to nine on the first order, stayed at nine on a retry and reached
eight for a separate order. The agent recommended approval and the single
proposal stayed pending. The history contained one creation and no decision.

The regression tests also exercise an empty project, an unreadable graph,
a missing usage log, changed references, conflicting recommendations and the
original command with only a title and text. The existing tests for the
decision and application steps still use that original command.

## 5. Rationale

A preference tells us how to phrase the explanation. A task, project or
observed failure tells us what the change could improve. The host agent
makes that assessment. The offline engine cannot establish the meaning of
an arbitrary change from a filename. Its basic guidance identifies the limits
of the available evidence. An optional independent reviewer can challenge
the proposed remedy. Neither the reviewer nor the working agent decides.
