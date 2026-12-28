"""Local, disposable Grok histories. No real agent or session access."""
import json
import os
import sys
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import notice_channels as channels  # noqa: E402
import second_opinion  # noqa: E402
import session_learning as engine  # noqa: E402


class GrokResume(KitEnvCase):
    session = "a0078012-9401-48d6-af64-b78ac101c469"
    now = 1798335400
    ttl = 14400

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.path = self.home / ".grok" / "sessions" / "work" / self.session / "updates.jsonl"
        self.path.parent.mkdir(parents=True)
        self.item = dict(slug="2026-12-26-improve-test", skill="test", text="first")
        self.anonymous = dict(slug="private", text="second")
        self.code = second_opinion.version(self.item)[:8].upper()
        self.label = self.item["slug"] + "#" + self.code

    def entry(self, label=None, *, age=7, sid=None):
        text = (f"[skill-forge] 1 pending skill proposal for review. {label or self.label}. "
                "Use --pending to see the full list. Only the person decides.")
        return json.dumps({"method": "_x.ai/session/update", "timestamp_us": int((self.now - age) * 1e6),
                           "params": {"sessionId": sid or self.session,
                                      "update": {"sessionUpdate": "hook_annotation", "message": text}}}).encode()

    def remaining(self, *items):
        return channels.filter_grok(self.session, list(items), engine._notice_id, self.now, self.ttl)

    def test_slug_is_not_a_version(self):
        self.path.write_bytes(self.entry(self.item["slug"]))
        self.assertEqual(self.remaining(self.item), [self.item])
        self.path.write_bytes(self.entry())
        self.assertEqual(self.remaining(self.item), [])
        revised = dict(self.item, text="revised")
        self.assertEqual(self.remaining(revised, self.anonymous), [revised, self.anonymous])
        self.assertEqual(channels.grok_annotations(self.session)[0]["ids"], [self.item["slug"]])

    def test_ttl_and_session_boundaries(self):
        for age, expected in [(-1, [self.item]), (0, []), (self.ttl - 0.001, []), (self.ttl, [self.item])]:
            with self.subTest(age=age):
                self.path.write_bytes(self.entry(age=age))
                self.assertEqual(self.remaining(self.item), expected)
        self.path.write_bytes(self.entry(sid="another") + b"\n" + self.entry()[:-3])
        self.assertEqual(self.remaining(self.item), [self.item])

    def test_only_the_version_in_a_complete_record_is_suppressed(self):
        self.assertEqual(channels.grok_id(self.item, engine._notice_id), self.label)
        code = engine._notice_id(self.anonymous)
        self.assertEqual(channels.grok_id(self.anonymous, engine._notice_id), code)
        self.path.write_bytes(self.entry(code) + b"\n" + self.entry()[:-8])
        self.assertEqual(self.remaining(self.item, self.anonymous), [self.item])
        self.path.write_bytes(self.entry(self.label[:-1]))
        self.assertEqual(self.remaining(self.item), [self.item])

    def test_old_and_recent_receipts_with_large_middle_ignored(self):
        gap = b"x" * (256 * 1024)
        content = self.entry() + b"\n" + gap + b"\n" + self.entry(engine._notice_id(self.anonymous))
        self.path.write_bytes(content)
        self.assertEqual(self.remaining(self.item, self.anonymous), [])
        self.path.write_bytes(gap + b"\n" + self.entry() + b"\n" + gap)
        self.assertEqual(self.remaining(self.item), [self.item])
        # A record spanning the two adjacent chunks must remain intact.
        self.path.write_bytes(gap[:-10] + b"\n" + self.entry())
        self.assertEqual(self.remaining(self.item), [])

    def test_missing_or_ambiguous_history_keeps_all_notices(self):
        self.assertEqual(self.remaining(self.item), [self.item])
        other = self.path.parents[2] / "duplicate" / self.session / "updates.jsonl"
        other.parent.mkdir(parents=True)
        other.write_bytes(self.entry())
        self.path.write_bytes(self.entry())
        self.assertEqual(self.remaining(self.item), [self.item])

    def test_short_id_collision_cannot_hide_two_different_versions(self):
        self.path.write_bytes(self.entry())
        another = dict(self.item, text="revision")
        with mock.patch.object(second_opinion, "version",
                               side_effect=lambda item: self.code + ("1" if item == self.item else "2") * 56):
            self.assertEqual(self.remaining(self.item, another), [self.item, another])
