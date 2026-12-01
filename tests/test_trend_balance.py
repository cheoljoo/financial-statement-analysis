import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import balance
import direction
import signals

ENDS = ["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]


class TrendTests(unittest.TestCase):
    def test_a_strong_fourth_quarter_is_not_a_trend(self):
        values = [10.0, 10.0, 10.0, 20.0] * 2
        slope, t_value, _ = direction.seasonal_trend(ENDS, values)
        self.assertAlmostEqual(slope, 0.0)
        self.assertEqual(t_value, 0.0)

    def test_steady_growth_on_top_of_the_seasons(self):
        values = [base + 0.5 * i for i, base in enumerate([10.0, 10.0, 10.0, 20.0] * 2)]
        slope, t_value, _ = direction.seasonal_trend(ENDS, values)
        self.assertAlmostEqual(slope, 0.5)
        self.assertGreater(t_value, direction.CLEAR_T)

    def test_a_missing_quarter_gives_no_trend(self):
        ends = [*ENDS[:4], *ENDS[5:], "2026-03-31"]
        self.assertIsNone(direction.profitability(dict.fromkeys(ends, 1.0), dict.fromkeys(ends, 10.0)))

    def test_momentum_leaves_out_the_latest_month(self):
        closes = [100.0] * 232 + [200.0] * 21
        self.assertAlmostEqual(direction.price_trend(closes)["momentum"], 0.0)

    def test_chart_has_a_line_and_hover_text(self):
        svg = direction.line_chart(["2025-03-31", "2025-06-30"], [("매출", [1.0, 2.0], "--s1", False)], lambda v: f"{v:.0f}")
        self.assertIn("<polyline", svg)
        self.assertIn("<title>2025-06-30\n매출: 2</title>", svg)


class BalanceTests(unittest.TestCase):
    def values(self, **given):
        return {k: {"2025-12-31": given[k]} if k in given else {} for k in balance.ITEMS}

    def test_unknown_borrowings_leave_net_debt_empty(self):
        self.assertIsNone(balance.net_debt(self.values(cash=5.0), "2025-12-31", "KR"))

    def test_leases_count_as_debt_in_korea_only(self):
        values = self.values(cash=5.0, debt=10.0, lease_debt=3.0, short_investments=1.0)
        self.assertEqual(balance.net_debt(values, "2025-12-31", "KR"), 7.0)
        self.assertEqual(balance.net_debt(values, "2025-12-31", "US"), 4.0)

    def test_risky_cash_flow_pattern_is_a_caution(self):
        year = balance.year(self.values(ocf=-1.0, investing_cf=2.0, financing_cf=3.0), "2025-12-31", None, "US")
        self.assertTrue(year["risky"])
        self.assertEqual(len(balance.cautions({"coverage": 0.5, "years": [year]})), 2)


class SignalTests(unittest.TestCase):
    def test_sell_rule_needs_both_halves(self):
        def sell(**m):
            return [on for step, _, _, on in signals.signals(m) if step == "매도 검토"][0]

        self.assertTrue(sell(op_growth=-30.0, q_op_growth=0.0, above_200d=False))
        self.assertFalse(sell(op_growth=-30.0, q_op_growth=0.0, above_200d=True))
        self.assertIsNone(sell(above_200d=False))

    def test_levels_come_from_the_current_price(self):
        found = dict(signals.levels({"per": 15.0, "from_high": -20.0, "direction": {"price": {"from_ma200": 25.0}}}, 100.0))
        self.assertAlmostEqual(found["200일 평균"], 80.0)
        self.assertAlmostEqual(found["PER 30배가 되는 가격"], 200.0)
        self.assertAlmostEqual(found["1년 최고가의 80%"], 100.0)


if __name__ == "__main__":
    unittest.main()
