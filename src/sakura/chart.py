"""A column of a CSV file as a drawing in the terminal. It is counted and drawn here: a model took 79 seconds and put the points in the wrong place."""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, VerificationResult, check_sensitive_path, resolve_path

MOST_BYTES, MOST_ROWS = 20_000_000, 200_000
WIDE, HIGH, MOST_BARS = 60, 10, 30
DATES = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d", "%Y-%m", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%d/%m/%Y", "%H:%M:%S", "%H:%M")


def _number(text: str, comma: bool) -> float | None:
    text = text.strip().replace("\u00a0", "")
    if comma:
        text = text.replace(".", "").replace(",", ".") if "," in text else text
    elif re.fullmatch(r"-?\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?", text):
        text = text.replace(",", "")
    return float(text) if re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", text) else None


def _moment(text: str) -> datetime | None:
    text = re.sub(r"(?:Z|[+-]\d\d:?\d\d|\.\d+(?:Z|[+-]\d\d:?\d\d)?)$", "", text.strip()) if "T" in text or ":" in text else text.strip()
    for form in DATES:
        try:
            return datetime.strptime(text, form)
        except ValueError:
            continue
    return None


def table(path: Path) -> tuple[list[str], list[list[str]], bool]:
    """The names of the columns, the rows, and whether numbers are written with a comma."""
    if path.stat().st_size > MOST_BYTES:
        raise CapabilityError(f"{path.name} is larger than {MOST_BYTES // 1_000_000} MB")
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    head = text.split("\n", 1)[0]
    mark = max(",;\t", key=head.count)
    if not head.count(mark):
        mark = ","
    rows = []
    for row in csv.reader(io.StringIO(text), delimiter=mark):
        if any(each.strip() for each in row):
            rows.append(row)
        if len(rows) > MOST_ROWS:
            raise CapabilityError(f"{path.name} has more than {MOST_ROWS} rows")
    if len(rows) < 2:
        raise CapabilityError(f"{path.name} has no rows to draw")
    names = [" ".join("".join(ch for ch in each if ch.isprintable()).split())[:40] or f"column {at}" for at, each in enumerate(rows[0], 1)]
    if all(_number(each, mark == ";") is not None for each in rows[0]):  # there is no line with names
        names, rows = [f"column {at}" for at in range(1, len(rows[0]) + 1)], [rows[0], *rows]
    return names, [[*row, *[""] * (len(names) - len(row))][: len(names)] for row in rows[1:]], mark == ";"


def _meant(wanted: str, names: list[str], fit: list[int]) -> int:
    """The column that was asked for: temp and temperature are the same."""
    if not wanted:
        if len(fit) == 1:
            return fit[0]
        raise CapabilityError(f"say which column: {', '.join(names[at] for at in fit[:12])}")
    said = re.sub(r"[^\w]+", " ", wanted.lower()).split()
    known = {at: re.sub(r"[^\w]+|_", " ", names[at].lower()).split() for at in fit}
    for same in (lambda a, b: a == b, lambda a, b: min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a))):
        found = [at for at, words in known.items() if words and (all(any(same(one, word) for word in words) for one in said) or all(any(same(one, word) for one in said) for word in words))]
        if len(found) == 1:
            return found[0]
    raise CapabilityError(f"there is no single column {wanted!r} with numbers. There are: {', '.join(names[at] for at in fit[:12])}")


def _short(number: float) -> str:
    return f"{number:.2f}".rstrip("0").rstrip(".") if abs(number) < 100_000 else f"{number:.4g}"


def read(path: Path, column: str = "", kind: str = "") -> dict[str, Any]:
    names, rows, comma = table(path)
    numbers = {at: [_number(row[at], comma) for row in rows] for at in range(len(names))}
    fit = [at for at, column_ in numbers.items() if sum(each is not None for each in column_) >= max(1, len(rows) // 2)]
    dated = ([_moment(row[at]) for row in rows] for at in range(len(names)) if at not in fit)
    moments = next((found for found in dated if all(found)), None)
    if not fit:
        raise CapabilityError(f"no column of {path.name} has numbers")
    at = _meant(column, names, fit)
    words = next((each for each in range(len(names)) if each not in fit), None)
    points = [(index, value) for index, value in enumerate(numbers[at]) if value is not None]
    labels = [" ".join("".join(ch for ch in rows[index][words] if ch.isprintable()).split())[:20] if words is not None else f"row {index + 1}" for index, _value in points]
    values = [value for _index, value in points]
    when = [moments[index] for index, _value in points] if moments else None
    if when and when != sorted(when):
        order = sorted(range(len(when)), key=lambda each: when[each])
        labels, values, when = [labels[each] for each in order], [values[each] for each in order], [when[each] for each in order]
    kind = kind or ("bars" if when is None and words is not None and len(values) <= MOST_BARS else "line")
    if kind == "bars" and len(values) > MOST_BARS:
        raise CapabilityError(f"{len(values)} bars are too many to see. Ask for a line")
    high, low = max(range(len(values)), key=values.__getitem__), min(range(len(values)), key=values.__getitem__)
    out = {"file": path.name, "column": names[at], "rows": len(values), "left_out": len(rows) - len(values), "highest": {"value": values[high], "at": labels[high]}, "lowest": {"value": values[low], "at": labels[low]},
           "average": round(sum(values) / len(values), 3), "first": labels[0], "last": {"value": values[-1], "at": labels[-1]}, "ordered": when is not None}
    return {**out, "drawing": _bars(labels, values) if kind == "bars" else _line(labels, values, when)}


def _bars(labels: list[str], values: list[float]) -> str:
    wide, most = max(map(len, labels)), max(map(abs, values)) or 1
    return "\n".join(f"{label:>{wide}} {'█' * max(round(abs(value) / most * 40), 1 if value else 0)} {_short(value)}" for label, value in zip(labels, values))


def _line(labels: list[str], values: list[float], when: list[datetime] | None) -> str:
    """Each point where it belongs, also when the times between them are not the same."""
    low, high = min(values), max(values)
    span = high - low or 1.0
    length = (when[-1] - when[0]).total_seconds() if when else 0
    place = [round((when[at] - when[0]).total_seconds() / length * (WIDE - 1)) if when and length else round(at / max(1, len(values) - 1) * (WIDE - 1)) for at in range(len(values))]
    grouped: dict[int, list[float]] = {}
    for x, value in zip(place, values):
        grouped.setdefault(x, []).append(value)
    row_of = lambda value: round((high - value) / span * (HIGH - 1))  # noqa: E731
    field = [[" "] * WIDE for _row in range(HIGH)]
    known = sorted(grouped)
    middle = {x: sum(some) / len(some) for x, some in grouped.items()}
    for left, right in zip(known, known[1:]):
        for x in range(left + 1, right):
            field[row_of(middle[left] + (middle[right] - middle[left]) * (x - left) / (right - left))][x] = "·"
    for x, some in grouped.items():  # where many fall together, from the lowest to the highest
        for row in range(row_of(max(some)), row_of(min(some)) + 1):
            field[row][x] = "●"
    marks = {0: _short(high), HIGH // 2: _short(high - span * (HIGH // 2) / (HIGH - 1)), HIGH - 1: _short(low)}
    wide = max(map(len, marks.values()))
    lines = [f"{marks.get(at, ''):>{wide}} {'┤' if at in marks else '│'}{''.join(row).rstrip()}" for at, row in enumerate(field)]
    return "\n".join([*lines, f"{'':>{wide}} └{'─' * WIDE}", f"{'':>{wide}}  {labels[0]}{labels[-1]:>{max(1, WIDE - len(labels[0]))}}"])


def said(output: dict[str, Any]) -> str:
    """The numbers in one sentence. This is what is read aloud, too."""
    if output["rows"] == 1:
        return f"{output['column']} in {output['file']}: only {_short(output['last']['value'])}, at {output['last']['at']}."
    left = f" {output['left_out']} row{'' if output['left_out'] == 1 else 's'} without a number left out." if output["left_out"] else ""
    return (f"{output['column']} in {output['file']}: highest {_short(output['highest']['value'])} at {output['highest']['at']}, lowest {_short(output['lowest']['value'])} at {output['lowest']['at']}, average {_short(output['average'])}"
            + (f", last {_short(output['last']['value'])}" if output["ordered"] else "") + f".{left}")


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path = resolve_path(args["path"], ctx.cwd)
    check_sensitive_path(path)
    if not path.is_file():
        raise CapabilityError(f"there is no file {path}")
    return {**read(path, args.get("column") or "", {"line": "line", "bars": "bars"}.get(args.get("kind") or "", "")), "note": "Copy `drawing` into a code block exactly as it is, and never draw one yourself."}


def chart_capabilities() -> list[Capability]:
    return [Capability(
        id="files.chart", description="A chart of one column of a CSV file, drawn as text, with its highest, lowest and average value and when they were.",
        args={"path": ArgSpec("str", "the CSV file", required=True), "column": ArgSpec("str", "which column, by its name; may be left out when only one has numbers", max_length=100), "kind": ArgSpec("str", "else what fits", choices=("line", "bars"))},
        risk=frozenset({"read"}), permission="read one table", idempotency="read-only; safe to retry", rollback="none needed (read-only)", on_shelf=True, timeout_s=30.0,
        preview_fn=lambda args, ctx: {"mutates": False, "effect": f"draw a column of {args['path']}"}, run_fn=_run,
        verify_fn=lambda ctx, args, output: VerificationResult(_run(ctx, args) == output, "counted again, the same"),
        answer_fn=lambda ctx, args, output: [said(output), *output["drawing"].split("\n")], phrases=("make a chart", "draw a graph", "plot the temperature", "highest value in the csv", "warmest in the log", "average of a column"))]
