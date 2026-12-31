"""What went wrong on an ordinary day: a loan that was lost, an answer that is waited for, the wrong office for a passport."""

import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from sakura.amend import _answered, _await, _await_kept, _was_answered
from sakura.capabilities import CapabilityError
from sakura.db import Database
from sakura.records import RecordError, RecordStore
from sakura.said import passport_meant
from sakura.waiting import WaitingStore


class OrdinaryDayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "s.db")
        self.addCleanup(self.db.close)

    def test_a_loan_that_never_comes_back_by_itself(self):
        records, today = RecordStore(self.db), date(2026, 12, 31)
        loan = {"who": "Bikash", "direction": "to me", "amount": 1500, "currency": "NPR"}
        made = records.add("owed", "Lent to Bikash", fields=loan, every="never", today=today)
        self.assertEqual((made["title"], made["every"]), ("Lent to Bikash", ""))
        with self.assertRaisesRegex(RecordError, "leave out every"):
            records.add("owed", "Another", fields=loan, every="1m", today=today)

    def test_waiting_for_an_answer(self):
        ctx = SimpleNamespace(waiting=WaitingStore(self.db))
        made = _await(ctx, args := {"who": "the landlord", "what": "the heating"})
        self.assertTrue(_await_kept(ctx, args, made).passed)
        with self.assertRaisesRegex(CapabilityError, "already"):
            _await(ctx, args)
        _await(ctx, {"who": "Asha", "what": "the tickets"})
        with self.assertRaisesRegex(CapabilityError, "no open answers"):
            _answered(ctx, {"what": "Bikash"})
        done = _answered(ctx, {"what": "landlord"})
        self.assertTrue(_was_answered(ctx, {}, done).passed)
        self.assertEqual([each["person"] for each in ctx.waiting.list()], ["Asha"])

    def test_the_office_for_a_passport(self):
        for text in ("How do I renew my passport?", "I need a new passport", "What documents do I need for a passport?"):
            self.assertIn("nepalpassport.gov.np", passport_meant(text), text)
        for text in ("Where is my passport?", "How do I renew my library card?"):
            self.assertEqual(passport_meant(text), "", text)


if __name__ == "__main__":
    unittest.main()
