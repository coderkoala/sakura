"""The microphone as it is and what the loudspeaker plays, side by side: from these two the music is taken out in `voice_worker.py`."""

import shutil
import subprocess
import threading
import time
from contextlib import suppress

BYTES = 32_000  # in a second: 16 kHz, 16 bit
AHEAD = BYTES * 6 // 100  # what is played is given this much earlier than it can be heard, also when the two arrive unevenly
MOST = BYTES  # more than this waits only when one of the two has stopped
SETTLES = 0.4  # seconds until both flow


class Tracks:
    def __init__(self, programs: tuple[list[str], list[str]] | None = None):
        if programs is None:
            record = [shutil.which("pw-record") or "pw-record", "--raw", "--rate", "16000", "--channels", "1", "--format", "s16", "--latency", "20ms"]
            programs = [*record, "-"], [*record, "-P", "{ stream.capture.sink = true }", "-"]
        self._lock, self._closed = threading.Lock(), False
        self._sound = [bytearray(), bytearray()]
        self._together: float | None = None  # when both flowed; before that nothing is given
        self._running: list[subprocess.Popen[bytes]] = []
        with suppress(OSError):
            for number, argv in enumerate(programs):
                process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
                self._running.append(process)
                threading.Thread(target=self._read, args=(number, process), daemon=True).start()

    def _read(self, number: int, process: subprocess.Popen[bytes]) -> None:
        assert process.stdout
        with suppress(OSError, ValueError):
            while sound := process.stdout.read(BYTES // 50):
                with self._lock:
                    self._sound[number] += sound
                    if len(self._sound[number]) > 2 * MOST:
                        del self._sound[number][: -MOST // 2 * 2]

    def take(self, count: int) -> tuple[bytes, bytes] | None:
        """As much of both, or nothing: they must not slip against each other."""
        with self._lock:
            mic, played = self._sound
            now = time.monotonic()
            if self._together is None:
                if mic and played:
                    self._together = now
                return None
            if now - self._together < SETTLES:
                return None
            if self._together > 0:  # what came last belongs together
                self._together = 0.0
                self._line_up()
            if max(len(mic), len(played)) > MOST + count:  # one of them stopped for a while
                if not mic or not played:
                    mic.clear()
                    played.clear()
                    self._together = None
                    return None
                self._line_up()
            if min(len(mic), len(played)) < count:
                return None
            out = bytes(mic[:count]), bytes(played[:count])
            del mic[:count], played[:count]
            return out

    def _line_up(self) -> None:
        mic, played = self._sound
        both = min(len(mic) - AHEAD, len(played)) // 2 * 2
        if both <= 0:
            mic[:0] = bytes(AHEAD)
            both = min(len(mic) - AHEAD, len(played)) // 2 * 2
        del mic[: len(mic) - both - AHEAD]
        del played[: len(played) - both]

    def close(self) -> None:
        for process in self._running:
            process.terminate()
        for process in self._running:
            try:
                process.wait(3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
