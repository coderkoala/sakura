"""The last evening of a year: looking back, and a letter to the next one."""

import subprocess
import unittest
from datetime import date
from unittest import mock

from tests.test_history import DAY, HistoryCase

from sakura import repos
from sakura.everyday import meant
from sakura.history import bounds, period, period_lines
from sakura.said import ahead_meant, to_myself_meant

EVE = date(2026, 12, 31)


class LookingBackTests(HistoryCase):
    def test_what_opens_it(self):
        for text, asked in (("What did I do this year?", "year"), ("How was my year?", "year"), ("Look back on my year", "year"), ("What have I achieved last year?", "last year"), ("Sum up my month", "month"), ("My year in review", "year"), ("Look back on the year with me", "year"), ("Which day of this year was my busiest?", "year")):
            found = meant(text, EVE)
            self.assertEqual((found.capability, found.args), ("history.review", {"period": asked}), text)
        for text in ("What did I spend this year?", "How was the film?", "Review my pull request", "What did I do with my keys?"):
            self.assertNotEqual(getattr(meant(text, EVE), "capability", ""), "history.review", text)

    def test_people_and_code(self):
        root = self.tmp / "lamp"
        root.mkdir()
        run = lambda *args, **env: subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env={"PATH": "/usr/bin:/bin", "HOME": str(self.tmp), **env})
        run("init", "-q")
        run("config", "user.email", "me@example.org")
        run("config", "user.name", "Me")
        for number, day in enumerate(("2025-05-02", "2026-03-01", "2026-05-02", "2026-05-02", "2026-05-02")):
            stamp = f"{day}T12:00:00"
            run("commit", "-q", "--allow-empty", "-m", f"step {number}", GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
        with mock.patch.object(repos, "code_folders", lambda cwd: [root]):
            said = "\n".join(period_lines(period(self.app.context(), *bounds("year", DAY))))
            month = "\n".join(period_lines(period(self.app.context(), *bounds("2026-05", DAY))))
        self.assertIn("Code: 4 commits in lamp. The busiest day: 2 May, with 3", said)
        self.assertNotIn("New among", said)
        self.assertIn("Code: 3 commits in lamp", month)
        self.app.contacts.add("Mina")
        with mock.patch("sakura.history.local_day", return_value="2026-06-01"):
            self.assertIn("New among your people: Mina", "\n".join(period_lines(period(self.app.context(), *bounds("year", DAY)))))


class LetterTests(unittest.TestCase):
    def test_what_lies_ahead(self):
        self.assertIn("reminder.list", ahead_meant("What am I looking forward to next year?"))
        self.assertIn("reminder.list", ahead_meant("What's coming up in the next months?"))
        for text in ("I'm looking forward to it", "What's coming for dinner?"):
            self.assertEqual(ahead_meant(text), "", text)

    def test_the_words_stay_and_the_day_is_right(self):
        said = to_myself_meant("Write a letter to myself for next New Year's Eve: sleep more, you fool", EVE)
        self.assertIn("'2027-12-31 18:00'", said)
        self.assertIn("Your letter from 31 December 2026: sleep more, you fool", said)
        self.assertIn("'2026-12-31 18:00'", to_myself_meant("a letter to myself for New Year's Eve: hi", date(2026, 6, 1)))
        self.assertIn("'2027-06-01 18:00'", to_myself_meant("Write a letter to my future self in a year: hi", date(2026, 6, 1)))
        self.assertIn("the day they named", to_myself_meant("letter to myself for my birthday: hi", EVE))
        self.assertIn("too long", to_myself_meant("letter to myself in a year: " + "so " * 200, EVE))
        self.assertIn("Ask in one sentence", to_myself_meant("I want to write a letter to myself", EVE))
        for text in ("Write a letter to my landlord", "Read the letter to me from Bikash", "letterhead for me"):
            self.assertEqual(to_myself_meant(text, EVE), "", text)


if __name__ == "__main__":
    unittest.main()
