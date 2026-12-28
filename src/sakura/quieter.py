"""Music and films get quieter while Sakura is spoken to and while she answers, and come back afterwards.

The sound server remembers how loud each program was, also after it was closed, and mostly for all programs of a kind: what is lowered for one music player
is low for the next one that starts. So what was lowered is written down until it is back as it was."""

import json
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

OWN = frozenset({"pw-play", "pw-cat", "pw-record", "paplay", "parec", "aplay", "arecord", "speech-dispatcher"})  # what Sakura speaks, rings and listens with
SHARE = 0.5  # of the slider: about 18 decibels less
AFTER, THINKS, AGAIN, MORE = 2.0, 8.0, 5.0, 1.0  # seconds: once she has ended, while she thinks, until a program that was away is looked for again, and until one that has just begun is lowered too


class Others:
    def __init__(self, ask: Callable[..., str], keep: Path):
        self._ask, self._keep = ask, keep
        self._lock = threading.Lock()
        self._until, self._awake, self._ended, self._low = 0.0, threading.Event(), False, False
        self._looked = 0.0
        self._left: list[dict[str, Any]] = []  # what is lowered, or was when its program went away
        with suppress(OSError, ValueError):
            read = json.loads(keep.read_text())
            self._left = [each for each in read if isinstance(each, dict) and each.keys() >= {"index", "app", "was", "low"}]
        threading.Thread(target=self._watch, daemon=True).start()

    def something_plays(self) -> bool:
        return any(not each["silent"] and not each["own"] for each in self._playing())

    def lower(self, seconds: float = THINKS) -> None:
        """From now on, for this long unless it is said again."""
        self._until = max(self._until, time.monotonic() + seconds)
        self._awake.set()

    def soon(self) -> None:
        """She has ended."""
        self._until = time.monotonic() + AFTER

    def close(self) -> None:
        self._ended = True
        self._awake.set()
        with self._lock:
            self._give_back()

    def _watch(self) -> None:
        while not self._ended:
            wait = self._until - time.monotonic()
            with self._lock:
                if self._ended:
                    return
                if wait > 0 and (not self._low or time.monotonic() > self._looked + MORE):
                    self._take()
                elif wait <= 0 and (self._low or self._left):
                    self._give_back()
            self._awake.wait(min(0.3, wait) if wait > 0 else AGAIN if self._left else None)
            self._awake.clear()

    def _list(self, what: str) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self._ask("-f", "json", "list", what) or "[]")
        except ValueError:
            return []
        return [each for each in rows if isinstance(each, dict)] if isinstance(rows, list) else []

    def _playing(self) -> list[dict[str, Any]]:
        out = []
        for row in self._list("sink-inputs"):
            about = row.get("properties") or {}
            app = str(about.get("application.name") or "")  # without one it is a part of the sound server
            volume = [int(each["value"]) for each in (row.get("volume") or {}).values() if str(each.get("value", "")).isdigit()]
            if app and volume:
                out.append({"index": row.get("index"), "app": app, "role": str(about.get("media.role") or "").lower(), "own": app.startswith(tuple(OWN)), "volume": volume, "silent": bool(row.get("corked") or row.get("mute"))})
        return out

    def _in_a_call(self) -> bool:
        """Another program listens too: then what sounds may be a person, and the owner's words are for them."""
        for row in self._list("source-outputs"):
            about = row.get("properties") or {}
            app = str(about.get("application.name") or "")
            if app and not app.startswith(tuple(OWN)) and not row.get("corked") and about.get("stream.monitor") != "true" and "peak" not in str(about.get("media.name")).lower():  # not the meter in a volume control
                return True
        return False

    def _set(self, index: Any, volume: list[int]) -> None:
        self._ask("set-sink-input-volume", str(index), *map(str, volume))

    def _take(self) -> None:
        self._low, self._looked = True, time.monotonic()
        every = self._playing()
        playing = [each for each in every if not each["silent"] and not each["own"] and not any(self._is_low(each, one) or each["index"] == one["index"] for one in self._left)]  # not twice
        if not playing or self._in_a_call():
            return
        for each in playing:
            low = [int(one * SHARE) for one in each["volume"]]
            self._left.append({"index": each["index"], "app": each["app"], "role": each["role"], "beside": [one["index"] for one in every if one["index"] != each["index"]], "was": each["volume"], "low": low})
            self._note()  # first, so that it comes back even when Sakura is killed right now
            self._set(each["index"], low)

    @staticmethod
    def _is_low(each: dict[str, Any], one: dict[str, Any]) -> bool:
        """Whether this stream is as quiet as that program was made: the same one, or a later one of its kind."""
        kind = each["app"] == one["app"] or bool(each["role"]) and each["role"] == one.get("role") and each["index"] not in one.get("beside", ())
        return kind and each["volume"][:1] == one["low"][:1]

    def _give_back(self) -> None:
        self._low = False
        if not self._left:
            return
        playing, still = self._playing(), []
        for one in self._left:
            low = [each for each in playing if self._is_low(each, one)]
            for each in low:
                self._set(each["index"], one["was"] if len(one["was"]) == len(each["volume"]) else one["was"][:1])
            if not low and not any(each["app"] == one["app"] for each in playing):
                still.append(one)  # the program is away. It would start low
        self._left = still
        self._note()

    def _note(self) -> None:
        with suppress(OSError):
            if self._left:
                self._keep.write_text(json.dumps(self._left))
            else:
                self._keep.unlink(missing_ok=True)
