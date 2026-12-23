"""Browser contract tests. Playwright runs offline and every navigation is fulfilled locally."""

import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

from naukri.models import Blocked, Job, LoginRequired, SiteError
from naukri.site import BASE, PROFILE, Naukri


URL = BASE + "/job-listings-java-developer-acme-hyderabad-3-to-5-years-000000000001"
CARD = f"""
<div class="srp-jobtuple-wrapper">
 <h2><a class="title" href="{URL}?sid=tracking">Java Developer</a></h2>
 <a class="comp-name">Acme</a>
 <span class="locWdth">Hyderabad</span><span class="expwdth">3-5 Yrs</span>
 <span class="sal-wrap"><span title="18-24 Lacs PA">18-24</span></span>
 <ul class="tags-gt"><li>Java</li><li>Spring Boot</li></ul>
</div>
"""
DETAIL = """
<section class="styles_jd-header-container__x">
 <h1 class="styles_jd-header-title__x">Java Developer</h1>
 <div class="styles_jd-header-comp-name__y"><a>Acme</a></div>
 <div class="styles_jhc__loc__x">Hyderabad</div>
 <div class="styles_jhc__exp-salary-container__xyz">
   <div class="styles_jhc__exp__x">3 - 5 years</div>
   <div class="styles_jhc__salary__x">20-24 Lacs PA</div>
 </div>
 <button id="apply-button" onclick="window.calls++; ACTION">Apply</button>
</section>
<div class="styles_JDC__dang-inner-html__a">Develop in Java and Spring Boot.</div>
<script>window.calls = 0;</script>
"""

RECOMMENDATIONS = """
<main class="recommended-jobs-page">
 <div class="tab-list"></div>
 <fieldset class="sim-jobs-select-group"></fieldset>
 <button onclick="window.unsafe++">Apply</button>
</main>
<script>
window.unsafe = 0;
const labels=['Applies', 'Handpicked for you', 'Profile', 'Preferences', 'You might like'];
const card = n => {
  const id = '01010100000' + n;
  return '<article class="jobTuple" data-job-id="'+id+'">' +
    '<input type="checkbox" onclick="window.unsafe++">' +
    '<p class="title" title="Java Developer"><a class="jt-title-link" href="/job-listings-java-acme-'+
    id+'?from=rec">Java Developer</a></p>' +
    '<div class="companyInfo"><span class="companyWrapper"><button class="subTitle" title="Example">Ex...</button>' +
    '<button class="subTitle">Hiring for another company</button></span></div>' +
    '<ul class="job-desc"><li class="experience"><span class="ellipsis">3-5 yrs</span></li>' +
    '<li class="location"><span class="ellipsis">Pune</span></li>' +
    '<li class="salary"><span class="ellipsis" title="20-24 Lacs PA">20-24</span></li></ul>' +
    '<div class="job-description"><span>Backend development</span></div><ul class="tags"><li>Java</li></ul>' +
    (n === 4 ? '<button onclick="window.unsafe++">Apply on company site</button>' : '') + '</article>';
};
labels.forEach((label,i) => {
  const btn = document.createElement('button');
  btn.className = 'tab-list-item';
  btn.textContent = label + ' (2)';
  btn.onclick = function() {
    document.querySelectorAll('.tab-list-item').forEach(b => b.classList.remove('tab-list-active'));
    btn.classList.add('tab-list-active');
    setTimeout(() => { document.querySelector('fieldset').innerHTML = card(i)+card(9); }, 55);
  };
  document.querySelector('.tab-list').appendChild(btn);
});
document.querySelector('.tab-list-item').click();
</script>
"""


def profile(action="document.querySelector('#toast').textContent = 'Resume uploaded successfully'"):
    return f"""
    <div class="fullname">Demo Candidate</div>
    <div id="lazyAttachCV">
     <span class="resume-name-inline"><span class="truncate exten">resume.pdf</span></span>
     <input hidden id="attachCV" type="file" onchange="{action}">
    </div>
    <div id="toast" class="success-message-container"></div>
    """


class SiteTests(unittest.TestCase):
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
        ctx = self.browser.new_context(offline=True, service_workers="block")
        self.addCleanup(ctx.close)
        self.pages = {
            urlsplit(PROFILE).path: profile(),
            "/java-developer-jobs": CARD,
            urlsplit(URL).path: DETAIL.replace("ACTION", "this.textContent='Applied'"),
        }
        self.hits = []

        def serve(route):
            self.hits.append(route.request.url)
            page = self.pages.get(urlsplit(route.request.url).path)
            if page is None:
                route.abort()
            else:
                route.fulfill(content_type="text/html; charset=utf-8", body=page)

        ctx.route("**/*", serve)
        self.site = Naukri(ctx, timeout_ms=1200)
        # A busy CI host can delay a routed navigation. Keep short UI polling
        # deadlines but allow longer for the local fixture page to load.
        for page in ctx.pages:
            page.set_default_navigation_timeout(10000)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdf = Path(tmp.name) / "resume.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def load_job(self, action="this.textContent='Applied'"):
        self.site.check_profile("Demo Candidate")
        self.site.refresh_resume(self.pdf)
        self.pages[urlsplit(URL).path] = DETAIL.replace("ACTION", action)
        return self.site.details(next(self.site.search("Java Developer", 1)))

    def test_today_history_checks_id_dates_visibility_and_account(self):
        path = "/myapply/historypage"
        header = "<title>Application History | Naukri</title>"
        def listing(label, url, attr=""):
            return (f'<div class="jdTupleContainer" {attr}><a class="jdTitle" href="{url}">Java</a>'
                    f'<div>{label}</div></div>')
        self.pages[path] = (header + listing("Application sent today", URL) * 2
                            + listing("Application sent yesterday", URL[:-1]+"3")
                            + listing("Application sent today", URL[:-1]+"4", "hidden")
                            + listing("Recruiter last active today", URL[:-1]+"5")
                            + listing("Applied today", URL[:-1]+"6")
                            + listing("This is a web job (Posted on external site)", URL[:-1]+"7"))
        with self.assertRaises(Blocked):
            self.site.sent_today()
        self.site.check_profile("Demo Candidate")
        self.assertEqual(self.site.sent_today(), {"000000000001", "000000000006"})
        self.assertEqual(self.site.external_history, {"000000000007"})
        self.pages[path] = header + listing("Application sent today", "https://example.org/123456789012")
        with self.assertRaises(SiteError):
            self.site.sent_today()
        self.pages[path] = header + "<p>No applications yet</p>"
        self.assertEqual(self.site.sent_today(), set())

    def test_description_preserves_sections_and_separates_skill_chips(self):
        card = next(self.site.search("Java Developer", 1))
        description = """
            <h3>Requirements</h3><ul><li>Strong   Python skills</li><li>SQL</li></ul>
            <span hidden>Hidden skill</span>
            <h3>Nice to have</h3><p>Azure<br>React</p>"""
        tags = '<div class="styles_key-skills__x"><a>Java</a><a>Kafka</a></div>'
        for layout in (f'<div class="job-desc-container">{description}{tags}</div>',
                       f'<div class="styles_JDC__dang-inner-html__a">{description}</div>{tags}'):
            with self.subTest(layout=layout):
                self.pages[urlsplit(URL).path] = DETAIL.replace(
                    '<div class="styles_JDC__dang-inner-html__a">Develop in Java and Spring Boot.</div>', layout)
                job = self.site.details(card)
                self.assertEqual(job.description, "Requirements\nStrong Python skills\nSQL\nNice to have\nAzure\nReact")
                self.assertEqual(job.skills, "Java, Kafka")
                self.assertEqual(self.site.listing.evaluate("window.calls"), 0)
        self.site.listing.locator("[class*='dang-inner-html']").evaluate(
            "element => element.replaceChildren(document.querySelector('[class*=key-skill]'))")
        empty = self.site._read(card)
        self.assertEqual((empty.description, empty.status), ("", "unknown"))
        self.site.listing.locator("[class*='dang-inner-html']").evaluate(
            """element => element.innerHTML = '<div class="keySkills">Java</div><p>JavaScript only</p>'""")
        self.assertEqual(self.site._read(card).description, "JavaScript only")

    def test_inline_skills_and_changed_walkin_schedule(self):
        job = self.load_job()
        self.site.listing.evaluate("""() => document.body.insertAdjacentHTML("beforeend",
            '<div class="styles_key-skills__xx"><a>Java Script</a><a>Type Script</a></div>' +
            '<div class="styles_walkin-details__xx">12 May 2028</div>')""")
        changed = self.site._read(self.site._card)
        self.assertEqual(changed.skills, "Java Script, Type Script")
        self.assertEqual(changed.event, "12 May 2028")
        self.assertNotEqual(job, replace(job, event=changed.event))
        self.assertEqual(self.site.apply(job).status, "review")
        self.assertEqual(self.site.listing.evaluate("window.calls"), 0)

    def test_age_is_read_again_before_the_click(self):
        job = self.load_job()
        self.site.posting_allowed = lambda current: current.posted != "8 days ago"
        self.site.listing.locator("h1").evaluate(
            "h => h.insertAdjacentHTML('afterend', '<span class=posted>8 days ago</span>')")
        self.assertIn("Posting age", self.site.apply(job).reason)
        self.assertEqual(self.site.listing.evaluate("window.calls"), 0)

    def test_history_keeps_paging_past_50_labels_and_mixed_activity(self):
        self.site.check_profile("Demo Candidate")
        self.pages["/myapply/historypage"] = """
        <title>Application History</title>
        <style>.jdTupleContainer {height: 120px}</style>
        <body><script>
        function listing(n, label = "Application sent today") {
            const row = document.createElement("div");
            row.className = "jdTupleContainer";
            row.dataset.jobid = String(100000000000 + n);
            row.innerHTML = '<a class="jdTitle">Java</a><div>' + label + '</div>';
            document.body.appendChild(row);
        }
        for (let n = 0; n < 50; n++) listing(n);
        let batch = 0;
        window.addEventListener("scroll", () => {
            if (window.scrollY + innerHeight < document.body.scrollHeight - 10) return;
            if (++batch === 1) {
                listing(50, "Application viewed 2 hours ago");
                listing(51, "Application shortlisted yesterday");
                listing(52, "Application sent yesterday");
                listing(53, "Posted on external site");
                listing(54);
            } else if (batch === 2) {
                listing(55, "Applied today");
            }
        });
        </script></body>"""
        expected = {str(100000000000 + n) for n in range(50)}
        self.assertEqual(self.site.sent_today(), expected | {"100000000054", "100000000055"})
        self.assertEqual(self.site.external_history, {"100000000053"})

    def test_expired_window_leaves_resume_input_empty(self):
        self.site.check_profile("Demo Candidate")
        self.site.expired = lambda: True
        with self.assertRaises(Blocked):
            self.site.refresh_resume(self.pdf)
        self.assertEqual(self.site.profile.locator("#attachCV").evaluate("e=>e.files.length"), 0)

    def test_expired_window_leaves_apply_button_untouched(self):
        job = self.load_job()
        self.site.expired = lambda: True
        self.assertEqual(self.site.apply(job).status, "review")
        self.assertEqual(self.site.listing.evaluate("window.calls"), 0)

    def test_verified_upload_and_single_application(self):
        self.assertEqual(self.site.check_profile("demo CANDIDATE"), "resume.pdf")
        self.assertIn("matching attached PDF", self.site.refresh_resume(self.pdf))
        self.assertEqual(self.hits.count(PROFILE), 2)
        cards = list(self.site.search("Java Developer", 2))
        self.assertEqual(len(cards), 1)
        self.assertEqual((cards[0].url, cards[0].salary), (URL, "18-24 Lacs PA"))
        self.assertIn("sortBy=f", self.hits[-1])
        job = self.site.details(cards[0])
        self.assertEqual((job.status, job.salary, job.experience), ("direct", "20-24 Lacs PA", "3 - 5 years"))
        self.assertIn("Spring Boot", job.description)
        self.assertEqual(self.site.apply(job).status, "confirmed")
        self.assertEqual(self.site.apply(job).status, "review")
        self.assertEqual(self.site.listing.evaluate("window.calls"), 1)

    def test_experience_search_parameter_matches_whole_year_slider(self):
        from urllib.parse import parse_qs
        list(self.site.search("Java Developer",1,whole_years=3))
        self.assertEqual(parse_qs(urlsplit(self.hits[-1]).query)["experience"],["3"])
        with self.assertRaises(ValueError):
            list(self.site.search("Java Developer",1,whole_years=3.5))

    def test_deeper_experience_search(self):
        self.pages["/java-developer-jobs-3"]=CARD
        list(self.site.search("Java Developer", 1, whole_years=3, first_page=3))
        self.assertIn("/java-developer-jobs-3?",self.hits[-1])
        self.assertIn("&experience=3",self.hits[-1])

    def test_salary_filters_use_normal_repeated_sidebar_parameters(self):
        from urllib.parse import parse_qs
        cards = list(self.site.search("Java Developer", 1, salary_bands=True))
        self.assertEqual(cards[0].salary, "18-24 Lacs PA")
        self.assertEqual(parse_qs(urlsplit(self.hits[-1]).query)["ctcFilter"],
                         ["15to25", "25to50", "50to75"])

    def test_new_resume_layout(self):
        self.pages[urlsplit(PROFILE).path] = """
          <h1 class="styles_fullname__xyz">Demo Candidate</h1>
          <div class="styles_resume-name-inline__xyz">
            <div class="truncate styles_exten__xyz">resume.pdf</div>
          </div>
          <input id="attachCV" type="file">
        """
        self.assertEqual(self.site.check_profile("Demo Candidate"), "resume.pdf")

    def test_wrong_account_wrong_file_and_sign_in(self):
        with self.assertRaises(Blocked):
            self.site.check_profile("Someone Else")
        self.site.check_profile("Demo Candidate")
        with self.assertRaises(Blocked):
            self.site.refresh_resume(self.pdf.with_name("another.pdf"))
        self.assertEqual(self.site.profile.locator("#attachCV").evaluate("e=>e.files.length"), 0)
        for challenge in ["<input type=password>", "Verify you are human", "Enter OTP", "Daily quota reached"]:
            self.pages[urlsplit(PROFILE).path] = f"<p>{challenge}</p>" + profile()
            with self.subTest(challenge=challenge), self.assertRaises(Blocked):
                self.site.check_profile("Demo Candidate")

    def test_stale_success_is_not_proof(self):
        self.pages[urlsplit(PROFILE).path] = profile("").replace(
            'class="success-message-container">', 'class="success-message-container">Resume uploaded successfully'
        )
        self.site.check_profile("Demo Candidate")
        with self.assertRaises(Blocked):
            self.site.refresh_resume(self.pdf)

    def test_duplicate_bad_links_and_pagination(self):
        other_url = URL[:-1] + "2"
        self.pages["/java-developer-jobs"] = (
            CARD + CARD.replace(BASE, "https://www.naukri.com.invalid") + "<a>Next</a>"
        )
        self.pages["/java-developer-jobs-2"] = CARD + CARD.replace(URL, other_url)
        jobs = list(self.site.search("Java Developer", 3))
        self.assertEqual([j.url for j in jobs], [URL, other_url])
        self.assertEqual(len(self.hits), 2)
        with self.assertRaises(SiteError):
            self.site.details(Job(url="https://www.naukri.com.invalid/fake"))

    def test_recommended_five_tabs_repeated_links_and_untouched_controls(self):
        self.pages["/mnjuser/recommendedjobs"] = RECOMMENDATIONS
        self.site.results.set_default_timeout(5000)
        self.site.recommendation_tabs["123456789012"] = "Previous visit"
        jobs, tabs = [], []
        for job in self.site.recommended():
            jobs.append(job)
            tabs.append(self.site.recommendation_tabs[job.url.rsplit("-", 1)[-1]])
        self.assertEqual([j.url[-1] for j in jobs], ["1", "9", "0", "3", "4", "2"])
        self.assertEqual(tabs, ["Handpicked for you", "Handpicked for you", "Applies",
                                "Preferences", "You might like", "Profile"])
        self.assertEqual(len(self.site.recommendation_tabs), 6)
        self.assertEqual(self.site.recommendation_tabs["010101000009"], "Handpicked for you")
        self.assertEqual(jobs[0], Job(
            url=BASE + "/job-listings-java-acme-010101000001", title="Java Developer", company="Example",
            location="Pune", experience="3-5 yrs", salary="20-24 Lacs PA",
            description="Backend development", skills="Java"))
        self.assertEqual(jobs[-2].status, "external")
        self.assertEqual(self.site.results.evaluate("window.unsafe"), 0)
        self.assertEqual(self.hits, [BASE + "/mnjuser/recommendedjobs"])

    def test_four_tabs_handpicked_already_selected_and_profile_absent(self):
        self.pages["/mnjuser/recommendedjobs"] = RECOMMENDATIONS.replace(
            "'Applies', 'Handpicked for you', 'Profile', 'Preferences', 'You might like'",
            "'Handpicked for you', 'Applies', 'Preferences', 'You might like'")
        self.site.results.set_default_timeout(5000)
        jobs = list(self.site.recommended())
        self.assertEqual([j.url[-1] for j in jobs], ["0", "9", "1", "2", "3"])
        self.assertEqual(list(self.site.recommendation_tabs.values()),
                         ["Handpicked for you", "Handpicked for you", "Applies", "Preferences", "You might like"])
        self.assertEqual(self.site.results.evaluate("window.unsafe"), 0)

    def test_ambiguous_feed_preserves_other_recommendations_and_reports_problem(self):
        self.pages["/mnjuser/recommendedjobs"] = RECOMMENDATIONS.replace(
            "document.querySelector('.tab-list-item').click();",
            """document.querySelector('.tab-list-item').click();
            document.querySelector('.tab-list').insertAdjacentHTML('beforeend',
                '<button class="tab-list-item" onclick="window.unsafe++">Preferences</button>');"""
        ).replace("You might like", "You must like")
        self.site.results.set_default_timeout(5000)
        jobs = []
        with self.assertRaisesRegex(SiteError, "ambiguous.*Preferences"):
            jobs.extend(self.site.recommended())
        self.assertEqual([j.url[-1] for j in jobs], ["1", "9", "0", "4", "2"])
        self.assertEqual(self.site.recommendation_tabs["010101000004"], "You might like")
        self.assertEqual(self.site.results.evaluate("window.unsafe"), 0)

    def test_quota_on_recommendation_switch_stops_before_other_tabs(self):
        self.pages["/mnjuser/recommendedjobs"] = RECOMMENDATIONS.replace(
            "btn.onclick = function() {",
            """btn.onclick = function() {
                if (label === 'Preferences') document.body.insertAdjacentHTML('beforeend', '<p>Daily quota reached</p>');
                if (label === 'You might like' || label === 'Profile') window.unsafe++;""")
        self.site.results.set_default_timeout(5000)
        jobs = []
        with self.assertRaisesRegex(Blocked, "quota"):
            jobs.extend(self.site.recommended())
        self.assertEqual([j.url[-1] for j in jobs], ["1", "9", "0"])
        self.assertEqual(self.site.results.evaluate("window.unsafe"), 0)

    def test_untrusted_or_empty_recommendations_and_login_wall(self):
        path = "/mnjuser/recommendedjobs"
        for page in [RECOMMENDATIONS.replace('href="/job-', 'href="https://untrusted.invalid/job-'),
                     RECOMMENDATIONS.replace(" (2)", " (0)")]:
            self.pages[path] = page
            with self.assertRaises(SiteError):
                list(self.site.recommended())
        self.pages[path] = "<p>Enter OTP</p>"
        with self.assertRaises(Blocked):
            list(self.site.recommended())

    def test_login_prompt_only_for_a_real_sign_in_requirement(self):
        path = urlsplit(PROFILE).path
        for body in ("Your session has expired", "Please log in again", '<input type="password">',
                     '<div id="login-layer">Login</div>'):
            self.pages[path] = body
            with self.assertRaises(LoginRequired):
                self.site.check_profile("Test")
        for body in ("Too many requests", "Access denied", "Verify you are human", "Enter OTP",
                     'Daily quota reached<input type="password">'):
            self.pages[path] = body
            with self.assertRaises(Blocked) as result:
                self.site.check_profile("Test")
            self.assertNotIsInstance(result.exception, LoginRequired)

    def test_quota_stops_even_if_message_appears_after_click(self):
        self.pages["/mnjuser/recommendedjobs"] = "<p>Daily quota of jobs exceeded.</p>"
        with self.assertRaisesRegex(Blocked, "quota"):
            list(self.site.recommended())
        job = self.load_job("document.body.innerHTML='<p>You have applied to 50 jobs today.</p>'")
        with self.assertRaisesRegex(Blocked, "quota"):
            self.site.apply(job)
        self.assertEqual(self.site.listing.evaluate("window.calls"), 1)

    def test_suggested_employer_site_does_not_hide_direct_apply(self):
        self.pages[urlsplit(URL).path] = DETAIL + "<aside><button>Apply on company website</button></aside>"
        job = self.site.details(next(self.site.search("Java Developer", 1)))
        self.assertEqual(job.status, "direct")

    def test_mismatched_job_or_changed_status_never_clicked(self):
        job = self.load_job()
        self.assertEqual(self.site.apply(replace(job, company="Other")).status, "review")
        self.site.listing.locator("#apply-button").evaluate("button=>button.innerText='Apply on company site'")
        self.assertEqual(self.site.apply(job).status, "review")
        self.assertEqual(self.site.listing.evaluate("window.calls"), 0)
        with self.assertRaises(SiteError):
            self.site.details(replace(job, company="Other"))

    def test_external_or_already_applied(self):
        for label, status in [("Apply on company website", "external"), ("Applied", "already")]:
            self.pages[urlsplit(URL).path] = DETAIL.replace(">Apply<", f">{label}<")
            job = self.site.details(next(self.site.search("Java Developer", 1)))
            self.assertEqual(job.status, status)
            self.assertEqual(self.site.apply(job).status, "review")
            self.assertEqual(self.site.listing.evaluate("window.calls"), 0)

    def test_direct_requires_upload_this_session(self):
        self.site.check_profile("Demo Candidate")
        job = self.site.details(next(self.site.search("Java Developer", 1)))
        self.assertEqual(self.site.apply(job).status, "review")
        self.assertEqual(self.site.listing.evaluate("window.calls"), 0)

    def test_new_salary_renders_review_invalid_and_external_form_not_clicked(self):
        job = self.load_job()
        self.site.listing.locator("[class*='jhc__salary']").evaluate("e=>e.innerText='12-15 Lacs PA'")
        self.assertEqual(self.site.apply(job).status, "review")
        self.assertEqual(self.site.listing.evaluate("window.calls"), 0)
        self.pages[urlsplit(URL).path] = '<form action="https://other.invalid/">' + DETAIL + '</form>'
        job = self.site.details(next(self.site.search("Java Developer", 1)))
        self.assertEqual(job.status, "external")
        self.assertEqual(self.site.apply(job).status, "review")
        self.assertEqual(self.site.listing.evaluate("window.calls"), 0)

    def test_redirect_requires_success_and_matching_job(self):
        self.pages["/myapply/saveApply"] = "<h1>Application submitted successfully!</h1>"
        for job_id, status in [("000000000001", "confirmed"), ("000000000002", "uncertain")]:
            with self.subTest(job_id=job_id):
                job = self.load_job(f"window.location='/myapply/saveApply?jobId={job_id}'")
                self.assertEqual(self.site.apply(job).status, status)

    def test_screening_integration_requires_job_confirmation(self):
        job = self.load_job()
        self.site.screening_profile = {"total_years": 3.5}
        self.site.timeout = 4000
        self.site.listing.locator("#apply-button").evaluate("""el => el.onclick = () => {
            const root = document.createElement('div'); root.className='chatbot';
            root.innerHTML='<div class="question">What is your total experience?</div><input type="text"><button>Send</button>';
            document.body.appendChild(root);
            root.querySelector('button').onclick=()=>{
                window.answer=root.querySelector('input').value;
                root.remove(); el.innerText='Applied';
            };
        }""")
        outcome = self.site.apply(job)
        self.assertEqual(outcome.status, "confirmed")
        self.assertEqual(outcome.answered, 1)
        self.assertEqual(self.site.listing.evaluate("window.answer"), "3.5")

    def test_bot_thank_you_is_verified_on_listing(self):
        from unittest.mock import patch
        job = self.load_job()
        self.site.screening_profile = {"career_break": False}
        self.site.timeout = 5000
        self.site.listing.locator("#apply-button").evaluate("""el => el.onclick = () => {
            const root = document.createElement('div'); root.className='chatbot';
            root.innerHTML='<div class="chatbot_MessageContainer"><div class="botMsg">Are you on a career break?</div></div><button>Yes</button><button>No</button>';
            document.body.appendChild(root);
            for(const btn of root.querySelectorAll('button')) btn.onclick=()=>{
                window.answer=btn.innerText;
                root.querySelector('.botMsg').textContent = 'Thank you for your responses.';
            };
        }""")
        with patch.object(self.site, 'confirmed_on_listing', return_value=False) as check:
            out=self.site.apply(job)
            check.assert_called_once_with(job)
            self.assertEqual(self.site.listing.evaluate("window.answer"), "No")
            self.assertEqual(out.status,"review")
            self.assertEqual(out.answered,1)

    def test_unknown_screening_question_never_answered(self):
        job = self.load_job()
        self.site.screening_profile = {"total_years": 3.5}
        self.site.listing.locator("#apply-button").evaluate("""el => el.onclick = () => {
            const root = document.createElement('div'); root.className='chatbot';
            root.innerHTML='<div class="question">What is your current CTC?</div><input type="text"><button>Send</button>';
            document.body.appendChild(root);
        }""")
        outcome = self.site.apply(job)
        self.assertEqual(outcome.status, "review")
        self.assertIn("current CTC", outcome.reason)
        self.assertEqual(outcome.answered, 0)

    def test_recheck_reads_applied_status_once_without_a_second_click(self):
        job = self.load_job("")
        self.pages[urlsplit(URL).path] = DETAIL.replace(">Apply<", ">Applied<")
        self.assertEqual(self.site.apply(job).status, "confirmed")
        self.assertEqual(self.site.listing.evaluate("window.calls"), 0)
        self.assertEqual(self.site.apply(job).status, "review")
        self.assertEqual(self.hits.count(URL), 2)

    def test_no_success_or_questionnaire_never_confirmed(self):
        # A same-job readback replaces the JavaScript document, so count clicks
        # from the browser event across navigations, not the last page's window.
        clicks = []
        self.site.listing.expose_function("testObservedApply", lambda: clicks.append(True))
        self.site.listing.add_init_script("""
            document.addEventListener("click", e => {
                if (e.target.id === 'apply-button') window.testObservedApply();
            }, true);
        """)
        for action, status in [
            ("", "uncertain"),
            ("this.textContent='Already applied'", "already"),
            ("document.body.innerHTML+='<div role=dialog><input></div>'", "review"),
            ("document.body.innerHTML+='<div>Applied successfully!</div>'", "confirmed"),
        ]:
            with self.subTest(status=status):
                clicks.clear()
                job = self.load_job(action)
                self.assertEqual(self.site.apply(job).status, status)
                self.assertEqual(len(clicks), 1)


if __name__ == "__main__":
    unittest.main()
