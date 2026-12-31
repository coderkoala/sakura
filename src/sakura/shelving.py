"""Finished downloads go to where they belong: photos by the month they were taken, films and series with their subtitles, music.

The three libraries are the owner's own folders. Nothing is overwritten, a download that still runs is left alone, and `?undo` takes all of it back.
"""

import hashlib
import os
import re
import struct
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path
from .pictures import HALF, PHOTOS, SUBTITLES, VIDEOS
from .undo import _move_path
from .plural import many
from .verify import VerificationResult

MUSIC = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wav"}
FROM = ("Downloads", "Desktop", "Pictures")
MOST, STILL = 500, 120  # files at once, and seconds for which a file must have been left alone
SERIES = re.compile(r"^(.*?)[ ._-]*\bS(\d{1,2})[ ._]?E\d{1,3}", re.I)
END = re.compile(r"[ ._\[(-]+(?:(?:19|20)\d\d\b|\d{3,4}p\b|bluray|web[-.]?(?:dl|rip)|hdtv|x26[45]|h\.?26[45]|hevc).*$", re.I)


def taken(path: Path) -> datetime:
    """When a photo was taken: what the camera wrote into a JPEG, else the date in its name, else that of the file."""
    try:
        with path.open("rb") as handle:
            head = handle.read(131072) if path.suffix.lower() in (".jpg", ".jpeg") else b""
        if (at := head.find(b"Exif\0\0")) > 0:
            data = head[at + 6:]
            order = "<" if data[:2] == b"II" else ">"

            def entries(start: int) -> dict[int, int]:
                count = struct.unpack_from(order + "H", data, start)[0]
                return {tag: value for tag, _kind, _n, value in (struct.unpack_from(order + "HHII", data, start + 2 + 12 * number) for number in range(min(count, 200)))}

            first = entries(struct.unpack_from(order + "I", data, 4)[0])
            place = entries(first[0x8769]).get(0x9003) if 0x8769 in first else first.get(0x0132)
            if place:
                return _sane(datetime.strptime(data[place: place + 19].decode("ascii"), "%Y:%m:%d %H:%M:%S"))
    except (OSError, struct.error, ValueError, KeyError):
        pass
    if match := re.search(r"(?<!\d)(20\d\d)[-_]?(0[1-9]|1[0-2])[-_]?([0-2]\d|3[01])(?!\d)", path.name):
        try:
            return _sane(datetime(int(match[1]), int(match[2]), int(match[3])))
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime)


def _sane(when: datetime) -> datetime:
    if not 1990 <= when.year <= datetime.now().year:
        raise ValueError("a clock that was never set")
    return when


def _title(text: str) -> str:
    return " ".join(re.sub(r"[._]+", " ", text).split()).strip(" -[(") or "Unnamed"


def _video_folder(path: Path) -> Path:
    if match := SERIES.match(path.stem):
        return Path("Videos") / _title(match[1]) / f"Season {int(match[2])}"
    name = END.sub("", path.stem)
    return Path("Videos") / _title(name) if name != path.stem else Path("Videos")


def plan(source: str) -> list[tuple[Path, Path]]:
    home = Path.home()
    folder = home / source
    if folder.is_symlink() or not folder.is_dir():
        raise CapabilityError(f"there is no folder {folder}")
    names = {each.name for each in folder.iterdir()}
    files = []
    for each in sorted(folder.iterdir()):
        ending = each.suffix.lower()
        if each.name.startswith(".") or each.is_symlink() or not each.is_file() or is_sensitive_path(each) or ending in HALF:
            continue
        # A browser keeps an empty file of the final name next to the one it still writes.
        if any(f"{each.name}{half}" in names or f"{each.stem}{half}" in names for half in HALF) or not each.stat().st_size or time.time() - each.stat().st_mtime < STILL:
            continue
        files.append(each)
    videos = {each: _video_folder(each) for each in files if each.suffix.lower() in VIDEOS}
    out, used = [], set()
    for each in files:
        ending = each.suffix.lower()
        if source == "Pictures" and ending not in PHOTOS:
            continue
        if each in videos:
            place = videos[each]
        elif ending in SUBTITLES:
            place = next((videos[video] for video in videos if each.name.startswith(video.stem)), None)
        elif ending in PHOTOS:
            place = Path("Pictures") / f"{taken(each):%Y-%m}"
        else:
            place = Path("Music") if ending in MUSIC else None
        if place is None:
            continue
        target, number = home / place / each.name, 2
        while target.exists() or target.is_symlink() or target in used:
            target, number = home / place / f"{each.stem} ({number}){each.suffix}", number + 1
        used.add(target)
        out.append((each, target))
    if len(out) > MOST:
        raise CapabilityError(f"{len(out)} files are more than the {MOST} that are moved at once. Sort a part of {folder} first")
    # A library that is a link leads somewhere else: the owner should see that and move by hand.
    for _, target in out:
        for part in (target.parent, *target.parent.parents):
            if part == home:
                break
            if part.is_symlink() or (part.exists() and not part.is_dir()):
                raise CapabilityError(f"{part} is not a plain folder")
    return out


def _preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    moves = plan(args["source"])
    if not moves:
        raise CapabilityError(f"nothing in {args['source']} belongs into the libraries")
    by: dict[str, int] = defaultdict(int)
    for _, target in moves:
        by[str(target.parent.relative_to(Path.home()))] += 1
    where = ", ".join(f"{count} to {name}" for name, count in list(by.items())[:6]) + (f" and {len(by) - 6} more folders" if len(by) > 6 else "")
    return {"mutates": True, "effect": f"move {len(moves)} finished file{'s' if len(moves) > 1 else ''} from {args['source']}: {where}", "moves": [f"{old.name} -> {new.relative_to(Path.home())}" for old, new in moves[:40]],
            **({"and more": len(moves) - 40} if len(moves) > 40 else {})}


def _binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    return hashlib.sha256("\n".join(f"{old}\0{old.stat().st_size}\0{new}" for old, new in plan(args["source"])).encode()).hexdigest()


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    done: list[tuple[Path, Path]] = []
    try:
        for old, new in plan(args["source"]):
            new.parent.mkdir(parents=True, exist_ok=True)
            _move_path(old, new)
            done.append((old, new))
    except Exception as exc:
        for old, new in reversed(done):
            _move_path(new, old)
        raise CapabilityError(f"nothing was moved: {exc}") from exc
    stayed = sum(not each.name.startswith(".") for each in (Path.home() / args["source"]).iterdir())
    return {"count": len(done), "stayed_in_the_folder": stayed, "moved": [{"from": str(old), "to": str(new)} for old, new in done],
            "_undo": [{"kind": "move", "from": str(new), "to": str(old)} for old, new in done], "_undo_summary": f"move {len(done)} files from {args['source']} into the libraries"}


def _verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    wrong = [each["to"] for each in output["moved"] if os.path.lexists(each["from"]) or not Path(each["to"]).is_file()]
    return VerificationResult(not wrong, f"not in place: {wrong[0]}" if wrong else f"{output['count']} files are in their new place")


def shelving_capabilities() -> list[Capability]:
    return [Capability(
        id="media.shelve", description="Move finished downloads into the owner's libraries: photos into Pictures by month, films and series with subtitles into Videos, songs into Music.",
        args={"source": ArgSpec("str", "from which folder", default="Downloads", choices=FROM)}, risk=frozenset({"modify"}), always_approval=True, permission="move files between the owner's own media folders",
        idempotency="what was moved is not found again", rollback="?undo moves every file back", preview_fn=_preview, binding_fn=_binding, run_fn=_run, verify_fn=_verify, timeout_s=300.0, on_shelf=True,
        phrases=("sort my photos by month", "put my downloads away", "move films to videos", "library", "shelve photos"),
        answer_fn=lambda ctx, args, output: f"{output['count']} {'file is in its library' if output['count'] == 1 else 'files are in their libraries'}." + (f" {many(output['stayed_in_the_folder'], 'other thing')} stayed in {args['source']}." if output["stayed_in_the_folder"] else ""),
    )]
