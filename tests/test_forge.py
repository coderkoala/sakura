import json
import os
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import env_with_fake_bin, make_app, write_executable

from sakura import forge

DAY = date(2026, 12, 26)


class ForgeCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo, self.bin = self.tmp / "home" / "shop", self.tmp / "bin"
        self.repo.mkdir(parents=True)
        self.bin.mkdir()
        self.git("init", "-qb", "main")
        self.shas = [self.commit(name) for name in ("one", "two", "three", "four")]
        patch = mock.patch.dict("os.environ", env_with_fake_bin(self.bin))
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.ctx = self.app.executor.context()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Ram", "-c", "user.email=r@x.org", *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name):
        self.git("commit", "-q", "--allow-empty", "-m", name)
        return self.git("rev-parse", "HEAD")

    def github(self, **answers):
        """A gh that knows some answers by its first two words."""
        for name, answer in answers.items():
            (self.tmp / name).write_text(answer if isinstance(answer, str) else json.dumps(answer))
        write_executable(self.bin / "gh", f'#!/bin/sh\necho "$@" >> {self.tmp}/asked\nf={self.tmp}/$1_$2\n[ -f "$f" ] && cat "$f" && exit 0\necho "no answer for $1 $2" >&2\nexit 1\n')

    def run_of(self, number, sha, conclusion, **more):
        return {"databaseId": number, "workflowName": "Tests", "status": "completed", "conclusion": conclusion, "headSha": sha, "displayTitle": f"run {number}", "createdAt": f"2026-12-2{number}T10:00:00Z", "attempt": 1,
                "url": f"https://github.com/x/y/actions/runs/{number}", **more}


class CheckTests(ForgeCase):
    LOG = "\n".join(["unit\tInstall\t2026-12-24T10:00:00.1Z 0 errors", "unit\tRun tests\t2026-12-24T10:00:01.1Z \x1b[31mFAIL: test_total (shop.Test)\x1b[0m",
                     "unit\tRun tests\t2026-12-24T10:00:01.2Z AssertionError: 3 != 4", "other\tLint\t2026-12-24T10:00:01.2Z fine", "unit\tRun tests\t2026-12-24T10:00:02.2Z ##[error]Process completed with exit code 1."])

    def test_red_since_when_and_why(self):
        one, two, three, four = self.shas
        self.github(run_list=[self.run_of(1, one, "success"), self.run_of(2, three, "failure"), self.run_of(3, four, "failure"), self.run_of(4, four, "", status="in_progress")], run_view=self.LOG)
        self.app.records.add("fix", "totals", fields={"error": "FAIL: test_total AssertionError", "fix": "count the free one"})
        row = forge.checks(self.ctx, self.repo)["workflows"][0]
        self.assertEqual((row["state"], row["running"], row["red_since"]["commit"], row["wavers"]), ("failure", True, three[:9], 0))
        self.assertEqual([each.split(": ")[1] for each in row["suspects"]], ["three", "two"], "what came after the last green one, up to the first red one")
        self.assertEqual((row["error"]["step"], row["error"]["lines"][:2]), ("Run tests", ["FAIL: test_total (shop.Test)", "AssertionError: 3 != 4"]))
        said = "\n".join(forge.check_lines({"branch": "main", "workflows": [row]}))
        self.assertIn("count the free one", said)

    def test_it_asks_the_project_that_the_branch_belongs_to(self):
        self.git("remote", "add", "origin", "https://github.com/maker/shop.git")
        self.git("remote", "add", "mine", "git@github.com:ram/shop.git")
        self.assertEqual(forge.project(self.ctx, self.repo), ["--repo", "maker/shop"])
        self.git("config", "branch.main.remote", "mine")
        self.github(run_list=[])
        self.assertEqual(forge.check_lines(forge.checks(self.ctx, self.repo)), ["GitHub has no runs for main of ram/shop."])
        self.assertIn("--repo ram/shop", (self.tmp / "asked").read_text())

    def test_a_test_that_wavers(self):
        self.github(run_list=[self.run_of(1, self.shas[0], "failure"), self.run_of(2, self.shas[0], "success"), self.run_of(3, self.shas[1], "success", attempt=2)])
        row = forge.checks(self.ctx, self.repo)["workflows"][0]
        self.assertEqual((row["state"], row["wavers"]), ("success", 2))

    def test_no_green_run_no_log_and_no_gh(self):
        self.github(run_list=[self.run_of(1, self.shas[0], "failure"), self.run_of(2, self.shas[1], "failure")])
        row = forge.checks(self.ctx, self.repo)["workflows"][0]
        self.assertEqual((row["red_since"]["title"], row["suspects"], row["error"]), ("run 1", [], None))
        self.assertIn("no log", "\n".join(forge.check_lines({"branch": "main", "workflows": [row]})))
        for branch in ("--web", "-x"):
            with self.assertRaises(forge.ForgeError):
                forge.checks(self.ctx, self.repo, branch)
        (self.tmp / "run_list").write_text("oops")
        with self.assertRaises(forge.ForgeError):
            forge.checks(self.ctx, self.repo)
        with mock.patch("sakura.forge.shutil.which", return_value=None), self.assertRaises(forge.ForgeError):
            forge.checks(self.ctx, self.repo)


class PullTests(ForgeCase):
    def test_the_groups(self):
        def pull(number, **more):
            return {"number": number, "title": f"p{number}", "author": {"login": "me"}, "isDraft": False, "reviewDecision": "", "reviewRequests": [], "statusCheckRollup": [{"conclusion": "SUCCESS"}], "mergeable": "MERGEABLE",
                    "updatedAt": "2026-12-25T10:00:00Z", "url": "https://github.com/x/y/pull/1", **more}
        self.github(api_user="me\n", pr_list=[pull(1), pull(2, author={"login": "ram"}, reviewRequests=[{"login": "me"}]), pull(3, reviewDecision="CHANGES_REQUESTED"), pull(4, statusCheckRollup=[{"conclusion": "FAILURE"}]),
                                              pull(5, isDraft=True), pull(6, reviewDecision="REVIEW_REQUIRED"), pull(7, statusCheckRollup=[]), pull(8, author={"login": "ram"}), pull(9, mergeable="CONFLICTING", updatedAt="2026-12-01T10:00:00Z")])
        output = forge.pulls(self.ctx, [self.repo], DAY)
        self.assertEqual({name: [each["number"] for each in rows] for name, rows in output["groups"].items()},
                         {"yours to review": [2], "changes wanted": [3], "checks are red": [4], "ready to merge": [1], "waiting for a review": [9, 6, 7], "drafts": [5], "of others": [8]})
        self.assertIn("conflicts, quiet for 25 days", "\n".join(forge.pull_lines(output)))
        (self.tmp / "pr_list").unlink()
        self.assertEqual(len(forge.pulls(self.ctx, [self.repo], DAY)["problems"]), 1)


class IncidentTests(ForgeCase):
    def test_the_page(self):
        now = datetime.now(timezone.utc)
        entry = lambda minutes, text: json.dumps({"MESSAGE": text, "__REALTIME_TIMESTAMP": str(int((now - timedelta(minutes=minutes)).timestamp() * 1e6)), "_SYSTEMD_UNIT": "shop.service"})
        rows = [entry(30, f"worker {number} died") for number in range(5)] + [entry(20, "password=hunter2hunter2"), "not json"]
        (self.tmp / "journal").write_text("\n".join(rows))
        write_executable(self.bin / "journalctl", f'#!/bin/sh\necho "$@" >> {self.tmp}/asked\ncase "$*" in *--user*) ;; *) cat {self.tmp}/journal;; esac\n')
        self.app.records.add("repo", "shop", fields={"path": str(self.repo)})
        target = self.tmp / "page.md"
        forge.incident(self.app, "Shop is down", target, units=["shop.service"], now=now + timedelta(seconds=5))
        page = target.read_text()
        self.assertEqual(page.count("worker 0 died"), 1)
        self.assertIn("(and 4 more like it)", page)
        self.assertNotIn("hunter2", page)
        self.assertIn("commit in shop", page)
        self.assertLess(page.index("worker 0"), page.index("commit in shop"))
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o600)
        with self.assertRaises(forge.ForgeError):
            forge.incident(self.app, "again", target)
        with self.assertRaises(forge.ForgeError):
            forge.incident(self.app, "x", self.tmp / "other.md", units=["--flush"])


if __name__ == "__main__":
    unittest.main()
