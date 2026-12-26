import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import upkeep
from sakura.contacts import ContactError
from sakura.focus import start_timer
from sakura.records import RecordError

DAY = date(2026, 12, 28)  # a Monday
NOW = datetime(2026, 12, 28, 3, 0, tzinfo=timezone.utc)


class UpkeepCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.ctx = self.app.executor.context()
        for name in ("upkeep", "records"):
            patch = mock.patch(f"sakura.{name}.city_today", return_value=DAY)
            patch.start()
            self.addCleanup(patch.stop)

    def age(self, table, number, days):
        self.app.db.conn.execute(f"UPDATE {table} SET updated_at = ?, created_at = ? WHERE id = ?", ((NOW - timedelta(days=days)).isoformat(),) * 2 + (number,))
        self.app.db.conn.commit()

    def test_the_dash_has_what_is_left_of_today(self):
        for name, start in (("Over", "01:00"), ("Later", "10:00")):
            self.app.calendar.add_event(summary=name, start=f"2026-12-28T{start}:00+00:00", end=f"2026-12-28T{start[:3]}30:00+00:00")
        self.app.calendar.add_event(summary="Tomorrow", start="2026-12-29T10:00:00+00:00", end="2026-12-29T11:00:00+00:00")
        self.app.records.add("bill", "Rent", due="2026-12-28")
        for title in "abcd":
            self.app.records.add("task", title)
        start_timer(self.app, "Tax form", now=NOW)
        output = upkeep.dash(self.ctx, NOW)
        self.assertIn("Running: Tax form", upkeep.dash_lines(output)[0])
        self.assertEqual(([each["what"] for each in output["events"]], len(output["tasks"]), output["due_all"], output["approvals"]), (["Later"], 3, 1, 0))
        self.assertIn("Due: Rent", upkeep.dash_lines(output))

    def test_times_that_suit_everybody(self):
        self.app.contacts.add("Priya", timezone="Europe/Berlin")
        self.app.contacts.add("Nobody")
        with mock.patch.object(self.app.calendar, "zone", return_value=(timezone.utc, "UTC")):
            slots = upkeep.together(self.ctx, ["Priya"], 60, DAY, 7, NOW)["slots"]
            self.app.calendar.add_event(summary="Busy", start="2026-12-28T08:00:00+00:00", end="2026-12-28T12:00:00+00:00")
            later = upkeep.together(self.ctx, ["Priya"], 60, DAY, 1, NOW)["slots"]
            with self.assertRaisesRegex(ContactError, "time zone of Nobody"):
                upkeep.together(self.ctx, ["Nobody"], 60, DAY, 7, NOW)
        self.assertEqual(len(slots), 3)
        for each in slots:
            self.assertGreaterEqual(each["theirs"]["Priya"], "09:00")
        self.assertGreaterEqual(datetime.fromisoformat(later[0]["start"]), datetime(2026, 12, 28, 12, tzinfo=timezone.utc))

    def test_stale_means_no_sign_of_life(self):
        old, fresh, later, logged = (self.app.records.add("task", "old"), self.app.records.add("task", "fresh"), self.app.records.add("task", "later", due="2027-02-01"),
                                     self.app.records.add("habit", "walk"))
        for each in (old, later, logged):
            self.age("records", each["id"], 90)
        self.app.records.log(str(logged["id"]), on="2026-12-20")
        self.assertEqual([each["title"] for each in upkeep.stale(self.ctx, DAY)], ["old"])
        self.assertNotEqual(old["id"], fresh["id"])

    def test_notes_that_say_the_same(self):
        for text in ("the bins go out on Tuesday evening", "The bins go out on Tuesday evening!", "the bins are green"):
            self.app.memory.add("user", text)
        found = upkeep.note_care(self.ctx, NOW)
        self.assertEqual((len(found["twins"]), found["count"], found["gone"]), (1, 3, []))

    def test_papers_by_their_name(self):
        for name in ("Passport_expires_2027-01-15.pdf", "insurance valid until 20270301.pdf", "invoice until 2027-01-01.pdf", "passport 2027-01-15.pdf", "visa exp 2027-13-40.pdf",
                     ".passport expires 2027-01-15.pdf", "licence expires 2020-01-01.pdf"):
            (self.tmp / name).write_text("")
        self.assertEqual([each["ends"] for each in upkeep.dated_papers(self.ctx, self.tmp, DAY)], ["2027-01-15", "2027-03-01"])
        self.app.renewals.add("Passport", expires_on="2027-01-15")
        self.assertEqual([each["ends"] for each in upkeep.dated_papers(self.ctx, self.tmp, DAY)], ["2027-03-01"])

    def test_old_files_stay(self):
        folder = self.tmp / "papers"
        folder.mkdir()
        for name, years in (("a", 9), ("b", 8), ("c", 1)):
            (folder / name).write_text("12345")
            os.utime(folder / name, (NOW.timestamp() - years * 366 * 86400,) * 2)
        found = upkeep.old_files(folder, 7, DAY)
        self.assertEqual((found["files"], found["bytes"], len(list(folder.iterdir()))), (2, 10, 3))

    def test_what_is_kept_is_counted_and_not_shown(self):
        self.app.memory.add("user", "the secret plan")
        output = upkeep.held(self.ctx)
        self.assertIn({"what": "notes", "count": 1}, output["items"])
        self.assertNotIn("secret", str(output))

    def test_why_reads_the_audit_log(self):
        with self.assertRaises(RecordError):
            upkeep.why(self.ctx, None)
        self.app.executor.execute("brief.dash", {}, actor="user", source="cli")
        self.app.executor.execute("trust.why", {}, actor="user", source="cli")
        found = upkeep.why(self.ctx, None)
        self.assertEqual((found["what"], found["actor"], found["policy"], found["passed"]), ("brief.dash", "user", "allow", True))
        self.assertIn("you asked for it", upkeep.why_lines(found)[0])
        with self.assertRaises(RecordError):
            upkeep.why(self.ctx, 999)

    def test_the_glossary_is_part_of_the_check_before_sending(self):
        self.app.records.add("word", "Kathmandu", fields={"not": ["Katmandu", "kathmandu"]})
        self.assertEqual(upkeep.spellings(self.app.records, "In Katmandu, KATMANDUS"), [("Katmandu", "Kathmandu")])
        self.assertEqual(upkeep.spellings(self.app.records, "In Kathmandu"), [])
        for body, passed in (("I am in Katmandu now.", False), ("I am in Kathmandu now.", True)):
            draft = self.app.drafts.add(to=["a@x.org"], subject="Hi", body=body)
            result = self.app.executor.execute("drafts.check", {"id": draft["id"]}, actor="user", source="cli")
            output = result.output
            self.assertEqual((output["passed"], any(each["code"] == "spelling" for each in output["warnings"])), (passed, not passed), output)

    def test_bookmarks_come_in_once(self):
        place = self.tmp / ".mozilla/firefox/x.default"
        place.mkdir(parents=True)
        db = sqlite3.connect(place / "places.sqlite")
        db.executescript("""CREATE TABLE moz_places(id INTEGER, url TEXT, title TEXT); CREATE TABLE moz_bookmarks(id INTEGER, type INTEGER, fk INTEGER, parent INTEGER, title TEXT, dateAdded INTEGER);
            INSERT INTO moz_places VALUES(1, 'https://a.org/x', 'A'), (2, 'https://b.org', 'B'), (3, 'javascript:alert(1)', 'C'), (4, 'https://c.org', 'A');
            INSERT INTO moz_bookmarks VALUES(9, 2, NULL, 0, 'Read', 0), (10, 1, 1, 9, NULL, 1), (11, 1, 2, 0, 'Bee', 2), (12, 1, 3, 9, 'bad', 3), (13, 1, 4, 9, 'A', 4);""")
        db.close()
        found = upkeep.bookmarks(self.tmp)
        self.assertEqual([each["link"] for each in found], ["https://a.org/x", "https://b.org", "https://c.org"])
        self.assertEqual(upkeep.take_bookmarks(self.app, found, "read"), {"added": 2, "left_out": 0})
        self.assertEqual(upkeep.take_bookmarks(self.app, found, ""), {"added": 1, "left_out": 2})
        with self.assertRaises(RecordError):
            upkeep.take_bookmarks(self.app, found, "nowhere")


if __name__ == "__main__":
    unittest.main()
