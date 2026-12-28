"""Questions of every day, answered without a model."""

from datetime import date, timedelta

from test_instant import InstantCase

from sakura.instant import answer_now
from sakura import threads
from sakura.contacts import city_today
from sakura.everyday import closest, meant
from sakura.records import line

MONDAY = date(2026, 12, 28)


class MeantTests(InstantCase):
    def test_days(self):
        for text, first, days in (("What do I have to do today?", None, 1), ("what's on this week", None, 7), ("Do I have anything tomorrow?", "2026-12-29", 1), ("Am I free on Friday?", "2027-01-01", 1),
                                  ("What do I have next week?", "2027-01-04", 7), ("am I free this weekend", "2027-01-02", 2), ("What's my day like?", None, 1), ("What are my plans for tomorrow evening?", "2026-12-29", 1)):
            with self.subTest(text):
                found = meant(text, MONDAY)
                self.assertEqual((found.capability, found.args), ("brief.ahead", {"days": days, **({"from_day": first} if first else {})}))
        self.assertEqual(meant("am I free this weekend", date(2027, 1, 3)).args, {"days": 1})

    def test_other_questions(self):
        for text, wanted, args in (("What's Asha's number?", "contacts.card", {"name": "asha"}), ("When is Asha Rai's birthday?", "contacts.card", {"name": "asha rai"}), ("When is the internet bill due?", "records.last", {"what": "internet"}),
                                   ("Do I have any reminders?", "reminder.list", {}), ("What do I need to buy?", "todo.board", {"name": "shopping"}), ("How have I been sleeping lately?", "wellbeing.trends", {}), ("Read my packing list, please.", "records.list", {"kind": "packing"}), ("Read the hardware list.", "todo.board", {"name": "hardware"}), ("What's left on my to-do list?", "todo.next", {}),
                                   ("Will it rain today?", "nepal.weather", {}), ("How many days until Christmas?", "numbers.days", {"end": "2027-12-25"}), ("How many days until new year?", "numbers.days", {"end": "2027-01-01"})):
            with self.subTest(text):
                found = meant(text, MONDAY)
                self.assertEqual((found.capability, found.args), (wanted, args))

    def test_what_only_sounds_like_it(self):
        for text in ("What do I have to do to get a visa?", "What do I have in my pocket?", "What is on TV today?", "Am I free to go?", "What is the number of pi?", "What is my number?", "When is the king's birthday?", "What is today's number?",
                     "What do I have tomorrow and what does it cost?", "What did I have to do yesterday?", "Will it rain in London on Friday?", "Do I have anything against milk?", "How long until the next election?"):
            with self.subTest(text):
                self.assertIsNone(meant(text, MONDAY))


class AnswerTests(InstantCase):
    def test_a_name_that_was_heard_a_little_differently(self):
        for heard, names, wanted in (("Bacash", ["Bikash", "Asha"], "Bikash"), ("Romesh", ["Ramesh"], "Ramesh"), ("Sunita", ["Sanat"], None), ("Usha", ["Asha"], None), ("Bacash", ["Bikash", "Bikesh"], None), ("Hari", ["Hira"], None)):
            self.assertEqual(closest(heard, names, least=0.8), wanted, heard)

    def test_what_is_known_is_said(self):
        self.app.contacts.add("Asha Rai", phones=["+9779800000001"], birthday="01-03")
        self.app.contacts.add("Ram Karki")
        self.app.records.add("bill", "Internet", due="+3d")
        self.assertEqual(self.answer("What's Asha's number?").answer, "Asha Rai: +9779800000001")
        self.assertEqual(self.answer("When is Asha's birthday?").answer, "Asha Rai: 3 January")
        self.assertEqual(self.answer("What is Ram's number?").answer, "No phone number is kept for Ram Karki.")
        self.assertIn("in 3 days", self.answer("When is the internet bill due?").answer)
        self.assertIn("Internet", self.answer("What bills are due?").answer)
        self.assertEqual(self.answer("What's a shares number?").answer, "Asha Rai: +9779800000001", "as it was heard")
        self.assertIsNone(self.answer("What is a prime number?"))
        self.app.contacts.add("Aisha Thapa", phones=["+9779800000002"])
        self.assertIsNone(self.answer("What's a shares number?"), "two are close")
        self.assertIsNone(self.answer("What is Zoltan's number?"), "the model may know more")
        self.assertIsNone(self.answer("When is the library book due?"))
        self.assertIn("feed", self.answer("Will it rain today?").answer)

    def test_what_there_is_to_do_and_to_pack(self):
        self.assertEqual(self.answer("What's on my to do list?").answer, "No task is open.")
        run = self.app.executor.execute
        self.app.records.add("task", "Call the bank")
        self.app.records.add("packing", "Pokhara", fields={"steps": ["socks", "charger"]})
        self.assertTrue(run("todo.board_add", {"what": "a gift for mum", "name": "Shopping"}, actor="user", source="deterministic").ok)
        self.assertEqual(self.answer("What's on my to do list?").lines, ["#1 Call the bank (task)", "On Shopping: a gift for mum"])
        self.assertEqual(self.answer("What do I still have to pack?").answer, "Pokhara: socks, charger")

    def test_a_trip_is_on_each_of_its_days(self):
        today = city_today()
        first, last = today + timedelta(days=1), today + timedelta(days=2)
        self.app.records.add("trip", "Bangkok", due=first.isoformat(), fields={"from": first.isoformat(), "until": last.isoformat()})
        days = threads.ahead(self.app.executor.context(), today, 4)
        self.assertEqual([each["events"] for each in days], [[], ["Bangkok"], ["Bangkok"], []])
        self.assertEqual([each["due"] for each in days], [[], [], [], []])
        self.assertIn(f"to {last:%A} {last.day} {last:%B %Y}", line(self.app.records.list("trip")[0], today))

    def test_the_page_of_a_book(self):
        self.app.records.add("reading", "Sapiens")
        self.assertIsNone(self.answer("How far am I with Sapiens?"))
        self.app.records.log("Sapiens", value="35")
        self.assertEqual(self.answer("How far am I with Sapiens?").answer, "You are on page 35 of Sapiens.")
        self.assertIsNone(self.answer("How far am I with the tax return?"))

    def test_a_day_with_nothing_and_one_with_a_reminder(self):
        self.assertTrue(self.answer("Do I have anything tomorrow?").answer.startswith("Nothing is planned for tomorrow, "))
        self.app.jobs.submit_reminder("call Hari", due_at="tomorrow 9am")
        self.assertIn("09:00 reminder: call Hari", self.answer("Do I have anything tomorrow?").answer)

    def test_repeated_reminders_and_what_is_late(self):
        self.app.jobs.submit_reminder("take the pill", due_at="tomorrow 8am", interval_seconds=86400)
        self.app.jobs.submit_reminder("drink", due_at="tomorrow 9am", interval_seconds=1800)
        self.app.records.add("bill", "Water", due="-2d")
        days = threads.ahead(self.app.executor.context(), city_today(), 7)
        self.assertEqual([len(each["reminders"]) for each in days], [0, 2, 2, 2, 2, 2, 2])
        self.assertEqual([each["late"] for each in days], [["Water"], [], [], [], [], [], []])
        lines = threads.ahead_lines(days)
        self.assertEqual((sum("take the pill" in each for each in lines), lines[-1].split(":")[0]), (1, "Every day"))

class SleepTests(InstantCase):
    def test_a_difference_that_is_not_between_files_goes_to_the_model(self):
        self.assertIsNone(answer_now(self.app, "What's the difference between a virus and bacteria?"))
        self.assertIsNotNone(answer_now(self.app, "what is the difference between report.pdf and report-v2.pdf"))

    def test_sleep_is_kept_in_one_place_and_told_in_a_sentence(self):
        run = lambda name, args: self.app.executor.execute(name, args, actor="user", source="deterministic", ctx=self.app.executor.context())  # noqa: E731
        ask = lambda: answer_now(self.app, "How have I been sleeping?").answer  # noqa: E731
        self.assertIn("Nothing is noted about your sleep yet", ask())
        self.assertIn("wellbeing.add", run("records.log", {"what": "Sleep", "kind": "measure", "value": "5"}).error)
        self.assertIn("ask first how they feel", run("wellbeing.add", {"sleep_hours": "5"}).error)
        self.assertTrue(run("wellbeing.add", {"mood": 2, "sleep_hours": "5"}).ok)
        self.assertEqual(ask(), "One night is noted: 5 hours.")
        self.assertTrue(run("wellbeing.add", {"sleep_hours": "5.5"}).ok)
        self.assertEqual(ask(), "One night is noted: 5.5 hours.")
        self.assertTrue(run("records.log", {"what": "Vitamin D", "kind": "medicine"}).ok)
