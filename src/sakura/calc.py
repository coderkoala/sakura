"""A calculator for the model: a few lines of Python in a process that the kernel keeps from everything else.

The code is not trusted. `calc_child.py` installs a seccomp wall before it runs: no files, folders, programs,
network, signals or other processes, and only the first 3 seconds, 400 MB and 4 KB of output are kept. The
parent owns the clock and the output limit, so a child that never ends or writes without end is stopped at once.
"""

import os
import re
import selectors
import signal
import subprocess
import sys
import time
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, ArgValidationError, Capability, CapabilityContext, CapabilityError
from .proc import CancelToken
from .verify import VerificationResult

CHILD = Path(__file__).with_name("calc_child.py")
SECONDS = 3.0
MEMORY_MB = 400
OUTPUT_BYTES = 4096
MAX_CODE = 4000


class CalcError(RuntimeError):
    """The calculation did not finish cleanly, with words for the user and the model."""


def _stop(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        pass


def calculate(code: str, *, timeout_s: float = SECONDS, cancel_token: CancelToken | None = None) -> str:
    """Run a calculation in a child behind the kernel wall and return what it printed or evaluated."""
    try:
        argv = [
            sys.executable, "-I", "-S", "-B", str(CHILD),
            os.uname().machine, date.today().isoformat(),
        ]
    except OSError as exc:
        raise CalcError(f"the calculator could not be set up on this computer: {exc}") from exc
    try:
        proc = subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd="/",
            env={"LC_ALL": "C.UTF-8"},
            start_new_session=True,
        )
    except OSError as exc:
        raise CalcError(f"the calculator could not start: {exc}") from exc
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    try:
        proc.stdin.write(code.encode("utf-8"))
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass

    started = time.monotonic()
    deadline = started + timeout_s
    out, err = bytearray(), bytearray()
    timed_out = cancelled = too_much = False

    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        selector.register(proc.stderr, selectors.EVENT_READ)
        while selector.get_map():
            if cancel_token is not None and cancel_token.is_cancelled():
                cancelled = True
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            events = selector.select(min(0.05, remaining))
            if not events:
                if proc.poll() is not None:
                    break  # it ended and its pipes have nothing left (or something it made holds them)
                continue
            for key, _ in events:
                try:
                    data = os.read(key.fd, 8192)
                except OSError:
                    data = b""
                if not data:
                    selector.unregister(key.fileobj)
                    continue
                bucket = out if key.fileobj is proc.stdout else err
                if len(out) + len(err) + len(data) > OUTPUT_BYTES:
                    too_much = True
                    break
                bucket.extend(data)
            if too_much:
                break
    if cancelled or timed_out or too_much or proc.poll() is None:
        _stop(proc)
    for pipe in (proc.stdout, proc.stderr):
        try:
            pipe.close()
        except OSError:
            pass
    stdout = bytes(out).decode("utf-8", "replace")
    stderr = bytes(err).decode("utf-8", "replace")
    returncode = proc.poll()

    if cancelled:
        raise CalcError("cancelled")
    if too_much:
        raise CalcError(f"the calculation tried to write more than {OUTPUT_BYTES} bytes of output")
    if timed_out:
        raise CalcError(f"the calculation took longer than {timeout_s:g} seconds")
    if "no wall, no calculation" in stdout + stderr:
        raise CalcError("the calculator could not isolate this calculation on this computer")
    if returncode == 0:
        return stdout.strip()
    if returncode == 1 and stdout.startswith("error: "):
        raise CalcError(f"calculation failed: {stdout[7:].strip()}")
    if returncode is not None and returncode < 0:
        sig = -returncode
        if sig in (signal.SIGXCPU, signal.SIGKILL):
            raise CalcError(f"the calculation took longer than {timeout_s:g} seconds")
        if sig == signal.SIGSYS:
            raise CalcError("the calculation was stopped by the wall")
        raise CalcError(f"the calculation stopped with signal {sig}")
    detail = (stderr.strip() or stdout.strip()).splitlines()
    raise CalcError(f"the calculation failed (exit code {returncode})" + (f": {detail[-1][:200]}" if detail else ""))


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        result = calculate(args["code"], timeout_s=SECONDS, cancel_token=ctx.cancel_token)
    except CalcError as exc:
        raise CapabilityError(str(exc)) from exc
    return {"result": result}


def _preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "effect": f"calculate in a process with no files, programs or network ({SECONDS:g} s, {MEMORY_MB} MB, {OUTPUT_BYTES} bytes of output)",
    }


def _verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    result = output.get("result")
    if not isinstance(result, str):
        return VerificationResult(False, "the calculation returned no text result")
    size = len(result.encode("utf-8"))
    if size > OUTPUT_BYTES:
        return VerificationResult(False, f"the calculation returned {size} bytes, more than {OUTPUT_BYTES}")
    return VerificationResult(True, "calculation finished inside the wall", {"bytes": size})


def _normalize(args: dict[str, Any]) -> dict[str, Any]:
    if not args["code"].strip():
        raise ArgValidationError("argument 'code' must not be empty")
    return args


def calc_capability() -> Capability:
    return Capability(
        id="calc.run",
        description="Calculate with Python; last expression returned. Use for arithmetic, dates and statistics, not computer facts.",
        args={
            "code": ArgSpec(
                "text",
                "Python code; math, statistics, fractions, decimal, datetime, date, timedelta, re, json, random, today are available",
                required=True,
                max_length=MAX_CODE,
            )
        },
        risk=frozenset({"read"}),
        normalize_fn=_normalize,
        permission="calculate in a restricted child process",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_preview,
        run_fn=_run,
        verify_fn=_verify,
        timeout_s=SECONDS + 1.0,
        model_local_only=True,
    )


# ---------------------------------------------------------------------------
# Numbers in an answer that were neither asked for nor calculated

class _Digits(dict):
    """The digits of every script as 0 to 9, for `str.translate`."""

    def __missing__(self, code: int) -> int | str:
        value = unicodedata.decimal(chr(code), None)
        self[code] = code if value is None else str(value)
        return self[code]


DIGITS = _Digits()
NUMBER = re.compile(r"\d[\d.,]*\d|\d")
CODE = re.compile(r"```.*?(?:```|$)|`[^`\n]*`", re.S)
URL = re.compile(r"https?://\S+")


def _canon(token: str) -> str:
    raw = token.translate(DIGITS).replace(",", "")
    try:
        value = Decimal(raw)
        if value.is_finite():
            normalized = format(value.normalize(), "f")
            if "." in normalized:
                normalized = normalized.rstrip("0").rstrip(".")
            return normalized or "0"
    except (InvalidOperation, ValueError):
        pass
    return raw.lstrip("0") or "0"


def _is_small(token: str) -> bool:
    digits = re.sub(r"\D", "", token.translate(DIGITS))
    if len(digits) < 2:
        return True
    try:
        return Decimal(_canon(token)) <= 12
    except (InvalidOperation, ValueError):
        return False


def _tokens(text: str) -> list[str]:
    return NUMBER.findall(text)


def _rounded(token: str) -> set[str]:
    """A number as it reads once float noise is cleared: rounded to a few decimal places and to the nearest whole."""
    try:
        value = Decimal(token.translate(DIGITS).replace(",", ""))
    except (InvalidOperation, ValueError):
        return set()
    out = set()
    for places in range(0, 7):
        out.add(_canon(str(value.quantize(Decimal(1).scaleb(-places)))))
    return out


def uncalculated(question: str, answer: str, calculations: list[dict[str, Any]]) -> list[str]:
    """The numbers in an answer that are neither in the question nor in a calculation that was made."""
    known = {_canon(token) for token in _tokens(question)}
    for calculation in calculations:
        for token in (*_tokens(str(calculation.get("code", ""))), *_tokens(str(calculation.get("result", "")))):
            known.add(_canon(token))
            known.update(_rounded(token))  # 3400*1.15 is 3910.0000000000005 in float; "3,910" is still that result
    today = date.today()
    known.update({str(today.year), str(today.month), str(today.day)})
    found: list[str] = []
    prose = re.sub(r"\b\d{4}-\d\d-\d\d\b", " ", URL.sub(" ", CODE.sub("", answer)))  # the parts of a date are no results
    prose = re.sub(r"(?i)\b\d{1,2}(?::\d\d){1,2}\b|\b\d{1,2} ?[ap]\.?m\b", " ", prose)  # nor are those of a time
    for token in _tokens(prose):
        if _is_small(token):
            continue
        canonical = _canon(token)
        if canonical in known:
            continue
        if token not in found:
            found.append(token)
    return found


def doubts(question: str, answer: str, calculations: list[dict[str, Any]]) -> str:
    """What the user is told about numbers that a calculation did not produce."""
    if not calculations:
        return ""
    numbers = uncalculated(question, answer, calculations)
    if not numbers:
        return ""
    more = f" and {len(numbers) - 12} more" if len(numbers) > 12 else ""
    return (
        f"Not calculated: {', '.join(numbers[:12])}{more}. "
        "These numbers are neither in the question nor in the result of the calculation."
    )
