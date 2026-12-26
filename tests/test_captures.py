import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from support import make_app

from sakura import hotkey
from sakura.captures import CaptureError, parse_capture
from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.instant import answer_now

REPO = Path(__file__).resolve().parents[1]


class CaptureParseTests(unittest.TestCase):
    def test_parse_prefixes_heuristics_and_validation(self):
        now = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)
        base = date(2026, 12, 26)
        todo = parse_capture("todo: call Priya by Friday", now=now, base_date=base)
        self.assertEqual(todo["destination"], "todo")
        self.assertEqual(todo["fields"]["task"], "call Priya")
        self.assertEqual(todo["fields"]["due_date"], "2027-01-01")
        self.assertIn("Friday", todo["fields"]["due_text"])
        reminder = parse_capture("remind: stretch @ 2030-01-01T09:00:00+00:00", now=now, base_date=base)
        self.assertEqual(reminder["destination"], "reminder")
        self.assertEqual(reminder["fields"]["text"], "stretch")
        self.assertEqual(reminder["fields"]["at"], "2030-01-01T09:00:00+00:00")
        relative = parse_capture("remind: water plants in 10m", now=now, base_date=base)
        self.assertEqual(relative["fields"]["text"], "water plants")
        self.assertEqual(relative["fields"]["at"], "2026-12-26T09:10:00+00:00")
        at_clock = parse_capture("remind: call bank at 2030-01-02 10:00", now=now, base_date=base)
        self.assertEqual(at_clock["fields"]["text"], "call bank")
        self.assertEqual(datetime.fromisoformat(at_clock["fields"]["at"]), datetime(2030, 1, 2, 10).astimezone())  # the clock on the wall here
        no_time = parse_capture("remind: stretch", now=now, base_date=base)
        self.assertEqual(no_time["destination"], "reminder")
        self.assertIsNone(no_time["fields"]["at"])
        note = parse_capture("note: remember the milk", now=now, base_date=base)
        self.assertEqual(note, {"destination": "note", "fields": {"text": "remember the milk"}})
        event = parse_capture("event: Team meeting @ 2026-12-28 10:00-11:00", now=now, base_date=base)
        self.assertEqual(event["destination"], "event")
        self.assertEqual(event["fields"]["summary"], "Team meeting")
        self.assertEqual((event["fields"]["start"], event["fields"]["end"]), ("2026-12-28T10:00:00", "2026-12-28T11:00:00"))
        leading = parse_capture("event: 2026-12-28 10:00-11:00 Dentist", now=now, base_date=base)
        self.assertEqual(leading["fields"]["summary"], "Dentist")
        one_hour = parse_capture("event: Coffee @ 2026-12-28 10:00 UTC", now=now, base_date=base)
        self.assertEqual(one_hour["fields"]["end"], "2026-12-28T11:00:00")
        self.assertEqual(one_hour["fields"]["timezone"], "UTC")
        expense = parse_capture("expense: 450 NPR lunch on 2026-12-25", now=now, base_date=base)
        self.assertEqual(expense["destination"], "expense")
        self.assertEqual(expense["fields"], {"amount": "450", "currency": "NPR", "note": "lunch", "spent_on": "2026-12-25"})
        dollar = parse_capture("expense: $12.50 coffee", now=now, base_date=base)
        self.assertEqual((dollar["fields"]["amount"], dollar["fields"]["currency"], dollar["fields"]["note"]), ("12.50", "USD", "coffee"))
        heuristic = parse_capture("NPR 300 taxi", now=now, base_date=base)
        self.assertEqual(heuristic["destination"], "expense")
        self.assertEqual(heuristic["fields"]["amount"], "300")
        heuristic_todo = parse_capture("todo call mom tomorrow", now=now, base_date=base)
        self.assertEqual(heuristic_todo["destination"], "todo")
        self.assertEqual(heuristic_todo["fields"]["due_date"], "2026-12-27")
        heuristic_note = parse_capture("just a thought", now=now, base_date=base)
        self.assertEqual(heuristic_note["destination"], "note")
        for text in ("", "   ", "expense: no amount here"):
            with self.subTest(text=text):
                with self.assertRaises(CaptureError):
                    parse_capture(text, now=now, base_date=base)
        with self.assertRaises(CaptureError):
            parse_capture("event: Bad @ 2026-12-28 11:00-10:00", now=now, base_date=base)


class CaptureCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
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

    def run_cli(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            input=input_text,
            text=True,
            capture_output=True,
            timeout=30,
        )


class CaptureStoreAndRoutingTests(CaptureCase):
    def test_store_and_route_into_each_destination(self):
        app = self.open_app()
        store = app.captures
        todo = store.add("todo: send quote by 2030-01-05")
        self.assertEqual(todo["state"], "inbox")
        self.assertEqual(todo["suggested_destination"], "todo")
        routed = store.route(
            todo["id"], commitments=app.commitments, now=datetime(2026, 12, 26, 9, tzinfo=timezone.utc)
        )
        self.assertEqual((routed["capture"]["state"], routed["destination"]), ("triaged", "todo"))
        commitment = app.commitments.get(int(routed["target_ref"]))
        self.assertEqual(commitment["task"], "send quote")
        self.assertEqual(commitment["due_date"], "2030-01-05")
        self.assertEqual(commitment["source"], "capture")
        reminder = store.add("remind: stretch @ 2030-01-01T09:00:00+00:00")
        routed = store.route(reminder["id"], jobs=app.jobs)
        job = app.jobs.get(routed["target_ref"])
        self.assertEqual((job["kind"], job["payload"]["message"]), ("reminder", "stretch"))
        self.assertEqual(job["due_at"], "2030-01-01T09:00:00+00:00")
        note = store.add("note: great idea")
        routed = store.route(note["id"], memory=app.memory)
        saved = app.memory.get(int(routed["target_ref"]))
        self.assertEqual(saved["content"], "great idea")
        self.assertEqual(saved["source"], "capture")
        event = store.add("event: Team meeting @ 2030-01-02 10:00-11:00 UTC")
        routed = store.route(event["id"], calendar=app.calendar)
        saved_event = app.calendar.get_event(routed["target_ref"], timezone="UTC")
        self.assertEqual(saved_event["summary"], "Team meeting")
        self.assertEqual(saved_event["start"], "2030-01-02T10:00:00+00:00")
        self.assertEqual(saved_event["end"], "2030-01-02T11:00:00+00:00")
        expense = store.add("expense: 450 NPR lunch on 2026-12-25")
        routed = store.route(expense["id"])
        expense_row = app.captures.get_expense(int(routed["target_ref"]))
        self.assertEqual((expense_row["amount"], expense_row["currency"], expense_row["note"], expense_row["spent_on"]),
                         ("450", "NPR", "lunch", "2026-12-25"))
        self.assertEqual(len(app.captures.expenses()), 1)
        self.assertEqual(store.list(state="inbox"), [])
        self.assertEqual(len(store.list(state="triaged")), 5)
        with self.assertRaises(CaptureError):
            store.route(todo["id"], commitments=app.commitments)
        with self.assertRaises(CaptureError):
            store.get(999)
        # Manual route overrides and missing-field errors leave the capture in the inbox.
        loose = store.add("note: random thought")
        with self.assertRaises(CaptureError):
            store.route(loose["id"], "reminder", jobs=app.jobs)
        self.assertEqual(store.get(loose["id"])["state"], "inbox")
        routed = store.route(
            loose["id"], "reminder", {"text": "call bank", "at": "2030-01-03T10:00:00+00:00"}, jobs=app.jobs
        )
        self.assertEqual(routed["capture"]["fields"]["text"], "call bank")
        another = store.add("note: another thought")
        with self.assertRaises(CaptureError):
            store.route(another["id"], "event", calendar=app.calendar)
        self.assertEqual(store.get(another["id"])["state"], "inbox")
        dropped = store.drop(another["id"])
        self.assertEqual(dropped["state"], "dropped")
        with self.assertRaises(CaptureError):
            store.drop(todo["id"])
        with self.assertRaises(CaptureError):
            store.route(another["id"], "note", memory=app.memory)
        secret = store.add("note: SECRET-CAPTURE-TEXT")
        self.assertTrue(store.delete(secret["id"]))
        self.assertFalse(store.delete(secret["id"]))
        self.assertNotIn(b"SECRET-CAPTURE-TEXT", app.paths.db_path.read_bytes())
        for kwargs in ({"text": ""}, {"text": "x", "source": "bad\nsource"}):
            with self.assertRaises(CaptureError):
                store.add(**kwargs)


class CaptureCliAndHotkeyTests(CaptureCase):
    def test_cli_quick_capture_inbox_accept_route_expenses_and_errors(self):
        # `sakura capture TEXT` is convenience for `capture add TEXT`.
        res = self.run_cli("capture", "todo: call Priya by 2030-01-05", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        todo = json.loads(res.stdout)
        self.assertEqual((todo["state"], todo["suggested_destination"]), ("inbox", "todo"))
        res = self.run_cli(
            "capture", "add", "remind: stretch @ 2030-01-01T09:00:00+00:00", "--json"
        )
        reminder = json.loads(res.stdout)
        res = self.run_cli("capture", "add", "expense: 450 NPR lunch on 2026-12-25", "--json")
        expense = json.loads(res.stdout)
        res = self.run_cli("capture", "add", "event: Team meeting @ 2030-01-02 10:00-11:00 UTC", "--json")
        event = json.loads(res.stdout)
        res = self.run_cli("capture", "inbox", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 4)
        res = self.run_cli("capture", "inbox")
        self.assertIn("todo", res.stdout)
        res = self.run_cli("capture", "show", str(todo["id"]), "--json")
        self.assertEqual(json.loads(res.stdout)["suggested_fields"]["due_date"], "2030-01-05")
        res = self.run_cli("capture", "accept", str(todo["id"]), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        accepted = json.loads(res.stdout)
        self.assertEqual((accepted["destination"], accepted["capture"]["state"]), ("todo", "triaged"))
        res = self.run_cli("capture", "route", str(reminder["id"]), "reminder", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["result"]["kind"], "reminder")
        res = self.run_cli("capture", "accept", str(expense["id"]), "--json")
        self.assertEqual(json.loads(res.stdout)["destination"], "expense")
        res = self.run_cli("capture", "expenses", "--json")
        saved_expenses = json.loads(res.stdout)
        self.assertEqual((saved_expenses[0]["amount"], saved_expenses[0]["currency"]), ("450", "NPR"))
        res = self.run_cli("capture", "accept", str(event["id"]), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["destination"], "event")
        res = self.run_cli("calendar", "list", "--json")
        self.assertEqual(json.loads(res.stdout)[0]["summary"], "Team meeting")
        res = self.run_cli("capture", "list", "--state", "triaged", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 4)
        res = self.run_cli("capture", "add", "note: throw away me", "--json")
        drop = json.loads(res.stdout)
        res = self.run_cli("capture", "drop", str(drop["id"]), "--json")
        self.assertEqual(json.loads(res.stdout)["state"], "dropped")
        res = self.run_cli("capture", "delete", str(drop["id"]), "--json")
        self.assertTrue(json.loads(res.stdout)["deleted"])
        # Errors.
        for bad in (
            ("capture", "add", "expense: no amount"),
            ("capture", "show", "999"),
            ("capture", "accept", "999"),
            ("capture", "route", str(todo["id"]), "todo"),
            ("capture", "delete", "999"),
        ):
            res = self.run_cli(*bad)
            self.assertEqual(res.returncode, 1, (bad, res.stdout, res.stderr))

    def test_hotkey_capture_kdialog_fake_run_and_instructions(self):
        app = self.open_app()
        calls = []

        def fake_run(argv):
            calls.append(argv)
            if "--inputbox" in argv:
                return subprocess.CompletedProcess(argv, 0, "todo: captured from hotkey\n", "")
            return subprocess.CompletedProcess(argv, 0, "", "")

        code = hotkey.run_kdialog_capture(app, fake_run)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertIn("--inputbox", calls[0])
        self.assertIn("--msgbox", calls[1])
        inbox = app.captures.list(state="inbox")
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0]["source"], "hotkey")
        self.assertEqual(inbox[0]["text"], "todo: captured from hotkey")
        self.assertEqual(inbox[0]["suggested_destination"], "todo")

        def cancel(argv):
            return subprocess.CompletedProcess(argv, 1, "", "")

        self.assertEqual(hotkey.run_kdialog_capture(app, cancel), 0)
        self.assertEqual(len(app.captures.list(state="inbox")), 1)
        self.assertTrue(any("hotkey --capture" in line for line in hotkey.instructions()))
        self.assertTrue(any("sakura hotkey --capture" in line for line in hotkey.capture_instructions()))
        res = self.run_cli("hotkey", "--capture", "--instructions")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("quick capture", res.stdout)

    def test_instant_inbox_and_verified_capability(self):
        app = self.open_app()
        item = app.captures.add("todo: call Priya by 2030-01-05")
        answer = answer_now(app, "what is in my capture inbox")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "captures.inbox")
        self.assertIn("call Priya", answer.answer)
        self.assertIn("due 2030-01-05", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        result = app.executor.execute("captures.inbox", {}, actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["items"][0]["id"], item["id"])
        preview = app.executor.execute("captures.inbox", {"limit": 5}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        self.assertTrue(app.registry.get("captures.inbox").model_local_only)
        app.captures.route(item["id"], commitments=app.commitments)
        empty = answer_now(app, "what is in my capture inbox")
        self.assertIsNotNone(empty)
        self.assertIn("capture inbox is empty", empty.answer)


class CaptureDataBundleTests(CaptureCase):
    def test_bundle_v7_roundtrip_delete_restore_and_v6_legacy(self):
        app = self.open_app()
        app.captures.add("note: bundle capture")
        expense_capture = app.captures.add("expense: 120 NPR taxi on 2026-12-25")
        app.captures.route(expense_capture["id"])
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v12")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual((len(bundle["captures"]), len(bundle["expenses"])), (2, 1))
        path = self.tmp / "bundle.json"
        app.data.export_to(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual((report["summary"]["captures"], report["summary"]["expenses"]), (2, 1))
        self.assertTrue(app.data.verify_live()["ok"])
        deleted = app.data.delete("expenses", apply=True)
        self.assertEqual((deleted["applied"], deleted["expenses"]), (True, 1))
        deleted = app.data.delete("captures", apply=True)
        self.assertEqual((deleted["applied"], deleted["captures"]), (True, 2))
        self.assertEqual((app.captures.list(state="all"), app.captures.expenses()), ([], []))
        restored = app.data.restore_from(path, apply=True)
        self.assertEqual((restored["added"]["captures"], restored["added"]["expenses"]), (2, 1))
        self.assertEqual(len(app.captures.list(state="all")), 2)
        self.assertEqual(app.captures.expenses()[0]["amount"], "120")
        again = app.data.restore_from(path, apply=True)
        self.assertEqual((again["captures"]["to_add"], again["expenses"]["to_add"]), (0, 0))
        app.captures.add("note: extra")
        with self.assertRaises(DataError):
            app.data.restore_from(path, apply=True, replace=True)
        replaced = app.data.restore_from(path, apply=True, replace=True, confirm_replace=True)
        self.assertEqual((replaced["added"]["captures"], replaced["added"]["expenses"]), (2, 1))
        self.assertEqual(len(app.captures.list(state="all")), 2)
        bad = app.data.export_data()
        bad["expenses"][0]["amount"] = "0"
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        legacy = {
            "schema_version": "sakura.data-export/v6",
            "exported_at": "2026-12-26T10:00:00+00:00",
            "memories": [],
            "conversations": [],
            "contacts": [],
            "drafts": [],
            "waiting": [],
            "commitments": [],
            "renewals": [],
            "mail": [],
        }
        legacy["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(legacy)}
        legacy_path = self.tmp / "v6.json"
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        legacy_path.chmod(0o600)
        self.assertTrue(app.data.verify_file(legacy_path)["ok"])
        result = app.data.restore_from(legacy_path, apply=True, replace=True, confirm_replace=True)
        self.assertTrue(result["applied"])
        self.assertEqual((result["added"]["captures"], result["added"]["expenses"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
