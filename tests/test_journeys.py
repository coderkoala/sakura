import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import make_app
from test_post import post_entry

from sakura import feeds, journeys
from sakura.focus import State, quiet_until
from sakura.instant import answer_now
from sakura.money import outlook
from sakura.post import away
from sakura.records import RecordError

DAY = date(2026, 12, 26)
NOW = datetime(2026, 12, 26, 5, 0, tzinfo=timezone.utc)


class JourneyCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.ctx, self.number = self.app.executor.context(), 0
        for name in ("journeys", "records", "mail"):
            patch = mock.patch(f"sakura.{name}.city_today", return_value=DAY)
            patch.start()
            self.addCleanup(patch.stop)

    def mail(self, subject, body, day="2026-12-26", sender="a@x.org"):
        self.number += 1
        return self.app.mail.insert_normalized(post_entry(self.number, sender, subject, body, day, "", True, "inbox", ""))

    def spend(self, amount, note, day, currency="NPR"):
        self.app.captures.insert_expense_normalized({"capture_id": None, "amount": str(amount), "currency": currency, "note": note, "spent_on": day, "source": "cli",
                                                     "created_at": NOW.isoformat()})

    def test_a_trip_is_put_together(self):
        self.app.records.add("trip", "Old", fields={"from": "2026-01-01", "until": "2026-01-03"})
        self.app.records.add("trip", "Pokhara", fields={"from": "2027-01-10", "until": "2027-01-14"})
        for day in ("2027-01-11", "2027-01-20"):
            self.app.calendar.add_event(summary=f"Boat {day}", start=f"{day}T06:00:00+00:00", end=f"{day}T07:00:00+00:00")
        self.mail("E-ticket Pokhara", "Your flight is booked")
        self.mail("E-ticket Biratnagar", "Your flight is booked")
        self.app.records.add("packing", "Pokhara bag", fields={"steps": ["boots", "hat"]})
        self.app.renewals.add("Passport", expires_on="2027-06-01", kind="passport")
        self.spend(500, "bus", "2027-01-12")
        output = journeys.packet(self.ctx, None, DAY)
        self.assertEqual((output["title"], output["days_left"], len(output["events"]), [each["subject"] for each in output["tickets"]], output["spent"]),
                         ("Pokhara", 15, 1, ["E-ticket Pokhara"], {"NPR": "500.00"}))
        said = "\n".join(journeys.packet_lines(output))
        self.assertIn("Passport ends 2027-06-01, too early", said)
        self.assertIn("Pokhara, Sunday 10 January to Thursday 14 January 2027", said)
        self.assertIn("2 left: boots, hat", said)
        self.assertEqual([each["title"] for each in journeys.been(self.ctx, DAY)], ["Old"])
        self.app.records.add("task", "Tax form")
        with self.assertRaises(RecordError):
            journeys.packet(self.ctx, "Tax form", DAY)

    def test_a_total_needs_rates(self):
        self.app.records.add("trip", "India", fields={"from": "2026-12-01", "until": "2026-12-05"})
        self.spend(100, "food", "2026-12-02", "INR")
        self.spend(100, "taxi", "2026-12-02")
        self.assertIsNone(journeys.packet(self.ctx, "India", DAY)["spent_npr"])
        feeds._set(self.app.db, "feeds.data.rates", {"at": NOW.isoformat(), "from": "x", "data": {"date": "2026-12-26", "rates": {"INR": [1.6, 1.6]}}})
        self.assertEqual(journeys.packet(self.ctx, "India", DAY)["spent_npr"], 260)

    def test_what_was_missed(self):
        with self.assertRaises(RecordError):
            journeys.missed(self.ctx, None, DAY)
        self.app.records.add("trip", "Away", fields={"from": "2026-12-20", "until": "2026-12-25"})
        self.mail("Before", "Can you come?", "2026-12-10")
        self.mail("During", "Can you come?", "2026-12-22")
        self.app.records.add("bill", "Rent", due="2026-12-24")
        self.app.records.add("bill", "Water", due="2026-12-30")
        self.app.commitments.add("send the quote", due_date="2026-12-23")
        output = journeys.missed(self.ctx, None, DAY)
        self.assertEqual((output["since"], [each["subject"] for each in output["mails"]], len(output["due"]), len(output["promised"])), ("2026-12-20", ["During"], 1, 1))
        with self.assertRaises(RecordError):
            journeys.missed(self.ctx, "2027-01-01", DAY)

    def test_the_year_of_nepal(self):
        self.assertEqual(journeys.tax_year(None, DAY)[0], "2083/84")
        self.assertEqual(journeys.tax_year(None, date(2026, 7, 16))[0], "2082/83")
        self.assertEqual(journeys.tax_year("2082/83", DAY)[1:], (date(2025, 7, 17), date(2026, 7, 16)))
        for wrong in ("2082/84", "next", "1999", "2095"):
            with self.subTest(wrong), self.assertRaises(RecordError):
                journeys.tax_year(wrong, DAY)

    def test_a_year_in_sums_leaves_no_receipt_out(self):
        self.app.records.add("budget", "Food", fields={"amount": 100, "currency": "NPR", "words": "momo rice"})
        for amount, note, day in ((100, "momo", "2026-08-01"), (50, "rice", "2026-09-01"), (7, "bus", "2026-09-01"), (999, "momo", "2026-07-01")):
            self.spend(amount, note, day)
        invoice = self.app.records.add("invoice", "14", due="2026-10-01", fields={"client": "Priya", "amount": 500, "currency": "NPR"})
        self.app.records.log(str(invoice["id"]), value=200, on="2026-10-02")
        for _ in range(59):
            self.mail("Receipt", "Total: NPR 10", "2026-09-05")
        output = journeys.year_sums(self.ctx, None, DAY)
        self.assertEqual((output["groups"], output["all"], output["income"], len(output["receipts"])), ({"Food": {"NPR": "150.00"}, "other": {"NPR": "7.00"}}, {"NPR": "157.00"}, {"NPR": "200.00"}, 59))
        self.assertIn("- and 39 more", journeys.year_lines(output))

    def test_an_invoice_until_it_is_paid(self):
        self.app.contacts.add("Priya Shah", emails=["priya@x.org"])
        item = self.app.records.add("invoice", "2026-14", due="2026-12-20", fields={"client": "Priya Shah", "amount": 500, "currency": "NPR"})
        self.app.records.log(str(item["id"]), value=200)
        self.assertEqual([(each["open"], each["late"]) for each in journeys.invoices(self.ctx, DAY)], [("300.0", 6)])
        self.assertEqual(outlook(self.ctx, DAY, 30)["sums"], {"NPR": {"out": "0.00", "in": "300.00"}})
        draft = journeys.remind_client(self.ctx, str(item["id"]), DAY)
        self.assertEqual((draft["to"], draft["state"]), (["priya@x.org"], "draft"))
        self.assertIn("300", draft["body"])
        self.app.records.log(str(item["id"]), value=300)
        self.assertEqual((journeys.invoices(self.ctx, DAY), self.app.records.get(item["id"], DAY)["next_due"]), ([], None))
        self.assertNotIn("2026-14", str(answer_now(self.app, "what is due this week")))
        with self.assertRaises(RecordError):
            journeys.remind_client(self.ctx, str(item["id"]), DAY)

    def test_a_sick_day(self):
        for summary, start in (("Standup", NOW + timedelta(hours=2)), ("Later", NOW + timedelta(days=3))):
            self.app.calendar.add_event(summary=summary, start=start.isoformat(), end=(start + timedelta(hours=1)).isoformat())
        done = journeys.sick(self.app, None, DAY, NOW)
        self.assertEqual((done["until"], [each["what"] for each in done["events"]]), ("2026-12-26", ["Standup"]))
        self.assertIn("ill", away(self.app, DAY)["text"])
        self.assertIsNotNone(quiet_until(self.app.db, NOW))
        self.assertIsNone(quiet_until(self.app.db, NOW + timedelta(days=1)))
        journeys.well(self.app, DAY)
        self.assertEqual((away(self.app, DAY), State(self.app.db).get("quiet")), (None, None))


if __name__ == "__main__":
    unittest.main()
