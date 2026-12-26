import json
import os
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from support import make_app

from sakura import steady
from sakura.records import RecordError
from sakura.rules import load_rules, tick

TODAY = date(2026, 12, 26)
NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


class SteadyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def kept(self):
        return self.app.db.conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0]

    def test_mute(self):
        steady.mute(self.app.db, "Disk  is", 30, NOW)
        self.assertEqual([each["words"] for each in steady.muted(self.app.db, NOW)], ["disk is"])
        self.assertEqual(steady.muted(self.app.db, NOW + timedelta(days=31)), [])
        steady.mute(self.app.db, "disk is")
        self.assertFalse(self.app.jobs.announce("Sakura", "The DISK is nearly full"))
        self.assertTrue(self.app.jobs.announce("Sakura", "The diskette is here"))
        self.assertEqual(self.kept(), 2)
        steady.unmute(self.app.db, "DISK is")
        self.assertTrue(self.app.jobs.announce("Sakura", "The disk is nearly full"))
        for wrong in (lambda: steady.mute(self.app.db, "a"), lambda: steady.unmute(self.app.db, "nothing here")):
            with self.assertRaises(RecordError):
                wrong()

    def test_a_trial_of_the_rules(self):
        path = self.app.paths.rules_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('[rules.a]\nwhen = "due"\ndo = "todo"\nagain = "1d"\n')
        self.app.rules = load_rules(path)
        self.app.records.add("bill", "Rent", due="2026-12-01")
        steady.trial(self.app.db, 3, NOW)
        tick(self.app, NOW)
        tick(self.app, NOW + timedelta(days=2))
        self.assertEqual((self.app.records.list("task"), self.kept()), ([], 0))
        self.assertEqual(steady.rate(self.app.db, [1], True), 1)
        steady.rate(self.app.db, [2], False)
        with self.assertRaises(RecordError):
            steady.rate(self.app.db, [9], True)
        self.assertEqual([(each["times"], each["good"], each["bad"]) for each in steady.verdicts(self.app.db)], [(2, 1, 1)])
        tick(self.app, NOW + timedelta(days=4))
        tick(self.app, NOW + timedelta(days=5, hours=1))
        self.assertEqual((self.app.records.list("task"), self.kept()), ([], 1), "it is told once, and the rules still do nothing")
        steady.trial(self.app.db, None)
        tick(self.app, NOW + timedelta(days=7))
        self.assertEqual(len(self.app.records.list("task")), 1)

    def test_what_was_done_for_a_goal(self):
        goal = self.app.goals.add("Learn Japanese")
        task = self.app.records.add("task", "Japanese lesson 4", today=TODAY)
        self.app.records.log(task["id"], on="2026-12-24", today=TODAY)
        old = self.app.records.add("task", "Japanese lesson 1", today=TODAY)
        self.app.records.log(old["id"], on="2026-12-01", today=TODAY)
        self.app.records.add("task", "Japanese lesson 5", today=TODAY)
        timer = self.app.records.add("time", "Japanese", today=TODAY)
        self.app.records.log(timer["id"], value=50, on="2026-12-25", today=TODAY)
        found = steady.evidence(self.app.executor.context(), self.app.goals.get(goal["id"]), TODAY)
        self.assertEqual((sorted(each["day"] for each in found["items"]), found["minutes"]), (["2026-12-24", "2026-12-25"], 50))

    def test_old_papers(self):
        root = self.tmp / "home" / "papers"
        env = {**os.environ, "HOME": str(self.tmp / "home")}
        long_ago = time.time() - 9 * 366 * 86400
        for name, old in (("a.pdf", True), ("deep/b.pdf", True), ("new.pdf", False), (".hidden", True), ("id_rsa", True), ("repo/c.txt", True)):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
            if old:
                os.utime(path, (long_ago, long_ago))
        (root / "repo" / ".git").mkdir()
        (root / "link.pdf").symlink_to(root / "a.pdf")
        shown = steady.retire(self.app, root, 7, date.today(), env)
        self.assertEqual(shown["files"], [str(root / "a.pdf"), str(root / "deep" / "b.pdf")])
        self.assertTrue((root / "a.pdf").exists())
        self.assertEqual(steady.retire(self.app, root, 7, date.today(), env, yes=True)["moved"], 2)
        self.assertFalse((root / "a.pdf").exists() or (root / "deep" / "b.pdf").exists())
        record = self.app.db.conn.execute("SELECT actions_json FROM undo_records").fetchone()
        self.assertEqual({each["kind"] for each in json.loads(record["actions_json"])}, {"restore_trash"})
        for wrong in (self.tmp / "none", Path("/"), Path.home()):
            with self.subTest(wrong), self.assertRaises(RecordError):
                steady.retire(self.app, wrong, 7, date.today(), env)


if __name__ == "__main__":
    unittest.main()
