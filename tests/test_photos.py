"""Photos by day, place and person, and albums that do not tell where somebody was. All photos are made up."""

import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from library_case import LibraryCase
from photo_maker import photo
from sakura import photos as p

POKHARA, LISBON = (28.21, 83.96), (38.72, -9.14)


class PhotoTests(LibraryCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.pictures = self.home / "Pictures"
        self.lake = photo(self.pictures / "a.jpg", "2026:03:14 10:00:00", POKHARA)
        self.sea = photo(self.pictures / "b.jpg", "2026:05:02 18:30:00", LISBON)
        self.none = photo(self.pictures / "c.jpg", "2026:03:15 09:00:00")
        photo(self.pictures / "old/Butwal 2024/d.jpg", "2024:10:01 09:00:00")

    def names(self, **args):
        return [Path(each["photo"]).name for each in p.find(self.app.executor.context(), args)["photos"]]

    def test_the_place_and_time_that_a_camera_wrote(self):
        self.assertEqual([round(each, 3) for each in p.spot(self.lake)], list(POKHARA))
        self.assertEqual([round(each, 3) for each in p.spot(self.sea)], list(LISBON))
        self.assertIsNone(p.spot(self.none))
        self.assertIsNone(p.spot(photo(self.pictures / "zero.jpg", "2026:01:01 09:00:00", (0.0, 0.0))))
        whole = self.lake.read_bytes()
        for cut in range(0, len(whole), 7):  # a damaged file is no reason to stop
            broken = self.pictures / "x.jpg"
            broken.write_bytes(whole[:cut])
            p.spot(broken)

    def test_by_place_and_by_day(self):
        self.assertEqual(self.names(place="pokhara"), ["a.jpg"])
        self.assertEqual(self.names(place="Butwal"), ["d.jpg"], "by its folder")
        self.assertEqual(self.names(since="2026-03", until="2026-03"), ["a.jpg", "c.jpg"])
        self.assertEqual(self.names(since="2024", until="2024"), ["d.jpg"])
        self.app.records.add("trip", "Pokhara with Asha", fields={"from": "2026-03-13", "until": "2026-03-16"})
        self.assertEqual(self.names(place="Pokhara"), ["a.jpg", "c.jpg"], "the days of the trip count for a photo without a place")
        with self.assertRaises(p.CapabilityError):
            p.looked(self.app.executor.context(), {"since": "2026-05", "until": "2026-03"})

    def test_the_answer(self):
        done = self.app.executor.execute("media.photos", {"place": "Pokhara"})
        self.assertEqual((done.status, done.output["count"], done.output["days"][0]["near"], done.output["no_place_in"]), ("succeeded", 1, "Pokhara", 2))
        self.assertIn("do not know where Atlantis is", "\n".join(p.look_lines(p.looked(self.app.executor.context(), {"place": "Atlantis"}), "Atlantis")))

    def test_an_album_needs_a_yes_and_a_free_name(self):
        with mock.patch.object(p.shutil, "which", return_value="/usr/bin/ffmpeg"):
            asked = self.app.executor.execute("media.album", {"title": "Spring", "since": "2026-03", "until": "2026-03"}, actor="model", source="model", ctx=self.app.executor.context())
            self.assertEqual(asked.status, "approval_required", asked.error)
            self.assertFalse((self.pictures / "Albums").exists())
            for title in ("../..", "Old"):
                (self.pictures / "Albums/Old").mkdir(parents=True, exist_ok=True)
                with self.assertRaises(p.CapabilityError):
                    p._effect({"title": title}, self.app.executor.context())

    def test_nothing_in_the_page_is_taken_for_code(self):
        page = p.page("<script>x</script>", [{"photo": "/a", "at": "2026-03-14T10:00", "near": "<b>"}], {"/a": "001.jpg"})
        self.assertNotIn("<script>", page)
        self.assertNotIn("<b>", page)

    def test_an_even_choice(self):
        self.assertEqual(p.chosen(list(range(10)), 5), [0, 2, 4, 6, 8])
        self.assertEqual(p.chosen([1, 2], 5), [1, 2])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not there")
    def test_the_copies_do_not_say_where(self):
        picture = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=green:s=2000x1000", "-frames:v", "1", "-f", "mjpeg", "-"], capture_output=True, check=True).stdout
        real = photo(self.pictures / "lake.jpg", "2026:03:14 11:00:00", POKHARA, picture)
        before = real.read_bytes()
        made = p.make_album(self.app.executor.context(), {"title": "Lake", "place": "Pokhara"})
        self.assertEqual((made["photos"], made["not_readable"]), (1, 1))  # a.jpg has no picture in it
        copy = next(Path(made["folder"]).glob("*.jpg")).read_bytes()
        self.assertNotIn(b"Exif", copy)
        self.assertIn("Saturday, 14 March 2026, Pokhara", Path(made["page"]).read_text())
        self.assertEqual(real.read_bytes(), before)
        self.assertNotIn(made["folder"], str(p.find(self.app.executor.context(), {})["photos"]), "albums are not searched")

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not there")
    def test_smaller_copies(self):
        picture = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=green:s=2000x1000", "-frames:v", "1", "-f", "mjpeg", "-"], capture_output=True, check=True).stdout
        for name in ("lake.jpg", "2/lake.jpg"):
            photo(self.pictures / name, "2026:03:14 11:00:00", POKHARA, picture)
        ctx, asked = self.app.executor.context(), {"title": "Pokhara small", "place": "Pokhara", "pixels": 800}
        self.assertIn("at most 800 pixels, without their place", p._small_effect(asked, ctx)["effect"])
        made = p.make_smaller(ctx, asked)
        self.assertEqual(sorted(each.name for each in Path(made["folder"]).iterdir()), ["lake 2.jpg", "lake.jpg"])
        self.assertNotIn(b"Exif", (Path(made["folder"]) / "lake.jpg").read_bytes())
        size = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(Path(made["folder"]) / "lake.jpg")], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(size, "800,400")
        self.assertNotIn(made["folder"], str(p.find(ctx, {})["photos"]), "the copies are not found again")
        with self.assertRaises(p.CapabilityError):
            p.make_smaller(ctx, asked)


if __name__ == "__main__":
    unittest.main()
