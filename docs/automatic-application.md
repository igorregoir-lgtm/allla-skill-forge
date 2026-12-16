# Approve once, then check the result

Your agent prepares the exact edit while it still has the task context. It tries the edit on a copy with a concrete example and shares the outcome. You decide. The single-decision command `--decide` waits for the checks, installation, search refresh, link verification and receipt. The interactive `--review` command runs those steps in the background. Both work offline, even after the agent session ends. A recommendation or a request to see the queue leaves the skill unchanged.

## Review in sequence

Run `python3 engine/session_learning.py --review` on macOS or Linux, or `py -3 engine/session_learning.py --review` on Windows. Without IDs the review shows all proposals pending at the start. To pick the order, pass full IDs after `--review`. Repeated, nonpending or unknown IDs stop the review before it starts. Use `--language en` or `--language pt-BR` for labels. The proposed text stays in its original language.

Each card shows the recommendation, edit and any reported test. Enter a full name and a reason of at least ten characters for each approval or rejection. The next card remembers your name. Escape defers one card. Closing the window stops the review. With `--terminal`, use **a** to approve, **r** to reject, **Enter** to defer or **q** to stop. Piped input cannot vote. Ideas without an attached edit still need the working agent.

The local process starts on approval. It can finish after the review closes. Each prepared edit waits its turn, even if two approvals land in the same second. Two paragraphs for the same original skill can be appended in one review if the current file exactly matches the verified output of the preceding append. A full replacement based on an older file stops for inspection. An unrelated edit never gets silently merged.

| To check | Use with `engine/session_learning.py` |
|---|---|
| Decisions and outstanding edits | `--pending --json` shows `background` as `queued` or `running`, and `application_error` on failure. |
| A specific result | `--show SLUG --json` shows the receipt. Only `applied: true` confirms installation. |
| Interrupted work | `--resume` drains queued and interrupted jobs in the foreground using the original data folder, store and log. A later interactive approval also wakes the queue. |
| A failed edit | Resolve the cause before `--retry SLUG`. Other edits can continue. A different edit needs a new proposal. |
| History | `--verify-chain` checks recorded decisions, application events and matching rows in `SKILL-LOG.md`. |

Queued work survives a restart. A process killed during writes can require recovery from backups, as described below. Keep the kit available until the queue is clear. The review window needs Python with Tk and a desktop. On machines without either, use an interactive terminal.

## What the agent tests and what the engine checks

The agent can include a short, non-sensitive example and the observed result with `--tested`. For an instruction tested by walking through an example, label it a simulation. The card and `change.tested` in the local proposal keep this report. The engine does not independently certify it. Use trusted project tests for actual behavior. Never run commands taken from a suggestion.

On approval the engine checks the exact candidate and the files read back from disk. Repeat `--must-contain` and `--must-not-contain` to check required wording and catch obsolete instructions left in `SKILL.md`. Checks use case-sensitive literal text, without interpreting shell commands or regular expressions. A failed check leaves the acceptance on record and the work open. To use the optional independent reviewer, supply the same files, test report and conditions to both `--review-packet` and `--propose`.

**Short form for an existing skill.** A new improvement with `--text` or `--text-from` alone now previews that exact paragraph for addition to the skill. If you are upgrading an integration that sends explanations, use `--instruction` for the separate paragraph or `--suggestion-only` for an idea. Stored proposals from previous versions keep their original meaning. The engine never turns a saved explanation into an edit at decision time.

## A small rehearsal

Use a test directory and synthetic data. The example is for Bash, including Git Bash. On Windows, run Python with the launcher for your installation and use native absolute paths in environment variables. The engine also works directly from PowerShell.

```bash
LAB="$(mktemp -d)"
export SKILLFORGE_DATA="$LAB/data"
export SKILLFORGE_STORE="$LAB/skills"
unset SKILLFORGE_STATE SKILLFORGE_LOG
mkdir -p "$LAB/skills/orders"
cat > "$LAB/skills/orders/SKILL.md" <<'EOF'
---
name: orders
description: Check stock levels after importing online purchases and returns.
---
# Orders
Compare stock before and after a sale.
EOF
python3 engine/session_learning.py --propose --skill orders --title "Check retries" \
  --text "A network retry can count a single sale twice." \
  --instruction "Resend the same order number. Stock should drop exactly once." \
  --tested "Simulation with one sale and a retry. Starting with ten left nine in stock." \
  --must-contain "Stock should drop exactly once." \
  --must-not-contain "Count every retry as a new sale." \
  --benefit "Keep the inventory accurate when a payment request is retried." \
  --recommendation approve --reason "The current check only covers the first request."
python3 engine/session_learning.py --pending
```

Copy the full identifier. The file is still unchanged. Check the proposed paragraph and replace all three placeholders below. Run the decision only if you accept this update to the sample.

```bash
python3 engine/session_learning.py --show "<slug>"
python3 engine/session_learning.py --decide "<slug>" --decision accepted --by "<full name>" --reason "<your reason>"
python3 engine/session_learning.py --show "<slug>" --json
python3 engine/session_learning.py --verify-chain
cat "$SKILLFORGE_STORE/orders/SKILL.md"
cat "$SKILLFORGE_DATA/SKILL-LOG.md"
```

Expect one new paragraph, one log row and three events for creation, acceptance and application. A second decision cannot repeat the update. For a separate rejection trial use `--decision rejected` on a fresh proposal and check that the skill and log stay unchanged. Close the test shell to discard the environment settings.

## Replacing files

For a correction or a new skill use `--change-from change.json` instead of `--instruction`. The JSON holds complete UTF-8 contents for each changed file in one skill. Omitted files survive unchanged. The proposal keeps its own copy. Editing the input JSON afterwards has no effect. Review the full text including any code. If using the optional independent review, supply the same edit at both steps. Keep a private review local.

```json
{
  "files": {
    "SKILL.md": "---\nname: orders\ndescription: Check stock levels after importing online purchases and returns.\n---\n# Orders\nRead [the example](references/retry.md).\n",
    "references/retry.md": "Start with ten items. Submit the same order twice. Expect nine items left.\n"
  }
}
```

For `--kind new` include `SKILL.md` and choose an unused name in an existing store. The supported paths are `SKILL.md`, `references/*.md`, `evals/*.json` and `scripts/*.py`, one directory deep. Use letters, digits, underscores and hyphens for supporting file names. No links, deletions, command fields or paths outside the selected skill. A change may include up to 32 files and 1 MiB of encoded contents. The queue contains the proposed text and files. Keep secrets and unrelated data out of it.

## Where the update goes

Universal installation remembers its store in `$SKILLFORGE_DATA/active-store.json`. A later terminal can approve the proposal from the same kit without exporting `SKILLFORGE_STORE` again. Explicit overrides still win. A decision cannot redirect a prepared edit to a different store. Reinstall after moving the kit. For a native plugin with no tool links, use a writable store that your host loads. The kit refreshes the local search index without creating global links.

For linked stores the installer remembers tool names in `linked-stores.json`. Only the approved skill may get a missing link restored. A conflicting local copy stays intact. Older installations that recorded only the store use existing links to identify connected tools. Rerun the installer to register all destinations if those links have disappeared.

## What happened in a clean install

In a macOS rehearsal on 16 December 2026, a Codex session used an isolated project with a custom skills directory and project rules. A workshop skill counted every row. With A, A and B confirmed and C cancelled, its old rule counted four seats. The agent tested a copy, proposed a replacement that counts unique confirmed codes, and left the original untouched. The test harness simulated one human decision in a separate process.

The result was one applied proposal, one log row, three matching history events and five links to the same file in temporary tool folders. A fresh Codex session then saw seven different records and correctly counted three occupied seats, D, E and G. The link check verified the destinations on disk. The only agent used in these two conversations was Codex.

## Checks and recovery

- Before writing, the engine verifies the queue and the selected store, the original `SKILL.md` and the affected files. It checks the candidate's header, size, bundled script references, Python syntax and JSON. It repeats the checks on the saved bytes. No commands from proposals are run. The approved files must still match after synchronization.
- `--show "<slug>" --json` includes the receipt under `application`. It records checks, verified tool names in `links`, file hashes and the log row fingerprint. `--verify-chain` checks the proposal history and matching log rows. It does not certify that later edits to installed skills were authorized. Local file access and names alone do not authenticate a human. Keep the host's required reviews for shared repositories.
- On an ordinary failed check or write the engine keeps the acceptance, attempts to restore its own writes and records the problem. It will not overwrite a concurrent edit while restoring. Inspect any incomplete restoration and the history before retrying. Each individual file replacement is atomic. A power loss, a failed ledger write or a competing editor can require restoring matching backups. Keep backups of the store, log and queue.
- After resolving a temporary problem, run `python3 engine/session_learning.py --retry "<slug>"`. This reuses the recorded decision and cannot take a different edit. To withdraw an unapplied acceptance, record a rejection. If the proposed contents or base version must change, make a fresh proposal. A recorded automatic plan cannot be closed manually with `--applied`.
- Explicit ideas without edits, missing targets, legacy text-only records and retirements still use the active agent and [skill-creator](../skills/skill-creator/SKILL.md). A standalone legacy decision records the vote and leaves the work visible until implemented and verified. The weekly report is read-only with respect to both queues. Selecting the allla history in that report does not convert Markdown records to native Skill-Forge proposals.
