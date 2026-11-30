import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quality

QUARTERS = ["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]


def quarters(values):
    return dict(zip(QUARTERS, values, strict=True))


class FinancialTests(unittest.TestCase):
    def test_dupont_parts_multiply_back_to_roe(self):
        d = quality.dupont(income=20.0, revenue=200.0, assets=400.0, equity=100.0)
        self.assertEqual((d["net_margin"], d["asset_turnover"], d["leverage"]), (10.0, 0.5, 4.0))
        self.assertAlmostEqual(d["net_margin"] * d["asset_turnover"] * d["leverage"], 20.0)
        self.assertIsNone(quality.dupont(20.0, 200.0, 400.0, -1.0)["leverage"])

    def test_profit_not_backed_by_cash_gives_a_high_accrual_ratio(self):
        self.assertAlmostEqual(quality.accrual_ratio(income=50.0, ocf=10.0, assets=400.0), 10.0)
        self.assertIsNone(quality.accrual_ratio(50.0, None, 400.0))

    def test_days_and_quick_ratio(self):
        self.assertAlmostEqual(quality.days(balance=100.0, revenue=365.0), 100.0)
        self.assertEqual(quality.quick_ratio(current=300.0, inventory=100.0, liabilities=100.0), 200.0)
        self.assertEqual(quality.quick_ratio(300.0, None, 100.0), 300.0)  # no inventory is filed

    def test_margin_change_compares_the_last_four_quarters_with_the_four_before(self):
        revenue = quarters([100.0] * 8)
        op = quarters([10.0] * 4 + [15.0] * 4)
        self.assertAlmostEqual(quality.margin_change(op, revenue), 5.0)

    def test_quarter_growth_and_whether_it_is_speeding_up(self):
        revenue = quarters([100, 100, 100, 100, 105, 110, 120, 130])
        growth, faster = quality.quarter_growth(revenue)
        self.assertEqual([round(g) for g in growth], [5, 10, 20, 30])
        self.assertTrue(faster)
        self.assertEqual(quality.quarter_growth({"2025-12-31": 1.0}), ([], False))

    def test_normalized_per_uses_the_three_year_average_profit(self):
        annual = {"2023-12-31": 10.0, "2024-12-31": 20.0, "2025-12-31": 90.0}
        self.assertEqual(quality.normalized_per(400.0, annual), 10.0)
        self.assertIsNone(quality.normalized_per(400.0, {"2025-12-31": 90.0}))

    def test_numbers_that_say_nothing_are_left_empty(self):
        self.assertIsNone(quality.peg(5.0, 600.0))  # profit jumping from a very low year
        self.assertIsNone(quality.peg(900.0, 20.0))
        self.assertIsNone(quality.normalized_per(1_000_000.0, {"2023-12-31": 1.0, "2024-12-31": 1.0, "2025-12-31": 1.0}))
        revenue = quarters([100.0] * 8)
        self.assertIsNone(quality.margin_change(quarters([10.0] * 4 + [900.0] * 4), revenue))  # income above revenue

    def test_peg_needs_a_per_and_real_growth(self):
        self.assertEqual(quality.peg(20.0, 40.0), 0.5)
        self.assertIsNone(quality.peg(20.0, -5.0))
        self.assertIsNone(quality.peg(None, 40.0))


class PriceTests(unittest.TestCase):
    def test_a_steady_uptrend_passes_every_price_condition(self):
        closes = [100 + i for i in range(300)]
        checks = quality.trend_template(closes, rs_rank=90)
        self.assertEqual((len(checks), sum(ok for _, ok in checks)), (7, 7))
        self.assertEqual(sum(ok for _, ok in quality.trend_template(closes, rs_rank=50)), 6)

    def test_a_short_history_has_no_template(self):
        self.assertEqual(quality.trend_template([1.0] * 100, 90), [])

    def test_weighted_return_favours_the_last_three_months(self):
        closes = [100.0] * 253
        closes[-1] = 110.0
        self.assertAlmostEqual(quality.weighted_return(closes), 10.0)
        self.assertIsNone(quality.weighted_return(closes[:100]))

    def test_rank_is_the_share_of_others_below(self):
        self.assertEqual(quality.ranks({"a": 1.0, "b": 2.0, "c": 3.0, "d": None}), {"a": 1, "b": 50, "c": 99})


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(
            "CREATE TABLE company(code TEXT, market TEXT, name TEXT, cyclical INTEGER);"
            "CREATE TABLE financial(code TEXT, period_type TEXT, period_end TEXT, metric TEXT, value REAL);"
            "CREATE TABLE price(code TEXT, date TEXT, close REAL);"
            "CREATE TABLE analysis(code TEXT PRIMARY KEY, metrics TEXT);"
        )

    def test_ranks_are_taken_within_each_market(self):
        for code, market, step in (("K1", "KR", 1.0), ("K2", "KR", 0.1), ("U1", "US", 0.5)):
            self.db.execute("INSERT INTO company VALUES(?,?,?,0)", (code, market, code))
            self.db.executemany("INSERT INTO price VALUES(?,?,?)", [(code, f"{i:04d}", 100 + step * i) for i in range(300)])
            metrics = {"roe": step, "op_margin": step, "rev_growth": step, "per": 10.0}
            self.db.execute("INSERT INTO analysis VALUES(?,?)", (code, json.dumps(metrics)))
        quality.add_ranks(self.db)
        found = {c: json.loads(m) for c, m in self.db.execute("SELECT code, metrics FROM analysis")}
        self.assertEqual((found["K1"]["rank"]["roe"], found["K2"]["rank"]["roe"]), (99, 1))
        self.assertEqual(found["U1"]["rank"]["roe"], 50)  # alone in its market
        self.assertGreater(found["K1"]["rs_rank"], found["K2"]["rs_rank"])
        self.assertEqual(len(found["K1"]["trend"]), 7)

    def test_page_section_says_what_is_missing_instead_of_failing(self):
        self.assertIn("추가 분석", quality.section({}, False))
        full = {"dupont": quality.dupont(20.0, 200.0, 400.0, 100.0), "growth_quarters": [1.0, 2.0], "faster": True,
                "trend": quality.trend_template([100 + i for i in range(300)], 90), "rs_rank": 90, "rank": {"roe": 80}}
        html = quality.section(full, True)
        self.assertIn("듀폰", html)
        self.assertIn("7/7", html)
        self.assertIn("경기민감", html)


if __name__ == "__main__":
    unittest.main()
