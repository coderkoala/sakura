import tempfile
import unittest
from pathlib import Path

from sakura import chart
from sakura.capabilities import CapabilityError
from sakura.instant import answer_now
from sakura.talk import spoken
from support import make_app

LOG = "time,temp,hum\n2026-12-31 08:00,18.2,51\n2026-12-31 12:00,22.9,44\n2026-12-31 16:00,24.1,40\n2026-12-31 20:00,19.7,49\n"


class ChartTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def table(self, text, name="log.csv"):
        path = self.home / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_the_numbers_and_the_points(self):
        out = chart.read(self.table(LOG), "temperature")
        self.assertEqual((out["column"], out["highest"], out["lowest"], out["average"]), ("temp", {"value": 24.1, "at": "2026-12-31 16:00"}, {"value": 18.2, "at": "2026-12-31 08:00"}, 21.225))
        rows = out["drawing"].split("\n")
        self.assertEqual(sum(row.count("●") for row in rows), 4)
        self.assertEqual([rows[0].index("●") - rows[0].index("┤") - 1, rows[9].index("●") - rows[9].index("┤") - 1], [39, 0])  # two thirds of the way, and the beginning

    def test_days_that_are_missing_leave_room(self):
        out = chart.read(self.table("date,kg\n2026-12-01,75\n2026-12-02,74.8\n2026-12-20,\n2026-12-31,74\n"))
        self.assertEqual((out["rows"], out["left_out"], out["last"]["value"]), (3, 1, 74.0))
        self.assertIn("1 row without a number left out", chart.said(out))
        places = sorted(row.index("●") for row in out["drawing"].split("\n") if "●" in row)
        self.assertLess(places[1] - places[0], 4)
        self.assertGreater(places[2] - places[1], 50)

    def test_a_table_with_commas_and_names(self):
        out = chart.read(self.table("month;amount\nOctober;1.234,50\nNovember;890,00\nDecember;2.010,75\n"))
        self.assertEqual((out["highest"], out["lowest"]["at"]), ({"value": 2010.75, "at": "December"}, "November"))
        self.assertIn("November ██", out["drawing"])

    def test_what_cannot_be_drawn_is_said(self):
        log = self.table(LOG)
        for column, said in (("pressure", "There are: temp, hum"), ("", "say which column: temp, hum")):
            with self.assertRaisesRegex(CapabilityError, said):
                chart.read(log, column)
        with self.assertRaisesRegex(CapabilityError, "no column"):
            chart.read(self.table("a,b\nx,y\n"))
        with self.assertRaisesRegex(CapabilityError, "no rows"):
            chart.read(self.table("a,b\n"))
        flat = chart.read(self.table("n,v\na,5\nb,5\n"), kind="line")
        self.assertIn("●", flat["drawing"])
        self.assertIn("only 5", chart.said(chart.read(self.table("n,v\na,5\n"))))

    def test_asked_for_in_a_sentence(self):
        app = make_app(self.home)
        self.addCleanup(app.close)
        log = self.table(LOG)
        said = answer_now(app, f"Make a chart of the temperature in {log}").answer
        self.assertTrue(said.startswith("temp in log.csv: highest 24.1 at 2026-12-31 16:00"))
        self.assertIn("●", said)
        self.assertNotRegex(spoken(said), "[●┤│└·]")
        self.assertRegex(spoken(said), r"highest 24\.1 at Thursday 31 December at 16:00, .* average 21\.2\d, last 19\.7\.$")
        self.assertIsNone(answer_now(app, f"Make a chart of the pressure in {log}"), "the model asks which one")


if __name__ == "__main__":
    unittest.main()
