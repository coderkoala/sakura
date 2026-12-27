"""The clipboard as a tool, with a made-up desktop: the real clipboard is never touched."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import clipboard
from support import make_app


class ClipboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        self.copied, self.deaf = "a train at nine", False

        def run(argv, input=b"", **_more):
            if not self.deaf:
                self.copied = input.decode()
            return SimpleNamespace(returncode=0)

        for patch in (mock.patch.object(clipboard, "read_clipboard", lambda: self.copied), mock.patch.object(clipboard.shutil, "which", lambda name: name), mock.patch.object(clipboard.subprocess, "run", run)):
            patch.start()
            self.addCleanup(patch.stop)

    def do(self, name, **args):
        first = self.app.executor.execute(name, args, actor="model", source="model")
        self.assertEqual(first.status, "approval_required", first.error)
        self.app.approvals.approve(first.approval_id, first.args_digest)
        return self.app.executor.execute(name, args, actor="model", source="model", approval_id=first.approval_id)

    def log(self):
        return "\n".join(self.app.db.conn.iterdump())  # everything that is stored

    def test_it_is_read_after_a_yes_each_time_and_not_logged(self):
        for _time in range(2):
            self.assertEqual(self.do("screen.copied").output["text"], "a train at nine")
        self.assertIn("screen.copied", self.log())
        self.assertNotIn("a train", self.log())

    def test_nothing_or_a_secret(self):
        for self.copied in (None, "", "  "):
            self.assertIn("marked as secret", self.do("screen.copied").error)
        self.copied = "export OPENAI_API_KEY=" + "sk-" + "proj-" + "abcdefghijklmnop" * 3  # made up, and in parts: scanners stop a push for it
        self.assertNotIn("abcdefghijklmnop", json.dumps(self.do("screen.copied").output))

    def test_a_text_is_copied(self):
        done = self.do("screen.copy", text="नमस्ते\nRam")
        self.assertEqual((done.status, self.copied), ("succeeded", "नमस्ते\nRam"), done.error)
        kept = [line for line in self.log().split("INSERT INTO ") if "Ram" in line]
        self.assertTrue(all(line.startswith('"approvals"') for line in kept), kept)  # what the yes was about, and nowhere else
        self.deaf = True
        self.assertEqual(self.do("screen.copy", text="other").status, "verification_failed")


if __name__ == "__main__":
    unittest.main()
