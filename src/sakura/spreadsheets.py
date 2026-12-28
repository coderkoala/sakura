"""The tables of a spreadsheet (.xlsx, .ods) as text, one line for each row. Only what is stored is read: no formula is worked out, no macro and no link is followed."""

import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

MOST_XML = 30_000_000  # bytes of one part, unpacked
MOST_ROWS = 20_000
MOST_COLUMNS = 256
Sheets = dict[str, dict[tuple[int, int], str]]


class SheetError(ValueError):
    pass


def _part(book: zipfile.ZipFile, name: str) -> ET.Element:
    try:
        with book.open(name) as file:
            data = file.read(MOST_XML + 1)
    except KeyError as exc:
        raise SheetError("a part is missing") from exc
    if len(data) > MOST_XML:
        raise SheetError("too large")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"\x00" in data[:200]:  # a spreadsheet has neither; they can blow up while they are read
        raise SheetError("unusual contents")
    return ET.fromstring(data)


def _bare(tag: str) -> str:
    return tag.rpartition("}")[2]


def _all(root: ET.Element, name: str) -> Iterable[ET.Element]:
    return (each for each in root.iter() if _bare(each.tag) == name)


def _get(element: ET.Element, name: str) -> str:
    """An attribute, whatever its namespace."""
    return next((value for key, value in element.attrib.items() if _bare(key) == name), "")


def _dated(book: zipfile.ZipFile) -> list[bool]:
    """For each cell style whether its number is a day."""
    if "xl/styles.xml" not in book.namelist():
        return []
    root = _part(book, "xl/styles.xml")
    own = {_get(each, "numFmtId"): re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", _get(each, "formatCode")).lower() for each in _all(root, "numFmt")}
    looks = next(iter(_all(root, "cellXfs")), None)
    return [] if looks is None else [(number := _get(each, "numFmtId")) in {"14", "15", "16", "17", "22"} or bool(re.search(r"[yd]", own.get(number, ""))) for each in looks if _bare(each.tag) == "xf"]


def _column(where: str) -> int:
    """B7 is in column 2."""
    count = 0
    for letter in re.sub(r"[^A-Z]", "", where.upper()):
        count = count * 26 + ord(letter) - 64
    return count


def _xlsx(book: zipfile.ZipFile) -> Sheets:
    shared = ["".join(each.text or "" for each in _all(item, "t")) for item in _all(_part(book, "xl/sharedStrings.xml"), "si")] if "xl/sharedStrings.xml" in book.namelist() else []
    main, dated = _part(book, "xl/workbook.xml"), _dated(book)
    begin = datetime(1904, 1, 1) if any(_get(each, "date1904") in ("1", "true") for each in _all(main, "workbookPr")) else datetime(1899, 12, 30)
    places = {_get(each, "Id"): _get(each, "Target").removeprefix("/").removeprefix("xl/") for each in _all(_part(book, "xl/_rels/workbook.xml.rels"), "Relationship")}
    sheets: Sheets = {}
    for sheet in _all(main, "sheet"):
        target = places.get(next((value for key, value in sheet.attrib.items() if key.endswith("}id")), ""), "")
        if not target.startswith("worksheets/"):  # a chart has a sheet of its own
            continue
        cells = sheets[_get(sheet, "name") or "Sheet"] = {}
        at = 0
        for row in _all(_part(book, f"xl/{target}"), "row"):
            at = int(_get(row, "r") or at + 1)
            if at > MOST_ROWS:
                break
            column = 0
            for cell in _all(row, "c"):
                column = _column(_get(cell, "r")) or column + 1
                if column > MOST_COLUMNS:
                    continue
                kind, value = _get(cell, "t"), next((each.text or "" for each in _all(cell, "v")), "")
                if kind == "s":
                    value = shared[int(value)] if value.isdecimal() and int(value) < len(shared) else ""
                elif kind == "inlineStr":
                    value = "".join(each.text or "" for each in _all(cell, "t"))
                elif kind == "b":
                    value = "TRUE" if value == "1" else "FALSE"
                elif value and kind in ("", "n"):
                    value = _number(value, _get(cell, "s"), dated, begin)
                if value:
                    cells[at, column] = value
    return sheets


def _number(value: str, style: str, dated: list[bool], begin: datetime) -> str:
    try:
        number = float(value)
    except ValueError:
        return value
    if style.isdecimal() and int(style) < len(dated) and dated[int(style)] and 0 < number < 2_958_466:
        day = begin + timedelta(days=round(number * 86400) / 86400)
        return f"{day:%Y-%m-%d}" if number == int(number) else f"{day:%Y-%m-%d %H:%M}"
    return f"{number:.10g}" if abs(number) < 1e15 else value


def _times(element: ET.Element, what: str) -> int:
    said = _get(element, f"number-{what}-repeated")
    return int(said) if said.isdecimal() else 1


def _ods(book: zipfile.ZipFile) -> Sheets:
    sheets: Sheets = {}
    for table in _all(_part(book, "content.xml"), "table"):
        cells = sheets[_get(table, "name") or "Sheet"] = {}
        at = 1
        for row in _all(table, "table-row"):
            found, column = {}, 1
            for cell in row:
                if _bare(cell.tag) not in ("table-cell", "covered-table-cell"):
                    continue
                kind = _get(cell, "value-type")
                text = "\n".join("".join(each.itertext()) for each in cell if _bare(each.tag) == "p")
                value = _get(cell, "date-value").replace("T", " ") if kind == "date" else _get(cell, "value") if kind == "float" else text
                times = _times(cell, "columns")
                if value:
                    found.update({each: value for each in range(column, min(column + times, MOST_COLUMNS + 1))})
                column += times
            times = _times(row, "rows")
            for each in range(at, min(at + times, MOST_ROWS + 1)) if found else ():
                cells.update({(each, column): value for column, value in found.items()})
            at += times
    return sheets


def sheets_of(path: Path) -> Sheets:
    """For each sheet its cells, by row and column from 1. SheetError when it is damaged, has a password or is no spreadsheet."""
    try:
        with zipfile.ZipFile(path) as book:
            sheets = _xlsx(book) if path.suffix.lower() == ".xlsx" else _ods(book)
    except (zipfile.BadZipFile, zlib.error, ET.ParseError, RuntimeError, NotImplementedError, OSError, ValueError, OverflowError) as exc:
        raise exc if isinstance(exc, SheetError) else SheetError(str(exc)) from exc
    if not sheets:
        raise SheetError("there is no sheet in it")
    return sheets


def text_of(path: Path) -> str:
    lines: list[str] = []
    for name, cells in sheets_of(path).items():
        rows: dict[int, list[str]] = {}
        for (at, column), value in sorted(cells.items()):
            row = rows.setdefault(at, [])
            row += [""] * (column - 1 - len(row)) + [" ".join(value.split())]
        if rows:
            lines += ["", f"Sheet {name}:", *(" | ".join(row) for row in rows.values())]
    return "\n".join(lines).strip()
