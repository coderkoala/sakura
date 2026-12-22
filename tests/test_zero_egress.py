"""R3: the strace detector itself, and the loopback-only HTTP opener. `sakura eval` runs the CLI under both guards."""

import os
import sys
import unittest
import urllib.error
import urllib.request
from unittest import mock

from sakura.egress import SRC_DIR, FakeModel, run_sandboxed, sandbox_problem, trace_egress
from sakura.net import open_url


class DetectorTests(unittest.TestCase):
    def test_trace_detector_sees_real_attempts_and_allows_loopback(self):
        problem = sandbox_problem()
        if problem:
            self.skipTest(problem)
        env = {**os.environ, "PYTHONPATH": str(SRC_DIR)}
        attempts = {
            "tcp4": "import socket; s = socket.socket(); s.settimeout(1); s.connect(('192.0.2.1', 443))",
            "tcp6": "import socket; s = socket.socket(socket.AF_INET6); s.settimeout(1); s.connect(('2001:db8::1', 443))",
            "udp dns": "import socket; s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.sendto(b'x', ('127.0.0.53', 53))",
            "resolver": "import socket; socket.getaddrinfo('sakura-egress-check.invalid', 443)",
        }
        for name, code in attempts.items():
            with self.subTest(name):
                _, trace = run_sandboxed([[sys.executable, "-c", code]], port=18081, env=env)
                self.assertTrue(trace_egress(trace), trace)
        code = "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18081/v1/models').read()"
        report, trace = run_sandboxed([[sys.executable, "-c", code]], port=18081, env=env)
        self.assertEqual((report["runs"][0]["rc"], report["seen"]), (0, ["/v1/models"]))
        self.assertEqual(trace_egress(trace), [])


class LoopbackOpenerTests(unittest.TestCase):
    def test_proxy_is_ignored_and_redirect_refused(self):
        with FakeModel() as proxy, FakeModel([{"redirect": proxy.url}]) as model:
            with mock.patch.dict(os.environ, {"http_proxy": proxy.url, "no_proxy": ""}):
                with open_url(urllib.request.Request(model.url + "/models"), timeout=5) as response:
                    self.assertEqual(response.status, 200)
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    open_url(urllib.request.Request(model.url + "/chat", data=b"{}", method="POST"), timeout=5)
                self.assertEqual(caught.exception.code, 302)
                caught.exception.close()
            self.assertEqual(proxy.paths, [])
            self.assertEqual(model.paths, ["/v1/models", "/v1/chat"])


if __name__ == "__main__":
    unittest.main()
