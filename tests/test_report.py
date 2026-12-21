"""Synthetic report data only. No login, account reads or network traffic."""
import csv
import io
import unittest
from html.parser import HTMLParser

from naukri.report import company_csv, render, applications_csv, questions_csv, manual_review_txt


def vacancy(company, status="external", **details):
    return {"company": company, "title": "Java Developer", "source": "Recommended",
            "url": "https://www.naukri.com/job-listings-java-developer-pune-123456789001",
            "salary": "20-22 Lacs PA", "status": status, "experience": "3-5 Yrs",
            "location": "Pune", "reason": "", **details}


def sample(*items, **extra):
    return {"day": "2026-12-17", "started": "2026-12-17T02:30:12Z",
            "finished": "2026-12-17T08:06:08+05:30", "state": "complete",
            "mode": "daily", "items": list(items), "resume": "verified", "clicks": 2,
            "unique_results": 22, "sources": {"Recommended": 18, "Java": 5}, **extra}


def manual_rows(report):
    return list(csv.DictReader(io.StringIO(company_csv(report).decode("utf-8-sig"))))


class Links(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.hrefs = []
        self.feed(content)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.hrefs.append(dict(attrs)["href"])


class ReportTests(unittest.TestCase):
    def test_manual_review_keeps_all_flagged_items_and_separates_employer_sites(self):
        def job(i, company, status, **kw):
            url = f"https://www.naukri.com/job-listings-engineer-pune-90000000{i:04d}"
            return vacancy(company, status, url=url, **kw)
        data = sample(
            job(1, "Check", "uncertain", reason="Submission status unknown.", salary="₹9–12 LPA"),
            job(2, "Recruiter", "review", reason="Screening incomplete. How many years?", attempted=True),
            job(3, "Inspect", "review", reason="A higher experience requirement appears.", experience="9–12 years"),
            job(4, "Employer", "external"), job(5, "Attempt", "review", reserved=True, reason="Verify this one."),
            job(1, "Hidden duplicate", "review"), job(2, "Hidden duplicate", "external"),
            job(6, "Hidden former review", "review"), job(6, "Hidden confirmed", "confirmed"),
            job(7, "Hidden deferred", "deferred"), job(8, "Hidden skip", "skip"),
            job(9, "Hidden employer", "external", salary="10-12 LPA"))
        text = manual_review_txt(data).decode("utf-8-sig")
        self.assertIn("17 December 2026 (IST)", text)
        self.assertIn("Needs review · 4", text)
        self.assertIn("Employer-site openings · 1", text)
        self.assertIn("CHECK APPLICATION STATUS (2)", text)
        self.assertLess(text.index("CHECK APPLICATION STATUS"), text.index("UNFINISHED RECRUITER QUESTIONS"))
        self.assertLess(text.index("UNFINISHED RECRUITER QUESTIONS"), text.index("REVIEW BEFORE APPLYING"))
        self.assertLess(text.index("REVIEW BEFORE APPLYING"), text.index("APPLY ON EMPLOYER WEBSITES"))
        self.assertNotIn("Hidden", text)
        self.assertIn("Recruiter — Java Developer", text)
        self.assertIn("How many years?", text)
        self.assertIn("A higher experience requirement appears.", text)
        self.assertIn("₹9–12 LPA", text)
        self.assertIn("Attempt recorded.", text)
        for item in data["items"][:5]:
            self.assertEqual(text.count(item["url"]), 1)

    def test_manual_review_does_not_embed_unsafe_links_or_profile(self):
        row = vacancy("Demo", "review", url="https://www.naukri.com@evil.invalid/foo",
                      reason="Check this\nhttps://evil.invalid/form", secret="SECRET")
        text = manual_review_txt(sample(row, profile={"private": "SECRET"})).decode("utf-8-sig")
        self.assertIn("Listing link unavailable", text)
        self.assertNotIn("evil.invalid", text)
        self.assertNotIn("SECRET", text)
        self.assertIn("No Naukri listings were flagged", manual_review_txt(sample()).decode("utf-8-sig"))
        self.assertNotIn("evil.invalid", render(sample(), manual_review_name="https://evil.invalid/check.txt"))

    def test_daily_by_company_with_ist_times_and_confirmed_first(self):
        report = sample(vacancy("Mesa", "confirmed"), vacancy("MESA", "confirmed"),
                        vacancy("Tide", "review", reason="Confirm availability."),
                        vacancy("Oak", "uncertain", reason="Look in Applied Jobs."),
                        vacancy("Fern"), vacancy("Other preview", "eligible"))
        page = render(report)
        for value in ("Thursday, 17 December 2026", "8:00 AM – 8:06 AM IST", "Résumé upload verified",
                      "Recommended · 18", "Confirmed applications (2)", "Mesa · 2", "Review separately (1)",
                      "Check application status (1)", "Apply on company websites (1)", "Confirm availability."):
            self.assertIn(value, page)
        self.assertLess(page.index("Mesa"), page.index("Fern"))
        self.assertNotIn("Other preview", page)
        self.assertEqual([r["Company"] for r in manual_rows(report)], ["Fern"])

    def test_preview_never_implies_application_or_resume_upload(self):
        report = sample(vacancy("Coastal", "eligible"), vacancy("Hidden", "confirmed"),
                        vacancy("Atlas"), mode="preview")
        page = render(report)
        for value in ("Read only", "Eligible for direct application (1)", "Coastal", "Atlas"):
            self.assertIn(value, page)
        for value in ("Confirmed applications", "Apply attempts", "Résumé upload verified", "Hidden"):
            self.assertNotIn(value, page)

    def test_external_rows_and_flags_are_preserved_at_nondefault_floor(self):
        report = sample(vacancy("Unknown", salary="Not disclosed"),
                        vacancy("Cross", salary="18–23 LPA"), vacancy("Limit", salary="Up to 27 LPA"),
                        vacancy("Good", salary="19-23 Lacs PA"), filters={"minimum_lpa": 19})
        rows = manual_rows(report)
        self.assertEqual(len(rows), 4)
        for row, text in zip(rows, ["undisclosed", "starts below", "ceiling", "Minimum met"]):
            self.assertIn(text, row["Pay check"])
            self.assertTrue(row["Naukri listing"].startswith("https://www.naukri.com/job-listings-"))
        page = render(report)
        for row in rows[:3]:
            self.assertIn(row["Pay check"], page)

    def test_skips_ineligible_and_out_of_scope_details_in_both_formats(self):
        hidden = [vacancy(f"Blocked_{s}", s) for s in ("skip", "closed", "duplicate", "already", "unknown")]
        report = sample(*hidden, vacancy("Blocked_salary", salary="9–14 LPA"),
                        vacancy("Blocked_high", "review", experience="4–6 Yrs"),
                        vacancy("Blocked_conflict", "review", reason="A higher experience requirement appears in the listing."))
        self.assertNotIn("Blocked_", render(report))
        self.assertEqual(manual_rows(report), [])

    def test_no_untrusted_link_or_markup(self):
        bad = ["javascript:confirm(1)", "https://www.naukri.com@evil.net/job-listings-test-123456789000",
               "https://www.naukri.com.evil.net/job-listings-foo-123456789000",
               "https://www.naukri.com/job-listings-a-123456789001?sid=DO_NOT_SHARE",
               "https://www.naukri.com/job-listings-x/other-123456789001"]
        report = sample(*(vacancy('<script>"&', url=u, reason="<img src=x>") for u in bad),
                        vacancy("Good"), sources={"<iframe>": 3})
        page = render(report)
        self.assertEqual(Links(page).hrefs, ["daily.html", "https://www.naukri.com/myapply/historypage",
                                             "#companies", vacancy("Good")["url"]])
        for token in ("<script>", "<img", "<iframe>", "evil.net", "DO_NOT_SHARE"):
            self.assertNotIn(token, page)
        self.assertIn("&lt;script&gt;", page)
        self.assertTrue(all(not r["Naukri listing"] for r in manual_rows(report)[:-1]))

    def test_formula_injection_and_encoding(self):
        report = sample(vacancy(" \t=1+1", title="\n+foo", location=" -2", source="\ufeff@X",
                                reason="＝1+2", salary="₹20–25 LPA"))
        self.assertTrue(company_csv(report).startswith(b"\xef\xbb\xbf"))
        row, = manual_rows(report)
        for key in ("Company", "Role", "Location", "Source", "Notes"):
            self.assertTrue(row[key].startswith("'"))
        self.assertEqual(row["Advertised pay"], "₹20–25 LPA")

    def test_screening_answers_and_pay_flags_are_distinct_from_confirmation(self):
        data = sample(vacancy("Example", "review", salary="Not disclosed", answered=2,
                              reason="Screening needs review. What is your current CTC?"),
                      trigger="manual", answered=2)
        page = render(data)
        for text in ("Screening answers sent", "What is your current CTC?", "Unfinished recruiter questions (1)",
                     "Confirmed applications (0)", "Annual pay is undisclosed", "One-time applications"):
            self.assertIn(text, page)
        self.assertEqual(manual_rows(data), [])

    def test_screening_csv_deduplicates_without_conflating_skills(self):
        stem = "Screening needs review. "
        q = "How many years of experience do you have in "
        data = sample(vacancy("North", "review", reason=stem+q+"Java?"),
                      vacancy("South", "review", reason=stem+"Ambiguous screening controls. "+q+"core java?"),
                      vacancy("East", "review", reason=stem+q+"JavaScript?"),
                      vacancy("West", "confirmed", reason="Approved"),
                      vacancy("South", "review", reason="Salary check"))
        rows = list(csv.DictReader(io.StringIO(questions_csv(data).decode("utf-8-sig"))))
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]["Listings"],"2")
        self.assertEqual(rows[0]["Employers"],"North, South")
        self.assertEqual(rows[1]["Employers"],"East")

    def test_application_export_is_confirmed_only(self):
        report = sample(vacancy("North", "review"), vacancy("Beta", "confirmed", history_verified=True),
                        vacancy("Alpha", "confirmed"), vacancy("C", "uncertain"), vacancy("D", "external"))
        rows = list(csv.DictReader(io.StringIO(applications_csv(report).decode("utf-8-sig"))))
        self.assertEqual([r["Employer"] for r in rows], ["Alpha", "Beta"])
        self.assertEqual(rows[1]["Evidence"], "Application history")

    def test_progress_distinguishes_manual_submissions_and_unconfirmed_slots(self):
        page = render(sample(vacancy("North", "confirmed"), vacancy("North LTD", "confirmed"),
                             submission_target=50, submission_slots_used=6, other_submissions_today=3))
        for text in ("Named employers reached \u00b7 1", "Submissions \u00b7 2 of 50",
                     "Other submissions seen today \u00b7 3", "Unverified slots reserved \u00b7 1"):
            self.assertIn(text,page)

    def test_company_rotation_is_visible_in_report(self):
        page = render(sample(vacancy("Demo", "confirmed"), vacancy("Demo Ltd.", "deferred",
                            reason="Daily employer limit reached."), employer_groups_attempted=1))
        self.assertIn("Held for another day (1)", page)
        self.assertIn("Daily employer limit reached.", page)
        self.assertIn("Employer groups selected", page)
        self.assertIn("Confirmed applications (1)",page)

    def test_session_and_error_notices_even_on_empty_run(self):
        page = render({"state": "blocked", "mode": "daily", "errors": ["Session lost <test>."]})
        self.assertIn("Check your Naukri sign-in", page)
        self.assertIn("Session lost &lt;test&gt;.", page)
        self.assertIn("No submissions were verified", page)
        self.assertIn("Partial results", render(sample(state="partial", errors=["Search incomplete."])))
        self.assertEqual(manual_rows({}), [])
