"""Questions that are answered by counting or looking up, without a model."""

from __future__ import annotations

import unittest
from datetime import date, datetime

from sakura import asked, said

DAY = date(2026, 12, 30)


class Reckoned(unittest.TestCase):
    def test_sums(self):
        for text, answer in (("Half of 750", "Half of 750 is 375."), ("What's a quarter of two hundred?", "A quarter of 200 is 50."), ("Square root of 144", "The square root of 144 is 12."), ("What's 15 plus 27 minus 3?", "That is 39."),
                             ("two plus three times four", "That is 14."), ("Split 3400 between four people", "3,400 between 4 is 850 each."), ("Split 1000 between three", "1,000 between 3 is about 333.33 each."),
                             ("What's the tip on 1200 at ten percent?", "The tip is 120, and 1,320 together."), ("What's 5 feet 9 in centimeters", "5 feet 9 is 175 centimetres."), ("What is ten divided by zero plus one", "Nothing can be divided by zero.")):
            with self.subTest(text):
                self.assertEqual(asked.reckoned(text, DAY), answer)
        for text in ("Half of the team", "Split the bill", "What is love", "double check that", "the third of May", "is five feet enough"):
            with self.subTest(text):
                self.assertIsNone(asked.reckoned(text, DAY))

    def test_days(self):
        self.assertTrue(asked.reckoned("How many days between January 1 and March 15?", DAY).startswith("73 days, from Friday 1 January 2027"))
        self.assertEqual(asked.reckoned("What day is March 15?", DAY), "15 March 2027 is a Monday.")
        self.assertEqual(asked.reckoned("What week is it?", DAY), "It is week 53, from Monday 28 December.")
        for text in ("What day is it", "What day is Christmas", "How many days between us"):
            self.assertIsNone(asked.reckoned(text, DAY), text)


    def test_sun(self):
        minutes = lambda at: at.hour * 60 + at.minute  # noqa: E731
        for day, place, up, down in ((date(2026, 6, 22), (27.7, 85.32, 5.75), 308, 1142), (date(2026, 12, 27), (27.7, 85.32, 5.75), 412, 1036), (date(2026, 6, 21), (51.5, -0.13, 1), 283, 1281)):  # published tables
            rises, sets = asked.sun(day, *place)
            self.assertLessEqual(max(abs(minutes(rises) - up), abs(minutes(sets) - down)), 2, day)
        self.assertEqual(asked.sunset("What time is sunset?", DAY), "The sun sets at about 17:18 in Kathmandu today.")
        self.assertRegex(asked.sunset("When does the sun rise tomorrow in Pokhara?", DAY) or "", "^The sun rises at about 7:00 in Pokhara tomorrow")
        for text in ("What time is sunset in Paris", "When is Sunday", "When is sunset yoga"):
            self.assertIsNone(asked.sunset(text, DAY), text)


class LookedUp(unittest.TestCase):
    def test_spent(self):
        rows = [{"spent_on": day, "currency": "NPR", "amount": amount, "note": note} for day, amount, note in (("2026-12-29", "300", "groceries"), ("2026-12-30", "450", "lunch"), ("2026-12-02", "200", "Lunch with Asha"), ("2026-11-05", "90", "tea"))]
        self.assertEqual(asked.spent("How much did I spend yesterday?", rows, DAY), "300 rupees yesterday.")
        self.assertEqual(asked.spent("How much have I spent on lunch this month?", rows, DAY), "650 rupees for lunch this month.")
        self.assertEqual(asked.spent("How much did I spend last month?", rows, DAY), "90 rupees last month.")
        self.assertIsNone(asked.spent("How much did I spend on food this month?", rows, DAY))  # nothing is called that, and lunch is food

    def test_owed(self):
        rows = [{"title": who, "open_amount": amount, "fields": {"who": who, "direction": way}} for who, amount, way in (("Hari", 500, "by me"), ("Ram", 1200, "by me"), ("Asha", 0, "by me"), ("Bikash", 100, "to me"))]
        self.assertEqual(asked.owed("How much do I owe?", rows), "1,700 rupees in all: Ram 1,200, Hari 500.")
        self.assertEqual(asked.owed("How much am I owed?", rows), "Bikash owes you 100 rupees.")
        self.assertEqual(asked.owed("How much do I owe?", []), "No debt of yours is written down.")
        rows[0]["fields"]["currency"] = "USD"
        self.assertIsNone(asked.owed("How much do I owe?", rows))
        self.assertIsNone(asked.owed("How much do I owe Hari?", rows))

    def test_when_is(self):
        def at(title, *when):
            return {"title": title, "at": datetime(*when), "end": datetime(*when[:3], when[3] + 1)}
        coming = [at("Lunch with Bikash", 2027, 1, 1, 13), at("Dentist", 2027, 1, 4, 15), at("Call with Asha", 2027, 1, 5, 9), at("Call with Hari", 2027, 1, 6, 9)]
        now = datetime(2026, 12, 30, 12)
        for text, answer in (("What time is my lunch on Friday?", "Lunch with Bikash: Friday 1 January, 13:00 to 14:00."), ("Who am I having lunch with on Friday?", "Lunch with Bikash: Friday 1 January, 13:00 to 14:00."), ("When is my dentist appointment?", "Dentist: Monday 4 January, 15:00 to 16:00."),
                             ("What time is my lunch tomorrow?", None), ("When is my call?", None), ("When is my flight?", None), ("When is the best time", None)):
            with self.subTest(text):
                self.assertEqual(asked.when_is(text, coming, now), answer)

    def test_on_a_list(self):
        self.assertEqual(asked.on_a_list("Is milk on the shopping list?"), ("milk", "shopping"))
        self.assertEqual(asked.on_a_list("Do we need anything from the store?"), ("", "shopping"))
        for text in ("Is there anything on the list", "What is on my list", "Is it on the list"):
            self.assertIsNone(asked.on_a_list(text), text)


class Said(unittest.TestCase):
    def test_what_has_to_be_bought(self):
        for text, what in (("I need batteries", "batteries"), ("I need to buy batteries.", "batteries"), ("We need toilet paper", "toilet paper"), ("Get some onions", "onions"), ("I have to buy a new charger", "new charger")):
            self.assertEqual(said.ran_out(text), what)
        for text in ("I need help", "We need a plan", "we need to talk", "get some rest", "I need to get up", "we need to get going", "we need to get married", "I need to buy a car", "We need love", "We ran out of road", "I have to get dressed", "I need to buy a gift for mom"):
            self.assertIsNone(said.ran_out(text), text)

    def test_alarm_of_the_working_days(self):
        self.assertEqual((said.alarm("Wake me at 6:45 on weekdays") or {}).get("every"), "weekday")
        self.assertIsNone(said.alarm("Set an alarm for three on weekdays"))
        self.assertEqual(said.paid_back("I gave Hari his money back"), ("Hari", "by me", 0))

    def test_who_owes_whom(self):
        for text, told in (("I paid 900 for dinner, split it between Hari, Mina and me", "Each share is 300 rupees. Mina pays you 300 and Hari pays you 300."), ("Asha paid one thousand two hundred and I paid 600, how do we split that?", "Each share is 900 rupees. You pay Asha 300."),
                           ("Hari paid 500 and I paid 500, who owes who?", "Nobody owes anything: everyone paid 500 rupees."), ("My brother paid 800 and I paid 200. Who owes whom?", "Each share is 500 rupees. You pay your brother 300.")):
            self.assertEqual(asked.settled(text), told, text)
        for text in ("Split 2000 between Hari who paid 1200 and me who paid 300", "I paid 1000 and Hari paid nothing, split it three ways", "Who paid 500 for the taxi?", "Hari owes me 500", "Split 3400 between four people",
                     "I paid 1200 between monday and friday, who owes me money", "Hari paid 1200 and I paid 300, split it and remind me to ask Hari at five", "Hari paid 500 and Mina paid 300"):
            self.assertIsNone(asked.settled(text), text)

    def test_how_long_ago(self):
        today = date(2026, 12, 30)
        for answer, told in (("They reached the summit on 29 May 1953.", "73 years and 7 months ago."), ("It was May 29, 1953.", "73 years and 7 months ago."), ("That was on 25 December 2026.", "5 days ago."), ("On 30 December 2025.", "1 year ago."),
                             ("In 1953.", None), ("From 1 May 1950 to 3 May 1951.", None), ("On 3 March 2027.", None)):
            self.assertEqual(asked.how_long_ago("How long ago is that?", answer, today), told, answer)
        self.assertEqual(asked.how_long_ago("How long ago was 15 August 1947?", "", today), "79 years and 4 months ago.")
        self.assertIsNone(asked.how_long_ago("How long ago was the war?", "On 29 May 1953.", today))


if __name__ == "__main__":
    unittest.main()
