import sqlite3
import sys
import unittest
from unittest import mock
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dividend  # noqa: E402
import dividend_web  # noqa: E402
import flow  # noqa: E402


def pays(*items):
    return [(date.fromisoformat(d), float(a)) for d, a in items]


def quarterly(amounts_by_year, months=(3, 6, 9, 12)):
    return [(date(year, month, 20), float(amount)) for year, amount in sorted(amounts_by_year.items()) for month in months]


def figures(**changes):
    base = {"paid": 40.0, "net_income": 100.0, "fcf": 100.0, "revenue": 1000.0, "margin": 10.0, "coverage": 10.0, "net_debt": 100.0, "debt": 200.0}
    out = {}
    for index, year in enumerate(range(2021, 2026)):
        row = {**base, "revenue": 1000.0 + index * 10, "net_income": 100.0 + index}
        row.update({k: v[index] if isinstance(v, list) else v for k, v in changes.items()})
        out[f"{year}-12-31"] = row
    return out


def closes(price=100.0, end=date(2026, 11, 30), days=1900):
    return [(end - timedelta(days=days - i), price) for i in range(days + 1)]


class PaymentTests(unittest.TestCase):
    def test_korean_special_paid_with_the_regular_dividend_is_split(self):
        history = quarterly({2024: 361, 2025: 365}) + pays(("2026-03-20", 372), ("2026-06-20", 374), ("2026-09-20", 4601))
        regular, special = dividend.split_special(history, "KR")
        self.assertEqual(regular[-1], (date(2026, 9, 20), 365.0))
        self.assertEqual(special, pays(("2026-09-20", 4236)))

    def test_a_large_year_end_dividend_that_repeats_is_not_special(self):
        history = pays(("2021-06-29", 1000), ("2021-12-29", 4000), ("2022-06-29", 1000), ("2022-12-28", 6000),
                       ("2023-06-29", 1500), ("2023-09-26", 1500), ("2024-02-28", 8400), ("2024-03-28", 2000))
        self.assertEqual(dividend.split_special(history, "KR")[1], [])
        # the final dividend moved to February counts for the year before, the March interim does not
        self.assertEqual(dividend.yearly(history, "KR", date(2024, 11, 30)), {2021: 5000, 2022: 7000, 2023: 11400})

    def test_us_special_payment_is_left_out_whole(self):
        history = quarterly({2024: 1, 2025: 1}) + pays(("2026-01-05", 15))
        regular, special = dividend.split_special(history, "US")
        self.assertEqual(special, pays(("2026-01-05", 15)))
        self.assertEqual(len(regular), 8)

    def test_forward_rate_for_us_and_last_payments_for_korea(self):
        history = quarterly({2024: 1, 2025: 1.1})
        self.assertAlmostEqual(dividend.annual_rate(history, "US", date(2026, 1, 15)), 4.4)
        annual = pays(("2023-12-27", 600), ("2025-03-11", 720), ("2026-03-26", 864))
        self.assertEqual(dividend.annual_rate(annual, "KR", date(2026, 11, 30)), 864)
        self.assertEqual(dividend.annual_rate(annual, "KR", date(2028, 1, 1)), 0)

    def test_cut_is_confirmed_by_the_cash_paid_for_korea(self):
        by_year = {2020: 100, 2021: 100, 2022: 50, 2023: 50, 2024: 50, 2025: 50}
        self.assertEqual(dividend.cuts(by_year, {2021: 10, 2022: 10, 2023: 10}, "KR"), [(2022, "check")])
        self.assertEqual(dividend.cuts(by_year, {2021: 10, 2022: 5, 2023: 5}, "KR"), [(2022, "cut")])
        self.assertEqual(dividend.cuts(by_year, {}, "US"), [(2022, "cut")])

    def test_current_cut(self):
        history = quarterly({2025: 1.0}) + pays(("2026-03-20", 0.5))
        self.assertIn("50%", dividend.current_cut(history, "US", date(2026, 4, 1)))
        self.assertIsNone(dividend.current_cut(quarterly({2025: 1.0, 2026: 1.1}), "US", date(2026, 12, 30)))


class EvaluateTests(unittest.TestCase):
    PAYMENTS = quarterly({year: 1 + (year - 2019) * 0.1 for year in range(2019, 2027)}, months=(2, 5, 8, 11))

    def run_one(self, **kw):
        args = {"market": "US", "payments": self.PAYMENTS, "figures": figures(), "closes": closes(), "kind": "", "events": [], "audit_bad": False}
        args.update(kw)
        return dividend.evaluate(**args)

    def test_safe_payer_with_enough_yield_passes(self):
        found = self.run_one()
        self.assertEqual((found["safety"], found["selection"], found["state"]), ("안전", "통과", "OK"))
        self.assertAlmostEqual(found["yield"], 6.8)
        self.assertEqual(found["streak_years"], 7)

    def test_buy_timing_needs_a_yield_above_the_five_year_average(self):
        steady = self.run_one()
        self.assertTrue(steady["timing"])  # the dividend grew while the price did not
        dear = self.run_one(closes=closes()[:-1] + [(date(2026, 11, 30), 200.0)])
        self.assertFalse(dear["timing"])
        self.assertIsNone(self.run_one(closes=closes(days=300))["average_yield"])

    def test_more_paid_than_free_cash_flow_two_years_running_asks_for_review(self):
        found = self.run_one(figures=figures(fcf=[100, 100, 100, 30, 30]))
        self.assertEqual((found["safety"], found["selection"], found["state"]), ("위험", "미달", "REVIEW"))

    def test_very_high_yield_is_a_suspected_trap_and_a_warning_filing_asks_for_review(self):
        found = self.run_one(closes=closes(price=50.0), events=[("2026-10-01", "warning", "횡령 발생")])
        self.assertEqual((found["selection"], found["state"]), ("함정 의심", "REVIEW"))

    def test_a_routine_trading_halt_is_not_a_warning(self):
        halt = [("2026-10-01", "warning", "매매거래정지및정지해제(중요내용공시)")]
        self.assertEqual(self.run_one(events=halt)["state"], "OK")

    def test_reit_payout_is_not_judged(self):
        found = self.run_one(kind="reit", figures=figures(paid=300.0))
        self.assertEqual(found["checks"]["payout_ni"][0], "na")
        self.assertEqual(found["safety"], "업종 확인")

    def test_resumed_dividend_is_not_called_five_years_without_a_cut(self):
        payments = pays(("2019-03-01", 1)) + quarterly({2025: 2, 2026: 2}, months=(2, 5, 8, 11))
        found = self.run_one(payments=payments)
        self.assertEqual(found["checks"]["cut"][0], "unknown")

    def test_never_paid_and_not_read_are_told_apart(self):
        self.assertEqual(self.run_one(payments=[], figures=figures(paid=0))["status"], "none")
        self.assertEqual(self.run_one(payments=[], fetched=False)["status"], "unknown")


class FlowTests(unittest.TestCase):
    def rows(self, foreign=100.0, institution=50.0, traded=500.0, days=(25, 26, 27), usual=400.0):
        return [(f"2026-11-{n}", foreign, institution, 10.0, traded, usual) for n in days]

    def test_streak_ends_at_the_latest_day(self):
        rows = [("2026-11-23", 5, -1, 10.0, 100, 50), ("2026-11-24", -3, 1, 10.1, 100, 50), ("2026-11-25", 4, 1, 10.2, 100, 80),
                ("2026-11-26", 6, 1, 10.5, 100, 90)]
        found = flow.streak(rows)
        self.assertEqual((found["direction"], found["days"], found["start"], found["amount"]), (1, 2, "2026-11-25", 10))
        self.assertAlmostEqual(found["ratio_change"], 0.4)
        self.assertEqual(found["intensity"], 5)
        self.assertEqual(found["volume"], 1.25)  # against what was usual when the run started
        self.assertIsNone(flow.streak([]))

    def judge(self, closes, label="BUY", metrics=None, **rows):
        return flow.judge(flow.streak(self.rows(**rows)), closes, label, metrics or {})

    def test_a_buy_review_needs_the_flow_and_the_company(self):
        rising = [float(n) for n in range(100)]
        self.assertEqual(self.judge(rising)["grade"], flow.REVIEW)
        self.assertEqual(self.judge(rising, label="AVOID")["grade"], flow.FLOW_ONLY)
        for weak in ({"institution": -1.0}, {"traded": 5000.0}, {"usual": 900.0}, {"usual": None}):
            self.assertIsNone(self.judge(rising, **weak)["grade"])
        self.assertIsNone(self.judge(rising[::-1])["grade"])  # below the average

    def test_a_sell_review_needs_a_weak_company(self):
        falling = [float(n) for n in range(100, 0, -1)]
        selling = {"foreign": -100.0, "institution": -50.0, "usual": 300.0}
        with mock.patch.object(flow.signals, "signals", lambda m: []):
            self.assertEqual(self.judge(falling, "HOLD", **selling)["grade"], flow.FLOW_ONLY)
            self.assertEqual(self.judge(falling, "SELL", **selling)["grade"], flow.REVIEW)
        with mock.patch.object(flow.signals, "signals", lambda m: [("경계", "영업적자", "", True)]):
            self.assertEqual(self.judge(falling, "HOLD", **selling)["grade"], flow.REVIEW)

    def test_a_short_streak_is_not_judged_and_signals_are_recorded_once(self):
        found = self.judge([1.0] * 100, days=(26, 27))
        self.assertEqual((found["side"], found["checks"]), (None, []))
        db = sqlite3.connect(":memory:")
        db.executescript(flow.TABLES)
        buy = self.judge([float(n) for n in range(100)])
        self.assertTrue(flow.record(db, "000001", buy, 100.0, "r"))
        self.assertFalse(flow.record(db, "000001", buy, 101.0, "r"))


class UsualTradingTests(unittest.TestCase):
    def test_average_of_the_days_before(self):
        traded = {f"2026-10-{n:02d}": float(n) for n in range(1, 23)}
        usual = flow.usual_trading(traded)
        self.assertEqual(min(usual), "2026-10-21")
        self.assertEqual(usual["2026-10-21"], 10.5)


class StoreAndScreenTests(unittest.TestCase):
    def test_state_is_recorded_only_when_it_changes(self):
        db = sqlite3.connect(":memory:")
        db.executescript(dividend.TABLES)
        found = {"status": "paying", "state": "WARN", "state_reasons": ["빚 부담: 이자보상배율 2.1배"]}
        self.assertTrue(dividend.record(db, "A", found, "2026-11-01"))
        self.assertFalse(dividend.record(db, "A", {**found, "state_reasons": ["빚 부담: 이자보상배율 2.0배"]}, "2026-11-02"))
        self.assertTrue(dividend.record(db, "A", {**found, "state": "OK", "state_reasons": []}, "2026-11-03"))

    def test_every_screen_and_the_company_section_render(self):
        d = dividend.evaluate("US", EvaluateTests.PAYMENTS, figures(), closes(), "", [], False)
        f = flow.judge(flow.streak([("2026-11-%02d" % n, 100.0, 1.0, 10.0, 500.0, 400.0) for n in (25, 26, 27)]),
                       [float(n) for n in range(100)], "BUY", {})
        companies = [{"code": "AAA", "name": "<A>", "market": "US", "d": d, "f": None},
                     {"code": "000001", "name": "B", "market": "KR", "d": {"status": "none"}, "f": f}]
        pages = dividend_web.pages(companies, [("2026-11-30T06:00:00", "AAA", "WARN", ["이유"])], [("2026-11-27", "000001", "buy", 100.0)])
        self.assertEqual(list(pages), [name for name, _ in dividend_web.MENU])
        self.assertIn("&lt;A&gt;", pages["dividend_stocks.html"][1])
        self.assertNotIn("<A>", "".join(body for _, body in pages.values()))
        self.assertIn("B", pages["foreign.html"][1])
        self.assertIn("안전성", dividend_web.company_section({"dividend": d}, "US"))
        self.assertIn("3일 연속 순매수", dividend_web.foreign_section({"foreign": f}))
        self.assertIn("매수 검토", dividend_web.foreign_section({"foreign": f}))
        self.assertEqual(dividend_web.company_section({}, "US"), "")


if __name__ == "__main__":
    unittest.main()
