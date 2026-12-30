"""Study plans that forgive a missed day, a quiz that counts, and explaining a subject back."""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from library_case import LibraryCase
from sakura import exams as e, study, study_cli
from sakura.contacts import city_today
from sakura.records import RecordError

TODAY = date(2027, 1, 1)
TEXT = "Acids give away protons in water. Bases take protons up. The pH of pure water is 7 at room temperature."
SAID = """POINT: Acids give protons
SAID: yes
QUOTE: Acids give away protons in water

**POINT:** pH of water
**SAID:** wrong
**QUOTE:** "The pH of pure water is 7 at room temperature."

POINT: Lewis acids
SAID: no
QUOTE: Lewis acids take up electron pairs"""


class ExamTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.store = self.app.records

    def exam(self, steps, due, today=TODAY):
        return self.store.add("exam", "Chemistry", fields={"steps": steps, "minutes": 40}, due=due, today=today)

    def test_topics_are_spread_and_the_end_is_kept_free(self):
        for topics, days in ((3, 20), (10, 5), (1, 1), (7, 7), (30, 3)):
            exam = TODAY + timedelta(days=days)
            plan = e.spread(list(range(topics)), TODAY, exam)
            self.assertEqual((len(plan), plan[0]["from"]), (topics, TODAY.isoformat()))
            self.assertLess(plan[-1]["until"], exam.isoformat())
            self.assertEqual(plan, sorted(plan, key=lambda each: each["from"]))

    def test_an_exam_whose_topics_are_not_known_yet(self):
        today = city_today()
        kept = self.store.add("exam", "Biology", due=(today + timedelta(days=14)).isoformat())
        found = e.exams(self.store, today)
        self.assertEqual((found[0]["topics"], found[0]["today"], found[0]["plan"]), (0, [], []))
        said = "\n".join(e.exam_lines({"exams": found}))
        self.assertIn("go over your notes and cards", said)
        self.assertIn("Tell me its topics", said)
        with self.assertRaisesRegex(RecordError, "no topics yet"):
            self.store.log(kept["id"], value="1")
        self.store.edit(kept["id"], fields={"steps": ["Cells", "Genes"]})
        self.assertEqual(e.exams(self.store, today)[0]["today"], ["Cells"])

    def test_a_missed_day_and_a_done_one(self):
        made = self.exam(["acids", "salts", "metals", "gases"], "2027-01-06")
        first = e.exams(self.store, TODAY)[0]
        self.assertEqual((first["today"], first["days"]), (["acids"], 5))
        self.assertEqual(e.exams(self.store, TODAY + timedelta(days=2))[0]["today"], ["acids", "salts"], "nothing done for two days")
        self.store.log(made["id"], note="acids", today=TODAY)
        after = e.exams(self.store, TODAY)[0]
        self.assertEqual((after["today"], after["done"], after["plan"][0]["topic"]), ([], 1, "salts"))
        self.assertEqual(after["plan"][0]["from"], "2027-01-02")
        self.assertIn("done for today", e.for_today(after))
        self.assertEqual(e.exams(self.store, TODAY + timedelta(days=1))[0]["today"], ["salts"])
        for each in ("salts", "metals", "gases"):
            self.store.log(made["id"], note=each, today=TODAY)
        self.assertIn("over it again", e.for_today(e.exams(self.store, TODAY)[0]))
        self.assertIn("Good luck", e.for_today(e.exams(self.store, date(2027, 1, 6))[0]))
        self.assertEqual(e.exams(self.store, date(2027, 1, 7)), [])
        with self.assertRaises(RecordError):
            e.exams(self.store, TODAY, "biology")

    def test_ticking_one_off_tells_the_new_days(self):
        self.exam(["acids", "salts"], (city_today() + timedelta(days=9)).isoformat(), city_today())
        run = lambda **more: self.app.executor.execute("records.log", {"what": "Chemistry", "note": "acids"}, actor="user", source="cli", ctx=self.app.executor.context(), **more)
        done = run(approval_id=run().approval_id)
        self.assertEqual((done.status, done.output["plan"][0]["topic"], done.output["plan"][0]["from"]), ("succeeded", "salts", (city_today() + timedelta(days=1)).isoformat()))

    def test_a_quiz_counts_once_a_day(self):
        one, two = (study.add(self.store, question, "x", "chem") for question in ("What is pH?", "What is a base?"))
        asked = self.app.executor.execute("review.answered", {"knew": [str(one["id"])], "missed": ["what is a base"]}, actor="model", source="model", ctx=self.app.executor.context())
        self.assertEqual((asked.status, self.store.log_of(one["id"])), ("approval_required", []))
        kept = {each["question"]: each for each in e.keep(self.store, [str(one["id"])], ["what is a base"], city_today())}
        self.assertEqual(kept["What is pH?"]["again"], (city_today() + timedelta(days=3)).isoformat())
        self.assertEqual(kept["What is a base?"]["again"], (city_today() + timedelta(days=1)).isoformat())
        for knew, missed in (([str(one["id"])], []), ([], ["9999"]), ([], []), ([str(two["id"])], [str(two["id"])])):
            with self.assertRaises(RecordError):
                e.keep(self.store, knew, missed, city_today())
        self.assertEqual(len(self.store.log_of(one["id"])), 1)

    def test_only_a_record_of_a_card_can_be_answered(self):
        other = self.store.add("item", "Bicycle")
        with self.assertRaises(RecordError):
            e.keep(self.store, [str(other["id"])], [], city_today())


class ExplainTests(unittest.TestCase):
    def test_a_point_needs_a_passage(self):
        self.assertEqual([(each["point"], each["said"]) for each in e.compared(SAID, TEXT)], [("Acids give protons", "yes"), ("pH of water", "wrong")])
        self.assertEqual(e.compared("I cannot do that.", TEXT), [])

    def test_the_command(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = Path(folder, "acids.txt")
            notes.write_text(TEXT)
            args = SimpleNamespace(what="explain", rest=[str(notes)], deck="", number=0, yes=False, json=False)
            for said, code, shown in ((["Acids give away their protons when they are in water, bases take them", ""], 0, "Your notes say this differently"), (["no idea", ""], 1, "a few sentences")):
                with mock.patch("builtins.input", side_effect=said), mock.patch.object(e, "think", return_value=SAID), mock.patch.object(e, "room", return_value=3000), redirect_stdout(io.StringIO()) as out, redirect_stderr(out):
                    self.assertEqual(study_cli._cmd_study(SimpleNamespace(records=None), args), code)
                self.assertIn(shown, out.getvalue())


if __name__ == "__main__":
    unittest.main()
