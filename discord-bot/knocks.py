"""People who call her and are not on the list: the owner hears of it, they do not. And who of the friends has been welcomed."""

from pathlib import Path
from typing import Any

from brain import read_games, write_json

DAY = 86400
QUIET = 7 * DAY  # after "Not now"
MOST = 5  # people in a day whom the owner hears about one by one; then one last message, and silence until tomorrow


def sound(name: str, kept: Any) -> bool:
    if name == "welcomed":
        return isinstance(kept, list) and all(int(who) > 0 for who in kept)
    return name == "called" and all(int(who) > 0 and one["at"] > 0 and one["until"] > 0 for who, one in kept.items())


def plain(name: str) -> str:
    """A name that somebody chose, so that it can do nothing in a message: no markup, no link, no ping, no hidden signs."""
    shown = " ".join("".join(each if each.isprintable() else " " for each in str(name)).replace("`", "'").split())
    return f"`{shown[:40] or '?'}`"


class Knocks:
    """Only numbers and times are kept, never what somebody said."""

    def __init__(self, path: Path):
        self.path = path
        kept = read_games(path, sound)
        self.called: dict[str, dict[str, float]] = kept.get("called") or {}  # when somebody called, and until when I say no more about them
        self.welcomed = {int(who) for who in kept.get("welcomed") or ()}
        self.full = 0.0  # until when I have said that there are too many

    def keep(self) -> None:
        write_json(self.path, {"called": self.called, "welcomed": [str(each) for each in sorted(self.welcomed)]})

    def tidy(self, now: float) -> None:
        """Strangers whose day is over."""
        if len(left := {who: one for who, one in self.called.items() if now < one["until"]}) < len(self.called):
            self.called = left
            self.keep()

    def lately(self, now: float) -> list[int]:
        """Who called in the last day, the newest first."""
        return [int(who) for who, one in sorted(self.called.items(), key=lambda each: -each[1]["at"]) if now - one["at"] < DAY]

    def knock(self, who: int, now: float) -> str:
        """ "tell" the owner about this one, tell them that there are "many", or nothing. A flood writes nothing to the disk."""
        if now < self.full or (one := self.called.get(str(who))) and now < one["until"]:
            return ""
        if len(self.lately(now)) >= MOST:
            self.full = now + DAY
            return "many"
        self.called = {**{each: one for each, one in self.called.items() if now < one["until"]}, str(who): {"at": now, "until": now + DAY}}
        self.keep()
        return "tell"

    def not_now(self, who: int, now: float) -> None:
        self.called = {**self.called, str(who): {"at": self.called.get(str(who), {}).get("at", now), "until": now + QUIET}}
        self.keep()

    def let_in(self, who: int) -> None:
        """Approved or revoked: a new beginning, with a welcome."""
        if str(who) in self.called or who in self.welcomed:
            self.called = {each: one for each, one in self.called.items() if each != str(who)}
            self.welcomed = self.welcomed - {who}
            self.keep()

    def welcome(self, who: int) -> bool:
        """True the first time that a friend is answered."""
        if who in self.welcomed:
            return False
        self.welcomed = self.welcomed | {who}
        self.keep()
        return True
