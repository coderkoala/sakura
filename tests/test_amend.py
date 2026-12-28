import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from support import make_app
from sakura.calendar import CalendarError
from sakura.instant import answer_now

from sakura.contacts import city_today


class AmendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        patch = mock.patch.dict("os.environ", {"HOME": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.day = city_today() + timedelta(days=2)
        for title, clock in (("Dentist", "10:30"), ("Team call", "15:00")):
            self.app.calendar.add_event(title, f"{self.day}T{clock}:00", f"{self.day}T{clock[:2]}:45:00")

    def ask(self, tool, **args):
        return self.app.executor.execute(tool, args, actor="model", source="cli")

    def do(self, tool, **args):
        first = self.ask(tool, **args)
        self.assertEqual(first.status, "approval_required", first.error)
        self.app.approvals.approve(first.approval_id, first.args_digest)
        done = self.app.executor.execute(tool, args, actor="model", source="cli", approval_id=first.approval_id)
        self.assertEqual(done.status, "succeeded", done.error)
        return done.output

    def titles(self):
        return [each["title"] for each in self.ask("calendar.list").output["items"]]

    def test_events_by_name(self):
        self.assertEqual(self.titles(), ["Dentist", "Team call"])
        for args in ({"what": "haircut", "day": "tomorrow"}, {"what": "dentist"}, {"what": "dentist", "day": "yesterday"}, {"what": "dentist", "time": "25:00"}):
            self.assertNotIn(self.ask("calendar.move", **args).status, ("approval_required", "succeeded"), args)
        later = self.day + timedelta(days=1)
        event = self.do("calendar.move", what="the dentist appointment", day=later.isoformat())["event"]
        start, end = (datetime.fromisoformat(event[key]) for key in ("start", "end"))
        self.assertEqual((start.date(), f"{start:%H:%M}", end - start), (later, "10:30", timedelta(minutes=15)))
        self.assertRegex(self.ask("calendar.move", what="dentist", minutes=60, place="Patan").preview["effect"], r"^change 'Dentist' on .*10:30 to 10:45: it ends at 11:30, its place is Patan\. Nobody")
        longer = self.do("calendar.move", what="dentist", minutes=60, place="Patan", title="Dentist and lunch")["event"]
        self.assertEqual((longer["title"], longer["place"], longer["start"], longer["end"][11:16]), ("Dentist and lunch", "Patan", event["start"], "11:30"))
        self.do("undo.last")
        self.assertEqual(self.do("calendar.move", what="dentist", minutes=15)["event"]["title"], "Dentist")
        self.do("calendar.cancel", what="team call")
        self.assertEqual(self.titles(), ["Dentist"])
        self.do("undo.last")
        self.assertEqual(sorted(self.titles()), ["Dentist", "Team call"])

    def test_a_series_moves_from_now_on(self):
        """The earlier times stay as they were, what was left out stays left out, and the clock stays the same over the change to summer time."""
        store = self.app.calendar
        today = datetime.now(ZoneInfo("Europe/Berlin")).date()
        first = today - timedelta(days=14)
        store.add_event("Yoga", f"{first}T18:00", f"{first}T19:00", timezone_name="Europe/Berlin", repeats="week")
        coming = lambda: [each for each in store.list_events(timezone="Europe/Berlin") if each["summary"] == "Yoga"]  # noqa: E731
        ahead = [each for each in coming() if each["start"][:10] > today.isoformat()]
        store.skip(ahead[2]["uid"])
        text = store.raw_text()
        self.assertIn("only this one time", self.ask("calendar.move", what="Yoga", day=ahead[0]["start"][:10], time="20:00").preview["effect"])
        store.skip(next(each["uid"] for each in coming() if each["start"][:10] == today.isoformat()))
        moved = store.from_now_on(ahead[0]["uid"], f"{ahead[0]['start'][:10]}T19:30", f"{ahead[0]['start'][:10]}T20:30")
        self.assertEqual(moved["start"][:10], ahead[0]["start"][:10])
        rows = [(each["start_local"][:10], each["start_local"][11:16]) for each in coming()]
        self.assertEqual(rows[:2], [(first.isoformat(), "18:00"), ((first + timedelta(days=7)).isoformat(), "18:00")])
        self.assertEqual({clock for day, clock in rows if day > today.isoformat()}, {"19:30"})
        self.assertNotIn(ahead[2]["start"][:10], [day for day, _clock in rows])
        self.assertIn(ahead[3]["start"][:10], [day for day, _clock in rows])
        self.assertGreater(len(rows), 40)
        self.assertNotEqual(store.raw_text(), text)

    def test_which_series_do_not_move_as_a_whole(self):
        store, monday = self.app.calendar, date.today() + timedelta(days=7 - date.today().weekday())
        store.add_event("Gym", f"{monday}T06:00", f"{monday}T07:00", repeats="monday,thursday")
        before = store.raw_text()
        gym = next(each for each in store.list_events(from_date=monday.isoformat()) if each["summary"] == "Gym")
        with self.assertRaisesRegex(CalendarError, "with its days"):
            store.from_now_on(gym["uid"], f"{monday + timedelta(days=1)}T06:00", f"{monday + timedelta(days=1)}T07:00")
        self.assertEqual(store.raw_text(), before)
        done = self.do("calendar.move", what="Gym", time="07:00", all=True)
        self.assertIn("07:00", done["event"]["start"])
        self.assertEqual({each["start_local"][11:16] for each in store.list_events(from_date=monday.isoformat()) if each["summary"] == "Gym"}, {"07:00"})
        self.assertEqual(store.raw_text().count("BEGIN:VEVENT"), 3)  # none of its times is over, so nothing of the old one is left beside the other two events
        self.do("undo.last")
        self.assertEqual(store.raw_text(), before)

    def test_an_event_that_repeats(self):
        monday = self.day + timedelta(days=(0 - self.day.weekday()) % 7)
        made = self.do("calendar.add_event", summary="Gym", start=f"{monday}T04:00", repeats="monday, thursday", timezone="Asia/Kathmandu")["event"]
        self.assertIn("DTSTART;TZID=Asia/Kathmandu:", self.app.calendar.raw_text())
        self.assertEqual(made["repeats"], "FREQ=WEEKLY;BYDAY=MO,TH")
        zone = ZoneInfo("Asia/Kathmandu")
        times = lambda: [datetime.fromisoformat(each["start"]).astimezone(zone) for each in self.app.calendar.list_events() if each["summary"] == "Gym"]
        first = times()
        self.assertEqual({(each.weekday(), each.hour) for each in first}, {(0, 4), (3, 4)})
        self.do("calendar.cancel", what="the next gym")
        self.assertEqual(times(), first[1:])
        moved = self.do("calendar.move", what="gym", time="18:00")["event"]
        self.assertNotIn("#", moved["uid"])
        self.assertEqual(times()[1:], first[2:])
        self.do("undo.last")
        self.assertEqual(times(), first[1:])
        self.do("calendar.cancel", what="gym", all=True)
        self.assertEqual((times(), self.titles()), ([], ["Dentist", "Team call"]))

    def test_the_first_time_is_on_one_of_the_days(self):
        thursday = self.day + timedelta(days=(3 - self.day.weekday()) % 7)
        friday = thursday + timedelta(days=1)
        event = self.do("calendar.add_event", summary="Choir", start=f"{friday}T19:00", end=f"{friday}T21:00", repeats="thursday")["event"]
        start, end = (datetime.fromisoformat(event[key]) for key in ("start_local", "end_local"))
        self.assertEqual((start.weekday(), end - start), (3, timedelta(hours=2)))
        self.assertIn("it repeats every", self.ask("calendar.add_event", summary="x", start=f"{friday}T19:00", repeats="fortnight").error)

    def test_which_day_is_tomorrow_is_not_left_to_the_model(self):
        tomorrow = city_today() + timedelta(days=1)
        self.app.calendar.add_event("Lunch", f"{tomorrow}T12:00:00", f"{tomorrow}T13:00:00")
        self.assertEqual([(each["title"], each["day"]) for each in self.ask("calendar.list").output["items"]][0], ("Lunch", "tomorrow"))

    def test_the_next_event(self):
        got = answer_now(self.app, "when is my next appointment")
        self.assertEqual(got.capability_id, "calendar.next")
        self.assertIn("Dentist", got.answer)
        for title in ("dentist", "team call"):
            self.do("calendar.cancel", what=title)
        self.assertEqual(answer_now(self.app, "what is my next meeting").answer, "nothing is planned in the calendar")

    def test_a_note_is_changed(self):
        self.app.memory.add("user", "Trip ideas: tents and a stove")
        self.do("memory.change", what="tents", text="Trip ideas: two tents and a stove")
        self.assertEqual([each["content"] for each in self.app.memory.list()], ["Trip ideas: two tents and a stove"])

    def test_one_of_two_with_the_same_name(self):
        other = self.day + timedelta(days=1)
        self.app.calendar.add_event("Dentist", f"{other}T09:00:00", f"{other}T09:30:00")
        refused = self.ask("calendar.move", what="dentist", time="11:00").error
        self.assertIn("several", refused)
        self.assertIn("09:00", refused)
        moved = self.do("calendar.move", what=f"dentist {other:%A}", time="11:00")["event"]
        self.assertEqual(datetime.fromisoformat(moved["start"]).date(), other)
        self.assertEqual(self.do("calendar.move", what=moved["uid"], time="12:00")["event"]["uid"], moved["uid"])

    def test_an_event_by_its_day(self):
        self.app.calendar.add_event("Lunch with Sita", f"{self.day + timedelta(days=1)}T07:15:00", f"{self.day + timedelta(days=1)}T08:15:00")
        day = self.day + timedelta(days=1)
        self.do("calendar.cancel", what=f"Lunch with Sita on {day:%A}")
        self.app.calendar.add_event("Walk", f"{city_today() + timedelta(days=1)}T07:15:00", f"{city_today() + timedelta(days=1)}T08:15:00")
        self.do("calendar.cancel", what="the walk tomorrow")
        self.assertNotIn(self.ask("calendar.cancel", what="team call tomorrow at nine").status, ("approval_required", "succeeded"))

    def test_the_card_shows_local_time(self):
        args = {"summary": "Lunch", "start": f"{self.day}T13:00:00", "end": f"{self.day}T14:00:00", "timezone": "Asia/Kathmandu"}
        preview = self.ask("calendar.add_event", **args).preview
        self.assertEqual(preview["start"], f"{self.day}T13:00+05:45")

    def test_a_free_stretch_says_how_long_it_is(self):
        slots = self.app.calendar.available(from_date=self.day.isoformat(), to_date=self.day.isoformat(), include_weekends=True)["slots"]
        self.assertEqual([each["free_until"][11:16] for each in slots], ["10:15", "14:45", "17:00"])

    def test_a_note_is_forgotten(self):
        self.app.memory.add("user", "my blood group is B+", source="cli")
        self.app.memory.add("user", "my bank code", source="cli", sensitivity="sensitive")
        self.assertNotIn(self.ask("memory.forget", what="bank code").status, ("approval_required", "succeeded"))
        self.do("memory.forget", what="my blood group")
        self.assertEqual([each["sensitivity"] for each in self.app.memory.list()], ["sensitive"])

    def test_not_taken_after_all(self):
        item = self.app.records.add("medicine", "Cetirizine", every="1d")
        self.assertNotIn(self.ask("records.unlog", what="Cetirizine").status, ("approval_required", "succeeded"))
        self.app.records.log(item["id"])
        self.do("records.unlog", what="cetirizine")
        self.assertEqual(self.app.records.log_of(item["id"]), [])

    def test_a_medicine_does_not_become_a_habit(self):
        item = self.app.records.add("medicine", "Cetirizine 10 mg", every="1d")
        self.do("records.log", what="cetirizine", kind="habit")
        self.assertEqual([each["id"] for each in self.app.records.list()], [item["id"]])
        self.assertEqual(len(self.app.records.log_of(item["id"])), 1)

    def test_a_goal(self):
        self.assertNotIn(self.ask("goals.add", title="x", until="yesterday").status, ("approval_required", "succeeded"))
        self.do("goals.add", title="Read 12 books", until="+300d")
        self.assertEqual([(each["title"], each["status"]) for each in self.app.goals.export_data()], [("Read 12 books", "active")])
