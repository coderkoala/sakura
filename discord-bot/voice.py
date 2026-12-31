"""An answer as a voice message: Sakura's own voice, made on this computer, in the format that Discord uses (Opus in Ogg)."""

import array
import base64
import json
import re
import shutil
import struct
import subprocess
import threading

LONGEST = 1800  # characters; about two minutes
TABLE = re.compile(r"(?m)^[ \t]*\|.+\n[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t:|-]*)?(?:\n[ \t]*\|.*)*|^.+\|.+\n[ \t]*:?-+:?[ \t]*\|[ \t:|-]*(?:\n.*\|.*)*")
SECONDS = 180
_NAMES = r"(?:vm|voice(?: ?(?:message|msg|note|memo|mail|reply))?)"
_ASKS = re.compile(rf"\b{_NAMES}s?\b|\b(?:say|read) (?:it|that|this)(?: out)?(?: loud| aloud)?\b|\bout loud\b", re.I)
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
    """Whether nothing is lost when it is only heard: no code, table or address in it, and not too long."""
    return len(text) <= LONGEST and "```" not in text and "http" not in text and not TABLE.search(text)


def readable(text: str) -> str:
    """Without pictures, and with a word in the place of a table or of code, also where the code never ends."""
    text = TABLE.sub("There is a table in the text.", re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", "", text))
    return re.sub(r"```.*?(?:```|\Z)", "\nThere is code in the text.\n", text, flags=re.S)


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
    pieces = [each for each in re.split(r"(?<=[.!?…])\s+|\n+", shortened(spoken(readable(text)))) if re.search(r"\w", each)]
    parts = by_language(pieces) if (home() / "voice-ne").is_dir() else [("en", each) for each in pieces]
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
    sound, rate = sound_of(text)
    done = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0", "-c:a", "libopus", "-b:a", "48k", "-ar", "48000", "-f", "ogg", "pipe:1"],
                          input=sound, capture_output=True, timeout=60, check=False)
    if done.returncode or not done.stdout.startswith(b"OggS"):
        raise RuntimeError(f"ffmpeg could not make the file: {done.stderr.decode('utf-8', 'replace')[-200:]}")
    return done.stdout, round(len(sound) / 2 / rate, 2), waveform(sound)
