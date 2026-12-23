from pathlib import Path
from urllib.parse import quote

from library_case import LibraryCase


class TrashTests(LibraryCase):
    def setUp(self):
        super().setUp()
        (self.home / "my notes.txt").write_text("hello")
        self.trash = self.home / ".local/share/Trash"
        for folder in ("files", "info"):
            (self.trash / folder).mkdir(parents=True)
        self.programs["gio"] = self.gio

    def gio(self, command, path):
        path = Path(path)
        path.rename(self.trash / "files" / path.name)
        (self.trash / "info" / f"{path.name}.trashinfo").write_text(f"[Trash Info]\nPath={quote(str(path))}\n")

    def test_it_moves_a_file_to_the_trash(self):
        self.assertIn("my notes.txt (5 bytes) to the trash", self.preview("trash.put", path="my notes.txt"))
        self.changes("trash.put", path="my notes.txt")
        self.assertEqual((self.trash / "files/my notes.txt").read_text(), "hello")

    def test_it_moves_a_folder_and_says_how_much_is_in_it(self):
        (self.home / "old/deep").mkdir(parents=True)
        (self.home / "old/deep/a.txt").write_text("a")
        self.assertIn("with 2 things in it", self.preview("trash.put", path="old"))
        self.changes("trash.put", path="old")

    def test_a_file_that_is_simply_gone_was_not_trashed(self):
        self.programs["gio"] = lambda command, path: Path(path).unlink()
        self.assertIn("gone, but not in the trash", self.fails("trash.put", path="my notes.txt"))

    def test_a_missing_file_and_a_private_one_are_refused(self):
        self.assertIn("there is no", self.fails("trash.put", path="nothing.txt"))
        (self.home / ".ssh").mkdir()
        self.assertIn("sensitive", self.fails("trash.put", path=".ssh"))
