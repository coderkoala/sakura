"""Facts that somebody tells in passing, read without a model: a telephone number, a birthday, a bill and that it is paid."""

import calendar
import re
from datetime import date, datetime, time, timedelta
from difflib import SequenceMatcher

from .later import Pattern
from .records import RecordError, parse_day
from .said import _on_date, _plain, figure, moves, number

_WHO = r"(?P<who>(?!(?:my|his|her|their|our|your|the|its|today|tomorrow|what|that|this|it|there|here|who|when|where)\b)[^\W\d_][\w-]*(?: [^\W\d_][\w-]*){0,2})"
_POSSESSIVE = rf"(?:(?P<her>her|his|their)|(?:my )?{_WHO}(?:'s|s'))"
_NUMBER = r"(?P<number>(?:\+|plus )?\d[\d ,-]{5,22}\d)"  # said in one go it is written 9,841,234,567
_PHONE = (Pattern(rf"(?:please )?(?:save |note |add |store )?{_POSSESSIVE} (?:new )?(?:(?:phone|mobile|cell|telephone) )?number(?:,? (?:is|as|now is|is now))?:?,? {_NUMBER}"),
          Pattern(rf"(?:please )?(?:save|note|add|store) (?P<her>(?!))?{_WHO},? (?:(?:with )?(?:the )?)?(?:(?:phone|mobile|cell|telephone)(?: number)?|number):?,? {_NUMBER}"),
          Pattern(rf"(?:please )?(?:save|note|add|store) {_NUMBER} (?:as|for) (?:(?:my )?{_WHO}(?:'s)?|(?P<her>her|his|their))(?: (?:(?:phone|mobile) )?number)?"))
_BIRTHDAY = Pattern(rf"(?:please )?(?:save |note |remember )?(?:that )?{_POSSESSIVE} birthday(?: is|,)? (?:on )?(?P<day>.+)")
_BILL = (Pattern(r"(?:please )?(?:(?:add|note|save) )?(?:the |my |our |an? )?(?P<what>[a-z][\w-]*(?: [\w-]+){0,2}?) bill(?: (?:of|for|is|over)(?: (?:about|now))? (?P<amount>\d[\d,.]*)(?: (?:rupees|rs|npr))?)?(?:,? (?:and )?(?:it )?is|,)? due (?:on |by )?(?P<day>.+)"),
         Pattern(r"i (?:have|need|must|got) (?:to )?pay (?:the |my |our )?(?P<what>[a-z][\w-]*(?: [\w-]+){0,2}?) bill(?: (?:of|for|over) (?P<amount>\d[\d,.]*)(?: (?:rupees|rs|npr))?)? (?:on|by|until) (?P<day>.+)"))
_PAID = Pattern(r"(?:i(?:'ve| have)? (?:just |already )?paid|we(?:'ve| have)? paid) (?:the |my |our )?(?P<what>[a-z][\w-]*(?: [\w-]+){0,2}?) bill(?: (?:today|now|already|just now))?")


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
    """Whose number, and the number: "Save Asha's number, 984 123 4567", or "Add Asha to my contacts, her number is 984 123 4567"."""
    if (both := re.fullmatch(r"(?P<new>.+?)(?:,|\.| and| with)+ (?:(?:his|her|their|the)(?: (?:phone|mobile))? number(?:'s| is)?:? )?(?P<number>\+?\d[\d ,-]{5,22}\d)", " ".join(text.split()).rstrip(".! "), re.I)) and (name := new_contact(both["new"])):
        text = f"{name}'s number is {both['number']}"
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


_FOR = r"(?:a |an |the |my |our )?(?:new )?(?P<{}>[^\d,]+?)"
SAVE_UP = Pattern(rf"(?:please )?(?:i(?:'d like| would like| want| need| have)|help me|let me|we want) to save(?: up)? (?P<n>.+?) for {_FOR.format('what')}(?: (?:by|until|till) (?P<day>[\w ]+))?", re.I)
ASIDE = Pattern(rf"i(?:'ve| have)?(?: just)? (?:(?:put|set) (?:aside )?(?P<n>.+?)(?: (?:aside|away))? (?:for|towards) {_FOR.format('what')}|saved (?:another )?(?P<n2>.+?) (?:for|towards) {_FOR.format('what2')})", re.I)
SAVED = Pattern(rf"(?:how much (?:have i|did i|do i have) (?:saved|put aside)(?: up)?(?: so far)? for|how far am i (?:with|on) (?:saving for )?|how much (?:is missing|do i still need|is left to save) for) ?{_FOR.format('what')}(?: so far| already)?", re.I)


def _rupees(said: str) -> int | None:
    return number(re.sub(r"^(?:another |rs\.? ?|npr )|(?: more)? (?:nepali )?(?:rupees|rs|npr)$", "", said.strip(), flags=re.I))


def save_up(text: str, today: date) -> tuple[str, int, date | None] | None:
    """ "I want to save 50000 rupees for a new laptop by June": what for, how much, and the day. "By June" is its last day, and she says which one that is."""
    if not (match := SAVE_UP.fullmatch(_plain(text))) or not (amount := _rupees(match["n"])):
        return None
    if not match["day"]:
        return match["what"], amount, None
    if month := next((at for at, name in enumerate(calendar.month_name) if at and name.lower() == match["day"].lower()), 0):
        year = today.year + (month < today.month)
        return match["what"], amount, date(year, month, calendar.monthrange(year, month)[1])
    day = day_told(match["day"], today)
    return (match["what"], amount, day) if day and day > today else None


def put_aside(text: str) -> tuple[str, int] | None:
    match = ASIDE.fullmatch(_plain(text))
    amount = _rupees(match["n"] or match["n2"]) if match else None
    return (match["what"] or match["what2"], amount) if match and amount else None


def asks_saved(text: str) -> str:
    match = SAVED.fullmatch(_plain(text).rstrip(" ?"))
    return match["what"] if match else ""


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
_DRANK = Pattern(rf"i(?:'ve| have)? (?:just |already )?(?:drank|drunk|had) {_COUNT} (?:more )?(?P<unit>glass|cup|bottle)(?:es|s)? of (?P<what>water|coffee|tea|juice|milk)(?: today| just now| now| already)?")
_MOVED = (Pattern(rf"i(?:'ve| have)? (?:just )?(?P<did>ran|run|walked|swam|swum|cycled|biked) {_COUNT} ?(?:km|kms|kilomet(?:er|re)s?)(?: today| this morning| just now)?"),
          Pattern(rf"i (?:just )?went for an? {_COUNT} ?-?(?:km|kms|kilomet(?:er|re)s?) (?P<did>run|walk|swim|bike ride|ride)(?: today| this morning| just now)?"))
_STEPS = Pattern(r"i(?:'ve| have)? (?:just |already )?(?:walked|did|done|took|made|taken) (?:about |around )?(?P<n>\d{1,3}(?:,\d{3})|\d{3,6}|[a-z]+(?: [a-z]+)? thousand(?: [a-z]+ hundred)?) steps(?: today)?")  # "so far" may be the sum of the day: that is for the model
_HOW_MUCH = Pattern(r"how (?:much|many (?:glasses|cups|bottles) of) (?P<what>water|coffee|tea|juice|milk) (?:did i (?:drink|have)|have i (?:drunk|had|drank))(?: so far)?(?: today)?(?: so far)?")
_HOW_FAR = Pattern(r"how (?:far|much|many (?:km|kilomet(?:er|re)s)) (?:did i|have i) (?P<did>run|walk|walked|swim|swum|cycle|cycled)(?: so far)?(?: today)?")
EXAMPLE = {"Run": "I ran five kilometres", "Walk": "I walked three kilometres", "Swim": "I swam one kilometre", "Cycling": "I cycled ten kilometres"}
_WAY = {"ran": "Run", "run": "Run", "walked": "Walk", "walk": "Walk", "swam": "Swim", "swum": "Swim", "swim": "Swim"}


_MOVES = r"push[- ]?ups?|press[- ]?ups?|pull[- ]?ups?|sit[- ]?ups?|squats?|burpees?|lunges?|crunch(?:es)?|jumping jacks?"
_DID = Pattern(rf"i(?:'ve| have)? (?:just |already )?(?:did|done|made|managed) {_COUNT} (?P<did>{_MOVES})(?: today| this morning| this evening| just now)?")
_HOW_MANY_MOVES = Pattern(rf"how many (?P<what>{_MOVES}) (?:did i do|have i done|did i manage)(?: so far)?(?: (?P<when>today|this week|this month))?")


def move(said: str) -> str:
    """The name of an exercise, one way for each way to write it: "pushups" is "push-up"."""
    one = "crunch" if said.startswith("crunch") else said.removesuffix("s")
    return re.sub(r"^(push|press|pull|sit)[- ]?up$", r"\1-up", one)


def moves_done(text: str) -> tuple[str, str] | None:
    """Which exercise is asked for, and since when."""
    match = _HOW_MANY_MOVES.fullmatch(_plain(text).rstrip("?"))
    return (move(match["what"]), match["when"] or "today") if match else None


def counted(text: str) -> tuple[str, float, str] | None:
    """What, how much, and in what: "I drank two glasses of water", "I ran five kilometres"."""
    plain = _plain(text)
    if match := _STEPS.fullmatch(plain):
        steps = match["n"].replace(",", "")
        return ("Steps", float(count), "step") if (count := int(steps) if steps.isdigit() else number(steps)) else None
    if match := _DRANK.fullmatch(plain):
        what, unit = match["what"].capitalize(), match["unit"]
    elif match := _DID.fullmatch(plain):
        unit = move(match["did"])
        what = units(2, unit).split(" ", 1)[1].capitalize()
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
    return f"{count:g} {unit}{'' if count == 1 else 'es' if unit in ('glass', 'crunch') else 's'}"


MY_NAME = "The user's name is "  # how the note begins that keeps it
_IS_MY_NAME = Pattern(r"(?:(?:hi|hello|hey|by the way|and),? )*(?:my (?:full )?name is|my name's) (?P<name>[A-Z][\w'-]+(?: [A-Z][\w'-]+){0,3})[.!]?", re.S)
_HABIT = Pattern(r"i(?:'ve| have)? (?:just |already )?(?P<did>meditated|exercised|worked out|stretched|journaled|did (?:my |some )?(?:yoga|exercises?|meditation|stretching|a workout|my workout))(?: today| this morning| this evening| tonight| just now| again)*")
_HABITS = {"meditated": "Meditation", "exercised": "Exercise", "worked out": "Workout", "stretched": "Stretching", "journaled": "Journal"}
_HOW_OFTEN = Pattern(r"how (?:often|many times) (?:did i|have i) (?P<do>[a-z]+(?: (?:out|yoga|my exercises))?) (?P<when>this week|this month|last week)")
_DO = {"meditate": "Meditation", "meditated": "Meditation", "exercise": "Exercise", "exercised": "Exercise", "work out": "Workout", "worked out": "Workout", "stretch": "Stretching", "stretched": "Stretching", "journal": "Journal", "do yoga": "Yoga", "done yoga": "Yoga",
       "run": "Run", "walk": "Walk", "walked": "Walk", "swim": "Swim", "swum": "Swim"}
_MAIL = Pattern(rf"(?:please )?(?:save |note |add )?{_POSSESSIVE} (?:new )?(?:e-?mail|mail)(?: address)?(?:,? is|:|,)? (?P<mail>[^ @]+@[^ @]+\.[a-z]{{2,10}}|[a-z0-9][a-z0-9 ]*? at [a-z0-9-]+(?: dot [a-z0-9]+){{1,3}})")


def habit(text: str) -> str | None:
    """What was done, as the title of a habit: "I meditated today"."""
    if not (match := _HABIT.fullmatch(_plain(text))):
        return None
    done = re.sub(r"^did (?:my |some |a )?", "", match["did"])
    return _HABITS.get(done) or {"exercises": "Exercise", "exercise": "Exercise"}.get(done, done.capitalize())


def how_often(text: str) -> tuple[str, str] | None:
    """Of which habit it is asked, and for when."""
    match = _HOW_OFTEN.fullmatch(_plain(text).rstrip("?"))
    return (name, match["when"]) if match and (name := _DO.get(match["do"])) else None


def mail(text: str) -> tuple[str, str] | None:
    """Whose mail address, and the address, also when it is spoken: "hari at example dot org"."""
    match = _MAIL.fullmatch(_plain(text))
    if not match or (name := _name(match)) is None:
        return None
    address = match["mail"] if "@" in match["mail"] else re.sub(r" ", "", match["mail"].replace(" dot ", ".").replace(" at ", "@", 1))
    return (name, address) if re.fullmatch(r"[a-z0-9][\w.+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)+", address) else None


_WENT = Pattern(r"i(?:'ve| have)? (?:just )?(?:went|been|gone) for an? (?P<did>run|walk|swim|bike ride|ride)(?: today| this morning| this evening| just now)?")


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


_SPELLED = Pattern(r"(?:(?:no|sorry|actually|wait) )*(?:(?:(?P<whose>my|her|his|their|the) (?:(?:first|last|full) ?)?name(?:'s| is)?|it(?:'s| is)?|that(?:'s| is)?|this is) )?(?:spelled|spelt|written)(?P<as> as)?(?: like this| with)? (?P<letters>[a-z](?:[ -]+[a-z]{1,2}){1,17})")
_CONTACT = Pattern(rf"(?:please )?(?:(?:add|make|create|save|begin) (?:an? )?(?:new )?contact(?: (?:named|called|for|with the name))? {_WHO}|(?:add|save) (?P<who2>[^\W\d_]\S*(?: [^\W\d_]\S*)?) (?:to|in|as) (?:my |a )?(?:new )?contacts?)", re.I)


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


_FIGURE = Pattern(r"(?:please )?(?:remember|keep|save|note) (?:the |a |this |my )?(?:figure|character)(?: called| named)? (?P<name>[^\W\d_][\w-]*(?: [A-Z][\w-]*)?)(?::|,| is| looks like| as)+ (?:(?:it|he|she) (?:is|looks like) )?(?P<looks>.{12,900})", re.I)


_FIGURE_CALLED = Pattern(r"(?:please )?(?:i (?:want|need|would like|'d like)|make|create|keep|remember|let'?s (?:make|have)) (?:me )?(?:a|this|my) (?:new |own )?(?:figure|character)(?: for (?:my |the )?(?:pictures|drawings|stories))?(?:,|:| that is| who is|\.)+ (?P<looks>.{12,900}?)(?:[.,;] (?:and )?| and )(?:call|name) (?:him|her|it|them) (?P<name>[^\W\d_][\w-]*(?: [A-Z][\w-]*)?)", re.I)


def made_up(text: str) -> tuple[str, str] | None:
    """ "Remember the figure Tiko: a small round teal robot with one orange eye": the name, and what it looks like."""
    plain = " ".join(text.split()).rstrip(".! ")
    match = _FIGURE.fullmatch(plain) or _FIGURE_CALLED.fullmatch(plain)
    return (match["name"][:1].upper() + match["name"][1:], match["looks"]) if match and len(match["looks"].split()) >= 3 else None


_CHORES = "go to|water|clean|change|wash|feed|call|visit|check|charge|replace|vacuum|mow|sweep|mop|dust|empty|refill|cut|trim|descale|defrost|service|test|bathe|bath|groom|back up|take out|wipe|oil|rotate|iron"
_EVERY = Pattern(rf"(?:please )?(?:i (?:have|need|want|should|must) (?:to )?|note (?:that i )?)?(?P<what>(?:{_CHORES}) [\w' -]{{2,50}}?) (?:every|once (?:a|every)) (?:(?P<n>other|second|{_COUNT[4:-1]}) )?(?P<unit>day|week|month|year)s?")
_LAST_DONE = Pattern(rf"when did i last (?P<what>(?:{_CHORES}) [\w' -]{{2,50}})|when was the last time (?:that )?i (?P<past>[a-z]+ (?:out |up )?[\w' -]{{2,50}})")
_NEXT_DUE = Pattern(rf"when (?:do i (?:have|need) to|should i|must i|do i) (?P<what>(?:{_CHORES}) [\w' -]{{2,50}}?)(?: again| next| the next time)?")


def chore(text: str) -> tuple[str, str] | None:
    """What comes back every so often: "water the plants every three days". What is for every day is a habit and no chore."""
    match = _EVERY.fullmatch(_plain(text))
    if match is None:
        return None
    n = match["n"] or "1"
    count = 2 if n in ("other", "second") else int(n) if n.isdigit() else number(n) or 0
    every = f"{count}{match['unit'][0]}"
    return (match["what"][:1].upper() + match["what"][1:], every) if count and every != "1d" else None


_TOUCH = {"called": "call", "phoned": "call", "rang": "call", "visited": "visit", "texted": "text", "messaged": "text", "emailed": "email"}
_IN_TOUCH = Pattern(rf"i(?:'ve| have)?(?P<just> just)? (?P<did>{'|'.join(_TOUCH)}) (?P<who>(?:my |the )?[^\W\d_][\w'-]*(?: [^\W\d_][\w'-]*)??)(?P<day> today| just now| this (?:morning|afternoon|evening)| tonight| yesterday(?: (?:morning|afternoon|evening))?| last night)?", re.I)


def in_touch(text: str) -> tuple[str, str, bool] | None:
    """ "I called my mother today": what was done, as "Call my mother", in the past for telling it, and whether it was yesterday. With no day and no "just" it may be the begin of a story."""
    went = re.fullmatch(r"i(?:'ve| have)?(?P<just> just)? (?:went|was|been) (?P<where>(?:to|at) (?:the )?[a-z]+(?: [a-z]+)?)(?P<day> today| this (?:morning|afternoon|evening)| yesterday)", text.strip().rstrip(".!").replace("’", "'"), re.I)
    if went and re.fullmatch(r"(?:to|at) (?:the )?(?:gym|pool|dentist|doctor|hairdresser|barber|temple|library|church|market|sauna|yoga(?: class)?|swimming pool)", went["where"], re.I):
        where = re.sub(r"^at ", "to ", went["where"].lower())
        return f"Go {where}", f"went {where}", "yesterday" in went["day"].lower()
    match = _IN_TOUCH.fullmatch(text.strip().rstrip(".!").replace("’", "'"))
    if not match or not (match["day"] or match["just"]) or re.fullmatch(r"(?:it|him|her|them|you|off|out|back|in|for|the|my|a|an|to|about|around|on|at|by|into|with|from|one|some|every\w*|no\w*)(?: .*)?|.* (?:twice|once|again|back|up|off|out|about|and|to|at|in|for|a|an|the|but|because)", re.sub(r"^my |^the ", "", match["who"].lower())):
        return None
    return f"{_TOUCH[match['did'].lower()].capitalize()} {match['who']}", f"{match['did'].lower()} {match['who']}", bool(re.search(r"yesterday|last night", match["day"] or "", re.I))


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
_TOOK = Pattern(rf"i(?:'ve| have)? (?:just |already )?(?:took|taken|had) (?:(?P<n>{_COUNT[4:-1]}) |my |the |some )?(?:more )?(?P<what>[a-z][\w -]*?)(?: (?:tablet|pill|capsule)s?)?(?: (?:today|now|just now|this morning))?")
_DOSE = Pattern(rf"when did i (?:last )?(?:take|have) (?:(?:an?|my|the|some) )?(?P<what>[a-z][\w -]*?)(?: (?:tablet|pill)s?)?(?: last)?")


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


_UNTIL = Pattern(r"how (?:long|much time|many (?:hours|days))(?: is it| do i have| is there| are there| is| are)?(?: left)? (?:until|till|to|before) (?P<rest>.+)", re.I)
_OF_MINE = Pattern(r"(?:my|the|our) (?P<what>[a-z][\w' -]{1,40}?)(?: is)? (?P<when>(?:on|at|today|tomorrow|this|next) .+)", re.I)
_BEFORE_THAT = Pattern(r"(?:and )?(?:also )?(?:please )?remind me (?P<n>an?|half an|[\w-]+) (?P<unit>minute|hour|day)s? (?:before(?: (?:that|it|then))?|earlier)", re.I)


def until(text: str, now: datetime) -> tuple[str, datetime, bool] | None:
    """What somebody waits for ("" when it has no name), when that is, and whether an hour was said: "how long until my flight on the ninth of January at six in the morning"."""
    if not (match := _UNTIL.fullmatch(re.sub(r"[?.! ]+$", "", text.strip()))):
        return None
    what, found = "", moves(f"move lunch to {match['rest']}", now)
    if found is None and (mine := _OF_MINE.fullmatch(match["rest"])):
        what, found = mine["what"], moves(f"move lunch to {mine['when']}", now)
    if found is None or found[1] is None and found[2] is None:
        return None
    _it, day, at = found
    if at is None:
        return (what, datetime.combine(day, time()), False) if what and day else None  # a bare day is answered elsewhere
    hour, minute, half = at
    if not half and day is not None:
        return None  # six in the morning or in the evening?
    for ahead in range(2):
        for late in (half == "pm",) if half else (False, True):
            when = datetime.combine((day or now.date()) + timedelta(days=ahead), time(hour % 12 + 12 * late, minute))
            if when > now:
                return what, when, True
        if day is not None:
            return None
    return None


def span(left: timedelta) -> str:
    """ "10 days and 14 hours", "2 hours and 10 minutes"."""
    minutes = max(1, round(left.total_seconds() / 60))
    days, hours, minutes = minutes // 1440, minutes % 1440 // 60, minutes % 60
    parts = [f"{count} {unit}{'' if count == 1 else 's'}" for count, unit in ((days, "day"), (hours, "hour"), (0 if days else minutes, "minute")) if count]
    return " and ".join(parts)


def before_that(text: str) -> timedelta | None:
    """ "Remind me three hours before that"."""
    if not (match := _BEFORE_THAT.fullmatch(re.sub(r"[.! ]+$", "", text.strip()))):
        return None
    said = match["n"].lower()
    count = 0.5 if said == "half an" else 1 if said in ("a", "an") else number(said)
    return timedelta(**{f"{match['unit'].lower()}s": float(count)}) if count else None


_PAID_NOW = Pattern(r"i(?:'ve| have)?(?: just)? paid (?:the |my |our )(?P<what>[a-z][a-z' -]{1,30}?)(?: today)?,? (?:(?:it was|that was|of|for) )?(?:rs\.? ?|npr )?(?P<n>\d[\d,]*)(?P<unit> (?:rupees|rs|npr))?(?: today)?", re.I)


def paid_now(text: str) -> tuple[str, str] | None:
    """What was paid and how much: "I paid the electricity bill today, 2300 rupees"."""
    match = _PAID_NOW.fullmatch(re.sub(r"[.! ]+$", "", text.strip()).replace("’", "'"))
    if not match or not match["unit"] and len(match["n"].replace(",", "")) < 3:
        return None
    return match["what"], match["n"].replace(",", "")


_MOST = Pattern(r"what (?:did i spend|have i spent|do i spend)(?: the)? most(?: money)? on(?: (?P<when>today|this week|this month))?|what was my (?:biggest|largest) expense(?: (?P<when2>today|this week|this month))?", re.I)


def most(text: str, rows: list[dict], today: date) -> str | None:
    """What the most money went to, each currency by itself."""
    if not (match := _MOST.fullmatch(re.sub(r"[?.! ]+$", "", text.strip()))):
        return None
    when = (match["when"] or match["when2"] or "this month").lower()
    first = today if when == "today" else today - timedelta(days=today.weekday()) if when == "this week" else today.replace(day=1)
    sums: dict[str, dict[str, float]] = {}
    for each in rows:
        if first.isoformat() <= str(each["spent_on"]) <= today.isoformat():
            of = sums.setdefault(each["currency"], {})
            name = str(each["note"] or "").strip().lower() or "something without a name"
            of[name] = of.get(name, 0) + float(each["amount"])
    if not sums:
        return f"No spending is written down for {when}."
    told = []
    for currency, of in sorted(sums.items(), key=lambda one: one[0] != "NPR"):
        money = "rupees" if currency == "NPR" else currency
        ranked = sorted(of.items(), key=lambda one: -one[1])
        told.append(f"{ranked[0][0][:1].upper()}{ranked[0][0][1:]}: {figure(ranked[0][1], currency)} {money} {when}." + (f" Then {ranked[1][0]}, {figure(ranked[1][1], currency)}." if len(ranked) > 1 else ""))
    return " ".join(told)


_IN_OTHER = (Pattern(r"how many (?P<to>[a-z]+)(?: are| is)?(?: there)? in (?P<n>an?|half an?|[\w. -]+?) (?P<of>[a-z]+)", re.I), Pattern(r"how many (?P<to>[a-z]+) (?:is|are|does) (?P<n>[\w. -]+?) (?P<of>[a-z]+)(?: make)?", re.I),
             Pattern(r"how (?:tall|long|far|heavy|much|big|hot|warm|cold) (?:is|are) (?P<n>[\w. -]+?) (?P<of>[a-z]+) in (?P<to>[a-z]+)", re.I))


def measures(text: str) -> str | None:
    """ "How many grams are in three ounces" as "3 ounces in grams", which the calculator knows."""
    plain = re.sub(r"[?.! ]+$", "", text.strip())
    for each in _IN_OTHER:
        if match := each.fullmatch(plain):
            said = match["n"].lower()
            count = 1 if said in ("a", "an") else 0.5 if said.startswith("half a") else number(said)
            return f"{count:g} {match['of']} in {match['to']}".lower() if count else None
    return None


_ERRANDS = Pattern(r"(?:please )?i(?:'ve got| have got| still have| still need| have| need|'ve) to (?P<verb>call|phone|ring|text|email|write to|visit|pay|thank) (?P<whom>[^\d?:;]+)", re.I)


def errands(text: str) -> list[str] | None:
    """Several of a kind, each a task of its own: "I need to call the plumber, the dentist and my sister"."""
    if not (match := _ERRANDS.fullmatch(re.sub(r"[.! ]+$", "", text.strip()))) or "," not in match["whom"] and " and " not in match["whom"]:
        return None
    each = [part.strip() for part in re.split(r",(?: and)? | and ", match["whom"]) if part.strip()]
    ends = re.compile(r"\b(?:to|about|because|before|after|by|at|on|if|when|then|today|tomorrow|tonight|next|this|that|it|them|him|her|for|so|but|or|again|back)\b", re.I)
    if not 2 <= len(each) <= 6 or any(ends.search(part) or len(part.split()) > 3 or not re.match(r"(?:the|my|our|[A-Z])", part) for part in each):
        return None  # a day, a reason or another thing to do is in it
    verb = match["verb"].lower()
    return [f"{verb[:1].upper()}{verb[1:]} {part}" for part in each]


_LONG = r"(?P<n>an?|half an|[\w.]+(?: and a half)?) (?P<unit>minute|hour)s?"
_WORKED = (Pattern(rf"i (?:have |just )?(?:worked|spent) {_LONG} (?:working )?on (?:the |my )?(?P<what>[a-z][\w' -]{{1,40}}?)(?: today)?", re.I),
           Pattern(rf"(?:please )?(?:write down|note(?: down)?|log)(?: that)? (?:the |my )?(?P<what>[a-z][\w' -]{{1,40}}?) took(?: me)? {_LONG}(?: today)?", re.I))


def worked(text: str) -> tuple[str, int] | None:
    """What was worked on and the minutes: "I worked three hours on the report"."""
    plain = re.sub(r"[.! ]+$", "", text.strip())
    if not (match := next((found for each in _WORKED if (found := each.fullmatch(plain))), None)) or re.search(r"\b(?:yesterday|every|and|on|for|last)\b", match["what"], re.I):
        return None
    said, more = match["n"].lower(), 0.0
    if said.endswith(" and a half"):
        said, more = said.removesuffix(" and a half"), 0.5
    count = 0.5 if said == "half an" else 1 if said in ("a", "an") else number(said)
    minutes = round((float(count) + more) * (60 if match["unit"].lower() == "hour" else 1)) if count else 0
    return (match["what"][:1].upper() + match["what"][1:], minutes) if 1 <= minutes <= 960 else None


_TRIP = Pattern(r"(?:[Ii](?:'m| am| will be|'ll be)|[Ww]e(?:'re| are| will be|'ll be)) (?:going|travell?ing|flying|driving|off) to (?P<where>[A-Z][\w'-]+(?: [A-Z][\w'-]+){0,2}) from (?:the )?(?P<a>.+?) (?:to|until|till) (?:the )?(?P<b>.+)")
_OF = Pattern(r"(?P<d>[\w -]+?)(?:st|nd|rd|th)?(?: of)? (?P<m>january|february|march|april|may|june|july|august|september|october|november|december)", re.I)


def trip(text: str, today: date) -> tuple[str, date, date] | None:
    """ "I'm going to Pokhara from the fifth to the ninth of January": where, the first and the last day."""
    if not (match := _TRIP.fullmatch(re.sub(r"[.! ]+$", "", text.strip()).replace("’", "'"))):
        return None
    from .everyday import closest
    from .feeds import TOWNS

    last = match["b"]
    first = match["a"] if _OF.fullmatch(match["a"]) else f"{match['a']} of {month['m']}" if (month := _OF.fullmatch(last)) else match["a"]
    a, b = (day_told(each if re.search(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|\btomorrow\b", each, re.I) else f"the {each}", today) for each in (first, last))
    where = closest(match["where"], list(TOWNS), least=0.75) or match["where"]  # "Pakara" is Pokhara
    return (where, a, b) if a and b and today <= a <= b and (b - a).days <= 120 else None


_NOTE_ABOUT = Pattern(r"(?:please )?(?:start|make|open|begin|create|write|take) (?:a |another )?(?:new )?note (?:about|on|for|called) (?:the |my )?(?P<what>[a-z][\w' -]{1,40})", re.I)
_ADDS = Pattern(r"(?:and |also |please )*(?:add|write|note)(?: down)?(?: also)?(?: to (?:it|that|the note))? that (?P<what>\S.{3,300})", re.I)
_READS_NOTE = Pattern(r"(?:read|show|tell)(?: me)? (?:my|the) (?P<what>[a-z][\w' -]{1,40}?) notes?|what (?:do|did) (?:my notes|i note(?: down)?) (?:say )?about (?:the |my )?(?P<what2>[a-z][\w' -]{1,40})", re.I)


def note_about(text: str) -> str | None:
    match = _NOTE_ABOUT.fullmatch(re.sub(r"[.! ]+$", "", text.strip()))
    return match["what"][:1].upper() + match["what"][1:] if match else None


def adds_to_note(text: str) -> str | None:
    match = _ADDS.fullmatch(re.sub(r"[.! ]+$", "", text.strip()))
    return match["what"] if match else None


def reads_note(text: str) -> str | None:
    match = _READS_NOTE.fullmatch(re.sub(r"[?.! ]+$", "", text.strip()))
    what = (match["what"] or match["what2"]) if match else ""
    return what[:1].upper() + what[1:] if what and what.lower() not in ("last", "latest", "newest", "first") else None
