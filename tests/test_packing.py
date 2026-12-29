"""Archives and files that are there twice."""

import io
import os
import stat
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from support import make_app


class PackingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.downloads = self.home / "Downloads"
        self.downloads.mkdir()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)

    def do(self, name, /, **args):
        return self.app.executor.execute(name, args, actor="user", source="deterministic", ctx=self.app.executor.context())

    def test_a_copy(self):
        paper = self.downloads / "report.txt"
        paper.write_text("eight percent")
        self.assertEqual(self.do("files.copy", path="Downloads/report.txt", folder="Documents").status, "succeeded")
        self.assertEqual((self.home / "Documents/report.txt").read_text(), "eight percent")
        self.assertIn("nothing is overwritten", self.do("files.copy", path="Downloads/report.txt", folder="Documents").error)
        self.assertEqual(self.do("files.copy", path="Downloads/report.txt").output["to"], str(self.downloads / "report copy.txt"))
        self.assertEqual(self.do("files.copy", path="Downloads/report.txt", name="new").output["to"], str(self.downloads / "new.txt"))
        self.assertTrue(self.do("undo.last").ok)
        self.assertEqual(((self.downloads / "new.txt").exists(), paper.exists()), (False, True))

    def test_a_folder_is_copied_whole(self):
        (self.downloads / "trip/photos").mkdir(parents=True)
        (self.downloads / "trip/photos/a.jpg").write_bytes(b"a")
        (self.downloads / "trip/plan.txt").write_text("go")
        (self.downloads / "trip/link").symlink_to("/etc/hostname")
        done = self.do("files.copy", path="Downloads/trip", folder="Documents")
        self.assertEqual((done.status, done.output["files"]), ("succeeded", 2), done.error)
        self.assertEqual(sorted(each.name for each in (self.home / "Documents/trip").rglob("*")), ["a.jpg", "photos", "plan.txt"])
        self.assertIn("into itself", self.do("files.copy", path="Downloads/trip", folder="Downloads/trip/photos").error)
        for folder in (".config/autostart", "/tmp", ".ssh"):
            self.assertFalse(self.do("files.copy", path="Downloads/trip", folder=folder).ok, folder)
        self.assertEqual(self.do("files.size", path="Downloads/trip").output["bytes"], 3)
        big = self.do("files.size", path="my downloads folder")
        self.assertEqual((big.error, (big.output or {}).get("path")), (None, str(self.downloads)))

    def test_a_pdf_of_a_document(self):
        (self.downloads / "budget.xlsx").write_bytes(b"sheet")
        programs = self.home / "programs"
        programs.mkdir()
        (programs / "soffice").write_text("#!/bin/sh\n")
        (programs / "bwrap").write_text('#!/bin/sh\necho "$@" > "$0.said"\nwhile [ "$1" != "--bind" ]; do shift; done\nprintf "%%PDF-1.7" > "$2/paper.pdf"\n')
        for each in programs.iterdir():
            each.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{programs}:{os.environ['PATH']}"}):
            done = self.do("files.to_pdf", path="Downloads/budget.xlsx")
            self.assertEqual(done.status, "succeeded", done.error)
            self.assertIn("there already", self.do("files.to_pdf", path="Downloads/budget.xlsx").error)
            (self.downloads / "page.html").write_text("<img src=https://example.org>")
            self.assertIn("only these", self.do("files.to_pdf", path="Downloads/page.html").error)
        self.assertIn("--unshare-all", (programs / "bwrap.said").read_text(), "no network, and no other file")
        self.assertTrue((self.downloads / "budget.pdf").read_bytes().startswith(b"%PDF"))
        self.assertTrue(self.do("undo.last").ok)
        self.assertFalse((self.downloads / "budget.pdf").exists())

    def test_a_shell_command_that_copies_has_a_tool(self):
        from sakura.opening import has_a_tool
        (self.downloads / "a.txt").write_text("a")
        self.assertIn("files.copy", has_a_tool("cp a.txt b.txt", str(self.downloads)))
        self.assertIn("files.size", has_a_tool("du -sh a.txt", str(self.downloads)))
        (self.downloads / "b.txt").write_text("b")
        self.assertEqual(has_a_tool("cp a.txt b.txt", str(self.downloads)), "", "that would write over it")

    def zip(self, name, rows, mode=0o644):
        with zipfile.ZipFile(self.downloads / name, "w") as archive:
            for path, text in rows:
                each = zipfile.ZipInfo(path)
                each.external_attr = mode << 16
                archive.writestr(each, text)
        return self.downloads / name

    def test_the_newest_archive_is_unpacked_and_goes_back(self):
        self.zip("photos.zip", [("a/one.txt", "1"), ("two.txt", "22")])
        result = self.do("files.unpack")
        self.assertEqual((result.status, result.output["files"]), ("succeeded", 2), result.error)
        self.assertEqual((self.downloads / "photos/a/one.txt").read_text(), "1")
        self.assertIn("there already", self.do("files.unpack").error)
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertFalse((self.downloads / "photos").exists())

    def test_tar(self):
        with tarfile.open(self.downloads / "code.tar.gz", "w:gz") as archive:
            each = tarfile.TarInfo("./src/main.py")
            each.size = 5
            archive.addfile(each, io.BytesIO(b"print"))
        self.assertEqual(self.do("files.unpack", path="Downloads/code.tar.gz").status, "succeeded")
        self.assertEqual((self.downloads / "code/src/main.py").read_text(), "print")

    def test_what_an_archive_may_not_do(self):
        cases = [self.zip("up.zip", [("../../evil.txt", "x")]), self.zip("root.zip", [("/etc/evil", "x")]), self.zip("windows.zip", [("..\\evil.txt", "x")]), self.zip("link.zip", [("link", "/etc/passwd")], mode=stat.S_IFLNK | 0o777),
                 self.zip("twice.zip", [("a.txt", "x"), ("./a.txt", "y")]), self.zip("empty.zip", [])]
        with tarfile.open(self.downloads / "link.tar", "w") as archive:
            each = tarfile.TarInfo("link")
            each.type, each.linkname = tarfile.SYMTYPE, "/etc"
            archive.addfile(each)
        (self.downloads / "broken.zip").write_text("not a zip")
        for path in (*cases, self.downloads / "link.tar", self.downloads / "broken.zip"):
            with self.subTest(path.name):
                self.assertNotEqual(self.do("files.unpack", path=str(path)).status, "succeeded")
        self.assertEqual([each.name for each in self.downloads.iterdir() if each.is_dir()], [])
        self.assertFalse((self.home / "evil.txt").exists())

    def test_a_folder_becomes_a_zip_without_what_is_private(self):
        (self.home / "Trip/.ssh").mkdir(parents=True)
        (self.home / "Trip/.ssh/id_ed25519").write_text("secret")
        (self.home / "Trip/plan.txt").write_text("walk")
        result = self.do("files.pack", path="Trip")
        self.assertEqual(result.status, "succeeded", result.error)
        with zipfile.ZipFile(self.home / "Trip.zip") as archive:
            self.assertEqual(archive.namelist(), ["Trip/plan.txt"])
        self.assertIn("there already", self.do("files.pack", path="Trip").error)

    def test_several_files_in_one_zip(self):
        for name in ("a.txt", "b.txt", "c.txt"):
            (self.downloads / name).write_text(name)
        (self.home / "a.txt").write_text("another")
        effect = self.app.registry.get("files.pack").preview({"path": str(self.downloads / "a.txt"), "more": [str(self.downloads / "c.txt")]}, self.app.executor.context())["effect"]
        self.assertIn("make a and c.zip in Downloads from a.txt, c.txt: 2 files", effect)
        result = self.do("files.pack", path="Downloads/a.txt", more=["Downloads/b.txt"])
        self.assertEqual(result.status, "succeeded", result.error)
        with zipfile.ZipFile(self.downloads / "a and b.zip") as archive:
            self.assertEqual(archive.namelist(), ["a.txt", "b.txt"])
        self.assertEqual(self.do("files.pack", path="Downloads/a.txt", more=["Downloads/b.txt", "Downloads/c.txt"]).status, "succeeded")
        self.assertTrue((self.downloads / "a and 2 more.zip").exists())
        self.assertIn("same name", self.do("files.pack", path="Downloads/a.txt", more=["a.txt"]).error)
        (self.home / ".ssh").mkdir(exist_ok=True)
        (self.home / ".ssh/id_rsa").write_text("secret")
        self.assertNotEqual(self.do("files.pack", path="Downloads/b.txt", more=[".ssh/id_rsa"]).status, "succeeded")

    def test_the_same_file_twice(self):
        for name, text in (("a.pdf", "same"), ("a (1).pdf", "same"), ("b.pdf", "same"), ("other.pdf", "diff"), ("nothing", ""), ("nothing2", "")):
            (self.downloads / name).write_text(text)
        os.utime(self.downloads / "a (1).pdf", (1, 1))
        os.utime(self.downloads / "a.pdf", (5, 5))
        os.link(self.downloads / "other.pdf", self.downloads / "linked.pdf")
        look = self.do("files.duplicates")
        self.assertEqual((look.status, look.output["count"], Path(look.output["groups"][0]["keep"]).name), ("succeeded", 2, "a.pdf"))
        result = self.do("tidy.duplicates")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(sorted(each.name for each in self.downloads.iterdir()), ["a.pdf", "linked.pdf", "nothing", "nothing2", "other.pdf"])
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertTrue((self.downloads / "a (1).pdf").is_file())


if __name__ == "__main__":
    unittest.main()
