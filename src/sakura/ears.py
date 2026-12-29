"""Hearing and speaking, on this computer only.

The microphone is open only while `sakura talk`, `sakura talk --once` or `sakura listen` runs. Sound is never written to a disk and never leaves
the computer: it goes through a pipe into a program without a network (`voice_worker.py`, in a sandbox), and text comes back.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from array import array
from contextlib import suppress
from pathlib import Path
from typing import Any, Callable

from .nepali import data_dir, is_nepali
from .quieter import THINKS, Others
from .tracks import Tracks

NEEDED = ("silero_vad.onnx", "ears/encoder.int8.onnx", "ears/decoder.int8.onnx", "ears/joiner.int8.onnx", "ears/tokens.txt", "voice-en/model.onnx", "voice-en/voices.bin", "env/bin/python")
SPEED = {"slow": 0.85, "normal": 1.0, "fast": 1.25}
INSTALL = "bash scripts/install-voice.sh in Sakura's folder"
RATE = 16_000
SAID_AS = {"sakura": "Sahkuhra"}  # Saa-ku-ra. As it is written, the English voices say "sack-you-ra"
CHUNK = 3200  # a tenth of a second
PIECE = 2400  # a twentieth of a second of her voice
FIRST_PAUSE, LONGEST_PAUSE = 60.0, 900.0  # seconds
LOW = 0.2


class EarsError(ValueError):
    """Something that the owner can put right."""


def home() -> Path:
    return data_dir() / "voice"


def missing() -> str:
    """What is missing for talking, in words, or nothing."""
    if not all((home() / name).exists() for name in NEEDED):
        return f"the program for speech is not installed. Once, 900 MB: {INSTALL}"
    if not shutil.which("bwrap"):
        return "bubblewrap is missing: sudo apt install bubblewrap"
    if not listener():
        return "no program for the microphone: install pipewire-bin, pulseaudio-utils or alsa-utils"
    return ""


ECHO = ("sakura_ears", "sakura_mouth")  # the microphone without what the loudspeaker plays, and the way to the loudspeaker that it needs for that


def _pactl(*argv: str) -> str:
    try:
        done = subprocess.run(["pactl", *argv], capture_output=True, text=True, timeout=5, check=False, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout if done.returncode == 0 else ""


# All that the loudspeaker plays is taken out. The other helpers of this module bend a voice so much that "Hey Sakura" over music was not understood.
WHOLE = """{ library.name = aec/libspa-aec-webrtc monitor.mode = true audio.rate = 48000 audio.channels = 1 audio.position = [ MONO ]
aec.args = { webrtc.gain_control = false webrtc.noise_suppression = false webrtc.transient_suppression = false webrtc.voice_detection = false }
capture.props = { node.name = sakura_microphone } source.props = { node.name = %s } sink.props = { node.name = sakura_reference } }""" % ECHO[0]


def _whole_echo() -> subprocess.Popen[bytes] | None:
    """The microphone without music, films and Sakura. It is there as long as this program runs, and `setpriv` ends it when Sakura is killed: nothing may keep the microphone open."""
    if not shutil.which("pw-cli") or not shutil.which("setpriv"):
        return None
    try:
        made = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", "pw-cli", "-m", "load-module", "libpipewire-module-echo-cancel", " ".join(WHOLE.split())], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    for _ in range(30):
        if made.poll() is not None:
            break
        if ECHO[0] in _pactl("list", "short", "sources"):
            return made
        time.sleep(0.05)
    close_echo(made)
    return None


def close_echo(echo: str | subprocess.Popen[bytes]) -> None:
    if isinstance(echo, str):
        _pactl("unload-module", echo)
        return
    echo.terminate()
    with suppress(subprocess.TimeoutExpired):
        echo.wait(3)


def open_echo(*more: str) -> str | subprocess.Popen[bytes]:
    """Take what the loudspeaker plays out of the microphone. Where that does not work, Sakura's own voice at least: then it is the number of the sound server's module, or nothing when it has none.

    It is there only while Sakura listens, and nothing else uses it: the defaults of the desktop stay as they are."""
    if not (shutil.which("pactl") and shutil.which("pw-record") and shutil.which("pw-play")):
        return ""
    for row in _pactl("list", "short", "modules").splitlines():  # left behind by one that was killed
        if f"source_name={ECHO[0]}" in row:
            _pactl("unload-module", row.split()[0])
    if not more and (whole := _whole_echo()):
        return whole
    number = _pactl("load-module", "module-echo-cancel", "aec_method=webrtc", f"source_name={ECHO[0]}", f"sink_name={ECHO[1]}", "rate=48000", "channels=1", *more).strip()
    if not number.isdigit():
        return ""
    for _ in range(20):
        if ECHO[0] in _pactl("list", "short", "sources") and ECHO[1] in _pactl("list", "short", "sinks"):
            return number
        time.sleep(0.05)
    _pactl("unload-module", number)
    return ""


def can_speak() -> bool:
    return all((home() / name).exists() for name in NEEDED if not name.startswith(("ears", "silero"))) and shutil.which("bwrap") is not None and player(RATE) is not None


def read_out(config: Any, text: str) -> None:
    """Say one text and end: with Sakura's own voice when it is installed, else with the one of the desktop."""
    from .nepali import speak
    from .talk import pieces, spoken

    if not can_speak():
        speak(text)
        return
    with Ears(microphone=False, voice=config.voice_voice, speed=config.voice_speed) as ears:
        ears.say(pieces(spoken(text)))


def chime(rate: int = 24_000) -> bytes:
    """Two short soft tones: Sakura listens."""
    out = bytearray()
    for tone in (660.0, 880.0):
        for at in range(rate // 11):
            loud = math.sin(math.pi * at / (rate // 11)) * 0.18
            out += struct.pack("<h", int(32767 * loud * math.sin(2 * math.pi * tone * at / rate)))
    return bytes(out)


def listener() -> list[str] | None:
    """The program that gives the microphone's sound as it comes."""
    for name, rest in (
        ("pw-record", ["--raw", "--rate", str(RATE), "--channels", "1", "--format", "s16", "--latency", "50ms", "-"]),
        ("parecord", ["--raw", f"--rate={RATE}", "--channels=1", "--format=s16le", "--latency-msec=50"]),
        ("arecord", ["-q", "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "1"]),
    ):
        if found := shutil.which(name):
            return [found, *rest]
    return None


def player(rate: int) -> list[str] | None:
    for name, rest in (
        ("pw-play", ["--raw", "--rate", str(rate), "--channels", "1", "--format", "s16", "--media-role", "Communication", "-"]),
        ("paplay", ["--raw", f"--rate={rate}", "--channels=1", "--format=s16le"]),
        ("aplay", ["-q", "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", "1"]),
    ):
        if found := shutil.which(name):
            return [found, *rest]
    return None


def worker_argv(only_speak: bool = False) -> list[str]:
    env, script = home() / "env", Path(__file__).with_name("voice_worker.py")
    python = (env / "bin/python").resolve()
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr"]
    for name in ("/lib", "/lib64", "/bin"):
        argv += ["--symlink", os.readlink(name), name] if Path(name).is_symlink() else ["--ro-bind-try", name, name]
    if not python.is_relative_to("/usr"):
        argv += ["--ro-bind", str(python.parent.parent), str(python.parent.parent)]
    for path in (home(), script):
        argv += ["--ro-bind", str(path), str(path)]
    threads = str(max(2, min(6, (os.cpu_count() or 4) // 2)))
    return [*argv, "--setenv", "LC_ALL", "C.UTF-8", str(env / "bin/python"), "-I", str(script), str(home()), threads, "speak" if only_speak else "both"]


CLOCK = re.compile(r"(?<![\d:.,-])([01]\d|2[0-3]):([0-5]\d)(?![\d:]|[.,]\d| ?[ap]\.?m\b)", re.I)
# Digits that somebody writes down: with a plus, with the code of a town, or nine and more in a row. An amount has commas or a unit.
PHONE = re.compile(r"(?<![\w.,/:+-])(?:\+\d[\d -]{6,18}\d|0\d{1,3}[- ]\d{5,8}|\d{3}[- ]\d{6,8}|\d{9,15})(?![\w/:-]|[.,]\d| (?:rupees|percent|dollars|euros|bytes|\w+bytes)\b)")


def _clock(match: re.Match[str]) -> str:
    """The voice reads 08:00 as "eight hundred"."""
    hour, minute = int(match[1]), match[2]
    return f"{hour % 12 or 12}{'' if minute == '00' else ':' + minute} {'AM' if hour < 12 else 'PM'}"


def _digits(match: re.Match[str]) -> str:
    """One digit after the other, with short rests: "9 8 0, 0 0 0, 0 0 0 1"."""
    groups = []
    for part in re.findall(r"\d+", match[0]):
        while len(part) > 4:
            groups.append(part[:3])
            part = part[3:]
        groups.append(part)
    return ("plus " if match[0].startswith("+") else "") + ", ".join(" ".join(each) for each in groups)


def for_the_voice(text: str) -> str:
    """With names spelled the way they have to sound, the time of day as people say it, and telephone numbers digit by digit."""
    text = re.sub(r"(?<![\w-])[-−](?=\d)", "minus ", text)
    text = PHONE.sub(_digits, CLOCK.sub(_clock, text))
    return re.sub(r"\b(" + "|".join(SAID_AS) + r")\b", lambda each: SAID_AS[each[0].lower()], text, flags=re.I)


def by_language(pieces: list[str]) -> list[tuple[str, str]]:
    """Each piece with the voice that can say it. "Thank you is धन्यवाद." is said by two; a Nepali sentence with an English name in it by one."""
    out: list[tuple[str, str]] = []
    for piece in pieces:
        latin = len(re.findall(r"[A-Za-z]+", piece))
        if not is_nepali(piece) or latin <= len(re.findall(r"[\u0900-\u097f]+", piece)) and latin < 4:
            out.append(("ne" if is_nepali(piece) else "en", piece))
            continue
        for run in re.findall(r"[\u0900-\u097f][\u0900-\u097f\s,।?!]*|[^\u0900-\u097f]+", piece):
            if re.search(r"\w", run):
                out.append(("ne" if is_nepali(run) else "en", run.strip()))
    return out


class Ears:
    """The program for speech, the microphone and the loudspeaker. What is heard comes from `next`."""

    def __init__(self, *, argv: list[str] | None = None, microphone: bool = True, voice: str = "bella", speed: str = "normal", sound: Callable[[int], list[str] | None] = player, echo: Callable[[], Any] = open_echo):
        if argv is None and (problem := missing()):
            raise EarsError(problem)
        self.voice, self.speed, self._sound = voice, SPEED[speed], sound
        self._expected: list[str] = []
        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self.on_event: Callable[[dict[str, Any]], bool] | None = None  # sees an event first, also while Sakura thinks or speaks; true keeps it
        self.sent = 0.0  # seconds of sound given to the program: its clock
        self.spoke_until = -1.0  # on that clock, when Sakura last stopped speaking
        self.saying = ""
        self._number, self._done = 0, threading.Event()
        self._player: subprocess.Popen[bytes] | None = None
        self._lock, self._writing = threading.Lock(), threading.Lock()
        self._mic: subprocess.Popen[bytes] | None = None
        self._sounds: queue.Queue[Any] = queue.Queue()
        self._closed = False
        self._echo: Any = ""
        self._open_echo = echo
        self._tracks: Tracks | None = None
        self.others: Others | None = None  # music and films, that get quieter for a while
        self._not_for_her, self._pause = 0.0, FIRST_PAUSE  # until when talk in the room leaves the music alone
        self.attentive = False  # everything that is said is for Sakura, and not only what follows her name
        self.loud = 1.0  # lower while somebody speaks over her
        self._worker = subprocess.Popen(argv or worker_argv(only_speak=not microphone), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._ready, self._started = threading.Event(), False  # `_ready` also comes when the program ends, and only its own word says that it started
        threading.Thread(target=self._read, daemon=True).start()
        if not self._ready.wait(60) or not self._started or self._worker.poll() is not None:
            self.close()
            raise EarsError(f"the program for speech did not start. To repair it: {INSTALL}")
        if microphone:
            self.open_microphone()

    def __enter__(self) -> Ears:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    # the program

    def _send(self, kind: bytes, body: bytes) -> None:
        with self._writing, suppress(BrokenPipeError, ValueError, OSError):
            assert self._worker.stdin
            self._worker.stdin.write(kind + struct.pack("<I", len(body)) + body)
            self._worker.stdin.flush()

    def order(self, **what: Any) -> None:
        self._send(b"J", json.dumps(what).encode())

    def expect(self, names: list[str]) -> None:
        """Names that are likely to be said. They stay in this process and its helper."""
        if names != self._expected:
            self._expected = names
            self.order(do="names", names=names)

    def _dealt_with(self, event: dict[str, Any]) -> bool:
        """An error here must not end the listening: nobody would notice that she hears nothing any more."""
        try:
            return self.on_event is not None and bool(self.on_event(event))
        except Exception as exc:
            print(f"sakura: {type(exc).__name__} while something was heard: {exc}", file=sys.stderr, flush=True)
            return False

    def _read(self) -> None:
        source = self._worker.stdout
        assert source
        with suppress(OSError, ValueError):
            while len(head := source.read(5)) == 5:
                body = source.read(struct.unpack("<I", head[1:])[0])
                if head[:1] == b"S":
                    number, rate = struct.unpack("<II", body[:8])
                    self._play(number, rate, body[8:])
                    continue
                event = json.loads(body)
                if event["event"] == "ready":
                    self._started = True
                    self._ready.set()
                    continue
                if event["event"] == "said":
                    if event["number"] == self._number:
                        self._done.set()
                    continue
                if event["event"] in ("speech", "heard") and self.attentive or event["event"] == "speech" and time.monotonic() >= self._not_for_her:
                    self.quiet_please()
                if event["event"] == "speech" and self._echo and self.saying:
                    self.loud = LOW
                elif event["event"] == "heard":
                    self.loud = 1.0
                if not self._dealt_with(event):
                    self.events.put(event)
        self._ready.set()
        self._done.set()
        self.events.put({"event": "gone"})

    # hearing

    def open_microphone(self) -> None:
        argv = listener()
        if argv is None:
            raise EarsError("no program for the microphone: install pipewire-bin, pulseaudio-utils or alsa-utils")
        self._echo = self._open_echo()
        if self._echo:
            argv = [argv[0], "--target", ECHO[0], *argv[1:]]
            self.others = Others(_pactl, home() / "lowered.json")
            if not isinstance(self._echo, str):
                self._tracks = Tracks()
        self._mic = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=self._listen, args=(self._mic,), daemon=True).start()

    def _listen(self, mic: subprocess.Popen[bytes]) -> None:
        assert mic.stdout
        with suppress(OSError, ValueError):
            while sound := mic.stdout.read(CHUNK):
                self.feed(sound)
        if not self._closed:
            self.events.put({"event": "gone", "about": "the microphone went away"})

    def quiet_please(self, seconds: float = THINKS) -> None:
        """Music and films get quieter for a moment."""
        if self.others is not None:
            self.others.lower(seconds)

    def over_music(self) -> bool:
        return self.others is not None and self.others.something_plays()

    def for_her(self, it_was: bool) -> None:
        """Hands-free: music gets quieter for the first words after a while, so that a request can be understood. People who talk with each other
        would hear it go up and down all the time, so after words for somebody else it is left alone, each time for longer."""
        if it_was:
            self._not_for_her, self._pause = 0.0, FIRST_PAUSE
            self.quiet_please()
            return
        now = time.monotonic()
        if now >= self._not_for_her:
            self._not_for_her, self._pause = now + self._pause, min(self._pause * 2, LONGEST_PAUSE)
        if self.others is not None and not self.saying:
            self.others.soon()

    def feed(self, sound: bytes) -> None:
        self.sent += len(sound) / 2 / RATE
        if self._tracks is not None and (both := self._tracks.take(len(sound))):
            silent = 1 if not self.saying and self.sent > self.spoke_until + 0.5 else 0 if self.attentive else 2
            self._send(b"T", struct.pack("<I", silent) + sound + both[0] + both[1])
            return
        self._send(b"A", sound)

    def next(self, timeout: float | None = None) -> dict[str, Any] | None:
        """The next thing that happened, or None after `timeout` seconds."""
        try:
            return self.events.get(timeout=timeout)
        except queue.Empty:
            return None

    def own_voice(self, event: dict[str, Any]) -> bool:
        """Whether this began while Sakura was speaking: then it may be Sakura."""
        return bool(self.saying) or event.get("began", 0.0) < self.spoke_until + 0.3

    @property
    def hears_only_others(self) -> bool:
        return bool(self._echo)

    # speaking

    def _play(self, number: int, rate: int, sound: bytes) -> None:
        with self._lock:
            if number != self._number or self._closed:
                return
            if self._player is None:
                argv = self._sound(rate)
                if argv is None:
                    return
                if isinstance(self._echo, str) and self._echo:
                    argv = [argv[0], "--target", ECHO[1], *argv[1:]]
                self._player = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                with suppress(OSError, AttributeError):  # so that a lower voice is heard soon
                    fcntl.fcntl(self._player.stdin, fcntl.F_SETPIPE_SZ, 4096)
            playing = self._player
            # A pipe holds little. A thread keeps the reader free, so that "stop" is heard while a long answer plays.
            self._sounds.put((playing, sound))

    def _feed_player(self, sounds: queue.Queue[Any]) -> None:
        playing = None
        while (item := sounds.get()) is not None:
            playing, sound = item
            with suppress(OSError, ValueError):
                for at in range(0, len(sound), PIECE):
                    part, loud = sound[at : at + PIECE], self.loud
                    if loud != 1.0:
                        part = array("h", [int(each * loud) for each in array("h", part)]).tobytes()
                    playing.stdin.write(part)
                    playing.stdin.flush()
        if playing is not None:  # the end of the sound: the player ends when it has played the rest
            with suppress(OSError, ValueError):
                playing.stdin.close()

    def say(self, pieces: list[str], *, wait: bool = True) -> bool:
        """Say it, sentence by sentence. False when it was cut short."""
        pieces = [each for each in pieces if each.strip()]
        if not pieces or self._worker.poll() is not None:
            return bool(not pieces)
        self.hush()
        with self._lock:
            self._number += 1
            number = self._number
            self.saying = " ".join(pieces)
            self.loud = 1.0
            sounds = self._sounds = queue.Queue()
        self.quiet_please(300)
        self._done.clear()
        feeding = threading.Thread(target=self._feed_player, args=(sounds,), daemon=True)
        feeding.start()
        parts = by_language(pieces) if (home() / "voice-ne").is_dir() else [("en", each) for each in pieces]
        self.order(do="say", number=number, pieces=[for_the_voice(text) if language == "en" else text for language, text in parts], languages=[language for language, _text in parts],
                   voice=self.voice, speed=self.speed)
        if not wait:
            threading.Thread(target=self._finish, args=(number, feeding, sounds), daemon=True).start()
            return True
        return self._finish(number, feeding, sounds)

    def _finish(self, number: int, feeding: threading.Thread, sounds: queue.Queue[Any]) -> bool:
        self._done.wait(300)
        sounds.put(None)
        feeding.join(300)
        with self._lock:
            playing = self._player if number == self._number else None
        if playing is not None:
            with suppress(subprocess.TimeoutExpired):
                playing.wait(300)
        with self._lock:
            whole = number == self._number
            if whole:
                self._player, self.saying, self.spoke_until = None, "", self.sent
        if whole and self.others is not None:
            self.others.soon()
        return whole

    def ring(self) -> None:
        """A sound that says: go ahead."""
        if argv := self._sound(24_000):
            with suppress(OSError, subprocess.TimeoutExpired):
                subprocess.run(argv, input=chime(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
        self.spoke_until = self.sent

    def hush(self) -> None:
        """Stop speaking, now."""
        with self._lock:
            if not self.saying:
                return
            self._number += 1
            playing, self._player, self.saying, self.spoke_until = self._player, None, "", self.sent
        if self.others is not None:
            self.others.soon()
        self.order(do="hush")
        if playing is not None:
            playing.kill()
            playing.wait()
        self._done.set()

    def close(self) -> None:
        self._closed = True
        self.hush()
        for process in (self._mic, self._worker):
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        if self._tracks is not None:
            self._tracks.close()
        if self._echo:
            close_echo(self._echo)
            self._echo = ""
        if self.others is not None:
            self.others.close()
        with self._writing, suppress(OSError, ValueError):
            self._worker.stdin.close()  # type: ignore[union-attr]
