"""Long pasted texts, before any model is asked: none of them may hang or crash her own code."""

import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

from sakura import said
from sakura.instant import answer_now
from sakura.piped import NO_QUESTION, counts, pasted
from sakura.plans import route_remote
from support import make_app

SIGNS = 6000
PASTES = {
    "a log": "Why does this fail?\n" + "2026-12-31 10:00:01 error db: connection refused (127.0.0.1:5432)\n" * (SIGNS // 70),
    "code": "What does this do?\n" + "def total(prices, discount=0):\n    return sum(prices) - discount\n\n" * (SIGNS // 70),
    "spaces": "What is this" + " " * SIGNS + "x",
    "empty lines": "What is this" + "\n" * SIGNS + "x",
    "dots": "What is this " + "." * SIGNS,
    "one long number": "What is " + "1" * SIGNS,
    "the same words": "I have a " * (SIGNS // 9),
    "names": "Mina Rai " * (SIGNS // 9),
}


class PasteTests(unittest.TestCase):
    def test_none_of_them_takes_long(self):
        with tempfile.TemporaryDirectory() as made:
            app = make_app(Path(made).resolve())
            self.addCleanup(app.close)
            answer_now(app, "hello")  # the examples are taken apart once
            for name, text in PASTES.items():
                began = time.process_time()
                answer_now(app, text)
                route_remote(text, app.registry, app.remote)
                for hint in (said.date_meant, said.the_day_meant):
                    hint(text, date(2026, 12, 31))
                for hint in (said.parts_meant, said.letter_meant, said.quiz_meant, said.led_meant, said.spoke_meant, said.tests_meant, said.pronoun_unsaid):
                    hint(text)
                self.assertLess(time.process_time() - began, 1.5, name)

    def test_a_long_log_is_shortened_around_its_trouble(self):
        lines = [f"10:{at // 60:02}:{at % 60:02} info GET /item/{at} 200" for at in range(2600)]
        lines[1700] = "10:28:20 error db: No space left on device"
        log = "\n".join(lines)
        for text, asked in ((f"Why did it fail? Here is the log:\n{log}", "Why did it fail? Here is the log:"), (f"{log}\nWhy did it fail?", "Why did it fail?"), (f"My shop is down.\nWhat is wrong?\n\n{log}", "My shop is down. What is wrong?"), (log, NO_QUESTION)):
            question, there = pasted(text, 13_000)
            self.assertEqual(question, asked)
            shown, count = there.shown(8000)
            self.assertIn("No space left on device", shown)
            self.assertLess(count, 2600)
        self.assertIn("pasted", counts({"lines": 2600, "shown": 40, "pasted": 1}))

    def test_what_fits_stays_a_question(self):
        self.assertIsNone(pasted("Why does this fail?\n" + "error\n" * 200, 13_000))
        question, there = pasted("Sum this up: " + "She is coming on Friday. " * 4000, 13_000)
        self.assertEqual((question, there.count), ("Sum this up:", 1))
