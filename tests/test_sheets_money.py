import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.instant import answer_now
from sakura.money import afford, afford_lines, budgets, outlook, unusual
from sakura.records import RecordError
from sakura.sheets import SHEETS, TEMPLATES, from_template, make_sheet, save_sheet

DAY = date(2026, 12, 26)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        for name in ("money", "records"):
            patch = mock.patch(f"sakura.{name}.city_today", return_value=DAY)
            patch.start()
            self.addCleanup(patch.stop)

    def add(self, kind, title, due=None, **fields):
        return self.app.records.add(kind, title, fields=fields, due=due, today=DAY)

    def spend(self, amount, note, on="2026-12-10", currency="NPR"):
        self.app.captures.insert_expense_normalized({"capture_id": None, "amount": amount, "currency": currency, "note": note, "spent_on": on, "source": "cli",
                                                     "created_at": f"{on}T10:00:00+00:00"})


class MoneyTests(Case):
    def test_budgets_count_their_words_and_currency_only(self):
        self.add("budget", "Food", amount=1000, currency="NPR", words="momo groceries")
        self.add("budget", "Taxi", amount=100, currency="NPR")
        self.spend("600.10", "Groceries at the corner")
        self.spend("300.20", "momo")
        self.spend("50", "momo", currency="EUR")
        self.spend("70", "momo", on="2026-11-30")
        self.spend("150", "taxi home")
        rows = {row["title"]: (row["spent"], row["percent"]) for row in budgets(self.app, DAY)["budgets"]}
        self.assertEqual(rows, {"Food": ("900.30", 90), "Taxi": ("150.00", 150)})
        said = str(answer_now(self.app, "how is my budget"))
        self.assertIn("over by 50", said)
        self.assertIn("5 days are left", said)

    def test_the_outlook_repeats_what_comes_back(self):
        self.add("bill", "Rent", due="2026-12-20", amount=20000, currency="NPR")
        self.add("subscription", "Music", due="2027-01-31", amount=5, currency="EUR")
        self.add("bill", "Water", due="2027-01-02")
        self.add("owed", "Lunch", due="2027-01-05", who="Asha", direction="to me", amount=900, currency="NPR")
        output = outlook(self.app, DAY, 70)
        self.assertEqual([each["day"] for each in output["entries"] if each["title"] == "Rent"], ["2026-12-20", "2027-01-20", "2027-02-20"])
        self.assertEqual([each["day"] for each in output["entries"] if each["title"] == "Music"], ["2027-01-31", "2027-02-28"])
        self.assertEqual(output["sums"], {"EUR": {"out": "10.00", "in": "0.00"}, "NPR": {"out": "60000.00", "in": "900.00"}})
        self.assertEqual(output["no_amount"], ["Water"])

    def test_whether_a_purchase_fits(self):
        self.add("bill", "Rent", due="2026-12-28", amount=25000, currency="NPR")
        self.add("owed", "Concert", who="Alex", direction="to me", amount=1000, currency="NPR")
        self.spend("650", "food")
        said = lambda **given: afford_lines(afford(self.app, DAY, {"amount": "40000", **given}))[0]  # noqa: E731
        self.assertIn("you need 65,000 NPR", said())
        self.assertIn("(Rent)", said())
        self.assertTrue(said(have="60000").startswith("No."), said(have="60000"))
        self.assertIn("5,000 NPR would be missing", said(have="60000"))
        self.assertTrue(said(have="65500").startswith("Only just."), said(have="65500"))
        self.assertTrue(said(have="100000").startswith("Yes."), said(have="100000"))
        account = self.add("account", "Bank", currency="NPR")
        self.app.records.add_log(account["id"], on=DAY.isoformat(), value=70000) if hasattr(self.app.records, "add_log") else self.app.records.log(account["id"], value=70000, today=DAY)
        self.assertIn("5,000 NPR is left", said())
        self.assertIn("Nothing with an amount", said(currency="EUR"))

    def test_odd_charges(self):
        for number, amount in enumerate(("100", "110", "90", "1000"), 1):
            self.spend(amount, "coffee", on=f"2026-12-{number * 3:02d}")
        self.spend("499", "Hosting", on="2026-12-20")
        self.spend("499", "hosting", on="2026-12-21")
        self.spend("499", "hosting", on="2026-12-25")
        why = [each["why"] for each in unusual(self.app, DAY, 60)["items"]]
        self.assertEqual(len(why), 2, why)
        self.assertIn("usually 100", why[0])
        self.assertIn("twice", why[1])


class SheetTests(Case):
    def test_an_empty_sheet_says_how_to_fill_it(self):
        for name in ("emergency", "doctor", "inventory"):
            with self.subTest(name), self.assertRaises(RecordError):
                make_sheet(self.app, name, DAY)

    def test_what_is_on_the_sheets(self):
        self.add("emergency", "Blood group", value="O+")
        self.add("medicine", "Iron", dose=1, generic="ferrous sulfate")
        self.add("symptom", "Headache", place="left")
        self.app.records.log("headache", value=7, on="2026-12-20", note="after work", today=DAY)
        self.app.records.log("headache", on="2026-12-22", today=DAY)  # "I have a headache"
        self.app.records.log("headache", value=3, on="2026-01-20", today=DAY)
        self.add("item", "Laptop", serial="X1", price=150000, currency="NPR")
        self.add("warranty", "Phone", due="2027-06-01", serial="P2")
        self.app.renewals.add(item="Passport", kind="passport", expires_on="2027-05-01")
        self.app.calendar.add_event(summary="Flight", start="2026-12-30T09:00:00+00:00", end="2026-12-30T12:00:00+00:00", location="Gate 4")
        self.assertRegex(make_sheet(self.app, "emergency", DAY), r"(?s)Blood group: O\+.*Iron \(ferrous sulfate\)")
        doctor = make_sheet(self.app, "doctor", DAY)
        self.assertIn("2026-12-20  Headache (left): 7 of 10, after work", doctor)
        self.assertIn("2026-12-22  Headache (left): noted", doctor)
        self.assertNotIn("2026-01-20", doctor)
        self.assertRegex(make_sheet(self.app, "inventory", DAY), r"(?s)Laptop: serial X1; 1,50,000 NPR.*Phone: serial P2; warranty until 2027-06-01.*Together: 1,50,000 NPR")
        trip = make_sheet(self.app, "trip", DAY)
        for part in ("Flight, Gate 4", "Passport runs out on 2027-05-01", "Blood group"):
            self.assertIn(part, trip)

    def test_a_file_is_private_and_never_overwritten(self):
        target = self.tmp / "sheet.md"
        save_sheet("text\n", str(target))
        self.assertEqual((target.stat().st_mode & 0o777, target.read_text()), (0o600, "text\n"))
        for path in (target, self.tmp / "nowhere" / "x.md"):
            with self.assertRaises(RecordError):
                save_sheet("other", str(path))
        self.assertEqual(target.read_text(), "text\n")

    def test_templates_tick_off(self):
        for name in TEMPLATES:
            self.assertEqual(from_template(self.app.records, name, today=DAY)["steps_left"][0], f"1. {TEMPLATES[name][0]}")
        self.assertEqual(self.app.records.log("trip", value=1, today=DAY)["steps_left"][0], f"2. {TEMPLATES['trip'][1]}")
        self.assertEqual(self.app.records.log("packing", value=1, today=DAY)["steps_left"][0], f"2. {TEMPLATES['packing'][1]}")
        with self.assertRaises(RecordError):
            from_template(self.app.records, "nothing")
        self.assertEqual(set(SHEETS), {"emergency", "doctor", "inventory", "trip"})

    def test_the_log_keeps_no_amounts(self):
        self.add("budget", "Food", amount=98765, currency="NPR")
        self.assertEqual(self.app.executor.execute("money.budget", {}).status, "succeeded")
        self.assertNotIn("98765", json.dumps([list(row) for row in self.app.db.conn.execute("SELECT * FROM execution_records")], default=str))


if __name__ == "__main__":
    unittest.main()
