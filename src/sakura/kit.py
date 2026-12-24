"""What a library capability is written with. The guide is examples/capabilities/README.md.

A definition becomes an ordinary `Capability`, so policy, approval, the check and the audit log treat it like any other.
"""

import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .capabilities import PATH_ARGUMENT_KEYS, RISK_FLAGS, ArgSpec, Capability, CapabilityContext, CapabilityError, missing  # noqa: F401
from .proc import run_process
from .verify import VerificationResult, tool_available

ROOT = Path("/")  # tests put a made-up computer here
Fail = CapabilityError  # why it did not work, in words for the user


class KitError(ValueError):
    """A definition that is not finished or breaks a rule."""


# ---------------------------------------------------------------------------
# arguments


class _PathArg(ArgSpec):
    pass


def number(about: str, low: int, high: int, default: int | None = None) -> ArgSpec:
    """A whole number between two limits."""
    return ArgSpec("int", about, required=default is None, default=default, min_value=low, max_value=high)


def choice(about: str, *words: str, default: str | None = None) -> ArgSpec:
    """One of a few words."""
    return ArgSpec("str", about, required=default is None, default=default, choices=words)


def yes_no(about: str, default: bool | None = None) -> ArgSpec:
    return ArgSpec("bool", about, required=default is None, default=default)


def text(about: str, longest: int = 200, pattern: str | None = None, optional: bool = False) -> ArgSpec:
    """One line of text. It never starts with "-", so that no program can take it for an option."""
    return ArgSpec("str", about, required=not optional, pattern=pattern or rf"(?!-).{{1,{longest}}}")


def path(about: str, default: str | None = None) -> ArgSpec:
    """A file or folder. It arrives as an absolute path. The argument has to be called path, input, output or root:
    under these names Sakura keeps a model out of private places and inside the current folder."""
    return _PathArg("str", about, required=default is None, default=default)


# ---------------------------------------------------------------------------
# looking and doing


def run(ctx: CapabilityContext, program: str, *args: Any, ok: Iterable[int] = (0,), timeout_s: float = 10.0) -> str:
    """Run a program and return what it printed, in English. Anything but a normal end is a `Fail`."""
    result = run_process(
        [program, *map(str, args)], timeout_s=timeout_s, env={**ctx.env, "LC_ALL": "C.UTF-8", "LANGUAGE": "C"},
        cwd=ctx.cwd, cancel_token=ctx.cancel_token,
    )
    if result.error:
        raise Fail(f"{program} is not installed" if result.returncode == 127 else f"{program} did not start: {result.error}")
    if result.cancelled:
        raise Fail("stopped")
    if result.timed_out:
        raise Fail(f"{program} did not finish within {timeout_s:g} seconds")
    if result.returncode not in ok:
        said = (result.stderr.strip() or result.stdout.strip()).splitlines()
        raise Fail(f"{program} failed (exit code {result.returncode})" + (f": {said[-1][:300]}" if said else ""))
    return result.stdout


def read(file: str) -> str:
    """The text of a system file, such as /sys/class/power_supply/BAT0/capacity."""
    try:
        with (ROOT / file.lstrip("/")).open(encoding="utf-8", errors="replace") as handle:
            return handle.read(65536).strip()
    except OSError as exc:
        raise Fail(f"{file} could not be read: {exc.strerror}") from exc


def wait(ctx: CapabilityContext, so: Callable[[], bool], seconds: float = 5.0) -> bool:
    """Look again until something is so. For changes that take a moment, such as connecting to a network."""
    until = time.monotonic() + seconds
    while not so():
        if time.monotonic() >= until or ctx.cancel_token.is_cancelled():
            return False
        time.sleep(0.1)
    return True


def find(pattern: str) -> list[str]:
    """The system files that match, such as /sys/class/power_supply/BAT*."""
    return ["/" + str(found.relative_to(ROOT)) for found in sorted(ROOT.glob(pattern.lstrip("/")))]


# ---------------------------------------------------------------------------
# definitions


class Definition:
    """A capability while it is being written: the decorated function does it, `check` and `preview` are added below."""

    def __init__(self, function: Callable[..., dict[str, Any]], **facts: Any):
        self.function = function
        self.id: str = facts["id"]
        self.does: str = facts["does"]
        self.phrases: list[tuple[str, dict[str, Any] | None]] = [
            (item, None) if isinstance(item, str) else (item[0], item[1]) for item in facts["says"]
        ]
        self.args: dict[str, ArgSpec] = dict(facts["args"] or {})
        self.risk = frozenset([facts["risk"]] if isinstance(facts["risk"], str) else facts["risk"])
        self.undo: str = facts["undo"]
        self.needs: dict[str, str] = dict(facts["needs"] or {})
        self.timeout_s: float = facts["timeout_s"]
        self.aliases: dict[str, str] = dict(facts.get("words") or {})
        self._check: Callable[..., tuple[bool, str]] | None = None
        self._preview: Callable[..., str] | None = None
        self._answer: Callable[..., Any] | None = None

    def __call__(self, ctx: CapabilityContext, **args: Any) -> dict[str, Any]:
        return self.function(ctx, **args)

    def check(self, function: Callable[..., tuple[bool, str]]) -> Callable[..., tuple[bool, str]]:
        """Look again, after it ran: `(whether it is so, what was seen)`. Gets ctx, the output and the arguments."""
        self._check = function
        return function

    def preview(self, function: Callable[..., str]) -> Callable[..., str]:
        """What would happen, in one sentence for the approval card. It must not change anything."""
        self._preview = function
        return function

    def answer(self, function: Callable[..., Any]) -> Callable[..., Any]:
        """A short plain answer for an instant answer, or None/empty when there is nothing to say.
        Gets ctx, the output and the arguments; only capabilities that change nothing take this path."""
        self._answer = function
        return function

    @property
    def changes(self) -> bool:
        return self.risk != {"read"}

    def _values(self, args: dict[str, Any]) -> dict[str, Any]:
        return {name: args.get(name, spec.default) for name, spec in self.args.items()}

    def _need(self, ctx: CapabilityContext) -> None:
        for program, package in self.needs.items():
            if not tool_available(program, ctx.env):
                raise Fail(f"{program} is not installed. To add it: sudo apt install {package}")

    def build(self) -> Capability:
        for name, spec in self.args.items():
            if isinstance(spec, _PathArg) and name not in PATH_ARGUMENT_KEYS:
                raise KitError(f"{self.id}: the path argument {name!r} has to be called {', '.join(PATH_ARGUMENT_KEYS)}")
        if self.risk - RISK_FLAGS:
            raise KitError(f"{self.id}: risk may be {', '.join(sorted(RISK_FLAGS))}, not {', '.join(sorted(self.risk - RISK_FLAGS))}")
        check, preview, answer = self._check, self._preview, self._answer
        if check is None:
            raise KitError(f"{self.id} has no check: how is it known that it worked?")
        if self.changes and (preview is None or not self.undo):
            raise KitError(f"{self.id} changes something, so it needs a preview and an undo")

        def show(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
            self._need(ctx)
            return {"effect": preview(ctx, **self._values(args)) if preview else self.does, "mutates": self.changes}

        def start(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
            self._need(ctx)
            return self.function(ctx, **self._values(args))

        def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            passed, seen = check(ctx, output, **self._values(args))
            return VerificationResult(passed is True, seen)

        def say(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> Any:
            return answer(ctx, output, **self._values(args)) if answer is not None else None

        return Capability(
            id=self.id,
            description=self.does,
            args=self.args,
            risk=self.risk,
            permission=self.does,
            idempotency="look first whether it is still needed" if self.changes else "read-only; safe to retry",
            rollback=self.undo or "none needed (read-only)",
            preview_fn=show,
            run_fn=start,
            verify_fn=verify,
            timeout_s=self.timeout_s,
            phrases=tuple(phrase for phrase, _args in self.phrases),
            on_shelf=True,
            examples=tuple((phrase, dict(args or {})) for phrase, args in self.phrases),
            aliases=tuple(self.aliases.items()),
            answer_fn=say if answer is not None else None,
        )


def capability(
    id: str,
    does: str,
    *,
    says: list[str | tuple[str, dict[str, Any]]],
    args: Mapping[str, ArgSpec] | None = None,
    risk: str | tuple[str, ...] = "read",
    undo: str = "",
    needs: Mapping[str, str] | None = None,
    words: Mapping[str, str] | None = None,
    timeout_s: float = 30.0,
) -> Callable[[Callable[..., dict[str, Any]]], Definition]:
    """Define a capability. The decorated function gets ctx and the arguments by name, and returns what it found or did.

    id       "subject.action", in the file subject.py
    does     one line for the user and the model, without a full stop
    says     what a user would type to get this, with the arguments that should come out of it
    args     name: number(...), choice(...), text(...), path(...) or yes_no(...)
    risk     "read", or what a change is: "modify", "destructive", "privileged", "external", "irreversible"
    undo     how to take a change back
    needs    {program: Ubuntu package}, for every program it runs
    words    other words for the same thing, as {other_word: word_in_says}
    """
    facts = dict(id=id, does=does, says=says, args=args, risk=risk, undo=undo, needs=needs, timeout_s=timeout_s, words=words)
    return lambda function: Definition(function, **facts)
