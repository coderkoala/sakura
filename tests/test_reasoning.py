"""Reasoning display modes, effort override, ?reasoning and the Ctrl+O panel."""

import os
import re
import tempfile
import time
import unittest
from io import StringIO
from pathlib import Path

from support import make_app, make_config
from test_conversation import Model, answer
from test_streaming import text_events
from test_terminal import Terminal

from sakura import reasoning
from sakura.config import ConfigError, config_from_dict
from sakura.egress import FakeModel
from sakura.namespace import route_argv
from sakura.terminal import AskView, Theme


class TempCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)


class ConfigTests(unittest.TestCase):
    def test_defaults_are_control_o_on_and_summary_display(self):
        default = config_from_dict({})
        self.assertEqual((default.gateway_reasoning, default.gateway_control_o), ("summary", True))
        self.assertEqual(default.assistant_reasoning_effort, "default")
        data = default.to_dict()
        self.assertEqual(data["gateway"]["reasoning"], "summary")
        self.assertIs(data["gateway"]["control_o"], True)
        self.assertEqual(data["assistant"]["reasoning_effort"], "default")
        custom = config_from_dict(
            {"gateway": {"reasoning": "full", "control_o": False}, "assistant": {"reasoning_effort": "high"}}
        )
        self.assertEqual((custom.gateway_reasoning, custom.gateway_control_o, custom.assistant_reasoning_effort), ("full", False, "high"))
        for bad in (
            {"gateway": {"reasoning": "verbose"}},
            {"gateway": {"control_o": "yes"}},
            {"assistant": {"reasoning_effort": "extreme"}},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    config_from_dict(bad)


class SettingsTests(TempCase):
    def app(self, **sections):
        model = FakeModel([{"content": "ok"}])
        model.__enter__()
        self.addCleanup(model.__exit__)
        settings = make_config(model.url).to_dict()
        settings.update(sections)
        app = make_app(self.tmp, config=config_from_dict(settings))
        self.addCleanup(app.close)
        return app, model

    def test_defaults_state_commands_and_routes(self):
        app, _model = self.app()
        self.assertEqual(reasoning.display_name(app.db, app.config), "summary")
        self.assertEqual(reasoning.effort_name(app.db, app.config), "default")
        self.assertIsNone(reasoning.request_extra(app.db, app.config))
        lines, ok = reasoning.command_lines(app, "")
        self.assertTrue(ok)
        text = "\n".join(lines)
        self.assertIn("Reasoning display: summary", text)
        self.assertIn("Reasoning effort: default", text)
        self.assertIn("enabled: true", text)

        lines, ok = reasoning.command_lines(app, "display full")
        self.assertTrue(ok)
        self.assertIn("Reasoning display: full", "\n".join(lines))
        self.assertEqual(reasoning.display_name(app.db, app.config), "full")
        lines, ok = reasoning.command_lines(app, "effort high")
        self.assertTrue(ok)
        self.assertEqual(reasoning.effort_name(app.db, app.config), "high")
        self.assertEqual(reasoning.request_extra(app.db, app.config), {"reasoning_effort": "high"})

        lines, ok = reasoning.command_lines(app, "toggle")
        self.assertTrue(ok)
        self.assertEqual(reasoning.display_name(app.db, app.config), "off")
        lines, ok = reasoning.command_lines(app, "toggle")
        self.assertEqual(reasoning.display_name(app.db, app.config), "summary")
        lines, ok = reasoning.command_lines(app, "toggle")
        self.assertEqual(reasoning.display_name(app.db, app.config), "full")

        lines, ok = reasoning.command_lines(app, "reset")
        self.assertTrue(ok)
        self.assertEqual(reasoning.display_name(app.db, app.config), "summary")
        self.assertEqual(reasoning.effort_name(app.db, app.config), "default")
        self.assertIsNone(reasoning.request_extra(app.db, app.config))

        lines, ok = reasoning.command_lines(app, "display verbose")
        self.assertFalse(ok)
        self.assertIn("error:", "\n".join(lines))
        lines, ok = reasoning.command_lines(app, "effort extreme")
        self.assertFalse(ok)
        route = route_argv(["?reasoning", "display", "full"])
        self.assertEqual((route.kind, route.text), ("reasoning", "display full"))

    def test_config_defaults_and_session_override(self):
        app, _model = self.app(
            gateway={"reasoning": "off", "control_o": False},
            assistant={"reasoning_effort": "medium"},
        )
        self.assertEqual(reasoning.display_name(app.db, app.config), "off")
        self.assertEqual(reasoning.effort_name(app.db, app.config), "medium")
        self.assertEqual(reasoning.display_source(app.db, app.config), "config")
        reasoning.set_display(app.db, "full")
        reasoning.set_effort(app.db, "low")
        self.assertEqual(reasoning.display_name(app.db, app.config), "full")
        self.assertEqual(reasoning.display_source(app.db, app.config), "session")
        self.assertEqual(reasoning.request_extra(app.db, app.config), {"reasoning_effort": "low"})
        reasoning.reset(app.db)
        self.assertEqual(reasoning.display_name(app.db, app.config), "off")
        self.assertEqual(reasoning.effort_name(app.db, app.config), "medium")

    def test_planner_sends_effort_override_and_default_keeps_provider_extra(self):
        model = FakeModel([{"content": "one"}, {"content": "two"}, {"content": "three"}])
        model.__enter__()
        self.addCleanup(model.__exit__)
        settings = make_config(model.url).to_dict()
        settings["models"]["providers"]["fake"]["extra_body"] = {"reasoning_effort": "low"}
        app = make_app(self.tmp, config=config_from_dict(settings))
        self.addCleanup(app.close)
        self.assertEqual(app.planner.ask("hello", stream=False).status, "succeeded")
        self.assertEqual(model.requests[0].get("reasoning_effort"), "low")
        reasoning.set_effort(app.db, "high")
        self.assertEqual(app.planner.ask("hello again", stream=False).status, "succeeded")
        self.assertEqual(model.requests[1].get("reasoning_effort"), "high")
        reasoning.set_effort(app.db, "none")
        self.assertEqual(app.planner.ask("and again", stream=False).status, "succeeded")
        self.assertEqual(model.requests[2].get("reasoning_effort"), "none")


class AskViewTests(unittest.TestCase):
    def test_full_mode_streams_thoughts_cleaned_and_off_hides_them(self):
        thought = "Let me check \x1b[2J carefully.\nSecond line"
        full_out = StringIO()
        full = AskView(full_out, Theme(False), 80, reasoning_mode="full")
        full.on_event("model", {"asleep": False})
        full.on_event("thinking", {"text": thought})
        full.on_event("thinking", {"text": " then done."})
        full.on_text("The answer.\n")
        text = full_out.getvalue()
        self.assertIn("┊ Let me check \ufffd[2J carefully.", text)
        self.assertIn("\n┊ Second line then done.\n\nThe answer.", text)
        self.assertIn("The answer.", text)
        self.assertNotIn("\x1b[2J", text)

        off_out = StringIO()
        off = AskView(off_out, Theme(False), 80, reasoning_mode="off")
        off.on_event("thinking", {"text": "Hidden thought"})
        off.on_text("Only the answer.\n")
        self.assertNotIn("Hidden thought", off_out.getvalue())
        self.assertNotIn("Hidden thought", off.status._thoughts)
        self.assertIn("Only the answer.", off_out.getvalue())
        off.status.clear()

        summary_out = StringIO()
        summary = AskView(summary_out, Theme(False), 80, reasoning_mode="summary")
        summary.on_event("thinking", {"text": "One summarizing sentence."})
        self.assertIn("One summarizing sentence.", summary.status._thoughts)
        self.assertNotIn("One summarizing sentence.", summary_out.getvalue())


    def test_a_thought_looks_unlike_the_answer(self):
        out = StringIO()
        view = AskView(out, Theme(True), 30, reasoning_mode="full")
        for chunk in ("The owner wants the pri", "ce of gold in Kathmandu today."):
            view.on_event("thinking", {"text": chunk})
        view.on_text("Gold costs more.\n")
        view.markdown.close()
        raw = out.getvalue()
        self.assertIn("\x1b[2;3m┊ The\x1b[0m", raw)
        plain = re.sub(r"\x1b\[[0-9;]*[mK]", "", raw).split("\n")
        self.assertEqual(plain[:4], ["┊ The owner wants the price of", "┊ gold in Kathmandu today.", "", "Gold costs more."])


class ControlOPtyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()

    def open(self, reply, **kwargs):
        model = Model(reply)
        self.addCleanup(model.close)
        terminal = Terminal(self.tmp, model.base_url, **kwargs)
        self.addCleanup(terminal.close)
        return terminal, model

    @staticmethod
    def reasoning_reply(*, thought="Secret live reasoning.\n", text="visible answer"):
        events = [
            (0.0, {"choices": [{"delta": {"reasoning_content": thought}, "finish_reason": None}]}),
            *text_events([text]),
        ]
        return events

    def test_control_o_panel_toggles_display_and_effort(self):
        terminal, model = self.open(lambda body, n: self.reasoning_reply(thought=f"Secret reasoning {n}.\n", text=f"answer {n}"))
        terminal.expect("sakura>")
        self.assertIn("Ctrl+O reasoning", terminal.raw)
        terminal.send("\x0f")
        time.sleep(0.25)
        terminal.read(0.2)
        self.assertIn("Reasoning settings (Ctrl+O)", terminal.raw)
        self.assertIn("display: summary", terminal.raw)
        terminal.send("d")
        terminal.expect("sakura>")
        self.assertIn("Reasoning display: full", terminal.raw)
        shown = terminal.say("think aloud")
        self.assertIn("Secret reasoning 1.", shown)
        self.assertIn("answer 1", shown)
        self.assertIn("┊ Secret", shown)

        terminal.send("\x0f")
        time.sleep(0.25)
        terminal.read(0.2)
        terminal.send("d")
        terminal.expect("sakura>")
        self.assertIn("Reasoning display: off", terminal.raw)
        before = len(terminal.raw)
        terminal.say("do not show thoughts")
        shown = terminal.raw[before:]
        self.assertIn("answer 2", shown)
        self.assertNotIn("Secret reasoning 2", shown)

        terminal.send("\x0f")
        time.sleep(0.25)
        terminal.read(0.2)
        terminal.send("e")
        terminal.expect("sakura>")
        self.assertIn("Reasoning effort: none", terminal.raw)
        terminal.say("effort check")
        self.assertEqual(model.requests[-1].get("reasoning_effort"), "none")

    def test_control_o_preserves_typed_text_and_can_be_disabled(self):
        terminal, model = self.open(lambda body, n: answer(f"done {n}"))
        terminal.expect("sakura>")
        terminal.send("half typed")
        time.sleep(0.15)
        terminal.send("\x0f")
        time.sleep(0.25)
        terminal.read(0.2)
        terminal.send("d")
        terminal.expect("sakura> half typed")
        terminal.send("\r")
        terminal.expect("sakura>")
        self.assertIn("half typed", model.requests[-1]["messages"][-1]["content"])

        off_terminal, _ = self.open(lambda body, n: answer("ok"), gateway={"control_o": False})
        off_terminal.expect("sakura>")
        off_terminal.send("\x0f")
        time.sleep(0.25)
        off_terminal.read(0.2)
        self.assertNotIn("Reasoning settings (Ctrl+O)", off_terminal.raw)


if __name__ == "__main__":
    unittest.main()
