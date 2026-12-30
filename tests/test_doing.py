import contextlib
import os
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app

from sakura import doing
from sakura.capabilities import CapabilityError
from sakura.gateway_render import can_go_back
from sakura.contacts import city_today
from sakura.context import local_times
from sakura.doing import last_time_of
from sakura.dues import last_time
from sakura.jobs import JobError, next_month, next_time, parse_when
from sakura.knowledge import gather, is_example
from sakura.phonebox import board, open_folder
from sakura.records import RecordError, parse_day
from sakura.said import reminder


class WeekdayTests(unittest.TestCase):
    def test_a_weekday_reminder_leaves_out_the_weekend(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.closing(make_app(Path(folder).resolve())) as app:
            context = app.executor.context()
            saturday = datetime.now().astimezone().replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1)
            while saturday.weekday() != 5:
                saturday += timedelta(days=1)
            due = datetime.fromisoformat(doing._due({"when": saturday.isoformat(), "every": "weekday"})).astimezone()
            self.assertEqual((due.weekday(), due.hour), (0, 9))
            result = app.executor.execute("reminder.set", {"message": "Stretch", "when": saturday.isoformat(), "every": "weekday"}, actor="user", source="cli", ctx=context)
            self.assertEqual(result.status, "succeeded", result.error)
            self.assertEqual([each["every"] for each in doing._coming(context)], ["weekday"])
            moved = app.executor.execute("reminder.move", {"what": "stretch", "when": (saturday + timedelta(days=3)).isoformat()}, actor="user", source="cli", ctx=context)
            self.assertEqual((moved.status, doing._coming(context)[0]["every"]), ("succeeded", "weekday"), moved.error)
            # A Friday that is done is followed by Monday.
            now = datetime.now().astimezone()
            friday = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=(now.weekday() - 4) % 7)
            job = doing._coming(context)[0]["id"]
            app.db.conn.execute("UPDATE jobs SET due_at = ? WHERE id = ?", (friday.astimezone(timezone.utc).isoformat(timespec="seconds"), job))
            app.jobs._finish_job(job, "succeeded", 0, {}, None, None)
            after = datetime.fromisoformat(app.jobs.get(job)["due_at"]).astimezone()
            self.assertTrue(after > now and after.weekday() < 5, after)


class MonthlyTests(unittest.TestCase):
    def test_the_same_day_of_each_month(self):
        at = lambda *when: datetime(*when).astimezone()
        self.assertEqual(next_month(at(2027, 1, 31, 9), 31), at(2027, 2, 28, 9))
        self.assertEqual(next_month(at(2027, 2, 28, 9), 31), at(2027, 3, 31, 9))
        self.assertEqual(next_month(at(2027, 12, 1, 9), 1), at(2028, 1, 1, 9))
        self.assertEqual(next_month(at(2027, 3, 5, 9), 5, 12), at(2028, 3, 5, 9))
        self.assertEqual(next_month(at(2028, 2, 29, 9), 29, 12), at(2029, 2, 28, 9))

    def test_a_monthly_reminder(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.closing(make_app(Path(folder).resolve())) as app:
            context, now = app.executor.context(), datetime.now().astimezone()
            first = next_month(now.replace(day=1, hour=9, minute=0, second=0, microsecond=0), 1).astimezone()
            done = app.executor.execute("reminder.set", {"message": "Pay rent", "when": first.isoformat(), "every": "month"}, actor="user", source="cli", ctx=context)
            self.assertEqual((done.status, [each["every"] for each in doing._coming(context)]), ("succeeded", ["month"]), done.error)
            past = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            app.db.conn.execute("UPDATE jobs SET due_at = ? WHERE id = ?", (past.astimezone(timezone.utc).isoformat(timespec="seconds"), done.output["id"]))
            app.jobs._finish_job(done.output["id"], "succeeded", 0, {}, None, None)
            self.assertEqual(datetime.fromisoformat(app.jobs.get(done.output["id"])["due_at"]), next_month(past, 1))


class DoingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        patch = mock.patch.dict("os.environ", {"HOME": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def ask(self, tool, /, **args):
        return self.app.executor.execute(tool, args, actor="model", source="cli")

    def do(self, tool, /, **args):
        first = self.ask(tool, **args)
        self.assertEqual(first.status, "approval_required", (tool, first.status, getattr(first, "error", "")))
        self.app.approvals.approve(first.approval_id, first.args_digest)
        done = self.app.executor.execute(tool, args, actor="model", source="cli", approval_id=first.approval_id)
        self.assertEqual(done.status, "succeeded", (tool, done.error))
        return done.output

    def test_nothing_without_approval(self):
        self.app.records.add("subscription", "Films", due="+9d")
        open_folder(self.app.db, str(self.tmp / "Phone"))
        for name, args in (("reminder.set", {"message": "x", "when": "tomorrow 9am"}), ("money.spent", {"amount": "5", "what": "tea"}), ("todo.board_add", {"what": "milk", "name": "Shopping"}), ("records.close", {"what": "Films"})):
            self.assertEqual(self.ask(name, **args).status, "approval_required", name)
        self.assertEqual((self.app.jobs.list("scheduled"), self.app.captures.expenses(), len(self.app.records.list("subscription")), list((self.tmp / "Phone" / "Lists").iterdir())), ([], [], 1, []))

    def coming(self):
        return [each for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder"]

    def test_not_on_friday_though(self):
        self.do("reminder.set", message="Wake up", when="7am", every="weekday", alarm=True)
        asked = self.ask("reminder.move", what="wake up", every="mon,tue,wed,thu")
        self.assertRegex(self.app.approvals.get(asked.approval_id)["preview"]["effect"], r"^change 'Wake up', which comes every weekday, to every Monday, Tuesday, Wednesday and Thursday, next on ")
        self.do("reminder.move", what="wake up", every="mon,tue,wed,thu")
        [only] = self.coming()
        self.assertEqual((only["payload"]["days"], only["payload"]["alarm"], "workdays" in only["payload"]), ([0, 1, 2, 3], True, False))
        due, seen = datetime.fromisoformat(only["due_at"]), []
        for _ in range(8):
            seen.append((due.astimezone().weekday(), due.astimezone().hour))
            due = next_time(due, only["interval_seconds"], only["payload"])
        self.assertEqual((set(seen), len(seen)), ({(0, 7), (1, 7), (2, 7), (3, 7)}, 8))
        self.do("reminder.move", what="wake up", when="8am")
        [moved] = self.coming()
        self.assertEqual((moved["payload"]["days"], datetime.fromisoformat(moved["due_at"]).astimezone().hour), ([0, 1, 2, 3], 8), "the days stay")
        self.assertIn("Monday, Tuesday, Wednesday and Thursday", str(self.ask("reminder.list").output))
        self.do("reminder.move", what="wake up", every="weekday")
        self.assertTrue(self.coming()[0]["payload"]["workdays"])
        for wrong in ({"what": "wake up"}, {"what": "wake up", "every": "day", "only": "next"}):
            self.assertNotEqual(self.ask("reminder.move", **wrong).status, "approval_required", wrong)
        self.assertEqual(self.ask("reminder.set", message="x", when="7am", every="now and then").status, "invalid_arguments")
        self.do("reminder.set", message="gym", when="6pm", every="monday, thursday")
        self.assertEqual([each["payload"]["days"] for each in self.coming() if each["payload"]["message"] == "gym"], [[0, 3]])

    def test_days_are_said_shortly(self):
        for every, said in (("week", "week"), ("mon,tue,wed,thu,fri", "weekday"), ("mon,tue,wed,thu,fri,sat", "day except Sunday"), ("sun", "Sunday"), ("friday and monday", "Monday and Friday")):
            self.assertEqual(doing.often(every), said)

    def test_one_time_of_a_reminder_that_repeats(self):
        self.do("reminder.set", message="stretch", when="tomorrow 9am", every="weekday")
        first = self.coming()[0]
        skipped = self.do("reminder.cancel", what="stretch", only="next")
        [left] = self.coming()
        self.assertEqual(self.ask("reminder.cancel", what="stretch", only="saturday").status, "denied")  # it does not come then
        due, old = (datetime.fromisoformat(each["due_at"]).astimezone() for each in (left, first))
        self.assertGreater(due, old)
        self.assertLess(due.weekday(), 5)
        self.assertEqual((due.hour, left["payload"].get("workdays"), left["interval_seconds"], skipped["next"]), (9, True, 86400, left["due_at"]))
        later = old + timedelta(days=8)
        moved = self.do("reminder.move", what="stretch", when=f"{later:%Y-%m-%d} 11:00", only="next")
        once, series = sorted(self.coming(), key=lambda each: each["interval_seconds"] or 0)
        self.assertEqual((once["interval_seconds"], once["due_at"], series["due_at"], series["payload"].get("workdays")), (None, moved["at"], moved["then"], True))
        self.assertEqual(self.ask("reminder.cancel", what="stretch").status, "denied")  # two fit now

    def test_a_later_time_is_left_out_on_its_day(self):
        self.do("reminder.set", message="run", when="tomorrow 7am", every="day")
        first = datetime.fromisoformat(self.coming()[0]["due_at"])
        skipped = self.do("reminder.cancel", what="run", only=f"{(first + timedelta(days=2)).astimezone():%Y-%m-%d}")
        self.assertEqual((skipped["skipped"], skipped["next"]), ((first + timedelta(days=2)).isoformat(timespec="seconds"), first.isoformat(timespec="seconds")))
        [left] = self.coming()
        times, due = [], first
        for _ in range(3):
            due = next_time(due, left["interval_seconds"], left["payload"])
            times.append((due - first).days)
        self.assertEqual(times, [1, 3, 4])
        self.do("reminder.move", what="run", when="tomorrow 7:30")  # all of it, and the day that is left out stays out
        [left] = self.coming()
        first += timedelta(minutes=30)
        self.assertEqual([left["due_at"], left["payload"]["skip"]], [each.isoformat(timespec="seconds") for each in (first,)] + [[(first + timedelta(days=2)).isoformat(timespec="seconds")]])
        self.do("reminder.move", what="run", when=f"{(first + timedelta(days=1)).astimezone():%Y-%m-%d} 08:00", only=f"{(first + timedelta(days=1)).astimezone():%Y-%m-%d}")
        series = next(each for each in self.coming() if each["interval_seconds"])
        self.assertEqual((next_time(first, series["interval_seconds"], series["payload"]) - first).days, 3)
        once = next(each for each in self.coming() if not each["interval_seconds"])
        self.assertEqual(len(self.do("reminder.cancel", what=once["id"])["still_set"]), 1)

    def test_every_reminder_that_fits_is_cancelled_at_once(self):
        self.do("reminder.set", message="run", when="tomorrow 7am", every="day")
        self.do("reminder.set", message="run in the park", when="tomorrow 8pm")
        self.do("reminder.set", message="call Hari", when="tomorrow 9am")
        self.assertEqual(self.ask("reminder.cancel", what="run").status, "denied")
        self.assertEqual(self.ask("reminder.cancel", what="run", all=True, only="tomorrow").status, "denied")
        effect = self.ask("reminder.cancel", what="run", all=True).preview["effect"]
        for part in ("2 reminders", "'run' with all its times, every day", "'run in the park' of"):
            self.assertIn(part, effect)
        self.assertEqual(len(self.do("reminder.cancel", what="run", all=True)["cancelled"]), 2)
        self.assertEqual([each["payload"]["message"] for each in self.coming()], ["call Hari"])
        self.do("undo.last")
        self.assertEqual(len(self.coming()), 3)
        for number in range(6):
            self.do("reminder.set", message=f"stretch part {number}", when="tomorrow 9am")
        self.assertEqual(self.ask("reminder.cancel", what="stretch", all=True).status, "denied")
        self.assertEqual(self.ask("reminder.cancel", what="all my reminders", all=True).status, "denied")

    def test_two_of_the_same_name_are_told_apart_by_their_day(self):
        first, second = (datetime.now().astimezone() + timedelta(days=days) for days in (3, 4))
        for day in (first, second):
            self.do("reminder.set", message="Haircut in an hour", when=f"{day:%Y-%m-%d} 10:00")
        self.assertEqual(self.ask("reminder.cancel", what="haircut").status, "denied")
        moved = self.do("reminder.move", what=f"{second:%A}'s haircut", when="11am")
        self.assertEqual(datetime.fromisoformat(moved["at"]).astimezone().date(), second.date())
        self.do("reminder.cancel", what=f"haircut on {first:%A} at 10:00")
        self.assertEqual([each["due_at"] for each in self.coming()], [moved["at"]])
        self.assertEqual(self.ask("reminder.cancel", what="haircut yesterday").status, "denied")

    def test_a_time_alone_keeps_the_day(self):
        day = datetime.now().astimezone() + timedelta(days=5)
        self.do("reminder.set", message="call the bank", when=f"{day:%Y-%m-%d} 10:00")
        for when, clock in (("9am", (9, 0)), ("at 23:59", (23, 59)), ("2 pm", (14, 0))):
            moved = datetime.fromisoformat(self.do("reminder.move", what="bank", when=when)["at"]).astimezone()
            self.assertEqual((moved.date(), (moved.hour, moved.minute)), (day.date(), clock), when)
        self.do("reminder.cancel", what="bank")
        self.do("reminder.set", message="run", when=f"{day:%Y-%m-%d} 07:00", every="day")
        moved = self.do("reminder.move", what="run", when="8am", only=f"{day + timedelta(days=1):%Y-%m-%d}")
        self.assertEqual((datetime.fromisoformat(moved["at"]).astimezone().date(), datetime.fromisoformat(moved["then"]).astimezone().date()), ((day + timedelta(days=1)).date(), day.date()))

    def test_the_day_of_the_month_stays_after_one_is_skipped(self):
        first = datetime.now().astimezone().replace(year=datetime.now().year + 1, month=1, day=31, hour=9, minute=0, second=0, microsecond=0)
        self.do("reminder.set", message="pay the rent", when=f"{first:%Y-%m-%d %H:%M}", every="month")
        self.do("reminder.cancel", what="rent", only="next")
        [left] = self.coming()
        self.assertEqual((left["payload"]["month_day"], datetime.fromisoformat(left["due_at"]).astimezone().month), (31, 2))

    def test_the_question_says_whether_all_times_are_meant(self):
        self.do("reminder.set", message="stretch", when="tomorrow 9am", every="day")
        effects = [(asked.preview or {})["effect"] for asked in (self.ask("reminder.cancel", what="stretch"), self.ask("reminder.cancel", what="stretch", only="next"))]
        self.assertIn("with all its times, every day", effects[0])
        self.assertIn("only this one time", effects[1])
        self.do("reminder.cancel", what="stretch")
        self.assertEqual(self.coming(), [])
        self.do("reminder.set", message="call Hari", when="tomorrow 9am")
        self.do("reminder.cancel", what="Hari", only="next")  # it comes once anyway
        self.assertEqual(self.coming(), [])

    def test_the_grocery_list_is_the_shopping_list(self):
        open_folder(self.app.db, str(self.tmp / "Phone"))
        self.do("todo.board_add", what="milk", name="Shopping")
        self.assertEqual(self.do("todo.board_add", what="eggs", name="grocery")["name"], "Shopping")
        self.assertEqual(self.ask("todo.board", name="the grocery list").output["open"], ["milk", "eggs"])
        self.assertEqual(self.ask("todo.board", name="films").status, "failed")
        self.do("todo.board_add", what="flour", name="Groceries")  # still the same one
        self.assertEqual([each.name for each in (self.tmp / "Phone" / "Lists").iterdir()], ["Shopping.txt"])

    def test_a_reminder_of_the_same_day_about_the_same_is_named(self):
        self.do("reminder.set", message="Haircut on Friday", when="tomorrow 10am")
        self.do("reminder.set", message="Water the plants", when="tomorrow 10am")
        for message, when, known in (("Haircut on Friday at noon", "tomorrow 11am", 1), ("Haircut", "+72h", 0), ("Call mum", "tomorrow 11am", 0)):
            args = {"message": message, "when": when}
            asked = self.app.executor.execute("reminder.set", args, actor="model", source="model")
            self.assertEqual("Haircut on Friday" in asked.preview.get("already set", ""), bool(known), message)
            self.app.approvals.approve(asked.approval_id, asked.args_digest)
            done = self.app.executor.execute("reminder.set", args, actor="model", source="model", approval_id=asked.approval_id)
            self.assertEqual(len(done.output.get("also_set", [])), known, message)

    def test_contacts_edit_begins_a_contact_when_the_name_is_new(self):
        out = self.do("contacts.edit", who="Asha", field="phone", value="9841000000")
        self.assertTrue(out["made"])
        self.assertEqual((out["name"], out["new"]["phones"]), ("Asha", ["9841000000"]))
        card = self.app.contacts.resolve("Asha")
        self.assertEqual(card["phones"], ["9841000000"])
        # A second detail now edits the same contact, not a new one.
        self.do("contacts.edit", who="Asha", field="email", value="asha@example.org")
        self.assertEqual(len(self.app.contacts.list()), 1)
        self.assertEqual(self.app.contacts.resolve("Asha")["emails"], ["asha@example.org"])
        renamed = self.ask("contacts.edit", who="Nobody", field="name", value="Someone")
        self.assertNotEqual(renamed.status, "approval_required")
        self.assertIn("no such contact", renamed.error or "")

    def test_a_shopping_list_works_before_any_phone_folder(self):
        from sakura.phonebox import _local_boards, board, folder
        self.assertIsNone(folder(self.app.db))
        self.do("todo.board_add", what="milk", name="Shopping")
        self.do("todo.board_add", what="eggs", name="Shopping")
        self.assertEqual(self.ask("todo.board", name="shopping").output["open"], ["milk", "eggs"])
        self.assertTrue((_local_boards(self.app.db) / "Shopping.txt").is_file())
        # When a phone folder is named later, the list moves there and keeps showing.
        open_folder(self.app.db, str(self.tmp / "Phone"))
        self.assertEqual(board(self.app, "Shopping")["open"], ["milk", "eggs"])
        self.assertTrue((self.tmp / "Phone" / "Lists" / "Shopping.txt").is_file())
        self.assertFalse((_local_boards(self.app.db) / "Shopping.txt").exists())
        # Ticking off works too, and the list name may be left out when there is only one.
        self.do("todo.board_done", what="milk")
        again = board(self.app, "Shopping")
        self.assertEqual((again["open"], again["done"]), (["eggs"], ["milk"]))
        self.do("todo.board_add", what="tea", name="Shopping")
        self.assertIn("tick everything off Shopping: eggs, tea", str(self.ask("todo.board_done", what="everything").preview))
        self.assertEqual(self.do("todo.board_done", what="everything")["open"], [])
        self.do("undo.last")
        self.assertEqual(board(self.app, "Shopping")["open"], ["eggs", "tea"])
        self.do("todo.board_add", what="All", name="Shopping")
        self.do("todo.board_done", what="all")
        self.assertEqual(board(self.app, "Shopping")["open"], ["eggs", "tea"], "something that is called so")

    def test_each_does_what_was_shown(self):
        self.do("reminder.set", message="call mum", when="tomorrow 7pm")
        self.assertEqual([(each["kind"], each["payload"]["message"]) for each in self.app.jobs.list("scheduled")], [("reminder", "call mum")])
        spent = self.do("money.spent", amount="1,350", what="taxi", day="yesterday")["expense"]
        self.assertEqual((spent["amount"], spent["currency"], spent["spent_on"]), ("1350", "NPR", (city_today() - timedelta(days=1)).isoformat()))
        self.app.captures.drop_expense(spent["id"])
        self.assertEqual(self.app.captures.expenses(), [])
        open_folder(self.app.db, str(self.tmp / "Phone"))
        self.do("todo.board_add", what="milk powder", name="Shopping")
        self.assertEqual(self.ask("todo.board", name="shopping").output["open"], ["milk powder"])
        self.assertEqual(board(self.app, "Shopping")["open"], ["milk powder"])
        self.app.records.add("subscription", "Films", due="+9d", fields={"cancel": "films.example/account"})
        self.assertEqual(self.do("records.close", what="Films")["cancel"], "films.example/account")
        self.assertEqual(self.app.records.list("subscription"), [])

    def test_reminders_are_moved_and_cancelled(self):
        for message in ("call the plumber", "call mum"):
            self.do("reminder.set", message=message, when="+5h")
        for name, args in (("reminder.cancel", {}), ("reminder.move", {"when": "tomorrow 9am"})):
            for what in ("call", "dentist", "the"):
                self.assertNotIn(self.ask(name, what=what, **args).status, ("approval_required", "succeeded"), what)
        self.assertNotIn(self.ask("reminder.move", what="mum", when="2020-01-01 09:00").status, ("approval_required", "succeeded"))
        self.do("reminder.move", what="the plumber", when="tomorrow 9am")
        rows = self.ask("reminder.list").output["items"]
        self.assertEqual(sorted(each["message"] for each in rows), ["call mum", "call the plumber"])
        self.app.jobs.submit_reminder("take vitamin", due_at="+3h", interval_seconds=86400, phone=True)
        self.do("reminder.move", what="vitamin", when="tomorrow 7am")
        job = next(each for each in self.app.jobs.list("scheduled") if each["payload"]["message"] == "take vitamin")
        self.assertEqual((job["interval_seconds"], job["payload"]["phone"]), (86400, True))
        self.do("reminder.cancel", what="vitamin")
        self.do("reminder.cancel", what="plumber reminder")
        self.assertEqual([each["message"] for each in self.ask("reminder.list").output["items"]], ["call mum"])

    def test_what_is_only_called_so(self):
        self.app.records.add("task", "Fix the gate", due="tomorrow")
        self.assertIn("Fix the gate (task, due ", str(self.ask("lookup.find", query="gate").output["results"]))
        self.assertIn("records.edit", self.ask("reminder.move", what="gate", when="tomorrow 9am").error)

    def test_the_model_reads_the_owners_clock(self):
        with mock.patch.dict("os.environ", {"TZ": "Asia/Kathmandu"}):
            time.tzset()
            try:
                self.assertEqual(local_times({"at": "2026-12-27T02:59:00+00:00", "a": ["2026-12-27T02:59:00Z", "said 2026-12-27T02:59:00Z", 3, "2026-12-27"]}),
                                 {"at": "2026-12-27T08:44+05:45", "a": ["2026-12-27T08:44+05:45", "said 2026-12-27T02:59:00Z", 3, "2026-12-27"]})
            finally:
                os.environ.pop("TZ", None)
                time.tzset()

    def test_newest_files(self):
        place = self.tmp / "Downloads"
        (place / "a").mkdir(parents=True)
        for name, age in (("old.pdf", 40), ("bill.pdf", 1), ("a/new.PDF", 0), ("x.zip", 0), (".hidden.pdf", 0), ("id_rsa", 0)):
            (place / name).write_text("x")
            os.utime(place / name, (time.time() - age * 86400 - 60,) * 2)
        self.assertEqual([each["name"] for each in self.ask("files.recent", ending="pdf").output["items"]], ["new.PDF", "bill.pdf"])
        self.assertEqual([each["name"] for each in self.ask("files.recent", ending=".pdf", words="old", days=60).output["items"]], ["old.pdf"])
        self.assertNotIn("id_rsa", str(self.ask("files.recent").output))
        self.assertEqual(self.ask("files.recent", folder="Pictures").output["items"], [])
        self.assertIn("new.PDF", [each["name"] for each in self.ask("files.recent", folder="all").output["items"]])
        self.assertNotIn("id_rsa", str(self.ask("files.recent", folder="all").output))
        self.assertNotEqual(self.ask("files.recent", folder="../.ssh").status, "succeeded")

    def test_times_as_people_say_them(self):
        now = datetime(2026, 12, 27, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=45)))  # a Sunday
        for text, want in (("friday 9am", "2027-01-01 09:00"), ("on monday at 18:30", "2026-12-28 18:30"), ("next sunday", "2027-01-03 09:00"), ("tomorrow", "2026-12-28 09:00"),
                           ("tomorrow morning", "2026-12-28 08:00"), ("tonight", "2026-12-27 20:00"), ("tonight at 9", "2026-12-27 21:00"), ("this evening", "2026-12-27 18:00"),
                           ("day after tomorrow 12am", "2026-12-29 00:00"), ("tomorrow 9", "2026-12-28 09:00"), ("tomorrow in the evening", "2026-12-28 18:00"),
                           ("at 22:00", "2026-12-27 22:00"), ("9am", "2026-12-28 09:00"), ("9:30", "2026-12-28 09:30"), ("today 18:15", "2026-12-27 18:15")):
            self.assertEqual(datetime.fromisoformat(parse_when(text, now)).astimezone(now.tzinfo).strftime("%Y-%m-%d %H:%M"), want, text)
        for text in ("today", "9", "friday 25:00", "friday 13pm", "someday", "on", "at"):
            with self.assertRaises(JobError, msg=text):
                parse_when(text, now)

    def test_days_behind(self):
        for text, day in (("-2d", date(2026, 12, 25)), ("3 days ago", date(2026, 12, 24)), ("1 month ago", date(2026, 11, 27)), ("- 1w", date(2026, 12, 20))):
            self.assertEqual(parse_day(text, date(2026, 12, 27)), day)

    def test_changes(self):
        task = self.app.records.add("task", "Fix the gate", due="+1d")
        self.do("records.edit", what="gate", due="monday")
        moved = date.fromisoformat(self.app.records.get(task["id"])["next_due"])
        self.assertEqual((moved.weekday(), moved > city_today()), (0, True))
        self.app.records.add("bill", "Internet", fields={"amount": 1500, "currency": "NPR"}, due="+3d")
        self.do("records.edit", what="Internet", fields='{"amount": 1600}')
        self.assertEqual(self.app.records.find("Internet")["fields"], {"amount": 1600, "currency": "NPR"})
        self.app.contacts.add("Asha Rai", phones=["9841000001"], notes="met in Pokhara")
        self.do("contacts.edit", who="Asha", field="phone", value="9851000002")
        self.do("contacts.edit", who="Asha", field="notes", value="likes tea")
        card = self.app.contacts.resolve("Asha")
        self.assertEqual((card["phones"], card["notes"]), (["9851000002", "9841000001"], "met in Pokhara\nlikes tea"))
        self.do("contacts.edit", who="Asha", field="phone", value="9860000003", replace=True)
        self.assertEqual(self.app.contacts.resolve("Asha")["phones"], ["9860000003"])
        for tool, args in (("contacts.edit", {"who": "Asha", "field": "birthday", "value": "soon"}), ("contacts.edit", {"who": "Nobody", "field": "phone", "value": "1"}), ("records.edit", {"what": "gate"}), ("records.edit", {"what": "gate", "fields": "[1]"})):
            self.assertNotIn(self.ask(tool, **args).status, ("approval_required", "succeeded"), (tool, args))

    def test_a_mail_is_only_drafted(self):
        self.app.contacts.add("Asha Rai", emails=["asha@example.org"])
        self.app.contacts.add("Bina")
        self.do("drafts.write", to="Asha", subject="Saturday", body="Hi Asha,\n\nI can't come.")
        self.assertEqual([(each["to"], each["state"]) for each in self.app.drafts.list()], [(["asha@example.org"], "draft")])
        for to in ("Bina", "Nobody"):  # the words are kept, and the owner fills in the address
            asked = self.ask("drafts.write", to=to, subject="x", body="y")
            self.assertIn(f"to {to}, without an address", self.app.approvals.get(asked.approval_id)["preview"]["effect"])
        self.assertNotIn(self.ask("drafts.write", to="a@b@c", subject="x", body="y").status, ("approval_required", "succeeded"))

    def test_a_draft_is_changed_and_not_written_twice(self):
        self.app.contacts.add("Asha Rai", emails=["asha@example.org"])
        self.do("drafts.write", to="Asha", subject="Friday", body="I am late.")
        self.do("drafts.change", body="Dear Asha, I am late. Sorry!")
        self.assertEqual([(each["subject"], each["body"], each["to"]) for each in self.app.drafts.list()], [("Friday", "Dear Asha, I am late. Sorry!", ["asha@example.org"])])
        for args in ({}, {"body": "Dear Asha, I am late. Sorry!"}, {"to": "Nobody"}):
            self.assertNotIn(self.ask("drafts.change", **args).status, ("approval_required", "succeeded"), args)
        self.do("undo.last")
        self.assertEqual(self.app.drafts.list()[0]["body"], "I am late.")

    def test_every_table_can_be_taken_back(self):
        from sakura.undo import KEPT, validate_actions

        for table in KEPT:
            names = [str(row[1]) for row in self.app.db.conn.execute(f"PRAGMA table_info({table})")]
            self.assertTrue(names, table)
            validate_actions([{"kind": "row", "table": table, "id": 1, "before": dict.fromkeys(names), "after": "x"}])

    def test_an_older_change_is_not_taken_back_instead(self):
        self.do("drafts.write", to="a@example.org", subject="Friday", body="I am late.")
        with mock.patch.object(self.app.undo, "record", side_effect=ValueError("no")):
            self.do("drafts.change", body="Sorry!")
        self.assertEqual(self.app.undo.newest_without(), "drafts.change")

    def test_an_event_is_found_by_its_date_and_by_a_line_of_a_listing(self):
        from sakura.amend import _event

        self.app.calendar.add_event("Gym", "2030-01-03T18:00:00", "2030-01-03T19:00:00")
        self.app.calendar.add_event("Gym", "2030-01-08T18:00:00", "2030-01-08T19:00:00")
        ctx = self.app.executor.context()
        for what in ("Gym on 2030-01-03", "Gym, Thursday 3 January 2030, 18:00 to 19:00 [74a282c5debe@sakura.local"):
            self.assertTrue(_event(ctx, what)["start"].startswith("2030-01-03"), what)

    def test_a_medicine_as_it_is_told(self):
        kept = self.do("records.add", kind="medicine", title="Amoxicillin", fields='{"dose": "500 mg", "frequency": "three times a day", "duration": "7 days"}')["item"]["fields"]
        self.assertEqual(kept, {"strength": "500 mg", "times": "three times a day, 7 days"})
        self.assertEqual(self.do("records.add", kind="medicine", title="Iron", fields='{"dose": "2 tablets"}')["item"]["fields"], {"dose": 2})

    def test_a_test_is_no_fact(self):
        for name in ("tests/test_x.py", "tests/brief.md", "src/passport.test.js", "notes.md"):
            path = self.tmp / "project" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("the passport renewal is due 2026-12-30\n")
        found = gather("when is my passport renewal due, what did we decide in the project notes?", cwd=self.tmp / "project")
        self.assertEqual([Path(each["path"]).name for each in found], ["notes.md"])
        self.assertTrue(is_example("/x/tests/brief.md") and not is_example("/x/src/contest.py"))
        self.assertTrue(is_example("/x/docs/bench-results/a.json") and is_example("/x/questions/calc-heldout.json") and not is_example("/x/Documents/plan.md"))

    def test_the_first_entry_begins_the_record(self):
        for value in ("71", "70.5"):
            self.do("records.log", what="Weight", value=value, kind="measure")
        self.assertNotIn(self.ask("records.log", what="I weigh 71 kg", kind="measure").status, ("approval_required", "succeeded"))
        weight = self.app.records.list("measure")
        self.assertEqual((len(weight), weight[0]["latest"], len(self.app.records.log_of(weight[0]["id"]))), (1, 70.5, 2))

    def test_every_tool_for_the_shelf_is_offered(self):
        meant = {each.id for each in self.app.registry.list() if each.on_shelf and not each.id.startswith("numbers.")}
        self.assertEqual(meant - set(self.app.planner.shelf.capabilities), set())

    def test_wrong_values_are_refused_before_approval(self):
        for name, args in (("reminder.set", {"message": "x", "when": "2020-01-01 09:00"}), ("reminder.set", {"message": "x", "when": "soon"}), ("money.spent", {"amount": "-5", "what": "x"}), ("money.spent", {"amount": "NaN", "what": "x"}),
                           ("money.spent", {"amount": "5", "what": "x", "day": "tomorrow"}), ("records.close", {"what": "nothing"}), ("todo.board_add", {"what": "x", "name": "../x"})):
            self.assertNotIn(self.ask(name, **args).status, ("approval_required", "succeeded"), (name, args))

    def test_what_is_on_record_is_found(self):
        self.app.records.add("item", "Passport", fields={"place": "blue drawer"})
        self.app.records.add("fix", "Printer", fields={"error": "offline", "fix": "restart cups"})
        looked = self.app.executor.execute("lookup.find", {"query": "my passport"}, actor="user", source="cli")
        self.assertEqual(looked.status, "succeeded", looked.error)
        found = looked.output["results"]
        self.assertIn("lookup.find", self.app.planner.shelf.offer("where did I put my passport?"))
        self.assertIn("lookup.find", self.app.planner.shelf.offer("मेरो पासपोर्ट कहाँ छ?"))
        self.assertEqual((found[0]["kind"], found[0]["text"]), ("record", "Passport: blue drawer"))
        ctx = self.app.executor.context()
        self.assertIn("restart cups", last_time(ctx, "printer offline", city_today())["notes"][0]["more"])

    def test_this_month_is_the_month(self):
        self.app.captures.insert_expense_normalized({"capture_id": None, "amount": "10", "currency": "NPR", "note": "x", "spent_on": "2026-11-30", "source": "cli", "created_at": "2026-11-30T00:00:00+00:00"})
        with mock.patch("sakura.asks.city_today", lambda: date(2026, 12, 2)):
            output = self.ask("money.month", month="this").output
        self.assertEqual((output["from"], output["to"], SimpleNamespace(**output).sums.get("NPR", {}).get("now", "0")), ("2026-12-01", "2026-12-02", "0"))

    def test_a_contact_is_deleted_for_good(self):
        self.app.contacts.add("Bikash Rai", phones=["9800000001"], notes="Plumber")
        self.app.contacts.add("Asha Rai")
        tool = self.app.registry.get("contacts.remove")
        self.assertIn("for good the contact Bikash Rai, with 9800000001, notes", tool.preview({"who": "Bikash"}, self.app.executor.context())["effect"])
        self.assertFalse(can_go_back(tool, {"who": "Bikash"}, self.app.executor.context()), "undo does not keep what was deleted, so a spoken yes is not enough")
        self.do("contacts.remove", who="Bikash")
        self.assertEqual([each["name"] for each in self.app.contacts.list()], ["Asha Rai"])
        self.assertEqual(self.app.contacts.search("Bikash"), [])
        with self.assertRaisesRegex(CapabilityError, "no contact fits"):
            tool.preview({"who": "Rai Bahadur"}, self.app.executor.context())


if __name__ == "__main__":
    unittest.main()


class EndTests(unittest.TestCase):
    """Reminders that repeat for a while: "every eight hours for five days"."""

    setUp, ask, do, coming = DoingTests.setUp, DoingTests.ask, DoingTests.do, DoingTests.coming

    def last(self, **args):
        due = (datetime.now().astimezone() + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0).isoformat()
        end = last_time_of({"when": due, **args})
        return round((datetime.fromisoformat(end[1]) - datetime.fromisoformat(due)).total_seconds() / 3600)

    def test_the_last_time(self):
        self.assertEqual(self.last(every="8 hours", until="5 days"), 14 * 8)  # fifteen times
        self.assertEqual(self.last(every="hour", until="10 times"), 9)
        self.assertEqual(self.last(every="day", until="1 time"), 0)
        self.assertIsNone(last_time_of({"when": "+1h", "every": "hour"}))
        for args in ({"until": "5 days"}, {"every": "day", "until": "0 days"}, {"every": "day", "until": "2020-01-01"}):
            with self.subTest(args), self.assertRaises((JobError, RecordError)):
                last_time_of({"when": "+1d", **args})

    def test_the_question_tells_the_last_time_and_after_it_nothing_comes(self):
        asked = self.ask("reminder.set", message="Take pill", when="+1h", every="8 hours", until="2 times")
        self.assertIn("for the last time on", str(asked.preview))
        made = self.do("reminder.set", message="Take pill", when="+1h", every="8 hours", until="2 times")
        jobs = self.app.jobs
        for state in ("scheduled", "succeeded"):
            due = datetime.fromisoformat(jobs.get(made["id"])["due_at"])
            with mock.patch("sakura.jobs.datetime", mock.Mock(wraps=datetime, now=lambda zone=None, due=due: (due + timedelta(seconds=5)).astimezone(zone))):
                jobs.run_pending()
            self.assertEqual(jobs.get(made["id"])["state"], state)

    def test_its_last_time_can_be_moved_alone(self):
        made = self.do("reminder.set", message="Take pill", when="tomorrow 9am", every="day", until="1 time")
        moved = self.do("reminder.move", what="pill", only="next", when="10am")
        self.assertNotIn("then", moved)
        self.assertEqual([each["id"] for each in self.coming()], [moved["id"]])
        self.assertEqual(self.app.jobs.get(made["id"])["state"], "cancelled")

    def test_an_end_stays_with_another_time(self):
        self.do("reminder.set", message="Take pill", when="tomorrow 9am", every="day", until="5 days")
        until = self.coming()[0]["payload"]["until"]
        self.do("reminder.move", what="pill", when="10am")
        self.assertEqual(self.coming()[0]["payload"]["until"], until)
        shown = self.app.registry.get("reminder.list").answer_fn(None, {}, self.ask("reminder.list").output)
        self.assertIn(f"every day, until {city_today() + timedelta(days=5):%A %-d %B}", str(shown))

    def test_as_it_is_said(self):
        for text, every, until in (("Remind me to take my pill every eight hours for five days", "8 hours", "5 days"), ("Remind me every day at 8 am to stretch for two weeks", "day", "2 weeks"), ("Remind me every two hours until friday to drink water", "2 hours", "friday")):
            with self.subTest(text):
                found = reminder(text)
                self.assertEqual((found["every"], found["until"]), (every, until))
        self.assertIsNone(reminder("Remind me to call Ram every day at 9 am until January 5th"))
        self.assertNotIn("until", reminder("Remind me every Friday at 5 pm to look for jobs"))
