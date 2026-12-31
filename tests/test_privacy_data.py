import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from support import make_app

from sakura.config import ConfigError, config_from_dict, default_config
from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.db import MIGRATION_1, Database
from sakura.memory import (
    MEMORY_EXPORT_SCHEMA,
    SENSITIVE_PLACEHOLDER,
    MemoryError,
    MemoryStore,
)

REPO = Path(__file__).resolve().parents[1]


def iso_ago(seconds: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(
        timespec="seconds"
    )


def iso_in(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(
        timespec="seconds"
    )


class PrivacyTestCase(unittest.TestCase):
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

    def open_app(self, config=None):
        app = make_app(self.tmp, config=config)
        self.addCleanup(app.close)
        return app


class PermissionAndMigrationTests(PrivacyTestCase):
    def test_v1_database_migrates_in_place_and_becomes_private(self):
        db_path = self.tmp / "legacy" / "sakura.db"
        db_path.parent.mkdir()
        conn = sqlite3.connect(db_path)
        conn.executescript(MIGRATION_1)
        conn.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES(1, ?)",
            (iso_ago(10),),
        )
        conn.execute(
            """INSERT INTO memories(scope, project_path, content, created_at, updated_at, source)
               VALUES('user', NULL, 'legacy memory', ?, ?, 'cli')""",
            (iso_ago(10), iso_ago(10)),
        )
        conn.commit()
        conn.close()
        db_path.chmod(0o644)
        Database(db_path).close()
        db = Database(db_path)
        self.addCleanup(db.close)
        columns = {row[1] for row in db.conn.execute("PRAGMA table_info(memories)")}
        self.assertIn("sensitivity", columns)
        self.assertIn("expires_at", columns)
        versions = {
            row[0] for row in db.conn.execute("SELECT version FROM schema_migrations")
        }
        self.assertEqual(versions, {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22})
        mem = MemoryStore(db)
        items = mem.list(reveal_sensitive=True)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["content"], "legacy memory")
        self.assertEqual(items[0]["sensitivity"], "normal")
        self.assertIsNone(items[0]["expires_at"])
        self.assertFalse(items[0]["expired"])
        self.assertEqual(mem.search("legacy")[0]["id"], items[0]["id"])
        self.assertEqual(stat.S_IMODE(db_path.stat().st_mode), 0o600)

    def test_app_startup_tightens_dirs_and_files_and_verify_detects_loose_modes(self):
        config_path = self.sakura_home / "config.toml"
        config_path.parent.mkdir(parents=True)
        config_path.write_text("[privacy]\nmemory_default_ttl_days = 0\n", encoding="utf-8")
        config_path.chmod(0o644)
        config_path.parent.chmod(0o755)
        app = self.open_app()
        self.assertEqual(stat.S_IMODE(config_path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.sakura_home.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(app.paths.db_path.stat().st_mode), 0o600)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(app.paths.db_path) + suffix)
            if sidecar.exists():
                self.assertEqual(stat.S_IMODE(sidecar.stat().st_mode), 0o600)
        report = app.data.verify_live()
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["checks"]["database"]["secure_delete"])
        self.assertTrue(report["checks"]["fts"]["ok"])
        # Loose permissions after startup are reported by data verify.
        app.paths.db_path.chmod(0o644)
        loose = app.data.verify_live()
        self.assertFalse(loose["ok"])
        self.assertIn(
            "storage_permissions", {error["code"] for error in loose["errors"]}
        )
        app.paths.db_path.chmod(0o600)
        self.assertTrue(app.data.verify_live()["ok"])

    def test_cli_config_init_and_data_verify_permissions(self):
        res = self.run_cli("config", "init")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("[privacy]", (self.sakura_home / "config.toml").read_text())
        self.assertEqual(
            stat.S_IMODE((self.sakura_home / "config.toml").stat().st_mode), 0o600
        )
        res = self.run_cli("data", "verify", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["ok"])
        res = self.run_cli("health", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        health = json.loads(res.stdout)
        self.assertTrue(health["privacy"]["ok"])
        # Existing loose config permissions are tightened when the app opens.
        (self.sakura_home / "config.toml").chmod(0o644)
        self.sakura_home.chmod(0o755)
        res = self.run_cli("data", "verify", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            stat.S_IMODE((self.sakura_home / "config.toml").stat().st_mode), 0o600
        )
        self.assertEqual(stat.S_IMODE(self.sakura_home.stat().st_mode), 0o700)


class MemoryLifecycleTests(PrivacyTestCase):
    def test_sensitivity_expiry_reads_edit_capability_and_prune(self):
        app = self.open_app()
        mem = app.memory
        expired = mem.add("user", "expired fact", expires_at=iso_ago(3600))
        normal = mem.add("user", "normal fact", source="manual")
        sensitive = mem.add("user", "secret alpha", sensitivity="sensitive")
        future = mem.add("user", "future fact", expires_at=iso_in(3600))
        self.assertEqual(mem.count(), 3)
        default_items = mem.list()
        ids = {item["id"] for item in default_items}
        self.assertNotIn(expired["id"], ids)
        secret_item = next(item for item in default_items if item["id"] == sensitive["id"])
        self.assertEqual(secret_item["content"], SENSITIVE_PLACEHOLDER)
        self.assertTrue(secret_item["redacted"])
        self.assertEqual(next(item for item in default_items if item["id"] == normal["id"])["content"], "normal fact")
        self.assertTrue(next(item for item in default_items if item["id"] == normal["id"])["source"] == "manual")
        self.assertEqual(mem.list(include_expired=True)[0]["id"], expired["id"])
        revealed = next(
            item
            for item in mem.list(reveal_sensitive=True)
            if item["id"] == sensitive["id"]
        )
        self.assertEqual(revealed["content"], "secret alpha")
        self.assertFalse(revealed["redacted"])
        # Default search excludes sensitive and expired; explicit include shows placeholder.
        self.assertEqual(mem.search("secret"), [])
        self.assertEqual(mem.search("expired"), [])
        self.assertEqual(mem.search("future")[0]["id"], future["id"])
        hidden_match = mem.search("secret", include_sensitive=True)[0]
        self.assertEqual(hidden_match["content"], SENSITIVE_PLACEHOLDER)
        self.assertEqual(hidden_match["snippet"], SENSITIVE_PLACEHOLDER)
        self.assertTrue(hidden_match["redacted"])
        self.assertEqual(mem.search("expired", include_expired=True)[0]["id"], expired["id"])
        # Model capability memory.search must not reveal sensitive or expired records.
        result = app.executor.execute(
            "memory.search", {"query": "secret"}, actor="user", source="deterministic"
        )
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.output["results"], [])
        result = app.executor.execute(
            "memory.search", {"query": "normal"}, actor="user", source="deterministic"
        )
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.output["results"][0]["content"], "normal fact")
        # Edit metadata/content and clear expiry.
        edited = mem.edit(
            normal["id"],
            "normal fact updated",
            sensitivity="sensitive",
            expires_at=iso_ago(60),
        )
        self.assertEqual(edited["sensitivity"], "sensitive")
        self.assertIsNotNone(edited["expires_at"])
        self.assertEqual(edited["content"], "normal fact updated")
        cleared = mem.edit(normal["id"], "normal fact updated", expires_at=None)
        self.assertIsNone(cleared["expires_at"])
        self.assertEqual(cleared["sensitivity"], "sensitive")
        # Preview + apply prune removes expired rows and FTS entries.
        preview = mem.prune_expired(apply=False)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["count"], 1)
        self.assertEqual(preview["ids"], [expired["id"]])
        self.assertEqual(mem.count(include_expired=True), 4)
        applied = mem.prune_expired(apply=True)
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["count"], 1)
        self.assertEqual(mem.count(include_expired=True), 3)
        self.assertEqual(mem.search("expired", include_expired=True), [])

    def test_default_ttl_config_and_memory_import_v1(self):
        config = config_from_dict({"privacy": {"memory_default_ttl_days": 7}})
        app = self.open_app(config=config)
        item = app.memory.add("user", "default ttl memory")
        self.assertIsNotNone(item["expires_at"])
        expires = datetime.fromisoformat(item["expires_at"])
        self.assertGreater(expires, datetime.now(timezone.utc) + timedelta(days=6))
        self.assertEqual(default_config().memory_default_ttl_days, 0)
        self.assertEqual(default_config().conversation_retention_days, 0)
        self.assertEqual(app.data.conversation_retention_days, 0)
        with self.assertRaises(ConfigError):
            config_from_dict({"privacy": {"memory_default_ttl_days": -1}})
        legacy = {
            "schema_version": "sakura.memory-export/v1",
            "memories": [
                {
                    "scope": "user",
                    "project_path": None,
                    "content": "legacy imported",
                    "created_at": iso_ago(100),
                    "updated_at": iso_ago(100),
                    "source": "old-export",
                }
            ],
        }
        legacy_file = self.tmp / "legacy-memory.json"
        legacy_file.write_text(json.dumps(legacy), encoding="utf-8")
        self.assertEqual(app.memory.import_from(legacy_file), 1)
        imported = [i for i in app.memory.list(reveal_sensitive=True) if i["content"] == "legacy imported"][0]
        self.assertEqual(imported["sensitivity"], "normal")
        self.assertIsNone(imported["expires_at"])
        self.assertEqual(imported["source"], "old-export")
        with self.assertRaises(MemoryError):
            app.memory.import_data({"schema_version": "wrong", "memories": []})

    def test_cli_memory_sensitive_expiry_edit_export_and_reveal(self):
        res = self.run_cli(
            "memory",
            "add",
            "--scope",
            "user",
            "--sensitive",
            "--expires-in",
            "2h",
            "--source",
            "manual",
            "top secret",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        secret = json.loads(res.stdout)
        self.assertEqual(secret["sensitivity"], "sensitive")
        self.assertEqual(secret["source"], "manual")
        self.assertIsNotNone(secret["expires_at"])
        res = self.run_cli("memory", "add", "--scope", "user", "visible fact", "--json")
        visible = json.loads(res.stdout)
        res = self.run_cli("memory", "list", "--json")
        listed = json.loads(res.stdout)
        secret_listed = next(item for item in listed if item["id"] == secret["id"])
        self.assertEqual(secret_listed["content"], SENSITIVE_PLACEHOLDER)
        self.assertTrue(secret_listed["redacted"])
        res = self.run_cli("memory", "search", "top", "--json")
        self.assertEqual(json.loads(res.stdout)[0]["content"], SENSITIVE_PLACEHOLDER)
        res = self.run_cli("memory", "show", str(secret["id"]), "--json")
        self.assertEqual(json.loads(res.stdout)["content"], SENSITIVE_PLACEHOLDER)
        res = self.run_cli("memory", "show", str(secret["id"]), "--reveal", "--json")
        self.assertEqual(json.loads(res.stdout)["content"], "top secret")
        res = self.run_cli(
            "memory",
            "edit",
            str(secret["id"]),
            "--normal",
            "--clear-expiry",
            "top secret",
            "--json",
        )
        updated = json.loads(res.stdout)
        self.assertEqual(updated["sensitivity"], "normal")
        self.assertIsNone(updated["expires_at"])
        res = self.run_cli(
            "memory", "edit", str(secret["id"]), "--sensitive", "top secret", "--json"
        )
        self.assertEqual(json.loads(res.stdout)["sensitivity"], "sensitive")
        export_path = self.tmp / "memory.json"
        res = self.run_cli("memory", "export", "--out", str(export_path), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(stat.S_IMODE(export_path.stat().st_mode), 0o600)
        payload = json.loads(export_path.read_text())
        self.assertEqual(payload["schema_version"], MEMORY_EXPORT_SCHEMA)
        self.assertEqual(payload["omitted_sensitive"], 1)
        self.assertEqual([m["content"] for m in payload["memories"]], ["visible fact"])
        self.assertNotIn("top secret", export_path.read_text())
        include_path = self.tmp / "memory-all.json"
        res = self.run_cli(
            "memory", "export", "--out", str(include_path), "--include-sensitive", "--json"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        full = json.loads(include_path.read_text())
        self.assertEqual(full["omitted_sensitive"], 0)
        self.assertEqual(
            sorted(m["content"] for m in full["memories"]), ["top secret", "visible fact"]
        )
        res = self.run_cli("memory", "export")
        self.assertEqual(json.loads(res.stdout)["schema_version"], MEMORY_EXPORT_SCHEMA)
        # Legacy v1 import still accepted through the CLI.
        legacy = self.tmp / "legacy-v1.json"
        legacy.write_text(
            json.dumps(
                {
                    "schema_version": "sakura.memory-export/v1",
                    "memories": [
                        {
                            "scope": "user",
                            "project_path": None,
                            "content": "legacy cli import",
                            "created_at": iso_ago(50),
                            "updated_at": iso_ago(50),
                            "source": "v1",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        res = self.run_cli("memory", "import", str(legacy), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["imported"], 1)


class ConversationRetentionAndBundleTests(PrivacyTestCase):
    def test_conversation_retention_prune_preview_apply_and_no_auto_delete(self):
        config = config_from_dict({"privacy": {"conversation_retention_days": 1}})
        app = self.open_app(config=config)
        old_id = "conv_old"
        recent_id = "conv_recent"
        app.conversations.append(
            old_id, "user", "old question", created_at=iso_ago(3 * 86400)
        )
        app.conversations.append(
            old_id, "assistant", "old answer", created_at=iso_ago(2 * 86400)
        )
        app.conversations.append(
            recent_id, "user", "recent question", created_at=iso_ago(60)
        )
        app.memory.add("user", "expired memory", expires_at=iso_ago(60))
        app.close()
        # Reopening does not auto-delete; retention is explicit opt-in via prune.
        app2 = self.open_app(config=config)
        self.assertEqual(len(app2.conversations.get_messages(old_id)), 2)
        self.assertEqual(app2.memory.count(include_expired=True), 1)
        preview = app2.data.prune(apply=False)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["memories"]["count"], 1)
        self.assertEqual(preview["conversations"]["messages"], 2)
        self.assertEqual(preview["conversations"]["conversations"], 1)
        self.assertEqual(len(app2.conversations.get_messages(old_id)), 2)
        applied = app2.data.prune(apply=True)
        self.assertTrue(applied["applied"])
        self.assertEqual(app2.conversations.get_messages(old_id), [])
        self.assertEqual(len(app2.conversations.get_messages(recent_id)), 1)
        self.assertEqual(app2.memory.count(include_expired=True), 0)
        old_hits = app2.db.conn.execute(
            "SELECT COUNT(*) FROM conversations_fts WHERE conversations_fts MATCH 'old'"
        ).fetchone()[0]
        recent_hits = app2.db.conn.execute(
            "SELECT COUNT(*) FROM conversations_fts WHERE conversations_fts MATCH 'recent'"
        ).fetchone()[0]
        self.assertEqual(old_hits, 0)
        self.assertEqual(recent_hits, 1)

    def test_bundle_export_verify_restore_merge_replace_and_atomic_failure(self):
        app = self.open_app()
        normal = app.memory.add("user", "normal note", source="manual")
        sensitive = app.memory.add("user", "sensitive note", sensitivity="sensitive")
        app.memory.add("user", "expired note", expires_at=iso_ago(60))
        old_id = "conv_bundle"
        first_ts = iso_ago(120)
        app.conversations.append(
            old_id, "user", "hello bundle", {"role": "primary"}, created_at=first_ts
        )
        app.conversations.append(
            old_id, "assistant", "bundle reply", created_at=iso_ago(110)
        )
        bundle_path = self.tmp / "bundle.json"
        path = app.data.export_to(bundle_path)
        all_path = self.tmp / "bundle-all.json"
        app.data.export_to(all_path, include_sensitive=True)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        bundle = json.loads(path.read_text())
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(bundle["integrity"]["digest"], _bundle_digest(bundle))
        self.assertEqual(bundle["omitted_sensitive_memories"], 1)
        self.assertEqual(bundle["omitted_expired_memories"], 1)
        self.assertEqual([m["content"] for m in bundle["memories"]], ["normal note"])
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"]["memories"], 1)
        self.assertEqual(report["summary"]["conversations"], 1)
        self.assertEqual(report["summary"]["messages"], 2)
        # Loose backup permissions fail verify; tampering fails checksum.
        path.chmod(0o644)
        loose = app.data.verify_file(path)
        self.assertFalse(loose["ok"])
        self.assertIn("backup_permissions", {e["code"] for e in loose["errors"]})
        path.chmod(0o600)
        tampered = dict(bundle)
        tampered["memories"] = [dict(bundle["memories"][0], content="tampered")]
        tampered_path = self.tmp / "tampered.json"
        tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
        tampered_path.chmod(0o600)
        tamper_report = app.data.verify_file(tampered_path)
        self.assertFalse(tamper_report["ok"])
        self.assertIn("backup_checksum", {e["code"] for e in tamper_report["errors"]})
        with self.assertRaises(DataError) as ctx:
            app.data.restore_from(tampered_path, apply=True)
        self.assertEqual(ctx.exception.code, "backup_checksum")
        self.assertEqual(app.memory.count(include_expired=True), 3)
        # Preview restore changes nothing; merge apply adds only missing records.
        preview = app.data.restore_from(path, apply=False)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["mode"], "merge")
        self.assertEqual(preview["memories"]["skipped_existing"], 1)
        self.assertEqual(preview["conversations"]["skipped_existing"], 1)
        app.data.delete("all", apply=True)
        preview2 = app.data.restore_from(path, apply=False)
        self.assertEqual(preview2["memories"]["to_add"], 1)
        self.assertEqual(preview2["conversations"]["messages_to_add"], 2)
        self.assertEqual(app.memory.count(include_expired=True), 0)
        applied = app.data.restore_from(path, apply=True)
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["memories"]["to_add"], 1)
        self.assertEqual(applied["conversations"]["messages_to_add"], 2)
        restored = app.memory.search("normal")[0]
        self.assertEqual(restored["content"], "normal note")
        self.assertEqual(restored["source"], "manual")
        restored_messages = app.conversations.get_messages(old_id)
        self.assertEqual(len(restored_messages), 2)
        self.assertEqual(restored_messages[0]["created_at"], first_ts)
        self.assertEqual(restored_messages[0]["metadata"], {"role": "primary"})
        again = app.data.restore_from(path, apply=True)
        self.assertEqual(again["memories"]["to_add"], 0)
        self.assertEqual(again["conversations"]["to_add"], 0)
        # Replace requires explicit confirmation and restores sensitive data when included.
        app.memory.add("user", "extra after export")
        with self.assertRaises(DataError) as ctx:
            app.data.restore_from(all_path, apply=True, replace=True)
        self.assertEqual(ctx.exception.code, "replace_confirmation_required")
        replace_preview = app.data.restore_from(all_path, apply=False, replace=True)
        self.assertFalse(replace_preview["applied"])
        self.assertEqual(replace_preview["mode"], "replace")
        replaced = app.data.restore_from(
            all_path, apply=True, replace=True, confirm_replace=True
        )
        self.assertTrue(replaced["applied"])
        self.assertEqual(replaced["mode"], "replace")
        contents = {item["content"] for item in app.memory.list(reveal_sensitive=True)}
        self.assertIn("sensitive note", contents)
        self.assertNotIn("extra after export", contents)
        # Invalid entry (with valid checksum) fails before any writes (atomic).
        bad = app.data.export_data(include_sensitive=True)
        bad["memories"].append(
            {
                "scope": "project",
                "project_path": None,
                "content": "invalid project memory",
                "created_at": iso_ago(10),
                "updated_at": iso_ago(10),
                "source": "test",
                "sensitivity": "normal",
                "expires_at": None,
            }
        )
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad-bundle.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        before_count = app.memory.count(include_expired=True)
        with self.assertRaises(DataError) as ctx:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(ctx.exception.code, "backup_invalid_entry")
        self.assertEqual(app.memory.count(include_expired=True), before_count)
        self.assertFalse(app.data.verify_file(bad_path)["ok"])

    def test_delete_is_previewable_secure_and_fts_consistent(self):
        app = self.open_app()
        app.memory.add("user", "erasable memory marker", sensitivity="sensitive")
        old_id = "conv_delete"
        app.conversations.append(
            old_id, "user", "erasable conversation marker", created_at=iso_ago(30)
        )
        preview = app.data.delete("memories", apply=False)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["memories"], 1)
        self.assertEqual(app.memory.count(include_expired=True), 1)
        deleted = app.data.delete("memories", apply=True)
        self.assertTrue(deleted["applied"])
        self.assertEqual(deleted["memories"], 1)
        self.assertEqual(app.memory.count(include_expired=True), 0)
        self.assertEqual(app.memory.search("erasable"), [])
        self.assertTrue(app.data.verify_live()["ok"])
        deleted_conv = app.data.delete("conversations", apply=True)
        self.assertEqual(deleted_conv["messages"], 1)
        self.assertEqual(app.conversations.get_messages(old_id), [])
        # Secure delete + VACUUM removes deleted content from DB/WAL bytes.
        raw = app.paths.db_path.read_bytes()
        self.assertNotIn(b"erasable memory marker", raw)
        self.assertNotIn(b"erasable conversation marker", raw)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(app.paths.db_path) + suffix)
            if sidecar.exists():
                self.assertNotIn(b"erasable memory marker", sidecar.read_bytes())
                self.assertNotIn(b"erasable conversation marker", sidecar.read_bytes())

    def test_cli_conversations_prune_and_data_commands(self):
        app = self.open_app()
        old_id = "conv_cli_old"
        app.conversations.append(
            old_id, "user", "old cli conversation", created_at=iso_ago(3 * 86400)
        )
        app.conversations.append(
            "conv_cli_recent", "user", "recent cli conversation", created_at=iso_ago(60)
        )
        app.memory.add("user", "expired cli memory", expires_at=iso_ago(60))
        app.memory.add("user", "cli normal memory")
        app.close()

        res = self.run_cli("conversations", "prune", "--older-than", "1d", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        preview = json.loads(res.stdout)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["messages"], 1)
        res = self.run_cli(
            "conversations", "prune", "--older-than", "1d", "--apply", "--json"
        )
        applied = json.loads(res.stdout)
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["messages"], 1)
        res = self.run_cli("conversations", "list", "--json")
        ids = [item["conversation_id"] for item in json.loads(res.stdout)]
        self.assertEqual(ids, ["conv_cli_recent"])
        res = self.run_cli("conversations", "prune", "--older-than", "bad", "--json")
        self.assertEqual(res.returncode, 1)

        res = self.run_cli("data", "prune", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        prune_preview = json.loads(res.stdout)
        self.assertFalse(prune_preview["applied"])
        self.assertEqual(prune_preview["memories"]["count"], 1)
        self.assertFalse(prune_preview["conversations"]["enabled"])
        res = self.run_cli("data", "prune", "--apply", "--json")
        self.assertTrue(json.loads(res.stdout)["applied"])
        res = self.run_cli("memory", "list", "--include-expired", "--json")
        self.assertEqual([m["content"] for m in json.loads(res.stdout)], ["cli normal memory"])

        bundle_path = self.tmp / "data-bundle.json"
        res = self.run_cli("data", "export", "--out", str(bundle_path), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        exported = json.loads(res.stdout)
        self.assertEqual(exported["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(stat.S_IMODE(bundle_path.stat().st_mode), 0o600)
        res = self.run_cli("data", "verify", str(bundle_path), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["ok"])
        res = self.run_cli("data", "verify", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["ok"])
        res = self.run_cli("data", "delete", "--scope", "memories", "--json")
        preview_delete = json.loads(res.stdout)
        self.assertFalse(preview_delete["applied"])
        self.assertEqual(preview_delete["memories"], 1)
        res = self.run_cli("data", "delete", "--scope", "memories", "--apply", "--json")
        self.assertTrue(json.loads(res.stdout)["applied"])
        res = self.run_cli("data", "restore", str(bundle_path), "--json")
        restore_preview = json.loads(res.stdout)
        self.assertFalse(restore_preview["applied"])
        self.assertEqual(restore_preview["memories"]["to_add"], 1)
        res = self.run_cli("data", "restore", str(bundle_path), "--apply", "--json")
        self.assertTrue(json.loads(res.stdout)["applied"])
        res = self.run_cli(
            "data", "restore", str(bundle_path), "--replace", "--apply", "--json"
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("--confirm-replace", res.stderr)
        res = self.run_cli(
            "data",
            "restore",
            str(bundle_path),
            "--replace",
            "--apply",
            "--confirm-replace",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["applied"])
        res = self.run_cli("data", "delete", "--scope", "all", "--apply", "--dry-run")
        self.assertEqual(res.returncode, 2)
        res = self.run_cli("data", "delete", "--scope", "all", "--apply", "--json")
        self.assertTrue(json.loads(res.stdout)["applied"])
        res = self.run_cli("data", "verify", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["ok"])
        res = self.run_cli("data", "verify")
        self.assertEqual(res.returncode, 0)
        self.assertIn("ok: True", res.stdout)


if __name__ == "__main__":
    unittest.main()
