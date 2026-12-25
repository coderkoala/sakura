"""Explicit local microphone recording through an installed WAV recorder.

Uses fixed argv (no shell) with pw-record, parecord or arecord for an exact bounded
duration. Recording is only started by the explicit CLI command after confirmation; the
temporary file lives in a private 0700 directory and is removed by the caller unless the
owner explicitly saves it with --out.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

MIN_SECONDS = 1
MAX_SECONDS = 300
STOP_GRACE_SECONDS = 3.0
RECORDER_ORDER = ("pw-record", "parecord", "arecord")


class RecorderError(RuntimeError):
    pass


def available_recorders() -> list[str]:
    return [name for name in RECORDER_ORDER if shutil.which(name)]


def find_recorder() -> str | None:
    found = available_recorders()
    return found[0] if found else None


def recorder_argv(recorder: str, target: Path) -> list[str]:
    binary = shutil.which(recorder) or recorder
    if recorder == "pw-record":
        return [binary, "--rate", "16000", "--channels", "1", str(target)]
    if recorder == "parecord":
        return [binary, "--rate=16000", "--channels=1", "--file-format=wav", str(target)]
    if recorder == "arecord":
        return [binary, "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", str(target)]
    raise RecorderError(f"unsupported recorder: {recorder!r}")


def record_audio(
    target: str | Path,
    seconds: int | float,
    *,
    recorder: str | None = None,
    stop_grace_s: float = STOP_GRACE_SECONDS,
) -> dict[str, Any]:
    """Record up to `seconds` from the microphone into `target` WAV; stop the recorder."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not seconds > 0:
        raise RecorderError("recording duration must be a positive number of seconds")
    if seconds > MAX_SECONDS:
        raise RecorderError(f"recording duration must be at most {MAX_SECONDS} seconds")
    path = Path(target)
    chosen = recorder or find_recorder()
    if not chosen:
        raise RecorderError(
            "no microphone recorder found; install one of: pw-record, parecord, arecord"
        )
    if chosen not in RECORDER_ORDER:
        raise RecorderError(f"unsupported recorder: {chosen!r}")
    argv = recorder_argv(chosen, path)
    error_file = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=error_file,
        )
    except OSError as exc:
        error_file.close()
        raise RecorderError(f"could not start {chosen}: {exc}") from exc
    try:
        try:
            proc.wait(timeout=float(seconds))
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=max(0.1, float(stop_grace_s)))
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=max(0.1, float(stop_grace_s)))
                except subprocess.TimeoutExpired:
                    pass
        try:
            error_file.seek(0)
            stderr = error_file.read(4096)
        except Exception:
            stderr = b""
    except Exception as exc:
        try:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=1)
        except Exception:
            pass
        raise RecorderError(f"recording failed: {exc}") from exc
    finally:
        try:
            error_file.close()
        except Exception:
            pass
    if not path.is_file() or path.stat().st_size <= 0:
        detail = stderr.decode("utf-8", errors="replace").strip().replace("\n", " ")
        returncode = proc.returncode
        reason = f": {detail[:300]}" if detail else ""
        if returncode not in (None, 0, -15, 143):
            reason = f" (exit {returncode})" + reason
        raise RecorderError(f"recorder {chosen} wrote no audio{reason}")
    return {
        "recorder": chosen,
        "path": str(path),
        "seconds": seconds,
        "bytes": int(path.stat().st_size),
    }
