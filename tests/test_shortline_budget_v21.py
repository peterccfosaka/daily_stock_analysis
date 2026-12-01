import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextlib import closing
from src.shortline_budget_v21 import reserve_submission


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "usage.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE usage (created REAL)")

    def reserve(self, now):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            return reserve_submission(db, now)

    def test_cooldown(self):
        self.assertTrue(self.reserve(100000))
        self.assertFalse(self.reserve(100059))
        self.assertTrue(self.reserve(100060))

    def test_rolling_limit_and_expiry(self):
        for now in (100000, 100060, 100120):
            self.assertTrue(self.reserve(now))
        self.assertFalse(self.reserve(100180))
        self.assertFalse(self.reserve(186399))
        self.assertTrue(self.reserve(186400))

    def test_concurrent_reservations(self):
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(self.reserve, [100000] * 8))
        self.assertEqual(sum(results), 1)

    def test_clock_rollback_fails_closed(self):
        self.assertTrue(self.reserve(100000))
        self.assertFalse(self.reserve(99999))

    def test_reservation_persists_after_connection_close(self):
        self.assertTrue(self.reserve(100000))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM usage").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
