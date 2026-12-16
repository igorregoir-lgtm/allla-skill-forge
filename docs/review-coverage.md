# Did the agent review each skill?

Run the following from the kit directory with the same data folder as the agent. The first command shows all recorded tasks. Copy a task ID from its output for the second command.

```bash
python3 engine/session_learning.py --reviews
python3 engine/session_learning.py --reviews --task TASK_ID --json
```

Use `--language pt-BR` for Portuguese labels. Filter by `--skill NAME` or `--session ID`. The weekly report for the kit groups the last seven days by skill and puts missing reviews first. It omits review reasons and task IDs.

| Result | What you can verify |
|---|---|
| `no_change` | The agent recorded what it checked and why it recommends keeping the instructions. |
| `proposed` | The agent saved a suggestion or linked a matching open proposal. Inspect it with `--show SLUG`. Approval is separate. |
| `missing` | A use was recorded. There is no assessment after the most recent use in that task. |
| `no_data` | There are no matching records. Review coverage is unknown. |

The report counts each skill once per task. A later use reopens that skill. An identical request in a new task starts fresh. The usage chart still counts sessions. The JSON summary is `complete` only when every recorded use has an assessment, `incomplete` when at least one is missing and `no_data` when empty. Check this field when automating. Exit code 0 means the query ran. A broken journal returns 1. The separate `--evidence` summary shows counts or `unavailable`.

A record documents what the agent reported. Check the reason against the actual work. An agent can miss a useful change, and a host can miss a use. Older sessions without task IDs have no retroactive assessment.

## Start with the project rules

Update the managed rules with `./install.sh --rules-only /path/to/project/AGENTS.md`, or use the file your agent loads, such as `CLAUDE.md`. Restart the session. Claude Code and Antigravity plugins already include usage hooks. For a host without a hook, the rules tell the agent to declare each use. If it skips both the declaration and the assessment, the kit cannot detect that omission.

## Capture use directly in Cursor

For a trusted project on macOS or Linux, review the [hook configuration](../integrations/cursor/hooks.json). If the project has no `.cursor/hooks.json`, copy the example there. Otherwise append the entry to the existing `hooks.postToolUse` list without duplicating it. The command uses a POSIX shell, Python 3 and the kit location saved by the installer. Open a new chat and follow any app prompts to review project hooks.

The [Cursor hook](https://cursor.com/docs/agent/hooks) observes successful `Read` calls for `skills/NAME/SKILL.md` and named `Skill` calls when available. The host supplies a conversation ID and a generation ID. The adapter sends a reminder back with a task ID. Remove just this entry to disconnect.

## Capture use directly in Hermes

Choose the intended Hermes profile. From a trusted, stable kit checkout, link the adapter into that profile. Keep any existing plugin with the same name intact.

```bash
profile="${HERMES_HOME:-$HOME/.hermes}"
mkdir -p "$profile/plugins"
target="$profile/plugins/skill-forge"
if [ ! -e "$target" ] && [ ! -L "$target" ]; then
  ln -s "$PWD/integrations/hermes/skill-forge" "$target"
fi
```

Add `skill-forge` to the existing `plugins.enabled` list in the profile's `config.yaml`. Preserve all other entries. For an empty configuration the section looks like this.

```yaml
plugins:
  enabled:
    - skill-forge
```

Start a new interactive chat. The profile-wide plugin provides a brief reminder at the start of a turn. On a successful `skill_view` or a direct `read_file` of a skill it records the use and returns the task ID in the tool result. It passes only the session ID, turn ID, skill name and access method to the engine. It does not record a positive assessment automatically. Disable it by removing its enabled entry and only the link you created.

Both adapters are optional. The installer leaves app settings untouched. Use the same kit location and data folder in the app, its terminal and your reporting shell. A shell command that reads a file, a preloaded skill or an unreported tool call may be invisible. File reads are labeled separately because they can be incidental. Reads of other skills in a stocktake task are excluded unless the skill is also invoked or explicitly declared.

## How records are made

The agent handles these commands during work. A person checking the report only needs `--reviews`.

1. A hook records use and supplies the task ID. When no hook reports a skill, `--use --skill NAME --json` creates a fresh task. Add `--session ID` if known. Use `--use --task ID --skill ANOTHER_NAME` for another skill in the same task.
2. After checking the result, the agent records `--reviewed --task ID --skill NAME --reason "what was checked and why the instructions suffice"` in its own words. A reason should be one short sentence, 10 to 500 characters. Leave out personal data, secrets, prompts and file contents.
3. When a change is useful, the agent adds `--task ID` to its usual `--propose` command. A successful save links the proposal. For an equivalent open proposal, use `--reviewed` with a reason and `--proposal FULL_SLUG`. Linking requires the same skill and an intact proposal record. A failed journal write never cancels a saved proposal. Check the warning and link the existing suggestion after recovery.

The local `state/reviews.jsonl` journal keeps use and assessment events, timestamps, skill names, host and task identifiers, short reasons and any proposal IDs. Back it up with `reviews.jsonl.anchor.json`. Reading the report verifies the chain against its local anchor. This detects accidental edits and truncation. Someone who controls both files can rewrite them. Keep the pair private. These records persist independently of rotating telemetry and the proposal ledger. The proposal ledger retains its own `--verify-chain` check.
