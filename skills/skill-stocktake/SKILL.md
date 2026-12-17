---
name: skill-stocktake
description: >-
  Fast periodic audit and consolidation workflow for a skill store. Runs sub-second quick-diff scans, evaluates changed or stale skills into Keep, Improve, Update, Merge, or Retire verdicts, and enforces backup, caller cleanup, and doctor verification gates.
---

# skill-stocktake

Keeps a skill library lean and accurate through incremental sub-second audits (`quick-diff`) and safe consolidation.

## Quick Scan Flow

1. **Detect changed skills** against the cached baseline:

```bash
SF_ROOT="${SKILLFORGE_ROOT:-${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-$(cat "${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}/root" 2>/dev/null || pwd)}}}"
python3 "$SF_ROOT/engine/stocktake.py" quick-diff
```

If output is `[]`, stop — nothing changed since the last audit.

2. **Inspect inventory and usage** (`7d` and `30d` counts from local telemetry):

```bash
python3 "$SF_ROOT/engine/stocktake.py" scan --json
```

3. **Evaluate each changed skill** holistically into one verdict: `Keep`, `Improve`, `Update`, `Merge into <target>`, or `Retire`, always writing a concrete, self-contained `reason`.
4. **Persist verdicts atomically** (uses real UTC mtimes from disk; accepts a JSON object keyed by skill name or a list of `{"name", "verdict", "reason"}` objects). The batch is all or nothing: a missing or unknown verdict, an unknown skill name, or a `Merge into <target>` whose target is not another skill in the store refuses the whole batch with exit code `2` and saves nothing. A skill whose folder you already removed is closed with `Retire` or `Merge into <skill>`, which clears it from the baseline:

```bash
cat <<'EOF' | python3 "$SF_ROOT/engine/stocktake.py" save-results --mode quick
{
  "example-skill": {
    "verdict": "Keep",
    "reason": "Verified instructions, scripts, and triggers against current tooling."
  }
}
EOF
```

## Mandatory Consolidation Guardrails

- **Backup and caller sweep before delete:** Back up any `Retire` or `Merge` folder before removing it, search all sibling skills and `AGENTS.md` files for callers, and run `skills_link.py --check` so no global tool retains stale local copies or broken symlinks.
- **Nested `.git` guard:** Never run git mutation commands inside a skill that carries its own nested `.git` folder.
- **No doctor gaming:** Never hide missing host binary warnings by editing `skills_doctor.py`; fix broken CLI invocations, install needed tools, or retire unused niche skills cleanly.
- **Closure:** Append to `SKILL-LOG.md`, rebuild `skill_match.py`, verify `skills_doctor.py` (`0` errors), confirm `skills_link.py --check` (`0` collisions), and verify `stocktake.py quick-diff` returns `[]`.
