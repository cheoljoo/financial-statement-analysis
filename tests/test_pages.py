import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_web


class IncrementalPageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            "CREATE TABLE company(code TEXT, collected_at TEXT);"
            "CREATE TABLE financial(code TEXT, period_type TEXT, period_end TEXT, metric TEXT, value REAL);"
            "CREATE TABLE close_raw(code TEXT, date TEXT, close REAL);"
            "CREATE TABLE price(code TEXT, date TEXT, close REAL);"
            "CREATE TABLE verdict_history(code TEXT, recorded_at TEXT);"
            "CREATE TABLE event(code TEXT, date TEXT, kind TEXT, title TEXT, url TEXT);"
            "INSERT INTO company VALUES('A', '2026-01-01'), ('B', '2026-01-01');"
        )
        self.version = "v1"
        for name, value in (
            ("OUT", self.out),
            ("company_page", lambda db, row: f"page {row['code']}"),
            ("code_hash", lambda: self.version),
        ):
            patch = mock.patch.object(build_web, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, **kwargs):
        rows = self.db.execute("SELECT * FROM company").fetchall()
        return build_web.build_companies(self.db, rows, **kwargs)

    def test_only_changed_companies_are_rendered(self):
        self.assertEqual(self.build(), 2)
        self.assertEqual(self.build(), 0)
        self.db.execute("UPDATE company SET collected_at='2026-02-01'")
        self.assertEqual(self.build(), 0)
        self.db.execute("INSERT INTO close_raw VALUES('A', '2026-01-02', 1)")
        self.assertEqual(self.build(), 1)
        self.db.execute("INSERT INTO financial VALUES('B', 'FY', '2025-12-31', 'revenue', 1)")
        self.assertEqual(self.build(), 1)
        self.db.execute("INSERT INTO event VALUES('B', '2026-01-02', 'audit', 't', '')")
        self.assertEqual(self.build(), 1)

    def test_new_code_a_lost_file_and_all_render_again(self):
        self.build()
        self.version = "v2"
        self.assertEqual(self.build(), 2)
        (self.out / "c" / "A.html").unlink()
        self.assertEqual(self.build(), 1)
        self.assertEqual(self.build(everything=True), 2)

    def test_page_of_a_company_that_left_is_removed(self):
        self.build()
        self.db.execute("DELETE FROM company WHERE code='B'")
        self.build()
        self.assertEqual([p.name for p in (self.out / "c").iterdir()], ["A.html"])


if __name__ == "__main__":
    unittest.main()
