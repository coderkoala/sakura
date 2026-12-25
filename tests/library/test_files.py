import hashlib
from pathlib import Path

from library_case import LibraryCase


class FilesTests(LibraryCase):
    def setUp(self):
        super().setUp()
        (self.home / "report.pdf").write_bytes(b"%PDF-1.4 sample report\n")
        (self.home / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0sample photo")
        self.programs.update(sha256sum=self.sha256sum, file=self.file)

    def sha256sum(self, *args):
        assert args[0] == "--"
        path = Path(args[1])
        return f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path}\n"

    def file(self, *args):
        assert args[:3] == ("--brief", "--mime-type", "--")
        path = Path(args[3])
        kinds = {".pdf": "application/pdf", ".jpg": "image/jpeg"}
        return kinds.get(path.suffix, "application/octet-stream") + "\n"

    def test_it_shows_the_checksum_and_size(self):
        expected = hashlib.sha256((self.home / "report.pdf").read_bytes()).hexdigest()
        self.assertEqual(self.looks("files.checksum", path="report.pdf"), {
            "path": str(self.home / "report.pdf"), "sha256": expected, "bytes": (self.home / "report.pdf").stat().st_size,
        })

    def test_it_shows_the_file_type_and_size(self):
        self.assertEqual(self.looks("files.kind", path="photo.jpg"), {
            "path": str(self.home / "photo.jpg"), "mime": "image/jpeg", "bytes": (self.home / "photo.jpg").stat().st_size,
        })

    def test_a_missing_file_is_named(self):
        self.assertIn("there is no", self.fails("files.checksum", path="nothing.pdf"))
        self.assertIn("there is no", self.fails("files.kind", path="nothing.pdf"))

    def test_a_folder_is_not_a_file(self):
        (self.home / "folder").mkdir()
        self.assertEqual(self.fails("files.checksum", path="folder"), f"{self.home / 'folder'} is not a file")
        self.assertEqual(self.fails("files.kind", path="folder"), f"{self.home / 'folder'} is not a file")

    def test_without_the_program_it_says_what_to_install(self):
        del self.programs["sha256sum"]
        self.assertEqual(self.fails("files.checksum", path="report.pdf"), "sha256sum is not installed. To add it: sudo apt install coreutils")
        del self.programs["file"]
        self.assertEqual(self.fails("files.kind", path="report.pdf"), "file is not installed. To add it: sudo apt install file")
