import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import env_with_fake_bin, make_app, write_executable

from sakura import desk
from sakura.cli import build_parser
from sakura.focus import be_quiet
from sakura.jobs import MOST_NAGS, JobError


class DeskCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        bare = mock.patch.dict("os.environ", {"DISPLAY": "", "WAYLAND_DISPLAY": "", "SAKURA_SYSTEMD_RUN": ""})
        bare.start()
        self.addCleanup(bare.stop)

    def waiting(self):
        return [each["payload"]["message"] for each in self.app.jobs.list("scheduled")]

    def hurry(self):
        self.app.db.conn.execute("UPDATE jobs SET due_at = '2020-01-01T00:00:00+00:00' WHERE state = 'scheduled'")
        self.app.db.conn.commit()


class ReminderTests(DeskCase):
    def test_the_buttons(self):
        for pressed, left in (("done", 0), ("", 0), ("10m", 1), ("tomorrow", 1)):
            with self.subTest(pressed):
                job, seen = self.app.jobs.submit_reminder("tea <b>"), []
                self.app.jobs.worker(once=True)
                desk.ask_reminder(self.app, job["id"], ask=lambda pop_up: seen.append(pop_up) or pressed)
                self.assertEqual((seen[0].body, len(seen[0].buttons), seen[0].stays_ms), ("tea <b>", 4, 0))
                self.assertEqual(len(self.waiting()), left)
                for each in self.app.jobs.list("scheduled"):
                    self.app.jobs.cancel(each["id"])
        other = self.app.jobs.submit_command(["true"], ["true"])
        with self.assertRaises(JobError):
            desk.ask_reminder(self.app, other["id"], ask=lambda pop_up: "done")

    def test_it_asks_again_until_it_is_done(self):
        job = self.app.jobs.submit_reminder("pay rent", nag_seconds=600)
        self.app.jobs.worker(once=True)
        self.assertEqual(self.waiting(), ["pay rent"])
        self.hurry()
        self.app.jobs.worker(once=True)
        self.assertEqual(self.waiting(), ["pay rent"], "one at a time")
        self.assertEqual(desk.finish(self.app, job["id"]), 1)
        self.assertEqual(self.waiting(), [])

    def test_it_gives_up_after_a_while(self):
        self.app.jobs.submit_reminder("pay rent", nag_seconds=600)
        for _ in range(12):
            self.app.jobs.worker(once=True)
            self.hurry()
        self.assertEqual(len(self.app.jobs.notifications()), 1 + MOST_NAGS)

    def test_a_snooze_asks_once_and_keeps_asking_after_it(self):
        job = self.app.jobs.submit_reminder("pay rent", nag_seconds=600)
        self.app.jobs.worker(once=True)
        desk.ask_reminder(self.app, job["id"], ask=lambda pop_up: "1h")
        self.assertEqual([each["payload"].get("nag") for each in self.app.jobs.list("scheduled")], [600])

    def test_the_worker_gives_it_a_unit_of_its_own(self):
        log, fake = self.tmp / "log", self.tmp / "bin"
        fake.mkdir()
        write_executable(fake / "systemd-run", f'#!/bin/sh\necho "$@" >> {log}\n')
        write_executable(fake / "notify-send", f'#!/bin/sh\necho plain >> {log}\n')
        with mock.patch.dict("os.environ", {**env_with_fake_bin(fake), "DISPLAY": ":9", "SAKURA_SYSTEMD_RUN": "1"}):
            job = self.app.jobs.submit_reminder("secret plan")
            self.app.jobs.worker(once=True)
            said = log.read_text()
            self.assertIn(f"remind --ask {job['id']}", said)
            self.assertNotIn("secret plan", said)
            write_executable(fake / "systemd-run", "#!/bin/sh\nexit 1\n")
            self.app.jobs.submit_reminder("tea")
            self.app.jobs.worker(once=True)
            self.assertIn("plain", log.read_text(), "without a unit it is still shown")


DESKTOP = """
import json, sys
from gi.repository import Gio, GLib
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
node = Gio.DBusNodeInfo.new_for_xml('<node><interface name="org.freedesktop.Notifications"><method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>'
    '<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/></method></interface></node>')
def say(signal, types, *values):
    bus.emit_signal(None, "/org/freedesktop/Notifications", "org.freedesktop.Notifications", signal, GLib.Variant(types, values))
def called(_bus, _who, _path, _interface, _method, given, answer):
    print(json.dumps(given.unpack()), flush=True)
    answer.return_value(GLib.Variant("(u)", (7,)))
    def later():
        say("ActionInvoked", "(us)", 6, "done")
        say(*{"press": ("ActionInvoked", "(us)", 7, "10m"), "close": ("NotificationClosed", "(uu)", 7, 2), "wait": ("NotificationClosed", "(uu)", 6, 2)}[given.unpack()[3]])
    GLib.timeout_add(100, later)
bus.register_object("/org/freedesktop/Notifications", node.interfaces[0], called, None, None)
Gio.bus_own_name_on_connection(bus, "org.freedesktop.Notifications", 0, lambda *_: print("ready", flush=True), None)
GLib.MainLoop().run()
"""


@unittest.skipUnless(shutil.which("dbus-run-session") and importlib.util.find_spec("gi"), "needs dbus-run-session and python3-gi")
class ShowTests(DeskCase):
    def test_the_answer_is_the_one_to_this_pop_up(self):
        """On a bus of its own, with a desktop that answers by the title of the pop-up."""
        (self.tmp / "desktop.py").write_text(DESKTOP)
        (self.tmp / "run.py").write_text("""
import json, subprocess, sys
desktop = subprocess.Popen([sys.executable, sys.argv[1]], stdout=subprocess.PIPE, text=True)
assert desktop.stdout.readline() == "ready\\n"
from sakura.desk import PopUp, show
for title in ("press", "close", "wait"):
    print(json.dumps([show(PopUp(title, "say <b>", (("done", "Done"), ("10m", "Later"))), longest_s=0.5), json.loads(desktop.stdout.readline())]))
desktop.kill()
desktop.wait()
""")
        source = str(Path(desk.__file__).resolve().parents[1])
        done = subprocess.run(["dbus-run-session", "--", sys.executable, str(self.tmp / "run.py"), str(self.tmp / "desktop.py")], capture_output=True, text=True, timeout=60, env={**os.environ, "PYTHONPATH": source})
        rows = [json.loads(row) for row in done.stdout.splitlines()]
        self.assertEqual([row[0] for row in rows], ["10m", "", ""], done.stderr)
        self.assertEqual(rows[0][1][4:6], ["say &lt;b&gt;", ["done", "Done", "10m", "Later"]])


class ClipTests(DeskCase):
    def clipboard(self, text, types="text/plain"):
        self.read = []

        def run(argv, **_):
            self.read.append(argv[1])
            return SimpleNamespace(stdout=types if "--list-types" in argv else text, returncode=0)
        return run

    def test_what_a_text_is(self):
        for text, what in (("ram@example.org", "a mail address"), ("RR123456785NP", "a parcel number"), ("QR 652", "a flight number"), ("9841234567", "a phone number"), ("+977 1-4123456", "a phone number"),
                           ("Rs. 1,250.50", "an amount"), ("20 USD", "an amount"), ("https://example.org/a", "a link"),
                           ("2026-12-26", None), ("1234567890123456", None), ("hello there", None), ("write to ram@example.org today", None), ("", None), ("12:30", None), ("x" * 600, None),
                           ("--help@example.org", None)):
            with self.subTest(text):
                made = desk.offers(text)
                self.assertEqual(made[0][0] if made else None, what)

    def test_every_command_exists_and_works(self):
        parser = build_parser()
        for text in ("ram@example.org", "RR123456785NP", "QR 652", "9841234567", "Rs 500", "https://example.org/a"):
            for _what, _button, command in desk.offers(text):
                with self.subTest(command):
                    args = parser.parse_args(command)
                    if command[0] != "pages":
                        self.assertEqual(args.func(self.app, args), 0)
        self.assertEqual([each["fields"]["number"] for each in self.app.records.list("parcel")], ["RR123456785NP"])
        self.assertEqual(sorted(each["name"] for each in self.app.contacts.list()), ["9841234567", "ram"])

    def test_a_secret_is_not_read(self):
        run = self.clipboard("ram@example.org", types=f"text/plain\n{desk.SECRET_TYPE}")
        self.assertIsNone(desk.read_clipboard(run))
        self.assertEqual(self.read, ["--list-types"])
        self.assertIsNone(desk.read_clipboard(self.clipboard("", types="image/png")))

    def test_the_watcher_offers_and_does_not_show_the_text(self):
        seen, did = [], []
        run = self.clipboard("ram@example.org")
        desk.on_copy(self.app, run, ask=lambda pop_up: seen.append(str(pop_up)) or "1", act=did.append)
        self.assertNotIn("ram@", seen[0])
        self.assertEqual(did, [["contacts", "add", "--email=ram@example.org", "--", "ram"]])
        for text in ("https://example.org", "some words"):
            desk.on_copy(self.app, self.clipboard(text), ask=lambda pop_up: self.fail("asked"), act=did.append)
        be_quiet(self.app.db, 10)
        desk.on_copy(self.app, run, ask=lambda pop_up: self.fail("asked"), act=did.append)
        self.assertEqual(self.app.db.conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0], 0)

    def test_switching(self):
        calls = []

        def run(argv, **_):
            calls.append(argv[2:])
            return SimpleNamespace(returncode=0, stderr="")
        path = Path(self.app.paths.systemd_user_dir) / "sakura-clip.service"
        self.assertIsNone(desk.switch(self.app, "clip", True, run))
        self.assertIn("clip seen", path.read_text())
        self.assertEqual([each[0] for each in calls], ["daemon-reload", "enable", "restart"])
        self.assertIsNone(desk.switch(self.app, "clip", False, run))
        self.assertFalse(path.exists())
        self.assertIsNone(desk.switch(self.app, "clip", False, run))


class TrayTests(DeskCase):
    def test_the_glance(self):
        now = datetime.now(timezone.utc)
        self.assertEqual((desk.glance(self.app)["state"], desk.glance(self.app)["lines"]), ("fine", ["Nothing is coming up"]))
        self.app.calendar.add_event(summary="Standup", start=(now + timedelta(hours=2)).isoformat(), end=(now + timedelta(hours=3)).isoformat())
        self.app.jobs.submit_reminder("tea", due_at="+1h")
        self.app.jobs.submit_reminder("bins", due_at="+2h")
        lines = desk.glance(self.app)["lines"]
        self.assertTrue(lines[0].endswith("Standup") and lines[1].endswith("tea, and 1 more"), lines)
        be_quiet(self.app.db, 10)
        self.assertEqual(desk.glance(self.app)["state"], "quiet")
        self.app.jobs.worker(once=True)
        self.assertEqual(desk.glance(self.app, now + timedelta(minutes=20))["state"], "needs", "the worker has stopped")


if __name__ == "__main__":
    unittest.main()
