"""How Sakura speaks, changed by saying so: slower, faster, another voice, reminders read out or not.

Whether answers are read out is not here: with that, a spoken yes counts, and that is switched on at the keyboard only."""

import re
from dataclasses import replace
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .config import VOICE_CHOICES, ConfigError, load_config, write_setting
from .verify import VerificationResult

SPEEDS, VOICES = VOICE_CHOICES["speed"], VOICE_CHOICES["voice"]
_PLEASE = re.compile(r"^(?:(?:please|can you|could you|would you|will you|sakura) )+|(?: (?:please|for me|from now on|now))+$")
_SLOWER = re.compile(r"(?:speak|talk|read)(?: to me)?(?: a (?:bit|little)| much)? (?:slower|more slowly|slowly)|slow down(?: a (?:bit|little))?|speaks lower|(?:you(?:'re| are) (?:talking|speaking)|you (?:talk|speak)) (?:too|so) (?:fast|quickly)")
_FASTER = re.compile(r"(?:speak|talk|read)(?: to me)?(?: a (?:bit|little)| much)? (?:faster|more quickly|quicker)|(?:you(?:'re| are) (?:talking|speaking)|you (?:talk|speak)) (?:too|so) slow(?:ly)?")
_NORMAL = re.compile(r"(?:speak|talk) (?:normally|at (?:a |your )?normal speed)(?: again)?")
_OTHER = re.compile(r"(?:use|try|take|give me|switch to|change to) (?:another|a different|a new|the next) voice|change your voice|(?:speak|talk) (?:with|in) (?:another|a different) voice")
_NAMED = re.compile(rf"(?:(?:use|try|take|switch to|change to|speak with|talk with|speak in|change your voice to)(?: the)?(?: voice)? (?:of )?|sound like )(?P<name>{'|'.join(VOICES)})(?:'?s)?(?: voice)?")
_REMINDERS = re.compile(r"(?:(?P<off>stop reading|don't read|do not read|no longer read)|(?:start )?reading|read|speak|say)(?: me)? (?:out )?(?:my |the )?reminders(?: (?:out loud|aloud|out|to me|any ?more))*")
_ALOUD = re.compile(r"out|aloud|loud|speak|to me|say")


def wanted(text: str, config: Any) -> dict[str, str] | None:
    """What somebody wants to have changed about her voice."""
    plain = " ".join(re.sub(r"[^\w' ]+", " ", text.lower().replace("’", "'")).split())
    plain = _PLEASE.sub("", _PLEASE.sub("", plain))
    at = SPEEDS.index(config.voice_speed)
    if _SLOWER.fullmatch(plain):
        return {"setting": "speed", "value": SPEEDS[max(0, at - 1)]}
    if _FASTER.fullmatch(plain):
        return {"setting": "speed", "value": SPEEDS[min(len(SPEEDS) - 1, at + 1)]}
    if _NORMAL.fullmatch(plain):
        return {"setting": "speed", "value": "normal"}
    if _OTHER.fullmatch(plain):
        return {"setting": "voice", "value": VOICES[(VOICES.index(config.voice_voice) + 1) % len(VOICES)]}
    if match := _NAMED.fullmatch(plain):
        return {"setting": "voice", "value": match["name"]}
    if (match := _REMINDERS.fullmatch(plain)) and (match["off"] or _ALOUD.search(plain)):  # "read my reminders" asks which there are
        return {"setting": "reminders", "value": "off" if match["off"] else "on"}
    return None


def refresh(app: Any) -> None:
    """Take her voice from the settings file again, after a change or its undoing."""
    fresh = load_config(app.config_file, missing_ok=True)
    app.config = replace(app.config, **{f"voice_{each}": getattr(fresh, f"voice_{each}") for each in ("reminders", "voice", "speed")})


def _checked(args: dict[str, Any]) -> tuple[str, str]:
    setting, value = args["setting"], args["value"].lower()
    if value not in VOICE_CHOICES[setting]:
        raise CapabilityError(f"{setting} can be {', '.join(VOICE_CHOICES[setting])}")
    return setting, value


def _said(setting: str, value: str) -> str:
    if setting == "reminders":
        return "read reminders out loud, and what is shown every day" if value == "on" else "no longer read reminders out loud"
    return f"speak with the voice {value.capitalize()}" if setting == "voice" else f"speak at {'normal' if value == 'normal' else 'a ' + value} speed"


def _set(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    setting, value = _checked(args)
    path = ctx.app.config_file.expanduser().resolve()
    before = path.read_text(encoding="utf-8") if path.exists() else None
    was = getattr(ctx.app.config, f"voice_{setting}")
    if was != value:
        try:
            write_setting(path, "voice", setting, value)
        except ConfigError as exc:
            raise CapabilityError(str(exc)) from exc
        refresh(ctx.app)
    return {"setting": setting, "value": value, "same": was == value, **({} if was == value else {"_undo": [{"kind": "file_restore", "path": str(path), "content": before}], "_undo_summary": _said(setting, value)})}


def answer(ctx: Any, args: dict[str, Any], output: dict[str, Any]) -> str:
    setting, value = output["setting"], output["value"]
    if setting == "speed":
        return (f"I already speak at my {'slowest' if value == 'slow' else 'fastest' if value == 'fast' else 'normal'} speed." if output["same"]
                else "This is how fast I speak now.")
    if setting == "voice":
        return f"This is {value.capitalize()}, {'as before' if output['same'] else 'my new voice'}."
    return "I read reminders out loud, and what I show you every day. Not while the screen is locked for the daily things." if value == "on" else "I no longer read reminders out loud. They still come on the screen."


def own_voice_capabilities() -> list[Capability]:
    return [Capability(
        id="voice.set", description="Change how Sakura herself speaks: speed (slow, normal, fast), voice (bella, nicole, sarah, sky, emma, isabella), or reminders read out loud (on, off).",
        args={"setting": ArgSpec("str", "which", required=True, choices=("speed", "voice", "reminders")), "value": ArgSpec("str", "the new value", required=True, max_length=20)},
        risk=frozenset({"modify"}), permission="change how Sakura speaks", idempotency="safe to repeat", timeout_s=10.0, on_shelf=True, rollback="?undo",
        preview_fn=lambda args, ctx: {"mutates": True, "effect": _said(*_checked(args))}, run_fn=_set,
        verify_fn=lambda ctx, args, output: VerificationResult(getattr(load_config(ctx.app.config_file, missing_ok=True), f"voice_{output['setting']}") == output["value"], "the setting is in the file"),
        answer_fn=answer, phrases=("speak slower", "speak faster", "another voice", "your voice", "reminders out loud"))]
