"""Offline coverage for opt-in job discovery at three and four years."""
import unittest
from dataclasses import replace

from naukri.matching import evaluate, evaluate_external, experience_excluded
from naukri.models import Job
from naukri.screening import resolve


PROFILE = dict(experience_years=3.5, target_min_years=3, target_max_years=5,
               preferred_max_years=4, allow_wider_experience=True,
               allow_exact_years=[3, 4, 5], range_years=[3, 4],
               minimum_lpa=18, preferred_lpa=19, preferred_max_lpa=21, official_notice_days=30)
JOB = Job(title="Java Developer", location="Pune", salary="Not Disclosed",
          description="Java and Spring Boot development.")


class SearchYearTests(unittest.TestCase):
    def test_bands_on_summary_and_in_description(self):
        for band in ("2-3 Yrs", "0–3 years", "1–3 yrs", "2 to 4 years", "2–5 years",
                     "3-5 years", "3–8 years", "4–6 years", "4–9 Yrs", "4 yr to 5 yrs",
                     "3.5-3.8 years", "3.6–4.1 years", "2.8–3.1 yrs", "4+ years",
                     "4 years and above", "minimum 4 years", "at least 4 years"):
            with self.subTest(band=band):
                self.assertFalse(experience_excluded(band, PROFILE))
                job = replace(JOB, experience=band, description=f"We require {band} of experience.")
                self.assertEqual(evaluate(job, PROFILE).action, "apply")
                self.assertEqual(evaluate_external(job, PROFILE).action, "review")

    def test_exact_numbers_stay_separate_from_bands(self):
        for field in ("3 years", "3.5 years", "4 years", "5 years", "5–5 years"):
            self.assertEqual(evaluate(replace(JOB, experience=field), PROFILE).action, "apply", field)
        for field in ("2 years", "2–2 years", "2-2.9 yrs", "3.1-3.4 yrs", "3.6-3.8 yrs",
                      "4.1–5 years", "over 4 years", "more than 4 years", "5+ years",
                      "minimum 5 years", "5–10 yrs", "7 years"):
            with self.subTest(field=field):
                self.assertTrue(experience_excluded(field, PROFILE))
                self.assertEqual(evaluate(replace(JOB, experience=field), PROFILE).action, "skip")
        for field in ("3 months", "Any", "5–4 years", ""):
            self.assertEqual(evaluate(replace(JOB, experience=field), PROFILE).action, "review")

    def test_other_requirements_still_matter(self):
        for detail in ("Requires 5+ years of experience", "4–6 years overall, minimum 5 years in Java",
                       "At least 5 years", "5 to 8 years development", "More than 4 years in Java",
                       "Less than 3 years", "Up to 2.5 years", "5 years and above",
                       "Experience: 5+", "Java 8+, Exp: 5+"):
            job = replace(JOB, experience="4–6 yrs", description=detail)
            self.assertEqual(evaluate(job, PROFILE).action, "review", detail)
            self.assertEqual(evaluate_external(job, PROFILE).action, "skip", detail)
        for detail in ("4+ years in Java", "2-3 years of Java development",
                       "Up to 3 years of experience", "We have 10+ years of experience.",
                       "Candidate age: 21-40 years", "Our software is 12 years old.",
                       "Contract duration: 1 to 2 years", "Notice period: 30 days",
                       "Java 8+ is required. Exp: 4+"):
            job = replace(JOB, experience="3–5 yrs", description=detail)
            self.assertEqual(evaluate(job, PROFILE).action, "apply", detail)
        self.assertEqual(evaluate(replace(JOB, experience="4–6 years", salary="17 LPA"), PROFILE).action, "skip")
        self.assertEqual(evaluate(replace(JOB, experience="2–3 years", description="Notice period: 7 days"),
                                  PROFILE).action, "review")

    def test_missing_experience_field_requires_clear_overall_statement(self):
        for detail in ("Experience: 4–6 years", "2-3 years of total experience", "4+ YOE"):
            self.assertEqual(evaluate(replace(JOB, description=detail), PROFILE).action, "apply", detail)
        for detail in ("4+ years in Java", "2–3 years", "Our company has 4–6 years of experience.",
                       "Candidate age: 25-40 years", "Contract duration: 2–3 years"):
            self.assertEqual(evaluate(replace(JOB, description=detail), PROFILE).action, "review", detail)

    def test_legacy_profiles_opt_out_and_screening_years_are_unchanged(self):
        legacy = {k: v for k, v in PROFILE.items() if k != "range_years"}
        for field in ("2–3 years", "4–6 years", "4+ years"):
            self.assertTrue(experience_excluded(field, legacy))
            self.assertFalse(experience_excluded(field, PROFILE))
        self.assertEqual(resolve("Total experience in years", {"total_years": PROFILE["experience_years"]}), "3.5")
