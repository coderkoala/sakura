import os
import struct
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import shelving


def camera(day: str) -> bytes:
    """The smallest JPEG with a date from the camera."""
    exif = struct.pack("<HHII", 0x9003, 2, 20, 44)
    data = b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", 1) + struct.pack("<HHII", 0x8769, 4, 1, 26) + struct.pack("<I", 0) + struct.pack("<H", 1) + exif + struct.pack("<I", 0) + day.encode() + b"\0"
    return b"\xff\xd8\xff\xe1\x00\xffExif\0\0" + data


class ShelvingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "me"
        self.load = self.home / "Downloads"
        self.load.mkdir(parents=True)
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def put(self, name, data=b"x", age=3600, folder=None):
        path = (folder or self.load) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, (time.time() - age,) * 2)
        return path

    def targets(self, source="Downloads"):
        return {old.name: str(new.relative_to(self.home)) for old, new in shelving.plan(source)}

    def do(self, tool, **args):
        first = self.app.executor.execute(tool, args, actor="user", source="cli")
        if first.status != "approval_required":
            return first
        self.app.approvals.approve(first.approval_id, first.args_digest)
        return self.app.executor.execute(tool, args, actor="user", source="cli", approval_id=first.approval_id)

    def test_where_each_belongs(self):
        self.put("DSC1.jpg", camera("2025:03:09 10:11:12"))
        self.put("IMG_20251103_120000.jpg")
        self.put("The.Wire.S01E02.720p.mkv")
        self.put("The.Wire.S01E02.720p.en.srt")
        self.put("Kagbeni.2008.1080p.BluRay.x264.mp4")
        self.put("holiday.mp4")
        self.put("song.flac")
        self.put("invoice.pdf")
        self.put("alone.srt")
        self.assertEqual(self.targets(), {
            "DSC1.jpg": "Pictures/2025-03/DSC1.jpg", "IMG_20251103_120000.jpg": "Pictures/2025-11/IMG_20251103_120000.jpg",
            "The.Wire.S01E02.720p.mkv": "Videos/The Wire/Season 1/The.Wire.S01E02.720p.mkv", "The.Wire.S01E02.720p.en.srt": "Videos/The Wire/Season 1/The.Wire.S01E02.720p.en.srt",
            "Kagbeni.2008.1080p.BluRay.x264.mp4": "Videos/Kagbeni/Kagbeni.2008.1080p.BluRay.x264.mp4", "holiday.mp4": "Videos/holiday.mp4", "song.flac": "Music/song.flac"})

    def test_what_still_runs_or_is_no_file_stays(self):
        self.put("new.mp4", age=5)
        self.put("half.mp4")
        self.put("half.mp4.part")
        self.put("film.mkv.crdownload")
        self.put("empty.mp4", b"")
        (self.load / "link.mp4").symlink_to(self.put("real.txt"))
        self.assertEqual(self.targets(), {})
        self.assertIn("nothing in Downloads", self.do("media.shelve").error)

    def test_photos_of_a_clock_that_was_never_set(self):
        path = self.put("a.jpg", camera("1980:01:01 00:00:00"))
        self.assertEqual(shelving.taken(path).date(), datetime.fromtimestamp(path.stat().st_mtime).date())
        self.assertEqual(shelving.taken(self.put("b.jpg", b"\xff\xd8Exif\0\0II*\0\xff\xff\xff\xff")).year, datetime.fromtimestamp(time.time() - 3600).year)

    def test_moved_and_back(self):
        self.put("IMG_20251103.jpg", b"new")
        self.put("invoice.pdf")
        self.put("IMG_20251103.jpg", b"old", folder=self.home / "Pictures" / "2025-11")
        done = self.do("media.shelve")
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertEqual(done.output["stayed_in_the_folder"], 1)
        shelf = self.home / "Pictures" / "2025-11"
        self.assertEqual(((shelf / "IMG_20251103.jpg").read_bytes(), (shelf / "IMG_20251103 (2).jpg").read_bytes()), (b"old", b"new"))
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual((self.load / "IMG_20251103.jpg").read_bytes(), b"new")

    def test_only_loose_photos_of_the_library(self):
        self.put("a_20250101.jpg", folder=self.home / "Pictures")
        self.put("b_20250101.jpg", folder=self.home / "Pictures" / "Wedding")
        self.put("clip.mp4", folder=self.home / "Pictures")
        self.assertEqual(self.targets("Pictures"), {"a_20250101.jpg": "Pictures/2025-01/a_20250101.jpg"})

    def test_a_library_elsewhere_is_left_alone(self):
        self.put("song.mp3")
        (self.home / "Music").symlink_to(self.tmp)
        self.assertIn("not a plain folder", self.do("media.shelve").error)
        self.assertTrue((self.load / "song.mp3").exists())
