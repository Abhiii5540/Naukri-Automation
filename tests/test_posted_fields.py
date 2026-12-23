"""Posting labels from offline Naukri UI fixtures. No application actions."""
import os
import sys
import unittest
from dataclasses import replace
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

from naukri.models import Job
from naukri.site import BASE, Naukri


PATH = "/job-listings-java-developer-acme-000000000001"
STAMP = "2026-12-21T09:30:00+05:30"


class PostedFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        channel = os.environ.get("NAUKRI_BROWSER_CHANNEL") or None
        try:
            cls.browser = pw.chromium.launch(channel=channel)
        except Error:
            if channel or sys.platform != "win32":
                raise
            cls.browser = pw.chromium.launch(channel="chrome")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        context = self.browser.new_context(offline=True, service_workers="block")
        self.addCleanup(context.close)
        self.html = {}

        def serve(route):
            data = self.html.get(urlsplit(route.request.url).path)
            if data:
                route.fulfill(body=data, content_type="text/html; charset=utf-8")
            else:
                route.abort()

        context.route("**/*", serve)
        self.site = Naukri(context, timeout_ms=1500)

    def test_search_reads_each_card_and_ignores_other_activity(self):
        fields = [
            '<span class="job-post-day">2 days ago</span>',
            '<span class="jobPost">1d ago</span>',
            f'<time datetime="{STAMP}">Yesterday</time>',
            '<div class="job-desc"><span>Posted today</span></div>'
            '<span class="job-post-day" hidden>Today</span>'
            f'<div>Recruiter last active <time datetime="{STAMP}">1h ago</time></div>',
            '<footer><span>3 hrs ago</span></footer>',
            '<div>Recruiter active <span>Yesterday</span></div>',
        ]
        self.html["/java-jobs"] = '<span class="job-post-day">Just now</span>' + ''.join(
            f'<div class="srp-jobtuple-wrapper"><a class="title" href="{PATH[:-1]}{i}">'
            f'Java Developer</a><a class="comp-name">Acme</a>{label}</div>'
            for i, label in enumerate(fields))
        cards = list(self.site.search("Java", 1))
        self.assertEqual([card.posted for card in cards], ["2 days ago", "1d ago", STAMP, "", "3 hrs ago", ""])

    @patch("naukri.site._REC_TABS", ("Handpicked for you",))
    def test_recommendations_use_their_own_posting_label(self):
        self.html["/mnjuser/recommendedjobs"] = f"""
        <main class="recommended-jobs-page">
          <div class="tab-list"><button class="tab-list-item tab-list-active">Handpicked for you (1)</button></div>
          <article class="jobTuple" data-job-id="{PATH.rsplit('-', 1)[-1]}">
            <a class="jt-title-link" href="{PATH}">Java Developer</a>
            <div class="companyInfo"><span class="subTitle">Acme</span></div>
            <span class="postedDate">Posted 23h ago</span>
          </article>
        </main>"""
        self.assertEqual([card.posted for card in self.site.recommended()], ["23h ago"])

    def test_details_keep_card_fallback_and_aging_is_not_a_job_change(self):
        card = Job(url=BASE + PATH, title="Java Developer", company="Acme", posted="2d ago")
        page = """
        <section class="styles_jd-header-container__x"><h1>Java Developer</h1>
            <div class="styles_jd-header-comp-name__x"><a>Acme</a></div>
            STATS
            <button id="apply-button">Apply</button>
        </section>
        <div class="job-desc">Develop Java apps.</div>
        <div class="posted">Just now</div>"""
        self.html[PATH] = page.replace("STATS", "")
        self.assertEqual(self.site.details(card).posted, "2d ago")
        self.html[PATH] = page.replace("STATS", """
          <div><div><span>Posted:</span> <span>47 hours ago</span></div>
               <div>Openings: 5</div></div>""")
        job = self.site.details(card)
        self.assertEqual(job.posted, "47 hours ago")
        self.assertEqual(job, replace(job, posted="48 hours ago"))
        self.assertNotEqual(job, replace(job, title="Different role"))

    def test_current_header_reads_own_date_and_ignores_suggested_jobs(self):
        card = Job(url=BASE + PATH, title="Java Developer", company="Acme", posted="4 days ago")
        page = """
        <section class="styles_job-header-container___x"><h1>Java Developer</h1>
          <div class="styles_jhc__comp-name__x"><a>Acme</a></div>
          <div class="styles_jhc__bottom__x"><div class="styles_jhc__jd-stats__x">
            STATS
            <span>Openings: 10</span><span>Applicants: 100+</span>
          </div><button id="apply-button">Apply</button></div>
        </section>
        <div class="job-desc">Develop Java apps.</div>
        <aside>
          <div class="styles_SJC__posted-date__x">Posted <span>19 days ago</span></div>
          <section class="styles_job-header-container___x">
            <h1>Another job</h1><span>Posted: Just now</span>
          </section>
        </aside>"""
        stats = '<span class="styles_jhc__stat__x">Posted: <span>2 weeks ago</span></span>'
        self.html[PATH] = page.replace("STATS", stats)
        self.assertEqual(self.site.details(card).posted, "2 weeks ago")
        self.html[PATH] = page.replace("STATS", "")
        self.assertEqual(self.site.details(card).posted, "4 days ago")
        self.assertEqual(self.site.details(replace(card, posted="")).posted, "")
