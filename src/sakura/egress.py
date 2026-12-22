"""Zero-egress tooling shared by `sakura eval` and the test suite.

Two independent detectors:
- a Python audit hook that blocks and records non-loopback sockets and name lookups in one interpreter;
- strace inside a bubblewrap network namespace, which also sees child processes and C code.

DNS counts as egress even when the resolver is on loopback or a Unix socket, because it forwards the name.
"""

import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator

SRC_DIR = Path(__file__).resolve().parents[1]
FAKE_MODEL = "model-a"

INET = re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("([^"]+)"\)')
INET6 = re.compile(r'sin6_port=htons\((\d+)\).*?inet_pton\(AF_INET6, "([^"]+)"')
UNIX = re.compile(r'sun_path="([^"]+)"')
RESOLVER_SOCKETS = ("/systemd/resolve/", "/nscd/", "/avahi-daemon/")


# ---------------------------------------------------------------------------
# fake loopback model server


class FakeModel:
    """Scripted OpenAI-compatible server on loopback. The last reply repeats.

    Replies: {"content": str}, {"tool": (name, args)}, {"status": int}, {"raw": bytes}, {"hang": seconds},
    {"redirect": url}.
    """

    def __init__(self, replies: list[dict[str, Any]] | None = None, port: int = 0):
        self.replies = list(replies or [{"content": "local answer"}])
        self.requests: list[dict[str, Any]] = []
        self.paths: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def _send(self, raw: bytes, status: int = 200, extra: dict[str, str] | None = None) -> None:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for name, value in (extra or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                outer.paths.append(self.path)
                self._send(json.dumps({"data": [{"id": FAKE_MODEL}]}).encode())

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                outer.paths.append(self.path)
                outer.requests.append(body)
                reply = outer.replies[min(len(outer.requests), len(outer.replies)) - 1]
                try:
                    if "hang" in reply:
                        time.sleep(reply["hang"])
                    if "status" in reply:
                        self._send(b'{"error":"scripted failure"}', reply["status"])
                    elif "redirect" in reply:
                        self._send(b"", 302, {"Location": reply["redirect"]})
                    elif "raw" in reply:
                        self._send(reply["raw"])
                    else:
                        self._send(json.dumps(outer._completion(reply)).encode())
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    @staticmethod
    def _completion(reply: dict[str, Any]) -> dict[str, Any]:
        message: dict[str, Any] = {"role": "assistant", "content": reply.get("content", "")}
        if "tool" in reply:
            name, args = reply["tool"]
            message["tool_calls"] = [
                {"id": "call_1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            ]
        return {
            "choices": [{"message": message, "finish_reason": "tool_calls" if "tool" in reply else "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }

    def __enter__(self) -> "FakeModel":
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


# ---------------------------------------------------------------------------
# socket guard (one Python interpreter)


class EgressBlocked(OSError):
    pass


_guard: dict[str, Any] = {"installed": False, "active": False, "violations": [], "log": None}


def _host_is_local(host: Any) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host in (None, "", "localhost"):
        return True
    try:
        address = ipaddress.ip_address(str(host).split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    return (mapped or address).is_loopback or address.is_unspecified


def _violation(event: str, args: tuple[Any, ...]) -> str | None:
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1] if len(args) > 1 else None
        if isinstance(address, tuple) and len(address) >= 2:
            if not _host_is_local(address[0]) or address[1] == 53:
                return f"{event} {address[0]}:{address[1]}"
        elif isinstance(address, (str, bytes)):
            path = os.fsdecode(address)
            if any(mark in path for mark in RESOLVER_SOCKETS):
                return f"{event} {path}"
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        if not _host_is_local(args[0]):
            return f"{event} {args[0]!r}"
    return None


def _hook(event: str, args: tuple[Any, ...]) -> None:
    if not _guard["active"] or not event.startswith("socket."):
        return
    found = _violation(event, args)
    if found is None:
        return
    _guard["violations"].append(found)
    if _guard["log"]:
        with open(_guard["log"], "a", encoding="utf-8") as handle:
            handle.write(found + "\n")
    raise EgressBlocked(f"blocked by Sakura egress guard: {found}")


@contextmanager
def socket_guard(log: str | None = None) -> Iterator[list[str]]:
    """Block and record egress from this interpreter. Yields the list of violations."""
    if not _guard["installed"]:
        sys.addaudithook(_hook)  # cannot be removed, so it is switched by `active`
        _guard["installed"] = True
    previous = dict(_guard)
    violations: list[str] = []
    _guard.update(active=True, violations=violations, log=log)
    try:
        yield violations
    finally:
        _guard.update(active=previous["active"], violations=previous["violations"], log=previous["log"])


def _guarded_cli() -> None:
    """Entry point for a guarded child: argv is LOG followed by normal `sakura` arguments."""
    from .cli import main

    log, *argv = sys.argv[1:]
    with socket_guard(log):
        raise SystemExit(main(argv))


GUARDED_CLI = [sys.executable, "-c", "from sakura.egress import _guarded_cli; _guarded_cli()"]


# ---------------------------------------------------------------------------
# strace + bubblewrap (whole process tree)


def trace_egress(trace: str) -> list[str]:
    """Trace lines that reach past this machine, or ask a resolver to."""
    bad = []
    for line in trace.splitlines():
        for port, addr in INET.findall(line) + INET6.findall(line):
            if not _host_is_local(addr) or port == "53":
                bad.append(line)
        # glibc also probes nscd for user names. A failed probe reaches nobody, and a host name lookup would go on
        # to the resolver, which is caught above or below.
        if "/nscd/" in line and "ENOENT" in line:
            continue
        if any(mark in path for path in UNIX.findall(line) for mark in RESOLVER_SOCKETS):
            bad.append(line)
    return bad


def sandbox_problem() -> str | None:
    """Why the strace sandbox cannot run here, or None."""
    for tool in ("bwrap", "strace"):
        if not shutil.which(tool):
            return f"{tool} is not installed"
    try:
        probe = subprocess.run(
            ["bwrap", "--dev-bind", "/", "/", "--unshare-net", "strace", "-f", "-o", "/dev/null", "true"],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"sandbox probe failed: {exc}"
    return None if probe.returncode == 0 else f"no unprivileged namespace or ptrace: {probe.stderr.strip()[:200]}"


def _sandbox_driver() -> None:
    """Runs inside the namespace: serve the fake model, run each command, print a JSON report."""
    port, commands = int(sys.argv[1]), json.loads(sys.argv[2])
    runs = []
    with FakeModel(port=port) as model:
        for argv in commands:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            runs.append({"argv": argv, "rc": proc.returncode, "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]})
    print(json.dumps({"runs": runs, "seen": model.paths}))


def run_sandboxed(
    commands: list[list[str]], *, port: int, env: dict[str, str], timeout_s: float = 120.0
) -> tuple[dict[str, Any], str]:
    """Run commands under strace in a loopback-only namespace. Returns (report, trace)."""
    with tempfile.TemporaryDirectory(prefix="sakura-trace-") as tmp:
        log = Path(tmp) / "trace.log"
        proc = subprocess.run(
            ["bwrap", "--dev-bind", "/", "/", "--unshare-net", "--die-with-parent",
             "strace", "-f", "-qq", "-s", "256", "-e", "trace=connect,sendto,sendmsg,sendmmsg", "-o", str(log),
             sys.executable, "-c", "from sakura.egress import _sandbox_driver; _sandbox_driver()",
             str(port), json.dumps(commands)],
            capture_output=True, text=True, timeout=timeout_s, env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"egress sandbox failed (exit {proc.returncode}): {proc.stderr.strip()[-600:]}")
        return json.loads(proc.stdout), log.read_text(encoding="utf-8", errors="replace")
