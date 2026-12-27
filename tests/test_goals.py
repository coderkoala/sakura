import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.gateway import Gateway
from sakura.goals import (
    GoalError,
    build_weekly_review,
    decorate_goal,
    format_goal,
    goal_summary,
    goals_lines,
    review_lines,
)
from sakura.instant import answer_now

REPO = Path(__file__).resolve().parents[1]


class GoalsCase(unittest.TestCase):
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


class GoalStoreTests(GoalsCase):
    def test_goal_crud_progress_history_validation_and_secure_delete(self):
        app = self.open_app()
        store = app.goals
        run = store.add(
            "Run 5k", area="Health", horizon="monthly", target_date="2027-01-05",
            progress=20, notes="3 runs a week", now="2026-12-20T09:00:00Z",
        )
        self.assertEqual(
            (run["title"], run["area"], run["horizon"], run["target_date"], run["progress"], run["status"]),
            ("Run 5k", "health", "month", "2027-01-05", 20, "active"),
        )
        self.assertEqual((run["updates"], run["done_at"]), ([], None))
        self.assertEqual((run["created_at"], run["updated_at"]), ("2026-12-20T09:00:00+00:00", "2026-12-20T09:00:00+00:00"))
        books = store.add("Read 2 books", area="study", horizon="quarter", now="2026-12-20T09:01:00Z")
        self.assertEqual((books["area"], books["horizon"], books["target_date"], books["progress"]), ("learning", "quarter", None, 0))
        tax = store.add("Pay tax", area="money", horizon="week", target_date="2026-12-24", now="2026-12-20T09:02:00Z")
        self.assertEqual(tax["area"], "finance")
        self.assertEqual([item["id"] for item in store.list(status="active", today=date(2026, 12, 26))],
                         [tax["id"], run["id"], books["id"]])
        self.assertEqual([item["id"] for item in store.list(status="active", area="health", today=date(2026, 12, 26))], [run["id"]])
        self.assertEqual([item["id"] for item in store.list(status="active", horizon="week", today=date(2026, 12, 26))], [tax["id"]])
        self.assertEqual([item["id"] for item in store.list(status="active", within_days=10, today=date(2026, 12, 26))], [tax["id"], run["id"]])

        # Edit metadata; history and progress stay untouched.
        update = store.update(run["id"], progress=45, note="3 runs done", now="2026-12-24T10:00:00Z")
        self.assertEqual((update["id"], update["progress"], update["note"]), (1, 45, "3 runs done"))
        update2 = store.update(run["id"], note="knee felt good", now="2026-12-25T10:00:00Z")
        self.assertEqual((update2["id"], update2["progress"]), (2, 45))
        update3 = store.update(run["id"], progress=60, now="2026-12-25T11:00:00Z")
        self.assertEqual((update3["id"], update3["progress"], update3["note"]), (3, 60, ""))
        updated = store.get(run["id"])
        self.assertEqual(updated["progress"], 60)
        self.assertEqual([item["progress"] for item in updated["updates"]], [45, 45, 60])
        self.assertEqual(updated["updated_at"], "2026-12-25T11:00:00+00:00")
        edited = store.edit(run["id"], title="Run 10k", notes="longer runs", target_date="2027-01-10")
        self.assertEqual((edited["title"], edited["notes"], edited["target_date"], edited["progress"]), ("Run 10k", "longer runs", "2027-01-10", 60))
        self.assertEqual(len(edited["updates"]), 3)
        cleared = store.edit(run["id"], target_date="")
        self.assertIsNone(cleared["target_date"])

        decorated = decorate_goal(store.get(tax["id"]), date(2026, 12, 26))
        self.assertEqual((decorated["target_state"], decorated["days_until_target"], decorated["overdue_days"], decorated["needs_attention"]),
                         ("overdue", -2, 2, True))
        soon = decorate_goal(store.get(run["id"]), date(2026, 12, 26))
        self.assertIsNone(soon["target_date"])
        self.assertEqual(soon["target_state"], "none")
        due_today = decorate_goal({"id": 1, "title": "T", "area": "personal", "horizon": "week", "target_date": "2026-12-26",
                                   "progress": 50, "notes": "", "status": "active", "updates": [], "created_at": "2026-12-20T00:00:00+00:00",
                                   "updated_at": "2026-12-20T00:00:00+00:00", "done_at": None}, date(2026, 12, 26))
        self.assertEqual((due_today["target_state"], due_today["needs_attention"]), ("today", True))
        summary = goal_summary(store.get(run["id"]), date(2026, 12, 26))
        self.assertEqual((summary["update_count"], summary["last_update_at"]), (3, "2026-12-25T11:00:00+00:00"))
        self.assertIn("Run 10k", format_goal(store.get(run["id"]), date(2026, 12, 26)))

        # Status transitions.
        done = store.done(books["id"], now="2026-12-25T12:00:00Z")
        self.assertEqual((done["status"], done["done_at"]), ("done", "2026-12-25T12:00:00+00:00"))
        self.assertEqual(store.done(books["id"])["done_at"], done["done_at"])
        self.assertEqual(store.reopen(books["id"])["status"], "active")
        self.assertIsNone(store.get(books["id"])["done_at"])
        self.assertEqual(store.pause(books["id"])["status"], "paused")
        self.assertEqual(store.resume(books["id"])["status"], "active")
        self.assertEqual(store.drop(books["id"])["status"], "dropped")
        with self.assertRaises(GoalError):
            store.done(books["id"])
        with self.assertRaises(GoalError):
            store.update(books["id"], progress=50)
        self.assertEqual(store.reopen(books["id"])["status"], "active")

        for kwargs in (
            {"title": "", "target_date": None},
            {"title": "X", "area": "spaceship"},
            {"title": "X", "horizon": "forever"},
            {"title": "X", "target_date": "not-a-date"},
            {"title": "X", "progress": 101},
            {"title": "X", "progress": -1},
            {"title": "X", "progress": True},
            {"title": "X", "notes": "bad\x00note"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(GoalError):
                    store.add(kwargs.pop("title"), **kwargs)
        for call in (
            lambda: store.update(run["id"]),
            lambda: store.update(run["id"], progress=101),
            lambda: store.update(run["id"], progress=True),
            lambda: store.edit(run["id"]),
            lambda: store.edit(run["id"], unknown=1),
            lambda: store.get(999),
            lambda: store.set_status(run["id"], "bogus"),
        ):
            with self.assertRaises(GoalError):
                call()

        secret = store.add("Secret goal", notes="SECRET-GOAL-NOTE-8888", now="2026-12-20T09:00:00Z")
        self.assertTrue(store.delete(secret["id"]))
        self.assertFalse(store.delete(secret["id"]))
        self.assertNotIn(b"SECRET-GOAL-NOTE-8888", app.paths.db_path.read_bytes())


class WeeklyReviewTests(GoalsCase):
    def test_weekly_review_aggregates_all_stores_and_focus(self):
        app = self.open_app()
        as_of = date(2026, 12, 26)
        tax = app.goals.add("Pay tax", area="finance", horizon="week", target_date="2026-12-24", progress=10, now="2026-12-20T09:00:00Z")
        run = app.goals.add("Run 5k", area="health", horizon="month", target_date="2027-01-01", progress=20, now="2026-12-20T09:01:00Z")
        app.goals.update(run["id"], progress=45, note="3 runs done", now="2026-12-24T10:00:00Z")
        paused = app.goals.add("Learn guitar", area="learning", horizon="year", now="2026-12-20T09:02:00Z")
        app.goals.pause(paused["id"], now="2026-12-21T09:00:00Z")
        gifts = app.goals.add("Wrap gifts", area="personal", horizon="week", target_date="2026-12-25", progress=100, now="2026-12-20T09:03:00Z")
        app.goals.done(gifts["id"], now="2026-12-25T12:00:00Z")
        old_done = app.goals.add("Old goal", area="personal", horizon="year", now="2026-11-01T09:00:00Z")
        app.goals.done(old_done["id"], now="2026-12-01T12:00:00Z")

        overdue_commit = app.commitments.add("Send form", due_date="2026-12-24", now="2026-12-20T09:00:00Z")
        app.commitments.add("Call bank", due_date="2026-12-29", now="2026-12-20T09:00:00Z")
        done_commit = app.commitments.add("Post cards", due_date="2026-12-25", now="2026-12-20T09:00:00Z")
        app.commitments.done(done_commit["id"], now="2026-12-25T13:00:00Z")

        app.waiting.add("Priya", "Quote?", sent_at="2026-12-20", expected_by="2026-12-24")
        app.waiting.add("Bank", "Statement?", sent_at="2026-12-25")

        app.renewals.add("Insurance", kind="insurance", expires_on="2027-01-05")
        app.captures.add("note: milk")
        app.captures.add("todo: call plumber")

        downloads = self.tmp / "Downloads"
        downloads.mkdir()
        (downloads / "old.pdf").write_text("old")
        app.watchers.add("Downloads", str(downloads), patterns=["*.pdf"])
        app.watchers.scan(now="2026-12-20T09:00:00Z")
        (downloads / "new.pdf").write_text("new")
        app.watchers.scan(now="2026-12-25T09:00:00Z")

        app.calendar.add_event(
            "Team sync", "2026-12-28T12:00:00+00:00", "2026-12-28T13:00:00+00:00", timezone_name="UTC"
        )
        app.calendar.add_event(
            "Far away", "2027-02-01T12:00:00+00:00", "2027-02-01T13:00:00+00:00", timezone_name="UTC"
        )

        output = build_weekly_review(app, as_of)
        self.assertEqual(output["as_of"], "2026-12-26")
        self.assertEqual(output["window"], {"from": "2026-12-20", "to": "2026-12-26", "next_7_days_to": "2027-01-02"})
        goals = output["goals"]
        self.assertEqual(goals["counts"], {"active": 2, "paused": 1, "done": 2, "dropped": 0})
        self.assertEqual([item["id"] for item in goals["overdue"]], [tax["id"]])
        self.assertEqual([item["id"] for item in goals["due_soon"]], [run["id"]])
        self.assertEqual([item["id"] for item in goals["done_this_week"]], [gifts["id"]])
        self.assertEqual(len(goals["updated_this_week"]), 1)
        self.assertEqual(goals["updated_this_week"][0]["progress"], 45)
        self.assertEqual(goals["updated_this_week"][0]["note"], "3 runs done")

        commitments = output["commitments"]
        self.assertEqual(commitments["open"], 2)
        self.assertEqual([item["id"] for item in commitments["overdue"]], [overdue_commit["id"]])
        self.assertEqual([item["task"] for item in commitments["due_soon"]], ["Call bank"])
        self.assertEqual([item["task"] for item in commitments["done_this_week"]], ["Post cards"])

        self.assertEqual(output["waiting"]["open"], 2)
        self.assertEqual([item["person"] for item in output["waiting"]["overdue"]], ["Priya"])
        self.assertEqual(output["renewals"]["due"], 1)
        self.assertEqual(output["renewals"]["items"][0]["item"], "Insurance")
        self.assertEqual(output["captures"]["inbox"], 2)
        self.assertEqual(output["watchers"]["folders"], 1)
        self.assertEqual(output["watchers"]["pending"], 1)
        self.assertEqual(output["watchers"]["items"][0]["rel_path"], "new.pdf")
        self.assertEqual(output["calendar"]["upcoming"], 1)
        self.assertEqual(output["calendar"]["items"][0]["summary"], "Team sync")

        self.assertEqual(output["focus_total"], 8)
        self.assertEqual(len(output["focus"]), 8)
        self.assertIn(f"Goal overdue: #{tax['id']} Pay tax (2 day(s) overdue, 10%)", output["focus"][0])
        self.assertTrue(any(item.startswith(f"Commitment overdue: #{overdue_commit['id']} Send form") for item in output["focus"]))
        self.assertTrue(any(item.startswith("Waiting overdue: Priya") for item in output["focus"]))
        self.assertTrue(any(item.startswith("Renewal due: Insurance") for item in output["focus"]))
        self.assertTrue(any(item.startswith(f"Goal due 2027-01-01: #{run['id']} Run 5k") for item in output["focus"]))
        self.assertTrue(any(item == "2 capture(s) waiting in the capture inbox" for item in output["focus"]))
        self.assertTrue(any(item == "1 new watched-file event(s) to review" for item in output["focus"]))
        highlights = output["highlights"]
        self.assertIn(f"Goal done: #{gifts['id']} Wrap gifts", highlights)
        self.assertIn(f"Goal update: #{run['id']} Run 5k → 45% — 3 runs done", highlights)
        self.assertIn(f"Commitment done: #{done_commit['id']} Post cards", highlights)
        lines = review_lines(output)
        self.assertIn("Weekly review — 20 Dec – 26 Dec 2026 (as of 2026-12-26)", lines[0])
        self.assertTrue(any(line.startswith("Goals: 2 active, 1 paused, 1 done this week; 1 overdue, 1 due soon") for line in lines))
        self.assertIn("Focus:", lines)
        self.assertIn("Highlights:", lines)

        # Empty state is explicit and deterministic.
        empty = build_weekly_review({}, as_of)
        self.assertEqual(empty["focus"], [])
        self.assertEqual(empty["focus_total"], 0)
        self.assertEqual(empty["highlights"], [])
        self.assertEqual(empty["goals"]["counts"]["active"], 0)
        self.assertIn("- nothing urgent found", review_lines(empty))
        self.assertIn("No active goals.", goals_lines({"goals": [], "status": "active", "summary": {}, "as_of": "2026-12-26"}))


class GoalCapabilityCliTests(GoalsCase):
    def test_instant_and_verified_capabilities(self):
        app = self.open_app()
        tax = app.goals.add("Pay tax", area="finance", horizon="week", target_date="2026-12-24", progress=10, now="2026-12-20T09:00:00Z")
        run = app.goals.add("Run 5k", area="health", horizon="month", target_date="2027-01-01", progress=45, now="2026-12-20T09:00:00Z")
        paused = app.goals.add("Learn guitar", area="learning", horizon="year", now="2026-12-20T09:00:00Z")
        app.goals.pause(paused["id"])
        done = app.goals.add("Wrap gifts", area="personal", horizon="week", now="2026-12-20T09:00:00Z")
        app.goals.done(done["id"], now="2026-12-25T12:00:00Z")
        with mock.patch("sakura.goals.city_today", return_value=date(2026, 12, 26)):
            goals_ans = answer_now(app, "what are my goals")
            self.assertIsNotNone(goals_ans)
            self.assertEqual(goals_ans.capability_id, "goals.list")
            self.assertIn("Active goals (2):", goals_ans.answer)
            self.assertIn("Pay tax", goals_ans.answer)
            self.assertIn("Run 5k", goals_ans.answer)
            self.assertNotIn("Learn guitar", goals_ans.answer)
            self.assertTrue(goals_ans.result.verification["passed"])
            due_ans = answer_now(app, "what goals are due this week")
            self.assertIsNotNone(due_ans)
            self.assertEqual(due_ans.args.get("within_days"), 7)
            self.assertIn("Pay tax", due_ans.answer)
            self.assertTrue(due_ans.result.verification["passed"])
            paused_ans = answer_now(app, "what are my paused goals")
            self.assertIsNotNone(paused_ans)
            self.assertEqual(paused_ans.args.get("status"), "paused")
            self.assertIn("Learn guitar", paused_ans.answer)
            done_ans = answer_now(app, "what goals did I finish")
            self.assertIsNotNone(done_ans)
            self.assertEqual(done_ans.args.get("status"), "done")
            self.assertIn("Wrap gifts", done_ans.answer)
            review_ans = answer_now(app, "weekly review")
            self.assertIsNotNone(review_ans)
            self.assertEqual(review_ans.capability_id, "review.weekly")
            self.assertIn("Weekly review — 20 Dec – 26 Dec 2026", review_ans.answer)
            self.assertIn("Focus:", review_ans.answer)
            self.assertTrue(review_ans.result.verification["passed"])
            focus_ans = answer_now(app, "what should I focus on this week")
            self.assertIsNotNone(focus_ans)
            self.assertEqual(focus_ans.capability_id, "review.weekly")
            week_ans = answer_now(app, "how did my week go")
            self.assertIsNotNone(week_ans)
            self.assertEqual(week_ans.capability_id, "review.weekly")

        for cap_id in ("goals.list", "review.weekly"):
            cap = app.registry.get(cap_id)
            self.assertTrue(cap.model_local_only)
            self.assertTrue(cap.on_shelf)
            preview = app.executor.execute(cap_id, {}, dry_run=True)
            self.assertEqual(preview.status, "preview")
            self.assertFalse(preview.preview["mutates"])
        goals_result = app.executor.execute("goals.list", {}, actor="user", source="cli")
        self.assertEqual(goals_result.status, "succeeded", goals_result.error)
        self.assertTrue(goals_result.verification["passed"])
        self.assertEqual(goals_result.output["count"], 2)
        self.assertEqual(goals_result.output["summary"]["overdue"] >= 1, True)
        review_result = app.executor.execute("review.weekly", {"on": "2026-12-26"}, actor="user", source="cli")
        self.assertEqual(review_result.status, "succeeded", review_result.error)
        self.assertTrue(review_result.verification["passed"])
        self.assertEqual(review_result.output["as_of"], "2026-12-26")
        self.assertEqual(review_result.output["goals"]["counts"]["active"], 2)
        for cap_id, args in (
            ("goals.list", {"status": "bogus"}),
            ("goals.list", {"within_days": 4000}),
            ("goals.list", {"horizon": "forever"}),
            ("review.weekly", {"on": "2026-02-30"}),
        ):
            with self.subTest(cap_id=cap_id, args=args):
                bad = app.executor.execute(cap_id, args, actor="user", source="cli")
                self.assertNotEqual(bad.status, "succeeded")

    def test_cli_goals_review_and_gateway(self):
        today = date.today().isoformat()
        app = self.open_app()
        res = self.run_cli(
            "goals", "add", "Run 5k", "--area", "health", "--horizon", "monthly",
            "--target", "2027-01-01", "--progress", "20", "--notes", "3 runs a week", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        goal = json.loads(res.stdout)
        self.assertEqual((goal["title"], goal["horizon"], goal["progress"], goal["target_date"]),
                         ("Run 5k", "month", 20, "2027-01-01"))
        goal_id = goal["id"]
        res = self.run_cli("goals", "add", "Pay tax", "--area", "finance", "--horizon", "week", "--target", "2026-12-24", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        tax_id = json.loads(res.stdout)["id"]
        res = self.run_cli("goals", "update", str(goal_id), "--progress", "45", "--note", "3 runs done", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        updated = json.loads(res.stdout)
        self.assertEqual((updated["goal"]["progress"], updated["update"]["progress"], updated["update"]["note"]),
                         (45, 45, "3 runs done"))
        res = self.run_cli("goals", "show", str(goal_id), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        shown = json.loads(res.stdout)
        self.assertEqual(len(shown["updates"]), 1)
        self.assertEqual(shown["notes"], "3 runs a week")
        res = self.run_cli("goals", "show", str(goal_id))
        self.assertIn("3 runs done", res.stdout)
        res = self.run_cli("goals", "list", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 2)
        res = self.run_cli("goals", "list")
        self.assertIn("Run 5k", res.stdout)
        res = self.run_cli("goals", "list", "--status", "paused", "--json")
        self.assertEqual(json.loads(res.stdout), [])
        res = self.run_cli("goals", "edit", str(goal_id), "--notes", "longer runs", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        edited = json.loads(res.stdout)
        self.assertEqual((edited["notes"], edited["target_date"]), ("longer runs", "2027-01-01"))
        res = self.run_cli("goals", "edit", str(tax_id), "--target", "", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIsNone(json.loads(res.stdout)["target_date"])
        for args in (
            ("goals", "edit", str(goal_id)),
            ("goals", "add", "Bad", "--progress", "101"),
            ("goals", "add", "Bad", "--target", "2026-02-30"),
            ("goals", "add", "Bad", "--horizon", "forever"),
            ("goals", "update", str(goal_id)),
            ("goals", "show", "999"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
                self.assertIn("error:", bad.stderr)
        res = self.run_cli("goals", "pause", str(tax_id), "--json")
        self.assertEqual(json.loads(res.stdout)["status"], "paused")
        res = self.run_cli("goals", "resume", str(tax_id), "--json")
        self.assertEqual(json.loads(res.stdout)["status"], "active")
        res = self.run_cli("goals", "done", str(tax_id), "--json")
        self.assertEqual(json.loads(res.stdout)["status"], "done")
        res = self.run_cli("goals", "reopen", str(tax_id), "--json")
        self.assertEqual(json.loads(res.stdout)["status"], "active")
        res = self.run_cli("goals", "drop", str(tax_id), "--json")
        self.assertEqual(json.loads(res.stdout)["status"], "dropped")

        res = self.run_cli("review", "weekly", "--on", today, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        result = json.loads(res.stdout)
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue(result["verification"]["passed"])
        self.assertEqual(result["output"]["as_of"], today)
        self.assertEqual(result["output"]["goals"]["counts"]["active"], 1)
        self.assertEqual(result["output"]["goals"]["counts"]["dropped"], 1)
        self.assertTrue(any("Goal update" in item for item in result["output"]["highlights"]))
        res = self.run_cli("review", "weekly", "--on", today, "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (review.weekly)", res.stdout)
        self.assertIn(f"(as of {today})", res.stdout)
        self.assertIn("verification: passed", res.stdout)
        bad = self.run_cli("review", "weekly", "--on", "2026-02-30")
        self.assertEqual(bad.returncode, 1)

        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        self.assertTrue(gateway.handle_line("goals"))
        text = "\n".join(said)
        self.assertIn("Active goals (1):", text)
        self.assertIn("Run 5k", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("goals due"))
        due_text = "\n".join(said)
        if (date(2027, 1, 1) - date.today()).days <= 7:  # due soon, and later overdue
            self.assertIn("Run 5k", due_text)
        else:
            self.assertIn("No active goals due within 7 day(s).", due_text)
        said.clear()
        self.assertTrue(gateway.handle_line(f"goals show {goal_id}"))
        text = "\n".join(said)
        self.assertIn("Run 5k", text)
        self.assertIn("3 runs done", text)
        said.clear()
        self.assertTrue(gateway.handle_line("review"))
        text = "\n".join(said)
        self.assertIn("Weekly review —", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("review weekly"))
        self.assertIn("Weekly review —", "\n".join(said))

        res = self.run_cli("goals", "delete", str(goal_id), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["deleted"])
        self.assertEqual(self.run_cli("goals", "show", str(goal_id)).returncode, 1)

    def test_data_bundle_v9_roundtrip_delete_restore_and_v8_legacy(self):
        app = self.open_app()
        goal = app.goals.add(
            "Run 5k", area="health", horizon="month", target_date="2027-01-01",
            progress=20, notes="3 runs a week", now="2026-12-20T09:00:00Z",
        )
        app.goals.update(goal["id"], progress=45, note="3 runs done", now="2026-12-24T10:00:00Z")
        app.goals.add("Read 2 books", area="learning", horizon="quarter", now="2026-12-20T09:01:00Z")
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v12")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(len(bundle["goals"]), 2)
        path = self.tmp / "bundle.json"
        app.data.export_to(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"]["goals"], 2)
        live = app.data.verify_live()
        self.assertTrue(live["ok"], live)
        self.assertEqual(live["summary"]["goals"], 2)
        deleted = app.data.delete("goals", apply=True)
        self.assertEqual((deleted["applied"], deleted["goals"]), (True, 2))
        self.assertEqual(app.goals.list(status="all", today=date(2026, 12, 26)), [])
        restored = app.data.restore_from(path, apply=True)
        self.assertEqual(restored["added"]["goals"], 2)
        restored_goal = [
            item for item in app.goals.list(status="all", today=date(2026, 12, 26))
            if item["title"] == "Run 5k"
        ][0]
        self.assertEqual(len(restored_goal["updates"]), 1)
        self.assertEqual(restored_goal["updates"][0]["note"], "3 runs done")
        again = app.data.restore_from(path, apply=True)
        self.assertEqual(again["goals"]["to_add"], 0)
        app.goals.add("Extra", area="personal", horizon="week")
        with self.assertRaises(DataError):
            app.data.restore_from(path, apply=True, replace=True)
        replaced = app.data.restore_from(path, apply=True, replace=True, confirm_replace=True)
        self.assertEqual(replaced["added"]["goals"], 2)
        self.assertEqual(len(app.goals.list(status="all", today=date(2026, 12, 26))), 2)
        bad = app.data.export_data()
        bad["goals"][0]["status"] = "bogus"
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        legacy = {
            "schema_version": "sakura.data-export/v8",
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
        }
        legacy["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(legacy)}
        legacy_path = self.tmp / "v8.json"
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        legacy_path.chmod(0o600)
        self.assertTrue(app.data.verify_file(legacy_path)["ok"])
        result = app.data.restore_from(legacy_path, apply=True, replace=True, confirm_replace=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["added"]["goals"], 0)
        self.assertEqual(result["added"]["watched_folders"], 0)


if __name__ == "__main__":
    unittest.main()
