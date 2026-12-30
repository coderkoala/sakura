"""Keys for the window in front: scroll, change the tab, write down what is said.

The desktop's own portal presses them, and it asks the owner first. There is no Enter key here on purpose: whatever is written, nobody but the
owner's own hand sends it or runs it. A model never gets these tools.
"""

import json
import os
import re
from pathlib import Path
from typing import Any

from .later import Pattern
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .clipboard import _quiet
from .proc import run_process
from .verify import VerificationResult

CHILD = Path(__file__).with_name("keys_child.py")
PRESS, WRITE = "keys.press", "keys.write"
MOST = 1000
ASKED = "It is allowed now. Click where it should go, and say it once more."
# The numbers of the keys in the kernel, for their places on the board. Only such as are in the same place on every layout.
CTRL, ALT, HOME, UP, PAGE_UP, LEFT, RIGHT, END, PAGE_DOWN, ESCAPE, F5 = 29, 56, 102, 103, 104, 105, 106, 107, 109, 1, 63
KEYS = {
    "down": [PAGE_DOWN], "up": [PAGE_UP], "top": [CTRL, HOME], "bottom": [CTRL, END], "next_tab": [CTRL, PAGE_DOWN], "previous_tab": [CTRL, PAGE_UP],
    "page_back": [ALT, LEFT], "page_forward": [ALT, RIGHT], "reload": [F5], "escape": [ESCAPE],
}
_COUNTS = {"once": 1, "twice": 2, **{f"{word} {more}": number for number, word in ((2, "two"), (3, "three"), (4, "four"), (5, "five")) for more in ("times", "pages")}, **{f"{number} {more}": number for number in range(2, 10) for more in ("times", "pages")}}
_OFTEN = rf"(?: (?P<often>{'|'.join(sorted(_COUNTS, key=len, reverse=True))}))?"
_PAGE = r"(?:the |this |that )?(?:web ?)?(?:page|window|site|document)"
SAID = tuple((which, Pattern(rf"(?:please )?(?:{each})(?: please)?")) for which, each in (
    ("top", rf"(?:scroll|go)(?: back)?(?: all the way)? (?:up )?to the (?:top|beginning|start)(?: of {_PAGE})?|scroll all the way up"),
    ("bottom", rf"(?:scroll|go)(?: all the way)? (?:down )?to the (?:bottom|end)(?: of {_PAGE})?|scroll all the way down"),
    ("down", rf"(?:scroll|page)(?: {_PAGE})? down(?: a (?:bit|little|page))?(?: more| further)?{_OFTEN}|scroll further(?: down)?"),
    ("up", rf"(?:scroll|page)(?: {_PAGE})? (?:back )?up(?: a (?:bit|little|page))?(?: more| further)?{_OFTEN}"),
    ("next_tab", r"(?:(?:go|switch|change|jump) to )?(?:the )?next tab"),
    ("previous_tab", r"(?:(?:go|switch|change|jump)(?: back)? to )?(?:the )?(?:previous|last) tab"),
    ("page_back", r"go back (?:a|one) page|(?:go (?:back )?to )?the previous page"),
    ("page_forward", r"go forward (?:a|one) page"),
    ("reload", rf"(?:reload|refresh) {_PAGE}"),
    ("escape", r"press (?:the )?escape(?: key)?"),
))
_DICTATED = Pattern(r"(?:please )?type(?: (?:this|the following))?(?:[:,]\s*|\s+)(?!of\b|it\b|that\b|this\b|in\b|into\b|the text\b|what\b|out\b|up\b|for me\b|a (?:letter|mail|message|note|text)\b)(?P<text>\S.*)", re.I | re.S)


DICTATES = Pattern(r"(?:please )?(?:(?:start|begin) (?:the )?(?:dictation|dictating|typing)|(?:let me|i want to|i'd like to) dictate(?: something)?|(?:write|type) (?:down )?(?:what|everything) i say|take dictation)(?: now)?(?: please)?")


def meant(plain: str) -> dict[str, Any] | None:
    """Which keys somebody wants, from words in small letters without punctuation."""
    for which, each in SAID:
        if match := each.fullmatch(plain):
            often = _COUNTS.get(match.groupdict().get("often") or "", 1)
            return {"which": which, **({"times": often} if often > 1 else {})}
    return None


def dictated(text: str) -> str | None:
    """"Type hello world." The full stop that the recogniser puts behind everything stays only where there are sentences."""
    if (match := _DICTATED.fullmatch(text.strip())) is None or text.rstrip().endswith("?") and re.match(r"type\s+\w+ (?:is|are|was)\b", text.strip(), re.I):
        return None
    said = " ".join(match["text"].split())
    return said[:-1] if said.endswith(".") and not re.search(r"[.!?] ", said) else said


def _token(ctx: CapabilityContext) -> Path:
    return ctx.app.paths.data_dir / "keys-token"


def allowed(app: Any) -> bool:
    """Whether the desktop has been asked before. It can still ask again, when the permission was taken back."""
    return (app.paths.data_dir / "keys-token").is_file()


def _hand_over(ctx: CapabilityContext, wanted: dict[str, Any]) -> dict[str, Any]:
    place = _token(ctx)
    token = place.read_text(encoding="utf-8").strip() if place.is_file() and not place.is_symlink() else ""
    ran = run_process(["/usr/bin/python3", "-I", str(CHILD)], timeout_s=85.0, env=ctx.env, cancel_token=ctx.cancel_token, input_text=json.dumps({"token": token, **wanted}))
    try:
        said = json.loads(ran.stdout)
    except ValueError:
        raise CapabilityError("the desktop did not take the keys") from None
    if (new := str(said.get("token") or "")) and new != token:
        place.unlink(missing_ok=True)
        with os.fdopen(os.open(place, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            file.write(new)
    if said.get("error"):
        raise CapabilityError(f"no key was pressed: {said['error']}")
    return {"pressed": bool(said.get("done")), "asked": bool(said.get("asked"))}


def _press(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    return _hand_over(ctx, {"keys": [KEYS[args["which"]]] * args["times"]})


def _write(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if not args["text"].isprintable():  # Enter, Tab and the like
        raise CapabilityError("only what can be seen is written, no line breaks and no keys such as Enter")
    return _hand_over(ctx, {"text": args["text"]})


def told(output: dict[str, Any], done: str) -> str:
    return done if output["pressed"] else ASKED


def keys_capabilities() -> list[Capability]:
    shared: dict[str, Any] = {
        "risk": frozenset({"modify"}), "permission": "press keys in the window in front (the desktop asks once)", "idempotency": "not safe to repeat", "rollback": "undo it in that program", "timeout_s": 90.0,
        "alone": True, "owner_only": True, "log_fn": _quiet,
        "verify_fn": lambda ctx, args, output: VerificationResult(output["pressed"] or output["asked"], "the desktop took the keys; what the program made of them cannot be seen" if output["pressed"] else "only the permission was asked for"),
    }
    return [
        Capability(id=PRESS, description="Scroll, change the tab or the page in the window in front.",
                   args={"which": ArgSpec("str", "what to do", choices=tuple(KEYS), required=True), "times": ArgSpec("int", "how often", min_value=1, max_value=9, default=1)},
                   preview_fn=lambda args, ctx: {"mutates": True, "effect": f"press the keys for {args['which'].replace('_', ' ')} in the window in front"},
                   run_fn=_press, answer_fn=lambda ctx, args, output: told(output, "Done."), phrases=("scroll down", "next tab"), **shared),
        Capability(id=WRITE, description="Write a text into the window in front, without pressing Enter.", args={"text": ArgSpec("str", "what to write, one line", required=True, max_length=MOST)},
                   preview_fn=lambda args, ctx: {"mutates": True, "effect": f"write {len(args['text'])} characters into the window in front"},
                   run_fn=_write, answer_fn=lambda ctx, args, output: told(output, "It is written."), phrases=("type hello",), **shared),
    ]
