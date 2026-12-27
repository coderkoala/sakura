"""A draft goes to the mail program, and only the owner presses Send. No mail program is started here."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

from sakura import doing
from sakura.gateway_render import undoable
from support import make_app


class HandingOverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        self.started = []
        patch = mock.patch.object(doing, "_start", lambda ctx, words, name: self.started.append(words))
        patch.start()
        self.addCleanup(patch.stop)

    def do(self, **args):
        return self.app.executor.execute("drafts.open", args, actor="user", source="deterministic")

    def test_the_newest_draft_arrives_whole(self):
        self.app.drafts.add(to=["old@example.com"], subject="Old", body="Old")
        self.app.drafts.add(to=["ram@example.com"], cc=["sita@example.com"], subject="Rent & keys?", body="Hi Ram,\nसबै ठीक छ & done=1")
        result = self.do()
        self.assertEqual(result.status, "succeeded", result.error)
        address = urlsplit(self.started[0][1])
        self.assertEqual((address.scheme, unquote(address.path)), ("mailto", "ram@example.com"))
        self.assertEqual(parse_qs(address.query), {"cc": ["sita@example.com"], "subject": ["Rent & keys?"], "body": ["Hi Ram,\r\nसबै ठीक छ & done=1"]})
        self.assertNotEqual(self.app.drafts.get(result.output["id"])["state"], "sent")

    def test_an_address_cannot_add_a_field(self):
        draft = {"to": ["a@example.com?bcc=evil@example.com"], "cc": [], "bcc": [], "subject": "x&bcc=evil@example.com", "body": "y"}
        self.assertEqual(set(parse_qs(urlsplit(doing._mailto(draft)).query)), {"subject", "body"})

    def test_a_draft_is_deleted_for_good(self):
        made = self.app.drafts.add(to=["ram@example.com"], subject="Hi", body="Hi")
        first = self.app.executor.execute("drafts.delete", {"id": made["id"]}, actor="user", source="deterministic")
        self.app.approvals.approve(first.approval_id, first.args_digest)
        done = self.app.executor.execute("drafts.delete", {"id": made["id"]}, actor="user", source="deterministic", approval_id=first.approval_id)
        self.assertEqual((done.status, self.app.drafts.list()), ("succeeded", []), done.error)
        waiting = self.app.drafts.add(to=["ram@example.com"], subject="Hi", body="Hi")
        asked = self.app.executor.execute("drafts.delete", {"id": waiting["id"]}, actor="model", source="model")
        self.assertEqual((asked.status, undoable(self.app, asked.approval_id)), ("approval_required", False))  # not by a spoken yes

    def test_nothing_waits_and_the_model_has_to_ask(self):
        self.assertIn("no draft is waiting", self.do().error)
        self.app.drafts.add(to=["ram@example.com"], subject="Hi", body="Hi")
        self.assertEqual(self.app.executor.execute("drafts.open", {}, actor="model", source="model").status, "approval_required")
        self.assertEqual(self.started, [])


if __name__ == "__main__":
    unittest.main()
