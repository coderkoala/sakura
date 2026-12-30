"""Windows and the computer itself, as somebody asks for them. No real window is touched here."""

from __future__ import annotations

import re
import unittest
from datetime import datetime
from unittest import mock

from sakura import atdesk, kit, windows
from tests.test_talk import Session, TalkCase

NOW = datetime(2026, 12, 30, 20, 30)


class SaidTests(unittest.TestCase):
    def test_windows(self):
        for text, wanted in (("Switch to the terminal", ("show", "terminal")), ("go back to the browser", ("show", "browser")), ("show me the firefox window", ("show", "firefox")), ("Minimize Firefox.", ("minimize", "Firefox")), ("hide this window", ("minimize", "")),
                             ("make this full screen", ("maximize", "")), ("Quit Spotify, please", ("close", "Spotify")), ("close this window", ("close", "")), ("bring up the file manager", ("show", "file manager"))):
            with self.subTest(text):
                self.assertEqual(atdesk.window(text), wanted)
        for text in ("close the door", "close it", "go to sleep", "switch to dark mode", "switch to Nepali", "show me firefox", "close all windows", "exit", "close your eyes", "hide the file"):
            with self.subTest(text):
                self.assertIsNone(atdesk.window(text))

    def test_shutting_down(self):
        for text, wanted in (("Shut down the computer at eleven", ("shut_down", 150)), ("shut down", ("shut_down", 1)), ("turn the computer off at 11 p.m.", ("shut_down", 150)), ("shut down at midnight", ("shut_down", 210)), ("restart the computer in ten minutes", ("restart", 10)), ("shut down at seven in the morning", ("shut_down", 630))):
            with self.subTest(text):
                self.assertEqual(atdesk.off(text, NOW), wanted)
        for text in ("restart the music", "shut down the server", "turn off the light", "restart the timer", "shut down at some point", "the computer shut down", "shut down in three days"):
            with self.subTest(text):
                self.assertIsNone(atdesk.off(text, NOW))


class DoneTests(TalkCase):
    def setUp(self):
        super().setUp()
        self.open = [{"program": "konsole", "id": "{1}", "front": True, "minimized": False, "maximized": False}, {"program": "firefox", "id": "{2}", "front": False, "minimized": True, "maximized": False}]

        def script(_ctx, body):
            if target := re.search(r'=== "(.+?)"[)] [{] (.+?) [}]', body):
                window = next(each for each in self.open if each["id"] == target[1])
                if "closeWindow" in target[2]:
                    self.open.remove(window)
                window["minimized"] = "minimized = true" in target[2]
                if "activeWindow" in target[2]:
                    for each in self.open:
                        each["front"] = each is window
            return [dict(each) for each in self.open]

        for each in (mock.patch.object(windows, "script", script), mock.patch.object(kit, "wait", lambda ctx, done, seconds: done()), mock.patch.object(kit, "tool_available", lambda name, env: True)):
            each.start()
            self.addCleanup(each.stop)

    def names(self):
        return [each["program"] for each in self.open]

    def test_shown_at_once_and_closed_after_a_yes_on_the_screen(self):
        talking = self.talk("Yes.", session=None)
        self.assertEqual(talking.answer("Switch to the browser."), "Firefox is in front.")
        self.assertTrue(self.open[1]["front"])
        self.assertEqual(talking.answer("Minimize the terminal."), "Konsole is out of the way.")
        self.assertEqual(self.on_screen, [])
        self.assertEqual(talking.answer("Close Firefox."), "I left it as it is.")  # a spoken yes is not enough for what cannot be undone
        self.assertEqual((self.on_screen, self.names()), (["windows.close"], ["konsole", "firefox"]))
        asked = []
        talking.decide = lambda payload: asked.append(payload) or True
        self.assertEqual(talking.answer("Close Firefox."), "Firefox is closed.")
        self.assertEqual(self.names(), ["konsole"])
        self.assertEqual(asked[0]["args"], {"program": "firefox"})

    def test_a_program_that_is_not_open_is_started(self):
        talking = self.talk(session=Session())
        with mock.patch.object(talking, "_open", return_value="Kate is starting.") as start:
            self.assertEqual(talking.answer("Switch to Kate."), "Kate is starting.")
            talking.answer("Go to the kitchen.")
        self.assertEqual([each.args[0] for each in start.call_args_list if each.args[0].startswith("open")], ["open Kate"])

    def test_what_is_no_window(self):
        talking = self.talk(session=Session())
        for text in ("Close the deal.", "Go to the kitchen.", "Minimize the risk."):
            talking.answer(text)
        self.assertEqual(len(talking.session.asked), 3)
        self.assertEqual(self.names(), ["konsole", "firefox"])

    def test_no_shutdown_without_a_yes_on_the_screen(self):
        talking = self.talk("Yes.")
        with mock.patch("sakura.away._off", side_effect=AssertionError("nobody said yes")):
            self.assertEqual(talking.answer("Shut down the computer in ten minutes."), "I left it as it is.")
        self.assertEqual(self.on_screen, ["power.off"])
        talking.decide = lambda payload: True
        with mock.patch.object(talking.session, "take_up", return_value=mock.Mock(status="succeeded", answer="x")) as take_up:
            talking.answer("Shut down the computer in ten minutes.")
        self.assertRegex(take_up.call_args.args[3], "^The computer .* in 10 minutes. To stop it, say: cancel the shutdown")


if __name__ == "__main__":
    unittest.main()
