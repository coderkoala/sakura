"""What models give for a record: other names for a field, an object where text was asked for, remarks that say nothing new."""

import json
import unittest
from datetime import date, timedelta
from unittest import mock

from test_instant import InstantCase

from sakura import records
from sakura.contacts import city_today


class FieldsTests(InstantCase):
    def kept(self, **args):
        done = self.app.executor.execute("records.add", args, actor="user", source="cli")
        self.assertTrue(done.ok, done.error)
        return done.output["item"]["fields"]

    def test_the_forms_that_models_send(self):
        want = {"steps": ["socks", "charger"]}
        for number, args in enumerate(({"fields": {"steps": ["socks", "charger"]}}, {"steps": ["socks", "charger"]}, {"fields": '{"items": ["socks", "charger"]}'}, {"fields": {"list": "socks and charger"}})):
            with self.subTest(args):
                self.assertEqual(self.kept(kind="packing", title=f"Trip {number}", **args), want)
        self.assertEqual(self.kept(kind="owed", title="Ram", fields={"person": "Ram", "direction": "to me", "sum": 5000}), {"who": "Ram", "direction": "to me", "amount": 5000})
        self.assertEqual(self.kept(kind="warranty", title="Drill", due="+2y", fields={"receipt": "in the blue folder", "store": "Himal"}), {"file": "in the blue folder", "shop": "Himal"})

    def test_the_key_of_a_door_is_a_thing(self):
        done = self.app.executor.execute("records.add", {"kind": "key", "title": "Spare key", "fields": {"holder": "Hari"}}, actor="user", source="cli")
        self.assertEqual((done.output["item"]["kind"], done.output["item"]["fields"]), ("item", {"place": "Hari"}))
        done = self.app.executor.execute("records.add", {"kind": "key", "title": "GitHub token"}, actor="user", source="cli")
        self.assertEqual(done.output["item"]["kind"], "key")

    def test_pages_of_a_book(self):
        for value, page in (("+20", 20), ("+15", 35), ("60", 60)):
            done = self.app.executor.execute("records.log", {"what": "Sapiens", "value": value, "kind": "reading"}, actor="user", source="cli")
            self.assertEqual(done.output["item"]["page"], page, done.error)
        self.assertIn("page 60", records.line(self.app.records.list("reading")[0], city_today()))

    def test_a_trip_is_named_with_the_calendar(self):
        day = city_today() + timedelta(days=2)
        self.app.records.add("trip", "Bangkok", fields={"from": day.isoformat(), "until": (day + timedelta(days=3)).isoformat()})
        self.assertIn("Bangkok, a trip", self.answer("what is in my calendar").answer)
        other = self.app.executor.execute("calendar.list", {"from_day": "+20d"}, actor="user", source="cli")
        self.assertNotIn("trips", other.output)

    def test_nothing_is_lost(self):
        self.assertEqual(self.kept(kind="warranty", title="Drill", due="+2y", fields={"colour": "green"}), {"note": "colour: green"})
        self.assertEqual(self.kept(kind="task", title="Renew the licence", note="bring two photos"), {"note": "bring two photos"})
        refused = self.app.executor.execute("records.add", {"kind": "owed", "title": "Ram", "fields": "{not json"}, actor="model", source="model")
        self.assertEqual(refused.status, "denied")

    def test_a_remark_that_repeats_the_record_goes(self):
        today = city_today()
        for args in ({"kind": "owed", "title": "Ram", "fields": {"who": "Ram", "direction": "to me", "amount": 5000}, "note": f"Lent Ram five thousand rupees on {today:%A} {today.day} {today:%B}."},
                     {"kind": "packing", "title": "Pokhara packing list", "fields": {"steps": ["socks"]}, "note": "Packing list for Pokhara"},
                     {"kind": "task", "title": "Renew licence", "due": f"{(today + timedelta(days=9)).isoformat()}", "note": f"Renew before {(today + timedelta(days=9)).isoformat()}"}):
            self.assertNotIn("note", self.kept(**args))
        with mock.patch.object(records, "city_today", return_value=today):
            args = {"kind": "task", "title": "Renew licence", "due": "2030-01-10", "note": "before the tenth. Bring two photos"}
            once = records._as_meant(args)
            self.assertEqual(json.loads(once["fields"]), {"note": "Bring two photos"})
            self.assertEqual(records._as_meant(once), once, "a yes is for the same thing when it is looked at again")

    def test_the_coming_january_and_not_the_last(self):
        with mock.patch.object(records, "city_today", return_value=date(2026, 12, 28)):
            trip = records._as_meant({"kind": "trip", "title": "Bangkok", "due": "2026-01-10", "fields": '{"from": "2026-01-10", "until": "2026-01-17"}'})
            self.assertEqual((trip["due"], json.loads(trip["fields"])), ("2027-01-10", {"from": "2027-01-10", "until": "2027-01-17"}))
            over_new_year = records._as_meant({"kind": "trip", "title": "Home", "fields": '{"from": "2026-12-30", "until": "2026-01-04"}'})
            self.assertEqual(json.loads(over_new_year["fields"]), {"from": "2026-12-30", "until": "2027-01-04"})
            for due in ("2026-12-01", "2026-09-01", "tomorrow", "2027-03-01"):
                self.assertEqual(records._as_meant({"kind": "task", "title": "x", "due": due})["due"], due)

    def test_a_change_by_another_name(self):
        self.app.records.add("warranty", "Drill", due="+2y")
        done = self.app.executor.execute("records.edit", {"what": "Drill", "fields": {"receipt": "in the red folder"}}, actor="user", source="cli")
        self.assertEqual(done.output["item"]["fields"], {"file": "in the red folder"}, done.error)


if __name__ == "__main__":
    unittest.main()
