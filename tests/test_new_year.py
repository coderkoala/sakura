import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sakura.asked import midnight
from sakura.instant import answer_now
from sakura.said import amounts_meant, resolution_meant
from support import make_app


class NewYearTests(unittest.TestCase):
    now = datetime(2026, 12, 31, 17, 30, tzinfo=ZoneInfo("Asia/Kathmandu"))

    def test_midnight_here_and_elsewhere(self):
        self.assertEqual(midnight("How long is it until midnight?", self.now), "6 hours and 30 minutes until midnight. It is 17:30.")
        self.assertEqual(midnight("When is midnight in Berlin for me?", self.now), "The next midnight in Berlin is at 04:45 your time on Friday 1 January.")
        self.assertIn("10:45", midnight("when is it new year in New York for me?", self.now))
        self.assertIsNone(midnight("When is midnight in Atlantis?", self.now))
        self.assertIsNone(midnight("How long until the new year?", self.now.replace(month=6, day=30)), "the days are counted elsewhere")
        self.assertIn("Less than a minute", midnight("how long until midnight", self.now.replace(hour=23, minute=59, second=30)))

    def test_a_resolution_is_for_the_year_that_comes(self):
        for text, today, year in (("My resolution for next year is to run twice a week", date(2026, 12, 31), 2027), ("My resolution is to read more", date(2026, 12, 31), 2027),
                                  ("My resolution is to read more", date(2027, 1, 1), 2027), ("Next year I want to learn Rust", date(2027, 1, 1), 2028), ("My resolution is to swim", date(2026, 5, 1), 2026)):
            self.assertIn(f"until={year}-12-31", resolution_meant(text, today), text)
        self.assertEqual(resolution_meant("What did I want to do next year?", date(2026, 12, 31)), "")
        self.assertEqual(resolution_meant("I want to go home", date(2026, 12, 31)), "")

    def test_enough_and_not_three_times_too_much(self):
        self.assertIn("food for 7. As a main dish that is, raw: rice about 560 g", amounts_meant("Six friends are coming. What can I cook with rice?"))
        self.assertIn("food for 4.", amounts_meant("a dinner for four"))
        self.assertEqual(amounts_meant("dinner at 8"), "")

    def test_an_empty_year_in_plain_words(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app = make_app(Path(temp.name))
        self.addCleanup(app.close)
        self.assertRegex(answer_now(app, "How was my year?").answer, r"^I have nothing from \d{4} yet\. A journal line")


if __name__ == "__main__":
    unittest.main()
