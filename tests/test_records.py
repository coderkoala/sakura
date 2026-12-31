import argparse
import io
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.brief import build_daily_brief
from sakura.instant import answer_now
from sakura.records_cli import _cmd_log, _cmd_records
from sakura.records import KINDS, RecordError, parse_day, parse_every, step

DAY = date(2026, 12, 26)


class RecordsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.store = self.app.records
        patches = [mock.patch(f"sakura.{name}.city_today", return_value=DAY) for name in ("records", "records_cli", "brief")]
        patches.append(mock.patch("sakura.records.utc_now", return_value=f"{DAY}T06:00:00+00:00"))  # else a record is made on the day of the test run
        for each in patches:
            each.start()
            self.addCleanup(each.stop)

    def add(self, kind, title, **more):
        return self.store.add(kind, title, today=DAY, **more)

    def log(self, what, value=None, on=None, **more):
        return self.store.log(what, value=value, on=on, today=DAY, **more)

    def test_a_model_adds_no_padding_to_a_note(self):
        from sakura.records import _as_meant, _plain_note

        for note, kept in (("Owner's task, noted Monday 28 December evening.", None), ("Bring the old passport; owner wants it done by January.", "Bring the old passport;"), ("No contact card or birthday date for Asha found locally", None), ("Ask Asha for the colour", "Ask Asha for the colour")):
            with self.subTest(note):
                got = json.loads(_as_meant({"kind": "task", "title": "Renew the passport", "note": note}).get("fields", "{}"))
                self.assertEqual(got.get("note"), kept)
        self.assertEqual(_plain_note({"what": "Slides", "note": "Owner says the slides are done."}), {"what": "Slides"})
        self.assertEqual(_plain_note({"what": "Slides", "note": "sent to Asha"}), {"what": "Slides", "note": "sent to Asha"})

    def test_dates(self):
        self.assertEqual([parse_every(each) for each in ("3d", "2 weeks", "monthly", "1 year")], ["3d", "2w", "1m", "1y"])
        self.assertEqual(step(date(2026, 1, 31), "1m"), date(2026, 2, 28))
        self.assertEqual(step(date(2026, 1, 31), "1m", 2), date(2026, 3, 31))
        self.assertEqual(step(date(2024, 2, 29), "1y"), date(2025, 2, 28))
        self.assertEqual([parse_day(each, DAY).isoformat() for each in ("tomorrow", "+10d", "in 2 weeks", "2027-01-05")],
                         ["2026-12-27", "2027-01-05", "2027-01-09", "2027-01-05"])
        self.assertEqual(parse_day("BS 2083-09-11", DAY), DAY)
        for wrong in ("0d", "soon", "", "5"):
            with self.assertRaises(RecordError):
                parse_every(wrong)
        for wrong in ("2026-02-30", "someday", "+99999y", ""):
            with self.assertRaises(RecordError):
                parse_day(wrong, DAY)

    def test_what_comes_back_after_the_last_time(self):
        self.assertEqual(self.add("routine", "Dentist")["next_due"], DAY.isoformat())
        item = self.log("dentist", on="2026-08-01")
        self.assertEqual((item["next_due"], item["state"]), ("2027-02-01", "later"))
        self.assertEqual(self.log("dentist", on="2026-07-01")["next_due"], "2027-02-01")  # an older visit entered late
        self.assertEqual(self.store.unlog(self.store.log_of(item["id"])[0]["id"])["next_due"], "2027-01-01")

    def test_paying_late_settles_one_month(self):
        self.add("bill", "Internet", fields={"amount": "1,500", "currency": "npr"}, due="2026-10-31")
        self.assertEqual(self.log("internet", 1500)["next_due"], "2026-11-30")
        self.assertEqual(self.log("internet", 1500)["next_due"], "2026-12-31")
        item = self.store.edit(1, due="2027-03-05", today=DAY)
        self.assertEqual((item["next_due"], item["entries"]), ("2027-03-05", 2))
        self.assertEqual(self.log("internet")["next_due"], "2027-04-05")

    def test_streak(self):
        self.add("habit", "Walk")
        for day in ("2026-12-22", "2026-12-24", "2026-12-25"):
            self.log("walk", on=day)
        item = self.store.find("walk", DAY)
        self.assertEqual((item["streak"], item["last_30_days"], item["state"]), (2, 3, "today"))
        self.assertEqual(self.log("walk")["streak"], 3)
        self.assertEqual(self.store.get(1, date(2026, 12, 28))["streak"], 0)

    def test_medicine_stock(self):
        self.add("medicine", "Iron", fields={"dose": 2, "stock": 20})
        item = self.log("iron", on="yesterday")
        self.assertEqual((item["left"], item["days_of_stock"], item["refill"], item["next_due"]), (18, 9, False, "2026-12-26"))
        for _ in range(3):
            item = self.log("iron")
        self.assertEqual((item["left"], item["refill"]), (12, True))
        self.assertIn(1, [each["id"] for each in self.store.coming(DAY)])
        item = self.store.edit(1, fields={"stock": 60}, today=DAY)
        self.assertEqual((item["left"], item["next_due"]), (60, "2026-12-27"))
        self.assertEqual(self.store.edit(1, title="Iron pills", today=DAY)["left"], 60)

    def test_facts_come_back_later_and_later(self):
        self.add("fact", "Capital of Bhutan", fields={"answer": "Thimphu"})
        due = [self.store.get(1, DAY)["next_due"]]
        for on, knew in (("2026-12-01", 1), ("2026-12-04", 1), ("2026-12-11", 0), ("2026-12-12", 1)):
            due.append(self.log("1", knew, on=on)["next_due"])
        self.assertEqual(due, ["2026-12-27", "2026-12-04", "2026-12-11", "2026-12-12", "2026-12-15"])

    def test_once(self):
        self.assertEqual(self.add("decision", "Use SQLite", fields={"why": "no server"})["next_due"], "2027-03-26")
        self.assertIsNone(self.log("sqlite", note="still right")["next_due"])
        self.add("warranty", "Laptop", due="2027-01-10")
        self.assertEqual((self.log("laptop")["next_due"], self.store.find("laptop", DAY)["state"]), ("2027-01-10", "soon"))
        self.assertEqual(self.store.close(2)["state"], "closed")
        with self.assertRaises(RecordError):
            self.log("2")

    def test_a_budget_counts_expenses_by_everyday_category(self):
        from sakura.money import budgets
        self.add("budget", "Food", fields={"amount": 5000, "currency": "NPR"})
        for note, amount in (("groceries", 1200), ("momo", 300), ("taxi", 500)):
            self.app.captures.insert_expense_normalized({"capture_id": None, "amount": amount, "currency": "NPR", "note": note, "spent_on": DAY.isoformat(), "source": "cli", "created_at": f"{DAY}T06:00:00+00:00"})
        row = budgets(self.app.executor.context(), DAY)["budgets"][0]
        self.assertEqual((row["spent"], row["count"]), ("1500.00", 2))  # groceries + momo, not the taxi
        # An explicit words list still wins and can pull in a different category.
        self.add("budget", "Rides", fields={"amount": 3000, "currency": "NPR", "words": "transport"})
        rides = [b for b in budgets(self.app.executor.context(), DAY)["budgets"] if b["title"] == "Rides"][0]
        self.assertEqual(rides["spent"], "500.00")

    def test_a_monthly_budget_ignores_a_redundant_recurrence(self):
        # The user says "monthly budget"; the model adds every=1m, which must not be rejected.
        made = self.add("budget", "Food", fields={"amount": 5000, "currency": "NPR", "words": "food, groceries"}, every="1m")
        self.assertEqual(made["kind"], "budget")
        edited = self.store.edit(made["id"], fields={"amount": 6000}, every="monthly", today=DAY)
        self.assertEqual(edited["fields"]["amount"], 6000)
        self.assertEqual([r["title"] for r in self.store.list("budget")], ["Food"])

    def test_a_step_is_ticked_by_its_words(self):
        self.add("packing", "Trip", fields={"steps": "warm socks; phone charger; charger for the camera"})
        effect = self.app.registry.get("records.log").preview({"what": "Trip", "value": "socks"}, self.app.executor.context())["effect"]
        self.assertIn("tick 'warm socks', step 1, off", effect)
        self.app.records.log("Trip", value="socks")
        self.app.records.log("Trip", note="the phone charger is packed")
        self.assertEqual([each["value"] for each in self.app.records.log_of(self.app.records.find("Trip")["id"])], [2, 1])
        for unclear in ("charger", "shoes", "", "0", "4"):
            with self.assertRaisesRegex(RecordError, "3 charger for the camera"):
                self.app.records.log("Trip", value=unclear)

    def test_money_lists_and_stays(self):
        self.add("owed", "Lunch", fields={"who": "Asha", "direction": "me", "amount": 900})
        self.assertEqual(self.log("lunch", 400)["open_amount"], 500)
        self.add("account", "Bank", fields={"currency": "NPR"})
        self.log("bank", 1000, on="2026-11-01")
        self.assertEqual(self.log("bank", 1500)["change_30_days"], 500)
        self.add("account", "Wise", fields={"currency": "EUR"})
        self.log("wise", -20)
        self.add("checklist", "Trip", fields={"steps": "tickets; visa; bag"})
        self.assertEqual(self.log("trip", 2)["steps_left"], ["1. tickets", "3. bag"])
        for wrong in (None, 0, 4, 1.5):
            with self.assertRaises(RecordError):
                self.log("trip", wrong)
        stay = self.add("stay", "Lisbon", fields={"country": "Portugal", "arrived": "2026-12-01", "allowed": 90})
        self.assertEqual((stay["days_there"], stay["days_allowed_left"]), (26, 64))
        answer = answer_now(self.app, "what is my net worth")
        self.assertIn("together: -20 EUR, 1,500 NPR", str(answer))

    def test_refusals(self):
        self.add("habit", "Read")
        for kind, title, more in (("habit", "read", {}), ("nothing", "x", {}), ("bill", "Rent", {}), ("habit", "", {}), ("habit", "a\nb", {}),
                                  ("habit", "x", {"fields": {"colour": "red"}}), ("fact", "x", {}), ("measure", "x", {"every": "1d"}),
                                  ("owed", "x", {"fields": {"who": "A", "direction": "to me", "amount": "nan"}})):
            with self.subTest(kind=kind, title=title), self.assertRaises(RecordError):
                self.add(kind, title, **more)
        self.add("measure", "Weight")
        for what, value, on in (("weight", None, None), ("weight", "heavy", None), ("read", None, "2027-01-01"), ("nobody", None, None)):
            with self.subTest(what=what, value=value), self.assertRaises(RecordError):
                self.log(what, value, on)

    def test_every_kind_can_be_added_exported_and_restored(self):
        sample = {"text": "words", "number": 3, "date": "2026-12-01", "list": ["one", "two"]}
        for kind in KINDS.values():
            fields = {field.name: sample[field.type] for field in kind.fields}
            fields |= {"direction": "to me"} if kind.id == "owed" else {}
            fields |= {"currency": "NPR"} if "currency" in fields else {}
            self.add(kind.id, f"My {kind.id}", fields=fields, due="2027-01-20")
            self.log(f"My {kind.id}", 1, note="a note")
        bundle = self.tmp / "bundle.json"
        self.app.data.export_to(bundle)
        before = self.store.export_data()
        self.assertTrue(self.app.data.verify_live()["ok"])
        self.assertEqual(self.app.data.restore_from(bundle)["records"]["skipped_existing"], len(KINDS))
        self.assertEqual(self.app.data.delete("records", apply=True)["records"], len(KINDS))
        self.assertEqual((self.store.export_data(), self.app.db.conn.execute("SELECT COUNT(*) FROM record_log").fetchone()[0]), ([], 0))
        self.app.data.restore_from(bundle, apply=True)
        self.assertEqual(self.store.export_data(), before)

    def test_asking(self):
        self.add("bill", "Internet", due="2026-12-20")
        self.add("routine", "Haircut")
        self.log("haircut", on="2026-12-01")
        self.assertIn("Internet (bill): was due 6 days ago", str(answer_now(self.app, "what is due")))
        self.app.commitments.add("send the quote", due_date="2026-12-24")
        self.app.renewals.add(item="Passport", kind="passport", expires_on="2027-02-01")
        said = str(answer_now(self.app, "what is due"))
        self.assertIn("send the quote (commitment #1): was due 2 days ago", said)
        self.assertIn("Passport (renewal #1): expires in 37 days", said)
        self.assertNotIn("Passport", str(answer_now(self.app, "what is due this week")))
        self.assertIn("1 December 2026, 25 days ago", str(answer_now(self.app, "when was my last haircut")))

    def test_a_model_needs_a_yes_and_the_audit_log_keeps_no_content(self):
        call = {"kind": "symptom", "title": "Migraine", "fields": '{"place": "left side"}'}
        result = self.app.executor.execute("records.add", call, actor="model", source="model")
        self.assertEqual((result.status, self.store.list()), ("approval_required", []))
        result = self.app.executor.execute("records.add", call, actor="user", source="cli", interactive_approver=lambda payload: True)
        self.assertEqual(result.status, "succeeded", result.error)
        rows = self.app.db.conn.execute("SELECT * FROM execution_records").fetchall()
        kept = " ".join(str(value) for row in rows for value in tuple(row))
        self.assertIn("records.add", kept)
        self.assertNotIn("Migraine", kept)
        self.assertNotIn("left side", kept)

    def test_the_command_line_shows_promises_too(self):
        self.app.commitments.add("send the quote", due_date="2026-12-24")
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            _cmd_records(self.app, argparse.Namespace(records_command=None))
            _cmd_log(self.app, argparse.Namespace(what="nobody", value=None, on=None, note="", json=False))
        self.assertIn("send the quote", out.getvalue())

    def test_brief_names_bills_and_only_counts_health(self):
        self.add("bill", "Rent", due="2026-12-26")
        self.add("medicine", "Lithium")
        brief = build_daily_brief(self.app, DAY)
        self.assertEqual((brief["records"]["due_total"], brief["records"]["health_total"]), (2, 1))
        self.assertTrue(any("Rent" in each for each in brief["focus"]))
        self.assertNotIn("Lithium", json.dumps(brief))

    def test_a_packing_list_is_found_as_a_checklist_too(self):
        from sakura.records import _list_run

        self.add("checklist", "Pokhara packing list", fields={"steps": ["boots"]})
        for kind in ("packing", "checklist"):
            found = _list_run(self.app.executor.context(), {"kind": kind})
            self.assertEqual([each["title"] for each in found["items"]], ["Pokhara packing list"], kind)

    def test_what_is_done_of_a_list_is_counted(self):
        from sakura.records import _told

        self.add("checklist", "Bag", fields={"steps": ["boots", "tent", "lamp"]})
        self.log("Bag", "lamp")
        told = _told(self.store.list("checklist", today=DAY)[0])
        self.assertEqual((told["steps_done"], told["done_last"]), ("1 of 3: lamp", f"lamp, on {DAY}"))
        self.assertNotIn("last", told)

    def test_brief_names_parts_that_run_out(self):
        from sakura.brief import brief_lines

        for title, fields, count in (("Servos", {"low": 2}, 2), ("LEDs", {"low": 2}, 9), ("Odd screws", {}, 0)):
            part = self.add("part", title, fields=fields)
            if count:
                self.log(part["id"], count)
        brief = build_daily_brief(self.app, DAY)
        self.assertEqual(brief["records"]["running_out"], ["Servos: 2 left"], "one without a limit is no news")
        self.assertIn("Running out: Servos: 2 left", brief_lines(brief))


if __name__ == "__main__":
    unittest.main()
