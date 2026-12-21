"""The offline demo runs without a user profile, browser or network."""
import csv
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from naukri.demo import generate


class DemoTests(unittest.TestCase):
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
