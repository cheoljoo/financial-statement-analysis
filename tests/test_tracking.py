import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tracking


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(
            "CREATE TABLE company(code TEXT, market TEXT);"
            "CREATE TABLE close_raw(code TEXT, date TEXT, close REAL);"
            "CREATE TABLE price(code TEXT, date TEXT, close REAL);"
            "CREATE TABLE analysis(code TEXT, class TEXT, reasons TEXT, cautions TEXT, metrics TEXT);"
            "INSERT INTO company VALUES('A', 'KR');"
            "INSERT INTO close_raw VALUES('A', '2026-01-02', 100);"
        )
        self.analyse("BUY", above_200d=True)

    def analyse(self, label, **m):
        self.db.execute("DELETE FROM analysis")
        self.db.execute("INSERT INTO analysis VALUES('A', ?, '[]', '[]', ?)", (label, json.dumps(m)))

    def record(self, day, rules="r1"):
        return tracking.record(self.db, now=f"2026-01-{day:02d}", rules=rules)

    def rows(self):
        return self.db.execute("SELECT initial, rules_changed, class, close FROM verdict_history ORDER BY recorded_at").fetchall()

    def test_only_changes_are_recorded(self):
        self.assertEqual(self.record(2), 1)
        self.assertEqual(self.record(3), 0)
        self.analyse("SELL", above_200d=False)
        self.assertEqual(self.record(4), 1)
        self.assertEqual(self.rows(), [(1, 0, "BUY", 100.0), (0, 0, "SELL", 100.0)])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM verdict_run").fetchone()[0], 3)

    def test_rule_change_and_leaving_the_universe_are_marked(self):
        self.record(2)
        self.analyse("HOLD")
        self.record(3, rules="r2")
        self.db.execute("DELETE FROM analysis")
        self.assertEqual(self.record(4, rules="r2"), 1)
        self.assertEqual(self.record(5, rules="r2"), 0)
        self.assertEqual([r[:3] for r in self.rows()], [(1, 0, "BUY"), (0, 1, "HOLD"), (0, 0, "GONE")])


if __name__ == "__main__":
    unittest.main()
