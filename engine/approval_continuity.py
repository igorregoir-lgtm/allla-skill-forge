"""Carry the exact, reviewed body edits across identified installations.

The proposal already contains the proposed document. Retain only fingerprints of
the old lines. Reconciliation can copy unchanged lines from the current file and
changed lines from the reviewed file. It never generates instructions.
"""
from __future__ import annotations

import difflib
import hashlib
import re
import stat

import kit_io
import ledger


def digest(data):
    return hashlib.sha256(data).hexdigest()


def workspace(folder):
    """Bind supporting files and modes without including their contents in a plan."""
    inventory = []
    pending = [folder]
    while pending:
        path = pending.pop()
        info = path.lstat()
        mode = info.st_mode
        rel = path.relative_to(folder).as_posix()
        if getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("unsafe link in skill")
        if stat.S_ISDIR(mode):
            pending.extend(sorted(path.iterdir()))
            inventory.append((rel, mode))
        elif stat.S_ISREG(mode) and info.st_nlink == 1:
            checksum = None
            if rel != "SKILL.md":
                h = hashlib.sha256()
                with path.open("rb") as source:
                    for block in iter(lambda: source.read(65536), b""):
                        h.update(block)
                checksum = h.hexdigest()
            inventory.append((rel, mode, checksum))
        else:
            raise ValueError("unsafe link or file type in skill")
    return digest(ledger.canon(inventory))


def _lines(document):
    return [digest(line) for line in document.splitlines(keepends=True)]


def _edits(base, other):
    return [(i, j, x, y) for tag, i, j, x, y in
            difflib.SequenceMatcher(None, base, other, autojunk=False).get_opcodes()
            if tag != "equal"]


def freeze(folder, plan, original):
    if original is None or set(plan["files"]) != {"SKILL.md"}:
        return
    binding = {"workspace": workspace(folder)}
    plan["continuity"] = binding
    if plan["mode"] == "append":
        if retained(plan, original):
            binding["already_present"] = True
        return
    new = plan["files"]["SKILL.md"].encode()
    header = kit_io.FM_RE.match(original.decode("utf-8"))
    if not header or not new.startswith(header.group().encode()) or new.startswith(original):
        return  # A whole-file replacement is still pinned to its original document.
    base, amended = _lines(original), _lines(new)
    if max(len(base), len(amended)) > 500:
        return
    boundary = len(header.group().splitlines())
    old_lines, new_lines = original.splitlines(), new.splitlines()
    edits = _edits(base, amended)
    for i, j, x, y in edits:
        # Do not transplant removals, headings, repeated anchors or pure replacements
        # of the entire body. Ambiguous edits can only land on their exact original.
        if (i < boundary or x == y or (i == boundary and j == len(base))
                or any(re.match(rb"\s*#{1,6}\s", line) for line in old_lines[i:j] + new_lines[x:y])):
            return
        anchor = base[i:j] or base[i-1:i+1]
        if sum(base[k:k+len(anchor)] == anchor for k in range(len(base))) != 1:
            return
    if edits:
        binding["lines"] = base


def scoped(plan):
    return bool(plan.get("continuity", {}).get("lines"))


def _overlap(i, j, a, b):
    # Inserting a line between two edits is independent. Two insertions in
    # the same gap are not. A shared replacement needs an exact match.
    return (i == j == a == b or max(i, a) < min(j, b)
            or (i == j and a < i < b) or (a == b and i < a < j))


def _line_edits(base, other):
    """Split adjacent replacements only when every old line has a unique position."""
    for i, j, x, y in _edits(base, other):
        if j - i == y - x > 1 and all(base.count(line) == 1 for line in base[i:j]):
            for offset in range(j - i):
                yield i + offset, i + offset + 1, x + offset, x + offset + 1
        else:
            yield i, j, x, y


def combine(plan, current):
    base = plan["continuity"]["lines"]
    proposed = plan["files"]["SKILL.md"].encode()
    left, right = _lines(current), _lines(proposed)
    raw = current.splitlines(keepends=True)
    amended = proposed.splitlines(keepends=True)
    return b"".join(_merge(base, left, right, raw, amended))


def _merge(base, left, right, result, source):
    """Use the same coordinates for normal application and fingerprint-only recovery."""
    if len(left) > 500:
        raise ValueError("target changed since proposal")
    changes = list(_line_edits(base, left))
    for i, j, x, y in reversed(list(_line_edits(base, right))):
        if any((i, j) == (a, b) and left[k:l] == right[x:y] for a, b, k, l in changes):
            continue
        if any(_overlap(i, j, a, b) for a, b, _, _ in changes):
            raise ValueError("overlapping approved changes. Resolve the conflicting instruction")
        start = i + sum((l-k)-(b-a) for a, b, k, l in changes if b <= i)
        end = start + j - i
        if left[start:end] != base[i:j]:
            raise ValueError("target changed since proposal")
        result[start:end] = source[x:y]
    return result


def installed_lines(document):
    lines = _lines(document)
    return lines if len(lines) <= 500 else None


def _context_lines(document):
    """Keep examples and comments in their reviewed context, including blank lines."""
    context = None
    for line in document.splitlines(keepends=True):
        yield context, line
        stripped = line.strip()
        if context and context != b"<!--":
            if stripped.startswith(context) and not stripped.strip(context[:1]):
                context = None
            continue
        opening = re.match(rb"(`{3,}|~{3,})", stripped)
        if not context and opening:
            context = opening[1]
            continue
        for marker in re.finditer(rb"<!--|-->", line):
            context = b"<!--" if marker[0] == b"<!--" else None


def _section_lines(document):
    """Disambiguate a repeated line by the heading under which it was reviewed."""
    occurrences = {}
    section = None
    for context, line in _context_lines(document):
        if not context and re.match(rb"\s*#{1,6}\s", line):
            occurrences[line] = occurrences.get(line, 0) + 1
            section = (line, occurrences[line])
        yield section, context, line


def _same_change(plan, other):
    if other["mode"] != plan["mode"]:
        return False
    if plan["mode"] == "append":
        return other["files"]["SKILL.md"].replace("\r\n", "\n") == plan["files"]["SKILL.md"].replace("\r\n", "\n")
    return other["base"] == plan["base"] and other["files"] == plan["files"]


def same_edit(plan, prior, integrated):
    """Find a complete reviewed edit on this path, never an excerpt from a larger block."""
    links = set(integrated)
    return any(item["slug"] in links and _same_change(plan, item["change"]) for item in prior)


def retained(plan, document):
    """Check the actual edited text without pinning unrelated lines forever."""
    if plan["mode"] == "append":
        text = plan["files"]["SKILL.md"].encode().replace(b"\r\n", b"\n")
        body = document.replace(b"\r\n", b"\n")
        if b"\n\n" + text + b"\n\n" not in b"\n\n" + body + b"\n\n":
            return False
        block = list(_context_lines(text + b"\n"))
        lines = list(_context_lines(body.rstrip(b"\n") + b"\n"))
        size = len(block)
        return any((start == 0 or lines[start-1][1] == b"\n")
                   and (start+size == len(lines) or lines[start+size][1] == b"\n")
                   and lines[start:start+size] == block for start in range(len(lines)-size+1))
    base = plan["continuity"]["lines"]
    proposed = plan["files"]["SKILL.md"].encode()
    # Align the reviewed document with the candidate. Each approved interval must
    # survive in its own matching block, even when adjacent lines were replaced.
    blocks = difflib.SequenceMatcher(None, list(_section_lines(proposed)),
                                     list(_section_lines(document)), autojunk=False).get_matching_blocks()
    return all(any(start <= x and y <= start + length for start, _, length in blocks)
               for _, _, x, y in _edits(base, _lines(proposed)))


class Lineage:
    """Paths indexed by installed digest, assembled in application order."""
    def __init__(self, original):
        self.paths = {original: []}
        self.prior = []
        self.valid = True
        self.latest = None

    def __iter__(self):
        # Interrupted applications may have installed on the last verified
        # version. An older point would silently discard later approvals.
        if self.latest in self:
            yield self.latest

    def __contains__(self, key):
        return self.valid and key == self.latest and key in self.paths

    def found_combination(self, plan, document):
        """Check the whole combined document, even when the old bytes are gone."""
        if (not scoped(plan) or not document or self.latest not in self
                or not self.paths[self.latest] or digest(document) == self.latest):
            return False
        last = self.paths[self.latest][-1]
        record = next(item for item in self.prior if item["slug"] == last)
        previous = record["application"].get("installed_lines")
        if not previous:
            return False
        changes = _lines(plan["files"]["SKILL.md"].encode())
        expected = _merge(plan["continuity"]["lines"], previous, changes, list(previous), changes)
        return expected != previous and _lines(document) == expected

    def earlier_append(self, plan, current):
        """Walk verified installations backwards when the append predates this proposal."""
        links = []
        for item in reversed(self.prior):
            receipt, change = item["application"], item["change"]
            if receipt.get("installed_sha256") != current:
                break
            if receipt.get("resolution") == "already_satisfied":
                continue
            if (receipt.get("files", {}).get("SKILL.md") != current
                    or (change["mode"] != "append" and not scoped(change))
                    or change.get("continuity", {}).get("workspace") != plan["continuity"]["workspace"]):
                break
            links.append(item["slug"])
            if _same_change(plan, change):
                return list(reversed(links))
            current = receipt.get("based_on") or receipt.get("appended_onto") or change["base"]["SKILL.md"]
        return []

    def add(self, proposal):
        result = proposal["application"]
        before = result.get("based_on") or result.get("appended_onto") or proposal["change"]["base"]["SKILL.md"]
        after = result.get("files", {}).get("SKILL.md")
        if not after or result.get("resolution") == "already_satisfied":
            return
        if before in self.paths and result.get("installed_sha256") == after:
            self.paths[after] = self.paths[before] + [proposal["slug"]]
