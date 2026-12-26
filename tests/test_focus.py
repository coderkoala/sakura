import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.focus import FocusError, State, be_quiet, gaps, parse_minutes, plan_day, quiet_until, span, start_timer, stop_timer, time_spent
from sakura.instant import answer_now

DAY = date(2026, 12, 28)  # a Monday
NOW = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)


class FocusCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        zone = mock.patch.object(type(self.app.calendar), "zone", return_value=(timezone.utc, "UTC"))
        for each in (zone, mock.patch("sakura.focus.city_today", return_value=DAY), mock.patch("sakura.records.city_today", return_value=DAY)):
            each.start()
            self.addCleanup(each.stop)

    def event(self, title, start, end, day=DAY):
        self.app.calendar.add_event(summary=title, start=f"{day}T{start}+00:00", end=f"{day}T{end}+00:00")

    def task(self, title, due=None, **fields):
        return self.app.records.add("task", title, fields=fields, due=due, today=DAY)

    def test_minutes(self):
        self.assertEqual([parse_minutes(each) for each in ("25", "25m", "1h", "1h30", "1h 30 min")], [25, 25, 60, 90, 90])
        for wrong in ("", "0", "soon", "-5", "1.5h"):
            with self.assertRaises(FocusError):
                parse_minutes(wrong)
        self.assertEqual([span(each) for each in (5, 60, 90)], ["5 min", "1 h", "1 h 30 min"])

    def test_a_task_is_finished_by_its_entry_and_opened_again_without_it(self):
        self.task("Call the bank", due="tomorrow", minutes=10)
        done = self.app.records.log("call the bank", today=DAY)
        self.assertEqual((done["state"], self.app.records.list("task", today=DAY)), ("closed", []))
        self.assertEqual(self.app.records.unlog(self.app.records.log_of(1)[0]["id"])["state"], "soon")

    def test_what_fits_now(self):
        self.task("Call the bank", minutes=10, context="calls")
        self.task("Write the report", due="today", minutes=120, context="@computer")
        self.task("Buy screws", minutes=15, someday="yes")
        self.task("Renew card", minutes=5, waiting="Asha")
        self.task("Read the contract", minutes=5, **{"from": "2026-12-30"})
        said = str(answer_now(self.app, "what can I do in 15 minutes"))
        self.assertIn("Call the bank", said)
        for title in ("report", "screws", "card", "contract"):
            self.assertNotIn(title, said)
        self.assertIn("Write the report", answer_now(self.app, "show my tasks").lines[0])
        result = self.app.executor.execute("todo.next", {"context": "computer"})
        self.assertEqual([item["title"] for item in result.output["items"]], ["Write the report"])
        self.assertNotIn("Write the report", str([tuple(row) for row in self.app.db.conn.execute("SELECT * FROM execution_records")]))

    def test_the_plan_fits_tasks_around_events(self):
        self.event("Standup", "09:00:00", "12:00:00")
        self.event("Review", "13:00:00", "16:30:00")
        self.assertEqual([(a.hour, b.hour, b.minute) for a, b in gaps(self.app, DAY, NOW)], [(12, 13, 0), (16, 17, 0)])
        self.task("Report", due="today", minutes=45)
        self.task("Slides", due="today", minutes=60)
        self.task("Mail", minutes=15)
        plan = plan_day(self.app, DAY, DAY, NOW)
        self.assertEqual((plan["free_minutes"], plan["needed_minutes"], plan["too_much"]), (90, 105, True))
        self.assertEqual([(each["title"], each["start"][11:16]) for each in plan["blocks"]], [("Report", "12:00"), ("Mail", "12:45")])
        self.assertEqual([each["title"] for each in plan["no_room"]], ["Slides"])
        self.assertEqual(plan_day(self.app, DAY, DAY, NOW + timedelta(hours=10))["free_minutes"], 0)

    def test_too_full_days(self):
        self.event("One", "09:00:00", "11:00:00")
        self.event("Two", "10:30:00", "13:00:00")
        self.event("Three", "13:05:00", "15:00:00")
        self.event("Alone", "09:00:00", "10:00:00", DAY + timedelta(days=1))
        lines = answer_now(self.app, "is my week too full").lines
        self.assertEqual(len(lines), 2)
        for part in ("One and Two overlap at 10:30", "no pause from 09:00 to 15:00", "no half hour for lunch"):
            self.assertIn(part, lines[0])
        self.assertNotIn(";", lines[1])

    def test_timer_time_and_estimates(self):
        self.task("Report", minutes=30, project="Atlas")
        timer = start_timer(self.app, "report", 25, NOW)
        self.assertEqual((timer["title"], timer["project"]), ("Report", "Atlas"))
        with self.assertRaises(FocusError):
            start_timer(self.app, "other", now=NOW)
        done = stop_timer(self.app, now=NOW + timedelta(minutes=50))
        self.assertEqual((done["worked"], done["saved"], self.app.jobs.get(timer["reminder"])["state"]), (50, True, "cancelled"))
        self.app.records.log("1", today=DAY)
        spent = time_spent(self.app, DAY, 7)
        self.assertEqual((spent["minutes"], spent["by_project"], spent["estimates"], spent["takes_times"]),
                         (50, {"Atlas": 50}, [{"title": "Report", "estimated": 30, "worked": 50}], None))
        for title in ("A", "B"):
            item = self.task(title, minutes=30)
            start_timer(self.app, title, now=NOW)
            stop_timer(self.app, now=NOW + timedelta(minutes=65))
            self.app.records.log(item["id"], today=DAY)
        self.assertEqual(time_spent(self.app, DAY, 7)["takes_times"], 2)

    def test_a_forgotten_timer_is_not_believed(self):
        start_timer(self.app, "Garden", now=NOW)
        with self.assertRaises(FocusError):
            stop_timer(self.app, now=NOW + timedelta(hours=30))
        self.assertIsNotNone(State(self.app.db).get("timer"))
        self.assertEqual(stop_timer(self.app, minutes=60, now=NOW + timedelta(hours=30))["worked"], 60)
        start_timer(self.app, "Garden", now=NOW)
        self.assertFalse(stop_timer(self.app, drop=True, now=NOW + timedelta(hours=30))["saved"])
        with self.assertRaises(FocusError):
            stop_timer(self.app)

    def test_quiet_holds_the_popup_and_keeps_the_notification(self):
        def remind():
            self.app.jobs.submit_reminder("stretch")
            with mock.patch.dict("os.environ", {"DISPLAY": ":0"}), mock.patch("sakura.jobs.shutil.which", return_value="/bin/true"), \
                    mock.patch("sakura.jobs.run_process") as popup:
                self.app.jobs.run_pending()
            return popup.call_count
        self.assertEqual(remind(), 1)
        be_quiet(self.app.db, 60)
        self.assertEqual((remind(), len(self.app.jobs.notifications())), (0, 2))
        self.assertIsNone(quiet_until(self.app.db, datetime.now(timezone.utc) + timedelta(minutes=61)))
        State(self.app.db).set("quiet", None)
        start_timer(self.app, "Report", 25)
        self.assertEqual(remind(), 0)
        self.app.data.delete("records", apply=True)
        self.assertIsNone(quiet_until(self.app.db))


if __name__ == "__main__":
    unittest.main()
