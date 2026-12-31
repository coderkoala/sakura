"""An answer as a voice message: Sakura's own voice, made on this computer, in the format that Discord uses (Opus in Ogg)."""

import array
import base64
import json
import re
import shutil
import struct
import subprocess
import threading

import heard

LONGEST = 1800  # characters; about two minutes
SECONDS = 180
_NAMES = r"(?:vm|voice(?: ?(?:message|msg|note|memo|mail|reply))?)"
_ASKS = re.compile(rf"\b{_NAMES}s?\b|\b(?:say|read) (?:it|that|this)(?: (?:out(?: loud)?|loud|aloud)\b|(?: please)?[\s.!?]*$)|\bout loud\b", re.I)
_LEAD = re.compile(rf"\s*(?:(?:please )?(?:send|give|reply|answer|respond)(?: to)?(?: me| us)?(?: with| in| by| as| via)? ?)?(?:an? |your )?{_NAMES}(?: please)?\s*[:,;.–-]+\s*|\s*vm\s+", re.I)
_TAIL = re.compile(rf"(?<![\s,;.(–-])[\s,;.(–-]*(?:(?:and )?(?:please )?(?:send|give|reply|answer|say|tell|respond)(?: it| that| this| me| us)*)?(?:[\s(]*(?:as|in|by|with|via|over))?(?: an?| your)? ?(?:{_NAMES})(?: please)?[\s).!?]*$", re.I)


def wanted(text: str) -> tuple[bool, str]:
    """Whether the answer is to be heard, and the message without the words that say so. Those may be all of it."""
    if not _ASKS.search(text):
        return False, text
    rest = _LEAD.sub("", text, count=1) if _LEAD.match(text) else _TAIL.sub("", text)
    if re.fullmatch(rf"\s*(?:please )?(?:(?:send|give|say|read)(?: me| it| that| this| out| loud| aloud)*)?(?: as| in)?(?: an?)? ?(?:{_NAMES})?(?: please)?[\s.!?]*", rest, re.I):
        return True, ""
    return True, rest.strip()


MOMENTS = ("One moment, I am clearing my throat. 🎙️", "One moment, I am warming up my voice. It wants tea first. 🍵", "One moment, I am reading it to the mirror once. 🎙️")
HEARS = ("One moment, I am playing it a second time. You have a nice way with commas. 👂", "One moment, I am writing down what you said. 👂")
FRIENDS_SPEAK = 60  # seconds that a voice message of a friend may last
TOO_LONG = f"That is longer than {FRIENDS_SPEAK} seconds, and my ears fold up after that. Tell me the short version, or write it. 👂"
NOT_HEARD = "I heard something rustle, but no words that I know. By ear I only understand English. Will you write it to me? 👂"
_AT_ONCE = threading.BoundedSemaphore(2)  # so many voices are made at a time, or the computer has no hands free


class NotInstalled(RuntimeError):
    pass


class NothingToSay(RuntimeError):
    pass


def excuse(exc: Exception, mine: bool) -> str:
    """What stands under an answer that was to be heard, and was not. Nothing when there were no words in it."""
    if isinstance(exc, NothingToSay):
        return ""
    return "My voice is not installed on this computer, so I write. Once, in Sakura's folder: `bash scripts/install-voice.sh`" if mine and isinstance(exc, NotInstalled) else "My voice does not work right now, so I write."


def is_all_heard(text: str) -> bool:
    """Whether the sound is enough by itself: nothing in it is only for the eye, and it is not too long."""
    return len(text) <= LONGEST and heard.is_all_heard(text)


def shortened(text: str) -> str:
    """As much as fits, up to the end of a sentence."""
    if len(text) <= LONGEST + 200:  # numbers become longer when they are read out
        return text
    cut = max(text.rfind(mark, 0, LONGEST) for mark in (". ", "! ", "? ", "। "))
    return f"{text[: cut + 1] if cut > LONGEST // 2 else text[: LONGEST].rpartition(' ')[0] + '.'} The rest is in the text."


def _exactly(stream, size: int) -> bytes:
    found = stream.read(size)
    if len(found) < size:
        raise RuntimeError("the voice program stopped")
    return found


def sound_of(text: str) -> tuple[bytes, int]:
    """Raw sound (16 bit, one channel) and its samples a second."""
    from sakura.config import load_config
    from sakura.ears import by_language, for_the_voice, home, worker_argv
    from sakura.runtime import RuntimePaths
    from sakura.ears import SPEED
    from sakura.talk import spoken

    if not (home() / "voice-en" / "model.onnx").is_file():
        raise NotInstalled("Sakura's voice is not installed: bash scripts/install-voice.sh")
    config = load_config(RuntimePaths.from_env().config_file, missing_ok=True)
    pieces = [each for each in re.split(r"(?<=[.!?…।])\s+|\n+", shortened(spoken(heard.readable(text)))) if re.search(r"\w", each)]
    parts = by_language(pieces) if (home() / "voice-ne").is_dir() else [("en", heard.in_latin(each)) for each in pieces]
    if not parts:
        raise NothingToSay("there is nothing to say")
    order = json.dumps({"do": "say", "number": 1, "pieces": [for_the_voice(each) if language == "en" else each for language, each in parts],
                        "languages": [language for language, _each in parts], "voice": config.voice_voice, "speed": SPEED[config.voice_speed]}).encode()
    worker = subprocess.Popen(worker_argv(only_speak=True), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    guard = threading.Timer(SECONDS, worker.kill)
    guard.start()
    try:
        assert worker.stdin is not None and worker.stdout is not None
        worker.stdin.write(b"J" + struct.pack("<I", len(order)) + order)
        worker.stdin.flush()
        sound, rate = [], 0
        while True:
            kind, size = struct.unpack("<cI", _exactly(worker.stdout, 5))
            body = _exactly(worker.stdout, size)
            if kind == b"S":
                rate = struct.unpack("<II", body[:8])[1]
                sound.append(body[8:])
            elif kind == b"J" and json.loads(body).get("event") == "said":
                break
    finally:
        guard.cancel()
        worker.kill()
        worker.communicate()
    if not sound:
        raise RuntimeError("the voice program made no sound")
    return b"".join(sound), rate


def written(path: str) -> str:
    """What a friend says in a sound file. Nothing of the owner's is opened for it, only the program that listens."""
    from sakura.config import load_config
    from sakura.runtime import RuntimePaths
    from sakura.speech import transcribe_audio

    return " ".join(str(transcribe_audio(load_config(RuntimePaths.from_env().config_file, missing_ok=True), path)["text"]).split())


def waveform(sound: bytes, bars: int = 128) -> str:
    """The small picture beside a voice message: how loud each stretch of it is."""
    samples = array.array("h", sound)
    step = max(1, len(samples) // bars)
    peaks = [max(map(abs, samples[at : at + step])) for at in range(0, len(samples), step)][:256] or [0]
    return base64.b64encode(bytes(min(255, each * 255 // max(1, max(peaks))) for each in peaks)).decode()


def message(text: str) -> tuple[bytes, float, str]:
    """An Ogg file, how many seconds it lasts, and its waveform."""
    if not (ffmpeg := shutil.which("ffmpeg")):
        raise RuntimeError("ffmpeg is missing")
    with _AT_ONCE:
        sound, rate = sound_of(text)
    done = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0", "-c:a", "libopus", "-b:a", "48k", "-ar", "48000", "-f", "ogg", "pipe:1"],
                          input=sound, capture_output=True, timeout=60, check=False)
    if done.returncode or not done.stdout.startswith(b"OggS"):
        raise RuntimeError(f"ffmpeg could not make the file: {done.stderr.decode('utf-8', 'replace')[-200:]}")
    return done.stdout, round(len(sound) / 2 / rate, 2), waveform(sound)
