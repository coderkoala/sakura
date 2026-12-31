"""The shelf: how a model finds one tool among many.

A tool in the prompt costs a small model 60 to 105 tokens of the 8,192 it can read. So library capabilities are not listed
there. The prompt names their subjects, Sakura lists the few that may fit below the user's message, and `tools.find`
looks up others. Which one to run is the model's choice; whether it may run is decided by the executor, as always.
"""

import math
import re
from collections import Counter
from typing import Any, Callable, Iterable

from .meant import meant
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .context import estimate_tokens
from .nepali_words import days, in_english, split
from .schema import in_short
from .verify import VerificationResult
from .words import stem, words

FIND_ID = "tools.find"
USE_NAME = "cap_use"
# The one fixed tool that runs any capability on the shelf. The planner unpacks it before the executor sees anything.
USE_TOOL = {
    "type": "function",
    "function": {
        "name": USE_NAME,
        "description": "Run a tool by its name: one that Sakura listed below a message, or one that you looked up",
        "parameters": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "description": "its name, such as subject.action"},
                "args": {"type": "object", "description": "its arguments, {} when it has none"},
            },
            "required": ["tool", "args"],
            "additionalProperties": False,
        },
    },
}
ADD_IS = "calendar.add_event"
# What people say next is often about what was just done: "make it four".
FOLLOWS = {ADD_IS: ("calendar.move", "calendar.cancel"), "calendar.move": ("calendar.cancel",), "reminder.set": ("reminder.move", "reminder.cancel"), "time.later": ("time.not_later",), "money.spent": ("money.correct", "money.forget"), "spending.summary": ("money.correct", "money.forget"),
           "drafts.write": ("drafts.change", "drafts.open", "drafts.delete"), "drafts.queue": ("drafts.open", "drafts.change", "drafts.delete"), "memory.save": ("memory.change", "memory.forget"), "files.search": ("files.read",), "lookup.find": ("files.read",), "nepal.weather": ("nepal.feed",), "nepal.news": ("nepal.feed",), "nepal.world_news": ("nepal.feed",), "nepal.air": ("nepal.feed",), "nepal.towns": ("nepal.feed",), "money.rates": ("nepal.feed",),
           "contacts.edit": ("contacts.remove",), "contacts.card": ("contacts.remove",), "todo.next": ("records.close",), "records.list": ("records.close",), "records.add": ("records.close",),
           "todo.board_add": ("todo.board",), "todo.board": ("todo.board_add",)}
REMOVES = re.compile(r"\b(?:delete|remove|erase|scrap|cancel|get rid of|take (?:it|that|this|them|the \w+) (?:out|off|away))\b", re.I)
TAKES_OUT = {"money.forget", "contacts.remove", "memory.forget", "drafts.delete", "records.close", "calendar.cancel", "reminder.cancel", "time.not_later"}
SHORT = 6  # words
# In the fixed part of the prompt, which the model server reads once and keeps: there they cost nothing with each request, and nobody has to guess which one is meant.
EVERYDAY = ("calendar.list", ADD_IS, "calendar.move", "calendar.cancel", "reminder.set", "reminder.list", "reminder.move", "reminder.cancel", "todo.board_add", "todo.board", "todo.board_done", "records.add", "records.log",
            "money.spent", "spending.summary", "contacts.card", "contacts.edit", "drafts.write", "files.read", "files.open", "brief.daily", "focus.quiet", "screen.copied", "power.off")
FEWER = 2  # further tools listed when one of every day fits already
ROOMY = 16_000  # tokens of context from which there is room for them
OFFERED = 6  # tools listed below a message, at most
FOUND = 8  # tools that `tools.find` shows
MORE_NAMES = 14  # of one subject, by name only
OFFER_TOKENS = 350  # and what they may cost
OFFER_TITLE = "[Tools that may fit, listed by Sakura and not by the user:]"
CLOSE_ENOUGH = 0.35  # of the best match's score
# Words that stand in many sentences and choose no tool by themselves: "what makes a good friend?" offered to delete a contact.
CHATTER = frozenset(map(stem, (
    "air bad been best better between bit blue book called came day did different done each else even evening ever every few first friend go goes going gone good got great had help helped here high keep kind last "
    "little long look low made makes many mean means might must name named names never nice number often old one people person place really right rude said say says see set should skip sky something somebody short "
    "since such take tell thing things think thought three time today try two use used walk way well while without word words work works world write writes writing written yes").split()))


def first_sentence(text: str) -> str:
    """What a tool does. All that follows in the description of somebody else's tool is its manual."""
    found = re.match(r".{12,}?[.!?](?=\s)", text)
    return found.group() if found else text


def argument(name: str, spec: ArgSpec, brief: bool = False) -> str:
    if spec.type == "json":
        about = (first_sentence(spec.description) if brief else spec.description)[:80].rstrip(".")
        return f"{name}{'' if spec.required else '?'}: {in_short(spec.schema, spec.root)}" + (f" ({about})" if about else "")
    if spec.choices:
        kind = "|".join(spec.choices)
    elif spec.type == "int":
        kind = f"{spec.min_value} to {spec.max_value}"
    else:
        kind = {"bool": "true|false", "list[str]": "list of text", "text": "several lines of text"}.get(spec.type, "text")
    return f"{name}{'' if spec.required else '?'}: {kind} ({spec.description})"


def line(capability: Capability, brief: bool = False) -> str:
    """One tool on one line, short enough to list several."""
    args = ", ".join(argument(name, spec, brief) for name, spec in capability.args.items())
    about = (first_sentence(capability.description) if brief else capability.description).rstrip(".")
    asks = "" if looks(capability) else ". Asks the user first"
    return f"- {capability.id} {{{args}}}: {about}{asks}"


def signature(capability: Capability) -> str:
    """`mcp.files.read_text_file {path, head?}`: enough to run it, when what it does can be told from its name."""
    return f"{capability.id} {{{', '.join(name + ('' if spec.required else '?') for name, spec in capability.args.items())}}}"


def looks(capability: Capability) -> bool:
    """Whether it changes nothing, as far as the owner said or Sakura knows."""
    return capability.only_looks or capability.risk == {"read"}


def subject(capability_id: str) -> str:
    """`battery` for battery.status. A tool of an MCP server goes by the name of the server."""
    first, _, rest = capability_id.partition(".")
    return rest.partition(".")[0] if first == "mcp" else first


def _terms(text: str) -> list[str]:
    rest, nepali = split(text)
    return [*words(rest), *nepali]


class Shelf:
    """`about` says what an MCP server is for, by its name."""

    def __init__(self, capabilities: Iterable[Capability], about: dict[str, str] | None = None):
        self.about = about or {}
        self.capabilities = {capability.id: capability for capability in capabilities if capability.on_shelf and not capability.owner_only}
        self._words = {
            capability.id: Counter(_terms(" ".join([
                *[re.sub(r"[._-]", " ", capability.id.removeprefix("mcp."))] * 2, first_sentence(capability.description), *capability.phrases,
                *(f"{name.replace('_', ' ')} {'' if spec.type == 'json' else spec.description} {' '.join(spec.choices or ())}" for name, spec in capability.args.items()),
            ])))
            for capability in self.capabilities.values()
        }
        self._common = Counter(word for counted in self._words.values() for word in counted)
        self._subjects: dict[str, list[str]] = {}
        for name in self.subjects():
            for word in dict.fromkeys(words(f"{name.replace('-', ' ')} {self.about.get(name, '')}")):
                self._subjects.setdefault(word, []).append(name)

    def subjects(self, allows: Callable[[str], bool] = lambda capability_id: True) -> list[str]:
        return sorted({subject(capability_id) for capability_id in self.capabilities if allows(capability_id)})

    def places(self, allows: Callable[[str], bool]) -> str:
        """The MCP servers, and what the owner says they are for."""
        servers = sorted({subject(name) for name in self.capabilities if name.startswith("mcp.") and allows(name)})
        return "; ".join(f"mcp.{name}" + (f" ({self.about[name]})" if self.about.get(name) else "") for name in servers)

    def everyday(self, allows: Callable[[str], bool]) -> list[str]:
        return [name for name in EVERYDAY if name in self.capabilities and allows(name)]

    def rule(self, allows: Callable[[str], bool], roomy: bool = False) -> str:
        """What the fixed prompt says about the shelf: the subjects, not the tools."""
        if not self.subjects(allows):
            return ""
        servers = self.places(allows)
        own = ", ".join(self.subjects(lambda name: allows(name) and not name.startswith("mcp.")))
        there = f"Places of the user that only their own tools reach: {servers}. " if servers else ""
        look = f" If none of those fits, look with cap_tools__find before you say that you cannot {'find or do it' if servers else 'do something'}." if allows(FIND_ID) else ""
        listed = "\n".join(line(self.capabilities[name], brief=True) for name in self.everyday(allows)) if roomy else ""
        always = f"Always there, with {USE_NAME}, without looking for them first:\n{listed}\n" if listed else ""
        return always + (
            f"There are more tools{f', about: {own}' if own else ''}. {there}Sakura lists the ones that may fit below a message, and you run "
            f"them with {USE_NAME}. Use one only when the user wants this computer looked at or changed{', or the answer may be in such a place' if servers else ''}.{look}\n"
        )

    def similar(self, name: str) -> list[str]:
        """What a wrong name may have meant."""
        same = [each for each in self.capabilities if subject(each) == subject(name)]
        return same or [each.id for each in self.find(name)[:3]]

    def find(self, text: str, allows: Callable[[str], bool] = lambda capability_id: True) -> list[Capability]:
        """The tools that have something in common with a text, the best first. When two fit equally well, one that only looks comes first."""
        wanted = set(_terms(f"{text} {in_english(text)}"))
        scores = {
            capability_id: sum(
                math.log(1 + len(self._words) / self._common[word]) ** 2 * counted[word] / (counted[word] + 1)
                for word in wanted if counted[word]
            )
            for capability_id, counted in self._words.items() if allows(capability_id)
        }
        best, named = max(scores.values(), default=0), self.named(text)
        near = [name for name, score in scores.items() if score > 0 and (score >= best * CLOSE_ENOUGH or subject(name) in named)]
        order = {name: (not looks(capability), number) for number, (name, capability) in enumerate(self.capabilities.items())}
        return [self.capabilities[name] for name in sorted(near, key=lambda name: (-round(scores[name], 6), order[name]))]

    def other_ways(self, capability_id: str, used: Iterable[str], allows: Callable[[str], bool]) -> str:
        """After a tool that found nothing: the others of its subject that only look and were not used yet, or nothing."""
        used = {capability_id, *used}
        same = [name for name in self.capabilities if subject(name) == subject(capability_id) and name not in used and allows(name)]
        ways = [signature(self.capabilities[name]) for name in same if looks(self.capabilities[name])][:FOUND]
        return f"Sakura: that this tool found nothing does not mean that there is nothing. Look in another way before you answer. {USE_NAME} runs: {', '.join(ways)}" if ways else ""

    def elsewhere(self, allows: Callable[[str], bool]) -> str:
        """The connected places that a search on this computer does not reach, and how to look there, or nothing."""
        ways: dict[str, list[Capability]] = {}
        for name, capability in self.capabilities.items():
            if name.startswith("mcp.") and allows(name):
                ways.setdefault(subject(name), []).append(capability)
        tools = [signature(each) for there in ways.values() for each in ([one for one in there if looks(one)] or there)[:FOUND]]
        if not tools:
            return ""
        return f"Sakura: this did not look in {self.places(allows)}. If it may be there, look there before you answer. {USE_NAME} runs: {', '.join(tools[: FOUND * 2])}"

    def named(self, text: str) -> list[str]:
        """The subjects that a text names, such as `files` in "it is in my files", or by a word of what the user says a server is for."""
        return list(dict.fromkeys(name for word in words(text) for name in self._subjects.get(word, ())))

    def offer(self, text: str, used: Iterable[str] = (), allows: Callable[[str], bool] = lambda capability_id: True, roomy: bool = False) -> str:
        """What to add below the user's message: the tools that may fit, and those used earlier in the conversation. `roomy`: those of every day are known already."""
        known = set(self.everyday(allows)) if roomy else set()
        last = [name for name in dict.fromkeys(reversed(list(used))) if name in self.capabilities][:2]
        earlier = [name for each in last for name in (each, *FOLLOWS.get(each, ())) if name in self.capabilities and allows(name)][:4]
        first = [name for name in meant(text) if name in self.capabilities and allows(name)]
        if not first and len(text.split()) <= SHORT:  # "and lentils too" is about what was just done
            first = earlier
        if REMOVES.search(text):  # there is room for few of them, and it was the one that corrects
            first = list(dict.fromkeys([*(name for name in first if name not in earlier), *(name for name in earlier if name in TAKES_OUT), *first]))
        telling = {word for word in _terms(f"{text} {in_english(text)}") if word not in CHATTER}
        fitting = [capability.id for capability in self.find(text, allows)[: max(2, OFFERED - len(earlier))] if any(self._words[capability.id][word] for word in telling)]
        lines, listed = [], []
        room = OFFER_TOKENS - estimate_tokens("\n".join([OFFER_TITLE, *self._others(text, (), allows)]))
        if likely := [name for name in dict.fromkeys([*first, *fitting, *earlier]) if name in known]:
            lines.append(f"- Of those that are always there: {', '.join(likely)}")
            listed += likely
        others = [name for name in dict.fromkeys([*first, *fitting, *earlier]) if name not in known]
        room = min(room, OFFER_TOKENS // 3) if likely else room
        for name in others[:FEWER] if likely else others:
            text_line = line(self.capabilities[name], brief=True)
            room -= estimate_tokens(text_line) + 1
            if room < 0 and name not in first[:2]:  # both halves of "book a call and remind me" have to be there
                break
            lines.append(text_line)
            listed.append(name)
        lines += self._others(text, listed, allows)
        if lines and (named := days(text)):
            lines.append(f"[{named}]")
        return "\n".join([OFFER_TITLE, *lines]) if lines else ""

    def _others(self, text: str, listed: Iterable[str], allows: Callable[[str], bool]) -> list[str]:
        """A server may have more tools than fit below a message. When the user names it, the model hears what else there is."""
        lines = []
        for about in self.named(text) if allows(FIND_ID) else ():
            names = [name for name in self.capabilities if subject(name) == about and name not in listed and allows(name)][:MORE_NAMES]
            if names:
                lines.append(f"- {names[0].rpartition('.')[0]} has more, to look up with cap_tools__find: {', '.join(name.rpartition('.')[2] for name in names)}")
        return lines


def find_capability(shelf: Shelf) -> Capability:
    """`tools.find`: what else there is. It reads Sakura's own list and nothing else."""

    def look(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        """First what fits the words, then the rest of a subject that is named, or of a server that is for this. There, tools that only look come first."""
        subjects = {*args["about"].lower().split(), *shelf.named(args["about"])}
        named = sorted((each for each in shelf.capabilities.values() if subject(each.id) in subjects), key=lambda each: not looks(each))
        found = list(dict.fromkeys([each.id for each in [*shelf.find(args["about"]), *named]]))
        if not found:
            raise CapabilityError(f"there is no tool about {args['about']!r}. There are tools about: {', '.join(shelf.subjects())}")
        more = found[FOUND : FOUND + MORE_NAMES]
        return {"tools": [line(shelf.capabilities[name])[2:] for name in found[:FOUND]], **({"more": [signature(shelf.capabilities[name]) for name in more]} if more else {})}

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        known = [each for each in output["tools"] if each.split()[0] in shelf.capabilities]
        return VerificationResult(known == output["tools"], f"{len(known)} tools found")

    return Capability(
        id=FIND_ID,
        description="Find a further tool by subject, to run it with cap_use",
        args={"about": ArgSpec("str", "a subject or a few words", required=True, pattern=r".{2,100}")},
        risk=frozenset({"read"}),
        permission="read the list of Sakura's own tools",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=lambda args, ctx: {"effect": f"look for tools about {args['about']}", "mutates": False},
        run_fn=look,
        verify_fn=verify,
        timeout_s=5.0,
    )
