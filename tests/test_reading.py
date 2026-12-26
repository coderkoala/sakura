import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app

from sakura import palette, reading
from sakura.records import RecordError

LEASE = "Lease of a flat\nThe tenant pays 20,000 rupees a month.\n\fEither side may end the lease with 35 days of notice in writing.\nThe deposit is two months of rent.\n"


class ReadingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def says(self, *answers):
        self.asked = []
        rest = list(answers)

        def think(app, task, source, text, **more):
            self.asked.append((task, text))
            return rest.pop(0) if len(rest) > 1 else rest[0]

        patch = mock.patch.object(reading, "think", think)
        patch.start()
        self.addCleanup(patch.stop)

    def test_quotes_are_looked_up(self):
        parts = [("page 1", "Pay 20,000 rupees  a\nmonth."), ("page 2", "35 days of notice in writing.")]
        found = reading.checked('Thirty-five days.\nQUOTE: "35 days of notice, in writing"\n- **QUOTE:** 90 days of notice\nQUOTE: a', parts)
        self.assertEqual((found["answer"], found["quotes"], found["wrong_quotes"]), ("Thirty-five days.", [{"text": "35 days of notice, in writing", "place": "page 2"}], 1 + 1))
        self.assertTrue(reading.checked("The text does not say.", parts)["silent"])

    def test_a_question_to_a_paper(self):
        path = self.tmp / "lease.pdf"
        path.write_text("x")
        self.says("35 days.\nQUOTE: Either side may end the lease with 35 days of notice in writing.")
        with mock.patch("sakura.filing.text_of", return_value=LEASE):
            found = reading.ask_paper(self.app, path, "how much notice")
        self.assertEqual([each["place"] for each in found["quotes"]], ["page 2"])
        self.assertIn("[page 1]", self.asked[0][1])
        plain = self.tmp / "lease.md"
        plain.write_text(LEASE.replace("\f", ""))
        self.assertEqual([each["place"] for each in reading.ask_paper(self.app, plain, "how much notice")["quotes"]], ["lines 1-4"])
        for bad in (self.tmp / "none.pdf", self.tmp / "id_rsa"):
            (self.tmp / "id_rsa").write_text("a b c d e f")
            with self.subTest(bad), self.assertRaises(RecordError):
                reading.ask_paper(self.app, bad, "x")

    def test_the_parts_that_fit(self):
        parts = [(f"page {number}", f"filler words number {number} " * 60) for number in range(20)]
        parts[13] = ("page 13", "The deposit is two months of rent. " * 10)
        used = reading.fitting(parts, "how high is the deposit", 900)
        self.assertIn("page 13", [place for place, _ in used])
        self.assertLess(len(used), 6)
        self.assertEqual(reading.fitting(parts[:1], "x", 5000), parts[:1])

    def test_a_long_page_is_read_in_parts(self):
        text = "\n".join(f"line {number} says something here" for number in range(3000))
        self.assertEqual("".join(reading.pieces(text, 1000)), text)
        self.says("- a point\nQUOTE: line 1 says something here")
        found = reading.sum_up(self.app, "Page", text)
        self.assertEqual(len(self.asked), reading.MOST_PARTS + 1)
        self.assertLess(found["read"], 99)
        self.assertEqual(found["quotes"][0]["text"], "line 1 says something here")

    def test_a_command_that_fails(self):
        self.app.records.add("fix", "Missing module", fields={"error": "ModuleNotFoundError: No module named yaml", "fix": "pip install pyyaml"})
        self.says("A module is missing.\nQUOTE: No module named yaml")
        screen = io.StringIO()
        with contextlib.redirect_stderr(screen):
            good = reading.run_and_explain(self.app, [sys.executable, "-c", "print('fine')"])
            self.assertEqual((good["code"], self.asked), (0, []))
            bad = reading.run_and_explain(self.app, [sys.executable, "-c", "raise ModuleNotFoundError('No module named yaml')"])
        self.assertIn("fine", screen.getvalue())
        self.assertEqual((bad["code"], bad["known"][0]["fix"], bad["quotes"][0]["text"]), (1, "pip install pyyaml", "No module named yaml"))
        with self.assertRaises(RecordError):
            reading.run_and_explain(self.app, [str(self.tmp / "nothing")])

    def test_no_model_is_no_crash(self):
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(reading, "think", side_effect=RecordError("asleep")):
            self.assertEqual(reading.run_and_explain(self.app, ["false"]).get("problem"), None)
            self.assertEqual(reading.run_and_explain(self.app, ["sh", "-c", "echo oh no; exit 3"])["problem"], "asleep")

    def test_clip(self):
        page = SimpleNamespace(url="https://x.example/a", blocks=["Battery life is ten hours", "The screen is good", "battery LIFE again"])
        self.assertEqual(len(reading.clip(self.app, "x", "battery life", lambda address: page)), 2)
        self.assertEqual(reading.clip(self.app, "x", "battery life", lambda address: page), [])
        self.assertEqual({each["fields"]["source"] for each in self.app.records.list("highlight")}, {"https://x.example/a"})
        with self.assertRaises(RecordError):
            reading.clip(self.app, "x", "price", lambda address: page)

    def test_palette(self):
        self.app.records.add("task", "Tax form")
        rows = palette.entries(self.app.executor.context(), {"up": "whether all is up"})
        self.assertEqual({each["kind"] for each in rows}, {"task", "command"})
        for number, each in enumerate(rows):
            line = palette.as_row(number, {**each, "more": "a\tb\nc"})
            self.assertEqual((line.count("\t"), line.count("\n")), (2, 0))
        for code, out, expected in ((0, "1\tx\n", rows[1]), (130, "", None), (0, "99\tx", None)):
            with mock.patch("shutil.which", return_value="/usr/bin/fzf"), mock.patch("subprocess.run", return_value=SimpleNamespace(returncode=code, stdout=out)):
                self.assertEqual(palette.choose(rows), expected)


if __name__ == "__main__":
    unittest.main()
