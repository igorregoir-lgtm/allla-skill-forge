# Rehearsing the steward bot against real Slack and GitHub

Every test of the bot runs against fakes. Before a team relies on it, run it once against a
Slack channel and a GitHub repository made for the purpose. This page is the script: stage 0
needs no credentials and was run on 2026-12-15; stages 1 and 2 need a person, because they
sign in to accounts and create a Slack app.

**Status on 2026-12-19:** stages 1 and 2 have not been run. The maintainer chose not to set up
a Slack app for now, so the bot's path through real Slack and GitHub is unrehearsed. Whoever
deploys the bot first runs them, and records the results here.

## Stage 0: the real runtime, no credentials

`agent-sdk tool call` runs one tool inside the real SDK runtime, against the real engine, with
no model turn. From `steward-bot/`:

```bash
SKILLFORGE_STORE=../skills SKILLFORGE_DATA="$(mktemp -d)" \
  npx agent-sdk tool call run_skills_doctor --dir . --state-root "$(mktemp -d)" --json
```

| Tool | Result on 2026-12-15 |
|---|---|
| `run_skills_doctor` | ok: 4 skills, 0 errors, 0 warnings |
| `run_stocktake_audit` | ok: 4 skills, 4 awaiting a verdict |
| `list_pending_proposals` | ok: no proposals, nothing unreadable |
| `post_slack_digest` | refused: `SKILLFORGE_SLACK_CHANNEL is not set` |
| `open_stocktake_pr` | refused: `SKILLFORGE_GITHUB_REPO is not set` |
| `submit_skill_pr_review` | refused: needs an active GitHub pull request session |

Without its two tokens the Slack channel stays idle instead of failing.

`tool call` is the operator calling a tool directly, so `needsApproval` does not stop it: the
approval card exists for the model's calls. Never call `open_stocktake_pr` this way while
`SKILLFORGE_GITHUB_REPO` names a real repository.

## Stage 1: what a person sets up

1. Sign this machine in to Cursor, which runs the model: `npx agent-sdk login`. It opens a
   browser and stores a key you can revoke in the Cursor dashboard.
2. Create a private test repository that holds a copy of the kit's `skills/`, for example
   `gh repo create <owner>/skill-forge-rehearsal --private`, and push the copy to it.
3. Create a Slack channel for the test in a workspace where you may install apps.
4. Create the bot's Slack app:
   `npx agent-sdk slack create --dir . --prefix SKILLFORGE --name "Skill-Forge steward (rehearsal)"`.
   The wizard writes `SKILLFORGE_SLACK_BOT_TOKEN` and `SKILLFORGE_SLACK_APP_TOKEN` to
   `steward-bot/.env.local`, which git ignores, without printing them.
5. Invite the bot to the channel, then check:
   `npx agent-sdk slack doctor --dir . --prefix SKILLFORGE --channel <channel id>`.
6. Connect GitHub in Cursor for the test repository (Settings, or the Cursor dashboard), and
   check `gh` with `npx agent-sdk github doctor`.
7. Set the three destinations, in `.env.local` or the shell:
   `SKILLFORGE_SLACK_CHANNEL=<channel id>`,
   `SKILLFORGE_GITHUB_REPO=<owner>/skill-forge-rehearsal`,
   `SKILLFORGE_STORE=<path of the test repository's skills/>`.

## Stage 2: the scenarios

Start the bot with `npx agent-sdk dev --dir .` and run each line. Write down what happened.

| # | Do | Expect | Shows |
|---|---|---|---|
| 1 | Mention the bot in the channel: "run the doctor" | One reply in a thread, with the doctor's counts | Slack in, tools, a threaded reply |
| 2 | Ask for the weekly digest, then ask again | One message; the second answer says it was already posted | The week is posted once |
| 3 | Ask it to open the stocktake pull request, and deny the card | Nothing on GitHub | The approval gate |
| 4 | Ask again and approve | One pull request on the test repository, on the report branch | Approval reaches GitHub |
| 5 | Open a pull request in the test repository that edits a `SKILL.md`, then run `npx agent-sdk github replay <owner>/skill-forge-rehearsal#<n> --dir . --action opened` | A review that comments or requests changes, never an approval | GitHub in; the bot cannot approve |
| 6 | Comment on that pull request from an account outside the repository | The bot does not act on it | Outsiders cannot steer it |
| 7 | In that GitHub session, ask for the Slack digest | Refused | A GitHub session cannot reach Slack |

When every line holds, point the three destinations at the team's channel and repository;
nothing else changes.

## Afterwards

Remove the rehearsal app (`npx agent-sdk slack destroy --help` names the flags), delete the test
repository if you no longer need it, and revoke the Cursor key if this machine will not run the
bot again.
