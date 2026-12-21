import unittest

from naukri.companies import CompanyTurns, employer_key, is_infosys


class CompanyTests(unittest.TestCase):
    def test_names_and_exclusions(self):
        for label in ("Infosys Ltd.", "INFOSYS BPM Limited", "Info-Sys Technologies (India)",
                      "Infosys Consulting", "Agency (Hiring for Infosys)"):
            with self.subTest(label=label):
                self.assertTrue(is_infosys(label))
                self.assertEqual(employer_key(label), "infosys")
        self.assertFalse(is_infosys("Example Infosystems Inc"))
        self.assertEqual(employer_key("Bharti Airtel (Bharti Cellular)"), employer_key("Airtel"))
        self.assertEqual(employer_key("Acme, Pvt. Ltd. (Hiring for client)"), employer_key("Acme"))
        self.assertEqual(employer_key("Acme Private Limited"), employer_key("ACME"))
        self.assertNotEqual(employer_key("Acme Solutions"), employer_key("Acme"))
        for hidden in ("Confidential", "MNC Hiring", "Client of a consultancy", "A reputed MNC"):
            self.assertEqual(employer_key(hidden), "(undisclosed)")

    def test_three_families_only_after_the_first_pass(self):
        turns = CompanyTurns(limit=3)
        self.assertEqual(turns.plan("Acme", "Java Developer"), "first")
        turns.reserve("Acme", "Java Developer")
        self.assertEqual(turns.plan("New", "Java Developer"), "first")
        for title in ("Senior Java Engineer - Spring Boot", "Software Developer II",
                      "SDE - API", "Java_Developer (Pune)", "Backend Developer",
                      "J2EE Programmer", "Java Springboot Microservices Developer - INF 3 to 5 yrs",
                      "Engineer, Java & Kafka", "AWS Java Developer - Mumbai", "Java API Developer"):
            with self.subTest(title=title):
                self.assertEqual(turns.plan("ACME LTD", title, True), "same_role")
        fullstack = "Java Full Stack Developer with React"
        self.assertEqual(turns.plan("Acme", fullstack), "wait")
        self.assertEqual(turns.plan("Acme Pvt. Ltd.", fullstack, True), "second")
        turns.reserve("Acme", fullstack)
        for title in ("Full-Stack Developer - Node.js", "MERN Engineer", "Senior Fullstack Developer"):
            self.assertEqual(turns.plan("Acme", title, True), "same_role")
        consultant = "Oracle FLEXCUBE Technical Consultant"
        self.assertEqual(turns.plan("Acme", consultant), "wait")
        self.assertEqual(turns.plan("Acme", consultant, True), "third")
        turns.reserve("Acme", consultant)
        self.assertEqual(turns.plan("Acme Private Limited", "Technical Consultant Java", True), "limit")

    def test_consulting_and_ambiguous_work(self):
        turns = CompanyTurns(limit=3)
        turns.reserve("Acme", "Technical Consultant Java")
        self.assertEqual(turns.plan("Acme", "Consultant - Java Spring Boot", True), "same_role")
        self.assertEqual(turns.plan("Acme", "Technical Consultant / Java Developer", True), "same_role")
        self.assertEqual(turns.plan("Acme", "Unclear role", True), "same_role")
        turns.reserve("New", "Java React Developer")
        self.assertEqual(turns.plan("New", "Java Full Stack Developer - React", True), "same_role")
        self.assertEqual(turns.plan("New", "Java Developer", True), "same_role")

    def test_prior_attempts_count_toward_employer_limit(self):
        rows = [
            dict(company="Acme", status="confirmed", title="Java Developer"),
            dict(company="Acme Ltd", status="review", title="Fullstack Developer",
                 reason="Screening needs review."),
            dict(company="Acme", status="external", title="Technical Consultant"),
            dict(company="Acme", status="review", title="Technical Consultant", reason="Pay unclear"),
        ]
        self.assertEqual(CompanyTurns(3, rows).plan("Acme", "Technical Consultant", True), "third")
        self.assertEqual(CompanyTurns(2, rows).plan("Acme", "Technical Consultant", True), "limit")
        self.assertEqual(CompanyTurns(1, rows).plan("Acme", "Technical Consultant", True), "limit")
        rows.append(dict(company="Acme", status="uncertain", title="Technical Consultant"))
        self.assertEqual(CompanyTurns(3, rows).plan("Acme", "Java Developer", True), "limit")
        with self.assertRaises(ValueError):
            CompanyTurns(4)
