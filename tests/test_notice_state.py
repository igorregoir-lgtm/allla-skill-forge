"""Postponing a review is local to its version and works without a desktop."""
from __future__ import annotations

import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import notice_state  # noqa: E402
import second_opinion  # noqa: E402


class NoticeState(KitEnvCase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.a = {"slug": "a", "text": "First version"}
        self.b = {"slug": "b", "text": "First version"}
        self.file = self.data / "state" / "notice.json"

    def test_a_mac_deferral_is_honoured_without_an_open_window(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({second_opinion.version(self.a): 800}), encoding="utf-8")
        self.assertEqual(notice_state.available([self.a, self.b], clock=lambda: 799), [self.b])
        self.assertEqual(notice_state.available([self.a, self.b], clock=lambda: 800), [self.a, self.b])

    def test_postpone_only_the_shown_version_for_four_hours(self):
        amended = dict(self.a, text="Revised")
        queue = [self.a, self.b, amended]
        notice_state.snooze(self.a, clock=lambda: 1000)
        self.assertEqual(notice_state.available(queue, clock=lambda: 15399), [self.b, amended])
        self.assertEqual(notice_state.available(queue, clock=lambda: 15400), queue)
        self.assertEqual(self.a, {"slug": "a", "text": "First version"})

    def test_two_reviews_can_postpone_different_proposals_concurrently(self):
        both = threading.Barrier(2)

        def postpone(item):
            both.wait(timeout=10)
            notice_state.snooze(item, clock=lambda: 1000)

        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(postpone, [self.a, self.b]))
        self.assertEqual(notice_state.available([self.a, self.b], clock=lambda: 1001), [])

    def test_a_failed_save_preserves_the_other_proposal(self):
        notice_state.snooze(self.a, clock=lambda: 1000)
        with mock.patch.object(notice_state.kit_io, "atomic_write_text", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                notice_state.snooze(self.b, clock=lambda: 1100)
        self.assertEqual(notice_state.available([self.a, self.b], clock=lambda: 1200), [self.b])

    def test_writes_prune_expired_entries_without_erasing_later_ones(self):
        notice_state.snooze(self.a, clock=lambda: 1000)
        notice_state.snooze(self.b, clock=lambda: 1100)
        changed = dict(self.a, text="Revised")
        notice_state.snooze(changed, clock=lambda: 15400)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")),
                         {second_opinion.version(self.b): 15500, second_opinion.version(changed): 29800})
