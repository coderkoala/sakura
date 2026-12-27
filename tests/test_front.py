"""The front door: help, commands without more words, typing mistakes, and what is said without being asked."""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import cli, front, render, selfhealth
from sakura.upkeep import dash, dash_lines
from support import make_app, never_woken


def commands() -> dict[str, argparse.ArgumentParser]:
    """Without those that only the shell uses, which have no help."""
    action = next(each for each in cli.build_parser()._actions if isinstance(each, argparse._SubParsersAction))
    hidden = {each.dest for each in action._choices_actions if each.help == argparse.SUPPRESS}
    return {name: parser for name, parser in action.choices.items() if name not in hidden}


class FrontCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        env = {"HOME": folder.name, "SAKURA_HOME": f"{folder.name}/s", "SAKURA_SYSTEMD_DIR": f"{folder.name}/units"}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(render.show_details, False)

    def run_it(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sys.stdin", io.StringIO()):
            try:
                code = cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, out.getvalue(), err.getvalue()


class AloneTests(FrontCase):
    def test_a_command_alone_says_something_and_does_not_break(self):
        for name in front.ALONE:
            for extra in ([], ["--json"]):
                with self.subTest(command=name, extra=extra):
                    code, out, err = self.run_it(name, *extra)
                    self.assertEqual((code, err), (0, ""))
                    self.assertTrue(out.strip())

    def test_every_command_with_parts_of_its_own_has_an_answer_or_an_error(self):
        for name, parser in commands().items():
            action = next((each for each in parser._actions if isinstance(each, argparse._SubParsersAction)), None)
            if action is None or action.required or name in front.ALONE:
                continue
            with self.subTest(command=name):
                code, out, err = self.run_it(name)
                self.assertTrue((out + err).strip(), "it says nothing at all")

    def test_options_for_all_of_sakura_may_come_first(self):
        (self.home / "c.toml").write_text("")
        for argv in (["--json", "goals"], ["--config", str(self.home / "c.toml"), "goals", "--json"]):
            code, out, _err = self.run_it(*argv)
            self.assertEqual((code, out.strip()), (0, "[]"))
        self.assertEqual(front.complete(["goals", "add", "x"]), ["goals", "add", "x"])
        self.assertEqual(front.complete(["ask", "goals"]), ["ask", "goals"])


class HelpTests(FrontCase):
    def test_help_fits_a_screen_and_names_real_commands(self):
        code, out, _err = self.run_it("--help")
        self.assertEqual(code, 0)
        self.assertLess(len(out.splitlines()), 24)
        self.assertLessEqual({name.split()[0] for name, _about in front.EVERY_DAY}, set(commands()))

    def test_every_command_is_in_one_group(self):
        named = [name for names in front.GROUPS.values() for name in names.split()]
        self.assertEqual(sorted(named), sorted(commands()))
        _code, out, _err = self.run_it("--help", "--all")
        for name in named:
            self.assertRegex(out, rf"(?m)^  {name}\s")

    def test_a_typing_mistake_gets_a_short_answer(self):
        for argv, says in ((["tood"], "sakura todo"), (["todo", "ad", "x"], "sakura todo add"), (["flibber"], "sakura ask"), (["goals", "zzz"], "There is: add")):
            with self.subTest(argv=argv):
                code, out, err = self.run_it(*argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(says, err)
                self.assertEqual(len(err.splitlines()), 1)


class ProofTests(FrontCase):
    def test_how_it_was_checked_is_said_on_request(self):
        _code, out, _err = self.run_it("spending")
        self.assertNotIn("provenance", out)
        self.assertNotIn("verification", out)
        _code, out, _err = self.run_it("spending", "--details")
        self.assertIn("provenance: user -> CLI capability (spending.summary)", out)
        self.assertIn("verification: passed", out)

    def test_a_check_that_failed_is_always_said(self):
        from sakura.cli_common import _print_execution

        failed = SimpleNamespace(status="verification_failed", error="it did not hold", verification={"passed": False, "message": "still there"}, output=None, capability_id="x.y", source="cli", actor="user")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(_print_execution(failed, False), 1)
        for says in ("status: verification_failed", "error: it did not hold", "verification: failed"):
            self.assertIn(says, out.getvalue())

    def test_a_cloud_model_is_always_named(self):
        from sakura import cli_common

        result = SimpleNamespace(status="succeeded", locality="cloud", provider_id="far", role="primary", model="big", steps=[], answer="hello", web_handoff="")
        with mock.patch.object(cli_common, "sources_and_doubts", return_value=[]), contextlib.redirect_stdout(io.StringIO()) as out:
            cli_common._print_plan(result, False)
        self.assertIn("EXPLICIT CLOUD MODEL", out.getvalue())


class ReminderTests(FrontCase):
    def test_it_goes_by_words_or_code_and_never_by_a_guess(self):
        for text in ("call mum", "call dad", "water the plants"):
            self.assertEqual(self.run_it("remind", text, "in", "20m")[0], 0)
        code, _out, err = self.run_it("remind", "--drop", "call")
        self.assertEqual(code, 1)
        self.assertIn("more than one fits", err)
        self.assertEqual(self.run_it("remind", "--drop", "nothing like it")[0], 1)
        self.assertEqual(self.run_it("remind", "--drop", " ")[0], 1)
        self.assertIn("Cancelled: call mum", self.run_it("remind", "--drop", "MUM")[1])
        listed = self.run_it("remind")[1]
        self.assertNotIn("call mum", listed)
        self.assertNotIn("job_", listed)
        code_of_dad = listed.split("call dad  [")[1].split("]")[0]
        self.assertIn("Cancelled: call dad", self.run_it("remind", "--drop", code_of_dad)[1])

    def test_it_warns_when_nothing_would_bring_it(self):
        self.assertIn("sakura jobs on", self.run_it("remind", "x", "in", "20m")[2])

    def test_it_is_switched_on_in_one_step(self):
        app, asked = make_app(self.home / "app"), []
        self.addCleanup(app.close)

        def run(argv, **_more):
            asked.append(argv[2:])
            return SimpleNamespace(returncode=int("enable" in argv and broken), stderr="no bus", stdout="")

        for broken, said in ((False, None), (True, "no bus")):
            self.assertEqual(selfhealth.switch_timer_on(app, run), said)
        self.assertEqual(asked[:2], [["daemon-reload"], ["enable", "--now", "sakura-jobs.timer"]])
        self.assertTrue((Path(app.paths.systemd_user_dir) / "sakura-jobs.timer").is_file())
        self.assertTrue(Path(app.paths.systemd_user_dir).is_relative_to(self.home), "never the owner's own")

    def test_no_warning_when_the_timer_or_a_worker_runs(self):
        app = never_woken(make_app(self.home / "app"))
        self.addCleanup(app.close)
        on = {"active": True, "installed": True}
        with mock.patch.object(selfhealth, "_timer_check", return_value=on):
            self.assertIsNone(selfhealth.timer_is_off(app))
        with mock.patch.object(selfhealth, "_timer_check", return_value={**on, "active": False}):
            self.assertNotIn("systemd install", selfhealth.timer_is_off(app))
            with mock.patch.object(app.jobs, "worker_last_seen", return_value=datetime.now(timezone.utc).isoformat()):
                self.assertIsNone(selfhealth.timer_is_off(app))

    def test_without_a_time_it_asks_in_a_terminal(self):
        out = io.StringIO()
        out.isatty = lambda: True
        typed = io.StringIO()
        typed.isatty = lambda: True
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), mock.patch("sys.stdin", typed), mock.patch("builtins.input", return_value="20m"):
            self.assertEqual(cli.main(["remind", "stretch"]), 0)
        self.assertIn("stretch", self.run_it("remind")[1])
        self.assertIn("say when", self.run_it("remind", "stretch")[2])

    def test_the_small_screen_shows_those_of_today(self):
        app = make_app(self.home / "app")
        self.addCleanup(app.close)
        now = datetime(2027, 1, 5, 6, 0, tzinfo=timezone.utc)
        for text, after in (("call mum", 1), ("next week", 24 * 7)):
            app.jobs.submit_reminder(text, due_at=(now + timedelta(hours=after)).isoformat())
        said = "\n".join(dash_lines(dash(app.executor.context(), now)))
        self.assertIn("Reminder: call mum", said)
        self.assertNotIn("next week", said)


class NameTests(FrontCase):
    def test_a_name_that_is_nearly_right(self):
        self.run_it("contacts", "add", "Priya Sharma")
        self.assertIn("Did you mean Priya Sharma?", self.run_it("contacts", "show", "Pria")[2])
        self.assertNotIn("Did you mean", self.run_it("contacts", "show", "Zorro")[2])


if __name__ == "__main__":
    unittest.main()
