import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import search  # noqa: E402


def company(code="AAA", market="US", m=None, **changes):
    base = {"code": code, "name": code, "market": market, "class": "BUY", "cyclical": False, "groups": ["S&P500"], "latest_flow": "2026-11-30",
            "m": m or {}}
    return {**base, **changes}


class ValueTests(unittest.TestCase):
    def test_every_value_a_company_gets_is_one_of_the_options(self):
        m = {"rev_growth": 7, "op_growth": -30, "op_margin": -1, "roe": 13, "debt_ratio": 250, "cash_conversion": 0.5, "fcf_yield": -2,
             "per": 15, "pbr": 0.8, "above_200d": False, "from_high": -40, "rs_rank": 90, "balance": {"net_debt": -1},
             "dividend": {"status": "paying", "yield": 4.0, "safety": "안전", "selection": "통과", "state": "OK", "cagr3": 6,
                          "streak_years": 12, "average_yield": 3.0, "timing": True, "rsi": 30},
             "foreign": {"date": "2026-11-30", "days": 4, "direction": -1, "intensity": 12, "volume": 1.7, "side": "sell", "grade": "review"}}
        found = search.values_of(company(m=m, market="KR", groups=["KOSPI200"]))
        options = {key: {v for v, _, _ in opts} for _, boxes in search.GROUPS for key, _, _, _, opts in boxes}
        self.assertEqual(set(found), set(options))
        for key, value in found.items():
            for one in value if isinstance(value, list) else [value]:
                self.assertIn(one, options[key], key)
        self.assertEqual((found["rev"], found["op"], found["per"], found["netdebt"], found["dyield"]), ("mid", "crash", "p20", "cash", "high"))
        self.assertEqual((found["fstreak"], found["volume"], found["fgrade"]), ("sell", "burst", "sell_review"))

    def test_unknown_values_are_left_out_and_loss_has_no_per(self):
        found = search.values_of(company(m={"per": -5, "dividend": {"status": "none"}}))
        for key in ("per", "rev", "dsafe", "fstreak", "volume", "fgrade"):
            self.assertNotIn(key, found)
        self.assertEqual(found["dyield"], "none")

    def test_an_old_streak_is_not_running(self):
        m = {"foreign": {"date": "2026-11-20", "days": 5, "direction": 1, "intensity": 30, "volume": 2, "side": "buy", "grade": "review"}}
        found = search.values_of(company(m=m, market="KR"))
        self.assertEqual((found["fstreak"], found["fgrade"]), ("none", "none"))
        self.assertNotIn("volume", found)

    def test_page_explains_every_option_and_escapes_names(self):
        html = search.body([company(name="</script><b>x")])
        for _, boxes in search.GROUPS:
            for _, name, _, _, options in boxes:
                for _, _, text in options:
                    self.assertTrue(text)
        self.assertNotIn("</script><b>x", html)
        data = json.loads(re.search(r"id=values>(.*?)</script>", html, re.S).group(1))
        self.assertEqual(data["AAA"]["class"], "BUY")


if __name__ == "__main__":
    unittest.main()
