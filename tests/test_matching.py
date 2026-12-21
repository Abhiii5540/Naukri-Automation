import unittest
from dataclasses import replace

from naukri.matching import evaluate, evaluate_external, experience_excluded
from naukri.models import Job


FILTERS = {
    "experience_years": 3.5, "target_min_years": 3, "target_max_years": 5,
    "minimum_lpa": 18, "preferred_lpa": 19, "preferred_max_lpa": 21,
    "preferred_locations": ["Remote", "Pune", "Bengaluru"],
}
VACANCY = Job(url="https://www.naukri.com/job-listings-fixture-123456789012",
              title="Java Developer", company="Example", location="Pune",
              experience="3–5 Yrs", salary="18-24 Lacs PA", description="", skills="")


class MatchingTests(unittest.TestCase):
    def test_specific_title_exclusions(self):
        filters = dict(FILTERS, official_notice_days=30, allow_wider_experience=True)
        for title, action in (("JAVA Backend Developer - 2 to 6 years - MNC - Immd", "review"),
                              ("flutter Java Developer", "skip")):
            with self.subTest(title=title):
                job = replace(VACANCY, title=title, experience="2-6 years")
                self.assertEqual(evaluate(job, filters).action, action)

    def test_broader_bands_require_candidate_and_preserve_order(self):
        profile = dict(FILTERS, allow_wider_experience=True)
        def assess(field):
            return evaluate(replace(VACANCY, experience=field), profile)
        for field in ("1-5 years", "0-4 Yrs", "2-5 Yrs", "2 to 7 years", "3–8 years", "3.5-10", "2+ yrs"):
            with self.subTest(field=field):
                self.assertEqual(assess(field).action, "apply")
                self.assertEqual(evaluate_external(replace(VACANCY, experience=field), profile).action, "review")
        for field in ("4-9 Yrs", "4+ YOE", "3.6 to 5 yrs", "0–3 years", "2–2.5 Yrs"):
            self.assertTrue(experience_excluded(field, profile))
            self.assertEqual(assess(field).action, "skip")
        for field in ("", "Any", "4–3 years"):
            self.assertEqual(assess(field).action, "review")
        self.assertGreater(assess("3-4").score, assess("3-5").score)
        self.assertGreater(assess("3-5").score, assess("2-4").score)
        self.assertGreater(assess("3-5").score, assess("3-8").score)

    def test_broader_band_cannot_override_conflicting_requirements(self):
        profile = dict(FILTERS, allow_wider_experience=True)
        for note in ("Minimum 4 years in Java", "4+ years of experience", "4 to 6 years",
                     "Must have 5 years in the role", "0-3 years", "Up to 3 years of experience",
                     "Less than 3.5 years", "3-8 years overall. Requires 4+ years in Java."):
            self.assertEqual(evaluate(replace(VACANCY, experience="3–8 years", description=note),
                                      profile).action, "review", note)
        for note in ("2–5 years of experience", "Experience: 3–8 years", "Up to 5 years of experience"):
            self.assertEqual(evaluate(replace(VACANCY, experience="3-8 years", description=note),
                                      profile).action, "apply", note)
        self.assertEqual(evaluate(replace(VACANCY, experience="3–8 years", salary="17 LPA"),
                                  profile).action, "skip")

    def test_exact_year_exceptions_and_regular_ranges(self):
        profile = dict(FILTERS, allow_wider_experience=True, allow_exact_years=[2, 3, 4])
        for field in ("2", "2 years", "3.0 yr", "4", "4 yrs", "4 YOE", "4.0 years",
                      "Experience: exactly 4 years", "Exp: 4 yrs", "4 years of experience",
                      "2–2 years", "3 to 3 Yrs", "4-4 Yrs", "2–5", "3–8", "2+ yrs"):
            with self.subTest(field=field):
                item = replace(VACANCY, experience=field)
                self.assertFalse(experience_excluded(field, profile))
                self.assertEqual(evaluate(item, profile).action, "apply")
                self.assertEqual(evaluate_external(item, profile).action, "review")
        self.assertEqual(profile["experience_years"], 3.5)
        self.assertTrue(experience_excluded("4 years", FILTERS))
        self.assertTrue(experience_excluded("4 years", dict(profile, allow_exact_years=[2, 3])))
        self.assertEqual(evaluate(replace(VACANCY, experience="4 years", salary="17 LPA"), profile).action,
                         "skip")

    def test_exact_years_never_extend_a_range_or_override_a_minimum(self):
        profile = dict(FILTERS, allow_wider_experience=True, allow_exact_years=[2, 3, 4])
        for field in ("4+ years", "4 years+", "4 years and above", "4 or more years", "4-9 years",
                      "4–5 yrs", "4 to 4.5 years", "4 yrs to 6 yrs", "0-3", "2–3 yrs", "5 years",
                      "min. 4 yrs", "Minimum experience: 4 years", "at least 4 yrs", "Experience: 4+"):
            with self.subTest(field=field):
                item = replace(VACANCY, experience=field)
                self.assertTrue(experience_excluded(field, profile))
                self.assertEqual(evaluate(item, profile).action, "skip")
                self.assertEqual(evaluate_external(item, profile).action, "skip")

    def test_narrow_band_with_explicit_three_four_five_years(self):
        profile = dict(FILTERS, allow_wider_experience=False, allow_exact_years=[3, 4, 5])
        for field in ("3–5", "3–4 yrs", "3 YOE", "3.5 years", "4 years", "4-4", "5 years", "5 to 5 years"):
            with self.subTest(field=field):
                item = replace(VACANCY, experience=field)
                self.assertFalse(experience_excluded(field, profile))
                self.assertEqual(evaluate(item, profile).action, "apply")
                self.assertEqual(evaluate_external(item, profile).action, "review")
        for field in ("1 yr", "2 yrs", "2–2", "2–5", "3–8", "4–9", "4+ years", "5+ yrs", "6 YOE"):
            with self.subTest(field=field):
                item = replace(VACANCY, experience=field)
                self.assertNotEqual(evaluate(item, profile).action, "apply")
                self.assertEqual(evaluate_external(item, profile).action, "skip")
        for years in (3, 4, 5):
            item = replace(VACANCY, experience=f"{years} yrs",
                           description=f"Requires {years} years of experience.")
            self.assertEqual(evaluate(item, profile).action, "apply")
        self.assertEqual(profile["experience_years"], 3.5)

    def test_exact_years_in_description_preserve_other_requirements(self):
        profile = dict(FILTERS, allow_wider_experience=True, allow_exact_years=[2, 3, 4])
        for description in ("Experience: 4 years", "Exactly 4 years of experience", "3–3 yrs overall",
                            "Experience: 2 years", "3–8 yrs overall", "4-4 years of experience"):
            with self.subTest(description=description):
                item = replace(VACANCY, description=description)
                self.assertEqual(evaluate(item, profile).action, "apply")
        for description in ("Minimum 4 years", "Must have 4 years in Java", "4+ years", "4-9 years",
                            "4 years in Java", "4 years of experience with Spring Boot",
                            "Experience: 4 yrs. Minimum 5 years of relevant experience.",
                            "4 years of experience or more", "At least 4 years experience",
                            "0 to 3 years", "4 or more years", "Up to 3 years", "4 years and above"):
            with self.subTest(description=description):
                item = replace(VACANCY, experience="4 yrs", description=description)
                self.assertEqual(evaluate(item, profile).action, "review")
                self.assertEqual(evaluate_external(item, profile).action, "skip")

    def test_empty_field_needs_explicit_overall_experience(self):
        profile = dict(FILTERS, allow_wider_experience=True, allow_exact_years=[2, 3, 4])
        for description, decision in (("Experience: 4 years", "apply"), ("3 YOE", "apply"),
                                      ("4 years of experience", "apply"), ("4 years in Java", "review"),
                                      ("We have 4 years of experience.", "review"),
                                      ("4-year contract", "review"), ("", "review")):
            with self.subTest(description=description):
                item = replace(VACANCY, experience="", description=description)
                self.assertEqual(evaluate(item, profile).action, decision)

    def test_title_normalization_and_employer_suffix(self):
        self.check("apply", title="Full_stack Developer", skills="React")
        self.check("skip", title="Full_stack Developer", skills="Angular")
        self.check("apply", title="Java Springboot Microservices Consultant")
        self.check("review", title="SAP Java Spring Boot Consultant")
        self.check("skip", title="Java Consultant")
        self.check("apply", title="Java Developer - Immediate hiring -Example Software -Hyderabad",
                   company="Example Software", skills="Java")
        self.check("skip", title="Software Developer - Example Software", company="Example Software",
                   skills="Java")
        self.check("apply", location="Nagercoil")

    def check(self, outcome, **fields):
        result = evaluate(replace(VACANCY, **fields), FILTERS)
        self.assertEqual(outcome, result.action, f"{fields} -> {result}")
        self.assertTrue(result.reason)

    def test_salary_formats(self):
        for pay in ("18-24 Lacs PA", "18 LPA", "₹18.5–22 LPA", "₹ 18 - ₹ 30 Lakhs P.A.",
                    "18.0 LPA to 22.5 LPA", "18L - 30L per annum", "₹18,00,000/year",
                    "Rs. 18,00,000 - Rs. 25,00,000 PA", "INR 1,800,000 annually",
                    "1,800,000–2,000,000 per year", "Minimum 20 LPA", "CTC: 22 LPA", "18+ LPA"):
            with self.subTest(pay=pay):
                self.check("apply", salary=pay)

    def test_salary_floor_inclusive(self):
        for pay in ("₹17.99 LPA", "1-17 Lacs PA", "Upto 17 LPA", "₹17,99,999 per annum",
                    "Under 18 LPA", "Less than 18 LPA", "<18 Lacs PA"):
            self.check("skip", salary=pay)
        for pay in ("", "Not Disclosed", "Not disclosed by recruiter", "As per industry standards",
                    "₹15–23 LPA", "8-18 Lacs PA", "Up to 22 LPA", "Upto 18 LPA", "₹15–25 LPA",
                    "20 LPA (estimated)", "1.8 lakh monthly", "19L", "₹1,50,000 per month",
                    "negotiable", "17 LPA onwards", "20-22 LPA (AmbitionBox)"):
            self.check("apply", salary=pay, description="Company average pay is 15 LPA")
        for pay in ("20K/month", "1.4 lakh monthly", "100-149K per month", "17L", "17 LPA (negotiable)"):
            self.check("skip", salary=pay)
        for pay in ("20+ variable", "25-19 LPA", "USD 20-25 LPA", "18-30", "₹20",
                    "20-22 LPA + ESOPs", "2,1,00,000 PA", "18 LPA monthly"):
            self.check("review", salary=pay, description="Company average pay is 30 LPA")

    def test_experience_boundaries(self):
        for exp in ("3-5 Yrs", "3 to 4 years", "3-3.5 years", "3.5 – 5 years", "3+ years",
                    "3 yrs to 5 yrs", "Experience: 3.5+ yrs", "3.5-3.5", "3 - 5"):
            self.check("apply", experience=exp, description="Candidates with 3-5 years of experience")
        for exp in ("4-5 Yrs", "0-3 Years", "4+ years", "5 yrs", "3.6-6 years"):
            self.check("skip", experience=exp)
        for exp in ("", "Any experience", "2-5 Yrs", "0-5 Yrs", "5-3 years", "3 months", "Fresher",
                    "3–6 yrs", "3 to 5.5 years", "3.5-10 yrs"):
            self.check("review", experience=exp)
        for note in ("At least 3-8 years of experience", "Experience: 3.5 to 6 Yrs"):
            self.check("review", description=note)

    def test_preliminary_exclusion(self):
        for field in ("4-5 Yrs", "4+ YOE", "3.6 to 5 yrs", "Experience: 4+", "0-3 years", "2–2.5 Yrs"):
            self.assertTrue(experience_excluded(field, FILTERS), field)
        for field in ("", "3.5-5 Yrs", "3+", "3-4 years", "2 to 4 years", "3–7 yrs",
                      "Any experience", "Fresher", "5-3", "3 months"):
            self.assertFalse(experience_excluded(field, FILTERS), field)

    def test_extra_constraints(self):
        for note in ("Must have 4 years of Java development", "Minimum 5 years in similar role",
                     "4+ years of experience", "Required 6 years", "Only immediate joiners",
                     "Must be able to join within 7 days", "4 years in Java", "Notice period: 15 days"):
            self.check("review", description=note)
        self.check("review", title="Salesforce Technical Consultant", skills="Java, Apex")
        self.check("review", title="Full-Stack Developer .NET", skills="React")

    def test_description_conflicts_and_company_age(self):
        for text in ("4 years of hands-on experience with Core Java required.",
                     "5 years of relevant hands on development experience.",
                     "At least 4 years in software.", "Experience: 3 yrs to 7 yrs."):
            self.check("review", description=text)
        for text in ("3 years to 5 years of experience", "3 yrs - 5 yrs of hands-on experience",
                     "We have 25 years of experience.", "Our company has over 12 years of experience.",
                     "We bring 10+ years of experience. Requires 3 years in Java."):
            self.check("apply", description=text)
        self.check("review", description="We have 25 years of experience. Must have 4 years in Java.")

    def test_secondary_technology(self):
        self.check("review", title="Software Engineer", skills="Python, Java, Spring Boot",
                   description="Primary skill is Python. Java and Spring Boot optional.")
        self.check("review", title="Backend Developer", skills="Python",
                   description="No prior Java experience required.")
        self.check("review", title="Full Stack Developer", skills="Angular and PHP",
                   description="No React or Node.js needed.")
        self.check("apply", title="Full Stack Developer", skills="React, Node.js",
                   description="React optional. Node.js required.")
        self.check("apply", title="Software Engineer", skills="Java, Spring Boot",
                   description="No relocation needed. Java required. Optional: AWS.")

    def test_compensation_conflict(self):
        for text in ("Budget capped at 16 LPA.", "Pay: 12–17 LPA", "CTC: 17 Lacs PA",
                     "Offering up to 17 LPA for this role.", "Max 16 LPA.",
                     "Compensation up to INR 17,00,000 per annum", "Package is 12 to 16 LPA"):
            self.check("review", salary="19 LPA", description=text)
            self.check("skip", salary="Not disclosed", description=text)
        self.check("apply", salary="19 LPA", description="Budget 19–21 LPA. Current CTC: 10 LPA.")
        self.check("skip", salary="16 LPA", description="Salary: 16 LPA.")
        for text in ("Salary: ₹15–21 LPA", "Budget 23 LPA.", "Package is between 12 and 18 LPA.",
                     "Salary up to ₹18 LPA", "Current CTC: 14 LPA.", "Budget starts at 16 LPA",
                     "Package is 15 LPA+", "Salary 16 LPA onwards"):
            self.check("apply", salary="Not Disclosed", description=text)
        self.check("skip", salary="", description="Budget below 18 LPA.")
        job = replace(VACANCY, salary="", description="Budget capped at 16 LPA.")
        self.assertEqual(evaluate_external(job, FILTERS).action, "skip")

    def test_residence_and_availability(self):
        for text in ("US residents only.", "Must reside in the United States.", "Only UK citizens",
                     "Must be based in Singapore."):
            self.check("review", location="Remote", description=text)
            job = replace(VACANCY, location="Remote", description=text)
            self.assertEqual(evaluate_external(job, FILTERS).action, "skip")
        self.check("apply", location="Remote", description="Work with US clients during Indian hours.")
        self.check("skip", location="London", description="UK residents only.")
        self.check("review", description="Must join in 7 days.")
        self.check("review", description="Must join within 2 weeks.")

    def test_official_notice_deadline(self):
        profile = dict(FILTERS, official_notice_days=30)
        for text in ("Notice period: 30 Days", "NP: 0 to 30 days", "Notice period 15–45 days",
                     "Must join within 30 days.", "Candidates who can join in 45 days",
                     "Notice Period: Immediate to 30 days", "Notice period: up to 60 days",
                     "Notice period: Immediate or within 30 days",
                     "30 days notice period accepted", "Must join within 5 weeks",
                     "Immediate joiners or 30 days", "Provide notice period and current CTC."):
            with self.subTest(text=text):
                result = evaluate(replace(VACANCY, salary="Not Disclosed", description=text), profile)
                self.assertEqual(result.action, "apply", result)
        for text in ("Only immediate joiners", "Immediate joining", "Must join immediately",
                     "Must join within 4 weeks", "Notice period: 15 days", "NP: 0-29 days",
                     "Notice period: immediate or 15 days", "Notice period: 30",
                     "Notice period: less than 30 days", "15 days notice period",
                     "Must be serving notice period", "Currently serving notice period",
                     "Only serving notice period candidates", "Under 30 days notice",
                     "Immediate joiners or 15 days", "Notice Period: 30 days. Must join in 10 days."):
            with self.subTest(text=text):
                result = evaluate(replace(VACANCY, salary="Not Disclosed", description=text), profile)
                self.assertEqual(result.action, "review", result)
                self.assertIn("Joining availability", result.reason)
        self.check("review", description="Notice period: 30 days")

    def test_roles(self):
        for title, skills in (
            ("Backend Java Developer", ""), ("Senior Backend Engineer", "Java 17, microservices"),
            ("Software Developer", "Java, Spring Boot, REST"), ("SDE II", "Java, SpringBoot"),
            ("Full Stack Developer", "React.js"), ("Fullstack Engineer", "ReactJS"),
            ("Technical Consultant", "Oracle FLEXCUBE"), ("Technical Consultant", "PL/SQL"),
            ("Java Full-Stack Developer", "ReactJS, Spring Boot"),
        ):
            self.check("apply", title=title, skills=skills)
        for title, skills in (
            ("JavaScript Developer", "React, JavaScript"), ("Java Developer Intern", "Java"),
            ("Full Stack Developer", "Python, Flask"), ("QA Engineer", "Java"),
            ("Android Developer", "Java"), ("Technical Consultant", "Salesforce"),
            ("Software Developer", "Angular, ReactJS"), ("Test Engineer", "Java"),
            ("Engineering Manager", "Java"), ("Python Developer", "Python, Java"),
            ("Java Trainer", "Java"), ("React Native Developer", "JavaScript"),
            ("Hardware Engineer", "Java"), ("Security Engineer", "Java"),
        ):
            self.check("skip", title=title, skills=skills)

    def test_enforce_software_primary_stack(self):
        for role in ("Software Engineer", "Software Developer", "Software Development Engineer",
                     "Senior Software Engineer", "SWE", "SDE II"):
            for stack in ("JavaScript and Spring Boot", "Java, React", "J2EE", "Spring", "Spring Boot"):
                self.check("skip", title=role, skills=stack)
            self.check("apply", title=role, skills="Core Java 17, Spring-Boot, REST, SQL")
            self.check("apply", title=role, description="Build microservices using Java and Spring Boot.")
            self.check("review", title=role, description="Python team. Optional Java and Spring Boot.")
            self.check("review", title=role, skills="Optional: Java, Spring Boot")
        self.check("skip", title="Python Software Engineer", skills="Python, Java, Spring Boot")
        self.check("skip", title="Backend Engineer", skills="Ruby, PHP, JavaScript")
        self.check("apply", title="Back-End Developer", skills="Java")
        self.check("apply", title="Backend Developer", skills="SpringBoot")
        self.check("apply", title="Java 21 Developer")

    def test_full_stack_react_or_node(self):
        for skill in ("React", "React.js", "ReactJS", "React JS", "Node.js", "NodeJS",
                      "Node JS", "MERN", "Java, Spring Boot, Node.JS"):
            self.check("apply", title="Full Stack Developer", skills=skill)
        for title in ("NodeJS Full-Stack Developer", "MERN Developer", "MERN Stack Engineer",
                      "React Fullstack Developer", "Node.js Full Stack Engineer"):
            self.check("apply", title=title)
        for stack in ("Angular, Java", "React Native", "node clusters", "Reactive streams",
                      "JavaScript", "Vue.js", "Java, Spring Boot"):
            self.check("skip", title="Fullstack Engineer", skills=stack)

    def test_location_and_order(self):
        for place in ("Chennai", "Remote", "India", "Kolkata", "Hybrid - Hyderabad/Secunderabad",
                      "Bangalore/Bengaluru", "Delhi / NCR", "Kochi", "Pune", "Remote (India)"):
            self.check("apply", location=place)
        for place in ("Remote (US)", "Dubai", "Singapore", "London, UK", "USA", "Outside India"):
            self.check("skip", location=place)
        for place in ("Unknown", "", "Remote (overseas)", "Pune, Singapore", "International"):
            self.check("review", location=place)
        baseline = evaluate(replace(VACANCY, location="Chennai"), FILTERS)
        preferred_city = evaluate(replace(VACANCY, location="Bangalore"), FILTERS)
        preferred_pay = evaluate(replace(VACANCY, salary="20 LPA"), FILTERS)
        self.assertLess(baseline.score, preferred_city.score)
        self.assertLess(preferred_city.score, preferred_pay.score)

    def test_experience_and_pay_preferences(self):
        def score(**changes):
            result = evaluate(replace(VACANCY, **changes), FILTERS)
            self.assertEqual("apply", result.action)
            return result.score

        self.assertGreater(score(experience="3 - 4 Yrs"), score(experience="3–5 Yrs"))
        for pay in ("19 LPA", "20 LPA", "21 LPA", "19–21 Lacs PA"):
            self.assertGreater(score(salary=pay), score(salary="18 LPA"))
            self.assertGreater(score(salary=pay), score(salary="23 LPA"))
        self.assertGreater(score(salary="24–28 LPA"), score(salary="18–23 LPA"))
        self.assertGreater(score(salary="18 LPA"), score(salary="15–25 LPA"))
        self.assertGreater(score(salary="15–25 LPA"), score(salary="Not Disclosed"))

    def test_distinct_skill_ranking(self):
        def score(skill, config=FILTERS):
            return evaluate(replace(VACANCY, skills=skill), config).score

        for term in ("Microservices", "system design", "HLD", "high level design", "LLD",
                     "low-level design", "SQL", "NoSQL", "FLEXCUBE", "FCUBS", "Apache Kafka",
                     "Generative AI", "artificial intelligence", "SpringBoot", "AWS", "RESTful"):
            self.assertGreater(score(term), score(""), term)
        self.assertEqual(score("Kafka Kafka"), score("Kafka"))
        self.assertEqual(score("NoSQL"), score("SQL"))
        self.assertEqual(score("retraining, maintained"), score(""))
        custom = dict(FILTERS, preferred_skills=["Kotlin", "Kafka", "Kafka"])
        self.assertEqual(score("Spring Boot", custom), score("", custom))
        self.assertGreater(score("Kafka Kotlin", custom), score("Kafka", custom))
        self.check("skip", experience="4-5 Yrs", skills="SQL, Java, Spring Boot, HLD, AI, Kafka")

    def test_external_review_only(self):
        for salary in ("18 LPA", "19-21 LPA", "25 LPA", "Not Disclosed", "", "15–20 LPA",
                       "8–18 Lacs PA", "Up to 25 LPA"):
            item = replace(VACANCY, status="external", salary=salary)
            result = evaluate_external(item, FILTERS)
            self.assertEqual("review", result.action, salary)
            self.assertIn("manual application", result.reason)
        self.assertIn("undisclosed", evaluate_external(replace(VACANCY, salary=""), FILTERS).reason)
        self.assertIn("below", evaluate_external(replace(VACANCY, salary="15-20 LPA"), FILTERS).reason)
        for fields in ({"salary": "Up to 17.99 LPA"}, {"salary": "12-15 LPA"},
                       {"title": "Software Engineer", "skills": "ReactJS"},
                       {"title": "Accountant"}, {"title": ""}, {"location": "Dubai"},
                       {"location": "Unknown"}, {"experience": "3-6 years"},
                       {"experience": "4+ years"}, {"experience": ""}, {"experience": "2-5"}):
            item = replace(VACANCY, status="external", **fields)
            result = evaluate_external(item, FILTERS)
            self.assertEqual("skip", result.action, fields)
            self.assertTrue(result.reason)

    def test_fail_closed(self):
        self.check("skip", salary="Not Disclosed", experience="6-8 yrs")
        self.check("skip", location="USA", salary="Not Disclosed")
        self.check("review", title="", salary="25 LPA")
        self.check("apply", salary="Not Disclosed", description="Pay starts at 20 LPA")
        self.check("review", salary="Not Disclosed", description="Only immediate joiners")


if __name__ == "__main__":
    unittest.main()
