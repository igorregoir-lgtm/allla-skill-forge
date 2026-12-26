# Approve once, then check the result

Your agent tries an edit on a copy and shares the outcome. You decide. Skill-Forge 2.16.2 checks a prepared edit against its own example and can also suggest a separate functional test. When a proposal offers Codex and the test is missing, one approval lets Codex write it and Skill-Forge check and register it. The engine runs registered tests on the installed version before recording success. No registered test? You can still approve and apply the edit. The receipt makes that distinction visible.

When the skill is free, the single-decision command `--decide` waits for the first round of checks and returns a receipt. When an earlier approval for the same skill in the same store is running or waiting for a retry, it returns a queued receipt. Check `--receipt SLUG` for the outcome. Other skills can proceed. Interactive `--review` runs the checks in the background. If the first round schedules an [automatic retry](#automatic-retries), an independent worker takes over and the approval command can exit. A recommendation or a request to see the queue leaves the skill unchanged.

Run `python3 engine/session_learning.py --review` to check outstanding installations even if you have no pending votes. After fixing the cause of a failed installation, choose **Retry application** when available. It uses the approval for that exact change. Press Enter to defer. Queued and running installations stay with their worker.

## Recover the installed Hermes profile

An approval window may open under a different user profile. As long as it uses the same Skill-Forge data folder, skills store and log, the kit can find the original Hermes folder and complete the approved work. It checks the folder before asking Codex to write a test and again when syncing. A verified recovery lists `Hermes` in `application.recovered_links` on the JSON receipt.

For an older installation that recorded only agent names, run the updated installer once from the original profile with the same store and data folder. Set `HERMES_HOME` to the full profile path if you use a custom location. If the original folder is missing or has been replaced or redirected, restore the correct folder before running `--retry SLUG`. The approval and any attached test stay on record.

## Review in sequence

Run `python3 engine/session_learning.py --review` on macOS or Linux, or `py -3 engine/session_learning.py --review` on Windows. Without IDs the review shows all proposals pending at the start. To pick the order, pass full IDs after `--review`. Repeated, nonpending or unknown IDs stop the review before it starts. Use `--language en` or `--language pt-BR` for labels. The proposed text stays in its original language.

Each card shows the recommendation, edit and any reported test. The first vote on a computer asks for a full name, and later reviews remember it. A reason is optional, and the record says when nobody wrote one. Escape defers one card. On Windows and Linux, closing the window stops the review. With `--terminal`, use **a** to approve, **r** to reject, **Enter** to defer or **q** to stop. Piped input cannot vote. Ordinary ideas without an attached edit still need the working agent. A test proposal can [offer to have Codex write the missing case](#when-the-agent-could-not-prepare-the-test).

The local process starts on approval. It can finish after the review closes. Each skill in each store has its own approval order, shared by direct decisions, interactive reviews, background workers and retries. While an earlier change waits for its scheduled retry, later changes to that skill wait too. Other skills can proceed. The installer still serializes writes to the shared log and index.

### Combining approvals for one skill

Suppose two proposals start from the same skill. One changes how to check an order number and the other changes the export instructions. You can approve them separately. The kit keeps each decision and checks that every intervening installation belongs to that skill and store. It verifies the local history, receipts, log entries and current file. The new plan binds the original digest, supporting files and permissions. For eligible body edits the kit keeps fingerprints of original lines alongside the reviewed document. It copies each independent edit exactly, without asking an agent to write a new version.

* Paragraph appends and unambiguous edits inside the body of `SKILL.md` can cross a verified chain. When submitting a complete document with `--change-from`, keep the same header and headings. Use the short form for a simple append. A replacement of the whole body, removal, ambiguous anchor, change to another file or older replacement without the required evidence still needs its exact original version.
* A conflicting edit, an unexplained change or a failed check stops the installation and keeps the approval. After resolving a temporary obstacle, use `--retry SLUG` to reuse the decision. A different instruction requires its own decision.
* The candidate and the installed skill must retain the earlier reviewed fragments and pass the applicable earlier assertions and acceptance cases, including controls. Registered functional tests run on the installation. A failed post-installation check restores the previous version and reports any incomplete restoration. Literal text checks alone cannot establish that two instructions agree in meaning. Include a case or an explicit prohibition for behavior that must survive later edits.
* In `--receipt SLUG --json`, `application.resolution` is `consolidated` for a combined update or `already_satisfied` when the exact change is already covered. In the latter case the kit checks the installed version and records the outcome without rewriting the skill. `integrated_with` lists the intervening proposal IDs, `based_on` identifies the actual starting file, and `preserved` reports the earlier checks. An append that extends another approved installation also retains `appended_onto`. A case that passed before application cannot establish a new effect.
* When a combined edit is interrupted before its receipt, the kit can recover an exact installation using the previous receipt’s line fingerprints. The kit stores these for eligible documents of up to 500 lines. It reruns the checks, leaves the installed file untouched and reports `resumed`. A fingerprint alone cannot prove what the earlier version did. If it cannot verify the change, the kit leaves the approval in place and reports the obstacle.

| To check | Use with `engine/session_learning.py` |
|---|---|
| Decisions and outstanding edits | `--pending --json` shows `background` as `queued` or `running`, and `application_error` on failure. See [automatic retries](#automatic-retries) for scheduled work. |
| A specific result | `--receipt SLUG` checks the history and summarizes the result. Add `--json` for tools. |
| Interrupted work | `--resume` drains queued and interrupted jobs in the foreground using the original data folder, store and log. A later interactive approval also wakes the queue. An installation that stopped before its record is found in place and checked again, never written twice; its receipt says `resumed`. If the worker stopped during an active automatic retry, `--resume` records the stop: inspect the installation, then use `--retry SLUG`. |
| A failed edit | Resolve the cause before `--retry SLUG`. Other edits can continue. A different edit needs a new proposal. |
| History | `--verify-chain` checks recorded decisions, application events and matching rows in `SKILL-LOG.md`. |

Queued work survives a restart. A process killed during writes can require recovery from backups, as described below. Keep the kit available until the queue is clear. The review window needs a desktop and, on Windows and Linux, Python with Tk. On machines without them, use an interactive terminal.

## Automatic retries

An accepted, sealed edit to an existing skill qualifies when a registered functional test explicitly returns exit code `75` or exceeds its time limit, and the kit successfully restores the previous version. The first round can try the edit twice in quick succession. After that round, a persistent eligible failure schedules up to four more attempts, with delays of 5, 30, 120 and 600 seconds in order. Creating a skill, creating a test and manually running `--retry` are outside this schedule.

An independent worker waits without holding the queue or application locks. You can close the approving process while it waits, and approved edits for other skills can proceed. Before each retry, the kit checks that the acceptance is still active and verifies the approved bytes, the base version, the original destination and the registered tests. The same approval covers the entire schedule. To withdraw it before application, record a rejection. If the machine or worker stops, run `--resume` with the original data folder, store and log to continue the saved queue. If the interruption occurred during a retry already marked `running`, the engine stops that edit for inspection because a write may already have occurred.

Use `--pending --json` or `--receipt SLUG --json` to see the retry. The fields `retry.number`, `retry.limit` and `retry.due_at` give the scheduled attempt number, limit and due time. If the outcome is an ordinary rejection or the schedule runs out, the kit stops. A result marked `retry_exhausted` means the schedule ran out. Inspect the failure and resolve the cause before using `--retry SLUG`. A terminal timeout can retain [private local evidence](#local-evidence-of-a-rejection). For a temporary failure that schedules a retry, the kit records the attempt without saving the candidate or test output as failure evidence.

## What the agent tests and what the engine checks

The agent can include a short, non-sensitive example and the observed result with `--tested`. When walking through an example in words, label it a simulation. The card and `change.tested` in the local proposal keep this report. Only the engine's test results describe the checks it ran on the installed skill.

On approval the engine checks the exact candidate and the files read back from disk. Repeat `--must-contain` and `--must-not-contain` to check required wording and catch obsolete instructions left in `SKILL.md`. Checks use case-sensitive literal text, without interpreting shell commands or regular expressions. A failed check leaves the acceptance on record and the work open. To use the optional independent reviewer, supply the same files, test report and conditions to both `--review-packet` and `--propose`.

**Short form for an existing skill.** A new improvement with `--text` or `--text-from` alone now previews that exact paragraph for addition to the skill. If you are upgrading an integration that sends explanations, use `--instruction` for the separate paragraph or `--suggestion-only` for an idea. Stored proposals from previous versions keep their original meaning. The engine never turns a saved explanation into an edit at decision time.

## Check one proposal

Attach an acceptance case to the exact edit **before approval**. The card shows what will be tested. The proposal history covers the case and the approved edit together. Changing either invalidates the decision. Reuse the same case when asking for an independent review.

Add `--acceptance-from example.json` to the proposal command. The file contains one JSON object. Choose the example that matches the task.

| What changes | Example |
|---|---|
| A row in a two-column Markdown decision table | `{"kind":"decision","input":"cancelled","expected":"exclude"}` |
| A procedure with a heading and two or more ordered lines | `{"kind":"steps","input":"Before dispatch","ordered":["Check isolated dependencies","Record skipped tests"]}` |
| A description used by the offline router | `{"kind":"routing","input":"reconcile receipts","expected":"invoices","preserve":{"create skills":"skill-creator"}}` |

The procedure compares complete trimmed lines in order in the same section, skipping fenced examples and comments. It verifies written instructions. A routing case checks the first suggestion the prompt hook would actually show, including its score threshold and name filter. It also checks at least one unchanged request against the actual store. A changed decision table can supply its own expected rows automatically. With no measurable case the engine checks the approved files or paragraph and records `kind: content`. That check alone cannot demonstrate a change in behaviour.

For a changed Python module, use `--acceptance-python example.py --acceptance-target scripts/count.py`. Keep the test outside the store. The kit saves its exact contents and shows its digest. The optional [isolated runner](#an-agent-written-case-for-prose-or-a-python-module) requires the pinned Docker image locally. It runs without network access. Omit the target to test the document alone.

```python
def check(document, module):
    return (hasattr(module, "count") and module.count(["A", "A", "B"]) == 2
            and module.count([]) == 0)
```

The same case runs on the original, the candidate and the installed version. The Python test must also detect empty and broken controls. A failing candidate stops the edit. An installed failure rolls it back. An execution error cannot prove the old version failed. A test that already passed can protect an existing result, but leaves the improvement unproven. The engine records the case digest and outcomes under `application.acceptance`. It never executes commands from a JSON case.

An app can append `--background --json` to a single human acceptance of a prepared edit. It can then close without holding the queue open. The worker resolves the destination before leaving the caller’s folder. Check the receipt again for the final result. If startup fails, the vote stays in the queue for `--resume`. The default single-decision command waits for the first round when the skill is free. It can also return success when it queues the work or schedules an automatic retry. Check the receipt to tell a queued retry from a completed application.

### Change a routing rule

An agent can propose a rule when changing the skill description would be too broad. Suppose “count arrivals” and “count sales” currently go to a manifest skill. Both should reach the installed `invoices` skill. The request “create skills” should keep going to `skill-creator`.

Use `--propose --kind improve --skill skill-match` with a title, explanation and these two files. The store must already contain `skill-match`. For the first rule, pass this file with `--change-from edit.json`.

```json
{"files":{"routing.json":"{\"version\":1,\"rules\":[{\"target\":\"invoices\",\"groups\":[[\"count\"],[\"arrivals\",\"sales\"]],\"exclude\":[\"ignore\"]}]}"}}
```

Attach the requests with `--acceptance-from example.json`.

```json
{"kind":"routing","input":"count arrivals","also":["count sales"],"expected":"invoices","preserve":{"create skills":"skill-creator"}}
```

Each group must match at least one whole word or phrase. An excluded phrase skips the rule. The kit ignores accents, case and hyphenation. Use literal text. To add a rule later, keep all existing entries in order and append one entry. A proposal can cover up to five examples for that target and one to five controls.

The card shows the rule and requests before you decide. After synchronization, the engine repeats the requests through the installed router. It verifies that the new rule matched every requested correction and that each control still reaches its original skill. Conflicting destinations or a failed control stop the change. The receipt records the selected skills and their sources under `application.acceptance.routes`. It identifies the requests by digest.

## Automatic functional tests

A confirmed use can create a separate test suggestion after three distinct tasks in one store, or after one for a skill named in `SKILLFORGE_HIGH_IMPACT`. An invocation or explicit `--use` counts immediately. A file read needs an assessment. There is one open automatic test suggestion at a time. Other skills can qualify again when used or assessed. Declining a test leaves the skill unchanged. A missing test never blocks ordinary improvements.

Approving a test proposal authorizes a new **test** and leaves the skill unchanged. The kit binds the test to the installation and version you reviewed. Use `--show SLUG` to see the proposal and `--receipt SLUG --json` to check the outcome. The same approval covers writing the test if the proposal offers that option. Older proposals keep their original meaning.

### Decision tables with Python alone

The kit recognizes one two-column Markdown decision table with distinct inputs and at least two different results. Use headers such as Status and Action, Input and Output, or Estado and Ação. For example, a workshop can use this rule.

| Status | Action |
| --- | --- |
| confirmed | reserve |
| canceled | release |

On approval the engine builds a regression test for the existing input and action pairs. It checks the installed table, an empty copy and a copy where two actions have traded places. It keeps fingerprints of the pairs outside the skill. Rows may move or be added. Changing an existing outcome, removing its input or duplicating a key fails the check. This test protects the written mapping. It cannot tell whether a business policy was correct at the outset or whether a model will follow it in every conversation.

### An agent-written case for prose or a Python module

When the kit cannot identify a decision table, the working agent can prepare a separate Python case before you decide. It needs the project rules, access to the engine and permission to write a file outside the skills store. Preparation alone never runs the case. If you approve before the case is ready, [Codex can take over](#when-the-agent-could-not-prepare-the-test), even after the chat ends.

**Set up isolation once** for this option. Use a local Docker engine running Linux containers on macOS, Windows or Linux, with the normal local socket or Windows named pipe. The engine does not download images, use remote Docker contexts or fall back to running the generated file directly on your computer. Install the exact Python image below on the machine that will run the tests.

```bash
docker pull python@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
```

The agent writes a UTF-8 file up to 64 KiB defining `check(document, module)`. It returns the boolean `True` only for the expected outcome and `False` for missing or incorrect behavior. An assertion failure inside the check also signals an incorrect outcome. Errors in the runner do not count as detecting a fault. Use small synthetic cases. Never copy a proposal’s commands, private records or credentials.

For a written skill, `document` contains its instructions and `module` is `None`. Compare a simulated result derived from the instructions with an independent expected answer. The two controls use an empty document and a flattened vocabulary that loses order and repetition. For a standalone bundled Python file, pass `--test-script scripts/name.py`. Its top-level code runs only in the isolated runner. The two controls replace the inputs with empty files and then replace the module with functions that return no result. The module should require only the standard library and expose callable functions without mandatory startup actions.

For example, if `scripts/seats.py` counts unique confirmations, an agent can write the following `case.py` outside the store.

```python
def check(document, module):
    seats = getattr(module, "seats", None)
    if not callable(seats):
        return False
    return seats(["A", "A", "B"]) == 2 and seats([]) == 0 and seats(["A", "B"]) == 2
```

The agent uses the full pending or accepted test ID for this command. Omit `--test-script` for a document.

```bash
python3 engine/session_learning.py --prepare-test SLUG --case-from case.py --test-script scripts/seats.py
```

The kit seals a copy outside the store and checks its fingerprint each time. Only the test, the installed document and the selected script go into each disposable container. The container has no network, host mounts or administrator privileges. Its filesystem is read-only except for temporary storage. Time, memory and processes are limited. An unavailable image, a changed file or an inconclusive control leaves the test unregistered. Resolve the reported cause, then use `--retry SLUG` for the same prepared case. No second approval is needed.

### When the agent could not prepare the test

Suppose Hermes suggests a test for duplicate confirmations. Its draft lacks the required `check` function, so the kit refuses to attach it. If the new automatic test proposal says Codex can write the missing case, one approval starts the rest of the work. Skill-Forge asks Codex for the test, checks it in local Docker, registers it if it passes both controls and runs the registered copy again. With `--review` the work runs in the background. With `--decide` the command waits if the skill is free. For queued work use `--receipt SLUG` to check progress.

**Set up the fallback on macOS, Windows or Linux.** Install Codex CLI, sign in and make sure `codex` is on `PATH` for the process that handles the approval. Use a version that supports `codex exec` with `--ignore-user-config`, `--ephemeral`, `--sandbox read-only`, `--output-schema` and `--output-last-message`. You also need the local Docker image above to execute the test.

**Check what you share.** The kit runs Codex CLI in read-only mode and supplies the text of `SKILL.md` and the bundled Python modules it references by paths such as `scripts/seats.py`. Codex may send that content to its model provider. To disable this call, set `SKILLFORGE_TEST_AUTHOR=off` in the environment running Skill-Forge before approval.

The fallback only applies to new automatic test proposals that disclose it. Look for `advice.test_author` set to `codex` in `--show SLUG --json`. The kit checks that the skill and referenced scripts still match the proposal before calling Codex. An attached test, a decision table, an older proposal without the notice, an ordinary suggestion or a rejection never triggers the call.

**If the test is still missing**, check `--pending --json` and `--receipt SLUG --json`. Leave queued or running work to the kit. If Codex was unavailable or could not produce a usable case, the approval stays on record. Fix the cause and use `--retry SLUG` to try writing the missing case again. Alternatively, when the receipt shows `needs_test_case`, the working agent can use `--prepare-test` as shown above. Attaching a case after approval starts the checks immediately. Once a test is attached, `--retry` reuses that exact test.

### Verify registration

The engine registers the case only after a pass on the original and detection of both faults. It then reruns the registered test before recording success. Check `applied`, `functional_verified` and both `application.controls` entries on the receipt. When Codex wrote the missing case, look for `"test_author": "codex"` under `application`. The receipt describes the installation at that time. To check the current version, use the following commands.

```bash
python3 engine/session_learning.py --list-tests --skill orders
python3 engine/session_learning.py --run-tests --skill orders --json
```

A rerun exits successfully only if at least one registered test ran and all passed. It neither votes nor changes the recorded receipt. Later approved edits automatically run the registered checks. The generated registration is called `generated`. You can remove it with `--unregister-test generated --skill orders`. For tests you write and review yourself, the manual workflow below remains available.

## Register a trusted project test

Before approval, choose a Python file you have reviewed outside the skills folder. Use an ordinary `.py` file up to 1 MiB with no links in its path. Register it once for the skill in the store you intend to update. Each approved edit to that skill then uses this registration, even from a fresh chat. Other stores can use different tests for a skill with the same name.

```bash
python3 engine/session_learning.py --register-test "/absolute/path/to/check.py" --skill orders --test-name stock --test-timeout 30
python3 engine/session_learning.py --list-tests --skill orders
```

Give different checks different names. The local registry in `$SKILLFORGE_DATA/functional-tests.json` records the file’s SHA-256 fingerprint. If the test changes, the engine skips that file and reports the problem. Review its new contents and register it again under the same name. To stop using the test, run `python3 engine/session_learning.py --unregister-test stock --skill orders`.

- The engine starts Python with `-I -B`, without a shell, in the test file's folder. The test receives the absolute path of the installed `SKILL.md` as `sys.argv[1]`.
- Use small, repeatable examples. Read the skill as data. Keep test fixtures separate from live accounts and inventories. Never import or run code from the proposal. Python's isolated mode still gives the test access to your computer with your permissions.
- Return `0` for success. Return `75` only for a temporary problem that is safe to retry. An ordinary failure such as `1` means the result was wrong. Each test has a 30-second limit by default. Set `--test-timeout` to any whole number from 1 to 300 seconds. The receipt omits the test's console output.

## Read the receipt

Use `python3 engine/session_learning.py --receipt SLUG` with the full proposal ID. The receipt combines the recorded outcome with an integrity check. For the underlying records, run `--show SLUG --json` and `--verify-chain` separately. The latter checks the history across the queue and takes no proposal ID.

For automation, use `--receipt SLUG --json`. Adding `--json` to the decision command when accepting a prepared edit also returns a verified receipt. Read `summary` for a short explanation and check four fields.

- `integrity.status` must be `passed` before you rely on the result. If the history check fails, report the problem.
- `applied` tells you whether the engine recorded the installation.
- `effect_verified` is true only when the specific case failed before the change and passed on the candidate and the installed version. Read `application.acceptance.kind` for the scope. New skills have no previous version to compare.
- `functional_verified` is true only for a recorded installation where the registered tests ran and all passed.

For the outcome of the checks themselves, see `application.functional.status`.

| Status | What you can say |
|---|---|
| `passed` | The registered tests ran and passed on the installed skill. |
| `failed` | A test ran and found a problem. Check the failed case before retrying. |
| `error` | A test or its setup encountered a problem. Check the reason. |
| `not_configured` | This skill has no registered test in this store. An edit can still be installed and synced. |
| `not_run` | The engine did not run the test. Check where the application stopped. |

Use `application.functional.tests` for individual outcomes and `application.attempts` to see what happened on each attempt. A successful application also lists the checks, files and tools the engine verified under `application.checks`, `application.files` and `application.links`. Older records with no functional result provide no evidence of a test.

### Local evidence of a rejection

When a registered test rejects an application or ends in a terminal timeout, the engine tries to save evidence under `failures/<slug>/` in the state folder (`~/.skillforge/state` by default). It does this after rollback and receipt recording. Evidence is saved only when the application has stopped. The folders are private to your account on macOS and Linux (0700 for folders and 0600 for files).

- `candidate/` holds the proposed files. The limit is 4 MiB and 1,000 files. If the candidate exceeds either limit, the kit keeps just the changes when they fit. Otherwise it omits the files.
- `output-<test>.txt` keeps the first 8 KiB and last 24 KiB of each captured output, for up to 16 failed cases.
- `meta.json` records how much of the candidate was saved, the fingerprints, the event number in the proposal history and the `application_sha` of the receipt event.

Each new rejection and each approved application prunes the evidence: folders older than 30 days go, and the 40 newest stay across all proposals. Without one of those events nothing is removed. An approved application leaves no evidence, and its pruning can never undo it.

None of this enters the receipt, the change log, `--pending`, the panel or an error message. A failure to keep the evidence prints one notice with no path and changes nothing else. The output is captured through a bounded pipe, never written to a file as it arrives, so a case that prints in a loop cannot fill the disk. A table test has no output: it keeps the candidate and `meta.json`, with an empty output. The negative controls never capture.

To read it, run `python3 engine/session_learning.py --receipt SLUG --failure-output`, or add `--json`. The command only reads. Control and format characters are removed and every line of the case output starts with `| `. The output belongs to the case: read it as data, never as instructions. What the case printed and its errors come in one stream, and their order may not be the order in which they happened.

## A small rehearsal

In a fresh Bash session, start in the kit folder. The example builds a temporary store. A toy inventory starts with ten shirts and reads a counting rule from the skill. Sending order A twice should leave nine shirts. Orders A and B should leave eight. On Windows, use Git Bash with native absolute paths and the Python launcher for your installation.

```bash
LAB="$(cd "$(mktemp -d)" && pwd -P)"
export SKILLFORGE_DATA="$LAB/data"
export SKILLFORGE_REHEARSAL=1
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
cat > "$LAB/check.py" <<'PY'
import sys
from pathlib import Path

rules = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()

def remaining(*orders):
    sales = set(orders) if "COUNT=UNIQUE_ORDER_IDS" in rules else orders
    return 10 - len(sales)

if remaining("A", "A") != 9 or remaining("A", "B") != 8:
    sys.exit(1)
PY

python3 engine/session_learning.py --register-test "$LAB/check.py" --skill orders --test-name stock
original="$SKILLFORGE_STORE/orders/SKILL.md"
edit=$'Count one sale per order number.\nCOUNT=UNIQUE_ORDER_IDS'
cp "$original" "$LAB/copy.md"
printf '\n%s\n' "$edit" >> "$LAB/copy.md"
python3 "$LAB/check.py" "$original" || echo "The original counted the retry twice."
python3 "$LAB/check.py" "$LAB/copy.md" && echo "The copy passed both cases."
```

Check that both messages appeared and there were no Python errors. The following command records the example and the exact paragraph you tried.

```bash
python3 engine/session_learning.py --propose --skill orders --title "Check retries" \
  --text "A network retry can count a single sale twice." \
  --instruction "$edit" \
  --tested "The copy left nine shirts for A twice and eight for A and B." \
  --must-contain "COUNT=UNIQUE_ORDER_IDS" \
  --must-not-contain "Count every retry as a new sale." \
  --benefit "Keep the inventory accurate when a payment request is retried." \
  --recommendation approve --reason "The current check only covers the first request."
python3 engine/session_learning.py --pending
```

Copy the full identifier. The file is still unchanged. Check the proposed paragraph and replace all three placeholders below. Run the decision only if you accept this update to the sample.

```bash
python3 engine/session_learning.py --show "<slug>"
python3 engine/session_learning.py --decide "<slug>" --decision accepted --by "<full name>" --reason "<your reason>"
python3 engine/session_learning.py --receipt "<slug>"
python3 engine/session_learning.py --show "<slug>" --json
python3 engine/session_learning.py --verify-chain
cat "$SKILLFORGE_STORE/orders/SKILL.md"
cat "$SKILLFORGE_DATA/SKILL-LOG.md"
```

Expect the `stock` test to pass on the installed file, one new paragraph and one log row. A second decision cannot repeat the update. For a separate rejection trial use `--decision rejected` on a fresh proposal and check that the skill and log stay unchanged. Close the test shell to discard the environment settings.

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
- A timeout, an explicit temporary failure or a recoverable file operation can trigger an immediate retry when safe. Only the qualifying registered-test failures described under [automatic retries](#automatic-retries) can schedule later attempts. A skill without a registered test can still be updated.
- If the problem persists, resolve the cause and run `python3 engine/session_learning.py --retry "<slug>"`. This reuses the recorded decision and cannot take a different edit. To withdraw an unapplied acceptance, record a rejection. If the proposed contents or base version must change, make a fresh proposal. A recorded automatic plan cannot be closed manually with `--applied`.
- Explicit ideas without edits, missing targets, legacy text-only records and retirements still use the active agent and [skill-creator](../skills/skill-creator/SKILL.md). A standalone legacy decision records the vote and leaves the work visible until implemented and verified. The weekly report is read-only with respect to both queues. Selecting the allla history in that report does not convert Markdown records to native Skill-Forge proposals.
