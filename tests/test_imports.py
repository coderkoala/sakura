"""A bank statement, people and events that come in as a file."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sakura import imports
from sakura.capabilities import CapabilityError
from support import make_app

BANK = """Some Bank Ltd,,,,
Account,0123,,,
Transaction Date,Particulars,Debit (NPR),Credit (NPR),Balance
01/12/2026,"POS BHATBHATENI, KTM","1,450.00",,98550.00
03/12/2026,Salary,,"80,000.00",178550.00
15/12/2026,ATM withdrawal,5000.00,,173550.00
15/12/2026,Transfer to savings,20000.00,,153550.00
,Total,26450.00,80000.00,
"""
PEOPLE = """BEGIN:VCARD\r
VERSION:3.0\r
N:Rai;Asha;;;\r
FN:Asha Rai\r
item1.TEL;TYPE=CELL:+977 984-1000001\r
EMAIL;TYPE=HOME:asha@example.org\r
BDAY:1990-05-01\r
ORG:Good\\, Works;Kathmandu\r
END:VCARD\r
BEGIN:VCARD\r
VERSION:2.1\r
N;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=E0=A4=B0=E0=A4=BE=E0=A4=AE;;;;\r
TEL;CELL:9841000002\r
END:VCARD\r
BEGIN:VCARD\r
VERSION:3.0\r
FN:Ram the Second\r
TEL:not a number\r
TEL:9841000002\r
END:VCARD\r
"""
EVENTS = """BEGIN:VCALENDAR\r
VERSION:2.0\r
BEGIN:VEVENT\r
UID:one@example.org\r
DTSTART;TZID=India Standard Time:20270105T100000\r
DTEND;TZID=India Standard Time:20270105T110000\r
SUMMARY:Standup\r
RRULE:FREQ=WEEKLY;COUNT=4\r
BEGIN:VALARM\r
TRIGGER:-PT10M\r
END:VALARM\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:two@example.org\r
DTSTART;VALUE=DATE:20270110\r
SUMMARY:Holiday\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:three@example.org\r
DTSTART;TZID=Moon Standard Time:20270110T100000\r
SUMMARY:Unreadable\r
END:VEVENT\r
END:VCALENDAR\r
"""


class StatementTests(unittest.TestCase):
    def spent(self, text, **more):
        return [(each["spent_on"], each["amount"], each["currency"], each["note"]) for each in imports.statement(text, **more)["entries"]]

    def test_columns_of_debit_and_credit(self):
        found = imports.statement(BANK, leave_out="transfer, loan")
        self.assertEqual([(each["spent_on"], each["amount"], each["note"]) for each in found["entries"]], [("2026-12-01", "1450.00", "POS BHATBHATENI, KTM"), ("2026-12-15", "5000.00", "ATM withdrawal")])
        self.assertEqual((found["unread"], found["left_out"], found["note"]), (1, 1, ""))

    def test_other_shapes(self):
        self.assertEqual(self.spent("Date;Amount;Description\n2026-12-01;-12.50;Tea\n2026-12-02;100;Refund\n", currency="eur"), [("2026-12-01", "12.50", "EUR", "Tea")])
        self.assertEqual(self.spent("Date,Description,Amount,Type\n12/14/2026,Tea,10,DEBIT\n12/15/2026,Pay,90,CREDIT\n"), [("2026-12-14", "10", "NPR", "Tea")])
        self.assertEqual(self.spent("Txn Date\tRemarks\tAmount\n5 Dec 2026\tTea\t10.00 Dr\n6 Dec 2026\tPay\t90.00 Cr\n"), [("2026-12-05", "10.00", "NPR", "Tea")])
        self.assertEqual(self.spent("Date,Details,Withdraw\n2083-08-15,Tea,10\n"), [(imports.bs_to_ad(2083, 8, 15).isoformat(), "10", "NPR", "Tea")])

    def test_days_that_can_be_read_in_two_ways(self):
        text = "Date,Details,Debit\n{},Tea,10\n{},Coffee,20\n{},Milk,30\n"
        months = imports.statement(text.format("11/12/2026", "12/01/2026", "12/02/2026"))
        self.assertEqual(([each["spent_on"] for each in months["entries"]], months["note"]), (["2026-11-12", "2026-12-01", "2026-12-02"], ""))
        self.assertIn("day/month", imports.statement("Date,Details,Debit\n04/05/2026,Tea,10\n")["note"])

    def test_what_cannot_be_told_is_refused(self):
        for text in ("Date,Description,Amount\n2026-12-01,Tea,10\n", "Name,Age\nAsha,30\n", ""):
            with self.assertRaises(CapabilityError):
                imports.statement(text)


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "Downloads").mkdir()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)

    def do(self, name, **args):
        return self.app.executor.execute(name, args, actor="user", source="deterministic", ctx=self.app.executor.context())

    def put(self, name, text):
        path = self.home / "Downloads" / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_the_newest_statement_comes_in_once_and_goes_back(self):
        self.do("money.spent", amount="1450", what="groceries", day="2026-12-01")
        self.put("bank.csv", BANK)
        look = self.app.registry.get("money.import").preview({}, self.app.executor.context())
        self.assertIn("note 2 expenses from bank.csv, together 25,000", look["effect"])
        self.assertIn("1 are noted already", look["note"])
        result = self.do("money.import")
        self.assertEqual((result.status, result.output["added"]), ("succeeded", 2), result.error)
        self.assertIn("nothing new", self.do("money.import").error)
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual([each["note"] for each in self.app.captures.expenses()], ["groceries"])

    def test_people(self):
        path = self.put("contacts.vcf", PEOPLE)
        result = self.do("contacts.import", path=str(path))
        self.assertEqual((result.status, result.output["added"], result.output["known"]), ("succeeded", 2, 1), result.error)
        people = {each["name"]: each for each in self.app.contacts.list()}
        self.assertEqual(set(people), {"Asha Rai", "राम"})
        self.assertEqual((people["Asha Rai"]["birthday"], people["Asha Rai"]["org"], people["Asha Rai"]["emails"]), ("05-01", "Good, Works Kathmandu", ["asha@example.org"]))
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual(self.app.contacts.list(), [])

    def test_events(self):
        self.do("calendar.add_event", summary="Mine", start="2027-01-04T10:00", end="2027-01-04T11:00")
        before = self.app.calendar.raw_text()
        self.put("team.ics", EVENTS)
        look = self.app.registry.get("calendar.import").preview({}, self.app.executor.context())
        self.assertIn("1 cannot be read", look["note"])
        result = self.do("calendar.import")
        self.assertEqual((result.status, result.output["added"]), ("succeeded", 2), result.error)
        titles = [each["summary"] for each in self.app.calendar.list_events()]
        self.assertEqual((titles.count("Standup"), titles.count("Mine"), titles.count("Holiday")), (4, 1, 1))
        self.assertIn("TRIGGER:-PT10M", self.app.calendar.raw_text())
        self.assertIn("nothing new", self.do("calendar.import").error)
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual(self.app.calendar.raw_text(), before)

    def test_another_file_after_the_yes_is_not_imported(self):
        path = self.put("bank.csv", BANK)
        waiting = self.app.executor.execute("money.import", {}, actor="model", source="model", ctx=self.app.executor.context())
        self.assertEqual(waiting.status, "approval_required", waiting.error)
        self.app.approvals.approve(waiting.approval_id, waiting.args_digest)
        path.write_text(BANK.replace("5000.00", "9000.00"), encoding="utf-8")
        self.assertEqual(self.app.executor.execute("money.import", {}, actor="model", source="model", ctx=self.app.executor.context(), approval_id=waiting.approval_id).status, "approval_invalid")

    def test_what_is_no_such_file(self):
        self.assertIn("no csv file", self.do("money.import").error)
        self.assertIn("CSV", self.do("money.import", path=str(self.put("bank.xlsx", "x"))).error)
        self.assertIn("called off", self.do("calendar.import", path=str(self.put("off.ics", EVENTS.replace("VERSION:2.0", "METHOD:CANCEL")))).error)


if __name__ == "__main__":
    unittest.main()
