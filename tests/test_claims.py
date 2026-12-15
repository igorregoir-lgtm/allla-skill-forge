"""Every number the kit publishes has evidence, or it does not get published (RF-26).

Speeds are measured by tools/bench.py into docs/claims.md. These tests do not time anything
(a timing test is noise in CI); they check that the published text, the registry in
tools/bench.py and the recorded measurement agree, and that the measurement is of this code.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest

from kit_env import KIT_ROOT

sys.path.insert(0, str(KIT_ROOT / "tools"))
import bench  # noqa: E402

SPEED_RE = re.compile(
    r"sub-?second|menos de \d+ segundos?|<\s*\d+(?:\.\d+)?\s*s\b"
    r"|\b\d+(?:\.\d+)?\s*(?:ms|seconds?|segundos?|minutes?|minutos?)\b",
    re.I,
)
CORE_SKILLS = ("skill-creator", "skill-end", "skill-match", "skill-stocktake")


def _published_texts():
    """(relative path, text) of everything a reader of the kit sees."""
    files = ["README.md", "README.pt-BR.md", "rules/AGENTS.md", "steward-bot/AGENTS.md", "steward-bot/bot/instructions.md"]
    files += sorted(p.relative_to(KIT_ROOT).as_posix() for p in (KIT_ROOT / "skills").glob("*/SKILL.md"))
    for rel in files:
        yield rel, (KIT_ROOT / rel).read_text(encoding="utf-8")
    for path in sorted((KIT_ROOT / "engine").glob("*.py")):
        doc = re.search(r'^(?:#![^\n]*\n)?"""(.*?)"""', path.read_text(encoding="utf-8"), re.S)
        if doc:
            yield path.relative_to(KIT_ROOT).as_posix(), doc.group(1)


def _claims_table():
    text = bench.CLAIMS_FILE.read_text(encoding="utf-8")
    rows = {}
    for m in re.finditer(r"^\| `([\w.-]+)` \| ([\d.]+) \| ([\d.]+) \| (\S+) \|", text, re.M):
        rows[m.group(1)] = {"bound": float(m.group(2)), "slowest": float(m.group(3)), "holds": m.group(4)}
    return text, rows


class PublishedNumbers(unittest.TestCase):
    def test_every_published_speed_is_a_registered_claim(self):
        registered = {}
        for claim in bench.CLAIMS:
            for rel, phrase in claim["published"]:
                registered.setdefault(rel, []).append(phrase)
        unregistered = []
        for rel, text in _published_texts():
            for line in text.splitlines():
                if "timeout" in line.lower() or not SPEED_RE.search(line):
                    continue
                if not any(phrase in line for phrase in registered.get(rel, [])):
                    unregistered.append("%s: %s" % (rel, line.strip()[:120]))
        self.assertEqual(unregistered, [], "speeds published without evidence in tools/bench.py")

    def test_every_registered_phrase_is_still_published(self):
        for claim in bench.CLAIMS:
            for rel, phrase in claim["published"]:
                self.assertIn(phrase, (KIT_ROOT / rel).read_text(encoding="utf-8"), "%s: %s" % (rel, claim["id"]))

    def test_the_recorded_measurement_covers_every_claim_and_each_holds(self):
        _, rows = _claims_table()
        self.assertEqual(sorted(rows), sorted(c["id"] for c in bench.CLAIMS), "run python3 tools/bench.py --write")
        for claim in bench.CLAIMS:
            row = rows[claim["id"]]
            self.assertEqual(row["bound"], claim["bound"], claim["id"])
            self.assertLess(row["slowest"], row["bound"], claim["id"])
            self.assertEqual(row["holds"], "yes", claim["id"])

    def test_the_fingerprint_covers_every_engine_file_the_measured_commands_load(self):
        # The fingerprint only catches a change in the files it lists: a module the measured commands
        # import and the list leaves out could slow them down without asking for a new measurement.
        engine = str(KIT_ROOT / "engine")
        probe = (
            "import os, sys; sys.path.insert(0, %r); import skills_doctor, stocktake; "
            "print('\\n'.join(sorted(os.path.basename(m.__file__) for m in list(sys.modules.values()) "
            "if getattr(m, '__file__', None) and os.path.dirname(os.path.abspath(m.__file__)) == %r)))"
        ) % (engine, engine)
        loaded = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
        missing = sorted(set(loaded.stdout.split()) - set(bench.MEASURED_FILES))
        self.assertEqual(missing, [], "add these to MEASURED_FILES in tools/bench.py")

    def test_the_recorded_measurement_is_of_this_engine(self):
        text, _ = _claims_table()
        recorded = re.search(r"Engine fingerprint: `([0-9a-f]+)`", text)
        self.assertIsNotNone(recorded, "docs/claims.md has no engine fingerprint")
        self.assertEqual(
            recorded.group(1), bench.engine_fingerprint(),
            "the engine changed after docs/claims.md was measured: run python3 tools/bench.py --write",
        )
        store = re.search(r"Store: (\d+) synthetic skills", text)
        self.assertIsNotNone(store)
        self.assertEqual(int(store.group(1)), bench.DEFAULT_SKILLS, "the published claims name this store size")

    def test_core_skills_stay_under_the_published_line_limit(self):
        doctor = (KIT_ROOT / "engine" / "skills_doctor.py").read_text(encoding="utf-8")
        limit = int(re.search(r"^MAX_RECOMMENDED_LINES = (\d+)", doctor, re.M).group(1))
        self.assertIn("`< %d` lines" % limit, (KIT_ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("abaixo de %d linhas" % limit, (KIT_ROOT / "README.pt-BR.md").read_text(encoding="utf-8"))
        for name in CORE_SKILLS:
            lines = len((KIT_ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8").splitlines())
            self.assertLess(lines, limit, name)

    def test_the_python_floor_in_the_readmes_is_the_one_ci_tests(self):
        ci = (KIT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        matrix = re.search(r"python: \[([^\]]+)\]", ci)
        self.assertIsNotNone(matrix, "no Python matrix in ci.yml")
        versions = [v.strip().strip("\"'") for v in matrix.group(1).split(",")]
        floor = min(versions, key=lambda v: tuple(int(x) for x in v.split(".")))
        for readme in ("README.md", "README.pt-BR.md"):
            published = set(re.findall(r"Python (\d+\.\d+)\+", (KIT_ROOT / readme).read_text(encoding="utf-8")))
            self.assertEqual(published, {floor}, readme)


if __name__ == "__main__":
    unittest.main()


ENV_READ_PY = re.compile(r'os\.environ(?:\.get)?\(?\[?"([A-Z][A-Z0-9_]+)"')
ENV_READ_TS = re.compile(r'(?:process\.env|\benv)(?:\.([A-Z][A-Z0-9_]+)|\["([A-Z][A-Z0-9_]+)"\])')
NETWORK_IMPORT = re.compile(r"^\s*(?:import|from)\s+(urllib|http|socket|ssl|requests|ftplib|smtplib|xmlrpc)\b", re.M)
READMES = ("README.md", "README.pt-BR.md")


def _code_commands(text: str) -> list:
    """The command lines of every fenced block, without comments: they must match across languages."""
    out = []
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        for line in block.splitlines():
            line = line.split(" #", 1)[0].strip()
            if line and not line.startswith("#"):
                out.append(line)
    return out


class Documentation(unittest.TestCase):
    """T-38: what the READMEs say about variables, versions and data matches the code."""

    def readme(self, name: str) -> str:
        return (KIT_ROOT / name).read_text(encoding="utf-8")

    def test_every_variable_the_code_reads_is_documented_in_both_readmes(self):
        names = set()
        for p in (KIT_ROOT / "engine").glob("*.py"):
            names |= set(ENV_READ_PY.findall(p.read_text(encoding="utf-8")))
        for p in (KIT_ROOT / "steward-bot" / "bot").rglob("*.ts"):
            names |= {a or b for a, b in ENV_READ_TS.findall(p.read_text(encoding="utf-8"))}
        self.assertGreater(len(names), 10, "the scan found too few variables to be trusted")
        for readme in READMES:
            text = self.readme(readme)
            missing = sorted(n for n in names if "`%s`" % n not in text)
            self.assertEqual(missing, [], "%s does not document these variables" % readme)

    def test_the_minimum_node_is_the_one_the_sdk_requires(self):
        lock = json.loads((KIT_ROOT / "steward-bot" / "package-lock.json").read_text(encoding="utf-8"))
        sdk = lock["packages"]["node_modules/@grok/agent-sdk"]["engines"]["node"]
        declared = json.loads((KIT_ROOT / "steward-bot" / "package.json").read_text(encoding="utf-8"))["engines"]["node"]
        self.assertEqual(declared, sdk)
        version = sdk.lstrip(">=~^ ")
        for readme in READMES:
            self.assertIn("Node %s" % version, self.readme(readme), readme)

    def test_the_two_readmes_have_the_same_shape(self):
        en, pt = (self.readme(r) for r in READMES)
        for level in ("## ", "### "):
            self.assertEqual(
                len(re.findall(r"^%s" % re.escape(level), en, re.M)),
                len(re.findall(r"^%s" % re.escape(level), pt, re.M)), level)
        self.assertEqual(_code_commands(en), _code_commands(pt))

    def test_the_engine_sends_nothing_over_the_network(self):
        # README, "Data and providers", says the engine keeps everything on the machine.
        talking = sorted(p.name for p in (KIT_ROOT / "engine").glob("*.py")
                         if NETWORK_IMPORT.search(p.read_text(encoding="utf-8")))
        self.assertEqual(talking, [])

    def test_the_readmes_say_what_leaves_the_machine(self):
        self.assertIn("\n## Data and providers\n", self.readme("README.md"))
        self.assertIn("\n## Dados e provedores\n", self.readme("README.pt-BR.md"))
