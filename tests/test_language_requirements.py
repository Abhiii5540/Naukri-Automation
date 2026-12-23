"""Synthetic JDs with separate search chips, requirements and bonus lists."""
from dataclasses import replace
import unittest

from naukri.breakdown import group
from naukri.java_policy import java_priority
from naukri.matching import evaluate, evaluate_external, role_evidence
from naukri.models import Job
from naukri.run import ROOT, load_config
from naukri.technology import SUPPORTED_BACKENDS


class LanguageRequirementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.filters = load_config(ROOT / "config.example.toml")["filters"]
        cls.job = Job(title="Backend Developer", company="Example", experience="2-6 years",
                      location="Bengaluru", salary="Not Disclosed", status="direct",
                      skills="Java, Spring Boot, JavaScript, Python, Kafka, SQL, React")

    def test_python_role_with_java_in_chips_and_at_end_of_bonus_list(self):
        lines = ["Responsibilities", "Build agent services in Python", "Requirements",
                 "Strong Python skills", "Unit testing", "Nice to have", "Azure AI", "Java", "React"]
        for separator in ("\n", " "):
            job = replace(self.job, title="Python Developer with AI Agents", description=separator.join(lines))
            self.assertEqual(java_priority(*role_evidence(job, self.filters)), 0)
            for check in (evaluate, evaluate_external):
                decision = check(job, self.filters)
                self.assertEqual(decision.action, "skip")
                self.assertIn("optional", decision.reason)
                self.assertEqual(group(dict(status="skip", reason=decision.reason)), "Role or technology")

    def test_chips_alone_never_authorize_an_application(self):
        for title, body in [
                ("Software Developer", "Create REST services with Kafka"),
                ("Python Developer", "Implement APIs using Python and Django"),
                ("Full Stack Developer", "Develop applications with JavaScript and React"),
                ("Technical Consultant", "Experience with C# and .NET"),
                ("Backend Engineer", "Build Go microservices and APIs"),
                ("PHP Developer", "Maintain Laravel applications")]:
            with self.subTest(title=title):
                job = replace(self.job, title=title, description=body)
                result = evaluate(job, self.filters)
                self.assertEqual(result.action, "skip")
                self.assertIn("Key Skills", result.reason)
                self.assertEqual(evaluate_external(job, self.filters).action, "skip")

    def test_optional_or_conflicting_language_is_insufficient(self):
        for body in (
            "Build APIs. Good-to-have: Kafka, Spring Boot and Java.",
            "Required: REST. Nice to have qualifications: SQL and Java.",
            "Build APIs. Key skills: Hibernate, J2EE, SQL.",
            "Java and Spring Boot are optional.",
            "Familiarity with Java would be an added advantage.",
            "Java (optional)",
            "Java is a nice-to-have.",
            "Strong Python skills. JavaScript preferred.",
            "Strong Python skills. Java is not preferred.",
            "Strong Python skills. Java exposure. AWS preferred.",
            "Python mandatory. AWS preferred. Java exposure.",
            "Strong Python development skills. AWS preferred\nJava exposure.",
            "Mandatory skills: Python, PHP. Java preferred.",
            "Strong Python skills. Nice to have: Java preferred.",
            "Strong Python skills. Key Skills: Java preferred.",
            "Strong Python skills. Preferred qualifications: JavaScript.",
            "Strong PHP skills. Python mandatory. Java preferred.",
            "Strong hands-on knowledge of Python. Experience with Java.",
            "Python (primary skill) and Java",
            "Strong PHP development skills. We also use Java.",
            "Strong Python skills, Java or Kotlin for other services.",
            "Java required. Python proficiency is mandatory.",
            "Mandatory .NET skills. Integrate with Java.",
        ):
            with self.subTest(body=body):
                self.assertEqual(evaluate(replace(self.job, description=body), self.filters).action, "skip")

    def test_supported_java_work_and_language_choices_still_qualify(self):
        for body in (
            "Strong Python or Java skills.", "Strong Java or Python skills.",
            "Any one of Go, Python, Java", "Python, Java, or Go required",
            "Java/Python", "Required: Java. Nice to have: strong Python.",
            "Good to have: Python\nRequirements\nSpring Boot",
            "Build Java services. No Python required.",
            "Java is the preferred language. Python is optional.",
            "Backend development in Spring MVC with React and Node.js",
        ):
            with self.subTest(body=body):
                job = replace(self.job, description=body, skills="Python")
                self.assertEqual(evaluate(job, self.filters).action, "apply")
                self.assertEqual(evaluate_external(job, self.filters).action, "review")

    def test_explicit_java_preference_allows_mandatory_python(self):
        for body in (
            "Python mandatory, Java preferred.",
            "Strong Python skills. Java preferred.",
            "Python is required. Java is the preferred language.",
            "Mandatory: Python. Core Java experience is highly preferred.",
            "Python required. Preferred language: Java.",
            "Requirements\nStrong Python skills\nPreferred qualifications\nSQL\nJava",
            "Strong Python skills. Java (preferred).",
        ):
            for title in ("Backend Developer", "Python Developer"):
                with self.subTest(title=title, body=body):
                    job = replace(self.job, title=title, description=body, skills="Python")
                    self.assertEqual(evaluate(job, self.filters).action, "apply")
                    self.assertEqual(evaluate_external(job, self.filters).action, "review")
                    self.assertEqual(java_priority(*role_evidence(job, self.filters)), 1)

    def test_ambiguous_java_python_roles_qualify_after_dedicated_java(self):
        mixed = replace(self.job, title="Java + Python + Cloud", description="Good communication and teamwork.")
        for title in ("Java + Python + Cloud", "Python & Java Developer", "Java + Python"):
            with self.subTest(title=title):
                job = replace(mixed, title=title)
                self.assertEqual(evaluate(job, self.filters).action, "apply")
                self.assertEqual(java_priority(*role_evidence(job, self.filters)), 1)
        for body in ("Build services in Java + Python.", "Python and Java"):
            job = replace(self.job, title="Python Developer", description=body)
            self.assertEqual(evaluate(job, self.filters).action, "apply")
            self.assertEqual(java_priority(*role_evidence(job, self.filters)), 1)
        self.assertEqual(evaluate(replace(mixed, title="Java + PHP Developer"), self.filters).action, "review")
        self.assertEqual(evaluate(replace(mixed, title="Java + Python Tester"), self.filters).action, "skip")
        self.assertEqual(evaluate(replace(mixed, salary="8-15 LPA"), self.filters).action, "skip")
        self.assertEqual(evaluate(replace(mixed, location="Chennai"), self.filters).action, "skip")
        self.assertEqual(evaluate(replace(mixed, title="Java or Python Developer"), self.filters).action, "apply")
        self.assertEqual(evaluate(replace(mixed, description="Strong Python skills required."), self.filters).action, "skip")
        fullstack = replace(self.job, title="Full Stack Developer - Node.js",
                            description="Develop Java services with React and Node.js.")
        self.assertEqual(evaluate(fullstack, self.filters).action, "apply")

    def test_domain_exceptions_and_broad_matching_are_separate(self):
        for title in ("Oracle FLEXCUBE Developer", "Core Banking Consultant"):
            job = replace(self.job, title=title, description="Implement core banking solutions.")
            enabled = dict(self.filters, allow_banking_consultants=True, allow_flexcube=True)
            self.assertEqual(evaluate(job, enabled).action, "apply")
        job = replace(self.job, description="Build REST APIs.")
        self.assertEqual(evaluate(job, dict(self.filters, require_java=False)).action, "apply")

    def test_independent_lists_and_alternatives(self):
        for preferred, mixed in (([], []), (["Python"], []), ([], ["Python"]), (["Python"], ["Python"])):
            f = dict(self.filters, java_preferred_with=preferred, java_mixed_with=mixed)
            for title, description, action in (
                ("Python Developer", "Python mandatory, Java preferred.", "apply" if preferred else "skip"),
                ("Backend Developer", "Mandatory Skills\nPython\nJava preferred.", "apply" if preferred else "skip"),
                ("Backend Developer", "Python: mandatory. Java: preferred.", "apply" if preferred else "skip"),
                ("Java + Python", "Build APIs.", "apply" if mixed else "review"),
                ("Software Engineer", "Build services in Java + Python.", "apply" if mixed else "review"),
                ("Java or Python Developer", "Build APIs.", "apply"),
                ("Backend Engineer", "Java or Python required.", "apply"),
                ("Java + Python", "Strong Python skills.", "skip"),
                ("Python Developer", "Strong Python skills. Nice to have: Java.", "skip"),
            ):
                with self.subTest(title=title, text=description, preferred=preferred, mixed=mixed):
                    job = replace(self.job, title=title, description=description)
                    self.assertEqual(evaluate(job, f).action, action)
                    self.assertEqual(evaluate_external(job, f).action, "review" if action == "apply" else "skip")

    def test_each_configurable_backend_respects_both_allowances(self):
        disabled = dict(self.filters, java_preferred_with=[], java_mixed_with=[])
        for name in SUPPORTED_BACKENDS:
            with self.subTest(name=name):
                languages = [name.lower()]
                primary = replace(self.job, title=f"{name} Developer",
                                  description=f"Mandatory: {name}. Java experience preferred.")
                mixed = replace(self.job, title=f"Java + {name} Developer", description="Build APIs.")
                for job, key in ((primary, "java_preferred_with"), (mixed, "java_mixed_with")):
                    self.assertNotEqual(evaluate(job, disabled).action, "apply")
                    f = dict(disabled, **{key: languages})
                    self.assertEqual(evaluate(job, f).action, "apply")
                    self.assertEqual(java_priority(*role_evidence(job, f), f), 1)
                pure = replace(primary, description=f"Mandatory: {name}.")
                self.assertEqual(evaluate(pure, dict(disabled, java_preferred_with=languages)).action, "skip")

    def test_preference_heading_is_respected_in_all_modes(self):
        for mode in ("requirements", "requirements_and_tags", "full_listing"):
            f = dict(self.filters, skill_evidence=mode)
            job = replace(self.job, title="Python Developer", skills="Python",
                          description="Strong Python skills. Preferred qualifications: Java.")
            self.assertEqual(evaluate(job, f).action, "apply")
            self.assertEqual(evaluate(job, dict(f, java_preferred_with=[])).action, "skip")

    def test_skill_evidence_switches_in_both_modes(self):
        for mode, tag, bonus in (("requirements", "skip", "skip"),
                                 ("requirements_and_tags", "apply", "skip"),
                                 ("full_listing", "apply", "apply")):
            for custom in (False, True):
                f = dict(self.filters, skill_evidence=mode)
                if custom:
                    f.update(custom_titles=["Backend Developer"], custom_skills=["Java"])
                for tags, body, expected in (
                    ("Java", "Build services.", tag),
                    ("", "Build services.\nNice to have\nCloud\nJava", bonus),
                    ("", "Build services. Java is a plus.", bonus),
                    ("", "Build services. Java is a nice-to-have.", bonus),
                    ("", "Nice to have: SQL\nRequirements\nBuild services in Java.", "apply"),
                ):
                    with self.subTest(mode=mode, custom=custom, body=body):
                        job = replace(self.job, skills=tags, description=body)
                        self.assertEqual(evaluate(job, f).action, expected)

    def test_require_all_custom_skills_uses_the_selected_evidence(self):
        f = dict(self.filters, custom_titles=["Data Analyst"], custom_skills=["SQL", "Power BI"],
                 skill_evidence="requirements", custom_skill_match="all")
        job = replace(self.job, title="Data Analyst", skills="SQL, Power BI",
                      description="Required skills: SQL\nGood to have: Power BI")
        self.assertEqual(evaluate(job, f).action, "skip")
        self.assertEqual(evaluate(job, dict(f, custom_skill_match="any")).action, "apply")
        self.assertEqual(evaluate(job, dict(f, skill_evidence="requirements_and_tags")).action, "apply")
        self.assertEqual(evaluate(replace(job, description="SQL and Power BI"), f).action, "apply")
        self.assertEqual(evaluate(replace(job, description="NoSQL and Power BI"), f).action, "skip")
