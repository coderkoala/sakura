"""Owner decisions: shell context, shell.run, fleet reports and small adjustments."""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, make_config
from test_offline_ux import unreachable_config

from sakura.system import local_timezone_name
from sakura.capabilities import CapabilityError
from sakura import fleet, instant_caps, planner, shell_context
from sakura.capabilities import ArgValidationError
from sakura.cli import build_parser
from sakura.egress import FakeModel
from sakura.instant import tokens_of
from sakura.jobs import JobError
from sakura.plans import parse_step
from sakura.proc import CancelToken
from sakura.tasks import TaskError

REPO = Path(__file__).resolve().parents[1]


class ShellContextTests(unittest.TestCase):
    def test_only_command_and_exit_code_are_taken_and_secrets_removed(self):
        self.assertIsNone(shell_context.from_env({}))
        self.assertIsNone(shell_context.from_env({"SAKURA_LAST_COMMAND": "   "}))
        raw = {"SAKURA_LAST_COMMAND": "curl -H 'Authorization: Bearer secret-token'\nhttps://x.test", "SAKURA_LAST_STATUS": "7", "SAKURA_LAST_CWD": "/home/private"}
        got = shell_context.from_env(raw)
        self.assertEqual(got["exit_code"], 7)
        self.assertNotIn("secret-token", got["command"])
        self.assertNotIn("private", repr(got))
        self.assertNotIn("\n", got["command"])
        long = shell_context.from_env({"SAKURA_LAST_COMMAND": "x" * 900, "SAKURA_LAST_STATUS": "bad"})
        self.assertLessEqual(len(long["command"]), 500)
        self.assertIsNone(long["exit_code"])
        self.assertEqual(tokens_of("what is 15:00 Berlin here?"), ["what", "is", "15:00", "berlin", "here"])

    def test_shell_integration_copy_matches(self):
        self.assertEqual(
            (REPO / "shell/sakura.bash").read_text(encoding="utf-8"),
            (REPO / "src/sakura/sakura.bash").read_text(encoding="utf-8"),
        )


    def test_planner_shows_the_shell_note_only_to_the_local_model(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            with FakeModel([{"content": "done"}]) as model:
                app = make_app(folder, config=make_config(model.url))
                try:
                    with mock.patch.dict(os.environ, {"SAKURA_LAST_COMMAND": "make test", "SAKURA_LAST_STATUS": "2"}):
                        result = app.planner.ask("why did that fail?", stream=False)
                finally:
                    app.close()
            self.assertEqual(result.status, "succeeded", result.error)
            user = model.requests[0]["messages"][1]["content"]
            self.assertIn("From Sakura's shell, not the user", user)
            self.assertIn("the last shell command was 'make test' and exited with code 2", user)
            self.assertIn("Its output was not shared", user)

    def test_interactive_shell_hook_chains_prompt_command(self):
        with tempfile.TemporaryDirectory() as folder:
            script = f"""
set +e
PROMPT_COMMAND='true'
source "{REPO / 'shell' / 'sakura.bash'}"
source "{REPO / 'shell' / 'sakura.bash'}"
history -s 'make test' 2>/dev/null || true
false
__sakura_remember_last_command
printf 'CTX=%s|%s|%s\\n' "$SAKURA_LAST_COMMAND" "$SAKURA_LAST_STATUS" "$?"
printf 'HOOKS=%s\\n' "$(grep -o __sakura_remember_last_command <<< "$PROMPT_COMMAND" | wc -l)"
printf 'PROMPT=%s\\n' "$PROMPT_COMMAND"
"""
            res = subprocess.run(
                ["bash", "--noprofile", "--norc", "-i", "-c", script],
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": folder, "TERM": "dumb"},
                text=True, capture_output=True, timeout=15,
            )
            self.assertIn("CTX=make test|1|1", res.stdout)
            self.assertIn("HOOKS=1", res.stdout)
            self.assertIn("PROMPT=__sakura_remember_last_command; true", res.stdout)


class FleetReportTests(unittest.TestCase):
    def test_evaluate_status_gives_a_verdict_and_at_most_five_findings(self):
        output = {
            "hostname": "box", "kernel": "6.0", "cpu_count": 2, "load_average": [9.5, 1.0, 1.0], "uptime_seconds": 90061,
            "memory": {"total_bytes": 4 * 1024**3, "available_bytes": 100 * 1024**2},
            "disk": {"total_bytes": 100 * 1024**3, "free_bytes": 512 * 1024**2},
            "failed_units": ["broken.service"],
        }
        got = fleet.evaluate_status("box", "production", output)
        self.assertEqual(got["verdict"], "warning")
        self.assertEqual(got["name"], "box")
        self.assertLessEqual(len(got["findings"]), 5)
        told = "\n".join(got["findings"])
        for part in ("failed services: broken.service", "low memory", "low disk space", "high load"):
            self.assertIn(part, told)
        healthy = fleet.evaluate_status("box", "staging", {
            "hostname": "box", "cpu_count": 4, "load_average": [0.5, 0.3, 0.2], "uptime_seconds": 100,
            "memory": {"total_bytes": 8 * 1024**3, "available_bytes": 4 * 1024**3},
            "disk": {"total_bytes": 100 * 1024**3, "free_bytes": 50 * 1024**3}, "failed_units": [],
        })
        self.assertEqual((healthy["verdict"], healthy["findings"]), ("ok", []))
        payload = {
            "path": "/tmp/remote.toml", "problem": "", "verdict": "warning",
            "summary": {"hosts": 2, "ok": 1, "warning": 1, "unreachable": 0},
            "hosts": [healthy, got],
        }
        text = "\n".join(fleet.lines(payload))
        self.assertTrue(text.startswith("Fleet report (2 computers): 1 ok, 1 warning, 0 unreachable."))
        self.assertIn("box (production): warning", text)
        self.assertIn("failed services: broken.service", text)
        self.assertEqual(fleet.lines({"path": "/tmp/x", "problem": "bad", "hosts": []}), ["error: /tmp/x is ignored: bad"])


class AskConversationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.tmp = Path(self.folder.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)

    def ask(self, app, argv):
        args = build_parser().parse_args(argv)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = args.func(app, args)
        return code, out.getvalue(), err.getvalue()

    def test_the_file_of_an_answer_is_named_with_the_next_question(self):
        paper = self.tmp / "Household.csv"
        paper.write_text("month,food\nNovember,16200\n")
        calls = [{"tool": ("cap_files__read", {"path": str(paper)})}, {"content": "It was 16200."}, {"content": "November."}]
        with FakeModel(calls) as model:
            app = make_app(self.tmp, config=make_config(model.url))
            try:
                first = app.planner.ask("What was the food in November?", conversation_id="c1", save=True, stream=False)
                self.assertEqual(first.answer, "It was 16200.", first.error)
                app.planner.ask("Which month was the most expensive?", conversation_id="c1", save=True, stream=False)
                self.assertNotIn("came from these files", str(model.requests[1]["messages"]))
                last = str(model.requests[2]["messages"][-1])
                self.assertIn("came from these files", last)
                self.assertIn(str(paper), last)
            finally:
                app.close()

    def test_papers_with_a_fitting_name_are_named_with_the_question(self):
        home = self.tmp / "home"
        (home / "Documents").mkdir(parents=True)
        (home / "Documents" / "Rental contract.pdf").write_text("%PDF")
        (home / "Documents" / "id_rsa rent").write_text("x")
        with FakeModel([{"content": "a"}, {"content": "b"}, {"content": "c"}]) as model, mock.patch.dict("os.environ", {"HOME": str(home)}), mock.patch.object(planner, "named", instant_caps.named):
            app = make_app(self.tmp, config=make_config(model.url))
            try:
                for text in ("How much is my rent?", "How much is the rent in Paris?", "What is my blood type?"):
                    app.planner.ask(text, stream=False)
                self.assertEqual(["Rental contract.pdf" in str(each["messages"]) for each in model.requests], [True, False, False])
            finally:
                app.close()

    def test_conversation_id_or_last_continues_and_saves_in_that_conversation(self):
        with FakeModel([{"content": "Next step is Friday."}]) as model:
            app = make_app(self.tmp, config=make_config(model.url))
            try:
                app.conversations.append("conv_older", "user", "Old question", created_at="2026-12-20T10:00:00+00:00")
                app.conversations.append("conv_older", "assistant", "Old answer", created_at="2026-12-20T10:00:01+00:00")
                app.conversations.append("conv_saved", "user", "When is the deploy?", created_at="2026-12-24T10:00:00+00:00")
                app.conversations.append("conv_saved", "assistant", "The deploy is Thursday.", created_at="2026-12-24T10:00:01+00:00")
                code, _out, err = self.ask(app, ["ask", "--conversation", "last", "--no-stream", "and tomorrow?"])
                self.assertEqual(code, 0, err)
                rendered = str(model.requests[0]["messages"])
                self.assertIn("When is the deploy?", rendered)
                self.assertIn("The deploy is Thursday.", rendered)
                self.assertIn("and tomorrow?", rendered)
                saved = app.conversations.get_messages("conv_saved")
                self.assertEqual([row["content"] for row in saved][-2:], ["and tomorrow?", "Next step is Friday."])
                self.assertEqual(len(app.conversations.get_messages("conv_older")), 2)
                code, _out, err = self.ask(app, ["ask", "--conversation", "conv_saved", "--no-stream", "next?"])
                self.assertEqual(code, 0, err)
                self.assertEqual(len(app.conversations.get_messages("conv_saved")), 6)
                code, _out, err = self.ask(app, ["ask", "--conversation", "missing", "--no-stream", "x"])
                self.assertEqual(code, 1)
                self.assertIn("no saved conversation", err)
                code, _out, err = self.ask(app, ["ask", "--conversation", "conv_saved", "--no-save", "--no-stream", "x"])
                self.assertEqual(code, 2)
            finally:
                app.close()

    def test_time_convert_handles_daylight_saving_and_bad_times(self):
        app = make_app(self.tmp, config=unreachable_config())
        try:
            cap = app.registry.get("time.convert")
            ctx = app.executor.context()
            summer = cap.run(ctx, cap.validate({"when": "2026-07-01 15:00", "from_zone": "berlin", "to_zone": "tokyo"}))
            self.assertTrue(summer["supported"])
            self.assertEqual(summer["converted_utc"], "2026-07-01T13:00:00+00:00")
            self.assertEqual(summer["source_utc_offset"], "+02:00")
            self.assertIn("22:00", cap.answer_fn(ctx, {}, summer))
            with self.assertRaises(CapabilityError):  # without the other place it is no answer to say the same time again
                cap.run(ctx, cap.validate({"when": "21:00", "from_zone": local_timezone_name()}))
            here = cap.run(ctx, cap.validate({"when": "15:00", "from_zone": "berlin", "to_zone": "here"}))
            self.assertTrue(here["supported"])
            self.assertEqual(here["source_utc_offset"], "+01:00")
            bad = cap.run(ctx, cap.validate({"when": "25:99", "from_zone": "berlin"}))
            self.assertFalse(bad["supported"])
            self.assertIsNone(cap.answer_fn(ctx, {}, bad))
            self.assertTrue(cap.verify(ctx, {"when": "25:99", "from_zone": "berlin"}, bad).passed)
        finally:
            app.close()


class ShellRunTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.tmp = Path(self.folder.name).resolve()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.app = make_app(self.tmp, config=unreachable_config())
        self.addCleanup(self.app.close)

    def execute(self, command, **more):
        dry_run = bool(more.pop("dry_run", False))
        args = {"command": command, "cwd": str(self.work), **more}
        return self.app.executor.execute("shell.run", args, actor="user", source="cli", dry_run=dry_run)

    def test_exact_approval_every_time_and_preview(self):
        cap = self.app.registry.get("shell.run")
        self.assertTrue(cap.always_approval and cap.alone and cap.model_local_only)
        preview = self.execute("printf 'ran' > marker", dry_run=True)
        self.assertEqual(preview.status, "preview", preview.error)
        self.assertTrue(preview.preview["mutates"])
        self.assertIn("free-form shell command", preview.preview["effect"])
        self.assertEqual(preview.preview["command"], "printf 'ran' > marker")
        self.assertEqual(preview.preview["runs in"], str(self.work))
        self.assertFalse((self.work / "marker").exists())
        asked = self.execute("printf 'ran' > marker")
        self.assertEqual(asked.status, "approval_required", asked.error)
        self.assertFalse((self.work / "marker").exists())
        self.app.approvals.approve(asked.approval_id, asked.args_digest)
        done = self.app.executor.execute(
            "shell.run", {"command": "printf 'ran' > marker", "cwd": str(self.work)},
            actor="user", source="cli", approval_id=asked.approval_id,
        )
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertEqual((self.work / "marker").read_text(), "ran")
        self.assertIn("cannot check what it changed", done.verification["message"])
        # The same command needs a fresh approval next time.
        self.assertEqual(self.execute("printf 'ran' > marker").status, "approval_required")
        # Another folder or command is another digest and cannot use the used approval.
        other = self.app.executor.execute(
            "shell.run", {"command": "printf 'ran' > marker", "cwd": str(self.tmp)},
            actor="user", source="cli", approval_id=asked.approval_id,
        )
        self.assertEqual(other.status, "approval_invalid")
        self.assertFalse((self.tmp / "marker").exists())

    def test_model_can_ask_and_cloud_cannot_see_it(self):
        asked = self.app.executor.execute("shell.run", {"command": "true"}, actor="model", source="model")
        self.assertEqual(asked.status, "approval_required")
        self.assertIn("shell.run", {cap.id for cap in self.app.planner.shelf.find("free-form shell command")})
        self.assertIsNone(self.app.registry.capability_for_tool_name("cap_shell__run", locality="cloud"))
        self.assertIn("shell.run", planner.SYSTEM_PROMPT)

    def test_failure_timeout_cancel_and_output_redaction(self):
        failed = self.app.executor.execute(
            "shell.run", {"command": "echo out; echo err >&2; exit 3", "cwd": str(self.work)},
            actor="user", source="cli", interactive_approver=lambda payload: True,
        )
        self.assertEqual(failed.status, "failed")
        self.assertIn("exited 3", failed.error)
        self.assertEqual((failed.output["returncode"], failed.exit_code), (3, 3))
        self.assertIn("out", failed.output["stdout"])
        self.assertIn("err", failed.output["stderr"])
        timed = self.app.executor.execute(
            "shell.run", {"command": "sleep 5", "cwd": str(self.work), "timeout_s": 1},
            actor="user", source="cli", interactive_approver=lambda payload: True,
        )
        self.assertEqual(timed.status, "failed")
        self.assertIn("timed out", timed.error)
        self.assertLess(timed.duration_ms, 4000)
        token = CancelToken()
        token.cancel()
        stopped = self.app.executor.execute(
            "shell.run", {"command": "sleep 5", "cwd": str(self.work)},
            actor="user", source="cli", interactive_approver=lambda payload: True,
            ctx=self.app.executor.context(token),
        )
        self.assertEqual(stopped.status, "cancelled")
        secret = self.app.executor.execute(
            "shell.run", {"command": "printf 'token=abc123 ok\\n'; python3 -c \"print('x'*50000)\"", "cwd": str(self.work)},
            actor="user", source="cli", interactive_approver=lambda payload: True,
        )
        self.assertEqual(secret.status, "succeeded", secret.error)
        told = secret.output["stdout"]
        self.assertNotIn("abc123", told)
        self.assertIn("<redacted-secret>", told)
        self.assertLess(len(told), 17000)
        self.assertIn("x" * 100, told)

    def test_it_cannot_be_put_in_a_plan_task_or_job(self):
        with self.assertRaises(Exception) as plan_error:
            parse_step("shell.run command=true", self.app.registry)
        self.assertIn("not for plans", str(plan_error.exception))
        with self.assertRaises(TaskError) as task_error:
            self.app.tasks.create_plan({"name": "x", "steps": [{"capability_id": "shell.run", "args": {"command": "true"}}]})
        self.assertIn("while you look on", str(task_error.exception))
        with self.assertRaises(JobError) as job_error:
            self.app.jobs.submit_capability("shell.run", {"command": "true"})
        self.assertIn("while you look on", str(job_error.exception))


class PlanWordsTests(unittest.TestCase):
    def test_a_step_as_a_model_writes_it(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.closing(make_app(Path(folder).resolve())) as app:
            read = lambda text: parse_step(text, app.registry)[1]
            self.assertEqual(read("reminder.set message=Don't forget the shopping when=tomorrow 18:00"), {**read("reminder.set message=x when=y"), "message": "Don't forget the shopping", "when": "tomorrow 18:00"})
            self.assertEqual(read("reminder.set 'message=Go shopping' 'when=in 5 minutes'")["when"], "in 5 minutes")
            for text in ("reminder.set go shopping", "reminder.set message=a sound=loud when=b"):
                with self.assertRaises(ArgValidationError):
                    read(text)
            result = app.executor.execute("plan.run", {"steps": ["todo.board_add name=Shopping what=tea", "reminder.set nonsense"]}, actor="model", source="model")
            self.assertIn("No step of this plan ran", result.error)


if __name__ == "__main__":
    unittest.main()
