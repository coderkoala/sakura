"""What is written for the eye, said for the ear."""

import unittest

from sakura.ear import for_the_ear
from sakura.talk import spoken


class EarTests(unittest.TestCase):
    def test_signs_and_units_are_words(self):
        for text, said in (
            ("A 220 Ω resistor gives ~6–7 mA.", "A 220 ohm resistor gives about 6 to 7 milliamperes."),
            ("Between 09:00–10:30 you are free.", "Between 09:00 and 10:30 you are free."),
            ("It costs €0.91, so 0.038 × €24.", "It costs 0.91 euros, so 0.038 times 24 euros."),
            ("It is -5°C, wind 20 km/h.", "It is minus 5 degrees, wind 20 kilometres an hour."),
            ("x² + 3x = 10", "x squared plus 3x equals 10."),
            ("Your router is at 192.168.1.254.", "Your router is at 192 dot 168 dot 1 dot 254."),
            ("Call +49 30 1234567.", "Call plus 4 9, 3 0, 1 2 3 4 5 6 7."),
            ("Write to asha@example.org.", "Write to asha at example dot org."),
            ("You have v3.11 and 3.14.2.", "You have version 3.11 and 3 point 14 point 2."),
            ("See tests/test_pricer.py:10", "See tests/test pricer, line 10."),
            ("1 kg or 2 kg", "1 kilogram or 2 kilograms."),
        ):
            self.assertEqual(spoken(text), said)

    def test_what_is_no_unit_stays(self):
        for text in ("Open 31.12.2026 again.", "Vitamin B12 and plan V.", "The A-level in room 4 A.", "Python 3 is well-known.", "Pages 3-5 and COVID-19.", "It is 09:30.", "A 5-year plan.", "You have 1,250 points."):
            self.assertEqual(for_the_ear(text), text)

    def test_the_number_of_a_commit_is_said_only_where_a_yes_is_about_it(self):
        self.assertEqual(spoken("Commit 13c98a0 by Dev broke it."), "Commit by Dev broke it.")
        self.assertIn("13c98a0", spoken("Undo commit 13c98a0", whole=True))
        self.assertEqual(spoken("Commit 1234567 is only a number."), "Commit 1234567 is only a number.")
