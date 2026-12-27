import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app

from sakura import abroad
from sakura.capabilities import CapabilityError
from sakura.contacts import city_today
from sakura.focus_cli import _run

PLACES = {"results": [{"name": "Paris", "admin1": "Île-de-France", "country": "France", "latitude": 48.853, "longitude": 2.348}, {"name": "Paris", "admin1": "Texas", "country": "United States", "latitude": 33.66, "longitude": -95.55}]}


class AbroadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        self.asked = []

    def get(self, address):
        self.asked.append(address)
        day = city_today().isoformat()
        said = PLACES if "geocoding" in address else {"daily": {"time": [day], "temperature_2m_min": [3], "temperature_2m_max": [9], "precipitation_sum": [2], "weather_code": [61]}}
        return SimpleNamespace(url=address, text=json.dumps(said))

    def test_place_and_forecast(self):
        found = abroad.look("Paris", self.get)
        self.assertEqual(abroad.lines(found)[0], "Today: 3 to 9°C, light rain, 2 mm of rain")
        self.assertEqual((found["place"], found["others"]), ("Paris, Île-de-France, France", ["Paris, Texas, United States"]))
        self.assertEqual(abroad.look("Paris, Texas", self.get)["place"], "Paris, Texas, United States")
        self.assertIn("latitude=33.66", self.asked[-1])
        with self.assertRaisesRegex(CapabilityError, "knows no place"):
            abroad.look("Paris, Peru", self.get)

    def test_each_city_is_asked_for_each_time(self):
        with mock.patch.object(abroad, "fetch", self.get):
            for _ in range(2):
                first = self.app.executor.execute("nepal.abroad", {"city": "Paris"}, actor="model", source="model")
                self.assertEqual((first.status, self.asked), ("approval_required", []))
            self.app.approvals.approve(first.approval_id, first.args_digest)
            other = self.app.executor.execute("nepal.abroad", {"city": "London"}, actor="model", source="model", approval_id=first.approval_id)
            self.assertNotEqual((other.status, len(self.asked)), ("succeeded", 2))
            self.assertEqual(self.asked, [])
        self.assertIn("nepal.towns", self.app.executor.execute("nepal.abroad", {"city": "Pokhara"}).error or "")

    def test_a_command_that_needs_a_yes_asks_for_it(self):
        with mock.patch.object(abroad, "fetch", self.get):
            for typed, code in (("n", 1), ("y", 0)):
                out, args = io.StringIO(), SimpleNamespace(json=False)
                with mock.patch("sys.stdin", mock.Mock(isatty=lambda: True)), mock.patch("builtins.input", lambda _: typed), redirect_stdout(out), redirect_stderr(io.StringIO()):
                    self.assertEqual(_run(self.app, args, "nepal.abroad", {"city": "Paris"}), code)
        self.assertIn("Paris, Île-de-France, France.", out.getvalue())

    def test_what_was_just_approved_is_no_memory(self):
        question, entry = "what is the weather in Paris?", SimpleNamespace(knows_until="")
        said = lambda steps: self.app.planner._unchecked(question, "It rains today.", steps, entry, None)
        self.assertTrue(said([]))
        self.assertEqual(said([{"capability_id": "nepal.abroad", "status": "succeeded"}]), "")

    def test_text_as_an_answer_is_printed_as_it_is(self):
        out = io.StringIO()
        with mock.patch.object(self.app.registry.get("time.now"), "answer_fn", lambda *_: "noon"), redirect_stdout(out):
            _run(self.app, SimpleNamespace(json=False), "time.now", {})
        self.assertEqual(out.getvalue(), "noon\n")
