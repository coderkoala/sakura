import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, write_executable

from sakura.config import ConfigError, config_from_dict, default_config
from sakura.gateway import Gateway
from sakura.planner import PlanResult
from sakura.render import (
    Renderer,
    make_card,
    provenance_documents,
    provenance_execution,
    provenance_memory,
    provenance_plan,
    provenance_request,
)

REPO = Path(__file__).resolve().parents[1]

FAKE_SYSTEMCTL = """#!/usr/bin/env python3
import os, pathlib, sys
state = pathlib.Path(os.environ["FAKE_SYSTEMCTL_STATE"])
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
    if active:
        print("active")
        sys.exit(0)
    print("inactive")
    sys.exit(3)
if cmd == "restart":
    state.write_text("active")
    print("restarted")
    sys.exit(0)
print("unsupported", file=sys.stderr)
sys.exit(2)
"""

RESTART_ARGS = {"scope": "user", "service": "demo"}
DIGEST_RE = re.compile(r"\b[0-9a-f]{64}\b")


def unbox(text: str) -> str:
    parts = []
    for line in text.splitlines():
        if line.startswith("| ") and line.endswith(" |"):
            parts.append(line[2:-2].strip())
        elif line.startswith("+") and line.endswith("+"):
            continue
        else:
            parts.append(line)
    return re.sub(r"\s+", " ", " ".join(parts))


class RenderPrimitiveTests(unittest.TestCase):
    def test_ascii_card_wraps_to_width_without_ansi(self):
        long_value = "x" * 300
        lines = make_card(
            "Approval required: service.restart",
            [
                "provenance: user -> gateway capability request (service.restart); approval pending",
                "args digest: " + "a" * 64,
                "long: " + long_value,
                "",
                "next: sakura approvals approve apr_123 --digest " + "a" * 64,
            ],
            width=90,
        )
        self.assertTrue(all(len(line) <= 90 for line in lines), [len(line) for line in lines])
        self.assertTrue(lines[0].startswith("+") and lines[0].endswith("+"))
        self.assertTrue(lines[-1].startswith("+-") and lines[-1].endswith("-+"))
        joined = "\n".join(lines)
        self.assertIn("Approval required: service.restart", joined)
        self.assertIn("args digest: " + "a" * 64, unbox(joined))
        self.assertNotIn("\x1b[", joined)

    def test_provenance_formatters(self):
        class R:
            actor = "user"
            source = "deterministic"
            capability_id = "files.search"
            status = "succeeded"
            verification = {"passed": True, "message": "ok"}

        self.assertIn(
            "provenance: user -> deterministic capability (files.search); executed; verified",
            provenance_execution(R()),
        )
        self.assertIn(
            "local model role=primary provider=llama model=app",
            provenance_plan(
                PlanResult(
                    "succeeded",
                    role="primary",
                    provider_id="llama",
                    locality="local",
                    model="app",
                    streamed=True,
                )
            ),
        )
        cloud = provenance_plan(
            PlanResult(
                "succeeded",
                role="primary",
                provider_id="cloud",
                locality="cloud",
                model="m",
            )
        )
        self.assertIn("EXPLICIT CLOUD MODEL", cloud)
        self.assertIn("request content leaves this machine", cloud)
        self.assertTrue(provenance_documents({"mode": "fts"}).startswith("provenance: local document index snapshot"))
        self.assertIn("FTS5 + local embeddings", provenance_documents({"mode": "hybrid", "embeddings": {"model": "embed"}}))
        self.assertIn("explicit local memory", provenance_memory())
        self.assertIn("source=cli", provenance_memory("cli"))
        self.assertIn("model proposal -> capability", provenance_request("model", "model", "files.search"))

    def test_renderer_paging_interactive_and_noninteractive(self):
        lines = [f"line {i}" for i in range(1, 8)]
        output = []
        prompts = []
        answers = iter(["", ""])
        renderer = Renderer(
            output.append,
            lambda prompt: (prompts.append(prompt), next(answers))[1],
            interactive=True,
            page_lines=3,
        )
        self.assertTrue(renderer.emit(lines))
        self.assertEqual(output, lines)
        self.assertEqual(len(prompts), 2)
        self.assertIn("-- more (lines 1-3 of 7) [Enter=next, q=quit] --", prompts[0])

        output = []
        prompts = []
        renderer = Renderer(
            output.append,
            lambda prompt: (prompts.append(prompt), "q")[1],
            interactive=True,
            page_lines=3,
        )
        self.assertFalse(renderer.emit(lines))
        self.assertEqual(output[:3], lines[:3])
        self.assertIn("-- output stopped at line 3 of 7 --", output[-1])
        self.assertEqual(len(prompts), 1)

        output = []
        prompts = []
        renderer = Renderer(
            output.append,
            lambda prompt: prompts.append(prompt) or "",
            interactive=False,
            page_lines=2,
        )
        self.assertTrue(renderer.emit(lines))
        self.assertEqual(output, lines)
        self.assertEqual(prompts, [])

    def test_gateway_config_defaults_and_validation(self):
        config = default_config()
        self.assertEqual(config.gateway_page_lines, 20)
        self.assertEqual(config.gateway_width, 88)
        with self.assertRaises(ConfigError):
            config_from_dict({"gateway": {"page_lines": 0}})
        with self.assertRaises(ConfigError):
            config_from_dict({"gateway": {"width": 10}})
        with self.assertRaises(ConfigError):
            config_from_dict({"gateway": {"width": 300}})


class GatewayRenderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "note.txt").write_text("hello", encoding="utf-8")
        self.addCleanup(self._tmp.cleanup)
        self.fakebin = self.tmp / "fakebin"
        self.fakebin.mkdir()
        write_executable(self.fakebin / "systemctl", FAKE_SYSTEMCTL)
        self.state_file = self.tmp / "service.state"
        self.env = {
            "PATH": f"{self.fakebin}:{os.environ.get('PATH', '')}",
            "FAKE_SYSTEMCTL_STATE": str(self.state_file),
        }

    def new_app(self, *, interactive=False, page_lines=100, width=88, subdir="app"):
        target = self.tmp / subdir
        target.mkdir(parents=True, exist_ok=True)
        config = config_from_dict(
            {
                "gateway": {"page_lines": page_lines, "width": width},
                "models": {
                    "providers": {
                        "llama-cpp-local": {
                            "type": "llama_cpp",
                            "base_url": "http://127.0.0.1:1/v1",
                            "locality": "local",
                            "timeout_s": 0.2,
                        }
                    }
                },
            }
        )
        app = make_app(target, config=config)
        self.addCleanup(app.close)
        return app

    def run_gateway(self, app, lines, *, interactive=False, page_lines=100):
        output = []
        prompts = []
        feeds = iter(lines)

        def input_fn(prompt=""):
            prompts.append(prompt)
            try:
                return next(feeds)
            except StopIteration:
                raise EOFError

        gw = Gateway(
            app,
            input_fn=input_fn,
            output_fn=output.append,
            interactive=interactive,
        )
        gw.run()
        return "\n".join(output), output, prompts

    def test_noninteractive_preview_and_approval_cards(self):
        app = self.new_app()
        with mock.patch.dict(os.environ, self.env, clear=False):
            text, _, prompts = self.run_gateway(
                app,
                [
                    'preview service.restart {"scope":"user","service":"demo"}',
                    "?sysadmin restart nginx",
                    "quit",
                ],
            )
        flat = unbox(text)
        self.assertIn("Preview: service.restart", text)
        self.assertIn(
            "provenance: user -> deterministic capability (service.restart); dry-run preview; not executed (preview)",
            flat,
        )
        self.assertIn("nothing executed (dry-run preview)", flat)
        self.assertIn("args:", flat)
        self.assertIn("preview:", flat)
        self.assertIn("policy:", flat)
        self.assertRegex(text, DIGEST_RE)
        self.assertIn("Approval required: service.restart", text)
        self.assertIn("approval id: apr_", flat)
        self.assertIn("approval pending; not executed", flat)
        self.assertIn("next: sakura approvals approve apr_", flat)
        self.assertIn("then: sakura do service.restart --args", flat)
        self.assertIn("--approval-id apr_", flat)
        self.assertIn("+ Approval required: service.restart", text)
        self.assertFalse(self.state_file.exists())
        self.assertTrue(all("sakura> " in prompt for prompt in prompts))

    def test_interactive_approval_yes_no_and_paging_quit(self):
        # Yes path: card shown, explicit y approves, capability executes and verifies.
        app = self.new_app(subdir="app-yes")
        with mock.patch.dict(os.environ, self.env, clear=False):
            text, _, prompts = self.run_gateway(
                app,
                [
                    'do service.restart {"scope":"user","service":"demo"}',
                    "y",
                    "quit",
                ],
                interactive=True,
            )
        flat = unbox(text)
        self.assertIn("Approval required: service.restart", text)
        self.assertIn("provenance: user -> gateway capability request (service.restart); approval pending; not executed", flat)
        self.assertIn("risk: modify, privileged", flat)
        self.assertIn("args digest:", flat)
        self.assertIn("nothing is executed unless you explicitly confirm below [y/N].", flat)
        self.assertIn("status: succeeded", flat)
        self.assertIn("verification: passed", flat)
        self.assertIn("user -> deterministic capability (service.restart); executed; verified", flat)
        self.assertIn("Approve these exact arguments? [y/N] ", prompts)
        self.assertTrue(self.state_file.exists())
        self.state_file.unlink()

        # No path: explicit n denies; no execution/mutation.
        app_no = self.new_app(subdir="app-no")
        with mock.patch.dict(os.environ, self.env, clear=False):
            text_no, _, prompts_no = self.run_gateway(
                app_no,
                [
                    'do service.restart {"scope":"user","service":"demo"}',
                    "n",
                    "quit",
                ],
                interactive=True,
            )
        self.assertIn("Approve these exact arguments? [y/N] ", prompts_no)
        self.assertIn("status: denied", unbox(text_no))
        self.assertIn("approval declined by user", unbox(text_no))
        self.assertFalse(self.state_file.exists())

        # Quit during paged approval card aborts confirmation without prompting y/N.
        app_quit = self.new_app(subdir="app-quit", page_lines=4)
        with mock.patch.dict(os.environ, self.env, clear=False):
            text_quit, _, prompts_quit = self.run_gateway(
                app_quit,
                [
                    'do service.restart {"scope":"user","service":"demo"}',
                    "q",
                    "",
                    "quit",
                ],
                interactive=True,
                page_lines=4,
            )
        self.assertTrue(any("-- more (lines 1-4 of" in prompt for prompt in prompts_quit))
        self.assertIn("-- output stopped at line 4 of", text_quit)
        self.assertIn("Approval card paging stopped; no approval recorded.", text_quit)
        self.assertNotIn("Approve these exact arguments? [y/N] ", prompts_quit)
        self.assertIn("status: denied", unbox(text_quit))
        self.assertFalse(self.state_file.exists())

    def test_planner_approval_card_and_provenance_labels(self):
        app = self.new_app(subdir="app-planner")
        args = {"scope": "user", "service": "demo"}
        digest = "b" * 64
        pending = app.approvals.create_request(
            capability_id="service.restart",
            args=args,
            digest=digest,
            actor="user",
            source="model",
            preview={"mutates": True, "argv": ["systemctl", "restart", "demo"]},
            ttl_seconds=600,
        )
        result = PlanResult(
            "approval_required",
            error="approval required",
            role="primary",
            provider_id="llama-cpp-local",
            locality="local",
            model="Qwen4-test",
            approval={
                "approval_id": pending["id"],
                "args_digest": digest,
                "capability_id": "service.restart",
                "preview": {"mutates": True, "argv": ["systemctl", "restart", "demo"]},
                "policy": {"reasons": ["risk 'privileged' requires approval"]},
            },
        )
        output = []
        gw = Gateway(app, output_fn=output.append, interactive=False)
        gw._print_plan(result)
        text = "\n".join(output)
        flat = unbox(text)
        self.assertIn("Approval required: service.restart", text)
        self.assertIn("provenance: local model role=primary provider=llama-cpp-local model=Qwen4-test; no tool calls", flat)
        self.assertIn(f"approval id: {pending['id']}", flat)
        self.assertIn(f"args digest: {digest}", flat)
        self.assertIn("args:", flat)
        self.assertIn("preview:", flat)
        self.assertIn(f"next: sakura approvals approve {pending['id']} --digest {digest}", flat)
        self.assertIn("then: sakura do service.restart --args", flat)

        # Plain planner answer has local provenance; cloud provenance is loud.
        output.clear()
        gw._print_plan(
            PlanResult(
                "succeeded",
                role="primary",
                provider_id="llama-cpp-local",
                locality="local",
                model="Qwen4-test",
                answer="answer text",
                steps=[{"capability_id": "docs.search", "status": "succeeded"}],
                streamed=True,
            )
        )
        text = "\n".join(output)
        self.assertIn("provenance: local model role=primary provider=llama-cpp-local model=Qwen4-test + tool steps: docs.search; streamed", unbox(text))
        self.assertIn("answer text", text)
        output.clear()
        gw._print_plan(
            PlanResult(
                "succeeded",
                role="primary",
                provider_id="cloud-x",
                locality="cloud",
                model="cloud-model",
                answer="cloud answer",
            )
        )
        text = "\n".join(output)
        self.assertIn("EXPLICIT CLOUD MODEL role=primary provider=cloud-x model=cloud-model (request content leaves this machine)", unbox(text))

        # Docs and memory gateway outputs include explicit provenance.
        doc_root = self.tmp / "docs"
        doc_root.mkdir()
        (doc_root / "guide.md").write_text("unique gateway document token\n", encoding="utf-8")
        app.documents.add(doc_root)
        app.memory.add("user", "gateway memory note")
        text_docs, _, _ = self.run_gateway(
            app, ["docs search unique", "memory", "memory search gateway", "quit"]
        )
        self.assertIn("provenance: local document index snapshot (FTS5 only); citations path:start-end", unbox(text_docs))
        self.assertIn("provenance: explicit local memory", unbox(text_docs))
        self.assertIn("guide.md:1", text_docs)

    def test_gateway_interactive_paging_and_noninteractive_full_output(self):
        app = self.new_app(subdir="app-paging", page_lines=4, width=72)
        output = []
        prompts = []
        answers = iter(["capabilities", "", "q", "quit"])

        def input_fn(prompt=""):
            prompts.append(prompt)
            try:
                return next(answers)
            except StopIteration:
                raise EOFError

        gw = Gateway(
            app,
            input_fn=input_fn,
            output_fn=output.append,
            interactive=True,
        )
        self.assertEqual(gw.run(), 0)
        text = "\n".join(output)
        self.assertIn("provenance: local typed capability registry", text)
        self.assertIn("backup.check", text)  # first page; do not depend on the library size
        self.assertTrue(any("-- more (lines 1-4 of" in prompt for prompt in prompts))
        self.assertIn("-- output stopped at line 8 of", text)

        # Noninteractive: same page_lines prints complete output, no pager prompt.
        app_full = self.new_app(subdir="app-full", page_lines=2, width=72)
        text_full, _, prompts_full = self.run_gateway(
            app_full, ["capabilities", "quit"], interactive=False, page_lines=2
        )
        self.assertNotIn("-- more", text_full)
        self.assertIn("docs.search", text_full)
        self.assertNotIn("-- more", "\n".join(prompts_full))


class CliProvenanceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "note.txt").write_text("cli provenance token\n", encoding="utf-8")
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        config_path = self.tmp / "sakura-home" / "config.toml"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            """
[models.providers.llama-cpp-local]
type = "llama_cpp"
base_url = "http://127.0.0.1:1/v1"
locality = "local"
timeout_s = 0.2

[models.catalog.local-qwen]
provider = "llama-cpp-local"
model = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS"
context_length = 8192
context_extended = 16384

[models.roles]
primary = "local-qwen"
coding = "local-qwen"
fast = "local-qwen"
heavy = "local-qwen"
embeddings = "local-qwen"
vision = "local-qwen"
speech = "local-qwen"
""",
            encoding="utf-8",
        )
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.tmp / "sakura-home")
        self.env["SAKURA_CONFIG"] = str(config_path)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.work),
            text=True,
            capture_output=True,
            timeout=20,
        )

    def test_cli_human_provenance_and_json_unchanged(self):
        res = self.run_cli("preview", "files.search", "--args", '{"root":"."}')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (files.search); dry-run preview; not executed (preview)", res.stdout)
        res = self.run_cli("do", "files.search", "--args", '{"root":"."}', "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (files.search); executed; verified", res.stdout)
        res = self.run_cli("do", "files.search", "--args", '{"root":"."}', "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("provenance", res.stdout)

        res = self.run_cli("memory", "add", "--scope", "user", "provmem")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("memory", "list", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: explicit local memory", res.stdout)
        res = self.run_cli("memory", "show", "1", "--details")
        self.assertIn("provenance: explicit local memory (source=cli)", res.stdout)
        res = self.run_cli("memory", "show", "1", "--json")
        self.assertNotIn("provenance", res.stdout)

        res = self.run_cli("docs", "add", str(self.work), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("docs", "search", "cli provenance token", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: local document index snapshot (FTS5 only); citations path:start-end", res.stdout)
        self.assertIn("note.txt:1", res.stdout)
        res = self.run_cli("docs", "search", "cli provenance token", "--json")
        self.assertNotIn('"provenance"', res.stdout)

        res = self.run_cli("ask", "hello", "--details")
        self.assertEqual(res.returncode, 3)
        self.assertIn("provenance: model unavailable", res.stderr)
        self.assertIn("no response generated", res.stderr)


if __name__ == "__main__":
    unittest.main()
