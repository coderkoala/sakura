import json
import re
from pathlib import Path

from library_case import LibraryCase


class WindowTests(LibraryCase):
    """A made-up window manager that understands the few things the scripts say."""

    def setUp(self):
        super().setUp()
        self.computer["windows"] = [
            {"program": "org.kde.konsole", "id": "{1}", "front": True, "minimized": False, "maximized": False},
            {"program": "firefox_firefox", "id": "{2}", "front": False, "minimized": True, "maximized": False},
        ]
        self.computer["asks_to_save"] = False
        self.scripts, self.log = [], []
        self.programs.update(qdbus6=self.qdbus6, journalctl=lambda *said: "\n".join(self.log))

    def qdbus6(self, _service, path, member, *said):
        if member.endswith(".loadScript"):
            self.scripts.append(Path(said[0]).read_text())
            return str(len(self.scripts) - 1)
        if member.endswith("Script.run"):
            text = self.scripts[int(path.removeprefix("/Scripting/Script"))]
            if target := re.search(r'internalId\) === "(.+?)"\) \{ (.+?) \}\n', text):
                window = next(each for each in self.computer["windows"] if each["id"] == target[1])
                does = target[2]
                if "closeWindow" in does and not self.computer["asks_to_save"]:
                    self.computer["windows"] = [each for each in self.computer["windows"] if each is not window]
                if match := re.search(r"minimized = (\w+)", does):
                    window["minimized"] = match[1] == "true"
                if match := re.search(r"setMaximize\((\w+)", does):
                    window["maximized"] = match[1] == "true"
                if "activeWindow" in does:
                    for each in self.computer["windows"]:
                        each["front"] = each is window
            mark = json.loads(re.search(r"const MARK = (.+);", text)[1])
            self.log.append("js: " + mark + json.dumps(self.computer["windows"]))
        return "true"

    def test_what_is_open(self):
        self.assertEqual([each["program"] for each in self.looks("windows.list")["windows"]], ["konsole", "firefox"])
        self.assertNotIn("caption", " ".join(self.scripts))  # titles would end up in the log of the session

    def test_arranging(self):
        self.assertEqual(self.preview("windows.arrange", action="show", program="Firefox"), "show the window of firefox")
        self.changes("windows.arrange", action="show", program="firefox")
        self.changes("windows.arrange", action="maximize")  # the one in front now
        self.assertTrue(self.computer["windows"][1]["maximized"])
        self.changes("windows.arrange", action="restore", program="firefox")
        self.changes("windows.arrange", action="minimize", program="konsole")
        self.assertIn("Open: firefox, konsole", self.fails("windows.arrange", action="show", program="blender"))

    def test_a_name_with_a_hyphen(self):
        self.computer["windows"][1]["program"] = "google-chrome"
        for said in ("google-chrome", "Google Chrome", "chrome"):
            self.assertEqual(self.preview("windows.arrange", action="show", program=said), "show the window of google-chrome")

    def test_closing(self):
        self.changes("windows.close", program="firefox")
        self.computer["asks_to_save"] = True
        self.assertIn("still open", self.fails("windows.close", program="konsole"))

    def test_a_yes_by_voice_is_not_enough_to_close(self):
        from sakura.gateway_render import undoable

        for id, args, by_voice in (("windows.close", {"program": "firefox"}, False), ("windows.arrange", {"action": "minimize"}, True)):
            asked = self.run_as("model", id, args)
            self.assertIs(undoable(self.app, asked.approval_id), by_voice)
