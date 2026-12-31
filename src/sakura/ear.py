"""Signs and units as words. A voice stumbles over "~6-7 mA", reads a telephone number as millions, and says nothing at all for "×"."""

import re

UNITS = {
    "mΩ": "milliohm", "kΩ": "kiloohm", "MΩ": "megaohm", "Ω": "ohm", "mAh": "milliampere hour", "mA": "milliampere", "µA": "microampere", "Ah": "ampere hour", "mV": "millivolt", "kV": "kilovolt", "kW": "kilowatt", "kWh": "kilowatt hour", "mW": "milliwatt", "Wh": "watt hour",
    "V": "volt", "W": "watt", "µF": "microfarad", "nF": "nanofarad", "pF": "picofarad", "Hz": "hertz", "kHz": "kilohertz", "MHz": "megahertz", "GHz": "gigahertz", "km": "kilometre", "cm": "centimetre", "mm": "millimetre", "µm": "micrometre", "kg": "kilogram", "mg": "milligram",
    "ml": "millilitre", "hPa": "hectopascal", "ms": "millisecond", "rpm": "turns a minute", "fps": "frames a second", "dB": "decibel", "lbs": "pound", "lb": "pound", "oz": "ounce",
}
ALONE = {"hertz", "kilohertz", "megahertz", "gigahertz", "turns a minute", "frames a second"}  # the same for one and for many
SPEEDS = {"km/h": "kilometres an hour", "m/s": "metres a second", "mph": "miles an hour", "MB/s": "megabytes a second", "Mbit/s": "megabits a second", "m³/h": "cubic metres an hour", "l/h": "litres an hour"}
AREAS = {"km²": "square kilometres", "m²": "square metres", "cm²": "square centimetres", "m³": "cubic metres", "cm³": "cubic centimetres"}
COINS = {"€": ("euro", "euros"), "$": ("dollar", "dollars"), "£": ("pound", "pounds"), "₹": ("rupee", "rupees")}
_NUMBER = r"\d(?:[\d,]*\d)?(?:\.\d+)?"
_BY_LENGTH = sorted(UNITS, key=len, reverse=True)
_UNIT = re.compile(rf"(?<![\w.])(?P<n>{_NUMBER}) ?(?P<unit>{'|'.join(map(re.escape, _BY_LENGTH))})(?![\w/²³])")
_THING = re.compile(r" (?:\w+ )?(?:resistors?|capacitors?|batter(?:y|ies)|suppl(?:y|ies)|adapters?|chargers?|bulbs?|lamps?|motors?|fans?|cables?|fuses?|relays?|heaters?|nozzles?|screws?|pipes?|spools?|bags?|bottles?|lenses|lens|layers?|leds?|panels?)\b", re.I)  # "a 220 ohm resistor"
_FAST = re.compile(rf"(?<=\d) ?(?P<unit>{'|'.join(map(re.escape, sorted([*SPEEDS, *AREAS], key=len, reverse=True)))})(?![\w/])")
_COIN = re.compile(rf"(?P<sign>[€$£₹]) ?(?P<n>{_NUMBER})(?! ?(?:million|billion|thousand|[kKmM]\b))(?!\w)|(?<![\w.])(?P<n2>{_NUMBER}) ?(?P<sign2>[€£])")
_SPAN = re.compile(rf"(?<![\w.–-])(?P<a>\d\d?:\d\d|{_NUMBER}) ?– ?(?P<b>\d\d?:\d\d|{_NUMBER})(?![\w–-])(?!\.\d)")
_PHONE = re.compile(r"(?<![\w.])\+\d{1,3}(?:[ -]?\(?\d{1,5}\)?){2,5}(?![\w.]\d)")
_IP = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w.]*\d)")
_VERSION = re.compile(r"(?<![\w.])(?:v(?=\d))?(\d+)\.(\d+)\.(?!(?:19|20)\d\d\b)(\d+)(?![\w.]*\d)")  # 31.12.2026 is a day
_MAIL = re.compile(r"(?<![\w.])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_HASH = re.compile(r"(?i)\b(commit) (?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b,?")


def _digits(number: str) -> str:
    groups = [" ".join(each) for each in re.findall(r"\d+", number)]
    return ("plus " if number.startswith("+") else "") + ", ".join(groups)


def _with_unit(found: re.Match[str]) -> str:
    unit = UNITS[found["unit"]]
    return f"{found['n']} {unit if found['n'] == '1' or unit in ALONE or _THING.match(found.string, found.end()) else unit + 's'}"


def _money(found: re.Match[str]) -> str:
    number, sign = found["n"] or found["n2"], found["sign"] or found["sign2"]
    return f"{number} {COINS[sign][number != '1']}"


def _mail(found: re.Match[str]) -> str:
    return re.sub(r"_", " underscore ", found[0].replace("@", " at ").replace(".", " dot ").replace("-", " dash ").replace("+", " plus "))


def for_the_ear(text: str, *, whole: bool = False) -> str:
    """The text with its signs as words. `whole` drops nothing: for what a yes is about."""
    text = _MAIL.sub(_mail, text)
    text = _PHONE.sub(lambda found: _digits(found[0]), text)
    text = _IP.sub(lambda found: found[0].replace(".", " dot "), text)
    text = _VERSION.sub(lambda found: f"{found[1]} point {found[2]} point {found[3]}", text)
    text = re.sub(r"(?<![\w.])v(?=\d+(?:\.\d+)?\b)", "version ", text)
    text = re.sub(r"\b[Vv]ersion version\b", "version", text)
    text = re.sub(rf"(?i)\b(between )({_SPAN.pattern})", lambda found: f"{found[1]}{found['a']} and {found['b']}", text)
    text = _SPAN.sub(r"\g<a> to \g<b>", text)
    text = re.sub(rf"(?<![\w/])[~≈] ?(?={_NUMBER})", "about ", text)
    text = re.sub(r"\babout about\b", "about", text)
    text = _COIN.sub(_money, text)
    text = _FAST.sub(lambda found: f" {SPEEDS.get(found['unit']) or AREAS[found['unit']]}", text)
    text = _UNIT.sub(_with_unit, text)
    text = re.sub(r"(?<![\w.])1 ((?:kilo|mega|giga|tera)byte)s\b", r"1 \1", text)
    text = re.sub(r"\b([A-Za-z])²", r"\1 squared", text)
    text = re.sub(r"\b([A-Za-z])³", r"\1 cubed", text)
    text = text.translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
    for sign, word in ((r"×", "times"), (r"÷", "divided by"), (r"±", "plus or minus"), (r"≥", "at least"), (r"≤", "at most"), (r"≠", "is not")):
        text = re.sub(rf" ?{sign} ?", f" {word} ", text)
    text = re.sub(r"(?<=[\w)]) = (?=[\w(-])", " equals ", text)
    text = re.sub(r"(?<=[\w)]) \+ (?=[\w(])", " plus ", text)
    text = re.sub(r"(?<=\w) & (?=\w)", " and ", text)
    text = re.sub(r"(?<![\w.,-])-(?=\d+(?:\.\d+)?(?: degrees)?\b)", "minus ", text)
    text = re.sub(r"\b([\w-]+)\.(?:py|js|ts|sh|md|c|go|rs):(\d+)\b", r"\1, line \2", text)
    text = re.sub(r"\bapprox\.", "about", text)
    text = re.sub(r"\b(minutes?|hours?)\. (?=[a-z])", r"\1 ", text)
    if not whole:
        text = _HASH.sub(r"\1", text)
    return re.sub(r" +(?=[,;:](?:\s|$)|[.!?](?:\s|$))", "", text)
