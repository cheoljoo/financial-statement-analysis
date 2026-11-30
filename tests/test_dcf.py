import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze
import build_web
import dcf

FLOWS = {"2023-12-31": 100.0, "2024-12-31": 100.0, "2025-12-31": 100.0}


def collect_schema():
    return (
        "CREATE TABLE company(code TEXT, market TEXT, name TEXT, cyclical INTEGER, collected_at TEXT);"
        "CREATE TABLE financial(code TEXT, period_type TEXT, period_end TEXT, metric TEXT, value REAL, source TEXT);"
    )


class DcfTests(unittest.TestCase):
    def test_constant_growth_matches_the_perpetuity_formula(self):
        total, _ = dcf.present_value(100, 2, 10, 2)
        self.assertAlmostEqual(total, 100 * 1.02 / 0.08)

    def test_implied_growth_gives_back_the_growth(self):
        total, _ = dcf.present_value(100, 7, 9, 2.5)
        self.assertAlmostEqual(dcf.implied_growth(100, total, 9, 2.5), 7, places=4)
        self.assertIsNone(dcf.implied_growth(100, 10**9, 9, 2.5))

    def test_value_limits_growth_and_applies_the_owner_share(self):
        out = dcf.value("KR", FLOWS, 100.0, 80.0, 1000.0, 0.5)
        self.assertEqual(out["growth"], dcf.GROWTH_LIMITS[1])
        self.assertEqual(out["base_fcf"], 50.0)
        self.assertAlmostEqual(out["grid"][1][1], out["upside"])
        self.assertGreater(out["grid"][0][1], out["grid"][2][1])  # a higher discount rate lowers it

    def test_cases_without_a_value(self):
        short = dict(list(FLOWS.items())[:2])
        negative = {end: -1.0 for end in FLOWS}
        for args in (
            (short, 1.0, 5.0, 1000.0),
            (negative, -1.0, 5.0, 1000.0),
            (FLOWS, 100.0, 5.0, None),
            (FLOWS, 100.0, None, 1000.0),
        ):
            self.assertIn("skip", dcf.value("US", *args))

    def test_mixed_currency_statements_are_not_valued(self):
        db = sqlite3.connect(":memory:")
        db.executescript(collect_schema())
        db.execute("INSERT INTO company VALUES('A','KR','a',0,'')")
        for end, amount in (("2022-12-31", 8e12), ("2023-12-31", 7e9)):
            db.execute("INSERT INTO financial VALUES('A','FY',?,'revenue',?,'')", (end, amount))
        self.assertIn("통화", analyze.dcf_of(db, "A", {})["skip"])

    def test_page_section(self):
        m = {"market_cap": 1000.0, "dcf": dcf.value("US", FLOWS, 100.0, 5.0, 1000.0)}
        self.assertIn("역산 DCF", build_web.dcf_section(m, "US", 10.0))
        self.assertIn("계산하지 않음", build_web.dcf_section({"dcf": {"skip": "x"}}, "US", 10.0))


if __name__ == "__main__":
    unittest.main()
