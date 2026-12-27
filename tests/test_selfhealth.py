import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from support import make_app, make_config, never_woken

from sakura.instant import answer_now
from sakura.selfhealth import collect_pa_health, health_lines

REPO = Path(__file__).resolve().parents[1]


class HealthModelServer:
    def __init__(self, model: str = "model-a"):
        self.model = model
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                outer.requests.append(self.path)
                if self.path.endswith("/models"):
                    raw = json.dumps({"data": [{"id": outer.model}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_response(404)
                    self.end_headers()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def systemd_show(stdout: str = "LoadState=loaded\nActiveState=active\nSubState=waiting\nUnitFileState=enabled\n", returncode: int = 0):
    def runner(argv):
        return subprocess.CompletedProcess(argv, returncode, stdout if returncode == 0 else "", "" if returncode == 0 else "systemctl: failed\n")
    return runner


class SelfHealthCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.systemd_dir = self.home / ".config" / "systemd" / "user"
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.sakura_home)
        self.env["SAKURA_CONFIG"] = str(self.sakura_home / "config.toml")
        self.env["SAKURA_SYSTEMD_DIR"] = str(self.systemd_dir)
        self.addCleanup(self._tmp.cleanup)

    def start_server(self):
        server = HealthModelServer()
        self.addCleanup(server.close)
        return server

    def open_app(self, server_url="http://127.0.0.1:1/v1"):
        config = make_config(server_url, model="model-a", provider_id="fake")
        app = make_app(self.tmp, config=config)
        self.addCleanup(app.close)
        return app

    def install_units(self, app):
        app.jobs.install_systemd()
        self.assertTrue((self.systemd_dir / "sakura-jobs.timer").is_file())
        self.assertTrue((self.systemd_dir / "sakura-jobs.service").is_file())

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )


class SelfHealthCollectTests(SelfHealthCase):
    def test_green_with_timer_worker_and_model_servers_then_red_states(self):
        server = self.start_server()
        app = never_woken(self.open_app(server.base_url))
        self.install_units(app)
        runner = systemd_show()
        now = datetime.now(timezone.utc) + timedelta(seconds=2)
        # Before the worker has ever run: red.
        before = collect_pa_health(app, now=now, runner=runner, model_timeout_s=1.0)
        self.assertEqual(before["status"], "red")
        self.assertEqual(before["checks"]["jobs_worker"]["status"], "red")
        self.assertIn("no jobs worker run", before["checks"]["jobs_worker"]["detail"])
        self.assertEqual(before["checks"]["jobs_timer"]["status"], "green")
        self.assertEqual(before["checks"]["model_server"]["status"], "green")
        self.assertEqual(before["checks"]["embedding_server"]["status"], "green")
        # Worker heartbeat makes everything green.
        self.assertEqual(app.jobs.worker(once=True), 0)
        now = datetime.now(timezone.utc) + timedelta(seconds=2)
        green = collect_pa_health(app, now=now, runner=runner, model_timeout_s=1.0)
        self.assertEqual(green["status"], "green", green)
        self.assertTrue(green["ok"])
        self.assertEqual(green["summary"], {"green": 7, "red": 0})
        self.assertEqual(green["checks"]["jobs_worker"]["status"], "green")
        self.assertIsNotNone(green["checks"]["jobs_worker"]["last_seen"])
        self.assertEqual(green["checks"]["model_server"]["model"], "model-a")
        self.assertEqual(green["checks"]["embedding_server"]["model"], "model-a")
        self.assertTrue(green["checks"]["reminders_delivered"]["status"] == "green")
        lines = health_lines(green)
        self.assertIn("PA self-health: GREEN", lines[0])
        self.assertTrue(any(line.startswith("GREEN jobs_timer") for line in lines))
        # Timer missing files -> red.
        (self.systemd_dir / "sakura-jobs.timer").unlink()
        no_timer = collect_pa_health(app, now=now, runner=runner, model_timeout_s=1.0)
        self.assertEqual(no_timer["checks"]["jobs_timer"]["status"], "red")
        self.assertIn("not installed", no_timer["checks"]["jobs_timer"]["detail"])
        self.install_units(app)
        # Inactive timer -> red.
        inactive = collect_pa_health(
            app, now=now,
            runner=systemd_show("LoadState=loaded\nActiveState=inactive\nSubState=dead\nUnitFileState=disabled\n"),
            model_timeout_s=1.0,
        )
        self.assertEqual(inactive["checks"]["jobs_timer"]["status"], "red")
        self.assertIn("not ready", inactive["checks"]["jobs_timer"]["detail"])
        # Stale heartbeat -> red.
        old = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="seconds")
        app.db.conn.execute(
            "UPDATE session_state SET value = ? WHERE key = 'jobs.worker.last_seen'", (old,)
        )
        app.db.conn.commit()
        stale = collect_pa_health(app, now=now, runner=runner, model_timeout_s=1.0)
        self.assertEqual(stale["checks"]["jobs_worker"]["status"], "red")
        self.assertGreater(stale["checks"]["jobs_worker"]["age_seconds"], 180)
        # Unreachable primary/embedding endpoints -> red both.
        dead_server = self.open_app("http://127.0.0.1:1/v1")
        self.install_units(dead_server)
        dead_server.jobs.worker(once=True)
        unreachable = collect_pa_health(
            dead_server, now=datetime.now(timezone.utc) + timedelta(seconds=2),
            runner=runner, model_timeout_s=0.2,
        )
        self.assertEqual(unreachable["checks"]["model_server"]["status"], "red")
        self.assertEqual(unreachable["checks"]["embedding_server"]["status"], "red")
        self.assertIn("unavailable", unreachable["checks"]["model_server"]["detail"])
        self.assertEqual(unreachable["status"], "red")

    def test_overdue_failed_stuck_and_silent_reminder_detection(self):
        server = self.start_server()
        app = self.open_app(server.base_url)
        self.install_units(app)
        runner = systemd_show()
        app.jobs.worker(once=True)
        now = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=2)

        # A reminder due 5 minutes ago but not processed: overdue + silent reminder failure.
        overdue_job = app.jobs.submit_reminder(
            "take medicine", due_at=(now - timedelta(minutes=5)).isoformat(timespec="seconds")
        )
        self.assertEqual(overdue_job["state"], "queued")
        report = collect_pa_health(app, now=now, runner=runner, model_timeout_s=1.0)
        self.assertEqual(report["status"], "red")
        self.assertEqual(report["checks"]["jobs_overdue"]["status"], "red")
        self.assertEqual(report["checks"]["jobs_overdue"]["count"], 1)
        self.assertEqual(report["checks"]["jobs_overdue"]["items"][0]["id"], overdue_job["id"])
        self.assertEqual(report["checks"]["jobs_overdue"]["items"][0]["reason"], "due_not_processed")
        reminders = report["checks"]["reminders_delivered"]
        self.assertEqual(reminders["status"], "red")
        self.assertEqual((reminders["due_count"], reminders["ok_count"]), (1, 0))
        self.assertEqual(reminders["silent_failures"][0]["code"], "reminder_overdue")
        self.assertIn("silent", reminders["detail"])

        # Worker runs it: delivery verified with reminder log + notification.
        self.assertEqual(app.jobs.worker(once=True), 1)
        delivered_job = app.jobs.get(overdue_job["id"])
        self.assertEqual(delivered_job["state"], "succeeded")
        now2 = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=2)
        delivered = collect_pa_health(app, now=now2, runner=runner, model_timeout_s=1.0)
        self.assertEqual(delivered["checks"]["reminders_delivered"]["status"], "green")
        self.assertEqual(delivered["checks"]["reminders_delivered"]["due_count"], 1)
        self.assertEqual(delivered["checks"]["reminders_delivered"]["ok_count"], 1)
        self.assertEqual(delivered["checks"]["jobs_overdue"]["status"], "green")
        self.assertEqual(delivered["status"], "green", delivered)

        # Remove the notification record -> silent notification failure.
        app.db.conn.execute("DELETE FROM notifications WHERE job_id = ?", (overdue_job["id"],))
        app.db.conn.commit()
        missing_notify = collect_pa_health(app, now=now2, runner=runner, model_timeout_s=1.0)
        self.assertEqual(missing_notify["checks"]["reminders_delivered"]["status"], "red")
        self.assertEqual(
            missing_notify["checks"]["reminders_delivered"]["silent_failures"][0]["code"],
            "reminder_not_notified",
        )
        # Remove the reminder log too -> not-delivered failure.
        app.db.conn.execute(
            "DELETE FROM job_logs WHERE job_id = ? AND stream = 'reminder'", (overdue_job["id"],)
        )
        app.db.conn.commit()
        missing_log = collect_pa_health(app, now=now2, runner=runner, model_timeout_s=1.0)
        self.assertEqual(
            missing_log["checks"]["reminders_delivered"]["silent_failures"][0]["code"],
            "reminder_not_delivered",
        )

        # Failing command job shows up in jobs_failed; old failure falls outside lookback.
        failed_job = app.jobs.submit_command(
            ["/bin/false"], ["/bin/true"],
            due_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(timespec="seconds"),
        )
        self.assertEqual(app.jobs.worker(once=True), 1)
        failed = app.jobs.get(failed_job["id"])
        self.assertEqual(failed["state"], "failed")
        after_fail = collect_pa_health(
            app, now=datetime.now(timezone.utc) + timedelta(seconds=2),
            runner=runner, model_timeout_s=1.0, lookback_days=7,
        )
        self.assertEqual(after_fail["checks"]["jobs_failed"]["status"], "red")
        self.assertEqual(after_fail["checks"]["jobs_failed"]["count"], 1)
        self.assertEqual(after_fail["checks"]["jobs_failed"]["items"][0]["id"], failed_job["id"])
        future = datetime.now(timezone.utc) + timedelta(days=9)
        old_failure = collect_pa_health(
            app, now=future, runner=runner, model_timeout_s=1.0, lookback_days=7
        )
        self.assertEqual(old_failure["checks"]["jobs_failed"]["status"], "green")

        # A running job past timeout+grace is flagged stuck.
        running_job = app.jobs.submit_reminder("stuck task", due_at=now2.isoformat(timespec="seconds"))
        old_start = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat(timespec="seconds")
        app.db.conn.execute(
            "UPDATE jobs SET state = 'running', started_at = ?, attempts = 1 WHERE id = ?",
            (old_start, running_job["id"]),
        )
        app.db.conn.commit()
        stuck = collect_pa_health(
            app, now=datetime.now(timezone.utc) + timedelta(seconds=2),
            runner=runner, model_timeout_s=1.0,
        )
        stuck_items = stuck["checks"]["jobs_overdue"]["items"]
        self.assertTrue(any(item["id"] == running_job["id"] and item["reason"] == "running_too_long" for item in stuck_items))
        self.assertTrue(any(
            failure["id"] == running_job["id"] and failure["code"] == "reminder_stuck"
            for failure in stuck["checks"]["reminders_delivered"]["silent_failures"]
        ))


class SelfHealthCliAndCapabilityTests(SelfHealthCase):
    def test_cli_self_health_green_red_and_instant_capability(self):
        server = self.start_server()
        config_path = self.sakura_home / "config.toml"
        config_path.parent.mkdir(parents=True)
        config_path.write_text(
            "[models.providers.fake]\n"
            "type = \"openai_compatible\"\n"
            f"base_url = \"{server.base_url}\"\n"
            "locality = \"local\"\n"
            "timeout_s = 2.0\n\n"
            "[models.catalog.test-model]\n"
            "provider = \"fake\"\n"
            "model = \"model-a\"\n"
            "context_length = 4096\n\n"
            "[models.roles]\n"
            "primary = \"test-model\"\n"
            "coding = \"test-model\"\n"
            "fast = \"test-model\"\n"
            "heavy = \"test-model\"\n"
            "embeddings = \"test-model\"\n"
            "vision = \"test-model\"\n"
            "speech = \"test-model\"\n",
            encoding="utf-8",
        )
        config_path.chmod(0o600)
        # Fake systemctl in PATH for the CLI subprocess.
        fakebin = self.tmp / "fakebin"
        fakebin.mkdir()
        script = fakebin / "systemctl"
        script.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--user\" ] && [ \"$2\" = \"show\" ] && [ \"$3\" = \"sakura-jobs.timer\" ]; then\n"
            "  echo LoadState=loaded\n"
            "  echo ActiveState=active\n"
            "  echo SubState=waiting\n"
            "  echo UnitFileState=enabled\n"
            "  exit 0\n"
            "fi\n"
            "exit 1\n"
        )
        script.chmod(0o755)
        env = dict(self.env)
        env["PATH"] = str(fakebin) + os.pathsep + env.get("PATH", "")
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "jobs", "systemd", "install", "--json"],
            env=env, cwd=str(self.tmp), text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "jobs", "worker", "--once", "--json"],
            env=env, cwd=str(self.tmp), text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "self-health", "--json"],
            env=env, cwd=str(self.tmp), text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["status"], "succeeded")
        self.assertTrue(payload["verification"]["passed"])
        self.assertEqual(payload["output"]["status"], "green", payload["output"])
        self.assertEqual(payload["output"]["summary"], {"green": 7, "red": 0})
        # Queue an overdue reminder -> red, then run worker -> green.
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "jobs", "submit", "--reminder", "test reminder",
             "--at", "2020-01-01T00:00:00+00:00", "--json"],
            env=env, cwd=str(self.tmp), text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "self-health", "--json"],
            env=env, cwd=str(self.tmp), text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(res.returncode, 1)
        red = json.loads(res.stdout)["output"]
        self.assertEqual(red["status"], "red")
        self.assertEqual(red["checks"]["jobs_overdue"]["count"], 1)
        self.assertEqual(red["checks"]["reminders_delivered"]["silent_failures"][0]["code"], "reminder_overdue")
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "self-health"],
            env=env, cwd=str(self.tmp), text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("PA self-health: RED", res.stdout)
        self.assertIn("reminder_overdue", res.stdout)
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "jobs", "worker", "--once", "--json"],
            env=env, cwd=str(self.tmp), text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "self-health", "--json"],
            env=env, cwd=str(self.tmp), text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["output"]["status"], "green")

        # In-process capability/instant with mocked systemctl and fake model endpoint.
        app = self.open_app(server.base_url)
        app.jobs.install_systemd()
        app.jobs.worker(once=True)
        with mock.patch("sakura.selfhealth._systemctl_show", systemd_show()):
            result = app.executor.execute("pa.health", {}, actor="model", source="model")
            self.assertEqual(result.status, "succeeded", result.error)
            self.assertTrue(result.verification["passed"])
            self.assertEqual(result.output["status"], "green", result.output)
            self.assertEqual(result.output["summary"], {"green": 7, "red": 0})
            preview = app.executor.execute("pa.health", {}, dry_run=True)
            self.assertEqual(preview.status, "preview")
            self.assertFalse(preview.preview["mutates"])
            answer = answer_now(app, "is my assistant healthy")
            self.assertIsNotNone(answer)
            self.assertEqual(answer.capability_id, "pa.health")
            self.assertIn("PA self-health: GREEN", answer.answer)
            self.assertTrue(answer.result.verification["passed"])
            self.assertTrue(app.registry.get("pa.health").model_local_only)


if __name__ == "__main__":
    unittest.main()
