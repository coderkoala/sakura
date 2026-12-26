import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import env_with_fake_bin, make_app, write_executable

from sakura import devices
from sakura.devices import DeviceError
from sakura.focus import be_quiet
from sakura.remote import load_remote
from sakura.desk import finish
from sakura.rules import load_rules, tick

PHONE = "a1b2c3d4e5f6a7b8c9d0"
NEW, OLD = "b" * 20, "c" * 20


class DeviceCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.bin, self.log = self.tmp / "bin", self.tmp / "log"
        self.bin.mkdir()
        (self.tmp / "home").mkdir()
        write_executable(self.bin / "kdeconnect-cli", f'#!/bin/sh\ncase "$1" in --list-devices) echo "- My Phone: {PHONE} (paired and reachable)"; echo "- New: one: {NEW} (reachable)"; echo "- Old: {OLD} (paired)"; echo "3 devices found" >&2;; *) echo "$@" >> {self.log}; [ ! -e {self.tmp}/away ] || {{ echo "Device not reachable" >&2; exit 1; }};; esac\n')
        patch = mock.patch.dict("os.environ", {**env_with_fake_bin(self.bin), "DISPLAY": "", "WAYLAND_DISPLAY": "", "SAKURA_SYSTEMD_RUN": ""})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def sent(self):
        return self.log.read_text().splitlines() if self.log.exists() else []


class PhoneTests(DeviceCase):
    def test_nothing_goes_to_a_phone_that_was_not_chosen(self):
        self.assertIn("no phone is chosen", devices.tell_phone(self.app.db, "x"))
        self.app.jobs.submit_reminder("tea", phone=True)
        self.app.jobs.worker(once=True)
        self.assertEqual(self.sent(), [])
        with self.assertRaises(DeviceError):
            devices.choose(self.app.db, "Other")
        self.assertEqual(devices.choose(self.app.db, "my phone")["id"], PHONE)
        self.assertIsNone(devices.choose(self.app.db, None))
        self.assertIsNone(devices.chosen(self.app.db))

    def test_a_phone_that_is_only_seen_is_not_chosen(self):
        self.assertEqual([(each["name"], each["paired"], each["here"]) for each in devices.phones()], [("My Phone", True, True), ("New: one", False, True), ("Old", True, False)])
        with self.assertRaisesRegex(DeviceError, "not paired yet"):
            devices.choose(self.app.db, "New: one")
        self.assertIsNone(devices.chosen(self.app.db))

    def test_reminders(self):
        devices.choose(self.app.db, "My Phone")
        self.app.jobs.submit_reminder("tea")
        self.app.jobs.submit_reminder("--device=x pay", phone=True)
        self.app.jobs.worker(once=True)
        self.assertEqual(self.sent(), [f"--device {PHONE} --ping-msg=--device=x pay"])
        be_quiet(self.app.db, 10)
        self.app.jobs.submit_reminder("later", phone=True)
        self.app.jobs.worker(once=True)
        self.assertEqual(len(self.sent()), 1)

    def test_one_that_is_not_answered_goes_to_the_phone(self):
        devices.choose(self.app.db, "My Phone")
        self.app.jobs.submit_reminder("rent", nag_seconds=600)
        counts = []
        for _ in range(4):
            self.app.jobs.worker(once=True)
            counts.append(len(self.sent()))
            self.app.db.conn.execute("UPDATE jobs SET due_at = '2020-01-01T00:00:00+00:00' WHERE state = 'scheduled'")
            self.app.db.conn.commit()
        self.assertEqual(counts, [0, 0, 1, 2])

    def test_a_phone_out_of_reach_stops_nothing(self):
        devices.choose(self.app.db, "My Phone")
        (self.tmp / "away").touch()
        job = self.app.jobs.submit_reminder("tea", phone=True)
        self.app.jobs.worker(once=True)
        self.assertEqual(self.app.jobs.get(job["id"])["state"], "succeeded")
        self.assertTrue(any(each["stream"] == "phone" and "not reachable" in each["line"] for each in self.app.jobs.logs(job["id"])))

    def test_what_the_phone_missed_comes_when_it_is_back(self):
        devices.choose(self.app.db, "My Phone")
        (self.tmp / "away").touch()
        jobs = [self.app.jobs.submit_reminder(text, phone=True) for text in ("tea", "rent")]
        self.app.jobs.worker(once=True)
        before = len(self.sent())
        with mock.patch("sakura.devices.phones", lambda run: [{"id": PHONE, "paired": True, "here": False}]):
            self.assertEqual(devices.tell_missed(self.app.db), 0)
        self.assertEqual(len(self.sent()), before, "it is not tried while the phone is away")
        finish(self.app, jobs[1]["id"])
        (self.tmp / "away").unlink()
        self.assertEqual((devices.tell_missed(self.app.db), devices.tell_missed(self.app.db)), (1, 0))
        self.assertRegex(self.sent()[-1], r"--ping-msg=tea \(from \d\d:\d\d\)$")
        devices.missed(self.app.db, "old", "x", datetime.now(timezone.utc) - timedelta(hours=13))
        self.assertEqual(devices.tell_missed(self.app.db), 0)
        self.assertEqual(devices._kept(self.app.db), [])

    def test_a_rule(self):
        devices.choose(self.app.db, "My Phone")
        path = self.app.paths.rules_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('[rules.a]\nwhen = "due"\nphone = true\n[rules.b]\nwhen = "due"')
        self.app.rules = load_rules(path)
        self.app.records.add("bill", "Rent", due="2026-12-01")
        tick(self.app)
        self.assertEqual(len(self.sent()), 1)
        self.assertIn("Rent", self.sent()[0])


class SendTests(DeviceCase):
    def setUp(self):
        super().setUp()
        self.there = self.tmp / "there"
        self.there.mkdir()
        write_executable(self.bin / "ssh", f'#!/bin/sh\ncd {self.there}\nfor last; do :; done\nexec sh -c "$last"\n')
        write_executable(self.bin / "scp", f'#!/bin/sh\nwhile [ "$1" != "--" ]; do shift; done\ncp "$2" "{self.there}/${{3#*:}}"\n[ ! -e {self.tmp}/broken ] || echo x >> "{self.there}/${{3#*:}}"\n')
        path = self.tmp / "remote.toml"
        path.write_text('[hosts.box]\nssh = "box"\nenvironment = "development"\n[hosts.live]\nssh = "live"\n')
        self.app.remote = load_remote(path)
        self.file = self.tmp / "home" / "a photo.jpg"
        self.file.write_text("picture")

    def test_to_a_computer(self):
        self.assertTrue(devices.send(self.app, str(self.file), "box")["checked"])
        self.assertEqual((self.there / "a photo.jpg").read_text(), "picture")
        with self.assertRaisesRegex(DeviceError, "already"):
            devices.send(self.app, str(self.file), "box")
        (self.there / "a photo.jpg").unlink()
        with self.assertRaisesRegex(DeviceError, "production"):
            devices.send(self.app, str(self.file), "live")
        (self.tmp / "broken").touch()
        with self.assertRaisesRegex(DeviceError, "not the same"):
            devices.send(self.app, str(self.file), "live", yes=True)

    def test_what_is_refused(self):
        key = self.tmp / "home" / "id_rsa"
        key.write_text("x")
        odd = self.tmp / "home" / "a;b.txt"
        odd.write_text("x")
        for what, to in ((str(key), "box"), (str(odd), "box"), ("/no/such", "box"), (str(self.file), "nowhere"), (str(self.file), "phone"), ("https://example.org", "box")):
            with self.subTest(what=what, to=to), self.assertRaises(DeviceError):
                devices.send(self.app, what, to)
        self.assertEqual(list(self.there.iterdir()), [])

    def test_to_the_phone(self):
        devices.choose(self.app.db, "My Phone")
        devices.send(self.app, str(self.file), "phone")
        devices.send(self.app, "https://example.org/a", "My Phone")
        self.assertEqual([each.split("--share=")[1] for each in self.sent()], [str(self.file), "https://example.org/a"])


class BackupTests(DeviceCase):
    def test_age_and_proof(self):
        place = self.tmp / "backups"
        (place / "deep").mkdir(parents=True)
        for name, days in (("old.json", 9), ("deep/new.json", 3)):
            (place / name).write_text(json.dumps({"memories": []}))
            stamp = time.time() - days * 86400
            os.utime(place / name, (stamp, stamp))
        self.app.records.add("backup", "Laptop", fields={"path": str(place)})
        self.app.records.add("backup", "Weekly", fields={"path": str(place), "days": 7})
        self.app.records.add("backup", "Gone", fields={"path": str(self.tmp / "no")})
        rows = {each["title"]: each for each in devices.backups(self.app)}
        self.assertEqual([(rows[name]["old"], rows[name]["days"]) for name in ("Laptop", "Weekly", "Gone")], [(True, 3.0), (False, 3.0), (True, None)])
        self.assertTrue(devices.prove(self.app, "Laptop")["readable"])
        self.assertIsNotNone(next(each for each in devices.backups(self.app) if each["title"] == "Laptop")["proven"])
        (place / "bad.json").write_text("{")
        self.assertFalse(devices.prove(self.app, "Weekly")["readable"])
        self.assertIsNone(next(each for each in devices.backups(self.app) if each["title"] == "Weekly")["proven"], "a backup that cannot be read is not proven")

    def test_restic_without_its_password(self):
        repo = self.tmp / "repo"
        (repo / "snapshots").mkdir(parents=True)
        (repo / "config").write_text("x")
        (repo / "snapshots" / "abc").write_text("x")
        stamp = time.time() - 86400
        os.utime(repo / "snapshots" / "abc", (stamp, stamp))
        self.app.records.add("backup", "Disk", fields={"path": str(repo)})
        self.assertEqual(devices.backups(self.app)[0]["days"], 1.0)
        with self.assertRaisesRegex(DeviceError, "password"):
            devices.prove(self.app, "Disk")

    def test_after_a_start(self):
        health = {"checks": {name: {"status": "green"} for name in ("jobs_timer", "model_server", "embedding_server")}}
        with mock.patch("sakura.machine._failed_units", return_value=["drkonqi-coredump-processor@.service"]), mock.patch("sakura.machine._missing_mounts", return_value=[]):
            self.assertTrue(devices.started(self.app, health)["fine"])
            health["checks"]["jobs_timer"]["status"] = "red"
            self.assertEqual(devices.started(self.app, health)["wrong"], ["reminders do not run"])


if __name__ == "__main__":
    unittest.main()
