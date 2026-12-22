import json
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from support import make_app, make_paths

from sakura.config import config_from_dict, default_config
from sakura.db import Database
from sakura.jobs import JobApprovalRequired, JobError, JobManager, parse_when
from sakura.manifest import PROFILE_SCHEMA, PROFILE_VERSION, load_manifest
from sakura.memory import MEMORY_EXPORT_SCHEMA, MemoryError, MemoryStore
from sakura.app import SakuraApp


class MemoryConversationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.app = make_app(self.tmp)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.app.close)

    def test_memory_crud_fts_edit_delete_export_import(self):
        mem = self.app.memory
        first = mem.add("user", "prefers opus audio files")
        project_path = str((self.tmp / "project").resolve())
        second = mem.add("project", "staging port is 8081", project_path=project_path)
        self.assertEqual(mem.count(), 2)
        self.assertEqual(len(mem.search("opus")), 1)
        self.assertEqual(mem.search("opus")[0]["id"], first["id"])
        self.assertEqual(len(mem.search("opus", scope="project")), 0)
        self.assertEqual(len(mem.search("staging", project_path=project_path)), 1)
        self.assertEqual(len(mem.search("staging", project_path=str(self.tmp / "other"))), 0)
        # Edit updates FTS index (old word stops matching, new word matches).
        mem.edit(first["id"], "prefers flac audio files")
        self.assertEqual(mem.search("opus"), [])
        self.assertEqual(mem.search("flac")[0]["id"], first["id"])
        # Delete removes from FTS.
        self.assertTrue(mem.delete(second["id"]))
        self.assertEqual(mem.search("staging"), [])
        self.assertFalse(mem.delete(second["id"]))
        exported = mem.export_data()
        self.assertEqual(exported["schema_version"], MEMORY_EXPORT_SCHEMA)
        self.assertEqual(len(exported["memories"]), 1)
        out = mem.export_to(self.tmp / "memory.json")
        other = MemoryStore(Database(self.tmp / "other.db"))
        self.assertEqual(other.import_from(out), 1)
        self.assertEqual(other.count(), 1)
        with self.assertRaises(MemoryError):
            other.import_data({"schema_version": "wrong", "memories": []})

    def test_memory_refuses_private_keys_and_project_requires_path(self):
        with self.assertRaises(MemoryError):
            self.app.memory.add("user", "-----BEGIN " + "PRIVATE KEY-----\nabc")
        with self.assertRaises(MemoryError):
            self.app.memory.add("project", "no path")
        with self.assertRaises(MemoryError):
            self.app.memory.add("invalid", "scope")

    def test_conversations_are_separate_from_memory(self):
        cid = self.app.conversations.new_id()
        self.app.conversations.append(cid, "user", "remember that I like tea")
        self.app.conversations.append(cid, "assistant", "noted")
        self.assertEqual(self.app.memory.count(), 0)
        self.assertEqual(self.app.memory.search("tea"), [])
        self.assertEqual(len(self.app.conversations.get_messages(cid)), 2)
        self.assertEqual(len(self.app.conversations.list_conversations()), 1)
        exported = self.app.conversations.export_data()
        self.assertEqual(exported["conversations"][0]["conversation_id"], cid)
        self.assertEqual(self.app.conversations.delete(cid), 2)
        self.assertEqual(self.app.conversations.get_messages(cid), [])


class ManifestTests(unittest.TestCase):
    def _manifest(self, *, version=PROFILE_VERSION):
        return {
            "schema": PROFILE_SCHEMA,
            "schema_version": version,
            "producer": {"tool": "dotfiles-sakura", "version": "test"},
            "machine": {
                "hostname": "testbox",
                "os": {"name": "Linux", "version": "test", "kernel": "test-kernel", "arch": "x86_64"},
            },
            "hardware": {
                "cpu": {"model": "test cpu", "arch": "x86_64", "logical_cpus": 8, "physical_cores": 4},
                "memory": {"total_mib": 30720, "available_mib": 20000, "swap_mib": 0},
                "gpus": [{"vendor": "nvidia", "name": "test gpu", "vram_mib": 8188}],
                "storage": [{"name": "root", "path": "/", "total_gib": 900, "available_gib": 200}],
                "container_runtimes": [],
            },
            "runtimes": {"llama_cpp": {"available": True, "version": "1.2.0"}},
            "tooling": {
                "language_servers": [],
                "formatters": [],
                "linters": [],
                "tests": [],
                "project_tools": [],
            },
            "commands": [
                {
                    "name": "dotfiles",
                    "namespace": "core",
                    "path": "bin/dotfiles",
                    "available": True,
                    "operations": ["doctor", "sakura"],
                    "dependencies": ["bash"],
                    "invocation": "dotfiles <operation> [args]",
                }
            ],
            "gateway_namespaces": [
                {"name": "sysadmin", "alias": "?sysadmin", "skill": "sysadmin", "description": "test"}
            ],
            "inference": {
                "endpoints": [],
                "models": [],
                "roles": {},
                "resource_budget": {
                    "vram_total_mib": 8188,
                    "vram_free_mib": 7000,
                    "ram_total_mib": 30720,
                    "ram_available_mib": 20000,
                },
                "cloud_fallback": False,
                "auto_download_on_shell_start": False,
            },
            "policy": {
                "secrets_omitted": True,
                "encrypted_files_indexed": False,
                "no_shell_sourcing": True,
            },
        }

    def test_valid_absent_malformed_outdated_incompatible_and_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            valid = base / "valid.json"
            valid.write_text(json.dumps(self._manifest()), encoding="utf-8")
            loaded = load_manifest(valid)
            self.assertEqual(loaded.status, "ok", loaded.warnings)
            self.assertTrue(loaded.usable)
            self.assertEqual(loaded.commands()[0]["name"], "dotfiles")

            missing = load_manifest(base / "absent.json")
            self.assertEqual(missing.status, "absent")
            self.assertFalse(missing.usable)

            malformed = base / "bad.json"
            malformed.write_text("{not json", encoding="utf-8")
            self.assertEqual(load_manifest(malformed).status, "invalid")

            outdated = base / "old.json"
            outdated.write_text(json.dumps(self._manifest()), encoding="utf-8")
            old_ts = (datetime.now(timezone.utc) - timedelta(days=90)).timestamp()
            os.utime(outdated, (old_ts, old_ts))
            loaded_old = load_manifest(outdated)
            self.assertEqual(loaded_old.status, "outdated")
            self.assertFalse(loaded_old.usable)

            incompatible = base / "future.json"
            incompatible.write_text(
                json.dumps(self._manifest(version=PROFILE_VERSION + 1)), encoding="utf-8"
            )
            self.assertEqual(load_manifest(incompatible).status, "incompatible")

            secret = self._manifest()
            secret["api_key"] = "should never be accepted"
            secret_path = base / "secret.json"
            secret_path.write_text(json.dumps(secret), encoding="utf-8")
            secret_loaded = load_manifest(secret_path)
            self.assertEqual(secret_loaded.status, "invalid")
            self.assertTrue(any("secret-like" in w for w in secret_loaded.warnings))

            cloud = self._manifest()
            cloud["inference"]["cloud_fallback"] = True
            cloud_path = base / "cloud.json"
            cloud_path.write_text(json.dumps(cloud), encoding="utf-8")
            self.assertEqual(load_manifest(cloud_path).status, "invalid")

            bad_contract = self._manifest()
            del bad_contract["producer"]["tool"]
            bad_contract["inference"]["endpoints"] = {}
            bad_contract_path = base / "bad-contract.json"
            bad_contract_path.write_text(json.dumps(bad_contract), encoding="utf-8")
            self.assertEqual(load_manifest(bad_contract_path).status, "invalid")

            age_like = base / "manifest.json.age"
            age_like.write_bytes(b"encrypted material")
            age_loaded = load_manifest(age_like)
            self.assertEqual(age_loaded.status, "invalid")
            self.assertTrue(any("age-encrypted" in w for w in age_loaded.warnings))

    def test_app_works_with_absent_or_malformed_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(Path(tmp))
            self.addCleanup(app.close)
            self.assertEqual(app.manifest().status, "absent")
            app.paths.manifest_path.parent.mkdir(parents=True, exist_ok=True)
            app.paths.manifest_path.write_text("not json", encoding="utf-8")
            self.assertEqual(app.manifest().status, "invalid")
            result = app.executor.execute("system.status", {}, actor="user", source="deterministic")
            self.assertEqual(result.status, "succeeded")


class JobsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.app = make_app(self.tmp)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.app.close)

    def _second_app(self, config=None):
        return SakuraApp.create(
            paths=self.app.paths,
            config=config or default_config(),
        )

    def test_reminder_persists_across_restart_and_reschedules(self):
        job = self.app.jobs.submit_reminder("stretch", due_at="+1h")
        self.assertEqual(job["state"], "scheduled")
        self.assertIsNone(self.app.jobs.run_once())
        job2 = self.app.jobs.submit_reminder("drink water", due_at=None, interval_seconds=3600)
        processed = self.app.jobs.run_once()
        self.assertIsNotNone(processed)
        self.assertEqual(processed["id"], job2["id"])
        self.assertEqual(processed["state"], "scheduled")
        self.assertEqual(processed["result"]["message"], "drink water")
        self.assertTrue(processed["verification"]["passed"])
        logs = self.app.jobs.logs(job2["id"])
        self.assertTrue(any(l["line"] == "drink water" for l in logs))
        # Persistence: a new app/DB connection sees the jobs.
        self.app.close()
        other = self._second_app()
        self.addCleanup(other.close)
        self.assertEqual(other.jobs.get(job["id"])["state"], "scheduled")
        self.assertEqual(other.jobs.get(job2["id"])["state"], "scheduled")

    def test_capability_job_runs_typed_capability(self):
        work = self.tmp / "work"
        work.mkdir()
        (work / "a.pdf").write_bytes(b"%PDF-1.4")
        job = self.app.jobs.submit_capability(
            "files.search", {"root": str(work), "extensions": ["pdf"]}
        )
        self.assertEqual(job["state"], "queued")
        result = self.app.jobs.run_once()
        self.assertEqual(result["state"], "succeeded", result.get("error"))
        self.assertTrue(result["verification"]["passed"])
        self.assertEqual(result["result"]["total"], 1)

    def test_privileged_capability_job_requires_approval(self):
        with self.assertRaises(JobApprovalRequired) as ctx:
            self.app.jobs.submit_capability("service.restart", {"service": "nginx"})
        pending_id = ctx.exception.approval_id
        digest = ctx.exception.digest
        self.app.approvals.approve(pending_id, digest)
        job = self.app.jobs.submit_capability(
            "service.restart", {"service": "nginx"}, approval_id=pending_id
        )
        self.assertEqual(job["state"], "queued")
        self.assertEqual(job["payload"]["approval_id"], pending_id)

    def test_command_job_requires_independent_verification(self):
        with self.assertRaises(JobError):
            self.app.jobs.submit_command([sys.executable, "-c", "print('x')"], [])
        job = self.app.jobs.submit_command(
            [sys.executable, "-c", "print('ran')"],
            [sys.executable, "-c", "import sys; print('verify failed'); sys.exit(1)"],
        )
        result = self.app.jobs.run_once()
        self.assertEqual(result["id"], job["id"])
        self.assertEqual(result["state"], "verification_failed")
        self.assertEqual(result["exit_code"], 0)
        self.assertFalse(result["verification"]["passed"])
        logs = self.app.jobs.logs(job["id"])
        streams = {line["stream"] for line in logs}
        self.assertIn("stdout", streams)
        self.assertIn("verify-stdout", streams)
        self.assertTrue(any(line["line"] == "ran" for line in logs))

        ok_job = self.app.jobs.submit_command(
            [sys.executable, "-c", "print('ok')"],
            [sys.executable, "-c", "import sys; sys.exit(0)"],
        )
        ok = self.app.jobs.run_once()
        self.assertEqual(ok["id"], ok_job["id"])
        self.assertEqual(ok["state"], "succeeded", ok.get("error"))
        self.assertTrue(ok["verification"]["passed"])

    def test_retry_and_cancellation(self):
        failed = self.app.jobs.submit_command(
            [sys.executable, "-c", "import sys; sys.exit(1)"],
            [sys.executable, "-c", "import sys; sys.exit(0)"],
        )
        result = self.app.jobs.run_once()
        self.assertEqual(result["state"], "failed")
        retried = self.app.jobs.retry(failed["id"])
        self.assertEqual(retried["state"], "queued")
        # Cancellation of a queued job.
        self.assertEqual(self.app.jobs.cancel(failed["id"])["state"], "cancelled")

        running_job = self.app.jobs.submit_command(
            [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"],
            [sys.executable, "-c", "import sys; sys.exit(0)"],
        )
        outcome = {}

        def run_worker():
            worker_app = self._second_app()
            try:
                outcome["result"] = worker_app.jobs.run_once()
            finally:
                worker_app.close()

        thread = threading.Thread(target=run_worker)
        thread.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            current = self.app.jobs.get(running_job["id"])
            if current["state"] == "running" and current.get("pid"):
                break
            time.sleep(0.05)
        self.app.jobs.cancel(running_job["id"])
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        final = self.app.jobs.get(running_job["id"])
        self.assertEqual(final["state"], "cancelled")

    def test_timeout_failure_reporting(self):
        config = config_from_dict({"jobs": {"default_timeout_s": 0.4}})
        app = self._second_app(config=config)
        self.addCleanup(app.close)
        job = app.jobs.submit_command(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            [sys.executable, "-c", "import sys; sys.exit(0)"],
        )
        result = app.jobs.run_once()
        self.assertEqual(result["state"], "failed")
        self.assertIn("timed out", result["error"])
        self.assertEqual(app.jobs.get(job["id"])["state"], "failed")

    def test_parse_when_and_systemd_units(self):
        fixed = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        self.assertEqual(parse_when("+30s", fixed), "2026-01-02T03:04:35+00:00")
        self.assertEqual(parse_when("in 2 minutes", fixed), "2026-01-02T03:06:05+00:00")
        self.assertEqual(parse_when("2026-01-02T05:00:00Z", fixed), "2026-01-02T05:00:00+00:00")
        with self.assertRaises(JobError):
            parse_when("not a time", fixed)
        units = self.app.jobs.render_systemd_units(executable=["/usr/local/bin/sakura"])
        self.assertIn("sakura-jobs.service", units)
        self.assertIn("sakura-jobs.timer", units)
        self.assertIn("jobs worker --once", units["sakura-jobs.service"])
        self.assertIn("OnCalendar=*:*:00", units["sakura-jobs.timer"])
        self.assertIn("Persistent=true", units["sakura-jobs.timer"])
        dry = self.app.jobs.install_systemd(
            directory=self.tmp / "systemd", dry_run=True, executable=["/usr/local/bin/sakura"]
        )
        self.assertFalse((self.tmp / "systemd").exists())
        written = self.app.jobs.install_systemd(
            directory=self.tmp / "systemd", dry_run=False, executable=["/usr/local/bin/sakura"]
        )
        self.assertTrue((self.tmp / "systemd" / "sakura-jobs.service").exists())
        self.assertTrue((self.tmp / "systemd" / "sakura-jobs.timer").exists())
        self.assertTrue(written["next_steps"])


if __name__ == "__main__":
    unittest.main()
