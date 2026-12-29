"""Facts that somebody tells in passing, read without a model: a telephone number, a birthday, a bill and that it is paid."""

import re
from datetime import date
from difflib import SequenceMatcher

from .records import RecordError, parse_day
from .said import _on_date, _plain, number

_WHO = r"(?P<who>(?!(?:my|his|her|their|our|your|the|its|today|tomorrow|what|that|this|it|there|here|who|when|where)\b)[^\W\d_][\w-]*(?: [^\W\d_][\w-]*){0,2})"
_POSSESSIVE = rf"(?:(?P<her>her|his|their)|(?:my )?{_WHO}(?:'s|s'))"
_NUMBER = r"(?P<number>(?:\+|plus )?\d[\d ,-]{5,22}\d)"  # said in one go it is written 9,841,234,567
_PHONE = (re.compile(rf"(?:please )?(?:save |note |add |store )?{_POSSESSIVE} (?:new )?(?:(?:phone|mobile|cell|telephone) )?number(?:,? (?:is|as|now is|is now))?:?,? {_NUMBER}"),
          re.compile(rf"(?:please )?(?:save|note|add|store) {_NUMBER} (?:as|for) (?:(?:my )?{_WHO}(?:'s)?|(?P<her>her|his|their))(?: (?:(?:phone|mobile) )?number)?"))
_BIRTHDAY = re.compile(rf"(?:please )?(?:save |note |remember )?(?:that )?{_POSSESSIVE} birthday(?: is|,)? (?:on )?(?P<day>.+)")
_BILL = (re.compile(r"(?:please )?(?:(?:add|note|save) )?(?:the |my |our |an? )?(?P<what>[a-z][\w-]*(?: [\w-]+){0,2}?) bill(?: (?:of|for|is|over)(?: (?:about|now))? (?P<amount>\d[\d,.]*)(?: (?:rupees|rs|npr))?)?(?:,? (?:and )?(?:it )?is|,)? due (?:on |by )?(?P<day>.+)"),
         re.compile(r"i (?:have|need|must|got) (?:to )?pay (?:the |my |our )?(?P<what>[a-z][\w-]*(?: [\w-]+){0,2}?) bill(?: (?:of|for|over) (?P<amount>\d[\d,.]*)(?: (?:rupees|rs|npr))?)? (?:on|by|until) (?P<day>.+)"))
_PAID = re.compile(r"(?:i(?:'ve| have)? (?:just |already )?paid|we(?:'ve| have)? paid) (?:the |my |our )?(?P<what>[a-z][\w-]*(?: [\w-]+){0,2}?) bill(?: (?:today|now|already|just now))?")


def day_told(text: str, today: date) -> date | None:
    """A day as somebody says it: "January 10th", "the 5th of March", "Friday", "tomorrow"."""
    text = text.strip(" ,.")
    if at := _on_date(f"on {text}", today):
        return date.fromisoformat(at[:10])
    try:
        return parse_day(text, today) if re.fullmatch(r"(?:today|tomorrow|(?:next )?\w+day)", text) else None
    except RecordError:
        return None


def _name(match: re.Match[str]) -> str | None:
    """"" for "her": whoever was spoken of last."""
    if match["her"]:
        return ""
    who = match["who"].strip()
    return " ".join(part[:1].upper() + part[1:] for part in who.split())


def phone(text: str) -> tuple[str, str] | None:
    """Whose number, and the number: "Save Asha's number, 984 123 4567"."""
    for says in _PHONE:
        if match := says.fullmatch(_plain(text)):
            digits = re.sub(r"[ ,-]", "", match["number"].replace("plus ", "+"))
            name = _name(match)
            return (name, digits) if name is not None and 7 <= len(digits.lstrip("+")) <= 15 else None
    return None


def birthday(text: str, today: date) -> tuple[str, date] | None:
    match = _BIRTHDAY.fullmatch(_plain(text))
    if not match or (day := _on_date(f"on {match['day'].strip()}", today)) is None or (name := _name(match)) is None:
        return None
    return name, date.fromisoformat(day[:10])


def bill(text: str, today: date) -> tuple[str, float | None, date] | None:
    """What for, how much when that was said, and by when."""
    if "?" in text or re.match(r"(?:is|are|was|when|what|how|which|does|do|did|has|why|if)\b", _plain(text)):
        return None
    for says in _BILL:
        if (match := says.fullmatch(_plain(text))) and (day := day_told(match["day"], today)):
            amount = float(match["amount"].replace(",", "")) if match["amount"] and re.fullmatch(r"\d+(?:,\d{2,3})*(?:\.\d+)?", match["amount"]) else None
            return None if match["amount"] and amount is None else (f"{match['what'][:1].upper()}{match['what'][1:]} bill", amount, day)
    return None


def paid(text: str) -> str | None:
    match = _PAID.fullmatch(_plain(text))
    return match["what"] if match else None


_COUNT = r"(?P<n>\d{1,3}(?:\.\d)?|an?|another|one|two|three|four|five|six|seven|eight|nine|ten)"
_DRANK = re.compile(rf"i(?:'ve| have)? (?:just |already )?(?:drank|drunk|had) {_COUNT} (?:more )?(?P<unit>glass|cup|bottle)(?:es|s)? of (?P<what>water|coffee|tea|juice|milk)(?: today| just now| now| already)?")
_MOVED = (re.compile(rf"i(?:'ve| have)? (?:just )?(?P<did>ran|run|walked|swam|swum|cycled|biked) {_COUNT} ?(?:km|kms|kilomet(?:er|re)s?)(?: today| this morning| just now)?"),
          re.compile(rf"i (?:just )?went for an? {_COUNT} ?-?(?:km|kms|kilomet(?:er|re)s?) (?P<did>run|walk|swim|bike ride|ride)(?: today| this morning| just now)?"))
_HOW_MUCH = re.compile(r"how (?:much|many (?:glasses|cups|bottles) of) (?P<what>water|coffee|tea|juice|milk) (?:did i (?:drink|have)|have i (?:drunk|had|drank))(?: so far)?(?: today)?(?: so far)?")
_HOW_FAR = re.compile(r"how (?:far|much|many (?:km|kilomet(?:er|re)s)) (?:did i|have i) (?P<did>run|walk|walked|swim|swum|cycle|cycled)(?: so far)?(?: today)?")
EXAMPLE = {"Run": "I ran five kilometres", "Walk": "I walked three kilometres", "Swim": "I swam one kilometre", "Cycling": "I cycled ten kilometres"}
_WAY = {"ran": "Run", "run": "Run", "walked": "Walk", "walk": "Walk", "swam": "Swim", "swum": "Swim", "swim": "Swim"}


def counted(text: str) -> tuple[str, float, str] | None:
    """What, how much, and in what: "I drank two glasses of water", "I ran five kilometres"."""
    plain = _plain(text)
    if match := _DRANK.fullmatch(plain):
        what, unit = match["what"].capitalize(), match["unit"]
    elif match := next(filter(None, (says.fullmatch(plain) for says in _MOVED)), None):
        what, unit = _WAY.get(match["did"], "Cycling"), "kilometre"
    else:
        return None
    count = float(match["n"]) if match["n"][0].isdigit() else 1.0 if match["n"] in ("a", "an", "another") else float(number(match["n"]) or 0)
    return (what, count, unit) if count else None


def how_much(text: str) -> str | None:
    """Of what the sum of today is asked."""
    plain = re.sub(r"\bto day\b", "today", _plain(text).rstrip("?"))  # as it is heard now and then
    if match := _HOW_MUCH.fullmatch(plain):
        return match["what"].capitalize()
    match = _HOW_FAR.fullmatch(plain)
    return _WAY.get(match["did"], "Cycling") if match else None


def units(count: float, unit: str) -> str:
    return f"{count:g} {unit}{'' if count == 1 else 'es' if unit == 'glass' else 's'}"


MY_NAME = "The user's name is "  # how the note begins that keeps it
_IS_MY_NAME = re.compile(r"(?:(?:hi|hello|hey|by the way|and),? )*(?:my (?:full )?name is|my name's) (?P<name>[A-Z][\w'-]+(?: [A-Z][\w'-]+){0,3})[.!]?", re.S)
_WENT = re.compile(r"i(?:'ve| have)? (?:just )?(?:went|been|gone) for an? (?P<did>run|walk|swim|bike ride|ride)(?: today| this morning| this evening| just now)?")


def own_name(text: str) -> str | None:
    """ "My name is Kiran Shrestha." Only what is written like a name: "my name is mud" is none."""
    text = " ".join(text.split())
    match = _IS_MY_NAME.fullmatch(text[:1].lower() + text[1:])
    return match["name"] if match else None


def asks_own_name(text: str) -> bool:
    return bool(re.fullmatch(r"(?:what(?:'s| is) my name|do you (?:know|remember) my name|who am i)", _plain(text).rstrip("?")))


def went(text: str) -> str | None:
    """What was done, when no distance was said."""
    match = _WENT.fullmatch(_plain(text))
    return _WAY.get(match["did"], "Cycling") if match else None


_SPELLED = re.compile(r"(?:(?:no|sorry|actually|wait) )*(?:(?:(?P<whose>my|her|his|their|the) (?:(?:first|last|full) ?)?name(?:'s| is)?|it(?:'s| is)?|that(?:'s| is)?|this is) )?(?:spelled|spelt|written)(?P<as> as)?(?: like this| with)? (?P<letters>[a-z](?:[ -]+[a-z]{1,2}){1,17})")
_CONTACT = re.compile(rf"(?:please )?(?:(?:add|make|create|save|begin) (?:an? )?(?:new )?contact(?: (?:named|called|for|with the name))? {_WHO}|(?:add|save) (?P<who2>[^\W\d_]\S*(?: [^\W\d_]\S*)?) (?:to|in|as) (?:my |a )?(?:new )?contacts?)", re.I)


def spelled(text: str) -> tuple[str, str] | None:
    """Whose name, when that was said, and the name: "her name is spelled S-U-N-I-T-A". Letters are heard right where a name is not."""
    match = _SPELLED.fullmatch(" ".join(re.sub(r"[,.!:;]+", " ", _plain(text)).split()))
    if match is None or len(match["letters"].split("-")) == 1 and " " not in match["letters"] or len(re.findall(r"\b[a-z]\b", match["letters"])) < 2:
        return None
    letters = re.sub(r"[ -]", "", match["letters"]).capitalize()
    return match["whose"] or "", f"s{letters}" if match["as"] else letters  # "spelled S-U-N" is heard as "spelled as U-N": see `put_right`


def put_right(name: str, letters: str) -> str | None:
    """The part of the name that was meant is written as it was spelled. None when no part is anything like it."""
    parts = name.split()
    if letters.startswith("s"):  # it is not known whether there was an S: the name tells
        letters = letters.capitalize() if any(each[:1] in "Ss" for each in parts) else letters[1:]
    alike = [SequenceMatcher(None, each.lower(), letters.lower()).ratio() for each in parts]
    if not alike or max(alike) < 0.4:
        return None
    parts[alike.index(max(alike))] = letters
    return " ".join(parts)


def new_contact(text: str) -> str | None:
    match = _CONTACT.fullmatch(" ".join(text.split()).rstrip(".! "))
    name = (match["who"] or match["who2"]) if match else ""
    return name if name and name[0].isupper() and " and " not in name else None


_CHORES = "water|clean|change|wash|feed|call|visit|check|charge|replace|vacuum|mow|sweep|mop|dust|empty|refill|cut|trim|descale|defrost|service|test|bathe|bath|groom|back up|take out|wipe|oil|rotate|iron"
_EVERY = re.compile(rf"(?:please )?(?:i (?:have|need|want|should|must) (?:to )?|note (?:that i )?)?(?P<what>(?:{_CHORES}) [\w' -]{{2,50}}?) (?:every|once (?:a|every)) (?:(?P<n>other|second|{_COUNT[4:-1]}) )?(?P<unit>day|week|month|year)s?")
_LAST_DONE = re.compile(rf"when did i last (?P<what>(?:{_CHORES}) [\w' -]{{2,50}})|when was the last time (?:that )?i (?P<past>[a-z]+ (?:out |up )?[\w' -]{{2,50}})")
_NEXT_DUE = re.compile(rf"when (?:do i (?:have|need) to|should i|must i|do i) (?P<what>(?:{_CHORES}) [\w' -]{{2,50}}?)(?: again| next| the next time)?")


def chore(text: str) -> tuple[str, str] | None:
    """What comes back every so often: "water the plants every three days". What is for every day is a habit and no chore."""
    match = _EVERY.fullmatch(_plain(text))
    if match is None:
        return None
    n = match["n"] or "1"
    count = 2 if n in ("other", "second") else int(n) if n.isdigit() else number(n) or 0
    every = f"{count}{match['unit'][0]}"
    return (match["what"][:1].upper() + match["what"][1:], every) if count and every != "1d" else None


def about_chore(text: str) -> tuple[str, str] | None:
    """("last" or "next", what): "when did I last water the plants?", "when do I have to water them again?"."""
    plain = _plain(text).rstrip("?")
    if match := _LAST_DONE.fullmatch(plain):
        return "last", match["what"] or match["past"]
    match = _NEXT_DUE.fullmatch(plain)
    return ("next", match["what"]) if match else None


def the_chore(what: str, titles: list[str]) -> str | None:
    """Which of the chores is meant. "Water them" is the one with that verb, when there is one only."""
    small = {"my", "the", "a", "an", "our", "again", "next"}
    said = [each for each in what.lower().split() if each not in small]
    if said[1:] in (["them"], ["it"]):
        fits = [each for each in titles if each.lower().split()[0] == said[0]]
    else:
        fits = [each for each in titles if set(each.lower().split()) - small == set(said)]
    return fits[0] if len(fits) == 1 else None


_MEDICINES = r"paracetamol|ibuprofen|aspirin|cetirizine|antibiotics?|omeprazole|pantoprazole|metformin|loratadine|naproxen|cetamol|flexon|vitamin [a-z]\d*|vitamins?|painkillers?|cough syrup|antacids?"
_TOOK = re.compile(rf"i(?:'ve| have)? (?:just |already )?(?:took|taken|had) (?:(?P<n>{_COUNT[4:-1]}) |my |the |some )?(?:more )?(?P<what>[a-z][\w -]*?)(?: (?:tablet|pill|capsule)s?)?(?: (?:today|now|just now|this morning))?")
_DOSE = re.compile(rf"when did i (?:last )?(?:take|have) (?:(?:an?|my|the|some) )?(?P<what>[a-z][\w -]*?)(?: (?:tablet|pill)s?)?(?: last)?")


def _medicine(what: str, kept: set[str]) -> str | None:
    for name in (what, what.removesuffix("s")):
        if name in kept or re.fullmatch(_MEDICINES, name):
            return name[:1].upper() + name[1:]
    return None


def took(text: str, kept: set[str]) -> tuple[str, float] | None:
    """A medicine that is known, or on record here, and how many: "I took two paracetamols"."""
    match = _TOOK.fullmatch(_plain(text))
    if match is None or (what := _medicine(match["what"], kept)) is None:
        return None
    n = match["n"] or "1"
    return what, float(n) if n[0].isdigit() else 1.0 if n in ("a", "an", "another") else float(number(n) or 1)


def last_dose(text: str, kept: set[str]) -> str | None:
    match = _DOSE.fullmatch(_plain(text).rstrip("?"))
    return _medicine(match["what"], kept) if match else None
