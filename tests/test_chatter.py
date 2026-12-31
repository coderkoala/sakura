"""Words of every day choose no tool by themselves, and still count beside others."""

import tempfile
import unittest
from pathlib import Path

from support import make_app


class ChatterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = make_app(Path(folder.name))
        self.addCleanup(app.close)
        self.offer = app.planner.shelf.offer

    def test_talk_brings_no_tool(self):
        for text in ("my dog is called Momo", "what makes a good friend?", "how old is the universe?", "how does a fridge work?", "why is the sky blue?", "tell me something nice", "I think I will go for a walk"):
            self.assertEqual(self.offer(text), "", text)

    def test_what_is_meant_is_still_found(self):
        for text, tool in (("where did I put my passport?", "lookup.find"), ("can I get it back?", "undo.last"), ("what do I know about Asha?", "history.about"), ("show me my old files", "tidy.old"), ("good morning", "routine.morning")):
            self.assertIn(tool, self.offer(text), text)


if __name__ == "__main__":
    unittest.main()
