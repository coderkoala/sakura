import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.pictures import photos_between


class ClearingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "me"
        for each in (".cache/pip/a/b", ".cache/my-work/src", ".local/share/Trash/files/old", ".local/share/Trash/info", "Pictures/Screenshots"):
            (self.home / each).mkdir(parents=True)
        (self.home / ".cache/pip/a/b/wheel").write_text("x")
        (self.home / ".cache/my-work/src/main.py").write_text("work")
        (self.home / ".local/share/Trash/info/old.trashinfo").write_text("x")
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("XDG_DATA_HOME", None)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def ask(self, what, **more):
        return self.app.executor.execute("tidy.clear", {"what": what}, actor="user", source="cli", **more)

    def clear(self, what):
        first = self.ask(what)
        self.assertEqual(first.status, "approval_required", first.error)
        self.app.approvals.approve(first.approval_id, first.args_digest)
        return self.ask(what, approval_id=first.approval_id)

    def test_a_cache(self):
        done = self.clear("pip")
        self.assertEqual((done.status, done.output["left"]), ("succeeded", 0), done.error)
        self.assertEqual(list((self.home / ".cache/pip").iterdir()), [])
        self.assertEqual((self.home / ".cache/my-work/src/main.py").read_text(), "work")

    def test_what_is_not_touched(self):
        self.assertNotIn(self.ask("my-work").status, ("approval_required", "succeeded"))
        (self.home / ".cache/uv").symlink_to(self.home / ".cache/my-work")
        self.assertNotIn(self.ask("uv").status, ("approval_required", "succeeded"))
        (self.home / ".cache/pip/link").symlink_to(self.home / ".cache/my-work")
        self.clear("pip")
        self.assertTrue((self.home / ".cache/my-work/src/main.py").exists())

    def test_the_trash(self):
        done = self.clear("trash")
        self.assertEqual((done.status, done.output["things"]), ("succeeded", 1), done.error)
        self.assertEqual([*(self.home / ".local/share/Trash/files").iterdir(), *(self.home / ".local/share/Trash/info").iterdir()], [])
        self.assertIn("empty", self.ask("trash").error)

    def test_a_yes_is_for_the_trash_that_was_shown(self):
        first = self.ask("trash")
        self.app.approvals.approve(first.approval_id, first.args_digest)
        (self.home / ".local/share/Trash/files/new").write_text("later")
        self.assertNotEqual(self.ask("trash", approval_id=first.approval_id).status, "succeeded")
        self.assertTrue((self.home / ".local/share/Trash/files/old").exists())

    def test_photos_are_counted_by_day(self):
        for name, day in (("a.jpg", 3), ("b.heic", 20), ("Screenshots/c.png", 3), ("d.txt", 3)):
            path = self.home / "Pictures" / name
            path.write_text("x")
            at = datetime(2026, 11, day, 12).timestamp()
            os.utime(path, (at, at))
        self.assertEqual(photos_between(date(2026, 11, 1), date(2026, 11, 30)), 2)
        self.assertEqual(photos_between(date(2026, 11, 4), date(2026, 11, 30)), 1)
