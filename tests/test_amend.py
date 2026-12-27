import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from support import make_app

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
        self.do("calendar.cancel", what="team call")
        self.assertEqual(self.titles(), ["Dentist"])
        self.do("undo.last")
        self.assertEqual(sorted(self.titles()), ["Dentist", "Team call"])

    def test_one_of_two_with_the_same_name(self):
        other = self.day + timedelta(days=1)
        self.app.calendar.add_event("Dentist", f"{other}T09:00:00", f"{other}T09:30:00")
        refused = self.ask("calendar.move", what="dentist", time="11:00").error
        self.assertIn("several", refused)
        self.assertIn("09:00", refused)
        moved = self.do("calendar.move", what=f"dentist {other:%A}", time="11:00")["event"]
        self.assertEqual(datetime.fromisoformat(moved["start"]).date(), other)
        self.assertEqual(self.do("calendar.move", what=moved["uid"], time="12:00")["event"]["uid"], moved["uid"])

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
