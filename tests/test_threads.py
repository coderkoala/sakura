import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from support import make_app

from sakura import threads
from sakura.calendar import CalendarError, _parse_ics, rule_dates
from sakura.records import RecordError

UTC = timezone.utc
NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)
TODAY = date(2026, 12, 26)


def event(*lines, uid="a", summary="A", start="20261201T100000Z", end="DTEND:20261201T110000Z"):
    return "\r\n".join(["BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{summary}", f"DTSTART:{start}" if ":" not in start else f"DTSTART;{start}", *([end] if end else []), *lines, "END:VEVENT"])


def ics(*events, more=""):
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:Work\r\n" + more + "\r\n".join(events) + "\r\nEND:VCALENDAR\r\n"


class RuleTests(unittest.TestCase):
    def test_dates(self):
        first = datetime(2026, 1, 31, 9, tzinfo=UTC)
        cases = {
            "FREQ=DAILY;COUNT=3": ["01-31", "02-01", "02-02"],
            "FREQ=DAILY;INTERVAL=10;UNTIL=20260220": ["01-31", "02-10", "02-20"],
            "FREQ=WEEKLY;BYDAY=MO,SA;COUNT=4": ["01-31", "02-02", "02-07", "02-09"],
            "FREQ=WEEKLY;INTERVAL=2;BYDAY=SA,MO;COUNT=3": ["01-31", "02-09", "02-14"],
            "FREQ=MONTHLY;COUNT=3": ["01-31", "03-31", "05-31"],
            "FREQ=MONTHLY;BYMONTHDAY=-1;COUNT=3": ["01-31", "02-28", "03-31"],
            "FREQ=MONTHLY;BYDAY=2MO;COUNT=2": ["02-09", "03-09"],
            "FREQ=MONTHLY;BYDAY=-1FR;COUNT=2": ["02-27", "03-27"],
            "FREQ=YEARLY;UNTIL=20270201T000000Z": ["01-31", "01-31"],
        }
        for rule, expected in cases.items():
            with self.subTest(rule):
                self.assertEqual([f"{each:%m-%d}" for each in rule_dates(rule, first, first + timedelta(days=800))], expected)
        for rule in ("FREQ=HOURLY", "FREQ=MONTHLY;BYDAY=MO;BYSETPOS=1", "FREQ=DAILY;INTERVAL=0", "FREQ=YEARLY;BYMONTH=5", "nonsense", "FREQ=DAILY;COUNT=x"):
            with self.subTest(rule):
                self.assertIsNone(rule_dates(rule, first, first + timedelta(days=9)))

    def test_the_clock_time_stays_through_summer_time(self):
        text = ics(event("RRULE:FREQ=WEEKLY", start="TZID=Europe/Berlin:20260601T090000", end="DURATION:PT45M"))
        found = _parse_ics(text, UTC, NOW)
        hours = {datetime.fromisoformat(each["start"]).astimezone(ZoneInfo("Europe/Berlin")).hour for each in found}
        self.assertEqual(hours, {9})
        self.assertEqual({datetime.fromisoformat(each["end"]) - datetime.fromisoformat(each["start"]) for each in found}, {timedelta(minutes=45)})
        self.assertEqual(len({each["uid"] for each in found}), len(found))

    def test_left_out_and_moved(self):
        text = ics(event("RRULE:FREQ=DAILY;COUNT=4", "EXDATE:20261202T100000Z"), event("RECURRENCE-ID:20261203T100000Z", summary="Moved", start="20261203T150000Z", end="DTEND:20261203T160000Z"))
        self.assertEqual([(each["summary"], each["start"][8:13]) for each in _parse_ics(text, UTC, NOW)], [("A", "01T10"), ("Moved", "03T15"), ("A", "04T10")])

    def test_whole_days_and_alarms(self):
        found = _parse_ics(ics(event("DESCRIPTION:real", "BEGIN:VALARM", "TRIGGER:-PT5M", "DESCRIPTION:beep", "END:VALARM", start="VALUE=DATE:20261201", end="")), UTC, NOW)[0]
        self.assertEqual((found["description"], found["end"][:10]), ("real", "2026-12-02"))


class CareCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "home").mkdir()
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        self.ctx = self.app.executor.context()
        self.path = self.app.calendar.path

    def put(self, text):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(text.encode())


class FileTests(CareCase):
    def test_a_change_keeps_all_the_rest(self):
        series = event("RRULE:FREQ=WEEKLY;BYSETPOS=3", "ATTENDEE;CN=\"Doe: Jo\":mailto:jo@example.org", uid="series", summary="Standup")
        single = event("ATTENDEE:mailto:al@example.org", "BEGIN:VALARM", "TRIGGER:-PT5M", "DESCRIPTION:beep", "END:VALARM", "CATEGORIES:x", uid="single", summary="Call")
        todo = "BEGIN:VTODO\r\nUID:t\r\nSUMMARY:Milk\r\nEND:VTODO\r\n"
        self.put(ics(series, single, more=todo))
        added = self.app.calendar.add_event("New", "2026-12-28T10:00", "2026-12-28T11:00")
        self.app.calendar.edit_event("single", summary="Longer call")
        text = self.path.read_bytes().decode()
        for each in (series, todo, "X-WR-CALNAME:Work", "ATTENDEE:mailto:al@example.org", "TRIGGER:-PT5M\r\nDESCRIPTION:beep\r\nEND:VALARM", "CATEGORIES:x", "SUMMARY:Longer call"):
            self.assertIn(each, text)
        self.assertNotIn("SUMMARY:Call", text)
        self.app.calendar.delete_event(added["uid"])
        self.app.calendar.delete_event("single")
        self.assertEqual(self.path.read_bytes().decode(), ics(series, more=todo))

    def test_an_event_that_repeats(self):
        self.put(ics(event("RRULE:FREQ=DAILY;COUNT=3", uid="s"), event("RECURRENCE-ID:20261202T100000Z", uid="s"), event(uid="other", summary="B")))
        one = next(each["uid"] for each in self.app.calendar.read_events() if each["uid"].startswith("s#"))
        self.assertEqual(self.app.calendar.get_event(one)["summary"], "A")
        before = self.path.read_bytes()
        for change in (lambda: self.app.calendar.edit_event("s", summary="x"), lambda: self.app.calendar.edit_event(one, summary="x"), lambda: self.app.calendar.delete_event(one)):
            with self.assertRaises(CalendarError):
                change()
        self.assertEqual(self.path.read_bytes(), before)
        self.app.calendar.delete_event("s")
        self.assertEqual([each["uid"] for each in self.app.calendar.read_events()], ["other"])

    def test_check(self):
        self.put(ics(event(uid="1"), event(uid="2"), event(uid="3", summary="Bad", start="nonsense"), event("RRULE:FREQ=SECONDLY", uid="4", summary="Odd"),
                     event("RRULE:FREQ=WEEKLY;COUNT=2", uid="5", summary="Over", start="20250101T100000Z", end=""), event("RRULE:FREQ=WEEKLY", uid="6", summary="Old", start="20200101T100000Z", end=""),
                     event("RRULE:FREQ=YEARLY", uid="7", summary="Birthday", start="19900101T100000Z", end="")))
        found = {each["event"]: each["wrong"] for each in threads.lint(self.app.calendar, NOW)}
        self.assertEqual(sorted(found), ["A", "Bad", "Odd", "Old", "Over"])
        for name, words in (("A", "twice"), ("Bad", "cannot be read"), ("Odd", "do not understand"), ("Old", "without an end"), ("Over", "ended on 2025-01-08")):
            self.assertIn(words, found[name])


class NoteTests(CareCase):
    def test_the_days_ahead(self):
        self.put(ics(event("RRULE:FREQ=DAILY", summary="Standup")))
        self.app.records.add("bill", "Rent", due="2026-12-27")
        days = threads.ahead(self.ctx, TODAY, 3)
        self.assertEqual(days[0]["weekday"], f"{TODAY:%A}")
        self.assertEqual([len(each["events"]) for each in days], [1, 1, 1])
        self.assertEqual([each["due"] for each in days], [[], ["Rent"], []])
        self.assertIn("due: Rent", "\n".join(threads.ahead_lines(days)))

    def test_after_a_meeting(self):
        self.put(ics(event(summary="Review", start="20261226T090000Z", end="DTEND:20261226T100000Z"), event(uid="b", summary="Later", start="20261226T150000Z", end="DTEND:20261226T160000Z")))
        meeting = threads.last_meeting(self.ctx, NOW)
        self.assertEqual(meeting["summary"], "Review")
        made = threads.write_down(self.ctx, meeting, note="went well", decided=["Ship on Monday", " "], todo=["Write the notes"], today=TODAY)
        self.assertEqual([each.split()[0] for each in made], ["note", "decision", "task"])
        self.assertEqual(self.app.records.list("task")[0]["fields"]["project"], "Review")
        for wrong in (lambda: threads.last_meeting(self.ctx, NOW, "nobody"), lambda: threads.write_down(self.ctx, meeting, decided=[""], todo=[], today=TODAY)):
            with self.assertRaises(RecordError):
                wrong()

    def test_old_notes_that_fit(self):
        self.app.records.add("lesson", "Migrations", fields={"lesson": "copy the database before a migration"})
        self.app.records.add("lesson", "Bread", fields={"lesson": "more salt"})
        self.assertEqual([each["text"].split(":")[0] for each in threads.again(self.ctx, "a new database migration", TODAY)], ["Migrations"])
        self.assertEqual(threads.again(self.ctx, "the and with", TODAY), [])
        self.app.records.add("task", "Buy salt")
        self.assertEqual([each["text"].split(":")[0] for each in threads.again(self.ctx, "", TODAY)], ["Bread"])

    def test_links_and_everywhere(self):
        self.app.contacts.add("Priya Shah")
        self.app.memory.add("user", "Priya Shah likes tea")
        self.app.memory.add("user", "nobody here")
        self.app.conversations.append("c1", "user", "where does Priya live")
        found = threads.links(self.ctx)
        self.assertEqual([(each["name"], each["count"]) for each in found], [("Priya Shah", 1)])
        self.assertEqual([each["text"] for each in threads.everywhere(self.ctx, self.app.conversations, "priya live")["conversations"]], ["where does Priya live"])

    def test_top(self):
        tasks = [self.app.records.add("task", name) for name in ("One", "Two")]
        threads.set_top(self.app, tasks, TODAY + timedelta(days=1))
        self.app.records.log(tasks[0]["id"], today=TODAY)
        self.assertEqual([each["title"] for each in threads.top(self.app.db, self.app.records, TODAY + timedelta(days=1))], ["Two"])
        self.assertEqual(threads.top(self.app.db, self.app.records, TODAY + timedelta(days=2)), [])
        with self.assertRaises(RecordError):
            threads.set_top(self.app, [], TODAY)


if __name__ == "__main__":
    unittest.main()
