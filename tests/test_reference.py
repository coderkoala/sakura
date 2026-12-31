import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app
from sakura import reference, reference_cli
from sakura.reference import Reference, ReferenceProblem

PYTHON = """<h1>Built-in Types</h1><p>What the interpreter has.</p><script>no()</script>
<h2 id="string-methods">String Methods</h2><dl><dt id="str.removeprefix"><code>str.removeprefix(prefix)</code></dt>
<dd>Return the string <b>without</b> the prefix.<pre>&gt;&gt;&gt; 'TestHook'.removeprefix('Test')\n'Hook'</pre></dd></dl>"""
OPENING = "<h1>Input and output</h1><p>To read a file line by line, loop over the file object.</p><p>" + "Long. " * 900 + "</p><h2 id='end'></h2>"
OFFERED = [{"slug": "python~3.9", "name": "Python", "db_size": 10, "mtime": 5, "release": "3.9.1", "attribution": "&copy; PSF<br>Licensed"},
           {"slug": "python~3.14", "name": "Python", "db_size": 10, "mtime": 7, "release": "3.14.1"}, {"slug": "git", "name": "Git", "mtime": 1}]
MANUAL = """TAR(1)                 GNU TAR Manual                TAR(1)

NAME
       tar - an archiving utility

SYNOPSIS
       tar [OPTION...] [FILE]...

OPTIONS
       -C, --directory=DIR
              Change to DIR before performing any operations: extract to a folder.

       -z, --gzip
              Filter the archive through gzip.

GNU TAR                    2026                       TAR(1)
"""


class Shelf(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.asked = []
        self.web = {
            reference.LIST: OFFERED,
            f"{reference.FILES}/python~3.14/index.json": {"entries": [{"name": "str.removeprefix()", "path": "stdtypes#str.removeprefix"}]},
            f"{reference.FILES}/python~3.14/db.json": {"stdtypes": PYTHON, "inputoutput": OPENING},
            f"{reference.FILES}/git/index.json": {"entries": [{"name": "git-reset", "path": "git-reset"}]},
            f"{reference.FILES}/git/db.json": {"git-reset": "<h1>git-reset</h1><p>Undo the last commit and keep the changes with --soft.</p>"},
        }
        self.shelf = Reference(self.home / "reference.db", self.fetch)

    def fetch(self, address):
        self.asked.append(address)
        if address not in self.web:
            raise ReferenceProblem(f"{address} did not come")
        return json.dumps(self.web[address]).encode()

    def add(self, *names):
        for name in names:
            self.shelf.add(self.shelf.pick(self.shelf.offered(), name))


class KeepingTests(Shelf):
    def test_the_newest_one_is_meant_unless_a_version_is_named(self):
        self.assertEqual([self.shelf.pick(OFFERED, name)["slug"] for name in ("python", "python~3.9")], ["python~3.14", "python~3.9"])
        with self.assertRaisesRegex(ReferenceProblem, "There is: python~3.9, python~3.14"):
            self.shelf.pick(OFFERED, "pyth")

    def test_code_stays_as_it_is_written_and_nothing_of_the_page_is_lost(self):
        found = reference.passages(PYTHON)
        said = "\n".join(text for _heading, _anchors, text in found)
        self.assertIn(">>> 'TestHook'.removeprefix('Test')\n'Hook'", said)
        self.assertNotIn("no()", said)
        self.assertIn("without the prefix", said)
        long = reference.passages(OPENING)
        self.assertTrue(all(len(text) <= reference.PASSAGE + 1 for _heading, _anchors, text in long))
        self.assertEqual("".join(text for *_rest, text in long).count("Long."), 900)
        self.assertEqual(long[-1][1], ["end"])

    def test_a_download_that_breaks_off_leaves_the_old_set(self):
        self.add("python")
        self.web[f"{reference.FILES}/python~3.14/db.json"] = ["nonsense"]
        with self.assertRaises(ReferenceProblem):
            self.add("python")
        self.assertTrue(self.shelf.search("str.removeprefix"))

    def test_a_removed_set_is_gone_from_the_search_too(self):
        self.add("python", "git")
        self.assertTrue(self.shelf.remove("git"))
        self.assertFalse(self.shelf.remove("git"))
        self.assertEqual(self.shelf.search("undo the last commit"), [])
        self.assertEqual([each["slug"] for each in self.shelf.sets()], ["python~3.14"])

    def test_it_is_only_for_the_owner_to_read(self):
        self.add("git")
        self.assertEqual(self.shelf.path.stat().st_mode & 0o777, 0o600)


class LookingTests(Shelf):
    def test_a_name_comes_first_with_what_it_says(self):
        self.add("git", "python")
        for query in ("str.removeprefix", "str.removeprefix()", "how does str.removeprefix work?"):
            with self.subTest(query):
                self.assertIn("without the prefix", self.shelf.search(query)[0]["text"])

    def test_a_language_in_the_question_says_where_to_look(self):
        self.add("git", "python")
        self.assertEqual({each["set"] for each in self.shelf.search("python read a file line by line")}, {"python~3.14"})
        self.assertIn("--soft", self.shelf.search("git undo the last commit")[0]["text"])

    def test_a_part_of_a_longer_name_is_no_language(self):
        self.add("git", "python")
        for query in ("undo the commit of python_files", "undo the commit in python/lib"):
            with self.subTest(query):
                self.assertIn("git", {each["set"] for each in self.shelf.search(query)})

    def test_signs_of_the_search_language_do_no_harm(self):
        self.add("git")
        for query in ('"', "NEAR(", "a* OR", "--soft", "?", "", "commit AND NOT"):
            with self.subTest(query):
                self.assertIsInstance(self.shelf.search(query), list)

    def test_reading_on_reaches_the_end(self):
        self.add("python")
        number, text, pages = self.shelf.search("loop over the file object")[0]["id"], "", 0
        while number:
            page = self.shelf.page(number, 2000)
            number, text, pages = page["next"], text + page["text"], pages + 1
        self.assertGreater(pages, 1)
        self.assertEqual(text.count("Long."), 900)
        with self.assertRaisesRegex(ReferenceProblem, "no passage 99999"):
            self.shelf.page(99999)

    def test_looking_uses_no_network_and_writes_nothing(self):
        self.add("python")
        before, self.asked = self.shelf.path.read_bytes(), []
        self.shelf.page(self.shelf.search("removeprefix")[0]["id"])
        self.assertEqual((self.asked, self.shelf.path.read_bytes()), ([], before))


class ManualTests(Shelf):
    def add_manual(self):
        files = [self.home / name for name in ("tar.1.gz", "gtar.1.gz")]
        with mock.patch.object(reference, "manual_files", return_value=files), mock.patch.object(reference.shutil, "which", return_value="/usr/bin/man"), \
                mock.patch.object(reference.subprocess, "run", return_value=SimpleNamespace(stdout=MANUAL)):
            self.shelf.add_manual()

    def test_a_command_with_a_question_gives_the_place_on_its_page(self):
        self.add_manual()
        self.assertIn("--directory", self.shelf.search("tar extract to a folder")[0]["text"])
        self.assertIn("tar [OPTION...]", self.shelf.search("tar")[0]["text"])

    def test_one_page_under_two_names_is_kept_once(self):
        self.add_manual()
        self.assertEqual({each["page"] for each in self.shelf.search("gtar")}, {"tar(1)"})

    @unittest.skipUnless(shutil.which("man") and Path("/usr/share/man/man1").is_dir(), "no man here")
    def test_the_real_pages_are_found(self):
        self.assertTrue(all(file.name.split(".")[1] for file in reference.manual_files()))


class ToolTests(Shelf):
    def setUp(self):
        super().setUp()
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)
        self.app.reference.fetch = self.fetch
        self.shelf = self.app.reference

    def run_tool(self, tool, args):
        return self.app.executor.execute(tool, args, actor="model", source="model")

    def test_a_model_looks_things_up_without_asking(self):
        self.add("python")
        self.asked = []
        found = self.run_tool("reference.search", {"query": "removeprefix"})
        self.assertEqual(found.status, "succeeded", found.error)
        page = self.run_tool("reference.read", {"id": found.output["found"][0]["id"]})
        self.assertEqual((page.status, page.output["title"], self.asked), ("succeeded", "Built-in Types", []))

    def test_it_says_what_is_missing_and_how_to_get_it(self):
        self.assertIn("sakura reference add", self.run_tool("reference.search", {"query": "tar"}).error)
        self.add("git")
        self.assertIn("There are: git", self.run_tool("reference.search", {"query": "x", "set": "rust"}).error)

    def test_the_command(self):
        def said(*words):
            import argparse
            parser = argparse.ArgumentParser()
            reference_cli.add_parser(parser.add_subparsers())
            args = parser.parse_args(["reference", *words], argparse.Namespace(json=False))
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
                code = args.func(self.app, args)
            return code, out.getvalue()

        self.assertIn("sakura reference add usual", said()[1])
        self.assertEqual(said("add", "git", "nothing")[0], 1)  # one that is missing does not stop the others
        self.assertIn("is here already", said("add", "git")[1])
        self.assertIn("--soft", said("find", "undo", "commit")[1])
        self.assertIn("passages", said()[1])
        self.assertEqual(said("find", "x", "--in", "rust")[0], 1)
        self.assertEqual(said("remove", "git"), (0, "git: removed\n"))


class AroundTests(unittest.TestCase):
    def test_a_long_passage_is_cut_where_the_answer_stands(self):
        from sakura.reference import around

        text = "The tallest tree is a redwood. " + "Water climbs up the trunk of a tree. " * 30 + "It costs strength.\nThe oldest living tree is a pine. It is 5,081 years old.\nAnother tree is very broad."
        cut = around(text, "How old is the oldest tree?", 700)
        self.assertTrue(cut.startswith("… The oldest living tree is a pine. It is 5,081 years old."), cut[:80])
        self.assertEqual(around(text, "How tall is the tallest tree?", 700), text, "it stands at the beginning")
        self.assertEqual(around(text, "Who won the cup?", 700), text)
        self.assertEqual(around("A short one about the oldest tree.", "the oldest tree", 700), "A short one about the oldest tree.")



if __name__ == "__main__":
    unittest.main()
