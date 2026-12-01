import datetime as dt
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze
import build_web
import collect


class FakeHub:
    def __init__(self, stale=False):
        self.stale = stale

    def financials(self, market, code, max_age):
        row = {
            "period_type": "FY",
            "period_end": "2025-12-31",
            "metric": "revenue",
            "value": 10.0,
            "basis": "SEC 10-K",
        }
        return SimpleNamespace(rows=[row], note="pretax_proxy", stale=self.stale, unit="USD")

    def price(self, market, code, max_age):
        rows = [
            {"date": "2026-01-02", "close": 11.0, "adj_close": 10.0, "market_cap": 500.0},
            {"date": "2026-01-05", "close": 12.0, "adj_close": 11.5},
        ]
        return SimpleNamespace(rows=rows, stale=self.stale, unit="USD")


class CollectFromHubTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(collect.SCHEMA)

    def all(self, table):
        return self.db.execute(f"SELECT * FROM {table}").fetchall()

    def test_price_keeps_traded_and_adjusted_close_apart(self):
        collect.collect_price(self.db, FakeHub(), "ABC", "US", collect.PRICE_AGE)
        self.assertEqual(
            self.all("price"), [("ABC", "2026-01-02", 10.0), ("ABC", "2026-01-05", 11.5)]
        )
        self.assertEqual(
            self.all("close_raw"), [("ABC", "2026-01-02", 11.0), ("ABC", "2026-01-05", 12.0)]
        )
        self.assertEqual(self.all("quote"), [("ABC", 500.0, "USD")])
        self.assertEqual(self.all("problem"), [])

    def test_financials_and_pretax_note_are_copied(self):
        collect.collect_financials(self.db, FakeHub(), "ABC", "US", collect.FILING_AGE)
        self.assertEqual(
            self.all("financial"), [("ABC", "FY", "2025-12-31", "revenue", 10.0, "SEC 10-K")]
        )
        self.assertEqual([row[2] for row in self.all("event")], ["proxy"])

    def test_old_data_after_a_failed_refresh_is_reported(self):
        collect.collect_price(self.db, FakeHub(stale=True), "ABC", "US", collect.PRICE_AGE)
        self.assertIn("이전 자료", self.all("problem")[0][1])


class FilingHub:
    """Stands for the filing lists of DART and SEC."""

    def __init__(self):
        self.kr = [
            {
                "report_nm": "분기보고서 (2026.09)",
                "rcept_dt": "20261114",
                "rcept_no": "20261114000001",
            }
        ]
        self.us = {
            "form": ["10-Q"],
            "filingDate": ["2026-11-01"],
            "items": [""],
            "accessionNumber": ["0001-26-000001"],
        }


class ChangedReportTests(unittest.TestCase):
    TODAY = dt.date(2026, 11, 30)

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(collect.SCHEMA)
        self.hub = FilingHub()
        for name, fake in (
            ("kr_filings", lambda hub, code: collect.kr_rows(hub.kr)),
            ("us_filings", lambda hub, code: collect.us_rows(hub.us)),
        ):
            patch = mock.patch.object(collect, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        self.universe = {"KR": [["005930", "삼성전자", 1]], "US": [["AAPL", "AAPL", 0]]}

    def changed(self):
        return collect.changed_reports(self.db, self.hub, self.universe, self.TODAY)

    def done(self, found):
        for code, key in found.items():
            self.db.execute("INSERT OR IGNORE INTO company(code) VALUES(?)", (code,))
            collect.remember(self.db, code, key)

    def test_everything_is_new_the_first_time_and_nothing_the_second(self):
        found = self.changed()
        self.assertEqual(sorted(found), ["005930", "AAPL"])
        self.done(found)
        self.assertEqual(self.changed(), {})

    def test_a_new_or_corrected_report_marks_only_that_company(self):
        self.done(self.changed())
        self.hub.kr.insert(
            0,
            {
                "report_nm": "[기재정정]분기보고서 (2026.09)",
                "rcept_dt": "20261120",
                "rcept_no": "20261120000009",
            },
        )
        self.assertEqual(list(self.changed()), ["005930"])

    def test_filings_that_do_not_change_the_page_are_ignored(self):
        self.done(self.changed())
        self.hub.kr.insert(
            0,
            {
                "report_nm": "기업설명회(IR)개최",
                "rcept_dt": "20261125",
                "rcept_no": "20261125000002",
            },
        )
        for key, value in (
            ("form", "4"),
            ("filingDate", "2026-11-25"),
            ("items", ""),
            ("accessionNumber", "0001-26-000002"),
        ):
            self.hub.us[key].insert(0, value)
        self.assertEqual(self.changed(), {})

    def test_a_report_filed_in_the_last_two_days_is_looked_at_again_because_numbers_can_lag(self):
        self.hub.us["filingDate"] = ["2026-11-29"]
        self.done(self.changed())
        self.assertEqual(list(self.changed()), ["AAPL"])

    def test_a_filing_list_that_cannot_be_read_is_not_taken_as_a_change(self):
        self.done(self.changed())
        with mock.patch.object(collect, "us_filings", side_effect=RuntimeError("down")):
            self.assertEqual(self.changed(), {})


class DartBudgetMainTests(unittest.TestCase):
    """The cron run stops before DART's daily limit and does the rest the next day."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.left = 150  # enough to start one company, not a second
        self.fail_midway = False
        self.read = []

        def financials_step(db, hub, code, market, max_age):
            self.read.append(code)
            if market == "KR":
                self.left = 0 if self.fail_midway else self.left - 60
            db.execute(
                "INSERT INTO financial VALUES(?,?,?,?,?,?)",
                (code, "FY", "2025-12-31", "revenue", 2.0, "new"),
            )

        universe = {"KR": [["000001", "a", 0], ["000002", "b", 0]], "US": [["AAA", "AAA", 0]]}
        (self.dir / "universe.json").write_text(json.dumps(universe))
        for target, name, value in (
            (collect, "DATA", self.dir),
            (collect, "DB", self.dir / "finstat.db"),
            (collect, "UNIVERSE", self.dir / "universe.json"),
            (collect, "Hub", lambda project: None),
            (collect, "collect_financials", financials_step),
            (collect, "collect_price", lambda *a: None),
            (collect, "collect_extra", lambda *a: None),
            (collect, "collect_kr_events", lambda *a: None),
            (collect, "collect_us_events", lambda *a: None),
            (collect.financials, "dart_remaining", lambda hub: self.left),
            (collect, "changed_reports", self.changed),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def changed(self, db, hub, universe, today, only=None):
        seen = {code for (code,) in db.execute("SELECT code FROM report_seen")}
        return {
            code: "k"
            for market in ("KR", "US")
            for code, *_ in universe[market]
            if code not in seen
        }

    def run_once(self):
        with (
            mock.patch.object(sys, "argv", ["collect.py", "--changed-only"]),
            mock.patch("sys.stdout"),
        ):
            self.assertEqual(collect.main(), 0)
        db = sqlite3.connect(self.dir / "finstat.db")
        self.addCleanup(db.close)
        return db

    def codes(self, db, table):
        return sorted({code for (code,) in db.execute(f"SELECT code FROM {table}")})

    def test_the_rest_is_left_for_the_next_run_and_us_goes_on(self):
        db = self.run_once()
        self.assertEqual(self.read, ["000001", "AAA"])
        self.assertEqual(self.codes(db, "report_seen"), ["000001", "AAA"])
        self.assertEqual(self.codes(db, "company"), ["000001", "AAA"])
        self.left, self.read = 1000, []
        db = self.run_once()
        self.assertEqual(self.read, ["000002"])
        self.assertEqual(self.codes(db, "report_seen"), ["000001", "000002", "AAA"])

    def test_running_out_in_the_middle_of_a_company_keeps_what_it_had(self):
        db = sqlite3.connect(self.dir / "finstat.db")
        db.executescript(collect.SCHEMA)
        db.execute("INSERT INTO company(code) VALUES('000001')")
        db.execute("INSERT INTO financial VALUES('000001','FY','2025-12-31','revenue',1.0,'old')")
        db.commit()
        db.close()
        self.fail_midway = True
        db = self.run_once()
        self.assertEqual(
            db.execute("SELECT value, source FROM financial WHERE code='000001'").fetchall(),
            [(1.0, "old")],
        )
        self.assertNotIn("000001", self.codes(db, "report_seen"))


def base(**over):
    m = {
        "op_margin": 20.0,
        "roe": 18.0,
        "debt_ratio": 60.0,
        "cash_conversion": 1.2,
        "rev_growth": 12.0,
        "op_growth": 15.0,
        "q_op_growth": 15.0,
        "per": 14.0,
        "pbr": 2.0,
        "fcf_yield": 5.0,
        "above_200d": True,
        "loss_years": 0,
        "equity": 100.0,
        "ttm_op": 10.0,
        "ttm_ni": 8.0,
        "ttm_ocf": 9.0,
        "audit_bad": False,
        "peak_warning": False,
    }
    m.update(over)
    return m


class ClassifyTests(unittest.TestCase):
    def test_quality_growth_fair_price_is_buy_candidate(self):
        self.assertEqual(analyze.classify(base())[0], "BUY")

    def test_losses_and_cash_burn_is_avoid(self):
        m = base(loss_years=3, ttm_ocf=-5.0, ttm_op=-3.0, ttm_ni=-4.0, per=None, roe=-20.0)
        self.assertEqual(analyze.classify(m)[0], "AVOID")

    def test_negative_audit_opinion_is_avoid(self):
        self.assertEqual(analyze.classify(base(audit_bad=True))[0], "AVOID")

    def test_falling_profit_in_downtrend_is_sell_review(self):
        m = base(q_op_growth=-45.0, op_growth=-30.0, above_200d=False)
        self.assertEqual(analyze.classify(m)[0], "SELL")

    def test_expensive_quality_is_watch(self):
        self.assertEqual(analyze.classify(base(per=60.0, fcf_yield=1.0))[0], "WATCH")

    def test_cyclical_peak_downgrades_buy_to_watch(self):
        self.assertEqual(analyze.classify(base(peak_warning=True))[0], "WATCH")

    def test_negative_equity_from_buybacks_is_not_avoid(self):
        m = base(equity=-5.0, roe=None, debt_ratio=None, loss_years=0, ttm_ocf=9.0, ttm_ni=8.0)
        self.assertNotIn(analyze.classify(m)[0], ("AVOID", "BUY"))

    def test_negative_equity_with_losses_is_avoid(self):
        m = base(equity=-5.0, roe=None, loss_years=3, ttm_ni=-4.0)
        self.assertEqual(analyze.classify(m)[0], "AVOID")

    def test_weak_cash_conversion_is_watch_not_silent_hold(self):
        label, reasons = analyze.classify(base(cash_conversion=0.5))
        self.assertEqual(label, "WATCH")
        self.assertTrue(any("현금" in r for r in reasons))

    def test_missing_data_is_never_a_buy(self):
        self.assertNotEqual(analyze.classify(base(per=None, roe=None))[0], "BUY")


CLOSES = [("2025-03-28", 100.0), ("2025-03-31", 110.0), ("2025-06-27", 120.0)]


class PriceTests(unittest.TestCase):
    def test_price_on_period_end(self):
        self.assertEqual(build_web.price_on(CLOSES, "2025-03-31"), ("2025-03-31", 110.0))

    def test_holiday_uses_previous_trading_day(self):
        self.assertEqual(build_web.price_on(CLOSES, "2025-06-30"), ("2025-06-27", 120.0))

    def test_no_price_near_date_is_not_invented(self):
        self.assertIsNone(build_web.price_on(CLOSES, "2025-09-30"))
        self.assertIsNone(build_web.price_on(CLOSES, "2024-12-31"))

    def test_combined_chart_has_bars_and_price_line(self):
        svg = build_web.combo_chart(
            ["2025-03-31", "2025-06-30"],
            {"매출": {"2025-03-31": 5e11, "2025-06-30": 6e11}, "순이익": {"2025-06-30": -1e10}},
            [110.0, 120.0],
            ("2025-07-01", 130.0),
            "KR",
        )
        self.assertEqual(svg.count("<rect class='bar'"), 3)
        self.assertEqual(svg.count("<circle"), 3)
        self.assertIn("<polyline", svg)
        self.assertNotIn("height='-", svg)

    def test_combined_chart_without_price_still_draws_bars(self):
        svg = build_web.combo_chart(
            ["2025-03-31"], {"매출": {"2025-03-31": 5e11}}, [None], None, "US"
        )
        self.assertIn("<rect class='bar'", svg)
        self.assertNotIn("<polyline", svg)


if __name__ == "__main__":
    unittest.main()
