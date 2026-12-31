"""The owner's photos by day, place and person, and an album page from them.

Nothing is kept: each search reads the first part of every photo again, where the camera wrote the time and the place. The place comes from the
photo itself, or from a trip that the owner wrote down. An album is a new folder with smaller copies, without the place and all else that the
camera wrote, so that it can be given to somebody.
"""

import calendar
import html
import math
import os
import re
import shutil
import struct
import time
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, check_sensitive_path, resolve_path
from .contacts import city_today
from .feeds import TOWNS
from .journeys import been
from .pictures import PHOTOS, _walk
from .plural import many
from .proc import run_process
from .records import RecordError, parse_day
from .shelving import taken
from .verify import VerificationResult

NEAR = 30.0  # kilometres from the middle of a town
LONGEST = 45.0  # seconds of looking
MOST, SHOWN = 120, 30  # photos of an album, and paths of an answer
SMALLER = "Pictures/Smaller"
ZONES = Path("/usr/share/zoneinfo/zone.tab")  # a city for each time zone, with its place
SHOWS = PHOTOS & {".jpg", ".jpeg", ".png", ".webp"}  # what every browser and ffmpeg can read


def spot(path: Path) -> tuple[float, float] | None:
    """Where a JPEG was taken, when the camera wrote it down."""
    if path.suffix.lower() not in (".jpg", ".jpeg"):
        return None
    try:
        with path.open("rb") as handle:
            head = handle.read(131072)
        if (at := head.find(b"Exif\0\0")) < 0:
            return None
        data = head[at + 6:]
        order = "<" if data[:2] == b"II" else ">"

        def entries(start: int) -> dict[int, int]:
            count = struct.unpack_from(order + "H", data, start)[0]
            return {tag: start + 10 + 12 * number for number in range(min(count, 200)) for tag in struct.unpack_from(order + "H", data, start + 2 + 12 * number)}

        def number(place: int) -> int:
            return struct.unpack_from(order + "I", data, place)[0]

        first = entries(number(4))
        if 0x8825 not in first:
            return None
        there, out = entries(number(first[0x8825])), []
        for sign, value, minus, most in ((1, 2, b"S", 90), (3, 4, b"W", 180)):
            parts = struct.unpack_from(order + "6I", data, number(there[value]))
            degrees = sum(parts[2 * each] / parts[2 * each + 1] / 60 ** each for each in range(3))
            if not 0 <= degrees <= most:
                return None
            out.append(-degrees if data[there[sign]: there[sign] + 1] == minus else degrees)
        return None if out == [0, 0] else (out[0], out[1])  # some cameras write zeros when they do not know
    except (OSError, struct.error, KeyError, ZeroDivisionError):
        return None


def far(one: tuple[float, float], two: tuple[float, float]) -> float:
    """Kilometres."""
    a, b, c, d = map(math.radians, (*one, *two))
    return 12742 * math.asin(math.sqrt(min(1, math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2)))


def towns() -> dict[str, tuple[float, float]]:
    """22 towns of Nepal, and the city of each time zone: a few hundred, and no small ones."""
    found = {}
    try:
        for line in ZONES.read_text(encoding="utf-8").splitlines():
            if match := re.match(r"[A-Z]{2}\t([+-])(\d{2,3})(\d\d)(?:\d\d)?([+-])(\d{3})(\d\d)(?:\d\d)?\t(\S+)", line):
                north, east = (int(match[at + 1]) + int(match[at + 2]) / 60 for at in (1, 4))
                found[match[7].rsplit("/", 1)[-1].replace("_", " ")] = (-north if match[1] == "-" else north, -east if match[4] == "-" else east)
    except OSError:
        pass
    return found | TOWNS


def _days(ctx: Any, args: dict[str, Any]) -> tuple[date | None, date | None]:
    today, out = city_today(), []
    for name in ("since", "until"):
        said = str(args.get(name) or "").strip()
        if re.fullmatch(r"20\d\d", said):
            out.append(date(int(said), 1, 1) if name == "since" else date(int(said), 12, 31))
        elif match := re.fullmatch(r"(20\d\d)-(\d\d)", said):
            year, month = int(match[1]), int(match[2])
            out.append(date(year, month, 1 if name == "since" else calendar.monthrange(year, month)[1]))
        else:
            out.append(parse_day(said, today) if said else None)
    if out[0] and out[1] and out[1] < out[0]:
        raise RecordError("the last day is before the first")
    return out[0], out[1]


def find(ctx: Any, args: dict[str, Any]) -> dict[str, Any]:
    folder = resolve_path(args.get("folder") or "~/Pictures", ctx.cwd)
    check_sensitive_path(folder)
    if not folder.is_dir():
        raise CapabilityError(f"there is no folder {folder}")
    first, last = _days(ctx, args)
    place, middle, trips, known = str(args.get("place") or "").strip(), None, [], towns()
    if place:
        middle = next((where for name, where in known.items() if name.lower() == place.lower()), None)
        trips = [(each["from"], each["until"]) for each in (been(ctx, city_today()) if ctx.records is not None else []) if re.search(rf"\b{re.escape(place)}\b", f"{each['title']} {each['country']}", re.I)]
    only = _with(ctx, args["person"]) if args.get("person") else None
    found, start, stopped, unplaced = [], time.monotonic(), False, 0
    made = {folder / "Albums", folder / "Smaller"}  # by her, out of photos that are found anyway
    for path, _info in _walk(folder):
        if path.suffix.lower() not in PHOTOS or made & set(path.parents) or (only is not None and str(path) not in only):
            continue
        if time.monotonic() - start > LONGEST:
            stopped = True
            break
        try:
            when = taken(path)
        except OSError:
            continue
        if (first and when.date() < first) or (last and when.date() > last):
            continue
        where = spot(path)
        if place:
            named = re.search(rf"(?<![^\W_]){re.escape(place)}(?![^\W_])", str(path.relative_to(folder)), re.I)
            on_trip = where is None and any(begin <= when.date().isoformat() <= end for begin, end in trips)
            if not (named or on_trip or (middle and where and far(where, middle) <= NEAR)):
                unplaced += where is None
                continue
        near = min(((far(where, each), name) for name, each in known.items()), default=(NEAR + 1, "")) if where else (NEAR + 1, "")
        found.append({"photo": str(path), "at": when.isoformat(timespec="minutes"), "near": near[1] if near[0] <= NEAR else ""})
    found.sort(key=lambda each: (each["at"], each["photo"]))
    return {"folder": str(folder), "photos": found, "stopped": stopped, "unplaced": unplaced, "knows_place": bool(middle or trips) or not place}


def _with(ctx: Any, person: str) -> set[str]:
    from .faces import FacesError, database, photos_of

    try:
        return set(photos_of(database(ctx), person)["photos"])
    except FacesError as exc:
        raise CapabilityError(str(exc)) from exc


def days_of(photos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each day with its number of photos and the place that most of them have."""
    by: dict[str, list[dict[str, Any]]] = {}
    for each in photos:
        by.setdefault(each["at"][:10], []).append(each)
    return [{"day": day, "count": len(them), "near": Counter(each["near"] for each in them if each["near"]).most_common(1)[0][0] if any(each["near"] for each in them) else ""} for day, them in by.items()]


def looked(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        found = find(ctx, args)
    except (RecordError, ValueError) as exc:
        raise CapabilityError(str(exc)) from exc
    days = days_of(found["photos"])
    return {"folder": found["folder"], "count": len(found["photos"]), "days": days[-40:], "photos": [each["photo"] for each in chosen(found["photos"], SHOWN)], "stopped": found["stopped"],
            "no_place_in": found["unplaced"], "knows_place": found["knows_place"]}


def look_lines(output: dict[str, Any], place: str = "") -> list[str]:
    count = output["count"]
    lines = [f"{count} photo{'s' if count != 1 else ''} in {output['folder']}." if count else f"I found no such photo in {output['folder']}."]
    lines += [f"- {date.fromisoformat(each['day']):%a %-d %b %Y}: {each['count']}" + (f", near {each['near']}" if each["near"] else "") for each in output["days"]]
    lines += output["photos"][:8]
    if place and output["no_place_in"]:
        lines.append("One more photo does not say where it was taken." if output["no_place_in"] == 1 else f"{output['no_place_in']} more photos do not say where they were taken.")
    if not output["knows_place"]:
        lines.append(f"I do not know where {place} is. With a trip of that name in your records, I would go by its days.")
    return lines + (["I stopped looking after a while: there are very many. Name a folder or a year."] if output["stopped"] else [])


# ---------------------------------------------------------------------------
# an album


def chosen(photos: list[Any], most: int) -> list[Any]:
    """At most that many, evenly over the whole time."""
    return photos if len(photos) <= most else [photos[at * len(photos) // most] for at in range(most)]


def _album(args: dict[str, Any], ctx: CapabilityContext, place: str = "Pictures/Albums") -> tuple[Path, str, list[dict[str, Any]], int]:
    if shutil.which("ffmpeg") is None:
        raise CapabilityError("this needs ffmpeg: sudo apt install ffmpeg")
    title = " ".join(str(args["title"]).split())
    name = re.sub(r"[^\w -]", "", title).strip()[:80]
    if not name:
        raise CapabilityError("it needs a name")
    folder = Path.home() / place / name
    if os.path.lexists(folder):
        raise CapabilityError(f"{name!r} is already there in {place}. Choose another name")
    try:
        everything = [each for each in find(ctx, args)["photos"] if Path(each["photo"]).suffix.lower() in SHOWS]
    except (RecordError, ValueError) as exc:
        raise CapabilityError(str(exc)) from exc
    if not everything:
        raise CapabilityError("I found no photo for it")
    return folder, title, chosen(everything, MOST), len(everything)


def _effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    folder, title, photos, count = _album(args, ctx)
    first, last = (date.fromisoformat(each["at"][:10]) for each in (photos[0], photos[-1]))
    return {"mutates": True, "effect": f"make the album {title!r} from {len(photos)}" + (f" of {count}" if count > len(photos) else "") + f" photos, {first:%-d %B %Y}" + (f" to {last:%-d %B %Y}" if last > first else "")
            + f", as smaller copies without their place in {folder}. Your photos stay as they are"}


def page(title: str, photos: list[dict[str, Any]], names: dict[str, str]) -> str:
    parts, day = [], ""
    near = {each["day"]: each["near"] for each in days_of(photos)}
    for each in photos:
        if each["photo"] not in names:
            continue
        if each["at"][:10] != day:
            day = each["at"][:10]
            parts.append(("</div>" if parts else "") + f"<h2>{date.fromisoformat(day):%A, %-d %B %Y}{html.escape(', ' + near[day]) if near[day] else ''}</h2><div>")
        parts.append(f'<a href="{names[each["photo"]]}"><img src="{names[each["photo"]]}" loading="lazy" alt="{each["at"][11:]}"></a>')
    return f"""<!DOCTYPE html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{html.escape(title)}</title>
<style>:root{{color-scheme:light dark}}body{{font:16px system-ui,sans-serif;margin:2rem auto;max-width:1200px;padding:0 1rem}}h1{{font-weight:300;font-size:2.4rem}}h2{{font-weight:500;font-size:1.1rem;margin-top:2.5rem}}
div{{display:flex;flex-wrap:wrap;gap:8px}}a{{flex:1 1 auto}}img{{height:220px;width:100%;object-fit:cover;border-radius:6px;display:block}}</style>
<h1>{html.escape(title)}</h1>
{"".join(parts)}</div>
</html>
"""


def _smaller(ctx: CapabilityContext, photo: str, to: Path, pixels: int) -> bool:
    """A copy whose longer side has at most so many pixels, without its place and its camera."""
    done = run_process(["ffmpeg", "-v", "error", "-nostdin", "-i", f"file:{photo}", "-frames:v", "1", "-vf", f"scale='min({pixels},iw)':'min({pixels},ih)':force_original_aspect_ratio=decrease", "-map_metadata", "-1", "-q:v", "4", f"file:{to}"],
                       timeout_s=30, cancel_token=ctx.cancel_token)
    return done.returncode == 0 and to.is_file()


def _small_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    folder, _title, photos, count = _album(args, ctx, SMALLER)
    return {"mutates": True, "effect": f"make smaller copies of {many(len(photos), 'photo')}" + (f" of {count}" if count > len(photos) else "") + f", at most {args.get('pixels') or 1600} pixels, without their place, in {folder}. Your photos stay as they are"}


def make_smaller(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    folder, title, photos, _count = _album(args, ctx, SMALLER)
    folder.mkdir(parents=True)
    made: set[str] = set()
    try:
        for each in photos:
            stem, more = Path(each["photo"]).stem, 1
            name = f"{stem}.jpg"
            while name in made:  # the same name in two folders
                more += 1
                name = f"{stem} {more}.jpg"
            if _smaller(ctx, each["photo"], folder / name, args.get("pixels") or 1600):
                made.add(name)
        if not made:
            raise CapabilityError("none of these photos could be read")
    except BaseException:
        shutil.rmtree(folder)  # made by this very call
        raise
    size = lambda paths: round(sum(Path(each).stat().st_size for each in paths) / 1e6, 1)
    return {"folder": str(folder), "photos": len(made), "not_readable": len(photos) - len(made), "mb_before": size(each["photo"] for each in photos), "mb": size(folder / each for each in made),
            "_undo": [{"kind": "trash", "path": str(folder)}], "_undo_summary": f"make smaller copies in {title}"}


def make_album(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    folder, title, photos, _count = _album(args, ctx)
    folder.mkdir(parents=True)
    names: dict[str, str] = {}
    try:
        for at, each in enumerate(photos, 1):
            name = f"{at:03}.jpg"
            if _smaller(ctx, each["photo"], folder / name, 1600):
                names[each["photo"]] = name
        if not names:
            raise CapabilityError("none of these photos could be read")
        (folder / "index.html").write_text(page(title, photos, names), encoding="utf-8")
    except BaseException:
        shutil.rmtree(folder)  # made by this very call
        raise
    return {"folder": str(folder), "page": str(folder / "index.html"), "photos": len(names), "not_readable": len(photos) - len(names),
            "_undo": [{"kind": "trash", "path": str(folder)}], "_undo_summary": f"make the album {title}"}


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "count") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def photo_capabilities() -> list[Capability]:
    which = {"place": ArgSpec("str", "a town, or the name of a trip or folder, such as Pokhara", max_length=100), "since": ArgSpec("str", "the first day as YYYY-MM-DD, or a month YYYY-MM, or a year", max_length=20),
             "until": ArgSpec("str", "the last day, in the same way. For one month or year give the same for both", max_length=20), "person": ArgSpec("str", "who is in them, only when the user names somebody", max_length=80),
             "folder": ArgSpec("str", "where to look, else Pictures", max_length=500)}
    return [
        Capability(id="media.photos", description="The user's own photos by day, place and person: \"the photos from Pokhara in March\", \"when was I at the lake\". It knows when and where they were taken, not what is in them.",
                   args=which, risk=frozenset({"read"}), permission="read when and where your photos were taken", idempotency="read-only; safe to retry", rollback="none needed (read-only)",
                   preview_fn=lambda args, ctx: {"mutates": False, "effect": "look through your photos"}, run_fn=looked, answer_fn=lambda ctx, args, output: look_lines(output, args.get("place") or ""),
                   verify_fn=lambda ctx, args, output: VerificationResult(all(os.path.exists(each) for each in output["photos"]), "each of these photos is there"),
                   phrases=("photos from", "pictures from our trip", "photos of last summer", "photos taken in", "how many photos"), on_shelf=True, timeout_s=90.0, log_fn=_quiet),
        Capability(id="media.album", description="Make an album of the user's own photos: a page to look at or give away, with smaller copies that do not say where they were taken. The originals stay.",
                   args={"title": ArgSpec("str", "its name, such as Pokhara 2026", required=True, max_length=100), **which}, risk=frozenset({"modify"}), permission="write a new folder in Pictures/Albums", idempotency="an album is never overwritten",
                   rollback="?undo moves the album to the trash", preview_fn=_effect, run_fn=make_album,
                   answer_fn=lambda ctx, args, output: f"The album is ready, with {output['photos']} photos: {output['page']}" + (f" {output['not_readable']} could not be read." if output["not_readable"] else ""),
                   verify_fn=lambda ctx, args, output: VerificationResult(Path(output["page"]).is_file() and len(list(Path(output["folder"]).glob("*.jpg"))) == output["photos"], "the page and its photos are there"),
                   phrases=("make an album", "photo album", "album of our trip", "photo book"), on_shelf=True, timeout_s=600.0, log_fn=_quiet),
        Capability(id="media.smaller", description="Smaller copies of the user's own photos, to mail or upload them, in a new folder. They do not say where they were taken. The originals stay.",
                   args={"title": ArgSpec("str", "the name of the new folder, such as Pokhara small", required=True, max_length=100), "pixels": ArgSpec("int", "how many pixels the longer side may have", default=1600, min_value=100, max_value=8000), **which},
                   risk=frozenset({"modify"}), permission="write a new folder in Pictures/Smaller", idempotency="a folder is never overwritten", rollback="?undo moves the folder to the trash", preview_fn=_small_effect, run_fn=make_smaller,
                   answer_fn=lambda ctx, args, output: f"{many(output['photos'], 'smaller copy')}, {output['mb']} MB in all instead of {output['mb_before']}: {output['folder']}" + (f" {output['not_readable']} could not be read." if output["not_readable"] else ""),
                   verify_fn=lambda ctx, args, output: VerificationResult(len(list(Path(output["folder"]).glob("*.jpg"))) == output["photos"], "the copies are there"),
                   phrases=("make my photos smaller", "shrink the photos", "resize photos", "photos to mail"), on_shelf=True, timeout_s=600.0, log_fn=_quiet),
    ]
