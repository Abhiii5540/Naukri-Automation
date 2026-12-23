"""Synthetic fixtures for both the built-in Java mode and custom searches."""
import unittest
from dataclasses import replace

from naukri.java_policy import java_priority
from naukri.matching import evaluate, evaluate_external, role_evidence
from naukri.models import Job


FILTERS = dict(require_java=True, preferred_locations=["Pune", "Remote"],
               experience_years=3, target_min_years=2, target_max_years=5,
               minimum_lpa=10, preferred_lpa=12, preferred_max_lpa=14)
JOB = Job(company="Example", title="Software Engineer", location="Pune",
          experience="2-5 yrs", salary="12-15 LPA")


class JavaPolicyTests(unittest.TestCase):
    def test_title_or_requirements_can_supply_java(self):
        for skill in ("Java", "Core Java 21", "Java17", "J2EE", "J2SE", "Spring", "Spring Boot",
                      "SpringBoot", "Spring MVC", "Hibernate"):
            with self.subTest(skill=skill):
                for job in (replace(JOB, title=f"{skill} Developer"), replace(JOB, description=skill),
                            replace(JOB, title="Full Stack Developer", description=f"{skill}, React and Node.js")):
                    self.assertEqual(evaluate(job, FILTERS).action, "apply")
                    self.assertEqual(evaluate_external(job, FILTERS).action, "review")
                tagged = replace(JOB, skills=skill)
                self.assertEqual(evaluate(tagged, FILTERS).action, "skip")
                with_tags = dict(FILTERS, skill_evidence="requirements_and_tags")
                self.assertEqual(evaluate(tagged, with_tags).action, "apply")

    def test_no_unrelated_fallback_in_java_mode(self):
        for title, description in (
            ("Backend Engineer", "Go, microservices, Kafka, RESTful APIs, AWS"),
            ("Full Stack Developer", "React, JavaScript, Node, Express"),
            ("Technical Consultant", "PL/SQL, Oracle SQL, API, Linux"),
            ("Software Engineer", "Spring Boot is not used. Python only."),
            ("Software Engineer", "No Core Java or Spring MVC."),
            ("Software Engineer", "We do not use Java."),
            ("Java Technical Trainer", "Java"),
            ("Automation Tester", "Java"),
            ("Java Developer Intern", "Java"),
        ):
            with self.subTest(title=title, description=description):
                job = replace(JOB, title=title, description=description)
                self.assertEqual(evaluate(job, FILTERS).action, "skip")
                self.assertEqual(evaluate_external(job, FILTERS).action, "skip")
        conflict = replace(JOB, skills="Java", description="Java is not used.")
        self.assertEqual(evaluate(conflict, FILTERS).action, "review")
        suffix = replace(JOB, company="Spring Systems", title="Software Engineer at Spring Systems")
        self.assertEqual(evaluate(suffix, FILTERS).action, "skip")

    def test_java_script_labels_never_count_as_java(self):
        custom = dict(FILTERS, custom_titles=["Software Engineer"], custom_skills=["Java"])
        for text in ("JavaScript", "Java Script", "Java-Script", "Java.Script", "Java ScriptType Script"):
            job = replace(JOB, skills=text)
            self.assertEqual(evaluate(job, FILTERS).action, "skip", text)
            self.assertEqual(evaluate(job, custom).action, "skip", text)
            self.assertEqual(java_priority(*role_evidence(job, FILTERS)), 0)
        self.assertEqual(evaluate(replace(JOB, skills="JavaScript, Java"), custom).action, "apply")

    def test_exceptions_are_independent_and_configurable(self):
        flex = replace(JOB, title="FLEXCUBE Developer", skills="PL/SQL")
        bank = replace(JOB, title="Technical Consultant", description="Core banking implementation")
        enabled = dict(FILTERS, allow_flexcube=True, allow_banking_consultants=True)
        for job in (flex, bank, replace(JOB, title="Banking Consultant"),
                    replace(JOB, title="Technical Consultant", description="FCUBS")):
            self.assertEqual(evaluate(job, FILTERS).action, "skip")
            self.assertEqual(java_priority(*role_evidence(job, FILTERS)), 0)
            self.assertEqual(evaluate(job, enabled).action, "apply")
        for allow_flex, allow_bank in ((True, False), (False, True), (False, False)):
            config = dict(FILTERS, allow_flexcube=allow_flex, allow_banking_consultants=allow_bank)
            for job, allowed in ((flex, allow_flex), (bank, allow_bank)):
                self.assertEqual(evaluate(job, config).action, "apply" if allowed else "skip")
                self.assertEqual(evaluate_external(job, config).action, "review" if allowed else "skip")
                self.assertEqual(java_priority(*role_evidence(job, config), config), 2 if allowed else 0)
        for title, text in (("Developer", "Build banking APIs"),
                            ("Technical Consultant", "Our clients include banking and retail."),
                            ("Technical Consultant", "No FLEXCUBE."),
                            ("Technical Consultant", "Non-banking products"),
                            ("FLEXCUBE Trainer", "FCUBS")):
            self.assertEqual(evaluate(replace(JOB, title=title, description=text), enabled).action, "skip")

    def test_banking_tag_needs_both_exception_and_tag_permission(self):
        tagged = replace(JOB, title="Technical Consultant", skills="FCUBS")
        enabled = dict(FILTERS, allow_flexcube=True)
        self.assertEqual(evaluate(tagged, enabled).action, "skip")
        self.assertEqual(evaluate(tagged, dict(enabled, skill_evidence="requirements_and_tags")).action, "apply")

    def test_required_beats_preferred_without_disqualifying_alternatives(self):
        cases = (("Java required, React or Node.js preferred", 2), ("Java or Python required", 1),
                 ("One of Java, Go or Python", 1), ("Python. Java preferred.", 1),
                 ("Java is mandatory.", 2), ("Spring Boot", 2))
        for text, priority in cases:
            with self.subTest(text=text):
                job = replace(JOB, description=text)
                self.assertEqual(evaluate(job, FILTERS).action, "apply")
                self.assertEqual(java_priority(*role_evidence(job, FILTERS), FILTERS), priority)

    def test_custom_roles_override_only_the_builtin_role_policy(self):
        config = dict(FILTERS, custom_titles=["Data Analyst"], custom_skills=["SQL", "Python"],
                      exclude_titles=["Junior"], restrict_locations=True)
        job = replace(JOB, title="Data Analyst", skills="SQL")
        self.assertEqual(evaluate(job, config).action, "apply")
        self.assertEqual(java_priority(*role_evidence(job, config), config), 2)
        for fields in (dict(skills="NoSQL"), dict(title="Java Developer"), dict(title="Junior Data Analyst"),
                       dict(salary="5 LPA"), dict(location="Jaipur"), dict(experience="8-12 years")):
            self.assertEqual(evaluate(replace(job, **fields), config).action, "skip")
        for location in ("Remote (US)", "Pune, London", "Outside India"):
            self.assertNotEqual(evaluate(replace(job, location=location), config).action, "apply")

    def test_broad_roles_remain_available_for_existing_configs(self):
        config = dict(FILTERS, broad_role_matching=True)
        del config["require_java"]
        job = replace(JOB, description="Develop REST APIs with Python")
        self.assertEqual(evaluate(job, config).action, "apply")
        self.assertEqual(evaluate(job, dict(config, require_java=False)).action, "apply")
        self.assertEqual(evaluate(job, dict(config, require_java=True)).action, "skip")
