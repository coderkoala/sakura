"""Turns speech into text and text into speech. Runs in an environment and a sandbox of its own, without a network: see `ears.py`.

Both ways, a message is one letter, four bytes of length, and that many bytes. In: "A" sound (16 kHz, one channel, 16 bit), "J" an order.
Out: "J" what happened, "S" sound to play. Nothing is written anywhere: what was heard is gone as soon as it is text.
"""

import json
import math
import queue
import struct
import sys
import threading
from collections import deque
from pathlib import Path

RATE = 16_000
WINDOW = 512  # what the speech detector looks at in one go
LEAD = 0.35  # seconds from before the first sound, so that the first word is whole
TAIL = 0.3  # seconds that are kept of the quieter speech after a sentence
LONGEST = 30.0
KOKORO = {"bella": 1, "nicole": 2, "sarah": 3, "sky": 4, "emma": 7, "isabella": 8}  # the female voices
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
    if sys.argv[3] == "both":
        ears = home / "ears"
        recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(ears / "encoder.int8.onnx"), decoder=str(ears / "decoder.int8.onnx"), joiner=str(ears / "joiner.int8.onnx"),
            tokens=str(ears / "tokens.txt"), num_threads=threads, model_type="nemo_transducer",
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
                engine = voice(order["language"])
                for piece in order["pieces"]:
                    if order["number"] != current[0]:
                        break
                    made = engine.generate(piece, sid=KOKORO.get(order["voice"], 1) if order["language"] == "en" else NEPALI, speed=float(order["speed"]))
                    if order["number"] == current[0] and len(made.samples):
                        sound = (numpy.clip(numpy.asarray(made.samples), -1, 1) * 32767).astype("<i2").tobytes()
                        send(b"S", struct.pack("<II", order["number"], made.sample_rate) + sound)
            except Exception as exc:  # the text is on the screen in any case
                tell(event="trouble", about=str(exc)[:200])
            tell(event="said", number=order["number"])

    threading.Thread(target=speaker, daemon=True).start()

    kept = numpy.zeros(0, dtype=numpy.float32)  # from the start of what is being said, or the last moments
    rest, clock = kept, 0.0
    near, began, step = Near(), 0.0, WINDOW / RATE

    def write_down(sound: object, ended: float) -> None:
        stream = recognizer.create_stream()
        stream.accept_waveform(RATE, numpy.concatenate([sound, numpy.zeros(RATE // 4, dtype=numpy.float32)]))
        recognizer.decode_stream(stream)
        tell(event="heard", text=stream.result.text.strip(), began=round(began, 2), ended=round(ended, 2), level=round(near.top, 1))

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
            elif order["do"] == "warm":
                orders.put({"number": current[0], "language": "en", "pieces": [], "voice": "", "speed": 1})
            continue
        if detector is None:
            continue
        sound = numpy.concatenate([rest, numpy.frombuffer(body, dtype="<i2").astype(numpy.float32) / 32768])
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
