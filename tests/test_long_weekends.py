"""The free days in a row, and whether tomorrow is one, by the calendar of Nepal."""

import unittest
from datetime import date

from sakura.nepal import free_day_meant, long_weekends

EVE = date(2026, 12, 31)


class LongWeekendTests(unittest.TestCase):
    def test_the_coming_year(self):
        said = long_weekends("When are my long weekends in 2027?", EVE)
        self.assertIn("- Sat 9 Jan to Mon 11 Jan, 3 days: Prithvi Jayanti", said)
        self.assertIn("- Mon 8 Mar: Sat 6 Mar to Tue 9 Mar, 4 days, with Maha Shivaratri", said)
        self.assertIn("- Wed 6 Oct to Sun 10 Oct, 5 days: Fulpati*, Vijaya Dashami*", said)
        for celebrated in ("Naag Panchami", "Kushe Aunsi", "Dar Khane Din"):
            self.assertNotIn(celebrated, said)
        for text in ("long weekends", "which long weekends are there next year", "Show me the long weekends in 2027"):
            self.assertEqual(long_weekends(text, EVE), said, text)
        self.assertNotIn("Prithvi", long_weekends("long weekends", date(2027, 3, 1)), "what is over is not named")

    def test_only_saturdays(self):
        said = long_weekends("long weekends with only Saturdays off", EVE)
        self.assertIn("- Fri 15 Jan to Sat 16 Jan, 2 days: Maghe Sankranti", said)
        self.assertNotIn("Prithvi", said)

    def test_what_is_not_known_or_not_meant(self):
        self.assertIn("not in my calendar", long_weekends("long weekends in 2031", EVE))
        for text in ("a long weekend in Rome", "It was a long weekend", "Plan a long weekend with Asha"):
            self.assertIsNone(long_weekends(text, EVE), text)

    def test_is_tomorrow_a_holiday(self):
        self.assertIn("Friday 1 January 2027: no public holiday", free_day_meant("I have to be in Bhaktapur at 10 tomorrow", EVE))
        self.assertIn("a holiday, Prithvi", free_day_meant("is the bank open tomorrow?", date(2027, 1, 10)))
        self.assertIn("weekly day off", free_day_meant("Is the office open on Saturday?", EVE))
        for text in ("Remind me tomorrow", "Is the bank open?", "open the file"):
            self.assertEqual(free_day_meant(text, EVE), "", text)


if __name__ == "__main__":
    unittest.main()
