# Did the agent review each skill?

Run the following from the kit directory with the same data folder as the agent. The first command shows all recorded tasks. Copy a task ID from its output for the second command.

```bash
python3 engine/session_learning.py --reviews
python3 engine/session_learning.py --reviews --task TASK_ID --json
```

On Windows you can substitute `py -3` for `python3`. Use `--language pt-BR` for Portuguese labels. Filter by `--skill NAME` or `--session ID`. The weekly report groups the last seven days by skill and puts missing reviews first. It omits review reasons and task IDs.

| Result | What you can verify |
|---|---|
| `no_change` | The agent recorded what it checked and why it recommends keeping the instructions. |
| `proposed` | The agent or the local engine saved or linked a proposal. Use `--show SLUG` to read it. Approval is separate. |
| `missing` | A use was recorded but the assessment is absent or inconclusive. Look for a reason, including any conflict with the result. |
| `no_data` | There are no matching records. Review coverage is unknown. |

The report counts each skill once per task. Running a skill after an early `no_change` assessment reopens the review. Reading the same file again through a hook keeps the execution evidence. Repeated hook events for the same task and skill preserve a linked proposal. A new request starts fresh even if its wording is identical. The usage chart still counts sessions.

In JSON, check `status` for `complete`, `incomplete` or `no_data`. A complete report means every recorded use has an assessment. Check each reason against the actual work. Hosts can miss uses, and older sessions without task IDs have no retroactive assessment. Exit code 0 means the query ran. A broken journal returns 1. The separate `--evidence` summary shows counts or `unavailable`.

## What the local engine can catch

With execution hooks active, the engine takes a second look when the agent records `no_change` and when the host signals the end of the turn. It can create a pending improvement even if the agent missed the problem and nobody asked for a review. Look for `"reviewer": "local"` on the item in `--reviews --json`. The engine never marks an unreviewed skill as `no_change`.

- **A repeated identifier inflated a total.** A simple Python script prints a list and its count from the same column. The instructions say the column is unique. The output has three entries but only two distinct identifiers. The engine can suggest counting each identifier once.
- **A required field is absent.** The instructions explicitly list `Required JSON fields: count, currency`. The script returns a complete JSON object with only `count`. The engine can suggest checking both fields before delivery.
- **The cause is uncertain.** A failed command, a reported workaround or a different labeled total in the final answer can reopen a review as `missing`. This gives the agent a reason to investigate. The engine needs enough evidence to recommend a specific fix.

The adapters can read complete text and supported byte-encoded results. They ignore ambiguous or truncated output. For a supported sequence of commands with a clear separator, the kit can isolate the script's output. A success code for the whole sequence cannot establish that the script succeeded. Run the script on its own to resolve that uncertainty.

These checks use the selected skill's instructions, supported local Markdown references and the observed run. They never execute the script again. The engine rechecks the source before saving a suggestion, reuses an equivalent open finding for the same version and preserves an existing decision. The [proposal card](proposal-review.md) explains the change, benefit and recommendation. The agent can still propose other improvements at any point.

Some hosts signal completion while a second agent is still working. If a tested edit for the same script arrives later in the same task, the two records authorize different things. The earlier idea points to the edit and recommends checking it before deciding. A vote on the idea never authorizes a later edit. Compare their scope before deciding.

## Start with the project rules

Update the managed rules with `./install.sh --rules-only /path/to/project/AGENTS.md`, or use the file your agent loads, such as `CLAUDE.md`. Run the installer from the kit directory in Bash, including Git Bash on Windows. The universal installer leaves app settings untouched. The Claude Code and Antigravity plugins include execution hooks. Grok Build and Hermes have optional integrations below. Restart the client after setup.

Use the same kit, data folder and skill store in the agent and your reporting shell. Set `SKILLFORGE_ROOT`, `SKILLFORGE_DATA` and `SKILLFORGE_STORE` to absolute paths if the defaults differ. The store directly contains `NAME/SKILL.md` for each skill. Its `name` header must match the folder name.

## Capture use in Grok Build

1. Review the [Grok Build hooks](../integrations/grok/hooks.json). The commands need `sh` and Python 3.9+ on the app's search path. On Windows, make Git Bash's `sh` available to the app.
2. In Grok Build with Claude compatibility enabled, merge the seven event lists under `hooks` into `~/.claude/settings.json`. On Windows use the `.claude` folder under your user profile. If the file is absent, create the folder and copy the example as `settings.json`. Keep existing settings and other hooks. This user-level file also affects Claude Code. Avoid loading Skill-Forge twice if the Claude Code plugin already supplies the same hooks.
3. Run `grok inspect --json` in the project. Check that the kit's commands appear for session start, prompt submission, tool use, permission denial, tool failure, stop and session end. Follow the client's folder trust prompts only for projects you trust. Start a new session and check for `"harness": "grok"` in `--reviews --json` after using a skill.

Upgrading an existing setup? Include `PermissionDenied` and `PostToolUseFailure`. If Grok reports one of those events for a recognizable `--propose` command tied to this task, session and installed skill, the review stays `missing`. Its `outcome` is `inconclusive` and `registration` is `blocked` or `interrupted`. When available, `observed` shows the counts from the earlier run. The journal omits the refused command, its text and the error details. The engine does not retry the command or create a replacement at turn end. A new execution can supply new evidence. A saved proposal remains linked even if a late failure arrives. Clients that omit these events cannot report a refusal this way.

The kit recognizes direct, literal submissions and a few common preparation steps. An arbitrary shell sequence or a command hidden inside another script can leave the result unknown. Refresh the [project rules](../rules/AGENTS.md) when upgrading so the agent knows to report a denial and stop trying to submit that proposal. The host controls permissions. The kit cannot enforce a host's policy across other tools.

The commands use `SKILLFORGE_ROOT` or the installer’s `root` file in `SKILLFORGE_DATA` (default `~/.skillforge`). If neither resolves to a kit, the commands exit quietly. To disconnect, remove only the entries you added.

## Capture use directly in Cursor

For a trusted project on macOS or Linux, review the [hook configuration](../integrations/cursor/hooks.json). If the project has no `.cursor/hooks.json`, copy the example there. Otherwise append the entry to the existing `hooks.postToolUse` list without duplicating it. The command uses a POSIX shell, Python 3 and the kit location saved by the installer. Open a new chat and follow any app prompts to review project hooks.

The [Cursor hook](https://cursor.com/docs/agent/hooks) observes successful `Read` calls for `skills/NAME/SKILL.md` and named `Skill` calls when available. The host supplies a conversation ID and a generation ID. The adapter sends a reminder back with a task ID. Remove just this entry to disconnect.

## Opening reminders

With the integrations below, the Claude Code and Grok Build session hooks and the first Antigravity invocation filter the same queue. Claude Code receives a [SessionStart message](https://code.claude.com/docs/en/hooks#sessionstart) with the count only when an item is eligible. Grok Build reads the top-level `systemMessage` as a user notification. Its model may not see that notification. Claude Code also receives the reminder in the session context, with an instruction to mention it in the reply only if asked. The message is separate from the review instruction. It does not require a persistent status bar extension.

Antigravity sends `metadata.user_markdown` to the app on the first invocation of the main conversation. Its CLI writes to its own foreground terminal or attached Windows console. The Hermes plugin runs `--agent-reminder --agent hermes` on the first prompt of a local CLI session. It writes a validated line to `stderr`, keeping JSON output separate. Both can work even if the model answers with one word. Hermes sends a session fingerprint and no prompt to the check. The check and its receipt each have a two-second timeout. If a redirected error stream is full, the plugin limits its wait. An uncertain write does not trigger a backup alert. Its opening log contains only the process ID and delivery status. Restart Hermes after updating the plugin.

### Resume the same conversation

A recorded delivery keeps the same version quiet in that conversation for four hours. A new conversation can show the proposal again. Choosing **Later** postpones that version for four hours across all clients sharing the queue. Neither rule hides a revised proposal. A short reservation prevents concurrent openings from sending the same message while delivery is still in progress.

Grok Build can also check its own local notification records when a conversation resumes. The kit reads at most the first and last 256 KiB of that session's log, looking for complete Skill-Forge notifications from the last four hours. A suffix such as `#A1B2C3D4` identifies the version next to the proposal name. A name alone, an incomplete record or an ambiguous match cannot silence a new version. The kit does not copy the conversation into its receipts.

If the usual receipt database is read-only, the kit tries a private directory for this queue under the system temporary folder on macOS and Linux or the user's local AppData Temp folder on Windows. It checks both locations when grouping alerts and reporting recent deliveries. The operating system can clear temporary files. Without a usable receipt or matching Grok notification, a reminder can appear again. No receipt is a review decision. Losing one never stops an assessment, proposal or approved update.

### Trace a reminder

Run `python3 engine/session_learning.py --notice-history --json` (on Windows, replace `python3` with `py -3`). The local history shows up to 50 recent attempts with times, agent, channels and up to three proposal IDs. It omits prompts, proposal bodies and raw session IDs. A missing or read-only history store does not stop direct reminders, assessments or proposals.

| State | What the evidence shows |
|---|---|
| `identified`, `forwarded` | The kit selected eligible proposals and then started a delivery attempt. Neither state confirms a write. |
| `emitted` | The message was written to a client, pipe or notification service. The client controls what appears. |
| `displayed` | The terminal accepted the line or a window passed the visibility check. This does not prove anyone read it. |
| `annotated` | Grok Build recorded the notification in the selected session. |
| `failed`, `recovering` | A delivery failed and a separate worker can try a desktop alert once. |
| `grouped`, `superseded` | A recent or ongoing attempt shares these versions, or the original versions no longer qualify. Grouping alone does not prove delivery. |
| `unavailable`, `unconfirmed` | The desktop was unavailable or visibility could not be verified. |
| `expired` | The queue check took too long. The worker discarded the stale alert. |

If Grok Build restricts writes, run `python3 engine/session_learning.py --notice-history --grok-session UUID --json` with the exact session ID. This diagnostic command checks only the first 256 KiB of the selected session's local log. No annotation there means the check cannot confirm delivery.

A confirmed failure can trigger one brief, noninteractive desktop alert. The worker checks the current queue and the shared four-hour postponement again. It groups overlapping failures for the same version within 12 seconds. Silence, a missing receipt and a successful pipe write never trigger a retry. On Linux, a window needs Tk and X11. Where only `notify-send` is available, a successful send counts as `emitted`. The alert cannot approve, reject or postpone anything. Set `SKILLFORGE_NOTICE=off` to disable it and the Mac card without affecting learning.

Use `--pending --json` to inspect the queue without starting follow-up. `automatic_notices` reports whether the queue permits automatic reminders. `notice_count` excludes postponed versions. `pending` and `items` still include them. The Mac card and optional second opinion have their own switches.

## Capture use directly in Hermes

When Hermes loads a skill, the plugin can point the agent to files referenced in the instructions. It checks paths inside the installed skill before including them in the session.

Choose the intended Hermes profile. Set `HERMES_HOME` first for a custom profile. From a trusted, stable kit checkout, link the adapter into that profile. Use a directory link so the adapter can find the engine in the kit. Keep any existing plugin with the same name intact. On macOS or Linux, run the following in Bash.

```bash
profile="${HERMES_HOME:-$HOME/.hermes}"
mkdir -p "$profile/plugins"
target="$profile/plugins/skill-forge"
if [ ! -e "$target" ] && [ ! -L "$target" ]; then
  ln -s "$PWD/integrations/hermes/skill-forge" "$target"
fi
```

On Windows, use PowerShell with permission to create symbolic links.

```powershell
$hermesHome = if ($env:HERMES_HOME) { $env:HERMES_HOME } else { Join-Path $HOME '.hermes' }
$plugins = Join-Path $hermesHome 'plugins'
New-Item -ItemType Directory -Path $plugins -Force | Out-Null
$target = Join-Path $plugins 'skill-forge'
$source = (Resolve-Path 'integrations/hermes/skill-forge').Path
New-Item -ItemType SymbolicLink -Path $target -Target $source
```

Add `skill-forge` to the existing `plugins.enabled` list in the profile's `config.yaml`. Preserve all other entries. For an empty configuration the section looks like this.

```yaml
plugins:
  enabled:
    - skill-forge
```

Start a new chat. The profile-wide plugin reminds the agent to check each used skill. It recognizes `skill_view`, direct `read_file` calls and supported `terminal` reads and script runs. Look for the task ID in the tool result's `skill_forge` field and `"harness": "hermes"` in the report. The plugin requests a final check after the reply and handles outstanding turns on session shutdown.

For an installed skill invoked or run during the turn, the plugin can block direct changes through `patch`, `write_file` and `skill_manage` when Hermes can resolve the target. The agent can still correct the deliverable, test a disposable copy and propose a change. This protection depends on Hermes tool support and does not cover arbitrary shell writes. A file read alone leaves maintenance available. To disconnect, remove the enabled entry and only the link you created.

## What can go unobserved

The execution hooks recognize simple commands with literal paths to installed skills, such as `python3 skills/dispatch/scripts/daily.py` from the store's parent folder. Pipelines, shell expansion, background jobs, truncated results and preloaded skills can escape detection. A client that omits tool results or the final event limits the checks. Cursor's optional adapter records reads and invocations only. With rules alone, the agent declares its own uses. If it skips both the declaration and the assessment, the omission is invisible.

File reads can be incidental. The report excludes reads of other skills in a stocktake task unless the agent invokes or explicitly declares them. Try the [workshop and script checks](automatic-review.md) with a private test queue.

## How records are made

The agent handles these commands during work. A person checking the report only needs `--reviews`.

1. A hook records use and supplies the task ID. When no hook reports a skill, `--use --skill NAME --json` creates a fresh task. Add `--session ID` if known. Use `--use --task ID --skill ANOTHER_NAME` for another skill in the same task.
2. After checking the result, the agent records `--reviewed --task ID --skill NAME --reason "what was checked and why the instructions suffice"` in its own words. A reason should be one short sentence, 10 to 500 characters. Leave out personal data, secrets, prompts and file contents. Read the returned status. If the engine has linked a proposal, use that ID. A separate `test_suggestion` covers functional testing and leaves the skill assessment independent.
3. When a change is useful, the agent adds `--task ID` to its usual `--propose` command. A successful save links the proposal. For an equivalent open proposal, use `--reviewed` with a reason and `--proposal FULL_SLUG`. Linking requires the same skill and an intact proposal record. A failed journal write never cancels a saved proposal. Check the warning and link the existing suggestion after recovery.

The local `state/reviews.jsonl` journal keeps events, timestamps, skill names, host, session and task IDs, short reasons and proposal IDs. Execution checks compare limited samples locally. The journal can retain fingerprints of source files and labeled measurements, failure flags and counts. It leaves out raw command output and final replies. Keep reasons and proposals free of sensitive details.

Back up the journal with `reviews.jsonl.anchor.json`. Reading the report verifies the chain against its local anchor. This detects accidental edits and truncation. Someone who controls both files can rewrite them. Keep the pair private. These records persist independently of rotating telemetry and the proposal ledger. The proposal ledger retains its own `--verify-chain` check.
