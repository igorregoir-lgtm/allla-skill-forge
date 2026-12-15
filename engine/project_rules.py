#!/usr/bin/env python3
"""Install or remove automatic skill review in one explicit project instruction file."""
from __future__ import annotations

import argparse
import hashlib
import re
import stat
import sys
from pathlib import Path
from typing import Tuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_io  # noqa: E402
from exitcodes import EXIT_ERROR, EXIT_OK, EXIT_REFUSED  # noqa: E402

SOURCE = Path(__file__).resolve().parent.parent / "rules" / "AGENTS.md"
MARKER = "<!-- skill-forge:"
BLOCK = re.compile(
    r"^<!-- skill-forge:begin (new|append|join) ([0-9a-f]{64}) -->\r?\n"
    r"(.*?)^<!-- skill-forge:end -->(?:\r?\n|\Z)", re.M | re.S,
)


def _checksum(origin: str, rules: str) -> str:
    # Git may convert line endings between installation and removal.
    return hashlib.sha256((origin + "\n" + rules.replace("\r\n", "\n")).encode()).hexdigest()


def _edit(text: str, exists: bool, remove: bool) -> Tuple[str, str]:
    rules = SOURCE.read_text(encoding="utf-8").rstrip("\n") + "\n"
    newline = "\r\n" if "\r\n" in text else "\n"
    heading = rules.splitlines()[0]
    if MARKER in text:
        match = BLOCK.search(text)
        if not match or text.count(MARKER) != 2:
            raise ValueError("incomplete or duplicate Skill-Forge markers")
        origin, checksum, installed = match.groups()
        before, after = text[:match.start()], text[match.end():]
        if checksum != _checksum(origin, installed) or heading in before + after:
            raise ValueError("edited or duplicate Skill-Forge rules, review them manually")
        if remove:
            # A joined file originally had no final newline. Keep a separator
            # if someone has since appended more instructions below the block.
            if origin == "join" and not after:
                before = before.removesuffix("\n").removesuffix("\r")
            return ("delete" if origin == "new" and not before and not after else "remove"), before + after
        if installed.replace("\r\n", "\n") == rules:
            return "already installed", text
        action = "update"
    else:
        if remove:
            return "no managed rules", text
        if rules.rstrip("\n") in text.replace("\r\n", "\n"):
            return "already present (manual copy)", text
        if heading in text:
            raise ValueError("different manual Skill-Forge rules present, review them first")
        origin = "append" if exists else "new"
        before, after = text, ""
        if text and not text.endswith("\n"):
            origin = "join"
            before += newline
        action = "install"

    block = f"<!-- skill-forge:begin {origin} {_checksum(origin, rules)} -->\n{rules}<!-- skill-forge:end -->\n"
    return action, before + block.replace("\n", newline) + after


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("file", type=Path, help="project instruction file, e.g. AGENTS.md or CLAUDE.md")
    args = parser.parse_args()
    path = args.file
    try:
        if path.suffix.lower() != ".md" or path.is_symlink():
            raise ValueError("expected a Markdown file, not a symlink")
        if not path.parent.is_dir():
            raise OSError("project directory does not exist")
        exists = path.exists()
        if exists and (not path.is_file() or path.samefile(SOURCE)):
            raise ValueError("expected a regular file distinct from the kit's rules")
        text = path.read_bytes().decode("utf-8") if exists else ""
        action, result = _edit(text, exists, args.remove)
        if not args.dry_run and result != text:
            if action == "delete":
                path.unlink()
            else:
                mode = stat.S_IMODE(path.stat().st_mode) if exists else None
                kit_io.atomic_write_text(path, result, newline="", mode=mode)
    except (OSError, UnicodeError) as exc:
        print(f"project_rules: {path}: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except ValueError as exc:
        print(f"project_rules: {path}: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    preview = "dry run: " if args.dry_run else ""
    print(f"project_rules: {preview}{action} — {path}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
