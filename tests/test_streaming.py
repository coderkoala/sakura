import json
import os
import re
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from support import make_app

from sakura.config import ROLE_NAMES, config_from_dict
from sakura.gateway import Gateway
from sakura.proc import CancelToken
from sakura.providers import ChatRequest, OpenAICompatibleProvider

REPO = Path(__file__).resolve().parents[1]


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class StreamingServer:
    """Local OpenAI-compatible server supporting SSE streaming and JSON fallback."""

    def __init__(self, responder, models=("model-a",)):
        self.requests = []
        self.first_chunk = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send_json(self, payload):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def do_GET(self):
                if self.path.endswith("/models"):
                    self._send_json({"data": [{"id": name} for name in models]})
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append(body)
                spec = responder(body, len(outer.requests))
                if isinstance(spec, dict):
                    self._send_json(spec)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    for delay, event in spec:
                        if delay:
                            time.sleep(delay)
                        if event == "[DONE]":
                            raw = b"data: [DONE]\n\n"
                        else:
                            raw = b"data: " + json.dumps(event).encode("utf-8") + b"\n\n"
                        self.wfile.write(raw)
                        self.wfile.flush()
                        if event != "[DONE]":
                            outer.first_chunk.set()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return

        self.httpd = _Server(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def text_events(chunks, *, delay=0.0, usage=None, finish="stop"):
    events = []
    for chunk in chunks:
        events.append(
            (
                delay,
                {
                    "choices": [
                        {"delta": {"content": chunk}, "finish_reason": None}
                    ]
                },
            )
        )
    final = {"choices": [{"delta": {}, "finish_reason": finish}]}
    if usage is not None:
        final["usage"] = usage
    events.append((0, final))
    events.append((0, "[DONE]"))
    return events


def tool_events():
    return [
        (
            0.01,
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_1",
                                    "function": {
                                        "name": "cap_files__search",
                                        "arguments": '{"root":',
                                    },
                                }
                            ]
                        },
                        "finish_reason": None,
                    }
                ]
            },
        ),
        (
            0.01,
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 1,
                                    "id": "call_2",
                                    "function": {
                                        "name": "cap_git__status",
                                        "arguments": "{}",
                                    },
                                }
                            ]
                        },
                        "finish_reason": None,
                    }
                ]
            },
        ),
        (
            0.01,
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "function": {"arguments": '"."}'},
                                }
                            ]
                        },
                        "finish_reason": None,
                    }
                ]
            },
        ),
        (
            0,
            {
                "choices": [
                    {"delta": {}, "finish_reason": "tool_calls"}
                ]
            },
        ),
        (0, "[DONE]"),
    ]


def single_tool_events():
    return [
        (
            0.01,
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_1",
                                    "function": {
                                        "name": "cap_files__search",
                                        "arguments": '{"root":"."',
                                    },
                                }
                            ]
                        },
                        "finish_reason": None,
                    }
                ]
            },
        ),
        (
            0.01,
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "function": {
                                        "arguments": ',"extensions":["txt"]}'
                                    },
                                }
                            ]
                        },
                        "finish_reason": None,
                    }
                ]
            },
        ),
        (
            0,
            {
                "choices": [
                    {"delta": {}, "finish_reason": "tool_calls"}
                ]
            },
        ),
        (0, "[DONE]"),
    ]


def slow_events(count=80, delay=0.05, chunk="x"):
    events = []
    for _ in range(count):
        events.append(
            (
                delay,
                {
                    "choices": [
                        {"delta": {"content": chunk}, "finish_reason": None}
                    ]
                },
            )
        )
    return events


def json_text(text, usage=None):
    payload = {
        "choices": [
            {
                "message": {"content": text},
                "finish_reason": "stop",
            }
        ]
    }
    if usage is not None:
        payload["usage"] = usage
    return payload


def stream_config(base_url, *, provider_timeout=5.0, ask_timeout=5.0):
    return config_from_dict(
        {
            "models": {
                "providers": {
                    "fake": {
                        "type": "openai_compatible",
                        "base_url": base_url,
                        "locality": "local",
                        "timeout_s": provider_timeout,
                    }
                },
                "catalog": {
                    "model-a": {
                        "provider": "fake",
                        "model": "model-a",
                        "context_length": 4096,
                        "context_extended": 8192,
                    }
                },
                "roles": {role: "model-a" for role in ROLE_NAMES},
            },
            "planner": {"ask_timeout_s": ask_timeout},
        }
    )


class StreamingTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def start_server(self, responder):
        server = StreamingServer(responder)
        self.addCleanup(server.close)
        return server

    def open_app(self, config):
        app = make_app(self.tmp, config=config)
        self.addCleanup(app.close)
        return app


class StreamingProviderTests(StreamingTestCase):
    def test_stream_complete_incremental_callback_ttft_and_usage(self):
        server = self.start_server(
            lambda body, n: text_events(
                ["Hel", "lo"],
                delay=0.05,
                usage={"prompt_tokens": 4, "completion_tokens": 2},
            )
        )
        provider = OpenAICompatibleProvider(stream_config(server.base_url).providers["fake"])
        callbacks = []

        def on_text(chunk):
            callbacks.append((time.monotonic(), chunk))

        response = provider.stream_complete(
            ChatRequest(
                model="model-a",
                messages=[{"role": "user", "content": "hi"}],
                timeout_s=2.0,
            ),
            on_text=on_text,
        )
        returned = time.monotonic()
        self.assertEqual(response.text, "Hello")
        self.assertTrue(response.streamed)
        self.assertEqual(response.finish_reason, "stop")
        self.assertEqual(response.usage["completion_tokens"], 2)
        self.assertIsNotNone(response.ttft_ms)
        self.assertIsNotNone(response.elapsed_ms)
        self.assertEqual([chunk for _, chunk in callbacks], ["Hel", "lo"])
        self.assertLess(callbacks[0][0], returned - 0.02)
        self.assertGreaterEqual(response.elapsed_ms, response.ttft_ms)
        self.assertTrue(server.requests[0]["stream"])

    def test_stream_complete_tool_call_fragments(self):
        server = self.start_server(lambda body, n: tool_events())
        provider = OpenAICompatibleProvider(stream_config(server.base_url).providers["fake"])
        response = provider.stream_complete(
            ChatRequest(
                model="model-a",
                messages=[{"role": "user", "content": "find"}],
                timeout_s=2.0,
            )
        )
        self.assertEqual(response.text, "")
        self.assertTrue(response.streamed)
        self.assertEqual(response.finish_reason, "tool_calls")
        self.assertEqual([call.id for call in response.tool_calls], ["call_1", "call_2"])
        self.assertEqual(
            [call.name for call in response.tool_calls],
            ["cap_files__search", "cap_git__status"],
        )
        self.assertEqual(
            json.loads(response.tool_calls[0].arguments_json), {"root": "."}
        )
        self.assertEqual(json.loads(response.tool_calls[1].arguments_json), {})
        self.assertIsNotNone(response.ttft_ms)

    def test_stream_cancel_token_and_deadline(self):
        server = self.start_server(lambda body, n: slow_events())
        provider = OpenAICompatibleProvider(stream_config(server.base_url).providers["fake"])
        token = CancelToken()
        seen = []

        def on_text(chunk):
            seen.append(chunk)
            token.cancel()

        started = time.monotonic()
        cancelled = provider.stream_complete(
            ChatRequest(
                model="model-a",
                messages=[{"role": "user", "content": "slow"}],
                timeout_s=2.0,
            ),
            on_text=on_text,
            cancel_token=token,
        )
        elapsed = time.monotonic() - started
        self.assertTrue(cancelled.cancelled)
        self.assertFalse(cancelled.timed_out)
        self.assertTrue(cancelled.text.startswith("x"))
        self.assertEqual(seen, [cancelled.text])
        self.assertIsNotNone(cancelled.ttft_ms)
        self.assertLess(elapsed, 0.8)

        started = time.monotonic()
        timed_out = provider.stream_complete(
            ChatRequest(
                model="model-a",
                messages=[{"role": "user", "content": "slow"}],
                timeout_s=0.25,
            )
        )
        elapsed = time.monotonic() - started
        self.assertTrue(timed_out.timed_out)
        self.assertFalse(timed_out.cancelled)
        self.assertIsNotNone(timed_out.ttft_ms)
        self.assertGreaterEqual(elapsed, 0.18)
        self.assertLess(elapsed, 1.0)

    def test_stream_complete_non_stream_json_fallback(self):
        server = self.start_server(
            lambda body, n: json_text("fallback", usage={"completion_tokens": 1})
        )
        provider = OpenAICompatibleProvider(stream_config(server.base_url).providers["fake"])
        chunks = []
        response = provider.stream_complete(
            ChatRequest(
                model="model-a",
                messages=[{"role": "user", "content": "hi"}],
                timeout_s=2.0,
            ),
            on_text=chunks.append,
        )
        self.assertEqual(response.text, "fallback")
        self.assertFalse(response.streamed)
        self.assertIsNone(response.ttft_ms)
        self.assertEqual(chunks, ["fallback"])
        self.assertTrue(server.requests[0]["stream"])
        response2 = provider.complete(
            ChatRequest(model="model-a", messages=[{"role": "user", "content": "hi"}])
        )
        self.assertEqual(response2.text, "fallback")
        self.assertFalse(server.requests[-1]["stream"])


class PlannerStreamingTests(StreamingTestCase):
    def test_planner_streams_ttft_json_fields_and_conversation(self):
        server = self.start_server(
            lambda body, n: text_events(
                ["Hel", "lo"],
                delay=0.02,
                usage={"prompt_tokens": 4, "completion_tokens": 2},
            )
        )
        app = self.open_app(stream_config(server.base_url))
        chunks = []
        result = app.planner.ask("hello", save=True, on_text=chunks.append)
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(result.answer, "Hello")
        self.assertTrue(result.streamed)
        self.assertEqual(chunks, ["Hel", "lo"])
        self.assertIsNotNone(result.ttft_ms)
        self.assertIsNotNone(result.elapsed_ms)
        payload = result.to_dict()
        self.assertTrue(payload["streamed"])
        self.assertIsNotNone(payload["ttft_ms"])
        self.assertIsNotNone(payload["elapsed_ms"])
        self.assertTrue(server.requests[0]["stream"])
        self.assertIn("tools", server.requests[0])
        messages = app.conversations.get_messages(result.conversation_id)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["content"], "Hello")
        row = app.db.conn.execute(
            "SELECT status, error FROM model_calls ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual((row["status"], row["error"]), ("ok", None))

    def test_planner_streaming_tool_call_flow_keeps_executor_contract(self):
        work = self.tmp / "work"
        work.mkdir()
        (work / "note.txt").write_text("hello", encoding="utf-8")

        def responder(body, n):
            if n == 1:
                return single_tool_events()
            return text_events(["found it"], delay=0.01)

        server = self.start_server(responder)
        app = self.open_app(stream_config(server.base_url))
        original_cwd = os.getcwd()
        os.chdir(work)
        try:
            chunks = []
            result = app.planner.ask(
                f"find txt in {work}", save=True, on_text=chunks.append
            )
        finally:
            os.chdir(original_cwd)
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(result.answer, "found it")
        self.assertTrue(result.streamed)
        self.assertIn("found it", chunks)
        self.assertEqual(len(server.requests), 2)
        self.assertTrue(server.requests[0]["stream"])
        self.assertTrue(server.requests[1]["stream"])
        tool_messages = [
            m for m in server.requests[1]["messages"] if m.get("role") == "tool"
        ]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn("<untrusted_data", tool_messages[0]["content"])
        self.assertEqual(len(result.steps), 1)
        self.assertEqual(result.steps[0]["status"], "succeeded")
        self.assertIn("ttft_ms", result.steps[0])
        self.assertTrue(result.steps[0]["streamed"])
        messages = app.conversations.get_messages(result.conversation_id)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["content"], "found it")

    def test_planner_cancel_saves_user_only_and_records_model_call(self):
        server = self.start_server(lambda body, n: slow_events())
        app = self.open_app(stream_config(server.base_url))
        token = CancelToken()
        chunks = []

        def on_text(chunk):
            chunks.append(chunk)
            token.cancel()

        result = app.planner.ask(
            "slow",
            save=True,
            on_text=on_text,
            cancel_token=token,
        )
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(result.error, "cancelled")
        self.assertTrue(result.streamed)
        self.assertIsNotNone(result.ttft_ms)
        self.assertTrue(chunks)
        self.assertEqual(result.answer, "".join(chunks))
        messages = app.conversations.get_messages(result.conversation_id)
        self.assertEqual([m["role"] for m in messages], ["user"])
        row = app.db.conn.execute(
            "SELECT status, error FROM model_calls ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual((row["status"], row["error"]), ("cancelled", "cancelled"))
        payload = result.to_dict()
        self.assertEqual(payload["status"], "cancelled")
        self.assertTrue(payload["streamed"])

    def test_planner_per_call_and_overall_timeouts(self):
        server = self.start_server(lambda body, n: slow_events())
        # Per-call provider timeout fires first.
        app = self.open_app(
            stream_config(server.base_url, provider_timeout=0.2, ask_timeout=5.0)
        )
        started = time.monotonic()
        result = app.planner.ask("slow", save=True)
        elapsed = time.monotonic() - started
        self.assertEqual(result.status, "timed_out")
        self.assertIn("model call timed out", result.error)
        self.assertIsNotNone(result.ttft_ms)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(
            [m["role"] for m in app.conversations.get_messages(result.conversation_id)],
            ["user"],
        )
        row = app.db.conn.execute(
            "SELECT status FROM model_calls ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual(row["status"], "timeout")

        # Overall ask deadline fires first.
        case2 = self.tmp / "overall-timeout"
        case2.mkdir()
        server2 = self.start_server(lambda body, n: slow_events())
        app2 = make_app(
            case2, config=stream_config(server2.base_url, provider_timeout=5.0, ask_timeout=0.25)
        )
        self.addCleanup(app2.close)
        started = time.monotonic()
        result2 = app2.planner.ask("slow", save=True)
        elapsed = time.monotonic() - started
        self.assertEqual(result2.status, "timed_out")
        self.assertIn("ask deadline exceeded", result2.error)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(
            [m["role"] for m in app2.conversations.get_messages(result2.conversation_id)],
            ["user"],
        )
        invalid = app2.planner.ask("bad", save=False, timeout_s=0)
        self.assertEqual(invalid.status, "invalid_request")

    def test_planner_non_stream_fallback_and_no_stream_mode(self):
        server = self.start_server(
            lambda body, n: json_text("fallback", usage={"completion_tokens": 1})
        )
        app = self.open_app(stream_config(server.base_url))
        chunks = []
        result = app.planner.ask("hello", save=False, on_text=chunks.append)
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.answer, "fallback")
        self.assertFalse(result.streamed)
        self.assertIsNone(result.ttft_ms)
        self.assertEqual(chunks, ["fallback"])
        self.assertTrue(server.requests[0]["stream"])
        chunks.clear()
        result2 = app.planner.ask("hello", save=False, stream=False, on_text=chunks.append)
        self.assertEqual(result2.status, "succeeded")
        self.assertEqual(result2.answer, "fallback")
        self.assertFalse(result2.streamed)
        self.assertIsNone(result2.ttft_ms)
        self.assertEqual(chunks, [])
        self.assertFalse(server.requests[-1]["stream"])

    def test_planner_invalid_timeout_is_invalid_request(self):
        app = self.open_app(stream_config("http://127.0.0.1:1/v1"))
        result = app.planner.ask("hello", save=False, timeout_s=0)
        self.assertEqual(result.status, "invalid_request")
        self.assertEqual(result.elapsed_ms, 0)


class StreamingCliAndGatewayTests(StreamingTestCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.tmp / "sakura-home")
        self.env["SAKURA_CONFIG"] = str(self.tmp / "sakura-home" / "config.toml")

    def write_config(self, base_url, *, provider_timeout=5.0, ask_timeout=5.0):
        config_path = Path(self.env["SAKURA_CONFIG"])
        config_path.parent.mkdir(parents=True, exist_ok=True)
        roles = "\n".join(f'{role} = "model-a"' for role in ROLE_NAMES)
        config_path.write_text(
            f"""
[models.providers.fake]
type = "openai_compatible"
base_url = "{base_url}"
locality = "local"
timeout_s = {provider_timeout}

[models.catalog.model-a]
provider = "fake"
model = "model-a"
context_length = 4096
context_extended = 8192

[models.roles]
{roles}

[planner]
ask_timeout_s = {ask_timeout}
""",
            encoding="utf-8",
        )

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=15,
        )

    def test_cli_human_stream_metrics_json_and_no_stream(self):
        server = self.start_server(
            lambda body, n: (
                text_events(["Hel", "lo"], delay=0.03, usage={"completion_tokens": 2})
                if body.get("stream")
                else json_text("Hello", usage={"completion_tokens": 2})
            )
        )
        self.write_config(server.base_url)
        res = self.run_cli("ask", "hello")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "Hello\n")
        self.assertRegex(
            res.stderr,
            r"\[sakura ask\] ttft=\d+ms total=\d+ms streamed=yes tokens=2",
        )
        self.assertTrue(server.requests[0]["stream"])

        res = self.run_cli("ask", "hello", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stderr, "")
        payload = json.loads(res.stdout)
        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["answer"], "Hello")
        self.assertTrue(payload["streamed"])
        self.assertIsNotNone(payload["ttft_ms"])
        self.assertIsNotNone(payload["elapsed_ms"])
        self.assertEqual(payload["usage"]["completion_tokens"], 2)

        res = self.run_cli("ask", "hello", "--no-stream")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "Hello\n")
        self.assertIn("streamed=no", res.stderr)
        self.assertIn("ttft=n/a", res.stderr)
        self.assertFalse(server.requests[-1]["stream"])
        res = self.run_cli("ask", "hello", "--no-stream", "--json")
        no_stream = json.loads(res.stdout)
        self.assertEqual(no_stream["status"], "succeeded")
        self.assertFalse(no_stream["streamed"])
        self.assertIsNone(no_stream["ttft_ms"])

    def test_cli_ask_is_ephemeral_by_default_and_save_opts_in(self):
        server = self.start_server(lambda body, n: json_text("ok"))
        self.write_config(server.base_url)
        res = self.run_cli("ask", "hello", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        listed = self.run_cli("conversations", "list", "--json")
        self.assertEqual(json.loads(listed.stdout), [])
        res = self.run_cli("ask", "hello", "--save", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        listed = self.run_cli("conversations", "list", "--json")
        self.assertEqual(len(json.loads(listed.stdout)), 1)
        self.assertEqual(json.loads(listed.stdout)[0]["messages"], 2)
        res = self.run_cli("ask", "hello", "--no-save", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(json.loads(self.run_cli("conversations", "list", "--json").stdout)), 1)

    def test_cli_timeout_returns_124_json_and_sigint_returns_130(self):
        server = self.start_server(lambda body, n: slow_events())
        self.write_config(server.base_url)
        res = self.run_cli("ask", "slow", "--timeout", "0.25", "--json")
        self.assertEqual(res.returncode, 124, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["status"], "timed_out")
        self.assertIn("ask deadline exceeded", payload["error"])
        self.assertTrue(payload["streamed"])
        self.assertIsNotNone(payload["ttft_ms"])

        proc = subprocess.Popen(
            [sys.executable, "-m", "sakura", "ask", "slow"],
            env=self.env,
            cwd=str(self.tmp),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        first = b""
        try:
            ready, _, _ = select.select([proc.stdout], [], [], 5)
            if ready:
                first = os.read(proc.stdout.fileno(), 1)
            started = time.monotonic()
            proc.send_signal(signal.SIGINT)
            out_rest, err = proc.communicate(timeout=5)
            elapsed = time.monotonic() - started
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
        stdout = (first + out_rest).decode("utf-8", "replace")
        stderr = err.decode("utf-8", "replace")
        self.assertTrue(first, "no streamed byte arrived before SIGINT")
        self.assertEqual(proc.returncode, 130, stderr)
        self.assertIn("x", stdout)
        self.assertIn("status: cancelled", stdout)
        self.assertIn("error: cancelled", stdout)
        self.assertIn("streamed=yes", stderr)
        self.assertLess(elapsed, 2.0)

    def test_cli_json_ctrl_c_emits_single_json_payload(self):
        server = self.start_server(lambda body, n: slow_events())
        self.write_config(server.base_url)
        proc = subprocess.Popen(
            [sys.executable, "-m", "sakura", "ask", "slow", "--json"],
            env=self.env,
            cwd=str(self.tmp),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            self.assertTrue(server.first_chunk.wait(timeout=5))
            time.sleep(0.05)
            started = time.monotonic()
            proc.send_signal(signal.SIGINT)
            out, err = proc.communicate(timeout=5)
            elapsed = time.monotonic() - started
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
        self.assertEqual(proc.returncode, 130, err.decode("utf-8", "replace"))
        self.assertEqual(err, b"")
        payload = json.loads(out.decode("utf-8"))
        self.assertEqual(payload["status"], "cancelled")
        self.assertTrue(payload["streamed"])
        self.assertIsNotNone(payload["ttft_ms"])
        self.assertTrue(payload["answer"].startswith("x"))
        self.assertLess(elapsed, 2.0)

    def test_gateway_streams_and_recovers_after_ctrl_c(self):
        server = self.start_server(
            lambda body, n: text_events(["Hel", "lo"], delay=0.02)
        )
        app = self.open_app(stream_config(server.base_url))
        output = []
        statuses = iter(["ask hello", "quit"])
        gw = Gateway(
            app,
            input_fn=lambda prompt="": next(statuses),
            output_fn=output.append,
            interactive=False,
        )
        self.assertEqual(gw.run(), 0)
        combined = "".join(output)
        self.assertIn("Hello", combined)
        self.assertIn("[sakura ask] ttft=", combined)
        self.assertIn("streamed=yes", combined)
        self.assertIn("Hel", output)
        self.assertIn("lo", output)

        # A fresh slow server for deterministic Ctrl-C during streaming.
        case2 = self.tmp / "gateway-cancel"
        case2.mkdir()
        slow_server = self.start_server(lambda body, n: slow_events())
        app2 = make_app(case2, config=stream_config(slow_server.base_url))
        self.addCleanup(app2.close)
        output2 = []
        lines = iter(["ask slow", "quit"])
        gw2 = Gateway(
            app2,
            input_fn=lambda prompt="": next(lines),
            output_fn=output2.append,
            interactive=False,
        )

        def interrupt():
            slow_server.first_chunk.wait(timeout=5)
            time.sleep(0.05)
            os.kill(os.getpid(), signal.SIGINT)

        sender = threading.Thread(target=interrupt, daemon=True)
        sender.start()
        gw2.run()
        sender.join(timeout=2)
        combined2 = "".join(output2)
        self.assertIn("status: cancelled", combined2)
        self.assertIn("error: cancelled", combined2)
        self.assertIn("[sakura ask] ttft=", combined2)
        self.assertIn("streamed=yes", combined2)
        self.assertIn("x", combined2)


if __name__ == "__main__":
    unittest.main()
