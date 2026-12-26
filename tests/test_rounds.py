import tempfile
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path

from support import make_app

from sakura import desk, rounds
from sakura.focus import FocusError
from sakura.nepal import ad_to_bs
from sakura.records import RecordError, parse_day

DAY = date(2026, 12, 26)
NOW = datetime(2026, 12, 26, 9, 0).astimezone()


class RoundCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "home").mkdir()
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        self.ctx = self.app.executor.context()

    def test_rounds(self):
        made = rounds.start_rounds(self.app, "Tax form", rounds=3, work=25, rest=5, now=NOW)
        self.assertEqual(len(made["jobs"]), 5)
        self.assertEqual(datetime.fromisoformat(made["ends"]), NOW + timedelta(minutes=85))
        with self.assertRaises(FocusError):
            rounds.start_rounds(self.app, "Other", now=NOW)
        for gone, expected in ((0, (0, 0)), (10, (10, 0)), (27, (25, 1)), (31, (26, 1)), (55, (50, 2)), (85, (75, 3)), (500, (75, 3))):
            with self.subTest(gone):
                self.assertEqual(rounds.worked_in(made, NOW + timedelta(minutes=gone)), expected)
        done = rounds.stop_rounds(self.app, "half of it", NOW + timedelta(minutes=57))
        self.assertEqual((done["minutes"], done["done"]), (50, 2))
        item = self.app.records.list("time")[0]
        self.assertEqual([(each["value"], each["note"]) for each in self.app.records.log_of(item["id"])], [(50, "2 of 3 rounds; half of it")])
        self.assertEqual(self.app.jobs.list("scheduled"), [])
        for wrong in ({"rounds": 0}, {"work": 1}, {"rest": 0}):
            with self.assertRaises(FocusError):
                rounds.start_rounds(self.app, "x", now=NOW, **wrong)

    def test_what_if(self):
        day = date(2026, 12, 28)
        zone = self.app.calendar.zone(None)[0]
        begin = datetime.combine(day, time(10), tzinfo=zone)
        self.app.calendar.add_event(summary="Standup", start=begin.isoformat(), end=(begin + timedelta(minutes=30)).isoformat())
        self.app.records.add("task", "Report", due=day.isoformat(), fields={"minutes": 300})
        before = self.app.calendar.read_events()
        output = rounds.what_if(self.ctx, day, DAY, start=time(10, 15), minutes=240, now=NOW)
        self.assertEqual((output["hit"], output["no_room"], output["free"][0] - output["free"][1]), (["10:00 Standup"], ["Report"], 225))
        self.assertIn("on top of 10:00 Standup", "\n".join(rounds.what_if_lines(output)))
        off = rounds.what_if(self.ctx, day, DAY, off=True, now=NOW)
        self.assertEqual((off["hit"], off["due"], off["next_free"]), (["10:00 Standup"], ["Report"], "2026-12-29"))
        self.assertEqual(self.app.calendar.read_events(), before)

    def test_which_reminders_help(self):
        for text, answers in (("stretch", ["", "", ""]), ("pay rent", ["done", "done", "done"]), ("read", ["1h", "10m", "done"]), ("once", ["done"])):
            for answer in answers:
                job = self.app.jobs.submit_reminder(text)
                self.app.jobs.worker(once=True)
                desk.ask_reminder(self.app, job["id"], ask=lambda pop_up, said=answer: said)
        self.assertEqual([(each["text"], each["idea"]) for each in rounds.tuning(self.app.db)], [("stretch", "drop it?"), ("read", "another time of day?"), ("pay rent", "")])

    def test_tax_dates(self):
        rows = rounds.tax_dates(DAY, 365)
        self.assertEqual(ad_to_bs(DAY), {"year": 2083, "month": 9, "day": 11})
        self.assertEqual((rows[0]["bs"], rows[0]["what"]), ("25 Poush 2083", "VAT return and tax withheld (TDS) for Mangsir"))
        named = {each["what"].split(",")[0]: each["bs"] for each in rows if "VAT" not in each["what"]}
        self.assertEqual(sorted(named), ["first instalment of income tax", "income tax return for 2083/84", "second instalment", "third instalment"])
        self.assertTrue(named["income tax return for 2083/84"].endswith("2084"), named)
        self.assertEqual([each["what"].endswith("Chaitra") for each in rows if "Baisakh 2084" in each["bs"]], [True])
        for start in range(0, 400, 13):
            days = rounds.tax_dates(DAY + timedelta(days=start), 40)
            self.assertTrue(days and all(0 <= each["days_left"] <= 40 for each in days))

    def test_nepali_due_dates(self):
        self.assertEqual(parse_day("15 Poush", DAY), date(2026, 12, 30))
        self.assertEqual(parse_day("१५ पुष", DAY), date(2026, 12, 30))
        self.assertEqual(parse_day("15 paush 2083", DAY), date(2026, 12, 30))
        self.assertEqual(ad_to_bs(parse_day("10 Poush", DAY)), {"year": 2084, "month": 9, "day": 10}, "that day has passed, so the next one")
        for wrong in ("40 Poush", "10 March", "10 xyz"):
            with self.subTest(wrong), self.assertRaises(RecordError):
                parse_day(wrong, DAY)


if __name__ == "__main__":
    unittest.main()
