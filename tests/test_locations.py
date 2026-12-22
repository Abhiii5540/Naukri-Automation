"""Offline examples for applicant-chosen locations and independent screening consent."""
import unittest

from naukri.locations import is_india_remote, location_rank, valid_location
from naukri.screening import resolve
from naukri.screen_ui import location_choices


class LocationTests(unittest.TestCase):
    def test_custom_cities_in_preference_order(self):
        preferred = ["Udupi", "Jaipur", "Kolkata", "Remote", "Pune"]
        for i, city in enumerate(preferred):
            self.assertTrue(valid_location(city))
            self.assertEqual(location_rank(city, preferred), i)
        self.assertEqual(location_rank("Pune, Jaipur, Kolkata", preferred), 1)
        self.assertEqual(location_rank("Remote, Kolkata", preferred), 2)
        self.assertEqual(location_rank("Pune, Jaipur, Kolkata", preferred[::-1]), 0)
        self.assertEqual(location_rank("Hybrid - Udupi (Manipal, Malpe), Jaipur", preferred), 0)
        self.assertEqual(location_rank("Pune - Maharashtra", preferred), 4)
        self.assertIsNone(location_rank("Jaipur Road", preferred))
        self.assertIsNone(location_rank("All India", preferred))
        self.assertIsNone(location_rank("Remote", []))

    def test_aliases_and_neighborhoods(self):
        for city, label in (
            ("Bengaluru", "Hybrid - Bangalore/Bengaluru(Whitefield, Hebbal)"),
            ("Bangalore", "Bengaluru Urban"), ("Gurugram", "Gurgaon - Hybrid"),
            ("Hyderabad", "Hyderabad/Secunderabad"), ("Delhi", "New Delhi"),
            ("Gurgaon/Gurugram", "Gurugram(Sector 24)"), ("Kolkata", "Calcutta"),
            ("Mysore", "Mysuru"), ("Kochi", "Cochin"), ("Mumbai", "Bombay"),
            ("Tiruchirappalli", "Hiring office located in Tiruchirappalli"),
            ("Noida", "Delhi / NCR, Noida"), ("Delhi/NCR", "Delhi NCR"),
        ):
            with self.subTest(city=city, label=label):
                self.assertEqual(location_rank(label, [city]), 0)
        for label in ("Navi Mumbai", "Greater Noida", "Delhi / NCR", "Delhi (NCR)",
                      "NCR", "Except Delhi", "Hybrid - Secunderabad", "Noida Extension"):
            self.assertIsNone(location_rank(label, ["Mumbai", "Noida", "Delhi", "Hyderabad"]), label)

    def test_remote_requires_an_explicit_option(self):
        for label in ("Remote", "WFH", "Work from home", "Remote - India", "India (Remote)",
                      "Fully remote", "Hiring office located in Remote", "100% remote",
                      "Work from anywhere in India", "Pune or remote"):
            self.assertTrue(is_india_remote(label), label)
            self.assertEqual(location_rank(label, ["Remote"]), 0)
        for label in ("Remote (US)", "Remote outside India", "Partly remote", "Remote (Pune only)",
                      "Hybrid - Remote", "Pune (temporarily remote)", "No remote"):
            self.assertFalse(is_india_remote(label), label)
        for invalid in ("", " ", None, "Remote US", "Other", "India", "Jaipur/Pune", "Pune, Jaipur"):
            self.assertFalse(valid_location(invalid), invalid)


class LocationScreeningTests(unittest.TestCase):
    cities = dict(restrict_locations=True, allowed_work_locations=["Udupi", "Jaipur", "Remote", "Pune"])
    move = "Which of these locations are you willing to relocate to?"
    current = "Please select the city you are currently residing or willing to relocate to"
    options = ["Pune", "Chennai", "Jaipur", "WFH"]

    def test_search_filter_does_not_authorize_an_answer(self):
        for q in ("Preferred location?", "Can you work in Jaipur?", "Can you relocate to Pune?",
                  self.move, self.current):
            self.assertIsNone(resolve(q, self.cities))
            self.assertEqual(location_choices(q, self.cities, self.options), [])
        work = dict(self.cities, work_cities=["Chennai", "Pune", "Remote"])
        self.assertIsNone(resolve("Can you relocate to Pune?", work))
        self.assertIsNone(resolve("Can you work in Chennai?", work))
        self.assertEqual(resolve("Can you work in Pune?", work), "Yes")
        self.assertIsNone(resolve("Preferred location?", dict(work, _job_location="Chennai")))
        self.assertEqual(resolve("Preferred location?", dict(work, _job_location="Pune, Chennai")), "Pune")
        self.assertEqual(resolve("Preferred location?", work, self.options), "WFH")

    def test_work_and_relocation_must_each_be_approved(self):
        p = dict(self.cities, current_city="Chennai", work_cities=["Pune", "Jaipur", "Chennai"],
                 relocate_india=True, relocation_cities=["Pune", "Chennai", "Remote"])
        self.assertEqual(location_choices("Preferred Location", p, self.options), [2])
        self.assertEqual(location_choices(self.current, p, self.options), [0])
        self.assertEqual(location_choices(self.move, p, self.options), [0])
        self.assertIsNone(resolve(self.move, p, self.options))
        self.assertEqual(resolve("Current city?", p), "Chennai")
        self.assertEqual(resolve("Are you currently living in Chennai?", p), "Yes")
        self.assertEqual(resolve("Can you relocate to Pune?", p), "Yes")
        self.assertIsNone(resolve("Are you living or willing to relocation to Gurgaon/Gurugram?", p))
        for q in ("Can you relocate to Remote?", "Can you relocate to Jaipur?",
                  "Can you relocate to Chennai?", "Are you willing to relocate anywhere in India?",
                  "Are you living in Pune, Chennai or willing to relocate to Pune, Chennai?"):
            self.assertIsNone(resolve(q, p), q)
        for bad in (["Pune", "I agree"], ["Pune", "Pune"], ["Jaipur or Chennai", "Pune"]):
            self.assertEqual(location_choices(self.move, p, bad), [])

    def test_general_relocation_permission_is_narrowed(self):
        p = dict(self.cities, relocate_india=True)
        self.assertEqual(location_choices(self.move, p, self.options), [0, 2])
        self.assertIsNone(resolve("Can you relocate to Chennai?", p))
        self.assertIsNone(resolve("Can you relocate to Jaipur by Wednesday?", p))
        self.assertEqual(resolve("Can you relocate to Pune?", p), "Yes")
        self.assertIsNone(resolve("Can you relocate to Udupi?", p))
        self.assertEqual(location_choices(self.current, dict(self.cities, current_city="Jaipur"), self.options), [2])
        q = "Are you living in Jaipur, Rajasthan or willing to relocate to Jaipur, Rajasthan?"
        self.assertEqual(resolve(q, p), "Yes")

    def test_new_city_is_supported_without_permitting_other_choices(self):
        p = dict(self.cities, work_cities=["Udupi", "Pune"], relocate_india=True,
                 relocation_cities=["Udupi"])
        options = ["Pune", "Udupi", "Remote", "Chennai"]
        self.assertEqual(resolve("Preferred Location", p, options), "Udupi")
        self.assertEqual(location_choices(self.move, p, options), [1])
