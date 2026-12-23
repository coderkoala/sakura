import contextlib
import hashlib
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from support import make_app

from sakura.app import SakuraApp
from sakura.cli import _toml_dumps
from sakura.config import ROLE_NAMES, config_from_dict
from sakura.diagnostics import (
    DIAGNOSTICS_SCHEMA,
    build_diagnostics,
    diagnostics_digest,
    redact_data,
    verify_diagnostics_bundle,
)
from sakura.egress import GUARDED_CLI, socket_guard
from sakura.runtime import RuntimePaths

REPO = Path(__file__).resolve().parents[1]


class _RecordingServer:
    def __init__(self):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self):
                raw = json.dumps({"data": [{"id": "model-a"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                outer.requests.append(("GET", self.path))
                self._send()

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                outer.requests.append(("POST", self.path))
                self._send()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


class DiagnosticsTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "XDG_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env.update(
            {
                "HOME": str(self.home),
                "SAKURA_HOME": str(self.sakura_home),
                "SAKURA_CONFIG": str(self.sakura_home / "config.toml"),
                "PYTHONPATH": str(REPO / "src"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "DIAG_API_KEY": "SENTINEL_ENV_VALUE",
            }
        )
        model_dir = self.tmp / "SENTINEL_MODEL_DIR"
        model_dir.mkdir()
        self.model_file = model_dir / "model.gguf"
        self.model_file.write_bytes(b"diagnostics-model-bytes")
        digest = hashlib.sha256(self.model_file.read_bytes()).hexdigest()
        self.config = config_from_dict(
            {
                "models": {
                    "providers": {
                        "test-provider": {
                            "type": "openai_compatible",
                            "base_url": "http://SENTINEL_USER:SENTINEL_PASS@127.0.0.1:1/v1",
                            "locality": "local",
                            "timeout_s": 0.2,
                            "api_key_env": "DIAG_API_KEY",
                        }
                    },
                    "catalog": {
                        "test-model": {
                            "provider": "test-provider",
                            "model": "model-a",
                            "model_path": str(self.model_file),
                            "context_length": 4096,
                            "context_extended": 8192,
                            "license": "Apache-2.0",
                            "package_files": [
                                {
                                    "path": self.model_file.name,
                                    "sha256": digest,
                                    "size_bytes": self.model_file.stat().st_size,
                                    "role": "model",
                                }
                            ],
                        }
                    },
                    "roles": {role: "test-model" for role in ROLE_NAMES},
                }
            }
        )
        self.config_path = self.sakura_home / "config.toml"
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(_toml_dumps(self.config.to_dict()), encoding="utf-8")
        self.config_path.chmod(0o600)

    def open_app(self, config=None):
        app = SakuraApp.create(
            paths=RuntimePaths.from_env(self.env), config=config or self.config
        )
        self.addCleanup(app.close)
        return app

    def run_cli(self, *args, env_extra=None, cwd=None):
        env = dict(self.env)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=env,
            cwd=str(cwd or self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )


class DiagnosticsContentTests(DiagnosticsTestBase):
    def test_bundle_schema_integrity_redaction_and_no_user_content(self):
        app = self.open_app()
        self.assertTrue(app.model_packages.verify_role("primary")["ok"])
        app.memory.add("user", "SENTINEL_MEMORY_CONTENT")
        app.memory.add("user", "SENTINEL_SENSITIVE_CONTENT", sensitivity="sensitive")
        app.conversations.append("conv_diag", "user", "SENTINEL_CONVERSATION_CONTENT")
        app.conversations.append("conv_diag", "assistant", "SENTINEL_ANSWER_CONTENT")
        docs_root = self.tmp / "SENTINEL_DOCS_DIR"
        docs_root.mkdir()
        (docs_root / "secret.txt").write_text("SENTINEL_DOCUMENT_CONTENT", encoding="utf-8")
        app.documents.add(docs_root)
        app.jobs.submit_reminder("SENTINEL_JOB_MESSAGE")
        app.jobs.run_once()
        app.executor.execute("memory.search", {"query": "SENTINEL_MEMORY_QUERY"})
        app.paths.manifest_path.write_text("{not valid json", encoding="utf-8")

        bundle = build_diagnostics(app, generated_at="2026-12-22T00:00:00+00:00")
        self.assertEqual(bundle["schema_version"], DIAGNOSTICS_SCHEMA)
        self.assertEqual(bundle["generated_at"], "2026-12-22T00:00:00+00:00")
        self.assertEqual(bundle["integrity"]["algorithm"], "sha256")
        self.assertEqual(bundle["integrity"]["digest"], diagnostics_digest(bundle))
        self.assertTrue(verify_diagnostics_bundle(bundle)["ok"])

        serialized = json.dumps(bundle, sort_keys=True, ensure_ascii=False)
        for sentinel in (
            "SENTINEL_MEMORY_CONTENT",
            "SENTINEL_SENSITIVE_CONTENT",
            "SENTINEL_CONVERSATION_CONTENT",
            "SENTINEL_ANSWER_CONTENT",
            "SENTINEL_DOCUMENT_CONTENT",
            "SENTINEL_JOB_MESSAGE",
            "SENTINEL_MEMORY_QUERY",
            "SENTINEL_ENV_VALUE",
            "DIAG_API_KEY",
            "SENTINEL_USER",
            "SENTINEL_PASS",
            "SENTINEL_MODEL_DIR",
            "SENTINEL_DOCS_DIR",
        ):
            self.assertNotIn(sentinel, serialized)
        self.assertNotIn(str(self.tmp), serialized)
        self.assertNotIn(str(self.home), serialized)
        self.assertNotIn(str(self.sakura_home), serialized)
        self.assertNotIn(socket.gethostname(), serialized)

        host = bundle["host"]
        self.assertNotIn("hostname", host)
        self.assertIn("memory", host)
        self.assertIn("disk", host)
        self.assertIn("gpus", host)
        self.assertIn("platform", host)

        providers = bundle["config"]["models"]["providers"]
        provider = next(item for item in providers if item["id"] == "test-provider")
        self.assertNotIn("base_url", provider)
        self.assertNotIn("api_key_env", provider)
        self.assertTrue(provider["api_key_env_configured"])
        self.assertTrue(provider["loopback_url"])
        self.assertEqual(provider["port"], 1)

        catalog = bundle["config"]["models"]["catalog"]
        test_model = next(item for item in catalog if item["name"] == "test-model")
        self.assertNotIn("model_path", test_model)
        self.assertTrue(test_model["model_path_configured"])
        self.assertEqual(test_model["license"], "Apache-2.0")
        self.assertEqual(test_model["package_files"][0]["sha256"], hashlib.sha256(self.model_file.read_bytes()).hexdigest())
        self.assertNotIn("path", test_model["package_files"][0])

        package = bundle["model_packages"]["test-model"]
        self.assertEqual(package["status"], "verified")
        self.assertTrue(package["ok"])
        self.assertEqual(package["license"], "Apache-2.0")
        self.assertEqual(len(package["package_digest"]), 64)
        for file_item in package["files"]:
            self.assertNotIn("absolute_path", file_item)
            self.assertNotIn("fingerprint", file_item)
            self.assertNotIn("dev", file_item)
            self.assertNotIn("ino", file_item)
            self.assertEqual(file_item["path"], "model.gguf")
        self.assertNotIn("roots_paths", bundle["documents"])
        self.assertEqual(bundle["documents"]["documents"], 1)
        self.assertEqual(bundle["documents"]["roots"], 1)
        self.assertEqual(bundle["database_counts"]["jobs"], 1)
        self.assertGreaterEqual(bundle["database_counts"]["audit_records"], 1)
        self.assertEqual(bundle["manifest"]["status"], "invalid")
        self.assertTrue(bundle["storage"]["ok"])
        self.assertNotIn("path", bundle["storage"]["checks"]["paths"]["items"]["database"])
        self.assertTrue(bundle["audit_chain"]["ok"])
        self.assertEqual(bundle["capabilities"]["count"], len(bundle["capabilities"]["ids"]))
        self.assertIn("files.search", bundle["capabilities"]["ids"])
        self.assertEqual(bundle["redactions"]["applied"], bool(bundle["redactions"]["categories"]))

    def test_redaction_pass_removes_secrets_paths_identity_and_records_counts(self):
        raw = {
            "url": "http://bob:SENTINEL_URL_PASS@example.test/v1?token=SENTINEL_QUERY_TOKEN",
            "secret": "api_key=SENTINEL_API_KEY",
            "bearer": "Authorization: Bearer SENTINEL_BEARER_TOKEN",
            "private_key": "-----BEGIN PRIVATE KEY-----\nSENTINEL_PEM\n-----END PRIVATE KEY-----",
            "token": "sk-SENTINELTOKEN1234567890",
            "email": "carol@example.test",
            "path": "/home/alice/project/secret.txt",
            "sakura_path": "/home/alice/sakura/sakura.db",
            "tilde": "~/notes.txt and ~/other.txt",
            "username": "alice",
            "hostname": "laptop-sentinel",
        }
        redacted, counts = redact_data(
            raw,
            paths=[
                ("/home/alice", "$HOME"),
                ("/home/alice/sakura", "$SAKURA_HOME"),
            ],
            usernames=["alice"],
            hostnames=["laptop-sentinel"],
        )
        serialized = json.dumps(redacted, sort_keys=True)
        for sentinel in (
            "SENTINEL_URL_PASS",
            "SENTINEL_QUERY_TOKEN",
            "SENTINEL_API_KEY",
            "SENTINEL_BEARER_TOKEN",
            "SENTINEL_PEM",
            "SENTINELTOKEN1234567890",
            "carol@example.test",
            "/home/alice",
            "alice",
            "laptop-sentinel",
            "~/notes.txt",
            "~/other.txt",
        ):
            self.assertNotIn(sentinel, serialized)
        self.assertEqual(redacted["path"], "$HOME/project/secret.txt")
        self.assertEqual(redacted["sakura_path"], "$SAKURA_HOME/sakura.db")
        self.assertEqual(redacted["tilde"], "$HOME/notes.txt and $HOME/other.txt")
        self.assertEqual(redacted["username"], "<user>")
        self.assertEqual(redacted["hostname"], "<hostname>")
        self.assertIn("url", counts)
        self.assertIn("path", counts)
        self.assertIn("username", counts)
        self.assertIn("hostname", counts)
        self.assertIn("private_key", counts)
        self.assertIn("email", counts)
        self.assertIn("token", counts)
        self.assertIn("secret", counts)

    def test_build_diagnostics_offline_no_probe_and_tamper_verification(self):
        server = _RecordingServer()
        self.addCleanup(server.close)
        config = config_from_dict(
            {
                "models": {
                    "providers": {
                        "fake": {
                            "type": "openai_compatible",
                            "base_url": server.url,
                            "locality": "local",
                            "timeout_s": 1.0,
                        }
                    },
                    "catalog": {
                        "test-model": {
                            "provider": "fake",
                            "model": "model-a",
                            "context_length": 4096,
                            "context_extended": 8192,
                        }
                    },
                    "roles": {role: "test-model" for role in ROLE_NAMES},
                }
            }
        )
        app = make_app(self.tmp / "offline-app", config=config)
        self.addCleanup(app.close)
        with socket_guard() as violations:
            bundle = build_diagnostics(app)
        self.assertEqual(violations, [])
        self.assertEqual(server.requests, [])
        self.assertEqual({item["probe"] for item in bundle["model_roles"]}, {"not_probed"})
        self.assertTrue(verify_diagnostics_bundle(bundle)["ok"])

        tampered = json.loads(json.dumps(bundle))
        tampered["host"]["cpu_count"] = (tampered["host"]["cpu_count"] or 0) + 1
        result = verify_diagnostics_bundle(tampered)
        self.assertFalse(result["ok"])
        self.assertNotEqual(result["expected"], result["stored"])
        self.assertFalse(verify_diagnostics_bundle({"schema_version": "wrong"})["ok"])
        self.assertFalse(verify_diagnostics_bundle([])["ok"])


    def test_redaction_edge_cases(self):
        token = "hf_" + "a" * 24
        redacted, counts = redact_data(
            {
                "/home/alice/m.gguf": 1,
                "alice": "plain identifiers stay, they are schema keys",
                "json": '{"password": "hunter2"}',
                "env": "HF_TOKEN=opaque-value",
                "bare": token,
                "host": "box.local",
                "sibling": "/home/alice2/private",
                "metric": "max_tokens: 512",
            },
            paths=[("/home/alice", "$HOME")],
            usernames=["alice"],
            hostnames=["box"],
        )
        text = json.dumps(redacted)
        for leaked in ("hunter2", "opaque-value", token, "box.local", "alice2", "/home/alice"):
            self.assertNotIn(leaked, text)
        self.assertEqual(redacted["$HOME/m.gguf"], 1)
        self.assertIn("alice", redacted)
        self.assertEqual(redacted["metric"], "max_tokens: 512")
        self.assertEqual(counts["secret"], 2)

        collided, _ = redact_data({"/srv/a/x": 1, "/srv/b/y": 2})
        self.assertEqual(sorted(collided.values()), [1, 2])


class DiagnosticsCliTests(DiagnosticsTestBase):
    def test_cli_stdout_out_permissions_overwrite_force_and_no_egress(self):
        add = self.run_cli("memory", "add", "--scope", "user", "SENTINEL_CLI_MEMORY", "--json")
        self.assertEqual(add.returncode, 0, add.stderr)

        res = self.run_cli("diagnostics")
        self.assertEqual(res.returncode, 0, res.stderr)
        bundle = json.loads(res.stdout)
        self.assertEqual(bundle["schema_version"], DIAGNOSTICS_SCHEMA)
        self.assertTrue(verify_diagnostics_bundle(bundle)["ok"])
        self.assertNotIn("SENTINEL_CLI_MEMORY", res.stdout)
        self.assertNotIn("SENTINEL_ENV_VALUE", res.stdout)
        self.assertNotIn("SENTINEL_PASS", res.stdout)
        self.assertNotIn(str(self.tmp), res.stdout)
        self.assertNotIn(socket.gethostname(), res.stdout)
        self.assertFalse(any("diag" in path.name for path in self.tmp.iterdir()))

        # Guarded child: diagnostics makes no socket/DNS calls.
        log = self.tmp / "diag-egress.log"
        guarded = subprocess.run(
            [*GUARDED_CLI, str(log), "--config", str(self.config_path), "diagnostics"],
            env=self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(guarded.returncode, 0, guarded.stderr)
        self.assertTrue(verify_diagnostics_bundle(json.loads(guarded.stdout))["ok"])
        self.assertFalse(log.exists(), log.read_text() if log.exists() else "")

        # --out: new private parent, 0600 file, receipt JSON, atomic/no temp leftovers.
        out = self.tmp / "private-out" / "bundle.json"
        res = self.run_cli("diagnostics", "--out", str(out), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        receipt = json.loads(res.stdout)
        self.assertTrue(receipt["ok"])
        self.assertEqual(Path(receipt["path"]), out)
        self.assertEqual(receipt["mode"], "0600")
        self.assertEqual(receipt["schema_version"], DIAGNOSTICS_SCHEMA)
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(out.parent.stat().st_mode), 0o700)
        self.assertEqual(sorted(p.name for p in out.parent.iterdir()), ["bundle.json"])
        written = json.loads(out.read_text(encoding="utf-8"))
        self.assertTrue(verify_diagnostics_bundle(written)["ok"])
        self.assertEqual(receipt["digest"], written["integrity"]["digest"])
        self.assertEqual(receipt["bytes"], len(out.read_bytes()))

        original = out.read_bytes()
        res = self.run_cli("diagnostics", "--out", str(out), "--json")
        self.assertEqual(res.returncode, 1)
        self.assertIn("already exists", res.stderr)
        self.assertEqual(out.read_bytes(), original)
        res = self.run_cli("diagnostics", "--out", str(out), "--force", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(sorted(p.name for p in out.parent.iterdir()), ["bundle.json"])
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)

        # Output inside Sakura's data dir keeps the nested directory private too.
        inside = self.sakura_home / "diagnostics" / "bundle.json"
        res = self.run_cli("diagnostics", "--out", str(inside))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Wrote diagnostics bundle", res.stdout)
        self.assertEqual(stat.S_IMODE(inside.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(inside.parent.stat().st_mode), 0o700)

        # Damaged DB and missing config fail clearly and leave files untouched.
        damaged = self.tmp / "damaged.db"
        damaged.write_bytes(b"not a database\n" * 100)
        before = damaged.read_bytes()
        res = self.run_cli("diagnostics", "--json", env_extra={"SAKURA_DB": str(damaged)})
        self.assertEqual(res.returncode, 1)
        self.assertNotIn("Traceback", res.stderr)
        self.assertIn("database", res.stderr.lower())
        self.assertEqual(damaged.read_bytes(), before)
        missing = self.tmp / "missing.toml"
        res = self.run_cli("--config", str(missing), "diagnostics")
        self.assertEqual(res.returncode, 1)
        self.assertNotIn("Traceback", res.stderr)
        self.assertIn("config", res.stderr.lower())


if __name__ == "__main__":
    unittest.main()
