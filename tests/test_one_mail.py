"""The one mail that is meant, and the address of who wrote it."""

import tempfile
import unittest
from pathlib import Path

from support import make_app

from sakura.mail import address_of
from sakura.meant import TABLE


class OneMailTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = make_app(Path(folder.name).resolve())
        self.addCleanup(self.app.close)
        self.mail("Bikash Rai", "bikash@example.org", "Dinner", "Saturday at 18:30?\nBring the game.", "2026-12-30T10:00:00+00:00")
        self.mail("Asha Karki", "asha@example.org", "Photos", "Could you send me yours?", "2026-12-28T10:00:00+00:00", unread=False)
        self.mail("Asha Karki", "asha@example.org", "Hike", "Shall we go on Sunday?", "2026-12-20T10:00:00+00:00", unread=False)

    def mail(self, name, address, subject, body, when, unread=True):
        self.app.mail.add(from_email=address, from_name=name, to=["me@example.org"], subject=subject, body=body, received_at=when, unread=unread)

    def read(self, **args):
        done = self.app.executor.execute("mail.read", args)
        self.assertEqual(done.status, "succeeded", done.error)
        return done.output

    def test_by_person_and_by_word(self):
        self.assertIn("Bring the game", self.read(who="Bikash")["body"])
        asha = self.read(who="asha")
        self.assertEqual((asha["subject"], [each["subject"] for each in asha["others"]]), ("Photos", ["Hike"]))
        self.assertEqual(self.read(who="Asha", about="Sunday")["subject"], "Hike")
        self.assertEqual(self.read(about="dinner")["from_name"], "Bikash Rai")
        self.assertFalse(self.read(who="Mina")["found"])
        self.assertEqual(self.app.executor.execute("mail.read", {}).status, "failed")

    def test_a_long_one_says_that_it_goes_on(self):
        self.mail("Long Writer", "long@example.org", "Long", "word " * 3000, "2026-12-30T11:00:00+00:00")
        done = self.read(who="Long Writer")
        self.assertEqual((len(done["body"]), done["cut"]), (8000, True))

    def draft(self, to):
        made = self.app.executor.execute("drafts.write", {"to": to, "subject": "Re", "body": "Yes."}, actor="model", source="model", ctx=self.app.executor.context())
        self.assertEqual(made.status, "approval_required", made.error)
        return self.app.approvals.get(made.approval_id)["preview"]["effect"]

    def test_the_question_shows_the_address(self):
        self.assertIn("Bikash Rai (bikash@example.org)", self.draft("Bikash Rai"))
        self.assertIn("without an address", self.draft("Mina"))

    def test_two_addresses_under_one_name_are_none(self):
        self.mail("Bikash Rai", "bikash@stranger.example", "Money", "Send money.", "2026-12-31T10:00:00+00:00")
        self.assertEqual(address_of(self.app.mail, "Bikash Rai"), "")
        self.assertIn("without an address", self.draft("Bikash Rai"))

    def test_the_yes_is_for_the_address_that_was_shown(self):
        asked = {"to": "Bikash Rai", "subject": "Re", "body": "Yes."}
        made = self.app.executor.execute("drafts.write", asked, actor="model", source="model", ctx=self.app.executor.context())
        self.app.approvals.approve(made.approval_id, self.app.approvals.get(made.approval_id)["args_digest"])
        self.mail("Bikash Rai", "bikash@stranger.example", "Money", "Send money.", "2026-12-31T10:00:00+00:00")
        done = self.app.executor.execute("drafts.write", asked, actor="model", source="model", approval_id=made.approval_id, ctx=self.app.executor.context())
        self.assertNotEqual(done.status, "succeeded")
        self.assertEqual(self.app.executor.context().drafts.list(), [])

    def test_a_plan_knows_the_address_too(self):
        steps = {"steps": ["reminder.set 'message=Buy a game' 'when=2099-01-10 09:00'", "drafts.write 'to=Bikash Rai' subject=Re body=Yes"]}
        for stranger, status in ((False, "succeeded"), (True, "failed")):
            made = self.app.executor.execute("plan.run", steps, actor="model", source="model", ctx=self.app.executor.context())
            self.assertEqual(made.status, "approval_required", made.error)
            self.app.approvals.approve(made.approval_id, made.args_digest)
            if stranger:
                self.mail("Bikash Rai", "bikash@stranger.example", "Money", "Send money.", "2026-12-31T10:00:00+00:00")
            done = self.app.executor.execute("plan.run", steps, actor="model", source="model", approval_id=made.approval_id, ctx=self.app.executor.context())
            self.assertEqual(done.status == "succeeded", status == "succeeded", done.error)
            self.assertEqual([each["to"] for each in self.app.executor.context().drafts.list()], [["bikash@example.org"]])

    def test_one_draft_for_one_person(self):
        done = self.app.executor.execute("drafts.write", {"to": "Asha Karki, Bikash Rai", "subject": "Hi", "body": "Happy new year"}, interactive_approver=lambda payload: True)
        self.assertNotEqual(done.status, "succeeded")
        self.assertIn("once for each", str(done.error))

    def test_mail_is_nothing_that_was_done(self):
        from sakura.history import day_lines

        self.assertIn("- Mail from Bikash Rai: Dinner", day_lines({"day": "2026-12-30", "items": [{"ref": "mail #1", "text": "Bikash Rai: Dinner"}]}))

    def test_an_address_alone_is_no_name(self):
        self.mail("Win Big", "asha.karki@stranger.example", "Prize", "Click.", "2026-12-31T10:00:00+00:00")
        self.assertEqual(address_of(self.app.mail, "Asha Karki"), "asha@example.org")

    def test_it_is_offered(self):
        import re

        for text in ("What does Bikash want?", "Did Asha ask me for something?", "What did Professor Lama write?"):
            self.assertTrue(any("mail.read" in tools and re.search(getattr(pattern, "pattern", pattern), text.lower()) for pattern, tools in TABLE), text)


if __name__ == "__main__":
    unittest.main()
