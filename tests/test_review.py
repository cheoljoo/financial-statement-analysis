import unittest

import review

BASE = {
    "equity": 1000.0, "liabilities": 1000.0, "assets": 2000.0, "current_liabilities": 600.0, "op_income": 150.0,
    "fy_net_income": 100.0, "fy_cash": 100.0, "fy_short_investments": None, "fy_ocf": 120.0, "ev": 1500.0, "net_debt": 300.0,
    "market_cap": 1200.0, "shares": 100.0, "per": 12.0, "op_growth": 5.0,
}


def values(**known):
    return {**dict.fromkeys(review.FIELDS), **known}


class Review(unittest.TestCase):
    def test_a_missing_number_is_unknown_not_zero(self):
        found = review.judge(values(), BASE)
        self.assertEqual("UNKNOWN", found["result"])
        self.assertIsNone(found["stress"])
        self.assertIsNone(found["ebitda"])

    def test_debt_due_against_cash_and_cash_flow(self):
        self.assertEqual("KEEP", review.judge(values(debt_due=90.0), BASE)["result"])
        self.assertEqual("CAUTION", review.judge(values(debt_due=150.0), BASE)["result"])
        self.assertEqual("REVIEW", review.judge(values(debt_due=300.0), BASE)["result"])

    def test_goodwill_hybrid_and_claims(self):
        self.assertEqual("CAUTION", review.judge(values(goodwill=600.0), BASE)["result"])
        self.assertEqual("REVIEW", review.judge(values(hybrid=400.0), BASE)["result"])
        self.assertEqual("REVIEW", review.judge(values(claims=400.0), BASE)["result"])

    def test_dilution_can_break_the_price_condition(self):
        found = review.judge(values(dilutive_shares=10.0), {**BASE, "per": 19.0})
        self.assertEqual("REVIEW", found["result"])
        self.assertAlmostEqual(20.9, found["per_diluted"])

    def test_figures_with_unit_words(self):
        self.assertEqual(2.5, review.number("$2.5 billion"))
        self.assertEqual(1113, review.number("(1,113)"))
        self.assertIsNone(review.number("12 and 13"))

    def test_parts_are_added_and_one_bad_part_hides_the_field(self):
        def fact(amount, unit="천원", verified=1):
            return {"field": "da", "status": "있음", "amount": amount, "unit": unit, "quote": f"상각비 {amount}", "verified": verified}

        self.assertEqual(3000, review.totals([fact("1"), fact("2")], "KR")["da"])
        self.assertIsNone(review.totals([fact("1"), fact("2", verified=0)], "KR")["da"])
        self.assertIsNone(review.totals([fact("1"), fact("2", unit="USD")], "KR")["da"])  # another currency

    def test_the_unit_must_be_in_the_report(self):
        found = {"field": "goodwill", "amount": "1,234", "unit": "백만원", "quote": "영업권 | 1,234 |", "unit_quote": "(단위: 백만원)"}
        self.assertEqual((1, ""), review.check(found, review.notes.squeeze("(단위: 백만원)\n영업권 | 1,234 |")))
        self.assertEqual(0, review.check(found, review.notes.squeeze("(단위: 천원)\n영업권 | 1,234 |"))[0])

    def test_a_wrong_unit_gives_an_impossible_size(self):
        out, dropped = review.plausible(values(goodwill=5000.0), BASE)
        self.assertIsNone(out["goodwill"])
        self.assertEqual(["goodwill"], dropped)


if __name__ == "__main__":
    unittest.main()
