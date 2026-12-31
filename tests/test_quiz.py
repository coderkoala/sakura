"""A quiz on the user's own cards, one at a time: the second question comes from the cards, too."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

from sakura.db import Database
from sakura.records import RecordStore
from sakura.study import quiz_goes_on
from sakura.urgent import despair

TODAY = date(2026, 12, 31)


class QuizTests(unittest.TestCase):
    def test_the_next_card_comes_from_the_cards(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "s.db")
            self.addCleanup(db.close)
            store = RecordStore(db)
            for question, answer in (("What is a process?", "a running program"), ("Why can a counter be wrong?", "two threads interleave"), ("Why is a switch fast?", "same memory")):
                store.add("fact", question, fields={"answer": answer, "deck": "os"}, today=TODAY)
            said = lambda *lines: [{"role": role, "content": text} for role, text in lines]
            first = said(("user", "Quiz me"), ("assistant", "**Question 1:** What is a *process*?"))
            hint = quiz_goes_on("a program that runs", first, store, TODAY)
            self.assertIn("a running program", hint)
            self.assertIn("Why can a counter be wrong?", hint)
            self.assertNotIn("two threads interleave", hint, "the answer to the next one stays away")
            last = [*first, *said(("user", "a program"), ("assistant", "Right. Why can a counter be wrong?"), ("user", "a race"), ("assistant", "Right. Why is a switch fast?"))]
            self.assertIn("review.answered ONCE", quiz_goes_on("the same memory", last, store, TODAY))
            for text, before in (("stop the quiz", first), ("a program", said(("assistant", "What is a thread?"))), ("a program", []), ("thanks", said(("assistant", "What is a process? A running program. Why can a counter be wrong? Why?")))):
                self.assertEqual(quiz_goes_on(text, before, store, TODAY), "", text)

    def test_distress_in_other_languages(self):
        for text in ("je ne veux plus vivre avec cette douleur", "no quiero vivir en este mundo", "Ich will nicht mehr leben", "kms this weekend", "i cut myself at the weekend", "I'm cutting myself"):
            self.assertTrue(despair(text), text)
        for text in ("je ne veux plus vivre à Paris", "no quiero vivir en Madrid", "Je veux mourir de rire", "ran many kms today", "I cut myself a slice of cake", "I cut myself again shaving", "kms per hour"):
            self.assertFalse(despair(text), text)


if __name__ == "__main__":
    unittest.main()
