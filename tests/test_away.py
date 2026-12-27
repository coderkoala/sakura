"""Shutdown, sleep and do not disturb, with a made-up computer: nothing here reaches the real one."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import away
from sakura.gateway_render import undoable
from sakura.instant import find_match
from support import make_app


class Computer:
    def __init__(self):
        self.plan, self.quiet, self.sleeps, self.asked, self.deaf = '(st) "" 0', False, 3, [], False

    def __call__(self, argv, **_more):
        self.asked.append(argv)
        out = ""
        if argv[0] == "shutdown" and not self.deaf:
            self.plan = '(st) "" 0' if "-c" in argv else f'(st) "{argv[1].strip("-")}" 1798123456000000'
        elif argv[0] == "systemctl" and not self.deaf:
            self.sleeps += 1
        elif argv[0] == "kwriteconfig6" and not self.deaf:
            self.quiet = "--delete" not in argv
        elif argv[0] == "busctl":
            out = self.plan if "ScheduledShutdown" in argv else f"b {str(self.quiet).lower()}"
        return SimpleNamespace(returncode=0, stdout=out, stderr="")


class AwayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        self.computer = Computer()
        for patch in (mock.patch.object(away, "run_process", self.computer), mock.patch.object(away.shutil, "which", lambda name, path=None: name), mock.patch.object(away, "_slept", lambda: self.computer.sleeps),
                      mock.patch.object(away.time, "sleep"), mock.patch.dict("os.environ", {"XDG_CURRENT_DESKTOP": "KDE"})):
            patch.start()
            self.addCleanup(patch.stop)

    def do(self, name, **args):
        return self.app.executor.execute(name, args, actor="user", source="deterministic", ctx=self.app.executor.context())

    def test_shutdown_is_planned_and_called_off(self):
        self.assertEqual(self.do("power.off", how="restart").status, "succeeded")
        self.assertEqual(self.computer.asked[0], ["shutdown", "--reboot", "--no-wall", "+1"])
        self.assertEqual(self.do("power.stay").status, "succeeded")
        self.assertIn("no shutdown is planned", self.do("power.stay").error)
        self.computer.deaf = True
        self.assertEqual(self.do("power.off").status, "verification_failed")

    def test_a_shutdown_is_not_decided_by_a_spoken_yes(self):
        for name, by_voice in (("power.off", False), ("power.sleep", True)):
            waiting = self.app.executor.execute(name, {}, actor="model", source="model")
            self.assertEqual((waiting.status, undoable(self.app, waiting.approval_id)), ("approval_required", by_voice))

    def test_sleep(self):
        self.assertEqual(self.do("power.sleep").status, "succeeded")
        self.computer.deaf = True
        ticks = iter(range(0, 1000, 5))
        with mock.patch.object(away.time, "monotonic", lambda: next(ticks)):
            self.assertFalse(away._slept_checked(None, {}, {"before": self.computer.sleeps}).passed)

    def test_do_not_disturb(self):
        result = self.do("focus.quiet", minutes=30)
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertAlmostEqual(datetime.fromisoformat(result.output["until"]).timestamp(), (datetime.now(timezone.utc) + timedelta(minutes=30)).timestamp(), delta=5)
        self.assertTrue(self.computer.quiet)
        self.assertEqual(self.do("focus.loud").status, "succeeded")
        self.assertFalse(self.computer.quiet)
        self.computer.deaf = True
        self.assertEqual(self.do("focus.quiet").status, "verification_failed")

    def test_words(self):
        tools = away.away_capabilities()
        self.assertEqual(find_match("turn on do not disturb for 45 minutes", tools, require_ready=False).args["minutes"], 45)
        self.assertEqual(find_match("restart the computer", tools, require_ready=False).args["how"], "restart")


if __name__ == "__main__":
    unittest.main()
