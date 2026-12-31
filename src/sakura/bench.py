"""The sums of an electronics evening: colour bands, battery life, two resistors that divide a voltage. Exact, and without the model, which once took violet for an 8. And what was written down for a project."""

from __future__ import annotations

import re
from itertools import product
from typing import Any

from .context import fence_untrusted
from .later import Pattern
from .words import STOP_WORDS

COLOURS = ("black", "brown", "red", "orange", "yellow", "green", "blue", "violet", "grey", "white")
_SAME = {"purple": "violet", "gray": "grey"}
_TIMES = {**{colour: 10.0 ** power for power, colour in enumerate(COLOURS)}, "gold": 0.1, "silver": 0.01}
_WITHIN = {"brown": "1", "red": "2", "green": "0.5", "blue": "0.25", "violet": "0.1", "grey": "0.05", "gold": "5", "silver": "10"}
E12 = (10, 12, 15, 18, 22, 27, 33, 39, 47, 56, 68, 82)
E24 = tuple(sorted((*E12, 11, 13, 16, 20, 24, 30, 36, 43, 51, 62, 75, 91)))

_COLOUR = rf"(?:{'|'.join((*COLOURS, *_SAME, 'gold', 'silver'))})"
_BANDS = re.compile(rf"\b{_COLOUR}(?:(?:\s*[,/-]\s*|\s+)(?:and\s+)?{_COLOUR}){{2,4}}\b")
_ABOUT_BANDS = re.compile(r"\b(?:resistors?|bands?|rings?|ohms?|colou?r code)\b")
_VOLTS = r"(\d+(?:\.\d+)?) ?(?:v|volts?)"
_OHMS = r"(\d+(?:\.\d+)?) ?(k|m|kilo|mega)? ?-?(?:ohms?|Ω)?"
_CODE_OF = Pattern(rf"(?:what|which) (?:are the )?(?:colou?rs?|bands|rings|colou?r code|colou?r bands)(?: (?:is|are|has|does|for|of|on))*(?: an?| the)? {_OHMS}(?: resistor)?(?: have)?")
_LASTS = Pattern(r"how (?:long|many hours) (?:does|will|would|can|do) (?:an? |the |my )?(?P<c>\d[\d,]*(?:\.\d+)?) ?(?P<unit>mah|milliamp hours?|ah|amp hours?)(?: \w+)?(?: (?:battery|cell|pack|power ?bank))? (?:last|run|hold)(?: me)?"
                 r" (?:at|with|on|for)(?: an?)?(?: (?:load|draw|current) of)? (?P<i>\d[\d,]*(?:\.\d+)?) ?(?P<ma>ma|milliamps?|milliamperes?|a|amps?|amperes?)")
_DIVIDE = re.compile(rf"\bvoltage divider\b.*?\bfrom {_VOLTS} (?:down )?to {_VOLTS}|\bdivide {_VOLTS} (?:down )?to {_VOLTS}")


def ohms(value: float) -> str:
    for size, sign in ((1e6, "MΩ"), (1e3, "kΩ")):
        if value >= size * 0.9999999:
            return f"{value / size:.4g} {sign}"
    return f"{value:.4g} Ω"


def _said(text: str) -> str:
    text = " ".join(re.sub(r"[?!:;“”\"]|\.(?!\d)", " ", text.replace("’", "'")).split())
    return re.sub(r"^(?:(?:please|and|so|hey|sakura|can you tell me|tell me)[, ]+)+", "", re.sub(r"(?<=\d)M(?=\s|Ω|$)", " mega", text).lower().replace("ω", "Ω"))


def bands(text: str) -> str | None:
    """ "yellow violet red gold" is 4.7 kΩ."""
    said = _said(text)
    found = _BANDS.findall(said)
    if len(found) != 1 or not (_ABOUT_BANDS.search(said) or found[0] == said and re.search(r" (?:gold|silver)$|^(?:gold|silver) ", said)):
        return None
    rings = [_SAME.get(each, each) for each in re.findall(_COLOUR, found[0])]
    digits, rest = (rings[:3], rings[3:]) if len(rings) == 5 else (rings[:2], rings[2:])
    if any(each not in COLOURS for each in digits) or len(rest) > 1 and rest[1] not in _WITHIN:
        return "No resistor begins like that. Turn it round: the gold or silver band, or the one with the wider gap, comes last." if rings[0] in ("gold", "silver") else None
    number = int("".join(str(COLOURS.index(each)) for each in digits))
    within = f"±{_WITHIN[rest[1]]}%" if len(rest) > 1 else "±20%, as there is no fourth band"
    steps = f"{' '.join(digits)} = {number}, {rest[0]} = ×{_TIMES[rest[0]]:,.10g}"
    odd = "" if len(rings) == 5 or number in E24 else "\nThat is no common value. Look again in good light: red and orange, or brown and violet, are easily mixed up."
    return f"{ohms(number * _TIMES[rest[0]])}, {within}.\n{steps}{odd}"


def code(text: str) -> str | None:
    """The other way round, for the box with the loose ones."""
    if not (match := _CODE_OF.fullmatch(_said(text))) or not re.search(r"resistor|ohm|Ω|\dk| k| mega", _said(text)):
        return None
    value = float(match[1]) * {"k": 1e3, "kilo": 1e3, "m": 1e6, "mega": 1e6}.get(match[2] or "", 1)
    for times, colour in sorted((times, colour) for colour, times in _TIMES.items()):
        digits = value / times
        if 10 <= round(digits, 6) < 100 and abs(digits - round(digits)) < 1e-6:
            first, second = divmod(round(digits), 10)
            return f"{ohms(value)}: {COLOURS[first]}, {COLOURS[second]}, {colour}, and mostly gold as the last band (±5%)."
    return None


def lasts(text: str) -> str | None:
    if not (match := _LASTS.fullmatch(_said(text))):
        return None
    holds = float(match["c"].replace(",", "")) * (1 if match["unit"].startswith("m") else 1000)
    draws = float(match["i"].replace(",", "")) * (1 if match["ma"].startswith("m") else 1000)
    if not holds or not draws:
        return None

    def long(hours: float) -> str:
        return f"{hours * 60:.0f} minutes" if hours < 1 else f"{hours:.3g} hours" if hours < 72 else f"{hours / 24:.3g} days"

    return f"{long(holds / draws)} on paper ({holds:g} mAh ÷ {draws:g} mA). Count on about {long(holds / draws * 0.8)}: a battery rarely gives all of it, and a voltage regulator takes its share."


def divider(text: str) -> str | None:
    if not (match := _DIVIDE.search(_said(text))):
        return None
    high, low = (float(each) for each in match.groups() if each)
    if not 0 < low < high:
        return None
    sizes = [size * 100 for size in E12] + [size * 1000 for size in E12]  # 1 kΩ to 82 kΩ
    top, bottom = min(((a, b) for a, b in product(sizes, sizes) if 10_000 <= a + b <= 50_000), key=lambda pair: (round(abs(high * pair[1] / sum(pair) - low) / low, 2), high * pair[1] / sum(pair) > low, sum(pair)))
    gives = high * bottom / (top + bottom)
    return (f"{ohms(top)} from {high:g} V to the middle, {ohms(bottom)} from the middle to ground. The middle has {gives:.2f} V.\n"
            "That is good for a signal, such as a sensor or a data line. To power something, take a voltage regulator.")


def reckoned(text: str) -> str | None:
    """An answer to one of these questions, or None."""
    return None if len(text) > 160 else bands(text) or code(text) or lasts(text) or divider(text)


_LOOSE = frozenset("value values number numbers reading readings exact exactly again measure measured note noted write wrote remember project build current latest".split())


def logged_before(text: str, records: Any) -> str:
    """What the user wrote down for a project and asks for now: "What was the dry value of the sensor?" It went to the web search, which was off."""
    if records is None or len(text) > 160 or not text.rstrip().endswith("?"):
        return ""
    words = {word for word in re.findall(r"[a-z0-9]+", text.lower().replace("'s", "")) if len(word) > 2 and word not in STOP_WORDS | _LOOSE and word not in ("did", "does", "were", "has", "had")}
    if len(words) < 2:
        return ""
    found = []
    for build in records.list("build"):
        for entry in records.log_of(build["id"]):
            there = f"{build['title']} {entry['note']}".lower()
            if entry["note"] and all(re.search(rf"\b{re.escape(word)}", there) for word in words) and any(word in entry["note"].lower() for word in words):
                found.append(f"{build['title']}, {entry['on_date']}: {' '.join(entry['note'].split())[:300]}")
    if not found:
        return ""
    return "Sakura: the user wrote this down for a project. Answer from it in one sentence, with the project and the day. Call no tool.\n" + fence_untrusted("project_notes", "\n".join(found[:5]))
