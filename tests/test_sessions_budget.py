import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from support import make_app, write_executable

from sakura.app import SakuraApp
from sakura.config import ConfigError, ROLE_NAMES, config_from_dict, default_config
from sakura.gateway import Gateway
from sakura.jobs import JobError
from sakura.tasks import TaskError

REPO = Path(__file__).resolve().parents[1]

FAKE_SYSTEMCTL = """#!/usr/bin/env python3
import os, pathlib, sys
state = pathlib.Path(os.environ["FAKE_SYSTEMCTL_STATE"])
calls = pathlib.Path(os.environ["FAKE_SYSTEMCTL_CALLS"])
with calls.open("a") as fh:
    fh.write("call\\n")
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
    print("active" if active else "inactive")
    sys.exit(0 if active else 3)
if cmd == "restart":
    state.write_text("active")
    print("restarted")
    sys.exit(0)
sys.exit(2)
"""


class PlannerServer:
    def __init__(self, responder, models=("model-a",)):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, payload):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path.endswith("/models"):
                    self._send({"data": [{"id": model} for model in models]})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append(body)
                self._send(responder(body, len(outer.requests)))

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def chat_text(text):
    return {
        "choices": [
            {"message": {"content": text}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 2, "completion_tokens": 1},
    }


def tool_call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def chat_tools(calls):
    return {
        "choices": [
            {
                "message": {"content": "", "tool_calls": calls},
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 2, "completion_tokens": 1},
    }


def planner_config(base_url):
    return config_from_dict(
        {
            "models": {
                "providers": {
                    "fake-local": {
                        "type": "openai_compatible",
                        "base_url": base_url,
                        "locality": "local",
                        "timeout_s": 3.0,
                    }
                },
                "catalog": {
                    "model-a": {
                        "provider": "fake-local",
                        "model": "model-a",
                        "context_length": 4096,
                        "context_extended": 8192,
                    }
                },
                "roles": {role: "model-a" for role in ROLE_NAMES},
            }
        }
    )


class SessionTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "one.pdf").write_bytes(b"%PDF")
        (self.work / "two.txt").write_text("hello", encoding="utf-8")
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def second_app(self, *, config=None, session_name=None):
        app = SakuraApp.create(
            paths=self.app.paths,
            config=config or default_config(),
            session_name=session_name,
        )
        self.addCleanup(app.close)
        return app

    def plan_two(self):
        return {
            "name": "two searches",
            "steps": [
                {
                    "id": "pdfs",
                    "capability_id": "files.search",
                    "args": {"root": str(self.work), "extensions": ["pdf"]},
                },
                {
                    "id": "txts",
                    "capability_id": "files.search",
                    "args": {"root": str(self.work), "extensions": ["txt"]},
                },
            ],
        }


class PersistentSessionTests(SessionTestBase):
    def test_session_persistence_usage_reset_and_lifecycle(self):
        session = self.app.sessions.create(
            "work",
            allowed_capabilities=["files.search", "system.status"],
            max_model_calls_per_ask=1,
            max_tool_calls_per_ask=2,
            max_mutating_calls_per_ask=1,
            max_task_calls=1,
            rate_window_seconds=60,
            max_tool_calls_per_window=5,
        )
        self.assertEqual(session["name"], "work")
        self.assertEqual(session["allowed_capabilities"], ["files.search", "system.status"])
        self.assertEqual(self.app.sessions.current_name(), "work")
        result = self.app.executor.execute("files.search", {"root": str(self.work)})
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(self.app.sessions.get("work")["usage"]["tool_calls"], 1)

        self.app.close()
        restarted = self.second_app()
        self.assertEqual(restarted.sessions.current_name(), "work")
        persisted = restarted.sessions.get("work")
        self.assertEqual(persisted["allowed_capabilities"], ["files.search", "system.status"])
        self.assertEqual(persisted["max_tool_calls_per_ask"], 2)
        self.assertEqual(persisted["max_task_calls"], 1)
        self.assertEqual(persisted["usage"]["tool_calls"], 1)
        reset = restarted.sessions.reset()
        self.assertEqual(reset["usage"]["tool_calls"], 0)
        self.assertEqual(reset["max_tool_calls_per_ask"], 2)
        self.assertEqual(reset["allowed_capabilities"], ["files.search", "system.status"])
        # Restart validates explicit selection and stop clears the persistent pointer.
        bad_app = SakuraApp.create(
            paths=self.app.paths, config=default_config(), session_name="missing"
        )
        self.addCleanup(bad_app.close)
        with self.assertRaises(Exception):
            bad_app.sessions.current_name()
        restarted.sessions.set_current(None)
        self.assertIsNone(restarted.sessions.current())
        self.assertFalse(restarted.sessions.list()[0]["current"])
        restarted.sessions.set_current("work")
        self.assertEqual(restarted.sessions.current_name(), "work")
        self.assertTrue(restarted.sessions.delete("work"))
        self.assertIsNone(restarted.sessions.current_name())
        with self.assertRaises(Exception):
            restarted.sessions.get("work")

    def test_config_session_defaults_and_validation(self):
        defaults = default_config().session_defaults
        self.assertEqual(defaults["allow_capabilities"], [])
        self.assertEqual(defaults["max_tool_calls_per_ask"], 0)
        self.assertEqual(defaults["rate_window_seconds"], 60)
        with self.assertRaises(ConfigError):
            config_from_dict({"session": {"max_tool_calls_per_ask": -1}})
        with self.assertRaises(ConfigError):
            config_from_dict({"session": {"rate_window_seconds": 0}})
        with self.assertRaises(ConfigError):
            config_from_dict({"session": {"allow_capabilities": "files.search"}})
        custom = config_from_dict(
            {
                "session": {
                    "allow_capabilities": ["files.search"],
                    "max_tool_calls_per_ask": 2,
                    "rate_window_seconds": 30,
                }
            }
        )
        self.assertEqual(custom.session_defaults["allow_capabilities"], ["files.search"])
        self.assertEqual(custom.session_defaults["max_tool_calls_per_ask"], 2)
        self.assertEqual(custom.to_dict()["session"]["rate_window_seconds"], 30)


class SessionCeilingTests(SessionTestBase):
    def test_capability_ceiling_all_actions_preview_audit_and_planner_filter(self):
        self.app.sessions.create("restricted", allowed_capabilities=["files.search"])
        ok = self.app.executor.execute("files.search", {"root": str(self.work)})
        self.assertEqual(ok.status, "succeeded")
        denied = self.app.executor.execute("system.status", {})
        self.assertEqual(denied.status, "capability_not_allowed")
        self.assertIn("not allowed by session ceiling", denied.error)
        self.assertIsNotNone(denied.audit_id)
        row = self.app.db.conn.execute(
            "SELECT status, policy_decision, details_json FROM execution_records WHERE id=?",
            (denied.audit_id,),
        ).fetchone()
        self.assertEqual((row["status"], row["policy_decision"]), ("capability_not_allowed", "deny"))
        self.assertIn('"stage": "session"', row["details_json"])
        preview = self.app.executor.execute("system.status", {}, dry_run=True)
        self.assertEqual(preview.status, "capability_not_allowed")
        self.assertEqual(self.app.sessions.get("restricted")["usage"]["tool_calls"], 1)
        self.assertTrue(self.app.audit.verify_chain()["ok"])

        # Model tools are filtered to session-allowed capabilities.
        server = PlannerServer(
            lambda body, n: (
                chat_tools([tool_call("c1", "cap_system__status", {})])
                if n == 1
                else chat_text("done")
            )
        )
        self.addCleanup(server.close)
        planner_dir = self.tmp / "planner-app"
        planner_dir.mkdir()
        planner_app = make_app(planner_dir, config=planner_config(server.base_url))
        self.addCleanup(planner_app.close)
        planner_app.sessions.create("restricted", allowed_capabilities=["files.search"])
        result = planner_app.planner.ask("check", save=True)
        tool_names = {
            tool["function"]["name"] for tool in server.requests[0].get("tools", [])
        }
        self.assertIn("cap_files__search", tool_names)
        self.assertNotIn("cap_system__status", tool_names)
        self.assertEqual(result.steps[0]["status"], "capability_not_allowed")
        denied_records = planner_app.db.conn.execute(
            "SELECT COUNT(*) FROM execution_records WHERE status='capability_not_allowed'"
        ).fetchone()[0]
        self.assertEqual(denied_records, 1)
        self.assertTrue(planner_app.audit.verify_chain()["ok"])

    def test_mutating_calls_budget_counts_only_after_approval_and_execution(self):
        fakebin = self.tmp / "fakebin"
        fakebin.mkdir()
        write_executable(fakebin / "systemctl", FAKE_SYSTEMCTL)
        state_file = self.tmp / "state"
        calls_file = self.tmp / "calls"
        env = {
            "PATH": f"{fakebin}:{os.environ.get('PATH', '')}",
            "FAKE_SYSTEMCTL_STATE": str(state_file),
            "FAKE_SYSTEMCTL_CALLS": str(calls_file),
        }
        self.app.sessions.create(
            "mutating",
            allowed_capabilities=["service.restart"],
            max_mutating_calls_per_ask=1,
        )
        runtime = self.app.sessions.runtime_for_ask()
        approvals = []

        def approve(payload):
            approvals.append(payload.get("approval_id"))
            return True

        with mock.patch.dict(os.environ, env, clear=False):
            first = self.app.executor.execute(
                "service.restart",
                {"scope": "user", "service": "demo"},
                actor="user",
                source="cli",
                interactive_approver=approve,
                session=runtime,
            )
            second = self.app.executor.execute(
                "service.restart",
                {"scope": "user", "service": "demo"},
                actor="user",
                source="cli",
                interactive_approver=approve,
                session=runtime,
            )
        self.assertEqual(first.status, "succeeded", first.error)
        self.assertEqual(second.status, "budget_exceeded")
        self.assertIn("per-ask mutating call budget exceeded", second.error)
        self.assertEqual(len(approvals), 1)
        self.assertEqual(len(calls_file.read_text().splitlines()), 2)  # restart + verify
        self.assertEqual(self.app.sessions.get("mutating")["usage"]["mutating_calls"], 1)
        self.assertEqual(self.app.sessions.get("mutating")["usage"]["tool_calls"], 1)
        self.assertTrue(self.app.audit.verify_chain()["ok"])


class SessionBudgetRateTests(SessionTestBase):
    def test_model_call_per_ask_budget_and_persistence(self):
        server = PlannerServer(
            lambda body, n: chat_tools(
                [tool_call(f"c{n}", "cap_files__search", {"root": str(self.work)})]
            )
        )
        self.addCleanup(server.close)
        app = make_app(self.tmp, config=planner_config(server.base_url))
        self.addCleanup(app.close)
        app.sessions.create(
            "one-model",
            allowed_capabilities=["files.search"],
            max_model_calls_per_ask=1,
        )
        old_cwd = os.getcwd()
        os.chdir(self.work)
        try:
            result = app.planner.ask("find files", save=True)
        finally:
            os.chdir(old_cwd)
        self.assertEqual(result.status, "budget_exceeded")
        self.assertIn("per-ask model call budget exceeded", result.error)
        self.assertEqual(len(server.requests), 1)
        self.assertEqual(len(result.steps), 1)
        self.assertEqual(result.steps[0]["status"], "succeeded")
        messages = app.conversations.get_messages(result.conversation_id)
        self.assertEqual([m["role"] for m in messages], ["user"])
        usage = app.sessions.get("one-model")["usage"]
        self.assertEqual(usage["model_calls"], 1)
        self.assertEqual(usage["tool_calls"], 1)
        row = app.db.conn.execute(
            "SELECT status, error FROM model_calls ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual(row["status"], "budget_exceeded")
        # A new ask gets a fresh per-ask budget (persistent session usage still counts).
        app.db.conn.execute(
            "UPDATE session_rate_events SET ts = ts - 3600"
        )
        app.db.conn.commit()
        # Next response would ask for a tool again, still one model call then budget exceeded,
        # proving the budget itself resets per ask rather than being globally stuck.
        old_cwd = os.getcwd()
        os.chdir(self.work)
        try:
            second = app.planner.ask("find again", save=False)
        finally:
            os.chdir(old_cwd)
        self.assertEqual(second.status, "budget_exceeded")
        self.assertEqual(len(second.steps), 1)
        self.assertEqual(second.steps[0]["status"], "succeeded")
        self.assertEqual(len(server.requests), 2)
        usage = app.sessions.get("one-model")["usage"]
        self.assertEqual(usage["model_calls"], 2)
        self.assertEqual(usage["tool_calls"], 2)
        self.assertTrue(app.audit.verify_chain()["ok"])

    def test_per_ask_tool_budget_blocks_second_tool_call(self):
        server = PlannerServer(
            lambda body, n: (
                chat_tools(
                    [
                        tool_call("c1", "cap_files__search", {"root": str(self.work)}),
                        tool_call("c2", "cap_files__search", {"root": str(self.work)}),
                    ]
                )
                if n == 1
                else chat_text("done")
            )
        )
        self.addCleanup(server.close)
        app = make_app(self.tmp, config=planner_config(server.base_url))
        self.addCleanup(app.close)
        app.sessions.create(
            "one-tool",
            allowed_capabilities=["files.search"],
            max_tool_calls_per_ask=1,
        )
        old_cwd = os.getcwd()
        os.chdir(self.work)
        try:
            result = app.planner.ask("find files", save=False)
        finally:
            os.chdir(old_cwd)
        step_statuses = [step["status"] for step in result.steps]
        self.assertEqual(step_statuses, ["succeeded", "budget_exceeded"])
        self.assertEqual(app.sessions.get("one-tool")["usage"]["tool_calls"], 1)
        records = app.db.conn.execute(
            "SELECT status, COUNT(*) FROM execution_records WHERE capability_id='files.search' GROUP BY status"
        ).fetchall()
        counts = {row["status"]: row[1] for row in records}
        self.assertEqual(counts, {"succeeded": 1, "budget_exceeded": 1})
        self.assertTrue(app.audit.verify_chain()["ok"])

    def test_session_rate_limits_persist_expire_and_reset(self):
        self.app.sessions.create(
            "limited",
            allowed_capabilities=["files.search"],
            rate_window_seconds=60,
            max_tool_calls_per_window=1,
            max_model_calls_per_window=1,
        )
        first = self.app.executor.execute("files.search", {"root": str(self.work)})
        self.assertEqual(first.status, "succeeded")
        second = self.app.executor.execute("files.search", {"root": str(self.work)})
        self.assertEqual(second.status, "rate_limited")
        self.assertIn("rate limit exceeded", second.error)
        self.assertEqual(self.app.sessions.get("limited")["usage"]["tool_calls"], 1)

        restarted = self.second_app()
        persisted = restarted.executor.execute("files.search", {"root": str(self.work)})
        self.assertEqual(persisted.status, "rate_limited")
        # Sliding window expiry: age events past window.
        restarted.db.conn.execute(
            "UPDATE session_rate_events SET ts = ts - 120"
        )
        restarted.db.conn.commit()
        after_window = restarted.executor.execute("files.search", {"root": str(self.work)})
        self.assertEqual(after_window.status, "succeeded")
        # Fill window again and reset explicitly.
        restarted.executor.execute("files.search", {"root": str(self.work)})
        self.assertEqual(
            restarted.executor.execute("files.search", {"root": str(self.work)}).status,
            "rate_limited",
        )
        reset = restarted.sessions.reset("limited")
        self.assertEqual(reset["usage"]["tool_calls"], 0)
        self.assertEqual(reset["rate_window_usage"]["tool"], 0)
        self.assertEqual(
            restarted.executor.execute("files.search", {"root": str(self.work)}).status,
            "succeeded",
        )
        # Model call rate limit persists and blocks before provider invocation.
        server = PlannerServer(lambda body, n: chat_text("ok"))
        self.addCleanup(server.close)
        planner_app = make_app(self.tmp, config=planner_config(server.base_url))
        self.addCleanup(planner_app.close)
        planner_app.sessions.create(
            "model-rate",
            rate_window_seconds=60,
            max_model_calls_per_window=1,
        )
        first_plan = planner_app.planner.ask("hello", save=False)
        self.assertEqual(first_plan.status, "succeeded", first_plan.error)
        second_plan = planner_app.planner.ask("hello again", save=False)
        self.assertEqual(second_plan.status, "rate_limited")
        self.assertIn("model call rate limit exceeded", second_plan.error)
        self.assertEqual(len(server.requests), 1)
        planner_app.sessions.reset("model-rate")
        third_plan = planner_app.planner.ask("hello third", save=False)
        self.assertEqual(third_plan.status, "succeeded", third_plan.error)
        self.assertEqual(len(server.requests), 2)
        self.assertTrue(planner_app.audit.verify_chain()["ok"])


class SessionInheritanceTests(SessionTestBase):
    def test_task_inherits_ceiling_and_persistent_call_budget_across_retries(self):
        self.app.sessions.create(
            "task-session",
            allowed_capabilities=["files.search"],
            max_task_calls=1,
        )
        with self.assertRaises(TaskError):
            self.app.tasks.create_plan(
                {
                    "steps": [
                        {
                            "id": "status",
                            "capability_id": "system.status",
                            "args": {},
                        }
                    ]
                }
            )
        task = self.app.tasks.create_plan(self.plan_two())
        task_id = task["id"]
        self.assertEqual(
            task["session_snapshot"],
            {
                "source_session": "task-session",
                "allowed_capabilities": ["files.search"],
                "max_task_calls": 1,
            },
        )
        # Stop the current session: the task snapshot still carries ceiling and budget.
        self.app.sessions.set_current(None)
        result = self.app.tasks.run(task_id)
        self.assertEqual(result["state"], "failed")
        self.assertIn("durable task call budget exceeded", result["error"])
        self.assertEqual(result["steps"][0]["status"], "succeeded")
        self.assertEqual(result["steps"][1]["status"], "failed")
        self.assertEqual(result["calls_used"], 1)
        denied = self.app.db.conn.execute(
            "SELECT COUNT(*) FROM execution_records WHERE status='budget_exceeded'"
        ).fetchone()[0]
        self.assertEqual(denied, 1)
        # Retry cannot evade the task budget (calls_used persists); resetting session
        # usage also does not reset task call budget.
        self.app.sessions.reset("task-session")
        retried = self.app.tasks.retry(task_id)
        self.assertEqual(retried["state"], "failed")
        self.assertIn("durable task call budget exceeded", retried["error"])
        self.assertEqual(retried["calls_used"], 1)
        self.assertTrue(self.app.audit.verify_chain()["ok"])

    def test_job_inherits_session_ceiling_and_counts_source_session_usage(self):
        self.app.sessions.create("job-session", allowed_capabilities=["files.search"])
        good = self.app.jobs.submit_capability(
            "files.search", {"root": str(self.work), "extensions": ["pdf"]}
        )
        self.assertEqual(
            good["payload"]["_session_snapshot"]["allowed_capabilities"],
            ["files.search"],
        )
        with self.assertRaises(JobError):
            self.app.jobs.submit_capability("system.status", {})
        with self.assertRaises(JobError):
            self.app.jobs.submit_command(
                [sys.executable, "-c", "print('x')"],
                [sys.executable, "-c", "import sys; sys.exit(0)"],
            )
        # Stop session; the job's snapshot still enforces the ceiling.
        self.app.sessions.set_current(None)
        outcome = self.app.jobs.run_once()
        self.assertEqual(outcome["id"], good["id"])
        self.assertEqual(outcome["state"], "succeeded", outcome.get("error"))
        self.assertTrue(outcome["verification"]["passed"])
        source_usage = self.app.sessions.get("job-session")["usage"]
        self.assertEqual(source_usage["tool_calls"], 1)
        # A second session cannot widen a job snapshot (intersection with current).
        other = self.app.sessions.create(
            "other-session", allowed_capabilities=["system.status"]
        )
        # Job created under current other-session lacks files.search, so rejected.
        with self.assertRaises(JobError):
            self.app.jobs.submit_capability("files.search", {"root": str(self.work)})
        self.assertEqual(other["name"], "other-session")
        self.assertTrue(self.app.audit.verify_chain()["ok"])


class SessionCliGatewayTests(SessionTestBase):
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

    def run_cli(self, *args, env_extra=None):
        env = dict(self.env)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=env,
            cwd=str(self.work),
            text=True,
            capture_output=True,
            timeout=20,
        )

    def test_cli_persistent_session_commands_and_selection(self):
        res = self.run_cli("session", "status", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"current": None, "session": None})
        res = self.run_cli(
            "session",
            "start",
            "work",
            "--allow-capability",
            "files.search",
            "--max-model-calls",
            "1",
            "--max-tool-calls",
            "2",
            "--max-mutating-calls",
            "1",
            "--max-task-calls",
            "1",
            "--rate-window-seconds",
            "60",
            "--rate-tool-calls",
            "1",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        work = json.loads(res.stdout)
        self.assertEqual(work["name"], "work")
        self.assertEqual(work["allowed_capabilities"], ["files.search"])
        self.assertEqual(work["max_tool_calls_per_ask"], 2)
        self.assertEqual(work["max_task_calls"], 1)
        res = self.run_cli("session", "status", "--json")
        status = json.loads(res.stdout)
        self.assertEqual(status["current"], "work")
        self.assertEqual(status["session"]["name"], "work")
        res = self.run_cli("session", "list", "--json")
        listed = json.loads(res.stdout)
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]["current"])

        res = self.run_cli(
            "do", "files.search", "--args", json.dumps({"root": str(self.work)}), "--json"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "succeeded")
        res = self.run_cli(
            "do", "files.search", "--args", json.dumps({"root": str(self.work)}), "--json"
        )
        self.assertEqual(res.returncode, 1)
        self.assertEqual(json.loads(res.stdout)["status"], "rate_limited")
        res = self.run_cli(
            "do", "system.status", "--args", "{}", "--json"
        )
        self.assertEqual(json.loads(res.stdout)["status"], "capability_not_allowed")

        # Second named session selected per invocation with --session/env, not current.
        res = self.run_cli(
            "session",
            "start",
            "spectator",
            "--allow-capability",
            "system.status",
            "--no-use",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("session", "status", "--json")
        self.assertEqual(json.loads(res.stdout)["current"], "work")
        res = self.run_cli(
            "--session",
            "spectator",
            "do",
            "system.status",
            "--args",
            "{}",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "succeeded")
        res = self.run_cli(
            "do", "system.status", "--args", "{}", "--json",
            env_extra={"SAKURA_SESSION": "spectator"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "succeeded")
        res = self.run_cli("--session", "missing", "do", "files.search", "--json")
        self.assertEqual(res.returncode, 1)
        self.assertIn("session not found", res.stderr)

        res = self.run_cli("session", "reset", "work", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["usage"]["tool_calls"], 0)
        res = self.run_cli(
            "do", "files.search", "--args", json.dumps({"root": str(self.work)}), "--json"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("session", "stop", "--json")
        self.assertEqual(json.loads(res.stdout), {"current": None})
        res = self.run_cli("session", "status")
        self.assertIn("No session active", res.stdout)
        res = self.run_cli("session", "use", "work", "--json")
        self.assertEqual(json.loads(res.stdout)["name"], "work")
        res = self.run_cli("session", "delete", "work", "--json")
        self.assertTrue(json.loads(res.stdout)["deleted"])
        res = self.run_cli("session", "use", "work", "--json")
        self.assertEqual(res.returncode, 1)
        # Invalid session definitions fail cleanly.
        res = self.run_cli("session", "start", "bad", "--allow-capability", "nope")
        self.assertEqual(res.returncode, 1)
        res = self.run_cli("session", "start", "bad", "--max-tool-calls", "-1")
        self.assertEqual(res.returncode, 1)

    def test_cli_session_start_uses_config_defaults(self):
        config_path = Path(self.env["SAKURA_CONFIG"])
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            """
[session]
allow_capabilities = ["files.search"]
max_model_calls_per_ask = 2
max_tool_calls_per_ask = 3
max_mutating_calls_per_ask = 1
max_task_calls = 4
rate_window_seconds = 30
max_model_calls_per_window = 5
max_tool_calls_per_window = 6
max_mutating_calls_per_window = 2
""",
            encoding="utf-8",
        )
        res = self.run_cli("session", "start", "cfg", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["allowed_capabilities"], ["files.search"])
        self.assertEqual(data["max_model_calls_per_ask"], 2)
        self.assertEqual(data["rate_window_seconds"], 30)
        self.assertEqual(data["max_tool_calls_per_window"], 6)

    def test_gateway_session_view(self):
        self.app.sessions.create("visible", allowed_capabilities=["files.search"])
        lines = iter(["session", "session list", "quit"])
        output = []
        gw = Gateway(
            self.app,
            input_fn=lambda prompt="": next(lines),
            output_fn=output.append,
            interactive=False,
        )
        self.assertEqual(gw.run(), 0)
        text = "\n".join(output)
        self.assertIn("provenance: local persistent session store", text)
        self.assertIn("session: visible", text)
        self.assertIn("allowed capabilities: files.search", text)
        self.assertIn("usage: model_calls=0", text)


if __name__ == "__main__":
    unittest.main()
