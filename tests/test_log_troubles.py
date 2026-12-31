"""A log says the same thing a hundred times, and the cause stands in the line before."""

import tempfile
import unittest
from pathlib import Path

from sakura.checkups import _log_answer, _log_file_result
from sakura.said import log_meant


class LogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.here = Path(folder.name)
        self.log = self.here / "photos.log"
        self.log.write_text("\n".join(["10:00:01 GET /1 200", "11:59:58 backup started with 90 connections", *(f"12:{at:02}:05 error: too many clients" for at in range(30)), "12:30:01 GET /2 200", "12:31:00 warning: slow answer"]))

    def test_once_and_with_what_stood_before(self):
        found = _log_file_result(self.log)
        self.assertEqual((found["errors"], found["warnings"], len(found["samples"])), (30, 1, 2))
        self.assertEqual((found["samples"][0]["times"], found["samples"][0]["last_line"]), (30, 32))
        self.assertIn("90 connections", found["before_first_error"][-1])
        self.assertEqual(found["after_last_error"][0], "12:30:01 GET /2 200")
        said = "\n".join(_log_answer(None, {}, found))
        self.assertIn("(30 times, the last in line 32)", said)
        self.assertIn("90 connections", said)
        self.assertNotIn("more.", said)

    def test_a_quiet_log(self):
        self.log.write_text("10:00 all is well\n")
        self.assertNotIn("before_first_error", _log_file_result(self.log))

    def test_a_log_that_is_named(self):
        self.assertIn(str(self.log), log_meant("Check photos.log, why did the photos stop at noon?", self.here))
        for text in ("Delete photos.log", "Check other.log", "Check the photos"):
            self.assertEqual(log_meant(text, self.here), "", text)


if __name__ == "__main__":
    unittest.main()
