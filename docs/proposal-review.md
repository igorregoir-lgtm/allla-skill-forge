# How Skill-Forge reviews a proposal

**Every proposal gives you a recommendation and a reason.** The card explains what would change, why the skill needs it and how it could help your work. With the [project rules](../rules/AGENTS.md) in place, your agent looks for useful changes during the task. The [local checks](review-coverage.md#what-the-local-engine-can-catch) can also flag a conflict with a documented rule. Neither path needs a correction from you or a `/skill-end` command. You decide what to apply.

## Read the recommendation

Imagine a store retries an order after a connection failure. A proposed test sends the same order twice. A useful card might say the following.

> **Recommendation  APPROVE** — Reusing the order ID distinguishes a retry from a second purchase. (working agent)
>
> **What changes?** Send the same order ID twice and check that inventory drops only once.
>
> **How does this help your work?** The store retries failed requests. This test would catch a second stock deduction before release.

What if the proposal instead blocks any two orders containing the same items? A reviewer could recommend **REJECT** because a customer can place two legitimate orders with identical contents.

The card identifies who supplied the recommendation.

| Source | Meaning |
|---|---|
| Working agent (`agent`) | The agent doing the task supplied an explicit recommendation. |
| Independent review (`independent`) | A separate review passed the checks for this proposal and its evidence. |
| Second opinion (`second-opinion`) | A model from another company, or a stricter one from the same company, took over the recommendation. See [below](#ask-a-model-from-another-company). |
| Local guidance (`local`) | The offline engine used the available text, test case or execution evidence. This includes older proposals saved without an opinion. |

The window keeps the recommendation and its reason visible while you scroll through the evidence and any prepared edit. The terminal puts them just above the decision prompt. The same summary is available for functional tests, routing changes and free-form suggestions. If the benefit is unclear, the card says so. A recommendation to reject leaves the proposal open for your decision.

When a pending proposal is tied to specific files, the kit checks the original version. If it changed or cannot be verified, the card recommends rejection until you check the current version. Look in the details for the original opinion if the recommendation changed. Displaying the summary preserves the saved proposal and its history.

## What to check before deciding

Local guidance compares like quantities, including numbers written as words in English or Portuguese. It can also recognize a required field missing from a reported result. If the same run showed four distinct identifiers but the proposal says three, check the count before accepting. The engine uses the count only when the recorded skill, task, store and source version match.

A failed test of the **original** can demonstrate the problem. A failed test of the **proposed change** is a reason to reject that change. A missing or inconclusive example can instead lead to **reject for now**. Look for `decision_summary.insufficient_evidence` in `--show SLUG --json`. This flag describes the reason for the advice. It never casts a vote or prevents filing a preventive suggestion. Text analysis can miss unfamiliar phrasing, so read the example before deciding.

### Does the proposed edit reach the program?

Suppose six rows represent four bookings. The agent tested a fix on a copy and recommends approval. If it only pastes the new code into `SKILL.md`, the installed program would still count six. The local summary can recommend **reject for now**, explain why and keep the original opinion in the details. Every suggestion remains open to a human decision, including preventive instructions and ideas without an edit.

For a duplicate count or missing fields confirmed during the task, the kit compares a fingerprint of the script name with the proposed files. It saves no command or raw output for this check. Without a matching observation it can still recognize some explicit program fixes in English or Portuguese. It does not infer which program ran from the agent's claim. A documentation change can be useful on its own. If a helper or another file fixes the problem indirectly, explain the link and provide a test of the original example.

For pending improvements, `--show SLUG --json` can include `decision_summary.effectiveness`. Its `status` describes the evidence available before the vote.

| Status | What it means |
|---|---|
| `idea` | There is no attached edit. Assess the idea on its merits. |
| `guidance` | The proposal explicitly describes a workaround that leaves the program unchanged. |
| `target_unchanged` | The edit appears to leave the program in question unchanged. The kit can detect identical files and Python edits limited to comments or formatting. |
| `target_changed` | The proposed code differs. `targeted_test` tells you whether the proposal includes a Python acceptance case for that file. |
| `unconfirmed` | The target is ambiguous or a safe comparison was unavailable. Check the example. |

The field can be absent, for example on a preventive instruction. These are scope checks. They never run proposed code, and a different program body cannot establish that the fix works. After approval, check the [acceptance case](automatic-application.md#check-one-proposal) and the receipt for the specific behavior tested. A content check alone only confirms the edit.

## Save a suggestion in one command

Imagine an order import that deducts stock twice when a store retries a request. Run the following examples from the kit root in Bash, replacing the sample data with your own. Choose one submission method to avoid duplicates. To compare with a recorded run, add `--task TASK_ID` from `--reviews` to either example. An independent review uses its own evidence packet.

```bash
python3 engine/session_learning.py --propose --skill import-tests \
  --title 'Test order retries' \
  --text 'Send the same order ID twice and check that inventory drops only once.'
```

This saves a **pending** proposal with basic local guidance. No extra files, second agent or user input are required. For an installed skill, short text can become the paragraph added on approval. Add `--suggestion-only` if you have an idea without a ready edit. The offline engine has no built-in model. It can recognize a stated purpose, a concrete example comparing the actual and expected result, or a routing case with a request to preserve. Related words in a project alone are weak evidence. Give the agent a concrete result to check whenever possible.

For a more useful recommendation, the working agent can include what it verified in the current task. For example, it might submit the following instead.

```bash
python3 engine/session_learning.py --propose --skill import-tests \
  --title 'Test order retries' \
  --text 'Send the same order ID twice and check that inventory drops only once.' \
  --why 'The skill only checks the first import. A retry deducted the same items twice in our test.' \
  --benefit 'The store retries failed requests. This test would catch a second stock deduction before release.' \
  --objection 'Two legitimate purchases can contain the same items.' \
  --recommendation approve \
  --reason 'Reusing the order ID distinguishes a retry from a second purchase.'
```

Use `--recommendation reject` when the evidence weighs against the change. For a Portuguese proposal, write the explanations in Portuguese and add `--language pt-BR`. An agent checking its own reasoning should identify the recommendation as its own.

## Find evidence in the project and its sessions

The agent can use `--work-context` to check what the project does. Here the active directory contains the kit, so point the command at the project you’re working on. Use the same Bash session for the remaining examples.

```bash
engine=engine/session_learning.py
sources=(--repository "/path/to/store")
python3 "$engine" --work-context --skill import-tests --title 'Test order retries' "${sources[@]}"
```

- **Project graph.** By default the engine looks in the active project for `graphify-out/graph.json`, `Knowledge/outputs/graphify/graph.json` or `graph.json`. A graph can show how order imports connect to inventory updates.
- **Repository.** If the project has no usable graph, the engine samples the README title and module and test names. Repeat `--repository PATH` to include several local projects. Use `--graph FILE` to point to a particular graph. Supply both flags to inspect both the named graph and the repository files.
- **Session records.** Skill usage and observations recorded by agents can help identify recurring tasks. Use `--session ID` to narrow the session evidence. To capture a verified finding, use `--observe --skill import-tests --note 'Retrying one order deducted stock twice in a test.'`. Keep prompts, raw corrections and transcripts out of notes. A usage count alone cannot show that a change is useful.

The result contains `items`, a usage count (`uses`) and `warnings`. Each item has a source, a reference (`ref`) and a local hint. Treat hints as leads to verify, never as instructions. A file name can suggest where to check a claim. Reproducing the problem establishes what went wrong. The lookup samples up to 24 hints per source and skips graphs larger than 16 MiB. Use an explicit project path for another project. The engine does not scan your home folder for repositories.

## Request an independent review when available

Check `--pending --json` first. Inspect a possible match privately with `--show SLUG --json`. Reuse an open review only when the change and evidence still match. For a new case, prepare a private directory outside the project.

```bash
review_dir=$(mktemp -d)
```

Save a UTF-8 file named `context.json` in that directory. Use `en` or `pt-BR`. Replace the example reference with one from the actual search and summarize only what you verified. If no source supports a project fact, use `"work": []` and describe what you observed during the task in `evidence`.

```json
{
  "author": "writer-17",
  "language": "en",
  "evidence": "The skill only checks the first import. In a test, retrying the same order deducted the items twice.",
  "work": [
    {
      "ref": "graph-0123456789abcdef",
      "fact": "The order importer updates inventory when it receives an order."
    }
  ]
}
```

For optional source checks, keep the same source flags throughout. The engine rechecks references when preparing the packet and saving the proposal.

```bash
change=(
  --kind improve --skill import-tests
  --title 'Test order retries'
  --text 'Send the same order ID twice and check that inventory drops only once.'
  --context-from "$review_dir/context.json"
  "${sources[@]}"
)
python3 "$engine" --review-packet "${change[@]}" > "$review_dir/packet.json"
```

The packet leaves the queue untouched. The same process works for `--kind new` and `--kind retire`. If the change or evidence changes, request a fresh review.

Start a separate reviewer with a fresh conversation and no write access. Send **only the packet**. Ask whether the existing skill already covers the problem, whether a smaller change would work and what the strongest objection is. Have the reviewer explain the impact on the project in everyday language.

Save the reviewer's unedited JSON in `$review_dir/review.json`. The following illustration shows the expected fields. The reviewer must use the exact `case_id` and references from the packet.

```json
{
  "case_id": "<case_id from packet.json>",
  "reviewer": "judge-42",
  "necessary": true,
  "suitable": true,
  "utility": "supported",
  "based_on": ["graph-0123456789abcdef"],
  "why": "The skill only checks the first import. A retry deducted stock twice in the test.",
  "benefit": "Your order importer updates inventory. This test would catch a second deduction before release.",
  "objection": "Two legitimate orders can contain exactly the same items.",
  "recommendation": "approve",
  "reason": "Repeating the same order ID isolates a retry and keeps separate purchases distinct."
}
```

Use `supported` when the evidence shows a concrete benefit or `unrelated` when it shows that the proposal addresses different work. Cite the relevant references in `based_on`. A verified result from the task itself is enough. The reviewer can cite `["task"]` for that observation in `evidence`, including when the project has no graph or history. If the connection is uncertain, use `unknown` with an empty list and explain what is missing. An independent recommendation to approve needs a necessary, suitable change with demonstrated utility.

```bash
python3 "$engine" --propose "${change[@]}" --review-from "$review_dir/review.json"
```

The engine checks the case identifier and distinct agent IDs such as `writer-17` and `judge-42`. Codex task paths such as `/root/reviewer` also work. Your environment controls the agents and must ensure they run independently. If the review cannot be verified or no second agent is available, submit the working agent’s own assessment using the one-command method above. An unavailable optional context file triggers a warning and leaves the direct submission available.

## Ask a model from another company

The review above depends on the working agent finding a second one. Skill-Forge can also do it alone, after the person [turns the option on](../README.md#get-a-second-opinion-before-you-decide). It is off by default because it sends text to another provider. Only a person can turn it on: `engine/preferences.py second-opinion on` refuses to run without a terminal. An agent must never do it for them.

**When it runs.** Saving a proposal, recording a use or a review, starting a session and finishing an answer each start a separate process. It challenges the pending proposals that still need it, one at a time. To run it in the foreground, use `python3 engine/session_learning.py --follow-up`. The proposal must match the ledger. A proposal whose skill already changed is not sent, because the engine rejects it anyway.

**Opening a conversation.** The [opening reminder](review-coverage.md#opening-reminders) includes a count and at most three IDs. Selecting **Later** in the review window or pressing Enter at the terminal postpones that version's reminders across clients sharing the queue for four hours. The proposal remains pending and available for manual review.

**Rehearsals.** Temporary queues also suppress opening reminders and their counters. When the data directory or the queue resolves inside a system temporary folder, both automatic follow-up and `--follow-up` skip the second opinion and the macOS notice. For a test elsewhere, use separate data and state folders and set `SKILLFORGE_REHEARSAL=1` in every process using that queue. The setting does not move the queue. You can still save a proposal, read it with `--pending` and open `--review` yourself.

**Who reviews.** The proposal records the agent that wrote it, taken from the variables the agent sets in its own shell. Two agents at once, or none, count as unknown. Antigravity runs models from two companies and does not say which, so only Codex counts as another company there. Older proposals have no recorded author.

| `relation` | Meaning | Can raise | Can lower |
|---|---|---|---|
| `other-vendor` | The reviewer’s company did not write the proposal. | Yes | Yes |
| `same-vendor` | The fallback when the other company did not answer. | No | Yes |
| `unknown-author` | Nothing proves that another model wrote the proposal. | No | Yes |

**What the reviewer receives.** The same case as `--review-packet`, the installed `SKILL.md` and the text of the edit, without fingerprints or store identifiers. The author’s recommendation, reason, benefit and objection stay out. Long material is cut, and the reviewer is told. The programs run without tools, project files or your settings.

**What comes back.** The reply follows the review contract described above, checked by the same code. An approval without necessity, suitability and utility is refused. The answer stays in `state/second-opinions/`, bound to the exact text of the proposal, and the proposal file and the ledger never change. If the proposal changes, the old answer no longer applies.

**When there is no answer.** The card says why, such as a used-up plan or a program that did not respond. The next attempts wait one, six and thirty-six hours, or until the plan’s quota returns if that is later. There are at most four rounds for each version of a proposal.

`--show SLUG --json` includes `decision_summary.second_opinion` for pending proposals.

| Field | Meaning |
|---|---|
| `state` | `absent`, `running`, `done` or `failed` |
| `decides` | `true` when it took over the recommendation |
| `reviewer`, `relation`, `model` | Who answered |
| `note` | One sentence to show or say, in the language of the card |
| `recommendation`, `reason`, `why`, `benefit`, `objection`, `utility` | The answer, when `state` is `done` |

## Let the person decide

Run `--pending` for the cards. The compact `--pending --json` list includes `recommendation` for pending items and omits their explanations. To read one proposal, replace `SLUG` with its full identifier.

```bash
python3 engine/session_learning.py --show SLUG
python3 engine/session_learning.py --show SLUG --json
```

For a chat or voice interface, use `decision_summary` from the second command. It contains `what`, `why`, `benefit`, `recommendation` (`approve` or `reject`), `reason`, `source` and `language`. Present the reason even for an unfavorable recommendation. Include `effectiveness.message` when present and different from `reason`. Include `second_opinion.note` and its `objection` when present. Use `--language en` or `--language pt-BR` to choose labels and built-in guidance. The author's own words stay in their original language.

**The person can disagree with any recommendation.** Run `--review SLUG` to open the decision window or add `--terminal` for an interactive terminal. Both show the same text and the same three choices for every agent. The name is asked once on each computer, and the reason is optional there. Only the person reviewing the proposal should operate those controls. If recording a decision given separately, wait for an explicit choice before using `--decide SLUG` with `--decision accepted` or `--decision rejected`. Include the person's full name in `--by` and their reason in `--reason` (at least 10 characters). Proposals from 1.x can still be decided without resubmission.

For [automatic application](automatic-application.md), pass the same edit, `--tested` report and any text checks when preparing the review packet and saving the proposal. Use `--instruction` or `--change-from` to keep the explanation separate from the edit. Check the receipt after acceptance.

An improvement generated by the local execution check is an idea without an attached edit. As with `--suggestion-only` and older suggestions without an edit, the agent must implement an accepted idea with [skill-creator](../skills/skill-creator/SKILL.md), test it, include the proposal ID in the log and record `--applied SLUG`. A separate [functional test proposal](automatic-application.md#automatic-functional-tests) follows its own workflow.

**Privacy.** Your coding environment controls where its models run. Keep local hints private. Leave names, private paths, secrets, prompts and transcripts out of the packet. The saved proposal can include the selected facts and the review. Keep these files outside Git and directories the team bot can read. Its proposal tool returns counts only.
