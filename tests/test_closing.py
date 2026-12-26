import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import closing
from sakura.dues import deadlines
from sakura.journeys_cli import put_off_while_ill
from sakura.records import RecordError, parse_day
from sakura.rules import _belongs
from sakura.upkeep import dash, dash_lines

TODAY = date(2026, 12, 27)  # a Sunday
NOW = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)


class ClosingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.ctx = self.app.executor.context()

    def spend(self, amount, note, on):
        self.app.captures.insert_expense_normalized({"capture_id": None, "amount": amount, "currency": "NPR", "note": note, "spent_on": on, "source": "cli", "created_at": NOW.isoformat()})

    def test_weekdays(self):
        self.assertEqual([parse_day(each, TODAY).isoformat() for each in ("friday", "sunday", "next monday")], ["2027-01-01", "2027-01-03", "2026-12-28"])

    def test_time_for_a_task(self):
        zone = self.app.calendar.zone(None)[0]
        begin = datetime(2026, 12, 28, 9, 0, tzinfo=zone)
        self.app.calendar.add_event("Long meeting", begin.isoformat(), begin.replace(hour=16, minute=20).isoformat())
        now = datetime(2026, 12, 27, 18, 0, tzinfo=zone)
        found = closing.slots(self.ctx, 30, date(2027, 1, 3), TODAY, now)
        self.assertEqual([each["start"][:16] for each in found], ["2026-12-28T16:30", "2026-12-29T09:00", "2026-12-30T09:00"])
        self.assertEqual([each["start"][:10] for each in closing.slots(self.ctx, 60, date(2026, 12, 28), TODAY, now)], [])
        friday = datetime(2027, 1, 1, 18, 0, tzinfo=zone)
        self.assertEqual(closing.slots(self.ctx, 30, date(2027, 1, 2), date(2027, 1, 1), friday), [], "Saturday is free")
        for minutes, by in ((1, TODAY), (30, date(2026, 1, 1))):
            with self.assertRaises(RecordError):
                closing.slots(self.ctx, minutes, by, TODAY, now)

    def test_a_page_for_the_journal(self):
        task = self.app.records.add("task", "Paint the door", today=TODAY)
        self.app.records.log(task["id"], on=TODAY.isoformat(), today=TODAY)
        self.spend("300", "brushes", TODAY.isoformat())
        page = closing.journal_page(self.ctx, TODAY)
        self.assertRegex(page, r"Finished: Paint the door.*\n(?s:.*)Spent: 300 NPR brushes")
        self.assertEqual((closing.journal_page(self.ctx, date(2020, 1, 1)), self.app.records.list("journal")), ("", []))

    def test_birthdays(self):
        for name, day in (("Asha Rai", "12-30"), ("Bina", "02-29"), ("Chet", "12-26"), ("Dev", None)):
            self.app.contacts.add(name, birthday=day, emails=[f"{name.split()[0].lower()}@example.org"])
        self.assertEqual([(each["name"], each["day"]) for each in closing.birthdays(self.ctx, TODAY, 90)], [("Asha Rai", "2026-12-30"), ("Bina", "2027-02-28")])
        self.assertEqual([each["text"] for each in deadlines(self.ctx, TODAY, 5)], ["birthday of Asha Rai"])
        draft = closing.birthday_letter(self.app, "Asha")
        self.assertEqual((draft["to"], draft["subject"]), (["asha@example.org"], "Happy birthday, Asha"))

    def test_the_month_in_money(self):
        for each in (("900", "momo", "2026-11-05"), ("400", "momo", "2026-10-05"), ("50", "bus", "2026-12-03"), ("70", "bus", "2026-11-29"), ("20", "bus", "2026-11-02")):
            self.spend(*each)
        self.app.records.add("subscription", "Films", fields={"amount": "10000", "currency": "NPR"}, due="2027-01-05", today=TODAY)
        last = closing.month_review(self.ctx, None, TODAY)
        self.assertEqual((last["from"], last["to"], last["sums"]["NPR"]["now"], last["sums"]["NPR"]["before"]), ("2026-11-01", "2026-11-30", "990", "400"))
        this = closing.month_review(self.ctx, "2026-12", TODAY)
        self.assertEqual((this["to"], this["sums"]["NPR"]["now"], this["sums"]["NPR"]["before"]), ("2026-12-27", "50", "920"), "the same days of the month before")
        self.assertIn("  Films: 1,20,000 NPR", closing.month_lines(last))
        with self.assertRaises(RecordError):
            closing.month_review(self.ctx, "2026-13", TODAY)

    def test_what_went_out(self):
        put = "INSERT INTO execution_records(capability_id, args_json, actor, source, policy_decision, approval_id, started_at, finished_at, status, prev_hash, record_hash) VALUES(?,?,'user','cli','allow',?,?,?,?,'','')"
        for name, approval, status in (("remote.web.deploy", "a1", "succeeded"), ("remote.web.status", None, "succeeded"), ("remote.db.migrate", "a2", "verification_failed"), ("remote.web.deploy", "a3", "approval_required")):
            self.app.db.conn.execute(put, (name, '{"ref": "abc1234"}', approval, NOW.isoformat(), NOW.isoformat(), status))
        self.assertEqual(sorted((each["host"], each["what"], each["status"]) for each in closing.deploys(self.ctx, TODAY)), [("db", "migrate abc1234", "verification_failed"), ("web", "deploy abc1234", "succeeded")])
        self.assertEqual(len(closing.deploys(self.ctx, TODAY, host="web")), 1)

    def test_other_computers_on_the_one_screen(self):
        def say():
            return "\n".join(dash_lines(dash(self.ctx, datetime.now(timezone.utc))))
        self.assertNotIn("Other computers", say())
        hosts = [{"name": "web", "verdict": "ok", "findings": []}, {"name": "db", "verdict": "warning", "findings": ["low memory"]}]
        for ago, rows in ((9, hosts), (3, hosts), (0, hosts[:1])):
            at = (datetime.now(timezone.utc) - timedelta(days=ago)).isoformat()
            self.app.db.conn.execute("INSERT INTO jobs(id, kind, payload_json, state, created_at, updated_at, finished_at, result_json) VALUES(?, 'capability', ?, 'scheduled', ?, ?, ?, ?)",
                                     (f"job{ago}", json.dumps({"capability_id": "remote.fleet"}), at, at, at, json.dumps({"hosts": rows})))
            self.assertIn({9: "9 days ago: db: low memory", 3: "3 days ago: db: low memory", 0: "today: all 1 are all right"}[ago], say())

    def test_ill_and_a_new_file(self):
        for kind, due in (("task", "2026-12-28"), ("task", "2027-01-20"), ("bill", "2026-12-28")):
            self.app.records.add(kind, f"{kind} {due}", due=due, today=TODAY)
        self.assertEqual(put_off_while_ill(self.app, "2026-12-29", TODAY, move=False), ["task 2026-12-28"])
        self.assertEqual(self.app.records.get(1, TODAY)["next_due"], "2026-12-28")
        put_off_while_ill(self.app, "2026-12-29", TODAY, move=True)
        self.assertEqual([self.app.records.get(number, TODAY)["next_due"] for number in (1, 2, 3)], ["2026-12-30", "2027-01-20", "2026-12-28"])
        paper = self.tmp / "Invoice shop.txt"
        paper.write_text("Invoice, total 500")
        with mock.patch.dict("os.environ", {"HOME": str(self.tmp / "home")}):
            self.assertIn(f"sakura file '{paper}'", _belongs(self.app, {"kind": "new", "path": str(paper)}))
            self.assertEqual([_belongs(self.app, each) for each in ({"kind": "missing", "path": str(paper)}, {"kind": "new", "path": "/none"})], ["", ""])


if __name__ == "__main__":
    unittest.main()
