import unittest
from datetime import datetime, timedelta, timezone

from naukri.recency import freshness


IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 22, 8, tzinfo=IST)


class RecencyTests(unittest.TestCase):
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
