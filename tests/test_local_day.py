import os
import re
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from sakura.db import local_day
from sakura.goals import _ts_date

SOURCE = Path(__file__).resolve().parents[1] / "src" / "sakura"


class LocalDayTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, {"TZ": "Asia/Kathmandu"})
        patch.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(patch.stop)

    def test_the_first_hours_belong_to_the_new_day(self):
        self.assertEqual(local_day("2026-12-26T18:20:00+00:00"), "2026-12-27")
        self.assertEqual(local_day("2026-12-26T18:10:00Z"), "2026-12-26")
        self.assertEqual((local_day("2026-12-26"), local_day(None), local_day("x")), ("2026-12-26", None, None))
        self.assertEqual(_ts_date("2026-12-26T23:00:00+00:00"), date(2026, 12, 27))

    def test_no_day_is_cut_out_of_a_stored_time(self):
        cut = re.compile(r"_at\"\]\)?\[:10\]|fromisoformat\((?:each|goal|item|row)\[\"\w+_at\"\]\)\.date\(\)")
        self.assertEqual([f"{path.name}:{number}" for path in SOURCE.glob("*.py") for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if cut.search(line)], [])
