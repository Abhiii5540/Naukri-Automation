"""The offline demo runs without a user profile, browser or network."""
import csv
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from naukri.demo import generate


class DemoTests(unittest.TestCase):
    @patch("naukri.comparison._infer", side_effect=AssertionError("Demo must not load the model"))
    @patch("socket.socket", side_effect=AssertionError("Unexpected network call"))
    @patch("naukri.__main__.browser", side_effect=AssertionError("Unexpected browser"))
    @patch("naukri.__main__.PrivateStore", side_effect=AssertionError("Unexpected private store"))
    def test_outputs_are_local_reproducible_and_self_contained(self, *_):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            dashboard = generate(root)
            self.assertEqual(dashboard, root / "demo-reports" / "daily.html")
            self.assertEqual(list(root.iterdir()), [dashboard.parent])
            first = dashboard.read_bytes()
            self.assertEqual(generate(root).read_bytes(), first)
            self.assertIn(b"5 of 5 applications confirmed", first)
            for path in dashboard.parent.iterdir():
                if path.name == ".store.lock":
                    continue
                text = path.read_text(encoding="utf-8-sig")
                self.assertNotRegex(text, r"https?://")
                if path.suffix == ".html":
                    self.assertIn("Offline demo", text)
                    for href in re.findall(r'href="([^"]+)"', text):
                        if not href.startswith("#"):
                            self.assertTrue((path.parent / href).is_file(), href)
            with (dashboard.parent / "applications.csv").open(encoding="utf-8-sig") as source:
                self.assertEqual(len(list(csv.DictReader(source))), 5)
            checklist = (dashboard.parent / "manual-review.txt").read_text(encoding="utf-8-sig")
            self.assertIn("OFFLINE DEMO", checklist)
            self.assertIn("UNFINISHED RECRUITER QUESTIONS (1)", checklist)
            self.assertIn("APPLY ON EMPLOYER WEBSITES (3)", checklist)

    def test_illustrative_scores_and_exclusions(self):
        with tempfile.TemporaryDirectory() as folder:
            page = generate(Path(folder))
            html = page.read_text(encoding="utf-8")
            self.assertIn("9 of 24", html)
            self.assertIn('href="2026-06-17-matches.html"', html)
            compare = (page.parent / "2026-06-17-matches.html").read_text(encoding="utf-8")
            self.assertIn("Illustrative scores", compare)
            self.assertIn('href="2026-06-17-matches.csv"', compare)
            self.assertIn("Check résumé", compare)
            with (page.parent / "2026-06-17-matches.csv").open(encoding="utf-8-sig") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 24)
            self.assertEqual({row["Score basis"] for row in rows}, {"Fictional demo"})
            self.assertEqual(sum(row["Status"] == "confirmed" for row in rows), 5)
            self.assertEqual(sum(bool(row["Hybrid / 100"]) for row in rows), 9)
            by_name = {row["Employer"]: row for row in rows}
            sample = by_name["Acorn Harbor"]
            self.assertEqual(sample["Rule / 109"], "64")
            self.assertEqual(sample["Semantic / 100"], "78.0")
            self.assertEqual(sample["Hybrid / 100"], "70.3")
            self.assertEqual(sample["Skills not found in résumé text"], "Kafka")
            excluded = by_name["Nimbus Harbor"]
            self.assertEqual(excluded["Semantic / 100"], "82.0")
            self.assertEqual(excluded["Status"], "skip")
            self.assertEqual(excluded["Rule / 109"], "")
            self.assertEqual(excluded["Hybrid / 100"], "")
