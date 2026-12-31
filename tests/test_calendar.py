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

from sakura.calendar import CalendarError, CalendarStore, _fold, _unfold
from sakura.instant import answer_now
from sakura.undo import UndoError, validate_actions

REPO = Path(__file__).resolve().parents[1]


class CalendarCase(unittest.TestCase):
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


class CalendarStoreTests(CalendarCase):
    def test_ics_roundtrip_edit_delete_timezones_and_validation(self):
        path = self.tmp / "calendar.ics"
        cal = CalendarStore(path, timezone_name="UTC")
        event = cal.add_event(
            "Dinner, with team; planning",
            "2026-12-28T10:00",
            "2026-12-28T11:30",
            description="Line one\nLine two",
            location="Room 1",
            timezone_name="Asia/Kathmandu",
            now=datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc),
        )
        # 10:00 in Asia/Kathmandu (UTC+05:45) is 04:15 UTC.
        self.assertEqual(event["start"], "2026-12-28T04:15:00+00:00")
        self.assertTrue(event["start_local"].startswith("2026-12-28T10:00:00"))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        raw = path.read_bytes().decode("utf-8")
        self.assertIn("BEGIN:VCALENDAR", raw)
        self.assertIn("DTSTART:20261228T041500Z", raw)
        self.assertIn("DTEND:20261228T054500Z", raw)
        self.assertNotIn("ATTENDEE", raw)
        self.assertNotIn("ORGANIZER", raw)
        self.assertTrue(raw.endswith("\r\n"))
        # Reload from disk; escaping and folding survive.
        reloaded = CalendarStore(path, timezone_name="UTC")
        events = reloaded.read_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["summary"], "Dinner, with team; planning")
        self.assertEqual(events[0]["description"], "Line one\nLine two")
        self.assertEqual(events[0]["location"], "Room 1")
        long_summary = ("Conference planning " * 8).strip()
        long_text = "Long " + "word " * 80
        long_event = reloaded.add_event(
            long_summary, "2026-12-29T10:00Z", "2026-12-29T11:00Z", description=long_text,
            timezone_name="UTC",
        )
        self.assertNotEqual(long_event["uid"], event["uid"])
        self.assertTrue(all(len(line.encode()) <= 75 for line in path.read_bytes().decode("utf-8").split("\r\n")))
        self.assertEqual(reloaded.get_event(long_event["uid"])["summary"], long_summary)
        blocks = _unfold(path.read_bytes().decode("utf-8"))
        self.assertTrue(any(line.startswith("SUMMARY:Conference") for line in blocks))
        self.assertEqual(_fold("SUMMARY:" + "x" * 100)[0], "SUMMARY:" + "x" * 67)
        # Aware offsets and naive local times agree.
        same = reloaded.add_event(
            "Aware", "2026-12-30T15:45:00+05:45", "2026-12-30T16:45:00+05:45", timezone_name="UTC"
        )
        self.assertEqual(same["start"], "2026-12-30T10:00:00+00:00")
        # List filters by local dates/timezone.
        listed = reloaded.list_events(from_date="2026-12-28", to_date="2026-12-28", timezone="Asia/Kathmandu")
        self.assertEqual([item["uid"] for item in listed], [event["uid"]])
        self.assertTrue(listed[0]["start_local"].startswith("2026-12-28T10:00:00"))
        # Edit and delete via UID or unique prefix.
        edited = reloaded.edit_event(
            event["uid"][:8], summary="Updated dinner", description="",
            location="Room 2", start="2026-12-28T10:30", end="2026-12-28T12:00",
            timezone_name="Asia/Kathmandu",
        )
        self.assertEqual(edited["summary"], "Updated dinner")
        self.assertEqual(edited["description"], "")
        self.assertEqual(edited["location"], "Room 2")
        self.assertEqual(edited["start"], "2026-12-28T04:45:00+00:00")
        removed = reloaded.delete_event(long_event["uid"])
        self.assertEqual(removed["deleted"], long_event["uid"])
        with self.assertRaises(CalendarError):
            reloaded.get_event(long_event["uid"])
        with self.assertRaises(CalendarError):
            reloaded.edit_event(event["uid"], start="2026-12-28T12:00", end="2026-12-28T11:00", timezone_name="UTC")
        with self.assertRaises(CalendarError):
            reloaded.add_event("", "2026-12-28T10:00", "2026-12-28T11:00", timezone_name="UTC")
        with self.assertRaises(CalendarError):
            reloaded.add_event("x", "2026-12-28T10:00", "2026-12-28T10:00", timezone_name="UTC")
        with self.assertRaises(CalendarError):
            reloaded.add_event("x", "2026-12-28T10:00", "2026-12-28T11:00", timezone_name="Mars/Olympus")
        with self.assertRaises(CalendarError):
            reloaded.add_event("x", "not-a-date", "2026-12-28T11:00", timezone_name="UTC")
        # Malformed ICS is refused clearly.
        bad = self.tmp / "bad.ics"
        bad.write_text("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:x\r\nSUMMARY:No start\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        with self.assertRaises(CalendarError):
            CalendarStore(bad, timezone_name="UTC").read_events()
        duplicate = self.tmp / "dupe.ics"
        duplicate.write_text(
            "BEGIN:VCALENDAR\r\n"
            "BEGIN:VEVENT\r\nUID:same\r\nDTSTART:20261228T100000Z\r\nDTEND:20261228T110000Z\r\nSUMMARY:A\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:same\r\nDTSTART:20261228T120000Z\r\nDTEND:20261228T130000Z\r\nSUMMARY:B\r\nEND:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        with self.assertRaises(CalendarError):
            CalendarStore(duplicate, timezone_name="UTC").read_events()

    def test_availability_respects_work_hours_events_buffers_weekends_and_now(self):
        path = self.tmp / "calendar.ics"
        cal = CalendarStore(path, timezone_name="UTC")
        cal.add_event("Standup", "2026-12-28T09:00", "2026-12-28T10:00", timezone_name="UTC")
        cal.add_event("Lunch", "2026-12-28T12:00", "2026-12-28T13:00", timezone_name="UTC")
        cal.add_event("Early", "2026-12-29T08:30", "2026-12-29T09:15", timezone_name="UTC")
        now = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)  # Monday before work
        result = cal.available(
            duration_minutes=90, period="this_week", timezone_name="UTC",
            work_start="09:00", work_end="17:00", buffer_minutes=15, max_results=10, now=now,
        )
        self.assertEqual(result["start_date"], "2026-12-28")
        self.assertEqual(result["end_date"], "2027-01-03")
        starts = [slot["start"] for slot in result["slots"]]
        # 09:00-10:00 with 15m buffer blocks until 10:15; 12:00-13:00 blocks 11:45-13:15.
        # Remaining >=90m Monday: 10:15-11:45 (exactly 90), 13:15-17:00.
        self.assertEqual(starts[0], "2026-12-28T10:15:00+00:00")
        self.assertEqual(result["slots"][0]["end"], "2026-12-28T11:45:00+00:00")
        self.assertEqual(starts[1], "2026-12-28T13:15:00+00:00")
        # Tuesday 08:30-09:15 with buffer blocks 09:00-09:30, first slot 09:30.
        self.assertEqual(starts[2], "2026-12-29T09:30:00+00:00")
        # Weekends are skipped by default and included with include_weekends.
        self.assertFalse(any(slot["date"] in ("2027-01-02", "2027-01-03") for slot in result["slots"]))
        weekend = cal.available(
            duration_minutes=60, from_date="2027-01-02", to_date="2027-01-03",
            timezone_name="UTC", include_weekends=True, now=now, max_results=2,
        )
        self.assertEqual([slot["date"] for slot in weekend["slots"]], ["2027-01-02", "2027-01-03"])
        none_weekend = cal.available(
            duration_minutes=60, from_date="2027-01-02", to_date="2027-01-03",
            timezone_name="UTC", now=now,
        )
        self.assertEqual(none_weekend["count"], 0)
        # On the current day, slots never start in the past; rounded up to 5 minutes.
        later = cal.available(
            duration_minutes=60, from_date="2026-12-28", to_date="2026-12-28",
            timezone_name="UTC", buffer_minutes=0, now=datetime(2026, 12, 28, 10, 21, tzinfo=timezone.utc),
        )
        # Standup ended 10:00; now is 10:21, so first slot is rounded up to 10:25.
        self.assertEqual(later["slots"][0]["start"], "2026-12-28T10:25:00+00:00")
        # A gap too short after the last event yields next day; no slots after work end.
        evening = cal.available(
            duration_minutes=60, from_date="2026-12-28", to_date="2026-12-28",
            timezone_name="UTC", now=datetime(2026, 12, 28, 16, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(evening["count"], 0)
        # Invalid windows and settings are clear errors.
        for kwargs in (
            {"duration_minutes": 1},
            {"buffer_minutes": -1},
            {"work_start": "17:00", "work_end": "09:00"},
            {"from_date": "2026-12-29", "to_date": "2026-12-28"},
            {"from_date": "2026-99-99"},
            {"period": "someday"},
            {"timezone_name": "Mars/Olympus"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(CalendarError):
                    cal.available(**kwargs)


class CalendarCapabilityAndUndoTests(CalendarCase):
    def test_instant_availability_and_capability_verification(self):
        app = self.open_app()
        now = datetime(2096, 12, 31, 8, 0, tzinfo=timezone.utc)
        app.calendar.add_event("Standup", "2096-12-31T09:00Z", "2096-12-31T10:00Z", timezone_name="UTC")
        # Free time in the past is never offered, so the day is far ahead. Use explicit dates through the capability so the result is deterministic.
        result = app.executor.execute(
            "calendar.available",
            {
                "duration_minutes": 90, "from_date": "2096-12-31", "to_date": "2096-12-31",
                "timezone": "UTC", "work_start": "09:00", "work_end": "17:00",
                "buffer_minutes": 15, "max_results": 3,
            },
            actor="model", source="model",
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["slots"][0]["start"], "2096-12-31T10:15:00+00:00")
        self.assertIn("calendar_sha256", result.output)
        preview = app.executor.execute("calendar.available", {"duration_minutes": 60}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        answer = answer_now(app, "find me 90 minutes next week")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "calendar.available")
        self.assertIn("Free 90-minute slots", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        self.assertTrue(app.registry.get("calendar.available").model_local_only)

    def test_add_edit_delete_model_approval_binding_and_undo(self):
        app = self.open_app()
        # Preview changes nothing.
        preview = app.executor.execute(
            "calendar.add_event",
            {"summary": "Planning", "start": "2026-12-28T09:00", "end": "2026-12-28T10:00", "timezone": "UTC"},
            actor="user", source="cli", dry_run=True,
        )
        self.assertEqual(preview.status, "preview")
        self.assertIn("invitations", preview.preview)
        self.assertIn("no ATTENDEE", preview.preview["invitations"])
        self.assertFalse(app.calendar.path.exists())
        # Model-origin writes need exact approval and change nothing until approved.
        pending = app.executor.execute(
            "calendar.add_event",
            {"summary": "Planning", "start": "2026-12-28T09:00", "end": "2026-12-28T10:00", "timezone": "UTC"},
            actor="model", source="model",
        )
        self.assertEqual(pending.status, "approval_required")
        self.assertFalse(app.calendar.path.exists())
        app.approvals.approve(pending.approval_id, pending.args_digest)
        added = app.executor.execute(
            "calendar.add_event",
            {"summary": "Planning", "start": "2026-12-28T09:00", "end": "2026-12-28T10:00", "timezone": "UTC"},
            actor="model", source="model", approval_id=pending.approval_id,
        )
        self.assertEqual(added.status, "succeeded", added.error)
        self.assertTrue(added.verification["passed"])
        uid = added.output["event"]["uid"]
        self.assertTrue(app.calendar.path.is_file())
        self.assertNotIn("ATTENDEE", app.calendar.path.read_text())
        self.assertNotIn("ORGANIZER", app.calendar.path.read_text())
        # Undo the add: the previously absent calendar file is removed.
        undone = app.executor.execute("undo.last", {}, actor="user", source="cli")
        self.assertEqual(undone.status, "succeeded", undone.error)
        self.assertTrue(undone.verification["passed"])
        self.assertFalse(app.calendar.path.exists())
        # Add directly as owner, then edit with an approval bound to the file state.
        direct = app.executor.execute(
            "calendar.add_event",
            {"summary": "Dentist", "start": "2026-12-29T10:00", "end": "2026-12-29T11:00", "timezone": "UTC"},
            actor="user", source="cli",
        )
        self.assertEqual(direct.status, "succeeded", direct.error)
        uid = direct.output["event"]["uid"]
        before_edit = app.calendar.path.read_text()
        pending_edit = app.executor.execute(
            "calendar.edit_event",
            {"uid": uid, "summary": "Dentist (moved)", "start": "2026-12-29T11:00", "end": "2026-12-29T12:00"},
            actor="model", source="model",
        )
        self.assertEqual(pending_edit.status, "approval_required")
        # Another change to the calendar invalidates the pending approval binding.
        app.calendar.add_event("Other", "2026-12-30T09:00Z", "2026-12-30T10:00Z", timezone_name="UTC")
        app.approvals.approve(pending_edit.approval_id, pending_edit.args_digest)
        stale = app.executor.execute(
            "calendar.edit_event",
            {"uid": uid, "summary": "Dentist (moved)", "start": "2026-12-29T11:00", "end": "2026-12-29T12:00"},
            actor="model", source="model", approval_id=pending_edit.approval_id,
        )
        self.assertEqual(stale.status, "approval_invalid")
        edited = app.executor.execute(
            "calendar.edit_event",
            {"uid": uid, "summary": "Dentist (moved)", "start": "2026-12-29T11:00", "end": "2026-12-29T12:00", "timezone": "UTC"},
            actor="user", source="cli",
        )
        self.assertEqual(edited.status, "succeeded", edited.error)
        self.assertEqual(edited.output["event"]["summary"], "Dentist (moved)")
        # Undo the edit restores the previous event and leaves the other event.
        undo_edit = app.executor.execute("undo.last", {}, actor="user", source="cli")
        self.assertEqual(undo_edit.status, "succeeded", undo_edit.error)
        self.assertTrue(undo_edit.verification["passed"])
        self.assertEqual(app.calendar.get_event(uid, timezone="UTC")["summary"], "Dentist")
        self.assertEqual(len(app.calendar.read_events()), 2)
        # Delete and undo restores the event.
        deleted = app.executor.execute("calendar.delete_event", {"uid": uid}, actor="user", source="cli")
        self.assertEqual(deleted.status, "succeeded", deleted.error)
        with self.assertRaises(CalendarError):
            app.calendar.get_event(uid)
        undo_delete = app.executor.execute("undo.last", {}, actor="user", source="cli")
        self.assertEqual(undo_delete.status, "succeeded", undo_delete.error)
        self.assertEqual(app.calendar.get_event(uid, timezone="UTC")["summary"], "Dentist")
        # File-restore undo actions refuse sensitive paths and non-text content.
        with self.assertRaises(UndoError):
            validate_actions([{"kind": "file_restore", "path": str(self.home / ".ssh" / "id_rsa"), "content": "x"}])
        with self.assertRaises(UndoError):
            validate_actions([{"kind": "file_restore", "path": str(self.tmp / "x"), "content": 123}])
        with self.assertRaises(UndoError):
            validate_actions([{"kind": "file_restore", "path": "relative", "content": "x"}])


class CalendarCliTests(CalendarCase):
    def test_cli_list_free_add_edit_delete_and_undo(self):
        # Pick a future weekday inside the next 14 days so "today" clamping never affects the test.
        future = date.today() + timedelta(days=7)
        while future.weekday() != 0:
            future += timedelta(days=1)
        day = future.isoformat()
        next_day = (future + timedelta(days=1)).isoformat()
        # Dry-run preview writes nothing.
        res = self.run_cli(
            "calendar", "add", "Standup", "--start", f"{day}T09:00", "--end", f"{day}T10:00",
            "--tz", "UTC", "--dry-run", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        preview = json.loads(res.stdout)
        self.assertEqual(preview["status"], "preview")
        self.assertFalse((self.sakura_home / "calendar.ics").exists())
        # Add event.
        res = self.run_cli(
            "calendar", "add", "Standup", "--start", f"{day}T09:00", "--end", f"{day}T10:00",
            "--location", "Room 1", "--description", "Daily sync", "--tz", "UTC", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        added = json.loads(res.stdout)
        self.assertEqual(added["status"], "succeeded")
        self.assertTrue(added["verification"]["passed"])
        event = added["output"]["event"]
        uid = event["uid"]
        self.assertTrue((self.sakura_home / "calendar.ics").is_file())
        self.assertEqual(stat.S_IMODE((self.sakura_home / "calendar.ics").stat().st_mode), 0o600)
        # List and show.
        res = self.run_cli("calendar", "list", "--tz", "UTC", "--json")
        self.assertEqual([item["uid"] for item in json.loads(res.stdout)], [uid])
        res = self.run_cli("calendar", "show", uid[:8], "--tz", "UTC")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Standup", res.stdout)
        # Free slots respect the event and buffer.
        res = self.run_cli(
            "calendar", "free", "--duration", "60", "--from", day, "--to", day,
            "--tz", "UTC", "--work-start", "09:00", "--work-end", "17:00",
            "--buffer", "15", "--limit", "5", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        free = json.loads(res.stdout)
        self.assertEqual(free["status"], "succeeded")
        self.assertTrue(free["verification"]["passed"])
        self.assertEqual(free["output"]["slots"][0]["start"], f"{day}T10:15:00+00:00")
        # Edit, undo, delete, undo.
        res = self.run_cli(
            "calendar", "edit", uid, "--summary", "Standup moved", "--start", f"{day}T10:00",
            "--end", f"{day}T11:00", "--tz", "UTC", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        edited = json.loads(res.stdout)
        self.assertEqual(edited["output"]["event"]["summary"], "Standup moved")
        res = self.run_cli("undo", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["ok"])
        res = self.run_cli("calendar", "show", uid, "--tz", "UTC", "--json")
        self.assertEqual(json.loads(res.stdout)["summary"], "Standup")
        res = self.run_cli("calendar", "delete", uid, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("calendar", "list", "--json")
        self.assertEqual(json.loads(res.stdout), [])
        res = self.run_cli("undo", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("calendar", "list", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 1)
        # Errors.
        res = self.run_cli("calendar", "add", "Bad", "--start", "nope", "--end", f"{day}T10:00", "--json")
        self.assertEqual(res.returncode, 1)
        res = self.run_cli("calendar", "show", "does-not-exist")
        self.assertEqual(res.returncode, 1)


class SaidTests(unittest.TestCase):
    def test_times_can_be_read(self):
        from sakura.calendar import _when

        start = datetime(2027, 1, 1, 10)
        self.assertEqual(_when(start), "Friday 1 January 2027, 10:00")
        self.assertEqual(_when(start, datetime(2027, 1, 1, 11)), "Friday 1 January 2027, 10:00 to 11:00")
        self.assertEqual(_when(start, datetime(2027, 1, 2, 1, 30)), "Friday 1 January 2027, 10:00 to Saturday 2 January 2027, 01:30")


if __name__ == "__main__":
    unittest.main()
