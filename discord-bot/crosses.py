"""Noughts and crosses for people who are rarely there at the same time: petals against leaves. Each has only three on the board, and with the fourth the oldest falls off, so nobody can end it with a draw."""

import re
import secrets
from typing import Any

from brain import Kept

LASTS = 14 * 86400  # seconds without a move, and the board is put away
MINE, SIGNS = 3, ("🌸", "🍂")  # signs of one player on the board
LINES = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))
ASKED = re.compile(r"\W*(?:please )?(?:(?:let'?s |can we |i want to |we want to )?(?:play|start|show(?: us| me)?) )?(?:a |the |our )?(?:(?:game|round) of )?(?:noughts (?:and|&|n) crosses|tic[- ]?tac[- ]?toe|petals (?:and|against) leaves)(?: board)?(?: please| with us)?\W*", re.I)
WON = ("I saw it coming three moves ago, and said nothing. It was very hard.", "The other side has asked for a recount. There are three. I counted.", "A small board, a great deal of drama.", "Somebody will say that they were only warming up.")


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and bool(re.fullmatch(r"[0-9a-f]{8}", one["id"])) and one["at"] >= 0 and len(one["who"]) <= 2 and all(isinstance(who, int) for who in one["who"]) and all(0 <= cell < 9 and 0 <= side < 2 for side, cell in one["moves"])


class Crosses(Kept):
    """One board for each channel."""

    def __init__(self, path: Any):
        super().__init__(path, sound)

    def begin(self, place: int, now: float) -> dict[str, Any]:
        """The board that lies here, or a new one."""
        self.tidy(now)
        if str(place) not in self.kept:
            self.write({**self.kept, str(place): {"id": secrets.token_hex(4), "who": [], "moves": [], "at": now}})
        return self.kept[str(place)]

    @staticmethod
    def board(one: dict[str, Any]) -> dict[int, int]:
        """Which sign lies where: the last three of each."""
        return {cell: side for player in (0, 1) for side, cell in [move for move in one["moves"] if move[0] == player][-MINE:]}

    @staticmethod
    def falls(one: dict[str, Any]) -> int | None:
        """The place that becomes free with the next move."""
        side = len(one["moves"]) % 2
        mine = [cell for player, cell in one["moves"] if player == side][-MINE:]
        return mine[0] if len(mine) == MINE else None

    def move(self, place: int, which: str, who: int, cell: int, now: float) -> tuple[dict[str, Any] | None, str]:
        """The board after the move and whether somebody has "won", or why it does not count."""
        one = self.kept.get(str(place))
        if one is None or one["id"] != which:
            return None, "That board has been put away. Say \"Sakura, noughts and crosses\" for a new one."
        side = len(one["moves"]) % 2
        if side < len(one["who"]) and one["who"][side] != who:
            return None, "It is not your turn. Patience is half of this game. 🌸" if who in one["who"] else "This is between those two. The next board is free for all."
        if side == len(one["who"]) and who in one["who"]:
            return None, "Now somebody else, or you would have to lose against yourself."
        if cell in self.board(one):
            return None, "There lies something already."
        moves = [*one["moves"], [side, cell]]  # the old ones go in pairs, because their number says whose turn it is
        after = {**one, "who": one["who"] if who in one["who"] else [*one["who"], who], "moves": moves[2:] if len(moves) > 2 * MINE + 2 else moves, "at": now}
        board = self.board(after)
        if any(all(board.get(each) == side for each in line) for line in LINES):
            self.write({each: kept for each, kept in self.kept.items() if each != str(place)})
            return after, "won"
        self.write({**self.kept, str(place): after})
        return after, ""

    def tidy(self, now: float) -> None:
        self._only({place: one for place, one in self.kept.items() if now - one["at"] < LASTS})

    def leave(self, who: int) -> None:
        """Boards with this person are put away, in every server."""
        self._only({place: one for place, one in self.kept.items() if who not in one["who"]})

    def _only(self, new: dict[str, Any]) -> None:
        if new != self.kept:
            self.write(new)
