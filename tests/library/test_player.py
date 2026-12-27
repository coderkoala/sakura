import json

from library_case import LibraryCase

SONGS = [("One", "A"), ("Two", "B")]


class PlayerTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer.update(state="Paused", at=0, open=True)
        self.programs["busctl"] = self.busctl

    def busctl(self, *said):
        if said[-1] == "list":
            names = [":1.3", "org.freedesktop.Notifications", *(["org.mpris.MediaPlayer2.vlc.instance7"] if self.computer["open"] else [])]
            return json.dumps([{"name": each} for each in names])
        if said[-1] == "PlaybackStatus":
            return json.dumps({"type": "s", "data": self.computer["state"]})
        if said[-1] == "Metadata":
            title, by = SONGS[self.computer["at"]]
            return json.dumps({"type": "a{sv}", "data": {"xesam:title": {"type": "s", "data": title}, "xesam:artist": {"type": "as", "data": [by]}, "mpris:trackid": {"type": "o", "data": f"/{title}"}}})
        if said[-1] in ("Play", "Pause"):
            self.computer["state"] = {"Play": "Playing", "Pause": "Paused"}[said[-1]]
        elif said[-1] in ("Next", "Previous"):
            self.computer["at"] = min(1, self.computer["at"] + 1) if said[-1] == "Next" else max(0, self.computer["at"] - 1)
        return ""

    def test_what_plays(self):
        self.assertEqual(self.looks("player.now")["players"], [{"program": "vlc", "state": "paused", "title": "One", "by": "A", "track": "/One"}])
        self.computer["open"] = False
        self.assertEqual(self.run_as("model", "player.now", {}).output, {"players": []})
        self.assertEqual(self.fails("player.control", action="play"), "nothing is open that plays music or videos")

    def test_it_plays_pauses_and_skips(self):
        self.assertEqual(self.preview("player.control", action="play"), "play. Now: One by A, paused, in vlc")
        self.changes("player.control", action="play")
        self.changes("player.control", action="pause")
        self.changes("player.control", action="next")
        self.changes("player.control", action="previous")
        self.assertIn("One", self.preview("player.control", action="next"))
