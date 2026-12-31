import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.history import bounds, evening, everything, search, write_journal
from sakura.instant import answer_now
from sakura.records import RecordError

DAY = date(2026, 12, 26)


class HistoryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        for name in ("history", "records"):
            patch = mock.patch(f"sakura.{name}.city_today", return_value=DAY)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch("sakura.records.utc_now", return_value=f"{DAY}T06:00:00+00:00")  # else a record is made on the day of the test run
        patch.start()
        self.addCleanup(patch.stop)

    def fill(self):
        app = self.app
        app.contacts.add("Priya Shah", emails=["priya@example.org"], org="Acme", role="Designer", how_met="at a talk")
        app.commitments.add("send Priya the quote", due_date="2026-12-30")
        app.waiting.add("Priya", "is the logo final?", sent_at="2026-12-22")
        app.memory.add("user", "Priya prefers morning calls")
        app.memory.add("user", "Priya told me her secret plan", sensitivity="sensitive")
        app.records.add("gift", "Tea", fields={"who": "Priya", "note": "likes oolong"}, today=DAY)
        app.records.add("owed", "Lunch", fields={"who": "Priya", "direction": "by me", "amount": 900, "currency": "NPR"}, today=DAY)
        app.calendar.add_event(summary="Review with Priya", start="2026-12-20T09:00:00+00:00", end="2026-12-20T10:00:00+00:00")

    def record(self, kind, title, on=None, value=None, note="", **fields):
        item = self.app.records.add(kind, title, fields=fields, today=DAY)
        if on:
            self.app.records.log(item["id"], value=value, on=on, note=note, today=DAY)
        return item

    def test_a_person_with_what_is_open_first(self):
        self.fill()
        output = self.app.executor.execute("history.about", {"name": "priya"}).output
        self.assertEqual({item["ref"].split(" #")[0] for item in output["open"]}, {"commitment", "waiting", "owed"})
        said = str(answer_now(self.app, "what do I know about Priya"))
        for part in ("priya@example.org", "Acme", "at a talk", "send Priya the quote", "you owe Priya 900", "likes oolong", "prefers morning calls", "Review with Priya"):
            self.assertIn(part, said)
        self.assertNotIn("secret plan", said)

    def test_search_shows_where_it_was_found(self):
        self.fill()
        self.app.voice.add("Long talk about the garden wall and the price of bricks", title="Memo")
        found = search(self.app, "bricks price")
        self.assertEqual((found["count"], "price of bricks" in found["items"][0]["found"]), (1, True))
        self.assertEqual(search(self.app, "secret plan")["count"], 0)
        self.assertEqual(search(self.app, "rick")["count"], 0)  # the beginning of a word, not its middle
        self.assertEqual(search(self.app, "(brick")["count"], 1)
        self.assertIn("Nothing you keep here mentions", str(answer_now(self.app, "search everything for zebra")))
        with self.assertRaises(RecordError):
            search(self.app, "?!")

    def test_a_day_in_local_time(self):
        with mock.patch.dict("os.environ", {"TZ": "Asia/Kathmandu"}):
            import time
            time.tzset()
            self.addCleanup(time.tzset)
            self.app.voice.add("late call", title="Call", recorded_at="2026-12-25T20:00:00+00:00")  # 01:45 on the 26th
            days = {item["ref"]: item["day"] for item in everything(self.app)}
        self.assertEqual(days["voice #1"], "2026-12-26")

    def test_the_journal_only_grows_and_the_day_shows_it(self):
        write_journal(self.app, "Finished the wall.\nTired.")
        write_journal(self.app, "Slept badly", date(2026, 12, 25))
        self.assertEqual(len(self.app.records.list("journal")), 1)
        self.assertIn("Finished the wall. Tired.", str(answer_now(self.app, "what did I do today")))
        self.assertIn("Slept badly", str(answer_now(self.app, "what did I do yesterday")))
        with self.assertRaises(RecordError):
            write_journal(self.app, "  ")
        with self.assertRaises(RecordError):
            write_journal(self.app, "from the future", date(2027, 1, 1))

    def test_this_day_in_other_years(self):
        write_journal(self.app, "First snow", date(2025, 12, 24))
        write_journal(self.app, "Moved house", date(2023, 12, 26))
        write_journal(self.app, "Too early", date(2025, 12, 20))
        lines = answer_now(self.app, "on this day").lines
        self.assertEqual(len(lines), 2)
        self.assertIn("1 year ago, 2025-12-24: First snow", lines[0])
        self.assertIn("3 years ago", lines[1])

    def test_periods(self):
        self.assertEqual(bounds("month", DAY), (date(2026, 12, 1), DAY))
        self.assertEqual(bounds("last month", DAY), (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual(bounds("2024-02", DAY), (date(2024, 2, 1), date(2024, 2, 29)))
        self.assertEqual(bounds("2025", DAY), (date(2025, 1, 1), date(2025, 12, 31)))
        for wrong in ("2027", "2026-13", "2026-00", "soon", ""):
            with self.assertRaises(RecordError):
                bounds(wrong, DAY)

    def test_a_month_next_to_the_one_before(self):
        self.record("task", "Paint", on="2026-12-10")
        self.record("time", "Paint", on="2026-12-10", value=90)
        self.record("time", "Plan", on="2026-11-20", value=60)
        walk = self.record("habit", "Walk", on="2026-12-01")
        self.app.records.log(walk["id"], on="2026-12-02", today=DAY)
        self.record("lesson", "Ladders", lesson="ask for help")
        for day, mood in (("2026-12-05", 4), ("2026-12-06", 5), ("2026-11-28", 2)):
            self.app.wellbeing.add(date=day, mood=mood)
        for on, amount in (("2026-12-03", "0.10"), ("2026-12-04", "0.20"), ("2026-11-25", "5")):
            self.app.captures.insert_expense_normalized({"capture_id": None, "amount": amount, "currency": "NPR", "note": "x", "spent_on": on, "source": "cli",
                                                         "created_at": datetime.now(timezone.utc).isoformat()})
        said = str(answer_now(self.app, "how was my month"))
        for part in ("Finished: 1 (before: 0)", "Paint", "0.30 NPR (before: 5.00 NPR)", "1.5 h (before: 1.0 h)", "Mood: 4.5 (before: 2)", "Walk on 2 of 26 days", "ask for help"):
            self.assertIn(part, said)

    def test_the_highlights_of_a_year(self):
        from sakura.history import _meant, period, period_lines

        app = self.app
        walk = app.records.add("habit", "Walk", today=DAY)
        for day in (1, 2, 3, 4, 8, 9):
            app.records.log(walk["id"], on=f"2026-03-{day:02d}", today=DAY)
        pill = app.records.add("medicine", "Lithium", today=DAY)
        for day in (1, 2, 3, 4, 5):
            app.records.log(pill["id"], on=f"2026-04-{day:02d}", today=DAY)
        lamp = app.records.add("build", "plant lamp", today=DAY)
        app.records.log(lamp["id"], on="2026-05-02", note="soldered the strip", today=DAY)
        app.records.log(lamp["id"], on="2026-05-09", note="it glows", today=DAY)
        app.records.add("trip", "Pokhara", fields={"from": "2026-06-01", "until": "2026-06-04"}, today=DAY)
        write_journal(app, "A cold and hopeful day.", date(2026, 1, 1))
        write_journal(app, "Soup, and a full moon.", DAY)
        found = period(app, *bounds("year", DAY))
        said = "\n".join(period_lines(found))
        for part in ("Longest streak: Walk, 4 days in a row", "Project plant lamp: 2 entries. The latest: “it glows”", "Trip: Pokhara, 1 June", "began with “A cold and hopeful day.” (1 January)", "latest line is “Soup, and a full moon.” (26 December)"):
            self.assertIn(part, said)
        self.assertNotIn("Lithium", said)
        self.assertNotIn("before:", said, "there was no year before")
        self.assertNotIn("Longest", "\n".join(period_lines(period(app, *bounds("month", DAY)))))
        self.assertEqual((_meant("year", date(2027, 1, 3)), _meant("year", DAY), _meant("month", date(2027, 1, 3))), ("last year", "year", "month"))
        self.assertIn("I have nothing from 2024", period_lines(period(app, *bounds("2024", DAY)))[0])

    def test_the_evening(self):
        self.record("task", "Paint", on="2026-12-26")
        self.app.records.add("task", "Sand", due="2026-12-26", today=DAY)
        self.app.records.add("bill", "Rent", due="2026-12-27", today=DAY)
        said = "\n".join(evening(self.app, DAY))
        self.assertRegex(said, r"(?s)Done today:.*Paint.*Not finished:.*Sand.*Tomorrow:.*Rent")

    def test_only_local_models_and_a_log_without_content(self):
        self.fill()
        result = self.app.executor.execute("history.search", {"words": "oolong"}, actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(self.app.registry.get("history.search").model_local_only)
        kept = json.dumps([list(row) for row in self.app.db.conn.execute("SELECT * FROM execution_records")], default=str)
        self.assertNotIn("oolong", kept)


if __name__ == "__main__":
    unittest.main()
