import hashlib
import json
import tempfile
import unittest
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from naukri.models import Blocked, Job, LoginRequired, Outcome
from naukri.run import IST, ROOT, earlier_submissions, encode, load_config, restricted_state, run, settings_id
from naukri.storage import LocalStore

TIME = datetime(2026, 12, 17, 8, 0, tzinfo=IST)
PDF = b"%PDF-1.7\nSynthetic test file"
SESSION = {"cookies": [{"domain": ".naukri.com"}], "origins": []}
JOB = Job("https://www.naukri.com/job-listings-java-developer-example-123456789123",
          "Java Developer", "Example", "Bengaluru", "3-5 Yrs", "18-24 Lacs PA",
          "Develop Java software", "Spring Boot", "direct", posted="72h ago")


class RunnerTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = LocalStore(Path(root.name))
        self.cfg = load_config(ROOT / "config.example.toml")
        self.cfg["run"].update(
            queries=["Java", "Java Developer"], recommended=True, additional_queries=[],
            priority_queries=["Java Developer"], priority_pages=5, pages_per_query=2,
            salary_pages_per_query=1, experience_pages_per_query=0, expansion_last_page=20,
            max_submissions=50, max_per_employer=3,
        )
        self.cfg["filters"].update(require_java=True, restrict_locations=True,
                                   preferred_locations=["Bengaluru", "Remote", "Jaipur", "Hyderabad"],
                                   preferred_age_hours=72, max_age_days=7)
        self.cfg["run"].pop("salary_queries", None)
        self.cfg["account"].update(resume="resume.pdf", sha256=hashlib.sha256(PDF).hexdigest())
        self.store.put("resume.pdf", PDF)
        self.store.put("session.json", encode(SESSION))
        self.site = Mock()
        self.site.external_history = set()
        self.site.sent_today.return_value = set()
        self.site.check_profile.return_value = "resume.pdf"
        self.site.refresh_resume.return_value = "verified"
        self.site.recommended.return_value = []
        self.site.search.return_value = [JOB]
        self.site.details.side_effect = lambda card: card
        self.site.apply.return_value = Outcome("confirmed", "Applied")
        self.context = Mock()
        self.context.storage_state.return_value = SESSION

    @contextmanager
    def launch(self, state, opts):
        self.assertEqual(state, SESSION)
        yield self.site, self.context

    def execute(self, day=TIME, live=True):
        return run(self.store, self.cfg, self.launch, live=live, clock=lambda: day)

    def test_expired_walkin_never_reserves_or_applies(self):
        expired = replace(JOB, title="Java Developer walk-in 15 Dec",
                          description="Java microservices with Spring Boot.", posted="1 day ago")
        self.site.search.return_value = [expired]
        for live in (False, True):
            report = self.execute(live=live)
            self.assertEqual(report["counts"], {"skip": 1})
            self.assertIn("Expired recruitment event", report["items"][0]["reason"])
            self.assertNotIn("attempted", report["items"][0])
            self.assertEqual(report["clicks"], 0)
            self.assertEqual(report.get("submission_slots_used", 0), 0)
        self.site.apply.assert_not_called()
        self.assertNotIn(b"123456789123", self.store.get("history.json")[0])

    def test_expired_details_and_future_walkin_in_same_batch(self):
        future = replace(JOB, url=JOB.url[:-1]+"8", company="Other",
                         title="Java Developer Walk-in 24 Dec")
        self.site.search.return_value = [JOB, future]
        self.site.details.side_effect = lambda job: (replace(job, event="Interview 15 Dec 2026")
                                                      if job == JOB else job)
        report = self.execute()
        self.assertEqual(report["counts"], {"skip": 1, "confirmed": 1})
        self.site.apply.assert_called_once_with(future)

    def test_comparison_cannot_influence_calls_order_or_saved_receipts(self):
        from naukri.matching import evaluate
        card = replace(JOB, description="Short summary on the card")
        other = replace(card, url=JOB.url[:-1]+"4", company="Other",
                        title="Java Developer", experience="10-15 Yrs")
        self.site.recommended.return_value = [other, card]
        self.site.search.return_value = [card, other]
        self.site.details.side_effect = lambda job: replace(job, description="Unique private Java job text")
        baseline = self.execute()
        self.assertEqual(self.site.apply.call_count, 1)
        def actions():
            # Each run creates a fresh temporary folder for the identical upload.
            return [(name, (args[0].name,) if name == "refresh_resume" else args, kwargs)
                    for name, args, kwargs in self.site.method_calls]
        expected_actions = actions()
        self.site.reset_mock()
        second = LocalStore(self.store.root / "other")
        second.put("resume.pdf", PDF)
        second.put("session.json", encode(SESSION))
        observations = {}
        compared = run(second, self.cfg, self.launch, live=True, clock=lambda: TIME,
                       observations=observations)
        self.assertEqual(actions(), expected_actions)
        self.assertEqual(baseline, compared)
        for key in ("history.json", "latest.json", "runs/2026-12-17.json"):
            self.assertEqual(self.store.get(key)[0], second.get(key)[0])
            self.assertNotIn(b"Unique private Java job text", second.get(key)[0])
        job, source, score = observations[card.url]
        self.assertEqual((source, job.description), ("description", "Unique private Java job text"))
        self.assertEqual(score, evaluate(job, self.cfg["filters"]).score)
        self.assertGreater(score, 0)
        self.assertEqual(observations[other.url][1], "card")

    def partial_morning(self):
        first = self.execute()
        first.update(prior_history_excluded=48, state="partial", errors=["History reconciled."])
        first["items"][0]["history_verified"] = True
        first["observed_today"] = ["123456789123", "123456789124"]
        first["submission_slots_used"] = 2
        first["items"].append(dict(first["items"][0], url=JOB.url[:-1]+"4", company="Also Applied",
                                   status="duplicate", attempted=False, history_verified=False))
        first["items"].append(dict(first["items"][0], url=JOB.url[:-1]+"5", company="New Co",
                                   status="deferred", attempted=False, history_verified=False))
        self.store.put("runs/2026-12-17.json", encode(first))
        self.site.sent_today.return_value = set(first["observed_today"])
        self.site.resume_after_confirmation.return_value = True
        self.site.details.side_effect = lambda card: replace(card, status="direct", posted="1 day ago",
                                                              description="Java Developer", skills="Spring Boot")

    def catch_up(self):
        return run(self.store, self.cfg, self.launch, live=True, clock=lambda:TIME.replace(hour=23),
                   manual_day="2026-12-17", catch_up=True)

    def test_explicit_catchup_once_distinct_and_verified(self):
        self.partial_morning()
        self.site.recommended.return_value = [
            replace(JOB, company="Also Applied", url=JOB.url[:-1]+"6"),
            replace(JOB, company="New Co Ltd", url=JOB.url[:-1]+"7"),
            replace(JOB, company="Next", url=JOB.url[:-1]+"8"), JOB]
        report = self.catch_up()
        self.assertEqual(report["state"],"complete",report["errors"])
        self.assertEqual(report["submission_slots_used"],4)
        self.assertEqual(report["counts"]["confirmed"],3)
        self.assertEqual(report["other_submissions_today"],1)
        self.assertEqual([a.args[0].company for a in self.site.apply.call_args_list],["Example","New Co Ltd","Next"])
        self.assertEqual(self.site.refresh_resume.call_count,1)
        self.assertEqual(len(report["items"]),len(set(i["url"] for i in report["items"])))
        with self.assertRaises(Blocked):
            self.catch_up()
        self.assertEqual(self.execute()["state"],"duplicate")

    def test_catchup_requires_verified_anchor(self):
        self.partial_morning()
        self.site.resume_after_confirmation.return_value = False
        self.assertEqual(self.catch_up()["state"],"blocked")
        self.site.apply.assert_called_once()

    def test_catchup_limits_account_and_stops_on_quota(self):
        self.cfg["run"]["max_submissions"]=3
        self.partial_morning()
        self.site.recommended.return_value=[replace(JOB, company="Other",url=JOB.url[:-1]+"8")]
        report=self.catch_up()
        self.assertEqual(report["submission_slots_used"],3)
        self.assertEqual(self.site.apply.call_count,2)
        self.assertEqual(report["counts"]["confirmed"],2)

    def test_catchup_searches_past_overlapping_pages(self):
        self.partial_morning()
        self.cfg["run"].update(queries=["Java"],additional_queries=[],experience_pages_per_query=1,
                               expansion_last_page=4)
        self.site.search.side_effect=lambda phrase,size,first_page,**settings: (
            [JOB] if first_page==1 else [replace(JOB, company="Found Later", url=JOB.url[:-1]+"8")])
        r=self.catch_up()
        self.assertEqual(r["counts"]["confirmed"],3)
        self.assertEqual(self.site.apply.call_args.args[0].company,"Found Later")

    def test_catchup_rejects_normal_completed_run(self):
        self.execute()
        with self.assertRaises(Blocked):
            self.catch_up()
        self.site.apply.assert_called_once()

    def test_calendar_claim_and_repost_across_days(self):
        first = self.execute(TIME.astimezone(timezone.utc))
        self.assertEqual(first["counts"], {"confirmed": 1})
        self.assertEqual(self.execute()["state"], "duplicate")
        self.assertEqual(self.execute(TIME + timedelta(days=1))["counts"], {"duplicate": 1})
        self.site.search.return_value = [replace(JOB, url=JOB.url[:-1]+"9")]
        self.assertEqual(self.execute(TIME + timedelta(days=2))["counts"], {"duplicate": 1})
        self.assertEqual(self.site.apply.call_count, 1)
        self.assertEqual(self.site.refresh_resume.call_count, 3)
        self.assertEqual([c[0] for c in self.site.method_calls[:4]],
                         ["check_profile", "sent_today", "refresh_resume", "recommended"])

    def test_login_session_filter(self):
        data = {"cookies": SESSION["cookies"] + [{"domain":"ev ilnaukri.com"},{"domain":"www.google.com"}],
                "origins":[{"origin":"https://naukri.com.evil.org"},{"origin":"http://www.naukri.com"}]}
        self.assertEqual(restricted_state(data), SESSION)

    def test_restore_login_once_before_upload_and_recheck_history(self):
        self.site.check_profile.side_effect = [LoginRequired("Expired"), "resume.pdf"]
        def reconnect(expired):
            self.assertFalse(expired())
            self.site.refresh_resume.assert_not_called()
            self.site.apply.assert_not_called()
            self.assertEqual(self.execute()["state"], "duplicate")
            self.store.put("session.json", encode(SESSION))
            return True
        report = run(self.store, self.cfg, self.launch, live=True, clock=lambda: TIME, renew_login=reconnect)
        self.assertEqual(report["state"], "complete", report["errors"])
        self.assertTrue(report["login_renewed"])
        self.assertEqual(self.site.check_profile.call_count, 2)
        self.site.refresh_resume.assert_called_once()
        self.site.apply.assert_called_once_with(JOB)
        self.assertEqual(report["counts"], {"confirmed": 1})

    def test_expired_login_after_apply_is_never_replayed(self):
        self.site.apply.side_effect = LoginRequired("Signed out")
        renew = Mock(return_value=True)
        report = run(self.store, self.cfg, self.launch, live=True, clock=lambda: TIME, renew_login=renew)
        self.assertEqual(report["state"], "blocked")
        self.assertTrue(report["login_required"])
        self.assertEqual(report["counts"], {"uncertain": 1})
        self.assertEqual(report["submission_slots_used"], 1)
        self.assertEqual(self.execute()["state"], "duplicate")
        self.site.refresh_resume.assert_called_once()
        self.site.apply.assert_called_once()
        renew.assert_not_called()

    def test_missing_or_failed_login_no_loop_and_no_upload(self):
        self.store.put("session.json", b"")
        renew = Mock(return_value=False)
        report = run(self.store, self.cfg, self.launch, live=True, clock=lambda: TIME, renew_login=renew)
        self.assertTrue(report["login_declined"])
        renew.assert_called_once()
        renew.reset_mock()
        renew.return_value = True
        report = run(self.store, self.cfg, self.launch, live=True, clock=lambda: TIME + timedelta(days=1),
                     renew_login=renew)
        self.assertTrue(report["login_required"])
        renew.assert_called_once()
        self.site.refresh_resume.assert_not_called()
        self.site.apply.assert_not_called()

    def test_access_denied_is_not_an_expired_login(self):
        self.site.check_profile.side_effect = Blocked("Naukri returned HTTP 403. Check access manually.")
        renew = Mock()
        report = run(self.store, self.cfg, self.launch, live=True, clock=lambda: TIME, renew_login=renew)
        self.assertEqual(report["state"], "blocked")
        self.assertFalse(report.get("login_required"))
        renew.assert_not_called()

    def test_recent_recommendations_across_tabs_first_then_old_fallback(self):
        best = replace(JOB, posted="4 days ago", salary="20-21 LPA")
        day = replace(JOB, company="Fresh", url=JOB.url[:-1]+"5", posted="19h ago")
        edge = replace(JOB, company="Boundary", url=JOB.url[:-1]+"6", posted="3 days ago")
        other = replace(JOB, company="Unlisted", url=JOB.url[:-1]+"7", posted="")
        self.site.recommendation_tabs = {best.url[-12:]: "Handpicked for you", day.url[-12:]: "Applies",
                                         edge.url[-12:]: "Preferences", other.url[-12:]: "You might like"}
        self.site.recommended.return_value = [best, edge, day, other]
        self.site.search.return_value = [day]
        r = self.execute()
        self.assertEqual([c.args[0].company for c in self.site.apply.call_args_list],
                         ["Fresh", "Boundary", "Example"])
        self.assertEqual(r["items"][0]["posted"], "19h ago")
        self.assertEqual(r["counts"], {"confirmed": 3, "review": 1})

    def test_recency_prioritizes_keyword_batch_without_bypassing_filters(self):
        self.cfg["run"]["max_submissions"] = 1
        fresh = replace(JOB, company="Fresh", url=JOB.url[:-1]+"5", posted="2d ago")
        low = replace(JOB, company="Low", url=JOB.url[:-1]+"6", posted="1h ago", salary="15 LPA")
        self.site.search.return_value = [JOB, low, fresh]
        self.execute()
        self.site.apply.assert_called_once_with(fresh)

    def test_fresh_search_and_expansion_outrank_older_recommendations(self):
        self.cfg["run"].update(queries=["Java"], additional_queries=[], salary_pages_per_query=0,
                               max_submissions=2, experience_pages_per_query=2, expansion_last_page=4)
        older = replace(JOB, company="Older", posted="4 days ago")
        hyd = replace(JOB, company="Hyd", location="Hyderabad", url=JOB.url[:-1]+"5", posted="6h ago")
        remote = replace(JOB, company="WFH", location="Remote", url=JOB.url[:-1]+"6", posted="3 days ago")
        self.site.recommended.return_value = [older]
        self.site.search.side_effect = lambda *a, first_page=1, **kw: [hyd] if first_page == 1 else [remote]
        report = self.execute()
        self.assertEqual(report["counts"], {"confirmed": 2, "deferred": 1})
        self.assertEqual([a.args[0].company for a in self.site.apply.call_args_list], ["WFH", "Hyd"])
        self.assertNotIn("Older", [a.args[0].company for a in self.site.details.call_args_list])

    def test_priority_across_sources_and_custom_locations(self):
        places = ["Bangalore", "Remote", "Jaipur", "Hyderabad", "Gurgaon", "New Delhi"]
        self.cfg["filters"]["preferred_locations"] = ["Bengaluru", "Remote", "Jaipur", "Hyderabad", "Gurugram", "Delhi"]
        cards = [replace(JOB, company="Company " + city, location=city,
                         url=JOB.url[:-1]+str(index), posted=f"{6-index} hours ago")
                 for index, city in enumerate(places)]
        self.site.recommended.return_value = cards[1::2][::-1]
        self.site.search.return_value = cards[::2][::-1]
        result = self.execute()
        self.assertEqual(result["counts"], {"confirmed": 6})
        self.assertEqual([a.args[0].location for a in self.site.apply.call_args_list], places)
        profile = self.site.screening_profile
        self.assertTrue(profile["restrict_locations"])
        self.assertEqual(profile["allowed_work_locations"], self.cfg["filters"]["preferred_locations"])
        self.assertNotIn("relocation_cities", profile)
        self.assertNotIn("work_cities", profile)

    def test_tags_do_not_authorize_apply_and_search_still_reads_live_requirements(self):
        bad = replace(JOB, title="Python Developer", skills="Python, Java", description="")
        good = replace(bad, title="Software Engineer", url=JOB.url[:-1]+"1", company="Other")
        self.site.recommended.return_value = [bad, good]
        self.site.search.return_value = [good, bad]
        self.site.details.side_effect = lambda card: replace(
            card, description=("Required: strong Python skills. Nice to have: Azure, Java"
                               if card.url == bad.url else "Required: Java or Python"))
        report = self.execute()
        self.assertEqual(report["counts"], {"skip": 1, "confirmed": 1})
        self.assertEqual(self.site.apply.call_count, 1)
        self.assertEqual(self.site.apply.call_args.args[0].url, good.url)
        self.assertEqual(report["submission_slots_used"], 1)
        self.assertNotIn(bad.url[-12:], json.loads(self.store.get("history.json")[0]))

    def test_python_preference_and_mixed_title_qualify_once_after_dedicated_java(self):
        mixed = replace(JOB, title="Java + Python + Cloud", company="Mixed", posted="1 hour ago",
                        url=JOB.url[:-1]+"1", description="Build distributed systems.")
        python = replace(mixed, title="Python Developer", company="Preferred", url=JOB.url[:-1]+"2",
                         description="Python mandatory. Java preferred.", posted="2 hours ago")
        bonus = replace(python, company="Bonus", url=JOB.url[:-1]+"4", skills="Java, Python",
                        description="Strong Python skills. Nice to have: Java.")
        self.site.recommended.return_value = [mixed, python, bonus]
        self.site.search.return_value = [python, mixed, replace(JOB, posted="20 hours ago")]
        report = self.execute()
        self.assertEqual(report["counts"], {"skip": 1, "confirmed": 3})
        self.assertEqual([call.args[0].company for call in self.site.apply.call_args_list],
                         ["Example", "Mixed", "Preferred"])

    def test_preferred_java_waits_for_required_in_same_city(self):
        optional = replace(JOB, title="Software Engineer", skills="", description="Java or Python",
                           posted="1 hour ago")
        primary = replace(optional, company="Primary", url=JOB.url[:-1]+"4",
                          description="Java required. Python is optional.", posted="2 days ago")
        self.site.recommended.return_value = [optional]
        self.site.search.return_value = [primary]
        self.execute()
        self.assertEqual([a.args[0].company for a in self.site.apply.call_args_list], ["Primary", "Example"])

    def test_detail_posting_promotes_to_fallback_and_rechecks_before_click(self):
        first = replace(JOB, posted="1 hour ago")
        fresh = replace(JOB, company="New", url=JOB.url[:-1]+"5", posted="72 hours ago", location="Jaipur")
        self.site.recommended.return_value = [first]
        self.site.search.return_value = [fresh]
        self.site.details.side_effect = lambda card: replace(card, posted="6 days ago") if card == first else card
        r = self.execute()
        self.assertEqual([a.args[0].company for a in self.site.apply.call_args_list], ["New", "Example"])
        self.assertEqual([x["posting_band"] for x in r["items"]], ["fresh", "fallback"])
        self.assertEqual(self.site.details.call_count, 3)
        self.assertFalse(self.site.posting_allowed(replace(first, posted="8 days ago")))
        self.assertTrue(self.site.posting_allowed(replace(first, posted="7 days ago")))

    def test_fresh_repeat_before_older_first_and_no_relaxation_for_fallback(self):
        # Leave a slot open so the worker must actually inspect the non-matches.
        self.cfg["run"]["max_submissions"] = 4
        second = replace(JOB, title="Java Technical Consultant", url=JOB.url[:-1]+"1", posted="2 days ago")
        old = replace(JOB, company="Backup", url=JOB.url[:-1]+"2", posted="7 days ago")
        stale = replace(old, company="Stale", url=JOB.url[:-1]+"4", posted="3+ weeks ago")
        cutoff = replace(old, company="Aged", url=JOB.url[:-1]+"5", posted="3 days ago")
        nojava = replace(old, company="Go", url=JOB.url[:-1]+"6", title="Golang Backend Developer",
                         description="REST API", skills="Kafka", posted="4 days ago")
        invalid = replace(old, company="Outside", url=JOB.url[:-1]+"7", location="Pune", posted="4 days ago")
        self.site.recommended.return_value = [old, stale, cutoff]
        self.site.search.return_value = [invalid, nojava, second, JOB]
        self.site.details.side_effect = lambda card: replace(card, posted="169h ago") if card == cutoff else card
        r = self.execute()
        self.assertEqual(r["counts"], {"confirmed": 3, "skip": 4})
        self.assertEqual(r["submission_slots_used"], 3)
        self.assertIn(nojava, [a.args[0] for a in self.site.details.call_args_list])
        self.assertEqual([a.args[0].company for a in self.site.apply.call_args_list], ["Example","Example","Backup"])
        self.assertEqual([x["employer_pass"] for x in r["items"] if x.get("attempted")], ["first","second","first"])
        self.assertEqual(len(r["items"]), r["unique_results"])

    def test_older_days_finish_in_order_across_sources_and_locations(self):
        self.cfg["filters"]["max_age_days"] = 0
        cards = [replace(JOB, posted=label, company=f"Org {i}", url=JOB.url[:-1]+str(i),
                         location="Hyderabad" if i % 2 else "Bengaluru")
                 for i, label in enumerate(("72 hours ago", "4 days ago", "5 days ago", "6 days ago",
                                            "7 days ago", "8 days ago", "2 weeks ago", "3+ weeks ago"))]
        self.site.recommended.return_value = cards[::2][::-1]
        self.site.search.return_value = cards[1::2][::-1]
        r = self.execute()
        self.assertEqual(r["state"], "complete")
        self.assertEqual([c.args[0].company for c in self.site.apply.call_args_list],
                         [card.company for card in cards])

    def test_live_detail_can_move_a_job_to_a_later_day_in_the_same_band(self):
        self.cfg["filters"].update(preferred_age_hours=36, max_age_days=14)
        old = replace(JOB, posted="2 days ago")
        newer = replace(JOB, posted="6 days ago", company="Another", url=JOB.url[:-1]+"9")
        self.site.search.return_value = [old, newer]
        self.site.details.side_effect = lambda x: replace(x, posted="12 days ago") if x == old else x
        self.execute()
        self.assertEqual([c.args[0].company for c in self.site.apply.call_args_list], ["Another", "Example"])

    def age_extension_fixture(self, limit=0):
        self.cfg["run"]["max_submissions"] = 4
        prior, manual = JOB.url[-12:], "123456789111"
        self.site.sent_today.side_effect = lambda: {manual, prior} if self.site.apply.called else {manual}
        week = replace(JOB, url=JOB.url[:-1]+"5", company="Week", posted="1 week ago")
        later = replace(JOB, url=JOB.url[:-1]+"6", company="Older", posted="14 days ago")
        self.site.search.return_value = [JOB, later, week]
        report = self.execute()
        self.assertEqual(report["counts"], {"confirmed": 1, "review": 1, "skip": 1})
        self.site.resume_after_confirmation.return_value = True
        self.cfg["filters"]["max_age_days"] = limit
        self.site.search.return_value = [JOB, later]
        self.site.details.side_effect = lambda x: week if x.url == week.url else x
        return dict(live=True, clock=lambda: TIME.replace(hour=20),
                    manual_day=TIME.date().isoformat(), extend_age=True)

    def mark_previewed(self):
        self.store.put("preview-ok.json", encode(dict(valid=True, settings_id=settings_id(self.store, self.cfg))))

    def test_age_extension_requires_a_new_preview_and_reuses_the_daily_budget_once(self):
        args = self.age_extension_fixture()
        with self.assertRaises(Blocked):
            run(self.store, self.cfg, self.launch, **args)
        self.mark_previewed()
        wrong_day = run(self.store, self.cfg, self.launch, **dict(args, manual_day="2026-12-16"))
        self.assertEqual(wrong_day["state"], "outside_window")
        r = run(self.store, self.cfg, self.launch, **args)
        self.assertEqual(r["state"], "complete", r["errors"])
        self.assertEqual([c.args[0].company for c in self.site.apply.call_args_list], ["Example", "Week", "Older"])
        self.assertEqual(r["counts"], {"confirmed": 3})
        self.assertEqual(r["submission_slots_used"], 4)
        self.assertEqual(len({x["url"] for x in r["items"]}), len(r["items"]))
        self.assertTrue(self.store.get("audit/2026-12-17-before-age-extension.json")[0])
        self.assertEqual(self.site.refresh_resume.call_count, 1)
        with self.assertRaises(Blocked):
            run(self.store, self.cfg, self.launch, **args)

    def test_age_extension_respects_a_wider_positive_cap_and_newly_discovered_posts(self):
        args = self.age_extension_fixture(10)
        self.mark_previewed()
        self.site.recommended.return_value = [replace(JOB, company="Just listed", url=JOB.url[:-1]+"4")]
        self.site.details.side_effect = lambda x: (
            replace(x, posted="9 days ago", description="Java software", status="direct")
            if x.company == "Week" else x)
        r = run(self.store, self.cfg, self.launch, **args)
        self.assertEqual(r["counts"], {"confirmed": 3, "skip": 1})
        self.assertEqual([c.args[0].company for c in self.site.apply.call_args_list],
                         ["Example", "Just listed", "Week"])

    def test_age_extension_does_not_treat_a_saved_card_as_live_date_evidence(self):
        args = self.age_extension_fixture()
        self.mark_previewed()
        self.site.search.return_value = [JOB]
        self.site.details.side_effect = lambda card: replace(card, description="Java software", status="direct")
        report = run(self.store, self.cfg, self.launch, **args)
        self.assertEqual(report["counts"], {"confirmed": 1, "review": 2})
        self.site.apply.assert_called_once_with(JOB)

    def test_age_extension_rejects_changed_filters_settings_and_quota_stop(self):
        args = self.age_extension_fixture()
        self.cfg["filters"]["minimum_lpa"] -= 1
        self.mark_previewed()
        with self.assertRaises(Blocked):
            run(self.store, self.cfg, self.launch, **args)
        self.cfg["filters"]["minimum_lpa"] += 1
        self.cfg["run"]["max_per_employer"] = 2
        self.mark_previewed()
        with self.assertRaises(Blocked):
            run(self.store, self.cfg, self.launch, **args)
        self.cfg["run"]["max_per_employer"] = 3
        self.mark_previewed()
        key = "runs/2026-12-17.json"
        previous = json.loads(self.store.get(key)[0])
        self.store.put(key, encode(dict(previous, quota_reached=True)))
        with self.assertRaises(Blocked):
            run(self.store, self.cfg, self.launch, **args)
        self.site.apply.assert_called_once_with(JOB)

    def test_day_budget_49_fresh_one_old_and_no_duplicates(self):
        fresh = [replace(JOB, company=f"Company {i}", url=JOB.url[:-4]+f"{i:04d}") for i in range(49)]
        older = [replace(JOB, company=f"Backup {i}", posted=f"{i} days ago", url=JOB.url[:-4]+f"99{i:02d}")
                 for i in [7, 6, 5, 4]]
        self.site.recommended.return_value = older
        self.site.search.return_value = [*fresh, *older]
        r = self.execute()
        self.assertEqual(r["counts"], {"confirmed": 50, "deferred": 3})
        self.assertEqual(self.site.apply.call_count, 50)
        self.assertEqual(self.site.apply.call_args.args[0].company, "Backup 4")
        self.assertEqual(len({x["url"] for x in r["items"]}), 53)

    def test_age_and_location_on_external_and_preview(self):
        self.site.search.return_value = [
            replace(JOB, status="external", posted="8 Days Ago"),
            replace(JOB, status="external", posted="1 week ago", url=JOB.url[:-1]+"4"),
            replace(JOB, status="external", posted="4 days ago", url=JOB.url[:-1]+"5"),
            replace(JOB, status="external", posted="1 day ago", location="Mumbai", url=JOB.url[:-1]+"6")]
        r = self.execute(live=False)
        self.assertEqual(r["counts"], {"external": 1, "skip": 2, "review": 1})
        self.site.apply.assert_not_called()

    def test_non_java_profile_uses_its_own_age_budget_locations_and_roles(self):
        self.cfg["filters"].update(custom_titles=["BI Analyst"], custom_skills=["SQL"],
                                   preferred_locations=["Jaipur", "Remote"], preferred_age_hours=24,
                                   max_age_days=4, require_java=True)
        self.cfg["run"]["max_submissions"] = 2
        job = replace(JOB, title="BI Analyst", description="Build reports in SQL",
                      location="Jaipur", skills="SQL", posted="3 days ago")
        recent = replace(job, company="Recent", url=JOB.url[:-1]+"5", location="Remote", posted="22h ago")
        too_old = replace(job, company="Old", url=JOB.url[:-1]+"6", posted="5 days ago")
        outside = replace(job, company="Away", url=JOB.url[:-1]+"7", location="Pune", posted="2h ago")
        self.site.recommended.return_value = [job, too_old, outside]
        self.site.search.return_value = [recent]
        r = self.execute()
        self.assertEqual(r["counts"], {"confirmed": 2, "skip": 2})
        self.assertEqual([x.args[0].company for x in self.site.apply.call_args_list], ["Recent", "Example"])
        self.assertEqual([x["posting_band"] for x in r["items"] if x.get("attempted")], ["fresh", "fallback"])
        self.assertNotIn("seven", str(r["items"]).lower())

    def test_legacy_configuration_does_not_silently_add_restrictions(self):
        for key in ("max_age_days", "preferred_age_hours", "require_java", "restrict_locations"):
            self.cfg["filters"].pop(key)
        job = replace(JOB, title="Backend Engineer", location="Chennai", posted="",
                      description="Create REST APIs", skills="Kafka")
        self.site.recommended.return_value = [job]
        self.site.search.return_value = [replace(job, url=JOB.url[:-1]+"8", company="Other", posted="28 days ago")]
        r = self.execute()
        self.assertEqual(r["counts"], {"confirmed": 2})
        self.assertNotIn("restrict_locations", self.site.screening_profile)

    def test_only_expired_results_do_not_trigger_preview_failure(self):
        self.site.search.return_value = [replace(JOB, posted="3 weeks ago")]
        r = self.execute(live=False)
        self.assertEqual(r["state"], "complete")
        self.assertEqual(r["counts"], {"skip": 1})
        self.site.details.assert_not_called()

    def test_outside_window(self):
        for h in [0, 7]:
            self.assertEqual(self.execute(TIME.replace(hour=h))["state"], "outside_window")
        self.site.check_profile.assert_not_called()

    def test_late_unlock_starts_once_and_uses_ist_day(self):
        late = TIME.replace(hour=19, minute=13)
        report = self.execute(late.astimezone(timezone.utc))
        self.assertEqual(report["trigger"], "daily")
        self.assertEqual(report["counts"], {"confirmed": 1})
        self.assertEqual(self.execute(late.replace(hour=23, minute=59))["state"], "duplicate")
        self.site.refresh_resume.assert_called_once()
        self.site.apply.assert_called_once_with(JOB)

    def test_noon_during_profile_check_allows_upload_and_application(self):
        clock = [TIME.replace(hour=11, minute=59)]
        def check_profile(name):
            clock[0] += timedelta(minutes=8)
            return "resume.pdf"
        self.site.check_profile.side_effect = check_profile
        report = run(self.store, self.cfg, self.launch, live=True, clock=lambda: clock[0])
        self.assertEqual(report["counts"], {"confirmed": 1})
        self.site.refresh_resume.assert_called_once()
        self.site.apply.assert_called_once_with(JOB)

    def test_midnight_during_profile_check_prevents_upload_and_application(self):
        clock = [TIME.replace(hour=23, minute=59)]
        def check_profile(name):
            clock[0] += timedelta(minutes=1)
            return "resume.pdf"
        self.site.check_profile.side_effect = check_profile
        report = run(self.store, self.cfg, self.launch, live=True, clock=lambda: clock[0])
        self.site.check_profile.assert_called_once()
        self.assertEqual(report["state"], "blocked")
        self.site.refresh_resume.assert_not_called()
        self.site.apply.assert_not_called()
        self.assertEqual(self.store.get("runs/2026-12-18.json")[1], 0)

    def test_no_profile_edit_or_application_in_preview(self):
        self.assertEqual(self.execute(live=False)["counts"], {"eligible": 1})
        self.site.sent_today.assert_not_called()
        self.site.refresh_resume.assert_not_called()
        self.site.apply.assert_not_called()
        receipt = json.loads(self.store.get("preview-ok.json")[0])
        self.assertEqual(receipt["session_generation"], self.store.get("session.json")[1])
        self.assertEqual(self.store.get("history.json")[1], 0)
        self.site.check_profile.side_effect = Blocked("verification")
        self.assertEqual(self.execute(live=False)["state"], "blocked")
        self.assertFalse(json.loads(self.store.get("preview-ok.json")[0])["valid"])

    def test_unconfirmed_upload_stops_and_no_retries(self):
        self.site.refresh_resume.return_value = ""
        self.assertEqual(self.execute()["state"], "blocked")
        self.assertEqual(self.execute()["state"], "duplicate")
        self.site.refresh_resume.assert_called_once()
        self.site.search.assert_not_called()
        self.site.apply.assert_not_called()

    def test_bad_pdf_or_login_stops_before_edit(self):
        self.store.put("resume.pdf", PDF + b"edited")
        self.assertEqual(self.execute()["state"], "blocked")
        self.store.put("resume.pdf", PDF)
        self.site.check_profile.return_value = "other.pdf"
        self.assertEqual(self.execute(TIME + timedelta(days=1))["state"], "blocked")
        self.store.put("session.json", b"")
        self.assertEqual(self.execute(TIME + timedelta(days=2))["state"], "blocked")
        self.site.refresh_resume.assert_not_called()

    def test_lost_confirmation_persisted_before_click(self):
        def crash(job):
            self.assertIn(b"uncertain", self.store.get("history.json")[0])
            raise RuntimeError("must not print private message")
        self.site.apply.side_effect = crash
        first = self.execute()
        self.assertEqual(first["state"], "blocked")
        self.assertNotIn("private message", str(first))
        self.assertEqual(self.execute(TIME + timedelta(days=1))["counts"], {"duplicate": 1})
        self.site.apply.assert_called_once()

    def test_ambiguous_pay_or_external(self):
        self.site.search.return_value = [replace(JOB, salary="10-22 LPA"),
                                       replace(JOB, url=JOB.url[:-1]+"0", status="external")]
        self.assertEqual(self.execute()["counts"], {"confirmed": 1, "external": 1})
        self.site.apply.assert_called_once_with(self.site.search.return_value[0])

    def test_prioritise_preferred_ctc_under_quota(self):
        self.cfg["run"]["max_submissions"] = 1
        best = replace(JOB, salary="20-25 LPA", company="Preferred", url=JOB.url[:-1]+"5")
        self.site.search.return_value = [JOB, best]
        r = self.execute()
        self.assertEqual(r["state"], "complete")
        self.assertEqual(r["counts"], {"confirmed": 1, "deferred": 1})
        self.site.apply.assert_called_once_with(best)

    def test_no_duplicate_after_unverified_screening(self):
        self.site.apply.return_value = Outcome("review", "Questions")
        self.assertEqual(self.execute()["counts"], {"review": 1})
        self.assertEqual(self.execute(TIME + timedelta(days=1))["counts"], {"duplicate": 1})
        self.site.apply.assert_called_once()

    def test_logon_catchup_is_once_in_india(self):
        self.assertEqual(self.execute(TIME.replace(hour=11, minute=40))["counts"], {"confirmed": 1})
        self.assertEqual(self.execute(TIME.replace(hour=11, minute=45))["state"], "duplicate")
        self.assertEqual(self.execute(TIME.replace(hour=12))["state"], "duplicate")
        self.site.apply.assert_called_once()
        self.site.refresh_resume.assert_called_once()

    def test_recommendation_uses_full_description_before_technology_rejection(self):
        card = replace(JOB, title="Backend Engineer", description="", skills="",
                       experience="4-6 Yrs", salary="8-20 LPA")
        detail = replace(card, description="Develop Kafka integrations in Java.")
        trainer = replace(card, title="Java Technical Trainer", company="Training",
                          url=JOB.url[:-1]+"7")
        self.site.recommended.return_value = [trainer, card]
        self.site.search.return_value = [card]
        self.site.details.side_effect = lambda job: detail if job == card else job
        r = self.execute()
        self.assertEqual(r["counts"], {"confirmed": 1, "skip": 1})
        self.site.details.assert_called_once_with(card)
        self.site.apply.assert_called_once_with(detail)
        self.assertEqual(r["filters"]["experience_years"], 3.5)

    def test_company_jobs_filtered_and_merged_across_tabs(self):
        manual = replace(JOB, url=JOB.url[:-1]+"0", company="Manual", status="external", salary="Not Disclosed")
        junior = replace(manual, url=JOB.url[:-1]+"1", company="Too senior", experience="5-9 Yrs")
        cheap = replace(manual, url=JOB.url[:-1]+"2", company="Low", salary="15 LPA")
        self.site.recommended.return_value = [manual, junior, JOB, cheap]
        self.site.search.return_value = [JOB, manual, junior]
        report = self.execute()
        self.assertEqual(report["unique_results"], 4)
        self.assertEqual(report["counts"], {"external": 1, "confirmed": 1, "skip": 2})
        self.assertEqual([i["company"] for i in report["items"] if i["status"]=="external"], ["Manual"])
        self.site.apply.assert_called_once_with(JOB)

    def test_keep_company_list_when_submission_limit_reached(self):
        self.cfg["run"]["max_submissions"] = 1
        self.site.search.return_value = [JOB, replace(JOB, url=JOB.url[:-1]+"2", company="Manual",
                                                      status="external", salary="Not Disclosed")]
        report = self.execute()
        self.assertEqual(report["counts"], {"confirmed": 1, "external": 1})
        self.site.apply.assert_called_once_with(JOB)

    def test_filtered_search_still_uses_real_pay_and_deduplicates(self):
        crossing = replace(JOB, company="Wide", salary="15-25 LPA", url=JOB.url[:-1]+"4")
        cheap = replace(JOB, company="Low", salary="15-17 LPA", url=JOB.url[:-1]+"9")
        self.site.search.side_effect = lambda phrase, pages, salary_bands=False: (
            [crossing, cheap, JOB] if salary_bands else [crossing])
        self.cfg["run"]["salary_pages_per_query"] = 2
        report = self.execute()
        self.assertEqual(report["counts"], {"confirmed": 2, "skip": 1})
        self.assertEqual(report["sources"]["Java (salary filters)"], 2)
        self.assertEqual(self.site.apply.call_count, 2)
        self.site.apply.assert_any_call(JOB)
        self.site.apply.assert_any_call(crossing)

    def test_employer_rotation_first_and_distinct_second(self):
        jobs = [
            replace(JOB, company="North",salary="20 LPA"),
            replace(JOB, company="North Pvt. Ltd.", title="Technical Consultant Java", salary="19 LPA", url=JOB.url[:-1]+"8"),
            replace(JOB, company="North Private Limited", title="Java Developer (Pune)", url=JOB.url[:-1]+"7"),
            replace(JOB, company="South", url=JOB.url[:-1]+"6"),
            replace(JOB, company="North Limited", title="Java API Developer", url=JOB.url[:-1]+"5"),
            replace(JOB, company="East", experience="3-8 years", url=JOB.url[:-1]+"4"),
        ]
        self.site.search.return_value = jobs
        r=self.execute()
        self.assertEqual([call.args[0].company for call in self.site.apply.call_args_list],
                         ["North", "South", "East", "North Pvt. Ltd."])
        self.assertEqual(r["counts"], {"confirmed":4,"deferred":2})
        self.assertEqual(r["employer_groups_attempted"], 3)
        self.assertEqual(len(r["items"]),r["unique_results"])
        self.assertEqual(self.site.details.call_args_list[-1].args[0],jobs[1])
        self.assertEqual(len(json.loads(self.store.get("history.json")[0])),4)

    def test_second_pass_rechecks_and_does_not_apply_if_job_changed(self):
        queued=replace(JOB, title="Technical Consultant Java",url=JOB.url[:-1]+"5")
        self.site.search.return_value=[JOB,queued]
        self.site.details.side_effect=[JOB,queued,replace(queued,salary="16 LPA")]
        r=self.execute()
        self.assertEqual(r["counts"], {"confirmed":1,"review":1})
        self.site.apply.assert_called_once_with(JOB)

    def test_questionnaire_counts_as_an_attempt_and_external_sites_remain_listed(self):
        self.site.search.return_value=[
            JOB,replace(JOB, title="Technical Consultant Java", url=JOB.url[:-1]+"5"),
            replace(JOB, company="Another",url=JOB.url[:-1]+"6"),
            replace(JOB,status="external",url=JOB.url[:-1]+"7"),
        ]
        self.site.apply.side_effect=[Outcome("review","Screening"), Outcome("confirmed","Done"),Outcome("confirmed","Done")]
        r=self.execute()
        self.assertEqual([c.args[0].company for c in self.site.apply.call_args_list],["Example","Another","Example"])
        self.assertEqual(r["counts"], {"review":1,"external":1,"confirmed":2})

    def test_feeds_confirmed_before_keyword_search_and_not_repeated(self):
        self.cfg["run"].update(max_submissions=3)
        second = replace(JOB, company="From Applies", url=JOB.url[:-1]+"6", salary="20-23 LPA")
        third = replace(JOB, company="From Search", url=JOB.url[:-1]+"7", salary="20-23 LPA")
        tabs = {JOB.url[-12:]: "Handpicked for you", second.url[-12:]: "Applies"}
        self.site.recommendation_tabs = tabs
        self.site.recommended.return_value = [JOB, second]
        def search(*args, **kwargs):
            self.assertEqual([call.args[0] for call in self.site.apply.call_args_list], [JOB, second])
            self.assertEqual(self.site.sent_today.call_count, 2)
            return [third, JOB, second]
        self.site.search.side_effect = search
        report = self.execute()
        self.assertEqual(report["state"], "complete", report["errors"])
        self.assertEqual([x["source"] for x in report["items"]],
                         ["Recommended / Handpicked for you", "Recommended / Applies", "Java"])
        self.assertEqual([call.args[0] for call in self.site.apply.call_args_list], [JOB, second, third])

    def test_full_recommended_budget_avoids_all_searches(self):
        self.cfg["run"]["max_submissions"] = 1
        self.site.recommended.return_value = [JOB]
        report = self.execute()
        self.assertEqual(report["counts"], {"confirmed": 1})
        self.site.search.assert_not_called()
        self.site.apply.assert_called_once_with(JOB)

    def test_recommendation_screening_and_redirect_leave_spare_capacity(self):
        self.cfg["run"]["max_submissions"] = 1
        self.site.recommended.return_value = [JOB, replace(JOB, company="Website", status="external",
                                                            url=JOB.url[:-1]+"7")]
        other = replace(JOB, company="Next", url=JOB.url[:-1]+"8")
        self.site.search.return_value = [other]
        self.site.apply.side_effect = [Outcome("review", "Screening needs review. Location?"),
                                       Outcome("confirmed", "Applied")]
        r = self.execute()
        self.assertEqual(r["counts"], {"review": 1, "external": 1, "confirmed": 1})
        self.assertEqual([c.args[0] for c in self.site.apply.call_args_list], [JOB,other])

    def test_deeper_keyword_search_continues_when_results_overlap_recommendations(self):
        self.cfg["run"].update(queries=["Java"], additional_queries=[], salary_pages_per_query=0,
                               experience_pages_per_query=2, expansion_last_page=6)
        other = replace(JOB, company="Another",url=JOB.url[:-1]+"6")
        self.site.recommended.return_value = [JOB]
        later = replace(JOB, company="Last", url=JOB.url[:-1]+"7")
        self.site.search.side_effect = lambda *args, first_page=1, **kw: {1:[other],3:[JOB],5:[later]}[first_page]
        r = self.execute()
        self.assertEqual(r["counts"], {"confirmed": 3})
        self.assertEqual([c.args[0] for c in self.site.apply.call_args_list], [JOB,other,later])

    def test_prefer_50_employers_before_a_second_role(self):
        jobs=[replace(JOB,company="Employer "+str(i),url=JOB.url[:-4]+f"{i:04}") for i in range(50)]
        jobs.insert(1,replace(JOB,company="Employer 0",title="Technical Consultant Java",url=JOB.url[:-4]+"9999"))
        self.site.search.return_value=jobs
        r=self.execute()
        self.assertEqual(r["clicks"],50)
        self.assertEqual(len(set(c.args[0].company for c in self.site.apply.call_args_list)),50)
        self.assertEqual(r["counts"], {"confirmed":50,"deferred":1})
        self.assertEqual(r["employer_groups_attempted"],50)

    def test_preview_and_resumption_enforce_company_limit(self):
        second=replace(JOB, title="Technical Consultant Java",url=JOB.url[:-1]+"5")
        other=replace(JOB, company="Different",url=JOB.url[:-1]+"4")
        self.site.search.return_value=[JOB, second, other]
        p=self.execute(live=False)
        self.assertEqual([row["company"] for row in p["items"]],["Example","Different","Example"])
        self.site.apply.assert_not_called()
        self.site.apply.side_effect=[Outcome("uncertain","waiting"),Outcome("confirmed","ok"),Outcome("confirmed","ok")]
        self.site.resume_after_confirmation.return_value=True
        args=dict(live=True,clock=lambda:TIME,manual_day=TIME.date().isoformat())
        run(self.store,self.cfg,self.launch,**args)
        r=run(self.store,self.cfg,self.launch,resume_after_check=True,**args)
        self.assertEqual(r["counts"],{"confirmed":3})
        self.assertEqual([c.args[0].company for c in self.site.apply.call_args_list],["Example","Different","Example"])

    def test_targeted_queries_keep_unfiltered_and_check_actual_years(self):
        self.cfg["run"]["experience_pages_per_query"]=2
        self.cfg["run"]["additional_queries"]=["Java"]
        self.site.search.return_value=[replace(JOB,experience="1-2 years"),
            replace(JOB,company="Fits",experience="2-5 years",url=JOB.url[:-1]+"9")]
        r=self.execute()
        self.assertEqual(r["counts"],{"confirmed":1,"skip":1})
        self.site.search.assert_any_call("Java",2,whole_years=3)
        self.site.search.assert_any_call("Java",2,whole_years=4)
        self.site.search.assert_any_call("Java Developer",5,whole_years=3)
        self.site.search.assert_any_call("Java",2)
        self.assertEqual(self.site.apply.call_args.args[0].company,"Fits")

    def test_manual_preserves_daily_constraints_and_no_repeat(self):
        late = TIME.replace(hour=19)
        job = replace(JOB, salary="Not Disclosed")
        self.site.search.return_value = [job]
        self.store.put("screening.toml", b'[skill_years]\nJava = 3.5\n')
        self.site.apply.return_value = Outcome("confirmed", "submitted", 2)
        execute = lambda date: run(self.store, self.cfg, self.launch, live=True,
                                   clock=lambda: late, manual_day=date)
        self.assertEqual(execute("1999-01-01")["state"], "outside_window")
        self.site.check_profile.assert_not_called()
        first = execute(late.date().isoformat())
        self.assertEqual(first["trigger"], "manual")
        self.assertEqual(first["counts"], {"confirmed": 1})
        self.assertEqual(first["answered"], 2)
        self.assertEqual(self.site.screening_profile["skill_years"], {"Java":3.5})
        self.assertNotIn("skill_years", str(first))
        self.assertEqual(execute(late.date().isoformat())["state"], "duplicate")
        self.assertEqual(self.execute(late)["state"], "duplicate")
        self.assertEqual(self.execute(late+timedelta(days=1))["counts"], {"duplicate": 1})
        self.site.apply.assert_called_once_with(job)

    def test_continue_only_proven_manual_submission_without_second_upload(self):
        self.site.apply.side_effect = [Outcome("uncertain", "pending"), Outcome("confirmed", "done")]
        self.site.search.return_value = [JOB, replace(JOB, company="Second", url=JOB.url[:-1]+"4")]
        self.site.resume_after_confirmation.return_value = True
        def manual(check):
            return run(self.store, self.cfg, self.launch, live=True, clock=lambda: TIME.replace(hour=19),
                       manual_day=TIME.date().isoformat(), resume_after_check=check)
        self.assertEqual(manual(False)["state"], "blocked")
        self.assertEqual(manual(True)["counts"], {"confirmed": 2})
        self.assertEqual(self.site.apply.call_count, 2)
        self.assertEqual(self.site.apply.call_args_list[0].args[0], JOB)
        self.assertEqual(self.site.apply.call_args_list[1].args[0].company, "Second")
        self.site.refresh_resume.assert_called_once()
        with self.assertRaises(Blocked):
            manual(True)

    def test_recovery_never_reclicks_unconfirmed_application(self):
        self.site.apply.return_value = Outcome("uncertain", "pending")
        self.site.resume_after_confirmation.return_value = False
        options = dict(live=True, clock=lambda: TIME, manual_day=TIME.date().isoformat())
        run(self.store, self.cfg, self.launch, **options)
        check = run(self.store, self.cfg, self.launch, resume_after_check=True, **options)
        self.assertEqual(check["state"], "blocked")
        self.site.apply.assert_called_once()
        self.site.refresh_resume.assert_called_once()

    def test_quota_warning_stops_clicks(self):
        self.site.search.return_value = [JOB, replace(JOB, url=JOB.url[:-1]+"2", company="Second")]
        self.site.apply.side_effect = Blocked("Application quota exhausted")
        report = self.execute()
        self.assertEqual(report["state"], "blocked")
        self.assertEqual(report["counts"], {"uncertain": 1})
        self.site.apply.assert_called_once()

    def test_pending_forms_and_prior_applications_do_not_consume_submission_slots(self):
        self.site.search.return_value = [
            replace(JOB, company=f"Employer {n}", url=JOB.url[:-3] + f"{n:03}") for n in range(56)]
        self.site.apply.side_effect = (
            [Outcome("review", "Screening needs review. Current city?")] * 4 +
            [Outcome("already", "Previously applied")] +
            [Outcome("confirmed", "Done")] * 50)
        r = self.execute()
        self.assertEqual(r["state"], "complete")
        self.assertEqual(r["counts"], {"confirmed": 50, "review": 4, "already": 1, "deferred": 1})
        self.assertEqual(r["clicks"], 55)
        self.assertEqual(r["submission_slots_used"], 50)
        self.assertEqual(r["employer_groups_confirmed"], 50)
        self.assertEqual(self.site.sent_today.call_count, 16)

    def test_ambiguous_completed_form_reserves_a_slot(self):
        self.cfg["run"]["max_submissions"] = 2
        self.site.search.return_value = [
            JOB, replace(JOB, company="Next", url=JOB.url[:-1]+"5"),
            replace(JOB, company="Held", url=JOB.url[:-1]+"6")]
        self.site.apply.side_effect = [Outcome("review", "Screening complete. Check Applied Jobs for confirmation."),
                                       Outcome("confirmed", "Sent")]
        r = self.execute()
        self.assertEqual(r["counts"], {"review": 1, "confirmed": 1, "deferred": 1})
        self.assertEqual(r["submission_slots_used"], 2)
        self.assertTrue(r["items"][0]["reserved"])
        self.assertEqual(self.site.apply.call_count, 2)

    def test_today_history_counts_manual_once_and_stays_counted_when_page_changes(self):
        self.cfg["run"]["max_submissions"] = 3
        manually_sent = JOB.url.rsplit("-", 1)[1]
        first = replace(JOB, company="First", url=JOB.url[:-1]+"5")
        second = replace(JOB, company="Second", url=JOB.url[:-1]+"6")
        self.site.search.return_value = [
            JOB, replace(JOB, title="Java Backend Engineer", url=JOB.url[:-1]+"7"),
            first, second, replace(JOB, company="Third", url=JOB.url[:-1]+"8")]
        first_id = first.url.rsplit("-", 1)[1]
        self.site.sent_today.side_effect = [{manually_sent}, {first_id}, {first_id}]
        self.site.apply.side_effect = [Outcome("uncertain", "Check"), Outcome("confirmed", "Sent")]
        r = self.execute()
        self.assertEqual(r["counts"], {"already": 1, "deferred": 2, "confirmed": 2})
        self.assertEqual(r["submission_slots_used"], 3)
        self.assertEqual(r["other_submissions_today"], 1)
        self.assertEqual(r["employer_groups_attempted"], 2)
        self.assertEqual(r["employer_groups_confirmed"], 2)
        self.assertEqual([call.args[0] for call in self.site.apply.call_args_list], [first, second])
        self.assertEqual(json.loads(self.store.get("history.json")[0])[first_id]["status"], "confirmed")

    def test_48_older_confirmations_do_not_end_a_new_day_after_two_applications(self):
        old = {str(100000000000+i) for i in range(48)}
        self.store.put("history.json", encode({
            ident: {"status": "confirmed", "day": "2026-12-16"} for ident in old}))
        jobs = [replace(JOB, company=f"Employer {i}", url=JOB.url[:-3] + f"{i:03}") for i in range(51)]
        old_card = replace(jobs[0], url=JOB.url[:-12] + min(old))
        self.site.search.return_value = [old_card, *jobs]
        def history():
            return old | {call.args[0].url.rsplit("-", 1)[1] for call in self.site.apply.call_args_list}
        self.site.sent_today.side_effect = history
        report = self.execute()
        self.assertEqual(report["counts"], {"duplicate": 1, "confirmed": 50, "deferred": 1})
        self.assertEqual(report["prior_history_excluded"], 48)
        self.assertEqual(report["other_submissions_today"], 0)
        self.assertEqual(report["submission_slots_used"], 50)
        self.assertEqual(report["observed_today"], [job.url.rsplit("-", 1)[1] for job in jobs[:50]])
        self.assertEqual([call.args[0] for call in self.site.apply.call_args_list], jobs[:50])

    def test_manual_history_first_day_and_rollover_keep_duplicate_guard_and_reset_employer_turn(self):
        self.cfg["run"]["max_submissions"] = 2
        self.site.sent_today.return_value = {JOB.url.rsplit("-", 1)[1]}
        first = self.execute()
        self.assertEqual(first["other_submissions_today"], 1)
        self.assertEqual(first["counts"], {"already": 1})
        new_role = replace(JOB, url=JOB.url[:-1]+"7")
        other = replace(JOB, company="Other", url=JOB.url[:-1]+"8")
        self.site.search.return_value = [JOB, new_role, other]
        self.site.sent_today.return_value = {JOB.url.rsplit("-", 1)[1], "987654321012"}
        second = self.execute(TIME + timedelta(days=1))
        self.assertEqual(second["prior_history_excluded"], 1)
        self.assertEqual(second["observed_today"], ["987654321012"])
        self.assertEqual(second["other_submissions_today"], 1)
        self.assertEqual(second["submission_slots_used"], 2)
        self.assertEqual(second["counts"], {"already": 1, "confirmed": 1, "deferred": 1})
        self.site.apply.assert_called_once_with(new_role)

    def test_exclusions_need_dated_submission_evidence(self):
        day = TIME.date().isoformat()
        prior = {"day": "2026-12-16", "status": "confirmed"}
        entries = [prior, dict(prior, day=day), dict(prior, day="2026-12-18"),
                   dict(prior, day="2026-02-30"), dict(prior, day=None), dict(prior, external=True),
                   dict(prior, status="uncertain"), dict(prior, status="review"),
                   dict(prior, status="already")]
        ledger = {str(100000000000+i): item for i, item in enumerate(entries)}
        previous = {"mode": "daily", "day": "2026-12-16",
                    "observed_today": ["100000000001", "200000000000", None, "invalid"]}
        self.assertEqual(earlier_submissions(day, ledger, previous), {"100000000000", "200000000000"})
        for invalid in (None, dict(previous, mode="preview"), dict(previous, day=day),
                        dict(previous, observed_today="200000000000")):
            self.assertEqual(earlier_submissions(day, ledger, invalid), {"100000000000"})

    def test_site_quota_still_stops_apply_despite_older_history(self):
        self.store.put("history.json", encode({
            "100000000000": {"day": "2026-12-16", "status": "confirmed"}}))
        self.site.sent_today.return_value = {"100000000000"}
        self.site.search.return_value = [JOB, replace(JOB, url=JOB.url[:-1]+"2", company="Second")]
        self.site.apply.side_effect = Blocked("Application quota is exhausted")
        report = self.execute()
        self.assertEqual(report["state"], "blocked")
        self.assertTrue(report["quota_reached"])
        self.site.apply.assert_called_once_with(JOB)

    def test_unavailable_or_full_history_stops_before_upload(self):
        self.site.sent_today.side_effect = [Blocked("Access challenge"), {"bogus"},
                                            {str(100000000000+i) for i in range(50)}]
        for offset in range(3):
            self.assertEqual(self.execute(TIME + timedelta(days=offset))["state"], "blocked")
        self.site.refresh_resume.assert_not_called()
        self.site.apply.assert_not_called()

    def test_web_job_history_overrides_a_listing_marked_applied(self):
        jid = JOB.url.rsplit("-",1)[1]
        def check_history():
            if self.site.apply.call_count:
                self.site.external_history.add(jid)
            return set()
        self.site.sent_today.side_effect = check_history
        report = self.execute()
        self.assertEqual(report["counts"], {"external":1})
        self.assertEqual(report["submission_slots_used"], 0)
        self.assertEqual(report["employer_groups_confirmed"], 0)
        self.assertEqual(self.site.apply.call_count, 1)

    def test_positive_history_reconciles_held_forms_without_reclicking(self):
        first_id = JOB.url.rsplit("-", 1)[1]
        self.site.search.return_value = [JOB, replace(JOB, company="New", url=JOB.url[:-1]+"6")]
        self.site.apply.side_effect = [Outcome("review", "Screening needs review. Pending question."),
                                       Outcome("confirmed", "Sent")]
        self.site.sent_today.side_effect = [set(), set(), {first_id}]
        r = self.execute()
        self.assertEqual(r["counts"], {"confirmed": 2})
        self.assertEqual(r["submission_slots_used"], 2)
        self.assertTrue(r["items"][0]["history_verified"])
        self.assertEqual(self.site.apply.call_count, 2)

    def test_repeats_require_three_families_and_no_third_before_all_seconds(self):
        jobs = []
        for company in ("North", "South"):
            for title in ("Java Developer", "Technical Consultant Java", "Java Full Stack Developer React",
                          "Senior Java Backend Engineer"):
                jobs.append(replace(JOB, title=title, company=company, skills="Java Spring Boot React",
                                    url=JOB.url[:-1] + str(len(jobs))))
        self.site.search.return_value = jobs
        r = self.execute()
        self.assertEqual(r["counts"], {"confirmed": 6, "deferred": 2})
        self.assertEqual([item["employer_pass"] for item in r["items"] if item.get("attempted")],
                         ["first", "first", "second", "second", "third", "third"])
        self.assertEqual([call.args[0].company for call in self.site.apply.call_args_list],
                         ["North", "South"] * 3)

    def test_targeted_expansion_precedes_repeats_and_stops_at_budget(self):
        self.cfg["run"].update(queries=["Java"], additional_queries=[], salary_pages_per_query=0,
                               max_submissions=2, experience_pages_per_query=2)
        other = replace(JOB, company="New", url=JOB.url[:-1]+"5")
        def results(query, pages, *, whole_years=None, first_page=1):
            if first_page == 1:
                return [JOB, replace(JOB, title="Technical Consultant Java", url=JOB.url[:-1]+"6")]
            self.assertEqual((first_page, pages, whole_years), (3, 2, 3))
            return [JOB, other]
        self.site.search.side_effect = results
        r = self.execute()
        self.assertEqual([call.args[0] for call in self.site.apply.call_args_list], [JOB, other])
        self.assertEqual(r["unique_results"], 3)
        self.assertEqual(r["counts"], {"confirmed": 2, "deferred": 1})
        self.assertEqual(self.site.search.call_count, 4)

    def test_deeper_search_stops_on_duplicate_page(self):
        self.cfg["run"].update(queries=["Java"], additional_queries=[], salary_pages_per_query=0,
                               experience_pages_per_query=2)
        r = self.execute()
        self.site.search.assert_any_call("Java", 2, first_page=3, whole_years=3)
        self.site.search.assert_any_call("Java", 2, first_page=3, whole_years=4)
        self.assertEqual(self.site.search.call_count, 5)
        self.assertEqual(r["counts"], {"confirmed": 1})

    def test_deeper_named_employer_precedes_confidential_despite_duplicate_first_page(self):
        self.cfg["run"].update(queries=["Java"], additional_queries=[], salary_pages_per_query=0,
                               max_submissions=1, experience_pages_per_query=2)
        hidden = replace(JOB, company="Confidential")
        named = replace(JOB, company="Named", url=JOB.url[:-1]+"5")
        self.site.recommended.return_value = [hidden]
        self.site.search.side_effect = lambda *a, **kw: [named] if "first_page" in kw else [hidden]
        r = self.execute()
        self.site.apply.assert_called_once_with(named)
        self.assertEqual(r["counts"], {"confirmed": 1, "deferred": 1})

    def test_external_role_does_not_override_midnight_cutoff(self):
        self.site.search.return_value = [replace(JOB, status="external"),
                                         replace(JOB, company="Next", url=JOB.url[:-1]+"5")]
        clock = [TIME.replace(hour=23, minute=59)]
        def details(card):
            clock[0] += timedelta(minutes=1)
            return card
        self.site.details.side_effect = details
        r = run(self.store, self.cfg, self.launch, live=True, clock=lambda: clock[0])
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["counts"], {"external": 1})
        self.site.apply.assert_not_called()
