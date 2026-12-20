"""Literal routing rules in memory, independent of any installed skill store."""
import json
import sys
import unittest

from kit_env import KIT_ROOT

sys.path.insert(0, str(KIT_ROOT / "engine"))
import routing_rules as rules

RULE = {"target": "invoices", "groups": [["count"], ["arrivals", "sales"]], "exclude": ["ignore"]}


def encode(*items):
    return json.dumps({"version": 1, "rules": list(items)}).encode()


class RoutingRules(unittest.TestCase):
    def test_literal_groups_and_exclusion(self):
        self.assertEqual(rules.parse(None), [])
        self.assertEqual(rules.pick("count sales", []), "")
        chosen = rules.parse(encode(RULE))
        self.assertEqual(chosen, [RULE])
        for text in ("Count SALES!", "arrivals to count"):
            self.assertEqual(rules.pick(text, chosen), "invoices")
        for text in ("count", "sales", "discount sales", "count salesmen", "ignore count arrivals"):
            self.assertEqual(rules.pick(text, chosen), "")

    def test_phrases_match_accents_word_boundaries_and_hyphens(self):
        rule = dict(RULE, groups=[["versão"], ["local-store"]], exclude=["não aplicar"])
        chosen = rules.parse(encode(rule))
        self.assertEqual(rules.pick("VERSAO no local store", chosen), "invoices")
        self.assertEqual(rules.pick("versa\u0303o: local-store", chosen), "invoices")
        self.assertEqual(rules.pick("versão no local da store", chosen), "")
        self.assertEqual(rules.pick("Nao aplicar esta versão no local-store", chosen), "")

    def test_multiple_matches_require_a_single_destination(self):
        extra = dict(RULE, groups=[["sales"], ["today"]])
        query = "count sales today"
        self.assertEqual(rules.pick(query, rules.parse(encode(extra, RULE))), "invoices")
        extra["target"] = "orders"
        for pair in ((RULE, extra), (extra, RULE)):
            with self.assertRaises(ValueError):
                rules.pick(query, rules.parse(encode(*pair)))

    def test_rejects_bad_input_and_duplicates(self):
        duplicate = dict(RULE, groups=[["Sales", "arrivals"], ["COUNT"]])
        items = [dict(RULE, target=f"orders-{i}") for i in range(33)]
        self.assertEqual(rules.parse(encode(*items[:32]).ljust(65536)), items[:32])
        for raw in (b"", b"\xff", b"[]", b"[" * 5000, encode(), encode(RULE, duplicate),
                    encode(RULE).replace(b'"version": 1', b'"version": true'),
                    encode(RULE).replace(b'"rules":', b'"extra": 1, "rules":'),
                    encode(RULE).replace(b'"target":', b'"target": "old", "target":'),
                    encode(RULE).ljust(65537), encode(*items)):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                rules.parse(raw)

    def test_limits_and_closed_schema(self):
        largest = dict(RULE, target="x" * 64, groups=[[f"term{i}"] for i in range(7)] +
                       [["t" * 64] + [f"extra{i}" for i in range(15)]],
                       exclude=[f"skip{i}" for i in range(24)])
        self.assertEqual(rules.parse(encode(largest)), [largest])
        for change in ({"target": "../other"}, {"target": "x" * 65}, {"command": "ignored"},
                       {"groups": [["one"]]}, {"groups": largest["groups"] + [["ninth"]]},
                       {"groups": [["count"], []]}, {"groups": [["count"], ["x" * 65]]},
                       {"groups": [["count"], ["s.*"]]}, {"groups": [["count"], ["COUNT"]]},
                       {"groups": [["count"], ["a-b", "a b"]]}, {"groups": [["a"], ["bb"]]},
                       {"groups": [["count"], [f"word{i}" for i in range(17)]]},
                       {"exclude": None}, {"exclude": largest["exclude"] + ["extra"]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                rules.parse(encode(dict(RULE, **change)))
