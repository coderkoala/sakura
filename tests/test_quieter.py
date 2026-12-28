"""Music gets quieter while Sakura is spoken to, with a made-up sound server."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from sakura import quieter


class QuieterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.keep = Path(folder.name) / "lowered.json"
        self.streams = {5: ["Elisa", 60000, False], 6: ["pw-play", 65536, False], 7: ["Firefox", 40000, True]}
        self.listening = [{"application.name": "pw-record"}, {"node.name": "sakura_microphone"}]
        for name, value in (("AFTER", 0.05), ("AGAIN", 0.05)):
            patch = mock.patch.object(quieter, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, *argv):
        if argv[0] == "set-sink-input-volume":
            self.streams[int(argv[1])][1] = int(argv[2])
            return ""
        if argv[-1] == "sink-inputs":
            return json.dumps([{"index": index, "corked": corked, "mute": False, "properties": {"application.name": app}, "volume": {"front-left": {"value": loud}, "front-right": {"value": loud}}} for index, (app, loud, corked) in self.streams.items()])
        return json.dumps([{"corked": False, "properties": each} for each in self.listening])

    def loud(self):
        return {app: loud for app, loud, _ in self.streams.values()}

    def until(self, app, loud):
        end = time.monotonic() + 5
        while self.loud().get(app) != loud and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(self.loud().get(app), loud)

    def open(self):
        others = quieter.Others(self.ask, self.keep)
        self.addCleanup(others.close)
        return others

    def test_music_goes_down_and_comes_back(self):
        others = self.open()
        others.lower(60)
        self.until("Elisa", 30000)
        self.assertEqual((self.loud()["pw-play"], self.loud()["Firefox"]), (65536, 40000))  # her own voice, and what is paused
        self.assertTrue(self.keep.exists())
        others.soon()
        self.until("Elisa", 60000)

    def test_it_comes_back_when_she_ends_or_was_killed(self):
        others = self.open()
        others.lower(60)
        self.until("Elisa", 30000)
        note = self.keep.read_text()
        others.close()
        self.assertEqual((self.loud()["Elisa"], self.keep.exists()), (60000, False))
        self.streams[5][1] = 30000  # as a kill leaves it
        self.keep.write_text(note)
        self.open()
        self.until("Elisa", 60000)

    def test_a_program_that_was_closed_meanwhile_does_not_stay_low(self):
        others = self.open()
        others.lower(60)
        self.until("Elisa", 30000)
        del self.streams[5]
        others.soon()
        time.sleep(0.2)
        self.streams[9] = ["Elisa", 30000, False]  # the sound server remembers how it was
        self.until("Elisa", 60000)

    def test_what_the_owner_sets_meanwhile_stays(self):
        others = self.open()
        others.lower(60)
        self.until("Elisa", 30000)
        self.streams[5][1] = 50000
        others.close()
        self.assertEqual(self.loud()["Elisa"], 50000)

    def test_nobody_in_a_call_gets_quieter(self):
        self.listening.append({"application.name": "Zoom"})
        others = self.open()
        others.lower(60)
        time.sleep(0.2)
        self.assertEqual(self.loud()["Elisa"], 60000)

    def test_a_broken_note_does_no_harm(self):
        for text in ("{", "[1, {}]", "{}"):
            self.keep.write_text(text)
            self.assertEqual(self.open()._left, [])


if __name__ == "__main__":
    unittest.main()
