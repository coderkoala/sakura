"""Small fixed-argv process runner with timeout and cooperative cancellation.

Every subprocess in Sakura uses shell=False and a fixed argv list validated upstream.
No model-provided executable string is ever passed to a shell.
"""

import codecs
import io
import os
import selectors
import signal
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Callable, Iterator, Mapping


@dataclass
class CancelToken:
    event: threading.Event = field(default_factory=threading.Event)
    external_check: Callable[[], bool] | None = None

    def is_cancelled(self) -> bool:
        if self.event.is_set():
            return True
        if self.external_check is not None:
            try:
                return bool(self.external_check())
            except Exception:
                return False
        return False

    def cancel(self) -> None:
        self.event.set()


@dataclass
class ProcessResult:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    cancelled: bool
    duration_ms: int
    error: str | None = None


@contextmanager
def sigint_cancel(token: CancelToken) -> Iterator[CancelToken]:
    """Turn Ctrl-C during a foreground ask into cooperative cancellation."""
    if threading.current_thread() is not threading.main_thread():
        yield token
        return
    previous = signal.getsignal(signal.SIGINT)

    def _handler(signum, frame) -> None:
        token.cancel()

    signal.signal(signal.SIGINT, _handler)
    try:
        yield token
    finally:
        signal.signal(signal.SIGINT, previous)


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except OSError:
            return
    try:
        proc.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass


class _Kept:
    """The first `head` and the last `tail` characters of a stream, so that any amount of output is safe to read."""

    def __init__(self, head: int, tail: int):
        self.head, self.tail = head, tail
        self.decoder = io.IncrementalNewlineDecoder(codecs.getincrementaldecoder("utf-8")("replace"), translate=True)
        self.start = self.end = ""
        self.cut = False

    def add(self, data: bytes, final: bool = False) -> str:
        text = self.decoder.decode(data, final)
        room = self.head - len(self.start)
        self.start += text[:room]
        rest = self.end + text[room:]
        self.cut = self.cut or len(rest) > self.tail
        self.end = rest[max(0, len(rest) - self.tail):]
        return text

    def text(self) -> str:
        self.add(b"", final=True)
        if not self.cut:
            return self.start + self.end
        return self.start + "\n...[truncated]" + ("\n" + self.end if self.end else "")


class _Lines:
    """Tells a listener about each whole line of a stream."""

    def __init__(self, stream: str, tell: Callable[[str, list[str]], None]):
        self.stream, self.tell, self.rest = stream, tell, ""

    def add(self, text: str, final: bool = False) -> None:
        *lines, self.rest = (self.rest + text).split("\n")
        if self.rest and (final or len(self.rest) > 65536):  # a line without an end must not fill the memory
            lines, self.rest = [*lines, self.rest], ""
        if lines:
            self.tell(self.stream, lines)


def run_process(
    argv: list[str],
    *,
    timeout_s: float = 30.0,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    cancel_token: CancelToken | None = None,
    max_output_chars: int = 65536,
    tail_chars: int = 0,
    input_text: str | None = None,
    on_start: Callable[[int], None] | None = None,
    on_lines: Callable[[str, list[str]], None] | None = None,
) -> ProcessResult:
    """Run a program to its end. Of longer output the first `max_output_chars` and the last `tail_chars` are kept.

    `on_start` hears the process id, and `on_lines` every line while the program runs, as ("stdout" or "stderr", lines).
    """
    started = time.monotonic()
    full_env = dict(os.environ if env is None else env)
    full_env.setdefault("LC_ALL", "C.UTF-8")

    def failed(returncode: int, exc: OSError, error: str) -> ProcessResult:
        duration_ms = int((time.monotonic() - started) * 1000)
        return ProcessResult(returncode, "", str(exc), timed_out=False, cancelled=False, duration_ms=duration_ms, error=error)

    try:
        proc = subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=full_env,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        return failed(127, exc, f"executable not found: {argv[0]}")
    except OSError as exc:
        return failed(126, exc, str(exc))

    if input_text is not None and proc.stdin is not None:
        try:
            proc.stdin.write(input_text.encode("utf-8"))
        except (BrokenPipeError, OSError):
            pass
        try:
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
    if on_start is not None:
        on_start(proc.pid)
    deadline = started + timeout_s
    cancelled = timed_out = False
    names = {proc.stdout: "stdout", proc.stderr: "stderr"}
    listeners = {pipe: _Lines(name, on_lines) for pipe, name in names.items()} if on_lines is not None else {}
    kept = {pipe: _Kept(max_output_chars, tail_chars) for pipe in (proc.stdout, proc.stderr)}
    with selectors.DefaultSelector() as selector:
        for pipe in kept:
            selector.register(pipe, selectors.EVENT_READ)
        while True:
            if not (cancelled or timed_out):
                cancelled = cancel_token is not None and cancel_token.is_cancelled()
                timed_out = not cancelled and time.monotonic() >= deadline
                if cancelled or timed_out:
                    _kill_group(proc)
                    deadline = time.monotonic() + 1.0  # for what it had already written
            elif time.monotonic() >= deadline:
                break  # something it started still holds the pipes
            if selector.get_map():
                for key, _ in selector.select(0.05):
                    data = os.read(key.fd, 65536)
                    text = kept[key.fileobj].add(data, final=not data)
                    if key.fileobj in listeners:
                        listeners[key.fileobj].add(text, final=not data)
                    if not data:
                        selector.unregister(key.fileobj)
            elif proc.poll() is not None:
                break
            else:
                try:
                    proc.wait(timeout=0.05)
                except subprocess.TimeoutExpired:
                    pass
    for pipe in kept:
        pipe.close()
    return ProcessResult(
        returncode=proc.poll(),
        stdout=kept[proc.stdout].text(),
        stderr=kept[proc.stderr].text(),
        timed_out=timed_out,
        cancelled=cancelled,
        duration_ms=int((time.monotonic() - started) * 1000),
    )
