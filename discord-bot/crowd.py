"""When many write at once: who has the model next, and how much one friend can ask at a time. In memory only."""

import asyncio
import contextlib
from collections import Counter, deque
from collections.abc import AsyncIterator, Iterator
from contextvars import ContextVar

from brain import ModelError

ASKING: ContextVar[int] = ContextVar("asking", default=0)  # for whom she works in this task
WAITS = 300.0  # seconds that a friend's question waits for its turn. They see all the time that she has heard it
FEW, WHILE, AT_ONCE = 5, 10.0, 3  # so many messages in so many seconds, and so many questions of one friend at a time
SLOWER = ("One petal after the other, {who}. Give me ten seconds, and I am all yours again. 🌸", "{who}, you type faster than I can bloom. Ten seconds, please. 🌸", "I have two ears and you have ten fingers, {who}. Let me catch up for ten seconds. 😌",
          "So many words, {who}, and I want to read each of them. Slowly, please: ten seconds. 🌸", "Wait, {who}, my petals are all in the air. In ten seconds I have collected them. 🌸")
STILL = ("I am still on your other questions, {who}. Ask this one again when they are done. 🌸", "Three at a time is all that I can carry, {who}. Keep this one warm for me. 🫖", "Your questions are standing in a queue, {who}, and it is polite and long. This one again in a moment, please. 🌸",
         "One of your answers is still in the oven, {who}. Ask me this again when it is out. 🥐", "I have not forgotten the others, {who}. First those, then this one, if you say it again. 🌸")


EAR = "👂"  # under a message that has to wait, until its answer is there: she has heard it
QUEUED = ("I have heard you, {who}. Somebody was faster, and then it is your turn. 🌸", "Your question has a chair in the waiting room, {who}, the one by the window. 🪑", "Heard, {who}, and written on my petal. The others first, then I am all ears. 👂", "You are in my queue, {who}, and there is tea. 🍵")
QUEUED_PLAIN = ("I have heard you, {who}. It is your turn in a moment.",)
NO_TURN = "So much was asked of me that your question never got its turn, and that was not your fault. Ask it once more, please. 🌸"
GOES = "I have to close my eyes for a moment, and your question goes with it. Ask me again in a minute or two. 🌸"  # said when she is stopped


class NoTurn(ModelError):
    """The model is fine, but others kept it busy."""


class Rota:
    """One question of a friend at a time goes to the model, and next comes the friend who has waited longest since their last one. While it works for the owner, no friend begins."""

    def __init__(self) -> None:
        self.busy, self.owner, self.count = False, 0, 0
        self.queue: list[tuple[int, asyncio.Future[None]]] = []
        self.had: dict[int, int] = {}  # which number the last turn of each friend had

    @contextlib.asynccontextmanager
    async def turn(self, who: int, is_owner: bool) -> AsyncIterator[None]:
        if is_owner:
            self.hold()
            try:
                yield
            finally:
                self.release()
            return
        mine = asyncio.get_running_loop().create_future()
        self.queue.append((who, mine))
        self._next()
        try:
            await asyncio.wait_for(asyncio.shield(mine), WAITS)
        except BaseException as exc:
            if mine.done():  # it came in the same moment
                self._done()
            else:
                self.queue.remove((who, mine))
            if isinstance(exc, asyncio.TimeoutError):
                raise NoTurn(f"no turn within {WAITS:.0f} seconds") from exc
            raise
        try:
            yield
        finally:
            self._done()

    def is_waiting(self, who: int) -> bool:
        return any(each == who for each, _turn in self.queue)

    def is_busy(self) -> bool:
        return bool(self.busy or self.owner)

    def hold(self) -> None:
        self.owner += 1

    def release(self) -> None:
        self.owner -= 1
        self._next()

    def _done(self) -> None:
        self.busy = False
        self._next()

    def _next(self) -> None:
        if self.busy or self.owner:
            return
        if not self.queue:
            self.had.clear()
            return
        one = min(self.queue, key=lambda each: self.had.get(each[0], 0))  # of equal ones the first
        self.queue.remove(one)
        self.busy, self.count = True, self.count + 1
        self.had[one[0]] = self.count
        one[1].set_result(None)


class Rush:
    """How fast somebody writes to her, and how many of their questions she has not answered yet."""

    def __init__(self) -> None:
        self.wrote: dict[int, deque[float]] = {}
        self.told: set[tuple[int, str]] = set()
        self.open: Counter[int] = Counter()

    def too_fast(self, who: int, now: float) -> bool:
        """Every message counts, so it ends with a short pause."""
        times = self.wrote.setdefault(who, deque(maxlen=FEW + 1))
        times.append(now)
        fast = len(times) > FEW and now - times[0] < WHILE
        if not fast:
            self.told.discard((who, "fast"))
        return fast

    def tell(self, who: int, why: str) -> bool:
        """Whether she says something about it: once, and then she is quiet."""
        first = not self.is_slowed(who)
        self.told.add((who, why))
        return first

    def is_slowed(self, who: int) -> bool:
        """She has just asked them to wait, so this is no moment for small extras."""
        return bool({(who, "fast"), (who, "many")} & self.told)

    @contextlib.contextmanager
    def one_more(self, who: int) -> Iterator[None]:
        """A question of theirs is open."""
        self.open[who] += 1
        try:
            yield
        finally:
            self.open[who] -= 1
            if not self.open[who]:
                del self.open[who]
                self.told.discard((who, "many"))
