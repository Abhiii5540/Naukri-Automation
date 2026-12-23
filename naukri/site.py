"""Naukri's public web UI. Only refresh_resume() and apply() can submit anything.

Do not add auto-retries around either operation. A lost confirmation is ambiguous.
Keep the selectors here so site changes do not affect eligibility or run history.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from playwright.sync_api import BrowserContext, Error, Locator, Page

from .models import Blocked, Job, LoginRequired, Outcome, SiteError

BASE = "https://www.naukri.com"
PROFILE = BASE + "/mnjuser/profile"
RECOMMENDED = BASE + "/mnjuser/recommendedjobs"
_REC_TABS = ("Handpicked for you", "Applies", "Preferences", "You might like", "Profile")
_REC_ROOT = "main.recommended-jobs-page"
_REC_CARDS = f"{_REC_ROOT} article.jobTuple:visible"
_NAME = (
    ".fullname, .fullName, .full-name, .profile-name, .profileName, .user-name, "
    ".name-wrapper .name, #lazyBasicDetails .name, .basic-details .name, "
    ".basic-info .name, .personal-info .name, .name-wrapper, .profile-wrapper .name, h1"
)
_RESUME = (
    "[class*='resume-name-inline'] .truncate, [class*='resume-name-inline'] [class*='exten'], "
    "#lazyAttachCV .resume-name-inline, .attachCV .resume-name-inline, "
    "#lazyAttachCV .resume-name, .attachCV .resume-name, #lazyAttachCV .truncate.exten, "
    ".attachCV .truncate.exten, #lazyAttachCV [title$='.pdf' i]"
)
_FILE_INPUT = "input#attachCV[type=file], #lazyAttachCV input[type=file], .attachCV input[type=file]"
_NOTICES = (
    "[class*='success-message-container'], [class*='error-message-container'], [role=alert], "
    "[role=status], .toast, .Toastify__toast, .msgBox"
)
_UPLOAD_OK = re.compile(
    r"(?=.*\b(?:resume|résumé|cv|file)\b)(?=.*\b(?:upload|update|replace|save)(?:d|ed)?\b)"
    r"(?=.*\bsuccess(?:ful|fully)?\b)", re.I,
)
_CARDS = ".srp-jobtuple-wrapper, article.jobTuple, article.job-tuple, .jobTuple.bgWhite"
# Run inside the existing card batch, scoped to a single listing. The same
# reader works on the main job header, never on the description or nearby jobs.
_POSTED_JS = r"""root => {
    const fields = '.job-post-day, .jobPost, .job-post-date, .posted-date, .postedDate, ' +
        '.posted, .posted-on, .postedOn, .freshness, [itemprop="datePosted"], [data-testid="posted"]';
    const label = /^(?:job\s+)?(?:posted|published)(?:\s+(?:on|at))?\b\s*[:\-]?\s*/i;
    const standalone = /^(?:today|yesterday|just now|(?:\d+\+?|an?)\s*[a-z]+\s+ago)$/i;
    const activity = /\b(?:recruiter|active|activity|viewed|updated|applied|expires?|closing|deadline)\b/i;
    const visible = el => el?.getClientRects().length && getComputedStyle(el).visibility === 'visible';
    const clean = text => (text || '').replace(/\s+/g, ' ').trim();
    for (const el of root.querySelectorAll(fields + ', time[datetime], span, div, small')) {
        const known = el.matches(fields);
        const time = el.matches('time[datetime]');
        const text = clean(el.textContent);
        if (text.length > 60 && !time) continue;
        if (!known && !time && !label.test(text) && (el.childElementCount || !standalone.test(text))) continue;
        if (!visible(el) || el.closest('.job-desc, .job-description, .tags, .tags-gt')) continue;
        if (!known && !label.test(text)) {
            const context = el.parentElement === root ? el.previousSibling?.textContent : el.parentElement.innerText;
            if (activity.test(context)) continue;
        }
        const stamp = time ? el : el.querySelector('time[datetime]');
        if (visible(stamp) && !activity.test(text) && /^\d{4}-\d\d-\d\d(?:T|\b)/.test(stamp.dateTime))
            return stamp.dateTime;
        const value = clean(el.innerText || el.title).replace(label, '');
        if (/^(?:\d|an?\s|today|yesterday|just now|now)/i.test(value) && value.length <= 48 && !activity.test(value) &&
            !/\b(?:applicants?|openings?|vacancies|views?|save)\b/i.test(value)) return value;
    }
    return '';
}"""
_TITLE = "h1[class*='jd-header-title'], .jd-header-title, h1"
_DESCRIPTION = (
    "[class*='dang-inner-html'], .job-desc, [class*='job-description'], "
    "[class*='job-desc-container'], [class*='job-desc-content']"
)
_SKILLS = "[class*='key-skill'], .keySkills"
_BUTTONS = (
    "button#apply-button:visible, button.apply-button:visible, "
    "[class*='apply-button-container'] button:visible, "
    "[class*='jd-header'] button:visible, .jd-header button:visible"
)
_APPLIED = re.compile(r"^(?:already |you (?:have )?(?:already )?)?applied(?: on\b.*)?$", re.I)
_CONFIRMED = re.compile(
    r"^(?:you(?:'ve| have)? (?:successfully applied|applied successfully)|"
    r"(?:job )?application (?:has been |was )?(?:successfully (?:submitted|sent)|"
    r"(?:sent|submitted) successfully)|applied successfully|successfully applied)"
    r"(?: (?:to|for) .{1,240})?[!.]?$", re.I,
)
_SIGN_IN = re.compile(
    r"^(?:session (?:has )?expired|please (?:log ?in|sign in) (?:again|to continue)|"
    r"(?:log ?in|sign in) to apply|your session (?:has )?expired)\b", re.I | re.M,
)
_BLOCK = re.compile(
    r"^(?:access denied|verify (?:that )?you(?:'re| are) (?:a )?human|security check|"
    r"captcha verification|enter (?:the )?otp|verify otp|one.time password|"
    r"unusual traffic|"
    r"too many requests|just a moment|(?:you.{0,40})?(?:daily (?:application |apply )?"
    r"(?:limit|quota) (?:has been )?(?:exceeded|reached)|(?:reached|exhausted|exceeded)"
    r".{0,45}(?:daily|applications? limit|application quota)))\b", re.I | re.M,
)
_QUOTA = re.compile(
    r"\b(?:"
    r"(?:daily|today['’]s|application|apply)\s+(?:(?:job|application|apply)\s+){0,2}(?:quota|limit)"
    r"(?:\s+of\s+(?:jobs|applications))?(?:\s+has been)?\s+(?:expired|exhausted|exceeded|reached|used up)"
    r"|(?:reached|exhausted|exceeded|used up|crossed)\s+(?:(?:your|the|my|daily|today['’]s|"
    r"maximum|max|job|application|apply)\s+){1,6}(?:quota|limit|number of (?:jobs|applications))"
    r"|you(?:\s+have|['’]ve)?\s+(?:already\s+)?applied (?:to|for) 50 (?:jobs|vacancies) today"
    r"|(?:no more|0) (?:job )?applications (?:left|remaining) (?:for )?today"
    r")\b", re.I,
)


def _clean(s: str) -> str:
    return " ".join(s.split())


def _trusted(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc.lower() in {"naukri.com", "www.naukri.com"}


def _listing_url(url: str) -> str:
    """Drop tracking parameters. A listing's numeric suffix identifies it."""
    absolute = urljoin(BASE + "/", url)
    path = urlsplit(absolute).path.rstrip("/")
    if _trusted(absolute) and re.fullmatch(r"/job-listings-[^/]+-\d{8,16}", path):
        return BASE + path
    return ""


def _one(page: Page, selectors: str) -> str:
    """Pick the first visible value, respecting selector preference order."""
    for css in selectors.split(","):
        loc = page.locator(css.strip() + ":visible").first
        if loc.count():
            value = _clean(loc.inner_text())
            if value:
                return value
    return ""


def _description(page: Page) -> str:
    """Keep employer headings and bullets on separate lines, without skill chips."""
    for css in _DESCRIPTION.split(","):
        loc = page.locator(css.strip() + ":visible").first
        if not loc.count():
            continue
        # Some fallback wrappers include Key Skills inside the description.
        # Read the rendered text without changing the listing's DOM.
        text = loc.evaluate(r"""(root, selector) => {
            if (root.closest(selector)) return '';
            if (!root.querySelector(selector)) return root.innerText;
            // Skip the actual tag nodes. The same words may appear in the JD.
            const parts = [];
            function read(node) {
                if (node.nodeType === Node.TEXT_NODE) {
                    parts.push(node.data.replace(/\s+/g, ' '));
                    return;
                }
                if (node.nodeType !== Node.ELEMENT_NODE || node.matches(selector)) return;
                const style = getComputedStyle(node);
                if (style.display === 'none' || style.visibility === 'hidden') return;
                const line = node.tagName === 'BR' || !['inline', 'contents'].includes(style.display);
                if (line) parts.push('\n');
                for (const child of node.childNodes) read(child);
                if (line) parts.push('\n');
            }
            read(root);
            return parts.join('');
        }""", _SKILLS)
        if text.strip():
            return "\n".join(_clean(line) for line in text.splitlines() if line.strip())
    return ""


def _listing_skills(page: Page) -> str:
    """Preserve boundaries between inline chips, including multi-word skills."""
    scope = page.locator(f":is({_SKILLS}):visible").first
    tags = scope.locator("a:visible, [class*='chip']:visible").all_inner_texts()
    labels = dict.fromkeys(_clean(t) for t in tags if t.strip())
    return ", ".join(labels) or _one(page, _SKILLS)


def _event_schedule(page: Page) -> str:
    # Only the listing's own event fields, never page-wide dates or other job cards.
    blocks = page.locator(
        "[class*='jd-header'] [class*='walkin' i]:visible, "
        "[class*='jd-header'] [class*='walk-in' i]:visible, "
        "[class*='walkin-detail' i]:visible, [class*='walk-in-detail' i]:visible, "
        "[class*='time-and-venue' i]:visible, [class*='timeVenue' i]:visible"
    ).all_inner_texts()
    return _clean(" ".join(dict.fromkeys(blocks)))


def _visible_texts(loc: Locator) -> set[str]:
    return {_clean(s) for s in loc.all_inner_texts() if s.strip()}


def _guard(page: Page) -> None:
    """Pause for a human when access, an extra check or a quota blocks the workflow."""
    if not _trusted(page.url) or re.search(r"/(?:otp|captcha)(?:/|$)", urlsplit(page.url).path, re.I):
        raise Blocked("Naukri sign-in or site verification required. Check the saved session.")
    challenge = page.locator(
        "input[autocomplete=one-time-code]:visible, input[name*='otp' i]:visible, "
        "input[name*='captcha' i]:visible, iframe[src*='recaptcha/api2/bframe']:visible, "
        "iframe[title*='challenge' i]:visible, #captcha:visible"
    )
    body = page.locator("body").inner_text()
    if _QUOTA.search(body):
        raise Blocked("Naukri reports the application quota is exhausted. Stop for today.")
    if challenge.count() or _BLOCK.search(body):
        raise Blocked("Naukri requires sign-in or verification, or has reached an access/application limit.")
    if (re.search(r"/(?:login|logout|nlogin)(?:/|$)", urlsplit(page.url).path, re.I)
            or _SIGN_IN.search(body)
            or page.locator("input[type=password]:visible, #login-layer:visible").count()):
        raise LoginRequired("Naukri requires a new sign-in.")


class Naukri:
    """One browser context. The search tab survives visits to individual jobs."""

    def __init__(self, context: BrowserContext, timeout_ms: int = 20_000):
        self.timeout = timeout_ms
        self.profile, self.results, self.listing = [context.new_page() for _ in range(3)]
        for tab in (self.profile, self.results, self.listing):
            tab.set_default_timeout(timeout_ms)
        self._account = ""
        self._resume = ""
        self._uploaded = False
        self._card: Job | None = None
        self._current: Job | None = None
        self.screening_profile: dict = {}
        self.manual_check = False
        self._reported_layouts = set()
        self.external_history = set()
        self.recommendation_tabs: dict[str, str] = {}
        self.expired = lambda: False
        self.posting_allowed = lambda job: True

    def open_login(self) -> Page:
        """Show the ordinary login UI for a human. Never read or store credentials."""
        self._account = self._resume = ""
        self._uploaded = False
        self.profile.goto(BASE + "/nlogin/login", wait_until="domcontentloaded")
        self.profile.bring_to_front()
        return self.profile

    def _load(self, page: Page, url: str) -> None:
        try:
            response = page.goto(url, wait_until="domcontentloaded")
            if response and response.status == 401 and _trusted(page.url):
                raise LoginRequired("Naukri returned HTTP 401. Sign in again.")
            if response and response.status in (401, 403, 429):
                raise Blocked(f"Naukri returned HTTP {response.status}. Check access manually.")
            if response and response.status >= 400:
                raise SiteError(f"Naukri returned HTTP {response.status}.")
            _guard(page)
        except Error as exc:
            raise SiteError("Could not open the Naukri page.") from exc

    def _poll(self, page: Page) -> Iterator[None]:
        deadline = time.monotonic() + self.timeout / 1000
        while True:
            _guard(page)
            yield
            if time.monotonic() >= deadline:
                return
            page.wait_for_timeout(200)

    def _identity(self, expected: str) -> str:
        page = self.profile
        if urlsplit(page.url).path.rstrip("/") != "/mnjuser/profile":
            if _trusted(page.url) and urlsplit(page.url).path.rstrip("/") in ("", "/mnjuser"):
                raise LoginRequired("Naukri redirected away from the signed-in profile. Sign in again.")
            raise Blocked("Naukri redirected away from the signed-in profile.")
        names = _visible_texts(page.locator(f":is({_NAME}):visible"))
        if not expected:
            return ""
        if expected.casefold() not in {name.casefold() for name in names}:
            # Some versions render the name in an unclassified inline element.
            exact = page.get_by_text(re.compile("^" + re.escape(expected) + "$", re.I))
            if not exact.first.is_visible():
                return ""
        files = page.locator(f":is({_RESUME}):visible")
        values = files.evaluate_all(
            """nodes => nodes.flatMap(n => [n.title, n.innerText,
                n.querySelector('[title]')?.title]).filter(Boolean)"""
        )
        pdfs = {name.strip() for name in values
                if re.fullmatch(r"[^\\/\n]+\.pdf", name.strip(), re.I) and not re.search(r"\.\.\.|…", name)}
        if not pdfs:
            # Naukri sometimes splits the filename and extension across adjacent spans.
            region = page.locator("#lazyAttachCV:visible, .attachCV:visible, [class*='resume-name-inline']:visible")
            for line in region.all_inner_texts():
                for text in line.splitlines():
                    value = text.strip()
                    if re.fullmatch(r"[a-zA-Z0-9_(). -]{1,130}\.pdf", value, re.I) and "..." not in value:
                        pdfs.add(value)
        return next(iter(pdfs)) if len(pdfs) == 1 else ""

    def check_profile(self, expected_name: str) -> str:
        """Verify the account name in the profile header and visible attached PDF."""
        self._account = self._resume = ""
        self._uploaded = False
        expected = _clean(expected_name)
        try:
            self._load(self.profile, PROFILE)
            for _ in self._poll(self.profile):
                self.profile.locator("#lazyAttachCV").evaluate_all("els => els[0]?.scrollIntoView()")
                filename = self._identity(expected)
                if filename:
                    self._account, self._resume = expected, filename
                    return filename
        except Blocked:
            raise
        except (Error, SiteError) as exc:
            raise Blocked("Unable to verify the Naukri account and existing PDF.") from exc
        # Limit diagnostic output to recognition flags. Never dump profile text or browser data.
        page = self.profile
        name_found = page.get_by_text(re.compile("^" + re.escape(expected) + "$", re.I)).first.is_visible()
        count = page.locator(_FILE_INPUT).count()
        region_found = page.locator("#lazyAttachCV:visible, .attachCV:visible, [class*='resume-name-inline']:visible").count() > 0
        raise Blocked(f"Profile verification failed. Exact name visible={name_found}, "
                      f"résumé section visible={region_found}, file inputs={count}. "
                      "Verify the attached file and the profile layout.")

    def _notices(self) -> set[str]:
        notices = _visible_texts(self.profile.locator(f":is({_NOTICES}):visible"))
        # Current layouts sometimes render a transient notice in an unlabelled element.
        # Compare new, short on-screen upload messages only. Profile copy is never logged.
        lines = self.profile.locator("body").inner_text().splitlines()
        notices.update(_clean(line) for line in lines if 0 < len(line) < 220 and _UPLOAD_OK.search(line))
        return notices

    def refresh_resume(self, path: Path) -> str:
        """Upload once, demand a new explicit successful upload and re-open the profile."""
        self._uploaded = False
        path = Path(path)
        if not self._account or self._resume != path.name or not path.is_file() or path.suffix.lower() != ".pdf":
            raise Blocked("Local PDF must exist and match the verified attached filename.")
        try:
            _guard(self.profile)
            if self._identity(self._account) != self._resume:
                raise Blocked("Account or résumé changed before upload.")
            file_input = self.profile.locator(_FILE_INPUT)
            if file_input.count() != 1:
                raise Blocked("Expected exactly one résumé upload control.")
            old = self._notices()
            if self.expired():
                raise Blocked("Outside the scheduled window before upload.")
            file_input.set_input_files(str(path.resolve()))
            for _ in self._poll(self.profile):
                messages = self._notices() - old
                if any(re.search(r"failed|error|unable|invalid|not (?:uploaded|supported)", m, re.I) for m in messages):
                    raise Blocked("Naukri reported a résumé upload error.")
                if any(_UPLOAD_OK.search(m) for m in messages):
                    if self.check_profile(self._account) != path.name:
                        raise Blocked("Uploaded filename could not be verified on the reloaded profile.")
                    self._uploaded = True
                    return "New upload success message and matching attached PDF after profile reload."
        except Error as exc:
            raise Blocked("Résumé upload could not be confirmed. Inspect the profile before retrying.") from exc
        raise Blocked("No new résumé upload confirmation. Check the profile before another attempt.")

    def _category(self, name: str) -> list[dict]:
        """Switch just the category button. Never check a box or use bulk Apply."""
        page = self.results
        label = r"You (?:might|must) like" if name == "You might like" else re.escape(name)
        button = page.locator(f"{_REC_ROOT} .tab-list button.tab-list-item:visible").filter(
            has_text=re.compile(rf"^\s*{label}\s*(?:\(\s*\d+\+?\s*\))?\s*$", re.I))
        cards = page.locator(_REC_CARDS)
        for _ in self._poll(page):
            # Profile is optional. Check it after the four regular feeds have loaded.
            if name == "Profile" and not button.count():
                return []
            if button.count() == 1:
                break
        else:
            raise SiteError(f"Missing or ambiguous Naukri recommendation tab: {name}.")
        if re.search(r"\(\s*0\s*\)", button.inner_text()):
            return []

        def active():
            return "tab-list-active" in (button.get_attribute("class") or "").split()

        def ids():
            return cards.evaluate_all("nodes => nodes.map(n => n.dataset.jobId || '')")

        before = []
        if not active():
            before = ids()
            button.click()
        # A tab can become highlighted before its old results are replaced. Wait
        # for a stable, populated set of listing IDs rather than reading stale cards.
        last = []
        for _ in self._poll(page):
            if not active():
                continue
            current = ids()
            if current and current != before and current == last:
                return cards.evaluate_all("""cards => cards.map(card => {
                    const text = css => {
                        const e = card.querySelector(css);
                        return e?.title?.trim() || e?.innerText?.trim() || '';
                    };
                    const link = card.querySelector('a.jt-title-link');
                    const external = Array.from(card.querySelectorAll('button')).some(b =>
                        b.offsetHeight && /^apply on (?:company|employer)(?:'s)? (?:web)?site$/i.test(b.innerText.trim()));
                    return {
                        job_id: card.dataset.jobId || '', url: link?.href || '',
                        title: text('.title') || link?.innerText || '',
                        company: text('.companyInfo .companyWrapper .subTitle') || text('.companyInfo .subTitle'),
                        experience: text('li.experience .ellipsis'), location: text('li.location .ellipsis'),
                        salary: text('li.salary .ellipsis'), description: text('.job-description span'),
                        skills: text('ul.tags'), status: external ? 'external' : '',
                        posted: (""" + _POSTED_JS + """)(card)
                    };
                })""")
            last = current
        raise SiteError(f"No fresh Naukri recommendation cards loaded for {name}.")

    def recommended(self) -> Iterator[Job]:
        """Yield each job once and attribute it to its first matching recommendation tab."""
        self.recommendation_tabs.clear()
        self._load(self.results, RECOMMENDED)
        problems = []
        try:
            # In a visible run the profile tab may still be foregrounded. The
            # category controls need an active tab to finish rendering changes.
            self.results.bring_to_front()
            for name in _REC_TABS:
                if self.expired():
                    return
                try:
                    rows = self._category(name)
                except Blocked:
                    raise
                except SiteError as exc:
                    # One unreadable tab must not hide the other feeds. Report the
                    # problem after collection so the caller retains verified jobs.
                    problems.append(str(exc))
                    continue
                _guard(self.results)
                valid = False
                for row in rows:
                    ident = row.pop("job_id")
                    row["url"] = _listing_url(row["url"])
                    if (not row["url"] or row["url"].rsplit("-", 1)[-1] != ident
                            or not row["title"].strip() or not row["company"].strip()):
                        continue
                    valid = True
                    if ident not in self.recommendation_tabs:
                        self.recommendation_tabs[ident] = name
                        yield Job(**{key: _clean(value) for key, value in row.items()})
                if rows and not valid:
                    problems.append(f"Could not verify job links in the {name} recommendations.")
        except Error as exc:
            raise SiteError("Unable to read Naukri's recommended job tabs.") from exc
        if problems:
            raise SiteError(" ".join(problems))
        if not self.recommendation_tabs:
            raise SiteError("No readable Naukri recommendations.")

    def search(self, query: str, pages: int, *, salary_bands: bool = False, whole_years: int | None = None, first_page: int = 1) -> Iterator[Job]:
        """Read visible search cards newest first. Keep the details tab independent."""
        slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")
        if not slug:
            raise SiteError("Empty Naukri search query.")
        seen = set()
        if type(first_page) is not int or first_page < 1:
            raise ValueError("Search pages start at one.")
        for number in range(first_page, first_page + pages):
            suffix = f"-{number}" if number > 1 else ""
            url = f"{BASE}/{slug}-jobs{suffix}?k={quote(query, safe='')}&sortBy=f"
            if whole_years is not None:
                if type(whole_years) is not int or not 0 <= whole_years <= 30:
                    raise ValueError("The search slider accepts whole years from zero to thirty.")
                url += f"&experience={whole_years}"
            if salary_bands:
                # These are the public search sidebar's ordinary multi-select filters.
                # A job returned here can still be below the advertised minimum.
                url += "&ctcFilter=15to25&ctcFilter=25to50&ctcFilter=50to75"
            self._load(self.results, url)
            try:
                cards = self.results.locator(f":is({_CARDS}):visible")
                for _ in self._poll(self.results):
                    if cards.count():
                        break
                    if self.results.get_by_text(re.compile(r"^(?:no (?:jobs|results|matches) found|no jobs match)", re.I)).first.is_visible():
                        return
                else:
                    raise SiteError("Search results did not load or the card layout changed.")
                # Use the individual card's own fields, never nearby ads or salary estimates.
                rows = cards.evaluate_all("""cards => cards.map(card => {
                    const text = (css) => {
                        const el = css.split(",").map(s => card.querySelector(s.trim())).find(Boolean);
                        return el?.title?.trim() || el?.innerText?.trim() || "";
                    };
                    const link = card.querySelector("a.title, h2 a[href*='/job-listings-']");
                    return {
                      url: link?.href || "", title: link?.title || link?.innerText || "",
                      company: text("a.comp-name, .companyInfo a.subTitle, .comp-name"),
                      experience: text(".expwdth, .experience .ellipsis, .exp-wrap"),
                      salary: text(".sal-wrap span[title], .sal span[title], .salary .ellipsis, .sal-wrap"),
                      location: text(".locWdth, .location .ellipsis, .loc-wrap"),
                      description: text(".job-desc, .job-description"),
                      skills: text(".tags-gt, .tags"),
                      posted: (""" + _POSTED_JS + """)(card)
                    };
                })""")
            except Error as exc:
                raise SiteError("Unable to read Naukri result cards.") from exc
            found = 0
            for row in rows:
                row["url"] = _listing_url(row["url"])
                if not row["url"] or not row["title"].strip():
                    continue
                found += 1
                key = row["url"].rsplit("-", 1)[-1]
                if key not in seen:
                    seen.add(key)
                    yield Job(**{k: _clean(v) for k, v in row.items()})
            if not found:
                raise SiteError("No valid Naukri job links found on this results page.")
            if not self.results.get_by_text(re.compile(r"^next$", re.I)).first.is_visible():
                return

    def sent_today(self) -> set[str]:
        """Read exact, positively marked job IDs from visible application history."""
        if not self._account:
            raise Blocked("Check the signed-in profile before reading application history.")
        page = self.results
        self._load(page, BASE + "/myapply/historypage")
        try:
            tuples = page.locator(".jdTupleContainer:visible").filter(has=page.locator(".jdTitle:visible"))
            for _ in self._poll(page):
                if (urlsplit(page.url).path.rstrip("/") == "/myapply/historypage"
                        and page.title().startswith("Application History")):
                    if tuples.count():
                        break
                    if page.get_by_text(re.compile(
                            r"^(?:no applications(?: found| yet)?|you (?:have not|haven't) applied "
                            r"(?:to|for) any (?:jobs?|positions?)(?: yet)?)[.!]?$", re.I)).first.is_visible():
                        return set()
            else:
                raise SiteError("No readable Naukri application history.")
            found = set()
            max_batches = 6
            for batch in range(max_batches):
                page.wait_for_timeout(450)
                _guard(page)
                rows = tuples.evaluate_all(r"""els => els.map(el => ({
                    lines: el.innerText.split('\n').map(t=>t.trim()).filter(Boolean),
                    links: [...el.querySelectorAll('a[href]')].filter(a=>a.origin===location.origin)
                        .map(a=>a.pathname+a.search),
                    data: el.dataset.jobid||''
                }))""")
                if not rows:
                    raise SiteError("Application history changed while reading it.")
                for row in rows:
                    web = any(re.search(r"\b(?:this is a web job|posted on external site)\b", t, re.I)
                              for t in row["lines"])
                    if not web and not any(re.fullmatch(r"(?:application sent|applied) today", text, re.I)
                                           for text in row["lines"]):
                        continue
                    ids = {i for link in row["links"] for i in re.findall(r"(?<!\d)\d{12}(?!\d)", link)}
                    if re.fullmatch(r"\d{8,16}", row["data"]):
                        ids.add(row["data"])
                    if len(ids) != 1:
                        raise SiteError("Could not identify a submitted job in application history.")
                    if web:
                        self.external_history.update(ids)
                    else:
                        found.update(ids)
                # History can mix older activity and current submissions. Even 50
                # "today" labels can include yesterday's IDs. The runner dates
                # and deduplicates these IDs before charging the daily budget.
                if self.expired() or len(rows) < 10 or batch == max_batches - 1:
                    break
                # Some versions load another page only when the last job comes into view.
                # The history tab can be in the background, where animation
                # frames used by Playwright's stability check can be throttled.
                tuples.last.evaluate("el => el.scrollIntoView({block: 'end'})")
                for wait in range(10):
                    page.wait_for_timeout(275)
                    if tuples.count() > len(rows):
                        break
                else:
                    _guard(page)
                    break
            return found - self.external_history
        except Error as exc:
            raise SiteError("Could not verify the application history.") from exc

    def _direct(self) -> Locator:
        return self.listing.locator(_BUTTONS).filter(has_text=re.compile(r"^\s*apply\s*$", re.I))

    def _screening(self) -> bool:
        return bool(self.listing.locator(
            "[class*='chatbot' i]:visible, #chatbot:visible, [role=dialog]:visible, "
            "[data-testid='screening-chatbot']:visible, "
            "form textarea:visible, [class*='questionnaire' i]:visible"
        ).count())

    def _status(self) -> str:
        tab = self.listing
        if tab.get_by_text(re.compile(r"^(?:job (?:has )?expired|job is no longer available|"
                                      r"this job (?:is (?:closed|no longer)|has expired)|"
                                      r"no longer accepting applications)", re.I)).first.is_visible():
            return "closed"
        header = tab.locator("[class*='jd-header']:visible, [class*='apply-button-container']:visible")
        external = header.locator("button:visible, a:visible").filter(
            has_text=re.compile(r"^\s*apply on (?:company|employer)(?:'s)? (?:web)?site\b", re.I)
        )
        external_text = tab.get_by_text(re.compile(
            r"^this is a web job\s*\(posted on external site\)$", re.I)).first
        if (header.locator("#company-site-button:visible").count() or external.count()
                or external_text.is_visible()):
            return "external"
        marker = tab.locator(
            "[class*='jd-header']:visible, [class*='apply-button-container']:visible, "
            "#apply-button:visible, [class*='already-applied']:visible"
        )
        if (marker.filter(has_text=_APPLIED).count() or marker.get_by_text(_APPLIED).filter(visible=True).count()
                or tab.get_by_text(_CONFIRMED).first.is_visible()):
            return "already"
        action = self._direct()
        if action.count() == 1 and action.is_enabled() and not self._screening():
            destination = action.evaluate(
                """el => el.getAttribute('formaction') || el.form?.action ||
                         el.getAttribute('data-href') || el.getAttribute('data-url') || ''"""
            )
            if not destination or _trusted(urljoin(BASE, destination)):
                return "direct"
            return "external"
        return "unknown"

    def _read(self, card: Job) -> Job:
        p = self.listing
        if not card.url or _listing_url(p.url) != card.url:
            raise SiteError("Naukri redirected to a different job.")
        title = _one(p, _TITLE)
        company = _one(p, "[class*='jd-header-comp-name'] a, [class*='comp-name'] a, "
                          "a[class*='comp-name'], .jd-header .company-name")
        if not title or not card.company or _clean(card.title).casefold() != title.casefold():
            raise SiteError("Listing title or employer could not be verified against the search card.")
        if company and company.casefold() != _clean(card.company).casefold():
            raise SiteError("Listing employer differs from the search card.")
        desc = _description(p)
        status = self._status()
        if status == "direct" and not desc:
            status = "unknown"
        # Both layouts put the date in the main job header. If its date is
        # missing, fall back to the card without reading suggested jobs below.
        header = p.locator("[class*='jd-header']:visible, [class*='job-header-container']:visible").filter(
            has=p.locator(f":is({_TITLE}):visible")).first
        posted = header.evaluate_all("nodes => nodes.length ? (" + _POSTED_JS + ")(nodes[0]) : ''")
        return replace(
            card, title=title, company=company or card.company, status=status,
            posted=posted or card.posted,
            location=_one(p, "[class*='jhc__loc'], .location, .locWdth") or card.location,
            experience=_one(p, "[class*='jhc__exp__'], [class*='jhc__exp']:not([class*='salary']), .experience, .expwdth") or card.experience,
            salary=_one(p, "[class*='jhc__sal'], .jd-header .salary, .jd-header .sal-wrap") or card.salary,
            description=desc, skills=_listing_skills(p) or card.skills, event=_event_schedule(p),
        )

    def details(self, card: Job) -> Job:
        self._card = card
        self._current = None
        if not card.url or _listing_url(card.url) != card.url:
            raise SiteError("Expected a canonical Naukri listing URL.")
        self._load(self.listing, card.url)
        try:
            for _ in self._poll(self.listing):
                if self._status() == "closed":
                    return replace(card, status="closed")
                if _one(self.listing, _TITLE) and _description(self.listing) and self._status() != "unknown":
                    break
            self._current = self._read(card)
            return self._current
        except Error as exc:
            raise SiteError("Could not verify the listing information.") from exc

    def _check_layout(self):
        # The interactive one-time command can report control types for an
        # unfamiliar layout. Never log form data, page text, cookies or URLs.
        if not self.manual_check or len(self._reported_layouts) >= 3:
            return
        try:
            controls = self.listing.locator(
                "[class*='chatbot' i]:visible, #chatbot:visible, [role=dialog]:visible"
            ).evaluate_all("""nodes => {
                const names=new Set();
                const top=nodes.find(n=>!nodes.some(m=>m!==n && m.contains(n)));
                if (!top) return [];
                for (const el of [top,...top.querySelectorAll('*')]) {
                    if (!el.getClientRects().length) continue;
                    let namesOnly=[...el.classList].map(x=>x.split('__')[0]).filter(x=>/^[a-zA-Z_-]{2,60}$/.test(x));
                    const tag=el.tagName.toLowerCase();
                    if(namesOnly.length || /^(button|input|textarea|select)$/.test(tag) || el.isContentEditable)
                        names.add(tag+'.'+namesOnly.join('.')+(el.isContentEditable?'[editable]':''));
                }
                return [...names].slice(0,42);
            }""")
            key = " ".join(controls)
            if key and key not in self._reported_layouts:
                self._reported_layouts.add(key)
                print("Visible screening controls", key, flush=True)
        except Error:
            pass

    def confirmed_on_listing(self, job: Job) -> bool:
        """Read the original listing after an attempt. Never click Apply here.

        Some confidential listings reveal the employer only after submission.
        Require the exact job ID, title and an Applied state on this job's header.
        A direct button visible while the page hydrates is not a final result.
        """
        if self.expired() or not job.url or _listing_url(job.url) != job.url:
            return False
        page = self.listing
        self._current = None
        try:
            self._load(page, job.url)
            deadline = time.monotonic() + min(10, self.timeout / 1000)
            while time.monotonic() < deadline:
                _guard(page)
                if self.expired() or _listing_url(page.url) != job.url:
                    return False
                if (_one(page, _TITLE).casefold() == _clean(job.title).casefold()
                        and self._status() == "already" and not self._screening()):
                    header = page.locator("[class*='jd-header']:visible, [class*='apply-button-container']:visible, "
                                          "#apply-button:visible, [class*='already-applied']:visible")
                    if (header.filter(has_text=_APPLIED).count() or
                            header.get_by_text(_APPLIED).filter(visible=True).count()):
                        return True
                page.wait_for_timeout(350)
            return False
        except Blocked:
            raise
        except (SiteError, Error):
            return False

    def resume_after_confirmation(self, receipt: dict, job: Job, pdf_name: str) -> bool:
        """Continue an interrupted, same-day verified upload only after a fresh account check."""
        if (receipt.get("resume") != "verified" or not self._account or self._resume != pdf_name
                or self._identity(self._account) != pdf_name or not self.confirmed_on_listing(job)):
            return False
        self._uploaded = True
        return True

    def apply(self, job: Job) -> Outcome:
        """At most one click, and only on the just-reviewed Naukri listing."""
        if not self._uploaded or not self._card or job != self._current or job.status != "direct":
            return Outcome("review", "Requires a verified résumé upload and the current direct application.")
        self._current = None
        tab = self.listing
        answered = 0
        screening = False
        prompt = ""
        hold = None
        def result(status, reason):
            return Outcome(status, reason, answered)

        try:
            _guard(tab)
            current = self._read(self._card)
            if current != job or self.expired():
                return result("review", "Listing, application status or active run window changed.")
            if not self.posting_allowed(current):
                return result("review", "Posting age changed or could not be verified before Apply.")
            this_id = job.url.rsplit("-", 1)[-1]
            profile = dict(self.screening_profile, _job_id=this_id, _job_location=job.location)
            self._direct().click()
            # Reset the wait after each answer, always bounded by the run and question limits.
            cutoff = time.monotonic() + self.timeout / 1000
            redirect_at = None
            while time.monotonic() < cutoff:
                _guard(tab)
                if self.expired():
                    break
                if self._screening():
                    screening = True
                    if answered:
                        # The completed bot can remain open with suggestions. An
                        # acknowledgement alone does not prove submission.
                        last = tab.locator('[class*="chatbot_MessageContainer"]:visible .botMsg:visible').last
                        if last.count() and re.search(r"something went wrong|please try again later", last.inner_text(), re.I):
                            return result("review", "Screening interrupted by a Naukri error. Check Applied Jobs before continuing.")
                        if last.count() and re.fullmatch(
                                r"(?:thank you|thanks) for your (?:responses?|answers?)[!. ]*",
                                _clean(last.inner_text()), re.I):
                            tab.wait_for_timeout(1800)
                            if self.confirmed_on_listing(job):
                                return result("confirmed", "Naukri marked this role Applied after screening.")
                            return result("review", "Screening complete. Check Applied Jobs for confirmation.")
                    if answered >= 12 or not self.screening_profile:
                        return result("review", "Screening or another dialog needs manual review.")
                    from .screen_ui import advance
                    action, message = advance(tab, profile)
                    if action != "sent" and self.manual_check:
                        self._check_layout()
                    if message:
                        prompt = message
                    if action == "sent":
                        hold = None
                        answered += 1
                        cutoff = time.monotonic() + self.timeout / 1000
                        prompt = ""
                    elif action != "waiting":
                        # Wait out a transient greeting before treating the actual
                        # question as unsupported. No answer is retried.
                        if hold is None or hold[0] != message:
                            hold = (message, time.monotonic())
                        elif time.monotonic() - hold[1] >= min(1.5, self.timeout / 3000):
                            return result("review", "Screening needs review. " + prompt)
                    tab.wait_for_timeout(350)
                    continue
                if _listing_url(tab.url) != job.url:
                    parts = urlsplit(tab.url)
                    if not parts.path.startswith("/myapply/"):
                        break
                    redirect_at = redirect_at or time.monotonic()
                    if time.monotonic() - redirect_at > 5:
                        break  # Verify the original role on a fresh visit.
                    # Require job-specific evidence on the confirmation page.
                    is_same = re.search(r"(?<!\d)" + this_id + r"(?!\d)", parts.path + "?" + parts.query)
                    if tab.get_by_text(_CONFIRMED).first.is_visible() and (
                        is_same or (tab.get_by_text(job.title, exact=True).first.is_visible()
                                    and tab.get_by_text(job.company, exact=True).first.is_visible())
                    ):
                        return result("confirmed", "Naukri confirmed submission on this job's application page.")
                elif self._status() == "already":
                    if tab.get_by_text(re.compile(r"^(?:you(?:'ve| have)? )?already applied", re.I)).first.is_visible():
                        return result("already", "Naukri reported a previous application.")
                    return result("confirmed", "Naukri changed this listing to Applied.")
                tab.wait_for_timeout(250)
            if screening and self._screening():
                return result("review", "Screening incomplete. " + (prompt or "Check the application in Naukri."))
            if self.confirmed_on_listing(job):
                return result("confirmed", "Naukri marked this same role Applied on a fresh visit.")
        except Error:
            return result("uncertain", "Browser interrupted during Apply. Check Applied Jobs.")
        return result("uncertain", "No success confirmation on this listing. Check Applied Jobs.")
