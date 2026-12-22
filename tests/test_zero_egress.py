"""R3: local operations never talk to the network.

The real CLI runs under strace inside a bubblewrap network namespace that has only a loopback interface, next to a fake
loopback model server. Every connect/send the process tree makes is checked. DNS counts as egress even though the
resolver itself is on loopback or a Unix socket, because it forwards the name.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PORT = 18080  # inside its own network namespace, so it cannot clash with a real server

INET = re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("([^"]+)"\)')
INET6 = re.compile(r'sin6_port=htons\((\d+)\).*?inet_pton\(AF_INET6, "([^"]+)"')
UNIX = re.compile(r'sun_path="([^"]+)"')
RESOLVER_SOCKETS = ("/systemd/resolve/", "/nscd/", "/avahi-daemon/")

# Runs inside the namespace: start the fake server, run each command, report exit codes and what the server saw.
DRIVER = textwrap.dedent(
    """
    import json, subprocess, sys, threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    seen = []
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def _send(self, doc):
            raw = json.dumps(doc).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_GET(self):
            seen.append(self.path); self._send({"data": [{"id": "model-a"}]})
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0)); seen.append(self.path)
            self._send({"choices": [{"message": {"role": "assistant", "content": "local answer"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
    server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = []
    for argv in json.loads(sys.argv[2]):
        p = subprocess.run(argv, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        out.append({"argv": argv, "rc": p.returncode, "stdout": p.stdout[-2000:], "stderr": p.stderr[-2000:]})
    print(json.dumps({"runs": out, "seen": seen}))
    """
)

CONFIG = f"""
[models.providers.fake]
type = "openai_compatible"
base_url = "http://127.0.0.1:{PORT}/v1"
locality = "local"
timeout_s = 10.0

[models.catalog.test-model]
provider = "fake"
model = "model-a"
context_length = 4096
context_extended = 8192

[models.roles]
""" + "".join(f'{role} = "test-model"\n' for role in ("primary", "coding", "fast", "heavy", "embeddings", "vision", "speech"))


def egress(trace: str) -> list[str]:
    """Trace lines that reach past this machine, or ask a resolver to."""
    bad = []
    for line in trace.splitlines():
        for port, addr in INET.findall(line) + INET6.findall(line):
            loopback = addr.startswith("127.") or addr in ("::1", "0.0.0.0", "::") or addr.startswith("::ffff:127.")
            if not loopback or port == "53":
                bad.append(line)
        # glibc also probes nscd for user names. A failed probe reaches nobody, and a host name lookup would go on
        # to the resolver, which is caught above or below.
        if "/nscd/" in line and "ENOENT" in line:
            continue
        if any(mark in path for path in UNIX.findall(line) for mark in RESOLVER_SOCKETS):
            bad.append(line)
    return bad


def sandbox_problem() -> str | None:
    for tool in ("bwrap", "strace"):
        if not shutil.which(tool):
            return f"{tool} is not installed"
    probe = subprocess.run(
        ["bwrap", "--dev-bind", "/", "/", "--unshare-net", "strace", "-f", "-o", "/dev/null", "true"],
        capture_output=True, text=True, timeout=20,
    )
    return None if probe.returncode == 0 else f"no unprivileged namespace or ptrace: {probe.stderr.strip()[:200]}"


class ZeroEgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        problem = sandbox_problem()
        if problem:
            raise unittest.SkipTest(problem)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sakura-egress-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        (self.tmp / "home").mkdir()
        self.config = self.tmp / "config.toml"
        self.config.write_text(CONFIG, encoding="utf-8")

    def traced(self, commands: list[list[str]]) -> tuple[dict, str]:
        driver, log = self.tmp / "driver.py", self.tmp / "trace.log"
        driver.write_text(DRIVER, encoding="utf-8")
        proc = subprocess.run(
            ["bwrap", "--dev-bind", "/", "/", "--unshare-net", "--die-with-parent",
             "--setenv", "HOME", str(self.tmp / "home"), "--setenv", "SAKURA_HOME", str(self.tmp / "sakura"),
             "--setenv", "PYTHONDONTWRITEBYTECODE", "1", "--unsetenv", "XDG_CONFIG_HOME", "--unsetenv", "XDG_DATA_HOME",
             "strace", "-f", "-qq", "-s", "256", "-e", "trace=connect,sendto,sendmsg,sendmmsg", "-o", str(log),
             sys.executable, str(driver), str(PORT), json.dumps(commands)],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout), log.read_text(encoding="utf-8", errors="replace")

    def test_local_operations_make_no_external_connection(self):
        (self.tmp / "home" / "note.txt").write_text("kathmandu", encoding="utf-8")
        cli = [sys.executable, str(REPO / "bin" / "sakura"), "--config", str(self.config)]
        search = json.dumps({"root": str(self.tmp / "home")})
        commands = [cli + list(args) for args in (
            ("--version",),
            ("capabilities",),
            ("permissions",),
            ("status",),
            ("models",),
            ("dispatch", "--", "?files", "find", "large", "PDFs"),
            ("do", "files.search", "--args", search),
            ("memory", "add", "--scope", "user", "prefers tea"),
            ("memory", "list"),
            ("jobs", "submit", "--reminder", "stretch", "--at", "+10m"),
            ("jobs", "list"),
            ("audit", "verify"),
            ("data", "verify"),
            ("ask", "say something"),
        )]
        result, trace = self.traced(commands)
        failed = [run for run in result["runs"] if run["rc"] != 0]
        self.assertEqual(failed, [])
        self.assertIn("/v1/chat/completions", result["seen"])  # the model path really ran
        self.assertIn(f"htons({PORT})", trace)                 # and strace saw it
        self.assertEqual(egress(trace), [])

    def test_health_makes_no_external_connection(self):
        # Exit status depends on what is installed on the host; only its traffic is checked here.
        cli = [sys.executable, str(REPO / "bin" / "sakura"), "--config", str(self.config), "health"]
        _, trace = self.traced([cli])
        self.assertEqual(egress(trace), [])

    def test_detector_sees_real_attempts(self):
        attempts = [
            "import socket; s = socket.socket(); s.settimeout(1); s.connect(('192.0.2.1', 443))",
            "import socket; s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.sendto(b'x', ('127.0.0.53', 53))",
            "import socket; s = socket.socket(socket.AF_INET6); s.settimeout(1); s.connect(('2001:db8::1', 443))",
            "import socket; socket.getaddrinfo('sakura-egress-check.invalid', 443)",
        ]
        for code in attempts:
            with self.subTest(code=code):
                _, trace = self.traced([[sys.executable, "-c", code]])
                self.assertTrue(egress(trace), trace)


if __name__ == "__main__":
    unittest.main()
