"""Many files with one yes: new names by a pattern. And a part of a film or a recording, cut out as a file of its own."""

import hashlib
import os
import re
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path, missing, resolve_path
from .music import lasts
from .opening import _movable
from .pictures import VIDEOS
from .plural import many
from .proc import run_process
from .shelving import MOST, MUSIC, taken
from .undo import _move_path
from .verify import VerificationResult

PARTS = re.compile(r"(?<![A-Za-z])(DAY|TIME|OLDNAME|NUMBER)(?![A-Za-z])")


def _day(said: str, last: bool) -> str:
    if not re.fullmatch(r"\d{4}(?:-\d\d(?:-\d\d)?)?", said):
        raise CapabilityError(f"{said!r} is no day. Say YYYY-MM-DD, YYYY-MM or YYYY")
    return said + "-99-99"[: 10 - len(said)] if last else said


def renames(args: dict[str, Any], cwd: str | None) -> list[tuple[Path, Path]]:
    """Old and new, in the order of when they were taken or written. A name that is there already gets a number, and nothing is overwritten."""
    folder, pattern = resolve_path(args["folder"], cwd), " ".join(args["name"].split())
    if not folder.is_dir():
        raise CapabilityError(f"there is no folder {folder}")
    if "/" in pattern or pattern.startswith(".") or not pattern.isprintable() or not PARTS.search(pattern) or re.search(r"[{}]", pattern):
        raise CapabilityError("the new name needs DAY, TIME, OLDNAME or NUMBER in it, and no / and no dot at its beginning")
    since, until, only = _day(args["since"], False) if args.get("since") else "", _day(args["until"], True) if args.get("until") else "~", args.get("only") or "*"
    found = []
    for each in folder.iterdir():
        if each.name.startswith(".") or each.is_symlink() or not each.is_file() or is_sensitive_path(each) or not fnmatch(each.name.lower(), only.lower()):
            continue
        if since <= f"{(when := taken(each)):%Y-%m-%d}" <= until:
            found.append((when, each.name, each))
    if len(found) > MOST:
        raise CapabilityError(f"{len(found)} files are more than the {MOST} that get new names at once. Choose fewer")
    if not found:
        raise CapabilityError(f"no file in {folder} fits")
    _movable(found[0][2])
    out, used, width = [], set(), max(2, len(str(len(found))))
    for number, (when, _name, old) in enumerate(sorted(found), 1):
        said = {"DAY": f"{when:%Y-%m-%d}", "TIME": f"{when:%H.%M}", "OLDNAME": old.stem, "NUMBER": f"{number:0{width}}"}
        stem = PARTS.sub(lambda part, said=said: said[part[1]], pattern).removesuffix(old.suffix)
        new, more = old.with_name(f"{stem}{old.suffix}"), 1
        while new != old and (os.path.lexists(new) or new in used):
            more += 1
            new = old.with_name(f"{stem} ({more}){old.suffix}")
        used.add(new)
        if new != old:
            out.append((old, new))
    if not out:
        raise CapabilityError("they all have these names already")
    return out


def _rename_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    moves = renames(args, ctx.cwd)
    return {"mutates": True, "effect": f"give {many(len(moves), 'file')} in {moves[0][0].parent} new names: {moves[0][0].name} becomes {moves[0][1].name}" + (f", and the last one, {moves[-1][0].name}, becomes {moves[-1][1].name}" if len(moves) > 1 else ""),
            "names": [f"{old.name} -> {new.name}" for old, new in moves[:40]], **({"and more": len(moves) - 40} if len(moves) > 40 else {})}


def _rename_binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    return hashlib.sha256("\n".join(f"{old}\0{old.stat().st_size}\0{new}" for old, new in renames(args, ctx.cwd)).encode()).hexdigest()


def _rename(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    moves, done = renames(args, ctx.cwd), []
    try:
        for old, new in moves:
            _move_path(old, new)
            done.append((old, new))
    except Exception as exc:
        for old, new in reversed(done):
            _move_path(new, old)
        raise CapabilityError(f"no file was renamed: {exc}") from exc
    return {"count": len(done), "folder": str(moves[0][0].parent), "renamed": [{"from": str(old), "to": str(new)} for old, new in done],
            "_undo": [{"kind": "move", "from": str(new), "to": str(old)} for old, new in done], "_undo_summary": f"rename {many(len(done), 'file')} in {moves[0][0].parent.name}"}


def seconds(said: str) -> float:
    """12, 1:30, 1:02:03.5"""
    if not re.fullmatch(r"(?:\d{1,3}:){0,2}\d{1,5}(?:\.\d{1,3})?", said.strip()):
        raise CapabilityError(f"{said!r} is no time in a film. Say 12 for seconds, or 1:30")
    total = 0.0
    for part in said.strip().split(":"):
        total = total * 60 + float(part)
    return total


def _length(ctx: CapabilityContext, path: Path) -> float:
    done = run_process(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f"file:{path}"], timeout_s=20, cancel_token=ctx.cancel_token)
    try:
        return float(done.stdout.strip())
    except ValueError:
        raise CapabilityError(f"I cannot see how long {path.name} is" + (". This needs ffmpeg: sudo apt install ffmpeg" if done.error else "")) from None


def _part(args: dict[str, Any], ctx: CapabilityContext) -> tuple[Path, Path, float, float]:
    path = resolve_path(args["path"], ctx.cwd)
    if not path.is_file():
        raise CapabilityError(missing(path))
    if path.suffix.lower() not in VIDEOS | MUSIC:
        raise CapabilityError(f"{path.name} is no film and no recording")
    _movable(path)
    whole = _length(ctx, path)
    start, end = seconds(args.get("start") or "0"), min(seconds(args["end"]), whole) if args.get("end") else whole
    if not start < end:
        raise CapabilityError(f"{path.name} is {lasts(whole)} long, so there is nothing from {lasts(start)} to {lasts(end)}")
    if end - start >= whole:
        raise CapabilityError(f"that would be all of {path.name}")
    new, more = path.with_name(f"{path.stem} cut{path.suffix}"), 1
    while os.path.lexists(new):
        more += 1
        new = path.with_name(f"{path.stem} cut {more}{path.suffix}")
    return path, new, start, end


def _cut_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    path, new, start, end = _part(args, ctx)
    return {"mutates": True, "effect": f"make {new.name} from {path.name}: only the part from {lasts(start)} to {lasts(end)}. {path.name} stays as it is, in {path.parent}"}


def _cut(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path, new, start, end = _part(args, ctx)
    # Written anew and not copied: a copy can only begin at a key frame, which is often seconds away.
    done = run_process(["ffmpeg", "-v", "error", "-nostdin", "-n", "-i", f"file:{path}", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", f"file:{new}"], timeout_s=880, cancel_token=ctx.cancel_token)
    if done.returncode != 0 or not new.is_file():
        new.unlink(missing_ok=True)  # made by this very call
        raise CapabilityError(f"cutting {path.name} did not work: {(done.stderr or str(done.error or 'it took too long')).strip()[:300]}")
    return {"path": str(new), "seconds": round(_length(ctx, new), 1), "wanted": round(end - start, 1), "at": f"{datetime.now():%Y-%m-%dT%H:%M}", "_undo": [{"kind": "trash", "path": str(new)}], "_undo_summary": f"cut {path.name}"}


def batch_capabilities() -> list[Capability]:
    return [
        Capability(id="files.rename_all", description="Give many files in one folder new names by a pattern, with one yes for all: photos by their day, scans with a number. Nothing is overwritten.",
                   args={"folder": ArgSpec("str", "the folder they are in", required=True, max_length=500),
                         "name": ArgSpec("str", "the pattern of the new names without the ending: DAY is when a photo was taken, TIME its time, OLDNAME the name so far, NUMBER counts, such as \"DAY Christmas NUMBER\"", required=True, max_length=150),
                         "only": ArgSpec("str", "which files, such as *.jpg or scan*; else all", max_length=100), "since": ArgSpec("str", "only those taken from this day on: YYYY-MM-DD, or a month or year. Always for an occasion: Christmas is 12-24 to 12-26 of its year", max_length=10), "until": ArgSpec("str", "and up to this day", max_length=10)},
                   risk=frozenset({"modify"}), always_approval=True, permission="rename your own files in one folder", idempotency="files that have their name already are left out", rollback="?undo gives every file its old name back",
                   preview_fn=_rename_preview, binding_fn=_rename_binding, run_fn=_rename, timeout_s=120.0, on_shelf=True, phrases=("rename my photos", "rename all files", "rename the scans", "names with the date"),
                   verify_fn=lambda ctx, args, output: VerificationResult(all(os.path.lexists(each["to"]) and not os.path.lexists(each["from"]) for each in output["renamed"]), "every file has its new name"),
                   answer_fn=lambda ctx, args, output: f"{many(output['count'], 'file')} renamed, such as {Path(output['renamed'][0]['to']).name}. Undo brings the old names back."),
        Capability(id="media.cut", description="Cut a part out of a film or a recording, as a new file beside it: \"without the first 10 seconds\", \"from 1:20 to 2:05\". The original stays.",
                   args={"path": ArgSpec("str", "the film or recording", required=True, max_length=500), "start": ArgSpec("str", "where the part begins: 10 for seconds, or 1:20. Nothing for the beginning", max_length=12),
                         "end": ArgSpec("str", "where it ends, in the time of the original. Nothing for its end", max_length=12)},
                   risk=frozenset({"modify"}), permission="write a new film or recording beside the old one", idempotency="each time a new file", rollback="?undo moves the new file to the trash",
                   preview_fn=_cut_preview, run_fn=_cut, timeout_s=900.0, on_shelf=True, phrases=("cut the video", "trim the clip", "cut the first seconds", "only the part from"),
                   verify_fn=lambda ctx, args, output: VerificationResult(Path(output["path"]).is_file() and abs(output["seconds"] - output["wanted"]) <= 1.5, f"it is {output['seconds']} seconds long"),
                   answer_fn=lambda ctx, args, output: f"{Path(output['path']).name} is ready, {lasts(output['seconds'])} long. The original is as it was."),
    ]
