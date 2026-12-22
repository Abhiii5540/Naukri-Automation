"""Score comparisons use fictional reports. No model or Naukri access required."""
import copy
import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from naukri.daily_report import update_dashboard
from naukri.storage import LocalStore


def job(company, ident, status="confirmed", rule=71, semantic=70, hybrid=68.1, source="description"):
    return dict(company=company, title="Java Developer", status=status,
                url="https://www.naukri.com/job-listings-test-" + ident,
                match=dict(rule=rule, semantic=semantic, hybrid=hybrid, source=source,
                           matched=["Java", "SQL"], gaps=["Kafka"]))


def report(*items, day="2026-12-22"):
    return dict(day=day, mode="daily", items=list(items), state="complete",
                comparison=dict(status="ready", model="MiniLM", limited=False))


class MatchDashboardTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dest = LocalStore(self.folder)

    def read(self, name="daily.html"):
        return (self.folder / name).read_text(encoding="utf-8-sig")

    def rows(self, name="2026-12-22-matches.csv"):
        return list(csv.DictReader(io.StringIO(self.read(name))))

    def test_scores_are_side_by_side_without_changing_the_original_outcomes(self):
        run = report(job("Delta", "123456789002", "skip", None, 98.1, None, "card"),
                     job("Charlie", "123456789003", "review"),
                     job("Alpha", "123456789001", rule=109, semantic=90, hybrid=94),
                     job("Beta", "123456789004", "external", 60, 80, 70))
        original = copy.deepcopy(run)
        update_dashboard(run, self.dest)
        self.assertEqual(original, run)
        daily = self.read()
        compare = self.read("2026-12-22-matches.html")
        for page in (daily, compare):
            for token in ("Rule / 109", "Semantic / 100", "Hybrid / 100",
                          "Comparison only", ">109<", ">90.0<", ">94.0<", "2026-12-22-matches.csv"):
                self.assertIn(token, page)
        self.assertIn("1 of 50 applications confirmed", daily)
        self.assertIn("3 of 4", daily)
        self.assertIn("3 with descriptions", daily)
        self.assertIn("1 from job cards", daily)
        self.assertIn("2026-12-22-matches.html", daily)
        self.assertNotIn("Delta", daily)
        self.assertIn("Delta", compare)
        self.assertIn("Kafka", compare)
        self.assertIn("Java, SQL", compare)
        self.assertIn("job-listings-test-123456789002", compare)
        self.assertIn("Company website", compare)
        self.assertIn('id="show-Confirmed"', compare)
        self.assertIn('class="Skipped"', compare)
        rows = self.rows()
        self.assertEqual([r["Employer"] for r in rows], ["Alpha", "Beta", "Charlie", "Delta"])
        self.assertEqual(rows[-1]["Rule / 109"], "")
        self.assertEqual(rows[-1]["Semantic / 100"], "98.1")
        self.assertEqual(rows[-1]["Hybrid / 100"], "")
        self.assertEqual(rows[-1]["Text compared"], "Job card snippet")

    def test_title_only_legacy_and_zero_scores(self):
        partial = report(job("Draft", "123456789000", "confirmed", None, 0, None, "title"),
                         dict(status="deferred", title="Deferred"))
        partial["comparison"]["limited"] = True
        update_dashboard(partial, self.dest)
        self.assertIn("Historical estimate", self.read())
        self.assertIn("Similarity uses titles only", self.read())
        self.assertEqual(self.rows()[0]["Score basis"], "Historical estimate")
        self.assertIn("0 of 2", self.read())
        self.assertIn("1 from titles only", self.read())
        self.assertIn("Title only", self.read("2026-12-22-matches.html"))
        self.assertEqual([r["Semantic / 100"] for r in self.rows()], ["0", ""])
        self.assertIn(">0.0<", self.read())
        update_dashboard(dict(report(day="2026-12-23"), comparison=None), self.dest)
        self.assertIn("2026-12-22-matches.html", self.read())
        self.assertNotIn("2026-12-23-matches.html", self.read())
        self.assertNotIn("Hybrid / 100", self.read())

    def test_previews_and_older_days_leave_the_latest_run_alone(self):
        update_dashboard(report(job("Latest", "123456789012")), self.dest)
        daily = self.read()
        update_dashboard(dict(report(day="2026-12-23"), mode="preview"), self.dest)
        self.assertEqual(daily, self.read())
        self.assertFalse((self.folder / "2026-12-23-matches.csv").exists())
        update_dashboard(report(day="2026-12-16"), self.dest)
        self.assertIn("Latest", self.read())
        self.assertIn(">68.1<", self.read())
        self.assertIn("2026-12-22-matches.html", self.read())
        self.assertIn("2026-12-16-matches.html", self.read())

    def test_unsafe_content_and_missing_model(self):
        unsafe = job("=HYPERLINK()", "123456789012")
        unsafe.update(title="<b>Fake</b>", url="https://evil.invalid", reason="\t+CMD",
                      resume_text="secret resume", description="private job description")
        unsafe["match"].update(gaps=["@DANGER"], matched=["<script>"], rule=999, hybrid=float("nan"))
        run = report(unsafe)
        update_dashboard(run, self.dest)
        page = self.read("2026-12-22-matches.html")
        for token in ("<script>", "evil.invalid", "<b>Fake", "secret resume", "private job description"):
            self.assertNotIn(token, page)
            self.assertNotIn(token, self.read())
        self.assertIn("&lt;script&gt;", page)
        row, = self.rows()
        self.assertEqual(row["Naukri listing"], "")
        self.assertEqual(row["Employer"], "'=HYPERLINK()")
        self.assertEqual(row["Reason"], "'+CMD")
        self.assertEqual(row["Skills not found in résumé text"], "'@DANGER")
        self.assertEqual(row["Rule / 109"], "")
        self.assertEqual(row["Hybrid / 100"], "")
        run["comparison"] = dict(status="unavailable", reason="Missing <files>")
        update_dashboard(run, self.dest)
        self.assertIn("Missing &lt;files&gt;", self.read())
        self.assertNotIn("2026-12-22-matches.html", self.read())

    def test_locked_csv_and_export_failure_keep_normal_dashboard(self):
        def locked(key, data, *args, **kwargs):
            if key.endswith("-matches.csv"):
                raise PermissionError("locked")
            return put(key, data, *args, **kwargs)
        put = self.dest.put
        run = report(job("Acme", "123456789000"))
        with patch.object(self.dest, "put", locked):
            update_dashboard(run, self.dest)
        self.assertIn("2026-12-22-matches-new.csv", self.read())
        self.assertIn("2026-12-22-matches-new.csv", self.read("2026-12-22-matches.html"))
        with patch("naukri.daily_report.publish_comparison", side_effect=OSError("private path")):
            update_dashboard(run, self.dest)
        self.assertIn("Score comparison unavailable", self.read())
        self.assertIn("1 of 50 applications confirmed", self.read())
        self.assertNotIn("private path", self.read())
        self.assertEqual(len(self.rows("daily-summary.csv")), 1)
