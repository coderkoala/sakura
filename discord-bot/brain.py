"""What the bot decides and remembers. Nothing in here knows Discord, so all of it can be tested without."""

import json
import os
import re
from collections import OrderedDict, deque
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LIMIT = 2000  # characters that Discord takes in one message
MOST_CONVERSATIONS = 500
MOST_PERSONA = 4000
PERSONA = "You are a friendly assistant that answers on Discord on behalf of the person who runs you. You are an AI and say so when you are asked. You do not make promises or appointments for them. Keep answers short."


class SettingsError(Exception):
    pass


def user_id(text: str) -> int | None:
    """An ID as digits, or as the mention that Discord makes of it."""
    match = re.fullmatch(r"\s*(?:<@!?(\d{15,20})>|(\d{15,20}))\s*", text or "")
    return int(match[1] or match[2]) if match else None


@dataclass(frozen=True)
class Settings:
    token: str
    owner: int
    allowed: frozenset[int]
    base_url: str
    model: str
    api_key: str
    history: int
    max_tokens: int
    timeout_s: float

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        def needed(name: str) -> str:
            if not (value := env.get(name, "").strip()):
                raise SettingsError(f"{name} is not set. Copy .env.example to .env and fill it in")
            return value

        def number(name: str, default: int, least: int, most: int) -> int:
            raw = env.get(name, "").strip() or str(default)
            if not raw.isascii() or not raw.isdigit() or not least <= int(raw) <= most:
                raise SettingsError(f"{name} must be a whole number from {least} to {most}")
            return int(raw)

        if (owner := user_id(needed("OWNER_ID"))) is None:
            raise SettingsError("OWNER_ID must be your Discord user ID: 15 to 20 digits")
        allowed = set()
        for each in filter(None, (part.strip() for part in env.get("ALLOWED_USER_IDS", "").split(","))):
            if (found := user_id(each)) is None:
                raise SettingsError(f"ALLOWED_USER_IDS: {each!r} is no Discord user ID")
            allowed.add(found)
        base_url = needed("LLM_BASE_URL").rstrip("/")
        if not re.match(r"https?://[^/\s]+", base_url):
            raise SettingsError("LLM_BASE_URL must begin with http:// or https://")
        return cls(needed("DISCORD_TOKEN"), owner, frozenset(allowed), base_url, needed("LLM_MODEL"), env.get("LLM_API_KEY", "").strip(),
                   number("HISTORY_MESSAGES", 10, 2, 100), number("LLM_MAX_TOKENS", 1500, 16, 32768), float(number("LLM_TIMEOUT_SECONDS", 300, 5, 3600)))


def write_json(path: Path, value: Any) -> None:
    """All of it or nothing, and readable for the owner of the file only."""
    new = path.with_name(f"{path.name}.new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())
    os.replace(new, path)


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SettingsError(f"{path.name} cannot be read: {exc}. Repair it or delete it") from exc
    if not isinstance(value, dict):
        raise SettingsError(f"{path.name} does not hold what it should. Repair it or delete it")
    return value


class Allowlist:
    """Who gets an answer. What the owner said last counts, so somebody in .env can be revoked too, and stays so after a restart."""

    def __init__(self, path: Path, owner: int, from_env: frozenset[int]):
        self.path, self.owner, self.from_env = path, owner, from_env
        kept = read_json(path)
        self.approved, self.revoked = (self._ids(kept, name) for name in ("approved", "revoked"))

    def _ids(self, kept: dict[str, Any], name: str) -> set[int]:
        listed = kept.get(name, [])
        found = [user_id(str(each)) for each in listed] if isinstance(listed, list) else [None]
        if None in found:  # guessing here could let in somebody who was revoked
            raise SettingsError(f"{self.path.name}: {name!r} must be a list of user IDs. Repair the file or delete it")
        return {each for each in found if each is not None}

    def allows(self, who: int) -> bool:
        return who == self.owner or who not in self.revoked and (who in self.approved or who in self.from_env)

    def everybody(self) -> list[int]:
        return sorted((self.from_env | self.approved) - self.revoked - {self.owner})

    def _keep(self, approved: set[int], revoked: set[int]) -> None:
        # As text: many programs round numbers of this length. In memory only once it is on the disk.
        write_json(self.path, {"approved": [str(each) for each in sorted(approved)], "revoked": [str(each) for each in sorted(revoked)]})
        self.approved, self.revoked = approved, revoked

    def approve(self, who: int) -> bool:
        """False when they were allowed before."""
        if self.allows(who):
            return False
        self._keep(self.approved | {who}, self.revoked - {who})
        return True

    def revoke(self, who: int) -> bool:
        """False when they were not allowed anyway."""
        if who == self.owner:
            raise ValueError("the owner cannot be revoked")
        if not self.allows(who):
            return False
        self._keep(self.approved - {who}, self.revoked | {who})
        return True


class Persona:
    def __init__(self, path: Path):
        self.path = path
        kept = read_json(path).get("persona")
        self.text = kept if isinstance(kept, str) and kept.strip() else PERSONA

    def set(self, text: str) -> None:
        text = text.strip()
        if not text or len(text) > MOST_PERSONA:
            raise ValueError(f"the persona must have 1 to {MOST_PERSONA} characters")
        write_json(self.path, {"persona": text})
        self.text = text

    def reset(self) -> None:
        self.path.unlink(missing_ok=True)
        self.text = PERSONA


class Memory:
    """The last messages of each conversation, in memory only: a restart forgets them."""

    def __init__(self, most: int):
        self.most = most
        self._kept: OrderedDict[int, deque[dict[str, str]]] = OrderedDict()

    def before(self, conversation: int) -> list[dict[str, str]]:
        found = list(self._kept.get(conversation, ()))
        while found and found[0]["role"] != "user":  # some models refuse a conversation that begins with their own words
            found.pop(0)
        return found

    def add(self, conversation: int, question: str, answer: str) -> None:
        kept = self._kept.setdefault(conversation, deque(maxlen=self.most))
        kept.append({"role": "user", "content": question})
        kept.append({"role": "assistant", "content": answer})
        self._kept.move_to_end(conversation)
        while len(self._kept) > MOST_CONVERSATIONS:
            self._kept.popitem(last=False)

    def clear(self, conversation: int | None = None) -> None:
        if conversation is None:
            self._kept.clear()
        else:
            self._kept.pop(conversation, None)


def request_for(settings: Settings, persona: str, before: list[dict[str, str]], question: str) -> dict[str, Any]:
    return {"model": settings.model, "messages": [{"role": "system", "content": persona}, *before, {"role": "user", "content": question}], "max_tokens": settings.max_tokens, "stream": False}


def answer_in(reply: Any) -> str:
    """The words of an OpenAI-style reply, without what a model thought aloud. Empty when there are none."""
    try:
        text = reply["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if not isinstance(text, str):
        return ""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    return re.sub(r"<think>.*", "", text, flags=re.S).strip()  # cut off before it had finished thinking


def pieces(text: str, limit: int = LIMIT) -> list[str]:
    """The text in messages that Discord takes: cut at a paragraph, a line or a word, and code stays code in each of them."""
    out, fence, text = [], "", text.strip()
    while text:
        start = f"{fence}\n" if fence else ""
        room = limit - len(start) - 4  # 4 for a closing fence
        if len(start) + len(text) <= limit:
            out.append(start + text)
            break
        cut = next((at for mark in ("\n\n", "\n", " ") if (at := text.rfind(mark, 0, room + 1)) > room // 2), room)
        piece, text = text[:cut].rstrip(), text[cut:]
        for line in piece.splitlines():
            if (mark := re.match(r"\s*(```)([\w+-]{0,30})", line)) and line.count("```") % 2:
                fence = "" if fence else mark[1] + mark[2]
            elif line.count("```") % 2:  # a fence in the middle of a line
                fence = "" if fence else "```"
        out.append(start + piece + ("\n```" if fence else ""))
        text = text.lstrip("\n") if fence else text.lstrip()  # code keeps the spaces its lines begin with
        if fence and (end := re.match(r"```[ \t]*(?:\n|$)", text)):  # the code ended just here
            fence, text = "", text[end.end():].lstrip()
    return [each for each in out if each.strip()]
