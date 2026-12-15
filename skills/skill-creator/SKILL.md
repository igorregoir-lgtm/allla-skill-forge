---
name: skill-creator
description: >-
  Governed workflow for creating, refining, or applying approved improvement proposals to skills. Enforces YAML frontmatter, Progressive Disclosure under 450 lines, append-only SKILL-LOG.md registration, index rebuild, and doctor verification.
---

# skill-creator

Creates or modifies skills with repeatable quality gates so skills stay sharp, discoverable, and valid across all coding agents.

Before writing, check the full identifier with `engine/session_learning.py --show "<slug>" --json`. Proceed only with an explicit human acceptance (`status == "accepted"`) and `applied == false`. A recommendation leaves the proposal pending, whether favorable or unfavorable. If the proposed change itself has evolved, explain the new change, its benefit to the project and your recommendation before asking for a decision.

A decision on a prepared edit triggers checks, installation and logging in the engine. If already applied, confirm the receipt, run relevant trusted behavioral tests and report the result. Do not repeat the edit, log or completion command. For a failed prepared change, inspect the cause and retry only the unchanged plan after resolving it. A changed plan needs a new review. Use the workflow below immediately for an accepted text-only proposal without requesting another decision.

## Workflow

1. **Verify overlap first:** Run `skill-match` before creating a new skill. Prefer extending an existing skill over adding a duplicate trigger.
2. **Author with Progressive Disclosure:**
   - Place the skill at `<store>/<kebab-case-name>/SKILL.md`.
   - Start with valid YAML frontmatter containing `name` (exact directory match) and a clear third-person `description` (`>= 40` chars) stating *what* it does and *when* to trigger.
   - Keep `SKILL.md` under 450 lines; move heavy templates, catalogs, and benchmarks into linked `references/` files.
3. **Record the change (append-only):** Add one dated row to `SKILL-LOG.md` (`~/.skillforge/SKILL-LOG.md` or `$SKILLFORGE_LOG`). When the change applies a proposal, name its slug in the row: `--applied` refuses until the log names it. If `SKILL-LOG.md` is tracked in a shared git repository with concurrent sessions, stage only your own appended lines and commit without pathspecs:

```bash
SF_ROOT="${SKILLFORGE_ROOT:-${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-$(cat "${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}/root" 2>/dev/null || pwd)}}}"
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

5. **Mark the accepted proposal applied** after verification, whether proposed during the task or at wrap-up.

```bash
python3 "$SF_ROOT/engine/session_learning.py" --applied "<slug>" --reason "<summary>"
```
