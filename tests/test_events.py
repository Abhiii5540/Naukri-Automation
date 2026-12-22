"""Offline event dates, independent of the vacancy's posting age."""
import unittest
from datetime import date

from naukri.breakdown import group
from naukri.events import event_decision
from naukri.models import Job


DAY = date(2028, 5, 20)


class EventTests(unittest.TestCase):
    def test_expired_walkins_and_drives_even_on_fresh_postings(self):
        for title in ("Walk in -12 May - Data Analyst", "Walk-in 12th May 2028",
                      "12 May WalkIn Engineer", "Walk-in drive May 12th, 2028",
                      "Hiring drive 15/05/2028", "Recruitment drive on 2028-05-12",
                      "Walk-in on 12–18 May", "Walk in 12 May'28",
                      "Walk-in from 12 May to 15 May 2028"):
            with self.subTest(title=title):
                result = event_decision(Job(title=title, posted="1 hour ago"), DAY)
                self.assertEqual(result.action, "skip")
                self.assertEqual(group({"status": result.action, "reason": result.reason}), "Expired event")
        self.assertEqual(group({"status": "skip", "reason": "Posting age exceeds limit."}), "Posting age")

    def test_card_details_and_event_widget(self):
        card = Job(description="Walkin interview on 12 May")
        self.assertEqual(event_decision(Job(title="Data Analyst"), DAY, card).action, "skip")
        detail = Job(description="Posted 19 May. Interview on 12 May 2028.")
        self.assertEqual(event_decision(detail, DAY).action, "skip")
        self.assertEqual(event_decision(Job(event="Time and Venue 12 May 2028 10am"), DAY).action, "skip")

    def test_date_uncertainty_is_reviewed(self):
        for title in ("Walk in on Saturday", "Walk-in 31 November", "Walkin 05/06/2028"):
            self.assertEqual(event_decision(Job(title=title), DAY).action, "review")
        changed = Job(title="Walkin 12 May", description="Walkin now on 23 May 2028")
        self.assertEqual(event_decision(changed, DAY).action, "review")

    def test_today_future_and_ongoing_events(self):
        for title in ("Walkin 20 May", "Walk-in 23 May", "Hiring drive May 20–24",
                      "Walkin 12th-24th May", "Walk in 12 May to 24 May", "Walk-in 15 May 2029"):
            with self.subTest(title=title):
                self.assertIsNone(event_decision(Job(title=title), DAY))
        self.assertIsNone(event_decision(Job(title="Walk-in on 2 Jan"), date(2028, 12, 29)))
        self.assertEqual(event_decision(Job(title="Walk-in 31 Dec"), date(2029, 1, 3)).action, "skip")

    def test_unrelated_dates_do_not_expire_jobs(self):
        for text in ("Posted 12 May. Build services for walk-in customers.",
                     "Interview on-site after phone screening.", "Posted 12 May",
                     "Project started 12 May. Data analyst.", "Interview on request."):
            self.assertIsNone(event_decision(Job(title="Analyst", posted="12 May", description=text), DAY))
