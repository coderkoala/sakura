"""Whether anything was done, from the log and not from the model.

A model sometimes says that a thing is done when its call was refused, or when it called nothing. Who only listens cannot see that.
"""

import re
from typing import Any

NOTHING = "Nothing was changed just now."
NOT_RUN = {"invalid_arguments", "denied", "approval_required", "not_found", "blocked"}
_DONE = r"(?:added|set|booked|saved|noted|logged|scheduled|cancell?ed|deleted|removed|moved|sent|written|drafted|created|updated|changed|turned|switched|paid|ticked|recorded|copied|renamed|started|stopped|put|gone)"
CLAIM = re.compile(rf"(?<!shall )(?<!should )(?<!can )(?<!could )(?<!may )(?<!did )\bI(?:'ve| have)?(?: just| now| also)* {_DONE}\b|(?:^|[.!?]\s+)(?:All )?(?:done|{_DONE})\b|\b(?:is|are|'s|'re)(?: now| all)* (?:{_DONE}|(?:on|off|in) (?:your|the) [\w ]{{0,20}}(?:list|calendar|outbox))\b", re.I)
ASKS = re.compile(r"(?:hey |so |and |ok(?:ay)? )*(?:what|when|who|whose|where|which|why|how|did|do|does|is|are|was|were|have|has|had|am|tell me|show|read|list|teach|explain|translate|describe|suggest|recommend)\b", re.I)
# A text that was asked for tells of all sorts of things: "written in clouds" in a poem is no claim. With a word for keeping it somewhere, it may be one.
TEXT = re.compile(r"(?:hey |so |and |ok(?:ay)? |please |can you |could you )*(?:write|make|give|tell|draft|compose|think of|come up with)(?: me| us)? .*\b(?:poem|story|joke|message|letter|text|speech|song|lyrics|recipe|list|plan|checklist|rhyme|limerick|haiku|toast|names?|ideas?|summary|essay)\b", re.I | re.S)
KEEPS = re.compile(r"\b(?:sav(?:e|ing)|keep|file|document|note|remind\w*|calendar|mail|e-?mail|send|outbox|draft|task|add|put|my (?:\w+ )?list)\b", re.I)
ASKS_NEPALI = re.compile(r"(?:^|\s)(?:के|कति|कहिले|कहाँ|को|कुन|किन|कसरी)(?=\s|[?।]|$)")
SAID_SO = re.compile(r"\bnothing (?:was|has|is|got|ran|changed|went)\b|\bno changes?\b", re.I)


DENIES = re.compile(r"\bno (?:[\w-]+ ){1,3}(?:is|are|was|were|has|have)\b|\b(?:not|cannot|never|nothing|nobody)\b|n['’]t\b", re.I)


def claims_it(answer: str) -> bool:
    """Whether some part of an answer says that a thing is done. "No printer is set up" says that it is not."""
    return any(CLAIM.search(part) and not DENIES.search(part) for each in re.split(r"(?<=[.!?])\s+", answer) for part in re.split(r"[,;:—–]\s*|\b(?:but|so|and)\b", each))


def without_claims(answer: str) -> str:
    """What is left of an answer after `NOTHING`: "Nothing was changed. The reminder's gone." would say both."""
    return " ".join(each for each in re.split(r"(?<=[.!?])\s+", answer) if not claims_it(each) or each.rstrip().endswith("?"))


def newest(app: Any) -> int:
    return app.db.conn.execute("SELECT coalesce(max(id), 0) FROM execution_records").fetchone()[0]


def _changes(app: Any, name: str) -> bool:
    """Whether this tool could change something. One that is not known any more could."""
    return name == "plan.run" or not app.registry.has(name) or bool(set(app.registry.get(name).risk) - {"read"})


def correction(app: Any, since: int, request: str, answer: str, steps: list[dict[str, Any]]) -> str:
    """`NOTHING` when the answer may be taken for "it is done" and nothing since that place in the log could have done it, else empty."""
    rows = [(row["capability_id"], row["status"]) for row in app.db.conn.execute("SELECT capability_id, status FROM execution_records WHERE id > ?", (since,))]
    # A call that ran and failed may have done a part of it: then this knows no better than the model.
    if SAID_SO.search(answer) or any(status not in NOT_RUN and name != "plan.run" and _changes(app, name) for name, status in rows):
        return ""
    refused = any(status in NOT_RUN and _changes(app, name) for name, status in rows) or any(step.get("status") in ("not_repeated", "wrong_day") for step in steps)
    if not claims_it(answer) and re.search(r"\b(?:can['’]?t|cannot|couldn['’]?t|could not|not able|unable|didn['’]?t|did not|refused|failed|there(?:['’]s| is| are) no|(?:isn['’]t|is not|aren['’]t|are not) (?:on|in))\b", answer, re.I):
        return ""  # it says itself that it did not work
    if not claims_it(answer) and answer.rstrip().endswith("?") and all(name != "plan.run" for name, _status in rows):
        return ""  # "which of the two do you mean?" claims nothing
    if not refused and TEXT.match(request.strip()) and not KEEPS.search(request) and not re.search(rf"\bI(?:'ve| have)(?: just| now| also)* {_DONE}\b", answer.replace("’", "'"), re.I):
        return ""
    asking, claims = bool(ASKS.match(request.strip()) or ASKS_NEPALI.search(request)), claims_it(answer)
    return NOTHING if (claims and (refused or not asking)) or (refused and not asking) else ""
