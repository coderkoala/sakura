"""The time zone of a place by the name that people use."""

from __future__ import annotations

import unittest
from datetime import date

from sakura import zones
from sakura.builtins import _resolve_timezone
from sakura.capabilities import CapabilityError
from sakura.everyday import meant


class Zones(unittest.TestCase):
    def test_places(self):
        for place, zone in (("India", "Asia/Kolkata"), ("Boston", "America/New_York"), ("california", "America/Los_Angeles"), ("Pokhara", "Asia/Kathmandu"), ("the UK", "Europe/London"), ("China", "Asia/Shanghai"), ("London right now", "Europe/London"), ("Asia/Tokyo", "Asia/Tokyo"), ("new york", "America/New_York")):
            with self.subTest(place):
                self.assertEqual(_resolve_timezone(place), zone)
        with self.assertRaisesRegex(CapabilityError, "I do not know the time zone of Atlantis. Name a large city near it"):
            _resolve_timezone("atlantis")

    def test_every_city_has_a_zone_that_exists(self):
        self.assertEqual([zone for zone in zones._CITIES if zone not in zones.timezone_names()], [])
        places = [each for many in zones._CITIES.values() for each in many.split()]
        self.assertEqual(sorted({each for each in places if places.count(each) > 1}), [])

    @unittest.skipUnless(zones._countries(), "no table of countries on this computer")
    def test_countries(self):
        self.assertEqual(zones.of_place("Germany"), "Europe/Berlin")
        for country in ("USA", "the US", "Australia", "Brazil"):
            with self.subTest(country), self.assertRaisesRegex(ValueError, "has more than one time. Name a city there"):
                zones.of_place(country)

    def test_the_day_there_and_the_time_later(self):
        today = date(2026, 12, 30)
        self.assertEqual(meant("What day is it in Tokyo?", today).args, {"timezone": "tokyo"})
        self.assertEqual(meant("What time is it in the US?", today).args, {"timezone": "us"})
        later = meant("What time is it in ten minutes?", today)
        self.assertEqual(later.say({"local_time": "2026-12-30T23:55:00+05:45"}), "Thursday, 0:05.")
        self.assertNotEqual(getattr(meant("What's the date in Nepali?", today), "args", {}).get("timezone"), "nepali")


if __name__ == "__main__":
    unittest.main()
