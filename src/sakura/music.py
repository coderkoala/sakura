"""The songs in the owner's music folder: which ones are meant, and a list of them for the music player."""

import json
import os
import random
import re
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from . import kit
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .everyday import bones
from .library import player
from .opening import _by_kind, _start
from .plural import many
from .shelving import MUSIC
from .verify import VerificationResult

MOST_FILES, MOST_IN_A_LIST, LOOK_INSIDE_S = 20_000, 300, 8.0
ANY = re.compile(r"(?:me )?(?:(?:some|any|my|a|the|all my|all the)? ?(?:music|songs?|tunes?)|something|anything)(?: please)?")
_LONG = r"(?P<n>\d{1,3}|an?|half an|one|two|three|five|ten|fifteen|twenty|thirty|forty|sixty)(?P<half> and a half)?[ -](?P<unit>minutes?|hours?)"
LENGTH = (re.compile(rf"{_LONG}(?: worth)? of (?P<what>.+)", re.I), re.compile(rf"(?P<what>.+?) for (?:the next )?{_LONG}", re.I))  # "half an hour of music", "Coldplay for 40 minutes"
_NUMBERS = {"a": 1, "an": 1, "half an": 0.5, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "sixty": 60}
_inside: dict[tuple[str, float], dict[str, str]] = {}  # what was read in a file, while Sakura runs


@dataclass(frozen=True)
class Song:
    path: Path
    title: str
    by: str = ""
    album: str = ""
    seconds: float = 0.0

    @property
    def name(self) -> str:
        return f"{self.title} by {self.by}" if self.by else self.title


def _plain(text: str) -> str:
    text = "".join(each for each in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(each) or ord(each) > 0x36F)
    return " ".join("".join(each if each.isalnum() or unicodedata.category(each).startswith("M") else " " for each in text.replace("'", "").replace("’", "")).split())


def _glued(text: str) -> str:
    return _plain(text).replace(" ", "")  # "cold play" is Coldplay


def folder() -> Path:
    try:
        said = re.search(r'^XDG_MUSIC_DIR="(?:\$HOME/)?([^"]+)"', (Path.home() / ".config/user-dirs.dirs").read_text(), re.MULTILINE)
    except (OSError, UnicodeDecodeError):
        said = None
    found = Path.home() / said[1] if said else Path.home() / "Music"
    return found if found.resolve() != Path.home().resolve() else Path.home() / "Music"


def _files() -> list[Song]:
    out: list[Song] = []
    top = folder()
    for here, folders, files in os.walk(top):
        folders[:] = sorted(each for each in folders if not each.startswith("."))
        for name in sorted(files):
            path = Path(here) / name
            if path.suffix.lower() not in MUSIC or name.startswith(".") or not name.isprintable() or not here.isprintable():
                continue
            stem = re.sub(r"^\d{1,3}[ ._-]+(?=\S)", "", path.stem)
            by, dash, title = stem.partition(" - ")
            above = path.relative_to(top).parts[:-1]
            out.append(Song(path, title if dash else stem, by if dash else above[0] if above else "", above[-1] if above else ""))
            if len(out) >= MOST_FILES:
                return out
    return out


def _tags(ctx: CapabilityContext, song: Song) -> Song:
    try:
        key = (str(song.path), song.path.stat().st_mtime)
        if key not in _inside:
            told = json.loads(kit.run(ctx, "ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags=title,artist,album:stream_tags=title,artist,album", "-of", "json", song.path))
            tags = [told.get("format", {}).get("tags", {}), *(each.get("tags", {}) for each in told.get("streams", []))]
            _inside[key] = {name.lower(): str(value) for each in reversed(tags) for name, value in each.items()} | {"length": str(told.get("format", {}).get("duration") or 0)}
    except (CapabilityError, OSError, ValueError):
        return song
    tags = _inside[key]
    return replace(song, title=tags.get("title") or song.title, by=tags.get("artist") or song.by, album=tags.get("album") or song.album, seconds=float(tags["length"]))


def _look_inside(ctx: CapabilityContext, songs: list[Song]) -> list[Song]:
    end = time.monotonic() + LOOK_INSIDE_S
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(lambda song: _tags(ctx, song) if time.monotonic() < end else song, songs))


def _alike(said: str, name: str) -> bool:
    """Heard not quite right, or written another way: "phulko ankha ma" is Phoolko Aankhama."""
    one, other = _glued(said), _glued(name)
    if min(len(one), len(other)) < 4:
        return False
    like = SequenceMatcher(None, one, other).ratio()
    return like >= 0.85 or like > 0.7 and len(bones(one)) > 2 and bones(one) == bones(other)


def _fits(what: str, songs: list[Song]) -> list[Song]:
    """The best kind of fit wins: the very title, then who it is by or the album, then every word somewhere, then what sounds alike."""
    title, by_, by = _plain(what).rpartition(" by ")
    if by_:
        theirs = [each for each in songs if _glued(by) in _glued(each.by)] or [each for each in songs if _alike(by, each.by)]
        return theirs if ANY.fullmatch(title) else _fits(title, theirs)
    if match := re.fullmatch(r"(?:(?:some|any|the|a|my) )?(?:songs?|music|album|something|anything) (?:by|from|of|called|named)? ?(?P<rest>.+)", _plain(what)):
        what = match["rest"]
    want, every = _glued(what), set(_plain(what).split())
    if not want:
        return []
    for fits in (
        lambda song: want == _glued(song.title),
        lambda song: want in (_glued(song.by), _glued(song.album)),
        lambda song: every <= set(_plain(f"{song.title} {song.by} {song.album}").split()),
        lambda song: _alike(what, song.title),
        lambda song: _alike(what, song.by) or _alike(what, song.album),
    ):
        if found := [each for each in songs if fits(each)]:
            return found
    return []


def find(ctx: CapabilityContext, what: str | None) -> list[Song]:
    songs = _files()
    if not songs:
        raise CapabilityError(f"there is no music in {folder().name}")
    if not what or ANY.fullmatch(_plain(what)):
        return songs
    if found := _fits(what, songs) or _fits(what, _look_inside(ctx, songs)):
        return found
    raise CapabilityError(f"no song in {folder().name} fits {what!r}")


def how_long(args: dict[str, Any]) -> tuple[str | None, int]:
    """What is asked for without its length, and the length in minutes, 0 for none. A song may be called "Four minutes of rain"."""
    what = args.get("what")
    if args.get("minutes") or not what or any(_glued(what) in (_glued(song.title), _glued(song.path.stem)) for song in _files()):
        return what, args.get("minutes") or 0
    for each in LENGTH:
        if match := each.fullmatch(what.strip()):
            number = _NUMBERS.get(match["n"].lower()) or float(match["n"])
            minutes = (number + (0.5 if match["half"] else 0)) * (60 if match["unit"].lower().startswith("hour") else 1)
            return match["what"], round(min(max(minutes, 1), 600))
    return what, 0


def filling(ctx: CapabilityContext, songs: list[Song], minutes: int) -> list[Song]:
    """Songs in a mixed order that together last about so long: as many as fit, then the one that comes closest to the end."""
    left, out = minutes * 60.0, []
    known = [each for each in _look_inside(ctx, random.sample(songs, min(len(songs), MOST_IN_A_LIST))) if each.seconds > 0]
    if not known:
        raise CapabilityError("I cannot see how long these songs are")
    for song in known:
        if song.seconds <= left:
            out.append(song)
            left -= song.seconds
    rest = [each for each in known if each not in out]
    if rest and (closest := min(rest, key=lambda each: abs(each.seconds - left))).seconds - left < left:
        out.append(closest)
    return out or [min(known, key=lambda each: each.seconds)]


def _effect(ctx: CapabilityContext, args: dict[str, Any]) -> str:
    what, minutes = how_long(args)
    said = in_words(find(ctx, what), what)
    return f"play about {minutes} minutes from {said}" if minutes else f"play {said}"


def in_words(songs: list[Song], what: str | None) -> str:
    if len(songs) == 1:
        return songs[0].name
    if not what or ANY.fullmatch(_plain(what)):
        return f"the {len(songs)} songs in {folder().name}, mixed"
    singers = {each.by for each in songs}
    return f"{len(songs)} songs{f' by {singers.pop()}' if len(singers) == 1 and '' not in singers else ''}"


def _hand_over(ctx: CapabilityContext, songs: list[Song], mixed: bool) -> tuple[list[Song], str, list[str]]:
    """A list in the order in which it plays, and what the player is started with."""
    found = _by_kind(ctx, "music player")
    if not found:
        raise CapabilityError("no music player is set as the standard one. Choose it in the system settings, under default applications")
    songs = random.sample(songs, min(len(songs), MOST_IN_A_LIST)) if mixed else songs[:MOST_IN_A_LIST]
    songs = [_tags(ctx, songs[0]), *songs[1:]]
    place = Path.home() / ".cache/sakura/playing.m3u8"
    place.parent.mkdir(parents=True, exist_ok=True)
    place.write_text("#EXTM3U\n" + "".join(f"{each.path}\n" for each in songs), encoding="utf-8")
    return songs, found[0][1], ["launch", found[0][0], str(place)]


def is_one_of(url: str, title: str, songs: list[str]) -> bool:
    """Whether what plays is from the list. Some players tell the file, others only the title."""
    if url.startswith("file:"):
        return unquote(urlparse(url).path) in songs
    return any(_glued(title) and _glued(title) in _glued(Path(each).stem) for each in songs)


def _has_one_of(ctx: CapabilityContext, files: list[str]) -> str | None:
    for each in player.players(ctx):
        about = {name: value.get("data") for name, value in player.ask(ctx, each, "Metadata").items()}
        if is_one_of(str(about.get("xesam:url") or ""), str(about.get("xesam:title") or ""), files):
            return each
    return None


def _plays(ctx: CapabilityContext, its: str) -> bool:
    return player.look(ctx, its)["state"] == "playing"


def _play(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    what, minutes = how_long(args)
    chosen = find(ctx, what)
    if minutes:
        chosen = filling(ctx, chosen, minutes)
    songs, name, words = _hand_over(ctx, chosen, mixed=not minutes and (not what or ANY.fullmatch(_plain(what)) is not None))
    files = [str(each.path) for each in songs]
    for patience in (3.0, 8.0):  # a player that was not open yet may start without the list
        _start(ctx, words, name)
        if kit.wait(ctx, lambda: _has_one_of(ctx, files) is not None, patience):
            break
    if (its := _has_one_of(ctx, files)) is None:
        raise CapabilityError(f"{name} is open, but did not take the songs")
    if not kit.wait(ctx, lambda: _plays(ctx, its), 1.0):
        kit.run(ctx, "busctl", "--user", "call", its, *player.PLACE, "Play")
        kit.wait(ctx, lambda: _plays(ctx, its), 3.0)
    return {"count": len(songs), "songs": files[:20], "first": songs[0].name, "player": its, "minutes": round(sum(each.seconds for each in songs) / 60) if minutes else 0}


def _checked(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    return VerificationResult(_plays(ctx, output["player"]), player.in_words(player.look(ctx, output["player"])))


def told(output: dict[str, Any]) -> str:
    if output.get("minutes"):
        return f"Playing {output['count']} song{'s' if output['count'] != 1 else ''}, {output['minutes']} minutes in all. When the music stops, the time is up. The first is {output['first']}."
    return f"Playing {output['first']}." if output["count"] == 1 else f"Playing {output['count']} songs. The first is {output['first']}."


def lasts(seconds: float) -> str:
    whole = round(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02}:{whole % 60:02}" if whole >= 3600 else f"{whole // 60}:{whole % 60:02}"


def _listed(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    songs = _look_inside(ctx, find(ctx, args.get("what")))
    songs.sort(key=lambda each: (_plain(each.by), _plain(each.album), str(each.path)))
    singers = Counter(each.by for each in songs if each.by)
    return {"folder": str(folder()), "count": len(songs), "minutes": round(sum(each.seconds for each in songs) / 60), "singers": [f"{name} ({number})" for name, number in singers.most_common(40)],
            "songs": [{"title": each.title, "by": each.by, "album": each.album, "length": lasts(each.seconds) if each.seconds else "", "file": each.path.name} for each in songs[:60]]}


def _listed_lines(output: dict[str, Any]) -> list[str]:
    more = output["count"] - len(output["songs"])
    return [f"{many(output['count'], 'song')} in {Path(output['folder']).name}" + (f", {many(output['minutes'], 'minute')} in all" if output["minutes"] else "") + ":",
            *(f"- {each['title']}" + (f" by {each['by']}" if each["by"] else "") + (f", {each['length']}" if each["length"] else "") for each in output["songs"]), *([f"and {more} more"] if more > 0 else [])]


def _playlist(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[Path, list[Song]]:
    name = re.sub(r"[^\w -]", "", " ".join(str(args["name"]).split())).strip()[:80]
    if not name:
        raise CapabilityError("the playlist needs a name")
    place = folder() / f"{name}.m3u8"
    if os.path.lexists(place):
        raise CapabilityError(f"there is a playlist {name!r} already. Choose another name")
    found: dict[Path, Song] = {}
    for what in args["songs"]:
        found |= {each.path: each for each in find(ctx, what) if each.path not in found}
    songs: dict[tuple[str, str, int], Song] = {}
    for each in _look_inside(ctx, list(found.values())[:MOST_IN_A_LIST]):
        songs.setdefault((_glued(each.by), _glued(each.title), round(each.seconds)), each)  # the same one as MP3 and as WAV plays once
    return place, list(songs.values())


def _playlist_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    place, songs = _playlist(ctx, args)
    first = ", ".join(each.name for each in songs[:5])
    return {"mutates": True, "effect": f"write the playlist {place.stem!r} with {many(len(songs), 'song')} into {place.parent}: {first}{' and more' if len(songs) > 5 else ''}"}


def _write_playlist(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    place, songs = _playlist(ctx, args)
    lines = [f"#EXTINF:{round(each.seconds) or -1},{' - '.join(filter(None, (each.by, each.title)))}\n{each.path.relative_to(place.parent)}\n".replace("\r", " ") for each in songs]
    with place.open("x", encoding="utf-8") as file:
        file.write("#EXTM3U\n" + "".join(lines))
    return {"path": str(place), "count": len(songs), "minutes": round(sum(each.seconds for each in songs) / 60), "_undo": [{"kind": "trash", "path": str(place)}], "_undo_summary": f"write the playlist {place.stem}"}


def music_capabilities() -> list[Capability]:
    return [Capability(
        id="player.songs", description="Which songs are in the owner's music folder, by title, singer or album, with who they are by and how long they last. It reads what is written inside the files.",
        args={"what": ArgSpec("str", "title, singer or album; nothing for all of them", max_length=200)}, risk=frozenset({"read"}), permission="look into your music folder", idempotency="read-only; safe to retry",
        rollback="none needed (read-only)", timeout_s=30.0, preview_fn=lambda args, ctx: {"mutates": False, "effect": "look through your songs"}, run_fn=_listed,
        verify_fn=lambda ctx, args, output: VerificationResult(Path(output["folder"]).is_dir() and output["count"] >= len(output["songs"]), "the music folder is there"),
        answer_fn=lambda ctx, args, output: _listed_lines(output), on_shelf=True, phrases=("which songs do I have", "songs by", "how long is the song", "my music", "who sings"),
        examples=(("which songs do I have", {}), ("list my songs", {}), ("what music do I have", {})),
    ), Capability(
        id="player.playlist", description="Write a playlist into the owner's music folder, that every music player can open. It copies and moves no song.",
        args={"name": ArgSpec("str", "its name, such as Rainy evening", required=True, max_length=100), "songs": ArgSpec("list[str]", "titles, singers or albums, in the order in which they shall play: [\"The Lamps\", \"Yellow by Coldplay\"]", required=True, max_items=100, max_length=200)},
        risk=frozenset({"modify"}), permission="write a new playlist into your music folder", idempotency="a playlist is never overwritten", rollback="?undo moves the playlist to the trash", timeout_s=30.0,
        preview_fn=_playlist_effect, run_fn=_write_playlist,
        verify_fn=lambda ctx, args, output: VerificationResult(Path(output["path"]).is_file() and Path(output["path"]).read_text(encoding="utf-8").count("#EXTINF:") == output["count"], "the playlist and its songs are there"),
        answer_fn=lambda ctx, args, output: f"The playlist is ready, with {many(output['count'], 'song')}" + (f" and {many(output['minutes'], 'minute')}" if output["minutes"] else "") + f": {output['path']}",
        on_shelf=True, phrases=("make a playlist", "playlist with", "put songs into a playlist"),
    ), Capability(
        id="player.play", description="Play songs from the owner's music folder: a title, a singer, an album, or any.",
        args={"what": ArgSpec("str", "title, singer or album, such as Yellow by Coldplay; nothing for any music", max_length=200),
              "minutes": ArgSpec("int", "how long the music lasts altogether, when the user says so", min_value=1, max_value=600)},
        risk=frozenset({"modify"}), permission="play music", idempotency="starts from the beginning", rollback="pause the music", timeout_s=60.0,
        preview_fn=lambda args, ctx: {"mutates": True, "effect": _effect(ctx, args)}, run_fn=_play, verify_fn=_checked,
        answer_fn=lambda ctx, args, output: told(output), on_shelf=True, phrases=("play some music", "play a song", "play songs by", "play the album", "minutes of music", "hour of music"),
        examples=(("play my songs", {}), ("play songs from my music folder", {})),
    )]
