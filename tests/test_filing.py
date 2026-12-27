import os
import tempfile
import unittest
from datetime import date, datetime
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import filing

DAY = date(2026, 12, 26)


class FilingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        self.root, self.down = self.home / "Documents", self.home / "Downloads"
        self.root.mkdir(parents=True)
        self.down.mkdir()
        self.app = make_app(self.home.parent)
        self.addCleanup(self.app.close)
        self.env = {"HOME": str(self.home)}

    def put(self, name, text="x", place=None):
        path = (place or self.down) / name
        path.write_text(text)
        when = datetime(2026, 5, 29, 12).timestamp()  # noon on this computer's own clock
        os.utime(path, (when, when))
        return path

    def test_where_a_paper_belongs(self):
        for name, text, target in (("a.txt", "Receipt\n12 March 2026\nGrand total: NPR 1,250.00\nnext visit 2027-01-01", "Receipts/2026-03-12 a.txt"), ("Bike_insurance.txt", "invoice", "Insurance/2026-05-29 Bike_insurance.txt"),
                                   ("2025-01-02 lease.txt", "x", "Contracts/2025-01-02 lease.txt"), ("b.txt", "Your boarding pass, Dec 30, 2026, issued Dec 1, 2026", "Tickets/2026-12-01 b.txt"), ("c.txt", "hello", None)):
            with self.subTest(name):
                row = filing.suggest(self.put(name, text), self.root, DAY)
                self.assertEqual(row["to"], str(self.root / target) if target else None)
        self.assertEqual(filing.suggest(self.down / "a.txt", self.root, DAY)["amount"], "1250.00 NPR")

    def test_filing_and_taking_it_back(self):
        self.put("r1.txt", "receipt 2026-03-12")
        self.put("r2.txt", "receipt two 2026-03-12")
        self.put("other.txt", "hello")
        rows = filing.plan([str(self.down)], self.root, DAY)
        self.assertEqual(len(list(self.down.iterdir())), 3, "a plan moves nothing")
        self.assertEqual(filing.carry_out(self.app, rows, self.env), 2)
        self.assertEqual(sorted(each.name for each in self.down.iterdir()), ["other.txt"])
        preview = self.app.executor.execute("undo.last", {}, actor="user", source="cli")
        if preview.status == "approval_required":
            request = self.app.approvals.list()[0]
            self.app.approvals.approve(request["id"], request["args_digest"])
            preview = self.app.executor.execute("undo.last", {}, actor="user", source="cli", approval_id=request["id"])
        self.assertEqual(preview.status, "succeeded", preview.error)
        self.assertEqual(sorted(each.name for each in self.down.iterdir()), ["other.txt", "r1.txt", "r2.txt"])

    def test_nothing_is_overwritten_or_kept_twice(self):
        (self.root / "Receipts").mkdir()
        self.put("2026-03-12 r.txt", "receipt 2026-03-12 old", self.root / "Receipts")
        self.assertEqual(filing.suggest(self.put("r.txt", "receipt 2026-03-12 new"), self.root, DAY)["to"], str(self.root / "Receipts" / "2026-03-12 r (2).txt"))
        same = filing.suggest(self.put("again.txt", "receipt 2026-03-12 old"), self.root, DAY)
        self.assertIsNone(same["to"])
        self.assertIn("already kept", same["why"])
        other = self.home / "Other"
        other.mkdir()
        rows = filing.plan([str(self.put("z.txt", "receipt 2026-03-12 a")), str(self.put("z.txt", "receipt 2026-03-12 b", other))], self.root, DAY)
        self.assertEqual(len({each["to"] for each in rows}), 2)

    def test_a_failure_leaves_everything_where_it_was(self):
        rows = filing.plan([str(self.put("r1.txt", "receipt")), str(self.put("r2.txt", "receipt!"))], self.root, DAY)
        (self.down / "r2.txt").unlink()
        with self.assertRaises(filing.FilingError):
            filing.carry_out(self.app, rows, self.env)
        self.assertTrue((self.down / "r1.txt").exists())

    def test_secrets_and_odd_names_are_refused(self):
        self.put("id_rsa", "receipt")
        with self.assertRaises(filing.FilingError):
            filing.plan([str(self.down / "id_rsa")], self.root, DAY)
        self.assertEqual(filing.plan([str(self.down)], self.root, DAY), [])
        for name in ("../x", "/etc", ".hidden", ""):
            with self.subTest(name), self.assertRaises(filing.FilingError):
                filing.plan([str(self.put("a.txt"))], self.root, DAY, name)

    def test_attachments(self):
        message = EmailMessage()
        message["From"], message["To"], message["Subject"], message["Message-ID"] = "shop@x.org", "me@x.org", "Order", "<1@x>"
        message.set_content("See below")
        message.add_attachment(b"receipt 2026-03-12", maintype="application", subtype="octet-stream", filename="../../.bashrc receipt.txt")
        message.add_attachment(b"MZ", maintype="application", subtype="octet-stream", filename="receipt.exe")
        path = self.down / "m.eml"
        path.write_bytes(bytes(message))
        number = self.app.mail.import_eml(path)["imported"][0]
        rows = filing.save_attachments(self.app, number, self.root, DAY)
        self.assertEqual(list(self.root.rglob("*")), [])
        rows = filing.save_attachments(self.app, number, self.root, DAY, yes=True)
        self.assertEqual([each["to"] for each in rows], [str(self.root / "Receipts" / "2026-03-12 bashrc receipt.txt"), None])
        self.assertEqual(Path(rows[0]["to"]).read_text(), "receipt 2026-03-12")
        path.write_bytes(bytes(message).replace(b"<1@x>", b"<2@x>"))
        with self.assertRaises(filing.FilingError):
            filing.attachments(self.app, number)
        path.unlink()
        with self.assertRaises(filing.FilingError):
            filing.attachments(self.app, number)

    def test_a_claim(self):
        receipt, photo = self.put("receipt.txt", "receipt"), self.put("leak.jpg")
        self.app.records.add("warranty", "Washing machine", due="2027-05-01", fields={"serial": "W-1", "file": str(receipt), "bought": "2025-05-01"})
        done = filing.claim(self.app, "Washing machine", self.root, DAY, extra=[str(photo)], reason="It leaks since Monday.")
        place = Path(done["folder"])
        self.assertEqual((sorted(each.name for each in place.iterdir()), done["missing"], done["ended"]), (["1 receipt.txt", "2 leak.jpg", "claim.md"], ["the shop"], False))
        text = (place / "claim.md").read_text()
        self.assertTrue("serial number W-1" in text and "It leaks since Monday." in text and "warranty until: 2027-05-01" in text, text)
        self.assertTrue(receipt.exists())
        with self.assertRaises(filing.FilingError):
            filing.claim(self.app, "Washing machine", self.root, DAY)
        self.app.records.add("task", "Tax")
        with self.assertRaises(filing.FilingError):
            filing.claim(self.app, "Tax", self.root, DAY)

    def test_details_hide_numbers(self):
        self.app.records.add("detail", "Passport number", fields={"value": "PA1234567"})
        self.app.records.add("detail", "phone", fields={"value": "9841234567"})
        self.app.records.add("detail", "Library card", fields={"value": "77"})
        shown = {each["name"].lower(): each["value"] for each in filing.details(self.app)["have"]}
        self.assertEqual(shown, {"passport number": "…567", "phone": "9841234567", "library card": "(hidden)"})
        self.assertIn("PAN", filing.details(self.app)["missing"])
        self.assertEqual(len(filing.details(self.app, show=True)["have"]), 3)
        self.assertIn("PA1234567", str(filing.details(self.app, show=True)))

    def test_a_picture_without_text_recognition(self):
        with mock.patch("sakura.filing.shutil.which", return_value=None):
            self.assertEqual(filing.text_of(self.put("a.png")), "")


if __name__ == "__main__":
    unittest.main()
