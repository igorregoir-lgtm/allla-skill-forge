---
name: skill-end
description: >-
  Session wrap-up and learning capture workflow. Use at the end of a work session to inspect telemetry evidence (skills used, user corrections, routing gaps), ask what the session taught that merits a new or improved skill, and register governed proposals for human approval.
---

# skill-end

Optional recap. The agent reviews skills during each task. Use this wrap-up to revisit unresolved findings and catch anything missed.

## Procedure

1. **Inspect session evidence** (deterministic, read-only):

```bash
SF_ROOT="${SKILLFORGE_ROOT:-${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-$(cat "${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}/root" 2>/dev/null || pwd)}}}"
python3 "$SF_ROOT/engine/session_learning.py" --evidence
python3 "$SF_ROOT/engine/session_learning.py" --pending
```

2. **Ask the learning question:** Did this session reveal a recurring mistake, missing guardrail, broken command, or reusable workflow that deserves a new skill or an update to an existing one?
3. **Register only new findings.** Reuse matching pending or accepted proposals from the task review. For a new finding, verify the cause against the skill and omit private details. Never edit `SKILL.md` without approval.

```bash
python3 "$SF_ROOT/engine/session_learning.py" --propose \
  --kind improve \
  --skill "<skill-name>" \
  --title "<concise title>" \
  --text "<root cause + exact change proposed>"
```

4. **Record the human decision** once the user approves or rejects. `--decision`, `--by` (full name of the person who decided) and `--reason` (10 characters or more, in their words) are mandatory: a missing one is refused, never read as approval. You never decide: if no person has answered, leave the proposal pending and present it. An acceptance can be withdrawn with `--decision rejected` until it is applied. A rejected or applied proposal is final; to bring the idea back, register a new proposal:

```bash
python3 "$SF_ROOT/engine/session_learning.py" --decide "<slug>" --decision accepted --by "<full name>" --reason "<why, in their words>"
```

5. **Apply accepted proposals via `skill-creator`**, which logs the change in `SKILL-LOG.md` under the proposal slug, then close the loop (requires `status == accepted` and that log row):

```bash
python3 "$SF_ROOT/engine/session_learning.py" --applied "<slug>" --reason "<what changed>"
```
