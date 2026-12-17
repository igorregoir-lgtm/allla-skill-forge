#!/usr/bin/env python3
"""Deterministic mutation run: proves the suite fails when a promise of the kit is broken.

    python3 tools/mutants.py            # every mutant
    python3 tools/mutants.py O1 E3      # some of them
    python3 tools/mutants.py --list

Copies the kit to a temporary folder, checks that the tests every mutant relies on pass
there unchanged (the baseline), then plants one mutant at a time and runs its tests. A
mutant is killed when its tests fail. The real working tree is never modified.

Each mutant is an exact text replacement that must match once. When a refactor moves the
text, the mutant reports NOT APPLIED and the run fails: update the mutant, never drop it
quietly.

Exit codes follow engine/exitcodes.py: 0 every mutant killed; 2 a mutant survived (the
suite missed a broken promise), whatever else happened; 1 the run could not decide (red
baseline, a mutant that did not apply, bot mutants without steward-bot/node_modules).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, NamedTuple, Sequence

KIT_ROOT = Path(__file__).resolve().parent.parent
BOT = "npm test"
SKIP = {".git", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".defeitos",
        ".agent-sdk", ".agent-serve", ".state", "dist", "memory"}


class Mutant(NamedTuple):
    id: str
    breaks: str
    path: str
    old: str
    new: str
    tests: Sequence[str]  # unittest names under tests/, or BOT for the steward bot suite


MUTANTS: List[Mutant] = [
    # Code that predates the 2026-12-12 audit: eight of these survived then (RF-28).
    Mutant("O1", "IDF replaced by a constant", "engine/skill_match.py",
           "return math.log(1.0 + (n_docs + 1.0) / (1.0 + float(doc_freq)))", "return 1.0",
           ["test_old_code_guards.RouterRanking"]),
    Mutant("O2", "references/ left out of the change scan", "engine/stocktake.py",
           'if not any(part.startswith(".") or part in _SKIPPED_TREE_PARTS for part in rel_parts):',
           'if not any(part.startswith(".") or part in _SKIPPED_TREE_PARTS or part == "references" for part in rel_parts):',
           ["test_old_code_guards.StocktakeWindows"]),
    Mutant("O3", "--decision defaults to rejected", "engine/session_learning.py",
           'p.add_argument("--decision", choices=("accepted", "rejected"), default=None)',
           'p.add_argument("--decision", choices=("accepted", "rejected"), default="rejected")',
           ["test_defect_guards.ProposalGateGuards"]),
    Mutant("O4", "doctor stops comparing the name with the folder", "engine/skills_doctor.py",
           'if header["name"] != name:', "if False:",
           ["test_old_code_guards.DoctorNames"]),
    Mutant("O5", "telemetry written without the state lock", "engine/session_learning.py",
           "    with _state_lock():\n        now = _now_iso()\n        # Keep the existing telemetry",
           "    if True:\n        now = _now_iso()\n        # Keep the existing telemetry",
           ["test_old_code_guards.TelemetryLock"]),
    Mutant("O6", "30-day usage window widened to 30000 days", "engine/stocktake.py",
           "since=now - timedelta(days=30)", "since=now - timedelta(days=30000)",
           ["test_old_code_guards.StocktakeWindows"]),
    Mutant("O7", "ranking tie-break by name removed", "engine/skill_match.py",
           'scored.sort(key=lambda item: (not item[0], -item[1], str(item[2].get("name", ""))))',
           "scored.sort(key=lambda item: (not item[0], -item[1]))",
           ["test_old_code_guards.RouterRanking"]),
    Mutant("O8", "'errado' dropped from the correction words", "engine/session_learning.py",
           'r"errado|nao\\s+e\\s+isso|', 'r"nao\\s+e\\s+isso|',
           ["test_old_code_guards.CorrectionWords"]),
    Mutant("O9", "--remove deletes any symlink", "engine/skills_link.py",
           "                    if any(_points_into(child, s) for s in reach):\n                        if not dry:\n                            child.unlink()",
           "                    if child.is_symlink():\n                        if not dry:\n                            child.unlink()",
           ["test_old_code_guards.LinkRemoval"]),
    # The approval gate (waves 0 and 1): silence, an agent or a skipped rule never approves.
    Mutant("G1", "a decision with no --decision is accepted", "engine/session_learning.py",
           'p.add_argument("--decision", choices=("accepted", "rejected"), default=None)',
           'p.add_argument("--decision", choices=("accepted", "rejected"), default="accepted")',
           ["test_defect_guards.ProposalGateGuards"]),
    Mutant("G2", "the transition table is ignored", "engine/session_learning.py",
           "        if args.decision not in DECISION_TRANSITIONS.get(current, frozenset()):", "        if False:",
           ["test_defect_guards.ProposalTransitionTableGuards", "test_defect_guards.ProposalGateGuards"]),
    Mutant("G3", "a rejection can become an acceptance", "engine/session_learning.py",
           '    "rejected": frozenset(),', '    "rejected": frozenset({"accepted"}),',
           ["test_defect_guards.ProposalGateGuards"]),
    Mutant("G4", "an agent's name is accepted as the decider", "engine/session_learning.py",
           "    elif all(w in NOT_A_PERSON_WORDS for w in words):", "    elif False:",
           ["test_decision_gate"]),
    Mutant("G5", "a placeholder reason is accepted", "engine/session_learning.py",
           "    if len(reason) < MIN_REASON_CHARS or PLACEHOLDER_RE.fullmatch(reason):", "    if False:",
           ["test_decision_gate"]),
    Mutant("G6", "an invalid stocktake batch is saved", "engine/stocktake.py",
           "        if problems:\n            return _refuse(problems)", "        if False:\n            return _refuse(problems)",
           ["test_defect_guards.StocktakeSaveResultsGuards"]),
    Mutant("G7", "the bot may approve a pull request", "steward-bot/bot/tools/submit_skill_pr_review.ts",
           'verdict: z.enum(["request_changes", "comment"])', 'verdict: z.enum(["approve", "request_changes", "comment"])',
           ["test_defect_guards.BotGovernanceGuards"]),
    Mutant("G8", "a stranger's comment wakes the bot", "steward-bot/bot/lib/policy.ts",
           'const TRUSTED_ASSOCIATIONS = new Set(["OWNER", "MEMBER", "COLLABORATOR"]);',
           'const TRUSTED_ASSOCIATIONS = new Set(["OWNER", "MEMBER", "COLLABORATOR", "CONTRIBUTOR", "NONE"]);',
           [BOT]),
    Mutant("G9", "a doctor run that checked nothing reads as healthy", "steward-bot/bot/lib/doctor.ts",
           "  if (skillCount === 0) {\n    state = \"no_data\";", "  if (false) {\n    state = \"no_data\";",
           [BOT]),
    # Exit codes (wave 2): 1 could not run, 2 refused by rule.
    Mutant("E1", "doctor refusal exits 1", "engine/skills_doctor.py",
           "    return EXIT_REFUSED if errors else EXIT_OK", "    return EXIT_ERROR if errors else EXIT_OK",
           ["test_exit_codes.DoctorExitCodes"]),
    Mutant("E2", "an empty store is a doctor refusal", "engine/skills_doctor.py",
           "(2).\n        return EXIT_ERROR", "(2).\n        return EXIT_REFUSED",
           ["test_exit_codes.DoctorExitCodes"]),
    Mutant("E3", "separar refusal exits 1", "engine/separar.py",
           "        return EXIT_REFUSED\n    except CouldNotRun", "        return EXIT_ERROR\n    except CouldNotRun",
           ["test_exit_codes.SepararExitCodes"]),
    Mutant("E4", "a missing lines file crashes separar", "engine/separar.py",
           "    except OSError as exc:\n        raise CouldNotRun(\"cannot read %s (%s)\" % (my_lines_file,",
           "    except KeyError as exc:\n        raise CouldNotRun(\"cannot read %s (%s)\" % (my_lines_file,",
           ["test_exit_codes.SepararExitCodes"]),
    Mutant("E5", "a deleted tracked file crashes separar", "engine/separar.py",
           "        except OSError as exc:\n            raise CouldNotRun(\"cannot read %s (%s)\" % (relpath,",
           "        except KeyError as exc:\n            raise CouldNotRun(\"cannot read %s (%s)\" % (relpath,",
           ["test_exit_codes.SepararExitCodes"]),
    Mutant("E6", "a file that is not UTF-8 crashes separar", "engine/separar.py",
           "        except UnicodeDecodeError:\n            raise Refused(\"%s is not UTF-8 text\" % relpath)",
           "        except KeyError:\n            raise Refused(\"%s is not UTF-8 text\" % relpath)",
           ["test_exit_codes.SepararExitCodes"]),
    Mutant("E7", "link --check refusal exits 1", "engine/skills_link.py",
           "(total_collisions, total_broken, total_moved), file=sys.stderr)\n        return EXIT_REFUSED",
           "(total_collisions, total_broken, total_moved), file=sys.stderr)\n        return EXIT_ERROR",
           ["test_exit_codes.LinkCheckExitCodes"]),
    Mutant("E8", "an empty stocktake batch exits 1", "engine/stocktake.py",
           '        return _refuse(["the input is empty"])', "        return 1",
           ["test_exit_codes.SaveResultsExitCodes"]),
    Mutant("E9", "the bot reads a doctor refusal without errors as healthy", "steward-bot/bot/lib/doctor.ts",
           "errorCount > 0 || run.exitCode === EXIT_REFUSED", "errorCount > 0",
           [BOT]),
    # Parity and published numbers (wave 2).
    Mutant("P1", "the two manifests carry different versions", ".claude-plugin/plugin.json",
           '"version": "', '"version": "9',
           ["test_parity.ManifestParity"]),
    Mutant("P2", "a hook calls a flag the engine renamed", "engine/session_learning.py",
           'sub.add_argument("--cc-end", action="store_true")', 'sub.add_argument("--cc-finish", action="store_true")',
           ["test_parity.HookParity"]),
    Mutant("P3", "the bot reads a different doctor summary", "steward-bot/bot/lib/doctor.ts",
           r"(\d+)\s+warnings\)", r"(\d+)\s+warning\)",
           ["test_parity.BotEngineParity"]),
    Mutant("P4", "a document quotes another line limit", "rules/AGENTS.md",
           "under 450 lines", "under 500 lines",
           ["test_parity.RuleParity"]),
    Mutant("C1", "a speed is published without evidence", "README.md",
           "## Exit Codes\n", "## Exit Codes\n\nEvery command answers in under 50 ms.\n",
           ["test_claims"]),
    Mutant("C2", "the engine changes after it was measured", "engine/stocktake.py",
           '"""Skill stocktake engine: scan, quick-diff, and atomic save-results."""',
           '"""Skill stocktake engine: scan, quick-diff, and atomic save-results (changed)."""',
           ["test_claims"]),
    Mutant("C3", "the README promises an older Python than CI tests", "README.md",
           "| Python 3.9+ engine | `engine/separar.py`", "| Python 3.8+ engine | `engine/separar.py`",
           ["test_claims"]),
    Mutant("C4", "a module the measured commands load is left out of the fingerprint", "tools/bench.py",
           '"exitcodes.py", "ledger.py", "paths.py",', '"exitcodes.py", "paths.py",',
           ["test_claims"]),
    # Proposal ledger (wave 3, RF-29).
    Mutant("L1", "the hash leaves the body out", "engine/ledger.py",
           '"prev_hash": prev_hash, "body": body})).hexdigest()', '"prev_hash": prev_hash, "body": None})).hexdigest()',
           ["test_ledger.LedgerChain"]),
    Mutant("L2", "the link to the record before is not checked", "engine/ledger.py",
           'if rec["prev_hash"] != prev_hash:', "if False:",
           ["test_ledger.LedgerChain"]),
    Mutant("L3", "the anchor count is ignored", "engine/ledger.py",
           'if anchor["count"] != len(lines):', "if False:",
           ["test_ledger.LedgerChain"]),
    Mutant("L4", "an unreadable line is skipped", "engine/ledger.py",
           'return ["line %d: %s" % (number, why)]', "continue",
           ["test_ledger.LedgerChain"]),
    Mutant("L5", "a duplicated key is accepted", "engine/ledger.py",
           'raise ValueError("duplicate key %r" % key)', "pass",
           ["test_ledger.LedgerChain"]),
    Mutant("L6", "an append that stopped before its anchor is refused for good", "engine/ledger.py",
           'rec, _ = _check_record(last, anchor["count"], anchor["head_hash"])', "rec = None",
           ["test_ledger.LedgerChain"]),
    Mutant("L7", "--decide trusts a file the ledger contradicts", "engine/session_learning.py",
           'if refusal:\n            return _refuse_on_ledger([refusal], "--decide")',
           'if False:\n            return _refuse_on_ledger([refusal], "--decide")',
           ["test_ledger.ProposalLedger"]),
    Mutant("L8", "--applied trusts a file the ledger contradicts", "engine/session_learning.py",
           'if refusal:\n            return _refuse_on_ledger([refusal], "--applied")',
           'if False:\n            return _refuse_on_ledger([refusal], "--applied")',
           ["test_ledger.ProposalLedger"]),
    Mutant("L9", "files are adopted after the ledger started", "engine/session_learning.py",
           "if start and not lpath.exists() and not ledger.anchor_path(lpath).exists():", "if start:",
           ["test_ledger.ProposalLedger"]),
    Mutant("L10", "the proposal text is left out of the comparison", "engine/session_learning.py",
           '"text_sha": hashlib.sha256(str(prop.get("text") or "").encode("utf-8")).hexdigest(),', '"text_sha": "",',
           ["test_ledger.ProposalLedger"]),
    Mutant("L11", "--applied without the SKILL-LOG.md row", "engine/session_learning.py",
           'if not logged:\n            print("--applied: %s; add its row first',
           'if False:\n            print("--applied: %s; add its row first',
           ["test_ledger.ProposalLedger"]),
    Mutant("L12", "a slug counts as logged when a longer one is", "engine/session_learning.py",
           'r"(?<![\\w-])%s(?![\\w-])"', 'r"%s"',
           ["test_ledger.ProposalLedger"]),
    Mutant("L13", "doctor leaves the ledger out", "engine/skills_doctor.py",
           "if check_globals and not only_skill and session_learning.ledger_started():", "if False:",
           ["test_ledger.ProposalLedger"]),
    Mutant("L14", "--verify-chain passes when there is nothing to verify", "engine/session_learning.py",
           "        return EXIT_ERROR\n    try:\n        problems, events, files = verify_chain()",
           "        return 0\n    try:\n        problems, events, files = verify_chain()",
           ["test_ledger.ProposalLedger"]),
    Mutant("L15", "a log row removed after applying goes unreported", "engine/session_learning.py",
           "for slug in applied:", "for slug in []:",
           ["test_ledger.ProposalLedger"]),
    Mutant("L16", "a damaged ledger does not stop a decision", "engine/session_learning.py",
           'return {}, [], ["the ledger is damaged: %s" % p for p in problems]', "pass",
           ["test_ledger.ProposalLedger"]),
    # Prompt text off the disk by default (wave 3, RF-30).
    Mutant("V1", "a correction keeps the prompt text by default", "engine/session_learning.py",
           'if keep_text:\n            correction["note"]', 'if True:\n            correction["note"]',
           ["test_privacy"]),
    Mutant("V2", "an unmatched prompt keeps a preview by default", "engine/session_learning.py",
           'if keep_text:\n            gap["prompt_preview"]', 'if True:\n            gap["prompt_preview"]',
           ["test_privacy"]),
    Mutant("V3", "any value of the variable turns the text on", "engine/session_learning.py",
           'return os.environ.get(LOG_PROMPTS_ENV) == "1"', "return bool(os.environ.get(LOG_PROMPTS_ENV))",
           ["test_privacy"]),
    Mutant("V4", "the purge skips the rotated files", "engine/session_learning.py",
           "            for path in paths.telemetry_files(name):", "            for path in [paths.state_dir() / name]:",
           ["test_privacy"]),
    Mutant("V5", "the purge keeps an unreadable line", "engine/session_learning.py",
           "dropped += 1\n                        changed = True\n                        continue",
           "kept.append(raw)\n                        continue",
           ["test_privacy"]),
    Mutant("V6", "the purge removes the agent's own notes", "engine/session_learning.py",
           'lambda rec: rec.get("source") == "correction_hook"', "lambda rec: True",
           ["test_privacy"]),
    # Telemetry growth (wave 3, RF-31).
    Mutant("T1", "a prompt reads the whole skills file", "engine/session_learning.py",
           'reversed(_read_jsonl_tail("skills-used.jsonl"))', 'reversed(_read_jsonl("skills-used.jsonl"))',
           ["test_telemetry_growth"]),
    Mutant("T2", "a prompt reads the whole prompts file", "engine/session_learning.py",
           '_read_jsonl_tail("prompts.jsonl")[-50:]', '_read_jsonl("prompts.jsonl")[-50:]',
           ["test_telemetry_growth"]),
    Mutant("T3", "telemetry never rotates", "engine/session_learning.py",
           "if size and size + len(line) > TELEMETRY_ROTATE_BYTES:", "if False:",
           ["test_telemetry_growth"]),
    Mutant("T4", "stocktake ignores the rotated files", "engine/stocktake.py",
           'for used_file in paths.telemetry_files("skills-used.jsonl"):',
           'for used_file in [paths.state_dir() / "skills-used.jsonl"]:',
           ["test_telemetry_growth"]),
    Mutant("T5", "--evidence ignores the rotated files", "engine/session_learning.py",
           "    for path in paths.telemetry_files(filename):", "    for path in [paths.state_dir() / filename]:",
           ["test_telemetry_growth"]),
    Mutant("T6", "the tail stops at a rotation", "engine/session_learning.py",
           "for path in reversed(paths.telemetry_files(filename)):",
           "for path in reversed(paths.telemetry_files(filename)[-1:]):",
           ["test_telemetry_growth"]),
    # Router scale, floor, hyphenated words and saved index (wave 4, RF-32).
    Mutant("R1", "scores are not normalised", "engine/skill_match.py",
           'score = dot / (q_norm * float(doc.get("norm") or 1.0))', "score = dot",
           ["test_router_ranking.Scale"]),
    Mutant("R2", "the floor is not applied", "engine/skill_match.py",
           "if score >= MIN_SCORE and score > 0.0:", "if score > 0.0:",
           ["test_router_ranking.Scale"]),
    Mutant("R3", "the parts of a hyphenated word are not indexed", "engine/skill_match.py",
           "if parts != [tok]:", "if False:",
           ["test_router_ranking.HyphenatedWords"]),
    Mutant("R4", "an index saved by another version is reused", "engine/skill_match.py",
           'and data.get("version") == INDEX_VERSION', "and True",
           ["test_router_ranking.SavedIndex"]),
    Mutant("R5", "prompt words no skill uses dilute the score", "engine/skill_match.py",
           "_idf(n_docs, df[tok]) for tok, qcnt in Counter(q_toks).items() if df.get(tok)",
           "_idf(n_docs, df.get(tok, 0)) for tok, qcnt in Counter(q_toks).items()",
           ["test_router_ranking.Scale"]),
    Mutant("R6", "a function word counts as a topic", "engine/skill_match.py",
           '    "to", "of", "on", "in",', '    "of", "on", "in",',
           ["test_router_ranking.Scale"]),
    Mutant("R7", "the hook suggests skills under the cut", "engine/session_learning.py",
           'if h.get("described") and float(h["score"]) >= skill_match.SUGGEST_SCORE', 'if h.get("described")',
           ["test_router_ranking.HostBlocks"]),
    Mutant("R8", "the README quotes another floor", "README.md",
           "A skill under `0.10` is not shown", "A skill under `0.15` is not shown",
           ["test_router_ranking.Documented"]),
    Mutant("R9", "words are no longer reduced to their root", "engine/skill_match.py",
           "            return token[: -len(suffix)]", "            return token",
           ["test_router_ranking.Roots", "test_router_ranking.Scale"]),
    # Host blocks before routing and correction detection (wave 4, T-32).
    Mutant("H1", "host blocks are routed", "engine/session_learning.py",
           'routed = COMMAND_ARGS_TAG_RE.sub("", _strip_blocks(prompt, _HOST_BLOCK_RULES)).strip()',
           'routed = COMMAND_ARGS_TAG_RE.sub("", prompt).strip()',
           ["test_router_ranking.HostBlocks"]),
    Mutant("H2", "pasted text reads as a correction", "engine/session_learning.py",
           "return routed, _strip_blocks(routed, _PASTED_RULES)", "return routed, routed",
           ["test_router_ranking.HostBlocks"]),
    Mutant("H3", "an opening tag in the middle of a line drops the rest", "engine/session_learning.py",
           r'r"(?:\A|\n)[ \t]*<(?:%s)', r'r"<(?:%s)',
           ["test_router_ranking.HostBlocks"]),
    Mutant("H4", "a command's arguments are dropped with its name", "engine/session_learning.py",
           'r"create-pr-command|command-message|command-name|heartbeat"',
           'r"create-pr-command|command-message|command-name|command-args|heartbeat"',
           ["test_router_ranking.HostBlocks"]),
    Mutant("H5", "a prompt made only of host blocks is recorded", "engine/session_learning.py",
           "prompt_text, own_words = user_text(prompt_text)\n    if not prompt_text:",
           "prompt_text, own_words = user_text(prompt_text)\n    if False:",
           ["test_router_ranking.HostBlocks"]),
    Mutant("H6", "a system notice is read as the user's words", "engine/session_learning.py",
           "if routed.lower().startswith(NOTICE_PREFIXES):", "if False:",
           ["test_router_ranking.HostBlocks"]),
    # Task review happens while the agent is still working, even without corrections.
    Mutant("AR1", "a correction defers review to session wrap-up", "engine/session_learning.py",
           'f"Check now whether the skill caused the problem. {TASK_REVIEW}"', '"Review during /skill-end."',
           ["test_task_review.TaskReview.test_corrections_prompt_review_in_the_current_turn_and_never_prove_a_defect"]),
    Mutant("AR2", "Claude receives no review context after using a skill", "engine/session_learning.py",
           '"additionalContext": f"[skill-forge] Used skill `{skill_name}`. Task {task}. {TASK_REVIEW}"',
           '"additionalContext": f"Used {skill_name}"',
           ["test_task_review.TaskReview.test_claude_skill_triggers_review_even_without_feedback"]),
    Mutant("AR3", "Antigravity skips review unless corrected", "engine/session_learning.py",
           "first_invocation=inv_num == 0", "first_invocation=False",
           ["test_task_review.TaskReview.test_antigravity_sets_review_rule_before_work_without_repeating_it"]),
    Mutant("AR4", "project rules can only propose from the kit directory", "rules/AGENTS.md",
           'python3 "$SF_ROOT/engine/session_learning.py" --propose', 'python3 engine/session_learning.py --propose',
           ["test_task_review.ProjectRules"]),
    Mutant("AR5", "a repeated Antigravity task loses its review reminder", "engine/session_learning.py",
           'return ["[skill-forge] " + TASK_REVIEW] if first_invocation else notices', "return notices",
           ["test_task_review.TaskReview.test_identical_tasks_get_a_fresh_review_even_when_telemetry_is_deduplicated"]),
    Mutant("AR6", "Claude starts without review instructions", "engine/session_learning.py",
           'print("[skill-forge] " + TASK_REVIEW)', 'print("[skill-forge]")',
           ["test_task_review.TaskReview.test_claude_starts_with_review_instructions_even_before_any_skill_event"]),
    Mutant("AR7", "the installer previews the project rules but never writes them", "install.sh",
           'python3 "$@" "$RULES_FILE"', 'python3 "$@" --dry-run "$RULES_FILE"',
           ["test_task_review.ProjectRules"]),
    Mutant("RV1", "a use counts as a completed review", "engine/task_reviews.py",
           '"status": "missing",', '"status": "no_change",',
           ["test_review_coverage.ReviewCoverage.test_two_skills_one_missing_later_use_reopens_only_that_skill"]),
    Mutant("RV2", "a new use inherits an earlier assessment", "engine/task_reviews.py",
           "rows[key] = row", "rows[key] = previous or row",
           ["test_review_coverage.ReviewCoverage.test_two_skills_one_missing_later_use_reopens_only_that_skill"]),
    Mutant("RV3", "an unrelated proposal can complete the review", "engine/session_learning.py",
           'or proposal.get("skill") != args.skill or proposal["status"]', 'or proposal["status"]',
           ["test_review_coverage.ReviewCoverage.test_only_saved_and_matching_proposal_counts"]),
    Mutant("RV4", "an empty report claims full coverage", "engine/task_reviews.py",
           '"no_data" if not items', '"complete" if not items',
           ["test_review_coverage.ReviewCoverage.test_empty_is_not_an_assessment_and_does_not_create_state"]),
    # Independent proposal review and privacy (2.0).
    Mutant("PR1", "the author can review their own proposal", "engine/proposal_review.py",
           'if _identity(review["reviewer"], "reviewer") == _identity(context["author"], "author"):', "if False:",
           ["test_proposal_review.ProposalReview.test_require_independent_complete_coherent_review"]),
    Mutant("PR2", "an unrelated change still gets a positive independent recommendation", "engine/proposal_review.py",
           ' and utility == "supported"', "",
           ["test_proposal_review.ProposalReview.test_require_independent_complete_coherent_review"]),
    Mutant("PR3", "a review can be reused for a different change", "engine/proposal_review.py",
           'if review["case_id"] != case_id:', "if False:",
           ["test_proposal_review.ProposalReview.test_packet_is_bound_to_this_change_and_this_evidence"]),
    Mutant("PR4", "removing the review can turn a proposal into a legacy record", "engine/session_learning.py",
           "state.keys() | actual.keys()", "actual.keys()",
           ["test_proposal_review.ProposalReview.test_review_cannot_be_forged_or_removed_from_a_saved_proposal"]),
    Mutant("PR5", "private proposal details reach the team bot", "steward-bot/bot/tools/list_pending_proposals.ts",
           "total: parsed.total,", "total: parsed.total, privateData: JSON.parse(res.stdout).items,",
           [BOT]),
    Mutant("PR6", "a restored review without history is treated as a prior approval", "engine/session_learning.py",
           'if any(_has_advice(prop) for prop in items):', "if False:",
           ["test_proposal_review.ProposalReview.test_reviewed_file_without_ledger_cannot_be_adopted_as_legacy_approval"]),
    Mutant("PR7", "the reviewer's instructions count as an explanation", "engine/proposal_review.py",
           "if set(messages).intersection(_normalize(v) for v in RESPONSE.values() if isinstance(v, str)):", "if False:",
           ["test_proposal_review.ProposalReview.test_response_instructions_cannot_stand_in_for_reviewers_explanations"]),
    Mutant("PR8", "a missing proposal redirects a decision to a similar identifier", "engine/session_learning.py",
           'if p["slug"] == slug_query]', 'if slug_query in p["slug"]]',
           ["test_proposal_review.ProposalReview.test_missing_or_unreadable_proposal_never_selects_a_similar_one"]),
    Mutant("PR9", "global team diagnostics reveal proposal IDs", "steward-bot/bot/tools/run_skills_doctor.ts",
           'args.push(checkGlobals ? "--ledger-counts-only" : "--no-globals");',
           'if (!checkGlobals) args.push("--no-globals");', [BOT]),
    Mutant("PR10", "the direct command now demands a second agent", "engine/session_learning.py",
           "if not args.review_packet and not args.review_from:", "if False:",
           ["test_work_context.WorkContext.test_current_task_is_enough_even_without_any_other_source"]),
    Mutant("PR11", "the agent can cite missing evidence", "engine/proposal_review.py",
           "or (available is not None and ref not in available)", "",
           ["test_work_context.WorkContext.test_graph_drives_private_lookup_and_stale_citations_are_detected"]),
    Mutant("PR12", "a raw correction becomes project evidence", "engine/session_learning.py",
           'if row.get("source") != "agent" or (skill and usage.skill_name(row) != skill):',
           'if skill and usage.skill_name(row) != skill:',
           ["test_work_context.WorkContext.test_observations_are_task_specific_and_usage_does_not_reveal_prompts"]),
    # Usage by distinct session, stocktake reads excluded (wave 4, RF-33).
    Mutant("U1", "every record of a session counts", "engine/usage.py",
           "if key in seen:", "if False:",
           ["test_usage_counts"]),
    Mutant("U2", "a stocktake's reads count as uses", "engine/usage.py",
           'if session in audit_sessions and seen_via(rec) == "read" and skill not in AUDIT_SKILLS:', "if False:",
           ["test_usage_counts"]),
    Mutant("U3", "an invocation in a stocktake session is dropped", "engine/usage.py",
           'if session in audit_sessions and seen_via(rec) == "read" and skill not in AUDIT_SKILLS:',
           "if session in audit_sessions and skill not in AUDIT_SKILLS:",
           ["test_usage_counts"]),
    Mutant("U4", "old Antigravity records read as invocations", "engine/usage.py",
           'return "read" if rec.get("harness") == "antigravity" else "invoke"', 'return "invoke"',
           ["test_usage_counts"]),
    Mutant("U5", "records without a session are merged", "engine/usage.py",
           'key = (skill, session or "#%d" % number)', "key = (skill, session)",
           ["test_usage_counts"]),
    Mutant("U6", "the start of the time window is ignored", "engine/usage.py",
           " or (since is not None and ts < since)", "",
           ["test_usage_counts", "test_old_code_guards.StocktakeWindows"]),
    Mutant("U7", "--evidence counts records, not sessions", "engine/session_learning.py",
           "counts = usage.count_uses(used)",
           'counts = usage.Counter(str(r.get("skill", "")).split(":")[-1].strip() for r in used if r.get("skill"))',
           ["test_usage_counts"]),
    Mutant("U8", "an invocation is recorded without saying so", "engine/session_learning.py",
           '"skill": skill, "via": via,', '"skill": skill,',
           ["test_usage_counts"]),
    # One lock, one atomic write, one frontmatter reader (wave 5, T-34).
    Mutant("S1", "an atomic write skips fsync", "engine/kit_io.py",
           "            os.fsync(fh.fileno())\n        os.replace(tmp_name, target)",
           "        os.replace(tmp_name, target)",
           ["test_single_source.AtomicWrite"]),
    Mutant("S2", "a failed write leaves its temporary file", "engine/kit_io.py",
           "        with contextlib.suppress(OSError):\n            os.unlink(tmp_name)\n        raise",
           "        raise",
           ["test_single_source.AtomicWrite"]),
    Mutant("S3", "the lock does not lock", "engine/kit_io.py",
           "            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)", "            pass",
           ["test_single_source.ExclusiveLock", "test_old_code_guards.TelemetryLock"]),
    Mutant("S4", "a missing description reads as an empty one", "engine/kit_io.py",
           "description: Optional[str] = None", 'description: Optional[str] = ""',
           ["test_single_source.Frontmatter"]),
    Mutant("S5", "a copy of the lock comes back", "engine/stocktake.py",
           "def _results_lock(res_path: Path) -> ContextManager[None]:",
           "def _copied_lock(fh):\n    fcntl.flock(fh.fileno(), 2)\n\n\ndef _results_lock(res_path: Path) -> ContextManager[None]:",
           ["test_single_source.OneCopy"]),
    # A moved kit is relinked, and collisions fail the install (wave 5, RF-34).
    Mutant("M1", "a moved store is not recognised", "engine/skills_link.py",
           "stale = [s for s in (remembered or []) if s != store_real and not os.path.isdir(s)]", "stale = []",
           ["test_install_move.MovedStore"]),
    Mutant("M2", "a store still in use is taken over", "engine/skills_link.py",
           "if s != store_real and not os.path.isdir(s)]", "if s != store_real]",
           ["test_install_move"]),
    Mutant("M3", "a collision exits 0", "engine/skills_link.py",
           "if not dry and not remove and total_collisions:", "if False:",
           ["test_install_move"]),
    Mutant("M4", "the installer ignores the link status", "install.sh",
           '"$STORE" || LINK_STATUS=$?', '"$STORE" || true',
           ["test_install_move.InstallCollisions"]),
    Mutant("M5", "install.sh --remove forgets the other stores", "install.sh",
           'set -- --store "$KIT_ROOT/skills" --remove --all', 'set -- --store "$KIT_ROOT/skills" --remove',
           ["test_install_move.Removal"]),
    Mutant("M6", "the linked stores are not remembered", "engine/skills_link.py",
           "            _save_remembered(keep, targets)", "            pass",
           ["test_install_move"]),
    Mutant("M8", "a collision while linking exits 1", "engine/skills_link.py",
           "those skills were not linked\" % total_collisions, file=sys.stderr)\n        return EXIT_REFUSED",
           "those skills were not linked\" % total_collisions, file=sys.stderr)\n        return EXIT_ERROR",
           ["test_install_move"]),
    Mutant("M7", "--check misses links at the old location", "engine/skills_link.py",
           "if check_only and (total_collisions or total_broken or total_moved):",
           "if check_only and (total_collisions or total_broken):",
           ["test_install_move.MovedStore"]),
    # Steward bot: claims, thread reuse, reset guard, model as configuration (wave 5, T-35 and T-37).
    Mutant("B1", "a stale claim is taken without a version check", "steward-bot/bot/lib/claim.ts",
           "attempt = await kv.putIfVersion(key, mine, current.version);",
           "await kv.put(key, mine);\n      attempt = { ok: true, version: \"taken\" };",
           [BOT]),
    Mutant("B2", "a late release frees somebody else's claim", "steward-bot/bot/lib/claim.ts",
           "await kv.putIfVersion(key, { token, released: true, releasedAt: new Date().toISOString() }, version);",
           "await kv.put(key, { token, released: true });",
           [BOT]),
    Mutant("B3", "a retried week opens a second thread", "steward-bot/bot/schedules/weekly-stocktake.ts",
           "let threadTs = started;", "let threadTs: string | null = null;",
           [BOT]),
    Mutant("B4", "the digest posts without a claim", "steward-bot/bot/tools/post_slack_digest.ts",
           "const held = await claim(ctx.host.kv, `${kvKey}:posting`, POSTING_TTL_MS);",
           "const held = { release: async () => {} };",
           [BOT]),
    Mutant("B9", "the digest does not look again once it holds the claim",
           "steward-bot/bot/tools/post_slack_digest.ts",
           "      if (!force) {\n        const raced = await alreadyPosted();\n        if (raced) return raced;\n      }\n",
           "", [BOT]),
    Mutant("B5", "a person's commit on the report branch is reset", "steward-bot/bot/tools/open_stocktake_pr.ts",
           "const personal = commits.find((c) => !REPORT_COMMIT_RE.test(c.commit.message.trim()));",
           "const personal = commits.find(() => false);",
           [BOT]),
    Mutant("B6", "a comparison GitHub cut short is trusted", "steward-bot/bot/tools/open_stocktake_pr.ts",
           "if (commits.length < total) {", "if (false) {",
           [BOT]),
    Mutant("B7", "the model is fixed in code again", "steward-bot/bot/agent.ts",
           "  model: modelChoice(),", '  model: { id: "grok-4.7", params: [] },',
           [BOT]),
    Mutant("B8", "a malformed model parameter is guessed", "steward-bot/bot/lib/model.ts",
           "const m = PARAM_RE.exec(pair.trim());", 'const m = PARAM_RE.exec(pair.trim()) ?? [pair, pair, "guessed"];',
           [BOT]),
    # Claude Code hooks that never block a prompt (wave 5, T-36, RF-36).
    Mutant("K1", "a Claude Code hook fails when the plugin root is gone", ".claude-plugin/hooks.json",
           'exec python3 \\"$f\\" --cc-prompt || exit 0', 'exec python3 \\"$f\\" --cc-prompt || exit 2',
           ["test_parity.ClaudeHooksNeverBlock"]),
    # Documentation backlog (wave 5, T-38) and the data section (T-35).
    Mutant("D1", "a variable the code reads is left out of the README", "README.md",
           "| `SKILLFORGE_PYTHON` | `python3` | Steward bot: the Python that runs the engine |\n", "",
           ["test_claims.Documentation"]),
    Mutant("D2", "the README promises an older Node than the SDK needs", "README.md",
           "The steward bot needs Node 22.13 or newer", "The steward bot needs Node 22.0 or newer",
           ["test_claims.Documentation"]),
    Mutant("D3", "an engine file imports a network module", "engine/usage.py",
           "from collections import Counter\n", "from collections import Counter\nimport socket  # noqa: F401\n",
           ["test_claims.Documentation"]),
    Mutant("D4", "the two READMEs drift apart", "README.pt-BR.md",
           "## Dados e provedores\n", "**Dados e provedores**\n",
           ["test_claims.Documentation"]),
    # Line endings converted by git (core.autocrlf, the Git for Windows default), found by the
    # Windows CI job.
    Mutant("W1", "separar compares the raw blob with the working tree", "engine/separar.py",
           '_git(repo, "cat-file", "--filters", "HEAD:" + git_path)', '_git(repo, "show", head_blob)',
           ["test_defect_guards.SepararGuards"]),
    Mutant("W2", "separar stages its text without git's conversion", "engine/separar.py",
           '"--stdin", "--path=" + git_path,', '"--stdin",',
           ["test_defect_guards.SepararGuards"]),
    Mutant("W3", "a Windows link target keeps its \\\\?\\ prefix", "engine/kit_io.py",
           'return target[len("\\\\\\\\?\\\\"):]', "return target",
           ["test_single_source.ReadLink"]),
    Mutant("LW1", "a preview overwrites the weekly comparison point", "engine/local_steward.py",
           "            if preview:\n                return target",
           "            if False:\n                return target",
           ["test_local_steward.Weekly.test_first_report_preview_and_content_history"]),
    Mutant("LW2", "the macOS scheduler delivers a completed report again", "engine/local_steward.py",
           'if not deliver or data["delivered"]:', 'if not deliver:',
           ["test_local_steward.Weekly.test_week_boundary_retry_and_single_delivery"]),
    Mutant("LW3", "the previous week includes the current week", "engine/usage.py",
           " or (until is not None and ts >= until)", "",
           ["test_local_steward.Weekly.test_rotated_usage_windows_and_audit_reads"]),
    Mutant("LW4", "session IDs in allla are ignored", "engine/steward_sources.py",
           'rec["session"] = rec["sessao"]', 'rec["session"] = ""',
           ["test_unified_steward.Unified.test_usage_by_session_and_rotations"]),
    Mutant("LW5", "the previous Mac history reports false changes", "engine/local_steward.py",
           "sources.legacy_hash(folder, files) if legacy", "sources.legacy_hash(folder, files) if False",
           ["test_unified_steward.Unified.test_legacy_history_is_retained_without_false_changes"]),
    Mutant("LW6", "unrelated Linux schedules are replaced", "engine/steward_desktop.py",
           "if not text.startswith(OWNER):", "if False:",
           ["test_unified_steward.Unified.test_linux_escaping_and_foreign_job"]),
    Mutant("LW7", "a checker runs without consent", "engine/local_steward.py",
           "    if trust:", "    if True:",
           ["test_unified_steward.Unified.test_auto_and_explicit_sources_and_links"]),
    Mutant("LW8", "repeat an alert every hour", "engine/steward_desktop.py",
           "if marker.is_file() and", "if False and",
           ["test_unified_steward.Unified.test_daily_failure_and_retry"]),
    Mutant("LW9", "pending proposals disappear", "engine/steward_sources.py",
           'queue["pending"].append(entry)', 'pass',
           ["test_unified_steward.Unified.test_auto_and_explicit_sources_and_links"]),
    Mutant("AP1", "acceptance skips the edit", "engine/session_learning.py",
           "if args.decision == \"accepted\" and \"change\" in prop:", "if False:",
           ["test_auto_apply.Automatic.test_one_approval"]),
    Mutant("AP2", "a different store receives the edit", "engine/auto_apply.py",
           "if plan[\"store\"] != _store_id(store):", "if False:",
           ["test_auto_apply.Automatic.test_edit_tamper_and_changed_store"]),
    Mutant("AP3", "ignore edits since review", "engine/auto_apply.py",
           "for k, v in before.items()} != plan[\"base\"]:", "for k, v in before.items()} != plan[\"base\"] and False:",
           ["test_auto_apply.Automatic.test_stale_retry"]),
    Mutant("AP4", "leave a change after log failure", "engine/auto_apply.py",
           "in reversed(list(originals.items())):", "in []:",
           ["test_auto_apply.Automatic.test_log_failure_rolls_back"]),
    Mutant("AP5", "install broken Python", "engine/auto_apply.py",
           "compile(data.decode(\"utf-8\"), rel, \"exec\", dont_inherit=True)", "pass",
           ["test_auto_apply.Automatic.test_invalid_candidate_keeps_files"]),
    Mutant("AP6", "log row can change behind a valid identifier", "engine/session_learning.py",
           "if log_sha:", "if False:",
           ["test_auto_apply.Automatic.test_log_changes_are_detected_even_with_the_right_slug"]),
    Mutant("AP7", "report success after receipt failure", "engine/session_learning.py",
           "        _atomic_write_json(fpath, prop)\n        raise\n\n\ndef _apply_accepted", "        return\n\n\ndef _apply_accepted",
           ["test_auto_apply.Automatic.test_failed_receipt_restores_the_log_and_skill"]),
    Mutant("AP8", "skip synchronization after approval", "engine/auto_apply.py",
           "links = _sync(folder, created_links, originals)", "links = []",
           ["test_auto_apply.Automatic.test_sync_restores_only_the_approved_skills_links"]),
    Mutant("AP9", "skip the approved text conditions", "engine/auto_apply.py",
           'if (value.replace("\\r\\n", "\\n") in text) != expected:', "if False:",
           ["test_auto_apply.Automatic.test_failed_expectation_keeps_acceptance_and_never_publishes"]),
    Mutant("AP10", "a short suggestion is never prepared", "engine/session_learning.py",
           "            instruction = body", "            instruction = None",
           ["test_auto_apply.Automatic.test_short_form_freezes_and_previews_the_instruction"]),
    Mutant("FT1", "skip all installed functional checks", "engine/auto_apply.py",
           "functional_tests.run(folder, selection=selection)", 'dict(status="not_configured", tests=[])',
           ["test_application_receipt.Receipt.test_installed_test_receipt_and_integrity"]),
    Mutant("FT2", "confuse installation with functional success", "engine/session_learning.py",
           "verified = proposal_review.functional_verified(prop)", "verified = applied",
           ["test_application_receipt.Receipt.test_no_test_still_applies_without_false_success"]),
    Mutant("FT3", "ignore a failing installed test", "engine/auto_apply.py",
           'if functional["status"] not in ("passed", "not_configured"):', "if False:",
           ["test_application_receipt.Receipt.test_functional_failure_rolls_back_and_preserves_acceptance"]),
    Mutant("FT4", "forget the one automatic retry", "engine/session_learning.py",
           "if number == 1 and _transient_failure(exc, attempt):", "if False:",
           ["test_application_receipt.Receipt.test_retry_once_on_temporary_failure"]),
    Mutant("FT5", "execute changed test source", "engine/functional_tests.py",
           'if hashlib.sha256(raw).hexdigest() != row["sha256"]:', "if False:",
           ["test_application_receipt.Receipt.test_changed_trusted_script_is_not_silently_executed"]),
    Mutant("BG1", "apply in file order instead of approval order", "engine/session_learning.py",
           "for slug in jobs:", "for slug in sorted(jobs):",
           ["test_sequential_review.Sequence.test_review_and_resume_in_vote_order_once"]),
    Mutant("BG2", "a changed destination can receive a queued edit", "engine/session_learning.py",
           'if progress["destination"] != _destination():', 'if False:',
           ["test_sequential_review.Sequence.test_resume_after_interruption_leaves_unrelated_approvals_alone"]),
    Mutant("BG3", "a failed check blocks the next edit", "engine/session_learning.py",
           "            result = code or result", "            if code: return code",
           ["test_sequential_review.Sequence.test_failure_does_not_stop_next_or_auto_retry"]),
    # Missing or unreadable inputs that used to answer as if they were empty (audit of 2026-12-16).
    Mutant("Q1", "a setting of the machine reaches the tests", "tests/kit_env.py",
           "self.env = {k: v for k, v in os.environ.items() if not k.startswith(MACHINE_PREFIXES)}",
           "self.env = dict(os.environ)",
           ["test_isolation"]),
    Mutant("Q2", "a missing store is scanned as an empty one", "engine/stocktake.py",
           "    if store.is_dir():\n        return store\n", "    if True:\n        return store\n",
           ["test_exit_codes.StocktakeExitCodes"]),
    Mutant("Q3", "verdicts that cannot be read are replaced", "engine/stocktake.py",
           '        raise _UnreadableResults("%s cannot be read (%s)" % (res_p, exc.__class__.__name__))',
           "        return {}",
           ["test_exit_codes.StocktakeExitCodes"]),
    Mutant("Q4", "no usage record prints as zero uses", "engine/stocktake.py",
           '    if not paths.telemetry_files("skills-used.jsonl"):', "    if False:",
           ["test_exit_codes.StocktakeExitCodes"]),
    Mutant("Q5", "a schedule that is not loaded cannot be removed", "engine/steward_macos.py",
           '    if action == "bootout" and not _loaded(domain):', "    if False:",
           ["test_local_steward.MacSchedule"]),
    Mutant("Q6", "a job that stays loaded counts as unloaded", "engine/steward_macos.py",
           "    return probe.returncode == 0", "    return False",
           ["test_local_steward.MacSchedule"]),
    Mutant("Q7", "a schedule file that cannot be read ends in a traceback", "engine/steward_macos.py",
           "        except Exception as exc:  # plistlib raises", "        except ZeroDivisionError as exc:  # plistlib raises",
           ["test_local_steward.MacSchedule"]),
    Mutant("Q8", "a link the system refused is not reported", "engine/skills_link.py",
           "    if refused:\n", "    if False:\n",
           ["test_exit_codes.LinkFailureExitCodes"]),
    Mutant("Q9", "a pull request is opened from a GitHub session", "steward-bot/bot/tools/open_stocktake_pr.ts",
           '    refuseInGitHubSession("open_stocktake_pr", ctx.session.continuationKey);\n', "",
           [BOT]),
    Mutant("Q10", "a skill looks for the kit only under the home folder", "skills/skill-match/SKILL.md",
           '$(cat "${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}/root" 2>/dev/null || pwd)',
           "$(cat ~/.skillforge/root 2>/dev/null || pwd)",
           ["test_parity.KitRootSnippet"]),
    Mutant("Q11", "the file is renamed before its bytes reach the disk", "engine/kit_io.py",
           "            os.fsync(fh.fileno())\n        os.replace(tmp_name, target)",
           "        os.replace(tmp_name, target)\n        with open(target, \"rb\") as late:\n            os.fsync(late.fileno())",
           ["test_single_source.AtomicWrite"]),
    # Security floors held by `overrides` in the bot's package.json.
    Mutant("N1", "the lockfile brings back the OpenTelemetry copy below the advisory floor",
           "steward-bot/package-lock.json",
           '"node_modules/@opentelemetry/core": {\n      "version": "2.12.1"',
           '"node_modules/@opentelemetry/core": {\n      "version": "2.2.0"',
           ["test_parity.LockfileGuard"]),
    Mutant("N2", "the lockfile fixes only the first of the two minimatch advisories",
           "steward-bot/package-lock.json",
           '"node_modules/minimatch": {\n      "version": "11.0.13"',
           '"node_modules/minimatch": {\n      "version": "11.0.7"',
           ["test_parity.LockfileGuard"]),
]


def _copy_kit(dest: Path) -> None:
    shutil.copytree(KIT_ROOT, dest, ignore=lambda _dir, names: [n for n in names if n in SKIP])
    modules = KIT_ROOT / "steward-bot" / "node_modules"
    if modules.is_dir():
        (dest / "steward-bot" / "node_modules").symlink_to(modules, target_is_directory=True)


def _passes(kit: Path, tests: Sequence[str]) -> bool:
    py = [t for t in tests if t != BOT]
    if py:
        # No bytecode: a mutant and the text it replaced can have the same size and the same second
        # of modification, and Python would then run the cached copy of the other one.
        r = subprocess.run([sys.executable, "-m", "unittest", "-q"] + py, cwd=str(kit / "tests"),
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                           capture_output=True, text=True, check=False)
        if r.returncode != 0:
            return False
    if BOT in tests:
        r = subprocess.run(["npm", "test"], cwd=str(kit / "steward-bot"), capture_output=True, text=True, check=False)
        if r.returncode != 0:
            return False
    return True


def main(argv: List[str] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("ids", nargs="*", help="run only these mutants")
    p.add_argument("--list", action="store_true")
    args = p.parse_args(argv)
    known = {m.id for m in MUTANTS}
    if len(known) != len(MUTANTS):
        print("mutants: two mutants share an id", file=sys.stderr)
        return 1
    if args.list:
        for m in MUTANTS:
            print("%-3s %-60s %s" % (m.id, m.breaks, m.path))
        return 0
    unknown = sorted(set(args.ids) - known)
    if unknown:
        print("mutants: unknown id(s): %s" % ", ".join(unknown), file=sys.stderr)
        return 2
    chosen = [m for m in MUTANTS if not args.ids or m.id in args.ids]
    needs_bot = any(BOT in m.tests for m in chosen)
    if needs_bot and not (KIT_ROOT / "steward-bot" / "node_modules").is_dir():
        print("mutants: bot mutants need steward-bot/node_modules: run `npm ci --ignore-scripts` there", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="skill-forge-mutants-") as tmp:
        kit = Path(tmp) / "kit"
        _copy_kit(kit)
        baseline = sorted({t for m in chosen for t in m.tests})
        if not _passes(kit, baseline):
            print("baseline: RED, no mutant can be judged (%s)" % ", ".join(baseline))
            return 1
        print("baseline: green (%d test groups)" % len(baseline))
        killed, survived, not_applied = [], [], []
        for m in chosen:
            target = kit / m.path
            original = target.read_text(encoding="utf-8")
            if original.count(m.old) != 1:
                not_applied.append(m.id)
                print("NOT APPLIED  %-3s %s (the text matches %d times)" % (m.id, m.breaks, original.count(m.old)))
                continue
            target.write_text(original.replace(m.old, m.new), encoding="utf-8")
            try:
                alive = _passes(kit, m.tests)
            finally:
                target.write_text(original, encoding="utf-8")
            (survived if alive else killed).append(m.id)
            print("%-12s %-3s %s" % ("SURVIVED" if alive else "killed", m.id, m.breaks))
        print("killed %d of %d; survived: %s; not applied: %s" % (
            len(killed), len(chosen), ", ".join(survived) or "none", ", ".join(not_applied) or "none"))
    if survived:
        return 2
    return 1 if not_applied else 0


if __name__ == "__main__":
    sys.exit(main())
