"""Text that is piped into a question: `make 2>&1 | ? why did this fail`. The user hands it over to be looked at. They did not type it, so nothing in it is a request."""

import array
import fcntl
import functools
import os
import re
import select
import stat
import sys
import termios
from collections import deque
from typing import Any, Iterable

from .context import chars_for_tokens, estimate_tokens
from .privacy import redact_secrets
from .words import visible

NO_QUESTION = "What is this? If something went wrong: what, why, and what would fix it?"
KEPT_BYTES = 2 * 1024 * 1024  # of the start, and as much of the end
LINE_CHARS = 400  # a longer line is shown in pieces, so that a part of it can be left out
MARK_TOKENS = 20  # `...[lines 1234-5678 left out]...`
START_SHARE, END_SHARE = 0.15, 0.45  # of the room. The rest is for what looks like trouble, and what that leaves goes to the end
ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[ -/]*[0-~])")  # colours, and what else a terminal acts on
TYPED_OVER = re.compile(r"(?m)^[^\n]*\r(?=[^\r\n])|[^\n]\x08")  # the earlier states of a progress bar, and letters
# In a line in small letters. Not after a hyphen, as in -Werror, and not in `0 errors`.
TROUBLE = re.compile(
    r"\b(?<!\b0 )(?<!-)(?:errors?|err(?=!)|fatal|fail(?:ed|ure|s)?|traceback|panic(?:ked)?|denied|refused|rejected|undefined|unbound|cannot|can't|could ?n(?:o|')t"
    r"|no such|not found|no space|out of memory|killed|abort(?:ed)?|segmentation fault|unexpected|timed out|invalid|missing|conflict|expired)\b")
NAMED = re.compile(r"[A-Z]\w*(?:Error|Exception)\b")  # as in KeyError


class PipedError(ValueError):
    """There is nothing in it that a question could be about."""


def incoming(stream: Any = None, *, sockets: bool = False) -> int | None:
    """The input's file descriptor when a pipe or a file is on it. Not a keyboard, not nothing, and not a file that was read to its end.
    Some programs give those they start a socket for a pipe, and often leave it open for good."""
    try:
        fd = (stream or sys.stdin).fileno()
        if isinstance(fd, bool) or not isinstance(fd, int):
            return None
        info = os.fstat(fd)
        if stat.S_ISREG(info.st_mode):
            return fd if os.lseek(fd, 0, os.SEEK_CUR) < info.st_size else None
        return fd if stat.S_ISFIFO(info.st_mode) or sockets and stat.S_ISSOCK(info.st_mode) else None
    except (AttributeError, OSError, TypeError, ValueError):  # closed, or not a real file
        return None


def left_unread(stream: Any = None, *, or_coming: bool = False) -> bool:
    """Whether some of it is there already, or may still come. Does not wait."""
    fd = incoming(stream, sockets=not or_coming)
    if fd is None or stat.S_ISREG(os.fstat(fd).st_mode):
        return fd is not None
    there = array.array("i", [0])
    fcntl.ioctl(fd, termios.FIONREAD, there)
    return there[0] > 0 or or_coming and not select.select([fd], [], [], 0)[0]


class Piped:
    """What came in, cleaned, as lines with their numbers."""

    how = "piped in"

    def __init__(self, first: bytes, last: bytes = b"", count: int = 0):
        """`last` is the end of a text whose middle was dropped, and `count` the lines of all of it."""
        if b"\0" in first or b"\0" in last:
            raise PipedError("what came through the pipe is not text")
        start, end = self._lines(first), self._lines(last)
        self.lines = [*start, *end]
        self.count = count or len(self.lines)
        self.numbers = [*range(1, len(start) + 1), *range(self.count - len(end) + 1, self.count + 1)]
        if not any(line.strip() for line in self.lines):
            raise PipedError("nothing came through the pipe. Errors come along only with 2>&1, as in: make 2>&1 | ? why did this fail")

    @staticmethod
    def _lines(data: bytes) -> list[str]:
        text = TYPED_OVER.sub("", ESCAPES.sub("", data.decode("utf-8", errors="replace").replace("\r\n", "\n")))
        return redact_secrets(text)[0].removesuffix("\n").split("\n") if text else []

    @functools.cached_property
    def trouble(self) -> list[int]:
        """Where a line looks as if something went wrong."""
        return [at for at, line in enumerate(self.lines) if TROUBLE.search(line.lower()) or NAMED.search(line)]

    def shown(self, tokens: int) -> tuple[str, int]:
        """As much as fits: the start, the end and, from between, the first lines that look like trouble with those around them. And how many lines that is."""
        pieces = [(at, line[cut : cut + LINE_CHARS], cut) for at, line in enumerate(self.lines) for cut in range(0, max(1, len(line)), LINE_CHARS)]
        chosen: set[int] = set()
        left = tokens

        def take(which: Iterable[int], share: float = 1.0) -> None:
            """Up to a share of the room. The first of them only has to fit at all."""
            nonlocal left
            room = tokens * share
            for number, each in enumerate(which):
                if each not in chosen:
                    cost = estimate_tokens(pieces[each][1]) + 1 + (0 if chosen & {each - 1, each + 1} else MARK_TOKENS)
                    if cost > left or number and cost > room:
                        return
                    chosen.add(each)
                    room, left = room - cost, left - cost

        if len(pieces) <= tokens:
            take(range(len(pieces)))
        if len(chosen) < len(pieces):
            chosen, left = set(), tokens
            wanted = set(self.trouble)
            hits = [number for number, piece in enumerate(pieces) if piece[0] in wanted]
            take(range(len(pieces)), START_SHARE)
            take(reversed(range(len(pieces))), END_SHARE)
            take(near for hit in hits for near in range(max(0, hit - 1), min(len(pieces), hit + 4)))
            take(reversed(range(len(pieces))))
        text, before = [], -1
        for each in [*sorted(chosen), len(pieces)]:
            if each - before > 1:
                start, end = (self.numbers[pieces[number][0]] for number in (before + 1, each - 1))
                part = "part of " if pieces[before + 1][2] or each < len(pieces) and pieces[each][2] else ""
                text.append(f"...[{part}line{f's {start}-{end}' if end > start else f' {start}'} left out]...")
            if each < len(pieces):
                text.append(pieces[each][1])
            before = each
        return visible("\n".join(text)), len({pieces[each][0] for each in chosen})


_ASKS = re.compile(r"\W*(?:why|what|where|when|which|who|how|is|are|does|do|did|can|could|please|explain|sum|summari[sz]e|find|check|look|read|tell|translate|here|this|help|show|count|compare|review|fix)\b", re.I)


def pasted(text: str, most_tokens: int) -> tuple[str, Piped] | None:
    """The question and the long text under or above it, when both came in one message that is too long to be read whole. The log is then shortened with care and not cut in its middle."""
    if estimate_tokens(text) <= most_tokens:
        return None
    lines = text.strip().split("\n")
    top = next((at for at, line in enumerate(lines[:6]) if not line.strip()), 0) or 1  # a few lines and a gap, or the first line
    first, last = " ".join(" ".join(lines[:top]).split()), lines[-1].strip()
    if len(lines) > 1 and len(first) <= 600 and (first.endswith(("?", ":")) or _ASKS.match(first)):
        question, rest = first, lines[top:]
    elif len(lines) > 1 and len(last) <= 600 and (last.endswith("?") or _ASKS.match(last)):
        question, rest = last, lines[:-1]
    elif (found := re.match(r"([^\n]{4,300}?[?:])\s", text.strip())) and (found[1].endswith("?") or _ASKS.match(found[1])):
        question, rest = found[1], [text.strip()[found.end():]]
    else:
        question, rest = NO_QUESTION, lines
    try:
        there = Piped("\n".join(rest).encode("utf-8", "replace"))
    except PipedError:
        return None
    there.how = "pasted"
    return question, there


def counts(piped: dict[str, int]) -> str:
    """`212 lines piped in, 96 of them shown to the model`"""
    came = f"{piped['lines']:,} line{'s' if piped['lines'] != 1 else ''} {'pasted' if piped.get('pasted') else 'piped in'}"
    return came + (f", {piped['shown']:,} of them shown to the model" if piped["shown"] < piped["lines"] else "")


def _next(fd: int) -> bytes:
    """What comes next. Never a read that has to wait: a Ctrl-C in the moment before it would be lost, and only a second one would stop it."""
    while not select.select([fd], [], [], 0.5)[0]:
        pass
    return os.read(fd, 1 << 16)


def take_in(fd: int, waiting: Any = None) -> Piped:
    """Read all of it, which takes as long as the command before the pipe. Of a very long text the middle is dropped. `waiting` is called once when nothing comes for a second."""
    first, last, size, lines, dropped = bytearray(), deque(), 0, 0, False
    if waiting is not None and not select.select([fd], [], [], 1.0)[0]:
        waiting()
    while chunk := _next(fd):
        lines, unfinished = lines + chunk.count(b"\n"), not chunk.endswith(b"\n")
        if len(first) < KEPT_BYTES:
            first += chunk
            continue
        last.append(chunk)
        size += len(chunk)
        while size - len(last[0]) >= KEPT_BYTES:
            size, dropped = size - len(last.popleft()), True
    return Piped(first, b"".join(last), lines + unfinished) if dropped else Piped(first + b"".join(last))
