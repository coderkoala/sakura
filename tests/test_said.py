"""Plain requests that are read without a model, days that do not fit, and undo for what the owner keeps."""

import json
import os
import re
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from sakura import doing, everyday, instant, said, talk
from sakura.builtins import default_registry
from sakura.instant import answer_now, find_match
from support import make_app


class ReadingTests(unittest.TestCase):
    def test_no_tool_is_named_in_an_answer(self):
        known = {"records.log", "files.read"}.__contains__
        self.assertEqual(said.without_tools('You can tick items off with records.log ("I packed the boots").', known), 'You can tick items off ("I packed the boots").')
        self.assertEqual(said.without_tools("I looked using `files.read`.", known), "I looked.")
        for answer in ("Open it with notes.txt.", "Start it with main.py", "Log in with example.com"):
            self.assertEqual(said.without_tools(answer, known), answer)

    def test_a_name_that_is_one_letter_off(self):
        told = "I'm going to Pokhara with Asha and Ram. The Hotel is paid"
        self.assertIn("'Asha'", said.name_misspelt(told, "", {"what": "Tickets for three (Ashwa, Ram, me)"}))
        self.assertIn("'Pokhara'", said.name_misspelt(told, "", {"steps": ["records.add 'title=Pokara trip'"]}))
        for text in ("Asha's ticket", "Hotels in Pokhara", "Rams", "Packing list", "asha"):
            self.assertEqual(said.name_misspelt(told, "", {"what": text}), "", text)
        self.assertEqual(said.name_misspelt(told, "Contact: Asta Berg", {"what": "Asta"}), "", "somebody else, who was read about")

    def test_what_was_asked_about_the_computer(self):
        for text, part in (("How much space is left on my disk?", "Disk"), ("how much RAM is free", "Memory"), ("how is my computer", ""), ("disk and memory", "")):
            self.assertEqual(instant._part_meant(text), part, text)

    def test_an_alarm_for_tomorrow(self):
        for text, when in (("Set an alarm for six thirty tomorrow.", "tomorrow at 6:30 am"), ("Set an alarm for tomorrow at six thirty", "tomorrow at 6:30 am"), ("Set an alarm for three pm tomorrow", "tomorrow at 3:00 pm"), ("Wake me at two tomorrow", "tomorrow at 2:00 am")):
            self.assertEqual((said.alarm(text) or {}).get("when"), when, text)
        for text in ("Set an alarm for seven", "Set an alarm for two tomorrow", "Set an alarm for twelve tomorrow", "Set an alarm for tomorrow evening at six"):
            self.assertIsNone(said.alarm(text), text)

    def test_the_clock_before_the_day(self):
        """It was set for nine, and the right time stood in its title."""
        for text, what, when in (
            ("Remind me to call the bank at three tomorrow.", "Call the bank", "tomorrow at 3:00 pm"), ("Remind me to call the bank at ten on Friday", "Call the bank", "on friday at 10:00 am"),
            ("Remind me to call the bank at half past two tomorrow afternoon", "Call the bank", "tomorrow at 2:30 pm"), ("Remind me to pay rent at eight on Monday morning", "Pay rent", "on monday at 8:00 am"),
            ("Remind me to buy milk at the shop tomorrow", "Buy milk at the shop", "tomorrow"), ("Remind me to be at one with nature tomorrow", "Be at one with nature", "tomorrow"),
        ):
            self.assertEqual(said.reminder(text), {"message": what, "when": when}, text)
        self.assertIsNone(said.reminder("Remind me to call the bank at seven tomorrow"), "in the morning or in the evening?")

    def test_another_time_right_after(self):
        alarm, call = {"message": "Alarm", "when": "tomorrow at 6:30 am", "alarm": True}, {"message": "Call", "when": "at 11:00 am"}
        for text, args, when in (("Make it seven.", alarm, "tomorrow at 7:00 am"), ("No, make it half past seven", alarm, "tomorrow at 7:30 am"), ("make it 8 pm", alarm, "tomorrow at 8:00 pm"), ("Make it two", alarm, None),
                                 ("Make it one", call, "at 1:00 pm"), ("Make it louder", alarm, None), ("Make it an hour later", alarm, None), ("Make it four", {"message": "x", "when": "+20m"}, None)):
            self.assertEqual((said.another_time(text, args) or {}).get("when"), when, text)
        for text, minutes in (("Add five minutes.", 5), ("Ten more minutes, please", 10), ("Make it five minutes longer", 5), ("Make it five minutes", None), ("Add milk", None), ("Another two minutes", 2)):
            self.assertEqual(talk.more_time(text), minutes, text)

    def test_times_in_figures(self):
        for text, figures in (
            ("Set an alarm for half past seven tomorrow.", "Set an alarm for 7:30 tomorrow."), ("Wake me at quarter past six.", "Wake me at 6:15."), ("Set an alarm for a quarter to one tomorrow", "Set an alarm for 12:45 tomorrow"), ("Call me at ten to twelve", "Call me at 11:50"),
            ("Remind me in an hour and a half to check the oven.", "Remind me in 90 minutes to check the oven."), ("Set a timer for two and a half hours", "Set a timer for 150 minutes"), ("Set a timer for one hour and twenty five minutes", "Set a timer for 85 minutes"),
            ("Remind me to pay the rent on the 1 of every month at 9am.", "Remind me to pay the rent on the 1th of every month at 9am."),
            ("Set an alarm for 630 tomorrow.", "Set an alarm for 6:30 tomorrow."),
            ("Book a table for ten to twelve people", None), ("Count from ten to twelve", None), ("I walked for a quarter of the way", None), ("Set the alarm for 630 people", None),
        ):
            self.assertEqual(said.in_figures(text), figures or text)

    def test_the_day_after_tomorrow(self):
        day = said.WEEK[(datetime.now().weekday() + 2) % 7]
        self.assertEqual(said.reminder("Remind me the day after tomorrow at 8 am to pay the bill."), {"message": "Pay the bill", "when": f"on {day.lower()} at 8 am"})

    def test_january_said_in_december(self):
        """The dentist went into the January that was eleven months ago."""
        today = date(2026, 12, 29)
        for text, day in (("Dentist on 21 January at 10:30.", "2027-01-21"), ("Dentist on the 21st of January", "2027-01-21"), ("Dentist on the twenty first of January", "2027-01-21"), ("Meet Hari on Wednesday, 3 February", "2027-02-03"), ("Lunch on January 5", "2027-01-05")):
            self.assertIn(day, said.the_day_meant(text, today), text)
            self.assertIn(day, said.year_that_is_over(text, {"start": f"2026{day[4:]}T10:30"}, today), text)
            self.assertEqual(said.year_that_is_over(text, {"start": f"{day}T10:30"}, today), "", text)
        for text in ("Lunch on 31 December", "Dentist on 21 January 2026", "I paid the rent on 5 January", "What did I spend on 3 March?", "Asha's birthday is on 3 March", "Hello", "What happened on 5 June?"):
            self.assertEqual(said.the_day_meant(text, today), "", text)
            self.assertEqual(said.year_that_is_over(text, {"start": "2026-01-21"}, today), "", text)
        self.assertIn("Friday here is 2027-01-01", said.the_day_meant("Lunch on Friday", today))

    def test_what_was_refused_is_not_asked_again_for_something_else(self):
        note = {"content": "The wifi password is on the fridge."}
        for text in ("Tell me a joke.", "What can you do with my files?", "What's the weather like?"):
            self.assertIn("declined", said.refused_already(text, note, [note]), text)
            self.assertEqual(said.refused_already(text, note, []), "", text)
            self.assertEqual(said.refused_already(text, note, [{"content": "Something else"}]), "", text)
        for text in ("Yes.", "Save it after all.", "Note the wifi password.", "Okay, go ahead."):
            self.assertEqual(said.refused_already(text, note, [note]), "", text)

    def test_a_day_never_lands_in_the_title(self):
        """"Call Ram on January 5th at 4 pm" was set for today at four."""
        for text in ("January 5th at 4 pm", "Friday at 5 pm", "next week at 5 pm", "in two weeks at 5 pm", "in three days at 5 pm", "the fifth at 5 pm", "next month at 5 pm", "on Dashain at 5 pm",
                     "Tuesday week at 5 pm", "on New Year's Day at 5 pm", "a week from now at 5 pm", "tomorrow week at 5 pm", "on the fifth at seven"):
            self.assertIsNone(said.reminder(said.in_figures(f"Remind me to call Ram {text}")), text)
        for text, what in (("Remind me to bring the Friday report at 5 pm", "Bring the Friday report"), ("Remind me at 5 pm to call Ram on Friday", "Call Ram on Friday"), ("Remind me to watch the first half at 5 pm", "Watch the first half"),
                           ("Remind me tomorrow at 9 am to book a table for Friday", "Book a table for Friday"), ("Remind me to plan the week at 5 pm", "Plan the week")):
            self.assertEqual(said.reminder(text)["message"], what, text)

    def test_a_day_of_the_month(self):
        today = date(2026, 12, 29)
        for text, wanted in (("on the first.", "on 1 January."), ("on the 31st at 5 pm", "on 31 December at 5 pm"), ("on the twenty ninth", "on 29 December"), ("on the thirtieth", "on 30 December"), ("on the first floor", None),
                             ("on the first of every month", None), ("on the second of March", None), ("on the first try", None), ("on the thirty second", None)):
            self.assertEqual(said.nth_day(text, today), wanted or text, text)
        self.assertEqual(said.nth_day("on the 31st", date(2027, 2, 3)), "on 31 March")
        first = date.today().replace(day=1)
        first = first if first >= date.today() else (first + timedelta(days=32)).replace(day=1)
        if first > date.today():
            self.assertEqual(said.reminder("Remind me to pay the rent on the first."), {"message": "Pay the rent", "when": f"{first} 09:00"})
        self.assertIn("1 January here is Friday 2027-01-01", said.the_day_meant("Remind me about the rent on the first.", today))
        self.assertEqual(said.the_day_meant("I paid the rent on the first.", today), "")

    def test_an_appointment_in_plain_words(self):
        now = datetime(2026, 12, 29, 2, 0)
        for text, title, start, end in (
            ("Put lunch with Asha in my calendar tomorrow at one.", "Lunch with Asha", "2026-12-30T13:00", "14:00"), ("Dentist on 21 January at 10:30.", "Dentist", "2027-01-21T10:30", "11:30"),
            ("Dentist on the twenty first of January at ten thirty", "Dentist", "2027-01-21T10:30", "11:30"), ("Put a meeting with Hari on 3 February from 2 to 3:30.", "Meeting with Hari", "2027-02-03T14:00", "15:30"),
            ("Add a meeting with Bikash on Thursday at ten to my calendar", "Meeting with Bikash", "2026-12-31T10:00", "11:00"), ("Dinner with Asha and Hari on Friday at eight", "Dinner with Asha and Hari", "2027-01-01T20:00", "21:00"),
            ("Schedule a call with the bank tomorrow at 3 pm for half an hour", "Call with the bank", "2026-12-30T15:00", "15:30"), ("Put my flight to Delhi on 12 March at 9am in the calendar", "Flight to Delhi", "2027-03-12T09:00", "10:00"),
            ("I have a dentist appointment on Tuesday the twelfth of January at two", "Dentist appointment", "2027-01-12T14:00", "15:00"), ("Haircut the day after tomorrow at 11", "Haircut", "2026-12-31T11:00", "12:00"),
            ("Dentist on the 21st of January at 10:30.", "Dentist", "2027-01-21T10:30", "11:30"), ("Call with the bank tomorrow at 1:30 pm.", "Call with the bank", "2026-12-30T13:30", "14:30"),
            ("Team meeting on Monday from nine to eleven", "Team meeting", "2027-01-04T09:00", "11:00"), ("Put writing in my calendar tomorrow at 14:00 for two hours", "Writing", "2026-12-30T14:00", "16:00"),
        ):
            with self.subTest(text), mock.patch("sakura.said._in_two_days", lambda said: re.sub("the day after tomorrow", "on Thursday", said)):
                self.assertEqual(said.event(text, now), {"summary": title, "start": start, "end": f"{start[:11]}{end}"})
        for text in (
            "Cancel lunch tomorrow at one", "No meeting tomorrow at ten", "Lunch was good on Friday at one", "Lunch meeting moved to Friday at ten", "The meeting on Friday at ten is cancelled", "Move the meeting to Friday at ten", "Is the meeting on Friday at ten?",
            "Meeting with Bikash on Friday at seven", "Yoga on Friday at six", "Lunch with Asha next Friday at one", "Meeting at the office tomorrow at ten", "Yoga every Monday at seven", "Put lunch in my calendar tomorrow", "Put milk on my list", "Meeting on Monday, 21 January at ten",
            "Put lunch in my calendar tomorrow at one and remind me an hour before", "Meeting with Asha today at one am", "Add a reminder for lunch tomorrow at one", "Lunch tomorrow at one or two", "Put it in my calendar on Friday at ten", "Meeting not on Friday but on Monday at ten",
        ):
            self.assertIsNone(said.event(text, now), text)

    def test_a_whole_list(self):
        self.assertEqual(said.off_a_list("Remove the bread."), ("", "bread"))
        self.assertEqual(said.a_new_list("Start a shopping list with milk, bread and eggs."), ("shopping", ["milk", "bread", "eggs"]))
        self.assertEqual(said.a_new_list("Make me a packing list with socks"), ("packing", ["socks"]))
        for text in ("Make a to-do list with three things", "Make a list of my files", "Make a price list for the shop", "Start a shopping list"):
            self.assertIsNone(said.a_new_list(text), text)
        for text, name in (("Clear the list.", ""), ("Empty my shopping list", "shopping"), ("Tick everything off the list", ""), ("take everything off my packing list please", "packing")):
            self.assertEqual(said.cleared(text), name, text)
        for text in ("Clear the clipboard", "Take the milk off the list", "Is the list clear?"):
            self.assertIsNone(said.cleared(text), text)

    def test_a_weekday_that_is_over(self):
        monday = date(2026, 12, 28)
        words = said.not_past("I paid the rent on Friday. Write my landlord a mail.", {"body": "I have paid the rent on Friday, 1 January 2027."}, monday)
        self.assertIn("2026-12-25", words)
        self.assertIn("it was 2026-12-25, 25 December", said.the_day_meant("I paid the rent on Friday. Write my landlord a mail.", monday))
        self.assertIn("2027-01-01", said.the_day_meant("Lunch with Asha on Friday", monday))
        self.assertEqual(said.the_day_meant("I met Asha on Friday. Put lunch with her on Thursday.", monday), "")
        for text, args in (("I paid the rent on Friday.", {"on": "2026-12-25"}), ("I pay the rent on Friday.", {"due": "2027-01-01"}), ("I paid on Friday, and the next one is due soon.", {"due": "2027-01-01"}),
                           ("I met Asha on Friday. Put lunch with her on Thursday.", {"start": "2026-12-31T12:00"}), ("I bought tickets for a concert.", {"start": "2027-01-01"})):
            with self.subTest(text):
                self.assertEqual(said.not_past(text, args, monday), "")
        self.assertIn("2026-12-25", said.not_past("I met Asha on Friday, put it in the calendar.", {"start": "2027-01-01T10:00"}, monday))
        self.assertIn("2026-12-21", said.not_past("I went running last Monday", {"on": "2027-01-04"}, monday))

    def test_a_letter_does_not_say_what_nobody_said(self):
        asked = "Write a letter to my landlord that the heating is broken"
        for body, wrong in (("Dear Landlord,\nThe heating is broken. I have already checked the thermostat and the power.\nYours", "checked"), ("Dear Sir, I've enclosed my passbook.", "enclosed"), ("Hello, enclosed is my card.", "enclosed"),
                            ("Dear Landlord, the heating is broken. Could you send someone?", ""), ("I have paid 300 for tea", "")):
            with self.subTest(body):
                words = said.made_up(asked, {"text": body})
                self.assertEqual(bool(words), bool(wrong))
                self.assertIn(wrong, words)
        self.assertEqual(said.made_up("Write that I checked the thermostat", {"body": "Dear Landlord, I have checked the thermostat."}), "")
        self.assertIn("paid", said.made_up(asked, {"steps": ["drafts.write to=Hari 'body=Hi Hari, I have paid the rent.'"]}))
        self.assertEqual(said.made_up(asked, {"steps": ["reminder.set message=x"]}), "")

    def test_yesterday_is_not_to_come(self):
        today = date(2026, 12, 28)
        self.assertIn("2026-12-27", said.not_past("I lent Bikash 500 yesterday", {"note": "Lent on Monday 27 December 2027"}, today))
        self.assertTrue(said.not_past("I ran yesterday", {"on": "2027-12-27"}, today))
        for text, args in (("I ran yesterday", {"on": "2026-12-27"}), ("I ran", {"on": "2027-12-27"}), ("I lent it yesterday, due 5 January 2027", {"due": "2027-01-05"}), ("I ran yesterday", {"note": "31 February 2027"})):
            self.assertEqual(said.not_past(text, args, today), "", text)

    def test_lent_and_borrowed(self):
        for text, wanted in (("I lent Bikash 500 rupees.", ("Bikash", "to me", 500, False)), ("I lent Asha two thousand yesterday", ("Asha", "to me", 2000, True)), ("I've borrowed Rs 1,500 from Ram.", ("Ram", "by me", 1500, False))):
            got = said.lent(text)
            self.assertEqual((got["title"], got["fields"]["direction"], got["fields"]["amount"], "note" in got), wanted)
        for text in ("I lent him 500 rupees", "I lent Bikash my bike", "I lent Bikash 500 dollars", "I borrowed a book from Ram", "I lent Bikash 500 rupees and Asha 200", "I lent Bikash 500 last week"):
            self.assertIsNone(said.lent(text), text)

    def test_numbers(self):
        for text, value in (("450", 450), ("1,200", 1200), ("12,34,567", 1234567), ("four hundred and fifty", 450), ("two thousand three hundred", 2300), ("a hundred", 100), ("twenty-five", 25),
                            ("one lakh twenty thousand", 120000), ("two hundred thousand", 200000), ("fifteen", 15)):
            self.assertEqual(said.number(text), value, text)
        for text in ("", "some", "twenty thirty", "five six", "hundred", "and", "four hundred and", "1,2"):
            self.assertIn(said.number(text), (None, 400) if text.endswith("and") else (None,), text)

    def test_reminders(self):
        for text, what, when in (
            ("Remind me in twenty minutes to take the rice off the stove.", "Take the rice off the stove", "+20m"),
            ("Remind me to call Ram tomorrow at 5 pm.", "Call Ram", "tomorrow at 5 pm"),
            ("Please remind me to meet Asha at the station at 7:30 p.m.", "Meet Asha at the station", "at 7:30 pm"),
            ("Remind me on Friday at seven thirty p.m. to water the plants", "Water the plants", "on friday at 7:30 pm"),
            ("Remind me in half an hour to stretch, please.", "Stretch", "+30m"),
            ("Remind me to buy milk and eggs tomorrow morning.", "Buy milk and eggs", "tomorrow morning"),
        ):
            self.assertEqual(said.reminder(text), {"message": what, "when": when}, text)
        self.assertEqual(said.reminder("Remind me every morning at eight to take my medicine."), {"message": "Take my medicine", "when": "at 8:00 am", "every": "day"})
        self.assertEqual(said.reminder("Remind me to call mother every Sunday at 5 pm."), {"message": "Call mother", "when": "sunday at 5 pm", "every": "week"})
        for text in ("Remind me to call Ram at seven.", "Remind me to call Ram.", "Remind me in five minutes to call Bob and add milk to my list.", "What did you remind me of?",
                     "Remind me about the rice.", "Remind me every day at nine to stretch.", "Remind me every other day at 9 am to stretch.", "Remind me to go to the bank when I am home."):
            self.assertIsNone(said.reminder(text), text)

    def test_expenses(self):
        self.assertEqual(said.expense("I spent four hundred and fifty rupees on lunch."), {"amount": "450", "what": "lunch"})
        self.assertEqual(said.expense("I just paid 1,200 for the taxi today."), {"amount": "1200", "what": "the taxi"})
        for text in ("I spent 20 dollars on a book.", "I spent two hours on this.", "I spent 300 on tea and I paid 50 for the bus."):
            self.assertIsNone(said.expense(text), text)

    def test_spelling(self):
        for text in ("How do you spell necessary?", "spell necessary", "How is necessary spelled?", "Can you spell the word necessary please"):
            self.assertEqual(said.spelling(text), "Necessary: N, E, C, E, S, S, A, R, Y.", text)
        for text in ("How is Asha?", "How do you spell that word in the mail?", "Spell 42", "How is work"):
            self.assertEqual(said.spelling(text), "", text)

    def test_dollars_in_words(self):
        for text in ("What's two hundred dollars in rupees?", "what is $200 in rupees", "How much is 200 dollars?", "how much are 200 US dollars in Nepali rupees"):
            self.assertEqual(said.foreign_money(text), "how much is 200 USD in NPR", text)
        for text in ("How much is it?", "What is 5 km in miles?", "How much is a pound of rice?", "What is 200 plus 5?"):
            self.assertEqual(said.foreign_money(text), text)

    def test_a_question_that_points_back_is_not_matched(self):
        tools = default_registry().list()
        self.assertIsNone(find_match("When do I have to pay it?", tools))
        self.assertEqual(find_match("When do I have to pay tax?", tools).capability.id, "nepal.tax")

    def test_the_first_of_every_month(self):
        for text in ("Remind me to pay rent on the first of every month at nine in the morning.", "Remind me on the 1st of every month at 9 am to pay rent."):
            got = said.reminder(text)
            self.assertEqual((got["message"], got["every"]), ("Pay rent", "month"), text)
            when = datetime.fromisoformat(got["when"])
            self.assertEqual((when.day, when.hour), (1, 9))
            self.assertGreater(when, datetime.now().astimezone())
        for text in ("Remind me to pay rent on the first of every month tomorrow at 9 am.", "Remind me to water the plants every other week tomorrow at 9 am.", "Remind me to file the monthly report on the last of every month at 9 am."):
            self.assertIsNone(said.reminder(text), text)

    def test_several_expenses_are_never_one(self):
        text = "Note that I paid 1200 for electricity and 800 for internet."
        self.assertIsNone(said.expense(text))
        self.assertEqual(said.expenses(text), [{"amount": "1200", "what": "electricity"}, {"amount": "800", "what": "internet"}])
        self.assertEqual([each["amount"] for each in said.expenses("I paid 1,200 for electricity and 800 for internet.")], ["1200", "800"])  # as it is heard
        self.assertIsNone(said.expense("I spent four hundred on tea and two hundred on bread."))
        for text in ("I spent 500 on bread and butter.", "I paid 300 for lunch yesterday and 20 for tea."):
            self.assertEqual(said.expenses(text), [], text)
        self.assertEqual(said.expense("I spent 500 on bread and butter."), {"amount": "500", "what": "bread and butter"})

    def test_lists(self):
        self.assertEqual(said.for_a_list("Add milk, eggs, and some bread to my shopping list."), ("shopping", ["milk", "eggs", "bread"]))
        self.assertIsNone(said.for_a_list("Add milk to my shopping list and remind me at 5 pm."))
        self.assertIsNone(said.for_a_list("Add a meeting tomorrow."))

    def test_a_date_that_is_not_the_day_that_was_said(self):
        sunday = date(2026, 12, 27)
        words = said.wrong_day("Put dinner with Ramesh on Friday at seven.", {"start": "2026-12-31T19:00"}, sunday)
        self.assertIn("2026-12-31 is a Thursday, but the user said Friday. The coming Friday is 2027-01-01", words)
        self.assertTrue(said.wrong_day("dinner on friday", {"steps": ["calendar.add_event start=2026-12-31T19:00 summary=x"]}, sunday))
        for text, args in (("dinner on Friday", {"start": "2027-01-01T19:00"}), ("dinner on Friday", {"start": "friday 19:00"}), ("the day after Friday", {"day": "2027-01-02"}), ("Move Friday's dinner to the third", {"day": "2027-01-03"}),
                           ("from Monday to Friday", {"from_day": "2026-12-28"}), ("dinner tomorrow", {"start": "2026-12-31T19:00"}), ("dinner on Friday", {"summary": "2026-12-31"})):
            self.assertEqual(said.wrong_day(text, args, sunday), "", text)


class UndoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)

    def do(self, name, /, **args):
        return self.app.executor.execute(name, args, actor="user", source="deterministic", ctx=self.app.executor.context())

    def ok(self, name, /, **args):
        result = self.do(name, **args)
        if result.status == "approval_required":
            self.app.approvals.approve(result.approval_id, result.args_digest)
            result = self.app.executor.execute(name, args, actor="user", source="deterministic", ctx=self.app.executor.context(), approval_id=result.approval_id)
        self.assertEqual(result.status, "succeeded", result.error)
        return result.output

    def test_each_kind_of_change_goes_back(self):
        def state():
            conn = self.app.db.conn
            return {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")] for table in ("jobs", "contacts", "expenses", "memories", "records", "record_log", "drafts")}

        self.ok("contacts.edit", who="Asha", field="phone", value="9841000001")
        self.ok("reminder.set", message="Call Ram", when="+20m")
        for name, args in (("reminder.cancel", {"what": "Call Ram"}), ("reminder.set", {"message": "Tea", "when": "+30m"}), ("reminder.move", {"what": "Call Ram", "when": "+3h"}), ("money.spent", {"amount": "450", "what": "lunch"}),
                           ("contacts.edit", {"who": "Asha", "field": "phone", "value": "9841000002"}), ("contacts.edit", {"who": "Ramesh", "field": "phone", "value": "9841000003"}), ("memory.save", {"content": "The key is under the mat"})):
            with self.subTest(name, **args):
                before = state()
                self.ok(name, **args)
                self.assertNotEqual(state(), before)
                self.ok("undo.last")
                self.assertEqual(state(), before)

    def test_when_is_something_that_is_no_festival(self):
        self.assertIsNone(answer_now(self.app, "when is my dentist appointment"))
        self.assertEqual(answer_now(self.app, "when is dashain").capability_id, "nepal.calendar")

    def test_a_reminder_that_comes_every_day(self):
        self.ok("reminder.set", message="Medicine", when="at 8:00 am", every="day")
        [job] = self.app.jobs.list("scheduled")
        self.assertEqual(job["interval_seconds"], 86400)
        self.assertEqual(self.ok("reminder.list")["items"][0]["every"], "day")

    def test_a_time_that_is_over_today_begins_with_the_next_round(self):
        now = datetime.now(timezone.utc)
        with mock.patch.object(doing, "parse_when", return_value=(now - timedelta(hours=1)).isoformat(timespec="seconds")):
            self.assertGreater(datetime.fromisoformat(doing._due({"when": "at 8:00 am", "every": "day"})), now)
            with self.assertRaises(doing.JobError):
                doing._due({"when": "at 8:00 am"})

    def test_an_expense_is_corrected_and_not_noted_twice(self):
        self.ok("money.spent", amount="300", what="a taxi")
        self.ok("money.correct", what="the taxi", amount="400")
        self.assertEqual([each["amount"] for each in self.app.captures.expenses()], ["400"])
        self.ok("undo.last")
        self.assertEqual([each["amount"] for each in self.app.captures.expenses()], ["300"])
        self.assertIn("says that already", self.do("money.correct", what="taxi", amount="300").error)
        self.ok("money.spent", amount="50", what="another taxi")
        self.assertIn("several expenses", self.do("money.forget", what="taxi").error)
        self.assertIn("no expense fits", self.do("money.forget", what="the 60 rupee taxi").error)
        self.ok("money.forget", what="the 50 rupee taxi expense from today")
        self.assertEqual(len(self.app.captures.expenses()), 1)
        self.assertIn("no expense fits", self.do("money.correct", what="train", amount="3").error)

    def test_of_two_that_are_the_same_the_newest_goes(self):
        for _time in range(2):
            self.ok("money.spent", amount="450", what="lunch")
        self.ok("money.forget", what="the 450 for lunch")
        self.assertEqual([each["amount"] for each in self.app.captures.expenses()], ["450"])

    def test_what_a_model_gives_for_a_debt_and_a_daily_time(self):
        self.ok("records.add", kind="owed", title="Hari owes me", fields='{"amount": 500, "currency": "NPR", "from": "Hari"}')
        [item] = self.app.records.list("owed")
        self.assertEqual((item["fields"]["who"], item["fields"]["direction"]), ("Hari", "to me"))
        error = self.do("records.add", kind="owed", title="A loan", fields='{"amount": 500}').error
        self.assertTrue("who: " in error and "direction: " in error, error)
        self.ok("reminder.set", message="Take your medicine", when="daily 8am", every="day")
        [job] = self.app.jobs.list("scheduled")
        self.assertEqual(datetime.fromisoformat(job["due_at"]).astimezone().strftime("%H:%M"), "08:00")
        self.assertIn("invalid time", self.do("reminder.set", message="x", when="daily 8am").error)

    def test_saving_up_is_no_budget(self):
        self.ok("records.add", kind="budget", title="Laptop savings", fields='{"target": 50000, "currency": "NPR", "monthly": 8334}')
        [item] = self.app.records.list("saving")
        self.assertEqual((item["fields"]["amount"], item["missing"]), (50000, 50000))
        self.ok("records.add", kind="saving", title="Goa", fields='{"target": 80000, "currency": "NPR"}')
        tool, ctx = self.app.registry.get("records.log"), self.app.executor.context()
        self.assertRegex(tool.preview({"what": "Goa", "value": "2000"}, ctx)["effect"], r"^note 2,000 NPR put aside for #\d+ Goa$")
        self.assertIn("needs a number", self.do("records.log", what="Goa").error)
        self.ok("records.add", kind="budget", title="Food", fields='{"amount": 9000, "currency": "NPR"}')
        self.assertEqual([each["title"] for each in self.app.records.list("budget")], ["Food"])

    def test_the_time_can_come_first(self):
        self.assertEqual(said.reminder("Every day at eight in the morning remind me to take my vitamins."), said.reminder("Remind me to take my vitamins every day at eight in the morning."))
        self.assertEqual(said.reminder("Every day at eight in the morning remind me to take my vitamins.")["message"], "Take my vitamins")
        for text in ("Every weekday at half past five remind me to stop working", "Every day at eight in the morning remind me to call Asha at nine"):
            self.assertIsNone(said.reminder(text), text)

    def test_public_holidays_are_left_out(self):
        from sakura.jobs import day_off, next_time
        from sakura.nepal import public_holiday

        self.assertIn("Prithvi", public_holiday(date(2027, 1, 11)))
        for day, why in ((date(2027, 2, 11), "for students only"), (date(2027, 5, 20), "only expected"), (date(2027, 1, 12), "an ordinary day")):
            self.assertEqual(public_holiday(day), "", why)
        zone = timezone(timedelta(hours=5, minutes=45))
        eight = lambda month, day: datetime(2027, month, day, 8, tzinfo=zone)
        with mock.patch.dict(os.environ, {"TZ": "Asia/Kathmandu"}):
            time.tzset()
            try:
                self.assertTrue(day_off(eight(1, 11), {"workdays": True, "no_holidays": True}))
                self.assertFalse(day_off(eight(1, 11), {"workdays": True}))
                self.assertEqual(next_time(eight(1, 8), 86400, {"workdays": True, "no_holidays": True}), eight(1, 12))
                self.assertEqual(next_time(eight(1, 4), 604800, {"no_holidays": True}), eight(1, 18))
                made = self.ok("reminder.set", message="Wake up", when="2027-01-11 08:00", every="week", no_holidays=True, alarm=True)
                self.assertEqual(datetime.fromisoformat(made["at"]), eight(1, 18), "it stays on Monday")
                told = doing.left_out({"when": "2027-01-04 08:00", "every": "week", "no_holidays": True})
                self.assertIn("Prithvi", told)
                self.assertNotIn("Martyrs", doing.left_out({"when": "2027-01-18 08:00", "every": "week", "no_holidays": True}), "that is a Saturday")
                self.ok("reminder.move", what="Wake up", when="2027-01-25 09:00")
                [job] = self.app.jobs.list("scheduled")
                self.assertTrue(job["payload"]["no_holidays"])
                self.assertIn("say every", self.do("reminder.set", message="x", when="tomorrow 8am", no_holidays=True).error)
                self.assertIn("can only be left out", self.do("reminder.set", message="x", when="tomorrow 8am", every="month", no_holidays=True).error)
            finally:
                os.environ["TZ"] = "UTC"
                time.tzset()
            self.assertIn("another time zone", self.do("reminder.set", message="x", when="tomorrow 8am", every="day", no_holidays=True).error)
        time.tzset()

    def test_a_task_is_no_thing_on_a_list(self):
        put = lambda name, actor: self.app.executor.execute("todo.board_add", {"what": "pay the rent", "name": name}, actor=actor, source="model" if actor == "model" else "cli", ctx=self.app.executor.context())
        for name in ("Tasks", "to do", "To-do list", "my tasks"):
            asked = put(name, "model")
            self.assertNotEqual(asked.status, "approval_required", name)
            self.assertIn("kind=task", asked.error, name)
        self.assertEqual(put("Shopping", "model").status, "approval_required")
        self.assertTrue(put("Tasks", "user").ok, "a list of that name is the owner's own")
        self.assertEqual(put("Tasks", "model").status, "approval_required")

    def test_the_only_alarm_is_the_alarm(self):
        self.ok("reminder.set", message="Get up", when="tomorrow 7am", alarm=True)
        self.ok("reminder.set", message="Call Ram", when="tomorrow 9am")
        self.assertIn("Get up", self.ok("reminder.move", what="wake me at seven every weekday", when="6:30am")["message"])
        self.ok("reminder.set", message="Take the bus", when="tomorrow 8am", alarm=True)
        self.assertIn("no reminder fits", self.do("reminder.cancel", what="the alarm").error)

    def test_a_phrase_without_a_comma(self):
        for text, phrase, does in (("When I say good night turn on do not disturb", "good night", "turn on do not disturb"), ("When I say good night. Turn on do not disturb.", "good night", "Turn on do not disturb"),
                                   ("When I say movie time dim the screen", "movie time", "dim the screen"), ("When I say good morning what's on today", "good morning", "what's on today"),
                                   ("Whenever I say lunch take a break for thirty minutes", "lunch", "take a break for thirty minutes"), ("When I say good morning how did I sleep", "good morning", "how did I sleep"),
                                   ("When I say work I want you to open Firefox", "work", "open Firefox"), ("When I say start work, open Firefox and play some music", "start work", "open Firefox and play some music")):
            self.assertEqual(said.own_phrase(text), (phrase, does), text)
        for text in ("What happens when I say good night", "When I say something wrong stop me", "When I say good night it is late", "If I say so, it is true", "When I say that, stop me"):
            self.assertIsNone(said.own_phrase(text), text)

    def test_a_letter_to_the_landlord_needs_no_card(self):
        for text in ("Write a polite message to my landlord that the heating is broken", "write a letter to my boss that I am sick", "Can you write me a short note to the neighbours about the noise?"):
            self.assertIn("drafts.write", said.letter_meant(text), text)
        for text in ("Write a mail to Asha about lunch", "Did I write to my landlord?", "Write a note that the bank opens at ten", "What does the letter to my landlord say?"):
            self.assertEqual(said.letter_meant(text), "", text)

    def test_a_project_is_kept_and_what_it_needs(self):
        builds = ["Weather station", "Bird box"]
        self.assertIn("kind=build", said.project_meant("I started a project: a weather station with an ESP32", []))
        self.assertIn("'Weather station'", said.project_meant("The weather station still needs a case and a battery", builds))
        self.assertIn("'Bird box'", said.project_meant("For the bird box I still need screws", builds))
        for text in ("Start a project called plant lamp", "New project: plant lamp"):
            self.assertIn("kind=build", said.project_meant(text, builds), text)
        for text in ("Journal for the weather station: soldered the sensor, LED 1 stays dark", "Weather station log: soldered the sensor, LED 1 stays dark"):
            meant = said.project_meant(text, builds)
            self.assertIn("records.log", meant, text)
            self.assertTrue(meant.endswith(": soldered the sensor, LED 1 stays dark"), meant)
        self.assertIn("'Pokhara trip with Asha'", said.project_meant("Note for the trip to Pokhara: Asha brings the tent", [], ["Pokhara trip with Asha"]))
        for text in ("Tell me when only 6 servos are left", "warn me when I'm down to 6 servos", "Remind me when there are fewer than 6 servos left"):
            self.assertIn('what=\'Micro servos\' and fields={"low": 6}', said.low_meant(text, ["Micro servos", "LEDs"]), text)
        for text in ("Tell me when only 6 days are left", "Tell me when 6 servos are ordered"):
            self.assertEqual(said.low_meant(text, ["Micro servos"]), "", text)
        self.assertTrue(said.brief_meant("Give me my morning brief"))
        self.assertEqual(said.brief_meant("Write a brief about the plant lamp"), "")
        for text in ("Note for tomorrow: buy milk", "Log for the web server: error 500", "What is in the journal for the weather station?", "Start the project timer"):
            self.assertEqual(said.project_meant(text, builds), "", text)
        for text in ("What does the weather station still need?", "My mother needs a rest", "The weather station needs to be tested", "Did I start a project?", "I started a book"):
            self.assertEqual(said.project_meant(text, builds), "", text)

    def test_a_thing_that_is_built_is_a_project_too(self):
        for text in ("I am building a weather station with an ESP32 and a BME280", "I'm building an amplifier"):
            self.assertIn("kind=build", said.project_meant(text, []), text)
        for text in ("I am building a docker image", "I am building an app", "Am I building a bird box?", "I'm building on that", "I am making a cake"):
            self.assertEqual(said.project_meant(text, []), "", text)

    def test_parts_that_are_told_are_counted(self):
        for text, what in (("I have ten 220 ohm resistors", "ten 220 ohm resistors"), ("I bought 3 rolls of solder.", "3 rolls of solder"), ("I've got 12 ESP32 boards in the blue drawer", "12 ESP32 boards")):
            self.assertIn(f"stock_in, what=[{what!r}]", said.parts_meant(text), text)
        self.assertIn("stock_out, what=['two of the 220 ohm resistors']", said.parts_meant("I used two of the 220 ohm resistors"))
        for text in ("Do I have a 220 ohm resistor?", "I have two meetings", "I have a switch", "I have ten resistors that smell burnt, why?", "I ordered ten resistors", "I used two eggs"):
            self.assertEqual(said.parts_meant(text), "", text)

    def test_an_exam_and_what_is_due_are_kept(self):
        today = date(2026, 12, 31)
        for text in ("My biology exam is on January 15, and I have four topics: cells, genetics, evolution, ecology", "I have a chemistry test on Friday", "I've got my math final tomorrow"):
            self.assertIn("kind=exam", said.date_meant(text, today), text)
        planned = said.date_meant("I have a biology exam on 8 January. Plan my evenings until then, one hour each", today)
        self.assertIn("review.plan", planned)
        self.assertIn("no reminders", planned)
        self.assertNotIn("review.plan", said.date_meant("I have a chemistry test on Friday", today))
        for text in ("I have to hand in the history essay on January 8", "I need to submit my report by Friday", "My thesis draft is due on 20 January"):
            self.assertIn("kind=task", said.date_meant(text, today), text)
        for text in ("When is my exam on January 15?", "I have a blood test on Friday", "I have an exam", "The test is failing since Friday", "My exam was on Friday", "I have to hand in the essay"):
            self.assertEqual(said.date_meant(text, today), "", text)

    def test_running_tests_needs_no_shell(self):
        for text in ("Run the tests again", "please rerun all the tests", "Do the tests pass now?", "run tests"):
            self.assertIn("repos.test", said.tests_meant(text), text)
        for text in ("Why do the tests fail?", "Write a test for total", "Run the backup"):
            self.assertEqual(said.tests_meant(text), "", text)

    def test_food_for_somebody_with_an_allergy(self):
        told = "Asha wrote: Bring dessert. Oh and Rohan is allergic to nuts."
        found = said.allergy_meant("What dessert can I bring that is safe for Rohan?", told, [])
        self.assertIn("gulab jamun", found)
        self.assertIn("Never call a dish", found)
        for asked in ("And what about ice cream?", "Is that one safe?", "how about pesto"):
            self.assertIn("gulab jamun", said.allergy_meant(asked, told, []), asked)
        self.assertIn("mayonnaise", said.allergy_meant("What can I cook for Mina?", "", ["Mina is allergic to eggs"]))
        for text, before in (("What dessert can I bring?", "Dinner on Saturday"), ("Write to Asha that I am coming", told)):
            self.assertEqual(said.allergy_meant(text, before, []), "", text)

    def test_a_call_with_something_more_is_kept(self):
        found = said.spoke_meant("I just called my grandmother, she wants pictures of the garden")
        self.assertIn("who='Grandmother'", found)
        self.assertIn("she wants pictures of the garden", found)
        self.assertIn("who='Asha Rai'", said.spoke_meant("I talked to Asha Rai today and I promised to send the book"))
        for text in ("I called my grandmother", "I called the bank, they were closed", "Did I call my mother, or not?", "I met nobody, it was quiet"):
            self.assertEqual(said.spoke_meant(text), "", text)

    def test_the_resistor_of_an_led_is_worked_out(self):
        self.assertIn("220 ohm gives 14 mA", said.led_meant("Which resistor do I need for a red LED on 5 volts?"))
        self.assertIn("The least is 150 ohm", said.led_meant("Which resistor do I need for a red LED on 5 volts?"))
        self.assertIn("150 ohm gives 9 mA", said.led_meant("Give me a small project with a Raspberry Pi and one LED"))
        self.assertIn("81 ohm for 16 mA", said.led_meant("a red LED on my Raspberry Pi"))
        self.assertIn("too little", said.led_meant("a blue LED on 3.3 V"))
        self.assertIn("680 ohm", said.led_meant("green led on 12v"))
        for text in ("The road led to 5 volts", "a 12 V LED strip", "What is an LED?"):
            self.assertEqual(said.led_meant(text), "", text)

    def test_a_quiz_has_as_many_questions_as_were_asked_for(self):
        self.assertIn("only the questions that the user has answered", said.quiz_meant("Stop the quiz"))
        for text, number in (("Quiz me on them, one question", "one"), ("quiz me on biology with three quick questions", "three"), ("ask me 5 cards", "5")):
            self.assertIn(f"wants {number} in this quiz", said.quiz_meant(text), text)
        self.assertIn("one question at a time", said.quiz_meant("Explain it, then quiz me"))
        self.assertIn("one question at a time", said.quiz_meant("Quiz me on biology"))
        for text in ("Quiz me tomorrow", "Ask me anything", "I have one question"):
            self.assertEqual(said.quiz_meant(text), "", text)

    def test_no_pronoun_is_guessed_from_a_name(self):
        for text in ("Mina helped me with the soldering. What would be a nice thank you?", "What present for Alex?", "Priya is coming to dinner on Saturday, what should I cook?", "I had lunch with Sam"):
            self.assertIn("they", said.pronoun_unsaid(text), text)
        for text in ("Mina helped me, what does she like?", "My sister Mina is coming", "I meet him on Friday, call Monday", "What is the capital of France?", "Tell me about March"):
            self.assertEqual(said.pronoun_unsaid(text), "", text)
        self.assertEqual(said.pronoun_unsaid("Priya is coming to dinner", "Her name is Priya"), "")
        self.assertIn("Priya", said.pronoun_unsaid("Priya is coming to dinner", "My dad called.\nHe is well"))  # that was about somebody else
        self.assertIn("Mina", said.pronoun_unsaid("Mina got a job"))

    def test_a_part_comes_with_its_number(self):
        found = self.app.executor.execute("records.add", {"kind": "part", "title": "ESP32"}, actor="model", source="model", ctx=self.app.executor.context())
        self.assertIn("records.stock_in", found.error)
        self.ok("records.add", kind="part", title="ESP32")

    def test_who_has_my_things(self):
        self.ok("records.add", kind="item", title="Ladder", fields='{"note": "Lent to Bikash on 31 December"}')
        listed = self.ok("records.list", kind="item", words="ladder")
        self.assertEqual(everyday._who_has(listed), "Bikash has it: Ladder.")
        self.assertIn("records.edit", self.do("records.log", what="Ladder").error)
        self.ok("records.edit", what="Ladder", fields='{"with": "", "note": ""}')
        self.assertEqual(everyday._who_has(self.ok("records.list", kind="item", words="ladder")), "You do, as far as I know.")
        self.assertIsNone(everyday._who_has({"items": []}))

    def test_when_somebody_was_spoken_to(self):
        self.app.contacts.add("Ram Thapa")
        self.ok("contacts.edit", who="Ram Thapa", field="last_spoke", value="yesterday")
        self.assertEqual(self.app.contacts.list()[0]["last_contacted"], (talk.city_today() - timedelta(days=1)).isoformat())
        for value, why in (("tomorrow", "still to come"), ("2020-01-01", "a later one"), ("some day", "")):
            result = self.do("contacts.edit", who="Ram Thapa", field="last_spoke", value=value)
            self.assertFalse(result.ok, value)
            self.assertIn(why, result.error)
        self.ok("contacts.edit", who="my mother", field="last_spoke", value="today")
        self.assertEqual(self.app.contacts.resolve("my mother")["name"], "Mother")
        self.assertIn("kind=routine", self.do("contacts.edit", who="Zorblax", field="last_spoke", value="today").error)

    def test_every_hour_until_six(self):
        class Noon(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 30, 13, 16)
        with mock.patch.object(said, "datetime", Noon):
            for text, every, until in (("Remind me to stretch every hour until six", "hour", "18:00"), ("Remind me every hour until six to stretch", "hour", "18:00"), ("Remind me to stretch every 30 minutes until half past five", "30 minutes", "17:30"),
                                       ("Remind me to stretch every two hours until 10 pm", "2 hours", "22:00"), ("Remind me to stretch every hour till five this afternoon", "hour", "17:00")):
                found = said.reminder(text)
                self.assertEqual((found["message"], found["every"], found["until"]), ("Stretch", every, until), text)
            for text in ("Remind me to stretch every hour until noon", "Remind me to stretch every day until six", "Remind me to stretch every hour until I go home"):
                self.assertIsNone(said.reminder(text), text)

    def test_the_last_time_is_at_the_end(self):
        first = datetime(2026, 12, 30, 14, 16).astimezone()
        with mock.patch.object(doing, "_due", return_value=first.astimezone(timezone.utc).isoformat()):
            for until, last in (("18:00", (17, 16)), ("18:16", (18, 16)), ("6pm", (17, 16)), ("2026-12-30T18:00", (17, 16)), ("2026-12-30 18:00:00", (17, 16))):
                came = datetime.fromisoformat(doing.last_time_of({"every": "hour", "when": "x", "until": until})[1]).astimezone()
                self.assertEqual((came.hour, came.minute), last, until)
            for args, why in (({"every": "hour", "until": "14:00"}, "over before"), ({"every": "day", "until": "18:00"}, "every few hours")):
                with self.assertRaisesRegex(doing.JobError, why):
                    doing.last_time_of({"when": "x", **args})

    def test_in_other_words(self):
        for text, plain in (("Don't let me forget to call the bank tomorrow at 10", "Remind me to call the bank tomorrow at 10"), ("How much is 45 times 12?", "What is 45 times 12?"), ("How far is 10 miles in kilometres?", "Convert 10 miles to kilometres"),
                            ("What is 30 degrees celsius in fahrenheit?", "Convert 30 celsius to fahrenheit"), ("I bought shoes for 3500.", "I spent 3500 on shoes"), ("Lunch was 450 rupees.", "I spent 450 rupees on lunch"),
                            ("It's Hari's birthday on the 5th of May", "Hari's birthday is on the 5th of May"), ("Don't disturb me for an hour.", "Turn on do not disturb for an hour"), ("Don't disturb me", "Turn on do not disturb"),
                            ("Any new mail?", "Do I have unread mail?"), ("Let notifications through again", "Turn off do not disturb"), ("Focus for 25 minutes.", "Start a focus timer for 25 minutes")):
            self.assertEqual(said.in_other_words(text), plain, text)
        for text in ("I bought shoes for my sister", "Lunch was good", "Lunch was 450 and dinner 300", "How far is Pokhara?", "What is 45 in total?", "Don't let me forget the milk", "Focus on the second paragraph", "Do not disturb the cat"):
            self.assertEqual(said.in_other_words(text), text)

    def test_which_day_it_is(self):
        today = date(2026, 12, 30)
        for text, answer in (("What day was the 3rd of June 2024?", "3 June 2024 was a Monday."), ("Which day is the 15th of March 2027?", "15 March 2027 is a Monday."),
                             ("What's the date next Friday?", "The coming Friday is 1 January 2027, the one after it 8 January."), ("What date is Sunday?", "The coming Sunday is 3 January 2027."), ("What day is the 31st of February 2027?", None), ("What day is it?", None)):
            self.assertEqual(said.which_day(text, today), answer, text)

    def test_a_note_word_for_word(self):
        for text, what in (("Take a note: the room code is 4412", "The room code is 4412"), ("Note to self, ask Mina about the keys", "Ask Mina about the keys"), ("Make a note that the spare key is with Asha", "The spare key is with Asha")):
            self.assertEqual(said.own_note(text), what)
        for text in ("Take a note: call Ram tomorrow", "Note to self, meeting on Friday", "Take a note", "Make a note of what I spent"):
            self.assertIsNone(said.own_note(text), text)

    def test_the_title_ends_before_for(self):
        self.assertEqual(said.event("Schedule a call with Mina for tomorrow at eleven", datetime(2026, 12, 30, 9))["summary"], "Call with Mina")

    def test_alarms_are_what_rings(self):
        self.ok("reminder.set", message="Call Ram", when="tomorrow 9am")
        meant = everyday.meant("What alarms do I have?", date.today())
        rows = self.app.executor.execute(meant.capability, meant.args, actor="user", source="cli", ctx=self.app.executor.context()).output
        self.assertEqual(meant.say(rows), "No alarm is set. There are reminders, though.")
        self.ok("reminder.set", message="Wake up", when="tomorrow 7am", alarm=True)
        rows = self.app.executor.execute(meant.capability, meant.args, actor="user", source="cli", ctx=self.app.executor.context()).output
        self.assertIn("07:00", meant.say(rows))
        self.assertNotIn("09:00", meant.say(rows))

    def test_kelvin_and_kilometres(self):
        for amount, a, b, out in (("300", "kelvin", "celsius", "26.85"), ("0", "c", "k", "273.15"), ("32", "f", "c", "0"), ("212", "fahrenheit", "kelvin", "373.15"), ("5", "kilometres", "metres", "5000")):
            self.assertEqual(self.ok("numbers.units", **{"amount": amount, "from": a, "to": b})["result"], out, (amount, a, b))

    def test_yesterday_s_expense(self):
        self.assertEqual(said.expense("I spent 300 rupees on tea yesterday."), {"amount": "300", "what": "tea", "day": "yesterday"})
        self.assertEqual(said.expense("Yesterday I paid 80 for the bus"), {"amount": "80", "what": "the bus", "day": "yesterday"})
        self.assertIsNone(said.expense("I spent 300 on tea last Friday"))

    def test_an_alarm_that_can_mean_two_times(self):
        now = datetime(2026, 12, 30, 15, 3)
        both = said.bare_alarm("Set an alarm for half past six.", now)
        self.assertEqual([(name, moment.day, moment.hour, moment.minute) for name, moment in both], [("this evening", 30, 18, 30), ("tomorrow morning", 31, 6, 30)])
        for heard, hour in (("this evening", 18), ("Tomorrow morning, please.", 6), ("in the morning", 6), ("the first", 18), ("6:30 pm", 18), ("today", 18), ("tomorrow", 6), ("yes", None), ("neither", None), ("not in the morning", None)):
            moment = said.which_of(heard, both)
            self.assertEqual(moment and moment.hour, hour, heard)
        self.assertEqual([name for name, _moment in said.bare_alarm("Set an alarm for ten", now)], ["tonight", "tomorrow morning"])
        self.assertEqual([(name, moment.day) for name, moment in said.bare_alarm("Set an alarm for four", datetime(2026, 12, 30, 1))], [("this morning", 30), ("this afternoon", 30)])
        for text in ("Set an alarm for 18:30", "Set an alarm for half past six in the evening", "Set an alarm for twelve", "Set an alarm for six tomorrow"):
            self.assertEqual(said.bare_alarm(text, now), [], text)

    def test_small_sums_and_ages(self):
        today = date(2026, 12, 30)
        self.assertEqual(said.which_day("Add 18 percent VAT to 2500", today), "450 more, so 2,950 in all.")
        self.assertEqual(said.which_day("How old am I if I was born in 1990?", today), "36 by the end of 2026, and 35 until the birthday.")

    def test_every_weekday_after_the_time(self):
        self.assertEqual(said.alarm("Set an alarm for seven in the morning every weekday")["every"], said.alarm("Set an alarm for 7 am every weekday")["every"])
        self.assertEqual(said.alarm("Set an alarm for seven in the evening every weekday")["when"][-7:], "7:00 pm")

    def test_the_list_goes_back(self):
        self.ok("todo.board_add", what="milk", name="Shopping")
        self.ok("todo.board_done", what="milk", name="Shopping")
        self.ok("undo.last")
        self.assertEqual(self.ok("todo.board", name="Shopping")["open"], ["milk"])
        self.ok("undo.last")
        self.assertEqual(self.do("todo.board", name="Shopping").status, "failed")

    def test_what_was_changed_again_stays_and_does_not_block_the_one_before(self):
        self.ok("money.spent", amount="10", what="tea")
        self.ok("contacts.edit", who="Asha", field="phone", value="9841000001")
        [contact] = self.app.contacts.list()
        self.app.contacts.edit(contact["id"], role="Doctor")
        result = self.do("undo.last")
        self.assertIn("changed again", result.error)
        self.assertEqual(self.app.contacts.get(contact["id"])["role"], "Doctor")
        self.ok("undo.last")
        self.assertEqual(self.app.captures.expenses(), [])

    def test_nothing_of_a_deleted_person_stays_in_the_history(self):
        self.ok("contacts.edit", who="Asha", field="phone", value="9841000001")
        self.ok("contacts.edit", who="Asha", field="phone", value="9841000002")
        self.app.contacts.delete(self.app.contacts.list()[0]["id"])
        self.assertNotIn("9841000001", json.dumps(self.app.undo.list()))

    def test_a_change_without_undo_is_named(self):
        self.ok("money.spent", amount="10", what="tea")
        self.app.undo.cannot("sound.set_volume")
        look = self.app.registry.get("undo.last").preview({}, self.app.executor.context())
        self.assertIn("sound.set_volume", look["note"])
        self.ok("money.spent", amount="20", what="coffee")
        self.assertNotIn("note", self.app.registry.get("undo.last").preview({}, self.app.executor.context()))

    def test_an_event_takes_the_words_of_the_day(self):
        event = self.ok("calendar.add_event", summary="Dinner", start="friday 7pm", end="21:00")["event"]
        start = date.fromisoformat(event["start_local"][:10])
        self.assertEqual(self.ok("calendar.add_event", summary="Lunch", start="friday 1pm")["event"]["end_local"][11:16], "14:00")
        there = self.ok("calendar.add_event", summary="Call", start="friday 13:00", end="14:00", timezone="Asia/Tokyo")["event"]
        self.assertEqual((there["start"][11:16], there["end"][11:16]), ("04:00", "05:00"))
        self.assertEqual(self.do("calendar.add_event", summary="Call", start="friday 13:00", timezone="Moon/Base").output, None)
        self.assertEqual((start.weekday(), event["start_local"][11:16], event["end_local"][:10]), (4, "19:00", start.isoformat()))


if __name__ == "__main__":
    unittest.main()
