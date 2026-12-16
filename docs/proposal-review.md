# How Skill-Forge reviews a proposal

**A useful proposal answers two questions. Why change the skill? Which task in this project would benefit?** With the [project rules](../rules/AGENTS.md) in place, your agent checks both during the task. It can ask a second agent to challenge the idea when one is available. You decide what to apply. The optional `/skill-end` command gives you a recap.

## Save a suggestion in one command

Imagine an order import that deducts stock twice when a store retries a request. Run the following examples from the kit root in Bash, replacing the sample data with your own. Choose one submission method to avoid duplicates.

```bash
python3 engine/session_learning.py --propose --skill import-tests \
  --title 'Test order retries' \
  --text 'Send the same order ID twice and check that inventory drops only once.'
```

This saves a **pending** proposal with basic local guidance. No extra files, second agent or user input are required. The offline engine has no built-in model. With just a title and text it can spot a stated purpose or related words in the project. It recommends rejecting the suggestion as written if the benefit remains unsubstantiated. You can still accept it.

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

## Let the person decide

Use `--pending` to see open proposals with recommendations. The `--pending --json` summary omits the explanations. To read one proposal, replace `SLUG` with its full identifier.

```bash
python3 engine/session_learning.py --show SLUG
```

**The person can disagree with any recommendation.** Wait for an explicit decision before recording `--decide SLUG` with `--decision accepted` or `--decision rejected`. Include the person's full name in `--by` and their reason in `--reason` (at least 10 characters). Proposals from 1.x can still be decided without resubmission.

For [automatic application](automatic-application.md), pass the same edit, `--tested` report and any text checks when preparing the review packet and saving the proposal. A short `--text` improvement to an existing skill previews that paragraph for addition. Use `--instruction` or `--change-from` to keep the explanation separate. Check the receipt after acceptance. For an idea recorded with `--suggestion-only` or an older proposal without an edit, proceed immediately with [skill-creator](../skills/skill-creator/SKILL.md), test, include the proposal identifier in the log and record `--applied SLUG`.

**Privacy.** Your coding environment controls where its models run. Keep local hints private. Leave names, private paths, secrets, prompts and transcripts out of the packet. The saved proposal can include the selected facts and the review. Keep these files outside Git and directories the team bot can read. Its proposal tool returns counts only.
