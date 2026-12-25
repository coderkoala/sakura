import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.brief import BriefError, brief_lines, build_daily_brief
from sakura.gateway import Gateway
from sakura.instant import answer_now

REPO = Path(__file__).resolve().parents[1]


class BriefCase(unittest.TestCase):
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

    def add_pending_approval(self, app, approval_id="apr_brief"):
        app.db.conn.execute(
            """INSERT INTO approvals(
                   id, capability_id, args_json, args_digest, actor, source, preview_json,
                   status, created_at, expires_at, decided_at, used_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                approval_id, "calendar.add_event", "{}", "digest_" + approval_id,
                "model", "test", json.dumps({"effect": "add event", "mutates": True}),
                "pending", "2026-12-26T14:00:00+00:00", "2026-12-27T15:00:00+00:00",
                None, None,
            ),
        )
        app.db.conn.commit()

    def seed_full(self, app):
        app.calendar.add_event(
            "Team sync", "2026-12-26T09:00:00Z", "2026-12-26T10:00:00Z",
            location="Room 1", timezone_name="UTC",
        )
        app.calendar.add_event(
            "Dentist", "2026-12-27T14:00:00Z", "2026-12-27T15:00:00Z",
            timezone_name="UTC",
        )
        app.calendar.add_event(
            "Next week", "2026-12-29T10:00:00Z", "2026-12-29T11:00:00Z",
            timezone_name="UTC",
        )
        app.commitments.add("Send invoice", due_date="2026-12-24", direction="sent", source="test")
        app.commitments.add("Call bank", due_date="2026-12-26", direction="sent", source="test")
        app.commitments.add("Prepare slides", due_date="2026-12-27", direction="sent", source="test")
        app.commitments.add("Far task", due_date="2027-01-05", direction="sent", source="test")
        app.commitments.add("No deadline task")
        app.goals.add("File taxes", area="finance", horizon="month", target_date="2026-12-20", progress=50)
        app.goals.add("Wrap gifts", area="personal", horizon="week", target_date="2026-12-26", progress=20)
        app.goals.add("Plan trip", area="personal", horizon="month", target_date="2026-12-27", progress=0)
        app.goals.add("Learn piano", area="learning", horizon="year", target_date="2027-02-01", progress=10)
        done = app.goals.add("Done goal", target_date="2026-12-20", progress=100)
        app.goals.done(done["id"])
        paused = app.goals.add("Paused goal", target_date="2026-12-20")
        app.goals.pause(paused["id"])
        app.waiting.add("Priya", "Quote?", sent_at="2026-12-22", expected_by="2026-12-24")
        app.waiting.add("Bob", "Docs?", sent_at="2026-12-26", expected_by="2027-01-05")
        answered = app.waiting.add("Old", "Old question?", sent_at="2026-12-01", expected_by="2026-12-02")
        app.waiting.answer(answered["id"], when=date(2026, 12, 3))
        app.renewals.add("Passport", kind="passport", expires_on="2026-12-30", lead_days=30)
        app.renewals.add("Insurance", kind="insurance", expires_on="2026-12-20", lead_days=30)
        app.renewals.add("Domain", kind="domain", expires_on="2027-06-01", lead_days=7)
        app.mail.add(
            from_email="priya@example.com", from_name="Priya", to=["me@example.com"],
            subject="Could you confirm the quote?", body="Could you confirm the quote by Friday?",
            received_at="2026-12-26T08:00:00Z", message_id="<needs@example.com>", unread=True,
        )
        app.mail.add(
            from_email="bob@example.com", from_name="Bob", to=["me@example.com"],
            subject="Re: docs", body="I'll get back to you soon.",
            received_at="2026-12-25T08:00:00Z", message_id="<wait@example.com>", unread=True,
        )
        app.mail.add(
            from_email="receipts@shop.com", from_name="Shop", to=["me@example.com"],
            subject="Receipt", body="Payment received, thank you.",
            received_at="2026-12-24T08:00:00Z", message_id="<fyi@example.com>", unread=True,
        )
        app.mail.add(
            from_email="no-reply@news.example", to=["me@example.com"],
            subject="Special offer", body="Promotional newsletter",
            received_at="2026-12-24T09:00:00Z", message_id="<junk@example.com>", unread=True,
        )
        app.mail.add(
            from_email="read@example.com", to=["me@example.com"],
            subject="Read message", body="Already seen", received_at="2026-12-24T10:00:00Z",
            message_id="<read@example.com>", unread=False,
        )
        app.captures.add("todo: call the bank by 2026-12-31", source="cli")
        app.captures.add("note: remember the milk", source="cli")
        app.captures.add("event: Team lunch @ 2026-12-27 12:00-13:00 UTC", source="cli")
        watch_dir = self.tmp / "watched"
        watch_dir.mkdir()
        (watch_dir / "old.pdf").write_text("old", encoding="utf-8")
        app.watchers.add("Docs", str(watch_dir), patterns=["*.pdf"])
        app.watchers.scan(now="2026-12-25T10:00:00Z")
        (watch_dir / "new.pdf").write_text("new file", encoding="utf-8")
        app.watchers.scan(now="2026-12-26T10:00:00Z")
        app.wellbeing.add(
            date="2026-12-24", mood=3, energy=2, sleep_hours=6.5, stress=4,
            note="private note text",
        )
        app.wellbeing.add(date="2026-12-25", mood=4, energy=3, sleep_hours=7.0, stress=3)
        app.wellbeing.add(
            date="2026-12-26", mood=5, energy=4, sleep_hours=7.5, stress=2,
            note="PRIVATE-BRIEF-NOTE",
        )
        app.jobs.submit_reminder("Overdue stretch", due_at="2026-12-24T09:00:00Z")
        app.jobs.submit_reminder("Standup", due_at="2026-12-26T09:00:00Z")
        app.jobs.submit_reminder("Call plumber", due_at="2026-12-27T09:00:00Z")
        app.jobs.submit_reminder("Far reminder", due_at="2027-02-01T09:00:00Z")
        cancelled = app.jobs.submit_reminder("Cancelled", due_at="2026-12-26T10:00:00Z")
        app.jobs.cancel(cancelled["id"])
        self.add_pending_approval(app)


class DailyBriefTests(BriefCase):
    def test_daily_brief_aggregates_all_stores_focus_and_lines(self):
        app = self.open_app()
        self.seed_full(app)
        today = date(2026, 12, 26)
        output = build_daily_brief(app, today, days=3)
        self.assertEqual(
            (output["as_of"], output["window"]),
            ("2026-12-26", {"from": "2026-12-26", "to": "2026-12-28", "days": 3}),
        )
        self.assertEqual((output["approvals"]["pending"], output["approvals"]["items"][0]["capability_id"]),
                         (1, "calendar.add_event"))
        self.assertEqual((output["calendar"]["count"], output["calendar"]["today_count"]), (2, 1))
        self.assertEqual([e["summary"] for e in output["calendar"]["events"]], ["Team sync", "Dentist"])
        self.assertTrue(output["calendar"]["events"][0]["is_today"])
        self.assertFalse(output["calendar"]["events"][1]["is_today"])
        self.assertEqual(
            (output["reminders"]["active"], output["reminders"]["overdue_total"],
             output["reminders"]["today_total"], output["reminders"]["upcoming_total"]),
            (4, 1, 1, 1),
        )
        self.assertEqual([r["message"] for r in output["reminders"]["overdue"]], ["Overdue stretch"])
        self.assertEqual([r["message"] for r in output["reminders"]["today"]], ["Standup"])
        self.assertEqual([r["message"] for r in output["reminders"]["upcoming"]], ["Call plumber"])
        self.assertEqual(
            (output["commitments"]["open"], output["commitments"]["overdue_total"],
             output["commitments"]["due_today_total"], output["commitments"]["upcoming_total"]),
            (5, 1, 1, 1),
        )
        self.assertEqual([c["task"] for c in output["commitments"]["overdue"]], ["Send invoice"])
        self.assertEqual([c["task"] for c in output["commitments"]["due_today"]], ["Call bank"])
        self.assertEqual([c["task"] for c in output["commitments"]["upcoming"]], ["Prepare slides"])
        self.assertEqual(
            (output["goals"]["active"], output["goals"]["overdue_total"],
             output["goals"]["due_today_total"], output["goals"]["due_next_total"]),
            (4, 1, 1, 1),
        )
        self.assertEqual([g["title"] for g in output["goals"]["overdue"]], ["File taxes"])
        self.assertEqual([g["title"] for g in output["goals"]["due_today"]], ["Wrap gifts"])
        self.assertEqual([g["title"] for g in output["goals"]["due_next"]], ["Plan trip"])
        self.assertEqual(
            (output["waiting"]["open"], output["waiting"]["overdue_total"]),
            (2, 1),
        )
        self.assertEqual(output["waiting"]["overdue"][0]["person"], "Priya")
        self.assertEqual(output["renewals"]["count"], 2)
        self.assertEqual([r["item"] for r in output["renewals"]["items"]], ["Insurance", "Passport"])
        self.assertEqual(output["mail"]["unread_total"], 4)
        self.assertEqual(
            output["mail"]["counts"],
            {"needs-you": 1, "waiting": 1, "fyi": 1, "junk": 1},
        )
        self.assertEqual(output["mail"]["needs_you_total"], 1)
        self.assertEqual(output["mail"]["needs_you"][0]["subject"], "Could you confirm the quote?")
        self.assertEqual(output["captures"]["inbox"], 3)
        self.assertEqual(
            [c["suggested_destination"] for c in output["captures"]["items"]],
            ["event", "note", "todo"],
        )
        self.assertEqual((output["watchers"]["folders"], output["watchers"]["pending"]), (1, 1))
        self.assertEqual(output["watchers"]["items"][0]["rel_path"], "new.pdf")
        self.assertEqual(output["watchers"]["items"][0]["kind"], "new")
        self.assertTrue(output["wellbeing"]["checked_in_today"])
        self.assertEqual(output["wellbeing"]["streak"], 3)
        self.assertEqual(output["wellbeing"]["week_count"], 3)
        self.assertEqual(output["wellbeing"]["week_averages"]["mood"], 4.0)
        self.assertEqual(output["wellbeing"]["latest"]["date"], "2026-12-26")
        self.assertNotIn("note", output["wellbeing"]["latest"])
        self.assertNotIn("PRIVATE-BRIEF-NOTE", json.dumps(output))
        self.assertNotIn("private note text", json.dumps(output))

        self.assertEqual(output["focus_total"], 17)
        self.assertEqual(len(output["focus"]), 12)
        self.assertEqual(output["focus"][0], "1 approval(s) waiting for your decision")
        self.assertEqual(output["focus"][1], "Goal overdue: #1 File taxes (6 day(s) overdue, 50%)")
        self.assertEqual(output["focus"][2], "Commitment overdue: #1 Send invoice (due 2026-12-24)")
        self.assertIn("Waiting overdue: Priya — Quote? (expected 2026-12-24)", output["focus"])
        self.assertIn("Renewal expired: Insurance (2026-12-20)", output["focus"])
        self.assertIn("Renewal due: Passport (2026-12-30)", output["focus"])
        self.assertIn("Reminder overdue: Overdue stretch (due 2026-12-24)", output["focus"])
        self.assertTrue(any(line.startswith("Today ") and "Team sync" in line and "Room 1" in line for line in output["focus"]))
        self.assertIn("Goal due today: #2 Wrap gifts (20%)", output["focus"])
        self.assertIn("Goal due 2026-12-27: #3 Plan trip (0%)", output["focus"])
        self.assertIn("Commitment due today: #2 Call bank", output["focus"])
        self.assertIn("Commitment due 2026-12-27: #3 Prepare slides", output["focus"])

        lines = brief_lines(output)
        text = "\n".join(lines)
        self.assertEqual(lines[0], "Daily brief — Sat 26 Dec 2026 (window 2026-12-26..2026-12-28, 3 day(s))")
        self.assertIn("Focus:", text)
        self.assertIn("... and 5 more.", text)
        self.assertIn("Calendar: 2 event(s) in window (1 today)", text)
        self.assertTrue(any(
            line.startswith("- 2026-12-26 ") and "Team sync (where: Room 1)" in line
            for line in lines
        ))
        self.assertTrue(any(line.startswith("- 2026-12-27 ") and "Dentist" in line for line in lines))
        self.assertIn("Reminders: 4 active; 1 overdue, 1 today, 1 upcoming", text)
        self.assertIn("Commitments: 5 open; 1 overdue, 1 due today, 1 upcoming", text)
        self.assertIn("Goals: 4 active; 1 overdue, 1 due today, 1 due in window", text)
        self.assertIn("Waiting: 2 open; 1 overdue", text)
        self.assertIn("Renewals: 2 due/expired", text)
        self.assertIn("Mail: 4 unread (needs-you 1, waiting 1, fyi 1, junk 1)", text)
        self.assertIn("Captures: 3 in inbox", text)
        self.assertIn("Watchers: 1 pending across 1 folder(s)", text)
        self.assertIn("Wellbeing: checked in today; 7-day streak 3, 3/7 check-in(s)", text)
        self.assertIn("- Latest 2026-12-26: mood 5/5, energy 4/5, sleep 7.5h, stress 2/5", text)
        self.assertIn("- 7-day average: mood 4/5, energy 3/5, sleep 7h, stress 3/5", text)
        self.assertIn("Approvals: 1 pending", text)
        self.assertNotIn("PRIVATE-BRIEF-NOTE", text)

        # days=1 is today only; reading the brief changes nothing, including pending approvals.
        today_only = build_daily_brief(app, today, days=1)
        self.assertEqual(today_only["window"]["to"], "2026-12-26")
        self.assertEqual(today_only["commitments"]["upcoming_total"], 0)
        self.assertEqual(today_only["calendar"]["count"], 1)
        row = app.db.conn.execute("SELECT status FROM approvals WHERE id = 'apr_brief'").fetchone()
        self.assertEqual(row["status"], "pending")
        for days in (0, 15, True, "3"):
            with self.subTest(days=days):
                with self.assertRaises(BriefError):
                    build_daily_brief(app, today, days=days)

    def test_empty_brief_verified_capability_and_invalid_inputs(self):
        app = self.open_app()
        today = date(2026, 12, 26)
        output = build_daily_brief(app, today, days=3)
        self.assertEqual(output["focus"], [])
        self.assertEqual(output["focus_total"], 0)
        self.assertEqual(output["calendar"], {"count": 0, "today_count": 0, "events": []})
        self.assertEqual(output["commitments"]["open"], 0)
        self.assertEqual(output["goals"]["active"], 0)
        self.assertEqual(output["waiting"]["open"], 0)
        self.assertEqual(output["mail"]["unread_total"], 0)
        self.assertEqual(output["captures"]["inbox"], 0)
        self.assertEqual(output["watchers"]["pending"], 0)
        self.assertFalse(output["wellbeing"]["checked_in_today"])
        self.assertEqual(output["approvals"]["pending"], 0)
        text = "\n".join(brief_lines(output))
        self.assertIn("Focus:\n- nothing urgent found", text)
        self.assertIn("Calendar: 0 event(s) in window (0 today)\n- no events in window", text)
        self.assertIn("Reminders: 0 active; 0 overdue, 0 today, 0 upcoming\n- no active reminders", text)
        self.assertIn("Commitments: 0 open; 0 overdue, 0 due today, 0 upcoming\n- none open", text)
        self.assertIn("Goals: 0 active; 0 overdue, 0 due today, 0 due in window\n- no active goals", text)
        self.assertIn("Waiting: 0 open; 0 overdue\n- none waiting", text)
        self.assertIn("Renewals: 0 due/expired\n- none due", text)
        self.assertIn("Mail: 0 unread (needs-you 0, waiting 0, fyi 0, junk 0)\n- no unread mail", text)
        self.assertIn("Captures: 0 in inbox\n- none", text)
        self.assertIn("Watchers: 0 pending across 0 folder(s)\n- none", text)
        self.assertIn("Wellbeing: no check-in today; 7-day streak 0, 0/7 check-in(s)", text)
        self.assertIn("Approvals: 0 pending\n- none", text)

        cap = app.registry.get("brief.daily")
        self.assertTrue(cap.model_local_only)
        self.assertTrue(cap.on_shelf)
        self.assertEqual(cap.risk, frozenset({"read"}))
        preview = app.executor.execute("brief.daily", {}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        result = app.executor.execute(
            "brief.daily", {"on": "2026-12-26", "days": 3}, actor="user", source="cli"
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["as_of"], "2026-12-26")
        self.assertEqual(result.output["focus"], [])
        for args in (
            {"on": "2026-02-30"},
            {"days": 0},
            {"days": 15},
            {"days": True},
            {"on": "not-a-date"},
        ):
            with self.subTest(args=args):
                bad = app.executor.execute("brief.daily", args, actor="user", source="cli")
                self.assertNotEqual(bad.status, "succeeded")

        # A changed input between run and verify makes verification fail.
        app.commitments.add("New task", due_date="2026-12-26")
        verify = cap.verify_fn(
            app.executor.context(), {"on": "2026-12-26", "days": 3}, result.output
        )
        self.assertFalse(verify.passed)
        self.assertIn("changed", verify.message)

    def test_instant_cli_gateway_and_prompt_examples(self):
        app = self.open_app()
        app.calendar.add_event(
            "Team sync", "2026-12-26T09:00:00Z", "2026-12-26T10:00:00Z",
            location="Room 1", timezone_name="UTC",
        )
        app.commitments.add("Call bank", due_date="2026-12-26", direction="sent")
        app.captures.add("todo: buy milk by 2026-12-28")
        app.wellbeing.add(date="2026-12-26", mood=4, energy=3, sleep_hours=7.5, stress=2)
        today = date(2026, 12, 26)
        cap = app.registry.get("brief.daily")
        with mock.patch("sakura.brief.city_today", return_value=today):
            for question, args in cap.examples:
                with self.subTest(question=question):
                    answer = answer_now(app, question)
                    self.assertIsNotNone(answer)
                    self.assertEqual(answer.capability_id, "brief.daily")
                    self.assertEqual(answer.args.get("days", 3), 3)
                    self.assertIn("Daily brief — Sat 26 Dec 2026", answer.answer)
                    self.assertIn("Focus:", answer.answer)
                    self.assertIn("Team sync", answer.answer)
                    self.assertTrue(answer.result.verification["passed"])

        res = self.run_cli("brief", "--on", "2026-12-26", "--days", "1", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        result = json.loads(res.stdout)
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue(result["verification"]["passed"])
        self.assertEqual(result["output"]["as_of"], "2026-12-26")
        self.assertEqual(result["output"]["window"]["days"], 1)
        self.assertEqual(result["output"]["calendar"]["count"], 1)
        self.assertEqual(result["output"]["commitments"]["due_today_total"], 1)
        res = self.run_cli("brief", "--on", "2026-12-26", "--days", "3")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (brief.daily)", res.stdout)
        self.assertIn("Daily brief — Sat 26 Dec 2026 (window 2026-12-26..2026-12-28, 3 day(s))", res.stdout)
        self.assertIn("Focus:", res.stdout)
        self.assertIn("verification: passed", res.stdout)
        for args in (
            ("brief", "--on", "2026-02-30"),
            ("brief", "--days", "0"),
            ("brief", "--days", "15"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
                self.assertIn("error:", bad.stdout + bad.stderr)

        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        self.assertTrue(gateway.handle_line("brief"))
        text = "\n".join(said)
        self.assertIn("Daily brief —", text)
        self.assertIn("window ", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("brief today"))
        text = "\n".join(said)
        self.assertIn("Daily brief —", text)
        self.assertIn("1 day(s)", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("brief week"))
        text = "\n".join(said)
        self.assertIn("7 day(s)", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("brief 2"))
        text = "\n".join(said)
        self.assertIn("2 day(s)", text)
        said.clear()
        self.assertTrue(gateway.handle_line("brief nonsense"))
        self.assertIn("usage: brief", "\n".join(said))


if __name__ == "__main__":
    unittest.main()
