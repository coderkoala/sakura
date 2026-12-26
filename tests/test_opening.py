import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.feeds import feed_for, switch
from sakura.opening import programs


class OpeningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.menu = self.tmp / "data" / "applications"
        self.menu.mkdir(parents=True)
        patch = mock.patch.dict("os.environ", {"HOME": str(self.tmp), "XDG_DATA_HOME": str(self.tmp / "data"), "XDG_DATA_DIRS": str(self.tmp / "none"), "DISPLAY": ":99", "WAYLAND_DISPLAY": ""})
        patch.start()
        self.addCleanup(patch.stop)
        self.entry("a_fox", "Test Fox")
        self.entry("b", "Test Notes")
        self.entry("c", "Hidden Fox", "NoDisplay=true\n")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def entry(self, key, name, more="", run="true"):
        (self.menu / f"{key}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec={run}\n{more}\n[Desktop Action x]\nName=Other\nExec=false\n")

    def ask(self, tool, **args):
        return self.app.executor.execute(tool, args, actor="model", source="cli")

    def do(self, tool, **args):
        first = self.ask(tool, **args)
        self.assertEqual(first.status, "approval_required", first.error)
        self.app.approvals.approve(first.approval_id, first.args_digest)
        return self.app.executor.execute(tool, args, actor="model", source="cli", approval_id=first.approval_id)

    def test_only_programs_of_the_menu(self):
        mine = {Path(key).stem: name for key, name in programs({"HOME": str(self.tmp), "XDG_DATA_HOME": str(self.tmp / "data"), "XDG_DATA_DIRS": "/none"}).items() if name.startswith(("Test", "Hidden"))}
        self.assertEqual(mine, {"a_fox": "Test Fox", "b": "Test Notes"})
        for name in ("nothing like it", "test", "Hidden Fox", "true", "/bin/sh"):
            self.assertNotIn(self.ask("programs.open", program=name).status, ("approval_required", "succeeded"), name)

    @unittest.skipUnless(shutil.which("gio"), "gio is not installed")
    def test_it_stays_open(self):
        script, mark = self.tmp / "run.sh", self.tmp / "mark"
        script.write_text(f"#!/bin/sh\nsleep 1\necho $$ > {mark}\n")
        script.chmod(0o755)
        self.entry("d", "Test Late", run=str(script))
        done = self.do("programs.open", program="test late")
        self.assertEqual(done.status, "succeeded", done.error)
        until = time.time() + 10
        while not mark.exists() and time.time() < until:
            time.sleep(0.1)
        self.assertTrue(mark.exists(), "it went on after it was started")

    def test_rename_and_back(self):
        old, taken = self.tmp / "photo1.jpg", self.tmp / "taken.jpg"
        old.write_text("a")
        taken.write_text("b")
        for name in ("taken.jpg", "../x.jpg", "..", "", "id_rsa"):
            self.assertNotIn(self.ask("files.rename", path=str(old), name=name).status, ("approval_required", "succeeded"), name)
        self.assertEqual(self.do("files.rename", path=str(old), name="cat.jpg").status, "succeeded")
        self.assertEqual((old.exists(), (self.tmp / "cat.jpg").read_text(), taken.read_text()), (False, "a", "b"))
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual((old.read_text(), (self.tmp / "cat.jpg").exists()), ("a", False))

    def test_documents_only(self):
        for name in ("a.txt", "b.sh", "c.desktop", "d.html", "e"):
            (self.tmp / name).write_text("x")
        (self.tmp / "e").chmod(0o755)
        for name in ("b.sh", "c.desktop", "d.html", "e", "none.txt"):
            self.assertNotIn(self.ask("files.open", path=str(self.tmp / name)).status, ("approval_required", "succeeded"), name)
        with mock.patch("sakura.opening._start") as start:
            self.assertEqual(self.do("files.open", path=str(self.tmp / "a.txt")).status, "succeeded")
        self.assertEqual(start.call_args[0][1], ["open", str(self.tmp / "a.txt")])

    def test_what_waits_is_said(self):
        self.app.captures.add("expense: 450 lunch")
        done = self.ask("spending.summary")
        self.assertEqual((done.status, done.output["count"], done.output["not_counted_yet_in_capture_inbox"]), ("succeeded", 0, 1))

    def test_which_feed(self):
        for text, feed in (("what's the weather tomorrow?", "weather"), ("weather in Pokhara", None), ("weather on Friday in Kathmandu", "weather"), ("is the air quality ok", "air"), ("dollar rate today", "rates"), ("whether I should go", None)):
            self.assertEqual(feed_for(text), feed, text)
        said = self.app.planner.ask("what's the weather tomorrow?").answer
        self.assertIn("sakura feeds on weather", said)
        self.assertNotIn("Search words", said)
        switch(self.app.db, "weather", True)
        self.assertNotIn("feed is off", str(self.app.planner.ask("what's the weather tomorrow?").answer))
