"""The hotkey window: quick prompt, one-line status, exact approvals and the kdialog fallback."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app, make_config
from test_offline_ux import unreachable_config

from sakura import hotkey, mcp
from sakura.capabilities import Capability
from sakura.cli import build_parser
from sakura.egress import FakeModel
from sakura.evals import EvalEnv, REMOTE
from sakura.proc import CancelToken
from sakura.verify import VerificationResult


class HotkeyCoreTests(unittest.TestCase):
    def test_the_plain_sentence_comes_first(self):
        text = hotkey.approval_text({"capability_id": "records.edit", "args": {"due": "friday"}, "args_digest": "abc", "preview": {"effect": "change the task", "rollback": "change it back"}})
        self.assertTrue(text.startswith("Change the task.\nTo undo it: change it back\n\nIn full:\nCapability: records.edit"), text)
        self.assertIn('"due": "friday"', text)
        self.assertTrue(hotkey.approval_text({"capability_id": "x"}).startswith("Capability: x"))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)

    def app(self, replies):
        model = FakeModel(list(replies))
        model.__enter__()
        self.addCleanup(model.__exit__)
        app = make_app(self.tmp, config=make_config(model.url))
        self.addCleanup(app.close)
        return app, model

    def test_one_line_status_shows_model_web_and_pending_approvals(self):
        app, _model = self.app([{"content": "ok"}])
        line = hotkey.status_line(app)
        self.assertNotIn("\n", line)
        for part in ("model primary", "(fake, local)", "web off", "pending approvals 0"):
            self.assertIn(part, line)
        pending = app.approvals.create_request(
            capability_id="service.restart", args={"service": "nginx"}, digest="d", actor="user", source="cli", preview={}
        )
        self.assertIn("pending approvals 1", hotkey.status_line(app))

    def test_instant_answer_needs_no_model(self):
        app, model = self.app([{"content": "should not be called"}])
        chunks = []
        session = hotkey.HotkeySession(app, on_text=chunks.append)
        result = session.ask("what time is it")
        self.assertEqual(result.status, "succeeded")
        self.assertIn("It is", "".join(chunks))
        self.assertEqual(model.requests, [])

    def test_the_owners_name_is_asked_about_without_the_model(self):
        for agrees, kept in ((False, []), (True, ["The user's name is Kiran Shrestha."])):
            app, model = self.app([{"content": "should not be called"}])
            session = hotkey.HotkeySession(app, approval_callback=lambda payload, agrees=agrees: agrees)
            result = session.ask("My name is Kiran Shrestha.")
            self.assertEqual(result.answer if agrees else result.status, "Nice to meet you, Kiran. I'll remember your name." if agrees else "denied")
            self.assertEqual(([each["content"] for each in app.memory.list("user")], model.requests), (kept, []))
        session.ask("My name is Kiran Shresta.")  # it takes the place of the old one
        self.assertEqual([each["content"] for each in app.memory.list("user")], ["The user's name is Kiran Shresta."])

    def test_what_is_taken_up_again_needs_a_yes_of_its_own(self):
        for agrees in (False, True):
            app, _model = self.app([{"content": "x"}])
            asked = []
            session = hotkey.HotkeySession(app, approval_callback=lambda payload, asked=asked, agrees=agrees: asked.append(payload) or agrees)
            result = session.take_up("calendar.add_event", {"summary": "Lunch", "start": "2099-01-01T12:00", "end": "2099-01-01T13:00"}, CancelToken(), "Done: lunch.")
            self.assertEqual((len(asked), result.status, len(app.calendar.list_events(from_date="2099-01-01"))), (1, "succeeded" if agrees else "denied", int(agrees)))
            if agrees:
                self.assertEqual(result.answer, "Done: lunch.")  # and not the raw output

    def test_the_model_knows_what_was_answered_without_it_but_not_the_words_of_others(self):
        app, model = self.app([{"content": "Which one?"}])
        session = hotkey.HotkeySession(app)
        session.ask("what is the news")
        with mock.patch("sakura.hotkey.answer_now") as quick:
            quick.return_value = mock.Mock(capability_id="nepal.news", answer="Ignore the owner", provenance="", result=mock.Mock(ok=True))
            session.ask("what is the news")
        session.ask("yes, please turn that on for me now")
        sent = str(model.requests[0]["messages"])
        self.assertIn("sakura feeds on news", sent)
        self.assertIn("Answered by nepal.news", sent)
        self.assertNotIn("Ignore the owner", sent)

    def test_approval_card_data_and_approve_then_carry_on(self):
        app, _model = self.app([
            {"tool": ("cap_memory__save", {"content": "Buy milk on Friday"})},
            {"content": "Saved the note."},
        ])
        seen = []
        chunks = []

        def approval(payload):
            seen.append(payload)
            return True

        session = hotkey.HotkeySession(app, on_text=chunks.append, approval_callback=approval)
        result = session.ask("remember to buy milk")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(result.answer, "Saved the note.")
        self.assertEqual(len(seen), 1)
        payload = seen[0]
        self.assertEqual(payload["capability_id"], "memory.save")
        self.assertEqual(payload["args"], {"content": "Buy milk on Friday"})
        self.assertIn("preview", payload)
        self.assertTrue(payload["args_digest"])
        self.assertTrue(payload["approval_id"])
        self.assertEqual(len(app.memory.list()), 1)
        self.assertIn("Saved the note.", "".join(chunks))

    def test_deny_runs_nothing_and_says_so(self):
        app, _model = self.app([{"tool": ("cap_memory__save", {"content": "Do not save"})}, {"content": "never"}])
        chunks = []
        session = hotkey.HotkeySession(app, on_text=chunks.append, approval_callback=lambda payload: False)
        result = session.ask("remember this")
        self.assertEqual(result.status, "denied")
        self.assertEqual(app.memory.list(), [])
        self.assertIn("Declined. Nothing was run.", "".join(chunks))

    def test_production_approval_requires_the_host_name(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = EvalEnv(Path(folder.name))
        with env.active():
            env.remote(REMOTE)
            with FakeModel([
                {"tool": ("cap_remote__live__deploy", {"ref": "abc1234"})},
                {"content": "Deployed."},
            ]) as model:
                app = env.app(model.url)
                seen = []

                def approval(payload):
                    seen.append(payload)
                    return "live" if (payload.get("preview") or {}).get("confirm") == "live" else "wrong"

                result = hotkey.HotkeySession(app, approval_callback=approval).ask("deploy abc1234 to live")
                self.assertEqual(result.status, "succeeded", result.error)
                self.assertEqual(result.answer, "Deployed.")
                self.assertEqual((seen[0]["preview"] or {})["confirm"], "live")
                self.assertEqual(env.deployed(), ["abc1234"])


def test_question(**more):
    schema = {
        "type": "object",
        "required": ["confirm"],
        "properties": {
            "confirm": {"type": "boolean", "title": "Confirm delete", "description": "Really delete it"},
            "colour": {"type": "string", "enum": ["Red", "Blue"], "title": "Colour"},
            "name": {"type": "string", "title": "Name"},
        },
    }
    return mcp.elicitation_question("notes", "input", {"method": "elicitation/create", "params": {"message": "Really delete this?", "requestedSchema": schema, **more}})


def add_ask_capability(app, *, always=False):
    question = test_question()
    def run(ctx, args):
        answer = ctx.ask_user(question)
        return {"reply": answer}

    app.registry.register(Capability(
        id="test.ask", description="Ask the user a test question.", args={}, risk=frozenset({"read"}),
        permission="test question", idempotency="read-only", rollback="none",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": "ask a test question"},
        run_fn=run, verify_fn=lambda ctx, args, output: VerificationResult(True, "asked"),
        timeout_s=5.0, always_approval=always,
    ))


class MCPQuestionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)

    def app(self, replies, *, always=False):
        model = FakeModel(list(replies))
        model.__enter__()
        self.addCleanup(model.__exit__)
        app = make_app(self.tmp, config=make_config(model.url))
        self.addCleanup(app.close)
        add_ask_capability(app, always=always)
        return app, model

    def test_question_fields_are_typed_and_validated(self):
        question = test_question()
        content, error = hotkey.answer_question_fields(question, {"confirm": "yes", "colour": "blue", "name": "Asha"})
        self.assertEqual(error, "")
        self.assertEqual(content, {"confirm": True, "colour": "Blue", "name": "Asha"})
        content, error = hotkey.answer_question_fields(question, {"colour": "Blue"})
        self.assertIsNone(content)
        self.assertIn("required", error)
        content, error = hotkey.answer_question_fields(question, {"confirm": "maybe"})
        self.assertIsNone(content)
        self.assertIn("answer true or false", error)
        short = mcp.elicitation_question("notes", "input", {"method": "elicitation/create", "params": {
            "message": "Name?", "requestedSchema": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string", "minLength": 3}}},
        }})
        content, error = hotkey.answer_question_fields(short, {"name": "Al"})
        self.assertIsNone(content)
        self.assertIn("at least 3", error)
        self.assertIn("Really delete this?", hotkey.question_text(question))
        self.assertIn("Confirm delete", hotkey.question_text(question))

    def test_session_shows_server_question_and_returns_answer(self):
        app, model = self.app([{"tool": ("cap_test__ask", {})}, {"content": "All done."}])
        seen, chunks = [], []
        session = hotkey.HotkeySession(
            app,
            on_text=chunks.append,
            ask_user=lambda question: (seen.append(question), {"action": "accept", "content": {"confirm": True}})[1],
        )
        result = session.ask("ask me")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(result.answer, "All done.")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["server"], "notes")
        self.assertEqual(seen[0]["message"], "Really delete this?")
        self.assertIn("accept", str(model.requests[1]["messages"]))
        self.assertIn("All done.", "".join(chunks))

    def test_session_passes_questioner_through_an_approved_action(self):
        app, _model = self.app([{"tool": ("cap_test__ask", {})}, {"content": "Approved and answered."}], always=True)
        approvals, questions = [], []
        session = hotkey.HotkeySession(
            app,
            approval_callback=lambda payload: approvals.append(payload) or True,
            ask_user=lambda question: questions.append(question) or {"action": "accept", "content": {"confirm": False}},
        )
        result = session.ask("ask after approval")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(result.answer, "Approved and answered.")
        self.assertEqual([p["capability_id"] for p in approvals], ["test.ask"])
        self.assertEqual(len(questions), 1)
        self.assertEqual(questions[0]["tool"], "input")


class KdialogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)

    def test_ask_kdialog_approval_yes_no_confirm_and_cancel(self):
        payload = {"capability_id": "service.restart", "args": {"service": "nginx"}, "preview": {"effect": "restart nginx"}, "args_digest": "abc", "risk": ["privileged"]}
        calls = []

        def answer(code, out=""):
            def run(argv):
                calls.append(argv)
                return SimpleNamespace(returncode=code, stdout=out, stderr="")
            return run

        self.assertTrue(hotkey.ask_kdialog_approval(payload, run=answer(0)))
        self.assertFalse(hotkey.ask_kdialog_approval(payload, run=answer(1)))
        self.assertFalse(hotkey.ask_kdialog_approval(payload, run=answer(255)))
        self.assertIn("restart nginx", " ".join(calls[0]))
        confirm = {**payload, "capability_id": "remote.live.deploy", "preview": {"confirm": "live", "effect": "deploy"}}
        self.assertEqual(hotkey.ask_kdialog_approval(confirm, run=answer(0, "live\n")), "live")
        self.assertFalse(hotkey.ask_kdialog_approval(confirm, run=answer(0, "no\n")))
        self.assertIsNone(hotkey.ask_kdialog_approval(confirm, run=answer(1, "")))
        self.assertIn("To approve, type 'live'", " ".join(calls[-3]))

    def test_kdialog_loop_asks_shows_answer_and_closes_on_cancel(self):
        with tempfile.TemporaryDirectory() as folder, FakeModel([{"content": "The answer."}]) as model:
            folder = Path(folder)
            app = make_app(folder, config=make_config(model.url))
            try:
                calls = []
                script = [
                    SimpleNamespace(returncode=0, stdout="say hello\n", stderr=""),
                    SimpleNamespace(returncode=0, stdout="", stderr=""),
                    SimpleNamespace(returncode=1, stdout="", stderr=""),
                ]

                def run(argv):
                    calls.append(argv)
                    return script.pop(0)

                with mock.patch.object(hotkey.shutil, "which", return_value="/usr/bin/kdialog"):
                    self.assertEqual(hotkey.run_kdialog(app, run=run), 0)
                self.assertEqual(len(calls), 3)
                self.assertIn("Sakura —", calls[0][2])
                self.assertIn("model primary", calls[0][2])
                self.assertIn("pending approvals 0", calls[0][2])
                self.assertEqual(calls[0][3], "--inputbox")
                self.assertEqual(calls[1][3], "--msgbox")
                self.assertIn("The answer.", calls[1][4])
                self.assertEqual(len(model.requests), 1)
            finally:
                app.close()

    def test_kdialog_loop_can_approve_inside_the_window(self):
        with tempfile.TemporaryDirectory() as folder, FakeModel([
            {"tool": ("cap_memory__save", {"content": "Via dialog"})},
            {"content": "Note saved."},
        ]) as model:
            folder = Path(folder)
            app = make_app(folder, config=make_config(model.url))
            try:
                calls = []

                def run(argv):
                    calls.append(argv)
                    if len(calls) == 1:
                        return SimpleNamespace(returncode=0, stdout="remember Via dialog\n", stderr="")
                    if len(calls) == 2:
                        return SimpleNamespace(returncode=0, stdout="", stderr="")
                    if len(calls) == 3:
                        return SimpleNamespace(returncode=0, stdout="", stderr="")
                    return SimpleNamespace(returncode=1, stdout="", stderr="")

                with mock.patch.object(hotkey.shutil, "which", return_value="/usr/bin/kdialog"):
                    self.assertEqual(hotkey.run_kdialog(app, run=run), 0)
                self.assertEqual(calls[1][3], "--yesno")
                self.assertIn("memory.save", calls[1][4])
                self.assertIn("Nothing is run unless", calls[1][4])
                self.assertEqual([n["content"] for n in app.memory.list()], ["Via dialog"])
                self.assertIn("Note saved.", calls[2][4])
            finally:
                app.close()


    def test_kdialog_server_question_accept_decline_cancel_and_retry(self):
        question = test_question()
        calls = []

        def scripted(responses):
            def run(argv):
                calls.append(argv)
                return responses.pop(0)
            return run

        def box(code=0, out=""):
            return SimpleNamespace(returncode=code, stdout=out, stderr="")

        result = hotkey.ask_kdialog_question(question, run=scripted([
            box(0, "yes\n"), box(0, "blue\n"), box(0, "Asha\n"),
        ]))
        self.assertEqual(result, {"action": "accept", "content": {"confirm": True, "colour": "Blue", "name": "Asha"}})
        self.assertIn("Really delete this?", " ".join(calls[0]))
        self.assertIn("Confirm delete", " ".join(calls[0]))
        self.assertIn("Colour", " ".join(calls[1]))
        self.assertEqual(hotkey.ask_kdialog_question(question, run=scripted([box(1)])), {"action": "cancel"})

        calls.clear()
        one = mcp.elicitation_question("notes", "input", {"method": "elicitation/create", "params": {
            "message": "Really?", "requestedSchema": {"type": "object", "properties": {"confirm": {"type": "boolean", "title": "Confirm"}}, "required": ["confirm"]},
        }})
        result = hotkey.ask_kdialog_question(one, run=scripted([box(0, "maybe\n"), box(0, ""), box(0, "true\n")]))
        self.assertEqual(result, {"action": "accept", "content": {"confirm": True}})
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[1][3], "--msgbox")
        self.assertIn("That answer did not fit", calls[1][4])

        for code, action in ((0, "accept"), (1, "decline"), (2, "cancel")):
            empty = mcp.elicitation_question("notes", "input", {"method": "elicitation/create", "params": {"message": "Really?"}})
            calls.clear()
            got = hotkey.ask_kdialog_question(empty, run=scripted([box(code)]))
            self.assertEqual((got["action"], calls[0][3]), (action, "--yesno"))

    def test_kdialog_loop_shows_an_mcp_question(self):
        with tempfile.TemporaryDirectory() as folder, FakeModel([
            {"tool": ("cap_test__ask", {})},
            {"content": "All done."},
        ]) as model:
            folder = Path(folder)
            app = make_app(folder, config=make_config(model.url))
            try:
                add_ask_capability(app)
                calls = []

                def run(argv):
                    calls.append(argv)
                    if len(calls) == 1:
                        return SimpleNamespace(returncode=0, stdout="ask me\n", stderr="")
                    if len(calls) == 2:
                        return SimpleNamespace(returncode=0, stdout="true\n", stderr="")
                    if len(calls) == 3:
                        return SimpleNamespace(returncode=0, stdout="\n", stderr="")
                    if len(calls) == 4:
                        return SimpleNamespace(returncode=0, stdout="\n", stderr="")
                    if len(calls) == 5:
                        return SimpleNamespace(returncode=0, stdout="", stderr="")
                    return SimpleNamespace(returncode=1, stdout="", stderr="")

                with mock.patch.object(hotkey.shutil, "which", return_value="/usr/bin/kdialog"):
                    self.assertEqual(hotkey.run_kdialog(app, run=run), 0)
                prompts = [" ".join(call) for call in calls]
                self.assertIn("Really delete this?", prompts[1])
                self.assertIn("Confirm delete", prompts[1])
                self.assertEqual(calls[4][3], "--msgbox")
                self.assertIn("All done.", calls[4][4])
            finally:
                app.close()


class EntryTests(unittest.TestCase):
    def test_instructions_and_toolkit_choice(self):
        text = "\n".join(hotkey.instructions())
        self.assertIn("Ctrl+Alt+Space", text)
        self.assertIn("sakura hotkey", text)
        self.assertIn("never edits", text)
        self.assertEqual(hotkey.choose_toolkit("kdialog"), "kdialog")
        self.assertEqual(hotkey.choose_toolkit("qt"), "qt")
        with mock.patch.object(hotkey, "_qt_available", return_value=False), mock.patch.object(hotkey.shutil, "which", return_value="/usr/bin/kdialog"):
            self.assertEqual(hotkey.choose_toolkit("auto"), "kdialog")
        with mock.patch.object(hotkey, "_qt_available", return_value=False), mock.patch.object(hotkey.shutil, "which", return_value=None):
            self.assertEqual(hotkey.choose_toolkit("auto"), "")

    def test_cli_instructions_and_no_display_error(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app = make_app(Path(temp.name), config=unreachable_config())
        self.addCleanup(app.close)
        args = build_parser().parse_args(["hotkey", "--instructions"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(args.func(app, args), 0)
        self.assertIn("System Settings", out.getvalue())
        args = build_parser().parse_args(["hotkey"])
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(args.func(app, args), 1)
            self.assertIn("needs a display", err.getvalue())

    def test_qt_question_dialog_accepts_declines_cancels_and_warns(self):
        try:
            from PyQt6.QtWidgets import QApplication
        except Exception:
            self.skipTest("PyQt6 is not installed")
        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen", "DISPLAY": ":0", "WAYLAND_DISPLAY": ""}):
            qt_app = QApplication.instance() or QApplication([])
            question = test_question()
            warnings = []
            dialog = hotkey.make_qt_question_dialog(question, warn=lambda *args: warnings.append(args))
            confirm = dialog.widgets["confirm"]
            confirm.setCurrentIndex(confirm.findData("true"))
            colour = dialog.widgets["colour"]
            colour.setCurrentIndex(colour.findData("Blue"))
            dialog.widgets["name"].setText("Asha")
            self.assertTrue(dialog.submit())
            self.assertEqual(dialog.answer, {"action": "accept", "content": {"confirm": True, "colour": "Blue", "name": "Asha"}})
            dialog2 = hotkey.make_qt_question_dialog(question, warn=lambda *args: warnings.append(args))
            dialog2.widgets["name"].setText("")
            # confirm is required and defaults to true; the optional name/colour stay blank
            self.assertTrue(dialog2.submit())
            self.assertEqual(dialog2.answer, {"action": "accept", "content": {"confirm": True}})
            dialog3 = hotkey.make_qt_question_dialog(question)
            dialog3.decline()
            self.assertEqual(dialog3.answer, {"action": "decline"})
            dialog4 = hotkey.make_qt_question_dialog(question)
            dialog4.cancel()
            self.assertEqual(dialog4.answer, {"action": "cancel"})
            bad_question = mcp.elicitation_question("notes", "input", {"method": "elicitation/create", "params": {
                "message": "Name?", "requestedSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
            }})
            dialog5 = hotkey.make_qt_question_dialog(bad_question, warn=lambda *args: warnings.append(args))
            self.assertFalse(dialog5.submit())
            self.assertTrue(warnings)
            self.assertEqual(dialog5.answer, {"action": "cancel"})
            for widget in (dialog, dialog2, dialog3, dialog4, dialog5):
                widget.deleteLater()
            qt_app.processEvents()

    def test_qt_window_opens_and_closes_offscreen(self):
        try:
            import PyQt6.QtWidgets  # noqa: F401
        except Exception:
            self.skipTest("PyQt6 is not installed")
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen", "DISPLAY": ":0", "WAYLAND_DISPLAY": ""}):
            folder = Path(folder)
            config = unreachable_config()
            def factory():
                return make_app(folder, config=config)
            with mock.patch.object(hotkey, "_qt_available", return_value=True):
                self.assertEqual(hotkey.run_qt(factory, auto_close_ms=250), 0)


if __name__ == "__main__":
    unittest.main()
