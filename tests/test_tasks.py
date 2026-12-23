import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, write_executable

from sakura.app import SakuraApp
from sakura.config import default_config
from sakura.gateway import Gateway
from sakura.tasks import MAX_TASK_STEPS, TaskError

REPO = Path(__file__).resolve().parents[1]

FAKE_SYSTEMCTL = """#!/usr/bin/env python3
import os, pathlib, sys
state = pathlib.Path(os.environ["FAKE_SYSTEMCTL_STATE"])
verify_fail = pathlib.Path(os.environ["FAKE_SYSTEMCTL_VERIFY_FAIL"])
restart_fail = pathlib.Path(os.environ["FAKE_SYSTEMCTL_RESTART_FAIL"])
args = sys.argv[1:]
if args and args[0] == "--user":
    args = args[1:]
if not args:
    sys.exit(2)
cmd = args[0]
active = state.exists()
if cmd == "show":
    print("LoadState=loaded")
    print("ActiveState=" + ("active" if active else "inactive"))
    print("SubState=" + ("running" if active else "dead"))
    print("UnitFileState=enabled")
    sys.exit(0)
if cmd == "is-active":
    if active:
        print("active")
        sys.exit(0)
    print("inactive")
    sys.exit(3)
if cmd == "restart":
    if restart_fail.exists():
        print("restart failed", file=sys.stderr)
        sys.exit(1)
    if not verify_fail.exists():
        state.write_text("active")
        print("restarted")
    else:
        print("pretend success")
    sys.exit(0)
print("unsupported", file=sys.stderr)
sys.exit(2)
"""

SLOW_FFMPEG = """#!/usr/bin/env python3
import time
time.sleep(30)
"""


class TaskTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.app = make_app(self.tmp)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.app.close)
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "a.pdf").write_bytes(b"%PDF-1.4")
        (self.work / "b.txt").write_text("hello", encoding="utf-8")

    def second_app(self):
        app = SakuraApp.create(paths=self.app.paths, config=default_config())
        self.addCleanup(app.close)
        return app

    def plan_two(self, root=None):
        root = str(root or self.work)
        return {
            "name": "two searches",
            "steps": [
                {
                    "id": "pdfs",
                    "capability_id": "files.search",
                    "args": {"root": root, "extensions": ["pdf"]},
                },
                {
                    "id": "txts",
                    "capability_id": "files.search",
                    "args": {"root": root, "extensions": ["txt"]},
                },
            ],
        }

    def task_with_systemctl_env(self):
        fakebin = self.tmp / "fakebin"
        fakebin.mkdir(exist_ok=True)
        write_executable(fakebin / "systemctl", FAKE_SYSTEMCTL)
        state = self.tmp / "service.state"
        return {
            "PATH": f"{fakebin}:{os.environ.get('PATH', '')}",
            "FAKE_SYSTEMCTL_STATE": str(state),
            "FAKE_SYSTEMCTL_VERIFY_FAIL": str(self.tmp / "verify_fail"),
            "FAKE_SYSTEMCTL_RESTART_FAIL": str(self.tmp / "restart_fail"),
        }


class TaskValidationTests(TaskTestBase):
    def test_create_validates_plan_and_normalizes_typed_steps(self):
        plan = {
            "name": "relative root",
            "steps": [
                {
                    "id": "scan",
                    "capability_id": "files.search",
                    "args": {"root": ".", "extensions": ["pdf"]},
                }
            ],
        }
        task = self.app.tasks.create_plan(plan, cwd=str(self.work))
        self.assertEqual(task["state"], "queued")
        self.assertEqual(task["name"], "relative root")
        self.assertEqual(task["cwd"], str(self.work.resolve()))
        self.assertEqual(task["progress"]["total"], 1)
        self.assertEqual(task["progress"]["pending"], 1)
        step = task["steps"][0]
        self.assertEqual(step["step_index"], 0)
        self.assertEqual(step["step_id"], "scan")
        self.assertEqual(step["status"], "pending")
        self.assertEqual(step["args"]["root"], str(self.work.resolve()))
        self.assertEqual(len(step["args_digest"]), 64)
        self.assertEqual(step["attempts"], 0)

        # Defaults: omitted step id and omitted name.
        task2 = self.app.tasks.create_plan(
            {"steps": [{"capability_id": "files.search", "args": {"root": str(self.work)}}]}
        )
        self.assertEqual(task2["name"], "task")
        self.assertEqual(task2["steps"][0]["step_id"], "step-1")

    def test_invalid_plans_rejected_atomically(self):
        before = len(self.app.tasks.list())
        invalid_plans = [
            [],
            {},
            {"name": "x", "steps": []},
            {"name": "x", "steps": [], "extra": 1},
            {"name": "", "steps": [{"capability_id": "files.search", "args": {"root": str(self.work)}}]},
            {"steps": [{"id": "a", "capability_id": "nope", "args": {}}]},
            {"steps": [{"id": "a", "capability_id": "files.search", "args": {"root": str(self.work)}}, {"id": "a", "capability_id": "files.search", "args": {"root": str(self.work)}}]},
            {"steps": [{"id": "bad id!", "capability_id": "files.search", "args": {"root": str(self.work)}}]},
            {"steps": [{"id": "a", "capability_id": "files.search", "args": {"root": str(self.work)}, "extra": 1}]},
            {"steps": [{"id": "a", "capability_id": "files.search", "args": []}]},
            {"steps": [{"id": "a", "capability_id": "files.search", "args": {"root": str(self.work), "limit": 0}}]},
            {"steps": [{"id": "a", "capability_id": "files.search", "args": {"root": "~/.ssh", "extensions": ["pdf"]}}]},
            {"steps": [{"capability_id": "files.search", "args": {"root": str(self.work)}} for _ in range(MAX_TASK_STEPS + 1)]},
        ]
        for plan in invalid_plans:
            with self.assertRaises(TaskError, msg=repr(plan)):
                self.app.tasks.create_plan(plan, cwd=str(self.work))
        self.assertEqual(len(self.app.tasks.list()), before)
        with self.assertRaises(TaskError):
            self.app.tasks.get("task_missing")


class TaskLifecycleTests(TaskTestBase):
    def test_checkpoint_resume_after_restart_skips_completed_steps(self):
        task = self.app.tasks.create_plan(self.plan_two())
        task_id = task["id"]
        first = self.app.tasks.run(task_id, max_steps=1)
        self.assertEqual(first["state"], "queued")
        self.assertEqual(first["progress"]["completed"], 1)
        self.assertEqual(first["steps"][0]["status"], "succeeded")
        self.assertTrue(first["steps"][0]["verification"]["passed"])
        self.assertEqual(first["steps"][0]["result"]["total"], 1)
        self.assertEqual(first["steps"][1]["status"], "pending")
        self.assertEqual(first["steps"][1]["attempts"], 0)
        step1_audit = first["steps"][0]["audit_id"]
        self.assertIsNotNone(step1_audit)
        with self.app.db.conn:
            count_before = self.app.db.conn.execute(
                "SELECT COUNT(*) FROM execution_records WHERE source = 'task'"
            ).fetchone()[0]
        self.assertEqual(count_before, 1)

        # Simulate process restart with a fresh app connection.
        self.app.close()
        restarted = self.second_app()
        persisted = restarted.tasks.get(task_id)
        self.assertEqual(persisted["state"], "queued")
        self.assertEqual(persisted["steps"][0]["status"], "succeeded")
        self.assertEqual(persisted["steps"][0]["audit_id"], step1_audit)
        self.assertEqual(persisted["steps"][0]["attempts"], 1)

        final = restarted.tasks.run(task_id)
        self.assertEqual(final["state"], "succeeded", final.get("error"))
        self.assertEqual(final["progress"]["completed"], 2)
        self.assertEqual(final["progress"]["total"], 2)
        self.assertEqual(final["steps"][0]["audit_id"], step1_audit)
        self.assertEqual(final["steps"][0]["attempts"], 1)
        self.assertEqual(final["steps"][1]["status"], "succeeded")
        self.assertEqual(final["steps"][1]["attempts"], 1)
        self.assertEqual(final["result"], {"steps_completed": 2, "total_steps": 2})
        records = restarted.db.conn.execute(
            "SELECT status, actor, source FROM execution_records WHERE source = 'task' ORDER BY id"
        ).fetchall()
        self.assertEqual(len(records), 2)
        self.assertTrue(all(row["status"] == "succeeded" for row in records))
        self.assertTrue(all(row["actor"] == "user" for row in records))
        # Running a completed task is an idempotent no-op.
        again = restarted.tasks.run(task_id)
        self.assertEqual(again["state"], "succeeded")
        self.assertEqual(
            restarted.db.conn.execute(
                "SELECT COUNT(*) FROM execution_records WHERE source = 'task'"
            ).fetchone()[0],
            2,
        )

    def test_pause_resume_cancel_retry_and_delete(self):
        task = self.app.tasks.create_plan(self.plan_two())
        task_id = task["id"]
        paused = self.app.tasks.pause(task_id)
        self.assertEqual(paused["state"], "paused")
        with self.assertRaises(TaskError):
            self.app.tasks.run(task_id)
        resumed = self.app.tasks.resume(task_id, max_steps=1)
        self.assertEqual(resumed["state"], "queued")
        self.assertEqual(resumed["progress"]["completed"], 1)
        done = self.app.tasks.resume(task_id)
        self.assertEqual(done["state"], "succeeded")
        self.assertEqual(done["steps"][0]["attempts"], 1)

        # Cancel a queued task; retry resets the first pending step and runs it.
        queued = self.app.tasks.create_plan(self.plan_two())
        cancelled = self.app.tasks.cancel(queued["id"])
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertEqual(cancelled["error"], "cancelled")
        with self.assertRaises(TaskError):
            self.app.tasks.run(queued["id"])
        retried = self.app.tasks.retry(queued["id"])
        self.assertEqual(retried["state"], "succeeded")
        self.assertEqual(retried["steps"][0]["attempts"], 1)

        # Terminal tasks can be deleted; active tasks cannot.
        self.assertTrue(self.app.tasks.delete(task_id))
        with self.assertRaises(TaskError):
            self.app.tasks.get(task_id)
        active = self.app.tasks.create_plan(self.plan_two())
        with self.assertRaises(TaskError):
            self.app.tasks.delete(active["id"])

    def test_pause_takes_effect_after_in_flight_step(self):
        task = self.app.tasks.create_plan(self.plan_two())
        task_id = task["id"]
        original_execute = self.app.tasks.executor.execute

        def execute_then_request_pause(*args, **kwargs):
            result = original_execute(*args, **kwargs)
            self.app.db.conn.execute(
                "UPDATE tasks SET pause_requested=1 WHERE id=?", (task_id,)
            )
            self.app.db.conn.commit()
            return result

        with mock.patch.object(
            self.app.tasks.executor, "execute", side_effect=execute_then_request_pause
        ):
            paused = self.app.tasks.run(task_id)
        self.assertEqual(paused["state"], "paused")
        self.assertEqual(paused["steps"][0]["status"], "succeeded")
        self.assertEqual(paused["steps"][1]["status"], "pending")
        self.assertEqual(paused["steps"][1]["attempts"], 0)
        resumed = self.app.tasks.resume(task_id)
        self.assertEqual(resumed["state"], "succeeded")
        self.assertEqual(resumed["steps"][0]["attempts"], 1)
        self.assertEqual(resumed["steps"][1]["attempts"], 1)

    def test_interrupted_step_requires_explicit_retry(self):
        task = self.app.tasks.create_plan(self.plan_two())
        task_id = task["id"]
        now = "2026-12-22T00:00:00+00:00"
        self.app.db.conn.execute(
            "UPDATE tasks SET state='running', started_at=?, updated_at=? WHERE id=?",
            (now, now, task_id),
        )
        self.app.db.conn.execute(
            """UPDATE task_steps SET status='running', attempts=1, started_at=?, updated_at=?
               WHERE task_id=? AND step_index=0""",
            (now, now, task_id),
        )
        self.app.db.conn.commit()
        interrupted = self.app.tasks.run(task_id)
        self.assertEqual(interrupted["state"], "interrupted")
        self.assertIn("interrupted", interrupted["error"])
        self.assertEqual(interrupted["steps"][0]["status"], "interrupted")
        self.assertEqual(interrupted["steps"][0]["attempts"], 1)
        self.assertEqual(interrupted["steps"][1]["status"], "pending")
        with self.assertRaises(TaskError):
            self.app.tasks.retry(task_id, step="2")
        with self.assertRaises(TaskError):
            self.app.tasks.run(task_id)
        retried = self.app.tasks.retry(task_id, step="pdfs")
        self.assertEqual(retried["state"], "succeeded")
        self.assertEqual(retried["steps"][0]["attempts"], 2)
        self.assertEqual(retried["steps"][1]["attempts"], 1)
        with self.assertRaises(TaskError):
            self.app.tasks.retry(task_id)

    def test_failure_stops_and_retry_resumes_from_failed_step(self):
        fail_root = self.tmp / "vanishing"
        fail_root.mkdir()
        (fail_root / "x.pdf").write_bytes(b"%PDF")
        plan = {
            "name": "vanishing root",
            "steps": [
                {
                    "id": "first",
                    "capability_id": "files.search",
                    "args": {"root": str(fail_root), "extensions": ["pdf"]},
                },
                {
                    "id": "second",
                    "capability_id": "files.search",
                    "args": {"root": str(self.work), "extensions": ["txt"]},
                },
            ],
        }
        task = self.app.tasks.create_plan(plan)
        # Remove the file and directory after create.
        for child in fail_root.iterdir():
            child.unlink()
        fail_root.rmdir()
        failed = self.app.tasks.run(task["id"])
        self.assertEqual(failed["state"], "failed")
        self.assertIn("not a directory", failed["error"])
        self.assertEqual(failed["steps"][0]["status"], "failed")
        self.assertEqual(failed["steps"][0]["attempts"], 1)
        self.assertIsNotNone(failed["steps"][0]["audit_id"])
        self.assertEqual(failed["steps"][1]["status"], "pending")
        self.assertEqual(failed["steps"][1]["attempts"], 0)
        with self.assertRaises(TaskError):
            self.app.tasks.retry(task["id"], step="second")
        # Recreate root and retry the failed step explicitly.
        fail_root.mkdir()
        (fail_root / "x.pdf").write_bytes(b"%PDF")
        retried = self.app.tasks.retry(task["id"], step="1")
        self.assertEqual(retried["state"], "succeeded", retried.get("error"))
        self.assertEqual(retried["steps"][0]["attempts"], 2)
        self.assertEqual(retried["steps"][1]["attempts"], 1)
        self.assertEqual(retried["progress"]["completed"], 2)
        with self.assertRaises(TaskError):
            self.app.tasks.retry(task["id"], step="first")

    def test_approval_pause_resume_denial_and_cancel_waiting(self):
        env = self.task_with_systemctl_env()
        with mock.patch.dict(os.environ, env, clear=False):
            task = self.app.tasks.create_plan(
                {
                    "name": "restart demo",
                    "steps": [
                        {
                            "id": "restart",
                            "capability_id": "service.restart",
                            "args": {"scope": "user", "service": "demo"},
                        }
                    ],
                }
            )
            self.assertEqual(self.app.approvals.list("pending"), [])
            waiting = self.app.tasks.run(task["id"])
            self.assertEqual(waiting["state"], "waiting_approval")
            step = waiting["steps"][0]
            self.assertEqual(step["status"], "waiting_approval")
            approval_id = step["approval_id"]
            digest = step["args_digest"]
            self.assertTrue(approval_id.startswith("apr_"))
            self.assertEqual(len(digest), 64)
            pending = self.app.approvals.list("pending")
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["id"], approval_id)
            # Re-running while pending returns waiting without new approvals/attempts/audit.
            again = self.app.tasks.run(task["id"])
            self.assertEqual(again["state"], "waiting_approval")
            self.assertEqual(again["steps"][0]["approval_id"], approval_id)
            self.assertEqual(again["steps"][0]["attempts"], 1)
            self.assertEqual(len(self.app.approvals.list("pending")), 1)
            # Approve then resume executes the risky step and verifies independently.
            self.app.approvals.approve(approval_id, digest)
            done = self.app.tasks.run(task["id"])
            self.assertEqual(done["state"], "succeeded", done.get("error"))
            self.assertEqual(done["steps"][0]["status"], "succeeded")
            self.assertEqual(done["steps"][0]["attempts"], 1)
            self.assertEqual(done["steps"][0]["approval_id"], approval_id)
            self.assertTrue(done["steps"][0]["verification"]["passed"])
            self.assertEqual(done["steps"][0]["result"]["restart_returncode"], 0)
            self.assertEqual(self.app.approvals.get(approval_id)["status"], "used")

            # Denied approval fails the step; retry requests a fresh approval; cancel stops waiting.
            second = self.app.tasks.create_plan(
                {
                    "name": "restart second",
                    "steps": [
                        {
                            "id": "restart",
                            "capability_id": "service.restart",
                            "args": {"scope": "user", "service": "demo"},
                        }
                    ],
                }
            )
            waiting2 = self.app.tasks.run(second["id"])
            ap2 = waiting2["steps"][0]["approval_id"]
            self.app.approvals.deny(ap2, waiting2["steps"][0]["args_digest"])
            denied = self.app.tasks.run(second["id"])
            self.assertEqual(denied["state"], "failed")
            self.assertIn("denied", denied["error"])
            retry_wait = self.app.tasks.retry(second["id"])
            self.assertEqual(retry_wait["state"], "waiting_approval")
            new_ap = retry_wait["steps"][0]["approval_id"]
            self.assertNotEqual(new_ap, ap2)
            cancelled = self.app.tasks.cancel(second["id"])
            self.assertEqual(cancelled["state"], "cancelled")
            self.assertEqual(cancelled["steps"][0]["status"], "cancelled")
            self.assertEqual(self.app.approvals.get(new_ap)["status"], "pending")

    def test_cancel_running_step_cooperatively(self):
        fakebin = self.tmp / "fakebin"
        fakebin.mkdir()
        write_executable(fakebin / "ffmpeg", SLOW_FFMPEG)
        inp = self.work / "in.mp3"
        inp.write_bytes(b"fake audio")
        out = self.work / "out.opus"
        env = {"PATH": f"{fakebin}:{os.environ.get('PATH', '')}"}
        with mock.patch.dict(os.environ, env, clear=False):
            task = self.app.tasks.create_plan(
                {
                    "name": "slow convert",
                    "steps": [
                        {
                            "id": "convert",
                            "capability_id": "media.convert",
                            "args": {
                                "input": str(inp),
                                "format": "opus",
                                "output": str(out),
                            },
                        }
                    ],
                }
            )
            task_id = task["id"]
            outcome = {}

            def run_worker():
                worker_app = SakuraApp.create(
                    paths=self.app.paths, config=default_config()
                )
                try:
                    outcome["task"] = worker_app.tasks.run(task_id)
                except Exception as exc:  # pragma: no cover - diagnostic
                    outcome["error"] = exc
                finally:
                    worker_app.close()

            thread = threading.Thread(target=run_worker)
            thread.start()
            deadline = time.time() + 5
            while time.time() < deadline:
                current = self.app.tasks.get(task_id)
                if current["state"] == "running" and current["steps"][0]["status"] == "running":
                    break
                time.sleep(0.05)
            else:
                thread.join(timeout=2)
                self.fail(f"task did not start running: {self.app.tasks.get(task_id)}")
            cancelling = self.app.tasks.cancel(task_id)
            self.assertTrue(cancelling["cancel_requested"])
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertNotIn("error", outcome)
            final = self.app.tasks.get(task_id)
            self.assertEqual(final["state"], "cancelled")
            self.assertEqual(final["steps"][0]["status"], "cancelled")
            self.assertEqual(final["steps"][0]["error"], "cancelled")
            self.assertFalse(out.exists())


class TaskCliGatewayTests(TaskTestBase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.tmp / "cli-home")
        self.env["SAKURA_CONFIG"] = str(self.tmp / "cli-home" / "config.toml")

    def run_cli(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.work),
            input=input_text,
            text=True,
            capture_output=True,
            timeout=20,
        )

    def write_plan(self, name="plan.json", plan=None):
        path = self.tmp / name
        path.write_text(json.dumps(plan or self.plan_two()), encoding="utf-8")
        return path

    def test_cli_task_lifecycle_retry_and_approval_exit(self):
        plan_path = self.write_plan()
        res = self.run_cli("tasks", "create", "--plan", str(plan_path), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        task = json.loads(res.stdout)
        task_id = task["id"]
        self.assertEqual(task["state"], "queued")
        res = self.run_cli("tasks", "run", task_id, "--max-steps", "1", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        partial = json.loads(res.stdout)
        self.assertEqual(partial["state"], "queued")
        self.assertEqual(partial["progress"]["completed"], 1)
        res = self.run_cli("tasks", "run", task_id, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        done = json.loads(res.stdout)
        self.assertEqual(done["state"], "succeeded")
        self.assertEqual(done["progress"]["completed"], 2)
        res = self.run_cli("tasks", "show", task_id, "--json")
        self.assertEqual(json.loads(res.stdout)["state"], "succeeded")
        res = self.run_cli("tasks", "list", "--json")
        self.assertEqual([t["id"] for t in json.loads(res.stdout)], [task_id])
        res = self.run_cli("tasks", "delete", task_id, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["deleted"])
        res = self.run_cli("tasks", "show", task_id, "--json")
        self.assertEqual(res.returncode, 1)

        # Failed step exits 1 and retry resumes from the failed checkpoint.
        vanishing = self.tmp / "cli-vanish"
        vanishing.mkdir()
        (vanishing / "x.pdf").write_bytes(b"%PDF")
        fail_plan = {
            "name": "vanishing cli",
            "steps": [
                {
                    "id": "first",
                    "capability_id": "files.search",
                    "args": {"root": str(vanishing), "extensions": ["pdf"]},
                },
                {
                    "id": "second",
                    "capability_id": "files.search",
                    "args": {"root": str(self.work), "extensions": ["txt"]},
                },
            ],
        }
        failing = json.loads(
            self.run_cli(
                "tasks", "create", "--plan", str(self.write_plan("fail.json", fail_plan)), "--json"
            ).stdout
        )
        for child in vanishing.iterdir():
            child.unlink()
        vanishing.rmdir()
        res = self.run_cli("tasks", "run", failing["id"], "--json")
        self.assertEqual(res.returncode, 1)
        self.assertEqual(json.loads(res.stdout)["state"], "failed")
        vanishing.mkdir()
        (vanishing / "x.pdf").write_bytes(b"%PDF")
        res = self.run_cli("tasks", "retry", failing["id"], "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        retried = json.loads(res.stdout)
        self.assertEqual(retried["state"], "succeeded")
        self.assertEqual(retried["steps"][0]["attempts"], 2)

        # Waiting-approval tasks exit 2 with the exact approval id/digest.
        approval_plan = {
            "name": "needs approval",
            "steps": [
                {
                    "id": "restart",
                    "capability_id": "service.restart",
                    "args": {"scope": "user", "service": "demo"},
                }
            ],
        }
        waiting_task = json.loads(
            self.run_cli(
                "tasks",
                "create",
                "--plan",
                str(self.write_plan("approval.json", approval_plan)),
                "--json",
            ).stdout
        )
        res = self.run_cli("tasks", "run", waiting_task["id"], "--json")
        self.assertEqual(res.returncode, 2, res.stderr)
        waiting = json.loads(res.stdout)
        self.assertEqual(waiting["state"], "waiting_approval")
        self.assertTrue(waiting["steps"][0]["approval_id"].startswith("apr_"))
        self.assertEqual(len(waiting["steps"][0]["args_digest"]), 64)
        res = self.run_cli("tasks", "cancel", waiting_task["id"], "--json")
        self.assertTrue(json.loads(res.stdout)["cancel_requested"])
        self.assertEqual(json.loads(res.stdout)["state"], "cancelled")

        # Pause blocks run; resume continues; cancel stops.
        pausable = json.loads(
            self.run_cli(
                "tasks", "create", "--plan", str(self.write_plan("pause.json")), "--json"
            ).stdout
        )
        res = self.run_cli("tasks", "pause", pausable["id"], "--json")
        self.assertEqual(json.loads(res.stdout)["state"], "paused")
        res = self.run_cli("tasks", "run", pausable["id"], "--json")
        self.assertEqual(res.returncode, 1)
        self.assertIn("paused", res.stderr)
        res = self.run_cli("tasks", "resume", pausable["id"], "--max-steps", "1", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["state"], "queued")
        res = self.run_cli("tasks", "cancel", pausable["id"], "--json")
        self.assertEqual(json.loads(res.stdout)["state"], "cancelled")

        # Invalid plan fails atomically.
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        res = self.run_cli("tasks", "create", "--plan", str(bad))
        self.assertEqual(res.returncode, 1)
        self.assertIn("error:", res.stderr)

    def test_gateway_tasks_commands(self):
        task = self.app.tasks.create_plan(self.plan_two())
        task_id = task["id"]
        leftover = self.app.tasks.create_plan(self.plan_two())
        lines = iter(
            [
                "tasks list",
                f"tasks show {task_id}",
                f"tasks run {task_id}",
                f"tasks pause {leftover['id']}",
                f"tasks resume {leftover['id']} --max-steps 1",
                f"tasks cancel {leftover['id']}",
                "tasks show missing",
                "quit",
            ]
        )
        output = []
        gw = Gateway(
            self.app,
            input_fn=lambda prompt="": next(lines),
            output_fn=output.append,
            interactive=False,
        )
        self.assertEqual(gw.run(), 0)
        combined = "\n".join(output)
        self.assertIn(task_id, combined)
        self.assertIn("queued", combined)
        self.assertIn("succeeded", combined)
        self.assertIn("2/2", combined)
        self.assertIn("paused", combined)
        self.assertIn("cancelled", combined)
        self.assertIn("task not found: missing", combined)


if __name__ == "__main__":
    unittest.main()
