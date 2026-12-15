# Approve once, then check the result

An agent prepares the exact edit while it still has the task context. Only the person decides. A named acceptance of a prepared edit triggers checks and installation in that same command, even without a running agent or a network connection. A recommendation has no effect on the files.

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
  --benefit "Keep the inventory accurate when a payment request is retried." \
  --recommendation approve --reason "The current check only covers the first request."
python3 engine/session_learning.py --pending
```

Copy the full identifier. The file is still unchanged. Check the proposed paragraph and replace all three placeholders below. Run the decision only if you accept this update to the sample.

```bash
python3 engine/session_learning.py --show "<slug>"
python3 engine/session_learning.py --decide "<slug>" --decision accepted --by "<full name>" --reason "<your reason>"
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

## Checks and recovery

- Before writing, the engine verifies the queue and the selected store, the original `SKILL.md` and the affected files. It checks the candidate's header, size, bundled script references, Python syntax and JSON. It repeats the checks on the saved bytes. No commands from proposals are run. The active agent separately tests the actual behavior with trusted project tests. A new skill may still need linking in the host.
- `--show "<slug>" --json` includes the receipt under `application`. It records checks, file hashes and the log row fingerprint. `--verify-chain` checks the proposal history and matching log rows. It does not certify that later edits to installed skills were authorized. Local file access and names alone do not authenticate a human. Keep the host's required reviews for shared repositories.
- On an ordinary failed check or write the engine keeps the acceptance, attempts to restore its own writes and records the problem. It will not overwrite a concurrent edit while restoring. Inspect any incomplete restoration and the history before retrying. Each individual file replacement is atomic. A power loss, a failed ledger write or a competing editor can require restoring matching backups. Keep backups of the store, log and queue.
- After resolving a temporary problem, run `python3 engine/session_learning.py --retry "<slug>"`. This reuses the recorded decision and cannot take a different edit. To withdraw an unapplied acceptance, record a rejection. If the proposed contents or base version must change, make a fresh proposal. A recorded automatic plan cannot be closed manually with `--applied`.
- Text-only records, retirements and other formats still use the active agent and [skill-creator](../skills/skill-creator/SKILL.md). A standalone legacy decision records the vote and leaves the work visible until implemented and verified. The weekly report is read-only with respect to both queues. Selecting the allla history in that report does not convert Markdown records to native Skill-Forge proposals.
