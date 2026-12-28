from pathlib import Path

from library_case import LibraryCase


class PhotoTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.programs.update(ffmpeg=self.ffmpeg, mkdir=lambda _p, folder: Path(folder).mkdir(parents=True, exist_ok=True))

    def ffmpeg(self, *said):
        self.computer["said"] = said[:-1]
        Path(said[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(said[-1]).write_bytes(b"\xff\xd8\xff\xe0...")

    def test_one_photo_with_the_device_that_gives_pictures(self):
        self.file("/sys/class/video4linux/video1/index", "1\n")
        self.file("/sys/class/video4linux/video2/index", "0\n")
        self.assertIn("one photo", self.preview("camera.photo"))
        file = self.changes("camera.photo")["file"]
        self.assertTrue(file.startswith(str(self.home / "Pictures/Camera")))
        self.assertIn("/dev/video2", self.computer["said"])
        self.assertNotEqual(self.changes("camera.photo")["file"], file)  # in the same second

    def test_no_camera(self):
        self.assertIn("no camera", self.fails("camera.photo"))
