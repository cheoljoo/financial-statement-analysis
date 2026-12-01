import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notes

SOURCE = notes.squeeze("차입금 | 18,723,576 | 1,268,982 |\n당기말 피고 소송은 706건입니다.")


class CheckTests(unittest.TestCase):
    def check(self, quote, amount=""):
        return notes.check({"quote": quote, "amount": amount}, SOURCE)

    def test_quote_and_amount_must_be_in_the_report(self):
        self.assertEqual(self.check("차입금 | 18,723,576 |", "18,723,576"), (1, ""))
        self.assertEqual(self.check("차입금 | 19,000,000 |", "19,000,000")[0], 0)
        self.assertEqual(self.check("당기말 피고 소송은 706건입니다.", "707"), (0, "금액이 인용문에 없음"))

    def test_part_of_a_number_is_not_the_amount(self):
        self.assertEqual(self.check("차입금 | 18,723,576 |", "723,576")[0], 0)

    def test_numbered_headings_split_the_notes(self):
        text = "1. 일반사항\n내용\n3. 건너뛴 번호는 본문\n2. 차입금\n내용2\n"
        self.assertEqual([name for name, _ in notes.numbered_sections(text)], ["일반사항", "차입금"])

    def test_table_rows_become_lines(self):
        self.assertIn("a | b |", notes.plain("<TABLE><TR><TD>a</TD><TD>b</TD></TR></TABLE>"))


class SectionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(notes.TABLES)

    def add(self, seq, item, verified, summary):
        self.db.execute(
            "INSERT INTO note_finding VALUES('A','r','p',?,?,'있음','높음',?,'','','인용 <b>',?,'')", (seq, item, summary, verified)
        )

    def test_only_confirmed_findings_are_shown_and_escaped(self):
        self.db.execute("INSERT INTO note_run VALUES('A','r','p','사업보고서','javascript:x','m',1,'[]',1,1,0,'2026-01-01')")
        self.add(0, "audit_matter", 1, "확인된 <script>")
        self.add(1, "contingency", 0, "지어낸 내용")
        shown = notes.section(self.db, "A")
        self.assertIn("확인된 &lt;script&gt;", shown)
        self.assertNotIn("<script>", shown)
        self.assertNotIn("href", shown)
        self.assertNotIn("지어낸 내용", shown)
        self.assertIn("뺀 결과 1건", shown)

    def test_no_reading_no_section(self):
        self.assertEqual(notes.section(self.db, "A"), "")


if __name__ == "__main__":
    unittest.main()
