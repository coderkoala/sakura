"""Running the tests of a repository in a sandbox, and finding the commit that broke one."""

import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from sakura import testing, tryout
from sakura.capabilities import CapabilityError
from sakura.history import one_day
from support import make_app

GOOD = "def total(prices, off=0):\n    return sum(prices) * (100 - off) / 100\n"
CHECKS = """import unittest
from shop import total


class ShopTests(unittest.TestCase):
    def test_total(self):
        self.assertEqual(total([100, 50]), 150)

    def test_discount(self):
        self.assertEqual(total([100, 50], 10), 135)
"""


class ReadTests(unittest.TestCase):
    def test_pytest(self):
        out = """..F
=================================== FAILURES ===================================
____________________________________ test_b ____________________________________
tests/test_a.py:7: in test_b
    assert 1 == 2
E   assert 1 == 2
=========================== short test summary info ============================
FAILED tests/test_a.py::test_b[x y] - assert 1 == 2
ERROR tests/test_c.py
1 failed, 2 passed, 1 warning, 1 error in 0.03s
"""
        count, failed = testing.read(out, 1, Path("/r"))
        self.assertEqual(count, 4)
        self.assertEqual(failed, [{"name": "tests/test_a.py::test_b[x y]", "why": "assert 1 == 2", "where": "tests/test_a.py:7"}, {"name": "tests/test_c.py", "why": "", "where": ""}])

    def test_node(self):
        self.assertEqual(testing.read("ok 1 - adds\nnot ok 2 - takes away\n# tests 2\n# fail 1\n", 1, Path("/r")), (2, [{"name": "takes away", "why": "", "where": ""}]))
        self.assertEqual(testing.read("✖ takes away (0.5ms)\nℹ tests 2\n✖ failing tests:\n", 1, Path("/r"))[1][0]["name"], "takes away")

    def test_nothing_ran(self):
        self.assertEqual(testing.read("Ran 0 tests in 0.000s\n\nNO TESTS RAN", 5, Path("/r")), (0, []))


@unittest.skipUnless(tryout.usable(), "no sandbox here")
class TestingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)
        self.repo = self.home / "shop"
        (self.repo / "tests").mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "me@example.invalid")
        self.git("config", "user.name", "Me")
        self.app.records.add("repo", "Shop", fields={"path": str(self.repo)})

    def git(self, *words):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "commit.gpgsign=false", *words], check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()

    def commit(self, subject, **files):
        for name, text in files.items():
            (self.repo / {"shop": "shop.py", "checks": "tests/test_shop.py", "init": "tests/__init__.py"}.get(name, name)).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", subject, "--allow-empty")
        return self.git("rev-parse", "--short", "HEAD")

    def run_tool(self, tool, **args):
        return self.app.executor.execute(tool, {"repo": "shop", **args}, actor="model", source="model", ctx=self.app.executor.context())

    def test_it_says_what_fails_and_leaves_the_folder_alone(self):
        self.commit("begin", shop=GOOD, checks=CHECKS)  # tests/ is no package here
        self.assertIn("all 2 tests pass", testing.test_lines(self.run_tool("repos.test").output)[0])
        (self.repo / "shop.py").write_text(GOOD.replace("100 - off", "100 + off") + "open('made.txt', 'w').write('x')\n")
        (self.repo / ".env").write_text("SECRET=1")
        done = self.run_tool("repos.test")
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertEqual((done.output["count"], done.output["failures"], done.output["left_out"]), (2, 1, 1))
        self.assertIn("165.0 != 135", done.output["failed"][0]["why"])
        self.assertEqual(done.output["failed"][0]["where"], "tests/test_shop.py:10")
        self.assertFalse((self.repo / "made.txt").exists())

    def test_no_network_and_no_home(self):
        self.app.records.edit(self.app.records.list("repo")[0]["id"], fields={"test": f"ls {self.home}; ls /proc/net/dev && tail -n +3 /proc/net/dev; exit 3"})
        self.commit("begin", shop=GOOD)
        said = "\n".join(self.run_tool("repos.test").output["last_lines"])
        self.assertIn("shop", said)
        self.assertNotIn("sakura", said.replace("sakura-tests", ""))
        self.assertNotRegex(said, r"(?m)^\s*(?:e|w)\w+:")

    def test_the_commit_that_broke_it(self):
        self.commit("begin", shop=GOOD, checks=CHECKS, init="")
        for number in range(4):
            self.commit(f"note {number}", notes=str(number))
        guilty = self.commit("tidy", shop=GOOD.replace("100 - off", "100 + off"))
        for number in range(6):
            self.commit(f"more {number}", notes=f"m{number}")
        before = self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")
        out = self.run_tool("repos.broke").output
        self.assertEqual((out["state"], out["commit"]["id"], out["files"]), ("found", guilty, ["shop.py"]))
        self.assertEqual(before, (self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")))
        self.assertEqual(self.run_tool("repos.broke", test="total").output["state"], "passes")

    def test_when_no_commit_is_to_blame(self):
        self.commit("begin", shop=GOOD, checks=CHECKS, init="")
        self.assertEqual(self.run_tool("repos.broke").output["state"], "passes")
        (self.repo / "shop.py").write_text("def total(prices, off=0):\n    return 0\n")
        self.assertEqual(self.run_tool("repos.broke").output["state"], "not committed")
        self.commit("break", shop=GOOD)
        new = self.commit("a test that never passed", checks=CHECKS + "\n    def test_tea(self):\n        self.fail('no tea')\n")
        out = self.run_tool("repos.broke").output
        self.assertEqual((out["state"], out["commit"]["id"]), ("came with it", new))

    def test_what_cannot_run_is_said(self):
        self.commit("begin", shop=GOOD)
        self.assertIn("I found no tests", self.run_tool("repos.test").error)
        self.commit("pytest", checks="import pytest\n")
        if not any((each / "pytest").is_dir() for each in testing._python(self.repo)[2]):
            self.assertIn("need pytest", self.run_tool("repos.test").error)
        with self.assertRaises(CapabilityError):
            testing.way_of(self.home)

    def test_commits_are_part_of_the_day(self):
        self.commit("tea of the day", shop=GOOD)
        self.assertIn("Shop: tea of the day", [each["text"] for each in one_day(self.app.executor.context(), date.today())["items"]])


if __name__ == "__main__":
    unittest.main()
