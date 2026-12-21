"""Offline tests for date selection, totals and cross-checking without a Naukri login."""
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from naukri.__main__ import publish
from naukri.storage import LocalStore


def job(company, ident, status="confirmed"):
    return dict(company=company, title="Java API Developer", salary="Not disclosed", experience="3-5 Yrs",
                status=status, history_verified=True, url="https://www.naukri.com/job-listings-java-" + ident)


def report(day, *items, **changes):
    return dict(dict(day=day, mode="daily", items=list(items), clicks=3,
                     started=day + "T02:30:00Z", state="complete", submission_target=50,
                     resume="verified", observed_today=["888888888888"], resume_hash="SECRET"), **changes)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def totals(self, name="daily-summary.csv"):
        text = (self.path / name).read_text(encoding="utf-8-sig")
        return list(csv.DictReader(io.StringIO(text)))

    def page(self):
        return (self.path / "daily.html").read_text(encoding="utf-8")

    def test_only_successful_jobs_contribute_to_target(self):
        publish(report("2026-12-17", job("Atlas", "123456789001"), job("Atlas Ltd", "023456789002"),
                       job("Nova", "123456789003", "external"), job("Test", "123456789004", "review"),
                       job("Past", "123456789005", "already"), job("Unknown", "123456789006", "uncertain"),
                       prior_history_excluded=48, other_submissions_today=1, clicks=4), self.path)
        row, = self.totals()
        self.assertEqual(row["Start (IST)"], "8:00 AM")
        self.assertEqual(row["Confirmed by app"], "2")
        self.assertEqual(row["Named employers"], "1")
        self.assertEqual(row["Prior submissions excluded"], "48")
        self.assertEqual(row["Other history entries"], "1")
        self.assertEqual(row["Company site roles"], "1")
        self.assertEqual(row["Run result"], "Below target")
        page = self.page()
        for content in ["2 of 50 applications confirmed", "023456789002", "Applies on Naukri",
                        "2026-12-17-applications.csv", "daily-summary.csv"]:
            self.assertIn(content, page)
        for token in ["888888888888", "SECRET", "123456789004", "123456789005", "123456789006"]:
            self.assertNotIn(token, page)
        exported = self.totals("2026-12-17-applications.csv")
        self.assertEqual([v["Job ID"] for v in exported], ["123456789001", "023456789002"])

    def test_same_date_replaces_old_count_preview_leaves_both_days_alone(self):
        publish(report("2026-12-16"), self.path)
        publish(report("2026-12-17", state="blocked"), self.path)
        self.assertIn("Stopped", self.page())
        publish(report("2026-12-17", job("Acme", "123456789001")), self.path)
        page = self.page()
        publish(report("2026-12-18", mode="preview"), self.path)
        self.assertEqual(page, self.page())
        self.assertIn("1 of 50 applications confirmed", page)
        self.assertIn("Acme", page)
        self.assertEqual([(x["Date (IST)"], x["Confirmed by app"]) for x in self.totals()],
                         [("2026-12-17", "1"), ("2026-12-16", "0")])

    def test_handling_locks_and_unsafe_content(self):
        real_put = LocalStore.put
        def excel(store, key, data, *args, **kwargs):
            if key == "daily-summary.csv":
                raise PermissionError("Excel lock")
            return real_put(store, key, data, *args, **kwargs)
        row = job("<script>", "123456789000")
        row["url"] = "https://example.org/123456789000"
        with patch.object(LocalStore, "put", excel):
            publish(report("2026-12-17", row, errors=["<b>Oops</b>"], history_note="<img src=x>"), self.path)
        self.assertIn("daily-summary-new.csv", self.page())
        self.assertEqual(len(self.totals("daily-summary-new.csv")), 1)
        self.assertIn("&lt;script&gt;", self.page())
        for token in ["<script>", "example.org", "<img src=x>", "<b>Oops"]:
            self.assertNotIn(token, self.page())

    def test_rebuilding_older_day_keeps_last_run_on_dashboard(self):
        publish(report("2026-12-17", job("Most recent", "123456789001")), self.path)
        publish(report("2026-12-16", quota_reached=True), self.path)
        self.assertIn("Most recent", self.page())
        self.assertIn("Naukri limit reached", self.page())
        self.assertEqual(self.totals()[0]["Date (IST)"], "2026-12-17")

    def test_same_day_catchup_shows_two_sessions_and_one_daily_total(self):
        morning = report("2026-12-17", job("Acme", "123456789001"), job("Beta", "123456789002"),
                         finished="2026-12-17T08:54:00+05:30")
        publish(morning, self.path)
        combined = dict(morning, morning_finished=morning["finished"], morning_confirmed=2,
                        catchup_started="2026-12-17T17:40:00Z", finished="2026-12-17T17:52:00Z",
                        morning_errors=["Earlier <issue>."], other_submissions_today=1,
                        history_note="Another entry outside the runs.", clicks=5,
                        items=morning["items"] + [job("Onyx", "123456789003"), job("Oak", "123456789004", "review")])
        publish(combined, self.path)
        row, = self.totals()
        self.assertEqual(row["Confirmed by app"], "3")
        self.assertEqual(row["Morning confirmed"], "2")
        self.assertEqual(row["Catch-up confirmed"], "1")
        self.assertEqual(row["Named employers"], "3")
        self.assertEqual(row["Other history entries"], "1")
        self.assertEqual(row["Morning end (IST)"], "8:54 AM")
        self.assertEqual(row["Catch-up start (IST)"], "11:10 PM")
        for page in [self.page(), (self.path / "2026-12-17.html").read_text(encoding="utf-8")]:
            self.assertIn("Morning · 8:00 AM – 8:54 AM IST · 2 confirmed", page)
            self.assertIn("Catch-up · 11:10 PM – 11:22 PM IST · 1 confirmed", page)
            self.assertNotIn("8:00 AM – 11:22 PM", page)
            self.assertIn("Confirmed applications (3)", page)
            self.assertEqual(page.count("Another entry outside the runs."), 1)
            self.assertIn("Earlier &lt;issue&gt;.", page)

    def test_old_index_and_zero_catchup_on_an_older_day(self):
        publish(report("2026-12-16"), self.path)
        path = self.path / "index" / "days.json"
        old = json.loads(path.read_text(encoding="utf-8"))
        old["2026-12-16"].pop("morning_note", None)
        path.write_text(json.dumps(old), encoding="utf-8")
        publish(report("2026-12-17", job("Acme", "123456789001"),
                       morning_finished="2026-12-17T08:54:00+05:30", morning_confirmed=1,
                       catchup_started="2026-12-17T17:40:00Z", finished="2026-12-17T17:52:00Z"), self.path)
        publish(report("2026-12-18"), self.path)
        latest, combined, prior = self.totals()
        self.assertEqual(latest["Catch-up confirmed"], "")
        self.assertEqual(combined["Catch-up confirmed"], "0")
        self.assertEqual(prior["Catch-up confirmed"], "")
        self.assertIn("Catch-up · 0", self.page())
