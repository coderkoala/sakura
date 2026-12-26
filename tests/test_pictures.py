import json
import os
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import env_with_fake_bin, make_app, write_executable

from sakura import pictures
from sakura.filing import FilingError
from sakura.history import search
from sakura.machine import KEY

TODAY = date(2026, 12, 26)
ESEWA = "eSewa\nPayment Successful\nPaid to: Bhat Bhateni\nTransaction Code: 0AB12CD\nDate: 2026-12-24\nTotal Amount Rs. 1,250.50\n"


class PictureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "bin").mkdir()
        (self.tmp / "home").mkdir()
        write_executable(self.tmp / "bin" / "tesseract", '#!/bin/sh\ncat "$1"\n')
        patch = mock.patch.dict("os.environ", env_with_fake_bin(self.tmp / "bin"))
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def file(self, name, text):
        path = self.tmp / "home" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return str(path)

    def test_what_a_receipt_says(self):
        found = pictures.read_receipt(ESEWA, TODAY)
        self.assertEqual(found, {"amount": "1250.50", "currency": "NPR", "day": "2026-12-24", "who": "Bhat Bhateni", "through": "eSewa", "number": "0AB12CD"})
        cases = {
            "Corner Cafe\nSubtotal 90.00\nVAT 11.70\nTotal 101.70\n25/12/2026": ("101.70", "2026-12-25", "Corner Cafe"),
            "Corner Cafe\nTotal $12.50\n5/12/2026": ("12.50", None, "Corner Cafe"),
            "Shop\nTea 40\nMilk 60": (None, None, "Shop"),
            "Shop\nTotal: 1,00,250\n2030-01-01": ("100250", None, "Shop"),
        }
        for text, expected in cases.items():
            with self.subTest(text):
                found = pictures.read_receipt(text, TODAY)
                self.assertEqual((found["amount"], found["day"], found["who"]), expected)
        self.assertEqual(pictures.read_receipt("Shop here\nTotal $12.50", TODAY)["currency"], "USD")

    def test_a_receipt_is_kept_once_and_only_when_told(self):
        path = self.file("pay.png", ESEWA)
        self.assertIsNone(pictures.receipt(self.app, path, TODAY)["saved"])
        self.assertEqual(self.app.captures.export_expenses(), [])
        saved = pictures.receipt(self.app, path, TODAY, yes=True)["saved"]
        row = self.app.captures.export_expenses()[0]
        self.assertEqual((row["amount"], row["spent_on"], row["note"]), ("1250.50", "2026-12-24", "Bhat Bhateni (eSewa)"))
        self.assertEqual(pictures.receipt(self.app, path, TODAY, yes=True)["known"], saved)
        other = self.file("again.png", ESEWA + "a second screenshot")
        self.assertEqual(pictures.receipt(self.app, other, TODAY, yes=True)["known"], saved)
        self.assertEqual(len(self.app.captures.export_expenses()), 1)
        unclear = self.file("tea.png", "Tea house\nTea 40\nMilk 60")
        with self.assertRaisesRegex(FilingError, "--amount"):
            pictures.receipt(self.app, unclear, TODAY, yes=True)
        self.assertTrue(pictures.receipt(self.app, unclear, TODAY, amount="100", day="2026-12-20", yes=True)["saved"])

    def test_scan(self):
        path = self.file("white_board.png", "Launch plan: zebra first, then giraffe")
        made = pictures.scan(self.app, path)
        self.assertEqual(made["title"], "white board")
        self.assertEqual([each["ref"] for each in search(self.app.executor.context(), "giraffe")["items"]], [f"scan #{made['id']}"])
        self.file("white_board.png", "Launch plan: only the ostrich")
        self.assertEqual(pictures.scan(self.app, path)["id"], made["id"])
        self.assertEqual(search(self.app.executor.context(), "giraffe")["count"], 0)
        self.assertEqual(pictures.scan(self.app, self.file("b/white_board.png", "another board with words"))["title"], "white board (2)")
        for bad in (self.file("empty.png", " "), self.file("id_rsa", "PRIVATE KEY text and more"), str(self.tmp / "none.png")):
            with self.subTest(bad), self.assertRaises(FilingError):
                pictures.scan(self.app, bad)

    def test_media(self):
        now = datetime.now(timezone.utc)
        root = self.tmp / "home" / "m"
        self.file("m/a.jpg", "x" * 100)
        self.file("m/deep/b.jpg", "x" * 100)
        self.file("m/c.jpg", "y" * 100)
        self.file("m/film.part", "z")
        os.utime(root / "film.part", (time.time() - 3 * 86400,) * 2)
        for name in ("with.mkv", "without.mkv"):
            with (root / name).open("wb") as handle:
                handle.truncate(201 << 20 if name == "with.mkv" else 202 << 20)
        self.file("m/with.en.srt", "hello")
        found = pictures.media(root, now)
        self.assertEqual((found["photos"], found["videos"]), (3, 2))
        self.assertEqual(found["copies"], [[str(root / "a.jpg"), str(root / "deep" / "b.jpg")]])
        self.assertEqual(found["copies_bytes"], 100)
        self.assertEqual(found["no_subtitles"], [str(root / "without.mkv")])
        self.assertEqual(found["unfinished"], [str(root / "film.part")])
        with self.assertRaises(FilingError):
            pictures.media(self.tmp / "nowhere", now)

    def test_heat(self):
        now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
        kept = [{"at": (now - timedelta(days=day)).isoformat(), "used": {}, "hot": 60 if day < 7 else 50, "failed": []} for day in range(14)]
        self.app.db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (KEY, json.dumps(kept)))
        found = pictures.heat(self.app.db, now)
        self.assertEqual((len(found["days"]), found["change"]), (14, 10))
        self.assertIsNone(pictures.heat(self.app.db, now + timedelta(days=60))["change"])


if __name__ == "__main__":
    unittest.main()
