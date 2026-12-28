"""Shutdown, sleep and do not disturb, with a made-up computer: nothing here reaches the real one."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import away
from sakura.gateway_render import undoable
from sakura.instant import find_match
from sakura.jobs import JobApprovalRequired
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

    def test_a_shutdown_in_an_hour(self):
        self.assertEqual(self.do("power.off", minutes=60).status, "succeeded")
        self.assertEqual(self.computer.asked[0], ["shutdown", "--poweroff", "--no-wall", "+60"])

    def test_something_harmless_is_done_later(self):
        jobs, approvals, ran = self.app.jobs, self.app.approvals, []
        asked = self.app.executor.execute("time.later", {"what": "lock", "when": "+5m"}, actor="model", source="model", ctx=self.app.executor.context())
        self.assertEqual(asked.status, "approval_required", asked.error)
        self.assertRegex(approvals.get(asked.approval_id)["preview"]["effect"], r"^lock the screen (?:at|on) .*\d\d:\d\d$")
        self.assertTrue(undoable(self.app, asked.approval_id), "a spoken yes is enough")
        self.assertEqual(away.planned_acts(self.app.executor.context()), [], "nothing is planned without the yes")
        done = self.do("time.later", what="lock", when="+5m")
        self.assertEqual(done.status, "succeeded", done.error)
        job = jobs.get(done.output["id"])
        self.assertEqual((job["payload"]["capability_id"], job["payload"]["args"]), ("screen.lock", {}))
        self.assertIn("lock the screen", str(self.do("reminder.list").output["items"]))

        def execute(name, args, **more):
            ran.append((name, more["job_id"]))
            return SimpleNamespace(status="succeeded", exit_code=0, output={}, error=None, verification=None)

        soon = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat(timespec="seconds")
        self.app.db.conn.execute("UPDATE jobs SET due_at=? WHERE id=?", (soon, job["id"]))
        self.app.db.conn.commit()
        with mock.patch.object(self.app.executor, "execute", execute):
            jobs.run_pending()
        self.assertEqual(ran, [("screen.lock", job["id"])])
        self.assertIsNone(jobs._notification_text(job["id"], "succeeded", None))

        late = self.do("time.later", what="lock", when="+5m").output["id"]
        payload = {**jobs.get(late)["payload"], "not_after": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")}
        self.app.db.conn.execute("UPDATE jobs SET due_at=?, payload_json=? WHERE id=?", (soon, json.dumps(payload), late))
        self.app.db.conn.commit()
        with mock.patch.object(self.app.executor, "execute", execute):
            jobs.run_pending()
        self.assertEqual((len(ran), jobs.get(late)["state"]), (1, "failed"), "too late: left out")

        off = jobs.get(self.do("time.later", what="lock", when="+5m").output["id"])
        self.assertEqual(self.do("time.not_later").status, "succeeded")
        self.assertEqual(jobs.get(off["id"])["state"], "cancelled")
        self.assertIn("nothing like that is planned", self.do("time.not_later").error)

    def test_a_rule_that_asks_is_kept(self):
        """Where the owner wants to be asked before the action itself, only a yes to `time.later` counts for it."""
        submit, args = self.app.jobs.submit_capability, {"what": "lock", "when": "+5m"}

        def asks(tool, given, *, approval_id=None, **more):
            if approval_id is None:
                raise JobApprovalRequired(wanted["id"], wanted["args_digest"])
            return submit(tool, given, approval_id=approval_id, **more)

        def request():
            return self.app.approvals.create_request(capability_id="screen.lock", args={}, digest="d", actor="user", source="job", preview={}, ttl_seconds=999_999)

        with mock.patch.object(self.app.jobs, "submit_capability", asks):
            wanted = request()
            self.assertIn("ask for a yes", self.do("time.later", **args).error)
            self.assertEqual(self.app.approvals.get(wanted["id"])["status"], "expired")
            wanted = request()
            asked = self.app.executor.execute("time.later", args, actor="model", source="model", ctx=self.app.executor.context())
            self.app.approvals.approve(asked.approval_id, asked.args_digest)
            done = self.app.executor.execute("time.later", args, actor="model", source="model", approval_id=asked.approval_id, ctx=self.app.executor.context())
            self.assertEqual((done.status, self.app.approvals.get(wanted["id"])["status"]), ("succeeded", "approved"), done.error)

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
