import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import capabilities, limits
from sakura.brief import build_daily_brief
from sakura.fleet import evaluate_status, order
from sakura.jobs import WAITS
from sakura.journeys import trip_sheet
from sakura.records import RecordError
from sakura.remote import STATUS_SCRIPT, _parse_status

TODAY = date(2026, 12, 26)
GB = 1024**3


class LimitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.addCleanup(limits.apply, self.tmp / "none")

    def test_paths_and_words(self):
        docs = self.tmp / "docs"
        for name, text in (("open.md", "The garden plan"), ("closed/letter.md", "From the lawyer"), ("work.md", "About Project  Falcon and money")):
            (docs / name).parent.mkdir(parents=True, exist_ok=True)
            (docs / name).write_text(text)
        (self.tmp / "way").symlink_to(docs / "closed")
        self.app.documents.add(docs)
        count = lambda: self.app.db.conn.execute("SELECT COUNT(*) FROM doc_documents").fetchone()[0]
        self.assertEqual(count(), 3)
        self.assertEqual(limits.change(self.app, str(docs / "closed")), 1)
        self.assertEqual(limits.change(self.app, "project falcon"), 1)
        self.assertEqual(count(), 1)
        for path, closed in ((docs / "closed" / "letter.md", True), (self.tmp / "way" / "letter.md", True), (docs / "closed2.md", False), (docs / "open.md", False)):
            self.assertEqual(capabilities.is_sensitive_path(path), closed, path)
        self.app.documents.refresh()
        self.assertEqual(count(), 1)
        self.assertEqual((capabilities.off_limits("PROJECT-FALCON!"), capabilities.off_limits("project falconry")), ("project falcon", None))
        draft = self.app.drafts.add(to=["a@example.org"], subject="Hi", body="About project falcon")
        self.assertIn("off_limits", str(self.app.drafts.check(draft["id"])))
        self.app.records.add("task", "Call about Project Falcon", due=TODAY.isoformat())
        self.app.records.add("bill", "Falcon project rent", due=TODAY.isoformat())
        said = str(build_daily_brief(self.app, TODAY))
        self.assertNotIn("Project Falcon", said)
        self.assertIn("Falcon project rent", said)
        limits.change(self.app, "Project Falcon", drop=True)
        self.assertIsNone(capabilities.off_limits("project falcon"))
        for wrong in ("/", "~", "ab", "# x"):
            with self.subTest(wrong), self.assertRaises(RecordError):
                limits.change(self.app, wrong)
        with self.assertRaises(RecordError):
            limits.change(self.app, "never there", drop=True)

    @unittest.skipUnless(shutil.which("age") and shutil.which("age-keygen"), "age is not installed")
    def test_sealed_notes(self):
        store = self.tmp / "secrets"
        store.mkdir()
        subprocess.run(["age-keygen", "-o", str(store / "identity.age")], check=True, capture_output=True)
        public = subprocess.run(["age-keygen", "-y", str(store / "identity.age")], check=True, capture_output=True, text=True).stdout
        (store / "recipients.txt").write_text(public)
        with mock.patch.dict(os.environ, {"SAKURA_DOTFILES_SECRETS_DIR": str(store)}):
            os.environ.pop("DOTFILES_AGE_IDENTITY", None)
            path = limits.seal(self.app, "Bad / week..", "slept 3 hours\n")
            self.assertEqual((path.stat().st_mode & 0o777, b"slept" in path.read_bytes(), limits.sealed(self.app)[0]["title"]), (0o600, False, "Bad week"))
            self.assertTrue(capabilities.is_sensitive_path(path))
            with mock.patch("sakura.limits.subprocess.run") as run:
                limits.unseal(self.app, "1")
            argv = run.call_args.args[0]
            self.assertEqual(subprocess.run(argv, capture_output=True, text=True, check=True).stdout, "slept 3 hours\n")
            for wrong in (lambda: limits.unseal(self.app, "2"), lambda: limits.unseal(self.app, "1", "/none"), lambda: limits.seal(self.app, "x", " "), lambda: limits.seal(self.app, "//", "x")):
                with self.assertRaises(RecordError):
                    wrong()

    def test_a_job_waits_for_the_network(self):
        there = self.tmp / "there"
        self.app.jobs.online = lambda: False
        waits = self.app.jobs.submit_command(["touch", str(there)], ["test", "-e", str(there)], when_online=True)
        self.app.jobs.submit_command(["true"], ["true"])
        self.assertEqual(len(self.app.jobs.run_pending()), 1)
        job = self.app.jobs.get(waits["id"])
        self.assertEqual((job["state"], job["error"], job["attempts"], there.exists()), ("queued", WAITS, 0, False))
        self.app.jobs.online = lambda: True
        self.app.jobs.run_pending()
        job = self.app.jobs.get(waits["id"])
        self.assertEqual((job["state"], job["error"], there.exists()), ("succeeded", None, True))

    def test_the_computer_with_the_free_card(self):
        here = _parse_status(subprocess.run(["sh", "-c", STATUS_SCRIPT], capture_output=True, text=True, check=True).stdout)
        self.assertIsInstance(here["gpus"], list)
        base = "box\n6.1\n8\n0.5 0.4 0.3 1/100 999\n100.0 200.0\nMemTotal: 1000 kB\nMemAvailable: 900 kB\n/dev/a 100 50 50 50% /\nbad.service loaded failed\n--gpu\n"
        cards = {"small": "RTX 3060, 12288, 1024, 0\n", "busy": "A, 24576, 1000, 99\n", "amd": f"amdgpu, {16 * GB}, {GB}, 3\namdgpu, {20 * GB}, 0, 100\n", "none": "", "odd": "Tesla, [N/A], 1, 2\n"}
        hosts = [evaluate_status(name, "development", _parse_status(base + text)) for name, text in cards.items()]
        self.assertEqual(hosts[0]["facts"]["failed_units"], ["bad.service"])
        self.assertEqual([each["name"] for each in order({"hosts": hosts}, list(cards))], ["amd", "busy", "small", "none", "odd"])
        self.assertEqual(order({"hosts": hosts}, ["amd"])[0]["gpu"]["busy_percent"], 3, "of two cards the idle one")
        self.assertEqual([each["name"] for each in order({"hosts": hosts}, ["none", "small"])], ["small", "none"])

    def test_a_question_asked_by_a_job_brings_its_answer(self):
        self.app.records.add("bill", "Rent", due=TODAY.isoformat())
        self.app.jobs.submit_capability("records.due", {}, interval_seconds=604800)
        self.app.jobs.run_pending()
        self.assertIn("Rent", self.app.db.conn.execute("SELECT body FROM notifications").fetchone()["body"])

    def test_the_trip_sheet(self):
        start = TODAY + timedelta(days=5)
        self.app.records.add("trip", "Annapurna trek", fields={"from": start.isoformat(), "until": (start + timedelta(days=9)).isoformat(), "country": "Nepal"}, today=TODAY)
        self.app.contacts.add("Sita", phones=["+977 9800000000"], tags=["emergency"])
        text = trip_sheet(self.app.executor.context(), "Annapurna", TODAY)
        for part in ("Sita: +977", "ambulance 102", "Permits, with numbers"):
            self.assertIn(part, text)
        self.assertNotIn("Embassy", text)


if __name__ == "__main__":
    unittest.main()
