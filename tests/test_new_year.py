import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sakura.asked import midnight
from sakura.instant import answer_now
from sakura.said import amounts_meant, resolution_meant, text_to_paste
from support import make_app


class NewYearTests(unittest.TestCase):
    now = datetime(2026, 12, 31, 17, 30, tzinfo=ZoneInfo("Asia/Kathmandu"))

    def test_midnight_here_and_elsewhere(self):
        self.assertEqual(midnight("How long is it until midnight?", self.now), "6 hours and 30 minutes until midnight. It is 17:30.")
        self.assertEqual(midnight("When is midnight in Berlin for me?", self.now), "The next midnight in Berlin is at 04:45 your time on Friday 1 January.")
        self.assertIn("10:45", midnight("when is it new year in New York for me?", self.now))
        self.assertIsNone(midnight("When is midnight in Atlantis?", self.now))
        self.assertIsNone(midnight("How long until the new year?", self.now.replace(month=6, day=30)), "the days are counted elsewhere")
        self.assertIn("Less than a minute", midnight("how long until midnight", self.now.replace(hour=23, minute=59, second=30)))

    def test_a_resolution_is_for_the_year_that_comes(self):
        for text, today, year in (("My resolution for next year is to run twice a week", date(2026, 12, 31), 2027), ("My resolution is to read more", date(2026, 12, 31), 2027),
                                  ("My resolution is to read more", date(2027, 1, 1), 2027), ("Next year I want to learn Rust", date(2027, 1, 1), 2028), ("My resolution is to swim", date(2026, 5, 1), 2026)):
            self.assertIn(f"until={year}-12-31", resolution_meant(text, today), text)
        self.assertEqual(resolution_meant("What did I want to do next year?", date(2026, 12, 31)), "")
        self.assertEqual(resolution_meant("I want to go home", date(2026, 12, 31)), "")

    def test_enough_and_not_three_times_too_much(self):
        self.assertIn("food for 7. As a main dish that is, raw: rice about 560 g", amounts_meant("Six friends are coming. What can I cook with rice?"))
        self.assertIn("food for 4.", amounts_meant("a dinner for four"))
        self.assertEqual(amounts_meant("dinner at 8"), "")

    def test_goals_in_plain_words(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app = make_app(Path(temp.name))
        self.addCleanup(app.close)
        app.executor.execute("goals.add", {"title": "Run twice a week", "until": "2099-12-31"}, interactive_approver=lambda _payload: True)
        self.assertIn("- #1 Run twice a week, by 31 December 2099", answer_now(app, "What are my goals?").answer)

    def test_what_she_writes_and_what_the_user_pastes(self):
        for text in ("Write a systemd timer that runs /srv/backup.sh every night at 2", "Give me a cron line for sync.sh"):
            self.assertIn("call no tool", text_to_paste(text), text)
        self.assertIn("without calling a tool", text_to_paste("How do I find what fills up the disk?"))
        for text in ("Remind me every night at 2", "How much space is left on the disk?", "Why did the cron job fail?"):
            self.assertEqual(text_to_paste(text), "", text)

    def test_what_was_read_is_not_written_twice(self):
        from sakura.context import Prompt

        call = lambda number: [{"id": number, "type": "function", "function": {"name": "files.read", "arguments": "{}"}}]  # noqa: E731
        prompt = Prompt(system="rules", user="did it work", tools=[], context_length=8192)
        prompt.add_calls("I look.", call("a"))
        prompt.add_result("a", "tool", {"output": {"x": 1}}, 500)
        self.assertNotIn("Do not write any of it again", prompt.messages()[-1]["content"])
        prompt.add_calls("No, it failed.\n" + "- one line of the log\n" * 10, call("b"))
        prompt.add_result("b", "tool", {"output": {"x": 1}}, 500)
        self.assertIn("Do not write any of it again", prompt.messages()[-1]["content"])

    def test_an_empty_year_in_plain_words(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app = make_app(Path(temp.name))
        self.addCleanup(app.close)
        self.assertRegex(answer_now(app, "How was my year?").answer, r"^I have nothing from \d{4} yet\. A journal line")


if __name__ == "__main__":
    unittest.main()
