import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sakura.asked import midnight
from sakura.instant import answer_now
from sakura.said import amounts_meant, gift_meant, likes_meant, pronoun_unsaid, resolution_meant, text_to_paste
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

    def test_a_trip_with_all_that_belongs_to_it(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app = make_app(Path(temp.name))
        self.addCleanup(app.close)
        ask = "What do I have to do before the trip?"
        self.assertIsNone(answer_now(app, ask), "there is none: the model talks about it")
        app.records.add("trip", "Pokhara with Asha", fields={"from": "2098-01-15", "until": "2098-01-18", "place": "Pokhara"})
        app.contacts.add("Asha", birthday="01-17", notes="Lives in Pokhara\nLikes tea and climbing.")
        app.contacts.add("Bikash", birthday="03-02")
        app.records.add("owed", "Hotel in Pokhara", fields={"who": "Asha", "direction": "by me", "amount": 5250})
        app.records.add("owed", "Lunch", fields={"who": "Bikash", "direction": "to me", "amount": 300})
        for text, day in (("Buy the bus tickets for Pokhara", 13), ("Water the plants", 12)):
            app.jobs.submit_reminder(text, due_at=datetime(2098, 1, day, 3, tzinfo=ZoneInfo("UTC")))
        said = answer_now(app, ask).answer
        for each in ("Pokhara with Asha, Wednesday 15 January to Saturday 18 January 2098", "I remind you: Buy the bus tickets for Pokhara", "Friday 17 January is the birthday of Asha, while you are there (Likes tea and climbing)", "you owe Asha", "5,250", "no packing list yet"):
            self.assertIn(each, said)
        self.assertNotRegex(said, "Bikash|plants|\\d{4}-\\d{2}")
        for heard in ("Pokhara", "Pakhara", "Pakara"):
            self.assertEqual(answer_now(app, f"Is everything ready for my trip to {heard}?").answer, said)
        self.assertIsNone(answer_now(app, "Is everything ready for my trip to Berlin?"))

    def test_what_somebody_likes_is_kept_for_the_next_present(self):
        before = "I want to go to Pokhara with Asha\nAsha's birthday is on January 17"
        for text, earlier, who in (("What could I give her? She likes tea and climbing", before, "'Asha'"), ("What could I give her? She likes tea", "Asha’s birthday is on January 17", "'Asha'"), ("Bikash is allergic to peanuts", "", "'Bikash'"), ("my mother likes orchids", "", "'my mother'"), ("Bikash doesn't eat pork", "", "'Bikash'")):
            self.assertIn(f"who={who}, field=notes", likes_meant(text, earlier), text)
        for text in ("She likes tea", "Does Asha like tea?", "What does Asha like?", "I like tea", "Python likes indentation", "The cat likes fish", "Nobody likes Mondays"):
            self.assertEqual(likes_meant(text, "" if text == "She likes tea" else before), "", text)
        self.assertIn("contacts.card first", gift_meant("What could I give Asha for her birthday?"))
        for text in ("give me the file", "Could you give him a call?"):
            self.assertEqual(gift_meant(text), "", text)

    def test_nobody_is_a_he_because_of_a_cake(self):
        for text in ("I am baking a cake for Bikash, what should I watch out for?", "Bikash is allergic to peanuts", "Asha can't eat eggs"):
            self.assertIn('write "they"', pronoun_unsaid(text), text)
        for text in ("I am baking a cake for my sister Asha", "I am making a cake for Asha, she likes lemon", "I am making a backup for tomorrow"):
            self.assertEqual(pronoun_unsaid(text), "", text)

    def test_what_did_i_change_means_this_repository(self):
        import subprocess
        from unittest import mock

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "shop"
        root.mkdir()
        app = make_app(Path(temp.name))
        self.addCleanup(app.close)
        git = lambda *args: subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args], cwd=root, check=True, capture_output=True)  # noqa: E731
        git("init", "-q")
        (root / "cart.py").write_text("a\nb\nc\n")
        git("add", ".")
        git("commit", "-qm", "one")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(root)
        with mock.patch.dict(os.environ, {"HOME": temp.name}):
            self.assertEqual(answer_now(app, "What did I change?").answer, "Nothing in shop since the last commit.")
            (root / "cart.py").write_text("a\nB\nc\nd\n")
            (root / "README.md").write_text("x")
            self.assertEqual(answer_now(app, "What did I change?").answer, "In shop, since the last commit:\n- cart.py: 2 lines in, 1 out\n- README.md: new")
            self.assertEqual(answer_now(app, "What did I change today?").capability_id, "files.recent")

    def test_one_day_and_two_days(self):
        from sakura.plural import many

        self.assertEqual([many(1, "day"), many(2, "day"), many(0, "reply"), many(3, "watch"), many(2, "open promise")], ["1 day", "2 days", "0 replies", "3 watches", "2 open promises"])

    def test_not_safe_without_a_word_before(self):
        from sakura.urgent import NOT_SAFE, note

        for text in ("I am not safe", "help, I'm in danger", "I don’t feel safe at home"):
            self.assertEqual(note(text), NOT_SAFE, text)
        for text in ("Is it safe to eat this?", "I am not safe from spam", "The data is not safe"):
            self.assertEqual(note(text), "", text)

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
