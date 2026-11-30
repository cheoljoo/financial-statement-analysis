import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_web
import collect
import make_universe


class BuildUniverseTests(unittest.TestCase):
    def setUp(self):
        old = {
            "KR": [["005930", "삼성전자", 1], ["086520", "에코프로", 1]],
            "US": [["AAPL", "AAPL", 0], ["SNAP", "SNAP", 0]],
        }
        kr = {
            "KOSPI200": {"005930": "삼성전자", "105560": "KB금융"},
            "KOSDAQ50": {"086520": "에코프로", "196170": "알테오젠"},
        }
        industry = {
            "005930": "반도체와반도체장비",
            "105560": "은행",
            "086520": "화학",
            "196170": "생물공학",
        }
        us = {
            "S&P500": {
                "AAPL": ("Apple", "Information Technology", "Technology Hardware"),
                "JPM": ("JPMorgan", "Financials", "Banks"),
                "BRK.B": ("Berkshire", "Financials", "Insurance"),
                "XOM": ("Exxon", "Energy", "Oil & Gas"),
            },
            "NASDAQ100": {
                "AAPL": ("Apple", "", ""),
                "ASML": ("ASML", "Technology", "Semiconductor Equipment"),
            },
        }
        self.universe, self.excluded = make_universe.build(old, kr, industry, us)
        self.rows = {r[0]: r for market in ("KR", "US") for r in self.universe[market]}

    def test_a_company_is_listed_once_with_every_index_it_belongs_to(self):
        self.assertEqual(self.rows["AAPL"], ["AAPL", "Apple", 0, ["S&P500", "NASDAQ100"]])
        self.assertEqual(self.rows["005930"], ["005930", "삼성전자", 1, ["KOSPI200"]])

    def test_financial_companies_are_left_out_and_counted(self):
        self.assertNotIn("105560", self.rows)
        self.assertNotIn("JPM", self.rows)
        self.assertEqual(self.excluded, {"KOSPI200": 1, "KOSDAQ50": 0, "S&P500": 2, "NASDAQ100": 0})

    def test_cyclical_comes_from_the_industry(self):
        self.assertEqual(
            (self.rows["XOM"][2], self.rows["ASML"][2], self.rows["196170"][2]), (1, 1, 0)
        )

    def test_companies_picked_before_but_in_no_index_stay_in_their_own_group(self):
        self.assertEqual(self.rows["SNAP"][3], ["관심"])


class RetryLimitTests(unittest.TestCase):
    def test_a_report_that_keeps_failing_is_given_up_after_three_runs(self):
        db = sqlite3.connect(":memory:")
        db.executescript(collect.SCHEMA)

        def seen():
            return db.execute("SELECT key FROM report_seen").fetchall()

        for _ in range(2):
            collect.failed(db, "X", "k1")
        self.assertEqual(seen(), [])
        collect.failed(db, "X", "k2")  # a newer report starts again
        collect.failed(db, "X", "k2")
        self.assertEqual(seen(), [])
        collect.failed(db, "X", "k2")
        self.assertEqual(seen(), [("k2",)])


def row(code, name, market, label):
    metrics = {
        k: 1.0
        for k in (
            "rev_growth",
            "op_growth",
            "q_op_growth",
            "op_margin",
            "roe",
            "debt_ratio",
            "cash_conversion",
            "per",
            "pbr",
            "fcf_yield",
            "from_high",
            "return_6m",
        )
    }
    return {
        "code": code,
        "name": name,
        "market": market,
        "class": label,
        "metrics": json.dumps({**metrics, "latest_quarter": "2026-09-30"}),
        "reasons": json.dumps(["r"]),
        "cautions": json.dumps([]),
    }


class GroupPageTests(unittest.TestCase):
    def setUp(self):
        rows = [
            row("005930", "삼성전자", "KR", "BUY"),
            row("AAPL", "Apple", "US", "WATCH"),
            row("ASML", "ASML", "US", "HOLD"),
        ]
        groups = {"005930": ["KOSPI200"], "AAPL": ["S&P500", "NASDAQ100"], "ASML": ["NASDAQ100"]}
        self.pages = build_web.group_pages(rows, groups)
        self.overview = build_web.index_page(sqlite3_empty(), rows, groups)

    def test_each_index_has_its_own_page_with_only_its_companies(self):
        self.assertEqual(sorted(self.pages), ["kospi200.html", "nasdaq100.html", "sp500.html"])
        self.assertIn("c/AAPL.html", self.pages["nasdaq100.html"])
        self.assertIn("c/ASML.html", self.pages["nasdaq100.html"])
        self.assertNotIn("c/ASML.html", self.pages["sp500.html"])
        self.assertNotIn("c/005930.html", self.pages["sp500.html"])

    def test_the_first_page_links_to_the_indexes_instead_of_listing_everything(self):
        for name in ("kospi200.html", "sp500.html", "nasdaq100.html"):
            self.assertIn(name, self.overview)
        self.assertNotIn("id='all'", self.overview)


def sqlite3_empty():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE problem(code TEXT, message TEXT)")
    db.row_factory = sqlite3.Row
    return db


if __name__ == "__main__":
    unittest.main()
