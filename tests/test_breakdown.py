import csv
import io
import unittest
from collections import Counter
from naukri.breakdown import _export,group,render_breakdown


class BreakdownTests(unittest.TestCase):
    def test_source_credit_and_first_recorded_outcome(self):
        rows = [
            dict(status="skip", reason="Could not verify an India location.",source="Recommended / Preferences"),
            dict(status="confirmed", company="Example", source="Recommended / Handpicked for you"),
            dict(status="skip",reason="Experience range excludes the candidate.",experience="4-5",source="Search"),
            dict(status="skip",reason="Advertised pay is below the minimum.", source="Search"),
            dict(status="review",reason="Screening needs review. <script>",company="=BAD()", source="Search"),
            dict(status="review", reason="Joining availability needs confirmation.", source="Search"),
            dict(status="external",reason="Employer website", company="External",source="Search"),
        ]
        counts=Counter(map(group,rows))
        self.assertEqual(len(counts),7)
        self.assertEqual(counts["Unfinished application"],1)
        page=render_breakdown(dict(mode="daily",day="2026-12-17",items=rows),"test.csv")
        for text in ["Experience ranges excluded", "Handpicked for you", "Preferences", "test.csv", "&lt;script&gt;"]:
            self.assertIn(text,page)
        self.assertNotIn("<script>",page)
        table=list(csv.DictReader(io.StringIO(_export(rows).decode("utf-8-sig"))))
        self.assertEqual(len(table),len(rows))
        self.assertEqual(table[4]["Company"],"'=BAD()")
        self.assertEqual(table[1]["Attempted"],"Yes")

    def test_no_empty_preview_claims(self):
        page=render_breakdown(dict(mode="preview",day="2026-12-18",items=[],checked="2026-12-18T02:03:00+05:30"),"test.csv")
        self.assertIn("0 direct matches",page)
        self.assertIn("No applications were sent",page)
        self.assertNotIn("Full run report",page)
