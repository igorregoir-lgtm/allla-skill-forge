#!/usr/bin/env python3
"""Measures every speed the kit publishes and writes the evidence to docs/claims.md.

    python3 tools/bench.py            # measure and print the table
    python3 tools/bench.py --write    # measure and rewrite docs/claims.md

Each command runs as a user runs it: a fresh Python process, startup included. The store is
synthetic (SKILL.md, a script and a reference per skill) and lives in a temporary folder, so
nothing on this machine is read or changed. A claim holds when the slowest run stays under
its bound, not the median.

CLAIMS is the registry tests/test_claims.py checks the published text against: a speed that
appears in the README, a skill or a docstring must be listed here, with the exact phrase.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List

if __package__:
    from . import workbench
else:
    import workbench

KIT_ROOT = Path(__file__).resolve().parent.parent
ENGINE = KIT_ROOT / "engine"
CLAIMS_FILE = KIT_ROOT / "docs" / "claims.md"
DEFAULT_SKILLS = 300
DEFAULT_RUNS = 7
# The engine files the measured commands run. When one changes, the numbers in
# docs/claims.md describe other code, and tests/test_claims.py asks for a new measurement.
# Every engine file the measured commands load; tests/test_claims.py fails when one is missing.
MEASURED_FILES = (
    "auto_apply.py", "exitcodes.py", "ledger.py", "paths.py", "session_learning.py", "skill_match.py", "skills_doctor.py",
    "kit_io.py", "skills_link.py", "stocktake.py", "usage.py", "task_reviews.py", "review_hooks.py", "proposal_review.py",
    "review_window.py", "work_sources.py", "functional_tests.py", "functional_cases.py",
    "test_author.py", "test_preparation.py", "proposal_acceptance.py", "approval_continuity.py", "routing_rules.py", "failure_evidence.py",
    "vault_effects.py", "effect_tracking.py", "later_effects.py", "outcome_review.py", "decision_text.py", "review_facts.py", "edit_effectiveness.py", "tool_events.py",
    "second_opinion.py", "mac_notice.py", "notice_state.py", "preferences.py",
)

# id: the claim; bound: seconds the slowest run must stay under; commands: what it covers;
# published: (file, exact phrase) for every place the claim is made.
CLAIMS: List[Dict] = [
    {
        "id": "audit-sub-second",
        "claim": "the periodic audit (scan, quick-diff, doctor) answers in under 1 s",
        "bound": 1.0,
        "commands": ["scan", "quick-diff", "doctor"],
        "published": [
            ("README.md", "Sub-second periodic audits"),
            ("README.md", "Sub-second `scan`, `quick-diff`"),
            ("README.pt-BR.md", "Auditorias periódicas em menos de 1 segundo"),
            ("README.pt-BR.md", "`scan`, `quick-diff` em menos de 1 segundo"),
            ("skills/skill-stocktake/SKILL.md", "Runs sub-second quick-diff scans"),
            ("skills/skill-stocktake/SKILL.md", "incremental sub-second audits"),
        ],
    },
]


def engine_fingerprint() -> str:
    digest = hashlib.sha256()
    for name in MEASURED_FILES:
        digest.update(name.encode("utf-8") + b"\0")
        digest.update((ENGINE / name).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()[:16]


def _write_store(store: Path, count: int) -> List[str]:
    names = []
    body = "".join("Step %d of the workflow, with enough words to look like a real line.\n" % i for i in range(120))
    for i in range(count):
        name = "bench-skill-%03d" % i
        names.append(name)
        d = store / name
        (d / "scripts").mkdir(parents=True)
        (d / "references").mkdir()
        (d / "SKILL.md").write_text(
            "---\nname: %s\ndescription: Synthetic skill number %d, written only to time the engine.\n---\n"
            "Run `scripts/run.sh` first.\n%s" % (name, i, body),
            encoding="utf-8",
        )
        script = d / "scripts" / "run.sh"
        script.write_text("#!/bin/sh\necho %s\n" % name, encoding="utf-8")
        script.chmod(0o755)
        (d / "references" / "notes.md").write_text("# Notes\n" + body, encoding="utf-8")
    return names


def _timed(argv: List[str], env: Dict[str, str], stdin: str = "") -> float:
    start = time.perf_counter()
    res = subprocess.run(argv, env=env, input=stdin, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - start
    if res.returncode != 0:
        raise SystemExit("bench: %s exited %d: %s" % (" ".join(argv[1:3]), res.returncode, res.stderr.strip()))
    return elapsed


def measure(skills: int, runs: int) -> Dict[str, List[float]]:
    with workbench.workspace("bench") as run:
        root = run.root
        store, data, home = root / "store", root / "data", root / "home"
        for d in (store, data, home):
            d.mkdir()
        names = _write_store(store, skills)
        env = dict(workbench.environment(), HOME=str(home), SKILLFORGE_DATA=str(data), SKILLFORGE_STORE=str(store))
        for key in ("SKILLFORGE_STATE", "SKILLFORGE_RESULTS", "SKILLFORGE_ROOT"):
            env.pop(key, None)
        py = [sys.executable]
        batch = json.dumps({n: {"verdict": "Keep", "reason": "bench baseline"} for n in names})
        commands = {
            "scan": (py + [str(ENGINE / "stocktake.py"), "scan", "--json"], ""),
            "save-results": (py + [str(ENGINE / "stocktake.py"), "save-results"], batch),
            "quick-diff": (py + [str(ENGINE / "stocktake.py"), "quick-diff"], ""),
            "doctor": (py + [str(ENGINE / "skills_doctor.py"), "--store", str(store), "--no-globals"], ""),
        }
        # One untimed pass: saves the baseline quick-diff compares with and warms the disk cache.
        for argv, stdin in commands.values():
            _timed(argv, env, stdin)
        for name in names[:3]:
            (store / name / "references" / "notes.md").write_text("# Notes\nchanged\n", encoding="utf-8")
        timings: Dict[str, List[float]] = {key: [] for key in commands}
        for _ in range(runs):
            for key, (argv, stdin) in commands.items():
                if key == "save-results":
                    continue  # it would move the baseline under quick-diff; timed apart below
                timings[key].append(_timed(argv, env, stdin))
        save_argv, save_stdin = commands["save-results"]
        for _ in range(runs):
            timings["save-results"].append(_timed(save_argv, env, save_stdin))
        run.record(skills=skills, runs=runs, engine=engine_fingerprint(), timings=timings)
        return timings


def render(timings: Dict[str, List[float]], skills: int, runs: int) -> str:
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    lines = [
        "# Published numbers and their evidence",
        "",
        "Generated by `python3 tools/bench.py --write`; do not edit by hand. A claim holds when the",
        "slowest run stays under its bound. `tests/test_claims.py` fails when a speed is published",
        "without a row here, when a row is over its bound, or when a row no longer matches the text.",
        "",
        "- Measured on: %s" % today,
        "- Machine: %s, %s, Python %s" % (platform.system(), platform.machine(), platform.python_version()),
        "- Store: %d synthetic skills (SKILL.md, one script, one reference each), %d timed runs per command" % (skills, runs),
        "- Time: wall clock of a fresh process, interpreter startup included",
        "- Engine fingerprint: `%s` (%s)" % (engine_fingerprint(), ", ".join(MEASURED_FILES)),
        "",
        "## Commands",
        "",
        "| Command | Median (s) | Slowest (s) |",
        "|---|---|---|",
    ]
    for key in sorted(timings):
        lines.append("| `%s` | %.3f | %.3f |" % (key, statistics.median(timings[key]), max(timings[key])))
    lines += ["", "## Claims", "", "| Claim | Bound (s) | Slowest covered run (s) | Holds | Published in |", "|---|---|---|---|---|"]
    for claim in CLAIMS:
        worst = max(max(timings[c]) for c in claim["commands"])
        where = "<br>".join("`%s`: %s" % (f, phrase.replace("|", "\\|")) for f, phrase in claim["published"])
        lines.append("| `%s` | %.1f | %.3f | %s | %s |" % (
            claim["id"], claim["bound"], worst, "yes" if worst < claim["bound"] else "**no**", where,
        ))
    return "\n".join(lines) + "\n"


def main(argv: List[str] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--skills", type=int, default=DEFAULT_SKILLS)
    p.add_argument("--runs", type=int, default=DEFAULT_RUNS)
    p.add_argument("--write", action="store_true", help="rewrite docs/claims.md")
    args = p.parse_args(argv)
    if args.skills < 1 or args.runs < 1:
        p.error("--skills and --runs must be at least 1")
    text = render(measure(args.skills, args.runs), args.skills, args.runs)
    if args.write:
        CLAIMS_FILE.parent.mkdir(exist_ok=True)
        CLAIMS_FILE.write_text(text, encoding="utf-8")
        print("wrote %s" % CLAIMS_FILE.relative_to(KIT_ROOT))
    print(text)
    return 0 if "**no**" not in text else 2


if __name__ == "__main__":
    sys.exit(main())
