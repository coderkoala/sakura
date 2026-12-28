"""Spreadsheets as text: what is stored, as somebody would read it."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from test_step5 import make_xlsx

from sakura.document_read import _read
from sakura.spreadsheets import SheetError, sheets_of, text_of

MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
ODS = """<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:spreadsheet>
<table:table table:name="Bills"><table:table-row><table:table-cell office:value-type="string"><text:p>rent</text:p></table:table-cell><table:table-cell table:number-columns-repeated="2"/><table:table-cell office:value-type="float" office:value="28000"><text:p>28,000</text:p></table:table-cell></table:table-row>
<table:table-row table:number-rows-repeated="1000000"><table:table-cell table:number-columns-repeated="16000"/></table:table-row>
<table:table-row table:number-rows-repeated="2"><table:table-cell office:value-type="date" office:date-value="2027-01-05"><text:p>5 Jan</text:p></table:table-cell></table:table-row></table:table></office:spreadsheet></office:body></office:document-content>"""


class SheetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def test_a_table(self):
        make_xlsx(self.tmp / "a.xlsx", [["month", "food"], ["November", "16200"]])
        self.assertEqual(text_of(self.tmp / "a.xlsx"), "Sheet Sheet1:\nmonth | food\nNovember | 16200")

    def edited(self, name, changes):
        make_xlsx(self.tmp / "plain.xlsx", [["x"]])
        with zipfile.ZipFile(self.tmp / "plain.xlsx") as old, zipfile.ZipFile(self.tmp / name, "w") as new:
            for each in {*old.namelist(), *changes}:
                new.writestr(each, changes.get(each) or old.read(each))
        return self.tmp / name

    def test_days_numbers_and_gaps(self):
        path = self.edited("b.xlsx", {
            "xl/styles.xml": f'<styleSheet {MAIN}><numFmts><numFmt numFmtId="170" formatCode="yyyy\\-mm\\-dd"/><numFmt numFmtId="171" formatCode="&quot;day&quot; 0"/></numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="170"/><xf numFmtId="171"/></cellXfs></styleSheet>',
            "xl/worksheets/sheet1.xml": f'<worksheet {MAIN}><sheetData><row r="2"><c r="A2" s="1"><v>46357</v></c><c r="C2" s="2"><v>7</v></c><c r="D2" t="b"><v>1</v></c><c r="E2"><f>A1+B1</f><v>0.30000000000000004</v></c></row></sheetData></worksheet>'})
        self.assertEqual(text_of(path), "Sheet Sheet1:\n2026-12-01 |  | 7 | TRUE | 0.3")

    def test_what_is_refused(self):
        bomb = self.edited("bomb.xlsx", {"xl/worksheets/sheet1.xml": f'<!DOCTYPE x [<!ENTITY a "aaaa">]><worksheet {MAIN}><sheetData><row r="1"><c r="A1"><v>&a;</v></c></row></sheetData></worksheet>'})
        (self.tmp / "no.xlsx").write_text("no")
        for path in (bomb, self.tmp / "no.xlsx", self.tmp / "none.xlsx"):
            with self.assertRaises(SheetError):
                sheets_of(path)

    def test_libreoffice(self):
        with zipfile.ZipFile(self.tmp / "c.ods", "w") as book:
            book.writestr("content.xml", ODS)
        self.assertEqual(sheets_of(self.tmp / "c.ods"), {"Bills": {(1, 1): "rent", (1, 4): "28000"}})
        self.assertEqual(text_of(self.tmp / "c.ods"), "Sheet Bills:\nrent |  |  | 28000", "what stands below a million empty rows is not looked for")

    def test_it_is_read_like_any_paper(self):
        make_xlsx(self.tmp / "Household.xlsx", [["rent", "28000"]])
        read = _read(type("Ctx", (), {"cwd": str(self.tmp)})(), {"path": "Household.xlsx", "part": 1})
        self.assertIn("rent | 28000", read["text"])


if __name__ == "__main__":
    unittest.main()
