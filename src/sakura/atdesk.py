"""Windows and the computer itself, as somebody asks for them: "switch to Firefox", "close the terminal", "shut down at eleven". Only what was said is read here; whether such a window is open is looked up by who asks."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from .said import clock, number

_POLITE = r"(?:please )?(?:(?:can|could) you (?:please )?)?"
_NAME = r"(?P<name>[a-z0-9][\w.+-]*(?: [\w.+-]+){0,2}?)"
_THIS = r"(?P<this>this|this window|the window|the current window|the active window|this one)"
_WINDOW = re.compile(
    rf"{_POLITE}(?:(?P<show>switch(?: over)? to|go(?: back)? to|bring up|bring back|focus(?: on)?|show me)|(?P<minimize>minimi[sz]e|hide)|(?P<maximize>maximi[sz]e)|(?P<restore>restore|unmaximi[sz]e)|(?P<close>close|quit|exit)) "
    rf"(?:{_THIS}|(?:the |my )?{_NAME}(?P<win> window| app| program)?)(?: again| now)?(?: please)?", re.I)
_FULL = re.compile(rf"{_POLITE}make (?:this|this window|the window|it) (?:full ?screen|bigger|as big as possible)(?: please)?", re.I)
_OFF = re.compile(rf"{_POLITE}(?:(?P<off>(?:shut down|shutdown|shut off|turn off|switch off|power off|power down) (?:the |my |this )?(?:computer|laptop|pc|machine)|(?:shut|turn|switch) (?:the |my |this )(?:computer|laptop|pc|machine) (?:down|off)|shut ?down)"
                  rf"|(?P<again>(?:restart|reboot) (?:the |my |this )?(?:computer|laptop|pc|machine)|reboot))(?: (?P<when>(?:in|at) .+?))?(?: now)?(?: please)?", re.I)
_NO_WINDOW = re.compile(r"\b(?:it|that|them|everything|all|english|nepali|sleep|bed|mode|tab|file(?! manager)|folder|door|eyes?|page|list|calendar|light|dark|theme|network|wi-?fi|desktop|workspace|work|next|previous|last|other|another|song|voice|volume|picture|photo|today|tomorrow|day|week|how|what|where|why|when|who)\b", re.I)


def window(text: str) -> tuple[str, str] | None:
    """What to do with a window, and whose it is; "" is the one in front."""
    plain = " ".join(re.sub(r"[.!,]+(?=\s|$)", "", text).split())
    if _FULL.fullmatch(plain):
        return "maximize", ""
    if not (match := _WINDOW.fullmatch(plain)):
        return None
    action = next(name for name in ("show", "minimize", "maximize", "restore", "close") if match[name])
    if match["this"]:
        return None if action == "show" else (action, "")
    name = match["name"]
    if _NO_WINDOW.search(name) or match["show"] and match["show"].lower() == "show me" and not match["win"] or re.match(r"(?:me|you|us|the|my|your|a|an|on|with)\b", name, re.I):
        return None
    return action, name


def off(text: str, now: datetime) -> tuple[str, int] | None:
    """Shutting down or restarting, and in how many minutes. An hour without am or pm is the next one of that name, and the question names it."""
    match = _OFF.fullmatch(" ".join(re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", re.sub(r"[.!,]+(?=\s|$)", "", text), flags=re.I).split()))
    if not match:
        return None
    how, when = "restart" if match["again"] else "shut_down", (match["when"] or "").lower()
    if not when:
        return how, 1
    if long := re.fullmatch(r"in (?P<n>an?|half an|[\w-]+(?: [a-z]+)?) (?P<unit>minute|hour)s?", when):
        count = 0.5 if long["n"] == "half an" else 1 if long["n"] in ("a", "an") else number(long["n"])
        minutes = round(count * (60 if long["unit"] == "hour" else 1)) if count else 0
        return (how, minutes) if 1 <= minutes <= 1440 else None
    if not (at := re.fullmatch(r"at (?P<at>midnight|noon|(?:1[3-9]|2[0-3]):[0-5]\d|[\w: ]+?)(?: o'?clock)?(?: ?(?P<half>[ap]m)| in the (?P<part>morning|afternoon|evening)| (?P<night>tonight|at night))?", when)):
        return None
    said, half = at["at"], (at["half"] or "") or {"morning": "am", "afternoon": "pm", "evening": "pm"}.get(at["part"] or "", "") or ("pm" if at["night"] else "")
    if said in ("midnight", "noon"):
        hours, minute = [0 if said == "midnight" else 12], 0
    elif re.fullmatch(r"(?:1[3-9]|2[0-3]):[0-5]\d", said):
        hours, minute = [int(said[:2])], int(said[3:])
    else:
        if not (found := clock(said)):
            return None
        minute = found[1]
        hours = [found[0] % 12 + (12 if half == "pm" else 0)] if half else [found[0] % 12, found[0] % 12 + 12]
    today = now.replace(second=0, microsecond=0)
    ahead = min(moment for hour in hours for days in (0, 1) if (moment := today.replace(hour=hour, minute=minute) + timedelta(days=days)) > now)
    minutes = round((ahead - now).total_seconds() / 60)
    return (how, minutes) if 1 <= minutes <= 1440 else None
