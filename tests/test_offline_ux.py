import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import make_app, write_executable

from sakura.config import config_from_dict
from sakura.gateway import Gateway
from sakura.namespace import route_argv, route_text

REPO = Path(__file__).resolve().parents[1]


def unreachable_config():
    return config_from_dict(
        {
            "models": {
                "providers": {
                    "llama-cpp-local": {
                        "type": "llama_cpp",
                        "base_url": "http://127.0.0.1:1/v1",
                        "locality": "local",
                        "timeout_s": 0.2,
                    },
                    "openai-local": {
                        "type": "openai_compatible",
                        "base_url": "http://127.0.0.1:1/v1",
                        "locality": "local",
                        "timeout_s": 0.2,
                    },
                },
                "catalog": {
                    "unreachable-model": {
                        "provider": "llama-cpp-local",
                        "model": "huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS",
                        "context_length": 4096,
                        "context_extended": 8192,
                    },
                    "unreachable-embed": {
                        "provider": "openai-local",
                        "model": "embed-model",
                        "context_length": 4096,
                        "context_extended": 8192,
                    },
                },
                "roles": {
                    "primary": "unreachable-model",
                    "coding": "unreachable-model",
                    "fast": "unreachable-model",
                    "heavy": "unreachable-model",
                    "embeddings": "unreachable-embed",
                    "vision": "unreachable-model",
                    "speech": "unreachable-embed",
                },
            }
        }
    )


class NamespaceTests(unittest.TestCase):
    def test_required_deterministic_forms(self):
        self.assertEqual(route_argv(["?sakura"]).kind, "gateway")
        self.assertEqual(route_argv(["?"]).kind, "gateway")
        restart = route_argv(["?sysadmin", "restart", "nginx"])
        self.assertEqual(restart.capability_id, "service.restart")
        self.assertEqual(restart.args, {"service": "nginx", "scope": "system"})
        status = route_argv(["?sysadmin", "status"])
        self.assertEqual(status.capability_id, "system.status")
        music = route_argv(["?music", "convert", "podcast.mp3", "to", "opus"])
        self.assertEqual(music.capability_id, "media.convert")
        self.assertEqual(music.args["input"], "podcast.mp3")
        self.assertEqual(music.args["format"], "opus")
        force = route_argv(["?music", "convert", "podcast.mp3", "to", "opus", "--force"])
        self.assertTrue(force.args["force"])
        files = route_argv(["?files", "find", "large", "PDFs"])
        self.assertEqual(files.capability_id, "files.search")
        self.assertEqual(files.args["extensions"], ["pdf"])
        self.assertEqual(files.args["min_size"], 10 * 1024 * 1024)
        files2 = route_argv(["?files", "find", "*.docx", "in", "/tmp/docs"])
        self.assertEqual(files2.args["extensions"], ["docx"])
        self.assertEqual(files2.args["root"], "/tmp/docs")
        git = route_argv(["?git", "status"])
        self.assertEqual(git.capability_id, "git.status")
        self.assertEqual(route_argv(["files", "find", "pdf"]).capability_id, "files.search")
        unknown = route_argv(["?unknown", "x"])
        self.assertEqual(unknown.kind, "unknown")
        self.assertIn("unknown Sakura namespace", unknown.message)
        invalid_service = route_argv(["?sysadmin", "restart", "nginx;id"])
        self.assertEqual(invalid_service.kind, "unknown")
        invalid_format = route_argv(["?music", "convert", "a.mp3", "to", "exe"])
        self.assertEqual(invalid_format.kind, "unknown")

    def test_route_text_quotes_and_no_shell_eval(self):
        sentinel = "/tmp/sakura-should-not-exist"
        route = route_text(f'?files find pdf in "{sentinel}"')
        self.assertEqual(route.capability_id, "files.search")
        self.assertEqual(route.args["root"], sentinel)
        route2 = route_text('?music convert "my podcast.mp3" to opus')
        self.assertEqual(route2.args["input"], "my podcast.mp3")
        ask = route_argv(["?"])
        self.assertEqual(ask.kind, "gateway")
        free = route_argv(["?"])
        self.assertEqual(free.kind, "gateway")


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "large.pdf").write_bytes(b"%PDF-1.4" + b"x" * 100)
        self.app = make_app(self.tmp, config=unreachable_config())
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.app.close)

    def run_gateway(self, lines):
        output = []
        feeds = iter(lines)

        def input_fn(prompt=""):
            try:
                return next(feeds)
            except StopIteration:
                raise EOFError

        gw = Gateway(
            self.app,
            input_fn=input_fn,
            output_fn=output.append,
            interactive=False,
        )
        gw.run()
        return "\n".join(output)

    def test_gateway_discovery_and_offline_actions(self):
        self.app.memory.add("user", "prefers local audio")
        self.app.jobs.submit_reminder("stretch")
        text = self.run_gateway(
            [
                "help",
                "capabilities",
                "capability files.search",
                "permissions",
                "models",
                "jobs",
                "memory",
                "memory search local",
                "audit",
                "manifest",
                "preview files.search {\"root\": \"%s\"}" % self.work,
                "do files.search {\"root\": \"%s\", \"extensions\": [\"pdf\"]}" % self.work,
                "?files find pdf in %s" % self.work,
                "?sysadmin restart nginx",
                "status",
                "audit verify",
                "quit",
            ]
        )
        for expected in [
            "Sakura 2.0.0-rc.1",
            "Active role/model: primary",
            "Capabilities:",
            "files.search",
            "permissions",
            "models",
            "jobs",
            "memory",
            "prefers local audio",
            "verification: passed",
            "Approval required: service.restart",
            "approval id:",
            "audit hash chain intact",
            "quit",
        ]:
            self.assertIn(expected, text)
        self.assertNotIn("Traceback", text)

    def test_gateway_unknown_request_reports_model_unavailable_offline(self):
        text = self.run_gateway(["tell me something", "quit"])
        self.assertIn("model_unavailable", text)
        self.assertIn("Deterministic commands still work", text)


class CLITests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.config_path = self.tmp / "config.toml"
        self.config_path.write_text(
            """
[models.providers.llama-cpp-local]
type = "llama_cpp"
base_url = "http://127.0.0.1:1/v1"
locality = "local"
timeout_s = 0.2

[models.providers.openai-local]
type = "openai_compatible"
base_url = "http://127.0.0.1:1/v1"
locality = "local"
timeout_s = 0.2

[models.catalog.local-qwen]
provider = "llama-cpp-local"
model = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS"
context_length = 8192
context_extended = 16384

[models.catalog.local-embed]
provider = "openai-local"
model = "embed-local"

[models.roles]
primary = "local-qwen"
coding = "local-qwen"
fast = "local-qwen"
heavy = "local-qwen"
embeddings = "local-embed"
vision = "local-qwen"
speech = "local-embed"
""",
            encoding="utf-8",
        )
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.addCleanup(self._tmp.cleanup)

    def run_cli(self, *args, input_text=None, env_extra=None):
        env = dict(os.environ)
        for key in list(env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                env.pop(key, None)
        env["PYTHONPATH"] = str(REPO / "src")
        env["HOME"] = str(self.home)
        env["SAKURA_HOME"] = str(self.tmp / "sakura-home")
        env["SAKURA_CONFIG"] = str(self.config_path)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=env,
            cwd=str(self.work),
            **({"stdin": subprocess.DEVNULL} if input_text is None else {"input": input_text}),
            text=True,
            capture_output=True,
            timeout=30,
        )

    def test_version_capabilities_permissions_models(self):
        res = self.run_cli("--version")
        self.assertEqual(res.returncode, 0)
        self.assertIn("Sakura", res.stdout)
        res = self.run_cli("capabilities", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        caps = json.loads(res.stdout)
        ids = {cap["id"] for cap in caps}
        self.assertIn("service.restart", ids)
        res = self.run_cli("permissions", "--json")
        self.assertEqual(res.returncode, 0)
        self.assertTrue(json.loads(res.stdout)["model_self_approval"] is False)
        res = self.run_cli("models", "profiles", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        profile_data = json.loads(res.stdout)
        profile_names = [p["name"] for p in profile_data["profiles"]]
        self.assertIn("fit-auto-8k", profile_names)
        self.assertIn("expert-cache-32k", profile_names)
        res = self.run_cli(
            "models",
            "launch-command",
            "--model-path",
            "/tmp/model-00001-of-00002.gguf",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        launch = json.loads(res.stdout)
        self.assertEqual(launch["profile"], "expert-cache-32k")
        self.assertIn("--alias", launch["argv"])
        self.assertEqual(launch["argv"][launch["argv"].index("--alias") + 1], launch["model"])
        self.assertIn("127.0.0.1", launch["argv"])
        self.assertNotIn("-ngl", launch["argv"])
        res = self.run_cli(
            "models",
            "launch-command",
            "--model-path",
            "/tmp/model-00001-of-00002.gguf",
            "--extended-context",
            "--json",
        )
        self.assertEqual(json.loads(res.stdout)["context_length"], 16384)
        res = self.run_cli(
            "models",
            "launch-command",
            "--profile",
            "cpu-moe-8k",
            "--model-path",
            "/tmp/model-00001-of-00002.gguf",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        cpu_launch = json.loads(res.stdout)
        self.assertEqual(cpu_launch["profile"], "cpu-moe-8k")
        self.assertIn("--cpu-moe", cpu_launch["argv"])
        res = self.run_cli("models", "status", "--no-probe", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        statuses = json.loads(res.stdout)
        self.assertEqual(
            {role["role"] for role in statuses},
            {"primary", "coding", "fast", "heavy", "embeddings", "vision", "speech"},
        )
        self.assertTrue(
            any(
                "Qwen4-abliterated" in (role["model"] or "")
                for role in statuses
                if role["role"] == "primary"
            )
        )

    def test_offline_dispatch_preview_do_and_approval_flow(self):
        res = self.run_cli("dispatch", "--json", "--dry-run", "--", "?files", "find", "large", "PDFs")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["status"], "preview")
        self.assertEqual(payload["preview"]["filters"]["extensions"], ["pdf"])

        (self.work / "a.pdf").write_bytes(b"%PDF")
        res = self.run_cli("do", "files.search", "--args", '{"root": "."}', "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["status"], "succeeded")
        self.assertTrue(payload["verification"]["passed"])

        # Risky deterministic request returns approval_required with nonzero exit; does not mutate.
        res = self.run_cli("dispatch", "--json", "--", "?sysadmin", "restart", "nginx")
        self.assertEqual(res.returncode, 2)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["status"], "approval_required")
        approval_id = payload["approval_id"]
        digest = payload["args_digest"]
        res = self.run_cli("approvals", "approve", approval_id, "--digest", "0" * 64)
        self.assertEqual(res.returncode, 1)
        res = self.run_cli("approvals", "approve", approval_id, "--digest", digest, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "approved")

        # Proof that the same CLI flow works entirely with no model server.
        res = self.run_cli("ask", "hello", "--json")
        self.assertEqual(res.returncode, 3)
        self.assertEqual(json.loads(res.stdout)["status"], "model_unavailable")
        self.assertIn("No model server", res.stdout)

    def test_cli_memory_jobs_audit_manifest_health_and_gateway(self):
        res = self.run_cli("memory", "add", "--scope", "user", "likes tea", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        item = json.loads(res.stdout)
        res = self.run_cli("memory", "search", "tea", "--json")
        self.assertIn(item["id"], [m["id"] for m in json.loads(res.stdout)])
        res = self.run_cli("memory", "export")
        self.assertEqual(json.loads(res.stdout)["schema_version"], "sakura.memory-export/v2")
        res = self.run_cli("conversations", "list", "--json")
        self.assertEqual(json.loads(res.stdout), [])

        res = self.run_cli("jobs", "submit", "--reminder", "ping", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        job = json.loads(res.stdout)
        res = self.run_cli("jobs", "worker", "--once", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["processed"], 1)
        res = self.run_cli("jobs", "status", job["id"], "--json")
        self.assertEqual(json.loads(res.stdout)["state"], "succeeded")
        res = self.run_cli("jobs", "logs", job["id"], "--json")
        self.assertTrue(any(line["line"] == "ping" for line in json.loads(res.stdout)))
        res = self.run_cli("jobs", "systemd", "render", "--json")
        self.assertIn("sakura-jobs.service", json.loads(res.stdout))

        res = self.run_cli("audit", "verify", "--json")
        self.assertEqual(res.returncode, 0)
        self.assertTrue(json.loads(res.stdout)["ok"])
        res = self.run_cli("manifest", "show", "--path", str(self.tmp / "missing.json"), "--json")
        self.assertEqual(res.returncode, 0)
        self.assertEqual(json.loads(res.stdout)["status"], "absent")
        res = self.run_cli("health", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        health = json.loads(res.stdout)
        self.assertTrue(health["audit_chain"]["ok"])
        self.assertGreaterEqual(health["capabilities"], 5)

        res = self.run_cli(
            "gateway",
            input_text="help\ncapabilities\nquit\n",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Sakura 2.0.0-rc.1", res.stdout)
        self.assertIn("Commands:", res.stdout)

    def test_cli_shell_init_and_complete(self):
        res = self.run_cli("shell", "init", "bash")
        self.assertEqual(res.returncode, 0)
        self.assertIn("command_not_found_handle", res.stdout)
        self.assertIn("?sysadmin", res.stdout)
        self.assertIn("never writes history", res.stdout)
        res = self.run_cli("complete", "--", "sakura", "cap")
        self.assertEqual(res.returncode, 0)
        self.assertIn("capabilities", res.stdout)
        res = self.run_cli("complete", "--", "sakura", "do", "files")
        self.assertIn("files.search", res.stdout)

    def test_cli_shell_status_at_uin_blesh_diagnostics(self):
        atuin_dir = self.home / ".config" / "atuin"
        atuin_dir.mkdir(parents=True)
        atuin_config = atuin_dir / "config.toml"
        atuin_config.write_text(
            """auto_sync = false
update_check = false
sync_address = "http://127.0.0.1:1"
hub_address = "http://127.0.0.1:1"
secrets_filter = true

[ai]
enabled = false
""",
            encoding="utf-8",
        )
        ble = self.home / ".local" / "share" / "blesh" / "ble.sh"
        ble.parent.mkdir(parents=True)
        ble.write_text("# test ble.sh\n", encoding="utf-8")
        base_env = {
            "PATH": "/usr/bin:/bin",
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
        }
        res = self.run_cli("shell", "status", "--json", env_extra=base_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        for key in (
            "shell",
            "script",
            "exists",
            "atuin_installed",
            "ble_sh_installed",
            "history_storage",
        ):
            self.assertIn(key, data)
        self.assertTrue(data["exists"])
        self.assertFalse(data["atuin_installed"])
        self.assertTrue(data["ble_sh_installed"])
        self.assertEqual(data["ble_sh"]["installed_path"], str(ble))
        self.assertTrue(data["atuin"]["config_present"])
        self.assertTrue(data["atuin"]["local_only"])
        self.assertEqual(
            data["atuin"]["settings"],
            {
                "auto_sync": False,
                "update_check": False,
                "sync_address_loopback": True,
                "hub_address_loopback": True,
                "ai_enabled": False,
                "secrets_filter": True,
            },
        )
        self.assertEqual(data["warnings"], [])
        self.assertEqual(data["history_backend"], "shell")
        self.assertEqual(data["line_editor"], "readline")
        self.assertFalse(data["shell_integration_loaded"])
        self.assertFalse(data["sakura_history_writes"])
        self.assertEqual(data["keybindings"]["sakura_owned"], [])

        active_env = {
            **base_env,
            "SAKURA_SHELL_LOADED": "bash",
            "SAKURA_SHELL_ATUIN_ACTIVE": "1",
            "SAKURA_SHELL_BLE_ACTIVE": "1",
            "SAKURA_SHELL_LINE_EDITOR": "ble.sh",
            "SAKURA_SHELL_BLE_VERSION": "0.4.0-test",
            "SAKURA_SHELL_ATUIN_BLE_ORDER": "conflict",
            "SAKURA_HISTORY_BACKEND": "atuin",
        }
        res = self.run_cli("shell", "status", "--json", env_extra=active_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        active = json.loads(res.stdout)
        self.assertTrue(active["shell_integration_loaded"])
        self.assertTrue(active["atuin"]["active"])
        self.assertTrue(active["ble_sh"]["active"])
        self.assertEqual(active["ble_sh"]["version"], "0.4.0-test")
        self.assertEqual(active["line_editor"], "ble.sh")
        self.assertEqual(active["history_backend"], "atuin")
        self.assertEqual(active["keybindings"]["atuin_blesh_order"], "conflict")
        self.assertIn(
            "atuin_blesh_source_order",
            {warning["code"] for warning in active["warnings"]},
        )

        atuin_config.write_text(
            """auto_sync = true
update_check = true
sync_address = "https://api.example.com"
hub_address = "https://hub.example.com"
secrets_filter = false

[ai]
enabled = true
""",
            encoding="utf-8",
        )
        res = self.run_cli("shell", "status", "--json", env_extra=base_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        risky = json.loads(res.stdout)
        self.assertFalse(risky["atuin"]["local_only"])
        codes = {warning["code"] for warning in risky["warnings"]}
        self.assertTrue(
            {
                "atuin_auto_sync_not_disabled",
                "atuin_update_check_not_disabled",
                "atuin_sync_address_not_loopback",
                "atuin_hub_address_not_loopback",
                "atuin_ai_enabled",
                "atuin_secrets_filter_disabled",
            }.issubset(codes)
        )
        res = self.run_cli("shell", "status", env_extra=base_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("warnings:", res.stdout)
        self.assertIn("atuin_auto_sync_not_disabled", res.stdout)

        atuin_config.write_text("not = [valid", encoding="utf-8")
        res = self.run_cli("shell", "status", "--json", env_extra=base_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        malformed = json.loads(res.stdout)
        self.assertIsNone(malformed["atuin"]["local_only"])
        self.assertIn(
            "atuin_config_unreadable",
            {warning["code"] for warning in malformed["warnings"]},
        )

        atuin_config.unlink()
        fakebin = self.tmp / "fakebin"
        fakebin.mkdir()
        write_executable(fakebin / "atuin", "#!/usr/bin/env bash\nexit 0\n")
        missing_env = {**base_env, "PATH": f"{fakebin}:/usr/bin:/bin"}
        res = self.run_cli("shell", "status", "--json", env_extra=missing_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        missing = json.loads(res.stdout)
        self.assertTrue(missing["atuin_installed"])
        self.assertFalse(missing["atuin"]["config_present"])
        self.assertIn(
            "atuin_config_missing",
            {warning["code"] for warning in missing["warnings"]},
        )


class ShellIntegrationTests(unittest.TestCase):
    def test_bash_namespace_preserves_command_not_found_and_passes_quoted_args(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fakebin = tmp / "bin"
            fakebin.mkdir()
            logfile = tmp / "stub.log"
            stub = fakebin / "sakura"
            write_executable(
                stub,
                "#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > \"$SAKURA_STUB_LOG\"\n",
            )
            env = dict(os.environ)
            env["PATH"] = f"{fakebin}:{env.get('PATH', '')}"
            env["SAKURA_STUB_LOG"] = str(logfile)
            script = f"""
set +e
source "{REPO / 'shell' / 'sakura.bash'}"
command_not_found_handle() {{ echo "PREV:$1"; return 42; }}
source "{REPO / 'shell' / 'sakura.bash'}"
?sysadmin restart nginx
echo ns_rc=$?
ordinary_unknown_cmd x
echo ordinary_rc=$?
?music convert "my file.mp3" to opus
echo music_rc=$?
? ask hello
echo ask_rc=$?
"""
            res = subprocess.run(
                ["bash", "--noprofile", "--norc", "-c", script],
                env=env,
                text=True,
                capture_output=True,
                timeout=15,
            )
            self.assertIn("ns_rc=0", res.stdout)
            # The ordinary unknown command goes to the preserved handler, not Sakura.
            self.assertIn("PREV:ordinary_unknown_cmd", res.stdout)
            self.assertIn("ordinary_rc=42", res.stdout)
            args_logged = logfile.read_text().splitlines()
            self.assertEqual(
                args_logged,
                ["dispatch", "--", "?", "ask", "hello"],
            )
            self.assertIn("music_rc=0", res.stdout)
            self.assertIn("ask_rc=0", res.stdout)

    def test_bash_sourcing_is_history_prompt_preexec_and_keybinding_neutral(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PATH": "/usr/bin:/bin", "HOME": tmp}
            script = f"""
set +e
HISTFILE="$HOME/history"
HISTSIZE=321
HISTFILESIZE=654
HISTCONTROL=ignoreboth:erasedups
HISTIGNORE='ls:cd'
PROMPT_COMMAND='true'
preexec_functions=(my_preexec)
precmd_functions=(my_precmd)
before_vars="$(printf '%s|%s|%s|%s|%s|%s' "$HISTFILE" "$HISTSIZE" "$HISTFILESIZE" "$HISTCONTROL" "$HISTIGNORE" "$PROMPT_COMMAND")"
before_preexec="$(declare -p preexec_functions)"
before_precmd="$(declare -p precmd_functions)"
before_bind="$(builtin bind -p 2>/dev/null)"
bind_calls=0
bind() {{ bind_calls=$((bind_calls + 1)); builtin bind "$@" 2>/dev/null; }}
source "{REPO / 'shell' / 'sakura.bash'}"
source "{REPO / 'shell' / 'sakura.bash'}"
after_vars="$(printf '%s|%s|%s|%s|%s|%s' "$HISTFILE" "$HISTSIZE" "$HISTFILESIZE" "$HISTCONTROL" "$HISTIGNORE" "$PROMPT_COMMAND")"
after_preexec="$(declare -p preexec_functions)"
after_precmd="$(declare -p precmd_functions)"
after_bind="$(builtin bind -p 2>/dev/null)"
printf 'HISTORY_UNCHANGED=%s\\n' "$([ "$before_vars" = "$after_vars" ] && echo yes || echo no)"
printf 'PREEXEC_UNCHANGED=%s\\n' "$([ "$before_preexec" = "$after_preexec" ] && echo yes || echo no)"
printf 'PRECMD_UNCHANGED=%s\\n' "$([ "$before_precmd" = "$after_precmd" ] && echo yes || echo no)"
printf 'KEYBIND_UNCHANGED=%s\\n' "$([ "$before_bind" = "$after_bind" ] && echo yes || echo no)"
printf 'BIND_CALLS=%s\\n' "$bind_calls"
printf 'PREEXEC=%s PRECMD=%s\\n' "${{preexec_functions[*]}}" "${{precmd_functions[*]}}"
"""
            res = subprocess.run(
                ["bash", "--noprofile", "--norc", "-c", script],
                env=env,
                text=True,
                capture_output=True,
                timeout=15,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            for marker in (
                "HISTORY_UNCHANGED=yes",
                "PREEXEC_UNCHANGED=yes",
                "PRECMD_UNCHANGED=yes",
                "KEYBIND_UNCHANGED=yes",
                "BIND_CALLS=0",
            ):
                self.assertIn(marker, res.stdout, res.stdout + res.stderr)
            self.assertIn("PREEXEC=my_preexec PRECMD=my_precmd", res.stdout)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_bash_exports_read_only_at_uin_blesh_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fakebin = tmp / "bin"
            fakebin.mkdir()
            marker = tmp / "atuin-called"
            write_executable(
                fakebin / "atuin",
                f"#!/usr/bin/env bash\necho called > {marker}\nexit 0\n",
            )
            env = {"PATH": f"{fakebin}:/usr/bin:/bin", "HOME": str(tmp)}

            def run(prefix, label):
                script = (
                    prefix
                    + f"""
set +e
source "{REPO / 'shell' / 'sakura.bash'}"
printf 'DIAG={label}:%s:%s:%s:%s:%s:%s:%s\\n' "$SAKURA_HISTORY_BACKEND" "$SAKURA_SHELL_LOADED" "$SAKURA_SHELL_ATUIN_ACTIVE" "$SAKURA_SHELL_BLE_ACTIVE" "$SAKURA_SHELL_LINE_EDITOR" "$SAKURA_SHELL_ATUIN_BLE_ORDER" "${{SAKURA_SHELL_BLE_VERSION-}}"
"""
                )
                res = subprocess.run(
                    ["bash", "--noprofile", "--norc", "-c", script],
                    env=env,
                    text=True,
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                return res.stdout

            out = run("", "inactive")
            self.assertIn(
                "DIAG=inactive:atuin:bash:0:0:readline:not_applicable:",
                out,
            )
            out = run("__atuin_initialized=true\nBLE_VERSION=0.4.0-test\n", "ok")
            self.assertIn(
                "DIAG=ok:atuin:bash:1:1:ble.sh:ok:0.4.0-test",
                out,
            )
            out = run(
                "__atuin_initialized=true\nBLE_VERSION=0.4.0-test\n"
                "__bp_preexec_invoke_exec() { :; }\n",
                "conflict",
            )
            self.assertIn(
                "DIAG=conflict:atuin:bash:1:1:ble.sh:conflict:0.4.0-test",
                out,
            )
            self.assertFalse(marker.exists())
            self.assertFalse((Path(tmp) / "history").exists())

    def test_bash_registers_completion_for_sakura_and_namespaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fakebin = tmp / "bin"
            fakebin.mkdir()
            write_executable(
                fakebin / "sakura",
                """#!/usr/bin/env bash
if [ "${1:-}" = complete ]; then
    printf '%s\\n' '?sysadmin' '?music'
    exit 0
fi
exit 9
""",
            )
            env = {"PATH": f"{fakebin}:/usr/bin:/bin", "HOME": str(tmp)}
            script = f"""
source "{REPO / 'shell' / 'sakura.bash'}"
for spec in sakura '?' '?sakura' '?sysadmin' '?music' '?files' '?git'; do
    complete -p "$spec" 2>/dev/null | grep -F _sakura_completion || echo "MISSING:$spec"
done
COMP_WORDS=('?sysadmin' '')
COMP_CWORD=1
_sakura_completion
printf 'REPLY:%s\\n' "${{COMPREPLY[@]}}"
"""
            res = subprocess.run(
                ["bash", "--noprofile", "--norc", "-c", script],
                env=env,
                text=True,
                capture_output=True,
                timeout=15,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("MISSING:", res.stdout)
            self.assertIn("REPLY:?sysadmin", res.stdout)
            self.assertIn("REPLY:?music", res.stdout)

    def test_interactive_shell_captures_only_the_last_command_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": tmp, "TERM": "dumb"}
            script = f"""
set +e
PROMPT_COMMAND='true'
source "{REPO / 'shell' / 'sakura.bash'}"
source "{REPO / 'shell' / 'sakura.bash'}"
history -s 'make test' 2>/dev/null || true
false
__sakura_remember_last_command
code=$?
printf 'CTX=%s|%s|%s\n' "$SAKURA_LAST_COMMAND" "$SAKURA_LAST_STATUS" "$code"
printf 'HOOKS=%s\n' "$(grep -o __sakura_remember_last_command <<< "$PROMPT_COMMAND" | wc -l)"
printf 'PROMPT=%s\n' "$PROMPT_COMMAND"
"""
            res = subprocess.run(
                ["bash", "--noprofile", "--norc", "-i", "-c", script],
                env=env, text=True, capture_output=True, timeout=15,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("CTX=make test|1|1", res.stdout)
            self.assertIn("HOOKS=1", res.stdout)
            self.assertIn("PROMPT=__sakura_remember_last_command; true", res.stdout)
            self.assertNotIn("make test", res.stderr)
            optout = script.replace("set +e", "set +e\nSAKURA_SHELL_CONTEXT=0")
            res = subprocess.run(
                ["bash", "--noprofile", "--norc", "-i", "-c", optout],
                env=env, text=True, capture_output=True, timeout=15,
            )
            self.assertIn("CTX=||1", res.stdout)

    def test_bash_syntax_and_optional_shellcheck(self):
        script = REPO / "shell" / "sakura.bash"
        self.assertEqual(
            script.read_text(encoding="utf-8"),
            (REPO / "src" / "sakura" / "sakura.bash").read_text(encoding="utf-8"),
        )
        res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        install = REPO / "scripts" / "install.sh"
        res = subprocess.run(["bash", "-n", str(install)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        if shutil.which("shellcheck"):
            res = subprocess.run(
                ["shellcheck", str(script), str(install)], capture_output=True, text=True
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
