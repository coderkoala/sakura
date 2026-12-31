"""What she writes, as somebody would say it: no emoji, no address, no code, and signs as words. The numbers in a Nepali sentence stay as they are, because another voice says those."""

import re
import time
from datetime import datetime

TABLE = re.compile(r"(?m)^[ \t]*\|.+\n[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t:|-]*)?(?:\n[ \t]*\|.*)*|^.+\|.+\n[ \t]*:?-+:?[ \t]*\|[ \t:|-]*(?:\n.*\|.*)*")
NEPALI = re.compile(r"[\u0900-\u097f]")
SIGNS = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u25A0-\u25FF\uFE0F\u200B\u200D\u20E3©®™]")
SMILEYS = re.compile(r"¯\S*\(ツ\)\S*¯|(?<!\S)(?:[:;=8xX]['’]?-?[()DPpOo3|/\\*]+|<3+|\^_?\^|[xX]D+|[-o>]_+[-o<]|[(]:)(?![\w\d])")
ORDER = ("First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth")
SHORT = (  # written short, and said in full. The point behind it would end the sentence
    (r"\be\.? ?g\.", "for example"), (r"\bi\.? ?e\.", "that is"), (r"\betc\.(?=\s+[a-z(])", "and so on"), (r"\betc\b\.?", "and so on."), (r"\bz\. ?B\.", "zum Beispiel"), (r"\busw\.", "und so weiter"), (r"\bapprox\.", "about"), (r"\bvs\b\.?", "versus"),
    (r"\bDr\.(?= ?[A-ZÄÖÜ])", "Doctor"), (r"\bProf\.", "Professor"), (r"\b(Mr|Mrs|Ms)\.", r"\1"), (r"\b(?:No|Nr)\. ?(?=\d)", "number "), (r"\bp\. ?(?=\d)", "page "),
    (r"(?<=\d) ?a\.m\.", " AM"), (r"(?<=\d) ?p\.m\.", " PM"), (r"\bw/o\b", "without"), (r"\band/or\b", "and or"), (r"\b24/7\b", "24 7"),
)
UNITS = {"km/h": ("kilometre an hour", "kilometres an hour"), "m/s": ("metre a second", "metres a second"), "kWh": ("kilowatt hour", "kilowatt hours"), "kW": ("kilowatt", "kilowatts"), "W": ("watt", "watts"), "V": ("volt", "volts"), "kcal": ("calorie", "calories"),
         "kg": ("kilo", "kilos"), "mg": ("milligram", "milligrams"), "g": ("gram", "grams"), "km": ("kilometre", "kilometres"), "cm": ("centimetre", "centimetres"), "mm": ("millimetre", "millimetres"), "m": ("metre", "metres"), "ml": ("millilitre", "millilitres"), "l": ("litre", "litres"), "L": ("litre", "litres"),
         "°F": ("degree Fahrenheit", "degrees Fahrenheit"), "ft": ("foot", "feet"), "lb": ("pound", "pounds"), "lbs": ("pound", "pounds"), "mph": ("mile an hour", "miles an hour")}
_UNIT = re.compile(rf"(?<![\w.,/])(?P<many>\d+(?:[.,]\d+)*) ?(?P<unit>{'|'.join(sorted(map(re.escape, UNITS), key=len, reverse=True))})(?P<power>[²³])?(?![\w/²³])")
FRACTIONS = {"1/2": "a half", "1/3": "a third", "2/3": "two thirds", "1/4": "a quarter", "3/4": "three quarters", "½": "a half", "¼": "a quarter", "¾": "three quarters", "⅓": "a third", "⅔": "two thirds"}
BETWEEN = (("×", "times"), ("·", "times"), ("*", "times"), ("÷", "divided by"), ("≤", "is at most"), ("≥", "is at least"), ("<=", "is at most"), (">=", "is at least"), ("≠", "is not"), ("!=", "is not"), ("≈", "is about"), ("==", "equals"), ("=", "equals"), ("<", "is less than"), (">", "is more than"))
PLAIN_CODE = re.compile(r"[/!]?[\w' -]+(?:[.]\w+)*(?:\+[\w]+)*")  # "/settings", "Ctrl+C", "notes.txt": a word that can be said


def is_all_heard(text: str) -> bool:
    """Whether nothing is lost when it is only heard: no code, table or address in it."""
    inside = [each for each in re.findall(r"(?<!`)`([^`\n]+)`(?!`)", text) if not PLAIN_CODE.fullmatch(each)]
    return "```" not in text and not inside and not re.search(r"https?:|\bwww\.|\w@\w|\|\|", text) and not TABLE.search(text)


def _ago(at: int, how: str, now: float) -> str:
    """What Discord shows in the place of `<t:…>`."""
    if how != "R":
        then = datetime.fromtimestamp(at)
        return then.strftime("%H:%M") if how in ("t", "T") else f"{then:%A} {then.day} {then:%B %Y}" + (f" at {then:%H:%M}" if how in ("", "f", "F") else "")
    far = abs(at - now)
    many, unit = next((round(far / size), name) for size, name in ((86400 * 365, "year"), (86400 * 30, "month"), (86400, "day"), (3600, "hour"), (60, "minute"), (0.5, "second")) if far >= size or size == 0.5)
    return f"{'in ' if at >= now else ''}{many} {unit}{'' if many == 1 else 's'}{'' if at >= now else ' ago'}"


def _address(site: str) -> str:
    return re.sub(r"^www\.", "", site.partition("/")[0].partition("?")[0].partition(":")[0]).replace(".", " dot ")


def _of_discord(text: str, now: float) -> str:
    text = re.sub(r"<t:(\d{1,11})(?::([tTdDfFR]))?>", lambda each: _ago(int(each[1]), each[2] or "", now), text)
    text = re.sub(r"<a?:\w+:\d+>|(?<![\w:]):[a-z][a-z0-9_+-]*:(?![\w:])", "", text)
    text = re.sub(r"<@&\d+>", "a group", re.sub(r"<@!?\d+>", "somebody", re.sub(r"<#\d+>", "a channel", text)))
    return re.sub(r"</([\w -]+):\d+>", r"slash \1", text)


def _links(text: str) -> str:
    text = re.sub(r"!?\[([^\]\n]+)\]\(<?https?:[^)\s]*>?(?: [^)]*)?\)", r"\1", text)
    text = re.sub(r"\b([\w.+-]+)@([\w-]+(?:\.[\w-]+)+)", lambda each: f"{each[1].replace('.', ' dot ')} at {_address(each[2])}", text)

    def said(each: re.Match[str]) -> str:
        end = re.search(r"[.,;:!?)]*$", each["where"])
        return f"{_address(each['where'])}{end[0] if end else ''}"

    return re.sub(r"<?(?:https?://|\b(?=www\.))(?P<where>[^\s<>]+)>?", said, text)


def _code(each: re.Match[str]) -> str:
    said = each[1].strip()
    if not PLAIN_CODE.fullmatch(said):
        return "the code in the text"
    return re.sub(r"^/", "slash ", re.sub(r"^!", "exclamation mark ", said)).replace("_", " ")


def _file(each: re.Match[str]) -> str:
    return each[0].rstrip("/").rpartition("/")[2].replace("_", " ") or "a folder"


def _to(each: re.Match[str], text: str) -> str:
    """ "10-15", but no "5 - 3", no telephone number and no aeroplane."""
    first, second = each[1], (re.match(r"\d+", text[each.end() :]) or [""])[0]
    if "–" not in each[0] and (each[0].count(" ") == 1 or len(first) > 2 and (len(second) > len(first) or float(first.replace(",", ".")) >= int(second or 0))):
        return each[0]
    return f"{first} to "


def _numbers(text: str) -> str:
    """Signs between and behind numbers as words."""
    text = re.sub(r"(?<![\w/.])([1-3]/[2-4])(?![\w/])|[½¼¾⅓⅔]", lambda each: (" and " if each.start() and text[each.start() - 1].isdigit() else "") + FRACTIONS.get(each[0], each[0]), text)
    text = re.sub(r"(?<=\d )and a half cup\b", "and a half cups", re.sub(r"(?<=\d) (?=a half\b|a quarter\b|three quarters\b|a third\b|two thirds\b)", " and ", text))
    text = re.sub(r"(\d{1,2}:\d\d) ?[–-] ?(?=\d{1,2}:\d\d)", r"\1 to ", text)
    text = re.sub(r"(?<![\w.,/:+-])(\d{1,4}(?:[.,]\d+)?)( ?%)? ?[–-] ?(?=\d{1,4}(?:[.,]\d+)?(?![\w-]*-\d|\d|/|:))(?!0\d)", lambda each: _to(each, text), text)
    text = re.sub(r"(?<![\d:/])(\d{1,2}):(\d)(?![\d:])|\b(20\d\d)/(\d\d)\b(?!/)", lambda each: f"{each[1] or each[3]} to {each[2] or each[4]}", text)  # a ratio, and a winter
    text = re.sub(r"(?<!\w)[vV](\d+(?:\.\d+)+)\b", r"version \1", text)
    text = re.sub(r"(?<![\d.,])\d+(?:\.\d+){2,}(?!\d|,\d)", lambda each: each[0].replace(".", " point "), text)
    text = re.sub(r"[~≈](?= ?\d)", "about ", text)
    text = re.sub(r"(\d)['′](\d{1,2})(?:[\"″]|'')", r"\1 foot \2", text)

    def unit(each: re.Match[str]) -> str:
        one, more = UNITS[each["unit"]]
        power = {"²": "square ", "³": "cubic "}.get(each["power"] or "", "")
        return f"{each['many']} {power}{one if each['many'] == '1' else more}"

    text = _UNIT.sub(unit, text)
    text = re.sub(r"(?<=\w)²", " squared", re.sub(r"(?<=\w)³", " cubed", text))
    text = re.sub(r"(?<=\w)\^(?=\d)", " to the power of ", text)
    text = re.sub(r"√ ?(?=\w)", "the square root of ", text)
    for sign, word in BETWEEN:
        text = re.sub(rf"(?<=[\w)]) ?{re.escape(sign)} ?(?=[\w(-])" if len(sign) == 1 and sign not in "*<>=" else rf"(?<=[\w)]) {re.escape(sign)} (?=[\w(-])|(?<=\d){re.escape(sign)}(?=\d)", f" {word} ", text)
    text = re.sub(r"(?<=[\w)]) \+ (?=[\w(])|(?<=\d)\+(?=\d)", " plus ", text)
    text = re.sub(r"(?<=\d) [−–-] (?=\d)|(?<=\d)−(?=\d)", " minus ", text)
    return re.sub(r"(?<=\d)\+(?=\s|$)", " or more", text)


def _words(line: str) -> str:
    """One line in which the letters are Latin."""
    for short, full in SHORT:
        line = re.sub(short, full, line)
    line = re.sub(r"\b(?:[A-Z]\.){2,}", lambda each: each[0].replace(".", ""), line)
    line = re.sub(r"\b(?:[A-Z]\. ){2,}(?=[A-Z])", lambda each: each[0].replace(".", ""), line)  # J. R. R. Tolkien
    line = re.sub(r"(?<![\w:/.])(?:~|\.{1,2})?(?:/[\w.@-]+){2,}/?|(?<!\S)~/[\w./@-]+", _file, line)
    line = re.sub(r"(?<!\S)/(?=[a-z]\w+\b(?!/))", "slash ", line)
    line = re.sub(r"\bC#", "C sharp", re.sub(r"\bC\+\+", "C plus plus", line))
    line = re.sub(r"(?<=[A-Za-z])\+(?=[A-Za-z]\w*\b)", " plus ", line)
    line = re.sub(r"(?<!\w)#(?=\d)", "number ", re.sub(r"(?<!\w)[#@](?=[^\W\d])", "", line))
    line = _numbers(line)
    line = re.sub(r"(?<=[A-Za-z])/(?=[A-Za-z]{2,})", " or ", line)
    line = re.sub(r"(?<=\w)\.(?=[a-z]{2,4}\b(?![.]\w))", " dot ", line)
    line = re.sub(r"(?<=\w)_(?=\w)", " ", line)
    line = re.sub(r"\s&\s", " and ", line)
    return re.sub(r"\b[A-Z]{5,}\b", lambda each: each[0].capitalize() if re.search(r"[AEIOU]", each[0]) else each[0], line)


def readable(text: str, now: float = 0) -> str:
    """The text as it is said. A word stands in the place of a table or of code, also where the code never ends."""
    text = re.sub(r"```.*?(?:```|\Z)", "\nThere is code in the text.\n", TABLE.sub("There is a table in the text.", text), flags=re.S)
    text = _links(_of_discord(text, now or time.time()))
    text = re.sub(r"\|\|.+?\|\|", "something that is hidden in the text", text, flags=re.S)
    text = re.sub(r"~~[^~\n]+~~", "", text)
    lines = []
    for line in text.split("\n"):
        if re.match(r"\s*-# ", line) and re.search(r"\w", re.sub(r"(?m)^\s*-# .*$", "", text)):  # small print is for the eye
            continue
        line = re.sub(r"^\s*(?:-# |#{1,6} |(?:> ?)+)", "", line)
        line = re.sub(r"^\s*(\d{1,2})[.)]\s+(?=\S)", lambda each: f"{ORDER[int(each[1]) - 1] if 1 <= int(each[1]) <= len(ORDER) else 'Number ' + each[1]}: ", line)
        line = re.sub(r"^\s*[-*•‣–]\s+(?:\[[ xX]\]\s+)?", "- ", line)
        line = re.sub(r"(?<!`)`([^`]+)`(?!`)", _code, line)
        line = re.sub(r"(\*{1,3}|__|(?<!\w)_)(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", line)
        line = re.sub(r"^\[\w+: [^\]]+\]\s*", "", line)
        line = SIGNS.sub("", SMILEYS.sub("", re.sub(r"(?<=\w) ?(?:→|⇒|->|=>) ?(?=\w)", " to ", line)))
        line = re.sub(r"[←→↑↓⇒⇐↔]|(?<!\S)[•|\\]+(?!\S)", " ", line)
        if not NEPALI.search(line):
            line = _words(line)
        line = re.sub(r"\s+([.,;:!?।])(?!\S)", r"\1", re.sub(r"[ \t]{2,}", " ", line)).rstrip()
        line = re.sub(r"([,;])(?:\s*[,;])+", r"\1", line)
        lines.append(line if re.search(r"\w", line) else "")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")
