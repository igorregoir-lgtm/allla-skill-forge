"""Weekly reviews group recorded tasks without publishing the agent's notes or IDs."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import local_steward
import session_learning
import task_reviews


class WeeklyReviews(KitEnvCase):
    def setUp(self):
        super().setUp()
        self.store = self.home / "collection"
        self.env["SKILLFORGE_STORE"] = str(self.store)
        context = patch.dict(os.environ, self.env, clear=True)
        context.start()
        self.addCleanup(context.stop)
        self.now = datetime(2026, 12, 16, 9, tzinfo=timezone.utc)
        for name in ("orders", "shipments"):
            skill = self.store / name
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: Verify order status before shipping the products.\n---\n",
                encoding="utf-8",
            )

    def use(self, i, name="orders", days=0, status="missing"):
        task = f"{i:032x}"
        stamp = (self.now - timedelta(days=days)).isoformat()
        with session_learning._state_lock():
            task_reviews.record_use(task, name, "private-session", "agent", "invoke", stamp)
            if status != "missing":
                task_reviews.assess(task, name, "private-session", "private-reason",
                                    "private-proposal" if status == "proposed" else "", stamp)

    def page(self, **kw):
        return local_steward.run(self.store, self.now, preview=True, **kw).read_text(encoding="utf-8")

    def snapshot(self):
        return {p: p.read_bytes() for p in (self.data / "state").rglob("*") if p.is_file()}

    def test_task_counts_filter_week_and_collection_and_keep_reasons_local(self):
        self.use(1, days=7, status="no_change")
        self.use(2, days=2, status="proposed")
        self.use(3, days=1, status="no_change")
        self.use(3)  # further use after review reopens this task
        self.use(4)
        self.use(4, name="shipments", status="no_change")
        self.use(5, days=8)
        self.use(6, days=-1)
        self.use(7, name="private-external")
        before = self.snapshot()
        for language, label in (("en", "No review recorded"), ("pt-BR", "Sem avaliação registrada")):
            page = self.page(language=language)
            self.assertIn(label, page)
            self.assertIn("<td>orders</td><td>1</td><td>1</td><td>2</td>", page)
            self.assertIn("<td>shipments</td><td>1</td><td>0</td><td>0</td>", page)
            self.assertNotIn("private-", page)
            self.assertNotIn(f"{1:032x}", page)
        self.assertEqual(self.snapshot(), before)

    def test_absent_and_corrupt_review_history_are_distinct_and_safe(self):
        self.assertIn("No task records", self.page())
        self.assertFalse((self.data / "state").exists())
        (self.data / "state/proposals").mkdir(parents=True)
        self.assertIn("No task records", self.page())
        self.assertEqual(self.snapshot(), {})
        self.use(1, status="no_change")
        self.assertNotIn("No review recorded", self.page(source="allla"))
        task_reviews.journal().write_text("broken")
        self.assertIn("Could not verify the review history", self.page())
        self.assertIn("Não foi possível verificar o histórico de avaliações", self.page(language="pt-BR"))
        self.assertIn("No proposal history", self.page())

    def test_long_list_prioritizes_gaps_and_keeps_the_rest_available(self):
        for i in range(9):
            name = f"example-{i}"
            folder = self.store / name
            folder.mkdir()
            (folder / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: Verify order status before shipping the products.\n---\n",
                encoding="utf-8",
            )
            self.use(i, name, status="missing" if i == 8 else "no_change")
        page = self.page()
        self.assertIn("<details><summary>Other skills · 1</summary>", page)
        self.assertLess(page.index("<td>example-8"), page.index("<td>example-0"))
        self.assertGreater(page.index("<td>example-7"), page.index("<details>"))

    def test_review_history_never_follows_links(self):
        self.use(1)
        path = task_reviews.journal()
        outside = self.home / "other"
        path.rename(outside)
        try:
            path.symlink_to(outside)
        except OSError:
            self.skipTest("symlinks unavailable")
        with patch.object(task_reviews, "report", side_effect=AssertionError("followed external link")):
            self.assertIn("Could not verify the review history", self.page())
