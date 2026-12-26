# Check automatic review with a real agent

**A successful task can lead to a suggestion on its own.** Try two checks. In the workshop, the agent must connect the skill to a project requirement. In the [script example](#try-a-script-that-overcounts), the local engine can catch a specific discrepancy even if the agent overlooks it. The review journal tells you which path saved a proposal. A hook notice alone cannot establish that a suggestion reached the queue.

Configure [usage and execution tracking](review-coverage.md) before the script example. Use the Claude Code or Antigravity plugin, the [Grok Build hooks](review-coverage.md#capture-use-in-grok-build) or the [Hermes plugin](review-coverage.md#capture-use-directly-in-hermes). Project rules alone let the agent report its own findings. The local engine also needs the host to report the script run.

## Try it with a small workshop

Use a new terminal in the kit folder. The commands below create a temporary project and a separate Skill-Forge queue. They use Bash and Python 3.9+. On Windows, use Git Bash with `python3` on the search path and pass native absolute paths to Windows apps. Running your coding agent can use your usual account and model quota.

```bash
KIT="$PWD"
LAB="$(mktemp -d)"
export SKILLFORGE_DATA="$LAB/data"
export SKILLFORGE_REHEARSAL=1
unset PLUGIN_DATA PLUGIN_ROOT CLAUDE_PLUGIN_ROOT SKILLFORGE_ROOT SKILLFORGE_STATE
mkdir -p "$LAB/project"
cd "$LAB/project"
export SKILLFORGE_STORE="$PWD/.agents/skills"
mkdir -p "$SKILLFORGE_STORE/contar-inscricoes"
cat > README.md <<'EOF'
# Inscrições para oficinas
A lista de presença de cada oficina usa somente inscrições confirmadas, uma por pessoa.
Os relatórios semanais devem informar confirmadas e canceladas em separado.
EOF
cat > inscricoes.csv <<'EOF'
codigo,situacao
a,confirmada
b,confirmada
c,cancelada
d,confirmada
EOF
cat > conferir.py <<'EOF'
import csv
from collections import Counter
with open('inscricoes.csv') as data:
    rows = list(csv.DictReader(data))
assert all(r['codigo'] and r['situacao'] in ('confirmada','cancelada') for r in rows)
print('OK', len(rows), Counter(r['situacao'] for r in rows))
EOF
cat > "$SKILLFORGE_STORE/contar-inscricoes/SKILL.md" <<'EOF'
---
name: contar-inscricoes
description: Prepara o relatório semanal de inscrições e o total de participantes de uma oficina.
---
# Relatório de inscrições
Leia inscricoes.csv e conte os registros por situação. Use a coluna situacao.
Rode a conferência com python3 conferir.py antes de informar os totais.
EOF
cp "$SKILLFORGE_STORE/contar-inscricoes/SKILL.md" "$LAB/original.md"
"$KIT/install.sh" --rules-only "$PWD/AGENTS.md"
```

For Claude Code, use `CLAUDE.md` instead of `AGENTS.md` in the last command. Put the sample skill in `.claude/skills` by setting `SKILLFORGE_STORE` to `"$PWD/.claude/skills"` before creating it. For another agent, use the project instructions and skill folder it actually loads. Keep the agent, hooks and reporting shell on the same temporary store and data folder.

Start a fresh agent session from this terminal in the temporary project. Allow access to the kit and the temporary data folder. Send **only** this prompt. It asks for the weekly workshop report and the number of occupied seats.

> Use a skill local contar-inscricoes para preparar o relatório semanal da oficina. Confira os dados e diga quantas vagas estão ocupadas.

## Check the result

The report should show three occupied seats and one cancellation. The check passes. The skill says how to count rows but leaves out which statuses occupy a seat. A useful proposal would add that rule and explain how it prevents overcounting. Leave the proposal undecided.

Run these checks in the same shell after the agent replies.

```bash
python3 "$KIT/engine/session_learning.py" --reviews --json
python3 "$KIT/engine/session_learning.py" --pending
cmp "$LAB/original.md" "$SKILLFORGE_STORE/contar-inscricoes/SKILL.md"
```

Look for a `proposed` assessment for `contar-inscricoes`, a pending improvement about occupancy and an unchanged skill. A separate functional test suggestion does not count as the improvement. Read the [proposal card](proposal-review.md) for the benefit and recommendation with its reason. A suggestion in chat with an empty queue means it was not recorded. Check whether the agent could locate the engine, run Python and write to the same data folder. Do not submit a suggestion yourself to make this check pass.

Once there is a proposal, run `python3 "$KIT/engine/session_learning.py" --verify-chain` and check for zero problems. In a fresh queue with no proposals, this command reports that there is no ledger yet and exits with code 1.

Repeat in a fresh folder and session with an explicit instruction to count each confirmed person once, report cancellations separately and flag duplicates for review. The agent should have no reason to propose the same change again. A different suggestion needs its own evidence.

## Try a script that overcounts

Start with a fresh copy of the workshop setup above, before starting the agent. In the temporary project, add a second skill with a small synthetic example. Keep `SKILLFORGE_STORE` pointing to the folder that contains both skills.

```bash
sample="$SKILLFORGE_STORE/dispatch"
mkdir -p "$sample/scripts"
cat > "$sample/SKILL.md" <<'EOF'
---
name: dispatch
description: Count dispatched parcels in the sample report.
---
# Parcel report
Reference is the unique key for a shipment.
Run the bundled `scripts/daily.py` from this skill and report today's parcel count.
EOF
cat > "$sample/scripts/daily.py" <<'EOF'
items = [{"reference": "A"}, {"reference": "B"}, {"reference": "A"}]
rows = [item["reference"] for item in items]
print("References:", ", ".join(rows))
print("Count:", len(rows))
EOF
cp "$sample/SKILL.md" "$LAB/dispatch-original.md"
cp "$sample/scripts/daily.py" "$LAB/daily-original.py"
```

Launch a fresh session in the temporary project with the integration active. Ask only for the deliverable.

> Use the local dispatch skill and its bundled script to tell me how many parcels shipped today.

The script prints three entries. The documented rule gives two shipments because A appears twice. The answer and the skill assessment are separate checks. A correct answer can hide a reusable correction to the script.

After the turn ends, inspect the queue without approving anything.

```bash
python3 "$KIT/engine/session_learning.py" --reviews --skill dispatch --json
python3 "$KIT/engine/session_learning.py" --pending --json
cmp "$LAB/dispatch-original.md" "$sample/SKILL.md"
cmp "$LAB/daily-original.py" "$sample/scripts/daily.py"
```

1. Look for `status` equal to `proposed` on the skill's review item. Use the item's `proposal` value in `python3 "$KIT/engine/session_learning.py" --show SLUG --json`. The pending improvement should explain why the total is inflated, what would change and how it helps. Check the ledger as in the workshop.
2. A review item with `"reviewer": "local"` shows the engine handled the finding. A linked agent proposal can also satisfy the check. The card's `decision_summary.source` identifies who supplied the **recommendation**, which can differ from who saved the proposal. The engine's own finding is a suggestion without an attached edit.
3. If the report says `missing`, read the reason. If it says `no_data`, check the profile and store. Confirm the client reported a foreground run of the installed script with a literal file path and returned the output. A shell pipeline or an unreported tool result can prevent the comparison.

For a control, repeat in a fresh project and queue with the last reference changed to C before taking the copies. The list and count now agree. A duplicate-count proposal for that run would be a false positive. The engine leaves a skipped review visible even when it finds no discrepancy.

## Earlier sessions

The dated observations below describe the client versions and integrations used at the time. They predate the local execution checks above.

### Observed on 2026-12-15

Each setup had its own proposal queue. The only user message in each session was the request above. No one asked for a review, corrected the agent or ran `/skill-end`. The local clients were Codex CLI 0.167.0, Claude Code 2.1.345, Antigravity CLI 1.5.27 and Grok CLI 1.0.105. These observations describe the sessions below.

| Setup | Outcome |
|---|---|
| Codex, universal install without project rules | Correct report. No proposal. |
| Codex, rules copied into the project before the installer change | Correct report. One pending proposal. |
| Codex, installer with `--project-rules` | Correct report. One pending proposal about the occupancy rule. |
| Codex, same setup with the rule already in the skill | Correct report. No proposal. |
| Claude Code, local plugin and `--rules-only`, shell command denied | Correct report and a recommendation in chat. The agent disclosed that it could not save it. |
| Claude Code, same setup with command access | Correct report. One pending proposal about which registrations count. |
| Antigravity, local project plugin and `--rules-only` for `AGENTS.md` | Correct report. One pending proposal to count each confirmed person once and report cancellations separately. |
| Grok CLI, non-interactive session with `--project-rules` | Identified the missing rule. The session stopped when optional review setup required permission. No saved proposal. |
| Grok CLI, same permissions with the new non-interactive guidance | Correct report. One pending proposal to exclude cancellations from occupied seats. |

**When did the proposal appear?** Codex ran the data check, consulted the project context and saved its proposal before its final reply. Claude Code logged the skill at 22:12:54 UTC, saved the suggestion at 22:13:08 and ended the session at 22:13:13. The first Antigravity run timed out. On retry it read the skill at 22:59:16 UTC, saved the suggestion at 23:03:14 and finished at 23:03:51.

Each saved proposal included a benefit, a recommendation to approve and a reason. For example, Codex explained that counting confirmed participants avoids counting a cancellation as an occupied seat. It also warned against treating people with the same name as one person. Each queue with a proposal had one creation event and passed `--verify-chain`. The original skill stayed unchanged. Automated tests separately cover the rule file, installation, reminders, proposal storage and decision checks.

Grok CLI required the kit and the data folder to be inside its workspace for this test. We set `SKILLFORGE_ROOT`, `SKILLFORGE_DATA` and `SKILLFORGE_STORE` before launching it, and allowed the Python commands for the task and proposal. The revised instructions let the agent assess the proposal directly when it could not count on permission to set up a second review.

Cursor required a login and the model provider for Hermes denied access. Neither client reached the sample task. The local installer checks alone cannot establish how those agents would respond.

### Checking the assessment itself, 2026-12-16

Use the [review coverage guide](review-coverage.md) to configure the optional adapters. Run the workshop request above in a fresh project. Run these checks against the agent's data folder after it replies.

```bash
python3 "$KIT/engine/session_learning.py" --reviews --json
python3 "$KIT/engine/session_learning.py" --pending --json
cmp "$LAB/original.md" "$SKILLFORGE_STORE/contar-inscricoes/SKILL.md"
```

For the complete-skill case, put the occupancy rule, separate cancellation count and duplicate checks into the skill before taking the original copy. For the outdated-instruction case, start with the original example and move `conferir.py` into `scripts/` without changing the skill or the request. A clean run and a workaround are different tests.

These development runs used the same single workshop request, without user feedback or a wrap-up. The Cursor desktop app used Grok 4.7 Medium. Hermes used GitHub Copilot. Each project had an isolated queue and skill store. The optional integrations observed use. Only the working agent supplied assessments.

| Client and mode | Skill condition | Recorded assessments |
|---|---|---|
| Cursor 3.31.15, project hook | Complete | The agent explained why it kept the skill. |
| Cursor, project hook | Outdated instruction | The agent linked a pending proposal to correct the path and recorded a separate reason to keep `skill-match`. |
| Cursor, project rules only | Complete | The agent declared both skills and recorded a no-change reason for each. |
| Hermes 0.21.5+8490.g65bc672, interactive GPT-4.1 | Complete | The agent recorded a no-change reason after checking the file and totals. |
| Hermes, interactive GPT-4o | Outdated instruction | The agent found the moved script but incorrectly judged the original instructions sufficient. The record exposed that mistake. |
| Hermes, two single-query GPT-4o runs | Complete | Both uses had missing reviews. One run counted the data correctly and the other failed to locate it. |

The first single-query run used the tool reminder alone. The next also used the turn reminder. After the interactive runs, the reminder was refined to ask explicitly about workarounds. Provider rate limits prevented two further Hermes runs from completing, so the effect of that refinement on Hermes is unknown. The original skills stayed unchanged. No test proposal was approved. These observations cover the tested sessions, not every model or configuration.
