import hashlib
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

from support import make_app

from sakura.app import SakuraApp
from sakura.cli import _toml_dumps
from sakura.config import ConfigError, ROLE_NAMES, config_from_dict, default_config
from sakura.model_packages import ModelPackageError, ModelPackageVerificationError

REPO = Path(__file__).resolve().parents[1]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_spec(path: Path, role: str = "model") -> dict:
    data = path.read_bytes()
    return {
        "path": path.name,
        "sha256": sha256_bytes(data),
        "size_bytes": len(data),
        "role": role,
    }


def package_metadata(model_dir: Path) -> tuple[Path, Path, Path, list[dict]]:
    model_dir.mkdir(parents=True, exist_ok=True)
    first = model_dir / "model-00001-of-00002.gguf"
    second = model_dir / "model-00002-of-00002.gguf"
    projector = model_dir / "mmproj.gguf"
    first.write_bytes(b"alpha-model-bytes-v1")
    second.write_bytes(b"beta-shard-bytes-v1")
    projector.write_bytes(b"projector-bytes-v1")
    files = [
        file_spec(first, "model"),
        file_spec(second, "model"),
        file_spec(projector, "projector"),
    ]
    return first, second, projector, files


def build_package_config(
    model_path: Path,
    *,
    base_url: str = "http://127.0.0.1:1/v1",
    provider_type: str = "openai_compatible",
    package_files: list[dict] | None = None,
    license_value: str | None = "Apache-2.0",
    include_license: bool = True,
    include_files: bool = True,
    model: str = "model-a",
    provider_binary: str = "llama-server",
):
    entry: dict = {
        "provider": "test-provider",
        "model": model,
        "model_path": str(model_path),
        "context_length": 8192,
        "context_extended": 16384,
    }
    if include_license and license_value is not None:
        entry["license"] = license_value
    if include_files:
        entry["package_files"] = package_files if package_files is not None else []
    provider: dict = {
        "type": provider_type,
        "base_url": base_url,
        "locality": "local",
        "timeout_s": 0.5,
    }
    if provider_type == "llama_cpp":
        provider["binary"] = provider_binary
    return config_from_dict(
        {
            "models": {
                "providers": {
                    "test-provider": provider,
                    "openai-local": {
                        "type": "openai_compatible",
                        "base_url": "http://127.0.0.1:1/v1",
                        "locality": "local",
                        "timeout_s": 0.5,
                    },
                },
                "catalog": {
                    "test-model": entry,
                    "embed-model": {
                        "provider": "openai-local",
                        "model": "embed-a",
                        "context_length": 4096,
                        "context_extended": 8192,
                    },
                },
                "roles": {
                    "primary": "test-model",
                    "coding": "test-model",
                    "fast": "test-model",
                    "heavy": "test-model",
                    "embeddings": "embed-model",
                    "vision": "test-model",
                    "speech": "embed-model",
                },
            }
        }
    )


class PlannerServer:
    def __init__(self, responder, models=("model-a",)):
        self.posts: list[dict] = []
        self.gets: list[str] = []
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
                outer.gets.append(self.path)
                if self.path.endswith("/models"):
                    self._send({"data": [{"id": model} for model in models]})
                else:
                    self._send({"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.posts.append(body)
                self._send(responder(body, len(outer.posts)))

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    @property
    def requests(self):
        return self.gets + self.posts

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def chat_text(text):
    return {
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2},
    }


def chat_tool_call(name: str, arguments: dict):
    return {
        "choices": [
            {
                "message": {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(arguments)},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 3},
    }


class ModelPackageTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.model_dir = self.tmp / "models"
        self.first, self.second, self.projector, self.files = package_metadata(
            self.model_dir
        )
        self.config = build_package_config(
            self.first,
            package_files=self.files,
            base_url="http://127.0.0.1:1/v1",
        )
        self.app = make_app(self.tmp / "app", config=self.config)
        self.addCleanup(self.app.close)

    def open_same_db(self):
        app = SakuraApp.create(paths=self.app.paths, config=self.config)
        self.addCleanup(app.close)
        return app


class ModelPackageConfigTests(unittest.TestCase):
    def test_default_metadata_examples_and_validation(self):
        config = default_config()
        entry = config.catalog["qwen4-35b-a3b"]
        self.assertEqual(entry.license, "Apache-2.0")
        self.assertEqual(len(entry.package_files), 3)
        self.assertEqual(entry.package_files[0].path, "qwen4-iq3-xxs-00001-of-00002.gguf")
        self.assertEqual(entry.package_files[0].size_bytes, 17214963808)
        self.assertEqual(
            entry.package_files[0].sha256,
            "3a85f7f0f05de65cd2fded85d732eddeba26f4a8c5039ecc1ccc8911f3963834",
        )
        self.assertEqual(entry.package_files[2].role, "projector")
        payload = config.to_dict()["models"]["catalog"]["qwen4-35b-a3b"]
        self.assertEqual(payload["license"], "Apache-2.0")
        self.assertEqual(len(payload["package_files"]), 3)
        roundtrip = config_from_dict({"models": {"catalog": {"roundtrip": payload}}})
        self.assertEqual(
            [f.to_dict() for f in roundtrip.catalog["roundtrip"].package_files],
            payload["package_files"],
        )

        repo = Path(__file__).resolve().parents[1]
        from sakura.config import load_config

        for example in ("config.toml", "config-llama-cpp.toml"):
            loaded = load_config(repo / "examples" / example)
            primary = loaded.catalog[loaded.roles["primary"]]
            self.assertEqual(primary.license, "Apache-2.0")
            self.assertEqual(len(primary.package_files), 3)

        base_entry = {
            "provider": "llama-cpp-local",
            "model": "m",
            "model_path": "/tmp/m.gguf",
            "license": "Apache-2.0",
            "package_files": [
                {
                    "path": "m.gguf",
                    "sha256": "A" * 64,
                    "size_bytes": 10,
                }
            ],
        }
        parsed = config_from_dict(
            {"models": {"catalog": {"valid": base_entry, "embed": {"provider": "openai-local", "model": "e"}}}}
        )
        self.assertEqual(parsed.catalog["valid"].package_files[0].sha256, "a" * 64)
        # sha256: prefix accepted and normalized.
        prefixed = dict(base_entry)
        prefixed["package_files"] = [
            {**base_entry["package_files"][0], "sha256": "sha256:" + "b" * 64}
        ]
        parsed2 = config_from_dict({"models": {"catalog": {"valid2": prefixed}}})
        self.assertEqual(parsed2.catalog["valid2"].package_files[0].sha256, "b" * 64)

        invalid_entries = [
            ("absolute", {**base_entry, "package_files": [{**base_entry["package_files"][0], "path": "/tmp/m.gguf"}]}),
            ("traversal", {**base_entry, "package_files": [{**base_entry["package_files"][0], "path": "../m.gguf"}]}),
            ("tilde", {**base_entry, "package_files": [{**base_entry["package_files"][0], "path": "~/m.gguf"}]}),
            ("bad_sha", {**base_entry, "package_files": [{**base_entry["package_files"][0], "sha256": "xyz"}]}),
            ("zero_size", {**base_entry, "package_files": [{**base_entry["package_files"][0], "size_bytes": 0}]}),
            ("bool_size", {**base_entry, "package_files": [{**base_entry["package_files"][0], "size_bytes": True}]}),
            ("empty_files", {**base_entry, "package_files": []}),
            ("not_list", {**base_entry, "package_files": "m.gguf"}),
            ("empty_license", {**base_entry, "license": ""}),
            ("files_without_model_path", {**base_entry, "model_path": None}),
            (
                "duplicate",
                {
                    **base_entry,
                    "package_files": [
                        base_entry["package_files"][0],
                        base_entry["package_files"][0],
                    ],
                },
            ),
            (
                "missing_fields",
                {**base_entry, "package_files": [{"path": "m.gguf"}]},
            ),
        ]
        for label, entry in invalid_entries:
            with self.subTest(label=label):
                with self.assertRaises(ConfigError):
                    config_from_dict({"models": {"catalog": {label: entry}}})


class ModelPackageVerificationTests(ModelPackageTestBase):
    def test_unverified_verify_cache_persist_and_no_hashing_on_inspect(self):
        manager = self.app.model_packages
        row = self.app.db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='model_package_verifications'"
        ).fetchone()
        self.assertIsNotNone(row)
        columns = {
            item[1]
            for item in self.app.db.conn.execute("PRAGMA table_info(model_calls)")
        }
        self.assertIn("package_digest", columns)

        with mock.patch(
            "sakura.model_packages._hash_file", side_effect=AssertionError("no hash")
        ):
            before = manager.inspect_role("primary")
            self.assertEqual(before["status"], "unverified")
            self.assertFalse(before["ok"])
            self.assertTrue(before["applicable"])
            self.assertTrue(before["metadata_complete"])
            self.assertEqual(before["license"], "Apache-2.0")
            self.assertEqual(len(before["package_digest"]), 64)
            self.assertEqual(len(before["expected_files"]), 3)
            self.assertEqual(before["files"], [])
            with self.assertRaises(ModelPackageVerificationError) as ctx:
                manager.require_role("primary")
            self.assertEqual(ctx.exception.status, "unverified")
            self.assertIn("sakura models verify primary", str(ctx.exception))
            self.assertEqual(ctx.exception.package_digest, before["package_digest"])

        verified = manager.verify_role("primary")
        self.assertEqual(verified["status"], "verified")
        self.assertTrue(verified["ok"])
        self.assertTrue(verified["verified"])
        self.assertTrue(verified["cache_written"])
        self.assertEqual(verified["package_digest"], before["package_digest"])
        self.assertEqual(verified["license"], "Apache-2.0")
        self.assertIsNotNone(verified["verified_at"])
        self.assertEqual(len(verified["files"]), 3)
        for item in verified["files"]:
            self.assertTrue(item["ok"], item)
            self.assertEqual(item["sha256"], item["expected_sha256"])
            self.assertEqual(item["size_bytes"], item["expected_size_bytes"])
            self.assertIsInstance(item["fingerprint"], dict)
            for key in ("dev", "ino", "size", "mtime_ns", "ctime_ns"):
                self.assertIn(key, item["fingerprint"])

        cached = self.app.db.conn.execute(
            "SELECT * FROM model_package_verifications WHERE catalog_entry='test-model'"
        ).fetchone()
        self.assertEqual(cached["status"], "verified")
        self.assertEqual(cached["package_digest"], verified["package_digest"])
        self.assertEqual(cached["license"], "Apache-2.0")
        self.assertIsNotNone(cached["verified_at"])

        with mock.patch(
            "sakura.model_packages._hash_file", side_effect=AssertionError("no hash")
        ):
            after = manager.inspect_role("primary")
            self.assertEqual(after["status"], "verified")
            self.assertTrue(after["ok"])
            self.assertTrue(after["verified"])
            self.assertEqual(after["package_digest"], verified["package_digest"])
            self.assertEqual(len(after["files"]), 3)
            proof = manager.require_role("primary")
            self.assertEqual(proof["status"], "verified")
            self.assertEqual(proof["package_digest"], verified["package_digest"])

            restarted = self.open_same_db()
            persisted = restarted.model_packages.inspect_role("primary")
            self.assertEqual(persisted["status"], "verified")
            self.assertEqual(persisted["package_digest"], verified["package_digest"])

        not_applicable = manager.inspect_role("embeddings")
        self.assertEqual(not_applicable["status"], "not_applicable")
        self.assertFalse(not_applicable["applicable"])
        self.assertTrue(not_applicable["ok"])
        self.assertIsNone(manager.require_role("embeddings"))
        verified_embed = manager.verify_role("embeddings")
        self.assertEqual(verified_embed["status"], "not_applicable")
        self.assertTrue(verified_embed["ok"])

    def test_stale_tampered_failed_and_reverified_cycle(self):
        manager = self.app.model_packages
        verified = manager.verify_role("primary")
        digest = verified["package_digest"]
        original_first = self.first.read_bytes()

        # Same-size content change is detected by fingerprint without hashing on inspect/use.
        self.first.write_bytes(b"X" * len(original_first))
        with mock.patch(
            "sakura.model_packages._hash_file", side_effect=AssertionError("no hash")
        ):
            stale = manager.inspect_role("primary")
            self.assertEqual(stale["status"], "stale")
            self.assertFalse(stale["ok"])
            self.assertIn("fingerprint changed", stale["error"])
            self.assertIn("sakura models verify primary", stale["error"])
            with self.assertRaises(ModelPackageVerificationError) as ctx:
                manager.require_role("primary")
            self.assertEqual(ctx.exception.status, "stale")
            self.assertEqual(ctx.exception.package_digest, digest)

        # Also truncate a second file so verify reports both digest and size mismatch.
        self.second.write_bytes(b"short")
        failed = manager.verify_role("primary")
        self.assertEqual(failed["status"], "failed")
        self.assertFalse(failed["ok"])
        self.assertFalse(failed["verified"])
        self.assertIsNone(failed["verified_at"])
        self.assertIn("sha256 mismatch", failed["error"])
        self.assertIn("size mismatch", failed["error"])
        by_path = {item["path"]: item for item in failed["files"]}
        self.assertFalse(by_path[self.first.name]["ok"])
        self.assertFalse(by_path[self.second.name]["ok"])
        self.assertTrue(by_path[self.projector.name]["ok"])
        cached = self.app.db.conn.execute(
            "SELECT status, error, verified_at FROM model_package_verifications WHERE catalog_entry='test-model'"
        ).fetchone()
        self.assertEqual(cached["status"], "failed")
        self.assertIsNone(cached["verified_at"])
        self.assertIn("sha256 mismatch", cached["error"])
        inspected_failed = manager.inspect_role("primary")
        self.assertEqual(inspected_failed["status"], "failed")
        self.assertFalse(inspected_failed["ok"])
        with self.assertRaises(ModelPackageVerificationError) as ctx:
            manager.require_role("primary")
        self.assertEqual(ctx.exception.status, "failed")

        # Restoring bytes alone does not bypass verification: cache still marks failed.
        self.first.write_bytes(original_first)
        self.second.write_bytes(b"beta-shard-bytes-v1")
        self.assertEqual(manager.inspect_role("primary")["status"], "failed")
        restored = manager.verify_role("primary")
        self.assertEqual(restored["status"], "verified")
        self.assertEqual(restored["package_digest"], digest)
        self.assertEqual(manager.inspect_role("primary")["status"], "verified")

        # Missing file is fail-closed and verify records the missing file failure.
        self.projector.unlink()
        missing = manager.inspect_role("primary")
        self.assertEqual(missing["status"], "missing")
        self.assertFalse(missing["ok"])
        self.assertIn(self.projector.name, missing["error"])
        failed_missing = manager.verify_role("primary")
        self.assertEqual(failed_missing["status"], "failed")
        self.assertIn("mmproj.gguf", failed_missing["error"])
        missing_file = next(
            item for item in failed_missing["files"] if item["path"] == self.projector.name
        )
        self.assertFalse(missing_file["ok"])
        self.assertIn("No such file", missing_file["error"])

    def test_metadata_incomplete_and_primary_must_be_declared(self):
        cases = [
            (
                "no_metadata",
                build_package_config(
                    self.first, include_license=False, include_files=False
                ),
                ["license", "package_files"],
            ),
            (
                "license_only",
                build_package_config(
                    self.first,
                    include_license=True,
                    include_files=False,
                ),
                ["package_files"],
            ),
            (
                "files_no_license",
                build_package_config(
                    self.first,
                    include_license=False,
                    include_files=True,
                    package_files=self.files,
                ),
                ["license"],
            ),
            (
                "primary_not_listed",
                build_package_config(
                    self.first,
                    include_license=True,
                    include_files=True,
                    package_files=[self.files[1]],
                ),
                ["primary model_path in package_files"],
            ),
        ]
        for index, (label, config, expected_missing) in enumerate(cases):
            with self.subTest(label=label):
                app = make_app(self.tmp / f"incomplete-{index}", config=config)
                self.addCleanup(app.close)
                inspected = app.model_packages.inspect_role("primary")
                self.assertEqual(inspected["status"], "metadata_incomplete")
                self.assertFalse(inspected["ok"])
                self.assertFalse(inspected["metadata_complete"])
                self.assertIsNone(inspected["package_digest"])
                self.assertEqual(inspected["missing_metadata"], expected_missing)
                self.assertIn("metadata incomplete", inspected["error"])
                verified = app.model_packages.verify_role("primary")
                self.assertEqual(verified["status"], "metadata_incomplete")
                self.assertFalse(verified["ok"])
                self.assertFalse(verified["cache_written"])
                with self.assertRaises(ModelPackageVerificationError) as ctx:
                    app.model_packages.require_role("primary")
                self.assertEqual(ctx.exception.status, "metadata_incomplete")
                row = app.db.conn.execute(
                    "SELECT * FROM model_package_verifications WHERE catalog_entry='test-model'"
                ).fetchone()
                self.assertIsNone(row)

    def test_symlinked_shard_verification_and_retarget(self):
        shared_dir = self.tmp / "shared"
        shared_dir.mkdir()
        shared = shared_dir / "shared.gguf"
        shared.write_bytes(b"shared-shard-bytes")
        link = self.model_dir / "model-00002-of-00002.gguf"
        link.unlink()
        link.symlink_to(shared)
        files = [
            self.files[0],
            {**self.files[1], "sha256": sha256_bytes(shared.read_bytes()), "size_bytes": shared.stat().st_size},
            self.files[2],
        ]
        config = build_package_config(
            self.first,
            package_files=files,
            base_url="http://127.0.0.1:1/v1",
        )
        app = make_app(self.tmp / "symlink-app", config=config)
        self.addCleanup(app.close)
        verified = app.model_packages.verify_role("primary")
        self.assertEqual(verified["status"], "verified", verified.get("error"))
        by_path = {item["path"]: item for item in verified["files"]}
        self.assertEqual(
            by_path["model-00002-of-00002.gguf"]["absolute_path"], str(link)
        )
        self.assertEqual(app.model_packages.inspect_role("primary")["status"], "verified")

        tampered = shared_dir / "tampered.gguf"
        tampered.write_bytes(b"tampered-shard-bytes")
        link.unlink()
        link.symlink_to(tampered)
        stale = app.model_packages.inspect_role("primary")
        self.assertEqual(stale["status"], "stale")
        failed = app.model_packages.verify_role("primary")
        self.assertEqual(failed["status"], "failed")
        self.assertIn("mismatch", failed["error"])

        link.unlink()
        link.symlink_to(shared)
        again = app.model_packages.verify_role("primary")
        self.assertEqual(again["status"], "verified", again.get("error"))

    def test_planner_fail_closed_and_digest_in_model_calls_audit_and_health(self):
        server = PlannerServer(
            lambda body, n: (
                chat_tool_call("cap_system__status", {})
                if n == 1
                else chat_text("done")
            )
        )
        self.addCleanup(server.close)
        config = build_package_config(
            self.first,
            base_url=server.base_url,
            package_files=self.files,
            model="model-a",
        )
        app = make_app(self.tmp / "planner-app", config=config)
        self.addCleanup(app.close)
        expected_digest = app.model_packages.inspect_role("primary")["package_digest"]

        blocked = app.planner.ask("check status", save=False)
        self.assertEqual(blocked.status, "model_verification_failed")
        self.assertIn("sakura models verify primary", blocked.error)
        self.assertEqual(blocked.model_package["status"], "unverified")
        self.assertEqual(blocked.model_package["package_digest"], expected_digest)
        self.assertEqual(server.gets, [])
        self.assertEqual(server.posts, [])
        call_row = app.db.conn.execute(
            "SELECT status, package_digest, error FROM model_calls ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual(call_row["status"], "verification_failed")
        self.assertEqual(call_row["package_digest"], expected_digest)
        self.assertIn("sakura models verify primary", call_row["error"])
        self.assertEqual(
            app.db.conn.execute("SELECT COUNT(*) FROM execution_records").fetchone()[0], 0
        )

        verified = app.model_packages.verify_role("primary")
        self.assertEqual(verified["status"], "verified")
        result = app.planner.ask("check status", save=False)
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(result.answer, "done")
        self.assertEqual(result.model_package["status"], "verified")
        self.assertEqual(result.model_package["package_digest"], expected_digest)
        self.assertEqual(result.model_package["license"], "Apache-2.0")
        self.assertEqual(result.to_dict()["model_package"]["package_digest"], expected_digest)
        self.assertEqual(len(server.posts), 2)
        rows = app.db.conn.execute(
            "SELECT status, package_digest FROM model_calls ORDER BY id DESC LIMIT 2"
        ).fetchall()
        self.assertEqual([row["status"] for row in reversed(rows)], ["tool_calls", "ok"])
        self.assertTrue(all(row["package_digest"] == expected_digest for row in rows))

        step = result.steps[0]
        self.assertEqual(step["status"], "succeeded")
        audit_record = app.audit.get(step["audit_id"])
        package_detail = audit_record["details"]["model_package"]
        self.assertEqual(package_detail["package_digest"], expected_digest)
        self.assertEqual(package_detail["license"], "Apache-2.0")
        self.assertEqual(package_detail["catalog_entry"], "test-model")
        self.assertEqual(package_detail["status"], "verified")
        self.assertTrue(app.audit.verify_chain()["ok"])

        health = app.model_packages.summary()
        self.assertEqual(health["test-model"]["status"], "verified")
        self.assertEqual(health["test-model"]["package_digest"], expected_digest)
        self.assertEqual(health["test-model"]["license"], "Apache-2.0")


class ModelPackagesCliTests(ModelPackageTestBase):
    def setUp(self):
        super().setUp()
        self.cli_home = self.tmp / "cli-home"
        self.cli_home.mkdir()
        self.config_path = self.cli_home / "config.toml"
        cli_config = build_package_config(
            self.first,
            base_url="http://127.0.0.1:1/v1",
            provider_type="llama_cpp",
            package_files=self.files,
            provider_binary="llama-server",
        )
        self.config_path.write_text(_toml_dumps(cli_config.to_dict()), encoding="utf-8")
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env.update(
            {
                "PYTHONPATH": str(REPO / "src"),
                "HOME": str(self.cli_home),
                "SAKURA_HOME": str(self.cli_home / "sakura-home"),
                "SAKURA_CONFIG": str(self.config_path),
            }
        )

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )

    def test_cli_verify_health_status_audit_and_errors(self):
        res = self.run_cli("models", "verify", "primary", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        verified = json.loads(res.stdout)
        self.assertEqual(verified["status"], "verified")
        self.assertEqual(verified["license"], "Apache-2.0")
        digest = verified["package_digest"]
        self.assertEqual(len(digest), 64)
        self.assertEqual(len(verified["files"]), 3)

        res = self.run_cli("models", "verify", "primary")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("status: verified", res.stdout)
        self.assertIn("license: Apache-2.0", res.stdout)
        self.assertIn(digest, res.stdout)

        res = self.run_cli("models", "verify", "embeddings", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "not_applicable")

        res = self.run_cli("health", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        health = json.loads(res.stdout)
        self.assertEqual(health["model_packages"]["test-model"]["status"], "verified")
        self.assertEqual(health["model_packages"]["test-model"]["package_digest"], digest)
        res = self.run_cli("health")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("model packages:", res.stdout)
        self.assertIn(digest, res.stdout)

        res = self.run_cli("models", "show", "primary", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            json.loads(res.stdout)["package_verification"]["status"], "verified"
        )
        res = self.run_cli("models", "status", "--no-probe", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        primary_row = next(
            row for row in json.loads(res.stdout) if row["role"] == "primary"
        )
        self.assertEqual(primary_row["package_verification"]["package_digest"], digest)
        res = self.run_cli("models", "launch-command", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            json.loads(res.stdout)["package_verification"]["status"], "verified"
        )

        # Tampering surfaces as stale in health/show (without hashing), then failed on verify.
        self.first.write_bytes(b"X" * self.first.stat().st_size)
        res = self.run_cli("health", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        stale_health = json.loads(res.stdout)["model_packages"]["test-model"]
        self.assertEqual(stale_health["status"], "stale")
        self.assertIn("fingerprint changed", stale_health["error"])
        res = self.run_cli("models", "show", "primary", "--json")
        self.assertEqual(
            json.loads(res.stdout)["package_verification"]["status"], "stale"
        )
        res = self.run_cli("models", "verify", "primary", "--json")
        self.assertEqual(res.returncode, 1)
        failed = json.loads(res.stdout)
        self.assertEqual(failed["status"], "failed")
        self.assertFalse(failed["ok"])
        self.assertIn("sha256 mismatch", failed["error"])
        res = self.run_cli("models", "verify", "--all", "--json")
        self.assertEqual(res.returncode, 1)
        all_payload = json.loads(res.stdout)
        self.assertFalse(all_payload["ok"])
        self.assertEqual(len(all_payload["packages"]), 1)
        self.assertEqual(all_payload["packages"][0]["status"], "failed")

        res = self.run_cli("models", "verify", "--all", "primary")
        self.assertEqual(res.returncode, 1)
        self.assertIn("--all cannot be combined", res.stderr)

        self.first.write_bytes(b"alpha-model-bytes-v1")
        res = self.run_cli("models", "verify", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "verified")

    def test_cli_verify_metadata_incomplete_and_unknown_role(self):
        config = build_package_config(
            self.first, include_license=False, include_files=False
        )
        self.config_path.write_text(_toml_dumps(config.to_dict()), encoding="utf-8")
        res = self.run_cli("models", "verify", "primary", "--json")
        self.assertEqual(res.returncode, 1)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["status"], "metadata_incomplete")
        self.assertIn("license", payload["missing_metadata"])
        self.assertIn("package_files", payload["missing_metadata"])
        res = self.run_cli("models", "verify", "nope")
        self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
