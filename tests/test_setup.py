import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from naukri.matching import evaluate
from naukri.models import Blocked, Job
from naukri.run import ROOT, encode, load_config, pdf_data, require_preview, settings_id, validate_config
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

    def setup_app(self, role="", skills="", *, years="2.5", save="YES", cities="Jaipur, Remote",
                  restrict="", days="", hours="", java=("", "", "", ""), custom=()):
        replies = ['Example "Test" Candidate', f'"{self.pdf}"', years, "12", cities]
        if cities:
            replies.append(restrict)
        replies.extend([days, hours, "", "", role] + ([skills, *custom] if role else list(java)) + [save])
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
        self.assertTrue(cfg["filters"]["restrict_locations"])
        self.assertTrue(cfg["filters"]["require_java"])
        self.assertEqual(cfg["filters"]["skill_evidence"], "requirements")
        self.assertEqual(cfg["filters"]["java_preferred_with"], ["Python"])
        self.assertEqual(cfg["filters"]["java_mixed_with"], ["Python"])
        self.assertFalse(cfg["filters"]["allow_flexcube"])
        self.assertFalse(cfg["filters"]["allow_banking_consultants"])
        self.assertEqual(cfg["filters"]["preferred_age_hours"], 72)
        self.assertEqual(cfg["filters"]["max_age_days"], 0)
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

    def test_java_allowances_can_be_configured_independently(self):
        cfg = self.setup_app(java=("yes", "yes", "4", "2", "unknown", "Go, PYTHON, go", "none", "", ""))
        f = cfg["filters"]
        self.assertEqual(f["skill_evidence"], "requirements_and_tags")
        self.assertEqual(f["java_preferred_with"], ["Go", "Python"])
        self.assertEqual(f["java_mixed_with"], [])
        self.store.put("preview-ok.json", json.dumps(dict(valid=True, settings_id=settings_id(self.store, cfg))).encode())
        require_preview(self.store, cfg)
        f["java_mixed_with"] = ["Ruby"]
        with self.assertRaises(Blocked):
            require_preview(self.store, cfg)

    def test_existing_java_settings_load_but_old_preview_needs_refresh(self):
        cfg = self.setup_app()
        f = cfg["filters"]
        for key in ("skill_evidence", "java_preferred_with", "java_mixed_with", "custom_skill_match"):
            del f[key]
        validate_config(cfg)
        old_id = hashlib.sha256(encode(cfg) + b"\0").hexdigest()
        self.store.put("preview-ok.json", encode(dict(valid=True, settings_id=old_id)))
        with self.assertRaises(Blocked):
            require_preview(self.store, cfg)
        job = Job(title="Python Developer", location="Jaipur", experience="2-4 years",
                  description="Strong Python skills.", skills="Java")
        self.assertEqual(evaluate(job, f).action, "skip")
        self.assertEqual(evaluate(replace(job, description="Python mandatory. Java preferred."), f).action, "apply")

    def test_custom_search_and_matching(self):
        cfg = self.setup_app("Data Analyst, BI Analyst", "SQL, Power BI", custom=("", ""))
        self.assertFalse(cfg["filters"]["require_java"])
        self.assertEqual(cfg["filters"]["skill_evidence"], "full_listing")
        self.assertEqual(cfg["filters"]["custom_skill_match"], "any")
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

    def test_require_all_custom_skills_in_requirements(self):
        cfg = self.setup_app("Data Analyst", "SQL, Power BI", custom=("1", "yes"))
        f = cfg["filters"]
        self.assertEqual(f["skill_evidence"], "requirements")
        self.assertEqual(f["custom_skill_match"], "all")
        job = Job(title="Data Analyst", location="Jaipur", experience="2-4 years", skills="SQL, Power BI",
                  description="SQL experience required.")
        self.assertEqual(evaluate(job, f).action, "skip")
        job = replace(job, description="SQL and Power BI experience required.")
        self.assertEqual(evaluate(job, f).action, "apply")

    def test_custom_titles_without_skills_need_no_technology_prompts(self):
        f = self.setup_app("Accounts Assistant")["filters"]
        self.assertEqual(f["custom_skills"], [])

    def test_rank_only_locations_and_optional_banking_searches(self):
        cfg = self.setup_app(restrict="no", days="4", hours="36", java=("yes", "no", "yes", "yes"))
        f = cfg["filters"]
        self.assertEqual((f["max_age_days"], f["preferred_age_hours"]), (4, 36))
        self.assertFalse(f["restrict_locations"])
        self.assertTrue(f["allow_flexcube"] and f["allow_banking_consultants"])
        self.assertIn("Banking Consultant", cfg["run"]["additional_queries"])
        self.assertIn("Oracle FLEXCUBE", cfg["run"]["additional_queries"])
        for role in ("Banking Consultant", "FLEXCUBE Developer"):
            job = Job(title=role, location="Pune", experience="2-4 years", skills="SQL")
            self.assertEqual(evaluate(job, f).action, "apply")

    def test_all_india_with_short_window_and_broad_roles(self):
        cfg = self.setup_app(cities="", days="1", java=("no",))
        f = cfg["filters"]
        self.assertFalse(f["require_java"])
        self.assertFalse(f["restrict_locations"])
        self.assertEqual(f["preferred_locations"], [])
        self.assertEqual(f["preferred_age_hours"], 24)
        self.assertEqual(f["max_age_days"], 1)

    def test_explicit_unlimited_age_with_custom_priority_window(self):
        cfg = self.setup_app(days="0", hours="36", role="Data Analyst", skills="SQL", custom=("",))
        self.assertEqual(cfg["filters"]["max_age_days"], 0)
        self.assertEqual(cfg["filters"]["preferred_age_hours"], 36)
        self.store.put("preview-ok.json", json.dumps(dict(valid=True, settings_id=settings_id(self.store, cfg))).encode())
        cfg["filters"]["max_age_days"] = 7
        with self.assertRaises(Blocked):
            require_preview(self.store, cfg)

    def test_invalid_preferences_are_rejected_before_live_use(self):
        cfg = self.setup_app()
        for overrides in (dict(max_age_days=-1), dict(preferred_age_hours=0),
                          dict(max_age_days=False), dict(max_age_days=0.0), dict(max_age_days="0"),
                          dict(preferred_age_hours=True), dict(preferred_age_hours=-1),
                          dict(preferred_age_hours=49, max_age_days=2),
                          dict(max_age_days=True), dict(restrict_locations="yes"),
                          dict(preferred_locations=[]), dict(preferred_locations=["Pune, Jaipur"]),
                          dict(allow_flexcube=1), dict(allow_banking_consultants="true"),
                          dict(skill_evidence="anything"), dict(custom_skill_match="some"),
                          dict(java_mixed_with="Python"), dict(java_preferred_with=["unknown"]),
                          dict(java_mixed_with=[None]), dict(java_preferred_with=[""]),
                          dict(require_java="false"), dict(preferred_skills="Kafka")):
            with self.subTest(change=overrides), self.assertRaises(ValueError):
                validate_config(dict(cfg, filters=dict(cfg["filters"], **overrides)))

    def test_prior_config_still_loads_and_remains_broad(self):
        cfg = self.setup_app()
        f = cfg["filters"]
        for key in ("require_java", "allow_flexcube", "allow_banking_consultants",
                    "skill_evidence", "custom_skill_match", "java_preferred_with", "java_mixed_with",
                    "restrict_locations", "max_age_days", "preferred_age_hours"):
            del f[key]
        validate_config(cfg)
        job = Job(title="Backend Engineer", skills="REST APIs", location="Kolkata", experience="2-4 years")
        self.assertEqual(evaluate(job, f).action, "apply")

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
