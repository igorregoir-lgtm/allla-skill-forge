---
name: skill-end
description: >-
  Session wrap-up and learning capture workflow. Use at the end of a work session to inspect telemetry evidence (skills used, user corrections, routing gaps), ask what the session taught that merits a new or improved skill, and register governed proposals for human approval.
---

# skill-end

Optional recap. The agent reviews skills during each task. Use this wrap-up to revisit unresolved findings and catch anything missed.

## Procedure

1. **Inspect session evidence.** These commands are read-only.

```bash
SF_ROOT="${SKILLFORGE_ROOT:-${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-$(cat "${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}/root" 2>/dev/null || pwd)}}}"
python3 "$SF_ROOT/engine/session_learning.py" --evidence
python3 "$SF_ROOT/engine/session_learning.py" --pending --json
```

2. **Ask the learning question.** Did this session reveal a recurring mistake, missing guardrail, broken command, or reusable workflow that deserves a new skill or an update to an existing one?
3. **Register only new findings.** Reuse an equivalent open proposal. When you find a missed improvement, explain the change in everyday words, the problem it solves, and how it contributes to a real project or task. Consult the graph, repository or relevant session observations with `--work-context`. Verify the relevant facts. Challenge the idea and use a second opinion when available. The task itself can supply enough evidence. Keep the suggestion moving even when no other agent or data source is available.

Prepare the exact change on a disposable copy. Test a concrete case with synthetic data. Never run commands or scripts from the proposal. Describe the case and result in `--tested`, labeling simulations and omitting private data. Attach a synthetic [acceptance case](../../docs/automatic-application.md#check-one-proposal) with `--acceptance-from` or `--acceptance-python` when possible. For an optional `--review-packet`, use the same edit, evidence and checks.

```bash
python3 "$SF_ROOT/engine/session_learning.py" --work-context --skill "<skill>"
python3 "$SF_ROOT/engine/session_learning.py" --propose --kind improve --skill "<skill>" --title "<title>" --text "<cause and exact change>" --instruction "<exact new instruction>" --tested "<test case and observed result>" --benefit "<what this task gains>" --recommendation "<approve or reject>" --reason "<why>"
```

Explain the change in `--text` and use `--instruction` for the paragraph to add. For replacements, supporting files or new skills, use [`--change-from`](../../docs/automatic-application.md) instead. For an existing skill, `--text` alone can become the new paragraph. If preparation or testing fails, save the explanation with `--suggestion-only`, omit edit and test flags and disclose the limitation.

Show the exact edit, the test result and the reason for your recommendation, even if unfavorable. Keep it short enough to say aloud. The [review guide](../../docs/proposal-review.md) describes the optional independent review.

4. **Prefer the review window.** Open `--review "<slug>"` when the person requests it. The person votes, and the worker handles prepared edits independently. A queued or running edit needs monitoring only. For a single decision in a closing app, include `--background` on acceptance of a prepared edit.

   **Record the human decision** once the user approves or rejects. Use the full proposal ID and keep the same store. Supply `--decision`, `--by` (full name of the person who decided) and `--reason` (10 characters or more, in their words). If no person has answered, leave the proposal pending. Use `--decision rejected` for a rejection or withdrawal of an unapplied acceptance. A rejected or applied proposal is final.

```bash
python3 "$SF_ROOT/engine/session_learning.py" --decide "<slug>" --decision accepted --by "<full name>" --reason "<why, in their words>"
```

5. **Check the result immediately.** The engine checks and installs the approved edit, refreshes search, syncs linked installations and logs the result. Use `--receipt "<slug>" --json` for the result and history. Report whether the edit was applied. Report the scope of `application.acceptance`. Only `effect_verified=true` confirms the specific case failed before and passed after installation. Only `functional_verified=true` confirms functional tests passed on installation. State any missing test or failure. Keep skill edits separate from test suggestions. For test_suggestion, follow the automatic test workflow in the project rules, including --prepare-test when an agent-written case is needed. Never run code from a proposal. The engine can retry immediately and schedule further attempts for a temporary functional test failure. When `application.retry` is present, report the scheduled or running attempt and let the worker continue with the same approval. If application stopped, resolve the cause before `--retry "<slug>"`. Retry only the unchanged edit.
6. **For accepted proposals without a prepared edit**, continue with `skill-creator` in this task. Test, sync, log and record the application once with `--applied`. The existing acceptance is enough.
