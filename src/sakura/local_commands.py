"""Commands on this computer that the owner declared by name, with checks and on-failure handling.

Nothing else can run through this surface. The program, its fixed words, argument shapes, how to
check the result, and an optional `on_failure` command all come from `local.toml`, which only the
owner edits (the same declaration style as `remote.toml`). Each declared command becomes a typed
capability `local.<name>`, so policy, approval, audit, routines and jobs treat it like any other.

A command that changes something always requires approval, even for direct owner calls. A zero
exit code is never proof on its own: a changing command must declare `check` (and optionally
`expect`), which is run afterwards and again by independent verification. If the run fails or the
check does not pass, the optional `on_failure` argv runs inside the same approval and its result is
reported with the failure.
"""

import hashlib
import json
import re
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from . import declared
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, VerificationError
from .privacy import redact_secrets
from .proc import run_process
from .verify import VerificationResult

ARG_NAME = re.compile(r"[a-z][a-z0-9_]{0,23}")
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
CODE_FLAG = re.compile(r"-[A-Za-z]*c|-e|-E|-exec|--(?:command|eval|exec|execute)")
CODE_FLAG_WITH_TEXT = re.compile(r"--(?:command|eval|exec|execute)=.*")
INTERPRETER = re.compile(r"(?:ba|da|z|k|c|tc|fi)?sh|python[\d.]*|perl[\d.]*|ruby[\d.]*|php[\d.]*|node|deno|bun|lua[\d.]*|g?awk|mawk|osascript|tclsh")
SHELL_WORDS = frozenset({"|", "||", "&", "&&", ";", "<", ">", ">>"})
KEEP_OUTPUT = 8000
KEEP_ERRORS = 3000
CHECK_EVERY_S = 1.0

TEMPLATE = """\
# Commands Sakura may run on this computer. Nothing outside this file runs through `local.*`.
# Reopen Sakura after a change. `sakura local list` shows what it understood.

[commands.backup]
description = "Back up my notes"
run = ["/home/you/bin/backup-notes"]        # fixed argv list; there is no shell
changes = true                              # only reads when false
check = ["/home/you/bin/backup-notes", "--check"]
expect = "backup ok.*"                      # optional regex matching one whole line of check output
timeout_s = 300
check_wait_s = 0                            # keep checking this long before calling it failed
# on_failure = ["/home/you/bin/backup-notes", "--rollback"]   # runs only when run/check fails

# Arguments are written as {name} in run/check/on_failure and given an exact regex here:
[commands.backup.args]
label = "[a-z0-9-]{1,32}"
"""


class LocalCommandError(ValueError):
    pass


@dataclass(frozen=True)
class LocalCommand:
    name: str
    run: tuple[str, ...]
    description: str
    changes: bool
    args: dict[str, str]
    check: tuple[str, ...]
    expect: str
    timeout_s: float
    check_wait_s: float
    on_failure: tuple[str, ...] = ()

    @property
    def usage(self) -> str:
        return " ".join([self.name, *(name.upper() for name in self.args)])

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "run": list(self.run),
            "changes": self.changes,
            "args": dict(self.args),
            "check": list(self.check),
            "expect": self.expect,
            "timeout_s": self.timeout_s,
            "check_wait_s": self.check_wait_s,
            "on_failure": list(self.on_failure),
            "capability": f"local.{self.name}",
        }


@dataclass(frozen=True)
class LocalConfig:
    path: Path
    commands: dict[str, LocalCommand] = field(default_factory=dict)
    problem: str = ""


def load_local(path: Path) -> LocalConfig:
    """The declared local commands. A file with any mistake in it gives no commands and says why."""
    try:
        data = declared.read(path) or {}
        declared.only_keys(data, {"commands"}, "the file")
        table = declared.table(data.get("commands", {}), "commands")
        return LocalConfig(path, {name: _command(name, value) for name, value in table.items()})
    except declared.DeclarationError as exc:
        return LocalConfig(path, problem=str(exc))


def _command(name: str, value: Any) -> LocalCommand:
    where = f"command {name!r}"
    if not declared.NAME.fullmatch(name):
        raise declared.DeclarationError(f"{where}: {declared.NAME_RULE}")
    table = declared.table(value, where)
    declared.only_keys(
        table,
        {"args", "changes", "check", "check_wait_s", "description", "expect", "on_failure", "run", "timeout_s"},
        where,
    )
    changes = table.get("changes", True)
    if not isinstance(changes, bool):
        raise declared.DeclarationError(f"{where}: changes must be true or false")
    patterns = declared.table(table.get("args", {}), f"{where}: args")
    for arg, pattern in patterns.items():
        if not ARG_NAME.fullmatch(arg):
            raise declared.DeclarationError(f"{where}: argument {arg!r} must be lowercase letters, digits and underscores")
        if _matches_nothing(pattern, f"{where}: argument {arg!r}"):
            raise declared.DeclarationError(f"{where}: argument {arg!r} may not be allowed to be empty")
    run = _words(table.get("run"), patterns, f"{where}: run")
    check = _words(table["check"], patterns, f"{where}: check") if "check" in table else ()
    on_failure = _words(table["on_failure"], patterns, f"{where}: on_failure") if "on_failure" in table else ()
    if changes and not check:
        raise declared.DeclarationError(
            f"{where}: a command that changes something needs check, a second command that shows it worked"
        )
    expect = table.get("expect", "")
    if not isinstance(expect, str) or (expect and not check):
        raise declared.DeclarationError(f"{where}: expect is text that the output of check must match")
    _known_placeholders(expect, patterns, f"{where}: expect")
    if expect and _matches_nothing(PLACEHOLDER.sub("x", expect), f"{where}: expect"):
        raise declared.DeclarationError(f"{where}: expect matches an empty line, so it proves nothing")
    description = table.get("description", f"Run {shlex.join(run)}")
    if not isinstance(description, str) or declared.CONTROL.search(description):
        raise declared.DeclarationError(f"{where}: description must be one line of text")
    _known_placeholders(description, patterns, f"{where}: description")
    return LocalCommand(
        name=name,
        run=run,
        description=description[:200],
        changes=changes,
        args=dict(patterns),
        check=check,
        expect=expect,
        timeout_s=declared.seconds(table.get("timeout_s", 300 if changes else 60), 1, 3600, f"{where}: timeout_s"),
        check_wait_s=declared.seconds(table.get("check_wait_s", 0), 0, 600, f"{where}: check_wait_s"),
        on_failure=on_failure,
    )


def _matches_nothing(pattern: Any, where: str) -> bool:
    try:
        return re.fullmatch(pattern, "") is not None
    except (re.error, TypeError) as exc:
        raise declared.DeclarationError(f"{where} must be a regular expression: {exc}") from exc


def _known_placeholders(text: str, patterns: dict[str, str], where: str) -> None:
    unknown = sorted(set(PLACEHOLDER.findall(text)) - set(patterns))
    if unknown:
        raise declared.DeclarationError(f"{where} uses {{{unknown[0]}}}, which is not under args")


def _words(value: Any, patterns: dict[str, str], where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or not all(isinstance(word, str) and word for word in value):
        raise declared.DeclarationError(f'{where} must be a list of words, for example ["/usr/bin/true"]')
    previous, interpreter = "", False
    for word in value:
        if declared.CONTROL.search(word):
            raise declared.DeclarationError(f"{where} may not contain line breaks or control characters")
        if word in SHELL_WORDS or word.startswith("~"):
            raise declared.DeclarationError(
                f"{where}: {word!r} means something only to a shell, and there is none. Use a full path or a program name, "
                "and put longer operations in a script"
            )
        _known_placeholders(word, patterns, where)
        if PLACEHOLDER.search(word):
            before = word[: PLACEHOLDER.search(word).start()]
            attached = CODE_FLAG_WITH_TEXT.fullmatch(before) or (
                interpreter and before.startswith("-") and not before.startswith("--")
            )
            if attached or CODE_FLAG.fullmatch(previous):
                raise declared.DeclarationError(
                    f"{where}: an argument after {before if attached else previous} would be run as code; pass it as a word of its own"
                )
        interpreter = interpreter or bool(INTERPRETER.fullmatch(word.rsplit("/", 1)[-1]))
        previous = word
    if PLACEHOLDER.search(value[0]):
        raise declared.DeclarationError(f"{where}: the program itself may not be an argument")
    return tuple(value)


# ---------------------------------------------------------------------------
# lines and facts


def local_lines(config: LocalConfig) -> list[str]:
    if config.problem:
        return [f"error: {config.path} is ignored: {config.problem}"]
    if not config.commands:
        return [f"No local commands are declared in {config.path}.", "An example to start from: sakura local template"]
    lines = []
    for command in config.commands.values():
        text = PLACEHOLDER.sub(lambda match: match[1].upper(), command.description)
        asks = "asks first" if command.changes else "only reads"
        extra = f"; on_failure {shlex.join(command.on_failure)}" if command.on_failure else ""
        lines.append(f"local.{command.usage}: {text} ({asks}){extra}")
    return lines


def local_facts(config: LocalConfig) -> dict[str, Any]:
    return {
        "path": str(config.path),
        "problem": config.problem,
        "commands": [command.to_dict() for command in config.commands.values()],
    }


# ---------------------------------------------------------------------------
# capabilities


def local_capabilities(config: LocalConfig) -> Iterator[Capability]:
    for command in config.commands.values():
        yield _command_capability(command)


def _fill(text: str, args: dict[str, Any], quote: Any = str) -> str:
    return PLACEHOLDER.sub(lambda match: quote(args[match[1]]), text)


def _normalize(args: dict[str, Any]) -> dict[str, Any]:
    for name, value in args.items():
        if not value.isprintable() or "\x00" in value:
            raise CapabilityError(f"argument {name!r} may not contain control characters")
        if value.startswith("-"):
            raise CapabilityError(
                f"argument {name!r} may not start with a hyphen: the command would take it for an option"
            )
        if ".." in value.replace("\\", "/").split("/"):
            raise CapabilityError(f"argument {name!r} may not step out of its folder with ..")
    return args


def _bounded(text: str, limit: int) -> str:
    clean = redact_secrets(text.strip("\n"))[0]
    return clean if len(clean) <= limit else "...[earlier output left out]\n" + clean[-limit:]


def _outcome(result: Any) -> dict[str, Any]:
    return {
        "returncode": result.returncode,
        "output": _bounded(result.stdout, KEEP_OUTPUT),
        "errors": _bounded(result.stderr, KEEP_ERRORS),
    }


def _run_on_failure(command: LocalCommand, args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any] | None:
    if not command.on_failure:
        return None
    argv = [_fill(word, args) for word in command.on_failure]
    result = run_process(
        argv,
        timeout_s=min(120.0, command.timeout_s),
        env=ctx.env,
        cancel_token=ctx.cancel_token,
        max_output_chars=12000,
        tail_chars=4000,
    )
    details = {"argv": argv, **_outcome(result)}
    if result.cancelled:
        details["error"] = "cancelled"
    elif result.timed_out:
        details["error"] = "on_failure timed out"
    elif result.error:
        details["error"] = result.error
    elif result.returncode != 0:
        details["error"] = f"on_failure exited {result.returncode}"
    return details


def _check(command: LocalCommand, args: dict[str, Any], ctx: CapabilityContext) -> tuple[bool, str, dict[str, Any]]:
    words = [_fill(word, args) for word in command.check]
    wanted = re.compile(_fill(command.expect, args, re.escape)) if command.expect else None
    deadline = time.monotonic() + command.check_wait_s
    details: dict[str, Any] = {"check_argv": words}
    while True:
        result = run_process(
            words,
            timeout_s=min(60.0, command.timeout_s),
            env=ctx.env,
            cancel_token=ctx.cancel_token,
            max_output_chars=12000,
            tail_chars=4000,
        )
        details.update(_outcome(result))
        lines = [line.strip() for line in result.stdout.splitlines()]
        if result.error is None and not result.timed_out and not result.cancelled and result.returncode == 0:
            if wanted is None or any(wanted.fullmatch(line) for line in lines):
                return True, f"check passed: {shlex.join(words)}", details
        left = deadline - time.monotonic()
        if left <= 0 or ctx.cancel_token.is_cancelled() or ctx.cancel_token.event.wait(min(left, CHECK_EVERY_S)):
            break
    if result.cancelled:
        return False, "check cancelled", details
    if result.timed_out:
        return False, "check timed out", details
    if result.error:
        return False, f"check could not run: {result.error}", details
    seen = next((line for line in reversed(lines) if line), "nothing")[:200]
    if result.returncode == 0 and wanted:
        reason = f"it printed {seen!r}, not {wanted.pattern}"
    else:
        reason = f"exit code {result.returncode}, {seen!r}"
    return False, f"check failed: {reason}", details


def _command_capability(command: LocalCommand) -> Capability:
    def binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
        facts = [
            command.run,
            command.check,
            command.expect,
            command.on_failure,
            command.timeout_s,
            command.check_wait_s,
            command.changes,
            sorted(command.args.items()),
        ]
        return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()

    def preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        facts: dict[str, Any] = {
            "mutates": command.changes,
            "effect": _fill(command.description, args) + " on this computer",
            "argv": [_fill(word, args) for word in command.run],
        }
        if command.check:
            facts["check"] = shlex.join(_fill(word, args) for word in command.check)
            if command.expect:
                facts["expect"] = _fill(command.expect, args, re.escape)
        if command.on_failure:
            facts["on_failure"] = shlex.join(_fill(word, args) for word in command.on_failure)
        return facts

    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        argv = [_fill(word, args) for word in command.run]
        result = run_process(
            argv,
            timeout_s=command.timeout_s,
            env=ctx.env,
            cancel_token=ctx.cancel_token,
            max_output_chars=20000,
            tail_chars=8000,
        )
        output: dict[str, Any] = {"command": command.name, "argv": argv, **_outcome(result)}
        if result.cancelled:
            raise CapabilityError("command stopped", output)
        failed: str | None = None
        if result.error:
            failed = f"could not start command: {result.error}"
        elif result.timed_out:
            failed = f"command timed out after {command.timeout_s:g} s"
        elif result.returncode != 0:
            said = (result.stderr or result.stdout).strip().splitlines()[-1:]
            failed = f"command exited {result.returncode}" + (f": {said[0][:300]}" if said else "")
        if failed:
            on_failure = _run_on_failure(command, args, ctx)
            if on_failure is not None:
                output["on_failure"] = on_failure
            raise CapabilityError(failed, output)
        if command.check:
            passed, message, details = _check(command, args, ctx)
            output["check"] = details
            if not passed:
                on_failure = _run_on_failure(command, args, ctx)
                if on_failure is not None:
                    output["on_failure"] = on_failure
                verification = VerificationResult(False, message, details)
                raise VerificationError(message, verification)
        return output

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        if command.check:
            passed, message, details = _check(command, args, ctx)
            return VerificationResult(passed, message, details)
        return VerificationResult(
            output.get("returncode") == 0,
            f"ran to its end on this computer" if output.get("returncode") == 0 else "the command did not finish",
        )

    return Capability(
        id=f"local.{command.name}",
        description=f"On this computer: {command.description}",
        args={
            name: ArgSpec("str", f"must match {pattern}", required=True, pattern=pattern)
            for name, pattern in command.args.items()
        },
        risk=frozenset({"modify"} if command.changes else {"read"}),
        permission=f"run declared local command {command.name}" + (" (approval required)" if command.changes else ""),
        idempotency="depends on the declared command" if command.changes else "read-only; safe to retry",
        rollback=(
            f"on_failure: {shlex.join(command.on_failure)}" if command.on_failure
            else "not known to Sakura" if command.changes else "none needed (read-only)"
        ),
        always_approval=command.changes,
        preview_fn=preview,
        run_fn=run,
        verify_fn=verify,
        timeout_s=command.timeout_s,
        binding_fn=binding,
        normalize_fn=_normalize,
        on_shelf=True,
        phrases=(command.name, command.description),
    )
