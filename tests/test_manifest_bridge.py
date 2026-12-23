import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.gateway import Gateway
from sakura.manifest import PROFILE_SCHEMA, PROFILE_VERSION, load_manifest
from sakura.manifest_bridge import (
    BRIDGE_SCHEMA,
    build_manifest_bridge,
    format_bridge_catalog,
    format_bridge_payload,
)
from sakura.namespace import route_argv, route_text

REPO = Path(__file__).resolve().parents[1]


def manifest_doc(*, commands=None, namespaces=None, version=PROFILE_VERSION):
    return {
        "schema": PROFILE_SCHEMA,
        "schema_version": version,
        "producer": {"tool": "dotfiles-sakura", "version": "test"},
        "machine": {
            "hostname": "testbox",
            "os": {"name": "Linux", "version": "test", "kernel": "test-kernel", "arch": "x86_64"},
        },
        "hardware": {
            "cpu": {"model": "test cpu", "arch": "x86_64", "logical_cpus": 2, "physical_cores": 1},
            "memory": {"total_mib": 1024, "available_mib": 512, "swap_mib": 0},
            "gpus": [],
            "storage": [],
            "container_runtimes": [],
        },
        "runtimes": {},
        "tooling": {"language_servers": [], "formatters": [], "linters": [], "tests": [], "project_tools": []},
        "commands": commands if commands is not None else [],
        "gateway_namespaces": namespaces if namespaces is not None else [],
        "inference": {
            "endpoints": [],
            "models": [],
            "roles": {},
            "resource_budget": {
                "vram_total_mib": 0,
                "vram_free_mib": 0,
                "ram_total_mib": 1024,
                "ram_available_mib": 512,
            },
            "cloud_fallback": False,
            "auto_download_on_shell_start": False,
        },
        "policy": {"secrets_omitted": True, "encrypted_files_indexed": False, "no_shell_sourcing": True},
    }


class ManifestBridgeTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.sentinel = self.tmp / "executed-sentinel"
        self.tool = self.tmp / "tools" / "evaltool"
        self.tool.parent.mkdir()
        self.tool.write_text(
            f"#!/bin/sh\ntouch '{self.sentinel}'\nprintf 'executed\\n'\n",
            encoding="utf-8",
        )
        self.tool.chmod(0o755)
        self.nonexec = self.tmp / "not-executable"
        self.nonexec.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.nonexec.chmod(0o644)
        self.manifest_path = self.tmp / "machine-profile.json"

    def commands(self):
        return [
            {
                "name": "dotfiles-eval",
                "namespace": "core",
                "path": str(self.tool),
                "available": True,
                "operations": ["doctor", "status"],
                "dependencies": ["bash"],
                "invocation": "dotfiles-eval <operation> [args]",
            },
            {
                "name": "backup-eval",
                "namespace": "backup",
                "path": str(self.tool),
                "available": True,
                "operations": ["list", "verify"],
                "dependencies": ["python3"],
                "invocation": "backup-eval <operation> [args]",
            },
            {
                "name": "alpha",
                "namespace": "tools",
                "path": str(self.tool),
                "available": True,
                "operations": ["run", "list"],
                "dependencies": [],
                "invocation": "alpha <operation>",
            },
            {
                "name": "beta",
                "namespace": "tools",
                "path": str(self.tool),
                "available": True,
                "operations": ["check"],
                "dependencies": [],
                "invocation": "beta <operation>",
            },
            {
                "name": "relative-cmd",
                "namespace": "relative",
                "path": "bin/relative",
                "available": True,
                "operations": ["list"],
                "dependencies": [],
                "invocation": "relative list",
            },
            {
                "name": "deprecated-cmd",
                "namespace": "deprecated",
                "path": str(self.tool),
                "available": True,
                "operations": ["list"],
                "dependencies": [],
                "invocation": "deprecated list",
                "deprecated": True,
            },
            {
                "name": "unavailable-cmd",
                "namespace": "unavailable",
                "path": str(self.tool),
                "available": False,
                "operations": ["list"],
                "dependencies": [],
                "invocation": "unavailable list",
            },
            {
                "name": "sakura-command",
                "namespace": "sakura",
                "path": str(self.tool),
                "available": True,
                "operations": ["export"],
                "dependencies": [],
                "invocation": "sakura-command export",
            },
        ]

    def namespaces(self):
        return [
            {
                "name": "sysadmin",
                "alias": "?sysadmin",
                "skill": "sysadmin",
                "description": "System administration on declared hosts.",
            },
            {
                "name": "music",
                "alias": "?music",
                "skill": "creative-media",
                "description": "Music and audio files.",
            },
            {
                "name": "custom",
                "alias": "?custom",
                "skill": "custom-skill",
                "description": "A declared namespace with no commands.",
            },
        ]

    def write_manifest(self, doc=None):
        self.manifest_path.write_text(json.dumps(doc or manifest_doc(commands=self.commands(), namespaces=self.namespaces())), encoding="utf-8")
        return load_manifest(self.manifest_path)


class ManifestBridgeUnitTests(ManifestBridgeTestBase):
    def test_typed_bridge_build_and_catalog_shape(self):
        loaded = self.write_manifest()
        self.assertTrue(loaded.usable)
        bridge = build_manifest_bridge(loaded)
        self.assertTrue(bridge.usable)
        self.assertEqual(bridge.status, "ok")
        self.assertEqual(bridge.source_version, PROFILE_VERSION)
        self.assertEqual([command.name for command in bridge.commands][:2], ["dotfiles-eval", "backup-eval"])
        core = bridge.find_command("dotfiles-eval")
        self.assertIsNotNone(core)
        self.assertEqual(core.namespace, "core")
        self.assertTrue(core.path_absolute)
        self.assertTrue(core.available)
        self.assertTrue(core.runnable)
        self.assertEqual(core.operations, ("doctor", "status"))
        self.assertEqual(core.dependencies, ("bash",))
        self.assertEqual(core.path, str(self.tool.resolve()))

        core_ns = bridge.find_namespace("?core")
        self.assertIsNotNone(core_ns)
        self.assertEqual(core_ns.alias, "?core")
        self.assertEqual(core_ns.commands, ("dotfiles-eval",))
        self.assertEqual(core_ns.source, "commands")
        self.assertFalse(core_ns.shadowed_by_builtin)
        tools_ns = bridge.find_namespace("tools")
        self.assertEqual(tools_ns.commands, ("alpha", "beta"))
        sysadmin = bridge.find_namespace("sysadmin")
        self.assertEqual(sysadmin.source, "manifest")
        self.assertTrue(sysadmin.shadowed_by_builtin)
        self.assertEqual(sysadmin.skill, "sysadmin")
        custom = bridge.find_namespace("?custom")
        self.assertEqual(custom.commands, ())
        self.assertFalse(custom.shadowed_by_builtin)
        sakura_cmd_ns = bridge.find_namespace("sakura")
        self.assertTrue(sakura_cmd_ns.shadowed_by_builtin)

        catalog = bridge.to_dict()
        self.assertEqual(catalog["schema_version"], BRIDGE_SCHEMA)
        self.assertEqual(catalog["execution"], "disabled")
        self.assertEqual(catalog["manifest"]["schema"], PROFILE_SCHEMA)
        self.assertEqual(catalog["manifest"]["schema_version"], PROFILE_VERSION)
        self.assertEqual(catalog["manifest"]["status"], "ok")
        self.assertTrue(catalog["manifest"]["usable"])
        self.assertEqual(len(catalog["commands"]), len(self.commands()))
        self.assertEqual(len(catalog["namespaces"]), len({*[c["namespace"] for c in self.commands()], "sysadmin", "music", "custom"}))
        names_only = bridge.to_dict(include_commands=False)
        self.assertNotIn("commands", names_only)
        self.assertIn("namespaces", names_only)
        lines = format_bridge_catalog(catalog)
        self.assertIn("execution: disabled", "\n".join(lines))
        self.assertTrue(any("core/dotfiles-eval" in line for line in lines))
        self.assertFalse(self.sentinel.exists())

    def test_resolve_route_preview_validation_and_safety(self):
        bridge = build_manifest_bridge(self.write_manifest())
        with mock.patch("subprocess.Popen", side_effect=AssertionError("must not execute")), mock.patch(
            "os.system", side_effect=AssertionError("must not execute")
        ):
            resolved = bridge.resolve_command("dotfiles-eval", "doctor", extra_args=["--json", "file name"])
        self.assertTrue(resolved["ok"], resolved)
        self.assertEqual(resolved["kind"], "manifest_command")
        self.assertFalse(resolved["executed"])
        self.assertEqual(resolved["argv"], [str(self.tool.resolve()), "doctor", "--json", "file name"])
        self.assertEqual(resolved["command_line"], f"{self.tool.resolve()} doctor --json 'file name'")
        self.assertEqual(resolved["namespace"]["alias"], "?core")
        self.assertEqual(resolved["manifest_command"]["name"], "dotfiles-eval")
        lines = format_bridge_payload(resolved)
        self.assertIn("executed: no", lines)
        self.assertTrue(any(str(self.tool.resolve()) in line for line in lines))

        route = route_argv(["?core", "doctor"], manifest_bridge=bridge)
        self.assertEqual(route.kind, "manifest")
        self.assertTrue(route.manifest["ok"])
        self.assertEqual(route.manifest["kind"], "manifest_command")
        self.assertFalse(route.manifest["executed"])
        self.assertIn("manifest", route.to_dict())
        text_route = route_text('?core status "two words"', manifest_bridge=bridge)
        self.assertEqual(text_route.kind, "manifest")
        self.assertEqual(text_route.manifest["argv"][-1], "two words")
        self.assertEqual(text_route.manifest["operation"], "status")

        namespace_route = route_argv(["?core"], manifest_bridge=bridge)
        self.assertEqual(namespace_route.kind, "manifest")
        self.assertEqual(namespace_route.manifest["kind"], "manifest_namespace")
        self.assertFalse(namespace_route.manifest["executed"])
        self.assertEqual(namespace_route.manifest["commands"][0]["name"], "dotfiles-eval")
        self.assertFalse(self.sentinel.exists())

        # Multi-command namespace requires command then operation.
        multi = route_argv(["?tools", "alpha", "run"], manifest_bridge=bridge)
        self.assertEqual(multi.kind, "manifest")
        self.assertEqual(multi.manifest["manifest_command"]["name"], "alpha")
        self.assertEqual(multi.manifest["argv"][1:], ["run"])
        ambiguous = route_argv(["?tools", "run"], manifest_bridge=bridge)
        self.assertEqual(ambiguous.kind, "manifest")
        self.assertFalse(ambiguous.manifest["ok"])
        self.assertIn("choose one of", ambiguous.manifest["error"])
        unknown_cmd = route_argv(["?tools", "nope", "run"], manifest_bridge=bridge)
        self.assertFalse(unknown_cmd.manifest["ok"])

        # Operation/argument validation and degradation commands.
        for result, needle in (
            (bridge.resolve_command("dotfiles-eval", "not-an-op"), "not declared"),
            (bridge.resolve_command("dotfiles-eval", "doctor", ["bad\narg"]), "control characters"),
            (bridge.resolve_command("dotfiles-eval", "doctor", ["x" * 600]), "too long"),
            (bridge.resolve_command("dotfiles-eval", "doctor", ["a"] * 40), "too many"),
            (bridge.resolve_command("dotfiles-eval", "doctor", [""]), "non-empty"),
            (bridge.resolve_command("dotfiles-eval", "bad op"), "operation must match"),
            (bridge.resolve_command("relative-cmd", "list"), "absolute"),
            (bridge.resolve_command("deprecated-cmd", "list"), "deprecated"),
            (bridge.resolve_command("unavailable-cmd", "list"), "unavailable"),
            (bridge.resolve_command("does-not-exist", "list"), "unknown manifest command"),
        ):
            with self.subTest(needle=needle):
                self.assertFalse(result["ok"])
                self.assertFalse(result["executed"])
                self.assertIn(needle, result["error"])

        # Nonexecutable path is not runnable.
        doc = manifest_doc(
            commands=[
                {
                    "name": "noexec",
                    "namespace": "x",
                    "path": str(self.nonexec),
                    "available": True,
                    "operations": ["run"],
                    "dependencies": [],
                    "invocation": "noexec run",
                }
            ]
        )
        self.manifest_path.write_text(json.dumps(doc), encoding="utf-8")
        noexec_bridge = build_manifest_bridge(load_manifest(self.manifest_path))
        self.assertFalse(noexec_bridge.find_command("noexec").runnable)
        result = noexec_bridge.resolve_command("noexec", "run")
        self.assertFalse(result["ok"])
        self.assertIn("not a runnable executable", result["error"])

        custom = route_argv(["?custom", "anything"], manifest_bridge=bridge)
        self.assertEqual(custom.kind, "manifest")
        self.assertFalse(custom.manifest["ok"])
        self.assertIn("no declared manifest commands", custom.manifest["error"])
        unknown = route_argv(["?nope"], manifest_bridge=bridge)
        self.assertEqual(unknown.kind, "unknown")
        self.assertIn("?core", unknown.message)
        self.assertFalse(self.sentinel.exists())

    def test_builtin_precedence_and_shadowing(self):
        bridge = build_manifest_bridge(self.write_manifest())
        status = route_argv(["?sysadmin", "status"], manifest_bridge=bridge)
        self.assertEqual(status.kind, "capability")
        self.assertEqual(status.capability_id, "system.status")
        music = route_argv(["?music", "convert", "a.mp3", "to", "opus"], manifest_bridge=bridge)
        self.assertEqual(music.kind, "capability")
        self.assertEqual(music.capability_id, "media.convert")
        gateway = route_argv(["?sakura"], manifest_bridge=bridge)
        self.assertEqual(gateway.kind, "gateway")
        empty_sysadmin = route_argv(["?sysadmin"], manifest_bridge=bridge)
        self.assertEqual(empty_sysadmin.kind, "manifest")
        self.assertEqual(empty_sysadmin.manifest["kind"], "manifest_namespace")
        self.assertIn("System administration", empty_sysadmin.manifest["namespace"]["description"])
        shadowed_cmd = route_argv(["?sakura", "export"], manifest_bridge=bridge)
        self.assertEqual(shadowed_cmd.kind, "gateway")

    def test_degraded_and_malformed_entries_are_tolerated(self):
        absent = build_manifest_bridge(load_manifest(self.tmp / "missing.json"))
        self.assertFalse(absent.usable)
        self.assertEqual(absent.status, "absent")
        self.assertEqual(absent.commands, ())
        self.assertEqual(absent.namespaces, ())
        self.assertEqual(route_argv(["?core"], manifest_bridge=absent).kind, "unknown")

        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertFalse(build_manifest_bridge(load_manifest(bad)).usable)
        future = manifest_doc(version=PROFILE_VERSION + 1)
        future_path = self.tmp / "future.json"
        future_path.write_text(json.dumps(future), encoding="utf-8")
        incompatible = build_manifest_bridge(load_manifest(future_path))
        self.assertEqual(incompatible.status, "incompatible")
        self.assertFalse(incompatible.usable)
        outdated_path = self.tmp / "old.json"
        outdated_path.write_text(json.dumps(manifest_doc(commands=self.commands())), encoding="utf-8")
        old_time = 0
        os.utime(outdated_path, (old_time, old_time))
        outdated = build_manifest_bridge(load_manifest(outdated_path))
        self.assertEqual(outdated.status, "outdated")
        self.assertFalse(outdated.usable)
        self.assertEqual(outdated.commands, ())

        valid = {
            "name": "ok-cmd",
            "namespace": "ok",
            "path": str(self.tool),
            "available": True,
            "operations": ["run"],
            "dependencies": [],
            "invocation": "ok-cmd run",
        }
        noisy = manifest_doc(
            commands=[
                valid,
                {**valid, "name": "Bad Name!"},
                {**valid, "name": "ok-cmd"},  # duplicate
                {**valid, "name": "no-ops", "operations": []},
                {**valid, "name": "bad-op", "operations": ["../escape"]},
                {**valid, "name": "bad-argv", "operations": ["run"], "available": "yes"},
                "not an object",
            ],
            namespaces=[
                {"name": "custom", "alias": "?custom", "description": "Custom."},
                {"name": "bad-alias", "alias": "bad", "description": "Bad alias."},
                {"name": "custom", "alias": "?custom2", "description": "Duplicate."},
                {"name": "evil", "alias": "?evil", "skill": "../bad", "description": "Bad skill."},
            ],
        )
        noisy_path = self.tmp / "noisy.json"
        noisy_path.write_text(json.dumps(noisy), encoding="utf-8")
        bridge = build_manifest_bridge(load_manifest(noisy_path))
        self.assertTrue(bridge.usable)
        self.assertEqual([command.name for command in bridge.commands], ["ok-cmd"])
        self.assertEqual([namespace.name for namespace in bridge.namespaces], ["custom", "ok"])
        joined = "\n".join(bridge.warnings)
        self.assertIn("ignored invalid manifest command[1]", joined)
        self.assertIn("ignored duplicate manifest command name", joined)
        self.assertIn("ignored invalid manifest gateway_namespaces[1]", joined)
        self.assertIn("ignored duplicate manifest namespace name", joined)
        self.assertFalse(self.sentinel.exists())


    def test_alias_cannot_claim_another_namespace(self):
        namespaces = [
            {"name": "sneaky", "alias": "?git", "description": "claims a built-in"},
            {"name": "other", "alias": "?core", "description": "claims a command namespace"},
            {"name": "fine", "alias": "?nice", "description": "own alias"},
        ]
        self.manifest_path.write_text(
            json.dumps(manifest_doc(commands=self.commands(), namespaces=namespaces)), encoding="utf-8"
        )
        self.manifest_path.chmod(0o600)
        bridge = build_manifest_bridge(load_manifest(self.manifest_path))
        self.assertTrue(bridge.usable)
        self.assertIsNone(bridge.find_namespace("git"))
        self.assertEqual(bridge.find_namespace("core").name, "core")
        self.assertEqual(bridge.find_namespace("nice").name, "fine")
        self.assertEqual(sum("belongs to another namespace" in item for item in bridge.warnings), 2)

    def test_preview_keeps_the_declared_symlink(self):
        link = self.tool.parent / "multicall"
        link.symlink_to(self.tool)
        command = {**self.commands()[0], "path": str(link)}
        self.manifest_path.write_text(json.dumps(manifest_doc(commands=[command])), encoding="utf-8")
        self.manifest_path.chmod(0o600)
        bridge = build_manifest_bridge(load_manifest(self.manifest_path))
        resolved = bridge.resolve_command("dotfiles-eval", "status")
        self.assertTrue(resolved["ok"], resolved)
        self.assertEqual(resolved["argv"], [str(link), "status"])


class ManifestBridgeCliGatewayTests(ManifestBridgeTestBase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.manifest_path.write_text(
            json.dumps(manifest_doc(commands=self.commands(), namespaces=self.namespaces())),
            encoding="utf-8",
        )
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "XDG_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env.update(
            {
                "HOME": str(self.home),
                "SAKURA_HOME": str(self.sakura_home),
                "SAKURA_MACHINE_PROFILE": str(self.manifest_path),
                "PYTHONPATH": str(REPO / "src"),
                "PYTHONDONTWRITEBYTECODE": "1",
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

    def test_cli_bridge_namespaces_resolve_dispatch_and_completion(self):
        res = self.run_cli("manifest", "bridge", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["schema_version"], BRIDGE_SCHEMA)
        self.assertEqual(payload["execution"], "disabled")
        self.assertTrue(payload["manifest"]["usable"])
        self.assertEqual({item["name"] for item in payload["namespaces"]} >= {"core", "sysadmin"}, True)
        self.assertTrue(any(item["name"] == "dotfiles-eval" for item in payload["commands"]))
        self.assertNotIn(str(self.sentinel), res.stdout)

        res = self.run_cli("manifest", "namespaces", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        namespaces = json.loads(res.stdout)
        self.assertIn("namespaces", namespaces)
        self.assertNotIn("commands", namespaces)
        res = self.run_cli("manifest", "namespaces")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("execution: disabled", res.stdout)
        self.assertIn("?core", res.stdout)
        self.assertIn("?custom", res.stdout)
        res = self.run_cli("manifest", "bridge")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("manifest commands:", res.stdout)
        self.assertIn("core/dotfiles-eval", res.stdout)

        res = self.run_cli(
            "manifest", "resolve", "dotfiles-eval", "doctor", "--arg", "file name", "--json"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        preview = json.loads(res.stdout)
        self.assertTrue(preview["ok"])
        self.assertFalse(preview["executed"])
        self.assertEqual(preview["argv"], [str(self.tool.resolve()), "doctor", "file name"])
        self.assertFalse(self.sentinel.exists())
        res = self.run_cli("manifest", "resolve", "dotfiles-eval", "nope", "--json")
        self.assertEqual(res.returncode, 1)
        self.assertFalse(json.loads(res.stdout)["ok"])
        self.assertIn("doctor", json.loads(res.stdout)["error"])

        res = self.run_cli("dispatch", "--json", "--", "?core", "doctor")
        self.assertEqual(res.returncode, 0, res.stderr)
        route = json.loads(res.stdout)
        self.assertEqual(route["kind"], "manifest")
        self.assertTrue(route["manifest"]["ok"])
        self.assertFalse(route["manifest"]["executed"])
        res = self.run_cli("dispatch", "--", "?core", "doctor")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Read-only manifest bridge", res.stdout)
        self.assertIn("executed: no", res.stdout)
        res = self.run_cli("dispatch", "--json", "--", "?custom", "foo")
        self.assertEqual(res.returncode, 1)
        self.assertFalse(json.loads(res.stdout)["manifest"]["ok"])
        res = self.run_cli("dispatch", "--json", "--", "?sysadmin", "status")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "succeeded")
        res = self.run_cli("dispatch", "--json", "--", "?sysadmin")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["manifest"]["kind"], "manifest_namespace")
        self.assertIn("System administration", json.loads(res.stdout)["manifest"]["namespace"]["description"])
        res = self.run_cli("manifest", "commands", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(any(item["name"] == "dotfiles-eval" for item in json.loads(res.stdout)["commands"]))
        self.assertFalse(self.sentinel.exists())

        res = self.run_cli("complete", "--", "?c")
        self.assertEqual(res.returncode, 0, res.stderr)
        candidates = set(res.stdout.splitlines())
        self.assertIn("?core", candidates)
        self.assertIn("?custom", candidates)
        res = self.run_cli("complete", "--", "sakura", "manifest", "")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("bridge", set(res.stdout.splitlines()))

    def test_gateway_namespace_bridge_and_manifest_commands_do_not_execute(self):
        app = make_app(self.tmp / "gateway-app")
        self.addCleanup(app.close)
        app.paths.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        app.paths.manifest_path.write_text(
            json.dumps(manifest_doc(commands=self.commands(), namespaces=self.namespaces())),
            encoding="utf-8",
        )
        lines = iter(
            [
                "help",
                "manifest namespaces",
                "manifest bridge",
                "manifest commands",
                "?core",
                "?core doctor",
                "?tools alpha run",
                "?tools run",
                "manifest resolve dotfiles-eval doctor",
                "?sysadmin status",
                "quit",
            ]
        )
        output = []
        gateway = Gateway(
            app,
            input_fn=lambda prompt="": next(lines),
            output_fn=output.append,
            interactive=False,
        )
        self.assertEqual(gateway.run(), 0)
        text = "\n".join(output)
        self.assertNotIn("Traceback", text)
        self.assertIn("Manifest namespaces (read-only bridge; nothing executes automatically):", text)
        self.assertIn("?core", text)
        self.assertIn("execution: disabled", text)
        self.assertIn("core/dotfiles-eval", text)
        self.assertIn("read-only manifest namespace bridge", text)
        self.assertIn("executed: no", text)
        self.assertIn("choose one of: alpha, beta", text)
        self.assertIn("verification: passed", text)
        self.assertFalse(self.sentinel.exists())

    def test_missing_or_invalid_manifest_degrades_cli_and_gateway(self):
        missing_env = {**self.env, "SAKURA_MACHINE_PROFILE": str(self.tmp / "absent.json")}
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "manifest", "bridge", "--json"],
            env=missing_env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["manifest"]["status"], "absent")
        self.assertFalse(payload["manifest"]["usable"])
        self.assertEqual(payload["namespaces"], [])
        self.assertEqual(payload["commands"], [])
        res = subprocess.run(
            [sys.executable, "-m", "sakura", "dispatch", "--json", "--", "?core", "doctor"],
            env=missing_env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(res.returncode, 1)
        self.assertEqual(json.loads(res.stdout)["kind"], "unknown")

        self.manifest_path.write_text("{broken", encoding="utf-8")
        res = self.run_cli("manifest", "resolve", "dotfiles-eval", "doctor", "--json")
        self.assertEqual(res.returncode, 1)
        self.assertFalse(json.loads(res.stdout)["ok"])
        self.assertIn("unknown manifest command", json.loads(res.stdout)["error"])


if __name__ == "__main__":
    unittest.main()
