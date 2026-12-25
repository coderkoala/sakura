"""Reading the screen: off by default, exact approval every capture, scope chosen, OCR only, image never kept."""

import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, write_executable

from sakura import screen as screen_module
from sakura import screen_cli
from sakura.cli import build_parser
from sakura.config import config_from_dict, load_config
from sakura.jobs import JobError
from sakura.plans import parse_step
from sakura.tasks import TaskError

SPECTACLE = """#!/usr/bin/env python3
import json, os, pathlib, sys, time
pathlib.Path(os.environ["FAKE_SPECTACLE_LOG"]).write_text(json.dumps(sys.argv))
if os.environ.get("FAKE_SPECTACLE_SLEEP"):
    time.sleep(float(os.environ["FAKE_SPECTACLE_SLEEP"]))
args = sys.argv[1:]
if int(os.environ.get("FAKE_SPECTACLE_EXIT", "0")):
    print("could not grab the screen", file=sys.stderr)
    sys.exit(int(os.environ["FAKE_SPECTACLE_EXIT"]))
out = pathlib.Path(args[args.index("--output") + 1])
out.write_text(os.environ.get("FAKE_OCR_TEXT", "Screen line one\\nSecond line token=abc123\\n"))
"""
TESSERACT = """#!/usr/bin/env python3
import json, os, pathlib, sys
pathlib.Path(os.environ["FAKE_TESSERACT_LOG"]).write_text(json.dumps(sys.argv))
if int(os.environ.get("FAKE_TESSERACT_EXIT", "0")):
    print("ocr broke", file=sys.stderr)
    sys.exit(int(os.environ["FAKE_TESSERACT_EXIT"]))
text = pathlib.Path(sys.argv[1]).read_text()
print(text)
if os.environ.get("FAKE_OCR_EXTRA"):
    print(os.environ["FAKE_OCR_EXTRA"])
"""


class ScreenCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        write_executable(self.bin / "spectacle", SPECTACLE)
        write_executable(self.bin / "tesseract", TESSERACT)
        self.spectacle_log = self.tmp / "spectacle.log"
        self.tesseract_log = self.tmp / "tesseract.log"
        self.env = mock.patch.dict(os.environ, {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "DISPLAY": ":0",
            "WAYLAND_DISPLAY": "wayland-0",
            "FAKE_SPECTACLE_LOG": str(self.spectacle_log),
            "FAKE_TESSERACT_LOG": str(self.tesseract_log),
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)

    def app(self, mode="ask", config=None):
        settings = config or config_from_dict({"screen": {"mode": mode}})
        app = make_app(self.tmp, config=settings)
        self.addCleanup(app.close)
        return app

    def approved_run(self, app, scope="active", actor="user", source="cli"):
        pending = app.executor.execute("screen.read", {"scope": scope}, actor=actor, source=source)
        self.assertEqual(pending.status, "approval_required", pending.error)
        app.approvals.approve(pending.approval_id, pending.args_digest)
        return pending, app.executor.execute(
            "screen.read", {"scope": scope}, actor=actor, source=source, approval_id=pending.approval_id
        )

    def captured_args(self):
        return json.loads(self.spectacle_log.read_text())

    def test_off_by_default_and_switch_is_saved(self):
        app = self.app(mode="off")
        self.assertFalse(app.registry.has("screen.read"))
        self.assertFalse(app.screen.usable())
        self.assertIn("off", "\n".join(screen_cli.in_gateway(app, [])))
        lines = screen_cli.switch(app, "ask")
        self.assertIn("screen: ask", "\n".join(lines))
        self.assertEqual(load_config(app.config_file).screen_mode, "ask")
        self.assertTrue(app.registry.has("screen.read"))
        self.assertIn("KDE Spectacle", "\n".join(screen_cli.in_gateway(app, ["status"])))
        args = build_parser().parse_args(["screen", "off"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(args.func(app, args), 0)
        self.assertIn("screen: off", out.getvalue())
        self.assertFalse(app.registry.has("screen.read"))

    def test_without_a_display_or_tools_it_is_unavailable(self):
        for change, words in (({"DISPLAY": "", "WAYLAND_DISPLAY": ""}, "no display"), ({"PATH": str(self.tmp / "empty")}, "Spectacle")):
            with self.subTest(change=change):
                folder = tempfile.TemporaryDirectory()
                self.addCleanup(folder.cleanup)
                with mock.patch.dict(os.environ, change, clear=False):
                    app = make_app(Path(folder.name), config=config_from_dict({"screen": {"mode": "ask"}}))
                    self.addCleanup(app.close)
                    self.assertIn(words, app.screen.missing())
                    self.assertFalse(app.registry.has("screen.read"))
                    self.assertIn(words, "\n".join(screen_cli.status_lines(screen_cli.status(app))))

    def test_preview_approval_scope_ocr_redaction_and_no_image_kept(self):
        app = self.app()
        cap = app.registry.get("screen.read")
        self.assertTrue(cap.always_approval and cap.alone and cap.model_local_only)
        self.assertIn("cap_screen__read", {tool["function"]["name"] for tool in app.registry.model_tools(locality="local")})
        self.assertIsNone(app.registry.capability_for_tool_name("cap_screen__read", locality="cloud"))
        preview = app.executor.execute("screen.read", {"scope": "active"}, dry_run=True)
        self.assertEqual(preview.status, "preview", preview.error)
        self.assertEqual(preview.preview["scope"], "active")
        self.assertFalse(preview.preview["mutates"])
        self.assertIn("active window", preview.preview["effect"])
        self.assertIn("no image", preview.preview["effect"])
        self.assertEqual(preview.preview["backend"], "KDE Spectacle + tesseract")
        self.assertFalse(self.spectacle_log.exists(), "preview must not capture")
        pending = app.executor.execute("screen.read", {"scope": "active"}, actor="user", source="cli")
        self.assertEqual(pending.status, "approval_required")
        self.assertFalse(self.spectacle_log.exists())
        app.approvals.approve(pending.approval_id, pending.args_digest)
        done = app.executor.execute("screen.read", {"scope": "active"}, actor="user", source="cli", approval_id=pending.approval_id)
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        self.assertIn("no image was kept", done.verification["message"])
        self.assertEqual(done.output["scope"], "active")
        self.assertFalse(done.output["kept"])
        self.assertIn("Screen line one", done.output["text"])
        self.assertIn("token=<redacted-secret>", done.output["text"])
        self.assertNotIn("abc123", done.output["text"])
        self.assertNotIn("image", done.output)
        argv = self.captured_args()
        self.assertIn("--activewindow", argv)
        self.assertIn("--background", argv)
        self.assertIn("--nonotify", argv)
        image = Path(argv[argv.index("--output") + 1])
        self.assertTrue(image.name.endswith(".png"))
        self.assertFalse(image.exists())
        self.assertFalse(image.parent.exists(), "private temporary folder is removed")
        ocr = json.loads(self.tesseract_log.read_text())
        self.assertEqual(ocr[1], str(image))
        self.assertEqual(ocr[2], "stdout")

        _, full = self.approved_run(app, scope="full")
        self.assertEqual(full.status, "succeeded", full.error)
        self.assertIn("--fullscreen", self.captured_args())
        self.assertEqual(full.output["reads"], "whole screen")

    def test_ocr_text_is_cleaned_and_bounded(self):
        with mock.patch.dict(os.environ, {
            "FAKE_OCR_TEXT": "hello\n",
            "FAKE_OCR_EXTRA": "hidden\u200b\x1b[2J and " + "x" * 15000,
        }):
            app = self.app()
            _, done = self.approved_run(app)
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertIn("hello", done.output["text"])
        self.assertNotIn("\u200b", done.output["text"])
        self.assertNotIn("\x1b", done.output["text"])
        self.assertTrue(done.output["truncated"])
        self.assertLessEqual(len(done.output["text"]), screen_module.MOST_SCREEN_TEXT + 40)

    def test_capture_ocr_failure_and_timeout(self):
        app = self.app()
        with mock.patch.dict(os.environ, {"FAKE_SPECTACLE_EXIT": "4"}):
            failed = app.executor.execute("screen.read", {"scope": "full"}, interactive_approver=lambda p: True)
        self.assertEqual(failed.status, "failed")
        self.assertIn("exit 4", failed.error)
        self.assertIn("could not grab the screen", failed.error)
        with mock.patch.dict(os.environ, {"FAKE_TESSERACT_EXIT": "5"}):
            failed = app.executor.execute("screen.read", {"scope": "full"}, interactive_approver=lambda p: True)
        self.assertEqual(failed.status, "failed")
        self.assertIn("tesseract could not read", failed.error)
        with mock.patch.object(screen_module, "CAPTURE_TIMEOUT_S", 0.2), mock.patch.dict(os.environ, {"FAKE_SPECTACLE_SLEEP": "2"}):
            started = time.monotonic()
            timed = app.executor.execute("screen.read", {"scope": "full"}, interactive_approver=lambda p: True)
        self.assertEqual(timed.status, "failed")
        self.assertIn("did not finish", timed.error)
        self.assertLess(time.monotonic() - started, 3)
        self.assertFalse(self.spectacle_log.exists() and not self.tesseract_log.exists())

    def test_it_cannot_be_put_in_a_plan_task_or_job(self):
        app = self.app()
        with self.assertRaises(Exception) as plan_error:
            parse_step("screen.read scope=full", app.registry)
        self.assertIn("not for plans", str(plan_error.exception))
        with self.assertRaises(TaskError) as task_error:
            app.tasks.create_plan({"name": "x", "steps": [{"capability_id": "screen.read", "args": {"scope": "full"}}]})
        self.assertIn("while you look on", str(task_error.exception))
        with self.assertRaises(JobError) as job_error:
            app.jobs.submit_capability("screen.read", {"scope": "full"})
        self.assertIn("while you look on", str(job_error.exception))
        self.assertFalse(self.spectacle_log.exists())


if __name__ == "__main__":
    unittest.main()
