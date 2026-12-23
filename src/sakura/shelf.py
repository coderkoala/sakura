"""The shelf: how a model finds one tool among many.

A tool in the prompt costs a small model 60 to 105 tokens of the 8,192 it can read. So library capabilities are not listed
there. The prompt names their subjects, Sakura lists the few that may fit below the user's message, and `tools.find`
looks up others. Which one to run is the model's choice; whether it may run is decided by the executor, as always.
"""

import math
import re
from collections import Counter
from typing import Any, Callable, Iterable

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .context import estimate_tokens
from .verify import VerificationResult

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
OFFERED = 6  # tools listed below a message, at most
OFFER_TOKENS = 350  # and what they may cost
OFFER_TITLE = "[Tools that may fit, listed by Sakura and not by the user:]"
CLOSE_ENOUGH = 0.35  # of the best match's score
STOP_WORDS = frozenset(
    "a about all am an and any are as at be been but by can could do does for from get give has have hello hey hi how i if in is it its "
    "just let like make me my not now of off on or out please show so some tell that the their them then there these they this to too up us "
    "want was we what whats when where which who why will with would you your".split()
)


def words(text: str) -> list[str]:
    """The words that say what a text is about, without their endings: charging and charge are one word."""
    found = []
    for word in re.findall(r"[^\W_]+", text.lower()):
        if word in STOP_WORDS or word.isdigit():
            continue
        for ending in ("ing", "ed", "es", "s", "e"):
            if word.endswith(ending) and len(word) - len(ending) >= 3:
                word = word[: -len(ending)]
                break
        found.append(word)
    return found


def argument(name: str, spec: ArgSpec) -> str:
    if spec.choices:
        kind = "|".join(spec.choices)
    elif spec.type == "int":
        kind = f"{spec.min_value} to {spec.max_value}"
    else:
        kind = {"bool": "true|false", "list[str]": "list of text"}.get(spec.type, "text")
    return f"{name}{'' if spec.required else '?'}: {kind} ({spec.description})"


def line(capability: Capability) -> str:
    """One tool on one line, short enough to list several."""
    args = ", ".join(argument(name, spec) for name, spec in capability.args.items())
    asks = "" if capability.risk == {"read"} else ". Asks the user first"
    return f"- {capability.id} {{{args}}}: {capability.description}{asks}"


class Shelf:
    def __init__(self, capabilities: Iterable[Capability]):
        self.capabilities = {capability.id: capability for capability in capabilities if capability.on_shelf}
        self._words = {
            capability.id: Counter(words(" ".join([
                *[capability.id.replace(".", " ").replace("_", " ")] * 2, capability.description, *capability.phrases,
                *(f"{name} {spec.description} {' '.join(spec.choices or ())}" for name, spec in capability.args.items()),
            ])))
            for capability in self.capabilities.values()
        }
        self._common = Counter(word for counted in self._words.values() for word in counted)

    def subjects(self, allows: Callable[[str], bool] = lambda capability_id: True) -> list[str]:
        return sorted({capability_id.partition(".")[0] for capability_id in self.capabilities if allows(capability_id)})

    def rule(self, allows: Callable[[str], bool]) -> str:
        """What the fixed prompt says about the shelf: the subjects, not the tools."""
        subjects = self.subjects(allows)
        if not subjects:
            return ""
        look = " If none of those fits, look with cap_tools__find before you say that you cannot do something." if allows(FIND_ID) else ""
        return (
            f"There are more tools, about: {', '.join(subjects)}. Sakura lists the ones that may fit below a message, and you run "
            f"them with {USE_NAME}. Use one only when the user wants this computer looked at or changed.{look}\n"
        )

    def similar(self, name: str) -> list[str]:
        """What a wrong name may have meant."""
        subject = name.partition(".")[0]
        same = [each for each in self.capabilities if each.partition(".")[0] == subject]
        return same or [each.id for each in self.find(name)[:3]]

    def find(self, text: str, allows: Callable[[str], bool] = lambda capability_id: True) -> list[Capability]:
        """The tools that have something in common with a text, the best first."""
        wanted = set(words(text))
        scores = {
            capability_id: sum(
                math.log(1 + len(self._words) / self._common[word]) ** 2 * counted[word] / (counted[word] + 1)
                for word in wanted if counted[word]
            )
            for capability_id, counted in self._words.items() if allows(capability_id)
        }
        best = max(scores.values(), default=0)
        near = [name for name, score in scores.items() if score > 0 and score >= best * CLOSE_ENOUGH]
        return [self.capabilities[name] for name in sorted(near, key=lambda name: (-scores[name], name))]

    def offer(self, text: str, used: Iterable[str] = (), allows: Callable[[str], bool] = lambda capability_id: True) -> str:
        """What to add below the user's message: the tools that may fit, and those used earlier in the conversation."""
        earlier = [name for name in dict.fromkeys(reversed(list(used))) if name in self.capabilities and allows(name)][:2]
        fitting = [capability.id for capability in self.find(text, allows)[: OFFERED - len(earlier)]]
        lines, room = [], OFFER_TOKENS - estimate_tokens(OFFER_TITLE)
        for name in dict.fromkeys([*fitting, *earlier]):
            text_line = line(self.capabilities[name])
            room -= estimate_tokens(text_line) + 1
            if room < 0:
                break
            lines.append(text_line)
        return "\n".join([OFFER_TITLE, *lines]) if lines else ""


def find_capability(shelf: Shelf) -> Capability:
    """`tools.find`: what else there is. It reads Sakura's own list and nothing else."""

    def look(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        subject = [each for each in shelf.capabilities.values() if each.id.partition(".")[0] in args["about"].lower().split()]
        found = list(dict.fromkeys([each.id for each in [*subject, *shelf.find(args["about"])]]))[:8]
        if not found:
            raise CapabilityError(f"there is no tool about {args['about']!r}. There are tools about: {', '.join(shelf.subjects())}")
        return {"tools": [line(shelf.capabilities[name])[2:] for name in found]}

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
