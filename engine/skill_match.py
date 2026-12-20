#!/usr/bin/env python3
"""Offline TF-IDF skill router with lightweight EN/PT bridge and word roots.

A score is the cosine between the prompt and the skill, from 0 to 1. Prompt words that no skill
uses are left out, so a long prompt is not penalised for its chatter."""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_io  # noqa: E402
import paths  # noqa: E402
import routing_rules  # noqa: E402

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]{1,}")
PART_SPLIT_RE = re.compile(r"[-_]+")

# A change in how text becomes tokens or weights makes a saved index wrong even when no skill
# changed: the index records this number and is rebuilt when it differs (RF-32).
INDEX_VERSION = 3
# Below MIN_SCORE a skill shares too little with the prompt to be named; the prompt hook names
# skills from SUGGEST_SCORE up. Both were chosen on the labelled prompts in
# tests/test_router_ranking.py, which fail when a change moves a prompt across them.
MIN_SCORE = 0.10
SUGGEST_SCORE = 0.20

# Function words carry no topic. Left in, "to" or "what" alone lifts an unrelated prompt over the floor.
STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "when", "use", "your",
    "into", "about", "para", "com", "que", "uma", "por", "dos", "das", "nos",
    "nas", "como", "mais", "sem", "ate", "sobre", "isso", "esta", "este",
    "to", "of", "on", "in", "is", "it", "or", "an", "be", "at", "by", "as", "if", "we", "my", "me",
    "so", "our", "are", "was", "you", "can", "not", "all", "any", "its", "has", "have", "will",
    "what", "which", "who", "how", "why", "where", "there", "then", "than", "them", "they", "their",
    "these", "those", "should", "would", "could", "please", "after", "before", "some", "each",
    "de", "da", "em", "na", "os", "um", "se", "ou", "ao", "eu", "ele", "ela", "seu", "sua", "pra",
    "pro", "mas", "foi", "ser", "tem", "nao", "sim", "ja", "aqui", "ali", "qual", "quais", "pelo", "pela",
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
    "rotear": ["match", "route", "router"],
}


# Words that share a root count as one, in English and Portuguese: "create", "creating" and
# "created" all become "creat", "auditar" becomes "audit". One suffix goes, the first in this list
# that leaves at least ROOT_MIN letters; a hyphenated name ("quick-diff") stays whole and its parts
# are reduced. A three-letter root is left alone on purpose: at ROOT_MIN 3, "creating" becomes
# "cre" while "create" stays "creat", so "criando" does not reach "criar" either.
ROOT_MIN = 4
SUFFIXES = (
    "amentos", "imentos", "amento", "imento", "mente", "acoes", "icoes", "acao", "icao",
    "ations", "ation", "ating", "ated", "ates", "ingly", "ings", "ing", "edly",
    "ando", "endo", "indo", "ados", "idos", "adas", "idas", "ado", "ido", "ada", "ida",
    "ed", "ar", "er", "ir", "oes", "aes", "ies", "es", "s", "a", "e", "o",
)


def root(token: str) -> str:
    if "-" in token or "_" in token or token.isdigit():
        return token
    for suffix in SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= ROOT_MIN:
            return token[: -len(suffix)]
    return token


def _bridge_by_root() -> Dict[str, List[str]]:
    """PT_EN_BRIDGE keyed by root, so "revisando" finds what "revisar" does."""
    out: Dict[str, List[str]] = {}
    for word, targets in PT_EN_BRIDGE.items():
        merged = out.setdefault(root(word), [])
        for target in targets:
            if root(target) not in merged:
                merged.append(root(target))
    return out


_BRIDGE_BY_ROOT = _bridge_by_root()


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def tokenize(text: str, expand_bridge: bool = False) -> List[str]:
    base: List[str] = []
    for tok in TOKEN_RE.findall(_norm(text)):
        if tok in STOPWORDS:
            continue
        base.append(root(tok))
        # "quick-diff" is also "quick" and "diff": a prompt that writes them apart must still match.
        parts = [part for part in PART_SPLIT_RE.split(tok) if len(part) >= 2 and part not in STOPWORDS]
        if parts != [tok]:
            base.extend(root(part) for part in parts)
    if not expand_bridge:
        return base
    out = list(base)
    for tok in base:
        out.extend(_BRIDGE_BY_ROOT.get(tok, ()))
    return out


def parse_frontmatter(skill_md: Path) -> Tuple[str, str]:
    header = kit_io.read_frontmatter(skill_md.read_text(encoding="utf-8-sig", errors="replace")) or {}
    return header.get("name") or skill_md.parent.name, header.get("description") or ""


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


def _idf(n_docs: int, doc_freq: float) -> float:
    return math.log(1.0 + (n_docs + 1.0) / (1.0 + float(doc_freq)))


def serialize_index(index: Dict[str, object]) -> str:
    return json.dumps(index, ensure_ascii=False, indent=2) + "\n"


def build_index(store: Path, strict: bool = True) -> Dict[str, object]:
    """Builds the index and saves it. With strict=False a failed save is tolerated."""
    idx = _index(store)
    try:
        kit_io.atomic_write_text(paths.match_index_path(), serialize_index(idx), newline="")
    except OSError:
        # The saved index is only a cache: a query still answers when it cannot be written.
        if strict:
            raise
    return idx


def _index(store: Path, *, replace_name="", document=None) -> Dict[str, object]:
    """Evaluate a proposed description against the real alternatives without publishing a cache."""
    docs: List[Dict[str, object]] = []
    df: Counter = Counter()
    if store.is_dir():
        entries = set(store.iterdir())
        if replace_name:
            entries.add(store / replace_name)
        for entry in sorted(entries):
            if entry.name.startswith((".", "_")) or entry.name == "__pycache__":
                continue
            sm = entry / "SKILL.md"
            if entry.name == replace_name:
                if document is None:
                    continue
                header = kit_io.read_frontmatter(document.decode("utf-8-sig")) or {}
                name, desc = header.get("name") or entry.name, header.get("description") or ""
            elif entry.is_dir() and sm.is_file():
                name, desc = parse_frontmatter(sm)
            else:
                continue
            tf = Counter(tokenize(name + " " + desc, expand_bridge=False))
            for k in tf:
                df[k] += 1
            docs.append({
                "name": name,
                "dir": entry.name,
                "path": str(sm),
                "description": desc,
                "tf": dict(tf),
            })
    n_docs = max(1, len(docs))
    for doc in docs:
        weights = [count * _idf(n_docs, df[tok]) for tok, count in doc["tf"].items()]  # type: ignore[union-attr]
        doc["norm"] = math.sqrt(sum(w * w for w in weights)) or 1.0
    idx: Dict[str, object] = {
        "version": INDEX_VERSION,
        "store": str(store),
        "fingerprint": _store_fingerprint(store),
        "total": len(docs),
        "df": dict(df),
        "docs": docs,
    }
    return idx


def load_index(store: Path) -> Dict[str, object]:
    idx_path = paths.match_index_path()
    current_fp = _store_fingerprint(store)
    if idx_path.is_file():
        try:
            data = json.loads(idx_path.read_text(encoding="utf-8"))
            if (
                isinstance(data, dict)
                and data.get("version") == INDEX_VERSION
                and data.get("store") == str(store)
                and data.get("fingerprint") == current_fp
                and isinstance(data.get("docs"), list)
            ):
                return data
        except (OSError, ValueError):
            pass
    return build_index(store, strict=False)


def _engine_request(query: str) -> bool:
    """A version gap in the installed kit is a debugging task, even in Portuguese."""
    text = _norm(query)
    return bool(
        re.search(r"\bskill[- ]?forge\b", text)
        and re.search(r"\b(?:vers(?:ao|oes)|versions?|release\w*|motor|engine|v?\d+\.\d+|upgrade\w*"
                      r"|atualiz\w*|update\w*|instal\w*|diverg\w*)\b", text)
        and re.search(r"\b(?:verifi\w*|confer\w*|confir\w*|compar\w*|chec\w*|check\w*|verify|fix\w*"
                      r"|corrij\w*|corrig\w*|atualiz\w*|update\w*|upgrade\w*|complet\w*|implement\w*)\b", text)
        and not re.search(r"\b(?:crie|criar?|create|write|edit\w*|melhor\w*|improve\w*|atualiz\w*|update)"
                          r"\s+(?:(?:a|a new|an|the|uma|uma nova|nova|minha|existing)\s+)?skills?\b(?![- ]?forge)"
                          r"|\b(?:readme|changelog|documentacao|documentation)\b", text)
    )


def installed_rules(store: Path):
    """Read separately from the TF-IDF cache so a rule takes effect immediately."""
    from functional_tests import _read
    try:
        return routing_rules.parse(_read(store / "skill-match" / "routing.json"))
    except FileNotFoundError:
        return []


def query_index(query: str, store: Path, top: int = 5) -> List[Dict[str, object]]:
    store = store.resolve()
    return rank(query, load_index(store), top, rules=installed_rules(store))


def suggestions(hits):
    """The same candidates can reach the agent during a task and in a proposal check."""
    from task_reviews import SAFE_SKILL_NAME_RE

    return [
        str(h["name"]) for h in hits[:3]
        if h.get("described") and (h.get("intent") or float(h["score"]) >= SUGGEST_SCORE)
        and SAFE_SKILL_NAME_RE.fullmatch(str(h["name"]))
    ]


def rank(query: str, idx: dict, top: int, *, rules=()) -> List[Dict[str, object]]:
    docs = idx.get("docs", [])
    n_docs = max(1, int(idx.get("total", len(docs))))
    df = idx.get("df", {})
    q_toks = tokenize(query, expand_bridge=True)
    intent = routing_rules.pick(query, rules) if rules else ""
    source = "approved-rule" if intent else "engine-maintenance"
    if not q_toks and not intent:
        return []
    # Only words some skill uses take part: the rest of a prompt says nothing about any skill.
    q_weights = {
        tok: math.log(1.0 + qcnt) * _idf(n_docs, df[tok]) for tok, qcnt in Counter(q_toks).items() if df.get(tok)
    }
    q_norm = math.sqrt(sum(w * w for w in q_weights.values()))
    if not intent and _engine_request(query):
        available = {d["name"] for d in docs if str(d.get("description") or "").strip()}
        intent = next((name for name in ("allla-defeitos-loop", "systematic-debugging") if name in available), None)
        if not intent:
            return []
    if not q_norm and not intent:
        return []
    scored: List[Tuple[bool, float, Dict[str, object]]] = []
    for doc in docs:
        if intent and (doc["name"] != intent or not str(doc.get("description") or "").strip()):
            continue
        tf = doc.get("tf", {})
        dot = sum(w * float(tf[tok]) * _idf(n_docs, df[tok]) for tok, w in q_weights.items() if tok in tf)
        score = dot / (q_norm * float(doc.get("norm") or 1.0)) if q_norm else 0.0
        if intent:
            scored.append((True, score, doc))
        elif score >= MIN_SCORE and score > 0.0:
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
        if doc["name"] == intent:
            out[-1]["intent"] = source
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

    try:
        hits = query_index(q, st, top=args.top)
    except (ValueError, OSError, RecursionError) as exc:
        print("skill_match: check the store and skill-match/routing.json (%s)" % type(exc).__name__, file=sys.stderr)
        return 1
    if args.as_json:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0
    if not hits:
        if _engine_request(q):
            print("Engine maintenance. Compare the release with the installed kit and reproduce the difference in a copy.")
            return 0
        print("no skill matched above the floor (%.2f)" % MIN_SCORE)
        return 0
    for h in hits:
        shown = str(h["description"])[:90] if h["described"] else "(no description: run skills_doctor)"
        if h.get("intent"):
            shown = "[" + str(h["intent"]).replace("-", " ") + "] " + shown
        print("  %.3f  %-28s  %s" % (h["score"], h["name"], shown))
    return 0


if __name__ == "__main__":
    sys.exit(main())
