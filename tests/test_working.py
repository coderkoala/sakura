"""The clock for work by voice, and two small things in one sentence."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from sakura import said, talk, working
from sakura.focus import State
from support import make_app
from test_talk import Mouth, Session


class Spoken(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = make_app(Path(folder.name).resolve())
        self.addCleanup(self.app.close)
        quiet = mock.patch.dict("os.environ", {"DISPLAY": "", "WAYLAND_DISPLAY": ""})
        quiet.start()
        self.addCleanup(quiet.stop)
        self.session = Session()
        self.talking = talk.Talk(self.app, Mouth(None), aloud=True, tell=lambda who, text: None, decide=lambda payload: self.fail("no screen"), session=self.session)
        self.talking._offered = True

    def back(self, minutes):
        """As if the clock had started that long ago."""
        timer = State(self.app.db).get("timer")
        State(self.app.db).set("timer", {**timer, "started_at": (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()})

    def reminders(self):
        return [each["payload"]["message"] for each in self.app.jobs.list("scheduled", limit=50) if each["kind"] == "reminder"]


class WorkingTests(Spoken):
    def test_what_is_said(self):
        for text, wanted in (
            ("Start a 25 minute focus session.", ("focus.start", {"minutes": 25})), ("Start a focus session", ("focus.start", {})), ("Start a pomodoro.", ("focus.start", {"minutes": 25})),
            ("I'm starting to work on the report", ("focus.start", {"what": "Report"})), ("Start working on the tax return for an hour", ("focus.start", {"what": "Tax return", "minutes": 60})),
            ("Let me focus for half an hour", ("focus.start", {"minutes": 30})), ("I'm done working.", ("focus.stop", {})), ("End the focus session", ("focus.stop", {})),
            ("Start Firefox", None), ("Start the working copy", None), ("Stop the music", None), ("I'm working on it", None), ("Focus the browser window", None),
        ):
            self.assertEqual(working.meant(talk.words(said.in_figures(text))), wanted, text)

    def test_a_session(self):
        self.assertIn("25 minutes for your focus session", self.talking.answer("Start a 25 minute focus session."))
        self.back(10)
        self.assertEqual(self.talking.answer("How long is left?"), "15 minutes left for your focus session.")
        self.assertIn("already runs", self.talking.answer("Start working on the report."))
        self.assertEqual(self.talking.answer("I'm done working."), "Noted: 10 minutes on your focus session.")
        self.assertEqual((State(self.app.db).get("timer"), self.reminders(), self.session.asked), (None, [], []))

    def test_work_without_an_end_and_taken_back(self):
        self.assertIn("clock runs for report", self.talking.answer("I'm starting to work on the report."))
        self.back(75)
        self.assertEqual(self.talking.answer("How long have I been working?"), "1 hour and 15 minutes on report.")
        self.talking.answer("I'm done working.")
        self.assertIn("cannot be taken back", self.talking.answer("Undo that."), "half of it would come back")
        self.talking.answer("Start a pomodoro.")
        self.assertIn("nothing is noted", self.talking.answer("Undo that."))
        self.assertEqual(self.session.asked, [])


class NamesTests(Spoken):
    def test_the_ears_know_the_contacts(self):
        self.app.contacts.add("Asha Rai", emails=["asha@example.org"])
        self.talking.answer("Set a timer for ten minutes.")
        self.assertEqual(self.talking.ears.expected, ["Asha", "Rai"])

    def test_only_what_the_recogniser_can_use(self):
        self.assertEqual(talk.names_to_expect(["asha rai", "Asha Thapa", "Jean-Luc O'Brien", "आशा", "Bo Li", "Mum", "Dr. Will Shrestha 2"]), ["Asha", "Rai", "Thapa", "Jean-Luc", "O'Brien", "Shrestha"])
        self.assertEqual(len(talk.names_to_expect([f"Na{chr(97 + n // 26)}{chr(97 + n % 26)}" for n in range(500)])), 200)


class NextHourTests(unittest.TestCase):
    def test_the_next_six_o_clock(self):
        for text, hour, wanted in (
            ("Remind me to buy milk at six", 10, "Remind me to buy milk at 6:00 pm"), ("Remind me at 6 to buy milk", 10, "Remind me at 6:00 pm to buy milk"),
            ("Remind me to call Ram at eleven", 9, "Remind me to call Ram at 11:00 am"), ("Remind me to eat at one thirty", 9, "Remind me to eat at 1:30 pm"),
            ("Remind me to go at 4:45", 12, "Remind me to go at 4:45 pm"), ("Remind me to eat at twelve", 9, "Remind me to eat at 12:00 pm"),
            ("Remind me to buy milk at six", 20, None), ("Remind me to buy milk at six", 3, "Remind me to buy milk at 6:00 pm"), ("Remind me at six tomorrow to run", 10, None),
            ("Remind me every day at six to run", 10, None), ("Remind me at six on Friday to run", 10, None), ("Remind me to run at six in the morning", 10, None), ("Remind me at 6 pm to run", 10, None),
            ("Remind me to look at one of the files", 10, None), ("Remind me at 18:30 to run", 10, None), ("Remind me at six to be there at seven", 10, None),
        ):
            self.assertEqual(said.next_hour(text, datetime(2026, 12, 29, hour, 5)), wanted or text, (text, hour))


class TwoThingsTests(Spoken):
    def test_how_a_sentence_is_taken_apart(self):
        for text, wanted in (
            ("Add milk to my shopping list and remind me to buy it at 6.", [("Add milk to my shopping list", "remind me to buy milk at 6")]),
            ("Remind me to call mum at 6 and add milk to my shopping list", [("Remind me to call mum at 6", "add milk to my shopping list")]),
            ("Remind me at 6 to lock the door and turn off the radio", []), ("Remind me to clean the kitchen and mute the sound", []), ("Buy milk and eggs", []), ("Mute the sound and lock it", []),
        ):
            self.assertEqual(said.two_things(text), wanted, text)

    def test_both_are_done_and_go_back_together(self):
        answer = self.talking.answer("Add milk and eggs to my shopping list and remind me to buy them at 11:59 pm.")
        self.assertIn("on your Shopping list", answer)
        self.assertEqual(len(self.reminders()), 1)
        self.assertRegex(self.reminders()[0], "(?i)buy milk and eggs")
        self.assertIn("Undone", self.talking.answer("Undo that."))
        self.assertEqual((self.reminders(), self.session.asked), ([], []))

    def test_what_is_not_known_goes_to_the_model_whole(self):
        for text in ("Add milk to my shopping list and set the table.", "Set a timer for ten minutes and turn off the oven."):
            self.talking.answer(text)
            self.assertEqual(self.session.asked.pop(), text)
        self.assertEqual(self.reminders(), [])

    def test_a_no_to_nothing(self):
        for last, asked in (("Your list is empty.", []), ("It was not saved. Want me to save it now?", []), ("Is it the red one or the blue one?", ["No."])):
            with mock.patch.object(self.talking, "_last_said", return_value=last):
                self.talking.answer("No.")
            self.assertEqual(self.session.asked, asked, last)


if __name__ == "__main__":
    unittest.main()
