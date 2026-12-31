"""Questions of every day in the words people use: "what do I have tomorrow", "what's Asha's number", "am I free on Friday".

Each pattern has to fit the whole sentence. instant.py lends words from one example to another, which is too loose for
sentences that are made of "have", "do" and "I". Whatever does not fit goes on to instant.py, and then to the model.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable

from .later import Pattern
from . import nepal, nepali, sites
from .said import WEEK, figure

DAYS = r"today|tonight|this (?:morning|afternoon|evening)|tomorrow(?: (?:morning|afternoon|evening|night))?|(?:on |this |next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:on |at )?(?:the|this) weekend|(?:for |in )?(?:this|next|the) week"
_NAMES = "january february march april may june july august september october november december".split()
_NTH = {word: at for at, word in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split(), 1)}
_NTH |= {f"twenty {word}": 20 + at for word, at in list(_NTH.items())[:9]} | {"thirtieth": 30, "thirty first": 31}
_DAY_OF = r"(?:\d{1,2}(?:st|nd|rd|th)|" + "|".join(sorted((each.replace(" ", "[ -]") for each in _NTH), key=len, reverse=True)) + ")"
_MONTH = "|".join(_NAMES)
DATED = rf"(?:on )?(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day )?(?:the {_DAY_OF}(?: (?:of )?(?:{_MONTH}))?|(?:\d{{1,2}}|{_DAY_OF}) (?:of )?(?:{_MONTH})|(?:{_MONTH}) (?:the )?(?:\d{{1,2}}|{_DAY_OF}))"
DAYS = rf"{DATED}|{DAYS}"
PLANS = Pattern(
    rf"what (?:do i have|have i got|do i have got)(?: (?:to do|planned|on|going on|coming up))? (?:for |on )?(?P<a>{DAYS})"
    rf"|what (?:do i need|do i have|have i got) to do (?P<b>{DAYS})"
    rf"|what is (?:on|happening|planned|going on|up|there|there to do)(?: for)? (?P<c>{DAYS})"
    rf"|what are my (?:plans|appointments|events|meetings)(?: for| on)? (?P<d>{DAYS})"
    rf"|do i have (?:anything|something|any (?:plans|appointments|events|meetings))(?: (?:to do|on|planned|going on))?(?: for)? (?P<e>{DAYS})"
    rf"|(?:am i|will i be) (?:free|busy) (?P<f>{DAYS})"
    rf"|(?:what does|how does) (?P<g>{DAYS})(?: look)?(?: like)?"
    rf"|what is my (?:day|schedule|agenda|plan)(?: (?:like|looking like))?(?: for)?(?: (?P<h>{DAYS}))?"
    r"|(?:what|how) does my day look(?: like)?(?: today)?"
    rf"|(?:read|tell|give|show)(?: me)? my (?:whole |full |entire )?(?:day|schedule|agenda|calendar|appointments)(?: for)?(?: (?P<i>{DAYS}))?"
)
BIRTHDAY = Pattern(r"when is (?P<who>.+?)(?:'s|s') birthday|when does (?P<who2>.+?) have (?:a |his |her |their )?birthday")
NUMBER = Pattern(r"what is (?P<who>.+?)(?:'s|s'|s)? (?:(?:phone|mobile|cell|telephone) )?number|(?:do you have|give me|tell me) (?P<who2>.+?)(?:'s|s') (?:(?:phone|mobile|cell|telephone) )?number")
BILLS = Pattern(r"(?:what|which) bills (?:are due|do i have(?: to pay)?|do i need to pay|are (?:coming(?: up)?|open))|do i have (?:any )?bills(?: to pay)?")
DUE = Pattern(r"when is (?:the |my |our )?(?P<what>[\w' -]{2,40}?)(?: bill| payment)? due|when do i (?:have|need) to pay (?:the |my |our )?(?P<what2>[\w' -]{2,40}?)(?: bill)?")
REMINDERS = Pattern(r"do i have (?:any )?(?:reminders|alarms)(?: set)?|what are my (?:reminders|alarms)|(?:what|which) alarms (?:do i have|are set|are on)|(?:read|tell)(?: me)? my (?:reminders|alarms)|(?:is there|do i have) an? (?:alarm|reminder)(?: set)?")
LIST = Pattern(r"(?:read|show|tell)(?: me)?(?: out)? (?:my |the |our )?(?P<name>[\w' -]{2,30}?) list(?: to me| aloud| out)?|what (?:is|do i have|is there)(?: still| left| open| missing)* (?:on|from) (?:my |the |our )(?P<name2>[\w' -]{2,30}?) list(?: still| now)?")
TASKS = Pattern(r"what is (?:still |left )?on (?:my |the )?(?:to[ -]?do|task) list|(?:what is|what's) left (?:on (?:my |the )?(?:to[ -]?do|task) list|to do)|what (?:should|do|can) i do (?:first|next)|(?:read|show|tell)(?: me)?(?: out)? (?:my |the )?(?:(?:to[ -]?do|task) list|tasks|to[ -]?dos)|what (?:tasks|to[ -]?dos) (?:do i have|are (?:open|left))|what are my (?:tasks|to[ -]?dos)|what (?:do i|have i)(?: still)? (?:have |need |got )to do(?: still)?|what do i still need to do")
SLEPT = Pattern(r"how (?:have i been sleeping|(?:is|was) my sleep|(?:well |much )?(?:do|did|have) i (?:been )?(?:sleep|sleeping|slept)(?: lately| recently| this week| these days)?)(?: lately| recently| this week| these days)?")
PACKING = Pattern(r"what (?:is )?(?:still |left )?on (?:my|the) packing list|what do i (?:still )?(?:have|need) to pack(?: still)?|what is (?:still )?left to pack|(?:read|show|tell)(?: me)? (?:my |the )?packing list|did i pack everything"
                  r"|what is (?:still )?(?:missing|not packed)(?: yet)?(?: (?:in|from) (?:my|the) (?:bag|suitcase|backpack|luggage)| (?:on|from) (?:my|the) packing list)|how far (?:am i|are we) with (?:the |my |our )?packing(?: list)?|what have(?:n't i| not i| i not) packed(?: yet)?")
# not "what am i low on", which may be about sleep or money
GOT_DONE = Pattern(r"what (?:did i|have i) (?:do|done|get done|got done|gotten done|finish|finished|achieve|achieved|accomplish|accomplished)(?: so far)? (?P<when>today|yesterday|this week|last week)")
THE_YEAR = Pattern(r"(?:(?:so )?what (?:did i|have i) (?:do|done|get done|got done|finish|finished|achieve|achieved|accomplish|accomplished|manage|managed)(?: so far)?|how (?:was|did) (?:my|the)|(?:look|looking) back (?:at|on)|sum up|summari[sz]e|review|recap)(?: (?:in|my|the))? (?P<when>(?:this|last|past|old) (?:year|month)|year|month)(?: (?:go|for me|been|in review|so far))?(?: with me)?|(?:my|the) (?:year|month) in review|(?:what|which) (?:day )?(?:of|in) (?:the|this) year (?:was|were) (?:my|the) busiest(?: day)?|(?:what|which) was my busiest day(?: of (?:the|this) year| this year)?")
FILAMENT_LEFT = Pattern(r"how much (?P<what>(?:[a-z]+ ){0,2}(?:pla|petg|abs|asa|tpu|nylon)|filament)(?: filament)? (?:is|do i have|have i got)(?: still)?(?: left)?")
LOW_PARTS = Pattern(r"(?:what|which) (?:parts|components|supplies)(?: am i| are| is)? (?:running |getting )?(?:low|out|short)(?: on| of)?|(?:what|which) parts (?:do i need|have i|should i)(?: to)? (?:buy|order|reorder)(?: again)?|am i (?:running )?(?:low on|out of) (?:any )?parts")
BUY = Pattern(r"what (?:do (?:i|we) (?:need|have) to|should (?:i|we)) buy(?: today)?")
NEXT = Pattern(r"how (?:long|much time)(?: is it| do i have| is left)?(?: until| till| to| before) (?:my |the )?next (?:event|meeting|appointment|call)")
RAIN = Pattern(r"(?:will it|is it going to|does it look like) rain(?: here)?(?: today| tonight| this (?:morning|afternoon|evening|week)| later)?|(?:do i need|should i (?:take|wear|bring)|will i need) (?:an umbrella|a raincoat|a jacket|a coat)(?: today| tomorrow| with me)?")
DOWNLOADED = Pattern(r"what (?:did i|have i) (?:last )?download(?:ed)?(?: last| most recently)?|what (?:is|was) (?:my|the) (?:last|latest|newest) download")
SINCE = Pattern(r"how (?:many days|long)(?: is it)?(?: left)? (?:until|till|to|before) (?P<day>christmas(?: day)?|(?:the )?new year(?:'s day)?)")


@dataclass
class Everyday:
    capability: str
    args: dict[str, Any]
    say: Callable[[dict[str, Any]], str | None] | None = None  # else what the capability says itself


def _dated(named: str, today: date) -> date | None:
    """ "Tuesday the twelfth of January", "the fifth": the next day of that number, None when there is none. Which weekday was said does not matter here."""
    words = named.replace("-", " ").removeprefix("on ")
    month = next((at for at, each in enumerate(_NAMES, 1) if re.search(rf"\b{each}\b", words)), None)
    digits = re.search(r"\d+", words)
    number = int(digits[0]) if digits else next((_NTH[each] for each in sorted(_NTH, key=len, reverse=True) if re.search(rf"\b{each}\b", words)), 0)
    for ahead in range(366 if month else 62):
        day = today + timedelta(days=ahead)
        if day.day == number and month in (None, day.month):
            return day
    return None


TASK = Pattern(rf"(?:please )?i(?:'ve got| have got| still have| still need| have| need|'ve) to (?P<what>.+?) (?:by|until) (?P<day>today|tomorrow|(?:the (?:start|beginning) of )?(?:{_MONTH})(?= *$)|(?:mon|tues|wednes|thurs|fri|satur|sun)day|the end of (?:the |this )?(?:week|month|year|{_MONTH})|{DATED})", re.I)


def task(text: str, today: date) -> tuple[str, date] | None:
    """ "I need to renew my passport by the end of January": what, and the day. None for anything that is said less plainly."""
    from .records import parse_day
    from .said import MORE_TO_DO

    match = TASK.fullmatch(" ".join(text.replace("’", "'").split()).rstrip(".! "))
    if match is None or MORE_TO_DO.search(text) or len(match["what"].split()) > 12:
        return None
    named = match["day"].lower()
    if (alone := named.removeprefix("the ").removeprefix("start of ").removeprefix("beginning of ")) in _NAMES:  # before it begins: too early does no harm, too late does
        month = _NAMES.index(alone) + 1
        return match["what"][:1].upper() + match["what"][1:], date(today.year + (month <= today.month), month, 1)
    if end := re.fullmatch(r"the end of (?:the |this )?(\w+)", named):
        if end[1] == "week":
            day = today + timedelta(days=6 - today.weekday())
        elif end[1] == "year":
            day = today.replace(month=12, day=31)
        else:
            month = today.month if end[1] == "month" else _NAMES.index(end[1]) + 1
            year = today.year + (month < today.month)
            day = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    else:
        found = _dated(named, today) if re.fullmatch(DATED, named) else parse_day(named, today)
        if found is None:
            return None
        day = found
    return match["what"][:1].upper() + match["what"][1:], day


_PAST = {"paid": "pay", "sent": "send", "bought": "buy", "wrote": "write", "written": "write", "made": "make", "did": "do", "done": "do", "got": "get", "read": "read", "took": "take", "taken": "take", "brought": "bring", "found": "find", "sold": "sell", "gave": "give",
         "met": "meet", "told": "tell", "built": "build", "spoke": "speak", "chose": "choose", "went": "go", "submitted": "submit", "filled": "fill"}


def finished(text: str, titles: list[str]) -> str | None:
    """Which open task "I've renewed my passport" is about. None unless it is exactly one, with the same verb and all its other words."""
    match = re.fullmatch(r"(?:okay |ok |so )?i(?:'ve| have)? (?:just |already |now |finally )*(?P<verb>[a-z]+) (?P<what>[^?]+)", " ".join(re.sub(r"[,.!]", " ", text.lower().replace("’", "'")).split()))
    if match is None or re.search(r"\b(?:not|never|half|almost|nearly|started|and|but|if|when)\b", text.lower()):
        return None
    small = {"my", "the", "a", "an", "our", "with", "now", "already", "today", "of", "to", "for", "too"}
    said = set(match["what"].split()) - small
    fits = []
    for title in titles:
        first, *rest = title.lower().split() or [""]
        verb = _PAST.get(match["verb"], match["verb"])
        same = match["verb"] in ("finished", "completed", "done") or verb == first or verb.endswith("ed") and len(first) > 2 and verb.startswith(first.rstrip("ey")) and len(verb) - len(first) <= 3
        if same and rest and set(rest) - small and set(rest) - small == said:
            fits.append(title)
    return fits[0] if len(fits) == 1 else None


def _days(named: str, today: date) -> tuple[date, int]:
    """The first day that is meant, and how many."""
    if named.startswith(("today", "tonight")) or re.fullmatch(r"this (?:morning|afternoon|evening)", named):
        return today, 1
    if named.startswith("tomorrow"):
        return today + timedelta(days=1), 1
    if named.endswith("next week"):
        return today + timedelta(days=7 - today.weekday()), 7
    if named.endswith("weekend"):
        return (today, 1) if today.weekday() == 6 else (today + timedelta(days=5 - today.weekday()), 2)
    if named.endswith("week"):
        return today, 7
    from .records import parse_day

    return parse_day(re.sub(r"^(?:on|this|next) ", "", named), today), 1


def _one_day(today: date, first: str = "") -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        from .threads import ahead_lines

        [each] = output["items"]
        day = date.fromisoformat(each["day"])
        if any(each[name] for name in ("events", "reminders", "due", "late", "tight")):
            return "\n".join([*([first] if first else []), *ahead_lines([each])])
        near = {0: "today, ", 1: "tomorrow, "}.get((day - today).days, "")
        return (f"{first} " if first else "") + f"Nothing is planned for {near}{day:%A %-d %B}." + (f" It is {' and '.join(each['holidays'])}." if each["holidays"] else "")

    return say


def _of_a_person(what: str) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        found = output.get("contact")
        if not found or output.get("ambiguous"):
            return None  # "the king's birthday" is not about a contact
        if what == "number":
            return f"{found['name']}: {' or '.join(found['phones'])}" if found["phones"] else f"No phone number is kept for {found['name']}."
        if not found["birthday"]:
            return f"No birthday is kept for {found['name']}."
        month, day = (int(each) for each in found["birthday"].split("-")[-2:])
        return f"{found['name']}: {date(2024, month, day):%-d %B}"

    return say


def _due(output: dict[str, Any]) -> str | None:
    item = output.get("item") or {}
    if not item.get("next_due"):
        return None
    left = int(item["days_left"])
    away = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(left) or (f"in {left} days" if left > 0 else f"{-left} days late")
    return f"{item['title']}: {date.fromisoformat(item['next_due']):%A %-d %B}, {away}"


FASTER = Pattern(r"(?:am i|have i|did i) (?:getting|gotten|got|get|become|becoming) (?:any )?(?:faster|slower|better)(?: (?:at|in|with) (?P<sport>running|cycling|swimming|walking))?|how (?:is|are) my (?P<sport2>running|cycling|swimming|walking|runs)(?: going)?")
_CODE = r"(?: (?:in|inside|of) (?:this|the|my) (?:project|code|codebase|repo|repository))"
USED_IN = re.compile(rf"\W*(?:where (?:is|are|do (?:i|we) (?:use|call|define)|did (?:i|we) (?:use|call|define)) (?:the (?:function|class|variable|method|constant) )?[`'\"]?(?P<what>[A-Za-z_][\w.]*)[`'\"]?(?:\(\))?(?: (?:used|called|defined|imported|referenced))?{_CODE}|(?:who|what) (?:uses|calls|imports) [`'\"]?(?P<what2>[A-Za-z_][\w.]*)[`'\"]?(?:\(\))?{_CODE})\W*", re.I)
TODOS = Pattern(rf"(?:(?:which|what) (?:to[ -]?dos?|fixmes?) (?:are|do (?:i|we) have)(?: there)?|(?:show|list|find)(?: me)? (?:all )?(?:the |my )?todos?|are there (?:any )?todos?|where are (?:the|my) todos?){_CODE}")
PAGE = Pattern(r"(?:how far (?:am i|did i get|have i (?:got|gotten|read)) (?:with|in|into)|(?:what|which) page am i on in) (?:the book )?(?P<what>[^?]{1,80}?)|where am i in (?:the book )(?P<what2>[^?]{1,80}?)")


def bones(word: str) -> str:
    """The consonants, as they sound: sakura, secura, sarkora, sakhara and secure are the same."""
    word = re.sub(r"ck|q|kh|c(?![eiyh])", "k", word.lower())
    word = re.sub(r"(?<=[aeiou])[rl](?=k)", "", word)  # Saa-ku-ra: a long a is often written ar or al
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z]|[aeiouwy]", "", word))


def closest(heard: str, names: list[str], least: float = 0.75) -> str | None:
    """Whose name was meant, when it was not heard well: "a share" is Asha. None when two are about as close."""
    def plain(name: str) -> str:
        return re.sub(r"[^\w]+", "", name.casefold())

    def alike(part: str) -> float:
        letters = SequenceMatcher(None, plain(heard), plain(part)).ratio()
        one_word = " " not in heard.strip() + part and part[:1].casefold() == heard[:1].casefold()
        return max(letters, 0.85) if one_word and letters > 0.6 and len(bones(part)) > 2 and bones(part) == bones(heard) else letters  # Bacash and Bikash

    scores = sorted(((max(alike(part) for part in {name, name.split()[0]}), name) for name in names if name.strip()), reverse=True)
    same = {name for name in names if name.strip() and len(bones(heard)) > 2 and bones(name.split()[0]) == bones(heard)}
    if len(same) > 1 and scores[0][0] < 1:  # Bikash and Bikesh: a vowel does not decide between two people
        return None
    if not scores or scores[0][0] < least or len(scores) > 1 and scores[1][0] > scores[0][0] - 0.1:
        return None
    return scores[0][1]


OWES = Pattern(r"(?:how much (?:money )?(?:does|do) (?P<who>[\w'-]+)(?: still)? owe me|how much (?:money )?do i(?: still)? owe (?P<who2>[\w'-]+)|does (?P<who3>[\w'-]+)(?: still)? owe me (?:anything|money|something))")


def _owed(who: str, to_me: bool) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        rows = [each for each in output["items"] if (each["fields"]["direction"] == "to me") == to_me]
        name = closest(who, sorted({str(each["fields"]["who"]) for each in rows}))
        rows = [each for each in rows if each["fields"]["who"] == name]
        if not rows or any(each["fields"].get("currency", "NPR") != "NPR" for each in rows):
            return None  # nobody of that name, or money that does not add up: the model looks
        left = sum(each["open_amount"] for each in rows)
        return f"{name} owes you {figure(left)} rupees." if to_me and left else f"You owe {name} {figure(left)} rupees." if left else f"Nothing any more. {name} has paid it all back." if to_me else f"Nothing any more. You have paid {name} back."
    return say


DEBTS = Pattern(r"(?P<mine>do i(?: still)? owe (?:anyone|anybody|someone|somebody)(?: (?:anything|any money|money|something))?|who do i(?: still)? owe(?: (?:money|anything))?(?: to)?|(?:do i have|have i got) (?:any )?debts)"
                   r"|does (?:anyone|anybody|someone|somebody)(?: still)? owe me(?: (?:anything|any money|money|something))?|who(?: still)? owes me(?: (?:money|anything))?")


def _debts(mine: bool) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        rows = [each for each in output["items"] if (each["fields"]["direction"] == "to me") != mine and each["open_amount"]]
        if any(each["fields"].get("currency", "NPR") != "NPR" for each in rows):
            return None
        sums: dict[str, float] = {}
        for each in rows:
            sums[str(each["fields"]["who"])] = sums.get(str(each["fields"]["who"]), 0) + each["open_amount"]
        if not sums:
            return "No debt of yours is written down." if mine else "Nobody owes you anything, as far as it is written down."
        return "\n".join(f"You owe {name} {figure(left)} rupees." if mine else f"{name} owes you {figure(left)} rupees." for name, left in sums.items())
    return say


WORKED_ON = Pattern(r"what (?:did i|have i) work(?:ed)? on(?: (?P<when>today|this week))?")
CHANGED = Pattern(r"(?:which|what)(?: of my)? (?:files|documents) (?:did i|have i|were) (?:change|changed|edit|edited|work on|worked on|save|saved|touch|touched)(?: (?P<when>today|yesterday|this week))?|what did i (?:change|edit)(?: (?P<when2>today|yesterday|this week))?")


CHANGED_HERE = Pattern(r"what (?:have i|did i) (?:change|changed)(?: here| in this (?:project|repository|repo|folder))?(?: so far)?|what (?:has|is) changed(?: here| in this (?:project|repository|repo))?")


def _in_a_repository(here: Path) -> bool:
    """Whoever stands in one means its changes, and not the last text files in Documents."""
    return any((each / ".git").exists() for each in (here, *here.parents) if each != Path.home() and each not in Path.home().parents)


def _changed_here(output: dict[str, Any]) -> str | None:
    """Each file with how much of it. The lines themselves are there for the asking."""
    files = []
    for part in re.split(r"(?m)^(?=diff --git )", output["changes"]):
        if name := re.match(r"diff --git a/.* b/(.*)", part):
            more, less = len(re.findall(r"(?m)^\+(?!\+\+)", part)), len(re.findall(r"(?m)^-(?!--)", part))
            files.append(f"- {name[1]}: {'deleted' if re.search(r'(?m)^deleted file', part) else f'{more} line' + ('' if more == 1 else 's') + f' in, {less} out'}")
    files += [f"- {each}: new" for each in output["new_files"][:10]] + [f"- {each}: changed, and not shown because it may hold secrets" for each in output["not_shown"]]
    if not files:
        return f"Nothing in {output['name']} since the last commit."
    return "\n".join([f"In {output['name']}, since the last commit:", *files, *(["and more"] if output["cut"] or len(output["new_files"]) > 10 else [])])


WORK = Pattern(r"how (?:many hours|much|long)(?: time)? (?:did i work|have i worked|did i spend working)(?: (?P<when>today|this week|in the last seven days|in the last week))")
NEWS = Pattern(r"(?:read|tell|give|show)(?: me)? (?:the |today's )*(?:latest |newest )?(?P<world>world |international )?(?:news|headlines)(?: from nepal| of nepal| today|(?P<world2> from the world| of the world))?|what (?:is|are) (?:in )?the (?:latest )?(?:news|headlines)(?: today)?")
ON_SCREEN = Pattern(r"(?:which|what) (?:apps|programs|applications|windows) (?:are|do i have) (?:open|running)(?: right now| now)?|what is (?:open )?on my screen(?: right now| now)?|what do i have open|what is open(?: right now| now)?")


def _downloaded(output: dict[str, Any]) -> str | None:
    names = [each["name"] for each in output["items"]]
    if not names:
        return None
    at = datetime.fromisoformat(output["items"][0]["at"]).astimezone()
    more = f" Before that: {' and '.join(names[1:3])}." if len(names) > 1 else ""
    return f"The last was {names[0]}, {_day_of(at).replace('Today', 'today')} at {at:%H:%M}.{more}"


def _worked_on(output: dict[str, Any]) -> str | None:
    """None without commits: then the model looks at the files and the rest of the day."""
    return "\n".join(f"{each['name']}, {each['count']} commit{'s' if each['count'] != 1 else ''}: {', '.join(commit['subject'] for commit in each['commits'][:5])}" + (" and more" if each["count"] > 5 else "") for each in output["repos"]) or None


def _changed(when: str, today: date) -> Callable[[dict[str, Any]], str | None]:
    first, last = {"today": (today, today), "yesterday": (today - timedelta(days=1),) * 2}.get(when, (today - timedelta(days=6), today))

    def say(output: dict[str, Any]) -> str | None:
        rows = [(datetime.fromisoformat(each["at"]).astimezone(), each) for each in output["items"]]
        rows = [(at, each) for at, each in rows if first <= at.date() <= last]
        if not rows:
            return f"No file in Downloads, Desktop, Documents or Pictures was changed {when}."
        if len(rows) == 1:
            return f"One file: {rows[0][1]['name']}, at {rows[0][0]:%H:%M}."
        return f"{len(rows)}{' or more' if len(output['items']) == 10 else ''} files, the newest first: " + ", ".join(each["name"] for _at, each in rows[:5]) + (f", and {len(rows) - 5} more." if len(rows) > 5 else ".")
    return say


SPENDING = Pattern(r"(?:how much (?:money )?(?:have i spent|did i spend)|what (?:have i spent|did i spend))(?: (?P<when>today|yesterday|this week|this month))|what (?:is|are) my (?:spending|expenses)(?: for)? (?P<when2>today|yesterday|this week|this month)")
ALARM = Pattern(r"(?:when|what time) (?:is|does) (?:my|the)(?: next)? alarm(?: (?:set(?: for)?|go off|ring|on))?|what time is (?:my|the)(?: next)? alarm(?: set)?(?: for| at)?|how long (?:is it )?(?:until|till|before) (?:my|the)(?: next)? alarm(?: (?:goes off|rings))?|(?:do i have|is there) (?:an|any|my) alarms?(?: (?:set|on))?(?: (?:for )?tomorrow)?|(?:is|are) (?:my|the|any) alarms? (?:set|on)(?: (?:for )?tomorrow)?")
FESTIVAL = Pattern(r"(?:when|what) is the next (?:public )?(?:holiday|festival)|what (?:holiday|festival) is next")
BS = Pattern(r"what is (?:the|today's) (?:date (?:today )?in nepali|nepali date(?: today)?|date in (?:bikram sambat|bs))|what (?:nepali )?(?:date|day) is (?:it|today) in (?:nepali|bikram sambat|bs)|what is today in (?:nepali|bikram sambat|bs)")
UNTIL = Pattern(rf"how (?:many days|long)(?: is it| are there)?(?: left)? (?:until|till|to|before) (?P<day>{DATED})")


FEAST = Pattern(r"how (?:many days|many weeks|long|far)(?: is it| are there)?(?: left)?(?: is| away is)? (?:until|till|to|before|away is) (?P<name>[a-z ]+?)(?: (?:this|next) year)?|when (?:is|does) (?P<name2>[a-z ]+?)(?: (?:start|begin|this year|next year))?")
# How an English recogniser writes them. Only in a question about the days until something.
HEARD = {"dashing": "dashain", "dashane": "dashain", "dash ain": "dashain", "the shine": "dashain", "dashine": "dashain", "teha": "tihar", "tiha": "tihar", "tea har": "tihar", "holy": "holi", "holly": "holi",
         "tage": "teej", "tiege": "teej", "teach": "teej", "teach festival": "teej", "ch have": "chhath", "ch hath": "chhath", "ch hat": "chhath", "ch hearth": "chhath", "chat": "chhath", "the wali": "diwali", "lassar": "losar", "loss r": "losar", "loss are": "losar", "larsa": "losar", "lassa": "losar", "last hour": "losar", "ch has": "chhath", "ch": "chhath"}


_WHAT_DAY = Pattern(r"(?:what|which) (?:day|date)(?: of the week)? (?:is it|is|was it|was|will it be|it is) (?:tomorrow|yesterday)|what is (?:tomorrow|yesterday)'?s? date|what (?:is|was) the date (?:tomorrow|yesterday)")
_TIME_AHEAD = Pattern(r"what time (?:is it|will it be) in (?P<n>an?|half an|\d{1,3}|[a-z]+(?:[ -][a-z]+)?) (?P<unit>minute|hour)s?(?: from now)?")
_DAY_THERE = Pattern(r"(?:(?:what|which) (?:day|date|time)(?: of the week)? is it|what is the (?:date|day|time)|what is today's date) (?:now |today |right now )?(?:in|at) (?:the )?(?P<where>[a-z][a-z.'-]+(?: [a-z.'-]+){0,3}?)(?: right now| now| today)?")
_EASTER = Pattern(r"(?:when|what (?:day|date)) is easter(?: sunday)?(?: (?:this year|(?P<next>next year)|in (?P<year>20\d\d)))?")


def _number(said: str) -> int | None:
    from .said import number

    return number(said)


def easter(year: int) -> date:
    """Easter Sunday of the western churches, by the rule of Meeus, Jones and Butcher."""
    a, (b, c) = year % 19, divmod(year, 100)
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    n = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * n) // 451
    month, day = divmod(h + n - 7 * m + 114, 31)
    return date(year, month, day + 1)


def feast(said: str) -> str | None:
    """The name under which the calendar has a festival."""
    said = re.sub(r"^the | (?:festival|puja|holiday)$", "", said.strip())
    said = HEARD.get(said, said)
    names = {each.lower() for festival in nepal.FESTIVALS for each in festival.aliases} - {"tika", "new year", "christmas", "christmas day"}
    if said in names:
        return said
    return next((each for each in names if len(said) > 4 and said[0] == each[0] and SequenceMatcher(None, said, each).ratio() >= 0.8), None)


def _feast(name: str) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        each = next(iter(output["events"]), None)
        if each is None:
            return None
        left = {0: "today", 1: "tomorrow"}.get(each["days_until"], f"in {each['days_until']} days")
        called = "" if name in each["name"].lower().split(" (")[0] else f" ({each['name'].split(' (')[0]})"  # the other name is for the screen
        called += " in the hills" if "(Hills)" in each["name"] else ""  # a day later in the Terai
        return f"{name.title()}{called} is {left}, on {date.fromisoformat(each['date']):%A %-d %B %Y}." + (" That date is not final yet." if each["provisional"] else "")

    return say


WHO_HAS = Pattern(r"who has (?:the|my|our) (?P<what>[\w' -]{2,40})")
LAST_NOTE = Pattern(r"(?:read|show|tell)(?: me)? (?:my|the) (?:last|latest|newest|most recent) note|what (?:was|is) (?:my|the) (?:last|latest|newest|most recent) note")


def _who_has(output: dict[str, Any]) -> str | None:
    """One thing, and who has it or where it is. What is only in a note, the model finds."""
    if len(output["items"]) != 1:
        return None
    item = output["items"][0]
    fields = item["fields"]
    if fields.get("with"):
        return f"{fields['with']} has it: {item['title']}."
    if re.search(r"\b(?:lent|loaned)\b", fields.get("note") or "", re.I):
        return None
    return f"You do, as far as I know{': ' + fields['place'] if fields.get('place') else ''}."


def _spent(when: str) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        if output["not_counted_yet_in_capture_inbox"] or any(each["currency"] != "NPR" and each["count"] for each in output["currencies"]):
            return None  # there is more to say than one sum
        row = next((each for each in output["currencies"] if each["currency"] == "NPR"), None)
        if row is None or not row["count"]:
            return f"No spending is written down {'for ' if when in ('today', 'yesterday') else ''}{when}."
        said = f"{figure(row['total'])} rupees {when}"
        named = [each["note"] for each in output["recent"] if each["note"]]
        if len(named) == 2 and named[0].lower() == named[1].lower():
            return f"{said}, for {named[0]}, twice."
        return said + (f", for {' and '.join(named)}." if row["count"] == len(named) <= 2 else f", in {row['count']} parts. The largest was {figure(row['largest']['amount'])} rupees" + (f" for {row['largest']['note']}." if row["largest"]["note"] else "."))
    return say


def _spent_in_nepali(back: int, script: bool) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        if output["not_counted_yet_in_capture_inbox"] or any(each["currency"] != "NPR" and each["count"] for each in output["currencies"]):
            return None
        row = next((each for each in output["currencies"] if each["currency"] == "NPR" and each["count"]), None)
        when = ("हिजो" if back else "आज") if script else ("Hijo" if back else "Aaja")
        if row is None:
            return f"{when} कुनै खर्च लेखिएको छैन।" if script else f"{when} kunai kharcha lekhiyeko chhaina."
        named = [each["note"] for each in output["recent"] if each["note"]]
        what = f": {', '.join(named)}" if len(named) == row["count"] <= 4 else ""
        return f"{when} {nepal.to_devanagari(figure(row['total']))} रुपैयाँ खर्च भयो{what or '।'}" if script else f"{when} {figure(row['total'])} rupaiya kharcha bhayo{what or '.'}"
    return say


def _apart(where: str) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        there = datetime.fromisoformat(output["local_time"])
        minutes = round(((there.utcoffset() or timedelta()) - (datetime.now().astimezone().utcoffset() or timedelta())).total_seconds() / 60)
        if not minutes:
            return f"None. It is {there:%H:%M} in {where.title()} too."
        hours, rest = divmod(abs(minutes), 60)
        span = " and ".join(([f"{hours} hour{'' if hours == 1 else 's'}"] if hours else []) + ([f"{rest} minutes"] if rest else []))
        return f"{where.title()} is {span} {'ahead' if minutes > 0 else 'behind'}. It is {there:%H:%M} there."
    return say


def _alarms(output: dict[str, Any]) -> str | None:
    """Only what rings. A reminder is no alarm, and somebody who asks for alarms wants to know what will wake them."""
    rows = [each for each in output["items"] if each.get("alarm")]
    if not rows:
        return "No alarm is set." + (" There are reminders, though." if output["items"] else "")
    return ". ".join(f"{datetime.fromisoformat(each['at']).astimezone():%A %-d %B, %H:%M}" + (f", every {each['every']}" if each.get("every") else "") for each in rows) + "."


def _alarm(output: dict[str, Any]) -> str:
    """The next one, and how long that is."""
    ringing = [each for each in output["items"] if each.get("alarm")]
    if not ringing:
        return "No alarm is set." + (" There are reminders, though." if output["items"] else "")
    at = datetime.fromisoformat(ringing[0]["at"]).astimezone()
    minutes = max(1, round((at - datetime.now().astimezone()).total_seconds() / 60))
    parts = [f"{count} {name}{'' if count == 1 else 's'}" for count, name in ((minutes // 1440, "day"), (minutes % 1440 // 60, "hour"), (minutes % 60, "minute")) if count]
    return f"{_day_of(at)} at {at:%H:%M}, in {' and '.join(parts[:2])}."


def _day_of(at: datetime) -> str:
    days = (at.date() - datetime.now().astimezone().date()).days
    return {0: "Today", 1: "Tomorrow"}.get(days, f"{at:%A %-d %B}")


def _festival(output: dict[str, Any]) -> str | None:
    if not output["events"]:
        return None
    each = next((each for each in output["events"] if each["days_until"] > 0), None)
    if each is None:
        return None
    now = f"Today is {' and '.join(day['name'] for day in output['today'])}. " if output["today"] else ""
    left = "tomorrow" if each["days_until"] == 1 else f"in {each['days_until']} days"
    return f"{now}{each['name']}, {left}, on {date.fromisoformat(each['date']):%A %-d %B}." + (" That date is not final yet." if each["provisional"] else "")


_CLOCK = r"(?P<{0}>noon|midnight|[\w: ]+?(?: (?:in the (?:morning|afternoon|evening)|at night)| ?[ap]m)|\d{{1,2}}:\d{{2}}|[\w ]+?)"
THERE = Pattern(rf"what time (?:is it|will it be|would it be) in (?P<to>[a-z ]+?) (?:when|if) it is {_CLOCK.format('t')} (?:here|in (?P<of>[a-z ]+))"
                   rf"|(?:when|if) it is {_CLOCK.format('t2')} (?:here|in (?P<of2>[a-z ]+?)) what time (?:is it|will it be|would it be) (?:here|in (?P<to2>[a-z ]+))"
                   rf"|what time (?:is it|will it be|would it be) here (?:when|if) it is {_CLOCK.format('t3')} in (?P<of3>[a-z ]+)")


def _there(match: re.Match[str]) -> Everyday | None:
    """ "What time is it in London when it is nine in the evening here"."""
    said = match["t"] or match["t2"] or match["t3"]
    clock = _clock(said) or _clock(f"{said} am")
    open_ = _clock(said) is None  # "nine": in the morning or in the evening?
    if clock is None:
        return None

    def say(output: dict[str, Any]) -> str | None:
        if not output.get("supported"):
            return None
        before, after = (datetime.fromisoformat(output[name]) for name in ("source_local", "converted_local"))
        day = {1: " the next day", -1: " the day before"}.get((after.date() - before.date()).days, "")
        place = match["to"] or match["to2"]
        where = "in " + place.title() if place else "here"
        if open_:
            return f"{after:%H:%M} {where} if it is the morning, {after + timedelta(hours=12):%H:%M} if it is the evening."
        return f"{after:%H:%M}{day} {where}."

    to, of = match["to"] or match["to2"] or "here", match["of"] or match["of2"] or match["of3"] or "here"
    return Everyday("time.convert", {"when": clock, "from_zone": of, "to_zone": to}, say)


def _clock(text: str) -> str | None:
    from .said import number

    if text in ("noon", "midnight"):
        return "12:00" if text == "noon" else "00:00"
    if re.fullmatch(r"\d{1,2}:\d{2}", text):
        return text
    match = re.fullmatch(r"(?:(?P<part>half past|quarter past|quarter to|a quarter past|a quarter to) )?(?P<h>\d{1,2}|[a-z]+)(?:[: ](?P<m>\d{2}|[a-z]+(?: [a-z]+)?))? ?(?P<half>am|pm|in the morning|in the afternoon|in the evening|at night)", text)
    if match is None:
        return None
    hour, minute = (int(each) if each.isdigit() else number(each) for each in (match["h"], match["m"] or "0"))
    if hour is None or minute is None or not 1 <= hour <= 12 or minute > 59 or match["part"] and minute:
        return None
    late = match["half"] in ("pm", "in the afternoon", "in the evening") or match["half"] == "at night" and 6 <= hour < 12
    at = hour % 12 * 60 + (720 if late else 0) + minute + (0 if not match["part"] else 30 if "half" in match["part"] else 15 if "past" in match["part"] else -15)
    return f"{at % 1440 // 60:02d}:{at % 60:02d}"


def _who(match: re.Match[str]) -> str:
    return (match["who"] or match["who2"]).strip()


def _person(who: str) -> bool:
    return len(who.split()) <= 4 and not re.match(r"(?:the|my|your|his|her|their|our|this|that|it|today|tomorrow|what|who)\b", who)


_NUMBER = r"\d[\d,]*(?:\.\d+)?|[a-z]+(?:[ -](?:[a-z]+))*?"
SUM = Pattern(rf"(?:(?:please )?(?:what is|what's|calculate|work out|how much is) )(?P<a>{_NUMBER}) (?:(?P<share>per ?cent) of|(?P<sign>plus|minus|times|multiplied by|divided by)) (?P<b>{_NUMBER})")


def _sum(text: str) -> Everyday | None:
    """ "What's fifteen percent of 2400", as it is heard: the tools for sums know digits only, and they get them here."""
    from .said import number

    match = SUM.fullmatch(" ".join(re.sub(r"[?!.]+$", "", text.lower().replace("’", "'")).split()))
    if match is None or not re.search(r"[a-z]", match["a"] + match["b"]) and "percent" not in text.lower().replace(" ", ""):
        return None
    a, b = (each.replace(",", "") if re.fullmatch(r"\d[\d,]*\.\d+", each) else number(each) for each in (match["a"], match["b"]))
    if a is None or b is None:
        return None
    if match["share"]:
        return Everyday("numbers.percent", {"percent": str(a), "value": str(b)})
    return Everyday("numbers.arithmetic", {"left": str(a), "right": str(b), "operation": {"multiplied by": "times", "divided by": "divided"}.get(match["sign"], match["sign"])})


_AT_CLOCK = r"noon|(?:half|quarter) (?:past|to) [a-z]+|\d{1,2}(?::\d\d)?|[a-z]+(?: (?:thirty|fifteen|forty[ -]five))?"
FREE = Pattern(
    r"(?:(?P<when>when (?:am i|will i be) free|when do i have (?:any |some )?(?:free )?time|what time am i free)|(?:am i|will i be) (?:free|busy)|do i have (?:any |some )?(?:free )?time)"
    rf"(?: (?P<day>{DAYS}))?(?: (?:in the )?(?P<part>morning|afternoon|evening))?"
    rf"(?: at (?P<at>{_AT_CLOCK})(?: (?P<ha>[ap]m)| in the (?P<part2>morning|afternoon|evening))?| (?:from|between) (?P<a>{_AT_CLOCK})(?: (?P<h1>[ap]m))? (?:to|till|until|and) (?P<b>{_AT_CLOCK})(?: (?P<h2>[ap]m))?)?(?: (?P<day2>{DAYS}))?"
)
_PARTS = {"morning": (6, 12), "afternoon": (12, 17), "evening": (17, 22), "night": (18, 23), "": (8, 20)}
BIGGEST = Pattern(r"(?:(?:what|which) (?:are|is)|find|show|show me|list|which files are) (?:me )?the (?:biggest|largest) files? (?:in|on) (?:my |the )?(?P<where>downloads|documents|desktop|pictures|videos|music|home)(?: (?:folder|directory))?")


def _hour(said: str, half: str | None, part: str) -> tuple[int, int] | None:
    """Without am or pm, one to six are after noon and eight to twelve are not. Seven could be either."""
    from .said import clock

    if said == "noon":
        return 12, 0
    if re.fullmatch(r"(?:1[3-9]|2[0-3]):\d\d", said):
        return int(said[:2]), int(said[3:])
    if (at := clock(said)) is None:
        return None
    half = half or {"morning": "am", "afternoon": "pm", "evening": "pm"}.get(part, "")
    late = half == "pm" if half else True if at[0] <= 6 or at[0] == 12 else None if at[0] == 7 else False
    return None if late is None else (at[0] % 12 + (12 if late else 0), at[1])


_MEETINGS = r"(?:appointments|events|meetings|plans)"
_ON_TOP = Pattern(
    rf"(?:(?:is there|are there|do i have|have i got) (?:a |any )?(?:conflicts?|clash(?:es)?|overlaps?|overlapping {_MEETINGS})(?: in my calendar)?|does anything (?:overlap|clash|conflict)"
    rf"|do (?:any of )?(?:my |the )?(?:any )?{_MEETINGS} (?:overlap|clash|conflict))(?: with each other)? (?:on |for )?(?P<day>{DAYS})")


def _overlaps(text: str, today: date) -> Everyday | None:
    """ "Is there a conflict on Friday", "do any of my appointments overlap this week"."""
    if (match := _ON_TOP.fullmatch(" ".join(re.sub(r"[?!.,]+(?=\s|$)", "", text.lower().replace("’", "'")).split()))) is None:
        return None
    named = match["day"]
    day, days = (_dated(named, today), 1) if re.fullmatch(DATED, named) else _days(named, today)
    if day is None or re.search(r"\b(?:morning|afternoon|evening|night|tonight)$", named):
        return None
    last = day + timedelta(days=days - 1)
    when = {0: "today", 1: "tomorrow"}.get((day - today).days, f"on {day:%A %-d %B}") if days == 1 else f"from {day:%A} to {last:%A %-d %B}"

    def say(output: dict[str, Any]) -> str:
        rows = sorted((datetime.fromisoformat(each["start"]).replace(tzinfo=None), datetime.fromisoformat(each["end"]).replace(tzinfo=None), each["title"]) for each in output["items"])
        rows = [row for row in rows if row[1] - row[0] < timedelta(hours=23)]  # a birthday is on top of nothing
        found = [(one, other) for at, one in enumerate(rows) for other in rows[at + 1:] if other[0] < one[1]]
        if not found:
            return f"No, nothing overlaps {when}."
        said = [f"{one[2]} and {other[2]} overlap{'' if days == 1 else f' on {other[0]:%A}'} from {other[0]:%H:%M} to {min(one[1], other[1]):%H:%M}" for one, other in found]
        more = f" And {len(said) - 3} more." if len(said) > 3 else ""
        return f"Yes{f', {when}' if days == 1 else ''}: {'; '.join(said[:3])}.{more}"

    return Everyday("calendar.list", {"from_day": day.isoformat(), **({"to_day": last.isoformat()} if days > 1 else {})}, say)


def _free(text: str, now: datetime) -> Everyday | None:
    """ "Am I free tomorrow afternoon", "am I free on Friday at three" and "when am I free on Thursday"."""
    plain = re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", re.sub(r"[?!.,]+(?=\s|$)", "", text.lower().replace("’", "'")))
    match = FREE.fullmatch(" ".join(re.sub(r"(?<=\d)(?=[ap]m\b)", " ", plain).split()))
    if match is None or match["day"] and match["day2"]:
        return None
    named = match["day"] or match["day2"] or "today"
    if re.search(r"\b(?:week|weekend)$", named):
        return None
    inside = re.search(r" ?\b(morning|afternoon|evening|night|tonight)$", named)
    part = match["part"] or match["part2"] or (inside[1] if inside else "")
    part = "evening" if part == "tonight" else part
    if not (match["when"] or part or match["at"] or match["a"]):
        return None  # the whole day: with what is due and the reminders, as ever
    today = now.date()
    day = _dated(named, today) if re.fullmatch(DATED, named) else _days(named, today)[0]
    if day is None:
        return None
    first, last = _PARTS[part]
    begin, end = datetime.combine(day, time(first)), datetime.combine(day, time(last))
    if match["at"]:
        if (at := _hour(match["at"], match["ha"], part)) is None:
            return None
        begin = end = datetime.combine(day, time(*at))
    elif match["a"]:
        last_, first_ = _hour(match["b"], match["h2"], part), _hour(match["a"], match["h1"] or match["h2"], part)
        if first_ is None or last_ is None or last_ <= first_:
            return None
        begin, end = datetime.combine(day, time(*first_)), datetime.combine(day, time(*last_))
    if end < now or begin == end and begin <= now:
        return None
    if begin < now:
        begin = now.replace(second=0, microsecond=0)
    return Everyday("calendar.list", {"from_day": day.isoformat()}, _told_free(begin, end, part, match["when"] is not None, today, match["a"] is not None))


def _told_free(begin: datetime, end: datetime, part: str, when: bool, today: date, span: bool = False) -> Callable[[dict[str, Any]], str | None]:
    near = {0: "today", 1: "tomorrow"}.get((begin.date() - today).days, f"on {begin:%A %-d %B}")
    named = {"today morning": "this morning", "today afternoon": "this afternoon", "today evening": "this evening"}.get(f"{near} {part}", f"{near} {'in the ' if near.startswith('on ') else ''}{part}") if part else near

    named += f" from {begin:%H:%M} to {end:%H:%M}" if span else ""

    def say(output: dict[str, Any]) -> str | None:
        away = "".join(f" But {each['title']} is from {date.fromisoformat(each['from']):%-d %B} to {date.fromisoformat(each['until']):%-d %B}." for each in output.get("trips", ()))
        rows = [(datetime.fromisoformat(each["start"]).replace(tzinfo=None), datetime.fromisoformat(each["end"]).replace(tzinfo=None), each["title"]) for each in output["items"]]
        rows.sort()
        named_so = lambda row: f"{row[2]} is " + ("all day" if row[0] <= datetime.combine(begin.date(), time()) and row[1] >= datetime.combine(begin.date(), time(23, 59)) else f"from {row[0]:%H:%M} to {row[1]:%H:%M}")  # noqa: E731
        if begin == end:
            if busy := [row for row in rows if row[0] <= begin < row[1]]:
                return f"No, {named_so(busy[0])}.{away}"
            later = next((row for row in rows if row[0] > begin), None)
            return f"Yes, you are free {near} at {begin:%H:%M}" + (f", until {later[2]} at {later[0]:%H:%M}" if later else "") + f".{away}"
        busy = [row for row in rows if row[0] < end and row[1] > begin]
        gaps, at = [], begin
        for start, stop, _title in busy:
            if start - at >= timedelta(minutes=15):
                gaps.append((at, start))
            at = max(at, stop)
        if end - at >= timedelta(minutes=15):
            gaps.append((at, end))
        if not busy:
            return f"{'You' if when else 'Yes, you'} are free {'all day ' if when and not part else ''}{named}.{away}"
        if not gaps:
            return f"No, {' and '.join(named_so(row) for row in busy)}.{away}"
        said = [f"from {start:%H:%M} to {stop:%H:%M}" for start, stop in gaps]
        spans = " and ".join([", ".join(said[:-1]), said[-1]] if said[1:] else said)
        if when:
            return f"You are free {near} {spans}.{away}"
        return f"Partly: {' and '.join(named_so(row) for row in busy)}. You are free {spans}.{away}"

    return say


def _biggest(where: str) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        from .checkups import _human_bytes

        files = output.get("largest_files") or []
        if not files:
            return f"There are no files in {where}."
        cut = " There are more files than I could look at, so a bigger one may be missing." if output.get("truncated") else ""
        return f"The biggest in {where}: " + ", ".join(f"{Path(each['path']).name} with {_human_bytes(each['bytes'])}" for each in files[:5]) + f".{cut}"

    return say


def meant(text: str, today: date) -> Everyday | None:
    from .instant import CONTRACTIONS

    if (found := _sum(text)) is not None:
        return found

    if (back := nepali.spent_asked(text)) is not None:
        return Everyday("spending.summary", {"days": 1, **({"on": (today - timedelta(days=1)).isoformat()} if back[0] else {})}, _spent_in_nepali(*back))

    if (site := sites.asked(text)) is not None:
        return Everyday("programs.site", site)

    plain = " ".join(re.sub(r"[^\w' -]+", " ", text.lower().replace("’", "'")).split())
    plain = " ".join(CONTRACTIONS.get(each, each) for each in plain.split())
    plain = re.sub(r"^(?:please|and|so|okay|ok|well|(?:can|could) you(?: please)?(?: tell me)?) |(?: please| again| then)$", "", plain)
    plain = re.sub(r"^(?:tell|show) me (?=what (?:i have|do i have|is on|is there)\b)", "", plain)
    plain = re.sub(r"^(?:what i have|(?:is there|do i have|have i got) (?:anything|something)(?: planned)?|anything)(?= (?:on|today|tomorrow|tonight|this|next)\b)", "what do i have", plain)
    now = datetime.now()
    if (on_top := _overlaps(text, today)) is not None:
        return on_top
    if (free := _free(text, now if now.date() == today else datetime.combine(today, time()))) is not None:
        return free
    if (match := _TIME_AHEAD.fullmatch(plain)) and (count := 0.5 if match["n"] == "half an" else 1 if match["n"] in ("a", "an") else int(match["n"]) if match["n"].isdigit() else _number(match["n"])):
        ahead = timedelta(**{f"{match['unit']}s": count})
        return Everyday("time.now", {}, lambda output: f"{datetime.fromisoformat(output['local_time']) + ahead:%A, %-H:%M}.") if ahead <= timedelta(days=30) else None
    if (match := _DAY_THERE.fullmatch(plain)) and not re.search(r"\b(?:nepali|bs|ad|bikram|sambat|english|words|numbers|week|month|year|minutes?|hours?|days?|seconds?|morning|afternoon|evening|kitchen|calendar|when|if|at|and|is)\b", match["where"]):
        return Everyday("time.now", {"timezone": match["where"]})
    if match := re.fullmatch(r"what is the time difference (?:to|with|between here and) (?P<where>[\w' -]{2,40})", plain):
        return Everyday("time.now", {"timezone": match["where"]}, _apart(match["where"]))
    if match := _WHAT_DAY.fullmatch(plain):
        off = {"tomorrow": 1, "yesterday": -1}[re.search(r"tomorrow|yesterday", plain)[0]]  # type: ignore[index]
        other = today + timedelta(days=off)
        return Everyday("time.now", {}, lambda output: f"{'Tomorrow is' if off > 0 else 'Yesterday was'} {other:%A}, {other.day} {other:%B %Y}.")
    if match := _EASTER.fullmatch(plain):
        year = int(match["year"]) if match["year"] else today.year + (match["next"] is not None)
        when = easter(year)
        if not match["year"] and not match["next"] and when < today:
            when = easter(year + 1)
        return Everyday("time.now", {}, lambda output: f"Easter Sunday {'was' if when < today else 'is'} on {when.day} {when:%B %Y}. In the Orthodox churches the day is often another.")
    if match := BIGGEST.fullmatch(plain):
        return Everyday("disk.space", {"path": "~" if match["where"] == "home" else f"~/{match['where'].capitalize()}"}, _biggest(match["where"].capitalize()))
    if (match := re.fullmatch(r"(?:pick|choose|draw|give me|say|tell me|think of) (?:me )?a (?:random )?number (?:between|from) (?P<a>[\w -]+?) (?:and|to) (?P<b>[\w -]+)", plain)):
        from .said import number

        low, high = number(match["a"]), number(match["b"])
        return Everyday("chance.number", {"low": low, "high": high}) if low is not None and high is not None and low < high else None
    if match := PLANS.fullmatch(plain):
        named = next((each for each in match.groups() if each), "today")
        if re.fullmatch(DATED, named):
            if (day := _dated(named, today)) is None:
                return None
            other = next((each for each in WEEK if named.removeprefix("on ").startswith(each.lower()) and each != f"{day:%A}"), "")
            return Everyday("brief.ahead", {"days": 1, "from_day": day.isoformat()}, _one_day(today, f"{day:%-d %B} is a {day:%A}, not a {other}." if other else ""))
        first, days = _days(named, today)
        args = {"days": days, **({"from_day": first.isoformat()} if first != today else {})}
        return Everyday("brief.ahead", args, _one_day(today) if days == 1 else None)
    if (match := NUMBER.fullmatch(plain)) and _person(_who(match)):
        return Everyday("contacts.card", {"name": _who(match)}, _of_a_person("number"))
    if (match := BIRTHDAY.fullmatch(plain)) and _person(_who(match)):
        return Everyday("contacts.card", {"name": _who(match)}, _of_a_person("birthday"))
    if match := OWES.fullmatch(plain):
        return Everyday("records.list", {"kind": "owed"}, _owed(match["who"] or match["who2"] or match["who3"], not match["who2"]))
    if match := DEBTS.fullmatch(plain):
        return Everyday("records.list", {"kind": "owed"}, _debts(bool(match["mine"])))
    if match := THERE.fullmatch(plain):
        return _there(match)
    if match := WORK.fullmatch(plain):
        return Everyday("focus.spent", {"days": 1 if match["when"] == "today" else 7})
    if match := NEWS.fullmatch(plain):
        return Everyday("nepal.world_news" if match["world"] or match["world2"] else "nepal.news", {})
    if ON_SCREEN.fullmatch(plain):
        return Everyday("windows.list", {})
    if DOWNLOADED.fullmatch(plain):
        return Everyday("files.recent", {}, _downloaded)
    if match := WORKED_ON.fullmatch(plain):
        return Everyday("repos.week", {"days": 7 if match["when"] == "this week" else 1}, _worked_on)
    if (CHANGED_HERE.fullmatch(plain) or (found := CHANGED.fullmatch(plain)) and not found["when"] and not found["when2"]) and _in_a_repository(Path.cwd()):
        return Everyday("repos.look", {}, _changed_here)
    if match := CHANGED.fullmatch(plain):
        when = match["when"] or match["when2"] or "today"
        return Everyday("files.recent", {"folder": "all", "days": {"today": 1, "yesterday": 2}.get(when, 7)}, _changed(when, today))
    if match := SPENDING.fullmatch(plain):
        when = match["when"] or match["when2"] or "today"
        if when == "this month":
            return Everyday("money.month", {"month": "this"})
        if when == "yesterday":
            return Everyday("spending.summary", {"days": 1, "on": (today - timedelta(days=1)).isoformat()}, _spent("yesterday"))
        return Everyday("spending.summary", {"days": 1 if when == "today" else 7}, _spent("today" if when == "today" else "in the last seven days"))
    if match := ALARM.fullmatch(plain):
        return Everyday("reminder.list", {}, _alarm)
    if FESTIVAL.fullmatch(plain):
        return Everyday("nepal.calendar", {}, _festival)
    if BS.fullmatch(plain):
        return Everyday("nepal.date", {}, lambda output: f"{output['weekday']}, {output['bs_formatted']} ({output['bs_nepali']}).")
    if (match := FEAST.fullmatch(plain)) and (name := feast(match["name"] or match["name2"])):
        return Everyday("nepal.calendar", {"query": name}, _feast(name))
    if (match := UNTIL.fullmatch(plain)) and (day := _dated(match["day"], today)):
        return Everyday("numbers.days", {"end": day.isoformat()}, lambda output: f"{output['days']} day{'' if output['days'] == 1 else 's'}, until {day:%A %-d %B}." if output.get("supported") else None)
    if BILLS.fullmatch(plain):
        return Everyday("records.due", {"days": 30}, lambda output: None if not isinstance(output.get("items"), list) else _bills(output))
    if match := DUE.fullmatch(plain):
        return Everyday("records.last", {"what": match["what"] or match["what2"]}, _due)
    if PACKING.fullmatch(plain):
        return Everyday("records.list", {"kind": "packing"}, _packing)
    if match := CHART.fullmatch(text):
        column = (match["column"] or "").strip()
        return Everyday("files.chart", {"path": match["path"].strip("'\""), **({"column": column} if column and column.lower() not in ("data", "values", "numbers", "table") else {}), **({"kind": "bars"} if "bar" in (match["kind"] or "").lower() else {})})
    if match := USED_IN.fullmatch(text):  # in its own writing: Tax and tax are two things
        return Everyday("repos.look", {"words": match["what"] or match["what2"]}, _used(match["what"] or match["what2"]))
    if TODOS.fullmatch(plain):
        return Everyday("repos.look", {"words": "TODO, FIXME, XXX"})
    if match := THE_YEAR.fullmatch(plain):
        when = (match["when"] or ("month" if "month" in plain else "year")).split()
        return Everyday("history.review", {"period": f"last {when[-1]}" if when[0] == "last" else when[-1]})
    if match := GOT_DONE.fullmatch(plain):
        return Everyday("history.day", {"day": match["when"]})
    if WEIGHT_GOES.fullmatch(plain):
        return Everyday("records.list", {"kind": "measure", "words": "weight"}, _weight_goes)
    if match := MY_TRIP.fullmatch(plain):
        where = next((match[each] for each in ("a", "b", "c", "d") if match[each]), "")
        return Everyday("history.trip", {"trip": where} if where else {})
    if match := TIME_ON.fullmatch(plain):
        days = {"today": 1, "this week": today.weekday() + 1, "this month": today.day}[match["when"]]
        return Everyday("focus.spent", {"days": days}, _time_on((match["what"] or "").strip(), match["when"]))
    if match := STILL_TO_BUY.fullmatch(plain):
        return Everyday("records.needs", {"build": match["what"] or match["what2"]})
    if match := DID_FOR.fullmatch(plain):
        return Everyday("history.about", {"name": match["what"]}, _did_for)
    if match := WRITTEN.fullmatch(plain):
        return Everyday("records.list", {"words": match["what"]}, _written)
    if PROJECTS.fullmatch(plain):
        return Everyday("records.list", {"kind": "build"}, _projects)
    if match := DRUNK.fullmatch(plain):
        return Everyday("records.list", {"kind": "measure", "words": match["what"]}, _drunk(match["what"]))
    if match := FILAMENT_LEFT.fullmatch(plain):
        return Everyday("records.list", {"kind": "part"}, _filament_left(match["what"]))
    if match := FASTER.fullmatch(plain):
        return Everyday("records.list", {"kind": "benchmark"}, _faster(match["sport"] or match["sport2"] or ""))
    if match := PAGE.fullmatch(plain):
        return Everyday("records.last", {"what": match["what"] or match["what2"]}, _page)
    if REMINDERS.fullmatch(plain):
        return Everyday("reminder.list", {}, _alarms if "alarms" in plain else None)
    if match := WHO_HAS.fullmatch(plain):
        return Everyday("records.list", {"kind": "item", "words": match["what"]}, _who_has)
    if LAST_NOTE.fullmatch(plain):
        return Everyday("memory.saved", {}, lambda output: f"Your last note: {output['notes'][0]['content']}" if output["notes"] else None)
    if BUY.fullmatch(plain):
        return Everyday("todo.board", {"name": "shopping"})
    if TASKS.fullmatch(plain):
        return Everyday("todo.next", {}, lambda output: None if output["items"] else "No task is open.")
    if SLEPT.fullmatch(plain):
        return Everyday("wellbeing.trends", {"days": 7} if "this week" in plain else {}, _slept)
    if LOW_PARTS.fullmatch(plain):
        return Everyday("records.list", {"kind": "part"}, _low_parts)
    if re.fullmatch(r"what (?:are my|errands do i have)(?: open| other)?(?: errands)?(?: today| left| now)?|which errands are left|(?:read|show) (?:me )?my errands", plain) and "errands" in plain:
        return Everyday("todo.board", {"name": "Errands"})
    if match := LIST.fullmatch(plain):
        return Everyday("todo.board", {"name": match["name"] or match["name2"]})
    if NEXT.fullmatch(plain):
        return Everyday("calendar.next", {})
    if RAIN.fullmatch(plain):
        return Everyday("nepal.weather", {})
    if match := SINCE.fullmatch(plain):
        month, day = (12, 25) if match["day"].startswith("christmas") else (1, 1)
        when = date(today.year, month, day)
        return Everyday("numbers.days", {"end": (when if when >= today else when.replace(year=today.year + 1)).isoformat()})
    return None


def _faster(sport: str) -> Callable[[dict[str, Any]], str | None]:
    """The last two times of each distance. The sum is the program's: a model called 90 seconds 30."""
    begins = {"running": "Run", "runs": "Run", "cycling": "Ride", "swimming": "Swim", "walking": "Walk"}.get(sport, "")

    def said(output: dict[str, Any]) -> str | None:
        from .records import SPORT, pace

        found = [each for each in output.get("items") or [] if SPORT.fullmatch(each["title"]) and each["title"].startswith(begins) and "latest" in each]
        return "\n".join(f"{each['title']}: {pace(each)}{'' if 'before' in each else ', the only time so far'}." for each in found) or None

    return said


def _used(name: str) -> Callable[[dict[str, Any]], str | None]:
    """Every line with this name as a whole word, from a real search. A model that had read along said "never called" of a function that the tests call."""
    word = re.compile(rf"(?<![\w]){re.escape(name)}(?!\w)")
    defines = re.compile(rf"\b(?:def|class|function|func|fn|const|let|var|struct|interface|type|enum)\s+{re.escape(name)}\b|^\s*{re.escape(name)}\s*(?::[^=]*)?=(?!=)")

    def said(output: dict[str, Any]) -> str | None:
        if "lines" not in output:
            return None
        rows = [(each.split(":", 2)) for each in output["lines"]]
        rows = [(place, number, code.strip()) for place, number, code in (each for each in rows if len(each) == 3) if word.search(code)]
        if not rows:
            return f"{name} stands nowhere in {output['name']}." if output["count"] == len(output["lines"]) else None
        made, uses = ([row for row in rows if bool(defines.search(row[2])) is kind] for kind in (True, False))
        shown = lambda some: [f"- {place}:{number}: {code[:120]}" for place, number, code in some]  # noqa: E731
        more = [f"These are from the first {len(output['lines'])} of {output['count']} lines."] if output["count"] > len(output["lines"]) else []
        hidden = [f"Not searched, because it may hold secrets: {', '.join(output['not_shown'])}"] if output.get("not_shown") else []
        return "\n".join([*(["Defined:", *shown(made)] if made else []), *(["Used:", *shown(uses)] if uses else ["Used nowhere else in this project."]), *more, *hidden])

    return said


def _page(output: dict[str, Any]) -> str | None:
    """Only what is written down: a model adds the length of the book from memory."""
    item = output["item"]
    if item["kind"] != "reading" or "page" not in item:
        return None
    length = item["fields"].get("length")
    return f"You are on page {item['page']:g}" + (f" of {length:g}" if length else "") + f" of {item['title']}."


def _packing(output: dict[str, Any]) -> str | None:
    """What is not packed yet. None when nothing is kept as packing: then it may be a list of that name."""
    rows = [each for each in output["items"] if not each.get("closed_at") and (each["kind"] == "packing" or "pack" in each["title"].lower())]
    return "\n".join(f"{each['title']}, {_of_all(each)}: " + ", ".join(step.partition(". ")[2] for step in each["steps_left"]) if each["steps_left"] else f"{each['title']}: everything is packed" for each in rows) or None


def _of_all(item: dict[str, Any]) -> str:
    left, whole = len(item["steps_left"]), len(item["fields"].get("steps") or [])
    return f"{left} of {whole} left" if left < whole else "nothing is packed yet"


def _filament_left(what: str) -> Callable[[dict[str, Any]], str | None]:
    def said(output: dict[str, Any]) -> str | None:
        wanted = set() if what == "filament" else set(what.split())
        found = [each for each in output["items"] if (title := each["title"].lower()).startswith("g ") and title.endswith("filament") and wanted <= set(title.split())]
        return "\n".join(f"{each['title'][2:]}: {each['count']:g} g left." for each in found) or None

    return said


def _low_parts(output: dict[str, Any]) -> str | None:
    """Those at their limit, or used up. None when no parts are counted: the model may know what is meant."""
    if not output["items"]:
        return None
    short = [f"{each['title']}: {each['count']:g} left" + (f" ({each['fields']['place']})" if each["fields"].get("place") else "") for each in output["items"] if each.get("short")]
    few = min((each for each in output["items"] if not each.get("short")), key=lambda each: each["count"], default=None)
    return "\n".join(short) or f"None is at its limit. The fewest are {few['title']}: {few['count']:g}. \"Tell me when only 2 {few['title']} are left\" sets a limit."


WEIGHT_GOES = Pattern(r"(?:is my weight going (?:up|down)|am i (?:losing|gaining) weight|(?:did|have) i (?:lose|lost|gain|gained)(?: any)? weight|how is my weight(?: going| doing)?)(?: lately| recently| now)?")
WRITTEN = Pattern(r"what (?:did i write(?: down)?|have i written(?: down)?|did i note(?: down)?) (?:about|on|for) (?:the |my |our )?(?P<what>[\w-]+(?: [\w-]+){0,3})")


def _weight_goes(output: dict[str, Any]) -> str | None:
    kept = next((each for each in output["items"] if each["title"].lower() == "weight"), None)
    if not kept or "latest" not in kept:
        return None
    if "first" not in kept:
        return f"Only one day is noted so far: {kept['latest']:g} kg. Tell me again in a few days, and I can compare."
    against = lambda then: f"{abs(change):g} kg {'less' if change < 0 else 'more'} than" if (change := round(kept["latest"] - then["value"], 2)) else "the same as"  # noqa: E731
    named = lambda then: f"on {date.fromisoformat(then['on_date']):%A %-d %B %Y} ({then['value']:g})"  # noqa: E731
    said = f"{kept['latest']:g} kg, {against(kept['before'])} {named(kept['before'])}"
    return said + (f", and {against(kept['first'])} {named(kept['first'])}, the first one." if kept["first"] != kept["before"] else ".")


CHART = re.compile(r"\W*(?:please )?(?:(?:can|could) you )?(?:(?:make|draw|show|give|create)(?: me)? (?:a |the )?(?P<kind>line |bar )?(?:chart|graph|plot|diagram|curve) (?:of|for|with|from) |(?:plot|chart|graph) )(?:the )?(?:(?P<column>[\w %°/-]{1,40}?) (?:in|from|of) (?:the )?)?(?P<path>'[^']+\.(?:csv|tsv)'|\"[^\"]+\.(?:csv|tsv)\"|[^\s'\"]+\.(?:csv|tsv))(?: please)?\W*", re.I)
MY_TRIP = Pattern(r"what do (?:i|we) (?:still )?(?:have|need) to do before (?:the|my|our) (?:next )?trip(?: to (?P<a>[\w ]{3,30}))?|(?:am i|are we|is everything) ready for (?:(?:the|my|our) (?:next )?trip(?: to (?P<b>[\w ]{3,30}))?)|how is (?:the|my|our) trip(?: to (?P<c>[\w ]{3,30}?))?(?: looking| coming along| going)?"
                  r"|(?:tell me about|show(?: me)?|what about) (?:my|our|the) (?:next )?trip(?: to (?P<d>[\w ]{3,30}))?")
TIME_ON = Pattern(r"how (?:long|much|many hours) (?:did i|have i) (?:stud(?:y|ied)|work(?:ed)?|practi[cs]ed?|learn(?:ed)?)(?: (?:on |for )?(?:the |my )?(?P<what>(?!today|this)[\w-]+(?: (?!today|this)[\w-]+){0,3}))? (?P<when>today|this week|this month)(?: so far)?")


def _time_on(what: str, when: str) -> Callable[[dict[str, Any]], str | None]:
    """The minutes of today or this week, with what they were for."""
    def say(output: dict[str, Any]) -> str | None:
        words = {each for each in re.findall(r"\w{3,}", what.lower()) if each not in ("the", "for")}
        rows = {title: minutes for title, minutes in output["by_title"].items() if words <= set(re.findall(r"\w+", title.lower()))}
        if not rows:
            return f"Nothing is noted for {when} yet. Tell me, for example: I studied for the exam for 45 minutes." if not what else None
        long = lambda many: " ".join(part for part in (f"{int(many // 60)} hour{'' if many // 60 == 1 else 's'}" if many >= 60 else "", f"{round(many % 60)} minute{'' if round(many % 60) == 1 else 's'}" if many % 60 else "") if part)  # noqa: E731
        if len(rows) == 1:
            return f"{long(sum(rows.values()))} {when}, on {next(iter(rows))}."
        return "\n".join([f"{long(sum(rows.values()))} {when}:", *(f"- {title}: {long(minutes)}" for title, minutes in rows.items())])
    return say


STILL_TO_BUY = Pattern(r"(?:what|which parts) (?:do i|do we) (?:still )?(?:need|have) (?:to (?:buy|get|order) )?for (?:the |my |our )(?P<what>[\w-]+(?: [\w-]+){0,3}?)(?: project| build)?|what (?:is|are) (?:still )?missing for (?:the |my |our )(?P<what2>[\w-]+(?: [\w-]+){0,3}?)(?: project| build)?")
DID_FOR = Pattern(r"what (?:did i do|have i done|did we do)(?: so far)? (?:for|on|with) (?:the |my |our )(?P<what>[\w-]+(?: [\w-]+){0,3}?)(?: project| build)?(?: so far)?")


def _did_for(output: dict[str, Any]) -> str | None:
    """The entries of a project, the oldest first. None when it is about something else: then the model has it."""
    rows = [each for each in output["items"] if each["ref"].startswith(("build ", "time ")) and ": worked on" in each["text"] or each["ref"].startswith("time ")]
    if not rows or len({each["ref"] for each in rows if each["ref"].startswith("build ")}) > 1:
        return None
    title = rows[0]["text"].split(": ", 1)[0]
    lines = [f"- {date.fromisoformat(each['day']):%-d %B}: {re.sub(r'^worked on(?:, )?', '', each['text'].split(': ', 1)[-1]) or 'worked on it'}" for each in reversed(rows) if each["day"]]
    return "\n".join([f"{title}:", *lines])


def _written(output: dict[str, Any]) -> str | None:
    """Out of the records. None when nothing is there: it may be in a file or a note."""
    rows = [(each["title"], " ".join(note.split()), each["last"]) for each in output["items"] if (note := (each["last"] or {}).get("note") or each["fields"].get("about") or each["fields"].get("note") or "")]
    if len(rows) != 1:
        return None
    [(title, note, last)] = rows
    when = f", {date.fromisoformat(last['on_date']):%-d %B %Y}" if last and last.get("note") else ""
    return f"{title}{when}: {note[:600]}"


PROJECTS = Pattern(r"(?:what are|show(?: me)?|list|which are) (?:all )?(?:my|the) (?:current |open |own )?projects|(?:what|which) projects (?:do i have|have i got|am i working on)(?: right now| now| open)?")
DRUNK = Pattern(r"how (?:much|many (?:glasses|cups|bottles) of) (?P<what>water|coffee|tea|juice|milk) (?:did i (?:drink|have)|have i (?:drunk|had|drank))(?: so far)?(?: today)?(?: so far)?")


def _projects(output: dict[str, Any]) -> str | None:
    """Each with the last thing written about it. None when there is none: then it may be about code."""
    rows = [(each["title"], each["last"], (each["last"] or {}).get("note") or each["fields"].get("about") or "") for each in output["items"]]
    said = [title + (f": {short if len(short) <= 120 else short[:117] + '...'}" if (short := " ".join(note.split())) and short.lower() != title.lower() else "") for title, _last, note in rows]
    return "\n".join([f"{len(said)} projects:", *(f"- {each}" for each in said)]) if said[1:] else f"One project: {said[0]}" if said else None


def _drunk(what: str) -> Callable[[dict[str, Any]], str | None]:
    def say(output: dict[str, Any]) -> str | None:
        kept = next((each for each in output["items"] if each["title"].lower() == what), None)
        if not kept or not (kept.get("today") or kept["last"]):
            return None
        return f"{kept['today']} of {what} today." if kept.get("today") else f"No {what} is noted for today."
    return say


def _slept(output: dict[str, Any]) -> str:
    nights = [each["sleep_hours"] for each in output["entries"] if each.get("sleep_hours") is not None]
    if not nights:
        return "Nothing is noted about your sleep yet. Tell me in the morning: I slept seven hours."
    if not nights[1:]:
        return f"One night is noted: {nights[0]:g} hours."
    return f"{output['averages']['sleep_hours']:g} hours a night on average, over {len(nights)} nights of the last {output['days']} days. The last one was {nights[-1]:g} hours."


def _bills(output: dict[str, Any]) -> str:
    rows = [said for each in output["items"] if each.get("kind") == "bill" and (said := _due({"item": each}))]
    return "\n".join(rows) or "No bill is due in the next 30 days."
