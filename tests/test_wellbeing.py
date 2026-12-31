import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.wellbeing import (
    WellbeingError,
    build_wellbeing_trends,
    format_checkin,
    trend_lines,
)

REPO = Path(__file__).resolve().parents[1]


class WellbeingCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.sakura_home)
        self.env["SAKURA_CONFIG"] = str(self.sakura_home / "config.toml")
        self.env["TZ"] = "UTC"
        self.addCleanup(self._tmp.cleanup)

    def open_app(self):
        app = make_app(self.tmp)
        self.addCleanup(app.close)
        return app

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )


class WellbeingStoreTests(WellbeingCase):
    def test_sleep_alone_and_what_was_there_before(self):
        import sqlite3
        import tempfile

        from sakura import db as schema
        from sakura.wellbeing import WellbeingStore, build_wellbeing_trends, format_checkin, trend_lines

        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "s.db"
            old = sqlite3.connect(path)
            old.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            for version, sql in schema.MIGRATIONS:
                if version < 22:
                    old.executescript(sql)
                    old.execute("INSERT INTO schema_migrations VALUES(?, 'x')", (version,))
            old.execute("INSERT INTO wellbeing_checkins VALUES(7, '2026-12-30', 4, 3, 7.5, 2, 'a good day', 'then', 'then')")
            old.commit()
            old.close()
            with schema.Database(path) as fresh:
                self.assertEqual([tuple(each) for each in fresh.conn.execute("SELECT * FROM wellbeing_checkins")], [(7, "2026-12-30", 4, 3, 7.5, 2, "a good day", "then", "then")])
                self.assertEqual(fresh.conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                store = WellbeingStore(fresh)
                kept = store.add(mood=None, sleep_hours=6.5, date="2026-12-31")
                self.assertEqual((kept["id"], kept["mood"], kept["sleep_hours"]), (8, None, 6.5))
                self.assertNotIn("mood", format_checkin(kept))
                lines = trend_lines(build_wellbeing_trends(store, end_date=date(2026, 12, 31), days=7))
                self.assertEqual(lines[-1], "Latest 2026-12-31: sleep 6.5 h/night")
                self.assertIn("- Mood: 4/5", "\n".join(lines))
                self.assertEqual(store.edit("2026-12-31", mood=3)["sleep_hours"], 6.5)
                with self.assertRaises(WellbeingError):
                    store.add(mood=None, date="2026-12-29")

    def test_checkin_crud_filters_validation_and_secure_delete(self):
        app = self.open_app()
        store = app.wellbeing
        first = store.add(
            date="2026-12-20", mood=3, energy=2, sleep_hours=6.5, stress=4,
            note="slept badly", now="2026-12-20T21:00:00Z",
        )
        self.assertEqual(
            (first["date"], first["mood"], first["energy"], first["sleep_hours"], first["stress"], first["note"]),
            ("2026-12-20", 3, 2, 6.5, 4, "slept badly"),
        )
        self.assertEqual((first["created_at"], first["updated_at"]), ("2026-12-20T21:00:00+00:00", "2026-12-20T21:00:00+00:00"))
        with self.assertRaises(WellbeingError) as caught:
            store.add(date="2026-12-20", mood=4)
        self.assertIn("already exists", str(caught.exception))
        with mock.patch("sakura.wellbeing.city_today", return_value=date(2026, 12, 26)):
            today = store.add(mood=5, now="2026-12-26T08:00:00Z")
        self.assertEqual(today["date"], "2026-12-26")
        self.assertEqual((today["energy"], today["sleep_hours"], today["stress"], today["note"]), (None, None, None, ""))
        store.add(date="2026-12-25", mood=4, energy=4, sleep_hours=8.0, stress=2, now="2026-12-25T21:00:00Z")

        for kwargs in (
            {"date": "2026-12-21", "mood": 0},
            {"date": "2026-12-21", "mood": 6},
            {"date": "2026-12-21", "mood": True},
            {"date": "2026-12-21", "mood": 3, "energy": 0},
            {"date": "2026-12-21", "mood": 3, "energy": 6},
            {"date": "2026-12-21", "mood": 3, "energy": True},
            {"date": "2026-12-21", "mood": 3, "stress": 6},
            {"date": "2026-12-21", "mood": 3, "sleep_hours": -0.1},
            {"date": "2026-12-21", "mood": 3, "sleep_hours": 24.1},
            {"date": "2026-12-21", "mood": 3, "sleep_hours": float("nan")},
            {"date": "2026-12-21", "mood": 3, "sleep_hours": float("inf")},
            {"date": "2026-12-21", "mood": 3, "sleep_hours": True},
            {"date": "2026-12-21", "mood": 3, "note": "bad\x00note"},
            {"date": "2026-02-30", "mood": 3},
            {"date": "not-a-date", "mood": 3},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WellbeingError):
                    store.add(**kwargs)
        with self.assertRaises(WellbeingError):
            store.add(date="2026-12-21", mood=3, note="x" * 2001)

        self.assertEqual(store.resolve("2026-12-20")["id"], first["id"])
        self.assertEqual(store.resolve(str(first["id"]))["date"], "2026-12-20")
        with self.assertRaises(WellbeingError):
            store.resolve("2020-01-01")
        with self.assertRaises(WellbeingError):
            store.resolve("bad-ref")
        self.assertEqual([item["date"] for item in store.list()], ["2026-12-26", "2026-12-25", "2026-12-20"])
        self.assertEqual([item["date"] for item in store.list(from_date="2026-12-24", to_date="2026-12-26")],
                         ["2026-12-26", "2026-12-25"])
        self.assertEqual([item["date"] for item in store.list(days=2, today=date(2026, 12, 26))],
                         ["2026-12-26", "2026-12-25"])
        self.assertEqual([item["date"] for item in store.list(limit=1)], ["2026-12-26"])
        for kwargs in (
            {"days": 0},
            {"days": 366},
            {"days": True},
            {"days": 2, "from_date": "2026-12-20"},
            {"from_date": "2026-12-26", "to_date": "2026-12-20"},
            {"limit": 0},
            {"limit": 5001},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WellbeingError):
                    store.list(**kwargs)

        edited = store.edit("2026-12-20", mood=4, energy=None, sleep_hours=None, stress=3, note="better")
        self.assertEqual((edited["mood"], edited["energy"], edited["sleep_hours"], edited["stress"], edited["note"]),
                         (4, None, None, 3, "better"))
        self.assertEqual(edited["created_at"], first["created_at"])
        self.assertNotEqual(edited["updated_at"], first["updated_at"])
        edited2 = store.edit(edited["id"], energy=5)
        self.assertEqual(edited2["energy"], 5)
        for call in (
            lambda: store.edit("2026-12-20"),
            lambda: store.edit("2026-12-20", unknown=1),
            lambda: store.edit("2026-12-20", mood=9),
            lambda: store.edit("2020-01-01", mood=3),
        ):
            with self.assertRaises(WellbeingError):
                call()
        self.assertTrue(any("energy 5/5" in format_checkin(edited2) for _ in [0]))
        self.assertTrue(store.delete("2026-12-25"))
        self.assertFalse(store.delete("2026-12-25"))
        self.assertEqual([item["date"] for item in store.list()], ["2026-12-26", "2026-12-20"])
        secret = store.add(date="2026-12-19", mood=2, note="SECRET-WELLBEING-NOTE-9999")
        self.assertTrue(store.delete(secret["id"]))
        self.assertNotIn(b"SECRET-WELLBEING-NOTE-9999", app.paths.db_path.read_bytes())


class WellbeingTrendTests(WellbeingCase):
    def test_trends_averages_deltas_streak_empty_and_validation(self):
        app = self.open_app()
        store = app.wellbeing
        store.add(date="2026-12-18", mood=2, energy=2, sleep_hours=6.0, stress=5, note="PRIVATE-TREND-NOTE")
        store.add(date="2026-12-20", mood=3, energy=2, sleep_hours=6.5, stress=4, note="PRIVATE-TREND-NOTE")
        store.add(date="2026-12-21", mood=4, energy=3, sleep_hours=7.0, stress=3)
        store.add(date="2026-12-24", mood=3, energy=3, sleep_hours=7.5, stress=3)
        store.add(date="2026-12-25", mood=4, energy=4, sleep_hours=8.0, stress=2)
        store.add(date="2026-12-26", mood=5, energy=4, sleep_hours=7.5, stress=2)

        output = build_wellbeing_trends(store, end_date=date(2026, 12, 26), days=7)
        self.assertEqual(
            (output["as_of"], output["from_date"], output["to_date"], output["days"]),
            ("2026-12-26", "2026-12-20", "2026-12-26", 7),
        )
        self.assertEqual(
            (output["count"], output["missing_days"], output["coverage_pct"], output["current_streak"]),
            (5, 2, 71.4, 3),
        )
        self.assertEqual(output["averages"], {"mood": 3.8, "energy": 3.2, "sleep_hours": 7.3, "stress": 2.8})
        self.assertEqual(output["previous"]["from_date"], "2026-12-13")
        self.assertEqual(output["previous"]["to_date"], "2026-12-19")
        self.assertEqual(output["previous"]["count"], 1)
        self.assertEqual(output["previous"]["averages"], {"mood": 2.0, "energy": 2.0, "sleep_hours": 6.0, "stress": 5.0})
        self.assertEqual(output["deltas"], {"mood": 1.8, "energy": 1.2, "sleep_hours": 1.3, "stress": -2.2})
        self.assertEqual(output["latest"], {"date": "2026-12-26", "mood": 5, "energy": 4, "sleep_hours": 7.5, "stress": 2})
        self.assertEqual([entry["date"] for entry in output["entries"]],
                         ["2026-12-20", "2026-12-21", "2026-12-24", "2026-12-25", "2026-12-26"])
        self.assertNotIn("PRIVATE-TREND-NOTE", json.dumps(output))
        lines = trend_lines(output)
        self.assertIn("Wellbeing — last 7 day(s) ending 2026-12-26: 5 check-in(s), 2 day(s) missing, current streak 3 day(s).", lines[0])
        self.assertIn("- Mood: 3.8/5 (up 1.8 vs previous 7 day(s))", lines)
        self.assertIn("- Energy: 3.2/5 (up 1.2 vs previous 7 day(s))", lines)
        self.assertIn("- Sleep: 7.3 h/night (up 1.3 vs previous 7 day(s))", lines)
        self.assertIn("- Stress: 2.8/5 (down 2.2 vs previous 7 day(s))", lines)
        self.assertTrue(any("Latest 2026-12-26: mood 5/5, energy 4/5, sleep 7.5 h/night, stress 2/5" in line for line in lines))

        single = build_wellbeing_trends(store, end_date=date(2026, 12, 20), days=1)
        self.assertEqual((single["count"], single["missing_days"], single["current_streak"]), (1, 0, 1))
        self.assertEqual(single["averages"], {"mood": 3.0, "energy": 2.0, "sleep_hours": 6.5, "stress": 4.0})
        self.assertEqual(single["previous"]["count"], 0)
        self.assertEqual(single["deltas"], {"mood": None, "energy": None, "sleep_hours": None, "stress": None})

        empty = build_wellbeing_trends(store, end_date=date(2027, 1, 5), days=7)
        self.assertEqual((empty["count"], empty["missing_days"], empty["current_streak"], empty["latest"]), (0, 7, 0, None))
        self.assertEqual(empty["entries"], [])
        self.assertIn("No wellbeing check-ins in the 7 day(s) ending 2027-01-05", "\n".join(trend_lines(empty)))
        for bad in (0, 366, True, -1):
            with self.subTest(days=bad):
                with self.assertRaises(WellbeingError):
                    build_wellbeing_trends(store, end_date=date(2026, 12, 26), days=bad)


class WellbeingCapabilityCliTests(WellbeingCase):
    def add_week(self, app):
        app.wellbeing.add(date="2026-12-20", mood=3, energy=2, sleep_hours=6.5, stress=4)
        app.wellbeing.add(date="2026-12-21", mood=4, energy=3, sleep_hours=7.0, stress=3)
        app.wellbeing.add(date="2026-12-24", mood=3, energy=3, sleep_hours=7.5, stress=3)
        app.wellbeing.add(date="2026-12-25", mood=4, energy=4, sleep_hours=8.0, stress=2)
        app.wellbeing.add(date="2026-12-26", mood=5, energy=4, sleep_hours=7.5, stress=2)

    def test_instant_and_verified_capabilities(self):
        app = self.open_app()
        self.add_week(app)
        with mock.patch("sakura.wellbeing.city_today", return_value=date(2026, 12, 26)):
            trend = answer_now(app, "wellbeing trends")
            self.assertIsNotNone(trend)
            self.assertEqual(trend.capability_id, "wellbeing.trends")
            self.assertIn("Wellbeing — last 14 day(s) ending 2026-12-26", trend.answer)
            self.assertIn("Mood:", trend.answer)
            self.assertTrue(trend.result.verification["passed"])
            mood = answer_now(app, "how is my mood")
            self.assertIsNotNone(mood)
            self.assertEqual(mood.capability_id, "wellbeing.trends")
            self.assertIn("Mood:", mood.answer)
            sleep = answer_now(app, "how have I been sleeping")
            self.assertIsNotNone(sleep)
            self.assertEqual(sleep.capability_id, "wellbeing.trends")
            self.assertIn("hours a night on average, over 5 nights", sleep.answer)
            self.assertTrue(sleep.result.verification["passed"])
            week = answer_now(app, "how am I doing this week")
            self.assertIsNotNone(week)
            self.assertEqual(week.capability_id, "wellbeing.trends")
            self.assertEqual(week.args.get("days"), 7)
            self.assertIn("Wellbeing — last 7 day(s) ending 2026-12-26", week.answer)
            self.assertIn("current streak 3 day(s)", week.answer)
            self.assertTrue(week.result.verification["passed"])

        empty_root = self.tmp / "empty"
        (empty_root / "home").mkdir(parents=True)
        empty_app = make_app(empty_root)
        self.addCleanup(empty_app.close)
        with mock.patch("sakura.wellbeing.city_today", return_value=date(2026, 12, 26)):
            empty = answer_now(empty_app, "wellbeing trends")
            self.assertIsNotNone(empty)
            self.assertIn("No wellbeing check-ins", empty.answer)
            self.assertTrue(empty.result.verification["passed"])
        cap = app.registry.get("wellbeing.trends")
        self.assertTrue(cap.model_local_only)
        self.assertTrue(cap.on_shelf)
        preview = app.executor.execute("wellbeing.trends", {}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        result = app.executor.execute(
            "wellbeing.trends", {"on": "2026-12-26", "days": 7}, actor="user", source="cli"
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["averages"]["mood"], 3.8)
        self.assertEqual(result.output["current_streak"], 3)
        for args in (
            {"on": "2026-02-30"},
            {"days": 0},
            {"days": 366},
            {"on": "2026-12-26", "days": True},
        ):
            with self.subTest(args=args):
                bad = app.executor.execute("wellbeing.trends", args, actor="user", source="cli")
                self.assertNotEqual(bad.status, "succeeded")

    def test_cli_gateway_and_v10_bundle(self):
        app = self.open_app()
        res = self.run_cli(
            "wellbeing", "add", "--date", "2026-12-20", "--mood", "3", "--energy", "2",
            "--sleep", "6.5", "--stress", "4", "--note", "slept badly", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        first = json.loads(res.stdout)
        self.assertEqual((first["date"], first["mood"], first["energy"], first["sleep_hours"], first["stress"], first["note"]),
                         ("2026-12-20", 3, 2, 6.5, 4, "slept badly"))
        res = self.run_cli("wellbeing", "add", "--date", "2026-12-26", "--mood", "5", "--energy", "4", "--sleep", "7.5", "--stress", "2", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        second = json.loads(res.stdout)
        for args in (
            ("wellbeing", "add", "--date", "2026-12-20", "--mood", "4"),
            ("wellbeing", "add", "--date", "2026-12-21", "--mood", "6"),
            ("wellbeing", "add", "--date", "2026-12-21", "--mood", "3", "--sleep", "25"),
            ("wellbeing", "add", "--date", "2026-02-30", "--mood", "3"),
            ("wellbeing", "add", "--date", "2026-12-22", "--mood", "3", "--energy", "9"),
            ("wellbeing", "add", "--date", "2026-12-22", "--mood", "0"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
                self.assertIn("error:", bad.stderr)
        res = self.run_cli("wellbeing", "list", "--json")
        self.assertEqual([item["date"] for item in json.loads(res.stdout)], ["2026-12-26", "2026-12-20"])
        res = self.run_cli("wellbeing", "list", "--from", "2026-12-25", "--to", "2026-12-26", "--json")
        self.assertEqual([item["date"] for item in json.loads(res.stdout)], ["2026-12-26"])
        res = self.run_cli("wellbeing", "list")
        self.assertIn("mood 5/5", res.stdout)
        res = self.run_cli("wellbeing", "show", "2026-12-20", "--json")
        self.assertEqual(json.loads(res.stdout)["note"], "slept badly")
        res = self.run_cli("wellbeing", "show", str(second["id"]))
        self.assertIn("mood 5/5", res.stdout)
        res = self.run_cli("wellbeing", "edit", "2026-12-20", "--mood", "4", "--energy", "none", "--sleep", "none", "--stress", "3", "--note", "", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        edited = json.loads(res.stdout)
        self.assertEqual((edited["mood"], edited["energy"], edited["sleep_hours"], edited["stress"], edited["note"]),
                         (4, None, None, 3, ""))
        self.assertEqual(self.run_cli("wellbeing", "edit", "2026-12-20").returncode, 1)
        self.assertEqual(self.run_cli("wellbeing", "edit", "2026-12-20", "--sleep", "25").returncode, 1)
        res = self.run_cli("wellbeing", "trend", "--on", "2026-12-26", "--days", "7", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        result = json.loads(res.stdout)
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue(result["verification"]["passed"])
        self.assertEqual((result["output"]["count"], result["output"]["current_streak"]), (2, 1))
        res = self.run_cli("wellbeing", "trend", "--on", "2026-12-26", "--days", "7", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (wellbeing.trends)", res.stdout)
        self.assertIn("Wellbeing — last 7 day(s) ending 2026-12-26", res.stdout)
        self.assertIn("verification: passed", res.stdout)
        self.assertEqual(self.run_cli("wellbeing", "trend", "--on", "2026-02-30").returncode, 1)
        self.assertEqual(self.run_cli("wellbeing", "trend", "--days", "0").returncode, 1)
        res = self.run_cli("wellbeing", "delete", "2026-12-20", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["deleted"])
        self.assertEqual(self.run_cli("wellbeing", "delete", "2026-12-20").returncode, 1)

        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        self.assertTrue(gateway.handle_line("wellbeing"))
        text = "\n".join(said)
        self.assertIn("provenance: explicit local wellbeing check-ins", text)
        self.assertIn("2026-12-26", text)
        said.clear()
        self.assertTrue(gateway.handle_line("wellbeing show 2026-12-26"))
        self.assertIn("mood 5/5", "\n".join(said))
        said.clear()
        self.assertTrue(gateway.handle_line("wellbeing trend 7"))
        text = "\n".join(said)
        self.assertIn("verification: passed", text)
        self.assertTrue("Wellbeing —" in text or "No wellbeing check-ins" in text)

        # Data bundle v10 round-trip, delete, restore, replace and v9 legacy.
        app.wellbeing.add(date="2026-12-25", mood=4, energy=4, sleep_hours=8.0, stress=2, note="good day")
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v12")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(len(bundle["wellbeing"]), 2)
        path = self.tmp / "bundle.json"
        app.data.export_to(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"]["wellbeing"], 2)
        live = app.data.verify_live()
        self.assertTrue(live["ok"], live)
        self.assertEqual(live["summary"]["wellbeing"], 2)
        deleted = app.data.delete("wellbeing", apply=True)
        self.assertEqual((deleted["applied"], deleted["wellbeing"]), (True, 2))
        self.assertEqual(app.wellbeing.list(), [])
        restored = app.data.restore_from(path, apply=True)
        self.assertEqual(restored["added"]["wellbeing"], 2)
        self.assertEqual(app.wellbeing.get_by_date("2026-12-25")["note"], "good day")
        again = app.data.restore_from(path, apply=True)
        self.assertEqual(again["wellbeing"]["to_add"], 0)
        app.wellbeing.add(date="2026-12-27", mood=3)
        with self.assertRaises(DataError):
            app.data.restore_from(path, apply=True, replace=True)
        replaced = app.data.restore_from(path, apply=True, replace=True, confirm_replace=True)
        self.assertEqual(replaced["added"]["wellbeing"], 2)
        self.assertEqual(len(app.wellbeing.list()), 2)
        bad = app.data.export_data()
        bad["wellbeing"][0]["mood"] = 9
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        duplicate = app.data.export_data()
        duplicate["wellbeing"].append(dict(duplicate["wellbeing"][0]))
        duplicate["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(duplicate)}
        duplicate_path = self.tmp / "duplicate.json"
        duplicate_path.write_text(json.dumps(duplicate), encoding="utf-8")
        duplicate_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(duplicate_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        legacy = {
            "schema_version": "sakura.data-export/v9",
            "exported_at": "2026-12-26T10:00:00+00:00",
            "memories": [],
            "conversations": [],
            "contacts": [],
            "drafts": [],
            "waiting": [],
            "commitments": [],
            "renewals": [],
            "mail": [],
            "captures": [],
            "expenses": [],
            "watched_folders": [],
            "watched_files": [],
            "watcher_events": [],
            "goals": [],
        }
        legacy["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(legacy)}
        legacy_path = self.tmp / "v9.json"
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        legacy_path.chmod(0o600)
        self.assertTrue(app.data.verify_file(legacy_path)["ok"])
        result = app.data.restore_from(legacy_path, apply=True, replace=True, confirm_replace=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["added"]["wellbeing"], 0)
        self.assertEqual(result["added"]["goals"], 0)


if __name__ == "__main__":
    unittest.main()
