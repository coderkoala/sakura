"""Many files with one yes, a part of a film, and a sentence instead of a command."""

import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from photo_maker import photo
from support import make_app

from sakura import batches
from sakura.capabilities import CapabilityError
from sakura.said import occasion_meant


class BatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "home"
        self.pictures = self.home / "Pictures"
        self.pictures.mkdir(parents=True)
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(Path(folder.name).resolve())
        self.addCleanup(self.app.close)
        for name, when in (("b.jpg", "2026:12:25 19:00:00"), ("a.jpg", "2026:12:25 20:30:00"), ("c.jpg", "2026:03:14 10:00:00")):
            photo(self.pictures / name, when)

    def names(self):
        return sorted(each.name for each in self.pictures.iterdir())

    def do(self, tool, **args):
        return self.app.executor.execute(tool, args, interactive_approver=lambda payload: True)

    def test_one_yes_for_all_and_one_undo(self):
        asked = {"folder": str(self.pictures), "name": "DAY Christmas NUMBER", "since": "2026-12"}
        waits = self.app.executor.execute("files.rename_all", asked, actor="model", source="model", ctx=self.app.executor.context())
        self.assertEqual(waits.status, "approval_required", waits.error)
        self.assertEqual(batches._rename_preview(asked, self.app.executor.context())["names"], ["b.jpg -> 2026-12-25 Christmas 01.jpg", "a.jpg -> 2026-12-25 Christmas 02.jpg"])
        done = self.do("files.rename_all", **asked)
        self.assertEqual((done.status, self.names()), ("succeeded", ["2026-12-25 Christmas 01.jpg", "2026-12-25 Christmas 02.jpg", "c.jpg"]), done.error)
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual(self.names(), ["a.jpg", "b.jpg", "c.jpg"])

    def test_nothing_is_overwritten(self):
        (self.pictures / "2026-12-25.jpg").write_text("mine")
        (self.pictures / ".hidden.jpg").write_text("x")
        (self.pictures / "link.jpg").symlink_to(self.pictures / "c.jpg")
        done = self.do("files.rename_all", folder=str(self.pictures), name="DAY", only="?.jpg")
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertEqual((self.pictures / "2026-12-25.jpg").read_text(), "mine")
        self.assertEqual(self.names(), [".hidden.jpg", "2026-03-14.jpg", "2026-12-25 (2).jpg", "2026-12-25 (3).jpg", "2026-12-25.jpg", "link.jpg"])

    def test_the_days_of_an_occasion(self):
        for text, today, days in (("Rename my Christmas photos", date(2026, 12, 31), ("2026-12-24", "2026-12-26")), ("the Christmas pictures", date(2026, 12, 1), ("2025-12-24", "2025-12-26")), ("photos from New Year's Eve 2025", date(2026, 12, 31), ("2025-12-31", "2026-01-01")),
                                  ("our Easter photos", date(2026, 12, 31), ("2026-04-03", "2026-04-06"))):
            said = occasion_meant(text, today)
            self.assertTrue(all(each in said for each in days), f"{text}: {said}")
        for text in ("Merry Christmas!", "photos of the easterly wind", "Rename my photos"):
            self.assertEqual(occasion_meant(text, date(2026, 12, 31)), "", text)

    def test_wrong_patterns(self):
        for args in ({"name": "../NUMBER"}, {"name": ".NUMBER"}, {"name": "{home} NUMBER"}, {"name": "Christmas"}, {"name": "NUMBER", "since": "yesterday"}, {"name": "NUMBER", "only": "*.png"}, {"name": "OLDNAME"}, {"name": "NUMBER", "folder": str(self.pictures / "none")}):
            with self.subTest(args), self.assertRaises(CapabilityError):
                batches.renames({"folder": str(self.pictures), **args}, None)
        hidden = self.home / ".config/app"
        photo(hidden / "a.jpg", "2026:12:25 19:00:00")
        for place in (hidden, Path("/etc")):
            with self.assertRaises(CapabilityError):
                batches.renames({"folder": str(place), "name": "NUMBER"}, None)

    def test_times_in_a_film(self):
        self.assertEqual([batches.seconds(each) for each in ("12", "1:30", "1:02:03.5")], [12, 90, 3723.5])
        for wrong in ("-3", "1:", "a", "3; rm", ""):
            with self.assertRaises(CapabilityError):
                batches.seconds(wrong)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is not there")
    def test_a_part_of_a_recording(self):
        song = self.home / "Music/song.wav"
        song.parent.mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=6", str(song)], check=True, stdin=subprocess.DEVNULL)
        before = song.read_bytes()
        for args, long in (({"start": "2"}, 4.0), ({"end": "1.5"}, 1.5), ({"start": "1", "end": "0:03"}, 2.0)):
            done = self.do("media.cut", path=str(song), **args)
            self.assertEqual((done.status, done.output["seconds"]), ("succeeded", long), done.error)
        self.assertEqual((sorted(each.name for each in song.parent.iterdir()), song.read_bytes()), (["song cut 2.wav", "song cut 3.wav", "song cut.wav", "song.wav"], before))
        for args in ({"start": "7"}, {}, {"start": "3", "end": "2"}):
            with self.assertRaises(CapabilityError):
                batches._part({"path": str(song), **args}, self.app.executor.context())

    def test_a_sentence_is_a_question(self):
        from sakura import cli

        with mock.patch.object(cli, "_run_dispatch", return_value=0) as asked, mock.patch.object(cli, "_open_app"):
            self.assertEqual(cli.main(["what is 12 * 7?"]), 0)
        self.assertEqual(asked.call_args.args[1], ["?", "what is 12 * 7?"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["statsu"])


if __name__ == "__main__":
    unittest.main()
