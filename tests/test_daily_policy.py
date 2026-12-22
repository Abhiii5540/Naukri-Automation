import unittest
from dataclasses import replace
from naukri.run import ROOT, load_config
from naukri.models import Job
from naukri.matching import evaluate,experience_excluded
from naukri.screening import resolve
from naukri.screen_ui import location_choices


class DailyPolicyTests(unittest.TestCase):
    def test_example_profile_and_range_policy(self):
        f = load_config(ROOT / "config.example.toml")["filters"]
        self.assertEqual(f["experience_years"],3.5)
        job = Job(title="Java Developer", company="Test", location="Bengaluru",
                  description="Backend development with Java", skills="Java", status="direct")
        for field in ("2-5 Yrs","3-8 Yrs","3-4 Yrs","3-5 Yrs","3 Yrs","4 years","5 YOE","3.5 years",
                      "2-3 years","2-4 Yrs","4-5 Yrs","4-6 Yrs","4-9 Yrs","4+ years","Minimum 4 years"):
            with self.subTest(field=field):
                self.assertFalse(experience_excluded(field,f))
                self.assertEqual(evaluate(replace(job,experience=field),f).action,"apply")
        for field in ("2 Yrs","1-2 years","5-9 Yrs","5+ years"):
            with self.subTest(field=field):
                self.assertTrue(experience_excluded(field,f))
                self.assertEqual(evaluate(replace(job,experience=field),f).action,"skip")
        self.assertEqual(evaluate(replace(job,experience="5 years",salary="16-17 LPA"),f).action,"skip")
        self.assertEqual(resolve("Total experience in years?",dict(total_years=f["experience_years"])),"3.5")

    def test_title_and_job_description_paths(self):
        f = load_config(ROOT / "config.example.toml")["filters"]
        # Broad built-in rules remain selectable for non-Java backend searches.
        f["require_java"] = False
        base = Job(company="Example", location="Pune", experience="4-6 Yrs",
                   salary="Not Disclosed", status="direct")
        for title in ("Java Developer - Python", "Java Specialist", "Spring Professional",
                      "Java Web Developer", "SpringBoot Developer", "Spring MVC Engineer",
                      "J2EE Developer", "Hibernate Developer", "Java Full Stack - Angular",
                      "Core Java + JavaScript", "Java Technical Consultant", "Java17 Developer",
                      "Sr Java Developer + DevOps", "Java Developer with DevOps"):
            with self.subTest(title=title):
                self.assertEqual(evaluate(replace(base, title=title), f).action, "apply")
        for title in ("Software Developer", "Backend Engineer", "Back-end Developer",
                      "Technical Consultant", "SDE-2", "Software Engineer II"):
            for tech in ("Kafka", "microservices", "REST APIs", "API", "Spring", "Spring Boot",
                         "Java, Go or Python preferred", "JavaScript and Java", "Hibernate", "J2EE"):
                with self.subTest(title=title, tech=tech):
                    job = replace(base, title=title, description="Development using " + tech)
                    self.assertEqual(evaluate(job, f).action, "apply")
        for title in ("Java Technical Trainer", "Java Automation Tester", "QA Java",
                      "Java Support", "Spring Boot Architect", "Java Developer Intern",
                      "Java Selenium Automation Engineer", "DevOps Engineer with Java"):
            with self.subTest(title=title):
                self.assertEqual(evaluate(replace(base, title=title, skills="Java Kafka"), f).action, "skip")
        for title, description in (("JavaScript Developer", "JavaScript only"),
                                   ("Software Developer", "No Java experience. Python."),
                                   ("Software Engineer", "No Java or Spring required."),
                                   ("Backend Engineer", "Java and Kafka are not used."),
                                   ("Salesforce Developer", "Some exposure to Java."),
                                   ("Software Developer", "Capital markets and JavaScript"),
                                   ("Technical Consultant", "Excel")):
            with self.subTest(title=title, text=description):
                self.assertEqual(evaluate(replace(base, title=title, description=description), f).action, "skip")
        conflicting = replace(base, title="Software Engineer", skills="Java", description="Java is not used.")
        self.assertEqual(evaluate(conflicting, f).action, "review")
        suffix = replace(base, title="Software Engineer at Spring Services", company="Spring Services")
        self.assertEqual(evaluate(suffix, f).action, "skip")
        self.assertEqual(evaluate(replace(base, title="Java Developer", location="London, UK"), f).action, "skip")

    def test_pay_and_full_stack_order(self):
        f = load_config(ROOT / "config.example.toml")["filters"]
        base = Job(title="Full Stack Developer", company="Example", location="Pune",
                   experience="2-3 Yrs", description="Java or Python", status="direct")
        for pay in ("", "Not Disclosed", "8-20", "10-20 LPA", "18-20 Lacs PA",
                    "15-18 LPA", "19-21 LPA", "25 LPA"):
            with self.subTest(pay=pay):
                self.assertEqual(evaluate(replace(base, salary=pay), f).action, "apply")
        for pay in ("8-17", "10-17.5 LPA", "17 LPA"):
            with self.subTest(pay=pay):
                self.assertEqual(evaluate(replace(base, salary=pay), f).action, "skip")
        for skill in ("React", "Node.js"):
            self.assertGreater(evaluate(replace(base, skills=skill), f).score, evaluate(base, f).score)
        self.assertGreater(evaluate(replace(base, salary="19-21 LPA"), f).score,
                           evaluate(replace(base, salary="8-20 LPA"), f).score)

    def test_individual_skills_and_zero_are_distinct(self):
        profile = dict(total_years=6,skill_years={"C#":2.7,"AI solutions":3.0,"JavaScript":1.5,
                        "Flowable":1,"Groovy":2,"Angular":0,"Fullstack (React JS/TypeScript/Angular)":4})
        for s,expected in (("C#","2.7"),("C Sharp","2.7"),("AI Solution","3"),("JS","1.5"),
                          ("Flowable","1"),("Groovy","2"),("Angular","0"),("Java",None)):
            self.assertEqual(resolve("How many years of experience do you have in "+s+"?",profile),expected)
        self.assertEqual(resolve("Angular experience in years?",profile,["0","1","2","3"]),"0")

    def test_recruiter_variants(self):
        profile = dict(official_notice_days=45,serving_notice=False,require_interview_venue=True,
                       f2f_only_city="Bengaluru",work_cities=["Pune","Bangalore"],current_city="Pune",
                       _job_location="Pune, Mumbai")
        self.assertEqual(resolve("Notice Period or Last Working Day",profile),"45")
        self.assertIsNone(resolve("Notice Period or Last Working Day",dict(profile,serving_notice=True)))
        self.assertIsNone(resolve("Last working day",profile))
        self.assertEqual(resolve("Preferred Location",profile),"Pune")
        self.assertEqual(location_choices("Preferred Location",profile,["Mumbai","Pune"]),[1])
        self.assertEqual(location_choices("Preferred Location",profile,["Delhi","Chennai"]),[])
        self.assertEqual(resolve("Can you attend a face-to-face interview in Bangalore?",profile),"Yes")
        self.assertEqual(resolve("Are you comfortable with a face-to-face interview in Bengaluru?",profile),"Yes")
        self.assertEqual(resolve("Are you available for F2F in Pune?",profile),"No")
        for q in ("Can you come for an in-person discussion on Friday the 25th?",
                  "Are you comfortable with a face-to-face interview? The panel plans all rounds on the same day.",
                  "Can you attend a face-to-face interview in Bengaluru on Saturday?",
                  "Can you attend a face-to-face interview?"):
            self.assertIsNone(resolve(q,profile))
