"""What is looked up and shown every day at a time: set up by a sentence, shown by a rule, and stopped again."""

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from sakura import each_day, said, talk
from sakura.rules import tick
from support import make_app
from test_rules import MINUTE, NOW
from test_talk import Mouth, Session


class EachDayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = make_app(Path(folder.name).resolve())
        self.addCleanup(self.app.close)
        quiet = mock.patch.dict("os.environ", {"DISPLAY": "", "WAYLAND_DISPLAY": ""})
        quiet.start()
        self.addCleanup(quiet.stop)

    def do(self, name, **args):
        return self.app.executor.execute(name, args, actor="user", source="deterministic", ctx=self.app.executor.context())

    def told(self):
        return [row["body"] for row in self.app.db.conn.execute("SELECT body FROM notifications ORDER BY id")]

    def test_what_is_said(self):
        for text, wants, at, days in (
            ("Every morning at eight tell me the weather and my appointments.", ["the weather", "my appointments"], "08:00", "day"),
            ("Tell me the news every evening at 7 pm", ["the news"], "19:00", "day"),
            ("Every Friday at 5 pm show me my tasks, please", ["my tasks"], "17:00", "friday"),
            ("Every Monday and Thursday at 6 pm read me my shopping list", ["my shopping list"], "18:00", "mon thu"),
        ):
            self.assertEqual(said.each_day(text), {"wants": wants, "at": at, "days": days}, text)
            self.assertTrue(all(each_day.known(each) for each in wants))
        for text in ("Every day at nine tell me the news", "Every hour tell me the news", "Tell me the weather", "Tell me about every king of Nepal", "Remind me every morning at eight to take my pills"):
            self.assertIsNone(said.each_day(text), text)
        self.assertIsNone(each_day.known("a joke"))

    def test_it_is_shown_at_its_time(self):
        self.app.records.add("task", "Call the plumber")
        done = self.do("time.every", wants=["my tasks"], at="13:00", days="day")
        self.assertEqual(done.status, "succeeded", done.error)
        for later in (0, 59, 60, 61):
            tick(self.app, NOW + later * MINUTE)
        self.assertEqual(len(self.told()), 1)
        self.assertIn("Call the plumber", self.told()[0])
        self.assertTrue(self.do("time.not_every", what="tasks").ok)
        tick(self.app, NOW + timedelta(days=1, hours=6))
        self.assertEqual(len(self.told()), 1)

    def test_a_sentence_stays_a_sentence(self):
        tool = self.app.registry.get("todo.next")
        self.do("time.every", wants=["tasks"], at="13:00", days="day")
        object.__setattr__(tool, "answer_fn", lambda ctx, args, output: "Nothing to do.")
        for later in (0, 60):
            tick(self.app, NOW + later * MINUTE)
        self.assertEqual(self.told(), ["Nothing to do."])

    def test_other_rules_stay_as_they_are(self):
        path = self.app.paths.rules_path
        path.parent.mkdir(parents=True, exist_ok=True)
        own = '# mine\n[rules.pill]\nwhen = "time"\nat = "13:00"\nsay = "Take it"\n'
        path.write_text(own)
        self.do("time.every", wants=["my tasks", "what is due"], at="08:00", days="weekday")
        self.assertIn("your tasks every weekday at 08:00", self.do("time.not_every", what="weather").error)
        self.assertTrue(self.do("time.not_every", what="tasks").ok)
        self.assertIn("records.due", path.read_text())
        self.assertTrue(self.do("time.not_every").ok)
        self.assertEqual(path.read_text().strip(), own.strip())
        self.assertIn("nothing is shown", self.do("time.not_every").error)
        self.assertTrue(self.do("undo.last").ok)
        self.assertIn("records.due", path.read_text())

    def test_only_what_can_be_looked_up(self):
        for wants in (["a joke"], ["my tasks", "lock the screen"], ["run rm -rf"]):
            self.assertFalse(self.do("time.every", wants=wants, at="08:00", days="day").ok)
        self.assertFalse(self.app.paths.rules_path.exists())

    def test_spoken(self):
        session, mouth = Session(), Mouth(None)
        talking = talk.Talk(self.app, mouth, aloud=True, tell=lambda who, text: None, decide=lambda payload: self.fail("no screen"), session=session)
        talking._offered = True
        answer = talking.answer("Every morning at eight tell me the weather and my appointments.")
        self.assertIn("every day at 08:00: the weather and your day", answer)
        self.assertIn("turn on the weather feed", answer)
        self.assertIn("Undone", talking.answer("Undo that."))
        self.assertFalse(load(self.app))
        talking.answer("Every evening tell me my tasks.")
        self.assertIn("no longer", talking.answer("Stop telling me my tasks every evening."))
        self.assertEqual((load(self.app), session.asked), ({}, []))
        self.assertEqual(talk.spoken("The user's Wi-Fi password is on the fridge."), "Your Wi-Fi password is on the fridge.")


def load(app):
    from sakura.rules import load_rules
    return load_rules(app.paths.rules_path).rules


if __name__ == "__main__":
    unittest.main()
