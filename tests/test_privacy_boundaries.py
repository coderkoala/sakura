import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, make_config

from sakura.config import config_from_dict
from sakura.data import DATA_EXPORT_SCHEMA, DataError
from sakura.encryption import (
    EncryptionError,
    age_available,
    age_keygen_available,
    decrypt_text,
    encrypt_text,
    is_age_file,
    validate_recipient,
)
from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.privacy_status import collect_privacy_status, privacy_lines

REPO = Path(__file__).resolve().parents[1]


class PrivacyBoundariesCase(unittest.TestCase):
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

    def open_app(self, root=None, config=None):
        app = make_app(root or self.tmp, config=config)
        self.addCleanup(app.close)
        return app

    def run_cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=env or self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )

    def make_age_identity(self, name="identity"):
        if not age_available() or not age_keygen_available():
            self.skipTest("age is not installed")
        identity = self.tmp / name
        done = subprocess.run(
            ["age-keygen", "-o", str(identity)], capture_output=True, text=True, check=True
        )
        public = next(
            line.split(": ", 1)[1]
            for line in done.stderr.splitlines()
            if line.startswith("Public key: ")
        )
        return identity, public


class EncryptionHelperTests(PrivacyBoundariesCase):
    def test_age_helpers_roundtrip_validation_modes_and_errors(self):
        identity, public = self.make_age_identity()
        self.assertEqual(validate_recipient(public), public)
        for bad in ("", "not-a-recipient", "age1SHORT", "age1" + "A" * 30):
            with self.assertRaises(EncryptionError):
                validate_recipient(bad)
        with self.assertRaises(EncryptionError):
            encrypt_text("hello", self.tmp / "x.age", [])
        with self.assertRaises(EncryptionError):
            encrypt_text("", self.tmp / "x.age", [public])
        text = "SECRET-PLAINTEXT-MARKER-4242\n"
        target = self.tmp / "nested" / "bundle.age"
        path = encrypt_text(text, target, [public])
        self.assertEqual(path, target)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertTrue(is_age_file(path))
        self.assertNotIn(b"SECRET-PLAINTEXT-MARKER-4242", path.read_bytes())
        self.assertEqual(decrypt_text(path, identity), text)
        self.assertFalse(is_age_file(self.tmp / "missing.age"))
        plain = self.tmp / "plain.json"
        plain.write_text("{}", encoding="utf-8")
        self.assertFalse(is_age_file(plain))
        other_identity, _public = self.make_age_identity("other-identity")
        with self.assertRaises(EncryptionError):
            decrypt_text(path, other_identity)
        with self.assertRaises(EncryptionError):
            decrypt_text(path, None)
        with self.assertRaises(EncryptionError):
            decrypt_text(path, self.tmp / "missing-identity")
        with self.assertRaises(EncryptionError):
            decrypt_text(self.tmp / "missing.age", identity)


class EncryptedDataExportTests(PrivacyBoundariesCase):
    def test_encrypted_export_verify_restore_api_and_cli(self):
        identity, public = self.make_age_identity()
        app = self.open_app()
        app.memory.add("user", "normal memory", source="cli")
        app.memory.add("user", "private note", source="cli", sensitivity="sensitive")
        app.goals.add("Encrypted goal", area="personal", horizon="month")
        app.wellbeing.add(date="2026-12-26", mood=4, energy=3, sleep_hours=7.5, stress=2)
        self.assertEqual(DATA_EXPORT_SCHEMA, "sakura.data-export/v12")

        path = self.tmp / "bundle.json.age"
        app.data.export_to(path, include_sensitive=True, recipients=[public])
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertTrue(is_age_file(path))
        self.assertNotIn(b"private note", path.read_bytes())
        report = app.data.verify_file(path)
        self.assertFalse(report["ok"])
        self.assertTrue(report["encrypted"])
        self.assertEqual(report["errors"][0]["code"], "backup_encrypted")
        good = app.data.verify_file(path, identity=identity)
        self.assertTrue(good["ok"], good)
        self.assertTrue(good["encrypted"])
        self.assertEqual((good["summary"]["memories"], good["summary"]["sensitive_memories"]), (2, 1))
        self.assertEqual((good["summary"]["goals"], good["summary"]["wellbeing"]), (1, 1))
        other_identity, _ = self.make_age_identity("wrong-identity")
        wrong = app.data.verify_file(path, identity=other_identity)
        self.assertFalse(wrong["ok"])
        self.assertTrue(wrong["encrypted"])
        self.assertEqual(wrong["errors"][0]["code"], "backup_decrypt")
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(path)
        self.assertEqual(caught.exception.code, "backup_encrypted")
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(path, identity=other_identity)
        self.assertEqual(caught.exception.code, "backup_decrypt")
        preview = app.data.restore_from(path, identity=identity)
        self.assertTrue(preview["encrypted"])
        self.assertEqual((preview["memories"]["to_add"], preview["goals"]["to_add"], preview["wellbeing"]["to_add"]), (0, 0, 0))
        app.data.delete("memories", apply=True)
        app.data.delete("goals", apply=True)
        app.data.delete("wellbeing", apply=True)
        restored = app.data.restore_from(path, identity=identity, apply=True)
        self.assertTrue(restored["applied"])
        self.assertTrue(restored["encrypted"])
        self.assertEqual((restored["added"]["memories"], restored["added"]["goals"], restored["added"]["wellbeing"]), (2, 1, 1))
        self.assertTrue(app.data.verify_live()["ok"])
        # Plain exports keep working unchanged.
        plain = self.tmp / "bundle.json"
        app.data.export_to(plain)
        self.assertEqual(stat.S_IMODE(plain.stat().st_mode), 0o600)
        self.assertFalse(is_age_file(plain))
        self.assertTrue(app.data.verify_file(plain)["ok"])

        # CLI export/verify/restore with age.
        cli_path = self.tmp / "cli-bundle.json.age"
        res = self.run_cli(
            "data", "export", "--out", str(cli_path), "--encrypt", "--recipient", public,
            "--include-sensitive", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        exported = json.loads(res.stdout)
        self.assertEqual((exported["schema_version"], exported["encrypted"], exported["recipients"]),
                         ("sakura.data-export/v12", True, 1))
        self.assertTrue(is_age_file(cli_path))
        self.assertEqual(stat.S_IMODE(cli_path.stat().st_mode), 0o600)
        res = self.run_cli("data", "verify", str(cli_path), "--json")
        self.assertEqual(res.returncode, 1)
        self.assertEqual(json.loads(res.stdout)["errors"][0]["code"], "backup_encrypted")
        res = self.run_cli("data", "verify", str(cli_path), "--identity", str(identity), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        verified = json.loads(res.stdout)
        self.assertTrue(verified["ok"])
        self.assertTrue(verified["encrypted"])
        self.assertEqual(verified["summary"]["memories"], 2)
        human = self.run_cli("data", "verify", str(cli_path), "--identity", str(identity))
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("encrypted: age", human.stdout)
        app.data.delete("memories", apply=True)
        res = self.run_cli("data", "restore", str(cli_path), "--apply", "--json")
        self.assertEqual(res.returncode, 1)
        self.assertIn("age-encrypted", res.stderr)
        res = self.run_cli(
            "data", "restore", str(cli_path), "--identity", str(other_identity), "--apply", "--json"
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("error:", res.stderr)
        res = self.run_cli("data", "restore", str(cli_path), "--identity", str(identity), "--apply", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        restored_cli = json.loads(res.stdout)
        self.assertTrue(restored_cli["applied"])
        self.assertTrue(restored_cli["encrypted"])
        self.assertEqual(restored_cli["added"]["memories"], 2)
        human = self.run_cli("data", "restore", str(cli_path), "--identity", str(identity))
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("encrypted: age", human.stdout)
        for args in (
            ("data", "export", "--encrypt", "--json"),
            ("data", "export", "--out", str(self.tmp / "x.age"), "--encrypt", "--json"),
            ("data", "export", "--out", str(self.tmp / "x.json"), "--recipient", public, "--json"),
            ("data", "verify", str(cli_path), "--identity", str(self.tmp / "missing-id"), "--json"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
        self.assertFalse((self.tmp / "x.age").exists())
        self.assertFalse((self.tmp / "x.json").exists())


class PrivacyStatusTests(PrivacyBoundariesCase):
    def test_privacy_status_payload_loose_modes_instant_cli_gateway(self):
        secrets_root = self.tmp / "dotfiles-secrets"
        (secrets_root / "home" / ".config" / "sakura" / "secrets").mkdir(parents=True)
        (secrets_root / "recipients.txt").write_text("age1" + "a" * 40 + "\n", encoding="utf-8")
        (secrets_root / "home" / ".config" / "sakura" / "secrets" / "demo.age").write_text("ciphertext")
        env = dict(self.env)
        env["SAKURA_DOTFILES_SECRETS_DIR"] = str(secrets_root)
        self.env["SAKURA_DOTFILES_SECRETS_DIR"] = str(secrets_root)
        with mock.patch.dict(os.environ, {"SAKURA_DOTFILES_SECRETS_DIR": str(secrets_root)}):
            app = self.open_app()
            app.memory.add("user", "normal memory", source="cli")
            app.memory.add("user", "sensitive note", source="cli", sensitivity="sensitive")
            app.conversations.append("conv_privacy", "user", "hello")
            output = collect_privacy_status(app)
            self.assertTrue(output["storage"]["owner_only_ok"])
            self.assertTrue(output["storage"]["secure_delete"])
            items = {item["label"]: item for item in output["storage"]["items"]}
            self.assertEqual(items["database"]["mode"], "0600")
            self.assertTrue(items["database"]["ok"])
            self.assertEqual(output["data"]["memories_total"], 2)
            self.assertEqual(output["data"]["sensitive_memories"], 1)
            self.assertEqual((output["data"]["conversations"], output["data"]["conversation_messages"]), (1, 1))
            self.assertEqual((output["data"]["memory_default_ttl_days"], output["data"]["conversation_retention_days"]), (0, 0))
            self.assertEqual(output["secrets"]["age_available"], bool(shutil.which("age")))
            self.assertTrue(output["secrets"]["store_present"])
            self.assertEqual(output["secrets"]["encrypted_items"], 1)
            egress = output["egress"]
            self.assertEqual((egress["web_mode"], egress["browser_mode"], egress["screen_mode"]), ("off", "off", "off"))
            self.assertEqual(egress["cloud_provider_ids"], [])
            self.assertTrue(egress["local_provider_ids"])
            self.assertEqual(egress["not_model_local_only_capabilities"], [])
            self.assertEqual(
                egress["model_local_only_capabilities"],
                len(app.registry.list()),
            )
            guard = output["guardrails"]
            self.assertTrue(guard["exact_argument_approvals"])
            self.assertTrue(guard["single_use_approvals"])
            self.assertEqual(guard["approval_ttl_seconds"], app.config.approval_ttl_seconds)
            self.assertTrue(guard["audit_chain_ok"])
            self.assertTrue(guard["shell_run_always_approval"])
            self.assertIn(".ssh", guard["sensitive_path_parts"])
            self.assertEqual(guard["encrypted_export"]["available"], bool(shutil.which("age")))
            self.assertEqual(guard["encrypted_export"]["format"], "age")
            self.assertTrue(guard["encrypted_export"]["requires_recipient"])
            self.assertTrue(guard["encrypted_export"]["requires_identity"])
            self.assertTrue(any("--encrypt" in item for item in output["boundaries"]))
            lines = privacy_lines(output)
            self.assertEqual(lines[0], "Privacy and encryption boundaries (read-only)")
            self.assertTrue(any(line.startswith("Storage:") and "owner-only: yes" in line for line in lines))
            self.assertTrue(any(line.startswith("Egress:") and "web=off browser=off screen=off" in line for line in lines))
            self.assertTrue(any(line.startswith("Encrypted export:") and "requires --recipient" in line for line in lines))
            self.assertTrue(any("Boundaries:" == line for line in lines))

            preview = app.executor.execute("privacy.status", {}, dry_run=True)
            self.assertEqual(preview.status, "preview")
            self.assertFalse(preview.preview["mutates"])
            result = app.executor.execute("privacy.status", {}, actor="user", source="cli")
            self.assertEqual(result.status, "succeeded", result.error)
            self.assertTrue(result.verification["passed"])
            self.assertTrue(result.output["storage"]["owner_only_ok"])
            self.assertEqual(result.output["data"]["sensitive_memories"], 1)
            cap = app.registry.get("privacy.status")
            self.assertTrue(cap.model_local_only)
            self.assertTrue(cap.on_shelf)

            # Loose permissions are visible instead of hidden.
            db_path = app.paths.db_path
            os.chmod(db_path, 0o644)
            loose = collect_privacy_status(app)
            self.assertFalse(loose["storage"]["owner_only_ok"])
            self.assertFalse({item["label"]: item for item in loose["storage"]["items"]}["database"]["ok"])
            os.chmod(db_path, 0o600)
            self.assertTrue(collect_privacy_status(app)["storage"]["owner_only_ok"])

            for question in (
                "privacy status",
                "privacy boundaries",
                "what are my privacy boundaries",
                "what can leave my computer",
                "is my data private",
                "show privacy settings",
            ):
                with self.subTest(question=question):
                    answer = answer_now(app, question)
                    self.assertIsNotNone(answer)
                    self.assertEqual(answer.capability_id, "privacy.status")
                    self.assertIn("Privacy and encryption boundaries (read-only)", answer.answer)
                    self.assertIn("Boundaries:", answer.answer)
                    self.assertTrue(answer.result.verification["passed"])

            res = self.run_cli("privacy", "--json", env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["status"], "succeeded")
            self.assertTrue(payload["verification"]["passed"])
            self.assertEqual(payload["output"]["secrets"]["encrypted_items"], 1)
            self.assertEqual(payload["output"]["egress"]["cloud_provider_ids"], [])
            res = self.run_cli("privacy", "--details", env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Privacy and encryption boundaries (read-only)", res.stdout)
            self.assertIn("verification: passed", res.stdout)

            said: list[str] = []
            gateway = Gateway(app, output_fn=said.append, interactive=False)
            self.assertTrue(gateway.handle_line("privacy"))
            text = "\n".join(said)
            self.assertIn("Privacy and encryption boundaries (read-only)", text)
            self.assertIn("Guardrails:", text)
            self.assertIn("verification: passed", text)

            # A configured cloud provider is reported as an egress boundary.
            cloud_root = self.tmp / "cloud"
            (cloud_root / "home").mkdir(parents=True)
            data = make_config("http://127.0.0.1:1/v1").to_dict()
            data["models"]["providers"]["cloudp"] = {
                "type": "cloud_openai_compatible",
                "base_url": "https://example.invalid/v1",
                "locality": "cloud",
                "api_key_env": "EXAMPLE_KEY",
            }
            data["models"]["catalog"]["cloud-test"] = {
                "provider": "cloudp", "model": "cloud-model", "context_length": 8192,
            }
            cloud_app = self.open_app(root=cloud_root, config=config_from_dict(data))
            cloud_status = collect_privacy_status(cloud_app)
            self.assertEqual(cloud_status["egress"]["cloud_provider_ids"], ["cloudp"])
            self.assertIn("cloudp", cloud_status["egress"]["cloud_provider_ids"])
            self.assertTrue(any("cloud=1 (cloudp)" in line for line in privacy_lines(cloud_status)))


if __name__ == "__main__":
    unittest.main()
