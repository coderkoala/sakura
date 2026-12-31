"""Parts, projects made by hand, and filament."""

import contextlib
import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from sakura import workshop as w
from sakura.capabilities import CapabilityError
from sakura.records import RecordError
from support import make_app

FACES = ((0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3))


def corners(side):
    return [(x, y, z) for x in (0, side) for y in (0, side) for z in (0, side)]


def cube(side=20.0, faces=FACES):
    points = corners(side)
    return b"\0" * 80 + struct.pack("<I", len(faces)) + b"".join(struct.pack("<12fH", 0, 0, 0, *points[a], *points[b], *points[c], 0) for a, b, c in faces)


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)
        self.store = self.app.records

    def test_numbers_in_front_and_numbers_in_names(self):
        for text, meant in {"12 ESP32 boards": (12, "ESP32 boards"), "10k resistor": (1, "10k resistor"), "2 10k resistors": (2, "10k resistors"), "40x M3 screws": (40, "M3 screws"), "M3 screws x40": (40, "M3 screws"),
                            "3 mm drill": (1, "3 mm drill"), "2 3 mm drills": (2, "3 mm drills"), "1N4007 diode": (1, "1N4007 diode"), "5 pcs 1N4007": (5, "1N4007"), "a pump": (1, "pump"), "two rolls of solder": (2, "rolls of solder")}.items():
            self.assertEqual(w.amount(text), meant, text)

    def test_parts_come_and_go(self):
        w.put_in(self.store, ["12 ESP32 boards", "40 10k resistors"], "blue drawer")
        w.put_in(self.store, ["10 10k resistor"])
        self.assertEqual(w.stock(self.store, "10k resistors")["parts"], [{"name": "10k resistors", "count": 50, "place": "blue drawer", "short": False}])
        with self.assertRaisesRegex(RecordError, "only 12"):
            w.take_out(self.store, ["13 ESP32"])
        with self.assertRaisesRegex(RecordError, "not among"):
            w.take_out(self.store, ["2 10k resistors", "1 servo"])
        self.assertEqual(w.stock(self.store, "10k")["parts"][0]["count"], 50, "all or nothing")
        rows, _none = w.take_out(self.store, ["50 10k resistors"])
        self.assertTrue(rows[0]["short"])

    def test_which_part_is_meant(self):
        w.put_in(self.store, ["5 10k resistors", "5 220 ohm resistors", "3 IRLZ44N"])
        with self.assertRaisesRegex(RecordError, "fits several"):
            w.one_part(self.store, "resistor")
        self.assertEqual(w.one_part(self.store, "220Ω resistor")["title"], "220 ohm resistors")
        self.assertEqual(w.one_part(self.store, "MOSFET IRLZ44N")["title"], "IRLZ44N")
        self.assertIsNone(w.one_part(self.store, "100k resistor"))

    def test_what_a_project_lacks(self):
        self.store.add("build", "Plant waterer", fields={"needs": ["1 ESP32", "2 10k resistors", "3 10k resistors", "1 pump"]})
        w.put_in(self.store, ["2 ESP32 boards", "4 10k resistors"])
        out = w.lacking(self.store, "the plant waterer project")
        self.assertEqual(out["to_buy"], ["1 10k resistors", "1 pump"], "a part that is needed twice is not counted twice")
        w.take_out(self.store, ["1 ESP32"], "plant waterer")
        self.assertEqual(self.store.log_of(self.store.find("Plant waterer")["id"])[0]["note"], "Used 1 ESP32 boards")
        with self.assertRaisesRegex(RecordError, "There are: Plant waterer"):
            w.lacking(self.store, "bird feeder")

    def test_the_model_asks_and_undo_takes_it_back(self):
        run = lambda tool, actor="user", **args: self.app.executor.execute(tool, args, actor=actor, source="model" if actor == "model" else "cli", ctx=self.app.executor.context(), interactive_approver=lambda _payload: True)
        asked = self.app.executor.execute("records.stock_in", {"what": ["3 servos"]}, actor="model", source="model", ctx=self.app.executor.context())
        self.assertEqual(asked.status, "approval_required")
        done = run("records.stock_in", what=["3 servos"], place="red box")
        self.assertEqual(done.status, "succeeded", done.error)
        run("records.stock_out", what=["2 servos"])
        self.assertEqual(w.stock(self.store, "servo")["parts"][0]["count"], 1)
        run("undo.last")
        self.assertEqual(w.stock(self.store, "servo")["parts"][0]["count"], 3)

    def test_what_is_used_up_is_no_item(self):
        run = lambda tool, **args: self.app.executor.execute(tool, args, actor="model", source="model", ctx=self.app.executor.context())
        self.assertIn("records.stock_in", run("records.add", kind="item", title="Solder", note="quantity: 2").error)
        self.assertIn("records.stock_in", run("records.add", kind="item", title="2 rolls of solder").error)
        for fine in ("27 inch monitor", "Passport", "2 TB disk", "Bicycle"):
            self.assertEqual(run("records.add", kind="item", title=fine).status, "approval_required", fine)
        w.put_in(self.store, ["2 rolls of solder"], "toolbox", 1)
        self.assertFalse(w.stock(self.store, "solder")["parts"][0]["short"])
        self.assertTrue(w.take_out(self.store, ["one roll of solder"])[0][0]["short"], "down to one is when to buy")

    def test_a_cube(self):
        path = self.home / "cube.stl"
        path.write_bytes(cube())
        out = w.filament(path, infill=100, price=1000)
        self.assertEqual((out["volume"], out["grams"], out["cost"], out["size"], out["closed"]), (8.0, 9.9, 9.92, [20, 20, 20], True))
        self.assertAlmostEqual(w.filament(path, infill=0)["grams"], 24 * 0.1 * 1.24, delta=0.06)
        path.write_bytes(cube(faces=FACES[:-2]))
        self.assertIn("holes", " ".join(w.filament_lines(w.filament(path))))
        path.write_bytes(cube(2.0))
        self.assertIn("tiny", " ".join(w.filament_lines(w.filament(path))))

    def test_what_the_slicer_wrote(self):
        prusa, cura, orca = (self.home / name for name in ("a.gcode", "b.gcode", "c.gcode"))
        prusa.write_text("M104 S215\nM140 S60\n" + "G1 X1 Y1 E1\n" * 60_000 + "; filament used [mm] = 5234.10\n; filament used [g] = 15.61\n; estimated printing time (normal mode) = 1h 12m 9s\n; filament_type = PLA\n; layer_height = 0.2\n; fill_density = 15%\n; retract_length = 0.8\n")
        out = w.sliced(prusa, 2800.0)
        self.assertEqual((out["minutes"], out["grams"], out["meters"], out["cost"], out["nozzle"], out["retraction"], out["infill"]), (72, 15.6, 5.2, 43.71, 215, 0.8, 15))
        self.assertIn("1 h 12 min, 15.6 g of PLA", w.sliced_lines(out)[0])
        cura.write_text(";FLAVOR:Marlin\n;TIME:4329\n;Filament used: 5.2341m\n;Layer height: 0.2\nM109 S200\n")
        out = w.sliced(cura, copies=2)
        self.assertEqual((out["minutes"], out["meters"], out["nozzle"]), (144, 10.5, 200))
        self.assertAlmostEqual(out["grams"], 31.2, delta=0.1)
        orca.write_text("; model printing time: 50m 1s; total estimated time: 57m 30s\n; total filament length [mm] : 1000.0,2000.0\n; total filament weight [g] : 3.0,6.0\n")
        self.assertEqual([w.sliced(orca)[each] for each in ("minutes", "grams", "meters")], [58, 9.0, 3.0])
        orca.write_text("G28\n")
        with self.assertRaises(CapabilityError):
            w.sliced(orca)

    def test_other_files(self):
        points = corners(20)
        text = self.home / "text.stl"
        text.write_text("solid cube\n" + "".join("facet normal 0 0 0\nouter loop\n" + "".join("vertex {} {} {}\n".format(*points[at]) for at in face) + "endloop\nendfacet\n" for face in FACES) + "endsolid\n")
        self.assertEqual(w.filament(text)["volume"], 8.0)
        box = self.home / "cube.3mf"
        with zipfile.ZipFile(box, "w") as made:
            made.writestr("3D/3dmodel.model", '<model unit="centimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources><object id="1"><mesh><vertices>' + "".join('<vertex x="{}" y="{}" z="{}"/>'.format(*(each / 10 for each in point)) for point in points)
                          + "</vertices><triangles>" + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in FACES) + "</triangles></mesh></object></resources></model>")
        self.assertEqual(w.filament(box)["volume"], 8.0)
        for name, data in (("a.stl", b"solid nothing"), ("b.stl", cube()[:-9]), ("c.3mf", b"PK no")):
            (self.home / name).write_bytes(data)
            with self.assertRaises(CapabilityError):
                w.filament(self.home / name)

    def test_the_commands(self):
        from sakura.workshop_cli import add_parser
        import argparse

        def command(*words):
            parser, out = argparse.ArgumentParser(), io.StringIO()
            add_parser(parser.add_subparsers())
            args = parser.parse_args(words)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = args.func(self.app, args)
            return code, out.getvalue()

        self.assertIn("No project yet", command("build")[1])
        w.put_in(self.store, ["2 ESP32"], "box")
        self.assertIn("To buy: 1 pump", command("build", "new", "waterer", "--needs", "1 ESP32", "1 pump")[1])
        self.assertIn("one leg smoked", command("build", "log", "waterer", "one", "leg", "smoked")[1])
        self.assertIn("finished, after 1 day and 1 diary entry.", command("build", "done", "waterer")[1])
        self.assertEqual(command("build", "show", "waterer")[0], 1)


if __name__ == "__main__":
    unittest.main()
