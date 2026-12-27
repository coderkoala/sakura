import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import comeback
from sakura.focus import open_tasks
from sakura.records import RecordError

TODAY = date(2026, 12, 26)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.ctx = self.app.executor.context()


class ComeBackTests(Base):
    def titles(self):
        return [each["title"] for each in open_tasks(self.ctx, TODAY)]

    def test_a_place(self):
        with mock.patch.object(comeback, "places", side_effect=AssertionError("not asked without need")):
            self.app.records.add("task", "Read")
            self.assertEqual(self.titles(), ["Read"])
            self.assertEqual(comeback.come_back(self.app), [])
        self.app.records.add("task", "Print", fields={"only": "HomeWifi"})
        with mock.patch.object(comeback, "places", return_value={"laptop", "office"}):
            self.assertEqual(self.titles(), ["Read"])
            self.assertEqual(comeback.come_back(self.app), [])
        with mock.patch.object(comeback, "places", return_value={"laptop", "homewifi"}):
            self.assertEqual(sorted(self.titles()), ["Print", "Read"])
            self.assertEqual(comeback.come_back(self.app), ["You are at homewifi: Print"])
            self.assertEqual(comeback.come_back(self.app), [])

    def mail(self, sender, when, name):
        path = self.tmp / f"{name}.eml"
        path.write_text(f"From: {sender}\nTo: me@example.org\nSubject: {name}\nMessage-ID: <{name}@x>\nDate: {when:%a, %d %b %Y %H:%M:%S} +0000\n\nhello\n")
        self.app.mail.import_eml(path)

    def test_an_answer(self):
        now = datetime.now(timezone.utc)
        self.app.contacts.add("Priya Shah", emails=["priya@example.org"], aliases=["Priya"])
        self.mail("priya@example.org", now - timedelta(days=2), "old")
        self.app.records.add("task", "Lease", fields={"waiting": "Priya"})
        self.app.records.add("task", "Parts", fields={"waiting": "the shop"})
        self.mail("priyanka@example.org", now + timedelta(minutes=1), "other")
        later = now + timedelta(minutes=5)
        self.assertEqual((comeback.come_back(self.app, later), self.titles()), ([], []))
        self.mail("priya@example.org", now + timedelta(minutes=2), "yes")
        told = comeback.come_back(self.app, later)
        self.assertEqual(len(told), 1)
        self.assertTrue(told[0].startswith("Lease: "))
        self.assertEqual((self.titles(), comeback.come_back(self.app, later)), (["Lease"], []))


class ReleaseTests(Base):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "home" / "proj"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.name", "T"), ("user.email", "t@example.org"), ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
            self.git("config", key, value)
        self.commit("pyproject.toml", '[project]\nname = "p"\nversion = "1.2.3"\n[tool.x]\nversion = "9"\n', "feat: first")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text, message):
        (self.repo / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-qm", message)

    def test_versions(self):
        for old, asked, new in (("1.2.3", "patch", "1.2.4"), ("1.2.3", "minor", "1.3.0"), ("v1.2.3", "major", "2.0.0"), ("", "v0.1.0", "0.1.0"), ("x", "1.0.0-rc.1", "1.0.0-rc.1")):
            with self.subTest(asked):
                self.assertEqual(comeback.next_version(old, asked), new)
        for old, asked in (("", "patch"), ("1.0", "minor"), ("1.0.0", "next"), ("1.0.0", "1.0.0; rm"), ("1.0.0", "-f")):
            with self.subTest(asked), self.assertRaises(RecordError):
                comeback.next_version(old, asked)

    def test_a_release(self):
        head = self.git("rev-parse", "HEAD")
        shown = comeback.release(self.ctx, str(self.repo), "minor")
        self.assertEqual((shown["old"], shown["tag"], shown["files"], shown["problems"], shown["made"]), ("1.2.3", "v1.3.0", ["pyproject.toml"], [], False))
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("tag")), (head, ""))
        self.assertTrue(comeback.release(self.ctx, str(self.repo), "minor", yes=True)["made"])
        self.assertIn('version = "1.3.0"\n[tool.x]\nversion = "9"', (self.repo / "pyproject.toml").read_text())
        self.assertEqual((self.git("log", "-1", "--format=%s"), self.git("status", "--porcelain")), ("Release 1.3.0", ""))
        self.assertIn("- first (", self.git("tag", "-n9", "v1.3.0"))
        with self.assertRaisesRegex(RecordError, "nothing was committed"):
            comeback.release(self.ctx, str(self.repo), "patch", yes=True)

    def test_a_release_is_pushed_only_when_asked(self):
        with self.assertRaisesRegex(RecordError, "no branch on a server"):
            comeback.release(self.ctx, str(self.repo), "minor", yes=True, push=True)
        server = self.tmp / "server.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(server)], check=True)
        self.git("remote", "add", "origin", str(server))
        self.git("push", "-qu", "origin", "main")
        shown = comeback.release(self.ctx, str(self.repo), "minor", push=True)
        self.assertEqual((shown["to"], shown["pushed"], shown["made"]), (f"{server} main", False, False))
        self.assertFalse(comeback.release(self.ctx, str(self.repo), "minor", yes=True)["pushed"])
        self.assertEqual(self.git("ls-remote", "--tags", "origin"), "")
        self.commit("b.txt", "b", "feat: second")
        self.assertTrue(comeback.release(self.ctx, str(self.repo), "minor", yes=True, push=True)["pushed"])
        self.assertIn("refs/tags/v1.4.0^{}", self.git("ls-remote", "--tags", "origin"))
        # Somebody else pushed meanwhile: neither the branch nor the tag goes there.
        other = self.tmp / "other"
        subprocess.run(["git", "clone", "-q", str(server), str(other)], check=True)
        for argv in (["config", "user.name", "O"], ["config", "user.email", "o@example.org"], ["commit", "-q", "--allow-empty", "-m", "theirs"], ["push", "-q"]):
            subprocess.run(["git", "-C", str(other), *argv], check=True, capture_output=True)
        self.commit("c.txt", "c", "feat: third")
        with self.assertRaisesRegex(RecordError, "made here, but it was not pushed"):
            comeback.release(self.ctx, str(self.repo), "minor", yes=True, push=True)
        self.assertNotIn("v1.5.0", self.git("ls-remote", "--tags", "origin"))
        self.assertEqual(comeback._without_password("https://me:key@git.example/x.git"), "https://git.example/x.git")

    def test_what_is_in_the_way(self):
        (self.repo / "pyproject.toml").write_text("changed")
        with self.assertRaisesRegex(RecordError, "not committed"):
            comeback.release(self.ctx, str(self.repo), "2.0.0", yes=True)
        self.git("checkout", "-q", "--", "pyproject.toml")
        self.git("checkout", "-qb", "other")
        with self.assertRaisesRegex(RecordError, "not on main"):
            comeback.release(self.ctx, str(self.repo), "minor", yes=True)

    def test_a_failure_puts_the_files_back(self):
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        before = (self.repo / "pyproject.toml").read_text()
        with self.assertRaisesRegex(RecordError, "as before"):
            comeback.release(self.ctx, str(self.repo), "minor", yes=True)
        self.assertEqual(((self.repo / "pyproject.toml").read_text(), self.git("status", "--porcelain"), self.git("tag")), (before, "", ""))


if __name__ == "__main__":
    unittest.main()
