import unittest
from datetime import datetime, timedelta, timezone

from naukri.recency import age_band, freshness, posting_age, posting_age_hours, posting_band


IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 22, 8, tzinfo=IST)


class RecencyTests(unittest.TestCase):
    def test_custom_windows_include_boundaries_and_preserve_legacy_configs(self):
        filters = dict(preferred_age_hours=12, max_age_days=2)
        self.assertEqual(age_band("12h", NOW, filters), "fresh")
        self.assertEqual(age_band("721m", NOW, filters), "fallback")
        self.assertEqual(age_band("2 days ago", NOW, filters), "fallback")
        self.assertEqual(age_band("49h", NOW, filters), "expired")
        self.assertEqual(age_band("a week ago", NOW, filters), "expired")
        self.assertEqual(age_band("12 hours ago", NOW, {"max_age_days": 1}), "fresh")
        self.assertEqual(age_band("25 hours ago", NOW, {"max_age_days": 1}), "expired")
        self.assertEqual(age_band("4d", NOW, {"max_age_days": 10}), "fallback")
        for legacy in ({}, {"preferred_age_hours": 12}):
            self.assertEqual(age_band("30 days ago", NOW, legacy), "fresh")
            self.assertEqual(posting_band("", "", NOW, legacy), "fresh")
        self.assertEqual(freshness("13h", NOW, 12), 0)
        self.assertGreater(freshness("4d", NOW, 120), 0)
        self.assertEqual(posting_age("Published on 2026-12-22 07:00 IST", NOW), 3600)
        self.assertIsNone(posting_age("yesterday or earlier", NOW))

    def test_zero_maximum_retains_the_priority_window_without_an_upper_cutoff(self):
        filters = dict(max_age_days=0, preferred_age_hours=36)
        self.assertEqual(age_band("36h", NOW, filters), "fresh")
        self.assertEqual(age_band("36h ago", NOW, {"max_age_days": 0}), "fresh")
        self.assertEqual(age_band("37h", NOW, filters), "fallback")
        self.assertEqual(posting_age_hours("just now", "", NOW), 0)
        self.assertEqual(posting_age_hours("75 minutes ago", "", NOW), 1.25)
        self.assertEqual(posting_age_hours("", "2026-12-14T02:30:00Z", NOW), 192)
        for days in (4, 5, 6, 7, 8, 14, 31, 366):
            label = f"Posted: {days} Days Ago"
            self.assertEqual(age_band(label, NOW, filters), "fallback")
            self.assertEqual(posting_age_hours(label, "", NOW), days * 24)

    def test_coarse_dates_supply_a_minimum_age_only(self):
        for label, days in (("2+ days ago", 2), ("1 week ago", 7), ("2 wks ago", 14),
                            ("3+ weeks ago", 21), ("Posted: 30 + days ago", 30),
                            ("a month ago", 28), ("2 months ago", 56), ("1 year ago", 365)):
            with self.subTest(label=label):
                self.assertEqual(age_band(label, NOW, {"max_age_days": 0}), "fallback")
                self.assertEqual(posting_age_hours(label, "", NOW), days * 24)
                self.assertEqual(age_band(label, NOW, {"max_age_days": days}), "unknown")
                self.assertEqual(age_band(label, NOW, {"max_age_days": days - 1}), "expired")

    def test_older_card_or_detail_controls_the_order(self):
        for card, detail, days in (("1 week ago", "9 days ago", 9),
                                   ("3+ weeks ago", "30+ days ago", 30),
                                   ("3 weeks ago", "2 hours ago", 21),
                                   ("8 Days Ago", "4 days ago", 8)):
            self.assertEqual(posting_band(card, detail, NOW, {"max_age_days": 0}), "fallback")
            self.assertEqual(posting_age_hours(card, detail, NOW), days * 24)

    def test_unknown_dates_still_require_review_without_a_cutoff(self):
        filters = dict(max_age_days=0)
        for label in ("", None, "new", "2026-12-28", "Apply by 4 days", "0+ weeks ago", "3-5 yrs"):
            self.assertEqual(age_band(label, NOW, filters), "unknown")
            self.assertIsNone(posting_age_hours(label, "", NOW))
        self.assertEqual(posting_band("4d ago", "invalid date", NOW, filters), "unknown")

    def test_two_posting_windows(self):
        filters = dict(preferred_age_hours=72, max_age_days=7)
        for tier, labels in {
            "fresh": ("72 hours ago", "3 days ago", "Posted: 2h ago", "2026-12-19T02:30:00Z"),
            "fallback": ("2026-12-19T02:29:59Z", "73h ago", "7 Days Ago", "168 hours ago"),
            "expired": ("169 hours ago", "2026-12-15T02:29:59Z", "8 days ago", "30+ days ago",
                        "2 weeks ago", "3+ weeks ago", "1 month ago"),
            "unknown": ("", "7+ days ago", "1 week ago", "2026-12-26", "new", "recruiter active 1h ago"),
        }.items():
            for label in labels:
                self.assertEqual(age_band(label, NOW, filters), tier, label)
        self.assertEqual(posting_band("1 week ago", "7 days ago", NOW, filters), "fallback")
        self.assertEqual(posting_band("8 days ago", "2 days ago", NOW, filters), "expired")
        self.assertEqual(posting_band("1h ago", "169h ago", NOW, filters), "expired")
        self.assertEqual(posting_band("4 days ago", "1 day ago", NOW, filters), "fallback")
        self.assertEqual(posting_band("", "2h ago", NOW, filters), "fresh")

    def test_newest_first_through_72_hours(self):
        labels = ["Just now", "30 secs ago", "Posted: 2 min ago", "an hour ago",
                  "Posted 5h ago", "Today", "23 hrs ago", "1d ago", "Yesterday",
                  "2 DAYS AGO", "49 hours ago", "3 days ago"]
        scores = [freshness(label, NOW) for label in labels]
        self.assertTrue(all(a > b for a, b in zip(scores, scores[1:])))
        self.assertGreater(scores[-1], 0)
        self.assertEqual(scores[-1], freshness("72h ago", NOW))
        self.assertEqual(scores[-1], freshness("2026-12-19T08:00:00+05:30", NOW))
        for label in ("73h ago", "4d ago", "30+ days ago", "2026-12-19T07:59:59.999+05:30"):
            self.assertEqual(freshness(label, NOW), 0, label)

    def test_same_moment_across_time_zones(self):
        one_day = freshness("a day ago", NOW)
        for stamp in ("2026-12-21T02:30:00Z", "2026-12-21 02:30 UTC", "2026-12-21T08:00+0530",
                      "2026-12-21 08:00:00 IST", "Posted on: 2026-12-21T08:00:00",
                      "2026-12-20T18:30:00-08:00", "1440 mins ago", "24 hr ago"):
            self.assertEqual(freshness(stamp, NOW.astimezone(timezone.utc)), one_day, stamp)
        self.assertEqual(freshness("2026-12-21 08:00", NOW.replace(tzinfo=None)), one_day)

    def test_calendar_labels_use_indian_midnight(self):
        before_utc_midnight = datetime(2026, 12, 21, 20, 30, tzinfo=timezone.utc)
        today = freshness("2h ago", before_utc_midnight)
        for label in ("today", "2026-12-22", "Posted on 22 December 2026", "22 Dec 2026"):
            self.assertEqual(freshness(label, before_utc_midnight), today, label)

    def test_no_boost_for_missing_ambiguous_or_unrelated_text(self):
        for label in (None, "", "new", "Posted", "am", "as", "Posted -1h ago", "8-20 LPA", "3-5 yrs", "5 days office",
                      "Apply in 1 day", "2+ days ago", "1 month ago", "20261221", "12/11/2026",
                      "2026-12-31", "2026-12-22T08:00:00.001+05:30", "2026-12-99", "31 Feb 2026",
                      "2026-12-21T08:00+05:77", "2026-12-21T08:00 PST", "9" * 200 + " hours ago"):
            self.assertEqual(freshness(label, NOW), 0, label)
