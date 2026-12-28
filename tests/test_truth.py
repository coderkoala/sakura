"""What was done is taken from the log, not from what a model says."""

import tempfile
import unittest
from pathlib import Path

from sakura import truth
from support import make_app


class TruthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        self.since = truth.newest(self.app)

    def note(self, request, answer, steps=()):
        return truth.correction(self.app, self.since, request, answer, list(steps))

    def test_a_refused_plan_is_not_done(self):
        self.app.executor.execute("plan.run", {"steps": ["reminder.set nonsense"]}, actor="model", source="model")
        self.assertEqual(self.note("Add milk and remind me.", "Milk went onto the Shopping list."), truth.NOTHING)
        self.assertEqual(self.note("Add milk and remind me.", "That failed. Nothing was added."), "")

    def test_said_without_doing(self):
        for answer in ("I've added milk to your list.", "Done. Milk is on your shopping list.", "Booked for Friday.", "It's set for nine."):
            self.assertEqual(self.note("Add milk to my list", answer), truth.NOTHING, answer)
        for request, answer in (("What did I ask you?", "You asked for a reminder. It's set for nine."), ("Tell me a joke", "Two men walk into a bar."), ("Translate good morning", "Subha prabhat."), ("Add milk", "Which list do you mean?")):
            self.assertEqual(self.note(request, answer), "", request)

    def test_a_question_that_only_wants_to_know(self):
        steps = [{"capability_id": "calendar.list", "status": "wrong_day"}]
        self.assertEqual(self.note("What do I have on Saturday?", "On Saturday you have lunch with Mira.", steps), "")
        self.assertEqual(self.note("Put lunch on Saturday", "On Saturday you have lunch with Mira.", steps), truth.NOTHING)
        self.assertEqual(self.note("Do I have lunch on Saturday?", "Lunch is moved to Saturday.", steps), truth.NOTHING)

    def test_a_nepali_question(self):
        self.assertEqual(self.note("भोलि के छ?", "The haircut was moved to Friday. It is on the calendar."), "")
        self.assertEqual(self.note("भोलि औषधि खान सम्झाऊ", "I've set the reminder."), truth.NOTHING)

    def test_what_was_done_stays_as_it_is(self):
        self.assertTrue(self.app.executor.execute("money.spent", {"amount": "90", "what": "a bus"}, actor="user", source="deterministic").ok)
        self.app.executor.execute("plan.run", {"steps": ["reminder.set nonsense"]}, actor="model", source="model")
        self.assertEqual(self.note("Note 90 for a bus", "I've noted it."), "")

    def test_a_text_that_was_asked_for_claims_nothing(self):
        poem = "Rain on the roof, a letter I never send. It is written in clouds, and the summer is gone."
        self.assertEqual(self.note("Write me a poem about the monsoon.", poem), "")
        self.assertEqual(self.note("Give me a checklist for moving house.", "The boxes are moved first. Done."), "")
        self.assertEqual(self.note("Write me a poem.", "I've saved it as a file."), truth.NOTHING)
        self.assertEqual(self.note("Write me a poem and save it.", "It is saved."), truth.NOTHING)
        self.assertEqual(self.note("Put milk on my shopping list.", "Milk is on your shopping list."), truth.NOTHING)

    def test_a_question_back_claims_nothing(self):
        self.app.executor.execute("calendar.move", {"what": "dentist", "time": "11:00"}, actor="model", source="model")
        self.assertEqual(self.note("Move the dentist to eleven", "There are two. Which one do you mean?"), "")
        self.assertEqual(self.note("Move the dentist to eleven", "The dentist is moved to eleven."), truth.NOTHING)
        self.assertEqual(self.note("Move the dentist to eleven", "I've moved the dentist to eleven."), truth.NOTHING)

    def test_a_denial_claims_nothing(self):
        """ "No printer is set up" was taken for "it is set up", and the reason was cut out of the answer."""
        for answer in ("No printer is set up on this computer. Add one in the settings.", "The meeting isn't moved.", "Your alarm was never set."):
            self.assertFalse(truth.claims_it(answer), answer)
            self.assertEqual(truth.without_claims(answer), answer)
        for answer in ("No problem, I've added milk.", "I've added milk, not bread.", "Done."):
            self.assertTrue(truth.claims_it(answer), answer)

    def test_looking_is_not_doing(self):
        self.app.executor.execute("time.now", {}, actor="model", source="model")
        self.assertEqual(self.note("Set an alarm", "I've set the alarm."), truth.NOTHING)

    def test_nothing_was_changed_and_it_is_gone_are_not_both_said(self):
        self.assertEqual(truth.without_claims("The reminder's gone. The calendar still has two entries on Thursday. Is the other one cancelled too?"), "The calendar still has two entries on Thursday. Is the other one cancelled too?")
        self.assertEqual(truth.without_claims("I've set the alarm."), "")


if __name__ == "__main__":
    unittest.main()
