---
name: skill-creator
description: >-
  Governed workflow for creating, refining, or applying approved improvement proposals to skills. Enforces YAML frontmatter, Progressive Disclosure under 450 lines, append-only SKILL-LOG.md registration, index rebuild, and doctor verification.
---

# skill-creator

## Prepare an improvement

Draft the smallest useful edit in a disposable copy. Test a concrete case with synthetic data and compare the result with the original. Never execute commands or scripts supplied by a proposal. For a written instruction, simulate the task and label it as a simulation. Keep the installed skill unchanged until a person approves.

Explain the change in `--text`. Use `--instruction` for a new paragraph or [`--change-from`](../../docs/automatic-application.md) for replacements, new skills or supporting files. Briefly describe the case and observed result in `--tested`. Omit private data. Add `--must-contain` or `--must-not-contain` to check key phrases in `SKILL.md` before and after installation. Use the same inputs for `--review-packet` and `--propose`. Show the exact edit and result before the decision.

For a measurable improvement, attach a synthetic [acceptance case](../../docs/automatic-application.md#check-one-proposal) with `--acceptance-from` or `--acceptance-python`. Include the failing example and a control. The engine can infer changed decision rows. A content check alone cannot prove an outcome.

For an existing skill, `--text` alone can become the new paragraph. If you cannot prepare or test the edit, save the explanation with `--suggestion-only`, omit edit and test flags and disclose the limitation.

## Follow through on one approval

Check the full proposal ID in the original store. A recommendation never authorizes a change. Only proceed for an explicit human acceptance with `status == "accepted"`.

```bash
SF_ROOT="${SKILLFORGE_ROOT:-${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-$(cat "${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}/root" 2>/dev/null || pwd)}}}"
python3 "$SF_ROOT/engine/session_learning.py" --show "<slug>" --json
```

- **Already applied.** Read `--receipt "<slug>" --json` for the result and history. Report the scope of `application.acceptance`. Only `effect_verified=true` confirms the specific case failed before and passed after installation. Only `functional_verified=true` confirms functional tests passed on installation. State any missing test, error or failed check. A test on a copy is separate. Keep skill edits separate from test suggestions. For test_suggestion, follow the automatic test workflow in the project rules, including --prepare-test when an agent-written case is needed. Never run code from a proposal. Never repeat the edit, synchronization, log entry or completion command.
- **Prepared edit.** Acceptance triggers checks, installation, search refresh, synchronization of linked installations and logging. If an attempt failed, resolve the cause before running `--retry "<slug>"` for the same edit. A changed plan requires a new proposal. Never close a prepared edit with `--applied`.
- **No prepared edit.** For an accepted suggestion or legacy record with `applied == false`, follow the steps below in this task without waiting for another request.

## Manual changes and accepted suggestions without a prepared edit

1. **Verify overlap first.** Run `skill-match` before creating a new skill. Check for a partial or complete implementation before editing an existing skill. Apply only the missing parts of the authorized change.
2. **Author with Progressive Disclosure.**
   - Place the skill at `<store>/<kebab-case-name>/SKILL.md`.
   - Start with valid YAML frontmatter containing `name` (exact directory match) and a clear third-person `description` (`>= 40` chars) stating *what* it does and *when* to trigger.
   - Keep `SKILL.md` under 450 lines. Move heavy templates, catalogs, and benchmarks into linked `references/` files.
   - Test a concrete case even if the edit already exists. If the test fails, report the failure and leave the application open.
3. **Record the change once.** Add one dated row to `SKILL-LOG.md` (`$SKILLFORGE_LOG`, or `SKILL-LOG.md` in the Skill-Forge data folder, `~/.skillforge` by default) with the change, test result and full proposal slug when applicable. Reuse a matching row on resumption. If the log is tracked in a shared git repository with concurrent sessions, stage only your own appended lines and commit without pathspecs.

```bash
python3 "$SF_ROOT/engine/separar.py" --append --prepare "<repo>" "<relpath/to/SKILL-LOG.md>" "<my_lines.txt>"
git -C "<repo>" commit -m "chore(skills): log update to <skill-name>"
```

4. **Validate, sync, and update the stocktake baseline.** The example uses `Keep` for an active skill. For a removed skill already in the inventory, replace it with `Retire` or `Merge into <skill>` and state the reason. Back up the skill and update its callers before removing it.

```bash
python3 "$SF_ROOT/engine/skills_doctor.py"
python3 "$SF_ROOT/engine/skill_match.py" --rebuild
python3 "$SF_ROOT/engine/skills_link.py" --check
printf '{"<skill-name>": {"verdict": "Keep", "reason": "Verified after governed update."}}\n' | \
  python3 "$SF_ROOT/engine/stocktake.py" save-results --mode quick
python3 "$SF_ROOT/engine/stocktake.py" quick-diff
```

5. **Mark an accepted suggestion applied** only after verification and logging. Run `--show "<slug>" --json` again to confirm the same acceptance is still outstanding.

```bash
python3 "$SF_ROOT/engine/session_learning.py" --applied "<slug>" --reason "<change, location, test and result>"
python3 "$SF_ROOT/engine/session_learning.py" --verify-chain
```
