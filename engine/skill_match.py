#!/usr/bin/env python3
"""Offline TF-IDF skill router with lightweight EN/PT bridge."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402

# [ \t] and not \s: \s also matches line breaks, and then a file of blank lines is retried from
# every position. The steward bot reads files written by strangers, so that is a way to stall it.
FM_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]{1,}")

STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "when", "use", "your",
    "into", "about", "para", "com", "que", "uma", "por", "dos", "das", "nos",
    "nas", "como", "mais", "sem", "ate", "sobre", "isso", "esta", "este",
})

PT_EN_BRIDGE = {
    "revisar": ["review", "audit"],
    "auditar": ["audit", "stocktake", "check"],
    "criar": ["create", "author", "build"],
    "melhorar": ["improve", "refine", "upgrade"],
    "encerrar": ["end", "close", "wrap", "session"],
    "sessao": ["session", "end", "evidence"],
    "proposta": ["proposal", "propose", "learn"],
    "inventario": ["stocktake", "inventory", "audit"],
    "aposentar": ["retire", "remove", "deprecate"],
    "fundir": ["merge", "consolidate"],
    "teste": ["test", "tdd", "verify"],
    "erro": ["error", "debug", "fix"],
    "skill": ["skill", "skills"],
    "skills": ["skill", "skills"],
    "rotear": ["match", "route", "router"],
}


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def tokenize(text: str, expand_bridge: bool = False) -> List[str]:
    base = [t for t in TOKEN_RE.findall(_norm(text)) if t not in STOPWORDS]
    if not expand_bridge:
        return base
    out = list(base)
    for tok in base:
        if tok in PT_EN_BRIDGE:
            out.extend(PT_EN_BRIDGE[tok])
    return out


def parse_frontmatter(skill_md: Path) -> Tuple[str, str]:
    raw = skill_md.read_text(encoding="utf-8-sig", errors="replace")
    m = FM_RE.match(raw)
    if not m:
        return skill_md.parent.name, ""
    block = m.group(1)
    nm = re.search(r"^name:[ \t]*(.+)$", block, re.M)
    name = nm.group(1).strip().strip("\"'") if nm else skill_md.parent.name
    dm = re.search(r"^description:(.*?)(?=^[a-zA-Z0-9_-]+:|\Z)", block, re.S | re.M)
    desc = ""
    if dm:
        cleaned = []
        for ln in dm.group(1).splitlines():
            s = ln.strip()
            if not s or s.startswith("#") or s in (">", ">-", "|", "|-", ">+", "|+"):
                continue
            cleaned.append(s)
        desc = " ".join(cleaned).strip().strip("\"'")
    return name, desc


def _store_fingerprint(store: Path) -> List[List[object]]:
    fp: List[List[object]] = []
    if not store.is_dir():
        return fp
    for entry in sorted(store.iterdir()):
        if not entry.is_dir() or entry.name.startswith((".", "_")) or entry.name == "__pycache__":
            continue
        sm = entry / "SKILL.md"
        if not sm.is_file():
            continue
        st = sm.stat()
        fp.append([entry.name, st.st_mtime_ns, st.st_size])
    return fp


def _atomic_write(idx_path: Path, payload: Dict[str, object]) -> None:
    idx_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(idx_path.parent), prefix=".tmp-idx-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp_name, idx_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def build_index(store: Path, strict: bool = True) -> Dict[str, object]:
    """Builds the index and saves it. With strict=False a failed save is tolerated."""
    docs: List[Dict[str, object]] = []
    df: Counter = Counter()
    if store.is_dir():
        for entry in sorted(store.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "_")) or entry.name == "__pycache__":
                continue
            sm = entry / "SKILL.md"
            if not sm.is_file():
                continue
            name, desc = parse_frontmatter(sm)
            toks = tokenize(name.replace("-", " ") + " " + name + " " + desc, expand_bridge=False)
            tf = Counter(toks)
            for k in tf:
                df[k] += 1
            docs.append({
                "name": name,
                "dir": entry.name,
                "path": str(sm),
                "description": desc,
                "tf": dict(tf),
                "len": max(1, len(toks)),
            })
    idx: Dict[str, object] = {
        "store": str(store),
        "fingerprint": _store_fingerprint(store),
        "total": len(docs),
        "df": dict(df),
        "docs": docs,
    }
    try:
        _atomic_write(paths.match_index_path(), idx)
    except OSError:
        # The saved index is only a cache: a query still answers when it cannot be written.
        if strict:
            raise
    return idx


def load_index(store: Path) -> Dict[str, object]:
    idx_path = paths.match_index_path()
    current_fp = _store_fingerprint(store)
    if idx_path.is_file():
        try:
            data = json.loads(idx_path.read_text(encoding="utf-8"))
            if (
                isinstance(data, dict)
                and data.get("store") == str(store)
                and data.get("fingerprint") == current_fp
                and isinstance(data.get("docs"), list)
            ):
                return data
        except (OSError, ValueError):
            pass
    return build_index(store, strict=False)


def query_index(query: str, store: Path, top: int = 5) -> List[Dict[str, object]]:
    idx = load_index(store)
    docs = idx.get("docs", [])
    n_docs = max(1, int(idx.get("total", len(docs))))
    df = idx.get("df", {})
    q_toks = tokenize(query, expand_bridge=True)
    if not q_toks:
        return []
    q_tf = Counter(q_toks)
    scored: List[Tuple[bool, float, Dict[str, object]]] = []
    for doc in docs:
        tf = doc.get("tf", {})
        doc_len = float(doc.get("len", 1))
        score = 0.0
        for tok, qcnt in q_tf.items():
            if tok in tf:
                idf = math.log(1.0 + (n_docs + 1.0) / (1.0 + float(df.get(tok, 0))))
                score += (float(tf[tok]) / math.sqrt(doc_len)) * idf * math.log(1.0 + qcnt)
        if score > 0.0:
            described = bool(str(doc.get("description") or "").strip())
            scored.append((described, score, doc))
    # A skill with no description is short, so its name alone would score high. Missing
    # data must not win: described skills always rank first, the rest follow, flagged.
    scored.sort(key=lambda item: (not item[0], -item[1], str(item[2].get("name", ""))))
    out = []
    for described, sc, doc in scored[:top]:
        out.append({
            "name": doc["name"],
            "score": round(sc, 4),
            "path": doc["path"],
            "description": doc.get("description", ""),
            "described": described,
        })
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Offline TF-IDF skill router for Skill-Forge Kit.")
    parser.add_argument("query", nargs="*", help="Task description or prompt")
    parser.add_argument("--store", help="Path to canonical skills directory")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild the local TF-IDF index")
    parser.add_argument("--top", type=int, default=5, help="Max results to return")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    args = parser.parse_args(argv)
    if args.top < 1:
        parser.error("--top must be 1 or more")

    st = paths.store_dir(args.store)
    if not st.is_dir():
        print("skill_match: store not found: %s" % st, file=sys.stderr)
        return 1
    if args.rebuild:
        try:
            idx = build_index(st)
        except OSError as exc:
            print("skill_match: could not save the index (%s)" % exc.__class__.__name__, file=sys.stderr)
            return 1
        print("index rebuilt: %d skills (%s)" % (idx["total"], st))
        return 0

    q = " ".join(args.query).strip()
    if not q:
        parser.print_help()
        return 2

    hits = query_index(q, st, top=args.top)
    if args.as_json:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0
    if not hits:
        print("no skill matched above threshold")
        return 0
    for h in hits:
        shown = str(h["description"])[:90] if h["described"] else "(no description: run skills_doctor)"
        print("  %.3f  %-28s  %s" % (h["score"], h["name"], shown))
    return 0


if __name__ == "__main__":
    sys.exit(main())
