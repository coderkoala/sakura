"""Instant answers without a model: match a typed capability's declared examples, run it, format its short answer.

The rules are in docs/rebuild/PLAN.md and in the R23 entry of the build notes. A capability only takes part when
it changes nothing, declares example questions with their arguments, and has a plain answer. One unexplained word
sends the question to the model; so does more than one capability fitting, or nothing found by a lookup.
"""

import re
from datetime import datetime
import time
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable

from .later import Pattern
from . import bench
from . import asked as counting, sites
from .contacts import city_today
from .nepal import long_weekends
from .nepali import now_said
from .system import local_timezone_name
from .everyday import Everyday, closest, meant
from .said import foreign_money
from .books import _stem
from .capabilities import ArgSpec, Capability, CapabilityError
from .executor import ExecutionResult

# About fifty words that cannot change what is asked. "why", "how", "not", "can", "if" and "was" are not here.
FILLER = frozenset(
    """
    a an the this that these those my mine our your yours his her hers its their theirs
    me you i we they us them it please now currently just really quite very only also too
    still even some any all there here ever what whats
    """.split()
)
QUESTION_STARTS = frozenset(
    """
    what whats how where which who whom whose when why is are am do does did can could
    would should will shall may might have has had was were
    """.split()
)
CONTRACTIONS = {
    "what's": "what is",
    "how's": "how is",
    "where's": "where is",
    "who's": "who is",
    "when's": "when is",
    "it's": "it is",
    "that's": "that is",
    "there's": "there is",
    "whats": "what is",
    "i'm": "i am",
    "don't": "do not",
    "doesn't": "does not",
    "isn't": "is not",
    "aren't": "are not",
    "can't": "can not",
    "cannot": "can not",
    "won't": "will not",
    "didn't": "did not",
    "wasn't": "was not",
    "weren't": "were not",
    "i've": "i have",
    "i'll": "i will",
    "let's": "let us",
}
NO_FREE = frozenset({"and", "because"})
MOST_WORDS = 4  # in a free name


class TemplateError(ValueError):
    pass


_LONGEST_FIRST = [(old, re.compile(rf"(?<!\w){re.escape(old)}(?!\w)"), f" {new} ") for old, new in sorted(CONTRACTIONS.items(), key=lambda item: -len(item[0]))]


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text)).lower().replace("’", "'").replace("‘", "'")
    for old, pattern, new in _LONGEST_FIRST:
        if old in text:
            text = pattern.sub(new, text)
    text = re.sub(r"\b([a-z])'s\b", r"\1", text)
    text = text.replace("'", "")
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = text.replace("×", " times ").replace("÷", " divided by ")
    text = text.replace("+", " plus ").replace("*", " times ")
    text = re.sub(r"\s-+\s", " minus ", text)
    text = re.sub(r"(?<!\d)/", " ", text)
    text = re.sub(r"/(?!\d)", " ", text)
    return text


def tokens_of(text: str) -> list[str]:
    # A clock time such as 15:00 stays one token; other words use the usual separators.
    return re.findall(r"\d{1,2}:\d{2}(?::\d{2})?|[\w]+(?:[./-][\w]+)*%?", normalize(text))


def _canonical_factory(capability: Capability):
    raw = {str(key).lower(): str(value).lower() for key, value in capability.aliases}

    def canon(token: str) -> str:
        seen = set()
        while token in raw and token not in seen:
            seen.add(token)
            token = raw[token]
        return token

    return canon


def _value_tokens(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, bool):
        return tokens_of("true" if value else "false")
    if isinstance(value, (int, float)):
        return tokens_of(str(value))
    if isinstance(value, str):
        return tokens_of(value)
    return []


def _find_span(haystack: list[str], needle: list[str], used: set[int]) -> int | None:
    if not needle:
        return None
    for start in range(0, len(haystack) - len(needle) + 1):
        if any(index in used for index in range(start, start + len(needle))):
            continue
        if haystack[start : start + len(needle)] == needle:
            return start
    return None


@dataclass
class Unit:
    kind: str  # "literal" or "slot"
    text: str = ""
    name: str = ""
    spec: ArgSpec | None = None
    leading_filler: bool = False


@dataclass
class Template:
    phrase: str
    units: list[Unit]
    fixed: dict[str, Any]
    question_like: bool


@dataclass(frozen=True)
class Match:
    capability: Capability
    args: dict[str, Any]
    example: str
    coverage: float
    matched_units: int = 0
    rank: tuple[int, int, int] = (0, 0, 0)


def compile_example(capability: Capability, phrase: str, example_args: dict[str, Any]) -> Template:
    raw_tokens = tokens_of(phrase)
    canon = _canonical_factory(capability)
    slots: dict[int, tuple[str, ArgSpec, int, bool]] = {}
    fixed: dict[str, Any] = {}
    used: set[int] = set()
    for name, spec in capability.args.items():
        if name not in example_args:
            continue
        value = example_args[name]
        wanted = _value_tokens(value)
        start = _find_span(raw_tokens, wanted, used)
        if start is None:
            if wanted:
                canonical_tokens = [canon(token) for token in raw_tokens]
                canonical_wanted = [canon(token) for token in wanted]
                start = _find_span(canonical_tokens, canonical_wanted, used)
        if start is None:
            fixed[name] = value
            continue
        for index in range(start, start + len(wanted)):
            used.add(index)
        leading_filler = bool(wanted) and (wanted[0] in FILLER or canon(wanted[0]) in FILLER)
        slots[start] = (name, spec, len(wanted), leading_filler)
    units: list[Unit] = []
    index = 0
    while index < len(raw_tokens):
        if index in slots:
            name, spec, length, leading_filler = slots[index]
            units.append(Unit("slot", name=name, spec=spec, leading_filler=leading_filler))
            index += length
            continue
        token = canon(raw_tokens[index])
        if token not in FILLER:
            units.append(Unit("literal", text=token))
        index += 1
    phrase_tokens = raw_tokens
    question_like = bool(phrase_tokens and phrase_tokens[0] in QUESTION_STARTS) or phrase.strip().endswith("?")
    if not any(unit.kind == "slot" or unit.text not in FILLER for unit in units):
        raise TemplateError(f"example {phrase!r} has nothing to match")
    return Template(phrase, units, fixed, question_like)


def _slot_values(spec: ArgSpec, segment: list[str], canon) -> Any:
    if spec.type == "int":
        raw = segment[0].replace(",", "").replace("%", "")
        if not re.fullmatch(r"[+-]?\d{1,300}", raw):  # Python refuses numbers of thousands of digits
            return None
        return int(raw)
    if spec.type == "bool":
        raw = segment[0]
        if raw in ("true", "yes", "1"):
            return True
        if raw in ("false", "no", "0"):
            return False
        return None
    if spec.choices:
        token = canon(segment[0])
        for choice in spec.choices:
            if canon(str(choice).lower()) == token:
                return choice
        return None
    return " ".join(segment)


def _vocabulary(capability: Capability, canon) -> set[str]:
    """The words of all of this capability's examples, so a question may use a word from another example."""
    words: set[str] = set()
    for phrase, args in capability.examples:
        for token in tokens_of(phrase):
            token = canon(token)
            if token not in FILLER:
                words.add(token)
        for value in (args or {}).values():
            for token in _value_tokens(value):
                token = canon(token)
                if token not in FILLER:
                    words.add(token)
    return words


def match_template(
    capability: Capability,
    template: Template,
    raw_tokens: list[str],
    canon,
    *,
    command: bool,
    vocabulary: set[str] | None = None,
) -> tuple[dict[str, Any], float] | None:
    if not template.units:
        return None
    q = [canon(token) for token in raw_tokens]
    filler = [token in FILLER or canon(token) in FILLER for token in raw_tokens]
    if vocabulary is None:
        vocabulary = _vocabulary(capability, canon)
    known = [filler[i] or (not command and q[i] in vocabulary) for i in range(len(q))]
    units = template.units
    literal_total = sum(1 for unit in units if unit.kind == "literal")
    memo: dict[tuple[int, int], tuple[tuple[int, int, int], dict[str, Any]] | None] = {}

    def parse_slot(unit: Unit, qi: int) -> list[tuple[int, Any]]:
        spec = unit.spec
        assert spec is not None
        if qi >= len(q):
            return []
        if spec.type == "int" or spec.type == "bool" or spec.choices:
            value = _slot_values(spec, raw_tokens[qi : qi + 1], canon)
            return [(1, value)] if value is not None else []
        if filler[qi] and not unit.leading_filler:
            return []
        options: list[tuple[int, Any]] = []
        for length in range(1, min(MOST_WORDS, len(q) - qi) + 1):
            segment = raw_tokens[qi : qi + length]
            if any(token.lower() in NO_FREE or canon(token).lower() in NO_FREE for token in segment):
                break
            value = _slot_values(spec, segment, canon)
            if value is not None:
                options.append((length, value))
        return options

    def solve(qi: int, ti: int) -> tuple[tuple[int, int, int], dict[str, Any]] | None:
        key = (qi, ti)
        if key in memo:
            return memo[key]
        if qi == len(q):
            answer: tuple[tuple[int, int, int], dict[str, Any]] | None = ((0, 0, 0), {})
            memo[key] = answer
            return answer
        if ti == len(units):
            answer = ((0, 0, 0), {}) if all(known[qi:]) else None
            memo[key] = answer
            return answer
        unit = units[ti]
        best: tuple[tuple[int, int, int], dict[str, Any]] | None = None

        def consider(candidate: tuple[tuple[int, int, int], dict[str, Any]] | None) -> None:
            nonlocal best
            if candidate is None:
                return
            if best is None or candidate[0] > best[0]:
                best = candidate

        if unit.kind == "slot":
            for length, value in parse_slot(unit, qi):
                rest = solve(qi + length, ti + 1)
                if rest is not None:
                    consider(((rest[0][0] + 1, rest[0][1], rest[0][2] + length), {unit.name: value, **rest[1]}))
        elif qi < len(q) and q[qi] == unit.text:
            rest = solve(qi + 1, ti + 1)
            if rest is not None:
                consider(((rest[0][0] + 1, rest[0][1] + 1, rest[0][2]), rest[1]))
        if known[qi]:
            consider(solve(qi + 1, ti))
        # skipping a template unit reduces coverage; a command short form must be complete
        if not command:
            consider(solve(qi, ti + 1))
        memo[key] = best
        return best

    solved = solve(0, 0)
    if solved is None:
        return None
    (matched, literal_matched, slot_tokens), extracted = solved
    total = len(units)
    if command and matched != total:
        return None
    coverage = matched / total
    if coverage <= 0.5:
        return None
    if literal_total and literal_matched / literal_total <= 0.8:
        return None
    args = {**template.fixed, **extracted}
    try:
        checked = capability.validate(args)
    except CapabilityError:
        return None
    return checked, coverage, (matched, literal_matched, slot_tokens)


_READY: dict[int, tuple[Capability, Any, list[Template], set[str]]] = {}


def _ready(capability: Capability) -> tuple[list[Template], set[str]]:
    """The examples of a tool, taken apart once and not again for every question."""
    kept = _READY.get(id(capability))
    if kept is None or kept[0] is not capability or kept[1] is not capability.examples:
        if len(_READY) > 2000:  # many registries, as in the tests
            _READY.clear()
        kept = _READY[id(capability)] = (capability, capability.examples, _compiled(capability), _vocabulary(capability, _canonical_factory(capability)))
    return kept[2], kept[3]


def _compiled(capability: Capability) -> list[Template]:
    templates = []
    for phrase, args in capability.examples:
        try:
            templates.append(compile_example(capability, phrase, dict(args or {})))
        except TemplateError:
            continue
    return templates


POINTS = {"it", "that", "them", "those"}


def find_match(text: str, capabilities: Iterable[Capability], *, require_ready: bool = True) -> Match | None:
    raw_tokens = tokens_of(text)
    if not raw_tokens:
        return None
    command = raw_tokens[0] not in QUESTION_STARTS and not str(text).strip().endswith("?")
    candidates: list[Match] = []
    for capability in capabilities:
        if require_ready and (capability.answer_fn is None or capability.risk != frozenset({"read"})):
            continue
        if not capability.examples:
            continue
        canon = _canonical_factory(capability)
        templates, vocabulary = _ready(capability)
        best: Match | None = None
        for template in templates:
            if template.question_like != (not command):
                continue
            found = match_template(capability, template, raw_tokens, canon, command=command, vocabulary=vocabulary)
            if found is None:
                continue
            args, coverage, rank = found
            if best is None or (coverage, rank) > (best.coverage, best.rank):
                best = Match(capability, args, template.phrase, coverage, rank[0], rank)
        if best is not None:
            candidates.append(best)
    if not candidates:
        return None
    if len(candidates) > 1:
        # The one that matched more of the user's literal words is the more specific fit: "who is listening on
        # port 8080" is ports.port, not a free-name contact card. Equally specific fits still go to the model.
        most_literal = max(match.rank[1] for match in candidates)
        candidates = [match for match in candidates if match.rank[1] == most_literal]
    if len(candidates) != 1:
        return None
    if (POINTS & set(raw_tokens)) - set(tokens_of(candidates[0].example)):
        return None  # "when do I have to pay it" is about what was said before, and not about tax
    return candidates[0]


COUNTED = "counted"


@dataclass
class InstantAnswer:
    capability_id: str
    args: dict[str, Any]
    answer: str
    lines: list[str]
    result: Any
    matched_example: str = ""
    elapsed_ms: int = 0

    @property
    def provenance(self) -> str:
        return "provenance: counted here, without the model" if self.capability_id == COUNTED else f"provenance: deterministic capability ({self.capability_id})"


def _on_lists(app: Any) -> list[str]:
    """What is open on the lists: for somebody who asks what there is to do, that is the same thing."""
    from .phonebox import _boards, rows_of

    out = []
    for path in sorted(_boards(app).glob("*.txt"))[:5]:
        if not path.is_symlink() and (rows := [what for done, what in rows_of(path.read_text(encoding="utf-8")) if not done]):
            out.append(f"On {path.stem}: {', '.join(rows[:10])}" + (f" and {len(rows) - 10} more" if rows[10:] else ""))
    return out


def _everyday(app: Any, text: str, started: float) -> InstantAnswer | None:
    """A question of every day. None when it is none, or when nothing was found that it could be about."""
    asked = meant(text, city_today())
    if asked is None and not (app.web and app.web.enabled) and (site := sites.on_the_web(text)):
        asked = Everyday("programs.site", site)
    if asked is None or not app.registry.has(asked.capability):
        return None
    ctx, capability = app.executor.context(), app.registry.get(asked.capability)
    result = app.executor.execute(asked.capability, asked.args, actor="user", source="deterministic", ctx=ctx)
    if asked.capability == "contacts.card" and result.ok and not result.output["found"] and app.contacts and (name := closest(asked.args["name"], [each["name"] for each in app.contacts.list()])):
        result = app.executor.execute(asked.capability, {"name": name}, actor="user", source="deterministic", ctx=ctx)
    if result.status != "succeeded" and asked.capability not in ("nepal.weather", "programs.site", "time.now"):
        return None  # perhaps it is about something else
    said = result.error if result.status != "succeeded" else asked.say(result.output or {}) if asked.say else None
    if result.ok and said is None and (asked.say is None or asked.capability == "todo.next"):
        said = capability.answer_fn(ctx, result.args, result.output or {})
    lines = said.splitlines() if isinstance(said, str) else [str(each) for each in said or ()]
    lines = [each for each in lines if each.strip()]
    if asked.capability == "todo.next":
        lines += _on_lists(app)
    return InstantAnswer(capability.id, result.args, "\n".join(lines), lines, result, text, int((time.monotonic() - started) * 1000)) if lines else None


def _part_meant(text: str) -> str:
    """Whoever asks about the disk does not want to hear about the graphics card."""
    parts = {name for word, name in (("disk", "Disk"), ("drive", "Disk"), ("storage", "Disk"), ("memory", "Memory"), ("ram", "Memory")) if re.search(rf"\b{word}s?\b", text, re.I)}
    return parts.pop() if len(parts) == 1 else ""


def is_looked_up(app: Any, text: str) -> bool:
    """Whether `answer_now` is likely to have the answer, so that nobody waits for a model that is still loading. Nothing is run."""
    text = foreign_money(text)
    asked = meant(text, city_today())
    return asked is not None and app.registry.has(asked.capability) or find_match(text, app.registry.list(), require_ready=True) is not None


_WHO_WAS = re.compile(r"who(?:'s| is| was) (?P<name>(?!the |a |an )[^\W\d_][\w.'-]*(?: [\w.'-]+){1,4})", re.I)
_WHAT_IS = re.compile(r"what(?:'s| is| was| are| were) (?P<the>an? |the )?(?P<name>[^\W\d_][\w'-]*(?: [\w'-]+){0,4})", re.I)
_POINTS_ELSEWHERE = frozenset("i me my mine we us our you your he him his she her it its they them their this that these those here there new next left wrong up on off going happening today tomorrow yesterday tonight now".split())
ENCYCLOPEDIAS = ("wikipedia", "wikipedia-simple")


def _years(match: re.Match[str]) -> str:
    """Of the brackets behind a name only the years of a life: the rest is how it is written elsewhere, and nobody wants to hear that."""
    if lived := re.search(r"(?<!\d)(\d{3,4})\s*[–-]\s*(?:[^()\d]*\d{0,2}[^()\d]*)(?<!\d)(\d{3,4})(?!\d)", match[0]):
        return f", {lived[1]} to {lived[2]},"
    return f", born in {born[1]}," if (born := re.search(r"\bborn\b[^()]*?(?<!\d)(\d{4})(?!\d)", match[0])) else ""


def first_sentences(text: str, most: int = 55) -> str:
    """What an article says first, as one would read it out: one sentence, or two when they are short."""
    text = " ".join(line for line in text.removesuffix(" …").splitlines() if not line.lstrip().startswith("|"))
    while (plain := re.sub(r"\s*\([^()]*\)", _years, text)) != text:
        text = plain
    text = re.sub(r"\s+([,.;:])", r"\1", re.sub(r",(?:\s*,)+", ",", re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]", "", text)))).strip()
    out = ""
    for each in re.findall(r".+?(?<!\b[A-Z])(?<!\b(?:Mr|Dr|St|vs|ca))[.!?](?= [A-Z\"“]|$)", text)[:2]:
        if out and len(f"{out} {each}".split()) > most:
            break
        out = f"{out} {each.strip()}".strip()
    return out


def _introduced(app: Any, text: str, started: float) -> InstantAnswer | None:
    """ "Who was Marie Curie?" and "what is photosynthesis?", from the encyclopedia on this computer. None when it could be about somebody or something of the user's own."""
    plain = re.sub(r"[?.!\s]+$", "", text.strip()).replace("’", "'")
    who = _WHO_WAS.fullmatch(plain)
    match = who or _WHAT_IS.fullmatch(plain)
    if not match or not app.registry.has("reference.search"):
        return None
    name = match["name"]
    said = re.findall(r"\w+", name.lower())
    kept = next((each for each in ENCYCLOPEDIAS if each in app.reference.books.slugs()), None)
    if kept is None or _POINTS_ELSEWHERE & set(said):
        return None
    if not who and (match["the"] or "").lower().strip() == "the" and (len(said) < 2 or name == name.lower()):
        return None  # "what is the plan" is about something that was spoken of
    if app.reference.which(name) or not who and len(said) == 1 and any(each["title"].lower().startswith(f"{said[0]}(") for each in app.reference.search(name, "man", 2)):
        return None  # a command, or something to program with
    if app.contacts and any(set(said) & set(re.findall(r"\w+", each["name"].lower())) for each in app.contacts.list()):
        return None
    if app.memory and any(set(said) <= set(re.findall(r"\w+", str(each.get("text") or each.get("content") or "").lower())) for each in app.memory.search(name, limit=5)):
        return None
    result = app.executor.execute("reference.search", {"query": name, "set": kept, "limit": 1}, actor="user", source="deterministic", ctx=app.executor.context())
    if not result.ok or not result.output["found"]:
        return None
    first = result.output["found"][0]
    title = first["from"].partition(": ")[2]
    begins = first["text"][:400]
    called = set(said) == set(re.findall(r"\w+", re.sub(r"\([^()]*\)", "", title).lower()))
    also = "," not in title and all(re.search(rf"\b{_stem(word)}", first["text"][:250].lower()) for word in said)  # "a virtual private network (VPN) is"
    if not (called or also) or "," in title or re.search(r"\bmay (?:also )?refer to\b|\bcan refer to\b", first["text"]):
        return None  # another article, or a list of what is called so
    if who and not re.search(r"\([^()]*\d{3,4}", re.sub(r"\([^()\d]*\)", "", begins)):
        return None  # no person
    answer = first_sentences(first["text"])
    if not re.search(r"\b(?:is|was|are|were)\b", answer) or not who and (match["the"] or "").lower().strip() in ("a", "an") and re.search(r"\b(?:country|city|town|village|municipality)\b", answer[:160]):
        return None  # "a turkey" is no country
    return InstantAnswer("reference.search", result.args, f"From Wikipedia: {answer}", [f"From Wikipedia: {answer}"], result, text, int((time.monotonic() - started) * 1000))


CHANGES = Pattern(r"(?i)\W*(?:(?:please|can you|could you) )*(?:note|write|remember|remind|add|put|send|tell|say|call|name|make|create|set|spent|i\b)")
SHORTHAND = {"tmrw": "tomorrow", "tmr": "tomorrow", "tmrrw": "tomorrow", "tomorow": "tomorrow", "tommorow": "tomorrow", "tommorrow": "tomorrow", "yday": "yesterday", "yest": "yesterday", "wknd": "weekend", "wat": "what", "wht": "what", "wats": "what's",
             "whats": "what's", "hows": "how's", "whens": "when's", "wheres": "where's", "mcuh": "much", "muhc": "much", "hw": "how", "waht": "what", "teh": "the", "u": "you", "ur": "your", "pls": "please", "plz": "please", "shoping": "shopping", "calender": "calendar",
             "remiders": "reminders", "reminers": "reminders", "wether": "weather", "wheather": "weather", "temprature": "temperature", "birthdy": "birthday", "bday": "birthday", "mon": "monday", "tue": "tuesday", "tues": "tuesday", "wed": "wednesday",
             "thu": "thursday", "thur": "thursday", "thurs": "thursday", "fri": "friday"}  # "sat" and "sun" are words of their own
_SHORT = Pattern(r"(?i)(?<![\w'./@-])(?:" + "|".join(sorted(SHORTHAND, key=len, reverse=True)) + r")(?![\w'/@-]|\.\w)")


def longhand(text: str) -> str:
    """ "whats on tmrw" as "what's on tomorrow", for a question that is typed in a hurry. Never for what is to be written down: those are the user's own words."""
    text = re.sub(r"(?i)\bhow (?:much|mcuh|muhc) is (?=\d[\d.,]* ?(?:%|percent) of \d)", "what is ", text)
    return _SHORT.sub(lambda each: SHORTHAND[each[0].lower()], text) if len(text) <= 80 and not re.search(r"[\"“”:`]", text) else text


def answer_now(app: Any, text: str) -> InstantAnswer | None:
    """Match, run through the executor, and format a short answer. None means: let the model have the question."""
    started = time.monotonic()
    found = _matched(app, text, started) or _counted(text, started) or _introduced(app, text, started)
    if found is None and (meant := longhand(text)) != text and not CHANGES.match(meant):
        found = _matched(app, meant, started) or _counted(meant, started)
    return found


def _counted(text: str, started: float) -> InstantAnswer | None:
    """What is only counted, such as "5 feet 8 inches in centimetres". No tool is needed for it."""
    today = city_today()
    said = counting.settled(text) or bench.reckoned(text) or counting.reckoned(text, today) or counting.sunset(text, today) or counting.midnight(text, datetime.now().astimezone()) or now_said(text, datetime.now().astimezone()) or (long_weekends(text, today) if local_timezone_name() in ("Asia/Kathmandu", "Asia/Katmandu") else None)
    if not said:
        return None
    return InstantAnswer(COUNTED, {}, said, said.splitlines(), ExecutionResult("", COUNTED, "succeeded", "user", "deterministic", output={"answer": said}), text, int((time.monotonic() - started) * 1000))


# "The time in the video", "the other list", "the letters of my name": the quick tools take these words for a city, for the name of a list, and for the text itself.
POINTS_AT = Pattern(r"(?i)\btime (?:is it )?in (?:the|this|that|my|your|a) (?!us\b|usa\b|uk\b|netherlands\b|philippines\b|maldives\b|united\b|uae\b|czech\b|bahamas\b|vatican\b)|\bon (?:the|my) (?:other|first|second|last|old|new|next) lists?\b"
                    r"|\bhow many letters (?:are in|in|does) (?:my|his|her|their|your|our)\b")


MORNING = Pattern(r"(?i)\W*(?:(?:hi|hey|hello)\W+)?good morning(?:\W+sakura)?\W*")


def _matched(app: Any, text: str, started: float) -> InstantAnswer | None:
    text = foreign_money(text)
    if POINTS_AT.search(text):
        return None
    if MORNING.fullmatch(text) and getattr(app.routines.routines.get("morning"), "builtin", True) and (day := _matched(app, "what do I have today", started)) is not None:
        return replace(day, answer=f"Good morning. {day.answer}", lines=[f"Good morning. {day.lines[0]}", *day.lines[1:]])
    if (plain := _everyday(app, text, started)) is not None:
        return plain
    match = find_match(text, app.registry.list(), require_ready=True)
    if match is None:
        return None
    capability = match.capability
    ctx = app.executor.context()
    if capability.id == "docs.compare" and not any(re.search(r"[./~]", str(each)) or (Path(ctx.cwd) / str(each)).exists() for each in match.args.values()):
        return None  # "the difference between a virus and bacteria" is not about two files
    result = app.executor.execute(
        capability.id, match.args, actor="user", source="deterministic", ctx=ctx
    )
    if capability.id == "nepal.calendar" and match.args.get("query") and not (result.output or {}).get("count") and not (result.output or {}).get("today"):
        return None  # "when is my dentist appointment" is not about a festival
    if result.status != "succeeded" and (result.error or "").startswith("give a date as"):
        return None  # "what did I do on the shed today" names no day after "on"
    if capability.id == "records.last" and "no open record" in (result.error or ""):
        return None  # "when is my next appointment" is about the calendar
    if result.status == "succeeded":
        try:
            said = capability.answer_fn(ctx, result.args, result.output or {}) if capability.answer_fn else None
        except Exception:
            return None
        if said is None:
            return None
        lines = [str(line) for line in said] if isinstance(said, (list, tuple)) else str(said).splitlines()
        lines = [line for line in lines if str(line).strip()]
        if capability.id == "system.status" and (part := _part_meant(text)):
            lines = [line for line in lines if line.startswith(part)] or lines
        if not lines:
            return None
    else:
        lines = [result.error or f"could not answer ({result.status})"]
    return InstantAnswer(
        capability_id=capability.id,
        args=result.args,
        answer="\n".join(lines),
        lines=lines,
        result=result,
        matched_example=match.example,
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )
