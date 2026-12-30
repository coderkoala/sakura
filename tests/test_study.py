"""Cards for learning: drafts must rest on the text, what is due comes back at the right time, and other programs can read them."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import study, study_cli
from sakura.db import Database
from sakura.records import RecordError, RecordStore, also_due

TEXT = "Glycolysis takes place in the cytosol and needs no oxygen. The citric acid cycle runs in the matrix of the mitochondria."
DRAFT = """Q: Where does glycolysis take place?
A: In the cytosol.
QUOTE: Glycolysis takes place in the cytosol

**Q:** Where does the citric acid cycle run?
**A:** In the matrix.
**QUOTE:** "The citric acid cycle runs in the matrix of the mitochondria."

Q: Who found it?
A: Hans Krebs.
QUOTE: It was found by Hans Krebs in 1937."""
TODAY = date(2027, 1, 10)


class StudyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        db = Database(self.folder / "s.db")
        self.addCleanup(db.conn.close)
        self.store = RecordStore(db)
        self.app = SimpleNamespace(records=self.store)

    def fill(self, number=3, deck="biology"):
        return [study.add(self.store, f"Question {each}?", f"Answer {each}", deck) for each in range(number)]

    def cli(self, *words, said=(), **more):
        args = SimpleNamespace(**{"what": words[0] if words else None, "rest": list(words[1:]), "deck": "", "number": 0, "yes": False, "json": False, **more})
        with mock.patch("builtins.input", side_effect=[*said, EOFError]), redirect_stdout(io.StringIO()) as out, redirect_stderr(out):
            return study_cli._cmd_study(self.app, args), out.getvalue()

    def test_a_card_needs_a_passage_of_the_text(self):
        made, dropped = study.drafted(DRAFT, TEXT)
        self.assertEqual([(each["question"], each["answer"]) for each in made], [("Where does glycolysis take place?", "In the cytosol."), ("Where does the citric acid cycle run?", "In the matrix.")])
        self.assertEqual(dropped, 1)
        self.assertEqual(study.drafted("I cannot do that.", TEXT), ([], 0))

    def test_drafts_are_only_kept_after_a_yes(self):
        (self.folder / "cell.txt").write_text(TEXT)
        with mock.patch.object(study, "think", return_value=DRAFT), mock.patch.object(study, "room", return_value=3000):
            code, said = self.cli("make", str(self.folder / "cell.txt"), said=["n"])
            self.assertEqual((code, study.cards(self.store)), (0, []))
            self.assertIn("dropped 1", said)
            self.cli("make", str(self.folder / "cell.txt"), said=["1"])
            [card] = study.cards(self.store)
            self.assertEqual((card["title"], card["fields"]["deck"], card["fields"]["source"]), ("Where does the citric acid cycle run?", "cell", "cell.txt"))
            code, said = self.cli("make", str(self.folder / "cell.txt"), said=["n"])
            self.assertNotIn("citric", said, "a question that is there already is not drafted again")

    def test_what_is_known_comes_back_later(self):
        first, second, _third = self.fill()
        self.assertEqual(len(study.due(self.store)), 3)
        study.answered(self.store, first, True)
        study.answered(self.store, second, False)
        now = date.today()
        self.assertEqual([len(study.due(self.store, "", now + timedelta(days=each))) for each in (0, 1, 3)], [1, 2, 3])
        self.assertEqual(study.decks(self.store)[0] | {"safe": 0}, {"deck": "biology", "cards": 3, "due": 1, "new": 1, "safe": 0})

    def test_a_round(self):
        self.fill(2)
        code, said = self.cli("biology", said=["", "n", "", "y", "", "y"])
        self.assertEqual(code, 0)
        self.assertIn("Once more, the 1", said)
        self.assertIn("1 of 2 known", said)
        logs = sorted(each["log"][0]["value"] for each in study.cards(self.store))
        self.assertEqual((logs, [len(each["log"]) for each in study.cards(self.store)]), ([0.0, 1.0], [1, 1]), "the second try of a day is practice")
        self.assertIn("Nothing is due", self.cli()[1])

    def test_stopping_keeps_what_was_answered(self):
        self.fill(3)
        self.assertIn("1 of 1 known", self.cli(said=["", "y", "q"])[1])
        self.assertEqual(len(study.due(self.store)), 2)

    def test_the_brief_has_one_line_for_all(self):
        self.fill(3)
        self.store.add("fact", "Capital of Bhutan", fields={"answer": "Thimphu"})
        soon = date.today() + timedelta(days=1)
        self.assertEqual([each["title"] for each in self.store.coming(soon)], ["Capital of Bhutan"], "a fact of its own is named as before")
        self.assertEqual(also_due(self.app, soon, None), ["3 cards to learn: sakura study"])

    def test_up_to_an_exam(self):
        self.fill(20)
        found = study.plan(self.store, "Biology", TODAY + timedelta(days=14), TODAY)
        self.assertEqual((found["new"], found["new_a_day"], found["last_new"]), (20, 2, "2027-01-19"))
        self.assertEqual(study.plan(self.store, "biology", TODAY + timedelta(days=1), TODAY)["new_a_day"], 20)
        for deck, when in (("biology", TODAY), ("history", TODAY + timedelta(days=5))):
            with self.assertRaises(RecordError):
                study.plan(self.store, deck, when, TODAY)

    def test_anki_and_back(self):
        found = study.take_in(self.store, "#separator:tab\nHaus\thouse\nBaum\t<b>tree</b>&nbsp;\nHaus\tagain\nalone\n", "german", "de.txt")
        self.assertEqual(found, {"kept": 2, "skipped": 1})
        self.assertIn("Baum\ttree\tgerman\n", study.given_out(self.store))
        self.assertEqual(list(study.rows_in('a,"b, c"\n')), [("a", "b, c")])
        path = self.folder / "out.txt"
        self.assertEqual(self.cli("export", str(path))[0], 0)
        self.assertEqual(self.cli("export", str(path))[0], 1, "a file that is there stays")

    def test_the_answers_are_not_said_when_only_the_number_is_asked(self):
        self.fill(1)
        found = study.card_look(self.store, "", date.today())
        self.assertEqual(found["next"][0]["answer"], "Answer 0")
        self.assertNotIn("Answer 0", "\n".join(study.card_lines(found)))
        self.assertEqual(json.loads(self.cli("decks", json=True)[1])[0]["cards"], 1)
        self.assertIn("no deck", self.cli("nope")[1])


if __name__ == "__main__":
    unittest.main()
