"""The tools that a request needs are there without a search for them."""

import re
import unittest

from sakura.builtins import default_registry
from sakura.meant import MOST, meant
from sakura.shelf import EVERYDAY, Shelf


class MeantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shelf = Shelf(default_registry().list())

    def test_what_people_say(self):
        for text, wanted in (("What do I have tomorrow?", "calendar.list"), ("Push everything tomorrow back by an hour.", "calendar.move"), ("Mark the report as done.", "records.log"), ("What's Ram's phone number?", "contacts.card"),
                             ("How much have I spent on taxis?", "spending.summary"), ("I bought shoes for 3000.", "money.spent"), ("भोलि के छ?", "calendar.list"), ("Reboot the machine.", "power.off")):
            self.assertIn(wanted, meant(text), text)
        for text in ("What is the capital of France?", "Tell me a joke.", "Translate good morning."):
            self.assertEqual(meant(text), [], text)

    def test_both_halves_of_a_request(self):
        for text, wanted in (("Book a call with Hari on Tuesday at four and remind me an hour before.", {"calendar.add_event", "reminder.set"}), ("Book lunch with Sita tomorrow at one, and write a mail to sita@example.com about it.", {"calendar.add_event", "drafts.write"})):
            self.assertLessEqual(wanted, set(meant(text)))
            offered = set(re.findall(r"^- ([a-z_]+\.[a-z_]+) \{", self.shelf.offer(text), re.M))
            self.assertLessEqual(wanted, offered)
            self.assertLessEqual(len(meant(text)), MOST)

    def test_everyday_tools_are_in_the_fixed_part_when_there_is_room(self):
        self.assertEqual(self.shelf.everyday(lambda name: True), list(EVERYDAY))
        always = lambda name: True
        roomy, small = self.shelf.rule(always, True), self.shelf.rule(always)
        for name in EVERYDAY:
            self.assertIn(f"- {name} {{", roomy)
            self.assertNotIn(f"- {name} {{", small)
        self.assertNotIn("- power.off {", self.shelf.rule(lambda name: name != "power.off", True))
        text = "What do I have tomorrow?"
        self.assertIn("always there: calendar.list", self.shelf.offer(text, roomy=True))
        self.assertLess(len(self.shelf.offer(text, roomy=True)), len(self.shelf.offer(text)))


if __name__ == "__main__":
    unittest.main()
