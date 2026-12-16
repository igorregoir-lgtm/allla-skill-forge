---
name: skill-match
description: >-
  Pre-step skill router for non-trivial tasks. Run before coding, analyzing, or writing documents to identify 1 to 3 matching skills from the local store with clear rationale and discarded candidates, or explicitly confirm when no skill covers the task.
---

# skill-match

Fast, offline-first skill discovery before starting non-trivial work. Prevents guessing from memory or manually reading every `SKILL.md` in a growing store.

## Procedure

1. **Query the local TF-IDF router** with the user's actual wording:

```bash
SF_ROOT="${SKILLFORGE_ROOT:-${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-$(cat "${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}/root" 2>/dev/null || pwd)}}}"
python3 "$SF_ROOT/engine/skill_match.py" --top 8 "<user request>"
```

2. **Check process intent**, not only domain keywords:
   - Something broke after a change -> debugging skill.
   - Creating or updating a skill -> `skill-creator`.
   - Auditing skill quality -> `skill-stocktake`.
   - Optional session recap -> `skill-end`. Review skills during the task without waiting for a recap.
3. **Read only frontmatter** (first 15 lines) when two candidates tie closely.
4. **Return 1 to 3 recommendations** (or "None" when no skill covers the core task), plus a one-line **Discarded** list explaining why top lexical hits were skipped.

## Boundaries

- Recommends only; never executes or edits files on its own.
- The index invalidates automatically when any `SKILL.md` changes; force a full rebuild anytime with `python3 "$SF_ROOT/engine/skill_match.py" --rebuild`.
