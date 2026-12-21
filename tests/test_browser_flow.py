"""Exercise run, storage, matching, and real Playwright against an entirely offline UI."""

import hashlib
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

from naukri.run import IST, run
from naukri.site import BASE, Naukri
from naukri.storage import LocalStore


PDF = b"%PDF-1.4\n% Offline fixture only\n%%EOF"
ID = "000000000012"
PATH = "/job-listings-java-developer-example-pune-3-to-5-years-" + ID

PROFILE = """
<h1>Test Candidate</h1>
<div id="lazyAttachCV">
    <span class="resume-name-inline">test.pdf</span>
    <input type="file" id="attachCV">
    <div class="success-message-container"></div>
</div>
<script>
document.querySelector('#attachCV').onchange = async function() {
    await window.observe('upload', await this.files[0].text());
    document.querySelector('.success-message-container').innerText = 'Resume uploaded successfully';
};
</script>
"""
CARD = f"""
<div class="srp-jobtuple-wrapper">
    <a class="title" href="{PATH}?sid=ignore">Java Developer</a>
    <a class="comp-name">Example</a>
    <div class="locWdth">Pune</div><div class="expwdth">3-5 Yrs</div>
    <div class="sal-wrap"><span title="18-22 Lacs PA">18-22 Lacs PA</span></div>
    <div class="tags-gt">Java, Spring Boot</div>
</div>
"""
DETAIL = """
<section class="styles_jd-header-container__abc">
    <h1>Java Developer</h1>
    <div class="styles_jd-header-comp-name__abc"><a>Example</a></div>
    <div class="styles_jhc__loc__abc">Pune</div>
    <div class="styles_jhc__exp__abc">3 - 5 years</div>
    <div class="styles_jhc__salary__abc">18-22 Lacs PA</div>
    <button id="apply-button">Apply</button>
</section>
<div class="styles_JDC__dang-inner-html__abc">Build Java and Spring Boot services.</div>
<script>
document.querySelector('#apply-button').onclick = async function() {
    await window.observe('apply', '');
    this.textContent = 'Applied';
};
</script>
"""


class BrowserFlowTests(unittest.TestCase):
    def test_preview_then_morning_and_repeat(self):
        cfg = {
            "account": {"name": "Test Candidate", "resume": "test.pdf",
                        "sha256": hashlib.sha256(PDF).hexdigest()},
            "filters": {"experience_years": 3.5, "target_min_years": 3, "target_max_years": 5,
                        "minimum_lpa": 18, "preferred_lpa": 20, "preferred_locations": ["Pune"]},
            "run": {"queries": ["Java Developer"], "pages_per_query": 1, "max_minutes": 5,
                    "max_apply_clicks": 5, "timeout_seconds": 5},
        }
        clock = datetime(2026, 1, 1, 8, 0, tzinfo=IST)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = LocalStore(Path(folder.name))
        store.put("test.pdf", PDF)
        state = {"cookies": [], "origins": [{"origin": BASE, "localStorage": [
            {"name": "fixture", "value": "synthetic-only"}]}]}
        store.put("session.json", json.dumps(state).encode())
        requests, effects = [], []
        pages = {"/mnjuser/profile": PROFILE, "/java-developer-jobs": CARD + CARD, PATH: DETAIL}

        history = "/myapply/historypage"
        pages[history] = "<title>Application History</title><p>No applications yet</p>"

        def serve(route):
            url = route.request.url
            path = urlsplit(url).path
            requests.append(path)
            if url.startswith(BASE + "/") and path in pages:
                route.fulfill(content_type="text/html; charset=utf-8", body=pages[path])
            else:
                route.abort()

        def observe(event, text):
            # Check whether a reservation was already on disk at the moment of the UI event.
            data, _ = store.get("history.json")
            status = json.loads(data).get(ID, {}).get("status") if data else None
            effects.append((event, text, status))
            if event == "apply":
                pages[history] = ('<title>Application History</title><div class="jdTupleContainer">'
                                  f'<a class="jdTitle" href="{PATH}">Java Developer</a>'
                                  '<div>Application sent today</div></div>')

        with sync_playwright() as pw:
            channel = os.environ.get("NAUKRI_BROWSER_CHANNEL") or None
            try:
                browser = pw.chromium.launch(channel=channel)
            except Error:
                if channel or sys.platform != "win32":
                    raise
                browser = pw.chromium.launch(channel="chrome")

            @contextmanager
            def factory(state, opts):
                context = browser.new_context(storage_state=state, offline=True, service_workers="block")
                try:
                    context.route("**/*", serve)
                    context.expose_function("observe", observe)
                    yield Naukri(context, timeout_ms=opts["timeout_seconds"] * 1000), context
                finally:
                    context.close()

            preview = run(store, cfg, factory, live=False, clock=lambda: clock)
            self.assertEqual(preview["state"], "complete", preview)
            self.assertEqual(preview["counts"], {"eligible": 1})
            self.assertEqual(effects, [])
            self.assertTrue(json.loads(store.get("preview-ok.json")[0])["valid"])
            self.assertFalse(store.get("history.json")[0])
            self.assertFalse(store.get("runs/2026-01-01.json")[0])
            requests.clear()

            report = run(store, cfg, factory, live=True, clock=lambda: clock)
            self.assertEqual(report["state"], "complete", report)
            self.assertEqual(report["resume"], "verified")
            self.assertEqual(report["counts"], {"confirmed": 1})
            self.assertEqual(report["clicks"], 1)
            self.assertEqual([p for p in requests if p != history],
                             ["/mnjuser/profile", "/mnjuser/profile", "/java-developer-jobs", PATH])
            self.assertIn(history, requests)
            self.assertEqual(effects, [("upload", PDF.decode(), None), ("apply", "", "uncertain")])
            self.assertEqual(json.loads(store.get("history.json")[0])[ID]["status"], "confirmed")
            self.assertEqual(json.loads(store.get("runs/2026-01-01.json")[0]), report)
            requests.clear()
            effects.clear()

            repeat = run(store, cfg, factory, live=True, clock=lambda: clock + timedelta(minutes=4))
            self.assertEqual(repeat["state"], "duplicate", repeat)
            self.assertEqual(requests, [])
            self.assertEqual(effects, [])

            pages[history] = pages[history].replace("sent today", "sent yesterday")
            tomorrow = run(store, cfg, factory, live=True, clock=lambda: clock + timedelta(days=1))
            self.assertEqual(tomorrow["counts"], {"duplicate": 1}, tomorrow)
            self.assertEqual(effects, [("upload", PDF.decode(), "confirmed")])
            self.assertEqual(tomorrow["clicks"], 0)
            browser.close()


if __name__ == "__main__":
    unittest.main()
