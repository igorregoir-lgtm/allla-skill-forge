# Skill-Forge Kit — Skill Self-Improvement Rules

1. **Match before starting non-trivial tasks:** Before acting on a multi-step request, run the skill router (`skill-match`) so the right existing skill is loaded instead of reinventing a workflow from memory.
2. **Observe corrections in real time:** Whenever the user corrects a skill-guided action ("wrong", "no, do X instead", "that broke"), record a short note via `session_learning.py --observe --skill <name> --note "..."` rather than silently patching around it.
3. **Never silently rewrite skills:** Propose skill creations or updates via `session_learning.py --propose` (or `/skill-end`) and edit `SKILL.md` only after user approval. Record that approval with `--decide "<slug>" --decision accepted --by "<full name of the person>" --reason "<why>"`; never decide on their behalf and never sign as an agent.
4. **Govern every skill change:** After creating, editing, merging, or retiring any skill:
   - Back up removed or merged skills first and update every live caller.
   - Append a concise entry to `SKILL-LOG.md`, naming the proposal slug when the change applies one (`--applied` refuses until it does) (`~/.skillforge/SKILL-LOG.md` or `$SKILLFORGE_LOG`; if the log lives in a git repository shared by concurrent sessions, stage only your own appended lines via `python3 "<kit-root>/engine/separar.py" --append --prepare <repo> <relpath> <lines_file>` and commit without pathspecs).
   - Run `skills_doctor.py` (`0` errors), `skill_match.py --rebuild`, and `skills_link.py --check` (`0` collisions). Then record the updated skill verdict with `stocktake.py save-results --mode quick` and confirm `stocktake.py quick-diff` returns `[]`.
5. **Respect Progressive Disclosure:** Keep `SKILL.md` focused and under 450 lines; move heavy templates, catalogs, and empirical rationales into linked `references/` files.
