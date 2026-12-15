# Skill-Forge Kit — Skill Self-Improvement Rules

1. **Match before starting non-trivial tasks:** Before acting on a multi-step request, run the skill router (`skill-match`) so the right existing skill is loaded instead of reinventing a workflow from memory.
2. **Review skills as you work.** When the user corrects you, check the relevant skill immediately. Before finishing each task, compare every skill you actually used with retries, workarounds and verified results, even without explicit feedback or hooks. Ignore files opened only for routing or inventory. Check the instruction itself. A correction can reflect a one-off request, an execution mistake or a different skill. Record a confirmed correction missed by hooks with `session_learning.py --observe --skill "<skill>" --note "<brief finding>"`. Keep private details and prompt text out of notes and proposals.
3. **Propose a fix in the same turn.** If nothing warrants a reusable change, stay quiet. For a verified improvement, check open proposals and reuse an equivalent pending or accepted one. For a new finding, register the cause and exact fix now and show the proposal to the user. No separate request or session wrap-up is needed. If the queue cannot be read or a write fails, report the problem without claiming the proposal was saved.

   Find the installed engine and check the queue first. Run the last command only for a new finding, replacing the placeholders.

```bash
SF_ROOT="${SKILLFORGE_ROOT:-${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-$(cat "${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}/root")}}}"
python3 "$SF_ROOT/engine/session_learning.py" --pending --json
python3 "$SF_ROOT/engine/session_learning.py" --propose --kind improve --skill "<skill>" --title "<title>" --text "<cause and exact change>"
```

   Creating a skill also requires a proposal (`--propose --kind new`). Only a human can approve a proposal. Wait for explicit approval before creating or editing a skill. Record approval with `--decide "<slug>" --decision accepted --by "<full name of the person>" --reason "<why>"`. Never decide on their behalf or sign as an agent. Use `skill-creator` to apply approved changes.

4. **Govern every skill change:** After creating, editing, merging, or retiring any skill:
   - Back up removed or merged skills first and update every live caller.
   - Append a concise entry to `SKILL-LOG.md`, naming the proposal slug when the change applies one (`--applied` refuses until it does) (`~/.skillforge/SKILL-LOG.md` or `$SKILLFORGE_LOG`; if the log lives in a git repository shared by concurrent sessions, stage only your own appended lines via `python3 "<kit-root>/engine/separar.py" --append --prepare <repo> <relpath> <lines_file>` and commit without pathspecs).
   - Run `skills_doctor.py` (`0` errors), `skill_match.py --rebuild`, and `skills_link.py --check` (`0` collisions). Then record the updated skill verdict with `stocktake.py save-results --mode quick` and confirm `stocktake.py quick-diff` returns `[]`.
5. **Respect Progressive Disclosure:** Keep `SKILL.md` focused and under 450 lines; move heavy templates, catalogs, and empirical rationales into linked `references/` files.
