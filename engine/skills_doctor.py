#!/usr/bin/env python3
"""Portable skill health validator (frontmatter, local scripts, host binaries, symlinks)."""
from __future__ import annotations

import argparse
import collections
import os
import re
import shutil
import sys
from pathlib import Path
from typing import List, Optional

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_io  # noqa: E402
import paths  # noqa: E402
import session_learning  # noqa: E402
import skills_link  # noqa: E402
from exitcodes import EXIT_ERROR, EXIT_OK, EXIT_REFUSED  # noqa: E402

# Same limit the steward bot flags (steward-bot/bot/tools/run_stocktake_audit.ts); a test keeps them equal.
MAX_RECOMMENDED_LINES = 450

FENCED_SH = re.compile(r"```(?:bash|sh|shell|console|zsh)[^\n]*\n(.*?)```", re.S)
CMD_RE = re.compile(r"^\s*(?:\$\s*)?([a-z][a-z0-9_-]*)\s+\S")
SHELL_FUNC = re.compile(r"^[ \t]*(?:function[ \t]+)?([a-z][a-z0-9_-]*)[ \t]*\(\)\s*\{", re.M)
LOCAL_SCRIPT_RE = re.compile(r"\b(?:bash|python3?|sh|node)\s+[\"']?(scripts/[\w./-]+\.(?:sh|py|js))")

CLI_SKIP = frozenset({
    "python3", "python", "node", "npm", "npx", "pnpm", "yarn", "bun", "deno",
    "git", "gh", "bash", "sh", "zsh", "curl", "wget", "jq", "sed", "awk", "grep", "rg",
    "find", "ls", "cd", "cat", "echo", "printf", "cp", "mv", "rm", "mkdir", "chmod", "export",
    "uv", "uvx", "pip", "pip3", "go", "cargo", "java", "mvn", "gradle", "dotnet",
    "php", "ruby", "gem", "bundle", "make", "docker", "kubectl", "terraform",
    "open", "source", "set", "unset", "local", "readonly", "trap", "eval", "exec", "shift",
    "for", "if", "elif", "while", "until", "then", "else", "fi", "done", "case", "esac",
    "break", "continue", "exit", "function", "true", "false", "read", "type", "command", "builtin",
    "test", "pytest", "vitest", "jest", "eslint", "tsc", "swift", "xcodebuild",
    "from", "import", "const", "let", "var", "return", "class", "def", "print",
})


def external_clis(raw: str) -> collections.Counter:
    local = set(SHELL_FUNC.findall(raw))
    code = "\n".join(FENCED_SH.findall(raw))
    counts: collections.Counter = collections.Counter()
    for line in code.splitlines():
        m = CMD_RE.match(line)
        if not m:
            continue
        cmd = m.group(1)
        if cmd not in CLI_SKIP and cmd not in local and not cmd.endswith((".py", ".sh", ".js")):
            counts[cmd] += 1
    return counts


def inspect_skills(entries: List[Path], *, report_files: Optional[set] = None) -> tuple:
    """Return per-skill problems. The local report presents long files separately."""
    errors: List[str] = []
    warns: List[str] = []
    locations: List[str] = []
    for d in entries:
        name = d.name
        if not re.match(r"^[a-z0-9][a-z0-9-]*$", name):
            errors.append("%s: directory name must match [a-z0-9-]" % name)
        sm = d / "SKILL.md"
        if not sm.is_file():
            errors.append("%s: missing SKILL.md" % name)
            continue
        try:
            raw = sm.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            errors.append("%s: unreadable SKILL.md (%s)" % (name, exc.__class__.__name__))
            continue
        line_count = len(raw.splitlines())
        if report_files is None and line_count >= MAX_RECOMMENDED_LINES:
            warns.append(
                "%s: SKILL.md has %d lines (>= %d); move detail into references/"
                % (name, line_count, MAX_RECOMMENDED_LINES)
            )
        header = kit_io.read_frontmatter(raw)
        if header is None:
            errors.append("%s: missing YAML frontmatter" % name)
        else:
            if header["name"] != name:
                errors.append("%s: frontmatter name mismatch" % name)
            desc = header["description"]
            if desc is None:
                errors.append("%s: missing description" % name)
            elif len(desc) < 40:
                errors.append("%s: description too short (%d chars < 40)" % (name, len(desc)))

        for ref in sorted(set(LOCAL_SCRIPT_RE.findall(raw))):
            if ".." in Path(ref).parts:
                errors.append("%s: unsafe relative script reference '%s'" % (name, ref))
                continue
            script_path = d / ref
            # The report inspects the store, not the projects that can supply relative scripts.
            if report_files is not None and script_path not in report_files:
                locations.append("%s · %s" % (name, ref))
            elif not script_path.is_file():
                errors.append("%s: missing bundled script '%s'" % (name, ref))
            elif script_path.suffix == ".sh" and not os.access(script_path, os.X_OK):
                warns.append("%s: script '%s' lacks +x permission" % (name, ref))

        for binary, count in external_clis(raw).items():
            if count >= 5 and shutil.which(binary) is None:
                warns.append("%s: invokes '%s' %dx but binary is not on PATH" % (name, binary, count))

    return errors, warns, locations


def validate_store(store: Path, check_globals: bool = True, only_skill: Optional[str] = None,
                   ledger_counts_only: bool = False) -> int:
    errors: List[str] = []
    warns: List[str] = []

    if not store.is_dir():
        print("skills_doctor: store not found: %s" % store, file=sys.stderr)
        return EXIT_ERROR

    entries = sorted(
        p for p in store.iterdir()
        if p.is_dir() and not p.name.startswith((".", "_")) and p.name != "__pycache__"
    )
    if only_skill:
        entries = [p for p in entries if p.name == only_skill]
        if not entries:
            print("skills_doctor: skill '%s' not found in %s" % (only_skill, store), file=sys.stderr)
            return EXIT_ERROR
    if not entries:
        # Nothing was inspected, so nothing can be called healthy.
        errors.append("store has no skills: %s" % store)

    problems, notices, _ = inspect_skills(entries)
    errors.extend(problems)
    warns.extend(notices)

    scan_dirs = [store]
    if check_globals:
        try:
            tools = paths.global_tool_targets()
        except (ValueError, RuntimeError) as exc:
            tools = []
            errors.append(str(exc))
        for t, _ in tools:
            if t.is_symlink() and not t.exists():
                errors.append("broken symlink: %s" % t)
            elif t.is_dir():
                scan_dirs.append(t)

    store_real = os.path.realpath(str(store))
    for base in scan_dirs:
        for child in sorted(base.iterdir()):
            if only_skill and child.name != only_skill:
                continue
            if child.is_symlink() and not child.exists():
                # Only a link that belongs to this store is this store's failure. A broken
                # link somebody else left in a tool folder is reported, and nothing more.
                if base == store or skills_link._points_into(child, store_real):
                    errors.append("broken symlink: %s" % child)
                else:
                    warns.append("broken symlink not managed by this store: %s" % child)

    if check_globals and not only_skill and session_learning.ledger_started():
        # The proposal ledger belongs to this machine's installation, like the global links: a check
        # of one tree (--no-globals, as CI and the steward bot run it) leaves it out.
        try:
            problems = session_learning.verify_chain()[0]
        except OSError as exc:
            problems = ["the state cannot be read (%s)" % exc.__class__.__name__]
        if ledger_counts_only and problems:
            errors.append("ledger: %d issue(s). Run --verify-chain locally for details." % len(problems))
        else:
            errors.extend("ledger: %s" % problem for problem in problems)

    print("skills_doctor: %d skills (%d errors, %d warnings)" % (len(entries), len(errors), len(warns)))
    for e in errors:
        print("  [ERROR] %s" % e)
    for w in warns:
        print("  [WARN]  %s" % w)
    if not entries:
        # Nothing was checked: that is missing data (1), not a verdict on the skills (2).
        return EXIT_ERROR
    return EXIT_REFUSED if errors else EXIT_OK


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Skill-Forge skills and symlinks.")
    parser.add_argument("--store", help="Path to skills store")
    parser.add_argument("--no-globals", action="store_true",
                        help="Check only the store: skip global tool directories and the proposal ledger")
    parser.add_argument("--skill", help="Validate only one skill by name")
    parser.add_argument("--ledger-counts-only", action="store_true",
                        help="Report only the number of ledger problems when sharing diagnostics")
    args = parser.parse_args(argv)
    return validate_store(paths.store_dir(args.store), check_globals=not args.no_globals, only_skill=args.skill,
                          ledger_counts_only=args.ledger_counts_only)


if __name__ == "__main__":
    sys.exit(main())
