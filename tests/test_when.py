import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from support import make_app

from sakura.captures import parse_capture
from sakura.jobs import parse_when

LATE = datetime(2026, 12, 26, 18, 40, tzinfo=timezone.utc)  # 00:25 on the 27th in Nepal
NEPAL = timezone(timedelta(hours=5, minutes=45))


class LocalTimes(unittest.TestCase):
    """A time in words is the owner's own, however the present moment was given."""

    def setUp(self):
        before = os.environ.get("TZ")
        os.environ["TZ"] = "Asia/Kathmandu"
        time.tzset()

        def back():
            os.environ.pop("TZ", None) if before is None else os.environ.__setitem__("TZ", before)
            time.tzset()

        self.addCleanup(back)

    def test_words_and_dates_without_a_zone(self):
        for words, due in (("tomorrow 9am", "2026-12-28T03:15:00+00:00"), ("today 18:00", "2026-12-27T12:15:00+00:00"), ("9am", "2026-12-27T03:15:00+00:00"),
                           ("2027-01-03 09:00", "2027-01-03T03:15:00+00:00"), ("2027-01-03T09:00Z", "2027-01-03T09:00:00+00:00"), ("+2h", "2026-12-26T20:40:00+00:00")):
            for now in (LATE, LATE.astimezone(NEPAL)):
                with self.subTest(words, now=now):
                    self.assertEqual(parse_when(words, now), due)
        self.assertEqual(parse_when("9am", LATE.astimezone(timezone(timedelta(hours=1)))), "2026-12-27T08:00:00+00:00", "a zone that was given stays")

    def test_reminders_and_captures(self):
        self.assertEqual(parse_capture("remind: call Ram tomorrow 9am", now=LATE)["fields"]["at"], "2026-12-28T03:15:00+00:00")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "home").mkdir()
            app = make_app(Path(tmp).resolve())
            self.addCleanup(app.close)
            due = datetime.fromisoformat(app.jobs.submit_reminder("call Ram", due_at="tomorrow 9am")["due_at"]).astimezone(NEPAL)
            self.assertEqual((due.hour, due.minute, due.date()), (9, 0, datetime.now(NEPAL).date() + timedelta(days=1)))


if __name__ == "__main__":
    unittest.main()
