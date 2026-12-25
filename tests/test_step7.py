"""Step 7: scheduled work with retries/pause/notifications, declared local commands and named routines."""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import make_app, write_executable
from test_offline_ux import unreachable_config

from sakura import local_commands, routines
from sakura.approvals import ApprovalError
from sakura.cli import build_parser
from sakura.config import config_from_dict
from sakura.gateway import Gateway
from sakura.jobs import JobApprovalRequired, JobError, parse_when
from sakura.namespace import route_argv

TOUCH_SCRIPT = """#!/usr/bin/env python3
import pathlib, sys
base = pathlib.Path(__file__).with_name("marker")
cmd = sys.argv[1]
value = sys.argv[2]
if cmd == "echo":
    print(value)
    sys.exit(0)
if cmd == "run":
    if value == "bad":
        print("boom", file=sys.stderr)
        sys.exit(3)
    if value != "hollow":
        base.write_text(value)
    print("ran", value)
    sys.exit(0)
if cmd == "check":
    if not base.exists():
        print("missing")
        sys.exit(1)
    if base.read_text() == value:
        print(f"ok {value}")
        sys.exit(0)
    print("wrong", base.read_text())
    sys.exit(1)
if cmd == "fail":
    pathlib.Path(__file__).with_name("failed").write_text(value)
    print("failed hook ran")
    sys.exit(0)
sys.exit(2)
"""


class Step7Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.sakura_home.mkdir()
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)

    def make(self, config=None):
        app = make_app(self.tmp, config=config or unreachable_config())
        self.addCleanup(app.close)
        return app

    def touch_local(self):
        script = self.work / "touch.py"
        write_executable(script, TOUCH_SCRIPT)
        text = f'''\
[commands.touch]
description = "Change marker to {{value}}"
run = [{json.dumps(str(script))}, "run", "{{value}}"]
check = [{json.dumps(str(script))}, "check", "{{value}}"]
expect = "ok {{value}}"
on_failure = [{json.dumps(str(script))}, "fail", "{{value}}"]
changes = true
timeout_s = 10
[commands.touch.args]
value = "[a-z0-9-]{{1,20}}"

[commands.echo]
description = "Echo {{text}}"
run = [{json.dumps(str(script))}, "echo", "{{text}}"]
changes = false
timeout_s = 10
[commands.echo.args]
text = "[A-Za-z0-9 _-]{{1,40}}"
'''
        (self.sakura_home / "local.toml").write_text(text, encoding="utf-8")
        return script


class LocalCommandTests(Step7Case):
    def test_declaration_validation_listing_and_route(self):
        script = self.touch_local()
        app = self.make()
        self.assertEqual(app.local.problem, "")
        self.assertEqual(set(app.local.commands), {"touch", "echo"})
        self.assertIn("local.touch", {cap.id for cap in app.registry.list()})
        lines = local_commands.local_lines(app.local)
        self.assertTrue(any("touch VALUE" in line and "asks first" in line for line in lines))
        self.assertTrue(any("echo TEXT" in line and "only reads" in line for line in lines))
        self.assertTrue(any("on_failure" in line for line in lines))
        self.assertIn("commands.backup", local_commands.TEMPLATE)
        route = route_argv(["?local", "echo", "text=hello world"])
        self.assertEqual((route.capability_id, route.args), ("local.echo", {"text": "hello world"}))
        self.assertEqual(route_argv(["?local", "bad name"]).kind, "unknown")
        output = []
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=output.append, interactive=False)
        gateway.handle_line("local")
        self.assertIn("local.touch", "\n".join(output))
        output.clear()
        gateway.handle_line("local template")
        self.assertIn("[commands.", "\n".join(output))

        bad = self.tmp / "badhome"
        bad.mkdir()
        (bad / "local.toml").write_text('[commands.bad]\nrun = ["true"]\n', encoding="utf-8")
        loaded = local_commands.load_local(bad / "local.toml")
        self.assertEqual(loaded.commands, {})
        self.assertIn("needs check", loaded.problem)
        self.assertIn("is ignored", local_commands.local_lines(loaded)[0])

    def test_read_only_command_runs_without_approval_and_checks_arguments(self):
        self.touch_local()
        app = self.make()
        result = app.executor.execute("local.echo", {"text": "hello world"}, actor="user", source="deterministic")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertIn("hello world", result.output["output"])
        self.assertTrue(result.verification["passed"])
        for bad in ("-rf", "a\\b\n", "bad\x1b[2J"):
            with self.subTest(bad=bad):
                refused = app.executor.execute("local.echo", {"text": bad})
                self.assertNotEqual(refused.status, "succeeded")
        pending = app.executor.execute("local.echo", {"text": "hi"}, actor="model", source="model")
        self.assertEqual(pending.status, "succeeded")

    def test_changing_command_preview_approval_verify_and_on_failure(self):
        script = self.touch_local()
        app = self.make()
        preview = app.executor.execute("local.touch", {"value": "ok1"}, dry_run=True)
        self.assertEqual(preview.status, "preview", preview.error)
        self.assertTrue(preview.preview["mutates"])
        self.assertIn("Change marker to ok1 on this computer", preview.preview["effect"])
        self.assertIn("check", preview.preview)
        self.assertIn("on_failure", preview.preview)
        self.assertFalse((script.parent / "marker").exists())

        pending = app.executor.execute("local.touch", {"value": "ok1"}, actor="user", source="deterministic")
        self.assertEqual(pending.status, "approval_required", pending.error)
        self.assertFalse((script.parent / "marker").exists())
        app.approvals.approve(pending.approval_id, pending.args_digest)
        done = app.executor.execute(
            "local.touch", {"value": "ok1"}, actor="user", source="deterministic", approval_id=pending.approval_id
        )
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        self.assertIn("check passed", done.verification["message"])
        self.assertEqual((script.parent / "marker").read_text(), "ok1")
        self.assertFalse((script.parent / "failed").exists())

        # A nonzero exit is a failure; the declared on_failure argv runs inside the same approval.
        pending = app.executor.execute("local.touch", {"value": "bad"})
        self.assertEqual(pending.status, "approval_required")
        app.approvals.approve(pending.approval_id, pending.args_digest)
        failed = app.executor.execute("local.touch", {"value": "bad"}, approval_id=pending.approval_id)
        self.assertEqual(failed.status, "failed")
        self.assertIn("command exited 3", failed.error)
        self.assertIn("boom", failed.output["errors"])
        self.assertEqual(failed.output["on_failure"]["returncode"], 0)
        self.assertEqual((script.parent / "failed").read_text(), "bad")

        # Exit 0 without the declared check passing is verification_failed, and on_failure still runs.
        (script.parent / "failed").unlink()
        pending = app.executor.execute("local.touch", {"value": "hollow"})
        self.assertEqual(pending.status, "approval_required")
        app.approvals.approve(pending.approval_id, pending.args_digest)
        hollow = app.executor.execute("local.touch", {"value": "hollow"}, approval_id=pending.approval_id)
        self.assertEqual(hollow.status, "verification_failed")
        self.assertIn("check failed", hollow.error)
        self.assertFalse(hollow.verification["passed"])
        self.assertEqual((script.parent / "failed").read_text(), "hollow")

    def test_local_cli_and_routine_commands(self):
        self.touch_local()
        app = self.make()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = build_parser().parse_args(["local", "list"]).func(app, build_parser().parse_args(["local", "list"]))
        self.assertEqual(code, 0)
        self.assertIn("touch VALUE", out.getvalue())
        run_args = build_parser().parse_args(["local", "run", "echo", "--arg", "text=hi there"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run_args.func(app, run_args)
        self.assertEqual(code, 0)
        self.assertIn("hi there", out.getvalue())


class RoutineTests(Step7Case):
    def write_routines(self):
        text = '''\
[routines.local-check]
description = "Show time and folder size"
[routines.local-check.defaults]
path = "."
[[routines.local-check.steps]]
capability_id = "time.now"
[[routines.local-check.steps]]
capability_id = "disk.space"
[routines.local-check.steps.args]
path = "{path}"
'''
        (self.sakura_home / "routines.toml").write_text(text, encoding="utf-8")

    def test_builtin_routines_preview_and_read_only_run(self):
        self.write_routines()
        app = self.make()
        self.assertEqual(app.routines.problem, "")
        self.assertTrue({"morning", "full-disk", "share", "local-check"} <= set(app.routines.routines))
        self.assertTrue({cap.id for cap in app.registry.list()} >= {"routine.morning", "routine.full-disk", "routine.share", "routine.local-check"})
        self.assertIn("full-disk", "\n".join(routines.routine_lines(app.routines)))
        self.assertIn("routines.tidy-downloads", routines.TEMPLATE)
        preview = app.executor.execute("routine.full-disk", {"path": str(self.work)}, dry_run=True)
        self.assertEqual(preview.status, "preview", preview.error)
        self.assertEqual([step["step"].split()[0] for step in preview.preview["steps"]], ["system.checkup", "disk.space"])
        self.assertFalse(preview.preview["mutates"])
        route = route_argv(["?routine", "full-disk", f"path={self.work}"])
        self.assertEqual((route.capability_id, route.args), ("routine.full-disk", {"path": str(self.work)}))

        done = app.executor.execute("routine.local-check", {"path": str(self.work)}, actor="user", source="deterministic")
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        self.assertEqual(done.output["routine"], "local-check")
        self.assertEqual([step["status"] for step in done.output["steps"]], ["succeeded", "succeeded"])

    def test_share_routine_requires_one_approval_and_verifies_steps(self):
        app = self.make()
        folder = self.work / "share"
        folder.mkdir()
        (folder / "a.pdf").write_text("pdf")
        (folder / "b.jpg").write_text("img")
        pending = app.executor.execute("routine.share", {"path": str(folder)}, actor="user", source="deterministic")
        self.assertEqual(pending.status, "approval_required", pending.error)
        self.assertTrue(pending.preview["mutates"])
        self.assertEqual(len(pending.preview["steps"]), 3)
        self.assertTrue((folder / "a.pdf").is_file())
        app.approvals.approve(pending.approval_id, pending.args_digest)
        done = app.executor.execute(
            "routine.share", {"path": str(folder)}, actor="user", source="deterministic", approval_id=pending.approval_id
        )
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        self.assertEqual(done.output["routine"], "share")
        self.assertTrue((folder / "Documents" / "a.pdf").is_file())
        self.assertTrue((folder / "Images" / "b.jpg").is_file())

    def test_user_routine_validation_error_keeps_builtins(self):
        (self.sakura_home / "routines.toml").write_text('[routines.bad]\nsteps = ["not-a-table"]\n', encoding="utf-8")
        app = self.make()
        self.assertIn("step 1 must be a table", app.routines.problem)
        self.assertEqual(set(app.routines.routines), {"morning", "full-disk", "share"})
        self.assertIn("is ignored", "\n".join(routines.routine_lines(app.routines)))
        self.assertTrue(app.registry.has("routine.morning"))

    def test_routines_cli_gateway_and_job(self):
        self.write_routines()
        app = self.make()
        shown = []
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=shown.append, interactive=False)
        gateway.handle_line("routines")
        self.assertIn("local-check", "\n".join(shown))
        shown.clear()
        gateway.handle_line("routines show share")
        self.assertIn("tidy.sort", "\n".join(shown))
        args = build_parser().parse_args(["routines", "show", "full-disk"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(args.func(app, args), 0)
        self.assertIn("system.checkup", out.getvalue())
        job = app.jobs.submit_capability("routine.local-check", {"path": str(self.work)})
        self.assertEqual(job["state"], "queued")
        result = app.jobs.run_once()
        self.assertEqual(result["state"], "succeeded", result.get("error"))
        self.assertTrue(result["verification"]["passed"])
        self.assertTrue(any(item["job_id"] == job["id"] for item in app.jobs.notifications()))


class JobScheduleTests(Step7Case):
    def test_parse_when_local_times_and_timezones(self):
        fixed = datetime(2026, 1, 2, 20, 0, tzinfo=timezone(timedelta(hours=5, minutes=45)))
        self.assertEqual(parse_when("at 22:00", fixed), "2026-01-02T16:15:00+00:00")
        self.assertEqual(parse_when("tomorrow 9:30", fixed), "2026-01-03T03:45:00+00:00")
        self.assertEqual(parse_when("09:00", fixed), "2026-01-03T03:15:00+00:00")
        self.assertEqual(parse_when("10pm", fixed), "2026-01-02T16:15:00+00:00")
        self.assertEqual(parse_when("2026-01-02T22:00:00", fixed), "2026-01-02T16:15:00+00:00")
        self.assertEqual(parse_when("+30s", fixed), "2026-01-02T14:15:30+00:00")
        for bad in ("25:00", "tomorrow 25:00", "not a time"):
            with self.assertRaises(JobError):
                parse_when(bad, fixed)

    def test_automatic_retries_backoff_and_success(self):
        count_file = self.tmp / "count.txt"
        code = (
            "import pathlib,sys; p=pathlib.Path(sys.argv[1]); "
            "n=int(p.read_text()) if p.exists() else 0; p.write_text(str(n+1)); "
            "sys.exit(0 if n>=1 else 1)"
        )
        verify = [sys.executable, "-c", "import sys; sys.exit(0)"]
        app = self.make()
        job = app.jobs.submit_command(
            [sys.executable, "-c", code, str(count_file)], verify,
            max_attempts=2, retry_base_seconds=0,
        )
        first = app.jobs.run_once()
        self.assertEqual(first["state"], "scheduled")
        self.assertEqual(first["attempts"], 1)
        self.assertIn("command exited 1", first["error"])
        logs = app.jobs.logs(job["id"])
        self.assertTrue(any(line["stream"] == "worker" and "attempt 1/2 failed" in line["line"] for line in logs))
        self.assertEqual(app.jobs.notifications(), [])
        second = app.jobs.run_once()
        self.assertEqual(second["state"], "succeeded", second["error"])
        self.assertEqual(second["attempts"], 2)
        self.assertTrue(second["verification"]["passed"])
        self.assertEqual(count_file.read_text(), "2")
        self.assertTrue(any(item["job_id"] == job["id"] for item in app.jobs.notifications()))

        always_fail = app.jobs.submit_command(
            [sys.executable, "-c", "import sys; sys.exit(2)"], verify,
            max_attempts=2, retry_base_seconds=0,
        )
        app.jobs.run_once()
        final = app.jobs.run_once()
        self.assertEqual(final["id"], always_fail["id"])
        self.assertEqual(final["state"], "failed")
        self.assertEqual(final["attempts"], 2)
        self.assertTrue(any(item["job_id"] == always_fail["id"] for item in app.jobs.notifications()))

        delayed = app.jobs.submit_command(
            [sys.executable, "-c", "import sys; sys.exit(1)"], verify,
            max_attempts=3, retry_base_seconds=30,
        )
        before = datetime.now(timezone.utc)
        first = app.jobs.run_once()
        due = datetime.fromisoformat(first["due_at"])
        self.assertEqual(first["state"], "scheduled")
        self.assertGreaterEqual((due - before).total_seconds(), 25)
        self.assertIsNone(app.jobs.run_once())

    def test_pause_resume_and_running_pause(self):
        app = self.make()
        job = app.jobs.submit_reminder("later", due_at="+1h")
        paused = app.jobs.pause(job["id"])
        self.assertEqual(paused["state"], "paused")
        self.assertIsNone(app.jobs.run_once())
        resumed = app.jobs.resume(job["id"])
        self.assertEqual(resumed["state"], "scheduled")
        self.assertEqual(app.jobs.cancel(job["id"])["state"], "cancelled")

        queued = app.jobs.submit_reminder("now")
        self.assertEqual(app.jobs.pause(queued["id"])["state"], "paused")
        self.assertEqual(app.jobs.resume(queued["id"])["state"], "queued")
        self.assertEqual(app.jobs.cancel(queued["id"])["state"], "cancelled")

        running = app.jobs.submit_command(
            [sys.executable, "-c", "import time; time.sleep(0.4)"],
            [sys.executable, "-c", "import sys; sys.exit(0)"],
            interval_seconds=60,
        )
        outcome = {}

        def worker():
            other = make_app(self.tmp, config=unreachable_config())
            try:
                outcome["job"] = other.jobs.run_once()
            finally:
                other.close()

        thread = threading.Thread(target=worker)
        thread.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            current = app.jobs.get(running["id"])
            if current["state"] == "running":
                break
            time.sleep(0.02)
        paused_running = app.jobs.pause(running["id"])
        self.assertTrue(paused_running["pause_requested"])
        thread.join(timeout=5)
        final = app.jobs.get(running["id"])
        self.assertEqual(final["state"], "paused")
        self.assertFalse(final["pause_requested"])
        self.assertIsNotNone(final["due_at"])
        self.assertEqual(app.jobs.resume(running["id"])["state"], "scheduled")

    def test_notifications_and_desktop_notify_send(self):
        fakebin = self.tmp / "fakebin"
        fakebin.mkdir()
        notify_log = self.tmp / "notify.log"
        write_executable(
            fakebin / "notify-send",
            '#!/bin/sh\nprintf "%s\\n" "$@" > "$NOTIFY_LOG"\n',
        )
        app = self.make()
        reminder = app.jobs.submit_reminder("stretch")
        with mock.patch.dict(
            os.environ,
            {"PATH": f"{fakebin}:{os.environ.get('PATH', '')}", "DISPLAY": ":99", "NOTIFY_LOG": str(notify_log)},
        ):
            result = app.jobs.run_once()
        self.assertEqual(result["id"], reminder["id"])
        self.assertEqual(result["state"], "succeeded")
        items = app.jobs.notifications()
        self.assertTrue(any(item["job_id"] == reminder["id"] and "stretch" in item["line"] for item in items))
        self.assertIn("--app-name=Sakura", notify_log.read_text())
        self.assertIn("Sakura reminder", notify_log.read_text())
        self.assertIn("stretch", notify_log.read_text())
        quiet = app.jobs.submit_reminder("quiet", notify=False)
        app.jobs.run_once()
        self.assertFalse(any(item["job_id"] == quiet["id"] for item in app.jobs.notifications()))

    def test_scheduled_approval_ttl_covers_due_and_expiry_is_clear(self):
        config = config_from_dict({"policy": {"approval_ttl_seconds": 60}})
        # Keep the default providers; only approval TTL matters for submission.
        app = self.make(config)
        with self.assertRaises(JobApprovalRequired) as caught:
            app.jobs.submit_capability("service.restart", {"service": "nginx"}, due_at="+2h")
        pending_id = caught.exception.approval_id
        record = app.approvals.get(pending_id)
        expires = datetime.fromisoformat(record["expires_at"])
        lifetime = (expires - datetime.now(timezone.utc)).total_seconds()
        self.assertGreater(lifetime, 26 * 3600 - 300)
        self.assertLess(lifetime, 27 * 3600 + 300)
        app.approvals.approve(pending_id, caught.exception.digest)
        job = app.jobs.submit_capability(
            "service.restart", {"service": "nginx"}, due_at="+2h", approval_id=pending_id
        )
        self.assertEqual(job["state"], "scheduled")

        with self.assertRaises(JobApprovalRequired) as caught2:
            app.jobs.submit_capability("service.restart", {"service": "nginx"})
        soon_id = caught2.exception.approval_id
        app.approvals.approve(soon_id, caught2.exception.digest)
        with self.assertRaises(JobError) as expired:
            app.jobs.submit_capability(
                "service.restart", {"service": "nginx"}, due_at="+2h", approval_id=soon_id
            )
        self.assertIn("expires", str(expired.exception))
        self.assertIn("before the scheduled time", str(expired.exception))

        # An approval that outlives the due time but not the 24 hours after it is refused too.
        with self.assertRaises(JobApprovalRequired) as caught4:
            app.jobs.submit_capability("service.restart", {"service": "nginx"})
        short_id = caught4.exception.approval_id
        app.approvals.approve(short_id, caught4.exception.digest)
        app.db.conn.execute(
            "UPDATE approvals SET expires_at = ? WHERE id = ?",
            ((datetime.now(timezone.utc) + timedelta(hours=3)).isoformat(timespec="seconds"), short_id),
        )
        app.db.conn.commit()
        with self.assertRaises(JobError) as too_short:
            app.jobs.submit_capability(
                "service.restart", {"service": "nginx"}, due_at="+2h", approval_id=short_id
            )
        self.assertIn("24 hours", str(too_short.exception))

        # An approval that expires before the due run ends with a clear job state and notification.
        with self.assertRaises(JobApprovalRequired) as caught3:
            app.jobs.submit_capability("service.restart", {"service": "nginx"})
        exp_id = caught3.exception.approval_id
        app.approvals.approve(exp_id, caught3.exception.digest)
        doomed = app.jobs.submit_capability(
            "service.restart", {"service": "nginx"}, approval_id=exp_id
        )
        app.db.conn.execute(
            "UPDATE approvals SET expires_at = ? WHERE id = ?",
            ((datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(timespec="seconds"), exp_id),
        )
        app.db.conn.commit()
        result = app.jobs.run_once()
        self.assertEqual(result["id"], doomed["id"])
        self.assertEqual(result["state"], "approval_invalid")
        self.assertIn("expired", result["error"])
        self.assertTrue(any(item["job_id"] == doomed["id"] for item in app.jobs.notifications()))

    def test_scheduled_plan_requires_approval_and_runs_steps(self):
        self.touch_local()
        app = self.make()
        with self.assertRaises(JobApprovalRequired) as caught:
            app.jobs.submit_capability(
                "plan.run", {"steps": ["local.touch value=planned"]}, due_at="at 22:00"
            )
        app.approvals.approve(caught.exception.approval_id, caught.exception.digest)
        job = app.jobs.submit_capability(
            "plan.run", {"steps": ["local.touch value=planned"]}, due_at="+1h",
            approval_id=caught.exception.approval_id,
        )
        self.assertEqual(job["state"], "scheduled")
        app.db.conn.execute("UPDATE jobs SET due_at = ? WHERE id = ?", (datetime.now(timezone.utc).isoformat(), job["id"]))
        app.db.conn.commit()
        result = app.jobs.run_once()
        self.assertEqual(result["state"], "succeeded", result["error"])
        self.assertEqual((self.work / "marker").read_text(), "planned")
        self.assertTrue(any(item["job_id"] == job["id"] for item in app.jobs.notifications()))

    def test_approved_job_retry_is_scoped_to_its_own_job_and_approval(self):
        script = self.work / "flaky.py"
        write_executable(
            script,
            """#!/usr/bin/env python3
import pathlib, sys
base = pathlib.Path(__file__).with_name("flaky")
count = pathlib.Path(__file__).with_name("flaky-count")
cmd, value = sys.argv[1], sys.argv[2]
if cmd == "run":
    n = int(count.read_text()) if count.exists() else 0
    count.write_text(str(n + 1))
    if n == 0:
        print("first attempt fails", file=sys.stderr)
        sys.exit(4)
    base.write_text(value)
    print("wrote", value)
    sys.exit(0)
if cmd == "check":
    ok = base.exists() and base.read_text() == value
    print(f"ok {value}" if ok else "missing")
    sys.exit(0 if ok else 1)
sys.exit(2)
""",
        )
        run_line = f"run = [{json.dumps(str(script))}, \"run\", \"{{value}}\"]"
        check_line = f"check = [{json.dumps(str(script))}, \"check\", \"{{value}}\"]"
        local_toml = (
            "[commands.flaky]\n"
            "description = \"A changing command that fails once, then writes {value}\"\n"
            + run_line + "\n"
            + check_line + "\n"
            + "expect = \"ok {value}\"\n"
            + "changes = true\n"
            + "timeout_s = 10\n"
            + "[commands.flaky.args]\n"
            + "value = \"[a-z0-9-]{1,20}\"\n"
        )
        (self.sakura_home / "local.toml").write_text(local_toml, encoding="utf-8")
        app = self.make()
        with self.assertRaises(JobApprovalRequired) as caught:
            app.jobs.submit_capability(
                "local.flaky", {"value": "twice"}, max_attempts=2, retry_base_seconds=0
            )
        approval_id = caught.exception.approval_id
        app.approvals.approve(approval_id, caught.exception.digest)
        job = app.jobs.submit_capability(
            "local.flaky", {"value": "twice"}, approval_id=approval_id,
            max_attempts=2, retry_base_seconds=0,
        )
        first = app.jobs.run_once()
        self.assertEqual((first["id"], first["state"], first["attempts"]), (job["id"], "scheduled", 1))
        self.assertIn("first attempt fails", first["error"])
        used = app.approvals.get(approval_id)
        self.assertEqual((used["status"], used["used_by_job"]), ("used", job["id"]))
        self.assertFalse((script.parent / "flaky").exists())

        # Another job id cannot borrow the consumed approval, and exact args are still required.
        stolen = app.executor.execute(
            "local.flaky", {"value": "twice"}, actor="user", source="job",
            approval_id=approval_id, job_id="job_other",
        )
        self.assertEqual(stolen.status, "approval_invalid")
        with self.assertRaises(ApprovalError):
            app.approvals.consume(
                approval_id, "local.flaky", "0" * 64, job_id=job["id"], reuse_job=True
            )
        self.assertFalse((script.parent / "flaky").exists())

        second = app.jobs.run_once()
        self.assertEqual((second["id"], second["state"], second["attempts"]), (job["id"], "succeeded", 2))
        self.assertEqual(second["error"], None)
        self.assertTrue(second["verification"]["passed"])
        self.assertEqual((script.parent / "flaky").read_text(), "twice")

        # Normal single-use still rejects a direct reuse after the job.
        again = app.executor.execute(
            "local.flaky", {"value": "twice"}, actor="user", source="cli", approval_id=approval_id
        )
        self.assertEqual(again.status, "approval_invalid")
        rows = app.db.conn.execute(
            "SELECT status, approval_id FROM execution_records WHERE capability_id = 'local.flaky' ORDER BY id"
        ).fetchall()
        self.assertIn(("failed", approval_id), [(row["status"], row["approval_id"]) for row in rows])
        self.assertIn(("succeeded", approval_id), [(row["status"], row["approval_id"]) for row in rows])

    def test_scheduled_local_command_and_cli_options(self):
        self.touch_local()
        app = self.make()
        with self.assertRaises(JobApprovalRequired) as caught:
            app.jobs.submit_capability(
                "local.touch", {"value": "scheduled"}, due_at="+1h", max_attempts=2, retry_base_seconds=5
            )
        app.approvals.approve(caught.exception.approval_id, caught.exception.digest)
        job = app.jobs.submit_capability(
            "local.touch", {"value": "scheduled"}, due_at="+1h",
            approval_id=caught.exception.approval_id, max_attempts=2, retry_base_seconds=5,
        )
        self.assertEqual(job["state"], "scheduled")
        app.db.conn.execute("UPDATE jobs SET due_at = ? WHERE id = ?", (datetime.now(timezone.utc).isoformat(), job["id"]))
        app.db.conn.commit()
        result = app.jobs.run_once()
        self.assertEqual(result["state"], "succeeded", result["error"])
        self.assertEqual((self.work / "marker").read_text(), "scheduled")
        self.assertTrue(any(item["job_id"] == job["id"] for item in app.jobs.notifications()))

        parsed = build_parser().parse_args(
            ["jobs", "submit", "--reminder", "x", "--attempts", "3", "--retry-base", "1m", "--no-notify"]
        )
        self.assertEqual((parsed.attempts, parsed.retry_base, parsed.no_notify), (3, "1m", True))
        for command in ("pause", "resume", "notifications"):
            parsed = build_parser().parse_args(["jobs", command] + ([] if command == "notifications" else ["job_x"]))
            self.assertEqual(parsed.jobs_command, command)


if __name__ == "__main__":
    unittest.main()
