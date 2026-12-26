import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from support import make_app

from sakura.asks import ask_capabilities
from sakura.contacts import city_today
from sakura.instant import answer_now


class AskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "home").mkdir()
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)

    def test_each_example_finds_its_tool_and_is_answered(self):
        for capability in ask_capabilities():
            self.assertEqual(set(capability.risk), {"read"})
            for words, _args in capability.examples:
                with self.subTest(words):
                    found = answer_now(self.app, words)
                    self.assertEqual((found.capability_id, found.status if hasattr(found, "status") else "succeeded"), (capability.id, "succeeded"))

    def test_they_say_what_is_there(self):
        today = city_today()
        self.app.records.add("bill", "Rent", due=(today + timedelta(days=2)).isoformat())
        self.app.records.add("lesson", "Containers", fields={"lesson": "docker needs a volume for data"})
        self.app.goals.add("Learn Japanese")
        note = self.app.records.add("task", "Japanese lesson")
        self.app.records.log(note["id"])
        for words, said in (("what does my week look like", "due: Rent"), ("what did I learn about docker", "Containers"), ("what have I done for my goals", "Japanese lesson"), ("when is vat due", "income tax return for")):
            with self.subTest(words):
                self.assertIn(said, repr(answer_now(self.app, words)))

    def test_neighbours_keep_their_questions(self):
        for words, name in (("when is Dashain", "nepal.calendar"), ("what is due", "records.due"), ("how are my goals going", "goals.list")):
            with self.subTest(words):
                found = answer_now(self.app, words)
                self.assertEqual(found and found.capability_id, name)


if __name__ == "__main__":
    unittest.main()
