"""Playing songs from the music folder, with a made-up player."""

import json
from pathlib import Path
from unittest import mock

from library_case import LibraryCase

from sakura import music
from sakura.capabilities import CapabilityError

TAGS = {"a1.mp3": ("Yellow", "Coldplay", "Parachutes"), "a2.mp3": ("Sparks", "Coldplay", "Parachutes"), "a1.wav": ("Yellow", "Coldplay", "Parachutes")}


class MusicTests(LibraryCase):
    def setUp(self):
        super().setUp()
        for name in ("Ani Choying - Phoolko Aankhama.mp3", "Folk Band/Old Songs/03 Resham Firiri.ogg", "a1.mp3", "a2.mp3", "cover.jpg", ".hidden.mp3"):
            (self.home / "Music" / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / "Music" / name).write_text("x")
        self.computer.update(state="Stopped", list=[], open=False, started=0, cold=False)
        self.programs.update(busctl=self.busctl, ffprobe=self.ffprobe, gio=lambda *said: "")
        for patch in (mock.patch.object(music, "_start", self.launch), mock.patch.object(music, "_by_kind", return_value=[("/a/elisa.desktop", "Elisa")]), mock.patch.object(music, "_inside", {})):
            patch.start()
            self.addCleanup(patch.stop)

    def launch(self, ctx, words, name):
        self.computer["started"] += 1
        self.computer["open"] = True
        if not (self.computer["cold"] and self.computer["started"] == 1):
            self.computer["list"] = Path(words[-1]).read_text().splitlines()[1:]

    def ffprobe(self, *said):
        title, by, album = TAGS.get(Path(said[-1]).name, ("", "", ""))
        return json.dumps({"format": {"duration": "300.5", "tags": {"TITLE": title, "ARTIST": by, "album": album}}})

    def busctl(self, *said):
        if said[-1] == "list":
            return json.dumps([{"name": "org.mpris.MediaPlayer2.elisa"}] if self.computer["open"] else [])
        if said[-1] == "PlaybackStatus":
            return json.dumps({"data": self.computer["state"]})
        if said[-1] == "Metadata":
            return json.dumps({"data": {"xesam:url": {"data": Path(self.computer["list"][0]).as_uri()}, "xesam:title": {"data": "T"}} if self.computer["list"] else {}})
        if said[-1] == "Play" and self.computer["list"]:
            self.computer["state"] = "Playing"
        return ""

    def found(self, what):
        return sorted(each.title for each in music.find(self.app.executor.context(), what))

    def test_which_songs_are_meant(self):
        for what, titles in (
            ("yellow", ["Yellow"]), ("Yellow by Coldplay", ["Yellow"]), ("yellow by cold play", ["Yellow"]), ("something by Coldplay", ["Sparks", "Yellow"]), ("songs by coldplay", ["Sparks", "Yellow"]), ("Coldplay", ["Sparks", "Yellow"]),
            ("the album Parachutes", ["Sparks", "Yellow"]), ("resham firiri", ["Resham Firiri"]), ("Folk Band", ["Resham Firiri"]), ("phulko ankhama", ["Phoolko Aankhama"]), ("the song Sparks", ["Sparks"]),
        ):
            with self.subTest(what):
                self.assertEqual(self.found(what), titles)
        self.assertEqual(len(self.found("some music")), 4)
        self.assertEqual(len(self.found(None)), 4)
        for what in ("chess", "Yellow by Shakira", "the news"):
            with self.subTest(what), self.assertRaisesRegex(CapabilityError, "no song in Music fits"):
                self.found(what)

    def test_it_plays_and_looks_whether_it_does(self):
        self.assertEqual(self.preview("player.play", what="yellow by coldplay"), "play Yellow by Coldplay")
        self.changes("player.play", what="Coldplay")
        self.assertEqual([Path(each).name for each in self.computer["list"]], ["a1.mp3", "a2.mp3"])

    def test_music_for_a_length_of_time(self):
        for what, found in (("half an hour of music", ("music", 30)), ("Coldplay for 40 minutes", ("Coldplay", 40)), ("two hours of songs by Coldplay", ("songs by Coldplay", 120)), ("one and a half hours of music", ("music", 90)),
                            ("music for an hour", ("music", 60)), ("Yellow", ("Yellow", 0)), (None, (None, 0))):
            with self.subTest(what):
                self.assertEqual(music.how_long({"what": what}), found)
        (self.home / "Music/10 minutes of rain.mp3").write_text("x")
        self.assertEqual(music.how_long({"what": "10 minutes of rain"}), ("10 minutes of rain", 0))
        self.assertEqual(self.preview("player.play", what="ten minutes of music"), "play about 10 minutes from the 5 songs in Music, mixed")
        self.changes("player.play", what="ten minutes of music")
        self.assertEqual(len(self.computer["list"]), 2)
        self.computer.update(state="Stopped", list=[])
        self.changes("player.play", what="Coldplay", minutes=5)
        self.assertEqual(len(self.computer["list"]), 1)
        self.assertIn("the time is up", music.told({"count": 2, "minutes": 10, "first": "Yellow"}))

    def test_a_player_that_forgets_the_list_at_its_start_gets_it_again(self):
        self.computer["cold"] = True
        self.changes("player.play", what="Sparks")
        self.assertGreater(self.computer["started"], 1)

    def test_what_is_there_and_how_long_it_lasts(self):
        done = self.app.executor.execute("player.songs", {"what": "Coldplay"})
        self.assertEqual((done.status, done.output["count"], done.output["minutes"]), ("succeeded", 2, 10), done.error)
        self.assertEqual({(each["title"], each["by"], each["length"]) for each in done.output["songs"]}, {("Yellow", "Coldplay", "5:00"), ("Sparks", "Coldplay", "5:00")})
        self.assertIn("- Yellow by Coldplay, 5:00", music._listed_lines(done.output))
        self.assertEqual([music.lasts(each) for each in (9, 61, 3725)], ["0:09", "1:01", "1:02:05"])

    def test_a_playlist(self):
        asked = {"name": "Rainy evening", "songs": ["Sparks", "Coldplay"]}
        (self.home / "Music/a1.wav").write_text("x")  # Yellow once more, in another format
        waits = self.app.executor.execute("player.playlist", asked, actor="model", source="model", ctx=self.app.executor.context())
        self.assertEqual(waits.status, "approval_required", waits.error)
        self.assertFalse((self.home / "Music/Rainy evening.m3u8").exists())
        done = self.app.executor.execute("player.playlist", asked, interactive_approver=lambda payload: True)
        self.assertEqual((done.status, done.output["count"]), ("succeeded", 2), done.error)
        self.assertEqual((self.home / "Music/Rainy evening.m3u8").read_text().splitlines(), ["#EXTM3U", "#EXTINF:300,Coldplay - Sparks", "a2.mp3", "#EXTINF:300,Coldplay - Yellow", "a1.mp3"])
        for wrong in (asked, {"name": "../..", "songs": ["Sparks"]}, {"name": "x", "songs": ["Nothing like it"]}):  # it is there already, no name, no song
            with self.assertRaises(CapabilityError):
                music._write_playlist(self.app.executor.context(), wrong)
