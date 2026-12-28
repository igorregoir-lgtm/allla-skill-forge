"""Cross-store opening receipts. Use the real SQLite writer and an isolated queue."""
import os
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from test_notice_delivery import DeliveryCase
import notice_delivery as delivery
import session_learning as engine


class RestrictedClient(DeliveryCase):
    def setUp(self):
        super().setUp()
        self.private = self.home.resolve() / "local receipts"
        patch = mock.patch.object(delivery, "_private_dir", return_value=self.private)
        self.patch = patch
        patch.start()
        self.addCleanup(patch.stop)

    @contextmanager
    def restricted(self):
        mkdir = Path.mkdir
        primary = delivery._file().parent

        def deny(folder, *args, **kwargs):
            if folder == primary:
                raise PermissionError("queue is read-only")
            return mkdir(folder, *args, **kwargs)

        with mock.patch.object(Path, "mkdir", deny):
            yield

    def test_recovery_across_stores_is_shared_and_survives_restart(self):
        with self.restricted():
            a = self.hermes()["delivery"]
            self.assertIsNotNone(a)
            self.assertTrue(self.receipt(a, "failed"))
            self.assertFalse(delivery._file().exists())
        b = self.hermes("b")["delivery"]
        self.assertTrue(self.receipt(b, "failed"))
        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), \
                mock.patch("desktop_notice.show", return_value="displayed") as show:
            for token in (a, b, a):
                self.run_hook("--recover-notice", token)
            show.assert_called_once()
        self.assertCountEqual([row["state"] for row in self.history()], ["displayed", "grouped"])
        with mock.patch.object(time, "time", return_value=time.time() + 31):
            self.assertEqual(self.hermes()["count"], 0)
            with self.restricted():
                self.assertEqual(self.hermes("b")["count"], 0)
            self.assertEqual(self.hermes("c")["count"], 1)

    def test_existing_database_rejects_only_the_first_write(self):
        a = self.hermes()["delivery"]
        self.assertTrue(self.receipt(a, "displayed"))
        database = delivery._database

        @contextmanager
        def query_only(*args, **kwargs):
            with database(*args, **kwargs) as db:
                if Path(db.execute("PRAGMA database_list").fetchone()[2]).resolve() == delivery._file():
                    db.execute("PRAGMA query_only = ON")
                yield db

        with mock.patch.object(delivery, "_database", query_only):
            self.assertEqual(self.hermes()["count"], 0)
            b = self.hermes("b")["delivery"]
            self.assertIsNotNone(b)
            self.assertTrue(self.receipt(b, "displayed"))
        with mock.patch.object(time, "time", return_value=time.time() + 31):
            self.assertEqual(self.hermes("b")["count"], 0)
        self.assertEqual(len(self.history()), 2)

    def test_unconfirmed_group_does_not_hide_either_proposal(self):
        a = self.hermes()["delivery"]
        self.assertTrue(self.receipt(a, "failed"))
        with self.restricted():
            b = self.hermes("b")["delivery"]
            self.assertIsNotNone(b)
            self.assertTrue(self.receipt(b, "failed"))

        def fail(*args):
            self.run_hook("--recover-notice", b)
            return "unconfirmed"

        with mock.patch.dict(os.environ, SKILLFORGE_NOTICE="on"), \
                mock.patch("desktop_notice.show", side_effect=fail) as show:
            self.run_hook("--recover-notice", a)
            show.assert_called_once()
        with mock.patch.object(time, "time", return_value=time.time() + 31):
            for session in ("a", "b"):
                self.assertEqual(self.hermes(session)["count"], 1)

    def test_concurrent_private_reservations_share_a_single_receipt(self):
        pending = engine._pending_intact()
        with self.restricted(), ThreadPoolExecutor(max_workers=3) as pool:
            calls = list(pool.map(lambda _: delivery.reserve("hermes", "same", pending, engine._notice_id), range(3)))
        self.assertEqual(sum(bool(token) for token, _ in calls), 1)
        self.assertEqual(sum(len(items) for _, items in calls), 1)

    def test_locks_and_corruption_are_not_read_only_failures(self):
        for reason in ("database is locked", "database disk image is malformed"):
            with mock.patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError(reason)):
                self.assertIsNone(self.hermes()["delivery"])
        self.assertFalse(self.private.exists())

    def test_writable_queue_still_works_if_private_history_is_invalid(self):
        self.private.mkdir(mode=0o700)
        (self.private / "delivery.sqlite3").write_bytes(b"broken")
        first = self.hermes()["delivery"]
        self.assertTrue(self.receipt(first, "displayed"))
        self.assertEqual(self.hermes()["count"], 0)
        self.assertEqual(len(self.history()), 1)

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_shared_or_redirected_backup_is_not_used(self):
        self.private.mkdir()
        self.private.chmod(0o755)
        with self.restricted():
            self.assertIsNone(self.hermes()["delivery"])
            self.assertEqual(list(self.private.iterdir()), [])
            self.private.rmdir()
            self.private.symlink_to(self.home, target_is_directory=True)
            self.assertIsNone(self.hermes()["delivery"])
        self.assertFalse((self.home / "delivery.sqlite3").exists())

    def test_native_private_location_is_scoped_to_each_queue(self):
        self.patch.stop()
        app = self.home.resolve() / "AppData" / "Local"
        temp = app / "Temp"
        temp.mkdir(parents=True)
        with mock.patch.dict(os.environ, LOCALAPPDATA=str(app)), \
                mock.patch.object(tempfile, "gettempdir", return_value=str(temp)):
            folder = delivery._private_dir()
            self.assertEqual(folder.parent, temp)
            self.assertFalse(folder.exists())
            self.assertEqual(self.history(), [])
            self.assertFalse(folder.exists())
            with self.restricted():
                first = self.hermes()["delivery"]
                self.assertIsNotNone(first)
                self.assertTrue(self.receipt(first, "displayed"))
            self.assertTrue(delivery._fallback().is_file())
            self.assertEqual(len(self.history()), 1)
            with mock.patch.dict(os.environ, SKILLFORGE_STATE=str(self.data / "other-state")):
                self.assertNotEqual(delivery._private_dir(), folder)
                self.assertEqual(self.history(), [])

    def test_queue_reader_does_not_force_a_duplicate_or_cancel_recovery(self):
        # A queue reader can hold the telemetry lock while a previously filtered opening arrives.
        items = engine._pending_intact()
        first = self.hermes()["delivery"]
        self.assertTrue(self.receipt(first, "displayed"))
        second = self.hermes("b")["delivery"]
        self.assertTrue(self.receipt(second, "failed"))
        with engine._state_lock(read_only=True):
            self.assertEqual(delivery.reserve("hermes", "a" * 64, items, engine._notice_id), (None, []))
            self.assertIsNotNone(delivery._claim(second))

    def test_busy_opening_still_checks_snoozes_and_both_receipt_stores(self):
        import notice_state
        with self.restricted():
            token = self.hermes()["delivery"]
            self.assertTrue(self.receipt(token, "displayed"))
        self.propose("second")
        self.propose("third")
        items = engine._pending_intact()
        postponed = next(p for p in items if p["skill"] == "second")
        fresh = next(p for p in items if p["skill"] == "third")
        notice_state.snooze(postponed)
        with mock.patch.object(delivery, "_coordinate", side_effect=TimeoutError):
            self.assertEqual(delivery.reserve("hermes", "a" * 64, items, engine._notice_id), (None, [fresh]))

    def test_incomplete_peer_rows_do_not_cancel_recovery_or_existing_proof(self):
        a = self.hermes()["delivery"]
        self.assertTrue(self.receipt(a, "displayed"))
        with self.restricted():
            token = self.hermes("b")["delivery"]
        with delivery._database(delivery._fallback()) as db:
            db.execute("UPDATE deliveries SET events='[]',versions='truncated' WHERE token=?", (token,))
        self.assertEqual(self.hermes()["count"], 0)
        other = self.hermes("c")["delivery"]
        self.assertTrue(self.receipt(other, "failed"))
        self.assertIsNotNone(delivery._claim(other))
