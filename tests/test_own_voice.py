"""How Sakura speaks, changed by saying so, and what is read out by itself."""

import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import own_voice, rules_cli, talk
from sakura.config import load_config
from sakura.ears import SPEED
from sakura.instant import answer_now, find_match
from sakura.rules import tick
from support import make_app
from test_rules import MINUTE, NOW
from test_talk import Mouth, Session


class OwnVoiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = make_app(Path(folder.name).resolve())
        self.addCleanup(self.app.close)
        quiet = mock.patch.dict("os.environ", {"DISPLAY": "", "WAYLAND_DISPLAY": ""})
        quiet.start()
        self.addCleanup(quiet.stop)
        self.mouth, self.session = Mouth(None), Session()
        self.talking = talk.Talk(self.app, self.mouth, aloud=True, tell=lambda who, text: None, decide=lambda payload: self.fail("no screen"), session=self.session)
        self.talking._offered = True

    def kept(self, name):
        return getattr(load_config(self.app.config_file, missing_ok=True), f"voice_{name}")

    def test_what_is_said(self):
        config = SimpleNamespace(voice_speed="normal", voice_voice="bella", voice_reminders="off")
        for text, wanted in (
            ("Speak slower.", ("speed", "slow")), ("Can you speak a bit slower, please?", ("speed", "slow")), ("You're talking too fast.", ("speed", "slow")), ("Talk faster please", ("speed", "fast")),
            ("Speak normally again", ("speed", "normal")), ("Use another voice.", ("voice", "nicole")), ("Change your voice", ("voice", "nicole")), ("Use Emma's voice.", ("voice", "emma")),
            ("Switch to the voice of Sarah", ("voice", "sarah")), ("Read my reminders out loud.", ("reminders", "on")), ("Start reading my reminders out loud", ("reminders", "on")), ("Stop reading my reminders out loud.", ("reminders", "off")),
        ):
            self.assertEqual(own_voice.wanted(text, config), {"setting": wanted[0], "value": wanted[1]}, text)
        for text in ("Read my reminders", "Read the mail out loud", "Slow down the music", "Call Emma", "Use the voice memo", "Speak to Sarah tomorrow", "Read slower news"):
            self.assertIsNone(own_voice.wanted(text, config), text)

    def test_at_once_and_back(self):
        self.assertIn("how fast", self.talking.answer("Speak slower."))
        self.assertEqual((self.kept("speed"), self.mouth.speed), ("slow", SPEED["slow"]))
        self.assertIn("slowest", self.talking.answer("Speak slower."))
        self.mouth.said.clear()
        self.mouth.said.append("Yes.")
        self.assertIn("Undone", self.talking.answer("Undo that."), "it asks first, for something else was said since")
        self.assertEqual((self.kept("speed"), self.mouth.speed), ("normal", SPEED["normal"]))
        self.assertIn("Emma", self.talking.answer("Use Emma's voice."))
        self.assertEqual((self.kept("voice"), self.mouth.voice), ("emma", "emma"))
        self.assertEqual(self.session.asked, [])

    def test_other_settings_stay_and_answers_aloud_cannot_be_switched_on(self):
        path = self.app.config_file
        path.parent.mkdir(parents=True, exist_ok=True)
        before = path.read_text() if path.exists() else ""
        do = lambda **args: self.app.executor.execute("voice.set", args, actor="user", source="deterministic", ctx=self.app.executor.context())  # noqa: E731
        self.assertTrue(do(setting="reminders", value="on").ok)
        self.assertTrue(set(before.splitlines()) <= set(path.read_text().splitlines()) or not before)
        for setting, value in (("reply", "on"), ("name", "eve"), ("voice", "adam"), ("speed", "9")):
            self.assertFalse(do(setting=setting, value=value).ok, (setting, value))
        self.assertEqual(self.kept("reply"), "off")

    def test_what_is_shown_every_day(self):
        match = find_match("what do you show me every morning", self.app.registry.list(), require_ready=True)
        self.assertEqual(match.capability.id, "time.each_day")
        self.assertIn("Nothing is shown", answer_now(self.app, "What do you show me every morning?").answer)
        self.assertIn("read my reminders out loud", self.talking.answer("Every morning at eight tell me my tasks and what is due."))
        self.assertIn("your tasks and what is due", answer_now(self.app, "What do you show me every morning?").answer)
        self.assertEqual(self.session.asked, [])

    def shown(self, reminders):
        self.app.config = replace(self.app.config, voice_reminders=reminders)
        self.app.records.add("task", "Call the plumber")
        self.app.executor.execute("time.every", {"wants": ["tasks", "what is due"], "at": "13:00", "days": "day"}, actor="user", source="deterministic")
        with mock.patch.object(self.app.jobs, "read_apart") as read:
            for later in (0, 60, 61):
                tick(self.app, NOW + later * MINUTE)
        return [call.args[0] for call in read.call_args_list if call.args[0]]

    def read(self, numbers, locked=False):
        with mock.patch.object(rules_cli, "read_out") as out, mock.patch.object(rules_cli, "locked", return_value=locked):
            rules_cli._read_notes(self.app, numbers)
        return [call.args[1] for call in out.call_args_list]

    def test_read_out_once_in_one_go(self):
        asked = self.shown("on")
        self.assertEqual([len(each) for each in asked], [2])
        numbers = ",".join(map(str, asked[0]))
        said = self.read(numbers)
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], "^Your tasks: .*Call the plumber.* What is due: Nothing is due")
        self.assertEqual(self.read(numbers, locked=True), [])
        with mock.patch.object(rules_cli, "off_limits", return_value="plumber"):
            self.assertNotIn("plumber", self.read(numbers)[0])

    def test_not_read_out_when_it_is_off(self):
        self.assertEqual(self.shown("off"), [])
        self.assertEqual(self.read("1,2"), [])

    def test_only_numbers_are_on_the_command_line(self):
        ran = mock.Mock(return_value=SimpleNamespace(returncode=0))
        with mock.patch("sakura.jobs.run_process", ran), mock.patch("sakura.jobs.shutil.which", return_value="/usr/bin/systemd-run"):
            with mock.patch.dict(os.environ, {"SAKURA_SYSTEMD_RUN": "1"}):
                self.assertTrue(self.app.jobs.read_apart([3, 4]))
                self.assertFalse(self.app.jobs.read_apart([]))
            with mock.patch.dict(os.environ, {"SAKURA_SYSTEMD_RUN": "0"}):
                self.assertFalse(self.app.jobs.read_apart([3]))
        self.assertEqual([call.args[0][-3:] for call in ran.call_args_list], [["remind", "--read", "3,4"]])


if __name__ == "__main__":
    unittest.main()
