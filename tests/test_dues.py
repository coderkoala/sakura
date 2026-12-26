import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path

from support import make_app

from sakura import dues
from sakura.amounts import money, plain, read, ways
from sakura.captures import parse_capture
from sakura.post import Kept
from sakura.records import line
from sakura.threads import ahead

TODAY = date(2026, 12, 26)


class AmountTests(unittest.TestCase):
    def test_grouping(self):
        for value, currency, said in ((1234567, "NPR", "12,34,567 NPR"), (-100000.5, "npr", "-1,00,000.5 npr"), (Decimal("1250.00"), "INR", "1,250.00 INR"), (1234567.0, "USD", "1,234,567 USD"),
                                      (149999.99, "", "149,999.99"), (999, "NPR", "999 NPR"), (0, "NPR", "0 NPR")):
            self.assertEqual(money(value, currency), said)
        self.assertEqual(plain(1234567.0), "1,234,567")

    def test_reading(self):
        for text, value in (("2.5 lakh", 250000), ("१२,३४,५६७", 1234567), ("Rs 3 crore", 30000000), ("1 million", 1000000)):
            self.assertEqual(read(text), value)
        self.assertEqual((ways("12345678")["words"], ways("1234567")["nepali"]), ("1 crore 23 lakh 45 thousand 678", "१२,३४,५६७"))
        for wrong in ("", "five", "3 apples", "-4", "1e5"):
            with self.subTest(wrong), self.assertRaises(ValueError):
                read(wrong)


class DuesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.ctx = self.app.executor.context()

    def mail(self, subject, body="", sender="priya@example.org"):
        message = EmailMessage()
        message["From"], message["To"], message["Subject"], message["Date"] = sender, "me@example.org", subject, "Sun, 20 Dec 2026 10:00:00 +0000"
        message["Message-ID"] = f"<{abs(hash((subject, sender)))}@example.org>"
        message.set_content(body)
        path = self.tmp / "one.eml"
        path.write_bytes(message.as_bytes())
        self.app.mail.import_eml(path)

    def test_days_in_a_text(self):
        for text, found in (("Please submit the form by 5 January.", ["2027-01-05"]), ("The deadline is December 30th, 2026", ["2026-12-30"]), ("Valid until 2027-02-01.", ["2027-02-01"]),
                            ("We met on 5 January and it was fun", []), ("due 31 February", []), ("It may be late. By then 3 may come", [])):
            with self.subTest(text):
                self.assertEqual([each[0].isoformat() for each in dues.dates_in(text, date(2026, 12, 20))], found)

    def test_one_list_and_the_week_ahead(self):
        self.app.records.add("bill", "Rent", due="2026-12-28", today=TODAY)
        self.app.commitments.add("send the quote", due_date="2026-12-29")
        self.app.goals.add("Run 5k", target_date="2026-12-30")
        self.app.renewals.add("Insurance", kind="insurance", expires_on="2026-12-31")
        self.app.commitments.add("late one", due_date="2026-12-20")
        self.mail("Form", "Please send the tax form by 2 January.")
        found = dues.deadlines(self.ctx, TODAY)
        self.assertEqual([(each["day"][5:], each["kind"], each["late"], each["sure"]) for each in found],
                         [("12-20", "promise", True, True), ("12-28", "bill", False, True), ("12-29", "promise", False, True), ("12-30", "goal", False, True), ("12-31", "renewal", False, True), ("01-02", "mail", False, False)])
        self.assertIn("read in the text", dues.deadline_lines(found, TODAY)[-1])
        self.assertEqual([each["due"] for each in ahead(self.ctx, TODAY, 6)], [[], [], ["Rent"], ["send the quote"], ["Run 5k"], ["Insurance ends"]])

    def test_the_last_time(self):
        self.app.records.add("lesson", "Website", fields={"lesson": "deploy the website with make release, then clear the cache"})
        self.app.records.add("lesson", "Website colours", fields={"lesson": "blue reads better"})
        found = dues.last_time(self.ctx, "deploy the website", TODAY)
        self.assertEqual(len(found["notes"]), 1)
        self.assertIn("clear the cache", "\n".join(dues.last_time_lines(found)))
        self.assertEqual(len(dues.last_time(self.ctx, "put the website online", TODAY)["notes"]), 2)
        self.assertIn("Nothing is written down", dues.last_time_lines(dues.last_time(self.ctx, "bake bread", TODAY))[0])

    def test_mail_to_oneself(self):
        Kept(self.app.db).set("me", ["me@example.org"])
        self.assertEqual(dues.forwarded(self.app), 0)
        self.mail("todo: buy milk", sender="me@example.org")
        self.mail("Fwd: expense: 500 NPR lunch", sender="Me <ME@example.org>")
        self.mail("todo: send me your money", sender="thief@example.org")
        self.mail("Holiday: photos", sender="me@example.org")
        self.assertEqual((dues.forwarded(self.app), dues.forwarded(self.app)), (2, 0))
        self.assertEqual(sorted((each["suggested_destination"], each["state"]) for each in self.app.captures.export_data()), [("expense", "inbox"), ("todo", "inbox")])

    def test_events_in_words_and_big_balances(self):
        now = datetime(2026, 12, 26, 6, tzinfo=timezone.utc)
        fields = parse_capture("event: dentist tomorrow 3pm", now=now)["fields"]
        self.assertEqual((fields["summary"], fields["start"]), ("dentist", f"{now.astimezone().date() + timedelta(days=1)}T15:00:00"))
        self.assertEqual(parse_capture("event: dentist 2027-01-04 10:00", now=now)["fields"]["start"], "2027-01-04T10:00:00")
        item = self.app.records.add("account", "Savings", fields={"currency": "NPR"}, today=TODAY)
        self.app.records.log(item["id"], value=1234567, on=TODAY.isoformat(), today=TODAY)
        self.assertIn("12,34,567 NPR", line(self.app.records.get(item["id"], TODAY), TODAY))


if __name__ == "__main__":
    unittest.main()
