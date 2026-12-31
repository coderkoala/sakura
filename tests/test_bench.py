"""The sums of an electronics evening, and what was written down for a project."""

import unittest
from datetime import date

from sakura.bench import bands, code, divider, lasts, logged_before, reckoned
from sakura.said import led_meant


class SumsTests(unittest.TestCase):
    def test_colour_bands(self):
        for text, said in (("What do the colours yellow violet red gold mean on a resistor?", "4.7 kΩ, ±5%."), ("resistor: brown, black, orange", "10 kΩ, ±20%"), ("purple? no: grey red brown silver", None),
                           ("brown black black red brown resistor", "10 kΩ, ±1%."), ("red red brown gold", "220 Ω, ±5%."), ("a resistor with yellow, purple and gold", "4.7 Ω")):
            self.assertTrue((bands(text) or "").startswith(said) if said else bands(text) is None, (text, bands(text)))
        self.assertIn("Turn it round", bands("gold red violet yellow"))
        self.assertIn("no common value", bands("yellow grey red gold"))
        for text in ("I like red green blue and gold", "paint it red, green and blue", "red wine and white bread", "the red band played"):
            self.assertIsNone(reckoned(text), text)

    def test_every_common_value_there_and_back(self):
        from sakura.bench import E24, ohms

        for size in E24:
            for power in range(0, 6):
                said = code(f"What colours does a {size * 10 ** power} ohm resistor have?")
                self.assertTrue(said.startswith(ohms(size * 10 ** power) + ":"), said)
                self.assertTrue(bands("resistor " + said.split(": ")[1].split(", and mostly")[0] + ", gold").startswith(ohms(size * 10 ** power) + ","), said)
        self.assertIn("brown, black, green", code("which colours are on a 1M resistor"))
        self.assertIsNone(code("What colours does a 4 year old like?"))

    def test_battery_and_divider(self):
        self.assertTrue(lasts("How long does a 2000 mAh battery last at 80 milliamps?").startswith("25 hours on paper"))
        self.assertTrue(lasts("How long will a 10 Ah battery last at 5 mA?").startswith("83.3 days"))
        self.assertIsNone(lasts("How long does a battery last?"))
        self.assertIn("The middle has 3.2", divider("I need a voltage divider from 5 V to 3.3 V"))
        self.assertIsNone(divider("voltage divider from 3 V to 5 V"))

    def test_another_led(self):
        first = "Which resistor do I need for a red LED on 5 volts?"
        self.assertIn("too little", led_meant("And for a blue one on 3.3 volts?", first))
        self.assertEqual(led_meant("And for a blue one on 3.3 volts?", "Which paint do I need?"), "")
        self.assertEqual(led_meant("And what is for dinner?", first), "")


class Records:
    def list(self, kind):
        return [{"id": 1, "title": "Plant waterer"}] if kind == "build" else []

    def log_of(self, number):
        return [{"on_date": date(2026, 12, 31).isoformat(), "note": "the sensor reads 3100 when dry and 1400 when wet"}, {"on_date": "2026-12-30", "note": ""}]


class WrittenDownTests(unittest.TestCase):
    def test_a_question_about_a_note(self):
        for text in ("What was the dry value of the sensor?", "What did the sensor read when wet?"):
            self.assertIn("3100 when dry", logged_before(text, Records()), text)
        for text in ("Who is the prime minister?", "How is the plant waterer?", "The dry sensor", "What is the value?"):
            self.assertEqual(logged_before(text, Records()), "", text)
        self.assertEqual(logged_before("What was the dry value of the sensor?", None), "")


if __name__ == "__main__":
    unittest.main()
