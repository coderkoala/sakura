"""Questions of every day, answered without a model."""

import unittest
from datetime import date, datetime, timedelta

from test_instant import InstantCase

from sakura.said import figure
from sakura.instant import answer_now
from sakura import threads
from sakura.contacts import city_today
from sakura.everyday import _free, closest, finished, meant, task
from sakura.records import line
from sakura.talk import spoken

MONDAY = date(2026, 12, 28)


class MeantTests(InstantCase):
    def test_days(self):
        for text, first, days in (("What do I have to do today?", None, 1), ("what's on this week", None, 7), ("Do I have anything tomorrow?", "2026-12-29", 1), ("Am I free on Friday?", "2027-01-01", 1),
                                  ("What do I have next week?", "2027-01-04", 7), ("am I free this weekend", "2027-01-02", 2), ("What's my day like?", None, 1), ("What are my plans for tomorrow evening?", "2026-12-29", 1)):
            with self.subTest(text):
                found = meant(text, MONDAY)
                self.assertEqual((found.capability, found.args), ("brief.ahead", {"days": days, **({"from_day": first} if first else {})}))
        self.assertEqual(meant("am I free this weekend", date(2027, 1, 3)).args, {"days": 1})

    def test_free_at_a_time_or_for_a_part_of_the_day(self):
        now = datetime(2026, 12, 29, 9, 20)
        day = [{"title": "Lunch with Asha", "start": "2026-12-30T13:00:00", "end": "2026-12-30T14:00:00"}, {"title": "Dentist", "start": "2026-12-30T16:00:00", "end": "2026-12-30T17:00:00"}]
        for text, answer in (
            ("Am I free tomorrow afternoon?", "Partly: Lunch with Asha is from 13:00 to 14:00 and Dentist is from 16:00 to 17:00. You are free from 12:00 to 13:00 and from 14:00 to 16:00."),
            ("Am I free tomorrow morning?", "Yes, you are free tomorrow morning."),
            ("Am I free tomorrow at one?", "No, Lunch with Asha is from 13:00 to 14:00."),
            ("Am I free at two tomorrow?", "Yes, you are free tomorrow at 14:00, until Dentist at 16:00."),
            ("Am I free tomorrow at seven in the evening?", "Yes, you are free tomorrow at 19:00."),
            ("Am I free tomorrow from one to two?", "No, Lunch with Asha is from 13:00 to 14:00."),
            ("Do I have time tomorrow between two and four?", "Yes, you are free tomorrow from 14:00 to 16:00."),
            ("When am I free tomorrow?", "You are free tomorrow from 08:00 to 13:00, from 14:00 to 16:00 and from 17:00 to 20:00."),
        ):
            with self.subTest(text):
                found = _free(text, now)
                self.assertEqual((found.capability, found.args, found.say({"items": day})), ("calendar.list", {"from_day": "2026-12-30"}, answer))
        self.assertEqual(_free("When am I free on Thursday?", now).say({"items": [], "trips": [{"title": "Pokhara", "from": "2026-12-31", "until": "2027-01-02"}]}),
                         "You are free all day on Thursday 31 December. But Pokhara is from 31 December to 2 January.")
        for text in ("Am I free tomorrow?", "Am I free this week?", "Am I free to go?", "Am I free tomorrow at seven?", "Am I free today at eight in the morning?", "Do I have time?", "When am I free for 90 minutes tomorrow?"):
            self.assertIsNone(_free(text, now), text)

    def test_chance_and_the_biggest_files(self):
        self.assertEqual(meant("Pick a number between one and ten.", MONDAY).args, {"low": 1, "high": 10})
        self.assertIsNone(meant("Pick a number between ten and one.", MONDAY))
        found = meant("Find the biggest files in my downloads folder.", MONDAY)
        self.assertEqual((found.capability, found.args), ("disk.space", {"path": "~/Downloads"}))
        self.assertEqual(found.say({"largest_files": [], "truncated": False}), "There are no files in Downloads.")
        self.assertIn("a bigger one may be missing", found.say({"largest_files": [{"path": "/x/film.mkv", "bytes": 5}], "truncated": True}))

    def test_a_day_by_its_number(self):
        for text, day in (("What do I have on Wednesday the thirtieth?", "2026-12-30"), ("What do I have on Tuesday the twelfth of January?", "2027-01-12"), ("Am I free on the 5th?", "2027-01-05"),
                          ("What's on the thirty-first?", "2026-12-31"), ("Do I have anything on January 21st?", "2027-01-21"), ("What are my plans for the twenty first of March?", "2027-03-21"), ("What do I have on 3 May?", "2027-05-03")):
            with self.subTest(text):
                found = meant(text, MONDAY)
                self.assertEqual((found.capability, found.args), ("brief.ahead", {"days": 1, "from_day": day}))
        for text in ("What do I have on the thirtieth of February?", "Am I free on the 32nd?", "What do I have on the 12th of Poush?"):
            with self.subTest(text):  # no such day
                self.assertIsNone(meant(text, MONDAY))

    def test_the_time_elsewhere(self):
        for text, when, of, to in (("What time is it in London when it's nine in the evening here?", "21:00", "here", "london"), ("When it's 3 pm in New York, what time is it here?", "15:00", "new york", "here"),
                                   ("What time is it here when it's half past eight in the morning in Tokyo?", "08:30", "tokyo", "here"), ("What time will it be in Berlin if it's 9:30 pm here?", "21:30", "here", "berlin"),
                                   ("What time is it in London when it's twelve at night here?", "00:00", "here", "london"), ("What time is it in London when it's a quarter to one pm here?", "12:45", "here", "london")):
            with self.subTest(text):
                self.assertEqual(meant(text, MONDAY).args, {"when": when, "from_zone": of, "to_zone": to})
        self.assertRegex(answer_now(self.app, "What time is it in Tokyo when it's nine in London?").answer, r"^1[78]:00 in Tokyo if it is the morning, 0[56]:00 if it is the evening\.$")
        self.assertIsNone(meant("What time is it in London when it is dark here?", MONDAY))
        same = self.app.executor.execute("time.convert", {"when": "21:00", "from_zone": "London", "to_zone": "London"}, actor="user", source="deterministic")
        self.assertIn("nothing to convert", same.error)
        day = city_today() + timedelta(days=3)
        wrong = f"{day + timedelta(days=1):%A}"
        self.assertIn(f"is a {day:%A}, not a {wrong}.", answer_now(self.app, f"What do I have on {wrong} the {day.day}th?").answer)
        got = answer_now(self.app, "When it's 3 pm in Tokyo, what time is it in London?")
        self.assertIn(got.answer, ("06:00 in London.", "07:00 in London."))

    def test_who_owes_what(self):
        self.assertEqual(answer_now(self.app, "Do I owe anyone anything?").answer, "No debt of yours is written down.")
        for who, direction, amount in (("Asha", "to me", 500), ("Asha", "to me", 250), ("Ramesh", "by me", 1200)):
            self.app.records.add("owed", f"{who} {amount}", fields={"who": who, "direction": direction, "amount": amount})
        self.assertEqual(answer_now(self.app, "Who owes me money?").answer, "Asha owes you 750 rupees.")
        self.assertEqual(answer_now(self.app, "Do I owe anybody money?").answer, "You owe Ramesh 1,200 rupees.")

    def test_a_task_with_its_day(self):
        for text, what, day in (("I need to renew my passport by the end of January.", "Renew my passport", "2027-01-31"), ("I have to call Himal Traders by Friday", "Call Himal Traders", "2027-01-01"),
                                ("I've got to send the report by tomorrow.", "Send the report", "2026-12-29"), ("I have to file the tax return by the fifteenth of March", "File the tax return", "2027-03-15"),
                                ("I need to pay the rent by the end of the month", "Pay the rent", "2026-12-31"), ("I need to clean up by the end of the week", "Clean up", "2027-01-03")):
            with self.subTest(text):
                self.assertEqual(task(text, MONDAY), (what, date.fromisoformat(day)))
        for text in ("I need to renew my passport.", "I need to leave by six.", "I need to go by bus.", "Do I need to renew my passport by Friday?", "I need to call Asha by Friday and then remind me to buy milk by Sunday.", "I need to know who built it by the thirtieth of February"):
            with self.subTest(text):
                self.assertIsNone(task(text, MONDAY))

        ask = lambda: answer_now(self.app, "What do I still have to do?").answer  # noqa: E731
        self.assertEqual(ask(), "No task is open.")
        self.app.records.add("task", "Renew my passport", due="2027-01-31")
        self.assertIn("Renew my passport", ask())

    def test_which_task_is_finished(self):
        tasks = ["Renew my passport", "Pay the rent", "Call Asha", "Call Ramesh", "Write the report", "Tidy the desk"]
        for text, wanted in (("I've renewed my passport.", "Renew my passport"), ("I paid the rent", "Pay the rent"), ("I have already called Asha.", "Call Asha"), ("I've written the report.", "Write the report"), ("I've finished the report", "Write the report"), ("I tidied the desk", "Tidy the desk"),
                             ("I called.", None), ("I haven't called Asha", None), ("I called Asha and Ramesh", None), ("I lost my passport", None), ("I've almost written the report", None), ("Have I renewed my passport?", None), ("I paid the rent for Asha", None)):
            with self.subTest(text):
                self.assertEqual(finished(text, tasks), wanted)

    def test_money_alarms_and_dates(self):
        run = lambda name, args: self.app.executor.execute(name, args, actor="user", source="deterministic")  # noqa: E731
        ask = lambda text: answer_now(self.app, text).answer  # noqa: E731
        self.assertEqual(ask("How much have I spent today?"), "No spending is written down for today.")
        run("money.spent", {"amount": "400", "what": "lunch"})
        self.assertEqual(ask("What did I spend this week?"), "400 rupees in the last seven days, for lunch.")
        for amount, what in (("50", "tea"), ("1200", "shoes")):
            run("money.spent", {"amount": amount, "what": what})
        self.assertEqual(ask("How much did I spend this week?"), "1,650 rupees in the last seven days, in 3 parts. The largest was 1,200 rupees for shoes.")
        self.assertIn("1,650", ask("How much have I spent this month?"))
        self.assertEqual(ask("When is my alarm?"), "No alarm is set.")
        run("reminder.set", {"message": "call Asha", "when": "+20m"})
        self.assertEqual(ask("When does my alarm go off?"), "No alarm is set. There are reminders, though.")
        run("reminder.set", {"message": "Alarm", "when": "+90m", "alarm": True})
        self.assertRegex(ask("How long until my alarm goes off?"), r"^(?:Today|Tomorrow) at \d\d:\d\d, in 1 hour and (?:29|30) minutes\.$")
        self.assertRegex(ask("When is the next holiday?"), r", (?:in \d+ days|tomorrow), on ")
        self.assertRegex(ask("What's the date in Nepali?"), r"^\w+, \d+ \w+ 20\d\d \(.+\)\.$")
        self.assertEqual(meant("How many days until the fifteenth of January?", MONDAY).args, {"end": "2027-01-15"})
        self.assertIsNone(meant("What did I spend on food this month?", MONDAY))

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
        self.assertEqual(self.answer("What do I still have to pack?").answer, "Pokhara, nothing is packed yet: socks, charger")
        self.app.records.log("Pokhara", value="socks")
        for asked in ("What is still missing in my bag?", "How far am I with packing?", "What haven't I packed yet?"):
            self.assertEqual(self.answer(asked).answer, "Pokhara, 1 of 2 left: charger", asked)

    def test_errands_are_a_list_like_others(self):
        self.assertIsNone(self.answer("What are my errands?"), "there is no such list yet")
        self.assertTrue(self.app.executor.execute("todo.board_add", {"what": "post office", "name": "Errands"}, actor="user", source="deterministic").ok)
        self.assertIn("post office", "\n".join([str(self.answer("What are my errands?").answer), *self.answer("What are my errands?").lines]))

    def test_which_parts_run_low(self):
        self.assertIsNone(self.answer("What parts am I running low on?"), "none is counted")
        part = self.app.records.add("part", "servos", fields={"low": 2, "place": "red box"})
        self.app.records.log(part["id"], value=5)
        self.assertIn("None is at its limit", self.answer("What parts am I running low on?").answer)
        self.app.records.log(part["id"], value=-3)
        self.assertEqual(self.answer("Which parts are running low?").answer, "servos: 2 left (red box)")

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

    def test_what_is_open_on_a_list(self):
        for text in ("What's still open on the party list?", "What is on my party list?", "What's missing from the party list?", "Read me the party list"):
            found = meant(text, MONDAY)
            self.assertEqual((found.capability, found.args), ("todo.board", {"name": "party"}), text)
        self.assertEqual(meant("What's on my to do list?", MONDAY).capability, "todo.next")

    def test_what_is_on_top_of_each_other(self):
        for text, args in (("Is there a conflict on Friday?", {"from_day": "2027-01-01"}), ("Does anything overlap tomorrow?", {"from_day": "2026-12-29"}),
                           ("Do any of my appointments overlap this week?", {"from_day": "2026-12-28", "to_day": "2027-01-03"})):
            found = meant(text, MONDAY)
            self.assertEqual((found.capability, found.args), ("calendar.list", args), text)
        say = meant("Is there a conflict on Friday?", MONDAY).say
        row = lambda title, begin, end, day=1: {"title": title, "start": f"2027-01-0{day}T{begin}:00+05:45", "end": f"2027-01-0{day}T{end}:00+05:45"}
        self.assertEqual(say({"items": [row("Lunch", "13:00", "14:00"), row("Dentist", "13:30", "14:30")]}), "Yes, on Friday 1 January: Lunch and Dentist overlap from 13:30 to 14:00.")
        self.assertEqual(say({"items": [row("Lunch", "13:00", "14:00"), row("Dentist", "14:00", "14:30"), row("Birthday", "00:00", "23:59")]}), "No, nothing overlaps on Friday 1 January.")
        self.assertIsNone(meant("Is there a conflict in the merge?", MONDAY))


class BirthdayTests(InstantCase):
    def test_the_next_birthday_may_be_far_off(self):
        self.assertIn("No birthday is near, or none is kept", answer_now(self.app, "Whose birthday is next?").answer)
        far = city_today() + timedelta(days=100)
        self.app.contacts.add("Asha", birthday=f"{far:%m-%d}")
        self.assertIn(f"Asha: {far:%A %-d %B}", answer_now(self.app, "Whose birthday is next?").answer)


class SleepTests(InstantCase):
    def test_a_difference_that_is_not_between_files_goes_to_the_model(self):
        self.assertIsNone(answer_now(self.app, "What's the difference between a virus and bacteria?"))
        self.assertIsNotNone(answer_now(self.app, "what is the difference between report.pdf and report-v2.pdf"))

    def test_sleep_is_kept_in_one_place_and_told_in_a_sentence(self):
        run = lambda name, args: self.app.executor.execute(name, args, actor="user", source="deterministic", ctx=self.app.executor.context())  # noqa: E731
        ask = lambda: answer_now(self.app, "How have I been sleeping?").answer  # noqa: E731
        self.assertIn("Nothing is noted about your sleep yet", ask())
        self.assertIn("wellbeing.add", run("records.log", {"what": "Sleep", "kind": "measure", "value": "5"}).error)
        self.assertIn("Answer what they said first", run("wellbeing.add", {"sleep_hours": "5"}).error)
        self.assertTrue(run("wellbeing.add", {"mood": 2, "sleep_hours": "5"}).ok)
        self.assertEqual(ask(), "One night is noted: 5 hours.")
        self.assertTrue(run("wellbeing.add", {"sleep_hours": "5.5"}).ok)
        self.assertEqual(ask(), "One night is noted: 5.5 hours.")
        self.assertTrue(run("records.log", {"what": "Vitamin D", "kind": "medicine"}).ok)


class Amounts(unittest.TestCase):
    def test_a_million_is_read_as_a_number(self):
        for amount, shown in ((1234567, "12,34,567"), (1650.0, "1,650"), (99.5, "99.5"), (250000.75, "2,50,000.75"), (100, "100"), (0, "0")):
            self.assertEqual(figure(amount), shown)
        self.assertEqual(figure(1234567, "USD"), "1,234,567")
        self.assertEqual(spoken("You owe Asha 12,34,567 rupees."), "You owe Asha 12 lakh 34 thousand 567 rupees.")
        self.assertEqual(spoken("2,50,000.75 rupees today."), "2 lakh 50 thousand point 7 5 rupees today.")
        self.assertEqual(spoken("1,650 rupees today."), "1,650 rupees today.")
