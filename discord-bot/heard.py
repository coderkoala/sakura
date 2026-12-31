"""What she writes, as somebody would say it: no emoji, no address, no code, and signs as words. The numbers in a Nepali sentence stay as they are, because another voice says those."""

import re
import time
import unicodedata
from datetime import datetime

TABLE = re.compile(r"(?m)^[ \t]*\|.+\n[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t:|-]*)?(?:\n[ \t]*\|.*)*|^.+\|.+\n[ \t]*:?-+:?[ \t]*\|[ \t:|-]*(?:\n.*\|.*)*")
NEPALI = re.compile(r"[\u0900-\u097f]")
SIGNS = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u25A0-\u25FF\uFE0F\u200B\u200D\u20E3©®™]")
SMILEYS = re.compile(r"¯\S*\(ツ\)\S*¯|(?<!\S)(?:[:;=8xX]['’]?-?[()DPpOo3|/\\*]+|<3+|\^_?\^|[xX]D+|[-o>]_+[-o<]|[(]:)(?![\w\d])")
ORDER = ("First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth")
SHORT = (  # written short, and said in full. The point behind it would end the sentence
    (r"\be\.? ?g\.", "for example"), (r"\bi\.? ?e\.", "that is"), (r"\betc\.(?=\s+[a-z(])", "and so on"), (r"\betc\b\.?", "and so on."), (r"\bz\. ?B\.", "zum Beispiel"), (r"\busw\.", "und so weiter"), (r"\bapprox\.", "about"), (r"\bvs\b\.?", "versus"),
    (r"\bDr\.(?= ?[A-ZÄÖÜ])", "Doctor"), (r"\bProf\.", "Professor"), (r"\b(Mr|Mrs|Ms)\.", r"\1"), (r"\b(?:No|Nr)\. ?(?=\d)", "number "), (r"\bp\. ?(?=\d)", "page "),
    (r"(?<=\d) ?a\.m\.", " AM"), (r"(?<=\d) ?p\.m\.", " PM"), (r"\bw/o\b", "without"), (r"\bw/(?=\s)", "with"), (r"\b[Nn]os\. ?(?=\d)", "numbers "), (r"\bpp\. ?(?=\d)", "pages "), (r"\b[Vv]ol\. ?(?=\d)", "volume "), (r"\b[Cc]h\. ?(?=\d)", "chapter "), (r"\b[Ff]ig\. ?(?=\d)", "figure "),
    (r"\bSt\. (?=[A-Z])", "Saint "), (r"\bMt\. (?=[A-Z])", "Mount "), (r"(?<=\d) ?ft\.(?= [a-z])", " feet"), (r"\b(Jr|Sr)\.(?= [a-z])", r"\1"), (r"(?:\b[Ss]ection )?§§? ?(?=\d)", "section "),
    (r"\bidk\b", "I do not know"), (r"\btbh\b", "to be honest"), (r"\bbrb\b", "be right back"), (r"\bbtw\b", "by the way"), (r"\b[Ii][Mm][Hh]?[Oo]\b", "in my opinion"), (r"\bafaik\b", "as far as I know"),
    (r"\band/or\b", "and or"), (r"\b24/7\b", "24 7"),
)
UNITS = {"km/h": ("kilometre an hour", "kilometres an hour"), "m/s": ("metre a second", "metres a second"), "kWh": ("kilowatt hour", "kilowatt hours"), "kW": ("kilowatt", "kilowatts"), "W": ("watt", "watts"), "V": ("volt", "volts"), "kcal": ("calorie", "calories"),
         "kg": ("kilo", "kilos"), "mg": ("milligram", "milligrams"), "g": ("gram", "grams"), "km": ("kilometre", "kilometres"), "cm": ("centimetre", "centimetres"), "mm": ("millimetre", "millimetres"), "m": ("metre", "metres"), "ml": ("millilitre", "millilitres"), "l": ("litre", "litres"), "L": ("litre", "litres"),
         "°F": ("degree Fahrenheit", "degrees Fahrenheit"), "ft": ("foot", "feet"), "tsp": ("teaspoon", "teaspoons"), "tbsp": ("tablespoon", "tablespoons"), "mins": ("minute", "minutes"), "hrs": ("hour", "hours"), "oz": ("ounce", "ounces"), "lb": ("pound", "pounds"), "lbs": ("pound", "pounds"), "mph": ("mile an hour", "miles an hour")}
_UNIT = re.compile(rf"(?<![\w.,/])(?P<many>\d+(?:[.,]\d+)*) ?(?P<unit>{'|'.join(sorted(map(re.escape, UNITS), key=len, reverse=True))})(?P<power>[²³])?(?![\w/²³])")
FRACTIONS = {"1/2": "a half", "1/3": "a third", "2/3": "two thirds", "1/4": "a quarter", "3/4": "three quarters", "½": "a half", "¼": "a quarter", "¾": "three quarters", "⅓": "a third", "⅔": "two thirds"}
BETWEEN = (("×", "times"), ("·", "times"), ("*", "times"), ("÷", "divided by"), ("≤", "is at most"), ("≥", "is at least"), ("<=", "is at most"), (">=", "is at least"), ("≠", "is not"), ("!=", "is not"), ("≈", "is about"), ("==", "equals"), ("=", "equals"), ("<", "is less than"), (">", "is more than"))
BARE = r"(?:[A-Za-z0-9-]+\.)+(?:com|org|net|io|dev|info|edu|gov|app|ai|me|tv|np|de|uk|fr|eu)(?:/[^\s<>]*[^\s<>.,;:!?)]|/)"  # an address without https, but with a path
PLAIN_CODE = re.compile(r"[/!]?[\w' -]+(?:[.]\w+)*(?:\+[\w]+)*")  # "/settings", "Ctrl+C", "notes.txt": a word that can be said


def is_all_heard(text: str) -> bool:
    """Whether nothing is lost when it is only heard: no code, table or address in it."""
    inside = [each for each in re.findall(r"(?<!`)`([^`\n]+)`(?!`)", text) if not PLAIN_CODE.fullmatch(each)]
    return "```" not in text and not inside and not re.search(r"https?:|\bwww\.|\w@\w|\|\||(?<![\w@/.-])" + BARE, text) and not TABLE.search(text)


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


MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
MONEY = {"$": "dollars", "€": "euros", "£": "pounds", "₹": "rupees", "Rs": "rupees", "NPR": "rupees"}
RAISED = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
NOUNS = re.compile(rf"(?:(?<=[:,])|(?<=\band)|(?<=\bor)|(?<=\bof)|(?<=\bwith)|(?<=\bsome)|(?<=\ba)|(?<=\ban)|(?<=\bthe)) ?(?P<signs>(?:{SIGNS.pattern})+)(?=(?: ?,| ?(?:and|or)\b|[.!?]*\s*$))", re.M)


def _picture(each: re.Match[str]) -> str:
    """An emoji that stands where a word belongs: "I want 🍕 and 🍜". Faces and hearts are no words, and one behind a comma at the end is only a decoration."""
    first = next((sign for sign in each["signs"] if ord(sign) > 0x2000 and sign not in "\ufe0f\u200b\u200d"), "")
    name = unicodedata.name(first, "").lower() if first else ""
    if not name or re.search(r"\b(?:face|heart|hand|sign|mark|star|sparkles|symbol|square|circle|button|arrow|modifier|indicator|person)\b", name):
        return each[0]
    return f" {name}"


def _date(each: re.Match[str]) -> str:
    """ "31/12/2026" and "31.12.2026": the day comes first, unless that cannot be."""
    day, month, year = int(each["day"]), int(each["month"]), each["year"]
    if month > 12 >= day:
        day, month = month, day
    return f"{day} {MONTHS[month - 1]} {year if len(year) == 4 else '20' + year}" if 1 <= month <= 12 and 1 <= day <= 31 else each[0]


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

    text = re.sub(r"<?(?:https?://|\b(?=www\.))(?P<where>[^\s<>]+)>?", said, text)
    return re.sub(rf"(?<![\w@/.-])(?P<where>{BARE})", said, text)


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
    text = re.sub(r"(?<![\d./])(?P<day>\d{1,2})(?P<dot>[./])(?P<month>\d{1,2})(?P=dot)(?P<year>20\d\d|19\d\d|(?<=/)\d\d)(?![\d/]|\.\d)", _date, text)
    text = re.sub(r"(?P<sign>[$€£₹]|\b(?:Rs\.?|NPR)) ?(?P<many>\d[\d,]*(?:\.\d+)?) ?(?P<how>thousand|million|billion|lakh|crore)\b", lambda each: f"{each['many']} {each['how']} {MONEY[each['sign'].rstrip('.')]}", text)
    text = re.sub(r"\b(\d{1,2}) ?h ?(\d{1,2}) ?(?:min(?:utes|s)?|m)?\b(?![.:]\d)", lambda each: f"{each[1]} hour{'' if each[1] == '1' else 's'} {int(each[2])} minutes", text)
    text = re.sub(rf"(?<=\d )({'|'.join(each[:3] for each in MONTHS)}|Sept)\b\.?(?! \w+ \d{{4}}\b)", lambda each: next(full for full in MONTHS if full.startswith(each[1][:3])), text)
    text = re.sub(r"(?<![\w.,])(\d+)x\b(?= [a-z])", r"\1 times", text)
    text = re.sub(r"(?<![\d/])50/50(?![\d/])", "fifty fifty", text)
    text = re.sub(r"(?<=\d)°(?![CFK\w])", " degrees", text)
    text = re.sub(r"(?<=\d\.\d):(?=\d{2,5}\b)", " port ", re.sub(r"(?<=\.\d\d):(?=\d{2,5}\b)", " port ", text))
    text = re.sub(r"(?<![\w./])(\d{1,2}(?:\.\d)?)/(5|10|100)(?![\w/]|\.\d)", lambda each: f"{each[1]} out of {each[2]}" if 1 < float(each[1]) <= int(each[2]) else each[0], text)
    text = re.sub(r"(?<=\d [AP]M) ?[–-] ?(?=\d)", " to ", text)
    text = re.sub(r"(?<=\d)([⁻]?[⁰¹⁴⁵⁶⁷⁸⁹]|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]{2,})", lambda each: "^" + each[1].translate(RAISED), text)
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
    text = re.sub(r"(?<=[a-z] )(tsp|tbsp)\b", lambda each: UNITS[each[1]][0], text)
    text = re.sub(r"(?<=\w)²", " squared", re.sub(r"(?<=\w)³", " cubed", text))
    text = re.sub(r"(?<=\w)\^(?=-?\d)", " to the power of ", text)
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
    line = re.sub(r"\s&{1,2}\s", " and ", line)
    return re.sub(r"\b[A-Z]{5,}\b", lambda each: each[0].capitalize() if re.search(r"[AEIOU]", each[0]) else each[0], line)


def readable(text: str, now: float = 0) -> str:
    """The text as it is said. A word stands in the place of a table or of code, also where the code never ends."""
    text = re.sub(r"```.*?(?:```|\Z)", "\nThere is code in the text.\n", TABLE.sub("There is a table in the text.", text), flags=re.S)
    text = re.sub("[\U0001d400-\U0001d7ff\uff01-\uff5e]+", lambda each: unicodedata.normalize("NFKC", each[0]), text)  # letters in costume
    text = re.sub(r"\\(?=[*_~|`>#\\-])", "", text)  # what kept a star from being a sign
    text = _links(_of_discord(text, now or time.time()))
    text = re.sub(r"\|\|.+?\|\|", "something that is hidden in the text", text, flags=re.S)
    text = re.sub(r"~~[^~\n]+~~", "", text)
    lines = []
    for line in text.split("\n"):
        if re.match(r"\s*-# ", line) and re.search(r"\w", re.sub(r"(?m)^\s*-# .*$", "", text)):  # small print is for the eye
            continue
        before, line = line, re.sub(r"^\s*(?:-# |#{1,6} |(?:> ?)+)", "", line)
        line = re.sub(r"^\s*(\d{1,2})[.)]\s+(?=\S)", lambda each: f"{ORDER[int(each[1]) - 1] if 1 <= int(each[1]) <= len(ORDER) else 'Number ' + each[1]}: ", line)
        line = re.sub(r"^\s*[-*•‣–]\s+(?:\[[ xX]\]\s+)?", "- ", line)
        line = re.sub(r"(?<!`)`([^`]+)`(?!`)", _code, line)
        line = re.sub(r"(\*{1,3}|__|(?<!\w)_)(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", line)
        line = re.sub(r"^\[\w+: [^\]]+\]\s*", "", line)
        line = re.sub(r"(?<=\d) ?(?:★|⭐\uFE0F?)(?= \w)", " star", NOUNS.sub(_picture, line))
        line = re.sub(r"\b[A-Za-z]:(?:\\[\w .-]+)*\\([\w.-]+)", r"\1", line)
        line = SIGNS.sub("", SMILEYS.sub("", re.sub(r"(?<=\w) ?(?:→|⇒|->|=>) ?(?=\w)", " to ", line)))
        line = re.sub(r"[←→↑↓⇒⇐↔]|(?<!\S)[•|\\]+(?!\S)", " ", line)
        line = re.sub(r"रु\.? ?([\d०-९][\d०-९,]*)", r"\1 रुपैयाँ", line)
        if len(re.findall(r"[A-Za-z]+", line)) > len(re.findall(r"[\u0900-\u097f]+", line)) or not NEPALI.search(line):  # "आशा pays Rs. 500" is an English line
            line = _words(line)
        line = re.sub(r"\s+([.,;:!?।])(?!\S)", r"\1", re.sub(r"[ \t]{2,}", " ", line)).rstrip()
        line = re.sub(r"([,;])(?:\s*[,;])+", r"\1", line)
        line = re.sub(r":(?:,| and| or)*(?=[.!?]|$)|(?<=:),", lambda each: "." if each[0] != "," and each.end() == len(line) else "", line) if SIGNS.search(before) else line
        lines.append(line if re.search(r"\w", line) else "")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")


_LETTERS = dict(zip("अआइईउऊऋएऐओऔकखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह", "a a i i u u ri e ai o au k kh g gh ng ch chh j jh ny t th d dh n t th d dh n p ph b bh m y r l w sh sh s h".split()))
_VOWELS = dict(zip("ािीुूृेैोौ", "a i i u u ri e ai o au".split()))


def in_latin(text: str) -> str:
    """Nepali words as an English voice can say them: आशा is Asha. For a computer on which only the English voice is installed."""
    def word(found: re.Match[str]) -> str:
        out, bare = [], False  # `bare`: the last consonant has no vowel yet
        for sign in found[0].replace("क्ष", "\ue000").replace("ज्ञ", "\ue001"):
            if sign in _VOWELS:
                out, bare = [*out, _VOWELS[sign]], False
            elif sign == "्":
                bare = False
            elif sign in "\ue000\ue001" or sign in _LETTERS:
                out, bare = [*out, *(["a"] if bare else []), {"\ue000": "ksh", "\ue001": "gy"}.get(sign) or _LETTERS[sign]], sign > "औ"
            elif sign in "ंँ":
                out, bare = [*out, *(["a"] if bare else []), "n"], False
            elif "०" <= sign <= "९":
                out, bare = [*out, str(ord(sign) - ord("०"))], False
        return "".join([*out, *(["a"] if bare and len(out) == 1 else [])]).capitalize()

    return re.sub(r"[\u0900-\u0963\u0966-\u097f]+", word, text).replace("।", ".")
