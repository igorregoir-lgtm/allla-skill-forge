"""Read bounded local project hints. All hints are untrusted data for the proposing agent only."""
from __future__ import annotations

import hashlib
import os
import re
import sys
from collections import deque
from itertools import islice
from pathlib import Path
from typing import Optional

import ledger

MAX_GRAPH_BYTES = 16 * 1024 * 1024
MAX_ENTRIES = 5000
MAX_HINTS = 512
GRAPH_PATHS = ("graphify-out/graph.json", "Knowledge/outputs/graphify/graph.json", "graph.json")
MARKERS = (".git", "pyproject.toml", "package.json", "Cargo.toml", "go.mod", "pom.xml")
PROTECTED = {"institutional", "institucional allla", "confidencial", "_excluido", "_excluído"}
SKIP = {"node_modules", "vendor", "dist", "build", "target", "out", "coverage", "__pycache__",
        "venv", "env", "bin", "obj", "generated", "raw", "data", "secrets", "graphify-out"}
CODE = set(".py .ts .tsx .js .jsx .mjs .java .kt .go .rs .rb .cpp .c .cs .php .swift .sql .scala "
           ".vue .svelte .dart .sh .ps1 .proto .feature .ex .r .graphql".split())
SENSITIVE = re.compile(r"@|://|[=<>]|[A-Za-z0-9]{32,}|\d{9}|(?:password|passwd|secret|api[_ -]?key|"
                       r"access[_ -]?token|private[_ -]?key|bearer |credentials?)", re.I)
GENERIC = {"index", "main", "module", "file", "node", "unknown", "readme", "test", "tests", "src", "n/a"}
Hint = tuple[str, str, str]


def _blocked(part: str) -> bool:
    return part.startswith(".") or part.casefold() in PROTECTED or part.casefold() in SKIP


def _safe_path(path: Path) -> bool:
    """Reject links at any level, including links to an otherwise approved file."""
    if any(p.casefold() in PROTECTED for p in path.parts):
        return False
    for parent in reversed((path, *path.parents)):
        if sys.platform == "darwin" and str(parent) in ("/tmp", "/var"):
            continue  # standard macOS aliases
        if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)():
            return False
    return True


def _repository_marker(root: Path) -> bool:
    return any(_safe_path(root / marker) and (root / marker).exists() for marker in MARKERS)


def _in_scope(path: Path) -> bool:
    """Apply the same privacy boundaries to explicit paths and project discovery."""
    if any(p.casefold() in {"node_modules", "vendor", "secrets", "credentials", "raw"} for p in path.parts):
        return False
    worktrees = Path.home() / ".codex" / "worktrees"
    in_worktree = worktrees in path.parents
    parts = path.relative_to(worktrees).parts if in_worktree else path.parts
    if any(p.startswith(".") for p in parts) or not _safe_path(path):
        return False
    if in_worktree:
        return any(_repository_marker(root) for root in (path, *path.parents) if worktrees in root.parents)
    return True


def _graph_input(path: Path) -> bool:
    return path.suffix.lower() == ".json" and not SENSITIVE.search(path.name) and _in_scope(path)


def _current_project() -> Optional[Path]:
    here = Path.cwd()
    for root in (here, *here.parents):
        if root == Path.home() or root == root.parent or not _in_scope(root):
            break
        if _repository_marker(root) or any(_graph_input(root / rel) and (root / rel).is_file()
                                           for rel in GRAPH_PATHS):
            return root
    return None


def _label(value: object) -> str:
    if not isinstance(value, str) or not 2 <= len(value) <= 140 or not value.isprintable():
        return ""
    value = value.strip()
    if (not any(c.isalpha() for c in value) or SENSITIVE.search(value)
            or value.casefold().split(".")[0] in GENERIC or value.startswith(("/", "\\"))
            or any(_blocked(p) for p in re.split(r"[/\\]", value))):
        return ""
    return value


def _graph_hints(path: Path) -> list[str]:
    if not path.is_file() or path.stat().st_size > MAX_GRAPH_BYTES:
        return []
    with path.open("rb") as stream:
        content = stream.read(MAX_GRAPH_BYTES + 1)
    if len(content) > MAX_GRAPH_BYTES:
        return []
    graph = ledger.loads(content.decode("utf-8-sig"))
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        return []
    labels = {}
    for i, node in enumerate(graph["nodes"]):
        if not isinstance(node, dict):
            continue
        if any(_blocked(p) or SENSITIVE.search(p) for field in ("source_file", "file", "path")
               for p in re.split(r"[/\\]", str(node.get(field, "")))):
            continue
        key = node.get("id", i)
        label = _label(node.get("label") or node.get("name") or node.get("title"))
        if label and type(key) in (int, str):
            labels[key] = label
    hints = []
    links = graph.get("links") or graph.get("edges")
    if isinstance(links, list):
        for link in links:
            if not isinstance(link, dict):
                continue
            a, b = link.get("source"), link.get("target")
            if type(a) not in (int, str) or type(b) not in (int, str) or a not in labels or b not in labels:
                continue
            relation = _label(link.get("relation") or link.get("type") or link.get("label")) or "linked to"
            hints.append(f"{labels[a]} — {relation} → {labels[b]}")
            if len(hints) >= MAX_HINTS // 2:
                break
    return list(dict.fromkeys([*hints, *labels.values()]))[:MAX_HINTS]


def _repository_hints(root: Path, warnings: list[str]) -> list[str]:
    """Use the root README title and relative module/test names. Never open source files."""
    queue = deque([root])
    hints = []
    budget = MAX_ENTRIES
    while queue and budget > 0 and len(hints) < MAX_HINTS:
        directory = queue.popleft()
        try:
            with os.scandir(directory) as scan:
                entries = sorted(islice(scan, budget), key=lambda item: item.name)
            budget -= len(entries)
            for entry in entries:
                if _blocked(entry.name) or SENSITIVE.search(entry.name) or entry.is_symlink():
                    continue
                child = Path(entry.path)
                if getattr(child, "is_junction", lambda: False)():
                    continue
                relative = child.relative_to(root)
                if entry.is_dir(follow_symlinks=False):
                    if len(relative.parts) < 7:
                        queue.append(child)
                elif entry.is_file(follow_symlinks=False):
                    if directory == root and entry.name.lower() == "readme.md":
                        with child.open("rb") as stream:
                            first = stream.read(4096).decode("utf-8-sig", errors="replace")
                        title = re.search(r"^# +(.+)$", first, re.M)
                        if title and _label(title[1].strip()):
                            hints.insert(0, "# " + title[1].strip())
                    elif child.suffix.lower() in CODE and _label(relative.as_posix()):
                        hints.append(relative.as_posix())
                if len(hints) == MAX_HINTS:
                    break
        except OSError:
            warnings.append("Part of the repository could not be read.")
    if not budget or len(hints) == MAX_HINTS:
        warnings.append("Repository hints were limited to a sample.")
    return hints


def inspect_projects(repositories: list[str], graphs: list[str]) -> tuple[list[Hint], list[str]]:
    """Prefer a project graph, or inspect both kinds when supplied explicitly."""
    rows: dict[str, Hint] = {}
    warnings: list[str] = []

    def add(source: str, path: Path, hints: list[str]) -> None:
        for hint in hints:
            key = hashlib.sha256(os.fsencode(path) + b"\0" + hint.encode()).hexdigest()
            rows[key] = (source, key, hint)

    def graph(path: Path, explicit: bool) -> bool:
        try:
            if _graph_input(path):
                if not explicit and not path.exists():
                    return False
                hints = _graph_hints(path)
                if hints:
                    add("graph", path, hints)
                    return True
        except (OSError, ValueError, RecursionError):
            pass
        warnings.append("A project graph was unavailable, invalid, too large or lacked usable labels.")
        return False

    roots = [Path(os.path.abspath(os.path.expanduser(name))) for name in dict.fromkeys(repositories) if name]
    for name in dict.fromkeys(graphs):
        path = Path(os.path.abspath(os.path.expanduser(name)))
        if graph(path, True) or repositories:
            continue
        # A supplied graph may belong to a different project than the current directory.
        try:
            if _graph_input(path):
                for rel in GRAPH_PATHS:
                    if path.match(rel):
                        root = path.parents[len(Path(rel).parts) - 1]
                        if _repository_marker(root):
                            roots.append(root)
                        break
        except OSError:
            continue
    if not repositories and not graphs:
        try:
            current = _current_project()
            if current:
                roots.append(current)
        except OSError:
            warnings.append("The current project could not be located.")
    for root in dict.fromkeys(roots):
        try:
            if (root == root.parent or root == Path.home() or _blocked(root.name)
                    or not _in_scope(root) or not root.is_dir()):
                warnings.append("A repository was unavailable or outside the project scope.")
                continue
            if not graphs and any(graph(root / rel, False) for rel in GRAPH_PATHS):
                continue
            if not repositories and not _repository_marker(root):
                # A graph alone may supply labels but never authorizes a directory scan.
                continue
            add("repository", root, _repository_hints(root, warnings))
        except OSError:
            warnings.append("A project could not be inspected.")
    return list(rows.values()), list(dict.fromkeys(warnings))
