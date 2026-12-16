# Skill-Forge elevation: requirements

Status: all five waves implemented and released, as 1.1.0 to 1.6.1, from 2026-12-12 to 2026-12-15.
Baseline audited: commit `cff7df6`. Line numbers below refer to that commit.

This folder stayed out of git until every finding it lists was closed, because it described
weaknesses of the steward bot that were still open. It was published on 2026-12-15.

## 1. Blueprint gate

**Central mechanism, in one sentence.** Every change to a skill goes through
proposal, human decision and application, measured by a deterministic engine; the agent
observes, proposes and prepares, and never approves.

| Side | What lives there | Rule |
|---|---|---|
| Deterministic core | `engine/` (route, observe, propose, decide, take stock, validate, link) | Standard library only. Same input, same output. Every refusal has an exit code. |
| Assistive edge | `steward-bot/` (an LLM that reads, summarises, prepares a pull request, comments) | Reads through the engine. Writes only what a human can undo or has approved. |

What does not apply to this repository, so the spec does not grow: money arithmetic, database
row isolation, receivables, offline sync, any screen or HTML server.

## 2. Invariants

| Id | Invariant | Formal statement |
|---|---|---|
| INV-01 | The agent never approves | No engine or bot path records `accepted` or an approving review without a human act that names the human. |
| INV-02 | Missing data is never an approval | For every check `c` and input `x`: `x` absent, empty or unreadable ⇒ `c(x) ∉ {ok, Keep, completed}` and exit code ≠ 0. |
| INV-03 | A batch is all or nothing | `save(batch)` writes ⇔ every entry of `batch` is valid; otherwise the stored state is byte-identical to before. |
| INV-04 | Applied is final | For every proposal `p`: `p.applied = true ⇒ p.status = accepted`, for ever. |
| INV-05 | The trail only grows | `hash_n = SHA-256(canon({v, seq_n, hash_{n-1}, body_n}))`, `seq_n = seq_{n-1} + 1`; verification recomputes every hash and the tail anchor. |
| INV-06 | Telemetry never blocks and never injects | Every hook exits 0; a skill name reaches the host agent only if it matches `^[a-z0-9][a-z0-9_-]{0,63}$`; prompt text is not stored in clear by default. |
| INV-07 | Green needs evidence | "Healthy" requires at least one inspected item; every published number has a versioned measurement; exit codes are `0` approved, `1` could not run, `2` refused by rule. |
| INV-08 | One source per rule | A limit, a list or a contract lives in one place; where two files must agree (manifests, hooks, line limit), a test fails when they diverge. |

## 3. Requirements (EARS)

🟡 marks a requirement written from the audit and not yet ratified by the maintainer; ✅ marks
one the maintainer decided. Every requirement now carries ✅: those of waves 0 and 1 were ratified
when the maintainer approved their release, and the later ones when the maintainer ordered each wave.
"Done" means implemented with a test that was red before the change.

### Wave 0, done on 2026-12-12

| Id | Requirement | Evidence at the baseline |
|---|---|---|
| RF-01 ✅ | WHEN `session_learning.py --decide` is called without `--decision`, THE SYSTEM SHALL refuse with exit code 2 and leave the proposal unchanged. | `engine/session_learning.py:492` defaulted to `accepted` |
| RF-02 ✅ | IF a proposal has `applied = true`, THEN THE SYSTEM SHALL refuse any new decision with exit code 2. | `engine/session_learning.py:213-227` |
| RF-03 ✅ | WHEN `--decide` receives a decision that the transition table does not list for the proposal's status, THE SYSTEM SHALL refuse with exit code 2. | same |
| RF-04 ✅ | IF a file in the proposal queue cannot be read as a proposal, THEN THE SYSTEM SHALL list it under `unreadable` and exit with code 1. | `engine/session_learning.py:160-165` |
| RF-05 ✅ | WHEN `stocktake.py save-results` receives a batch, THE SYSTEM SHALL validate every entry (known skill, verdict from the closed list, merge target is another existing skill) before writing anything. | `engine/stocktake.py:222-232` |
| RF-06 ✅ | IF any entry is invalid or the batch is empty, THEN THE SYSTEM SHALL write nothing and exit with code 2. | `engine/stocktake.py:228` stored a missing verdict as `Keep` |
| RF-07 ✅ | WHEN any file inside a skill folder changes after its verdict was saved, THE SYSTEM SHALL list that skill in `quick-diff`. | `engine/stocktake.py:55-69` |
| RF-08 ✅ | IF the store has no skill, THEN `skills_doctor.py` SHALL report an error and exit non-zero. | `engine/skills_doctor.py:134-139` |
| RF-09 ✅ | WHILE checking tool folders, THE SYSTEM SHALL report a broken symlink that points into this store as an error and any other broken symlink as a warning. | `engine/skills_doctor.py:127-132` |
| RF-10 ✅ | WHEN a `SKILL.md` has 450 lines or more, `skills_doctor.py` SHALL warn, and the limit SHALL have one value in the engine and in the bot. | `skills/skill-creator/SKILL.md:4` promised it; no code did it |
| RF-11 ✅ | IF a telemetry hook fails for any reason, THEN THE SYSTEM SHALL exit 0 and print the fallback output the host expects. | `engine/session_learning.py:434-467` |
| RF-12 ✅ | WHEN a hook writes a notice, THE SYSTEM SHALL include a skill name only if it matches `^[a-z0-9][a-z0-9_-]{0,63}$`. | `engine/session_learning.py:363-365` |
| RF-13 ✅ | WHEN ranking, THE SYSTEM SHALL place every skill that has a description before any skill that has none, and flag the latter with `described: false`. | `engine/skill_match.py:137,185` |
| RF-14 ✅ | IF the store path does not exist, THEN `skill_match.py` SHALL exit with code 1, for a query and for `--rebuild`. | `engine/skill_match.py:209-213` |
| RF-15 ✅ | WHEN `separar.py --append` runs, THE SYSTEM SHALL accept a working tree in which the committed lines survive in order, and SHALL stage the committed lines plus the session's own lines, in working-tree order. | `engine/separar.py:100-105` required an exact prefix |
| RF-16 ✅ | THE steward bot SHALL NOT submit an approving review; WHEN doctor passes, THE bot SHALL comment. | `steward-bot/bot/tools/submit_skill_pr_review.ts:13-14` |
| RF-37 ✅ | IF `--propose` has no title or no text, THEN THE SYSTEM SHALL refuse with exit code 2 and create nothing; IF the `--text-from` file cannot be read, THEN THE SYSTEM SHALL exit with code 1 without a traceback. | `engine/session_learning.py:184-210` |
| RF-38 ✅ | IF one `SKILL.md` cannot be read, THEN `skills_doctor.py` SHALL report one error for that skill and go on to the next; IF `--top` is below 1, THEN `skill_match.py` SHALL refuse with exit code 2. | `engine/skills_doctor.py:88`, `engine/skill_match.py:190` |
| RF-39 ✅ | WHEN a skill that has a saved verdict is no longer in the store, THE SYSTEM SHALL accept only `Retire` or `Merge into <skill>` for it and SHALL clear it from the baseline; a name with no folder and no saved verdict SHALL be refused. | introduced by RF-06 and fixed in the same round; found by the independent review |
| RF-40 ✅ | IF a proposal file carries no status from the transition table, THEN THE SYSTEM SHALL treat it as unreadable; IF a proposal was already applied, THEN `--applied` SHALL refuse with exit code 2 and keep the first record. | `engine/session_learning.py:213-227,230-250` |
| RF-43 ✅ | WHILE a proposal is accepted and not applied, THE SYSTEM SHALL accept `--decision rejected` as a withdrawal; IF a proposal is rejected, THEN THE SYSTEM SHALL refuse any new decision; WHEN a decision is recorded, THE SYSTEM SHALL store its own reason and never keep an earlier one. Decided on 2026-12-14. | `engine/session_learning.py:213-227`; stale reason at `:222-223` |
| RF-41 ✅ | WHEN the engine reports unreadable proposal files, THE bot SHALL pass the count on and SHALL treat it as a finding of the weekly run. | `steward-bot/bot/tools/list_pending_proposals.ts:40` |

### Wave 1, approval gate and bot safety

| Id | Requirement | Evidence |
|---|---|---|
| RF-17 ✅ | WHEN a decision is recorded, THE SYSTEM SHALL require who decided (`--by`) and a reason of 10 characters or more, and SHALL store both. | an agent can still run propose, decide and applied by itself |
| RF-18 ✅ | WHERE the skills live in a shared git repository, THE repository SHALL require a human review on every change under `skills/`, and the README SHALL state that this review, not the command line, is the approval gate. | the CLI cannot tell a human from an agent |
| RF-19 ✅ | WHEN the bot reviews a pull request, THE SYSTEM SHALL run doctor against the pull request head and SHALL pin the review to the commit it read. | `steward-bot/bot/tools/run_skills_doctor.ts:30-41`, `submit_skill_pr_review.ts:48-54` |
| RF-20 ✅ | IF a comment author is not an owner, member or collaborator of the repository, THEN THE bot SHALL NOT dispatch. | `steward-bot/bot/channels/github.ts:52-66` |
| RF-21 ✅ | IF the target repository differs from `SKILLFORGE_GITHUB_REPO`, THEN `open_stocktake_pr` SHALL refuse; THE `post_slack_digest` tool SHALL post only to `SKILLFORGE_SLACK_CHANNEL`, with no input to name another channel, and SHALL refuse in a pull request session. | `open_stocktake_pr.ts:46-56`, `post_slack_digest.ts:14-18` |
| RF-22 ✅ | WHEN the doctor tool gets no summary line or zero skills, THE bot SHALL report the run as failed or as no data, never as ok. | `run_skills_doctor.ts:56-65` |
| RF-44 ✅ | WHILE the session was opened from GitHub, THE bot SHALL refuse the Slack digest, the proposal list and the stocktake audit. | found by the independent review of wave 1: a public review could carry proposals, names and usage counts |
| RF-45 ✅ | WHEN the engine reads a `SKILL.md`, THE time SHALL grow linearly with its size, whatever it contains. | `engine/skills_doctor.py:22,25`, `engine/skill_match.py:21`: 20 thousand blank lines took over 8 seconds |
| RF-23 ✅ | THE bot SHALL read the data directory the engine writes, and THE weekly schedule SHALL remember the content hash of each skill it reported and compare the next run with it. It SHALL NOT save verdicts: reporting is not reviewing. | `steward-bot/bot/lib/engine.ts:98-103`, `run_stocktake_audit.ts:61-73` |
| RF-42 ✅ | WHEN doctor passes on a new head, THE bot SHALL dismiss the change requests it made because doctor failed; a request made for any other reason SHALL wait for a person. | `steward-bot/bot/tools/submit_skill_pr_review.ts:15`: the bot cannot approve, so its old request keeps blocking |

### Wave 2, green with evidence

| Id | Requirement | Evidence |
|---|---|---|
| RF-24 ✅ | WHEN code is pushed, CI SHALL run the Python suite, doctor on the kit's own skills, `tsc --noEmit` from a committed lockfile, and the TypeScript tests. | no `.github/`; `.gitignore:12` ignores the lockfile |
| RF-25 ✅ | Every command SHALL exit `0` when it approves, `1` when it could not run and `2` when it refused by rule. | `skills_doctor.py:139`, `separar.py:63` exit 1 on refusal |
| RF-26 ✅ | Every number published in the README, in a skill or in a docstring SHALL have a versioned measurement, or be removed. | `README.md:27`, `stocktake.py:2`, `skills/skill-stocktake/SKILL.md:13` |
| RF-27 ✅ | THE two plugin manifests and the two hooks files SHALL agree on name, version and commands, and a test SHALL fail when they diverge. | `tests/test_kit.py:49-74` checks each one alone |
| RF-28 ✅ | THE suite SHALL kill the mutants that survive today in the code that existed before this audit. | 8 survivors of 9 planted, measured on 2026-12-12 and listed in `tasks.md` |

### Wave 3, audit trail and privacy

| Id | Requirement | Evidence |
|---|---|---|
| RF-29 ✅ | WHEN a proposal is created, decided or applied, THE SYSTEM SHALL append the event to a hash-chained ledger, and `--verify-chain` SHALL recompute it. | each proposal is one JSON file rewritten in place |
| RF-30 ✅ | THE SYSTEM SHALL NOT store prompt text in clear unless `SKILLFORGE_LOG_PROMPTS=1`; by default it SHALL store length and hash. | `session_learning.py:348,359` |
| RF-31 ✅ | WHILE a telemetry file grows, THE SYSTEM SHALL read only its tail on each prompt and SHALL rotate it past a size limit. | `session_learning.py:106-121` rereads whole files |

### Wave 4, router and measurement

| Id | Requirement | Evidence |
|---|---|---|
| RF-32 ✅ | THE router SHALL normalise scores, apply a documented floor, index the parts of hyphenated words, and version its index. | `skill_match.py:22,168-197`; the 0.4 threshold in `session_learning.py:363` has no scale |
| RF-33 ✅ | WHEN counting usage, THE SYSTEM SHALL count distinct sessions and SHALL NOT count the reads a stocktake makes. | three reads of one `SKILL.md` gave `7d=3` |

### Wave 5, portability and cleanup

| Id | Requirement | Evidence |
|---|---|---|
| RF-34 ✅ | WHEN the kit folder moves, `install.sh` SHALL relink the links that point to the old location, and SHALL exit non-zero while collisions remain. | `skills_link.py:92-104`, `install.sh:84` |
| RF-35 ✅ | THE model id and the provider SHALL be configuration, and the README SHALL declare what leaves the machine and to whom. | `steward-bot/bot/agent.ts:8` |
| RF-36 ✅ | IF the plugin root is missing while a session is open, THEN the Claude Code hooks SHALL exit 0. | `.claude-plugin/hooks.json:8,19`; not reproduced |

## 4. Traceability

Every finding of the 2026-12-12 audit, where it was seen at the baseline, the requirement
that covers it and the task that closes it. `C` findings were fixed in wave 0; `A` findings
were closed by the task named in the last column.

| Finding | Where at the baseline | Requirement | Task |
|---|---|---|---|
| C1 silence approved a proposal | `engine/session_learning.py:492` | RF-01 | T-01 |
| C2 missing verdict stored as `Keep` | `engine/stocktake.py:228` | RF-05, RF-06 | T-04 |
| C3 a typo in full mode wiped the verdicts | `engine/stocktake.py:222-259` | RF-06 | T-04 |
| C4 the bot could approve a pull request | `steward-bot/bot/tools/submit_skill_pr_review.ts:13-14` | RF-16 | T-10 |
| C5 the first writer was locked out of the shared log | `engine/separar.py:100-105` | RF-15 | T-09 |
| C6 a damaged proposal vanished | `engine/session_learning.py:160-165` | RF-04 | T-03 |
| C7 empty or missing store reported healthy | `engine/skills_doctor.py:134-139`, `engine/skill_match.py:209-213` | RF-08, RF-14 | T-06, T-08 |
| C8 an applied proposal could be decided again | `engine/session_learning.py:213-227` | RF-02, RF-03 | T-02 |
| C9 a foreign broken link failed the installer | `engine/skills_doctor.py:127-132` | RF-09 | T-06 |
| C10 a hook crashed on an unwritable state folder | `engine/session_learning.py:434-467` | RF-11 | T-07 |
| C11 a third-party skill name reached the agent's context | `engine/session_learning.py:363-365` | RF-12 | T-07 |
| C12 a skill with no description ranked first | `engine/skill_match.py:137,185` | RF-13 | T-08 |
| C13 edits outside `scripts/` and `references/` went unseen | `engine/stocktake.py:55-69` | RF-07 | T-05 |
| C14 empty proposal accepted, unreadable text file crashed | `engine/session_learning.py:184-210` | RF-37 | T-01 |
| C15 unreadable `SKILL.md` crashed doctor; `--top 0`; nameless list item | `engine/skills_doctor.py:88`, `engine/skill_match.py:190`, `engine/stocktake.py:206` | RF-38, RF-06 | T-06, T-08, T-04 |
| C16 the 450-line rule had no check | `skills/skill-creator/SKILL.md:4` | RF-10 | T-06 |
| C17 the README named a file the engine never reads | `README.md:104`, `README.pt-BR.md:104` | RF-26 | T-12 |
| C18 the bot failed blind on a damaged queue (introduced and fixed in this round) | `steward-bot/bot/tools/list_pending_proposals.ts:40` | RF-41 | T-03 |
| C19 a proposal with no status was hidden by the queue yet could be decided | `engine/session_learning.py:213-227,255` | RF-40 | T-03 |
| C20 repeated name in a list, reason of any type, merge into a skill the batch retires | `engine/stocktake.py:205-206,229` | RF-05 | T-04 |
| C21 a removed skill could not be closed (introduced and fixed in this round) | `engine/stocktake.py:183-185` | RF-39 | T-04 |
| C22 applying twice overwrote the first record | `engine/session_learning.py:230-250` | RF-40 | T-02 |
| C23 a decision without a reason kept the reason of the earlier one | `engine/session_learning.py:222-223` | RF-43 | T-02 |
| A1 the decider is not identified | `engine/session_learning.py:213-250`, `rules/AGENTS.md:5` | RF-17, RF-18 | T-13, T-14 |
| A26 a change request left by the bot stays until a human dismisses it | `steward-bot/bot/tools/submit_skill_pr_review.ts:15` | RF-42 | T-15 |
| A2 doctor runs on the host's skills, not on the pull request | `steward-bot/bot/tools/run_skills_doctor.ts:30-41`, `steward-bot/bot/lib/engine.ts:85-95` | RF-19 | T-15 |
| A3 any GitHub user can wake the bot | `steward-bot/bot/channels/github.ts:52-66` | RF-20 | T-16 |
| A4 target repository comes from the model | `steward-bot/bot/tools/open_stocktake_pr.ts:46-56` | RF-21 | T-17 |
| A5 target channel is free | `steward-bot/bot/tools/post_slack_digest.ts:14-18` | RF-21 | T-17 |
| A6 the bot reads another data folder | `steward-bot/bot/lib/engine.ts:98-103` | RF-23 | T-19 |
| A7 the bot never saves a baseline | `steward-bot/bot/tools/run_stocktake_audit.ts:61-73` | RF-23 | T-19 |
| A8 no summary line still returns ok | `steward-bot/bot/tools/run_skills_doctor.ts:56-65` | RF-22 | T-18 |
| A9 the review is not pinned to a commit | `steward-bot/bot/tools/submit_skill_pr_review.ts:48-54` | RF-19 | T-15 |
| A10 the lockfile is ignored | `.gitignore:12` | RF-24 | T-20 |
| A11 no CI, no TypeScript test | `tests/test_kit.py:420` runs `tsc` only when dependencies are installed | RF-24 | T-20, T-21 |
| A12 the trail can be rewritten | `engine/session_learning.py:83-95` | RF-29 | T-26, T-27 |
| A13 prompt text stored in clear | `engine/session_learning.py:348,359` | RF-30 | T-28 |
| A14 reading a `SKILL.md` counts as use | `engine/session_learning.py:397-412` | RF-33 | T-31 |
| A15 a moved kit is not relinked; installer exits 0 on collisions | `engine/skills_link.py:92-104`, `install.sh:84` | RF-34 | T-33 |
| A16 score with no scale or floor | `engine/skill_match.py:168-197`, `engine/session_learning.py:363` | RF-32 | T-30, T-32 |
| A17 refusal exits 1 in doctor and separar | `engine/skills_doctor.py:139`, `engine/separar.py:63` | RF-25 | T-23 |
| A18 numbers with no measurement | `README.md:27`, `engine/stocktake.py:2`, `skills/skill-stocktake/SKILL.md:13` | RF-26 | T-24, T-38 |
| A19 two manifests and two hooks files with no parity test | `plugin.json:5`, `.claude-plugin/plugin.json:3`, `tests/test_kit.py:49-74` | RF-27 | T-22 |
| A20 three lock helpers, three atomic writes, two frontmatter parsers | `engine/stocktake.py:32-52`, `engine/session_learning.py:59-95`, `engine/separar.py:32-51`, `engine/skill_match.py:21,101-113`, `engine/skills_doctor.py:18` | INV-08 | T-34 |
| A21 model id fixed in code | `steward-bot/bot/agent.ts:8` | RF-35 | T-35 |
| A22 races in the weekly schedule and the digest | `steward-bot/bot/schedules/weekly-stocktake.ts:46-66,141-180`, `steward-bot/bot/tools/post_slack_digest.ts:69-101` | RF-22 | T-37 |
| A23 a missing plugin root blocks the prompt | `.claude-plugin/hooks.json:8,19` | RF-36 | T-36 |
| A24 telemetry files reread whole and never rotated | `engine/session_learning.py:106-121` | RF-31 | T-29 |
| A25 may a decided proposal be decided again: closed on 2026-12-14, only an acceptance can be withdrawn | `DECISION_TRANSITIONS` in `engine/session_learning.py` | RF-43 | T-02 |
| Eight surviving mutants in older code | list in `tasks.md`, T-25 | RF-28 | T-25 |
