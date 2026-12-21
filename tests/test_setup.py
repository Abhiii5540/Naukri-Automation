import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from naukri.matching import evaluate
from naukri.models import Blocked, Job
from naukri.run import ROOT, load_config, pdf_data, require_preview, settings_id
from naukri.setup import configure
from naukri.storage import LocalStore


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(redirect_stdout(io.StringIO()))
        self.root = Path(tmp.name)
        (self.root / "config.example.toml").write_bytes((ROOT / "config.example.toml").read_bytes())
        self.pdf = self.root / "Example Candidate (2).pdf"
        self.pdf.write_bytes(b"%PDF-1.7\nOffline example")
        self.store = LocalStore(self.root / "private")

    def setup_app(self, role="", skills="", *, years="2.5", save="YES"):
        replies = ['Example "Test" Candidate', f'"{self.pdf}"', years, "12", "Jaipur, Remote",
                   "", "", role] + ([skills] if role else []) + [save]
        with patch("builtins.input", side_effect=replies):
            self.assertEqual(configure(self.root), save == "YES")
        if save == "YES":
            return load_config(self.root / "config.toml")

    def test_personalized_java_setup_and_receipt(self):
        cfg = self.setup_app()
        self.assertEqual(cfg["account"]["name"], 'Example "Test" Candidate')
        self.assertEqual(cfg["account"]["resume"], self.pdf.name)
        self.assertEqual(pdf_data(self.store, cfg["account"]), self.pdf.read_bytes())
        self.assertEqual(cfg["filters"]["experience_years"], 2.5)
        self.assertEqual(cfg["filters"]["range_years"], [])
        self.assertEqual(cfg["filters"]["allow_exact_years"], [])
        self.assertEqual(cfg["run"]["max_submissions"], 5)
        self.assertEqual(cfg["run"]["max_per_employer"], 1)
        self.assertEqual(cfg["filters"]["preferred_locations"], ["Jaipur", "Remote"])
        with self.assertRaises(Blocked):
            require_preview(self.store, cfg)
        self.store.put("preview-ok.json", json.dumps(dict(valid=True, settings_id=settings_id(self.store, cfg))).encode())
        require_preview(self.store, cfg)
        cfg["filters"]["minimum_lpa"] = 10
        with self.assertRaises(Blocked):
            require_preview(self.store, cfg)
        cfg["filters"]["minimum_lpa"] = 12
        self.store.put("screening.toml", b"official_notice_days = 14")
        with self.assertRaises(Blocked):
            require_preview(self.store, cfg)

    def test_custom_search_and_matching(self):
        cfg = self.setup_app("Data Analyst, BI Analyst", "SQL, Power BI")
        self.assertEqual(cfg["run"]["queries"], ["Data Analyst", "BI Analyst"])
        self.assertFalse(cfg["run"]["additional_queries"])
        for title, skills, experience, salary, action in (
            ("Senior Data Analyst", "Power BI", "2-4 yrs", "12-16 LPA", "apply"),
            ("BI Analyst", "SQL", "2-4 yrs", "", "apply"),
            ("Data Analyst", "NoSQL", "2-4 yrs", "", "skip"),
            ("Data Analyst Intern", "SQL", "2-4 yrs", "", "skip"),
            ("Java Developer", "SQL", "2-4 yrs", "", "skip"),
            ("Data Analyst", "SQL", "4-6 yrs", "", "skip"),
            ("Data Analyst", "SQL", "2-4 yrs", "5-9 LPA", "skip")
        ):
            job = Job(title=title, company="Example", location="Jaipur", experience=experience,
                      salary=salary, skills=skills, status="direct")
            with self.subTest(job=job):
                self.assertEqual(evaluate(job, cfg["filters"]).action, action)

    def test_update_pdf_preserves_configuration(self):
        cfg = self.setup_app(years="0")
        with self.assertRaises(ValueError):
            configure(self.root)
        self.pdf.write_bytes(b"%PDF-1.7\nAnother example")
        with patch("builtins.input", side_effect=[str(self.pdf), "yes"]):
            self.assertTrue(configure(self.root, replace_pdf=True))
        updated = load_config(self.root / "config.toml")
        self.assertNotEqual(updated["account"]["sha256"], cfg["account"]["sha256"])
        self.assertEqual(updated["filters"], cfg["filters"])
        self.assertEqual(updated["run"], cfg["run"])
        self.assertEqual(pdf_data(self.store, updated["account"]), self.pdf.read_bytes())

    def test_cancel_or_bad_input_writes_no_personal_files(self):
        self.setup_app(save="no")
        self.pdf.write_bytes(b"not a PDF")
        with self.assertRaises(ValueError):
            self.setup_app()
        self.assertFalse((self.root / "config.toml").exists())
        self.assertFalse((self.root / "private/approved.pdf").exists())
