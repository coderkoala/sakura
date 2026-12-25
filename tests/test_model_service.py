import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from support import make_app, write_executable

from sakura.config import ROLE_NAMES, config_from_dict
from sakura.service import UNIT_NAME, ModelServiceError

REPO = Path(__file__).resolve().parents[1]

FAKE_LLAMA = """#!/usr/bin/env python3
print("fake llama-server")
"""

FAKE_SYSTEMCTL = """#!/usr/bin/env python3
import json, os, pathlib, sys

raw = sys.argv[1:]
log_path = pathlib.Path(os.environ["FAKE_SYSTEMCTL_LOG"])
with log_path.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(raw) + "\\n")
if not raw or raw[0] != "--user":
    print("systemctl must be called with --user", file=sys.stderr)
    sys.exit(97)
args = raw[1:]
if not args:
    sys.exit(2)
cmd = args[0]
fail = os.environ.get("FAKE_SYSTEMCTL_FAIL_CMD")
if fail and cmd == fail:
    print(f"{cmd} failed as requested", file=sys.stderr)
    sys.exit(5)
state_path = pathlib.Path(os.environ["FAKE_SYSTEMCTL_STATE"])
state = {"active": False, "enabled": False}
if state_path.exists():
    state = json.loads(state_path.read_text(encoding="utf-8"))
if cmd == "daemon-reload":
    sys.exit(0)
if cmd == "start":
    state["active"] = True
elif cmd == "stop":
    state["active"] = False
elif cmd == "restart":
    state["active"] = True
elif cmd == "enable":
    state["enabled"] = True
elif cmd == "disable":
    state["enabled"] = False
    if "--now" in args:
        state["active"] = False
elif cmd == "show":
    active = bool(state.get("active"))
    enabled = bool(state.get("enabled"))
    print(f"LoadState=loaded")
    print(f"ActiveState={'active' if active else 'inactive'}")
    print(f"SubState={'running' if active else 'dead'}")
    print(f"UnitFileState={'enabled' if enabled else 'disabled'}")
    print(f"FragmentPath={os.environ.get('FAKE_SYSTEMCTL_FRAGMENT', '')}")
    sys.exit(0)
elif cmd == "is-active":
    active = bool(state.get("active"))
    print("active" if active else "inactive")
    sys.exit(0 if active else 3)
else:
    print(f"unsupported command: {cmd}", file=sys.stderr)
    sys.exit(2)
state_path.write_text(json.dumps(state), encoding="utf-8")
sys.exit(0)
"""


def service_config(
    binary: Path,
    model_path: Path,
    *,
    base_url: str = "http://127.0.0.1:8099/v1",
    model: str = "model-a",
    context_mode: str = "default",
    inference_profile: str = "expert-cache-8k",
):
    package_bytes = model_path.read_bytes()
    package_sha = hashlib.sha256(package_bytes).hexdigest()
    return config_from_dict(
        {
            "models": {
                "context_mode": context_mode,
                "inference_profile": inference_profile,
                "providers": {
                    "llama-test": {
                        "type": "llama_cpp",
                        "base_url": base_url,
                        "locality": "local",
                        "binary": str(binary),
                        "model_path": str(model_path),
                        "timeout_s": 2.0,
                    },
                    "openai-local": {
                        "type": "openai_compatible",
                        "base_url": "http://127.0.0.1:1/v1",
                        "locality": "local",
                        "timeout_s": 1.0,
                    },
                },
                "catalog": {
                    "test-model": {
                        "provider": "llama-test",
                        "model": model,
                        "model_path": str(model_path),
                        "context_length": 8192,
                        "context_extended": 16384,
                        "license": "Apache-2.0",
                        "package_files": [
                            {
                                "path": model_path.name,
                                "sha256": package_sha,
                                "size_bytes": len(package_bytes),
                                "role": "model",
                            }
                        ],
                    },
                    "embed-model": {
                        "provider": "openai-local",
                        "model": "embed-a",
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


class EndpointServer:
    def __init__(self, model: str = "model-a"):
        self.model = model
        self.requests: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                outer.requests.append(self.path)
                if self.path.rstrip("/").endswith("/models"):
                    raw = json.dumps({"data": [{"id": outer.model}]}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_response(404)
                    self.end_headers()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


class ModelServiceTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.binary = write_executable(self.bin_dir / "llama-server", FAKE_LLAMA)
        self.model = self.tmp / "model.gguf"
        self.model.write_bytes(b"GGUF")
        self.config = service_config(self.binary, self.model)
        self.app = self.make_app(self.tmp / "app", self.config)
        verified = self.app.model_packages.verify_role("primary")
        self.assertTrue(verified["ok"], verified)
        self.fake_systemd_bin = self.tmp / "fake-systemd-bin"
        self.fake_systemd_bin.mkdir()
        write_executable(self.fake_systemd_bin / "systemctl", FAKE_SYSTEMCTL)
        self.sys_log = self.tmp / "systemctl.log"
        self.sys_state = self.tmp / "systemctl-state.json"

    def make_app(self, directory: Path, config):
        app = make_app(directory, config=config)
        self.addCleanup(app.close)
        return app

    def systemctl_env(self, *, fail_cmd: str | None = None, extra_path: bool = True):
        env = dict(os.environ)
        env["FAKE_SYSTEMCTL_LOG"] = str(self.sys_log)
        env["FAKE_SYSTEMCTL_STATE"] = str(self.sys_state)
        if fail_cmd:
            env["FAKE_SYSTEMCTL_FAIL_CMD"] = fail_cmd
        else:
            env.pop("FAKE_SYSTEMCTL_FAIL_CMD", None)
        if extra_path:
            env["PATH"] = f"{self.fake_systemd_bin}:{env.get('PATH', '')}"
        return env

    def systemctl_calls(self):
        if not self.sys_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.sys_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


class ModelServiceRenderTests(ModelServiceTestBase):
    def test_render_unit_profile_context_port_and_strict_paths(self):
        spec = self.app.model_service.render()
        self.assertEqual(spec["unit_name"], UNIT_NAME)
        self.assertEqual(spec["role"], "primary")
        self.assertEqual(spec["provider_id"], "llama-test")
        self.assertEqual(spec["model"], "model-a")
        self.assertEqual(spec["alias"], "model-a")
        self.assertEqual(spec["profile"], "expert-cache-8k")
        self.assertEqual(spec["context_length"], 8192)
        self.assertEqual(spec["port"], 8099)
        self.assertEqual(spec["binary"], str(self.binary.resolve()))
        self.assertEqual(spec["model_path"], str(self.model.resolve()))
        self.assertTrue(spec["model_exists"])
        self.assertEqual(spec["endpoint_url"], "http://127.0.0.1:8099/v1")
        self.assertEqual(len(spec["digest"]), 64)
        self.assertIn("--host", spec["argv"])
        self.assertEqual(spec["argv"][spec["argv"].index("--host") + 1], "127.0.0.1")
        self.assertIn("--offline", spec["argv"])
        self.assertNotIn("0.0.0.0", spec["unit"])
        self.assertNotIn("Environment=", spec["unit"])
        self.assertIn("[Unit]", spec["unit"])
        self.assertIn("[Service]", spec["unit"])
        self.assertIn("Restart=on-failure", spec["unit"])
        self.assertIn("[Install]", spec["unit"])
        self.assertIn("WantedBy=default.target", spec["unit"])
        self.assertEqual(spec["unit"].count("\nExecStart="), 1)
        self.assertIn(f"ExecStart={self.binary.resolve()}", spec["unit"])
        # Rendering is read-only: no unit file or systemctl call is produced.
        self.assertFalse(self.app.model_service.unit_path.exists())
        self.assertEqual(self.systemctl_calls(), [])

        extended = self.app.model_service.render(extended_context=True)
        self.assertEqual(extended["context_length"], 16384)
        self.assertIn("16384", extended["argv"])
        cpu = self.app.model_service.render(
            profile="cpu-moe-8k", port=9123, alias="custom-alias"
        )
        self.assertEqual(cpu["profile"], "cpu-moe-8k")
        self.assertEqual(cpu["port"], 9123)
        self.assertEqual(cpu["alias"], "custom-alias")
        self.assertIn("--cpu-moe", cpu["argv"])
        self.assertIn("-ngl", cpu["argv"])
        self.assertEqual(cpu["endpoint_url"], "http://127.0.0.1:9123/v1")

        extended_mode = service_config(self.binary, self.model, context_mode="extended")
        app2 = self.make_app(self.tmp / "app-extended", extended_mode)
        self.assertEqual(app2.model_service.render()["context_length"], 16384)

        missing = self.tmp / "missing.gguf"
        with self.assertRaises(ModelServiceError) as ctx:
            self.app.model_service.render(model_path=str(missing))
        self.assertIn("--allow-missing-model", str(ctx.exception))
        allowed = self.app.model_service.render(
            model_path=str(missing), allow_missing_model=True
        )
        self.assertFalse(allowed["model_exists"])
        self.assertEqual(allowed["model_path"], str(missing.resolve()))
        self.assertNotIn("--allow-missing-model", allowed["argv"])
        with self.assertRaises(ModelServiceError):
            self.app.model_service.render(profile="no-such-profile")
        with self.assertRaises(ModelServiceError):
            self.app.model_service.render(port=0)
        with self.assertRaises(ModelServiceError):
            self.app.model_service.render(port=70000)
        with self.assertRaises(ModelServiceError) as ctx:
            self.app.model_service.render("embeddings")
        self.assertIn("type='llama_cpp'", str(ctx.exception))

    def test_binary_validation_and_systemd_path_quoting(self):
        weird_dir = self.tmp / "dir with space %"
        weird_dir.mkdir()
        weird_binary = write_executable(weird_dir / "my llama-server", FAKE_LLAMA)
        weird_model = weird_dir / "model file %.gguf"
        weird_model.write_bytes(b"GGUF")
        config = service_config(weird_binary, weird_model)
        app = self.make_app(self.tmp / "weird-app", config)
        spec = app.model_service.render()
        exec_line = next(
            line for line in spec["unit"].splitlines() if line.startswith("ExecStart=")
        )
        self.assertIn("dir with space %%", exec_line)
        self.assertIn('"', exec_line)
        self.assertIn("my llama-server", exec_line)
        self.assertIn("model file %%.gguf", exec_line)

        missing_binary = self.tmp / "no-such-llama-server"
        config_missing = service_config(missing_binary, self.model)
        app_missing = self.make_app(self.tmp / "missing-bin-app", config_missing)
        with self.assertRaises(ModelServiceError) as ctx:
            app_missing.model_service.render()
        self.assertIn("binary not found", str(ctx.exception))

        non_exec = self.tmp / "not-executable"
        non_exec.write_text("#!/bin/sh\n", encoding="utf-8")
        non_exec.chmod(0o644)
        app_nonexec = self.make_app(
            self.tmp / "nonexec-app", service_config(non_exec, self.model)
        )
        with self.assertRaises(ModelServiceError) as ctx:
            app_nonexec.model_service.render()
        self.assertIn("not executable", str(ctx.exception))

        # A bare binary name is resolved from PATH to an absolute executable.
        config_bare = config_from_dict(
            {
                "models": {
                    "providers": {
                        "llama-test": {
                            "type": "llama_cpp",
                            "base_url": "http://127.0.0.1:8099/v1",
                            "locality": "local",
                            "binary": "llama-server",
                            "model_path": str(self.model),
                            "timeout_s": 2.0,
                        }
                    },
                    "catalog": {
                        "test-model": {
                            "provider": "llama-test",
                            "model": "model-a",
                            "model_path": str(self.model),
                        }
                    },
                    "roles": {role: "test-model" for role in ROLE_NAMES},
                }
            }
        )
        app_bare = self.make_app(self.tmp / "bare-app", config_bare)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin_dir)}, clear=False):
            bare = app_bare.model_service.render()
        self.assertEqual(bare["binary"], str(self.binary.resolve()))


class ModelServiceInstallTests(ModelServiceTestBase):
    def test_install_dry_run_modes_conflict_and_force(self):
        service = self.app.model_service
        custom_dir = self.tmp / "custom-systemd"
        dry = service.install(directory=custom_dir, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertFalse(dry["written"])
        self.assertTrue(dry["changed"])
        self.assertFalse(custom_dir.exists())

        installed = service.install(directory=custom_dir)
        unit_path = custom_dir / UNIT_NAME
        self.assertTrue(installed["written"])
        self.assertTrue(installed["changed"])
        self.assertEqual(unit_path.read_text(encoding="utf-8"), installed["unit"])
        self.assertEqual(stat.S_IMODE(unit_path.stat().st_mode), 0o600)
        self.assertTrue(installed["next_steps"])

        again = service.install(directory=custom_dir)
        self.assertFalse(again["written"])
        self.assertFalse(again["changed"])
        self.assertTrue(again["unchanged"])
        unit_path.chmod(0o644)
        tightened = service.install(directory=custom_dir)
        self.assertFalse(tightened["written"])
        self.assertTrue(tightened["permissions_changed"])
        self.assertEqual(stat.S_IMODE(unit_path.stat().st_mode), 0o600)

        unit_path.write_text("# locally modified\n", encoding="utf-8")
        with self.assertRaises(ModelServiceError) as ctx:
            service.install(directory=custom_dir)
        self.assertIn("--force", str(ctx.exception))
        self.assertEqual(unit_path.read_text(encoding="utf-8"), "# locally modified\n")
        forced = service.install(directory=custom_dir, force=True)
        self.assertTrue(forced["written"])
        self.assertTrue(forced["changed"])
        self.assertEqual(unit_path.read_text(encoding="utf-8"), forced["unit"])
        # Install never invokes systemctl (no auto-start/enable).
        self.assertEqual(self.systemctl_calls(), [])

    def test_lifecycle_dry_run_start_stop_restart_enable_disable_uninstall(self):
        service = self.app.model_service
        with self.assertRaises(ModelServiceError) as ctx:
            service.start()
        self.assertIn("not installed", str(ctx.exception))
        service.install()
        self.assertTrue(service.unit_path.exists())
        with mock.patch.dict(os.environ, self.systemctl_env()):
            dry = service.start(dry_run=True)
            self.assertTrue(dry["ok"])
            self.assertTrue(dry["dry_run"])
            self.assertEqual(
                dry["commands"],
                [
                    ["systemctl", "--user", "daemon-reload"],
                    ["systemctl", "--user", "start", UNIT_NAME],
                ],
            )
            self.assertEqual(self.systemctl_calls(), [])

            started = service.start()
            self.assertTrue(started["ok"], started["error"])
            self.assertEqual(
                self.systemctl_calls(),
                [["--user", "daemon-reload"], ["--user", "start", UNIT_NAME]],
            )
            status = service.status(probe=False)
            self.assertTrue(status["installed"])
            self.assertTrue(status["unit_matches_config"])
            self.assertTrue(status["systemd"]["available"])
            self.assertTrue(status["systemd"]["active"])
            self.assertEqual(status["systemd"]["active_state"], "active")
            self.assertEqual(status["systemd"]["sub_state"], "running")
            self.assertFalse(status["systemd"]["enabled"])
            self.assertFalse(status["health"]["probed"])
            self.assertEqual(status["health"]["detail"], "probe disabled")

            restarted = service.restart()
            self.assertTrue(restarted["ok"], restarted["error"])
            self.assertEqual(
                self.systemctl_calls()[-2:],
                [["--user", "daemon-reload"], ["--user", "restart", UNIT_NAME]],
            )
            enabled = service.enable()
            self.assertTrue(enabled["ok"], enabled["error"])
            self.assertEqual(
                self.systemctl_calls()[-2:],
                [["--user", "daemon-reload"], ["--user", "enable", UNIT_NAME]],
            )
            self.assertTrue(service.status(probe=False)["systemd"]["enabled"])
            disabled = service.disable()
            self.assertTrue(disabled["ok"], disabled["error"])
            self.assertEqual(self.systemctl_calls()[-1], ["--user", "disable", UNIT_NAME])
            self.assertFalse(service.status(probe=False)["systemd"]["enabled"])
            stopped = service.stop()
            self.assertTrue(stopped["ok"], stopped["error"])
            self.assertEqual(self.systemctl_calls()[-1], ["--user", "stop", UNIT_NAME])
            self.assertFalse(service.status(probe=False)["systemd"]["active"])

            # Start again so uninstall has an active/enabled unit to tear down.
            service.start()
            service.enable()
            calls_before = len(self.systemctl_calls())
            uninstall_dry = service.uninstall(dry_run=True)
            self.assertTrue(uninstall_dry["ok"])
            self.assertFalse(uninstall_dry["removed"])
            self.assertTrue(service.unit_path.exists())
            self.assertEqual(len(self.systemctl_calls()), calls_before)
            self.assertEqual(
                uninstall_dry["commands"][0],
                ["systemctl", "--user", "disable", "--now", UNIT_NAME],
            )
            self.assertEqual(uninstall_dry["planned_removals"], [str(service.unit_path)])

            uninstalled = service.uninstall()
            self.assertTrue(uninstalled["ok"], uninstalled["error"])
            self.assertTrue(uninstalled["removed"])
            self.assertFalse(service.unit_path.exists())
            self.assertEqual(
                self.systemctl_calls()[calls_before:],
                [
                    ["--user", "disable", "--now", UNIT_NAME],
                    ["--user", "daemon-reload"],
                ],
            )
            self.assertEqual(service.status(probe=False)["installed"], False)
        with self.assertRaises(ModelServiceError):
            service.uninstall()

    def test_systemctl_failure_and_missing_binary_are_clear(self):
        service = self.app.model_service
        service.install()
        with mock.patch.dict(os.environ, self.systemctl_env(fail_cmd="start")):
            failed = service.start()
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["returncode"], 5)
        self.assertIn("systemctl failed (exit 5)", failed["error"])
        self.assertIn("start failed as requested", failed["error"])
        self.assertEqual(len(failed["results"]), 2)
        self.assertEqual(failed["results"][0]["returncode"], 0)
        self.assertEqual(failed["results"][1]["returncode"], 5)

        with mock.patch.dict(os.environ, self.systemctl_env(), clear=False):
            service.enable()
            status = service.status(probe=False)
            self.assertTrue(status["systemd"]["enabled"])
            failed_uninstall = None
            with mock.patch.dict(
                os.environ, self.systemctl_env(fail_cmd="disable"), clear=False
            ):
                failed_uninstall = service.uninstall()
        self.assertFalse(failed_uninstall["ok"])
        self.assertFalse(failed_uninstall["removed"])
        self.assertTrue(service.unit_path.exists())
        self.assertIn("systemctl failed (exit 5)", failed_uninstall["error"])

        empty_dir = self.tmp / "empty-bin"
        empty_dir.mkdir()
        env = self.systemctl_env(extra_path=False)
        env["PATH"] = str(empty_dir)
        with mock.patch.dict(os.environ, env, clear=False):
            missing = service.stop()
            missing_status = service.status(probe=False)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["returncode"], 127)
        self.assertIn("executable not found: systemctl", missing["error"])
        self.assertFalse(missing_status["systemd"]["available"])
        self.assertIn("systemctl", missing_status["systemd"]["error"])

    def test_status_health_probe_loopback_and_config_match(self):
        server = EndpointServer("model-a")
        self.addCleanup(server.close)
        config = service_config(self.binary, self.model, base_url=server.base_url)
        app = self.make_app(self.tmp / "health-app", config)
        self.assertTrue(app.model_packages.verify_role("primary")["ok"])
        service = app.model_service
        service.install()
        with mock.patch.dict(os.environ, self.systemctl_env()):
            service.start()
            before = len(server.requests)
            no_probe = service.status(probe=False)
            self.assertEqual(len(server.requests), before)
            self.assertFalse(no_probe["health"]["probed"])
            result = service.status(probe=True, timeout_s=1.0)
            self.assertTrue(result["health"]["ok"], result["health"])
            self.assertTrue(result["health"]["reachable"])
            self.assertTrue(result["health"]["model_present"])
            self.assertEqual(result["health"]["models"], ["model-a"])
            self.assertEqual(result["endpoint_url"], server.base_url)
            self.assertTrue(result["systemd"]["active"])
            self.assertIn("/models", server.requests[-1])

            server.model = "different-model"
            mismatch = service.status(probe=True, timeout_s=1.0)
            self.assertFalse(mismatch["health"]["ok"])
            self.assertTrue(mismatch["health"]["reachable"])
            self.assertFalse(mismatch["health"]["model_present"])
            self.assertIn("not present", mismatch["health"]["detail"])

        # Installed overrides differ from config defaults until status uses the same options.
        override_app = self.make_app(
            self.tmp / "override-app",
            service_config(self.binary, self.model, base_url="http://127.0.0.1:8099/v1"),
        )
        self.assertTrue(override_app.model_packages.verify_role("primary")["ok"])
        override_app.model_service.install(port=9000)
        with mock.patch.dict(os.environ, self.systemctl_env()):
            default_status = override_app.model_service.status(probe=False)
            override_status = override_app.model_service.status(port=9000, probe=False)
        self.assertFalse(default_status["unit_matches_config"])
        self.assertTrue(override_status["unit_matches_config"])
        self.assertEqual(override_status["port"], 9000)
        self.assertEqual(override_status["endpoint_url"], "http://127.0.0.1:9000/v1")


class ModelServiceCliTests(ModelServiceTestBase):
    def setUp(self):
        super().setUp()
        self.cli_home = self.tmp / "cli-home"
        self.cli_home.mkdir()
        self.config_path = self.cli_home / "config.toml"
        self.cli_systemd_dir = self.cli_home / "systemd-user"
        self._write_cli_config(self.binary, self.model)
        self.cli_env = dict(os.environ)
        for key in list(self.cli_env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.cli_env.pop(key, None)
        self.cli_env.update(
            {
                "PYTHONPATH": str(REPO / "src"),
                "HOME": str(self.cli_home),
                "SAKURA_HOME": str(self.cli_home / "sakura-home"),
                "SAKURA_CONFIG": str(self.config_path),
                "SAKURA_SYSTEMD_DIR": str(self.cli_systemd_dir),
            }
        )

    def _write_cli_config(self, binary: Path, model: Path):
        roles = "\n".join(
            f'{role} = "{"embed-model" if role == "embeddings" else "test-model"}"'
            for role in ROLE_NAMES
        )
        model_bytes = model.read_bytes()
        model_sha = hashlib.sha256(model_bytes).hexdigest()
        text = f"""[models]
context_mode = "default"
inference_profile = "expert-cache-8k"

[models.providers.llama-test]
type = "llama_cpp"
base_url = "http://127.0.0.1:8099/v1"
locality = "local"
binary = {json.dumps(str(binary))}
model_path = {json.dumps(str(model))}
timeout_s = 2.0

[models.providers.openai-local]
type = "openai_compatible"
base_url = "http://127.0.0.1:1/v1"
locality = "local"
timeout_s = 1.0

[models.catalog.test-model]
provider = "llama-test"
model = "model-a"
model_path = {json.dumps(str(model))}
context_length = 8192
context_extended = 16384
license = "Apache-2.0"
package_files = [{{ path = {json.dumps(model.name)}, sha256 = {json.dumps(model_sha)}, size_bytes = {len(model_bytes)}, role = "model" }}]

[models.catalog.embed-model]
provider = "openai-local"
model = "embed-a"

[models.roles]
{roles}
"""
        self.config_path.write_text(text, encoding="utf-8")

    def run_cli(self, *args, fake_systemd: bool = True, fail_cmd: str | None = None):
        env = dict(self.cli_env)
        if fake_systemd:
            fake_env = self.systemctl_env(fail_cmd=fail_cmd)
            for key in (
                "PATH",
                "FAKE_SYSTEMCTL_LOG",
                "FAKE_SYSTEMCTL_STATE",
                "FAKE_SYSTEMCTL_FAIL_CMD",
            ):
                if key in fake_env:
                    env[key] = fake_env[key]
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )

    def test_cli_render_install_status_lifecycle_and_errors(self):
        res = self.run_cli("models", "service", "render", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        rendered = json.loads(res.stdout)
        self.assertEqual(rendered["unit_name"], UNIT_NAME)
        self.assertEqual(rendered["port"], 8099)
        self.assertEqual(rendered["binary"], str(self.binary.resolve()))
        self.assertIn("--offline", rendered["argv"])

        res = self.run_cli("models", "service", "render")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("[Service]", res.stdout)
        self.assertIn("ExecStart=", res.stdout)

        res = self.run_cli(
            "models", "service", "render", "--profile", "no-such-profile"
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("unknown inference profile", res.stderr)
        res = self.run_cli("models", "service", "render", "embeddings")
        self.assertEqual(res.returncode, 1)
        self.assertIn("type='llama_cpp'", res.stderr)
        missing_model = self.tmp / "missing.gguf"
        res = self.run_cli(
            "models", "service", "render", "--model-path", str(missing_model)
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("model file not found", res.stderr)
        res = self.run_cli(
            "models", "service", "render", "--model-path", str(missing_model), "--allow-missing-model", "--json"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(json.loads(res.stdout)["model_exists"])

        # Package verification is required before service install/start.
        res = self.run_cli("models", "service", "install", "--dry-run", "--json")
        self.assertEqual(res.returncode, 1)
        self.assertIn("verification", res.stderr)
        res = self.run_cli("models", "verify", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        verified = json.loads(res.stdout)
        self.assertEqual(verified["status"], "verified")
        self.assertEqual(len(verified["package_digest"]), 64)

        custom_dir = self.tmp / "custom-systemd"
        res = self.run_cli(
            "models", "service", "install", "--dry-run", "--dir", str(custom_dir), "--json"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(json.loads(res.stdout)["written"])
        self.assertEqual(json.loads(res.stdout)["unit_path"], str(custom_dir / UNIT_NAME))
        self.assertFalse(custom_dir.exists())

        res = self.run_cli("models", "service", "install", "--dry-run", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        dry = json.loads(res.stdout)
        self.assertFalse(dry["written"])
        self.assertTrue(dry["changed"])
        unit_path = self.cli_systemd_dir / UNIT_NAME
        self.assertFalse(unit_path.exists())
        self.assertEqual(self.systemctl_calls(), [])

        res = self.run_cli("models", "service", "install", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        installed = json.loads(res.stdout)
        self.assertTrue(installed["written"])
        self.assertTrue(unit_path.exists())
        self.assertEqual(unit_path.read_text(encoding="utf-8"), installed["unit"])
        self.assertEqual(self.systemctl_calls(), [])

        res = self.run_cli("models", "service", "status", "--no-probe", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        status = json.loads(res.stdout)
        self.assertTrue(status["installed"])
        self.assertTrue(status["unit_matches_config"])
        self.assertEqual(status["model"], "model-a")
        self.assertEqual(status["profile"], "expert-cache-8k")
        self.assertEqual(status["port"], 8099)
        self.assertEqual(status["binary"], str(self.binary.resolve()))
        self.assertEqual(status["package_verification"]["status"], "verified")
        self.assertTrue(status["systemd"]["available"])
        self.assertFalse(status["systemd"]["active"])
        self.assertFalse(status["health"]["probed"])
        res = self.run_cli("models", "service", "status", "--no-probe")
        self.assertEqual(res.returncode, 0, res.stderr)
        for expected in ("unit:", "role:", "profile:", "binary:", "systemd:", "endpoint:"):
            self.assertIn(expected, res.stdout)

        calls_before = len(self.systemctl_calls())
        res = self.run_cli("models", "service", "start", "--dry-run", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["dry_run"])
        self.assertEqual(len(self.systemctl_calls()), calls_before)
        res = self.run_cli("models", "service", "start", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["ok"])
        self.assertEqual(self.systemctl_calls()[-2:], [["--user", "daemon-reload"], ["--user", "start", UNIT_NAME]])
        res = self.run_cli("models", "service", "status", "--no-probe", "--json")
        self.assertTrue(json.loads(res.stdout)["systemd"]["active"])

        res = self.run_cli("models", "service", "stop", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.systemctl_calls()[-1], ["--user", "stop", UNIT_NAME])
        res = self.run_cli("models", "service", "restart", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("models", "service", "enable", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("models", "service", "disable", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)

        # Overwrite policy: existing different unit requires --force.
        unit_path.write_text("# user modified\n", encoding="utf-8")
        res = self.run_cli("models", "service", "install", "--json")
        self.assertEqual(res.returncode, 1)
        self.assertIn("--force", res.stderr)
        self.assertEqual(unit_path.read_text(encoding="utf-8"), "# user modified\n")
        res = self.run_cli("models", "service", "install", "--force", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["written"])

        res = self.run_cli("models", "service", "uninstall", "--dry-run", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(json.loads(res.stdout)["removed"])
        self.assertTrue(unit_path.exists())
        calls_before = len(self.systemctl_calls())
        res = self.run_cli("models", "service", "uninstall", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["removed"])
        self.assertFalse(unit_path.exists())
        self.assertEqual(len(self.systemctl_calls()), calls_before + 2)

        res = self.run_cli("models", "service", "start", "--json")
        self.assertEqual(res.returncode, 1)
        self.assertIn("not installed", res.stderr)
        res = self.run_cli("models", "service", "start", "--json", fake_systemd=True, fail_cmd="start")
        # Unit is gone, so failure is still the clear not-installed check.
        self.assertEqual(res.returncode, 1)
        # Install again and surface a systemctl failure as a JSON error payload + exit 1.
        self.run_cli("models", "service", "install", "--json")
        res = self.run_cli(
            "models", "service", "start", "--json", fake_systemd=True, fail_cmd="start"
        )
        self.assertEqual(res.returncode, 1)
        payload = json.loads(res.stdout)
        self.assertFalse(payload["ok"])
        self.assertIn("systemctl failed (exit 5)", payload["error"])

    def test_service_install_and_start_fail_closed_on_unverified_or_stale_package(self):
        fresh_dir = self.tmp / "fresh-app"
        app = self.make_app(
            fresh_dir,
            service_config(self.binary, self.model),
        )
        service = app.model_service
        self.assertEqual(
            service.render()["package_verification"]["status"], "unverified"
        )
        with self.assertRaises(ModelServiceError) as ctx:
            service.install()
        self.assertIn("verification failed", str(ctx.exception))
        self.assertFalse(service.unit_path.exists())
        self.assertEqual(app.model_packages.verify_role("primary")["status"], "verified")
        service.install()
        self.assertTrue(service.unit_path.exists())
        # Tampering after install invalidates start/restart, leaving systemctl untouched.
        self.model.write_bytes(b"tampered")
        with mock.patch.dict(os.environ, self.systemctl_env()):
            with self.assertRaises(ModelServiceError) as ctx:
                service.start()
            self.assertIn("verification failed", str(ctx.exception))
            self.assertEqual(self.systemctl_calls(), [])
            status = service.status(probe=False)
            self.assertEqual(status["package_verification"]["status"], "stale")


if __name__ == "__main__":
    unittest.main()
