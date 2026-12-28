<p align="center">
  <img src="assets/allla-skill-forge-light.png" alt="allla Skill-Forge" width="220" />
</p>

<h1 align="center">allla Skill-Forge</h1>

<p align="center">
  <strong>Your agent reviews its skills and proposes improvements automatically.</strong><br />
  Approve a prepared change once. Skill-Forge 3.0.0 applies it, tests it and checks whether the problem comes back in later tasks.<br />
  Works with <strong>Antigravity</strong>, <strong>Claude Code</strong>, <strong>Codex</strong>, <strong>Cursor</strong>, <strong>Grok Build</strong>, and <strong>Hermes</strong>.
</p>

<p align="center">
  <a href="https://github.com/igorregoir-lgtm/allla-skill-forge/actions/workflows/ci.yml"><img src="https://github.com/igorregoir-lgtm/allla-skill-forge/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI" /></a>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.pt-BR.md">Português (Brasil)</a>
</p>

---

## Why Skill-Forge?

**Your agent looks for ways to improve its work, even when everything goes right.**

[Enable automatic reviews](#quick-install) with **allla Skill-Forge** once per project. From then on, your agent reviews the *skills* it uses on each task. These are the instructions that guide its work. When it spots a way to get better results, **it proposes the change without waiting for you to ask**.

**The answer was right. Did the skill get it right too?** Sometimes your agent has to redo a calculation to give you the right answer. With the [integration enabled](docs/review-coverage.md), Skill-Forge also checks what happened along the way. You can get a suggestion without reporting an error, asking for a review or running `/skill-end`.

Imagine every test for your online store has passed. As your agent reviews the skill it used, it spots a gap. What happens if the connection drops and the store receives the same order twice?

> **Your agent’s suggestion**
>
> **What would change?** Add a test that sends the same order twice and checks that stock drops only once.
>
> **How would this help the store?** If you have 10 shirts and a customer buys one, you should have 9 left. If stock drops to 8, the test flags that the system counted the same sale twice.
>
> **I recommend approving this change.** The test uses the order number to distinguish a retry from a new purchase.

What if the idea were to block orders with identical items? The recommendation would be to **reject it**. A customer can buy the same shirt in two separate orders.

**You approve once. Skill-Forge takes it from there.** When you approve a prepared edit in the review window, you can close the chat. Skill-Forge tests the change, installs it, updates the linked tools and records the result on your computer.

**Did it fix the problem?** Suppose a skill counts the same order twice. With a [reproducible example](docs/automatic-application.md#check-one-proposal), Skill-Forge checks the original, the proposed change and the installed version. Your receipt shows whether the same example failed before and passed after the change. If all it could verify was the wording of an instruction, it says so.

**Missing a functional test?** If a test proposal offers [Codex CLI](#data-and-providers), your approval also lets it write the missing test. Skill-Forge checks that the test catches mistakes, registers it and runs it again on future updates.

If you reject a proposal, your skill stays as it was.

### How do you know a suggestion is worth taking?

**See what the agent found.** Six registrations have just four different codes. If each code reserves one seat, the skill should count four. When the proposal is linked to the same task, local guidance can compare it with the [recorded run](docs/review-coverage.md). If the agent writes that there were three distinct codes, the recommendation highlights the difference and tells you what to check.

**Does the proposal change the program that counted the seats?** Suppose the agent promises to fix the count but only adds a code example to the instructions in `SKILL.md`. The program stays the same. Before you decide, the [review](docs/proposal-review.md) can recommend **rejecting for now** and explain what’s missing. The same applies if the edit changes a different program and leaves the one that counted the seats untouched.

**How will you know it worked?** When Skill-Forge can identify the program used in the task, it checks whether the edit changes that program without running the proposed code. Changing the right file is the first step. After approval, an [acceptance test](docs/automatic-application.md#check-one-proposal) with those six registrations can confirm whether the program now counts four occupied seats.

**You stay in control.** The review understands reports in English and Portuguese, including missing required fields such as the unit in a shipment of 26 boxes. It flags failed tests or gaps in the evidence. Your agent can still suggest ways to prevent problems. If the proposal is still an idea, you’ll see that the edit has yet to be prepared.

**Check whether the suggestion made it through.** If Grok Build reports that it blocked a submission, `--reviews` shows an inconclusive review. The kit respects the block. In Hermes, the agent gets verified paths to supporting files. When the kit can separate a command’s output from a longer sequence but can’t confirm it succeeded, it asks for a separate check.

### What’s new in Skill-Forge 3.0.0?

**Did the fix hold up?** A shipping skill used to leave the date out of a required field. The fix passed its test. Now the weekly report can show how often the date was missing before and after the change, using comparable tasks and the skill version each task used.

If the problem returns, your agent can suggest a follow-up right away. You still decide. The first checks cover required JSON fields and counts of distinct items. When the history lacks a reliable comparison, the report says so. [See what counts as evidence](docs/observed-effects.md#english).

### In Skill-Forge 2.19.0

**Come back to the work you left off.** Say you saw a suggestion about an import test and reopened the same conversation an hour later. Skill-Forge checks its delivery history so you can pick up the conversation without seeing the same suggestion twice. If the suggestion changes, the new version can reach you right away.

**One reminder is enough.** Grok Build can use the notification already in that conversation. Claude Code gets a separate instruction to leave the reminder out of its reply unless you ask. In Grok Build, Claude Code, Hermes and Antigravity, choosing **Later** gives you four hours of quiet for that version across the agents sharing your queue.

**Keep learning even when a folder is read-only.** On macOS, Windows and Linux, the kit tries a private temporary folder if it can’t save a delivery receipt in the usual place. If neither location works, direct reminders can still arrive. Your agent keeps reviewing skills and proposing improvements. [See how the kit checks delivery](docs/review-coverage.md#opening-reminders).

### In Skill-Forge 2.18.0

**See what’s waiting, even when the agent gives a one-word answer.** Hermes and Antigravity can show a reminder directly in your terminal. If Skill-Forge records a delivery failure, it checks that the proposal still needs your attention before trying a single desktop alert on macOS, Windows or Linux. [Check where your reminder went](docs/review-coverage.md#opening-reminders).

**Check whether a reminder got through.** Local history shows which channel handled the message and whether it could confirm display. If two agents need a backup alert for the same proposal at the same time, Skill-Forge groups the alerts.

### In Skill-Forge 2.17.0

**Pick up where you left off.** With the [integrations enabled](docs/review-coverage.md), Grok Build, Claude Code, Antigravity and the Hermes terminal check for proposals when you start a conversation. Choose **Later** and that version stays quiet for four hours across agents sharing the queue. Other proposals can still reach you.

**Try the kit without getting approval requests for practice runs.** Skill-Forge keeps assessing skills and saving improvements during a [rehearsal](#try-the-kit-without-interrupting-your-work). You can review them whenever you like. Only your everyday queue sends automatic reminders.

### In Skill-Forge 2.16.2

**Try the kit without interrupting your work.** Proposals in temporary folders stay available for manual review. They no longer trigger the floating card on macOS or request a second opinion on macOS, Windows or Linux. For a [rehearsal outside a temporary folder](#try-the-kit-without-interrupting-your-work), use a separate queue and set `SKILLFORGE_REHEARSAL=1`.

### In Skill-Forge 2.16.1

**Find an approval that hasn’t taken effect.** Open `--review` even when there’s nothing left to vote on. If an installation failed, you’ll see why. Once you fix the cause, choose **Retry application** to use your original approval for the same change. The review leaves work already in progress with the agent handling it.

The optional steward bot now installs Hono 4.13.28. A new test checks every copy listed in the lockfile against the [security advisory](https://github.com/advisories/GHSA-fchq-xxfc-3c5m).

### In Skill-Forge 2.16.0

**Decide in the same window, whichever agent you use.** The review shows the same text and the same three choices everywhere. It asks your name once and makes the reason optional. macOS uses its own dialog.

**Hear from a model that did not write the proposal.** Turn on the [second opinion](#get-a-second-opinion-before-you-decide) and a model from another company tries to prove each proposal wrong. The card shows who answered, the recommendation and the strongest objection. The option is off by default because it sends text to another provider.

**See proposals where you work.** On macOS, a [small card](#see-the-proposal-where-you-work-on-a-mac) appears over Codex, Antigravity, Claude Code, Cursor or Grok when a proposal awaits you. It never takes the keyboard, and it can be turned off.

**Turn either one on or off with one command.** `python3 engine/preferences.py` shows both choices. Only you can cast a vote.

### When a service is temporarily unavailable

**Approve once, even if a service goes offline.** Imagine you approve an improvement and the service a test needs stops responding. If the test times out or reports a temporary outage, Skill-Forge restores the previous version and [tries again in the background](docs/automatic-application.md#automatic-retries). You can close the chat. When the test passes, the kit finishes the update using your original approval.

**Stay in control while you wait.** Your receipt shows when the next attempt is due. You can withdraw approval while the update is queued. If the test finds a real problem, the kit stops and records what happened.

### More ways to manage approved changes

**Approve independent edits to the same skill once.** One proposal changes how to check repeat orders and another updates the cancellation instructions. Skill-Forge can combine separate paragraphs and compatible edits within the document when it can verify the intervening changes. It checks earlier instructions again. If another approval already covered the exact edit, the receipt says so and the file stays unchanged. A conflict pauses installation and preserves your decision. [See the checks and limits](docs/automatic-application.md#combining-approvals-for-one-skill).

**See why a test rejected the change.** If a registered test fails, Skill-Forge can keep a local copy of the proposed change and the test’s message. You can [inspect the failure](docs/automatic-application.md#local-evidence-of-a-rejection) without rerunning the change. The message stays out of the standard receipt and the team dashboard.

### What else can Skill-Forge do for you?

- **Find the right skill.** Describe the task in English or Portuguese. `skill-match` suggests a skill even if you don’t know its name.
- **Keep your skills up to date.** `skill-stocktake` shows what changed. `skills_doctor.py` flags overly long instructions, missing scripts, broken links, and unavailable commands.
- **Recap the session whenever you like.** The optional `/skill-end` command brings together open proposals, recorded corrections, and requests that didn’t match a skill.

**Sub-second periodic audits** [in tests with 300 simulated skills](docs/claims.md). Routing and audits run offline on your computer using only the Python 3.9+ standard library.

**Your week in skills, in one place.** [Get a private report](#your-weekly-skill-report) on macOS, Windows or Linux. See what changed and open the proposals that need your decision. No Slack, Cursor, API key or model required.

**Working with a team?** The optional `steward-bot` takes a weekly inventory of your skills and alerts your team on Slack when something changes or needs attention. It reports how many proposals are open without sharing their contents. It also reviews skill changes on GitHub and asks for approval before opening a pull request to combine similar skills. So far it has only been tested against simulated Slack and GitHub; [rehearse it](steward-bot/REHEARSAL.md) before your team relies on it.

## Quick Install

Choose one of the three options. Replace `/path/to/project` with your project folder. After setup, start a new session in that folder so your agent loads the rules.

**All three installation options include automatic application.** With the project rules active, your agent looks for improvements during each task, even when everything goes right. It prepares and tests the edit, explains how it helps and waits for your decision. Once you approve, Skill-Forge applies the change. You don’t need to point out a mistake, run `/skill-end` or enable a separate setting.

### Option A — Antigravity Native Plugin

```bash
git clone https://github.com/igorregoir-lgtm/allla-skill-forge.git
agy plugin install ./allla-skill-forge
```

**Enable automatic reviews in your project.** The plugin includes all four skills and the review rules. If your agent already loads those rules, one copy is enough. Otherwise, add the contents of [`rules/AGENTS.md`](rules/AGENTS.md) to your project’s `AGENTS.md` or the instruction file your agent loads. With the rules active, your agent reviews skills during each task without a separate command.

To add the rules from the terminal, run the following command. It also records where the kit is installed.

```bash
./allla-skill-forge/install.sh --rules-only "/path/to/project/AGENTS.md"
```

### Option B — Claude Code Native Plugin

In Claude Code 2.1.275 or later, install from the marketplace.

```bash
/plugin install allla-skill-forge --marketplace igorregoir-lgtm/allla-skill-forge
```

Or load a local copy of the kit from your project folder.

```bash
git clone https://github.com/igorregoir-lgtm/allla-skill-forge.git
claude --plugin-dir ./allla-skill-forge
```

**Enable automatic reviews in your project.** For either installation, add the contents of [`rules/AGENTS.md`](rules/AGENTS.md) to the `CLAUDE.md` that Claude Code loads for your project. It then reviews skills during the task without an extra command, even when it reads a skill directly from a file.

You can also run the following command from the installed kit folder. For a marketplace install, locate the plugin folder in Claude Code. For a local copy, open `allla-skill-forge`.

```bash
./install.sh --rules-only "/path/to/project/CLAUDE.md"
```

### Option C — Universal Multi-Agent Setup (Codex, Cursor, Grok Build, Hermes, or Mixed)

**Enable automatic reviews in your project.** Add the contents of [`rules/AGENTS.md`](rules/AGENTS.md) to the instructions your agent loads, such as `AGENTS.md` or `CLAUDE.md`. Once the rules are active, your agent reviews skills during each task without a separate command. The `--project-rules` option adds the rules for you.

**To enable the automatic second check**, follow the [integration guide](docs/review-coverage.md). For Grok Build, merge the events from [hooks.json](integrations/grok/hooks.json) into `~/.claude/settings.json`. Keep your existing settings and avoid duplicate hooks. Already using Grok Build? Add `PermissionDenied` and `PostToolUseFailure` too, then restart the client. On Windows, use Git Bash with Python on PATH. For Hermes, enable the [plugin](integrations/hermes/skill-forge) in your active profile. Cursor has a separate integration for tracking use.

**Did the agent suggest the wrong skill?** It can propose a [routing rule](docs/automatic-application.md#change-a-routing-rule) with examples of what should change and what should stay the same. After approval, the kit replays the requests and checks which skill it actually suggests first.

**Using a custom Hermes profile?** Before installing, set `HERMES_HOME` to the full path of that profile. The installer remembers where it linked each agent’s skills. If an older installation saved only agent names, run the installer again with the same profile, skills folder and data folder.

```bash
git clone https://github.com/igorregoir-lgtm/allla-skill-forge.git
cd allla-skill-forge
./install.sh --dry-run --project-rules "/path/to/project/AGENTS.md"
./install.sh --project-rules "/path/to/project/AGENTS.md"
```

**Already have a skills folder?** Add `--store "/path/to/skills"` to the install command. The kit remembers your selection across sessions. Choose a writable folder. If your host manages the files of a plugin, keep your own skills in a separate folder.

Without `--project-rules`, the installer links skills and saves the locations of the kit and store. You can still approve prepared edits in the terminal. Load the project rules to get automatic suggestions in chat. The universal setup does not install hooks to track skill use.

If a skill conflicts with a local copy, the installer preserves that copy, finishes the other steps, and exits with code `2`. Run the installer again if you move the kit. On Windows, use Git Bash with Developer Mode enabled or run it as administrator to allow symbolic links.

### Check or remove automatic reviews

For any installation, use `--rules-only` to set up another project without changing skill links. The installer preserves other instructions, avoids duplicates, and records the kit location in your data folder, at `~/.skillforge/root` by default. If you copy the rules manually, make sure the agent can find the kit through that file or the `SKILLFORGE_ROOT`, `PLUGIN_ROOT`, or `CLAUDE_PLUGIN_ROOT` environment variable.

**Already using the kit?** Run `--rules-only` again to update rules added by the installer. If you pasted an earlier version or edited the block, compare it with [the current rules](rules/AGENTS.md) and keep your customizations. If several agents share a project, add the rules once to each instruction file they use.

**Your agent needs to load the rules and have permission to save proposals.** If saving fails, the rules ask the agent to share the idea in the conversation and explain what happened. With rules alone, tracking depends on your agent. Integrations let the engine observe use directly.

From the kit folder, check saved proposals with `python3 engine/session_learning.py --pending`. Use the same data folder as the agent.

#### Approve a test once and see how every update performs

Suppose your workshop reserves a seat when an order is confirmed and releases it when the order is canceled. **If a future update switches those actions, you want the test to catch it.**

1. **Skill-Forge spots the gap.** After three different tasks in the same installation, it checks whether the skill has a functional test. If it needs one, the kit suggests a case and explains why. You don’t have to report an error or run `/skill-end`.
2. **You decide.** The kit can prepare a test from a decision table like the one in the workshop example. For written instructions or a Python program, your agent can prepare a test with sample data. If the proposal offers Codex and no test is attached, your approval starts [automatic test writing](docs/automatic-application.md#when-the-agent-could-not-prepare-the-test). This also works if the kit rejected the agent’s draft during preparation.
3. **Skill-Forge tests the test.** Once you approve, the kit checks the installed version and two deliberately broken copies. In the workshop example, one has no rules and the other swaps the reserve and release actions. The test must pass on the original and catch both mistakes.
4. **The kit registers and rechecks the test.** It saves the test outside the skill, runs the registered copy and [records the result](#what-happens-when-you-approve). Creating the test leaves the skill untouched. If an update later fails the test, the kit tries to restore the previous version and explains what happened.

**On macOS, Windows and Linux**, table tests need only Python 3.9 or later. To have Codex write a missing test, install Codex CLI and sign in. To run any agent-written test, set up [local Docker with the required image](docs/automatic-application.md#automatic-functional-tests). If a step fails, your approval stays on record. The receipt shows what ran and what still needs attention. A missing test never blocks other improvements.

**Want to prioritize sensitive skills?** Set `SKILLFORGE_HIGH_IMPACT=deploy,invoice-import` in the agent’s environment for a suggestion on the first confirmed use. The engine counts calls and declared uses. A read counts only after the agent assesses the skill for that task. One automatic test suggestion can await a decision at a time. Other skills get another chance at their next use or review. The kit remembers your decision for each skill and keeps the improvement queue open.

#### Keep reviewing while approved edits run

**Three proposals waiting? Approve the first, reject the second and save the third for later.** Each choice is saved before you move on. You can close the review window and get back to work while Skill-Forge checks and installs the edits you approved.

From the kit folder on **macOS, Windows or Linux**, run

```bash
python3 engine/session_learning.py --review
```

On Windows, use `py -3` in place of `python3`. Add `--language en` for English labels. The review is the same whichever agent made the proposal. Choose **Approve and apply**, **Reject** or **Later**. It asks your name the first time and remembers it on this computer. To be asked again, run `engine/preferences.py` with `reviewer off`. The reason is optional. If you leave it blank, the history says that nobody wrote one. For a terminal review, add `--terminal`. macOS shows its own dialog, one proposal at a time. On Windows and Linux the window uses Python’s optional Tk interface, and closing it leaves the current and remaining proposals pending. Without a window, the review moves to an interactive terminal.

Use `--pending` to see what still needs a decision or an application. A failed check keeps your approval and lets the next edit proceed. Use `--resume` to continue an interrupted queue. See [background checks and recovery](docs/automatic-application.md#review-in-sequence) for details.

**On macOS, Windows and Linux**, decision tables, ordered instructions and routing examples run with Python alone. A Python test supplied by an agent runs in [local Docker](docs/automatic-application.md#an-agent-written-case-for-prose-or-a-python-module).

For one approval from another app, add `--background` to the accepted `--decide` command. The kit saves the decision and starts the work from its own folder. You can close the chat and follow the result with `--receipt SLUG --json`.

**Opened the review window under a different profile?** Keep the same skills folder, history and data folder (`SKILLFORGE_DATA` or `PLUGIN_DATA`). Even if `HOME`, `USERPROFILE` or `HERMES_HOME` points elsewhere, Skill-Forge automatically checks the original Hermes folder before writing the test and again when syncing. It uses that folder without changing your settings or asking for another approval.

#### Check every review, even when there’s no proposal

Run `python3 engine/session_learning.py --reviews` from the kit directory. Each row shows the skill, task and time. A recorded review includes the agent’s reason and any linked proposal. A missing assessment shows **no review recorded**. If no use was recorded, the kit reports that it has no data.

The weekly report highlights skills with missing reviews. Add `--task ID` to the command to inspect one task. Counts cover observed or declared uses. You can read the agent’s conclusion and decide whether you agree.

**How does the second check work in Grok Build, Hermes, Claude Code and Antigravity?** With the [integrations active](docs/review-coverage.md), the engine follows the task in four steps.

1. It records which skill the agent opened or ran, including a direct call to the skill’s script.
2. If the agent decided too early that nothing needed changing, running the script reopens the review.
3. It looks for signs that the agent corrected or filled in the result, such as a total that differs from the script’s output.
4. If a review is missing or the results conflict, it checks the available evidence again. When it can demonstrate a discrepancy, it saves a suggestion for your decision.

**For example**, five forms may represent only three registrations. If the rules require a unique code and the script counts all five forms, the engine can suggest counting each code once. It can also spot missing required fields in a JSON result. Your agent remains free to suggest other improvements.

The local check depends on receiving usage and completion events. If evidence is insufficient, the review stays open. An idea saved by the engine still needs to become a tested edit. See [how to check the results](docs/automatic-review.md).

To remove only the rules added by the installer, use the same path as during setup. To remove only the links created by option C, run `./install.sh --remove`.

```bash
./install.sh --rules-only "/path/to/project/AGENTS.md" --remove
```

## Your weekly skill report

**Start Monday with a short list of what needs attention.** See technical problems, long skills you use frequently and proposed improvements. Select a name in the queue to open the local proposal. You decide what to apply.

**Preview your report.** From the kit directory, use Python 3.9 or later. The first example checks the configured store, which may contain only the four bundled skills. In the second example, replace the path with your original skills folder. On Windows, you can replace `python3` with `py -3`.

```bash
python3 engine/local_steward.py
python3 engine/local_steward.py --store "/path/to/skills" --language pt-BR
```

**Get automatic delivery.** Run the command below once, using your preferred folder and language from the preview. English is the default. Keep the kit directory in place.

```bash
python3 engine/local_steward.py --install --store "/path/to/skills" --language pt-BR
```

The first edition opens after installation. Future editions arrive **Mondays at 9 a.m. local time**. If the computer was off, the steward checks again at login and hourly. A notification summarizes the counts. If delivery fails, the steward requests one failure notification per day. Your system may silence notifications.

| System | What you need |
|---|---|
| macOS | A signed-in user session with `launchd` |
| Windows | Task Scheduler and Windows PowerShell with the ScheduledTasks module |
| Linux | A graphical session with `systemd --user`, `xdg-open` and, for notifications, `notify-send`. The schedule uses `XDG_CONFIG_HOME` or `~/.config` |

There is one built-in schedule per user. To save a weekly edition from your own scheduler, run `python3 engine/local_steward.py --weekly`. To remove the built-in schedule and keep your reports, run the following command separately.

```bash
python3 engine/local_steward.py --remove
```

**Read the numbers.** The first weekly edition sets the reference. The next shows added, changed and removed skills, including changes to supporting files. Usage compares the last seven days with the previous seven and flags missing records. Previews leave the comparison unchanged.

### Did the improvement work on later tasks?

Skill-Forge records the skill version at use time. If the skill changes before review, the assessment stays with the version used. The weekly report shows how many comparable tasks failed the same check before and after an installed change. To inspect one skill, run the command below.

```sh
python3 engine/session_learning.py --effectiveness --skill my-skill --json
```

Suppose a program leaves out the order date. After the fix, Skill-Forge checks for required fields in later complete outputs. If the date goes missing again, the follow-up suggestion names the earlier change and shows how often the problem occurred. You decide whether to accept it. Monitoring runs during ordinary work without `/skill-end`.

The engine currently checks required JSON fields and unique identifier counts where the run provides enough evidence. It compares the same agent, collection, program and rule across adjacent versions. Repeated attempts count once per task. For other skills, you can compare usage and reviews by version. A favorable assessment alone cannot establish improvement.

[How to read the results and understand the limits](docs/observed-effects.md#english)

**Choose a source.** The kit verifies the Skill-Forge decision history. When you select `.agents/skills` with allla records in `.agents/.estado/aprendizado-sessao`, it reads the local allla usage log and proposals. It validates Markdown fields and flags incomplete records. Use `--source kit` or `--source allla` to pin the source. The queues stay separate.

**Verify scripts.** Add `--project "/path/to/project"` to check references against a project directory. Repeat for other projects. The steward skips internal links and never executes skill scripts. For an allla installation you trust, `--trust-allla-doctor` authorizes running the local `.agents/bin/skills-doctor.py` checker for projects and shortcuts. Selecting a directory alone never runs that checker.

**Already using the original allla report on a Mac?** Preview with the original store, `--source allla`, `--language pt-BR` and `--legacy-mac`. Check the counts before repeating with `--install`. This option preserves Brasília time, the comparison and the files in `local-steward/reports`, including `ultimo.html`. The steward backs up the recognized schedule and refuses to replace unrelated jobs.

Find reports under `$SKILLFORGE_DATA/local-steward/` (default `~/.skillforge/local-steward/`), separated by store and history. Open `preview.html` for the preview or `latest.html` for the latest edition. Keep reports private. They can contain names, diagnostics and local paths to proposals. They omit prompts and proposal bodies.

## What Is Included

| Layer | Component | Purpose |
|---|---|---|
| Dual manifests | `plugin.json` + `hooks.json` | Native Antigravity plugin (`PLUGIN_ROOT` and `PLUGIN_DATA` read by `engine/paths.py`) |
| Dual manifests | `.claude-plugin/plugin.json` + `hooks.json` + `marketplace.json` | Native Claude Code plugin and one-step marketplace install (`${CLAUDE_PLUGIN_ROOT}`) |
| Python 3.9+ engine | `engine/skill_match.py` | Offline TF-IDF skill router with EN/PT bridge, word roots and fingerprint cache invalidation |
| Python 3.9+ engine | `engine/session_learning.py` | Locked JSONL telemetry, correction capture, approval-gated proposals, and hook adapters |
| Python 3.9+ engine | `engine/functional_cases.py` | Decision tests and isolated execution of agent-written cases |
| Python 3.9+ engine | `engine/test_author.py` | Asks Codex CLI to write a missing test after approval |
| Python 3.9+ engine | `engine/work_sources.py` | Reads local graphs and repositories for evidence of what the project does |
| Python 3.9+ engine | `engine/proposal_review.py` | Presents the recommendation and checks that any supplied review matches the proposal |
| Python 3.9+ engine | `engine/second_opinion.py` | Asks a model from another company to challenge a proposal. Off until you turn it on |
| Python 3.9+ engine | `engine/mac_notice.py` | Shows a pending proposal over the agent in use on macOS |
| Python 3.9+ engine | `engine/notice_delivery.py`, `engine/notice_channels.py` and `engine/desktop_notice.py` | Track opening reminders locally and retry confirmed failures on the desktop |
| Python 3.9+ engine | `engine/preferences.py` | Controls second opinions and desktop notices |
| Python 3.9+ engine | `engine/skills_doctor.py` | Validates YAML frontmatter, bundled scripts and links; warns when a command a skill calls often is not on `PATH` |
| Python 3.9+ engine | `engine/skills_link.py` | Safe multi-agent per-skill symlinker with explicit collision checks |
| Python 3.9+ engine | `engine/project_rules.py` | Adds, updates or removes review rules in the instruction file you choose |
| Python 3.9+ engine | `engine/stocktake.py` | Sub-second `scan`, `quick-diff`, and atomic `save-results` |
| Python 3.9+ engine | `engine/separar.py` | Locked line-selective `--append --prepare` git staging for shared `SKILL-LOG.md` files |
| Core skills | `skills/{skill-match,skill-end,skill-creator,skill-stocktake}` | Four portable workflows following Progressive Disclosure (`< 450` lines) |
| Local steward | `engine/local_steward.py` | Offline HTML reports with weekly delivery on macOS, Windows and Linux |
| Team steward bot | `steward-bot/` | Optional Phase 2 autonomous steward built on `@grok/agent-sdk` |

## Capability Matrix by Agent

| Capability | Antigravity | Claude Code | Cursor | Codex, Grok Build, Hermes |
|---|---|---|---|---|
| 4 core skills | Automatic (plugin) | Automatic (plugin) | Via `./install.sh` (`~/.claude/skills`) | Via `./install.sh` |
| `rules/AGENTS.md` | Plugin or `AGENTS.md` | Include in `CLAUDE.md` | Include in `AGENTS.md` | Include in `AGENTS.md` |
| Pre-step routing (`skill-match`) | Automatic hook | Automatic hook | Via `AGENTS.md` | Via `AGENTS.md`. Optional hook in Grok Build |
| Usage tracking | Native (`hooks.json`) | Native (`.claude-plugin/hooks.json`) | Optional hook | Optional integration in Grok Build and Hermes. Agent declaration in Codex |
| Correction detection via hooks | Yes | Yes | No | Optional in Grok Build |
| Skill assessment during each task | Rules and second check | Rules and second check | Rules and optional reminder | Rules for all. Optional second check in Grok Build and Hermes |
| Register a prepared functional test | On approval | On approval | On approval | On approval |
| Write a missing test when the proposal offers Codex | Codex CLI | Codex CLI | Codex CLI | Codex CLI |
| Second agent for independent review | Optional | Optional | Optional | Optional |
| Second opinion from another company’s model | Optional. Codex | Optional. Codex | Optional. Can only lower a recommendation | Optional. Claude for Codex and Grok Build. For Hermes it can only lower a recommendation |
| Opening reminders | Terminal or app | Session message | — | Grok Build notification and Hermes terminal with integrations |
| Notice on macOS | Yes | Yes | Yes | Codex, Grok Build and Hermes in a supported terminal |
| `skills_doctor`, `stocktake`, `SKILL-LOG` | Native | Native | Native | Native |

## How a proposal reaches you

1. **Your agent identifies where the change would help.** It starts with the current project’s graph, a map of how the parts of the system connect. If the graph is missing or unhelpful, it checks the local repository. It can also draw on skill usage and observations from earlier sessions. If there’s no history yet, evidence from the current task can be enough.
2. **The agent challenges the idea.** Is a change necessary? Would it solve the problem? Which task would benefit? A second agent reviews the proposal independently when available. Otherwise, the working agent checks its own reasoning. Even a plain `--propose` command generates a local recommendation and leaves the decision open.
3. **You review the recommendation and decide.** Run `python3 engine/session_learning.py --pending` to read open proposals or use `--show SLUG` with a full identifier to read one. The `--pending --json` option returns a summary for tools.

**Working across repositories?** Use `--work-context` to inspect local sources. Repeat `--repository PATH` or `--graph FILE` to include the relevant projects and graphs. The [review guide](docs/proposal-review.md) shows how to select evidence for the reviewer.

**See the recommendation when you decide, even on older proposals.** It stays above the details in the window and next to the decision prompt in the terminal. The summary explains in plain language what changes, how it helps your work and why the recommendation is to **approve** or **reject**. If information is missing, the summary flags the gap. Your history and past decisions stay intact. Other tools can display `decision_summary` from `--show SLUG --json` or read `recommendation` from `--pending --json`.

### Get a second opinion before you decide

**Off until you turn it on.** An agent can miss a mistake in its own proposal. With this option, Skill-Forge asks a model from another company to try to prove the proposal wrong. Proposals written with Claude go to Codex. Proposals written with Codex or Grok go to Claude. You need Codex CLI or Claude Code installed and signed in.

```bash
python3 engine/preferences.py second-opinion on    # says what is sent and asks you to confirm
python3 engine/preferences.py second-opinion off
```

| Who disagrees | What changes on the card |
|---|---|
| A model from another company | The recommendation, in either direction |
| A model from the author’s own company, or any model when the author is unknown | It can only lower the recommendation to **reject** |
| A check made by Skill-Forge, such as a failed test or a skill that changed | It always wins. No model can lift it |

**You still cast the vote.** The card names the reviewer and shows the strongest objection. The author’s opinion stays in the details. The work runs in the background, and a card without an answer says so. After a failure the kit waits longer before each new attempt and stops after four rounds for the same version of a proposal. A later failure never erases an answer already saved. Turning the option off stops new requests and keeps the answers you already have. See [what leaves your computer](#data-and-providers).

### See the proposal where you work on a Mac

**A small card on macOS lets you keep working.** It can appear over Codex, Antigravity, Claude Code, Cursor or a supported terminal running an agent, including Grok Build and Hermes. It shows what would change, why, the recommendation and the strongest objection when available. **Read and decide** opens the review window. **Later** postpones that version for four hours.

The review card is local to your Mac. The same setting also controls backup alerts on macOS, Windows and Linux. Both are on by default. Turning them off keeps in-app and terminal reminders available.

```bash
python3 engine/preferences.py notice off
python3 engine/preferences.py notice on
```

### Try the kit without interrupting your work

**Your agent keeps learning during a rehearsal.** On macOS, Windows and Linux, a queue in a system temporary folder stays out of opening reminders, the Claude Code count and automatic second opinions. The floating Mac card stays closed. You can still use `--pending` to see the full list and `--review` to open a review.

**See what needs your decision.** With [the integrations enabled](docs/review-coverage.md#opening-reminders), each reminder gives the count and up to three proposal IDs. Grok Build records a notification and Claude Code receives a session message. Antigravity sends the reminder to the app or writes it directly to the terminal. In a local Hermes session, the first prompt triggers the terminal message. You never have to ask the model to repeat the list.

**Did it get through?** Run `python3 engine/session_learning.py --notice-history --json` to see recent attempts. For example, `emitted` means the kit sent the message. A terminal write or visible window can confirm `displayed`. Neither tells you whether someone read it. For Grok Build, use `--notice-history --grok-session UUID` with the session ID to check the client's own record.

**One backup alert if delivery fails.** Skill-Forge groups simultaneous failures for the same proposal and checks again for a decision, a change or a postponement. If local history is unavailable, direct reminders still work but the kit cannot start a backup alert. A missing confirmation alone never triggers another alert. Without an available desktop, you can still review the queue. Learning and proposals continue either way.

**Later** silences reminders for that version across agents sharing the queue for four hours. Other proposals can still reach you. To check the difference, run `python3 engine/session_learning.py --pending --json` (on Windows, use `py -3`). `pending` counts everything awaiting a vote. `notice_count` counts what can appear now. A real proposal to add a functional test follows the same rules as any other improvement.

For a [practice project](docs/automatic-review.md) outside the temporary directory, use a separate data folder and set `SKILLFORGE_REHEARSAL=1` in that session. Keep your everyday queue in a persistent folder so you continue to get your usual notices and second opinions.

## What happens when you approve

**1. See the exact change.** The [project rules](rules/AGENTS.md) ask your agent to test a copy with a concrete example and include the result in the proposal. The review can flag an edit that leaves the original program untouched even if the agent reports that the test passed. Only a person can approve. If you already use the kit, refresh the rules with `--rules-only` and start a new session.

**2. Approve once.** Open the window with the full proposal ID. Enter your name the first time and, if you like, a reason. For a prepared edit, choose **Approve and apply**. The local queue keeps working after the window closes. For an idea that still needs an edit, such as a suggestion from the second check, choose **Approve**. In that case the active agent needs to prepare, test and apply the change.

```bash
python3 engine/session_learning.py --show "<slug>"
python3 engine/session_learning.py --review "<slug>"
python3 engine/session_learning.py --receipt "<slug>"
```

**Already approved but still waiting?** Run `python3 engine/session_learning.py --review` to see pending votes followed by outstanding installations, even when there is nothing to vote on. After fixing a failure, select **Retry application** to reuse the original approval for that change. Pressing Enter defers it. Queued or running work stays with the worker.

**3. Check the receipt.** Use `--receipt "<slug>" --json` for the details. Once the history check passes, the receipt answers three separate questions.

| Question | What to look for |
|---|---|
| Was the edit installed and recorded? | `applied` is true. |
| Did the registered tests pass on the installation? | `functional_verified` is true. A status of `not_configured` means there were no registered tests. |
| Did this change resolve the specific case? | `effect_verified` is true. The same check failed before the edit and passed on both the candidate and the installation. |

See `application.acceptance` for all three results. An example that already passed before the edit can protect existing behavior. It cannot establish that the edit fixed a problem. A check of written steps confirms their order in the document. It cannot predict every agent response.

If Skill-Forge recovered the original Hermes folder, the receipt says so. In the JSON receipt, look for `Hermes` in `application.recovered_links`.

**Want to check the test now?** From the kit folder, replace `orders` with your skill name. The first command lists the tests. The second runs them without opening a proposal or changing a decision. For an automatic registration, also look for two `detected` results in `application.controls` on the receipt.

```bash
python3 engine/session_learning.py --list-tests --skill orders
python3 engine/session_learning.py --run-tests --skill orders --json
```

**Already have a trusted test?** You can also register a Python file you reviewed outside the skills folder. This test runs with your permissions and receives the installed `SKILL.md` path. Replace the sample path and skill name or [try the stock example](docs/automatic-application.md#a-small-rehearsal).

```bash
python3 engine/session_learning.py --register-test "/absolute/path/to/check.py" --skill orders --test-name stock
```

If the test file changes, review it and register it again. To remove the registration, use `--unregister-test stock --skill orders`. The [guide](docs/automatic-application.md#read-the-receipt) explains the results and how to inspect them with `--show "<slug>" --json` and `--verify-chain` as separate commands.

**Writing proposals in the terminal?** For an existing skill, `--text` alone or `--text-from` now supplies the exact paragraph to append. To keep your explanation separate, use `--text` to explain and `--instruction` for the new paragraph. Use `--change-from` to replace a conflicting instruction, update supporting files or create a skill. The [automatic application guide](docs/automatic-application.md) shows how to include the agent’s example with `--tested` and automatic checks with `--must-contain` and `--must-not-contain`. The engine treats proposed commands as text. If an isolated test covers a bundled Python script, the kit runs the installed script inside Docker.

**If something goes wrong**, Skill-Forge keeps your approval. Check `--pending` for the reason. If the Hermes folder is missing, replaced or redirected, the kit pauses the update and leaves other profiles untouched. Restore the original folder or, if Codex was unavailable, restore access. Then use `--retry "<slug>"` with the full proposal ID. The kit reuses any attached test or asks Codex to write the missing one if you approved that option.

**A temporary test outage can clear on its own.** If a registered functional test returns code `75` or times out while applying a prepared improvement to an existing skill, Skill-Forge tries to restore the previous version. After two attempts, if the problem persists and restoration succeeded, it schedules more attempts in the background. Your approval still applies and you can close the approving app. Check `--pending --json` or `--receipt SLUG --json` for the next scheduled attempt.

If the test reports a wrong result or the scheduled attempts run out, inspect the failure and fix the cause before using `--retry SLUG`. After an interruption such as a machine restart, use `--resume` from the original installation to continue the queue. See [automatic retries](docs/automatic-application.md#automatic-retries) for eligibility and timing.

**Want to see the test message?** In the kit folder, replace `<slug>` with the full proposal ID. This command only reads the local evidence. It leaves the skill and your decision unchanged.

```bash
python3 engine/session_learning.py --receipt "<slug>" --failure-output
```

**Ideas without an edit.** Use `--suggestion-only` to save an idea. For these ideas, older proposals without edits or a skill the kit can’t locate, the active agent should implement, test and log the change immediately after approval. A standalone terminal records the decision and keeps the work open. The weekly report only reads the queue.

## The Approval Gate, and Its Limit

`session_learning.py --decide` records who decided (`--by`), why (`--reason`) and whether it ran in a terminal. It refuses a decision with no name, a placeholder, or an agent signing as itself. That makes every decision nominal and auditable. It does not make it authentic: a command line cannot tell a person from an agent that types a person's name.

The gate an agent cannot pass is a human review enforced by the git host. If your team shares a skills repository:

1. Copy [`templates/CODEOWNERS`](templates/CODEOWNERS) to `.github/CODEOWNERS` in that repository and name the people who may approve a skill.
2. Protect the default branch: require a pull request, require review from Code Owners, dismiss stale approvals, and do not allow bypassing.
3. Give coding agents their own GitHub account. An agent that uses your login approves as you.

## The Proposal Ledger

Every step of a proposal (created, accepted or rejected, applied) is one line in `$SKILLFORGE_DATA/state/ledger.jsonl`. Each line carries the hash of the line before it, and an anchor file next to the ledger holds the count and the last hash. The proposal files in `state/proposals/` are a projection of the ledger: `--decide` and `--applied` refuse a proposal whose file differs from the ledger or that the ledger never recorded, so a file edited by hand cannot skip the approval gate. `--applied` also refuses until `SKILL-LOG.md` has a row that names the proposal's slug.

```bash
python3 engine/session_learning.py --verify-chain   # 0 intact, 2 a problem was found, 1 nothing to verify
```

`skills_doctor.py` runs the same check when it checks this machine (without `--no-globals`). Proposals made before 1.4.0 enter the ledger as they stand when the first proposal or decision starts it; each one is recorded as `adopted`, not as a decision anybody watched.

A command that stops half-way is not damage. Creating a proposal, deciding it, attaching its test and marking it applied are each staged next to the final file, recorded in the ledger, and only then given the name. The next queue command, whichever it is, finishes a step whose line is in the ledger, drops one whose line is not, and brings the anchor up to a line that an interrupted write left without one; it says so on stderr. The review journal (`state/reviews.jsonl`) is a chain of its own and is closed the same way, by any queue command and by `--reviews`, `--reviewed`, `--use --task` and `--evidence`. The receipt of an application is a step like the others, and its line decides for the effect too: once the ledger holds `applied`, the edit or the registered test stays, and until then a failure undoes it. An application that stopped after installing and before its record is found in place by `--retry` or `--resume`: the checks and the functional tests run again on what is there, nothing is written twice, and the receipt says `resumed`. A cut tail, an edited record and a file the ledger never recorded are still refused, and so is the first record of a new ledger when it has no anchor at all. `skills_doctor.py` and the weekly report only read: they show an interrupted write until a queue command settles it.

A damaged ledger stops new proposals, decisions and applications. Preserve the damaged files. Restore the proposal files, `ledger.jsonl`, `ledger.jsonl.anchor.json` and the skill log from the same trusted backup, then run `--verify-chain`. Version 2.0 refuses to infer a human decision from a reviewed proposal whose history is missing.

The level, stated plainly: the ledger reveals accidents, a cut tail and careless edits. Someone who controls the data directory can rewrite the ledger and its anchor together. For a record that resists that, keep the skills in a repository whose reviews the git host enforces (see above).

## Privacy

The local check compares script output and the agent’s answer in memory. The automatic review record keeps signals such as counts, failures and identifiers derived for the task. It leaves out the full output. Reasons and proposals written by the agent are saved locally.

By default the hooks keep, for each prompt, its length and a short hash, never its text. Set `SKILLFORGE_LOG_PROMPTS=1` to also keep the first characters of a prompt that corrected a skill or that no skill matched; any other value keeps the default. To remove text kept earlier, including by versions before 1.4.0:

```bash
python3 engine/session_learning.py --purge-prompts
```

Agent notes recorded with `--observe` are not prompt text, and they stay. A telemetry file is replaced by a new one once it passes a size limit; a few older generations are kept (`ROTATED_GENERATIONS` in `engine/paths.py`) and anything older is deleted. A prompt reads only the end of each file.

## Data and providers

The Python engine stores telemetry, proposals, the ledger, the router index and stocktake verdicts locally in `SKILLFORGE_DATA`. It has no built-in model API.

**When Codex writes a missing test**, Skill-Forge calls the Codex CLI installed on your computer. The CLI may send `SKILL.md` and the Python modules it references by path under `scripts/` to the Codex provider. This fallback is on by default for new automatic test proposals that disclose it. Prepared tests and decision tables skip this call. To disable it, set `SKILLFORGE_TEST_AUTHOR=off` in the environment running Skill-Forge before approval.

**When you turn on the second opinion**, Skill-Forge calls Codex CLI or Claude Code on your computer, with the accounts signed in there. For each pending proposal it can send OpenAI or Anthropic the proposal, the evidence your agent wrote, the edit and the `SKILL.md` it would change. It first removes known key formats, long numbers, e-mail addresses and the path to your home folder. It can’t recognize names or other private text. Each request uses quota from your own plan. The option is off by default, and only a confirmation in a terminal or `SKILLFORGE_SECOND_OPINION=on` turns it on. To stop, run `python3 engine/preferences.py second-opinion off` or set `SKILLFORGE_SECOND_OPINION=off`.

Manually registered Python tests run with your account’s permissions. Only register code you trust. Agent-written tests run in a separate local Docker container with no network access or shared folders.

A failed test can print sensitive information. Skill-Forge keeps [limited failure evidence](docs/automatic-application.md#local-evidence-of-a-rejection) in the local state folder. Treat test output as data and review it before sharing. Each new rejection or successful application removes records older than 30 days and keeps at most the 40 most recent records.

Your coding environment controls which models receive tool results and where those models run. Keep the output of `--work-context` private. Send the reviewer only the proposal packet with verified facts and their references. Leave out names, private paths, secrets, messages and transcripts. Keep private files outside folders the team bot can read.

The optional team steward bot uses the following services.

| What leaves the machine | Goes to | When |
|---|---|---|
| Slack thread text, pull request diffs and comments, the files the bot reads in its allowed folders, and the engine's reports | Cursor, which runs the agent loop and calls the model in `SKILLFORGE_MODEL` (default `grok-4.7`; the model id also picks the model's vendor) | Every turn the bot takes |
| The bot's repository and its data | Cursor, on managed hosting (`agent-sdk deploy`); Cursor's Privacy Mode then covers the model requests | While the bot is deployed |
| Digests and thread replies | The Slack channel in `SKILLFORGE_SLACK_CHANNEL` | Weekly, or when someone asks |
| Reviews, comments, the weekly report branch and its pull request | The pull request under review, and the repository in `SKILLFORGE_GITHUB_REPO` | On review, and weekly |

Self-hosting (`agent-sdk serve`) keeps the repository on your server; the model requests still go to Cursor, which runs the loop. The SDK has no separate provider setting: choosing the model chooses who receives the prompts.

## Routing and Usage

`skill_match.py` scores a skill by the cosine between the prompt and the skill's name and description, from 0 to 1. Prompt words that no skill uses are left out, function words ("to", "what", "de") are ignored, and a hyphenated word also counts as its parts. A skill under `0.10` is not shown; the prompt hook suggests skills from `0.20` up. Both lines were set on the labelled prompts in `tests/test_router_ranking.py`, which fail when a change moves a prompt across them. The saved index carries a version and is rebuilt when the engine's differs. Words are reduced to a short root, in English and Portuguese, so "create" matches a description that says "creating" and "auditar" one that says "audit". A root of three letters stays whole, so "criando" does not reach "criar".

A request to compare the installed Skill-Forge engine with a release takes priority over the usual score thresholds. The offline router prefers `allla-defeitos-loop`, then `systematic-debugging`, when installed. If neither is available, it recommends reproducing the difference in a copy. Requests to create a skill still follow the usual ranking.

The usage `stocktake.py scan` reports (`7d`, `30d`) counts sessions, not reads: a skill opened three times in one session is one use, and the `SKILL.md` reads of a stocktake session are not uses. Host blocks pasted into a prompt, such as system reminders and automatic notices, neither route nor count as a correction.

## Environment Variables (Optional Overrides)

| Variable | Default | Purpose |
|---|---|---|
| `SKILLFORGE_ROOT` | the kit folder that holds `engine/` | Path to the kit root. The engine never reads `~/.skillforge/root`; that file is the last fallback of the shell snippets inside the skills |
| `SKILLFORGE_DATA` | `~/.skillforge` (or `PLUGIN_DATA`) | Base directory for state, logs, and index |
| `HERMES_HOME` | `~/.hermes` | Absolute path to the Hermes profile. The installer links skills under `skills/skill-forge` in this profile. |
| `SKILLFORGE_STORE` | Installed store, then a populated `$SKILLFORGE_DATA/skills` or `<root>/skills` | Selects the store for this session. An explicit `--store` takes priority. The universal installer saves the choice in `$SKILLFORGE_DATA/active-store.json`. |
| `SKILLFORGE_LOG` | `$SKILLFORGE_DATA/SKILL-LOG.md` | Append-only skill audit log |
| `SKILLFORGE_HIGH_IMPACT` | unset | Comma-separated names of skills to consider for a test after one confirmed task |
| `SKILLFORGE_TEST_AUTHOR` | `codex` | Set to `off` to disable automatic calls to Codex for missing tests. Your agent can still prepare a test. |
| `SKILLFORGE_SECOND_OPINION` | unset (off) | `on` lets Skill-Forge send pending proposals to another company’s model. `off` stops it. Either one wins over the choice saved by `engine/preferences.py`. See Data and providers |
| `SKILLFORGE_NOTICE` | unset (on) | `off` disables the Mac review card and backup desktop alerts. It overrides the saved preference |
| `GROK_HOME` | `~/.grok` | Where to check local notifications in the current Grok conversation or the session you select |
| `LOCALAPPDATA` | set by Windows | The kit can use a private folder under the user’s local Temp directory for backup delivery receipts |
| `SKILLFORGE_HERMES_SESSION` | internal | The Hermes plugin supplies a session fingerprint to prevent repeats |
| `DISPLAY`, `WAYLAND_DISPLAY` and `DBUS_SESSION_BUS_ADDRESS` | set by Linux | Identify the local display and notification service |
| `GROK_HOOK_EVENT` | set by Grok Build | Identifies the current event, including session startup. No user configuration needed. |
| `SKILLFORGE_HERMES_PID` | internal | The Hermes plugin passes its process ID to the Mac card for this session. No configuration needed. |
| `SKILLFORGE_REHEARSAL` | unset | `1` pauses automatic reminders, counts, the Mac card and second opinions in this session. Use a separate queue. |
| `SKILLFORGE_LOG_PROMPTS` | unset (off) | `1` keeps the first characters of corrected and unmatched prompts; see Privacy |
| `SKILLFORGE_STATE` | `$SKILLFORGE_DATA/state` | Telemetry, proposals and the proposal ledger |
| `SKILLFORGE_RESULTS` | `$SKILLFORGE_DATA/stocktake-results.json` | Stocktake verdicts |
| `PLUGIN_ROOT`, `CLAUDE_PLUGIN_ROOT` | set by the host | Kit root when it runs as an Antigravity or Claude Code plugin; `SKILLFORGE_ROOT` wins |
| `SKILLFORGE_MODEL` | `grok-4.7` | Steward bot: the model it runs on, which also picks the model's vendor; see Data and providers |
| `SKILLFORGE_MODEL_PARAMS` | the default model's own | Steward bot: model parameters as `key=value` pairs separated by commas; a malformed list stops the bot |
| `SKILLFORGE_PYTHON` | `python3` | Steward bot: the Python that runs the engine |
| `SKILLFORGE_ENGINE_DIR` | `<root>/engine` | Steward bot: where the engine scripts are |
| `SKILLFORGE_ALLOWED_ROOTS` | unset | Steward bot: extra folders it may read, separated like `PATH` |
| `SKILLFORGE_SLACK_CHANNEL` | unset | Steward bot: the only Slack channel it posts to |
| `SKILLFORGE_GITHUB_REPO` | unset | Steward bot: the only repository where it opens pull requests (`owner/repo`) |

## Exit Codes

Every engine command answers with one of three codes, so a script or a CI step can tell what to fix:

| Code | Meaning | Examples |
|---|---|---|
| `0` | The command succeeded. | `--propose` saved a proposal for a human to decide. |
| `1` | It could not run, so nothing was judged. | store not found, empty store, unreadable input file, `git` failure |
| `2` | It ran and refused the input by rule. | a skill breaks a rule, `--check` finds a collision, an invalid batch, a decision without `--by` |

Before 1.3.0, `skills_doctor.py`, `skills_link.py --check` and `separar.py` exited `1` on a refusal. A caller that only checks for a non-zero code is not affected.

## Verify Locally

```bash
python3 -m unittest discover -s tests -v
python3 engine/skills_doctor.py --store skills --no-globals
python3 tools/mutants.py      # plants known defects in a copy; every one must be caught
python3 tools/bench.py        # measures the speeds the docs publish (see docs/claims.md)
```

[GitHub Actions](.github/workflows/ci.yml) runs on pull requests and pushes to `main`. The Python suite runs on Linux with 3.9 and 3.13 and on Windows with 3.13. Linux also exercises the isolated Docker runner. The macOS job checks the review window, background work and functional test workflow. The optional team bot uses Node 22.13 or later.

Before running the mutation tests, run `npm ci --ignore-scripts` in `steward-bot/`. After changing the engine, run `python3 tools/bench.py --write` and include `docs/claims.md` in your commit. CI verifies the saved measurements.

## Phase 2 — Team Steward Bot (`steward-bot/`, `@grok/agent-sdk`)

For shared team skill repositories, `steward-bot/` packages a hardened team steward built on `@grok/agent-sdk`:

- **Hardened Runtime (`bot/agent.ts`):** Read-only built-in harness allowlist (`read`, `grep`, `glob`, `ls`) plus `local: { sandbox: true }`, path containment in `bot/lib/engine.ts` (`SKILLFORGE_ALLOWED_ROOTS` for extra roots), and zero shared cross-channel memory journal (preventing private Slack DMs from leaking into public GitHub PR sessions).
- **Weekly Schedule (`bot/schedules/weekly-stocktake.ts`):** Runs every Monday at `12:00 UTC` (`0 12 * * 1`), executes `run_skills_doctor`, `run_stocktake_audit`, and `list_pending_proposals` with zero model tokens first, deduplicates with CAS claims via `host.kv`, and wakes a Slack thread (`buildSlackAuthContext`) only when actionable findings exist. A doctor run that checked nothing counts as a finding. Skills are compared by content with the last weekly report, which the bot keeps as its own memory: it never saves a verdict on a person's behalf. Requires `SKILLFORGE_SLACK_CHANNEL` to dispatch Slack threads; leaves the week unmarked if Slack delivery fails so retries recover cleanly.
- **GitHub Channel (`bot/channels/github.ts`):** Uses `cursorAccount: true` with `checks: true` (opting the Cursor Account token up to `contents-write` without hardcoding repositories), paginates all PR files to review non-draft PRs touching `skills/`, `SKILL.md`, or `SKILL-LOG.md`, filters bot authors, and responds to `@skill-forge-steward` comments via `submit_skill_pr_review`. Only comments by an owner, member or collaborator of the repository wake it. GitHub shows a member whose organization membership is private as a contributor, so that person must be a collaborator or make the membership public.
- **Slack Channel (`bot/channels/slack.ts`):** Uses `envPrefix: "SKILLFORGE"` (`SKILLFORGE_SLACK_BOT_TOKEN` + `SKILLFORGE_SLACK_APP_TOKEN`) with `toolApprovals: true`.
  - **Approval mode note:** Native Slack Approve and Deny button clicks on `needsApproval` tools (`open_stocktake_pr`) resolve over Socket Mode (`npx agent-sdk serve`). On Cursor-managed v2 hosting (`npx agent-sdk deploy`), approve parked calls via the Cursor dashboard or API, or wire custom `onBlockAction` handlers.
- **6 Server Tools (`bot/tools/`):**
  - Read-only (`effect: "read"`): `run_skills_doctor` (answers `ok`, `failed` or `no_data`; in a pull request session it checks the changed skills at the head commit, downloading only the text of each `SKILL.md` and never a script), `run_stocktake_audit` (flags skills `>= 450` lines), `list_pending_proposals`.
  - Governed writes: `post_slack_digest` (`idempotent` unless `force: true`, KV weekly dedupe; only to `SKILLFORGE_SLACK_CHANNEL`), `open_stocktake_pr` (`effect: "write"`, `needsApproval: true`, KV + GitHub PR dedupe; only to `SKILLFORGE_GITHUB_REPO`), `submit_skill_pr_review` (`effect: "write"`, bound to the active PR session and to the commit doctor checked; it requests changes or comments and never approves, so approval stays with a human reviewer).
  - **Old change requests:** since the bot cannot approve, it withdraws a change request that doctor caused once doctor passes on a new commit. A request made for any other reason stays until a person dismisses it, and so does every request where GitHub keeps dismissal to administrators. The tool says which ones still block.
- **GitHub sessions:** text there comes from strangers and answers are public, so `post_slack_digest`, `list_pending_proposals`, `run_stocktake_audit` and `open_stocktake_pr` are refused in pull request and issue sessions, and `run_skills_doctor` answers only about the pull request.
- **Data directory:** the bot reads the one the engine writes, `~/.skillforge` by default. On a server that is not where your team works, point `SKILLFORGE_DATA` to the shared one, or proposals and usage counts will be empty.

### Verify `steward-bot/` Locally (No API Key Required)

```bash
cd steward-bot
npm ci --ignore-scripts   # installs exactly what package-lock.json pins
npm run check
npm test
npx agent-sdk validate --dir .
npx agent-sdk info --dir . --json
npx agent-sdk tool call run_skills_doctor --dir . --input '{}'
npx agent-sdk tool call run_stocktake_audit --dir . --input '{}'
npx agent-sdk eval --dir . --list
```

### Connect Slack, GitHub & Run or Deploy

Before pointing the bot at your team, rehearse it once against a test channel and a test repository: [`steward-bot/REHEARSAL.md`](steward-bot/REHEARSAL.md) is the script, with the part that needs no credentials already run. The rest has not been run: as of 2026-12-19 the bot has never posted to a real Slack channel or reviewed a real pull request.

```bash
cd steward-bot
npx agent-sdk login
npx agent-sdk slack create --dir . --prefix SKILLFORGE
npx agent-sdk slack doctor --prefix SKILLFORGE
# Required for anything the bot posts to Slack; it has no other channel:
export SKILLFORGE_SLACK_CHANNEL=C0123ABCDEF
# Required for consolidation PRs; the bot refuses any other repository (owner/repo):
export SKILLFORGE_GITHUB_REPO=owner/skills-repo
# Self-hosted Socket Mode (supports interactive Slack Approve/Deny cards):
npx agent-sdk serve --dir . --dev --cursor-events --repo owner/skills-repo
# Or managed hosting (approve parked calls via Cursor dashboard or API):
npx agent-sdk deploy --dir . --cursor-events-repo owner/skills-repo
```

## Brand Assets

Both light (default) and dark `1024×1024` icons (vector SVG + PNG) live under `assets/`:
- Light (default): `assets/allla-skill-forge-light.png` · `assets/allla-skill-forge-light.svg`
- Dark: `assets/allla-skill-forge.png` · `assets/allla-skill-forge.svg`

## License

MIT — see [LICENSE](LICENSE).
