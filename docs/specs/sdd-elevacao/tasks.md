# Skill-Forge elevation: tasks

Five waves after wave 0, bottom-up. Each task names its files, the requirements it closes
and a command that exits 0 when the task is done. Write the test first and watch it fail.

## Wave 0, done on 2026-12-12 and released as 1.1.0 on 2026-12-14

Evidence: 48 tests pass (6 existed, 42 are new); 40 of 40 mutants planted on these changes
were killed, with the suite green before any mutant; `tsc --noEmit` passes. A reviewer who
did not write the code read the whole diff: no high-severity finding, four medium ones, all
four fixed before commit, two of them regressions of this same wave.

| Task | Files | Closes | Verification |
|---|---|---|---|
| T-01 Decision is explicit | `engine/session_learning.py` | RF-01 | `python3 -m pytest tests/test_defect_guards.py -q -k explicit_decision` |
| T-02 Transition table, applied is final and applied once | `engine/session_learning.py` | RF-02, RF-03, RF-40, RF-43 | `python3 -m pytest tests/test_defect_guards.py -q -k "TransitionTable or redecided or applying_twice or withdraw or rejection_is_final or accepting_twice"` |
| T-03 Damaged queue is reported, by the engine and by the bot | `engine/session_learning.py`, `steward-bot/bot/tools/list_pending_proposals.ts`, `steward-bot/bot/schedules/weekly-stocktake.ts` | RF-04, RF-40, RF-41 | `python3 -m pytest tests/test_defect_guards.py -q -k "unreadable_proposal or valid_status or damaged_proposal_queue"` |
| T-04 Batch validated, all or nothing; a removed skill can be closed | `engine/stocktake.py` | RF-05, RF-06, RF-39 | `python3 -m pytest tests/test_defect_guards.py -q -k StocktakeSaveResultsGuards` |
| T-05 Any file reopens the verdict | `engine/stocktake.py` | RF-07 | `python3 -m pytest tests/test_defect_guards.py -q -k change_outside` |
| T-06 Doctor: empty store, foreign links, line limit | `engine/skills_doctor.py` | RF-08, RF-09, RF-10 | `python3 -m pytest tests/test_defect_guards.py -q -k DoctorGuards` |
| T-07 Hooks never fail, names are filtered | `engine/session_learning.py` | RF-11, RF-12 | `python3 -m pytest tests/test_defect_guards.py -q -k HookRobustnessGuards` |
| T-08 Router: described first, missing store | `engine/skill_match.py` | RF-13, RF-14 | `python3 -m pytest tests/test_defect_guards.py -q -k RouterGuards` |
| T-09 Shared log: order instead of prefix | `engine/separar.py` | RF-15 | `python3 -m pytest tests/test_defect_guards.py -q -k SepararGuards` |
| T-10 Bot never approves | `steward-bot/bot/tools/submit_skill_pr_review.ts`, `steward-bot/bot/instructions.md` | RF-16 | `python3 -m pytest tests/test_defect_guards.py -q -k BotGovernanceGuards && (cd steward-bot && npm run check)` |
| T-11 Exit codes in one module | `engine/exitcodes.py` | first step of RF-25 | `python3 -c "import sys; sys.path.insert(0, 'engine'); import exitcodes; assert exitcodes.EXIT_REFUSED == 2"` |
| T-12 Docs say what the code does | `README.md`, `README.pt-BR.md`, `skills/skill-end/SKILL.md`, `skills/skill-stocktake/SKILL.md` | RF-01, RF-06, RF-16 | `python3 -m unittest discover -s tests` |

Decided by the maintainer on 2026-12-14: an acceptance can be withdrawn until it is applied, and a
rejection is final. No decision of wave 0 is open.

## Wave 1, approval gate and bot safety, built on 2026-12-14 and released as 1.2.0 (pull request 2)

Evidence: 60 Python tests and 34 TypeScript tests pass (the bot had none before); 64 of 64
mutants planted on the new lines were killed; the pull request check ran read-only against two
real pull requests, one of them from a fork. A reviewer who did not write the code read it
twice: five medium findings the first time, all fixed, and nothing above low the second time.
The bot was not run against a live Slack, and it has not posted a review to GitHub yet.

`npm test` in `steward-bot/` uses the `tsx` that the SDK already ships, instead of plain
`node --test` as the table says.

| Task | Files | Closes | Verification |
|---|---|---|---|
| T-13 Nominal decision: `--by` and a reason of 10 characters or more | `engine/session_learning.py`, `skills/skill-end/SKILL.md`, `tests/test_decision_gate.py` | RF-17 | `python3 -m pytest tests/test_decision_gate.py -q` |
| T-14 The real gate is the git host | `README.md`, `README.pt-BR.md`, `templates/CODEOWNERS` | RF-18 | `test -f templates/CODEOWNERS && grep -q CODEOWNERS README.md README.pt-BR.md` |
| T-15 Doctor on the pull request head, review pinned to the commit, stale change request dismissed | `steward-bot/bot/tools/run_skills_doctor.ts`, `submit_skill_pr_review.ts`, `steward-bot/tests/review.test.ts` | RF-19, RF-42 | `cd steward-bot && node --test tests/` |
| T-16 Only repository members wake the bot | `steward-bot/bot/channels/github.ts` | RF-20 | `cd steward-bot && node --test tests/` |
| T-17 Repository and channel allowlists | `open_stocktake_pr.ts`, `post_slack_digest.ts` | RF-21 | `cd steward-bot && node --test tests/` |
| T-18 Doctor result with three states | `run_skills_doctor.ts`, `steward-bot/bot/schedules/weekly-stocktake.ts` | RF-22 | `cd steward-bot && node --test tests/` |
| T-19 Same data directory as the engine, baseline saved | `steward-bot/bot/lib/engine.ts`, `run_stocktake_audit.ts`, `weekly-stocktake.ts` | RF-23 | `cd steward-bot && node --test tests/ && npm run check` |

## Wave 2, green with evidence, built on 2026-12-14 and released as 1.3.0 (pull requests 3 and 4)

Evidence: 105 Python tests and 34 TypeScript tests pass on macOS (Python 3.9.6) and in Linux
containers as a non-root user (Python 3.9.25, 3.11.2 and 3.13.18; Node 22.23). `tools/mutants.py`
plants 34 mutants (the nine of the older code, the approval gate, exit codes, parity, claims):
34 of 34 killed on macOS and on Linux, where it takes 19 s. Two commits per pull request, as in 1.2.0.

Built as two pull requests and released on 2026-12-15. The pre-push guard of the defect loop
protects `.github/workflows/ci.yml`; the manager released it with `ALLOW_CONFIG_EDIT=1` for that
one push. On GitHub, pull request 3 (CI, lockfile, parity) passed on Python 3.9 and 3.13 and on
Node 22; pull request 4 (exit codes, claims, mutants, release 1.3.0) passed the same jobs plus
the mutation run; `main` passed after each merge. Tag `v1.3.0` sits on merge `22265b9`.
Pushing both branches in one `git push` started a push run only for the second branch; the
first was run through `workflow_dispatch`.

Deviations: T-21 was done in wave 1. T-23 ships in 1.3.0, because 1.2.0 was already out. T-24
refuted two published speeds ("< 0.1s" in a docstring, "< 0.2s" for quick-diff, one run in
seven at 0.201 s) and removed them, with three numbers nothing measured ("2 Minutes", "100%",
"500 lines"). T-25 also runs in CI, as a third job. Not a gate, on purpose: `npm audit` reports
16 advisories (15 moderate, 1 high in `undici`) inside `@grok/agent-sdk@0.7.10`, the latest
release, with no fix in range.


| Task | Files | Closes | Verification |
|---|---|---|---|
| T-20 CI and committed lockfile | `.github/workflows/ci.yml`, `.gitignore`, `steward-bot/package-lock.json` | RF-24 | `cd steward-bot && npm ci --ignore-scripts && npm run check` |
| T-21 TypeScript tests with `node:test` | `steward-bot/tests/engine.test.ts`, `steward-bot/package.json` | RF-24 | `cd steward-bot && node --test tests/` |
| T-22 Manifests and hooks agree | `tests/test_parity.py` | RF-27 | `python3 -m pytest tests/test_parity.py -q` |
| T-23 Exit codes everywhere, in the next version after 1.1.0 | `engine/skills_doctor.py`, `engine/separar.py`, `engine/skills_link.py`, `steward-bot/bot/tools/run_skills_doctor.ts`, both manifests | RF-25 | `python3 -m pytest tests/test_exit_codes.py -q` |
| T-24 Every published number is measured | `tools/bench.py`, `docs/claims.md`, `tests/test_claims.py` | RF-26 | `python3 -m pytest tests/test_claims.py -q` |
| T-25 Kill the survivors of the older code | `tests/`, `tools/mutants.py` | RF-28 | `python3 tools/mutants.py` |

Measured on 2026-12-12 with the suite green first: of nine mutants planted on code this
audit did not change, eight survive. They are: IDF replaced by a constant; `references/`
left out of the mtime scan; the doctor's name check removed; the telemetry lock removed; the
30-day window widened; the ranking tie-break removed; one word dropped from the correction
pattern; and `--remove` deleting any symlink. The ninth, a `--decision` default flipped to
`rejected`, dies since wave 0.

## Wave 3, audit trail and privacy, built on 2026-12-15 and released as 1.4.0 (pull request 5)

Evidence: 143 Python tests and 34 TypeScript tests pass on macOS (Python 3.9.6) and in Linux
containers as a non-root user (Python 3.9.25 and 3.11.2; Node 22). `tools/mutants.py` plants 63
mutants, 29 of them on this wave's lines (L1 to L16, V1 to V6, T1 to T6, C4): 63 of 63 killed on
macOS and on Linux. Released on 2026-12-15 with the maintainer's yes: pull request 5 passed the
four CI jobs on GitHub (Python 3.9 and 3.13, Node 22, mutants), `main` passed after the merge,
and tag `v1.4.0` sits on merge `7f8ba69`. The push needed no release of the config guard.

Decisions taken while building (the maintainer ratified RF-29 to RF-31 by asking for the wave):
proposals made before the ledger are adopted once, when the first write starts it, so a proposal
file the ledger never recorded is damage afterwards; `--applied` refuses (2) until `SKILL-LOG.md`
names the whole slug, and exits 1 when the log cannot be read; the doctor checks the ledger with
the machine checks, so `--no-globals` (CI, steward bot) checks the store only; an append stopped
between its line and its anchor is finished by the next append; a damaged ledger stops every write
until a person moves it aside, as the README says.

Found while measuring: the engine fingerprint in `tools/bench.py` left out modules the doctor
loads. `ledger.py` and `session_learning.py` joined `MEASURED_FILES`, and a test now discovers the
loaded modules and fails when one is missing (mutant C4).

| Task | Files | Closes | Verification |
|---|---|---|---|
| T-26 Hash-chained ledger with a tail anchor | `engine/ledger.py`, `tests/test_ledger.py` | RF-29 | `python3 -m pytest tests/test_ledger.py -q` |
| T-27 Proposals and `SKILL-LOG.md` checked against the ledger | `engine/session_learning.py`, `engine/skills_doctor.py` | RF-29 | `python3 engine/session_learning.py --verify-chain` |
| T-28 Prompt text off by default, purge command | `engine/session_learning.py`, `README.md`, `README.pt-BR.md` | RF-30 | `python3 -m pytest tests/test_privacy.py -q` |
| T-29 Tail reads and rotation | `engine/session_learning.py`, `engine/stocktake.py` | RF-31 | `python3 -m pytest tests/test_telemetry_growth.py -q` |

## Wave 4, router and measurement, built on 2026-12-15 and released as 1.5.0 (pull request 6)

Evidence: 171 Python tests and 34 TypeScript tests pass on macOS (Python 3.9.6) and in Linux
containers as a non-root user (Python 3.9.25 and 3.11.2; Node 22). `tools/mutants.py` plants 85
mutants, 22 of them on this wave's lines (R1 to R8, H1 to H6, U1 to U8): 85 of 85 killed. O1 and
O6 were re-anchored because the IDF and the 30-day window moved; both are killed on the new code.
Released on 2026-12-15: pull request 6 passed the four CI jobs on GitHub, `main` passed after the
merge, and tag `v1.5.0` sits on merge `2efe46f`.

Decisions taken while building: the score is the cosine between prompt and skill, and prompt words
no skill uses are left out, so chatter does not dilute it. The floor (`MIN_SCORE = 0.10`) and the
suggestion cut (`SUGGEST_SCORE = 0.20`) were set on twelve labelled prompts and six unrelated ones
in `tests/test_router_ranking.py`: every labelled prompt ranks its skill first between 0.245 and
0.598, no wrong runner-up passes 0.215, and no unrelated prompt names a skill. Measuring showed that
two-letter and question words ("to", "what") lifted unrelated prompts, so the stopword list grew in
English and Portuguese. Usage counts one use per skill per session (`engine/usage.py`, shared by
stocktake and `--evidence`); in a session that used `skill-stocktake`, reads of other skills are not
uses, invocations are. The host-block filter (T-32) follows a sibling implementation that measured
eight of nine hook firings starting with a pasted block; command arguments stay, pasted text routes
but never reads as a correction. Known limit, stated in the README: the router does not stem, so
"create" misses a description that says "creating".

| Task | Files | Closes | Verification |
|---|---|---|---|
| T-30 Normalised score, floor, hyphen parts, versioned index | `engine/skill_match.py`, `engine/session_learning.py`, `tests/test_router_ranking.py` | RF-32 | `python3 -m pytest tests/test_router_ranking.py -q` |
| T-31 Usage by distinct session, stocktake reads excluded | `engine/session_learning.py`, `engine/stocktake.py` | RF-33 | `python3 -m pytest tests/test_usage_counts.py -q` |
| T-32 Strip host system blocks before routing and correction detection | `engine/session_learning.py` | RF-32 | `python3 -m pytest tests/test_router_ranking.py -q -k system_blocks` |

## Wave 5, portability and cleanup, built on 2026-12-15 and released as 1.6.0 (pull request 8)

Evidence: 197 Python tests (plus one expected failure, see T-36) and 47 TypeScript tests pass on
macOS and in Linux containers (Python 3.9.25 and 3.11.2; Node 22.23). `tools/mutants.py` plants
110 mutants, 25 of them for this wave (S1 to S5, M1 to M8, B1 to B8, D1 to D4): 110 of 110 killed.
Released on 2026-12-15: pull request 8 passed the four CI jobs, `main` passed after the merge, tag
`v1.6.0` sits on merge `8ac392e`. The first push was stopped by the defect loop's liveness check,
which read only Python tests; with the maintainer's choice, the checker learned `node:test` files and
an explicit `--corrige` record, and the kit's ledger corrects its record 41 in record 43.

Decisions and deviations:
- T-34 ships as `engine/kit_io.py`, not `_io.py`: `_io` is a module built into Python, so the import
  never reached the file. Four locks, four atomic writes and two header parsers became one each; the
  router's index write, the one copy that skipped fsync, now forces the bytes to disk.
- T-33 remembers the stores it linked from in `linked-stores.json`. A remembered store that is gone
  from the disk was moved: its links are relinked or pruned. One that still exists is another store
  in use and is never touched, so two stores can live side by side. `install.sh` finishes every step
  and then exits 2 while a collision remains; `--remove` without `--store` reaches every store.
- T-35: the SDK has no provider setting; Cursor runs the loop and the model id picks the vendor. The
  model is `SKILLFORGE_MODEL` plus `SKILLFORGE_MODEL_PARAMS`, and the README section "Data and
  providers" says what leaves the machine and to whom, backed by a test that the engine imports no
  network module.
- T-36 was applied on 2026-12-15 at the maintainer's request, released as 1.6.1 (pull request 9, tag `v1.6.1` on merge `6003820`, CI green before and after the merge). Before that it
  was the maintainer's, because `.claude-plugin/hooks.json` is live: the proposed file and its diff were
  kept next to this spec and rehearsed on a copy of the kit (every hook exits 0 with the plugin root
  missing and with it present), and the RF-36 test ran as an expected failure until the file changed.
- T-37: one claim helper (`bot/lib/claim.ts`, token plus `putIfVersion`) for the weekly schedule and
  the digest; a retried week reuses the Slack thread it opened; `force` reposts but never alongside
  another post of the week; the branch reset needs every commit to be the bot's report and a
  comparison GitHub did not cut.
- T-38: every variable the code reads is in both READMEs, the bot declares the Node the SDK needs
  (`>=22.13`), the doctor's PATH check is described as the warning it is, and the two READMEs keep the
  same headings and commands.
- Found while mutating: E7's anchor still matched once after `skills_link.py` was rewritten, but on the
  link-mode exit, so it survived. It was re-anchored to `--check`, and M8 covers the link-mode exit.

| Task | Files | Closes | Verification |
|---|---|---|---|
| T-33 Relink after a move; exit non-zero on collisions; `--remove` remembers the store | `engine/skills_link.py`, `install.sh` | RF-34 | `python3 -m pytest tests/test_install_move.py -q` |
| T-34 One lock helper, one atomic write, one frontmatter parser | `engine/_io.py`, the five engine files that copy them today | INV-08 | `python3 -m pytest tests/test_single_source.py -q` |
| T-35 Model and provider as configuration; "Data and providers" section | `steward-bot/bot/agent.ts`, `README.md`, `README.pt-BR.md` | RF-35 | `cd steward-bot && npm run check && grep -q "Data and providers" ../README.md` |
| T-36 Claude Code hooks that never block a prompt | `.claude-plugin/hooks.json` | RF-36 | `claude plugin validate .` |
| T-37 Schedule races, `force` semantics, branch reset guard | `weekly-stocktake.ts`, `post_slack_digest.ts`, `open_stocktake_pr.ts` | RF-22 | `cd steward-bot && node --test tests/` |
| T-38 Documentation backlog: undocumented variables, host binary wording, minimum version claim, parity between the two READMEs | `README.md`, `README.pt-BR.md` | RF-26 | `python3 -m pytest tests/test_claims.py -q` |

T-36 edited a hook file that was live on the maintainer's machine, so it waited for the maintainer
(applied on 2026-12-15, released as 1.6.1). The change wraps each command so a missing plugin root exits 0:

```json
"command": "sh -c 'f=\"${CLAUDE_PLUGIN_ROOT}/engine/session_learning.py\"; [ -f \"$f\" ] && exec python3 \"$f\" --cc-prompt || exit 0'"
```
