"""What a model writes as steps of a plan, and what it is told when they cannot be done."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from sakura.capabilities import CapabilityError
from sakura.money import outlook
from sakura.jobs import JobError, parse_when
from sakura.plans import _split, format_step, parse_step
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

    def test_a_text_for_a_file_arrives_as_it_is_written(self):
        """Lines of a README without quotes became one line, and the yes was given to that."""
        path = self.home / "README.md"
        for text in ("# Shop\n\n## Discount\nDon't add \"tax\".", "two  spaces", "plain words", 'a "quoted" $word \\ here'):
            step = format_step(self.app.registry.get("files.write"), {"path": str(path), "text": text})
            self.assertEqual(parse_step(step, self.app.registry)[1]["text"], text)
        for step in (f"files.write path={path} text=# Shop\n\n## Discount", f"files.edit path={path} old=# Shop new=# Shop\n## Discount", f"files.edit path={path} old=x new=a  b"):
            with self.assertRaisesRegex(CapabilityError, "in single quotes, or call files"):
                parse_step(step, self.app.registry)
        self.assertEqual(parse_step(f"files.write path={path} text=plain words", self.app.registry)[1]["text"], "plain words")

    def test_a_bill_says_that_it_comes_again(self):
        self.assertIn("again every month", self.preview("records.add", {"kind": "bill", "title": "Water", "due": "2027-01-09"})["effect"])
        self.assertIn("again every 3 months", self.preview("records.add", {"kind": "bill", "title": "Water", "due": "2027-01-09", "every": "3m"})["effect"])
        self.assertIn("to be paid once", self.preview("records.add", {"kind": "bill", "title": "Electrician", "due": "2027-01-10", "every": "once"})["effect"])
        self.assertNotIn("again", self.preview("records.add", {"kind": "exam", "title": "Biology", "due": "2027-01-20"})["effect"])

    def test_a_bill_that_is_paid_once_is_over_then(self):
        run = lambda tool, **args: self.app.executor.execute(tool, args, interactive_approver=lambda _payload: True)
        today = date.today()
        done = run("records.add", kind="bill", title="Electrician", due=(today + timedelta(days=3)).isoformat(), every="just once", fields='{"amount": 900, "currency": "NPR"}')
        self.assertEqual((done.status, done.output["item"]["every"]), ("succeeded", ""))
        ahead = outlook(self.app.executor.context(), today, 90)
        self.assertEqual([each["title"] for each in ahead["entries"]], ["Electrician"], "once, and not each month")
        run("records.log", what="Electrician")
        self.assertIsNone(self.app.records.list("bill")[0]["next_due"])

    def test_a_date_among_the_fields_is_the_date(self):
        done = self.app.executor.execute("records.add", {"kind": "bill", "title": "Rent", "fields": json.dumps({"amount": 900, "currency": "NPR", "due": "2027-01-12"})}, actor="user", source="cli")
        self.assertEqual((done.status, self.app.records.list("bill")[0]["next_due"]), ("succeeded", "2027-01-12"))

    def test_a_list_as_a_model_writes_it(self):
        for written, things in (("[rice]", "rice"), ("[rice, two pens]", "rice,two pens"), ('["rice", "two pens"]', "rice,two pens"), ("rice, two pens", "rice,two pens"), ("Two pens", "Two pens")):
            with self.subTest(written):
                capability, args = parse_step(f"todo.board_add name=Shopping what=eggs more={written}", self.app.registry)
                self.assertEqual(",".join(args["more"]), things)
                self.assertEqual(parse_step(format_step(capability, args), self.app.registry)[1], args)
        capability, args = parse_step('todo.board_add name=Shopping what=eggs more=["salt, coarse", "rice"]', self.app.registry)
        self.assertEqual(list(parse_step(format_step(capability, args), self.app.registry)[1]["more"]), ["salt, coarse", "rice"])

    def test_an_invoice_that_came_is_a_bill(self):
        shown = self.preview("plan.run", {"steps": ['records.add kind=invoice title=Invoice 4471 fields={"amount": 18500, "currency": "NPR", "from": "Bikash"} due=2027-01-12', "reminder.set message=Invoice 4471 is due when: 2027-01-10 09:00"]})
        self.assertIn("add the bill", shown["steps"][0]["effect"])
        self.assertIn("Bikash", str(shown["steps"][0]))
        self.assertIn("10 January", str(shown["steps"][1]))
        with self.assertRaisesRegex(CapabilityError, "came to the owner is kind=bill"):
            self.preview("records.add", {"kind": "invoice", "title": "Invoice 4471", "fields": '{"amount": 5}'})

    def test_a_date_with_am_or_pm(self):
        for text, same in (("2031-01-10 9am", "2031-01-10T09:00"), ("2031-01-10 at 12:30 pm", "2031-01-10T12:30"), ("2031-01-10T9:15 PM", "2031-01-10T21:15"), ("2031-01-10 12am", "2031-01-10T00:00")):
            self.assertEqual(parse_when(text), parse_when(same), text)
        with self.assertRaises(JobError):
            parse_when("2031-01-10 13pm")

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
