"""The workshop: which parts are there and where, what a project of the owner's still needs, its diary, and how much filament a model takes.

A part is a record of the kind `part`; each entry in its log is what came or went, so the number there now is their sum, and undo is the one of all
records. A project is a record of the kind `build`, and its log is the diary.
"""

import math
import re
import struct
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, check_sensitive_path, resolve_path
from .contacts import city_today
from .records import RecordError, RecordStore
from .verify import VerificationResult

UNITS = r"(?:mm|cm|m|v|w|a|ma|mah|ah|ohms?|k|r|uf|nf|pf|µf|hz|khz|mhz|gb|mb|inch|bit|pin|ply|way)\b"
COUNTED = re.compile(rf"(?P<n>\d+(?:\.\d+)?)(?:\s*(?:x\s+|×\s*)|\s+(?:(?:pcs\.?|pieces?|of)\s+)?(?:of\s+)?)(?!{UNITS})(?P<what>[^\W_].*)", re.I)
NUMBERS = {word: float(number) for number, word in enumerate(("two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"), 2)}
AFTER = re.compile(r"(?P<what>.*\S)\s*[x×:]\s*(?P<n>\d+)", re.I)


GRAMS = re.compile(r"(?P<n>\d+(?:\.\d+)?)\s*(?P<unit>kg|kilos?|g|grams?) (?:of )?(?P<what>\S.*)", re.I)
A_FILAMENT = re.compile(r"\b(?:pla\+?|petg|abs|asa|tpu|nylon|pla-cf|petg-cf|hips|pva)(?![\w+])", re.I)


def amount(text: str) -> tuple[float, str]:
    """"12 ESP32 boards" is twelve; "10k resistor" and "3 mm drill" are one of each."""
    plain = " ".join(str(text).split()).strip(" ,.;")
    if match := re.fullmatch(r"(?:an?|one|the|some) (.+)", plain, re.I):
        return 1, match[1]
    if match := GRAMS.fullmatch(plain):  # material is counted in grams, so that a print can be taken off the spool
        what = match["what"]
        if A_FILAMENT.search(what):
            what = " ".join(re.sub(r"\b(?:spools?|rolls?|filament)\b(?: of\b)?", " ", what, flags=re.I).split()) + " filament"
        return round(float(match["n"]) * (1000 if match["unit"].lower().startswith("k") else 1), 2), f"g {what}"
    first, _space, rest = plain.partition(" ")
    if rest and first.lower() in NUMBERS:
        return NUMBERS[first.lower()], rest
    match = AFTER.fullmatch(plain) or COUNTED.fullmatch(plain)
    if match and float(match["n"]) > 0:
        return float(match["n"]), match["what"].strip()
    if not re.search(r"\w", plain):
        raise RecordError("say which part")
    return 1, plain


def _words(text: str) -> frozenset[str]:
    plain = re.sub(r"[ωΩ\u2126]", " ohm", text.lower()).replace("µ", "u")
    return frozenset(each.removesuffix("s") if len(each) > 3 else each for each in re.findall(r"[^\W_]+(?:[.,]\d+\w*)?", plain) if each not in ("the", "a", "an", "of", "my", "piece", "pieces", "roll", "rolls", "spool", "spools", "pack", "packs"))


def fitting(parts: list[dict[str, Any]], what: str) -> list[dict[str, Any]]:
    """The parts that are meant: the same words, else those that have all the words, else one whose type number is among them (a "MOSFET IRLZ44N")."""
    wanted = _words(what)
    if not wanted:
        return []
    same = [each for each in parts if _words(each["title"]) == wanted]
    more = [each for each in parts if wanted < _words(each["title"])]
    less = [each for each in parts if _words(each["title"]) < wanted and any(re.search(r"\d", word) for word in _words(each["title"]))]
    return same or more or less


def one_part(store: RecordStore, what: str) -> dict[str, Any] | None:
    found = fitting(store.list("part"), what)
    if len(found) > 1:
        raise RecordError(f"{what!r} fits several: {', '.join(each['title'] for each in found[:6])}")
    return found[0] if found else None


def build_of(store: RecordStore, name: str) -> dict[str, Any]:
    builds = store.list("build")
    wanted = _words(name) - {"project"}
    found = [each for each in builds if _words(each["title"]) == wanted] or [each for each in builds if wanted and wanted <= _words(each["title"])]
    if len(found) != 1:
        there = ", ".join(each["title"] for each in builds) or "none yet"
        raise RecordError(f"{name!r} fits several projects: {there}" if found else f"there is no project {name!r}. There are: {there}")
    return found[0]


def figure(number: float) -> str:
    return f"{number:g}" if number < 1e6 else f"{number:.0f}"


# ---------------------------------------------------------------------------
# what came, what went, what is missing


def coming_in(store: RecordStore, what: list[str], place: str = "") -> list[dict[str, Any]]:
    """What it would do, without doing it."""
    rows: list[dict[str, Any]] = []
    for text in what:
        number, name = amount(text)
        same = [each for each in store.list("part") if _words(each["title"]) == _words(name)]
        old = same[0] if same else None
        if any(_words(row["name"]) == _words(name) for row in rows):
            raise RecordError(f"{name} is named twice")
        rows.append({"id": old["id"] if old else None, "name": old["title"] if old else name, "add": number, "now": (old["count"] if old else 0) + number, "place": place or (old["fields"].get("place", "") if old else "")})
    return rows


def put_in(store: RecordStore, what: list[str], place: str = "", low: int | None = None) -> list[dict[str, Any]]:
    rows = coming_in(store, what, place)
    fields = {**({"place": place} if place else {}), **({"low": low} if low is not None else {})}
    for row in rows:
        if row["id"] is None:
            row["id"] = store.add("part", row["name"], fields=fields)["id"]
        elif fields:
            store.edit(row["id"], fields=fields)
        store.log(row["id"], value=row["add"])
    return rows


def going_out(store: RecordStore, what: list[str], build: str = "") -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    rows: list[dict[str, Any]] = []
    project = build_of(store, build) if build else None
    for text in what:
        number, name = amount(text)
        part = one_part(store, name)
        if part is None:
            raise RecordError(f"{name} is not among your parts. To put it in: sakura parts add {text!r}")
        if any(row["id"] == part["id"] for row in rows):
            raise RecordError(f"{part['title']} is named twice")
        if number > part["count"]:
            raise RecordError(f"there are only {figure(part['count'])} of {part['title']}, not {figure(number)}")
        left = round(part["count"] - number, 3)
        rows.append({"id": part["id"], "name": part["title"], "take": number, "now": left, "short": left <= part["fields"].get("low", 0)})
    return rows, project


def take_out(store: RecordStore, what: list[str], build: str = "") -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    rows, project = going_out(store, what, build)
    for row in rows:
        store.log(row["id"], value=-row["take"], note=f"for {project['title']}" if project else "")
    if project:
        store.log(project["id"], note="Used " + ", ".join(f"{figure(row['take'])} {row['name']}" for row in rows))
    return rows, project


def stock(store: RecordStore, words: str = "") -> dict[str, Any]:
    parts = store.list("part")
    found = fitting(parts, words) if words.strip() else parts
    if not found and words.strip():  # "resistor or LED": any of the words
        found = [each for each in parts if _words(words) & _words(each["title"] + " " + each["fields"].get("place", ""))]
    return {"asked": words.strip(), "all": len(parts), "parts": [{"name": each["title"], "count": each["count"], "place": each["fields"].get("place", ""), "short": each["short"]} for each in sorted(found, key=lambda each: each["title"].lower())[:100]]}


def lacking(store: RecordStore, build: str = "", needs: list[str] | None = None) -> dict[str, Any]:
    project = build_of(store, build) if build else None
    wanted = needs or (project["fields"].get("needs") or [] if project else [])
    if not wanted:
        raise RecordError(f"no parts are written down for {project['title']}: sakura build needs {project['title']!r} \"2 10k resistors\"" if project else "say which parts, or which project")
    parts, rows = store.list("part"), []
    used: dict[int, float] = {}
    for text in wanted:
        number, name = amount(text)
        found = fitting(parts, name)
        have, of = 0.0, ""
        if len(found) == 1:
            part = found[0]
            have, of = max(0, part["count"] - used.get(part["id"], 0)), part["title"]
            used[part["id"]] = used.get(part["id"], 0) + number
        rows.append({"need": number, "name": name, "have": have, "part": of, "place": found[0]["fields"].get("place", "") if len(found) == 1 else "", "missing": max(0, round(number - have, 3)),
                     "choose": [each["title"] for each in found[:6]] if len(found) > 1 else []})
    return {"build": project["title"] if project else "", "rows": rows, "to_buy": [f"{figure(row['missing'])} {row['name']}" for row in rows if row["missing"] and not row["choose"]]}


# ---------------------------------------------------------------------------
# in words


def stock_lines(output: dict[str, Any]) -> list[str]:
    if not output["parts"]:
        return [f"Nothing like {output['asked']!r} is among your {output['all']} kinds of parts." if output["asked"] and output["all"] else "No parts are written down yet. For example: sakura parts add \"40 10k resistors\" --in \"blue drawer\""]
    return [f"{figure(each['count'])} {each['name']}" + (f", {each['place']}" if each["place"] else "") + (" (buy again)" if each["short"] else "") for each in output["parts"]]


def lacking_lines(output: dict[str, Any]) -> list[str]:
    lines = []
    for row in output["rows"]:
        said = (f"which one: {', '.join(row['choose'])}?" if row["choose"] else f"there, {row['place'] or 'place not noted'}" if not row["missing"] else f"{figure(row['missing'])} missing" + (f", {figure(row['have'])} there" if row["have"] else ""))
        lines.append(f"{'?' if row['choose'] else 'x' if row['missing'] else 'ok'}  {figure(row['need'])} {row['name']}: {said}")
    return lines + ([f"To buy: {', '.join(output['to_buy'])}"] if output["to_buy"] else [] if any(row["choose"] for row in output["rows"]) else ["Everything is there."])


# ---------------------------------------------------------------------------
# filament

MATERIALS = {"pla": 1.24, "petg": 1.27, "abs": 1.04, "asa": 1.07, "tpu": 1.21, "nylon": 1.14, "pc": 1.20}  # grams for a cubic centimetre
MOST_BYTES, MOST_TRIANGLES = 200_000_000, 2_000_000
SCALE = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}


def triangles(path: Path) -> list[tuple[float, ...]]:
    """Nine numbers in millimetres for each triangle of an STL or 3MF file."""
    if path.stat().st_size > MOST_BYTES:
        raise CapabilityError(f"{path.name} is larger than {MOST_BYTES // 1_000_000} MB")
    if path.suffix.lower() == ".3mf":
        return _of_3mf(path)
    data = path.read_bytes()
    if len(data) >= 84 and len(data) == 84 + 50 * (many := int.from_bytes(data[80:84], "little")):
        if many > MOST_TRIANGLES:
            raise CapabilityError(f"{path.name} has {many} triangles, too many for me")
        return [each[3:12] for each in struct.iter_unpack("<12fH", data[84:])]
    numbers = [float(each) for row in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data) for each in row] if data.lstrip()[:5].lower() == b"solid" else []
    if not numbers or len(numbers) % 9:
        raise CapabilityError(f"{path.name} is no whole STL file")
    return [tuple(numbers[at : at + 9]) for at in range(0, len(numbers), 9)]


def _of_3mf(path: Path) -> list[tuple[float, ...]]:
    found: list[tuple[float, ...]] = []
    try:
        with zipfile.ZipFile(path) as box:
            for info in box.infolist():
                if not info.filename.lower().endswith(".model"):
                    continue
                if info.file_size > MOST_BYTES * 2:
                    raise CapabilityError(f"{path.name} is too large inside")
                tree = ElementTree.fromstring(box.read(info))
                scale = SCALE.get(tree.get("unit", "millimeter"), 1.0)
                for mesh in tree.findall(".//{*}mesh"):
                    points = [tuple(float(each.get(axis, "0")) * scale for axis in "xyz") for each in mesh.findall(".//{*}vertex")]
                    found += [(*points[int(each.get("v1", ""))], *points[int(each.get("v2", ""))], *points[int(each.get("v3", ""))]) for each in mesh.findall(".//{*}triangle")]
                    if len(found) > MOST_TRIANGLES:
                        raise CapabilityError(f"{path.name} has too many triangles for me")
    except (zipfile.BadZipFile, ElementTree.ParseError, ValueError, IndexError, KeyError, RuntimeError, NotImplementedError) as exc:
        if isinstance(exc, CapabilityError):
            raise
        raise CapabilityError(f"{path.name} is no whole 3MF file") from exc
    if not found:
        raise CapabilityError(f"there is no model in {path.name}")
    return found


def measure(shape: list[tuple[float, ...]]) -> dict[str, Any]:
    """Volume in cm3, surface in cm2, size in mm, and whether the surface is closed: only then is there a volume at all."""
    volume = area = 0.0
    sums = [0.0, 0.0, 0.0]
    for ax, ay, az, bx, by, bz, cx, cy, cz in shape:
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        volume += ax * nx + ay * ny + az * nz
        area += math.sqrt(nx * nx + ny * ny + nz * nz)
        sums[0] += nx
        sums[1] += ny
        sums[2] += nz
    if not math.isfinite(volume) or not math.isfinite(area) or area <= 0:
        raise CapabilityError("this file has no usable surface")
    size = [max(max(each[axis::3]) for each in shape) - min(min(each[axis::3]) for each in shape) for axis in range(3)]
    return {"volume": abs(volume) / 6000, "area": area / 200, "size": [round(each, 1) for each in size], "closed": math.sqrt(sum(each * each for each in sums)) < area * 1e-3}


def filament(path: Path, material: str = "pla", infill: int = 15, walls: float = 1.0, copies: int = 1, price: float | None = None) -> dict[str, Any]:
    """An estimate before slicing: a skin `walls` mm thick all around, and the rest filled to `infill` percent. Supports and waste are not in it."""
    found = measure(triangles(path))
    skin = min(found["volume"], found["area"] * walls / 10)
    used = (skin + (found["volume"] - skin) * infill / 100) * copies
    grams = used * MATERIALS[material]
    return {"file": path.name, "material": material, "infill": infill, "copies": copies, "size": found["size"], "volume": round(found["volume"], 1), "grams": round(grams, 1), "meters": round(used / (math.pi * 0.0875**2) / 100, 1),
            "cost": round(grams / 1000 * price, 2) if price is not None else None, "closed": found["closed"], "tiny": max(found["size"]) < 5}


def filament_lines(output: dict[str, Any]) -> list[str]:
    wide, deep, high = output["size"]
    many = f"{output['copies']} times {output['file']}" if output["copies"] > 1 else output["file"]
    lines = [f"{many}: about {output['grams']:g} g of {output['material'].upper()}, {output['meters']:g} m of 1.75 mm filament" + (f", {output['cost']:g} in money" if output["cost"] is not None else "") + ".",
             f"{wide:g} x {deep:g} x {high:g} mm, {output['infill']}% filled. An estimate without supports; the slicer knows better, and it knows the time."]
    lines += ["The surface has holes, so the volume may be wrong. Repair the model first."] if not output["closed"] else []
    lines += ["It is tiny. Perhaps it was drawn in inches or centimetres."] if output["tiny"] else []
    return lines


_SLICED = {  # what PrusaSlicer, OrcaSlicer, Bambu Studio and Cura write into the file themselves
    "time": r"(?:estimated printing time \(normal mode\)|total estimated time)\s*[=:]\s*([\dhdms ]+)|^;TIME:(\d+)",
    "grams": r"(?:total )?filament (?:used|weight) ?\[g\]\s*[=:]\s*([\d., ]+)",
    "mm": r"(?:total )?filament (?:used|length) ?\[mm\]\s*[=:]\s*([\d., ]+)",
    "metres": r"^;Filament used:\s*([\d.]+)m",
    "material": r"^; ?filament_type\s*[=:]\s*(\w+)",
    "layer": r"^; ?layer[_ ]height\s*[=:]\s*([\d.]+)",
    "infill": r"^; ?(?:fill_density|sparse_infill_density)\s*[=:]\s*([\d.]+)",
    "nozzle": r"^M10[49]\s[^;\n]*?S(\d{2,3})",
    "bed": r"^M1[49]0\s[^;\n]*?S(\d{2,3})",
    "retraction": r"^; ?(?:retract_length|retraction_length)\s*[=:]\s*([\d.]+)",
}


def sliced(path: Path, price: float | None = None, copies: int = 1) -> dict[str, Any]:
    """What the slicer wrote into a G-code file. Nothing is estimated here, except grams out of metres."""
    with path.open("rb") as file:
        head = file.read(300_000)
        file.seek(max(len(head), path.stat().st_size - 300_000))
        text = (head + b"\n" + file.read(300_000)).decode("utf-8", "replace")
    found = {name: next((part for part in match.groups() if part), "").strip() for name, words in _SLICED.items() if (match := re.search(words, text, re.I | re.M))}
    total = lambda name: sum(float(each) for each in re.findall(r"\d+(?:\.\d+)?", found.get(name, "")))  # one number for each colour  # noqa: E731
    metres = total("mm") / 1000 or total("metres")
    material = found.get("material", "").lower()
    grams = total("grams") or metres * 100 * math.pi * 0.0875**2 * MATERIALS.get(material, MATERIALS["pla"])
    clock = found.get("time", "")
    seconds = int(clock) if clock.isdigit() else sum(int(number) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit] for number, unit in re.findall(r"(\d+)\s*([dhms])", clock))
    if not seconds and not grams:
        raise CapabilityError(f"the slicer wrote neither a time nor filament into {path.name}")
    return {"file": path.name, "sliced": True, "copies": copies, "minutes": round(seconds * copies / 60) or None, "grams": round(grams * copies, 1) or None, "meters": round(metres * copies, 1) or None, "material": material or None,
            "cost": round(grams * copies / 1000 * price, 2) if price is not None and grams else None, **{name: float(found[name]) for name in ("layer", "infill", "nozzle", "bed", "retraction") if found.get(name)}}


def sliced_lines(output: dict[str, Any]) -> list[str]:
    hours, minutes = divmod(output["minutes"] or 0, 60)
    many = f"{output['copies']} times {output['file']}" if output["copies"] > 1 else output["file"]
    parts = [" ".join(filter(None, (f"{hours} h" if hours else "", f"{minutes} min" if minutes else ""))), f"{output['grams']:g} g of {(output['material'] or 'filament').upper() if output['material'] else 'filament'}" if output["grams"] else "",
             f"{output['meters']:g} m" if output["meters"] else "", f"{output['cost']:g} in money" if output["cost"] is not None else ""]
    more = [f"{name} {output[key]:g}{unit}" for key, name, unit in (("nozzle", "nozzle", " °C"), ("bed", "bed", " °C"), ("layer", "layers", " mm"), ("infill", "infill", "%"), ("retraction", "retraction", " mm")) if key in output]
    return [f"{many}: {', '.join(filter(None, parts))}. The slicer says so."] + ([", ".join(more).capitalize() + "."] if more else [])


# ---------------------------------------------------------------------------
# what Sakura can do with it


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def _store(ctx: CapabilityContext) -> RecordStore:
    if ctx.records is None:
        raise CapabilityError("your local records are not available here")
    return ctx.records


def _guard(work: Any) -> Any:
    try:
        return work()
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc


def _in_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    rows = _guard(lambda: coming_in(_store(ctx), args["what"], args.get("place") or ""))
    return {"mutates": True, "effect": "write down that these parts came: " + ", ".join(f"{figure(row['add'])} {row['name']}" + (f" (then {figure(row['now'])})" if row["now"] != row["add"] else "") for row in rows)
            + (f", in {args['place']}" if args.get("place") else "") + (f", to buy again at {args['low']}" if args.get("low") else "")}


def _out_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    rows, project = _guard(lambda: going_out(_store(ctx), args["what"], args.get("build") or ""))
    return {"mutates": True, "effect": "write down that these parts were used: " + ", ".join(f"{figure(row['take'])} {row['name']} (then {figure(row['now'])})" for row in rows) + (f", for {project['title']}" if project else "")}


def _counted(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = all(_store(ctx).get(row["id"], city_today())["count"] == row["now"] for row in output["parts"])
    return VerificationResult(good, "counted again, the same" if good else "the numbers differ")


def _filament(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path = resolve_path(args["path"], ctx.cwd)
    check_sensitive_path(path)
    if not path.is_file():
        raise CapabilityError(f"there is no file {path}")
    price = float(args["price"]) if args.get("price") is not None else None
    if path.suffix.lower() in (".gcode", ".gco", ".g"):
        return sliced(path, price, args["copies"])
    if path.suffix.lower() not in (".stl", ".3mf"):
        raise CapabilityError("I can measure STL, 3MF and G-code files")
    return filament(path, args["material"], args["infill"], copies=args["copies"], price=price)


def workshop_capabilities() -> list[Capability]:
    changes: dict[str, Any] = {"risk": frozenset({"modify"}), "permission": "change the numbers of your parts", "idempotency": "not safe to repeat", "rollback": "sakura undo", "verify_fn": _counted, "on_shelf": True, "timeout_s": 20.0, "log_fn": _quiet}
    looks: dict[str, Any] = {"risk": frozenset({"read"}), "idempotency": "read-only; safe to retry", "rollback": "none needed (read-only)", "on_shelf": True, "timeout_s": 60.0, "log_fn": _quiet,
                             "verify_fn": lambda ctx, args, output: VerificationResult(True, "worked out from what is there")}
    parts = ArgSpec("list[str]", "each part with its number, such as 12 ESP32 boards and 40 10k resistors", required=True)
    return [
        Capability(id="records.stock", description="The user's own parts and material in the workshop (resistors, boards, screws, solder, filament): how many there are, in which drawer, and which have to be bought again.",
                   args={"words": ArgSpec("str", "which part, else all", max_length=200)}, permission="read your parts", run_fn=lambda ctx, args: stock(_store(ctx), args.get("words") or ""),
                   preview_fn=lambda args, ctx: {"mutates": False, "effect": "read your parts"}, answer_fn=lambda ctx, args, output: stock_lines(output),
                   examples=(("show my parts", {}), ("which parts do I have", {})), phrases=("resistors", "do I have any parts", "how many are left", "which drawer", "spare parts", "electronics stock", "what should I buy", "running low"), **looks),
        Capability(id="records.stock_in", description="Write down parts or material that the user has or bought: \"I have 12 ESP32 boards and 40 10k resistors in the blue drawer\". All of them in one call.",
                   args={"what": parts, "place": ArgSpec("str", "the drawer or box", max_length=100), "low": ArgSpec("int", "buy again when only this many are left", min_value=1, max_value=100_000)}, preview_fn=_in_effect,
                   run_fn=lambda ctx, args: {"parts": _guard(lambda: put_in(_store(ctx), args["what"], args.get("place") or "", args.get("low")))},
                   answer_fn=lambda ctx, args, output: [f"{figure(row['now'])} {row['name']}" + (f", {row['place']}" if row["place"] else "") for row in output["parts"]],
                   phrases=("I have parts in a drawer", "I bought resistors", "new parts", "add to my parts"), **changes),
        Capability(id="records.stock_out", description="Write down parts that the user used up, and for which project: \"I used 3 of the 10k resistors for the plant waterer\". The number goes down.",
                   args={"what": parts, "build": ArgSpec("str", "the project, only when there is a record of the kind build for it", max_length=200)}, preview_fn=_out_effect,
                   run_fn=lambda ctx, args: {"parts": _guard(lambda: take_out(_store(ctx), args["what"], args.get("build") or ""))[0]},
                   answer_fn=lambda ctx, args, output: [f"{figure(row['now'])} {row['name']} left" + (", time to buy more" if row["short"] else "") for row in output["parts"]],
                   phrases=("I used parts", "used up", "took from the drawer", "soldered in"), **changes),
        Capability(id="records.needs", description="Which parts of a project (a record of the kind build) are in the user's drawers and which are missing. Give `needs` for a list the user just named.",
                   args={"build": ArgSpec("str", "the project", max_length=200), "needs": ArgSpec("list[str]", "parts with their numbers, instead of those written down")}, permission="read your parts and projects",
                   run_fn=lambda ctx, args: _guard(lambda: lacking(_store(ctx), args.get("build") or "", args.get("needs"))), preview_fn=lambda args, ctx: {"mutates": False, "effect": "compare a list of parts with what is there"},
                   answer_fn=lambda ctx, args, output: lacking_lines(output), phrases=("what do I still need for my project", "missing parts", "parts list", "bill of materials", "can I build it"), **looks),
        Capability(id="files.filament", description="A 3D print: how much filament it takes in grams and metres, and its cost. For G-code also how long it prints, the temperatures and the retraction, as the slicer wrote them; an STL or 3MF is estimated before slicing.",
                   args={"path": ArgSpec("str", "the file", required=True), "material": ArgSpec("str", "of what", default="pla", choices=tuple(MATERIALS)), "infill": ArgSpec("int", "percent", default=15, min_value=0, max_value=100),
                         "copies": ArgSpec("int", "how many", default=1, min_value=1, max_value=1000), "price": ArgSpec("str", "price of one kilogram, only when the user said it", max_length=20)},
                   permission="read one 3D model", run_fn=_filament, preview_fn=lambda args, ctx: {"mutates": False, "effect": f"measure {args['path']}"}, answer_fn=lambda ctx, args, output: sliced_lines(output) if output.get("sliced") else filament_lines(output),
                   phrases=("3d print", "stl file", "how much filament", "how heavy is the print", "3mf", "gcode", "g-code", "how long does the print take", "print time", "what does the print cost"), **looks),
    ]
