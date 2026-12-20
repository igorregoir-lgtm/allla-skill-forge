"""Bounded literal routing rules. No file access or expressions supplied by a rule."""
from __future__ import annotations

import re
import unicodedata

import ledger

MAX_BYTES = 65536


def _fold(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _terms(items, low, high):
    if not isinstance(items, list) or not low <= len(items) <= high:
        raise ValueError("invalid routing term count")
    terms = set()
    for item in items:
        term = _fold(item) if isinstance(item, str) and 2 <= len(item) <= 64 else ""
        if not 2 <= len(term) <= 64 or not re.fullmatch(r"[a-z0-9]+(?:[ -][a-z0-9]+)*", term):
            raise ValueError("expected literal words separated by spaces or hyphens")
        terms.add(term.replace("-", " "))
    if len(terms) != len(items):
        raise ValueError("duplicate routing term")
    return frozenset(terms)


def parse(raw: bytes | None) -> list:
    """Return the original rules after validating the entire document."""
    if raw is None:
        return []
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError("expected up to 64 KiB of routing rules")
    try:
        data = ledger.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid routing JSON or duplicate key") from exc
    if (not isinstance(data, dict) or set(data) != {"version", "rules"}
            or type(data["version"]) is not int or data["version"] != 1):
        raise ValueError("expected routing rules version 1")
    rules = data["rules"]
    if not isinstance(rules, list) or not 1 <= len(rules) <= 32:
        raise ValueError("expected 1 to 32 routing rules")
    seen = set()
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"target", "groups", "exclude"}:
            raise ValueError("expected target, groups and exclude")
        target, groups = rule["target"], rule["groups"]
        if not isinstance(target, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", target):
            raise ValueError("invalid routing target")
        if not isinstance(groups, list) or not 2 <= len(groups) <= 8:
            raise ValueError("expected 2 to 8 routing groups")
        required = frozenset(_terms(group, 1, 16) for group in groups)
        key = (target, required, _terms(rule["exclude"], 0, 24))
        if len(required) != len(groups) or key in seen:
            raise ValueError("duplicate routing group or rule")
        seen.add(key)
    return rules


def pick(query: str, rules: list) -> str:
    """Match one whole phrase per group. Any excluded phrase vetoes its rule."""
    text = " " + re.sub(r"[^a-z0-9]+", " ", _fold(query)) + " "

    def contains(terms):
        return any(" " + _fold(t).replace("-", " ") + " " in text for t in terms)

    targets = {rule["target"] for rule in rules
               if all(contains(group) for group in rule["groups"]) and not contains(rule["exclude"])}
    if len(targets) > 1:
        raise ValueError("conflicting routing targets")
    return next(iter(targets), "")
