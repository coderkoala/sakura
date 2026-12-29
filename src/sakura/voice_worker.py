"""Turns speech into text and text into speech. Runs in an environment and a sandbox of its own, without a network: see `ears.py`.

Both ways, a message is one letter, four bytes of length, and that many bytes. In: "A" sound (16 kHz, one channel, 16 bit), "J" an order,
"T" three sounds of the same length: the microphone as the sound server cleans it, as it is, and what the loudspeaker plays. Before them a number: 1 when Sakura is silent, 0 when
she speaks in a conversation, 2 when she speaks and only her name counts.
Out: "J" what happened, "S" sound to play. Nothing is written anywhere: what was heard is gone as soon as it is text.
"""

from __future__ import annotations

import json
import math
import queue
import struct
import sys
import threading
from collections import deque
from pathlib import Path
from typing import Any

RATE = 16_000
WINDOW = 512  # what the speech detector looks at in one go
LEAD = 0.35  # seconds from before the first sound, so that the first word is whole
PATIENCE = 8000  # samples: so long a bad filter is still used, to end a word
TAIL = 0.3  # seconds that are kept of the quieter speech after a sentence
LONGEST = 30.0
KOKORO = {"bella": 1, "nicole": 2, "sarah": 3, "sky": 4, "emma": 7, "isabella": 8}  # the female voices
SPOKEN = 24_000  # samples a second of the English voice
NEPALI = 16  # of 18, all female


class Near:
    """Where a sentence begins and ends when a television talks as well. The voice that is near is clearly louder: it begins with a jump, and it is over when for a
    while there is only quieter speech. In a room without other voices only silence ends a sentence, so that nobody has to keep their voice up.
    One call for each window, with whether it is speech and how loud it is in decibels."""

    RISE, DROP, STRICT = 9.0, 13.0, 10.0  # how much louder a voice begins, and how much quieter the speech is that does not belong to it; the last while another voice is known
    ONLY_LOW, SOON = 1.0, 0.8  # seconds of quieter speech: longer than the last soft word of a sentence; the second while another voice is known
    BEFORE, KNOWN = 1.2, 0.4  # seconds of the other voice before a jump is somebody else and not the next word; the second when it was noticed lately
    LATELY = 30.0

    def __init__(self) -> None:
        self.pause = 0.8
        self.speaking = False
        self._others = 0.0  # seconds for which another voice is still expected
        self._latest: deque[float] = deque(maxlen=3)
        self._clear()

    def _clear(self) -> None:
        self.top, self.since, self.quiet, self._low, self._soft = -120.0, 0.0, 0.0, 0.0, 0.0
        self._tops: deque[float] = deque([-120.0] * 6, maxlen=6)  # the loudest so far, as it was a moment ago

    @property
    def after(self) -> float:
        """Seconds at the end that do not belong to the sentence."""
        return max(0.0, self._low - TAIL) if self._over else 0.0

    @property
    def _over(self) -> bool:
        return self._soft >= (self.SOON if self._others else self.ONLY_LOW)

    def next(self, heard: bool, level: float, step: float) -> str:
        """`begins`, `ends`, `jumps` for an end and a beginning in one, or nothing."""
        self._latest.append(level)
        self._others = max(0.0, self._others - step)
        smooth = sum(self._latest) / len(self._latest)
        if not self.speaking:
            if not heard:
                return ""
            self._clear()
            self.speaking, self.top = True, smooth
            return "begins"
        self.since += step
        if heard and self.since >= (self.KNOWN if self._others else self.BEFORE) and self._tops[0] > -120 and smooth > self._tops[0] + self.RISE:
            self._clear()
            self.top, self._others = smooth, self.LATELY
            return "jumps"
        self.top = max(self.top, smooth) if heard else self.top
        self._tops.append(self.top)
        self.quiet = 0.0 if heard else self.quiet + step
        if heard and smooth > self.top - (self.STRICT if self._others else self.DROP):
            self._low = self._soft = 0.0
        else:
            self._low += step
            self._soft += step if heard else 0.0
        if self._over:
            self._others = self.LATELY
        elif self.quiet < self.pause and self.since < LONGEST:
            return ""
        self.speaking = False
        return "ends"


class Way:
    """The way from the loudspeaker to the microphone, as far as it is known: a Kalman filter in blocks and by frequency."""

    KEEP = 0.9995

    def __init__(self, numpy: Any, block: int, parts: int):
        self.np, self.block = numpy, block
        self.way = numpy.zeros((parts, block + 1), dtype=complex)
        self.doubt = numpy.ones((parts, block + 1))
        self.noise = numpy.full(block + 1, 1e-3)
        self.left, self.age = 0.0, 0

    def moved(self, samples: int) -> Way:
        """The same way, begun that much later or earlier."""
        np, size = self.np, self.block
        whole = np.fft.irfft(self.way, axis=1)[:, :size].ravel()
        there = np.zeros_like(whole)
        if samples >= 0:
            there[samples:] = whole[: len(whole) - samples]
        else:
            there[:samples] = whole[-samples:]
        new = Way(np, size, len(self.way))
        new.way = np.fft.rfft(np.concatenate([there.reshape(-1, size), np.zeros((len(self.way), size))], axis=1), axis=1)
        new.doubt = np.maximum(self.doubt, 0.01)
        return new

    def rest(self, mic: Any, far: Any) -> tuple[Any, Any]:
        """What the microphone heard besides, and what was taken out."""
        np, size = self.np, self.block
        echo = np.fft.irfft((self.way * far).sum(0))[size:]
        rest = mic - echo
        error = np.fft.rfft(np.concatenate([np.zeros(size), rest]))
        self.noise = 0.8 * self.noise + 0.2 * np.abs(error) ** 2
        gain = self.doubt * np.conj(far) / ((self.doubt * np.abs(far) ** 2).sum(0) * 0.5 + self.noise + 1e-9)
        self.way = self.KEEP * (self.way + gain * error)
        self.doubt = self.KEEP**2 * (self.doubt - 0.5 * (gain * far).real * self.doubt) + (1 - self.KEEP**2) * (np.abs(self.way) ** 2 + 1e-6)
        way = np.fft.irfft(self.way, axis=1)
        way[:, size:] = 0
        self.way = np.fft.rfft(way, axis=1)
        self.left = 0.95 * self.left + 0.05 * float(rest @ rest) / size
        self.age += 1
        return rest, echo


class Without:
    """Takes what the loudspeaker plays out of the microphone, and leaves a voice as it is.

    The way of the sound server is better while Sakura herself speaks, but cuts into a voice over music so much that hardly a request was understood."""

    BLOCK, PARTS = 256, 32  # half a second of the way through the room
    LEFT, HOLD = 0.1, 20  # quieter than this share of what was taken out, nobody speaks; blocks that the gate stays open
    BEFORE, FAR, LOOK, SHORT = 320, 4800, 24_000, 9600  # samples: so much before it is heard, at most, and what is compared for that, once and later
    LASTS = 24_000  # samples after the last sound that others count as playing
    LITTLE, SOON, LATE = 0.3, 30, 200  # more than this share is left: the way may be another one now. Blocks until a new one is trusted, and until it is given up

    def __init__(self, numpy: Any):
        self.np = numpy
        self.far = numpy.zeros((self.PARTS, self.BLOCK + 1), dtype=complex)
        self.way, self.other = Way(numpy, self.BLOCK, self.PARTS), None
        self.last = numpy.zeros(2 * self.BLOCK)
        self.gate, self.open, self.taken, self.kept, self.heard, self.silent = 1.0, 0, 0.0, 0.0, 0.0, self.LASTS
        self.beside = False  # whether something else played when Sakura began to speak
        self.proven = False  # it has taken out the most of it, since something began to play
        self.mic = self.played = numpy.zeros(0)
        self.out = numpy.zeros(self.BLOCK)
        self.lately = [numpy.zeros(0), numpy.zeros(0)]  # both, as they were used
        self.made = numpy.zeros(0)  # the last sound, also when it is not good enough to begin with
        self.after = numpy.zeros(0)  # and what was left
        self.since, self.at, self.fails, self.bad = 0, None, False, False  # samples since the last look; how far the two were apart then; and whether music is still in what is left

    def _apart(self, mic: Any, played: Any, sure: float = 0.2) -> int | None:
        """How many samples later the microphone hears what is played; below zero when that came too late. None when it is not clear, or not there."""
        np, size = self.np, 1 << 16
        both = np.fft.irfft(np.fft.rfft(mic, size) * np.conj(np.fft.rfft(played, size)))
        at = int(np.abs(both).argmax())
        if abs(both[at]) < sure * math.sqrt(float(mic @ mic) * float(played @ played)) + 1e-9:
            return None
        return at - size if at > size // 2 else at

    def _look(self) -> None:
        """Sound servers let the two slip by some milliseconds when a program starts or stops. The room is still the same, so what is known of it is moved."""
        mic, played, after = (each[-self.SHORT :] for each in (*self.lately, self.after))
        bad = float(after @ after) > 0.05 * float(mic @ mic) and self._apart(after, played, 0.4) is not None
        self.fails, self.bad = bad and self.bad, bad  # what is left is loud, and is music and no voice. Twice, for the beginning of a word is easily taken for it
        now = self._apart(mic, played)
        if now is None or not 0 <= now <= self.FAR:
            return
        if self.fails and self.at is not None and now != self.at:
            self.other = self.way.moved(now - self.at)
            self.other.left = self.way.left
        if self.fails and self.at is not None or not self.fails:
            self.at = now

    def _line_up(self) -> None:
        """Two recordings never begin at the same moment. What is played has to come a little before it is heard, and not half a second."""
        (mic, played), self.at = self.lately, None
        apart = self._apart(mic, played)
        self.lately = [mic[:0], played[:0]]
        if apart is None or 0 <= apart <= self.FAR:
            return
        np, move = self.np, self.BEFORE - apart
        if move > 0:  # the microphone waits
            self.mic = np.concatenate([mic[-move:], self.mic])
        else:
            cut = min(len(self.mic), -move)
            self.mic = self.mic[cut:]
            self.played = np.concatenate([played[len(played) + move + cut :], self.played])
        self.way, self.other = Way(np, self.BLOCK, self.PARTS), None

    def _block(self, mic: Any, played: Any) -> Any:
        np, size = self.np, self.BLOCK
        self.last = np.concatenate([self.last[size:], played])
        self.far = np.roll(self.far, 1, 0)
        self.far[0] = np.fft.rfft(self.last)
        rest, echo = self.way.rest(mic, self.far)
        self.heard = 0.95 * self.heard + 0.05 * float(mic @ mic) / size
        # When the old way takes hardly anything out any more, a new one begins beside it.
        if self.other is not None:
            newer = self.other.rest(mic, self.far)
            if self.other.age > self.SOON and self.other.left < 0.6 * self.way.left:
                self.way, self.other, (rest, echo) = self.other, None, newer
            elif self.other.age > self.LATE:
                self.other = None
        elif self.silent == 0 and self.way.age > self.SOON and self.way.left > self.LITTLE * self.heard:
            self.other = Way(np, size, self.PARTS)
            self.other.left = self.way.left
        if self.silent == 0 and self.way.age > self.SOON and self.way.left < self.LITTLE * self.heard:
            self.proven = True
        self.taken = 0.6 * self.taken + 0.4 * float(echo @ echo) / size
        self.kept = 0.6 * self.kept + 0.4 * float(rest @ rest) / size
        self.open = self.HOLD if self.kept > self.LEFT * self.taken else self.open - 1
        want = 1.0 if self.open > 0 or self.taken < 1e-7 else 0.03
        before, self.gate = self.gate, want if want > self.gate else max(want, self.gate * 0.7)
        return rest * np.linspace(before, self.gate, size)

    def good_enough(self, silent: int) -> bool:
        """Whether to listen this way. While Sakura speaks, scraps of her voice are left when the two slip. In a conversation she answered them."""
        if silent == 1:
            self.beside = self.proven and self.silent < self.LASTS
            return True
        return self.beside and silent == 2

    def next(self, mic: Any, played: Any) -> Any | None:
        """As much sound without the music, or None when nothing plays or it is not known yet how to take it out."""
        np = self.np
        self.mic, self.played = np.concatenate([self.mic, mic]), np.concatenate([self.played, played])
        sounds = float(np.abs(played).max()) > 1e-3
        if sounds and self.silent > RATE // 5:  # another song, and maybe another way
            self.proven = False
        self.silent = 0 if sounds else min(self.silent + len(played), self.LASTS)
        blocks = min(len(self.mic), len(self.played)) // self.BLOCK
        made = [self._block(self.mic[at * self.BLOCK : (at + 1) * self.BLOCK], self.played[at * self.BLOCK : (at + 1) * self.BLOCK]) for at in range(blocks)]
        used = blocks * self.BLOCK
        self.lately = [np.concatenate([old, new[:used]])[-self.LOOK :] for old, new in zip(self.lately, (self.mic, self.played), strict=True)]
        self.mic, self.played = self.mic[used:], self.played[used:]
        if self.silent == 0 and (not self.proven or self.other is not None) and len(self.lately[0]) == self.LOOK:
            self._line_up()
        self.after = np.concatenate([self.after, *made])[-self.SHORT :]
        self.since += used
        if self.silent == 0 and self.proven and self.since >= self.SHORT // 3 and len(self.after) == self.SHORT:
            self.since = 0
            self._look()
        self.out = np.concatenate([self.out, *made])
        out, self.out = self.out[: len(mic)], self.out[len(mic) :]
        out = np.concatenate([np.zeros(len(mic) - len(out)), out])
        self.made = out
        return out if self.proven and not self.fails and self.silent < self.LASTS else None


def main() -> None:
    import numpy
    import sherpa_onnx  # only in the environment that scripts/install-voice.sh makes

    home, threads = Path(sys.argv[1]), int(sys.argv[2])
    out, lock = sys.stdout.buffer, threading.Lock()

    def send(kind: bytes, body: bytes) -> None:
        with lock:
            out.write(kind + struct.pack("<I", len(body)) + body)
            out.flush()

    def tell(**facts: object) -> None:
        send(b"J", json.dumps(facts).encode())

    recognizer = detector = None
    favours: dict[str, Any] = {}
    names = [""]  # joined with "/", as the recogniser wants them
    if sys.argv[3] == "both":
        ears = home / "ears"
        # Names from the contacts are favoured: "call Asha" was "call a shower". Measured with ten names, 11 voices and 72 other sentences: 60 of 80 names instead of 38,
        # under noise 48 instead of 25, and none that nobody said. From a score of 3 on she began to hear names in noise, and at 7 in other words.
        if (ears / "bpe.vocab").is_file():
            favours = {"decoding_method": "modified_beam_search", "hotwords_score": 2.0, "modeling_unit": "bpe", "bpe_vocab": str(ears / "bpe.vocab")}
        recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(ears / "encoder.int8.onnx"), decoder=str(ears / "decoder.int8.onnx"), joiner=str(ears / "joiner.int8.onnx"),
            tokens=str(ears / "tokens.txt"), num_threads=threads, model_type="nemo_transducer", **favours,
        )
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(home / "silero_vad.onnx")
        config.silero_vad.threshold = 0.5
        config.silero_vad.min_silence_duration = 0.1  # how long a pause may be is decided below
        config.silero_vad.min_speech_duration = 0.1
        config.sample_rate = RATE
        detector = sherpa_onnx.VadModel.create(config)

    voices: dict[str, object] = {}

    def voice(language: str) -> object:
        """Loaded when it is first needed: who only wants to be heard does not pay for it."""
        if language not in voices:
            if language == "ne":
                folder = home / "voice-ne"
                model = sherpa_onnx.OfflineTtsModelConfig(num_threads=threads, vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(folder / "ne_NP-google-medium.onnx"), tokens=str(folder / "tokens.txt"), data_dir=str(folder / "espeak-ng-data")))
            else:
                folder = home / "voice-en"
                model = sherpa_onnx.OfflineTtsModelConfig(num_threads=threads, kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=str(folder / "model.onnx"), voices=str(folder / "voices.bin"), tokens=str(folder / "tokens.txt"), data_dir=str(folder / "espeak-ng-data")))
            voices[language] = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model))
        return voices[language]

    orders: queue.Queue = queue.Queue()
    current = [0]  # the number of what is being said; anything older is dropped

    def speaker() -> None:
        while True:
            order = orders.get()
            if order["number"] != current[0]:
                continue
            try:
                for language, piece in zip(order["languages"], order["pieces"]):
                    engine = voice(language)
                    if order["number"] != current[0]:
                        break
                    if not piece:  # only to load the voice
                        continue
                    made = engine.generate(piece, sid=KOKORO.get(order["voice"], 1) if language == "en" else NEPALI, speed=float(order["speed"]))
                    if order["number"] == current[0] and len(made.samples):
                        samples_, rate = numpy.asarray(made.samples), made.sample_rate
                        if rate != SPOKEN and "en" in order["languages"]:  # one player plays both voices
                            samples_ = numpy.interp(numpy.arange(int(len(samples_) * SPOKEN / rate)) * rate / SPOKEN, numpy.arange(len(samples_)), samples_)
                            rate = SPOKEN
                        sound = (numpy.clip(samples_, -1, 1) * 32767).astype("<i2").tobytes()
                        send(b"S", struct.pack("<II", order["number"], rate) + sound)
            except Exception as exc:  # the text is on the screen in any case
                tell(event="trouble", about=str(exc)[:200])
            tell(event="said", number=order["number"])

    threading.Thread(target=speaker, daemon=True).start()

    kept = numpy.zeros(0, dtype=numpy.float32)  # from the start of what is being said, or the last moments
    rest, clock = kept, 0.0
    near, began, step = Near(), 0.0, WINDOW / RATE

    def write_down(sound: object, ended: float) -> None:
        stream = recognizer.create_stream(hotwords=names[0]) if names[0] and favours else recognizer.create_stream()
        stream.accept_waveform(RATE, numpy.concatenate([sound, numpy.zeros(RATE // 4, dtype=numpy.float32)]))
        recognizer.decode_stream(stream)
        tell(event="heard", text=stream.result.text.strip(), began=round(began, 2), ended=round(ended, 2), level=round(near.top, 1))

    without = Without(numpy)

    def samples(sound: bytes) -> Any:
        return numpy.frombuffer(sound, dtype="<i2").astype(numpy.float32) / 32768

    filtered, worse = False, 0
    tell(event="ready")
    source = sys.stdin.buffer
    while True:
        head = source.read(5)
        if len(head) < 5:
            return
        body = source.read(struct.unpack("<I", head[1:])[0])
        if head[:1] == b"J":
            order = json.loads(body)
            if order["do"] == "say":
                current[0] = order["number"]
                orders.put(order)
            elif order["do"] == "hush":
                current[0] = -1
            elif order["do"] == "pause":
                near.pause = float(order["seconds"])
            elif order["do"] == "names":
                names[0] = "/".join(order["names"])
            elif order["do"] == "warm":
                orders.put({"number": current[0], "languages": ["en"], "pieces": [""], "voice": "", "speed": 1})
            continue
        if detector is None:
            continue
        if head[:1] == b"T":
            silent, long = struct.unpack("<I", body[:4])[0], (len(body) - 4) // 3
            clean = without.next(samples(body[4 + long : 4 + 2 * long]), samples(body[4 + 2 * long :]))
            better = without.good_enough(silent) and clean is not None
            worse = worse + len(clean if clean is not None else without.made) if filtered and not better else 0
            if better != filtered and (not near.speaking or worse > PATIENCE):  # not in the middle of a word: the two ways are not equally late. But a song that comes through is no word, and does not end
                filtered = better
            new = without.made.astype(numpy.float32) if filtered else samples(body[4 : 4 + long])
        else:
            new = samples(body)
        sound = numpy.concatenate([rest, new])
        for at in range(0, len(sound) - WINDOW + 1, WINDOW):
            window = sound[at : at + WINDOW]
            clock += step
            heard = detector.is_speech(window)
            kept = numpy.concatenate([kept, window])
            did = near.next(heard, 10 * math.log10(float(numpy.mean(window * window)) + 1e-12), step)
            if did == "jumps":
                write_down(kept[: -int(LEAD * RATE)], clock)
            if did in ("begins", "jumps"):
                began = clock
                kept = kept[-int((LEAD + step) * RATE) :]
                tell(event="speech", began=round(began, 2))
            elif did == "ends":
                write_down(kept[: max(1, len(kept) - int(near.after * RATE))], clock)
                kept = kept[:0]
            elif not near.speaking:
                kept = kept[-int(LEAD * RATE) :]
        rest = sound[len(sound) - len(sound) % WINDOW :]


if __name__ == "__main__":
    main()
