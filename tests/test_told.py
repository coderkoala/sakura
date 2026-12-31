"""What somebody tells in passing: numbers, birthdays and bills, and lists that are filled in one go."""

import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from sakura import ears, everyday, knowledge, phrases, said, talk, told
from sakura.contacts import city_today
from sakura.instant import answer_now
from sakura.library import sound
from test_working import Spoken

TODAY = date(2026, 12, 29)


class ToldTests(unittest.TestCase):
    def test_numbers(self):
        for text, wanted in (
            ("Save Asha's number, 9841234567.", ("Asha", "9841234567")), ("Asha's new number is 984-123-4567.", ("Asha", "9841234567")), ("Save 9841234567 as Bikash's number", ("Bikash", "9841234567")),
            ("My mum's phone number is 01 441 2345", ("Mum", "014412345")), ("Her number is 9841234567", ("", "9841234567")), ("Save Asha's number, 9,841,234,567.", ("Asha", "9841234567")), ("Asha's number is plus 977-9841-234567.", ("Asha", "+9779841234567")),
            ("What's Asha's number?", None), ("The number is 9841234567", None), ("My number is 9841234567", None), ("Asha's number is 42", None),
        ):
            self.assertEqual(told.phone(text), wanted, text)

    def test_birthdays(self):
        self.assertEqual(told.birthday("Asha's birthday is on March 12th.", TODAY), ("Asha", date(2027, 3, 12)))
        self.assertEqual(told.birthday("Her birthday is the 5th of May", TODAY), ("", date(2027, 5, 5)))
        for text in ("My birthday is on March 12th", "When is Asha's birthday?", "Asha's birthday is on Friday"):
            self.assertIsNone(told.birthday(text, TODAY), text)

    def test_bills(self):
        for text, wanted in (
            ("The electricity bill of 2300 rupees is due on January 10th.", ("Electricity bill", 2300.0, date(2027, 1, 10))), ("The internet bill is due on Friday", ("Internet bill", None, date(2027, 1, 1))),
            ("The water bill is 1,450 rupees and is due on the 5th of January", ("Water bill", 1450.0, date(2027, 1, 5))), ("I have to pay the phone bill by tomorrow", ("Phone bill", None, date(2026, 12, 30))),
            ("When is the electricity bill due?", None), ("Is the electricity bill due on Friday", None), ("The electricity bill is due", None),
        ):
            self.assertEqual(told.bill(text, TODAY), wanted, text)
        self.assertEqual((told.paid("I've already paid the electricity bill."), told.paid("I paid Asha")), ("electricity", None))

    def test_monthly(self):
        for text in ("Remind me every month on the 5th to pay the rent.", "Remind me on the 5th of every month to pay the rent", "Remind me to pay the rent every month on the 5th"):
            found = said.reminder(text)
            self.assertEqual((found["message"], found["every"], found["when"][8:16]), ("Pay the rent", "month", "05T09:00"), text)


class PhrasesTests(unittest.TestCase):
    def test_what_is_asked(self):
        for text, wanted in (("How do you say thank you in Nepali?", "धन्यवाद"), ("What's the Nepali word for water?", "पानी"), ("How do I say where is the hospital in Nepali?", "अस्पताल कहाँ छ?"), ("Say good morning in Nepali", "शुभ प्रभात")):
            self.assertEqual(phrases.asked(text)[1], wanted, text)
        for text in ("How do you say I am an engineer in Nepali?", "How do you say thank you in French?", "Where is the hospital?"):
            self.assertIsNone(phrases.asked(text), text)

    def test_two_voices_share_one_answer(self):
        said_ = talk.pieces(talk.spoken(phrases.answer(phrases.asked("How do you say thank you in Nepali?"))))
        self.assertEqual(ears.by_language(said_), [("en", "“Thank you” in Nepali:"), ("ne", "धन्यवाद")])
        self.assertEqual(ears.by_language(["तपाईंको काम Sakura मा छ।", "All right."]), [("ne", "तपाईंको काम Sakura मा छ।"), ("en", "All right.")])


class FestivalTests(unittest.TestCase):
    def test_how_long_until_a_festival(self):
        today = date(2026, 12, 29)
        for text, name in (("How many days until Dashain?", "dashain"), ("How many days until dashing?", "dashain"), ("When is holy?", "holi"), ("How long until CH hath?", "chhath"), ("When is Tihar this year?", "tihar")):
            found = everyday.meant(text, today)
            self.assertEqual((found.capability, found.args), ("nepal.calendar", {"query": name}), text)
        for text in ("When is the dentist?", "When is my meeting?", "How long until lunch?", "When is Tika's birthday?"):
            found = everyday.meant(text, today)
            self.assertFalse(found and found.capability == "nepal.calendar", text)


class SoundTests(Spoken):
    def why(self, volume, status):
        with mock.patch("sakura.kit.run", side_effect=lambda ctx, program, *args: status if args[0] == "status" else volume):
            facts = {**sound.now(None), "outputs": sound.outputs(None), "playing": sound.playing(None)}
        return self.app.registry.get("sound.why").answer_fn(None, {}, facts)  # without wpctl too, which is not everywhere

    def test_why_nothing_is_heard(self):
        status = "Audio\n ├─ Sinks:\n │  *   40. Living Room HDMI [vol: 0.40]\n │      41. Analog Stereo [vol: 0.40 MUTED]\n │  \n ├─ Sources:\n └─ Streams:\n       80. Firefox   \n            78. output_FR > X:playback_FR\t[active]\n\nVideo\n"
        self.assertIn("unmute", self.why("Volume: 0.40 [MUTED]", status))
        self.assertIn("only at 2%", self.why("Volume: 0.02", status))
        told_ = self.why("Volume: 0.40", status)
        for each in ("Firefox is playing", "out of Living Room HDMI", "play the sound through Analog Stereo"):
            self.assertIn(each, told_)
        self.assertIn("plugged in", self.why("Volume: 0.40", "Audio\n ├─ Sinks:\n │  \n ├─ Sources:\n"))


class KeptTests(Spoken):
    def do(self, tool, **args):
        return self.app.executor.execute(tool, args, actor="user", source="deterministic", ctx=self.app.executor.context())

    def test_a_new_person_is_asked_for_and_then_known(self):
        self.talking.ears.said.clear()
        self.talking.ears.said.append("Yes.")
        self.assertIn("Noted: Asha's number", self.talking.answer("Save Asha's number, 9841234567."))
        self.assertIn("12 March", self.talking.answer("Her birthday is on March 12th."))
        [card] = self.app.contacts.list()
        self.assertEqual((card["name"], card["phones"], card["birthday"]), ("Asha", ["9841234567"], "03-12"))
        self.assertIn("Undone", self.talking.answer("Undo that."))
        self.assertIsNone(self.app.contacts.list()[0]["birthday"])
        self.assertEqual(self.session.asked, [])

    def test_a_no_keeps_nobody_and_two_of_a_name_go_to_the_model(self):
        self.talking.ears.said.clear()
        self.talking.ears.said.append("No.")
        self.talking.answer("Asha's number is 9841234567.")
        self.assertEqual(self.app.contacts.list(), [])
        self.app.contacts.add("Asha Rai")
        self.app.contacts.add("Asha Thapa")
        self.talking.answer("Asha's number is 9841234567.")
        self.assertEqual((len(self.session.asked), [each["phones"] for each in self.app.contacts.list()]), (1, [[], []]))

    def test_a_bill_comes_and_is_paid(self):
        self.assertIn("2300 rupees, due", self.talking.answer("The electricity bill of 2300 rupees is due on January 10th."))
        [bill] = self.app.records.list("bill")
        self.assertEqual((bill["title"], bill["fields"]["amount"]), ("Electricity bill", 2300))
        self.assertIn("paid", self.talking.answer("I paid the electricity bill."))
        self.assertEqual(self.app.records.list("bill")[0]["entries"], 1)
        self.assertEqual(self.session.asked, [])
        self.talking.answer("I paid the water bill.")
        self.assertEqual(self.session.asked, ["I paid the water bill."])

    def test_exercises_are_counted(self):
        self.assertEqual(self.talking.answer("I did 20 push-ups."), "Noted: 20 push-ups. 20 push-ups today.")
        self.assertEqual(self.talking.answer("I've done ten pushups"), "Noted: 10 push-ups. 30 push-ups today.")
        self.assertEqual(self.talking.answer("How many push-ups did I do this week?"), "30 push-ups this week.")
        self.assertEqual(self.talking.answer("How many push ups have I done today?"), "30 push-ups today.")
        self.assertIn("No squats are noted", self.talking.answer("how many squats did I do this month"))
        for text in ("I did 20 minutes", "I did two things", "I did push-ups", "how many squats are good for me"):
            self.assertEqual((told.counted(text), told.moves_done(text)), (None, None), text)

    def test_what_is_counted(self):
        self.assertEqual(self.talking.answer("I drank two glasses of water."), "Noted: 2 glasses of water. 2 glasses today.")
        self.assertIn("3 glasses today", self.talking.answer("I had another glass of water."))
        self.assertEqual(self.talking.answer("How much water did I drink today?"), "3 glasses today.")
        self.assertEqual(told.how_much("How much water did I drink to day?"), "Water")
        self.assertIn("Undone", self.undone())
        self.assertIn("5 kilometres today", self.talking.answer("I ran 5 km."))
        self.assertEqual((self.session.asked, len(self.app.records.list("measure"))), ([], 2))

    def test_an_activity_without_a_number(self):
        self.assertEqual(self.talking.answer("I went for a run today."), "Noted: run, today.")
        self.assertIn("5 kilometres today", self.talking.answer("I ran 5 km."))
        self.talking.answer("I walked 3 km.")
        self.assertIn("How far was it?", self.talking.answer("I went for a walk."))
        self.assertEqual(self.session.asked, [])

    def test_her_owners_name(self):
        self.assertIsNone(told.own_name("My name is mud."))
        self.assertIsNone(told.own_name("My name is on the list."))
        self.assertEqual(told.own_name("My name is Kiran Shrestha."), "Kiran Shrestha")
        self.app.memory.add("user", f"{told.MY_NAME}Kiran Shrestha.")
        self.assertEqual(self.talking.answer("What's my name?"), "Your name is Kiran Shrestha.")
        self.assertEqual(self.talking.answer("My name is Kiran Shrestha."), "I know, Kiran.")
        self.assertEqual(self.session.asked, [])

    def test_a_name_is_spelled(self):
        self.app.memory.add("user", f"{told.MY_NAME}Kiran Srestha.")
        self.talking.answer("My name is spelled S-H-R-E-S-T-H-A.")
        self.assertEqual(self.session.asked, ["My name is Kiran Shrestha."])
        self.assertIn("What is the number?", self.talking.answer("Add a contact named Suneeta."))
        self.assertTrue(self.talking.answer("It's spelled S-U-N-I-T-A.").startswith("Sunita."))
        self.talking.ears.said.clear()
        self.talking.ears.said.append("Yes.")
        self.assertEqual(self.talking.answer("The number is 984 123 4567."), "Noted: Sunita's number is 9841234567.")
        self.assertEqual(self.talking.answer("Her name is spelled S-U-N-E-E-T-A."), "Sunita is Suneeta now.")
        self.talking.answer("The number is 980 555 1234.")  # nobody was asked for: not Suneeta's
        self.assertEqual(self.session.asked.pop(), "The number is 980 555 1234.")
        self.talking.ears.said.extend(["No, it's spelled B-I-K-A-S-H.", "Yes."])
        self.assertEqual(self.talking.answer("Bikas's number is 980 111 2233."), "Noted: Bikash's number is 9801112233.")
        self.assertEqual({each["name"] for each in self.app.contacts.list()}, {"Suneeta", "Bikash"})
        self.assertEqual(len(self.session.asked), 1)

    def test_a_chore_comes_back(self):
        self.talking.ears.said.clear()
        self.talking.ears.said.append("Yes.")
        self.assertIn("every day at 08:00: what is due", self.talking.answer("Water the plants every three days."))
        self.assertIn("every month", self.talking.answer("Clean the filter once a month."))  # offered once
        self.assertIn("Nothing is noted", self.talking.answer("When did I last water the plants?"))
        done = self.talking.answer("I watered the plants.")
        next_ = city_today() + timedelta(days=3)
        self.assertEqual(done, f"Noted: water the plants, done today. Next on {next_:%A} {next_.day} {next_:%B}.")
        self.assertIn(f"{next_:%A}", self.talking.answer("When do I have to water them again?"))
        for text in ("When did I last water the plants?", "When was the last time I watered the plants?"):
            self.assertEqual(self.talking.answer(text), "The last time was today.")
        kept = self.app.records.list("routine")
        self.app.db.conn.execute("UPDATE record_log SET on_date = ?", ((city_today() - timedelta(days=5)).isoformat(),))
        self.app.db.conn.commit()
        self.assertIn("It is 2 days late", self.talking.answer("When do I have to water the plants?"))
        self.assertIn("5 days ago", self.talking.answer("When did I last water the plants?"))
        self.assertEqual((len(kept), self.session.asked), (2, []))

    def test_how_long_until_something(self):
        now = datetime(2026, 12, 29, 15, 0)
        for text, what, when, timed in (
            ("How long until my flight on the 9th of January at 6 in the morning?", "flight", datetime(2027, 1, 9, 6), True), ("How long until 6?", "", datetime(2026, 12, 29, 18), True),
            ("How much time is left until 2 pm?", "", datetime(2026, 12, 30, 14), True), ("How many days until my exam on the 9th of January?", "exam", datetime(2027, 1, 9), False),
            ("How long until the 9th of January at 6 pm?", "", datetime(2027, 1, 9, 18), True),
        ):
            with self.subTest(text):
                self.assertEqual(told.until(text, now), (what, when, timed))
        for text in ("How long until my flight on the 9th of January at 6?", "How long until the rice is done?", "How long until my next meeting?", "How long until Dashain?", "How long to boil an egg?"):
            self.assertIsNone(told.until(text, now), text)
        self.assertEqual([told.span(timedelta(minutes=each)) for each in (1, 60, 130, 1440, 15240)], ["1 minute", "1 hour", "2 hours and 10 minutes", "1 day", "10 days and 14 hours"])

    def test_a_reminder_before_what_was_just_asked_about(self):
        day = datetime.now() + timedelta(days=20)
        said = f"the {day.day}{'th' if 10 < day.day < 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(day.day % 10, 'th')} of {day:%B}"
        self.assertRegex(self.talking.answer(f"How long until my flight on {said} at 6 in the morning?"), r"^(19|20) days.* until .* at 06:00\.$")
        self.assertIn(f"at 3 AM: Flight, {day:%A} at 06:00.", self.talking.answer("Remind me three hours before that."))
        self.assertEqual(self.session.asked, [])
        self.talking.answer("Remind me an hour before that.")  # what was asked about is no longer the last thing
        self.assertEqual(len(self.session.asked), 1)

    def test_measures_with_a_number_in_words(self):
        for text, says in (("How many grams are in three ounces?", "3 ounces is 85.05 grams."), ("How many kilometers are in five miles?", "5 miles is 8.047 kilometers."), ("How long is six feet in centimeters?", "6 feet is 182.9 centimeters.")):
            self.assertEqual(self.talking.answer(text), says)
        self.assertEqual(self.session.asked, [])
        self.assertIsNone(told.measures("How many people live in Nepal?"))

    def test_a_sum_that_was_half_heard_is_not_noted(self):
        for text in ("I paid the electricity bill today,<unk>300 rupees.", "I spent<unk>300 rupees on lunch.", "I paid the electricity bill today,<unk>300."):
            self.talking.answer(talk.tidy(text))
        self.assertEqual((len(self.session.asked), self.app.captures.export_expenses()), (3, []))
        self.assertEqual([talk.tidy(each) for each in ("Say it's lower.", "How long? Until 6 pm.", "Sakura<unk>45 plus 3")], ["Say it slower.", "How long until 6 pm.", "Sakura 45 plus 3"])

    def test_several_errands_are_tasks_of_their_own(self):
        self.assertEqual(self.talking.answer("I need to call the plumber, the dentist and my sister."), "On your to do list, 3 things: call the plumber, call the dentist, call my sister.")
        self.assertIn("dentist", self.talking.answer("I called the dentist."))
        self.assertEqual([each["title"] for each in self.app.records.list("task") if not each["closed_at"]], ["Call the plumber", "Call my sister"])
        self.talking.answer("I have to email Ram and Asha.")
        self.talking.answer("Undo that.")
        self.assertEqual(len([each for each in self.app.records.list("task") if not each["closed_at"]]), 2)  # both are taken back
        self.assertEqual(self.session.asked, [])
        for text in ("I need to call the plumber and wait.", "I need to call Ram and Asha tomorrow.", "I need to call the plumber.", "I have to call Ram and tell him about it."):
            self.assertIsNone(told.errands(text), text)

    def test_hours_that_were_worked(self):
        self.assertEqual(self.talking.answer("Write down that the report took three hours."), "Noted: 3 hours for report, today.")
        self.assertEqual(self.talking.answer("I worked an hour on the report."), "Noted: 1 hour for report, today.")
        said = answer_now(self.app, "How many hours did I work this week?").answer
        self.assertIn("Report: 4 h", said)
        self.assertEqual([told.worked(each) for each in ("I spent 300 rupees on lunch", "I worked two hours on Monday and Tuesday", "The report took ages")], [None] * 3)
        self.assertEqual((told.worked("I worked one and a half hours on the garden"), self.session.asked), (("Garden", 90), []))

    def test_a_trip_with_its_days(self):
        today = date(2026, 12, 29)
        for text in ("I'm going to Pokhara from the fifth to the ninth of January.", "I am going to Pokhara from the 5th to the 9th of January", "We're flying to Pokhara from 5 January to 9 January."):
            self.assertEqual(told.trip(text, today), ("Pokhara", date(2027, 1, 5), date(2027, 1, 9)), text)
        self.assertEqual([told.trip(f"I'm going to {each} from the 5th to 9 January.", today)[0] for each in ("Pakara", "Pakhara", "Delhi", "Dhaka")], ["Pokhara", "Pokhara", "Delhi", "Dhaka"])  # as it was heard
        for text in ("I'm going to Pokhara from the ninth to the fifth of January.", "I'm going to bed from ten to six", "I'm going to Pokhara soon."):
            self.assertIsNone(told.trip(text, today), text)

    def test_several_appointments_in_one_sentence(self):
        now = datetime(2026, 12, 29, 15, 0)
        made = said.events("Put the report at nine, the gym at twelve and groceries at five in my calendar tomorrow.", now)
        self.assertEqual([(each["summary"], each["start"]) for each in made], [("Report", "2026-12-30T09:00"), ("Gym", "2026-12-30T12:00"), ("Groceries", "2026-12-30T17:00")])
        made = said.events("I have the dentist at ten and lunch with Asha at one on Friday.", now)
        self.assertEqual([(each["summary"], each["start"]) for each in made], [("Dentist", "2027-01-01T10:00"), ("Lunch with Asha", "2027-01-01T13:00")])
        for text in ("Put milk and rice on my list tomorrow.", "I have a cat at home and a dog at work today.", "I have the dentist at ten on Friday.", "Do I have the dentist at ten and lunch at one on Friday?"):
            self.assertIsNone(said.events(text, now), text)
        self.assertIn("Dentist at 10:00, Lunch with Asha at 13:00.", self.talking.answer("I have the dentist at ten and lunch with Asha at one tomorrow."))
        self.assertEqual(self.talking.answer("Undo that."), "Undone: add calendar event 'Dentist'; add calendar event 'Lunch with Asha'.")
        self.assertEqual((self.app.calendar.list_events(from_date=date.today().isoformat(), to_date=(date.today() + timedelta(days=3)).isoformat()), self.session.asked), ([], []))

    def test_a_name_that_was_not_heard_well_among_several(self):
        self.app.contacts.add("Asha Rai")
        self.assertIn("Lunch with Asha at 13:00.", self.talking.answer("I have the dentist at ten and lunch with a shah at one tomorrow."))
        self.talking.answer("I have the plumber at ten and lunch with a sofa at one tomorrow.")  # nobody she knows: not written down as it was heard
        self.assertEqual(len(self.session.asked), 1)

    def test_the_news_in_other_words(self):
        for text, tool in (("read me the latest news", "nepal.news"), ("what is in the news", "nepal.news"), ("tell me the world news", "nepal.world_news")):
            self.assertEqual(everyday.meant(text, date(2026, 12, 29)).capability, tool, text)

    def test_what_the_most_money_went_to(self):
        self.assertEqual(self.talking.answer("What did I spend the most on this month?"), "No spending is written down for this month.")
        self.assertEqual(self.talking.answer("I paid the electricity bill today, 2300 rupees."), "Noted: 2300 rupees for electricity bill.")
        self.talking.answer("I spent 400 rupees on lunch.")
        self.assertEqual(self.talking.answer("What did I spend the most on this month?"), "Electricity bill: 2,300 rupees this month. Then lunch, 400.")
        self.assertIsNone(told.paid_now("I paid the rent for March and April, 2300 rupees each"))
        self.assertEqual(self.session.asked, [])

    def test_a_medicine_is_noted_with_its_time(self):
        self.assertIn("does not mean that you took none", self.talking.answer("When did I last take a paracetamol?"))
        self.assertRegex(self.talking.answer("I took a paracetamol."), r"^Noted: paracetamol, taken at \d+:\d\d\.$")
        self.assertRegex(self.talking.answer("I took two paracetamol tablets."), r"^Noted: Paracetamol, 2 of them, taken at ")
        self.assertRegex(self.talking.answer("When did I last take paracetamol?"), r"^Today at \d+:\d\d: paracetamol\. That makes 3 today\.$")
        [kept] = self.app.records.list("medicine")
        self.assertEqual((kept["every"], kept["next_due"]), ("", None))  # nobody is told tomorrow to take it again
        self.app.records.add("medicine", "Amlodipine")
        self.assertRegex(self.talking.answer("I took my amlodipine."), "^Noted: Amlodipine, taken at ")
        self.assertIsNotNone(next(each for each in self.app.records.list("medicine") if each["title"] == "Amlodipine")["next_due"])  # this one is daily
        for text in ("I took a photo.", "I took the bus.", "I took two days off."):
            self.assertIsNone(told.took(text, {"amlodipine"}), text)
        self.assertEqual(self.session.asked, [])

    def test_what_is_no_chore(self):
        for text in ("Water the plants every Monday.", "Feed the cat every day.", "Check my mail every ten minutes.", "Remind me to water the plants every three days."):
            self.assertIsNone(told.chore(text), text)
        self.assertEqual(told.chore("I have to change the bed sheets every other week."), ("Change the bed sheets", "2w"))
        self.assertIsNone(told.the_chore("clean them", ["Clean the filter", "Clean the oven"]))
        self.assertIsNone(told.about_chore("When do I have to leave?"))

    def test_a_month_is_a_day_before_it_begins(self):
        for text, day in (("I need to renew my passport by March.", date(2027, 3, 1)), ("I have to pay the tax by the end of March.", date(2027, 3, 31)), ("I need to call Asha by March 5th.", date(2027, 3, 5))):
            self.assertEqual(everyday.task(text, date(2026, 12, 29))[1], day)

    def test_what_is_no_spelling(self):
        self.assertEqual(told.put_right("Suneeta", told.spelled("Her name is spelled as U-N-I-TA.")[1]), "Sunita")  # the S was heard as "as"
        self.assertEqual(told.put_right("Kuran", told.spelled("It's spelled as K-I-R-A-N.")[1]), "Kiran")
        for text in ("How do you spell receive?", "It's written in the book.", "My name is Kiran.", "It is spelled wrong.", "Add milk to my shopping list."):
            self.assertIsNone(told.spelled(text), text)
            self.assertIsNone(told.new_contact(text), text)
        self.assertIsNone(told.put_right("Asha", "Bikram"))
        self.assertFalse(talk.HANGS.search(talk.words("It's spelled S-U-N-I-T-A.")))  # no half sentence
        self.assertTrue(talk.HANGS.search(talk.words("Remind me to buy a")))

    def test_the_gaps_of_a_letter_are_not_read_out(self):
        letter = "[Your Name]\n[Your Address], [City]\n\nDear [Landlord's Name],\n\nThe heating is broken since [date].\n\nYours sincerely,\n[Your Name]"
        self.assertEqual(" ".join(talk.spoken(letter).split()), "Dear landlord, The heating is broken since date. Yours sincerely,")
        self.assertIn("[Your Name]", talk.spoken(letter, whole=True))  # what a yes is about is said as it is

    def undone(self):
        self.talking.ears.said.clear()
        self.talking.ears.said.append("Yes.")
        return self.talking.answer("Undo that.")

    def test_a_list_in_one_go(self):
        self.assertTrue(self.do("todo.board_add", what="flour", more=["eggs", "milk"], name="Shopping").ok)
        self.assertEqual(self.do("todo.board", name="Shopping").output["open"], ["flour", "eggs", "milk"])
        self.assertIn("is not on Shopping", str(self.do("todo.board_done", what="sugar", name="Shopping").error))
        shown = self.app.registry.get("todo.board_add").preview({"what": "tea", "more": ["salt"], "name": "Shopping"}, self.app.executor.context())
        self.assertIn("put tea and salt on Shopping", json.dumps(shown))
        self.assertTrue(self.do("undo.last").ok)
        self.assertFalse(self.do("todo.board", name="Shopping").ok)

    def test_her_own_source_is_not_the_owners(self):
        with tempfile.TemporaryDirectory() as folder:
            own = Path(folder).resolve() / "sakura"
            for path in (own / "src" / "sakura" / "knowledge.py", own / "scripts" / "practice.md", own.parent / "greetings.md"):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("How do you say good morning in Nepali\n")
            with mock.patch.object(knowledge, "__file__", str(own / "src" / "sakura" / "knowledge.py")):
                outside = [Path(each["path"]).name for each in knowledge.gather("How do you say good morning in Nepali?", cwd=own.parent)]
                inside = [Path(each["path"]).name for each in knowledge.gather("How do you say good morning in Nepali?", cwd=own)]
        self.assertEqual(outside, ["greetings.md"])
        self.assertIn("practice.md", inside)


if __name__ == "__main__":
    unittest.main()
