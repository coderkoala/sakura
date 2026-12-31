"""Time capsules: everybody puts one line in, nobody can read them, and she opens it in the channel on the day."""

import secrets
from pathlib import Path
from typing import Any

from brain import Kept

MOST, MOST_LETTERS = 20, 25
SHORTEST = 600  # seconds


class Capsules(Kept):
    def __init__(self, path: Path):
        super().__init__(path, lambda name, one: one["id"] == name and one["at"] > one["since"] >= 0 and one["channel"] and isinstance(one["name"], str) and all(int(who) >= 0 and each["text"] and each["name"] for who, each in one["letters"].items()))

    def bury(self, at: float, now: float, channel: int, name: str) -> dict[str, Any]:
        if at - now < SHORTEST:
            raise ValueError("That is no time capsule, that is a drawer. At least ten minutes, please.")
        if len(self.kept) >= MOST:
            raise ValueError(f"I have {MOST} capsules in the ground already. Dig one up first: /capsule")
        made = {"id": secrets.token_hex(4), "at": at, "since": now, "channel": channel, "name": " ".join(name.split())[:80], "letters": {}}
        self.write({**self.kept, made["id"]: made})
        return made

    def put(self, which: str, who: int, name: str, text: str) -> int | None:
        """How many letters are in it now. One for each person; a new one takes the place of the old. None when it is open, gone or full."""
        one = self.kept.get(which)
        if one is None or one.get("sent") or str(who) not in one["letters"] and len(one["letters"]) >= MOST_LETTERS:
            return None
        letters = {**one["letters"], str(who): {"name": name[:40], "text": " ".join(text.split())[:300]}}
        self.write({**self.kept, which: {**one, "letters": letters}})
        return len(letters)

    def due(self, now: float) -> list[dict[str, Any]]:
        return sorted((each for each in self.kept.values() if each["at"] <= now), key=lambda each: each["at"])

    def coming(self) -> list[dict[str, Any]]:
        return sorted(self.kept.values(), key=lambda each: each["at"])

    def change(self, which: str, **new: Any) -> None:
        self.write({**self.kept, which: {**self.kept[which], **new}})

    def leave(self, who: int) -> None:
        new = {which: {**one, "letters": {each: letter for each, letter in one["letters"].items() if each != str(who)}} for which, one in self.kept.items()}
        if new != self.kept:
            self.write(new)

    def drop(self, which: str) -> None:
        self.write({each: one for each, one in self.kept.items() if each != which})


def opened(one: dict[str, Any]) -> str:
    head = f"⏳ **The time capsule{': ' + one['name'] if one['name'] else ''}**\nBuried <t:{int(one['since'])}:D>, and I did not peek. (I peeked at the outside.)"
    if not one["letters"]:
        return f"{head}\nIt is empty. Very modern."
    return head + "".join(f"\n\n💌 <@{who}> wrote:\n> {letter['text']}" for who, letter in one["letters"].items())
