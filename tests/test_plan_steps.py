"""What a model writes as steps of a plan, and what it is told when they cannot be done."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sakura.capabilities import CapabilityError
from sakura.plans import _split
from tests.support import make_app


class PlanStepTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)

    def preview(self, tool, args):
        ctx, capability = self.app.executor.context(), self.app.registry.get(tool)
        return capability.preview(capability.validate(args), ctx)

    def test_json_keeps_its_quotes(self):
        self.assertEqual(_split('records.add kind=bill title=Invoice fields={"amount": 18500, "currency": "NPR"} note=From Bikash')[3], 'fields={"amount": 18500, "currency": "NPR"}')
        self.assertEqual(_split("""x 'fields={"a": 1}' b=2"""), ["x", 'fields={"a": 1}', "b=2"])
        self.assertEqual(_split("x message=Don't forget"), ["x", "message=Don't", "forget"])
        shown = self.preview("plan.run", {"steps": ['records.add kind=bill title=Invoice 4471 fields={"amount": 18500, "currency": "NPR", "due": "2027-01-12"}', "reminder.set message=Invoice when=2027-01-10 09:00"]})
        self.assertEqual((shown["steps"][0]["amount"], shown["steps"][0]["due"][:10]), (18500, "2027-01-12"))

    def test_a_date_among_the_fields_is_the_date(self):
        done = self.app.executor.execute("records.add", {"kind": "bill", "title": "Rent", "fields": json.dumps({"amount": 900, "currency": "NPR", "due": "2027-01-12"})}, actor="user", source="cli")
        self.assertEqual((done.status, self.app.records.list("bill")[0]["next_due"]), ("succeeded", "2027-01-12"))

    def test_an_invoice_that_came_is_a_bill(self):
        shown = self.preview("plan.run", {"steps": ['records.add kind=invoice title=Invoice 4471 fields={"amount": 18500, "currency": "NPR", "from": "Bikash"} due=2027-01-12', "reminder.set message=Invoice 4471 is due when: 2027-01-10 09:00"]})
        self.assertIn("add the bill", shown["steps"][0]["effect"])
        self.assertIn("Bikash", str(shown["steps"][0]))
        self.assertIn("10 January", str(shown["steps"][1]))
        with self.assertRaisesRegex(CapabilityError, "came to the owner is kind=bill"):
            self.preview("records.add", {"kind": "invoice", "title": "Invoice 4471", "fields": '{"amount": 5}'})

    def test_nobody_is_asked_for_what_cannot_be_done(self):
        with self.assertRaisesRegex(CapabilityError, "a bill needs its date"):
            self.preview("records.add", {"kind": "bill", "title": "Rent", "fields": '{"amount": 900}'})
        self.app.records.add("task", "Water the plants")
        with self.assertRaisesRegex(CapabilityError, "already an open task"):
            self.preview("records.add", {"kind": "task", "title": "water the plants"})

    def test_a_step_that_needs_what_an_earlier_one_makes(self):
        (self.home / "Documents").mkdir()
        (self.home / "Documents" / "costs.txt").write_text("Hotel 7500\n")
        folder = self.home / "Documents" / "Trip"
        with mock.patch.dict("os.environ", {"HOME": str(self.home)}), self.assertRaisesRegex(CapabilityError, r"step 3, files.read: there is no such file.*Nothing ran\. Call plan\.run with the steps before this one"):
            self.preview("plan.run", {"steps": [f"files.folder path={folder}", f"files.move path={self.home}/Documents/costs.txt folder={folder}", f"files.read path={folder}/costs.txt"]})
        self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
