import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from support import make_app

from sakura import hints
from sakura.capabilities import CapabilityError
from sakura.records import RecordError
from sakura.rules import load_rules, tick

TODAY = date(2026, 12, 26)
NOW = datetime(2026, 12, 26, 6, tzinfo=timezone.utc)


class HintTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "home").mkdir()
        self.tmp = Path(tmp.name).resolve()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.path = self.app.paths.rules_path

    def test_days(self):
        for text, expected in (("friday", ["fri"]), ("Fridays and mon", ["mon", "fri"]), ("weekend", ["sat", "sun"]), ("workday", ["mon", "tue", "wed", "thu", "fri", "sun"]), ("day", list(hints.DAYS))):
            with self.subTest(text):
                self.assertEqual(hints._days(text), expected)
        for text in ("someday", "", "and", "xmon", "fr"):
            with self.subTest(text), self.assertRaises(RecordError):
                hints._days(text)

    def test_a_routine_from_words(self):
        made = hints.every(self.app, "friday", "17:00", ["what is due", 'say "hi" to {mum}', "2 much", "what is due", "water the plants on the balcony", "water the plants on the balcony"])
        self.assertEqual([bool(each["run"]) for each in made["rules"]], [True, False, False, True, False, False])
        self.assertFalse(self.path.exists())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text('# mine\n[rules.old]\nwhen = "time"\nat = "08:00"\n')
        hints.keep_rules(self.app, made["text"])
        config = load_rules(self.path)
        self.assertIsNone(config.problem)
        self.assertEqual(len(config.rules), 7)
        self.assertTrue(self.path.read_text().startswith("# mine\n"))
        before = self.path.read_text()
        with self.assertRaises(RecordError):
            hints.keep_rules(self.app, '[rules.bad]\nwhen = "never"\n')
        self.assertEqual(self.path.read_text(), before)
        for wrong in (("friday", "25:00", ["x"]), ("friday", "17:00", [" "])):
            with self.assertRaises(RecordError):
                hints.every(self.app, *wrong)

    def test_what_changes_something_is_only_a_reminder(self):
        for want in ("turn the volume to 20", "lock the screen", "empty the trash"):
            with self.subTest(want):
                self.assertIsNone(hints.every(self.app, "day", "09:00", [want])["rules"][0]["run"])

    def test_mail_from_a_vip(self):
        self.app.contacts.add("Priya", emails=["priya@example.org"], vip=True)
        self.app.contacts.add("Al", emails=["al@example.org"])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text('[rules.close]\nwhen = "mail"\nvip = true\n')
        self.app.rules = load_rules(self.path)
        self.assertIsNone(self.app.rules.problem)
        tick(self.app, NOW)
        rule, state = self.app.rules.rules["close"], {"mail": 0}
        for sender in ("al", "priya", "notpriya"):
            text = f"From: {sender}@example.org\nTo: me@example.org\nSubject: from {sender}\nMessage-ID: <{sender}@x>\nDate: Sat, 26 Dec 2026 05:00:00 +0000\n\nhello\n"
            path = self.tmp / f"{sender}.eml"
            path.write_text(text)
            self.app.mail.import_eml(path, now=NOW)
        from sakura.rules import _mail
        self.assertEqual([each[1].split(": ")[1] for each in _mail(self.app, rule, NOW, NOW, state)], ["from priya"])

    def test_sites(self):
        self.app.records.add("site", "a.example", fields={"domain_until": "2027-01-10"})
        self.app.records.add("site", "Blog", fields={"host": "b.example"})
        self.app.records.add("site", "c.example")

        def ask(host):
            if host == "c.example":
                raise CapabilityError("no answer")
            return {"host": host, "ends": "2027-03-01", "days": 65}

        rows = hints.sites(self.app, TODAY, ask)
        self.assertEqual([each["problem"] for each in rows if each["host"] == "c.example"], ["no answer"])
        self.assertEqual({each["title"]: each["due_on"] for each in self.app.records.list("site")}, {"a.example": "2027-01-10", "Blog": "2027-03-01", "c.example": None})

    def test_before_a_trip(self):
        self.app.records.add("trip", "Pokhara", fields={"from": "2027-01-10", "until": "2027-01-14"})
        zone = self.app.calendar.zone(None)[0]
        for name, day, hour in (("Flight U4 601", 10, 9), ("Dinner", 11, 19), ("Bus home", 14, 7), ("Flight to Delhi", 20, 9)):
            start = datetime(2027, 1, day, hour, tzinfo=zone)
            self.app.calendar.add_event(name, start.isoformat(), (start + timedelta(hours=1)).isoformat())
        found = hints.nudges(self.app, None, TODAY, now=NOW)
        self.assertEqual([each["text"].split(",")[0].split(":")[0] for each in found["reminders"]], ["Pokhara in two weeks", "Check in for Flight U4 601", "Pokhara tomorrow", "Leave for Flight U4 601", "Leave for Bus home"])
        self.assertEqual(self.app.jobs.list(), [])
        hints.nudges(self.app, None, TODAY, now=NOW, yes=True)
        count = len(self.app.jobs.list())
        self.assertEqual(count, 5)
        again = hints.nudges(self.app, "Pokhara", TODAY, now=NOW, yes=True)
        self.assertEqual(({each["state"] for each in again["reminders"]}, len(self.app.jobs.list())), ({"known"}, count))
        self.assertEqual({each["state"] for each in hints.nudges(self.app, "Pokhara", TODAY, now=NOW + timedelta(days=60))["reminders"]}, {"past"})


if __name__ == "__main__":
    unittest.main()
