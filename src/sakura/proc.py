"""Small fixed-argv process runner with timeout and cooperative cancellation.

Every subprocess in Sakura uses shell=False and a fixed argv list validated upstream.
No model-provided executable string is ever passed to a shell.
"""

import os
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


def run_process(
    argv: list[str],
    *,
    timeout_s: float = 30.0,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    cancel_token: CancelToken | None = None,
    max_output_chars: int = 65536,
) -> ProcessResult:
    started = time.monotonic()
    full_env = dict(os.environ if env is None else env)
    full_env.setdefault("LC_ALL", "C.UTF-8")
    try:
        proc = subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd,
            env=full_env,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        return ProcessResult(
            returncode=127,
            stdout="",
            stderr=str(exc),
            timed_out=False,
            cancelled=False,
            duration_ms=int((time.monotonic() - started) * 1000),
            error=f"executable not found: {argv[0]}",
        )
    except OSError as exc:
        return ProcessResult(
            returncode=126,
            stdout="",
            stderr=str(exc),
            timed_out=False,
            cancelled=False,
            duration_ms=int((time.monotonic() - started) * 1000),
            error=str(exc),
        )

    deadline = started + timeout_s
    cancelled = False
    timed_out = False
    stdout = ""
    stderr = ""
    communicated = False
    while True:
        if cancel_token is not None and cancel_token.is_cancelled():
            cancelled = True
            _kill_group(proc)
            break
        if time.monotonic() >= deadline:
            timed_out = True
            _kill_group(proc)
            break
        try:
            stdout, stderr = proc.communicate(timeout=0.05)
            communicated = True
            break
        except subprocess.TimeoutExpired:
            continue
    if not communicated:
        try:
            out2, err2 = proc.communicate(timeout=1.0)
            stdout = out2 or stdout
            stderr = err2 or stderr
        except (subprocess.TimeoutExpired, ValueError):
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.communicate(timeout=0.5)
            except (subprocess.TimeoutExpired, ValueError, OSError):
                for pipe in (proc.stdout, proc.stderr):
                    try:
                        if pipe is not None:
                            pipe.close()
                    except OSError:
                        pass
    returncode = proc.returncode
    if len(stdout) > max_output_chars:
        stdout = stdout[:max_output_chars] + "\n...[truncated]"
    if len(stderr) > max_output_chars:
        stderr = stderr[:max_output_chars] + "\n...[truncated]"
    return ProcessResult(
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        cancelled=cancelled,
        duration_ms=int((time.monotonic() - started) * 1000),
        error=None,
    )
