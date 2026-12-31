"""Reading a document of the owner."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app
from sakura.document_read import printed, styled


def pdf(text):
    body = f"BT /F1 18 Tf 40 700 Td ({text}) Tj ET"
    parts = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>", "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
             f"<< /Length {len(body)} >>\nstream\n{body}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, places = "%PDF-1.4\n", []
    for number, each in enumerate(parts, start=1):
        places.append(len(out))
        out += f"{number} 0 obj\n{each}\nendobj\n"
    table = "".join(f"{at:010d} 00000 n \n" for at in places)
    return (out + f"xref\n0 6\n0000000000 65535 f \n{table}trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF\n").encode()


class ReadingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="reading")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "Documents").mkdir()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.home)  # as when somebody speaks: a model reads only below the folder where Sakura was opened
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)

    def read(self, path, **more):
        return self.app.executor.execute("files.read", {"path": str(path), **more}, actor="model", source="model")

    def test_the_words_of_a_file_are_counted_and_not_those_of_its_name(self):
        from sakura.instant import answer_now

        (self.home / "Documents" / "essay.md").write_text("one two three\n\nfour five\n")
        self.assertEqual(self.read(self.home / "Documents" / "essay.md").output["words_in_all"], 5)
        for asked in ("how many words does essay.md have", "how many words are in my essay"):
            self.assertIsNone(answer_now(self.app, asked), asked)

    def test_a_long_text_has_its_chapters_and_can_be_searched(self):
        filler = "\n\n".join(["People still speak of it in the evening."] * 220)
        text = f"# Town\n\n## The flood\n\n{filler}\n\nThe flood of 1931 destroyed 214 houses.\n\n## The bridge\n\n{filler}\n\nIt was closed in 1987, the bridge.\n\n```\n# no chapter\n```\n"
        (self.home / "Documents/town.md").write_text(text)
        first, second = (self.read("Documents/town.md", part=part).output for part in (1, 3))
        self.assertEqual([each.split(":")[0] for each in first["chapters"]], ["Town", "The flood", "The bridge"])
        self.assertNotIn("begins_in", first)
        self.assertEqual(second["begins_in"], "The bridge")
        found = self.read("Documents/town.md", find="houses flood").output["text"]
        self.assertTrue(found.startswith("[The flood, part 2]\nThe flood of 1931"), found[:80])
        self.assertIn("closed in 1987", self.read("Documents/town.md", find="bridges").output["text"])
        self.assertIn("says nothing", self.read("Documents/town.md", find="dragon").error)

    def test_the_chapters_of_a_pdf_and_of_a_word_file(self):
        text = ("Physics\n1. Waves\nThe speed is 3 m/s.\n\nContents\n\n2. Sound 14\n\n3. Light ...... 20\n\n2. Sound\nIt travels.\n\n1. First wash it.\n\n1. Take a cup\n2. Fill it\n\n2.1 Echo\nWalls.\n\n"
                "Chapter 3: Light\nFast.\n\n2. Sound\nAgain at the head of a page.\n\n3 May was a warm day and we went out, all of us, for the first time.\n\nLecture 4\nHeat.")
        self.assertEqual([name for _, name in printed(text)], ["1. Waves", "2. Sound", "2.1 Echo", "Chapter 3: Light", "Lecture 4"])
        with mock.patch("sakura.documents._run_extractor", return_value=("# Waves {#x}\n\ntext\n\n## The *long* way\n\ntext", "")), mock.patch("shutil.which", return_value="/usr/bin/pandoc"):
            self.assertEqual([name for _, name in styled(Path("a.docx"), "Waves {#x}\n\ntext\n\nThe long way\n\ntext")], ["Waves {#x}", "The long way"])

    def test_a_configuration_keeps_its_indentation_and_not_its_passwords(self):
        text = "services:\n  pihole:\n    ports: ['8096:80']\n    environment:\n      WEBPASSWORD: hunter2\n      TZ: Asia/Kathmandu\n"
        (self.home / "Documents/compose.yml").write_text(text)
        self.assertEqual(self.read("Documents/compose.yml").output["text"], text.replace("hunter2", "<redacted-secret>").rstrip())
        (self.home / "Documents/a.py").write_text("def f():\n    token = next(words)\n    return token\n")
        self.assertIn("\n    return token", self.read("Documents/a.py").output["text"])

    @unittest.skipUnless(shutil.which("pdftotext"), "needs pdftotext")
    def test_a_pdf(self):
        (self.home / "Documents/insurance.pdf").write_bytes(pdf("The policy ends on 3 May 2027"))
        done = self.read("Documents/insurance.pdf")
        self.assertEqual((done.status, done.output["text"]), ("succeeded", "The policy ends on 3 May 2027"), done.error)

    def test_a_long_text_in_parts_and_not_in_the_log(self):
        (self.home / "Documents/long.txt").write_text("\n".join(f"line {number} walrus" for number in range(900)))
        first, second = (self.read(self.home / "Documents/long.txt", part=part) for part in (1, 2))
        self.assertGreater(first.output["parts"], 1)
        self.assertNotEqual(first.output["text"], second.output["text"])
        self.assertIn("part", self.read(self.home / "Documents/long.txt", part=99).error)
        self.assertNotIn("walrus", "\n".join(self.app.db.conn.iterdump()))

    def test_what_stays_closed(self):
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh/config.txt").write_text("Host x")
        (self.home / "Documents/server.key").write_text("x")
        (self.home / "Documents/link.txt").symlink_to(self.home / ".ssh/config.txt")
        (self.home / "Documents/door").symlink_to(self.home / ".ssh")
        for path in (".ssh/config.txt", "Documents/server.key", "Documents/link.txt", "Documents/door/config.txt", "Documents/none.txt"):
            self.assertNotEqual(self.read(self.home / path).status, "succeeded", path)

    def test_what_has_no_text_says_why(self):
        (self.home / "Documents/photo.jpg").write_bytes(b"\xff\xd8")
        (self.home / "Documents/empty.txt").write_text(" ")
        self.assertIn("cannot be read", self.read(self.home / "Documents/photo.jpg").error)
        self.assertIn("no text in it", self.read(self.home / "Documents/empty.txt").error)


if __name__ == "__main__":
    unittest.main()
