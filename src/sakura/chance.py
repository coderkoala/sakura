"""Chance: a coin, dice, a number. A language model that is asked for one says seven."""

import secrets
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, VerificationResult


def _draw(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    low, high = args["low"], args["high"]
    if high <= low:
        raise CapabilityError("the largest number has to be above the smallest")
    return {"numbers": [low + secrets.randbelow(high - low + 1) for _each in range(args["count"])]}


def _within(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = len(output["numbers"]) == args["count"] and all(args["low"] <= each <= args["high"] for each in output["numbers"])
    return VerificationResult(good, f"between {args['low']} and {args['high']}" if good else "a number is outside the limits")


def _said(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    numbers = output["numbers"]
    return [f"{numbers[0]}." if len(numbers) == 1 else f"{', '.join(map(str, numbers[:-1]))} and {numbers[-1]}, together {sum(numbers)}."]


def chance_capabilities() -> list[Capability]:
    common: dict[str, Any] = dict(risk=frozenset({"read"}), permission="nothing is read or changed", idempotency="read-only; every call draws anew", rollback="none needed (read-only)", timeout_s=5.0, on_shelf=True)
    return [
        Capability(id="chance.coin", description="Toss a coin.", args={}, preview_fn=lambda args, ctx: {"mutates": False, "effect": "toss a coin"},
                   run_fn=lambda ctx, args: {"side": secrets.choice(["heads", "tails"])}, verify_fn=lambda ctx, args, output: VerificationResult(output["side"] in ("heads", "tails"), "it is one of the two sides"),
                   answer_fn=lambda ctx, args, output: [f"{output['side'].capitalize()}."],
                   examples=tuple((each, {}) for each in ("flip a coin", "toss a coin", "throw a coin", "heads or tails", "flip a coin for me")), **common),
        Capability(id="chance.number", description="Draw random numbers, or roll dice.", preview_fn=lambda args, ctx: {"mutates": False, "effect": "draw a number"},
                   args={"low": ArgSpec("int", "the smallest", default=1, min_value=0, max_value=10**9), "high": ArgSpec("int", "the largest", default=100, min_value=0, max_value=10**9), "count": ArgSpec("int", "how many", default=1, min_value=1, max_value=20)},
                   run_fn=_draw, verify_fn=_within, answer_fn=_said,
                   examples=(*((each, {"low": 1, "high": 6}) for each in ("roll a die", "roll a dice", "roll the dice", "throw a die")), ("roll two dice", {"low": 1, "high": 6, "count": 2}), ("pick a random number", {}), ("give me a random number", {})), **common),
    ]
