"""The one place that starts programs: what it keeps of their output, and how it stops them."""

import sys
import threading
import time
import tracemalloc
import unittest

from sakura.privacy import redact_secrets
from sakura.proc import CancelToken, run_process


def python(code, **options):
    return run_process([sys.executable, "-c", code], **options)


class ProcessTests(unittest.TestCase):
    def test_output_errors_and_exit_code(self):
        result = python("import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)")
        self.assertEqual((result.stdout, result.stderr, result.returncode), ("out\n", "err\n", 3))
        self.assertEqual((result.timed_out, result.cancelled, result.error), (False, False, None))

    def test_only_the_ends_of_a_long_output_are_kept(self):
        for head, tail, expected in (
            (10, 0, "0123456789"), (9, 0, "012345678\n...[truncated]"), (4, 6, "0123456789"),
            (4, 5, "0123\n...[truncated]\n56789"), (0, 3, "\n...[truncated]\n789"),
        ):
            with self.subTest(head=head, tail=tail):
                result = run_process(["printf", "0123456789"], max_output_chars=head, tail_chars=tail)
                self.assertEqual(result.stdout, expected)

    def test_any_amount_of_output_is_safe(self):
        tracemalloc.start()
        try:
            result = run_process(["sh", "-c", "head -c 80000000 /dev/zero | tr '\\0' x; echo; echo the end"], tail_chars=100)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertTrue(result.stdout.endswith("x\nthe end\n"))
        self.assertLess(peak, 5_000_000)

    def test_text_that_arrives_in_pieces(self):
        code = (
            "import os, time\n"
            "for piece in 'a\\u0928\\r\\nb'.encode()[:3], 'a\\u0928\\r\\nb'.encode()[3:5], 'a\\u0928\\r\\nb'.encode()[5:], b'\\xff':\n"
            "    os.write(1, piece); time.sleep(0.03)"
        )
        self.assertEqual(python(code).stdout, "a\u0928\nb\ufffd")

    def test_stopping_keeps_what_was_written(self):
        code = "import time; print('begun', flush=True); time.sleep(30)"
        result = python(code, timeout_s=0.6)
        self.assertEqual((result.stdout, result.timed_out, result.cancelled), ("begun\n", True, False))
        token = CancelToken()
        threading.Timer(0.6, token.cancel).start()
        result = python(code, cancel_token=token)
        self.assertEqual((result.stdout, result.timed_out, result.cancelled), ("begun\n", False, True))
        self.assertLess(result.duration_ms, 3000)

    def test_a_program_that_will_not_stop_and_one_that_leaves_a_child(self):
        stubborn = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('x', flush=True); time.sleep(30)"
        result = python(stubborn, timeout_s=0.5)
        self.assertTrue(result.timed_out)
        self.assertLess(result.duration_ms, 4000)
        # The child is in a session of its own, so it survives and holds the pipe open.
        started = time.monotonic()
        result = run_process(["sh", "-c", "setsid sleep 4 & echo done"], timeout_s=0.5)
        self.assertEqual((result.stdout, result.timed_out), ("done\n", True))
        self.assertLess(time.monotonic() - started, 3)

    def test_a_program_that_cannot_start(self):
        self.assertEqual(run_process(["no-such-program"]).error, "executable not found: no-such-program")
        self.assertEqual(run_process(["/etc/hostname"]).returncode, 126)


class SecretTests(unittest.TestCase):
    def test_what_is_hidden(self):
        for text, hidden in {
            "DB_PASSWORD=hunter2 ok": "DB_PASSWORD=<redacted-secret> ok",
            'api-key: "a b c", next': "api-key=<redacted-secret>, next",
            "Authorization: Bearer abc.def": "Authorization=<redacted-secret> <redacted-token>",
            "my-app-secret = x; y": "my-app-secret=<redacted-secret>; y",
            "tokens=5 mytoken=5": "tokens=5 mytoken=5",
        }.items():
            self.assertEqual(redact_secrets(text)[0], hidden)

    def test_awkward_text_takes_no_time(self):
        for text in ("a-" * 65536, "abc_" * 32768, "token" * 26000, "Bearer " * 18000):
            started = time.monotonic()
            redact_secrets(text)
            self.assertLess(time.monotonic() - started, 1)


if __name__ == "__main__":
    unittest.main()
