"""Built-in typed capabilities for Sakura.

Each implementation uses fixed argv lists (shell=False) or Python APIs, validates
paths, provides a non-mutating preview and independently verifies the post-condition.
"""

import difflib
import math
import os
import re
import secrets
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .plural import many
from . import zones
from .abroad import abroad_capabilities
from .asks import ask_capabilities
from .away import away_capabilities
from .keys import keys_capabilities
from .chance import chance_capabilities
from .stopwatch import stopwatch_capabilities
from .brief import brief_capabilities
from .calc import calc_capability
from .calendar import calendar_capabilities
from .capabilities import (
    ArgSpec,
    ArgValidationError,
    Capability,
    CapabilityContext,
    CapabilityError,
    CapabilityRegistry,
    VerificationError,
    check_sensitive_path,
    is_sensitive_path,
    missing,
    resolve_path,
)
from .captures import capture_capabilities
from .checkups import checkup_capabilities
from .clearing import clearing_capabilities
from .clipboard import clipboard_capabilities
from .commitments import commitment_capabilities
from .compare import compare_capabilities
from .contacts import contact_capabilities
from .document_read import reading_capability
from .documents import citation_text
from .doing import doing_capabilities
from .drafts import draft_capabilities
from .faces import faces_capabilities
from .kitchen import kitchen_capabilities
from .photos import photo_capabilities
from .feeds import feed_capabilities
from .focus import focus_capabilities
from .goals import goal_capabilities
from .history import history_capabilities
from .imports import import_capabilities
from .instant_caps import instant_capabilities
from .journeys import journey_capabilities
from .ledger import ledger_capabilities
from .containers import container_capabilities
from .machine import machine_capabilities
from .mail import mail_capabilities
from .memory import MAX_MEMORY_CHARS
from .memory import MemoryError as NoteError
from .money import money_capabilities
from .batches import batch_capabilities
from .music import music_capabilities
from .nepal import nepal_capabilities
from .editing import editing_capabilities
from .opening import has_a_tool, opening_capabilities
from .each_day import each_day_capabilities
from .own_voice import own_voice_capabilities
from .packing import packing_capabilities
from .paint import paint_capability
from .working import working_capabilities
from .pages import page_capabilities
from .personas import persona_capabilities
from .post import post_capabilities
from .privacy import redact_secrets
from .privacy_status import privacy_capabilities
from .proc import run_process
from .records import record_capabilities
from .renewals import renewal_capabilities
from .repos import repo_capabilities
from .selfhealth import health_capabilities
from .shelving import shelving_capabilities
from .spending import spending_capabilities
from .system import collect_status, local_timezone_name, timezone_names, utc_offset
from .tidy import pdf_capabilities, tidy_capabilities
from .undo import undo_capabilities
from .upkeep import upkeep_capabilities
from .testing import testing_capabilities
from .exams import exam_capabilities
from .workshop import workshop_capabilities
from .chart import chart_capabilities
from .verify import (
    VerificationResult,
    verify_file_exists_nonempty,
    verify_service_active,
    verify_service_status_matches,
)
from .voice import voice_capabilities
from .waiting import waiting_capabilities
from .watchers import watcher_capabilities
from .wellbeing import wellbeing_capabilities
from .windows import window_capabilities

SERVICE_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_.@:-]{0,127}"
SCOPE_CHOICES = ("system", "user")


def _systemctl(scope: str, *args: str) -> list[str]:
    prefix = ["systemctl"]
    if scope == "user":
        prefix.append("--user")
    return prefix + list(args)


# ---------------------------------------------------------------------------
# shell.run (owner decision 14: free-form shell, exact approval every time)

SHELL_OUTPUT_CHARS = 12000
SHELL_TAIL_CHARS = 4000


def _shell_program() -> str:
    return shutil.which("bash") or ("/bin/bash" if Path("/bin/bash").is_file() else "/bin/sh")


def _shell_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if ctx.actor == "model" and (calls := has_a_tool(args["command"], args["cwd"])):
        raise CapabilityError(f"typed tools do this, and what only reads needs no yes. What they change can be undone, and approved by voice. Call them, with several changes in one plan.run: {calls}")
    return {
        "mutates": True,
        "effect": "run a free-form shell command on this computer (exact approval for this command and folder)",
        "command": args["command"],
        "runs in": args["cwd"],
        "shell": Path(_shell_program()).name,
        "timeout_s": args["timeout_s"],
        "on": "this computer",
        "danger": "anything your user can do; Sakura cannot undo or verify what it changed",
    }


def _shell_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    program = _shell_program()
    argv = [program, "-c", args["command"]]
    res = run_process(
        argv,
        timeout_s=float(args["timeout_s"]),
        env=ctx.env,
        cwd=args["cwd"],
        cancel_token=ctx.cancel_token,
        max_output_chars=min(SHELL_OUTPUT_CHARS, int(ctx.max_output_chars or SHELL_OUTPUT_CHARS)),
        tail_chars=SHELL_TAIL_CHARS,
    )
    stdout, _ = redact_secrets(res.stdout)
    stderr, _ = redact_secrets(res.stderr)
    output: dict[str, Any] = {
        "command": args["command"],
        "cwd": args["cwd"],
        "returncode": res.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "timed_out": res.timed_out,
        "cancelled": res.cancelled,
        "duration_ms": res.duration_ms,
    }
    if res.cancelled:
        raise CapabilityError("shell command cancelled", output)
    if res.timed_out:
        raise CapabilityError(f"shell command timed out after {args['timeout_s']} seconds", output)
    if res.error:
        raise CapabilityError(res.error, output)
    if res.returncode != 0:
        raise CapabilityError(f"shell command exited {res.returncode}", output)
    return output


def _shell_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    finished = (
        output.get("returncode") == 0
        and not output.get("timed_out")
        and not output.get("cancelled")
        and output.get("command") == args["command"]
        and output.get("cwd") == args["cwd"]
    )
    if not finished:
        return VerificationResult(False, "the shell command did not finish with exit code 0")
    return VerificationResult(True, "the shell command exited 0; Sakura cannot check what it changed")


# ---------------------------------------------------------------------------
# service.status / service.restart


SERVICE_PROPERTIES = ("LoadState", "ActiveState", "SubState", "UnitFileState")


def _service_show_argv(scope: str, service: str) -> list[str]:
    return _systemctl(scope, "show", "--property=" + ",".join(SERVICE_PROPERTIES), service)


def _service_status_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    service = args["service"]
    scope = args["scope"]
    argv = _service_show_argv(scope, service)
    res = run_process(
        argv,
        timeout_s=10.0,
        env=ctx.env,
        cancel_token=ctx.cancel_token,
    )
    if res.cancelled:
        raise CapabilityError("service status cancelled")
    if res.timed_out:
        raise CapabilityError("service status timed out")
    if res.error:
        raise CapabilityError(res.error)
    if res.returncode != 0:
        raise CapabilityError(f"systemctl show failed: {res.stderr.strip()[:400]}")
    # systemd prints properties in its own order, not the order asked for: read them by name.
    values = dict(line.strip().split("=", 1) for line in res.stdout.splitlines() if "=" in line)
    if not values.get("ActiveState") or not values.get("LoadState"):
        raise CapabilityError(f"unexpected systemctl show output: {res.stdout[:200]!r}")
    return {
        "service": service,
        "scope": scope,
        "argv": argv,
        "active": values["ActiveState"] == "active",
        "active_state": values["ActiveState"],
        "sub_state": values.get("SubState", ""),
        "load_state": values["LoadState"],
        "unit_file_state": values.get("UnitFileState", ""),
    }


def _service_status_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "argv": _service_show_argv(args["scope"], args["service"])}


def _service_status_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    service = output.get("service") or args.get("service")
    state = output.get("active_state", "unknown")
    substate = output.get("sub_state", "")
    load = output.get("load_state", "")
    if output.get("active"):
        return f"{service} is active" + (f" ({substate})." if substate else ".")
    if load == "not-found":
        return f"There is no {service} service here."
    return f"{service} is {state}" + (f" ({substate})." if substate else ".")


def _service_status_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    return verify_service_status_matches(
        args["service"],
        args["scope"],
        output.get("active_state"),
        ctx.env,
        timeout_s=10.0,
        cancel_token=ctx.cancel_token,
    )


def _service_restart_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": True,
        "argv": _systemctl(args["scope"], "restart", args["service"]),
        "effect": f"restart {args['scope']} service {args['service']} on this computer",
    }


def _service_restart_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    service = args["service"]
    scope = args["scope"]
    argv = _systemctl(scope, "restart", service)
    res = run_process(argv, timeout_s=min(ctx.default_timeout_s, 60.0), env=ctx.env, cancel_token=ctx.cancel_token)
    if res.cancelled:
        raise CapabilityError("service restart cancelled")
    if res.timed_out:
        raise CapabilityError("service restart timed out")
    if res.error:
        raise CapabilityError(res.error)
    if res.returncode != 0:
        raise CapabilityError(
            f"systemctl restart {service} failed (exit {res.returncode}): {res.stderr.strip()[:400]}"
        )
    return {
        "service": service,
        "scope": scope,
        "argv": argv,
        "restart_returncode": res.returncode,
        "restart_stdout": res.stdout.strip(),
        "restart_stderr": res.stderr.strip(),
    }


def _service_restart_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    return verify_service_active(
        args["service"],
        args["scope"],
        ctx.env,
        timeout_s=10.0,
        cancel_token=ctx.cancel_token,
    )


# ---------------------------------------------------------------------------
# media.convert (ffmpeg)

MEDIA_FORMATS: dict[str, dict[str, Any]] = {
    "opus": {
        "ext": "opus",
        "codec": ["-c:a", "libopus", "-b:a", "96k"],
        "formats": {"ogg", "matroska", "webm"},
        "magic": (b"OggS",),
    },
    "mp3": {
        "ext": "mp3",
        "codec": ["-c:a", "libmp3lame", "-q:a", "2"],
        "formats": {"mp3"},
        "magic": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
    },
    "wav": {
        "ext": "wav",
        "codec": ["-c:a", "pcm_s16le"],
        "formats": {"wav"},
        "magic": (b"RIFF",),
    },
    "flac": {
        "ext": "flac",
        "codec": ["-c:a", "flac"],
        "formats": {"flac"},
        "magic": (b"fLaC",),
    },
    "ogg": {
        "ext": "ogg",
        "codec": ["-c:a", "libvorbis", "-q:a", "5"],
        "formats": {"ogg"},
        "magic": (b"OggS",),
    },
    "aac": {
        "ext": "m4a",
        "codec": ["-c:a", "aac", "-b:a", "128k"],
        "formats": {"mov", "mp4", "m4a"},
        "magic": (b"ftyp",),
    },
    "mp4": {
        "ext": "mp4",
        "codec": ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-c:a", "aac"],
        "formats": {"mov", "mp4"},
        "magic": (b"ftyp",),
    },
    "webm": {
        "ext": "webm",
        "codec": ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-c:a", "libopus"],
        "formats": {"matroska", "webm"},
        "magic": (b"\x1aE\xdf\xa3",),
    },
    "gif": {
        "ext": "gif",
        "codec": [],
        "formats": {"gif"},
        "magic": (b"GIF8",),
    },
    "png": {
        "ext": "png",
        "codec": [],
        "formats": {"png_pipe", "image2", "png"},
        "magic": (b"\x89PNG\r\n\x1a\n",),
    },
    "jpg": {
        "ext": "jpg",
        "codec": ["-q:v", "2"],
        "formats": {"image2", "jpeg_pipe", "jpg_pipe", "mjpeg"},
        "magic": (b"\xff\xd8\xff",),
    },
    "webp": {
        "ext": "webp",
        "codec": [],
        "formats": {"webp", "image2"},
        "magic": (b"RIFF",),
    },
}


def _media_paths(args: dict[str, Any], ctx: CapabilityContext) -> tuple[Path, Path]:
    input_path = resolve_path(args["input"], ctx.cwd)
    fmt = args["format"]
    spec = MEDIA_FORMATS[fmt]
    if args.get("output"):
        output_path = resolve_path(args["output"], ctx.cwd)
    else:
        output_path = input_path.with_suffix("." + spec["ext"])
    return input_path, output_path


def _media_convert_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    input_path, output_path = _media_paths(args, ctx)
    spec = MEDIA_FORMATS[args["format"]]
    if not input_path.is_file():
        raise CapabilityError(missing(input_path))
    if output_path.exists() and not args["force"]:
        raise CapabilityError(f"{output_path} is there already. With force it would be overwritten")
    return {
        "mutates": True,
        "input": str(input_path),
        "output": str(output_path),
        "format": args["format"],
        "output_exists": output_path.exists(),
        "argv_template": [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(input_path),
            *spec["codec"],
            f"<temporary-output>.{spec['ext']}",
        ],
        "effect": f"convert {input_path} to {args['format']} at {output_path}",
    }


def _probe_media(path: Path, env: dict[str, str], cancel_token=None) -> tuple[bool, dict[str, Any]]:
    """Probe format with ffprobe when available, else check file magic bytes."""
    res = run_process(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=format_name",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ],
        timeout_s=10.0,
        env=env,
        cancel_token=cancel_token,
    )
    if res.error is None and not res.timed_out and not res.cancelled:
        formats = {
            part.strip().lower()
            for part in res.stdout.strip().split(",")
            if part.strip()
        }
        return res.returncode == 0, {
            "tool": "ffprobe",
            "returncode": res.returncode,
            "formats": sorted(formats),
            "stderr": res.stderr.strip()[:300],
        }
    magic = b""
    try:
        with path.open("rb") as fh:
            magic = fh.read(16)
    except OSError as exc:
        return False, {"tool": "magic", "error": str(exc)}
    return True, {"tool": "magic", "prefix_hex": magic[:16].hex()}


def _verify_media_output(path: Path, fmt: str, env: dict[str, str], cancel_token=None) -> VerificationResult:
    basic = verify_file_exists_nonempty(path)
    if not basic.passed:
        return basic
    spec = MEDIA_FORMATS[fmt]
    ok, probe = _probe_media(path, env, cancel_token)
    if probe.get("tool") == "ffprobe":
        if not ok:
            return VerificationResult(False, f"ffprobe failed on output: {probe.get('stderr', '')}", probe)
        formats = set(probe.get("formats", []))
        if not formats & spec["formats"]:
            return VerificationResult(
                False,
                f"output format {sorted(formats)} does not match requested {fmt} ({sorted(spec['formats'])})",
                probe,
            )
        return VerificationResult(True, f"ffprobe confirmed {fmt} output", {**basic.details, **probe})
    # ffprobe not installed: verify known file signature.
    try:
        with path.open("rb") as fh:
            head = fh.read(64)
    except OSError as exc:
        return VerificationResult(False, f"could not read output header: {exc}", probe)
    matched = False
    for magic in spec["magic"]:
        if fmt == "aac" or fmt in ("mp4",):
            matched = magic in head
        elif fmt == "webp":
            matched = head.startswith(b"RIFF") and head[8:12] == b"WEBP"
        else:
            matched = head.startswith(magic)
        if matched:
            break
    if not matched:
        return VerificationResult(
            False,
            f"output signature does not match requested format {fmt}",
            {**basic.details, **probe},
        )
    return VerificationResult(True, f"output signature confirmed {fmt}", {**basic.details, **probe})


def _media_convert_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    input_path, output_path = _media_paths(args, ctx)
    fmt = args["format"]
    spec = MEDIA_FORMATS[fmt]
    check_sensitive_path(input_path)
    check_sensitive_path(output_path)
    if not input_path.is_file():
        raise CapabilityError(f"input file not found: {input_path}")
    if not output_path.parent.is_dir():
        raise CapabilityError(f"output directory does not exist: {output_path.parent}")
    if output_path.exists() and not args["force"]:
        raise CapabilityError(f"output exists (use force with approval to overwrite): {output_path}")
    existed = output_path.exists()
    tmp_path = output_path.parent / f".sakura-{secrets.token_hex(8)}.{spec['ext']}"
    argv = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(input_path),
        *spec["codec"],
        str(tmp_path),
    ]
    try:
        res = run_process(
            argv,
            timeout_s=min(ctx.default_timeout_s, 600.0),
            env=ctx.env,
            cancel_token=ctx.cancel_token,
        )
        if res.cancelled:
            raise CapabilityError("media conversion cancelled")
        if res.timed_out:
            raise CapabilityError("media conversion timed out")
        if res.error:
            raise CapabilityError(res.error)
        if res.returncode != 0:
            raise CapabilityError(
                f"ffmpeg failed (exit {res.returncode}): {res.stderr.strip()[:400]}"
            )
        pre_verify = _verify_media_output(tmp_path, fmt, ctx.env, ctx.cancel_token)
        if not pre_verify.passed:
            raise VerificationError(
                f"converted output failed verification: {pre_verify.message}", pre_verify
            )
        os.replace(tmp_path, output_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    output = {
        "input": str(input_path),
        "output": str(output_path),
        "format": fmt,
        "argv": argv,
        "returncode": res.returncode,
        "size_bytes": output_path.stat().st_size,
        "ffmpeg_stderr": res.stderr.strip()[:1000],
    }
    if not existed:
        output["_undo"] = [{"kind": "trash", "path": str(output_path)}]
        output["_undo_summary"] = f"convert {input_path.name} to {output_path.name}"
    return output


def _media_convert_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    out = Path(output["output"])
    return _verify_media_output(out, args["format"], ctx.env, ctx.cancel_token)


def _media_dynamic_risk(args: dict[str, Any], ctx: CapabilityContext) -> frozenset[str]:
    risks: set[str] = set()
    if args.get("force"):
        risks.update({"destructive", "irreversible"})
    return frozenset(risks)


# ---------------------------------------------------------------------------
# files.search


def _files_search_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root = resolve_path(args["root"], ctx.cwd)
    check_sensitive_path(root)
    if not root.is_dir():
        raise CapabilityError(f"search root is not a directory: {root}")
    extensions = {ext.lower().lstrip(".") for ext in args.get("extensions", [])}
    for ext in extensions:
        if not re.fullmatch(r"[a-z0-9]{1,12}", ext):
            raise ArgValidationError(f"invalid extension: {ext!r}")
    min_size = int(args.get("min_size", 0))
    max_depth = int(args["max_depth"])
    limit = int(args["limit"])
    name_contains = (args.get("name_contains") or "").casefold()
    matches: list[dict[str, Any]] = []
    folders: list[str] = []
    names: dict[str, list[str]] = {}  # of every file, for what comes close
    truncated = deeper = False
    for current, dirs, files in os.walk(root, followlinks=False):
        try:
            rel = Path(current).relative_to(root)
            depth = 0 if str(rel) == "." else len(rel.parts)
        except ValueError:
            dirs[:] = []
            continue
        dirs[:] = sorted(d for d in dirs if not is_sensitive_path(Path(current) / d))
        if name_contains:
            folders += [str(Path(current) / d) for d in dirs if name_contains in d.casefold()]
        if depth >= max_depth:
            deeper |= bool(dirs)
            dirs[:] = []
        for filename in sorted(files):
            path = Path(current) / filename
            if is_sensitive_path(path):
                continue
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                resolved = path.resolve(strict=False)
                try:
                    resolved.relative_to(root)
                except ValueError:
                    continue
                names.setdefault(filename, []).append(str(path))
                if extensions and path.suffix.lower().lstrip(".") not in extensions:
                    continue
                if name_contains and name_contains not in filename.casefold():
                    continue
                size = path.stat().st_size
                if size < min_size:
                    continue
            except OSError:
                continue
            matches.append(
                {
                    "path": str(path),
                    "size_bytes": size,
                    "size_mb": round(size / (1024 * 1024), 2),
                }
            )
            if len(matches) >= limit + 1:
                truncated = True
                break
        if truncated:
            break
    if len(matches) > limit:
        matches = matches[:limit]
        truncated = True
    matches.sort(key=lambda item: (-item["size_bytes"], item["path"]))
    close = []
    if name_contains and not matches:
        by_name = {name.casefold(): name for name in names}
        near = [by_name[name] for name in by_name if name_contains in name] or [by_name[name] for name in difflib.get_close_matches(name_contains, by_name, n=5)]
        close = [path for name in near for path in names[name]][:5]
    return {
        "root": str(root),
        "filters": {
            "extensions": sorted(extensions),
            "min_size": min_size,
            "name_contains": args.get("name_contains") or "",
            "max_depth": max_depth,
        },
        "total": len(matches),
        "truncated": truncated,
        "results": matches,
        **({"folders": folders[:20]} if folders else {}),
        **({"close": close} if close else {}),
        **({"not searched": f"folders deeper than {max_depth}"} if deeper and not matches else {}),
    }


def _files_search_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    root = resolve_path(args["root"], ctx.cwd)
    return {
        "mutates": False,
        "root": str(root),
        "filters": {
            "extensions": args.get("extensions", []),
            "min_size": args.get("min_size", 0),
            "name_contains": args.get("name_contains"),
            "max_depth": args["max_depth"],
            "limit": args["limit"],
        },
        "effect": "read-only file search (no filesystem changes)",
    }


def _files_search_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    root = Path(output.get("root", ""))
    if not root.is_dir():
        return VerificationResult(False, f"search root missing after search: {root}", {"root": str(root)})
    results = output.get("results")
    if not isinstance(results, list) or output.get("total") != len(results):
        return VerificationResult(False, "search result structure inconsistent", {})
    for item in results:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            return VerificationResult(False, "invalid search result item", {})
        p = Path(item["path"])
        if is_sensitive_path(p):
            return VerificationResult(False, f"sensitive path leaked into search results: {p}", {})
        try:
            if not p.is_file() or p.stat().st_size != item.get("size_bytes"):
                return VerificationResult(False, f"search result stale or invalid: {p}", {})
            try:
                p.resolve(strict=False).relative_to(root.resolve())
            except ValueError:
                return VerificationResult(False, f"search result escaped root: {p}", {})
        except OSError as exc:
            return VerificationResult(False, f"search result unreadable: {exc}", {"path": str(p)})
    for name, exists in (("folders", Path.is_dir), ("close", Path.is_file)):
        for path in map(Path, output.get(name, ())):
            if is_sensitive_path(path) or not exists(path) or root not in path.parents:
                return VerificationResult(False, f"not a real one under {root}: {path}", {})
    return VerificationResult(
        True,
        f"verified {many(len(results), 'search result')} under {root}",
        {"root": str(root), "count": len(results)},
    )


# ---------------------------------------------------------------------------
# system.status


def _system_status_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read local CPU/memory/disk/GPU status"}


def _system_status_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    return collect_status(env=ctx.env, include_gpu=args["include_gpu"])


def _human_bytes(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "unknown"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(number) < 1024 or unit == "TiB":
            return f"{number:.0f} {unit}" if unit == "B" else f"{number:.1f} {unit}"
        number /= 1024
    return f"{number:.1f} TiB"


def _system_status_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    filesystems = output.get("filesystems") or []
    if not filesystems and output.get("disk"):
        disk = output["disk"]
        filesystems = [{"mount": disk.get("mount", "/"), "total_bytes": disk.get("total_bytes", 0), "free_bytes": disk.get("free_bytes", 0)}]
    seen: set[tuple[int, int]] = set()
    for row in filesystems[:6]:
        total = row.get("total_bytes") or 0
        same = (total, row.get("free_bytes") or 0)
        if same in seen or (seen and total < 2 << 30 and same[1] > total * 0.1):
            continue  # one disk under two names, or the small partition that the computer starts from
        seen.add(same)
        free = row.get("free_bytes") or 0
        used = row.get("used_bytes", max(0, total - free))
        percent = round(100 * used / total) if total else 0
        lines.append(f"Disk {row.get('mount', '/')}: {_human_bytes(free)} free of {_human_bytes(total)} ({percent}% used).")
    memory = output.get("memory") or {}
    total = memory.get("total_bytes") or 0
    available = memory.get("available_bytes") or 0
    used = max(0, total - available)
    percent = round(100 * used / total) if total else 0
    swap_total = memory.get("swap_total_bytes") or 0
    swap_free = memory.get("swap_free_bytes") or 0
    swap = f"; swap {_human_bytes(swap_free)} free of {_human_bytes(swap_total)}" if swap_total else "; no swap"
    lines.append(f"Memory: {_human_bytes(available)} free of {_human_bytes(total)} ({percent}% used){swap}.")
    gpus = output.get("gpus") or []
    if gpus:
        for gpu in gpus[:4]:
            name = gpu.get("name") or "GPU"
            total_mib = gpu.get("memory_total_mib") or 0
            used_mib = gpu.get("memory_used_mib")
            free_mib = gpu.get("memory_free_mib")
            if free_mib is None and used_mib is not None:
                free_mib = total_mib - used_mib
            lines.append(f"GPU {name}: {free_mib or 0} MiB free of {total_mib} MiB ({used_mib or 0} MiB used).")
    else:
        lines.append("No NVIDIA GPU found.")
    return lines


def _system_status_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    required = ["timestamp", "hostname", "platform", "cpu_count", "memory", "disk"]
    missing = [key for key in required if key not in output]
    if missing:
        return VerificationResult(False, f"system status missing fields: {', '.join(missing)}", {})
    if not isinstance(output.get("memory"), dict) or output["memory"].get("total_bytes", 0) <= 0:
        return VerificationResult(False, "invalid memory status", {})
    if not isinstance(output.get("cpu_count"), int) or output["cpu_count"] <= 0:
        return VerificationResult(False, "invalid cpu_count", {})
    return VerificationResult(True, "system status structure validated", {"cpu_count": output["cpu_count"]})


# ---------------------------------------------------------------------------
# git.status


def _git_status_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    path = resolve_path(args["path"], ctx.cwd)
    return {
        "mutates": False,
        "path": str(path),
        "argv": ["git", "-C", str(path), "status", "--porcelain=v1", "--branch"],
    }


def _parse_git_status(stdout: str) -> dict[str, Any]:
    entries = []
    branch_header = ""
    for line in stdout.splitlines():
        if line.startswith("## "):
            branch_header = line[3:]
            continue
        if len(line) >= 3:
            entries.append({"status": line[:2], "path": line[3:]})
    return {"branch_header": branch_header, "entries": entries, "clean": len(entries) == 0}


def _git_status_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path = resolve_path(args["path"], ctx.cwd)
    if not path.is_dir():
        raise CapabilityError(f"git path is not a directory: {path}")
    argv = ["git", "-C", str(path), "status", "--porcelain=v1", "--branch"]
    res = run_process(argv, timeout_s=15.0, env=ctx.env, cancel_token=ctx.cancel_token)
    if res.cancelled:
        raise CapabilityError("git status cancelled")
    if res.timed_out:
        raise CapabilityError("git status timed out")
    if res.error:
        raise CapabilityError(res.error)
    if res.returncode != 0:
        raise CapabilityError(f"git status failed: {res.stderr.strip()[:400]}")
    parsed = _parse_git_status(res.stdout)
    return {"path": str(path), "argv": argv, **parsed}


def _git_status_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str | list[str]:
    header = str(output.get("branch_header") or "")
    branch = header.split("...")[0].split(" ")[0].strip() if header else "HEAD"
    entries = output.get("entries") or []
    if not entries:
        extra = header[len(branch):].strip()
        return f"On branch {branch}{(' ' + extra) if extra else ''}: working tree clean."
    shown = [f"{item.get('status', '??').strip() or '?'} {item.get('path', '')}" for item in entries[:5]]
    more = f" and {len(entries) - 5} more" if len(entries) > 5 else ""
    return [f"On branch {branch}: {len(entries)} uncommitted change{'s' if len(entries) != 1 else ''} ({', '.join(shown)}{more})."]


def _git_status_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    path = Path(output.get("path", ""))
    res = run_process(
        ["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
        timeout_s=10.0,
        env=ctx.env,
        cancel_token=ctx.cancel_token,
    )
    if res.returncode != 0 or res.stdout.strip() != "true":
        return VerificationResult(
            False,
            f"git worktree check failed: {res.stderr.strip()[:200]}",
            {"returncode": res.returncode},
        )
    entries = output.get("entries")
    if not isinstance(entries, list) or not all(
        isinstance(e, dict) and isinstance(e.get("status"), str) and isinstance(e.get("path"), str)
        for e in entries
    ):
        return VerificationResult(False, "git status entries invalid", {})
    return VerificationResult(
        True,
        f"git repository verified with {len(entries)} status entries",
        {"path": str(path), "entries": len(entries)},
    )


# ---------------------------------------------------------------------------
# time.now


def _resolve_timezone(name: str | None) -> str | None:
    """`Asia/Kathmandu`, `kathmandu` or `new york`. None means this computer's own zone."""
    if not name:
        return None
    name = re.sub(r"[ _](?:right now|just now|now|at the moment|today|currently)$", "", str(name).strip(), flags=re.I)  # "in London right now"
    if str(name).strip().lower() in ("here", "local", "my time", "my timezone"):
        return None
    wanted = name.strip().replace(" ", "_").lower()
    names = timezone_names()
    matches = [zone for zone in names if zone.lower() == wanted]
    if not matches and "/" not in wanted:
        matches = [
            zone for zone in names
            if zone.rsplit("/", 1)[-1].lower() == wanted and not zone.startswith(("posix/", "right/"))
        ]
    if len(matches) != 1 and "/" not in wanted:
        try:
            if zone := zones.of_place(name):
                return zone
        except ValueError as exc:
            raise CapabilityError(str(exc)) from exc
        if not matches:
            raise CapabilityError(f"I do not know the time zone of {name.title() if name.islower() else name}. Name a large city near it")
    if len(matches) != 1:
        found = f": did you mean {', '.join(sorted(matches))}?" if matches else "; use Area/City, for example Europe/Berlin"
        raise CapabilityError(f"unknown time zone {name!r}{found}")
    return matches[0]


def _time_now_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": f"read the clock for {args.get('timezone') or 'this computer'}"}


def from_here(there: datetime) -> str:
    """How far another clock is from this one. A model subtracts quarter hours wrongly."""
    minutes = round(((there.utcoffset() or timedelta()) - (there.astimezone().utcoffset() or timedelta())).total_seconds() / 60)
    if not minutes:
        return "the same time as here"
    hours, rest = divmod(abs(minutes), 60)
    span = " and ".join(([f"{hours} hour{'' if hours == 1 else 's'}"] if hours else []) + ([f"{rest} minutes"] if rest else []))
    return f"{span} {'ahead of' if minutes > 0 else 'behind'} here"


def _time_now_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    zone = _resolve_timezone(args.get("timezone"))
    now = datetime.now(UTC).replace(microsecond=0)
    local = now.astimezone(ZoneInfo(zone) if zone else None)
    return {
        "timezone": zone or local_timezone_name(),
        "local_time": local.isoformat(),
        "weekday": local.strftime("%A"),
        "utc_offset": utc_offset(local),
        **({"from_here": from_here(local)} if zone else {}),
        "utc_time": now.isoformat(),
    }


def _time_now_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    local = datetime.fromisoformat(str(output.get("local_time", "")))
    zone = output.get("timezone") or ""
    day = output.get("weekday") or local.strftime("%A")
    return f"It is {local.strftime('%H:%M')} on {day}, {local.strftime('%d %B %Y')}" + (f" ({zone})." if zone else ".")


def _time_now_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    """Ask the system's own `date`, which does not share Python's time zone code."""
    zone = _resolve_timezone(args.get("timezone"))
    env = {**ctx.env, "LC_ALL": "C", **({"TZ": f":{zone}"} if zone else {})}
    res = run_process(["date", "+%Y-%m-%dT%H:%M:%S%z"], timeout_s=5.0, env=env, cancel_token=ctx.cancel_token)
    try:
        expected = datetime.strptime(res.stdout.strip(), "%Y-%m-%dT%H:%M:%S%z")
        reported = datetime.fromisoformat(output["local_time"])
    except (KeyError, ValueError):
        return VerificationResult(False, "could not cross-check the time with `date`", {"date": res.stdout.strip()})
    same_offset = expected.utcoffset() == reported.utcoffset()
    close = abs((expected - reported).total_seconds()) <= 5
    return VerificationResult(
        same_offset and close,
        "time cross-checked with `date`" if same_offset and close else "`date` gives a different time",
        {"date": res.stdout.strip(), "reported": output["local_time"]},
    )


# ---------------------------------------------------------------------------
# time.convert (backlog: any time between zones)


def _time_local_datetime(text: str, zone_name: str) -> datetime:
    raw = " ".join(str(text).strip().split())
    zone = ZoneInfo(zone_name)
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=zone)
        except ValueError:
            continue
    for value in (raw, raw.upper()):
        for fmt in ("%H:%M:%S", "%H:%M", "%I:%M%p", "%I:%M %p", "%I%p", "%I %p"):
            try:
                clock = datetime.strptime(value, fmt).time()
            except ValueError:
                continue
            return datetime.combine(datetime.now(zone).date(), clock).replace(tzinfo=zone)
    raise ValueError(raw)


def _time_convert_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    target = args.get("to_zone") or "this computer's time zone"
    return {"mutates": False, "effect": f"convert {args['when']} from {args['from_zone']} to {target}", "on": "this computer"}


def _time_convert_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        source_name = _resolve_timezone(args["from_zone"]) or local_timezone_name()
        target_name = _resolve_timezone(args.get("to_zone"))
        source = _time_local_datetime(args["when"], source_name)
    except (CapabilityError, ValueError, KeyError):
        return {"supported": False, "when": args["when"]}
    if not target_name and source_name == local_timezone_name():
        raise CapabilityError(f"both are {source_name}, so there is nothing to convert. Say the other place in to_zone")
    if (target_name or local_timezone_name()) == source_name:
        raise CapabilityError(f"both are {source_name}, so there is nothing to convert. The owner's own place is `here`, in from_zone or to_zone")
    target = source.astimezone(ZoneInfo(target_name) if target_name else None)
    return {
        "supported": True,
        "when": args["when"],
        "from_zone": source_name,
        "to_zone": target_name or local_timezone_name(),
        "source_local": source.isoformat(),
        "converted_local": target.isoformat(),
        "converted_utc": target.astimezone(UTC).isoformat(),
        "source_utc_offset": utc_offset(source),
        "converted_utc_offset": utc_offset(target),
    }


def _time_convert_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str | None:
    if output.get("supported") is False:
        return None
    try:
        source = datetime.fromisoformat(output["source_local"])
        target = datetime.fromisoformat(output["converted_local"])
    except (KeyError, ValueError, TypeError):
        return None
    fmt = "%H:%M on %A, %d %B %Y"
    return (
        f"{source.strftime(fmt)} in {output['from_zone']} is "
        f"{target.strftime(fmt)} in {output['to_zone']}."
    )


def _time_convert_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    if output.get("supported") is False:
        return VerificationResult(True, "time could not be read; the model gets the question")
    try:
        source = datetime.fromisoformat(output["source_local"])
        target = datetime.fromisoformat(output["converted_local"])
        source_zone = ZoneInfo(output["from_zone"])
        target_zone = ZoneInfo(output["to_zone"])
    except (KeyError, ValueError, TypeError):
        return VerificationResult(False, "converted time result invalid")
    same_instant = source.astimezone(UTC) == target.astimezone(UTC)
    offsets_ok = (
        source.utcoffset() == source_zone.utcoffset(source.replace(tzinfo=None))
        and target.utcoffset() == target_zone.utcoffset(target.replace(tzinfo=None))
    )
    return VerificationResult(
        same_instant and offsets_ok,
        "the two clocks are the same instant" if same_instant and offsets_ok else "time zones or instant do not match",
        {"source_utc": source.astimezone(UTC).isoformat(), "target_utc": target.astimezone(UTC).isoformat()},
    )


# ---------------------------------------------------------------------------
# memory.search


def _memory_search_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "query": args["query"],
        "scope": args.get("scope"),
        "limit": args["limit"],
        "effect": "read-only search over explicit user/project memory (excludes expired and sensitive records)",
    }


def _memory_search_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.memory is None:
        raise CapabilityError("memory store is not available in this context")
    results = ctx.memory.search(
        args["query"],
        scope=args.get("scope"),
        limit=args["limit"],
    )
    out = {"query": args["query"], "scope": args.get("scope"), "results": results}
    if results:
        return out
    from .instant_caps import files_that_may_say

    return {**out, **files_that_may_say(ctx, args["query"])}


def _notes_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.memory is None:
        raise CapabilityError("notes are not available here")
    rows = sorted(ctx.memory.list(include_sensitive=False), key=lambda each: each["id"], reverse=True)
    return {"count": len(rows), "notes": [{"id": each["id"], "content": str(each["content"])} for each in rows[:10]]}


def _notes_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    if not output["count"]:
        return ["You have no notes yet. To make one, say: note that, and then what it is."]
    more = output["count"] - len(output["notes"])
    return [*(f"- {each['content']}" for each in output["notes"]), *([f"And {more} older ones."] if more else [])]


def _memory_search_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    results = output.get("results")
    if not isinstance(results, list):
        return VerificationResult(False, "memory search results missing", {})
    for item in results:
        if not isinstance(item, dict) or "id" not in item or "content" not in item:
            return VerificationResult(False, "invalid memory search record", {})
        try:
            saved = ctx.memory.get(item["id"])["content"]
        except NoteError:
            saved = None
        if saved != item["content"]:
            return VerificationResult(False, f"note {item['id']} does not say that", {})
    return VerificationResult(True, f"memory search returned {many(len(results), 'record')}", {"count": len(results)})


# ---------------------------------------------------------------------------
# memory.save: a model may suggest a note; it is saved only after the user approves it


def _memory_save_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": True,
        "effect": f"save a note: {args['content'][:200]}",
        "scope": "user",
        "saved only after approval": True,
    }


def _memory_save_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.memory is None:
        raise CapabilityError("memory store is not available in this context")
    source = "model" if ctx.actor == "model" else "cli"
    try:
        item = ctx.memory.add("user", args["content"], source=source)
    except NoteError as exc:
        raise CapabilityError(str(exc)) from exc
    return {
        "id": item["id"],
        "scope": item["scope"],
        "content": item["content"],
        "source": item["source"],
    }


def _memory_save_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    if ctx.memory is None:
        return VerificationResult(False, "memory store is not available")
    note_id = output.get("id") if isinstance(output, dict) else None
    if not isinstance(note_id, int) or isinstance(note_id, bool):
        return VerificationResult(False, "saved note id is missing")
    try:
        saved = ctx.memory.get(note_id)
    except NoteError:
        return VerificationResult(False, f"note {note_id} is not there")
    if saved.get("content") != args["content"] or saved.get("scope") != "user":
        return VerificationResult(False, f"note {note_id} does not have the approved text")
    return VerificationResult(True, f"saved note {note_id}", {"id": note_id})


# ---------------------------------------------------------------------------
# docs.search


def _docs_search_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "query": args["query"],
        "limit": args["limit"],
        "root": args.get("root"),
        "embeddings": args.get("embeddings", True),
        "effect": "read-only search over the explicit opt-in local document index",
    }


def _docs_search_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.documents is None:
        raise CapabilityError("document index is not available in this context")
    try:
        return ctx.documents.search(
            args["query"],
            limit=args["limit"],
            root=args.get("root"),
            use_embeddings=bool(args.get("embeddings", True)),
            cwd=ctx.cwd,
        )
    except Exception as exc:
        raise CapabilityError(str(exc)) from exc


def _docs_search_verify(
    ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
) -> VerificationResult:
    if not isinstance(output, dict):
        return VerificationResult(False, "document search output missing", {})
    if output.get("mode") not in ("fts", "hybrid"):
        return VerificationResult(False, "invalid document search mode", {})
    if not isinstance(output.get("embeddings"), dict):
        return VerificationResult(False, "document search embedding status missing", {})
    results = output.get("results")
    if not isinstance(results, list):
        return VerificationResult(False, "document search results missing", {})
    if output.get("returned") != len(results):
        return VerificationResult(False, "document search returned count mismatch", {})
    for item in results:
        if not isinstance(item, dict):
            return VerificationResult(False, "invalid document search result", {})
        path = item.get("path")
        citation = item.get("citation")
        start = item.get("start_line")
        end = item.get("end_line")
        snippet = item.get("snippet")
        score = item.get("score")
        if not isinstance(path, str) or not path:
            return VerificationResult(False, "document result missing path", {})
        if not isinstance(citation, str):
            return VerificationResult(False, "document result citation invalid", {})
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or start < 1
            or end < start
        ):
            return VerificationResult(False, "document result line range invalid", {})
        if not isinstance(snippet, str):
            return VerificationResult(False, "document result snippet invalid", {})
        if citation != citation_text(path, start, end) or not ctx.documents.holds(path, start, end, snippet):
            return VerificationResult(False, f"the index does not hold {citation} with that text", {})
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
            return VerificationResult(False, "document result score invalid", {})
    return VerificationResult(
        True,
        f"document search returned {many(len(results), 'cited result')}",
        {"count": len(results), "mode": output.get("mode")},
    )


# ---------------------------------------------------------------------------
# registry construction


def default_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()
    registry.register(calc_capability())
    for capability in instant_capabilities():
        registry.register(capability)
    for capability in (
        *checkup_capabilities(), *compare_capabilities(), *contact_capabilities(), *draft_capabilities(),
        *calendar_capabilities(), *waiting_capabilities(), *commitment_capabilities(),
        *renewal_capabilities(), *mail_capabilities(), *capture_capabilities(),
        *watcher_capabilities(), *goal_capabilities(), *ledger_capabilities(),
        *wellbeing_capabilities(), *exam_capabilities(), *photo_capabilities(), *kitchen_capabilities(), *record_capabilities(), *focus_capabilities(), *history_capabilities(), *money_capabilities(), *repo_capabilities(), *testing_capabilities(), *workshop_capabilities(), *chart_capabilities(), *post_capabilities(), *machine_capabilities(), *container_capabilities(), *clearing_capabilities(), *shelving_capabilities(), *abroad_capabilities(), *faces_capabilities(), *upkeep_capabilities(), *feed_capabilities(), *page_capabilities(), *journey_capabilities(), *ask_capabilities(), *privacy_capabilities(), *voice_capabilities(), *window_capabilities(),
        *doing_capabilities(), *import_capabilities(), *packing_capabilities(), paint_capability(), *each_day_capabilities(), *own_voice_capabilities(), *working_capabilities(), *away_capabilities(), *stopwatch_capabilities(), *chance_capabilities(), *keys_capabilities(), *clipboard_capabilities(), reading_capability(),
        *opening_capabilities(), *editing_capabilities(), *batch_capabilities(), *music_capabilities(),
        *brief_capabilities(), *spending_capabilities(), *health_capabilities(),
        *nepal_capabilities(), *persona_capabilities(),
        *tidy_capabilities(),
        *pdf_capabilities(), *undo_capabilities(),
    ):
        registry.register(capability)

    registry.register(
        Capability(
            id="service.status",
            description="Read the state of a systemd service on this computer.",
            args={
                "service": ArgSpec(
                    "str",
                    "systemd unit/service name",
                    required=True,
                    pattern=SERVICE_PATTERN,
                ),
                "scope": ArgSpec(
                    "str", "systemd scope", default="system", choices=SCOPE_CHOICES
                ),
            },
            risk=frozenset({"read"}),
            permission="read service state",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_service_status_preview,
            run_fn=_service_status_run,
            verify_fn=_service_status_verify,
            timeout_s=15.0,
            examples=(
                ("is nginx running", {"service": "nginx"}),
                ("is nginx active", {"service": "nginx"}),
                ("is the nginx service running", {"service": "nginx"}),
                ("is the ssh service running", {"service": "ssh"}),
                ("is ssh running", {"service": "ssh"}),
                ("what is the status of nginx", {"service": "nginx"}),
                ("check the nginx service", {"service": "nginx"}),
                ("check nginx service", {"service": "nginx"}),
                ("service nginx status", {"service": "nginx"}),
                ("is the nginx service active", {"service": "nginx"}),
                ("is nginx service running", {"service": "nginx"}),
                ("is the ssh service active", {"service": "ssh"}),
                ("check if nginx is running", {"service": "nginx"}),
                ("is nginx service active", {"service": "nginx"}),
            ),
            answer_fn=_service_status_answer,
        )
    )

    registry.register(
        Capability(
            id="service.restart",
            description="Restart a systemd service on this computer and verify it is active.",
            args={
                "service": ArgSpec(
                    "str",
                    "systemd unit/service name",
                    required=True,
                    pattern=SERVICE_PATTERN,
                ),
                "scope": ArgSpec(
                    "str", "systemd scope", default="system", choices=SCOPE_CHOICES
                ),
            },
            risk=frozenset({"privileged", "modify"}),
            permission="restart systemd service (approval required)",
            idempotency="converges to active state when repeated; no rollback",
            rollback="none (restart is not reversible; approval bound to exact args)",
            preview_fn=_service_restart_preview,
            run_fn=_service_restart_run,
            verify_fn=_service_restart_verify,
            timeout_s=60.0,
        )
    )

    registry.register(
        Capability(
            id="media.convert",
            description="Convert audio, video or image files with ffmpeg.",
            args={
                "input": ArgSpec("str", "input media path", required=True),
                "format": ArgSpec(
                    "str",
                    "target format",
                    required=True,
                    choices=tuple(sorted(MEDIA_FORMATS)),
                ),
                "output": ArgSpec("str", "where to, else beside the input"),
                "force": ArgSpec(
                    "bool",
                    "overwrite an existing file",
                    default=False,
                ),
            },
            risk=frozenset({"modify"}),
            permission="write converted file (overwrite requires approval)",
            idempotency="refuses overwrite by default; safe for new output path",
            rollback="sakura undo puts the new file in the trash; a file that was written over does not come back",
            preview_fn=_media_convert_preview,
            run_fn=_media_convert_run,
            verify_fn=_media_convert_verify,
            timeout_s=600.0,
            dynamic_risk_fn=_media_dynamic_risk,
        )
    )

    registry.register(
        Capability(
            id="files.search",
            description="Search files on this computer by extension, size, name and depth, and folders by name.",
            args={
                "root": ArgSpec("str", "folder to search", default="."),
                "extensions": ArgSpec(
                    "list[str]",
                    "without dot, such as pdf",
                    default=[],
                    max_items=16,
                    pattern=r"\.?[A-Za-z0-9]{1,12}",
                ),
                "min_size": ArgSpec(
                    "int", "bytes", default=0, min_value=0
                ),
                "name_contains": ArgSpec("str", "a part of the name"),
                "max_depth": ArgSpec("int", "maximum directory depth", default=4, min_value=1, max_value=20),
                "limit": ArgSpec("int", "maximum results", default=100, min_value=1, max_value=1000),
            },
            risk=frozenset({"read"}),
            permission="read-only file metadata search",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_files_search_preview,
            run_fn=_files_search_run,
            verify_fn=_files_search_verify,
            timeout_s=30.0,
        )
    )

    registry.register(
        Capability(
            id="system.status",
            description="Collect this computer's status: CPU, memory, disk and optional GPU facts.",
            args={
                "include_gpu": ArgSpec(
                    "bool", "query nvidia-smi if available", default=True
                )
            },
            risk=frozenset({"read"}),
            permission="read-only local system status",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_system_status_preview,
            run_fn=_system_status_run,
            verify_fn=_system_status_verify,
            timeout_s=15.0,
            examples=(
                ("how much disk space is free", {}),
                ("how much free disk space is left", {}),
                ("how much free space is left", {}),
                ("how much free space is left on my root drive", {}),
                ("how much free space is left on my root disk", {}),
                ("disk space", {}),
                ("disk usage", {}),
                ("free disk space", {}),
                ("how full is the disk", {}),
                ("how full is my disk", {}),
                ("is the disk full", {}),
                ("is my disk full", {}),
                ("how much disk space do i have", {}),
                ("how much ram is free", {}),
                ("how much ram do i have left", {}),
                ("how much memory do i have left", {}),
                ("how much free memory is left", {}),
                ("how much memory is free", {}),
                ("memory usage", {}),
                ("ram usage", {}),
                ("is memory full", {}),
                ("is my memory full", {}),
                ("how much memory and disk is free", {}),
                ("how much disk and memory is free", {}),
                ("how much vram is in use", {}),
                ("how much vram is free", {}),
                ("how much gpu memory is free", {}),
                ("is there a gpu", {}),
                ("what gpu is in this computer", {}),
                ("disk/vram free", {}),
                ("vram usage", {}),
                ("how much free disk space", {}),
                ("how much disk space is left", {}),
                ("how much disk space is there", {}),
                ("how much free disk space do i have", {}),
                ("how much free space do i have", {}),
                ("how much space is left", {}),
                ("how much space is left on my disk", {}),
                ("how much space is left on my drive", {}),
                ("how much space is left on my root drive", {}),
                ("how much disk space is in use", {}),
                ("how much memory is there", {}),
                ("how much ram is there", {}),
                ("how much memory is in use", {}),
                ("how much free memory do i have", {}),
                ("how much free ram do i have", {}),
                ("how much vram is there", {}),
                ("how much gpu memory is there", {}),
                ("how much gpu memory is used", {}),
                ("how much gpu memory is in use", {}),
                ("what is my disk usage", {}),
                ("what is my memory usage", {}),
                ("how full is my root disk", {}),
                ("how much ram is used", {}),
                ("how much memory is used", {}),
                ("how much vram is used", {}),
                ("how much memory is available", {}),
                ("how much ram is available", {}),
                ("how much space do i have left", {}),
                ("free space on my drive", {}),
                ("free space on my disk", {}),
                ("how much room is left on my disk", {}),
                ("disk capacity", {}),
                ("swap usage", {}),
                ("what gpu do i have", {}),
                ("what graphics card do i have", {}),
                ("what graphics card is in this computer", {}),
                ("how much memory is left", {}),
                ("how much ram is left", {}),
                ("how much disk is left", {}),
                ("how much disk is free", {}),
                ("how much space is free", {}),
                ("how much free space is there", {}),
                ("how much free disk space is there", {}),
                ("how much free memory is there", {}),
                ("check disk space", {}),
                ("check memory", {}),
                ("how much room is on my disk", {}),
                ("how much room is left", {}),
                ("how much storage is left", {}),
                ("how much storage do i have", {}),
                ("how much free storage", {}),
                ("how much free vram", {}),
                ("what gpu is installed", {}),
                ("do i have a gpu", {}),
                ("is there an nvidia gpu", {}),
                ("how much gpu memory is left", {}),
                ("how much vram is available", {}),
                ("give me disk and memory usage", {}),
                ("show disk and memory", {}),
            ),
            aliases=(
                ("ram", "memory"),
                ("drive", "disk"),
                ("storage", "disk"),
                ("vram", "gpu"),
                ("room", "space"),
                ("capacity", "space"),
                ("available", "free"),
                ("graphics", "gpu"),
            ),
            answer_fn=_system_status_answer,
        )
    )

    registry.register(
        Capability(
            id="git.status",
            description="Read git working tree status for a directory on this computer.",
            args={"path": ArgSpec("str", "git repository directory", default=".")},
            risk=frozenset({"read"}),
            permission="read-only git status",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_git_status_preview,
            run_fn=_git_status_run,
            verify_fn=_git_status_verify,
            timeout_s=20.0,
            examples=(
                ("which branch is this", {}),
                ("which branch am i on", {}),
                ("what branch am i on", {}),
                ("any uncommitted changes", {}),
                ("are there uncommitted changes", {}),
                ("is there uncommitted changes", {}),
                ("is the repo clean", {}),
                ("is this repo clean", {}),
                ("git status", {}),
                ("what changed in this repo", {}),
                ("what changed here", {}),
                ("status of this repo", {}),
                ("what branch is this", {}),
                ("current branch", {}),
                ("which branch", {}),
                ("what is git status", {}),
                ("repository status", {}),
                ("are there changes", {}),
                ("are there any uncommitted changes", {}),
                ("do i have uncommitted changes", {}),
                ("is the working tree clean", {}),
                ("is the repository clean", {}),
                ("is the git repo clean", {}),
                ("what is the git status", {}),
                ("show git status", {}),
                ("which branch am i on right now", {}),
                ("what files are changed", {}),
                ("is there anything to commit", {}),
            ),
            answer_fn=_git_status_answer,
        )
    )

    registry.register(
        Capability(
            id="docs.search",
            description="Search the explicit opt-in local document index with citations.",
            args={
                "query": ArgSpec("str", "search words", required=True),
                "limit": ArgSpec(
                    "int", "maximum results", default=10, min_value=1, max_value=50
                ),
                "root": ArgSpec(
                    "str", "optional granted root path filter"
                ),
                "embeddings": ArgSpec(
                    "bool",
                    "use local embeddings reranking when available",
                    default=True,
                ),
            },
            risk=frozenset({"read"}),
            permission="read-only opt-in local document index search",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_docs_search_preview,
            run_fn=_docs_search_run,
            verify_fn=_docs_search_verify,
            timeout_s=15.0,
        )
    )

    registry.register(
        Capability(
            id="memory.save",
            description="Suggest a note; saved only after the user approves it.",
            args={"content": ArgSpec("text", "note text", required=True, max_length=MAX_MEMORY_CHARS)},
            risk=frozenset({"modify"}),
            permission="save a note in explicit user memory (model proposals require approval)",
            idempotency="creates one new note per approved call; rerun only when another note is intended",
            rollback="delete the saved note with: sakura memory delete ID",
            always_approval=True,
            preview_fn=_memory_save_preview,
            run_fn=_memory_save_run,
            verify_fn=_memory_save_verify,
            timeout_s=10.0,
        )
    )

    registry.register(
        Capability(
            id="memory.saved",
            description="Read out what the owner had saved, the newest first.",
            args={},
            risk=frozenset({"read"}),
            permission="read-only, without what is marked sensitive",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=lambda args, ctx: {"mutates": False, "effect": "read your saved notes"},
            run_fn=_notes_run,
            verify_fn=lambda ctx, args, output: VerificationResult(_notes_run(ctx, args) == output, "read again"),
            answer_fn=_notes_answer,
            timeout_s=10.0,
            on_shelf=True,
            examples=(("read me my notes", {}), ("read my notes", {}), ("what are my notes", {}), ("show my notes", {}), ("show me my notes", {}), ("what notes do I have", {}), ("do I have any notes", {}), ("list my notes", {})),
        )
    )

    registry.register(
        Capability(
            id="memory.search",
            description="Search explicit local user/project memory with SQLite FTS5.",
            args={
                "query": ArgSpec("str", "search words", required=True),
                "scope": ArgSpec("str", "memory scope filter", choices=("user", "project")),
                "limit": ArgSpec("int", "maximum results", default=10, min_value=1, max_value=50),
            },
            risk=frozenset({"read"}),
            permission="read-only explicit memory search",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_memory_search_preview,
            run_fn=_memory_search_run,
            verify_fn=_memory_search_verify,
            timeout_s=10.0,
        )
    )

    registry.register(
        Capability(
            id="time.now",
            description="Tell the current date and time here or in another time zone.",
            args={
                "timezone": ArgSpec(
                    "str",
                    "time zone such as Europe/Berlin, or a city; leave out for this computer's own",
                    pattern=r"[A-Za-z][A-Za-z0-9_+/ -]{0,63}",
                )
            },
            risk=frozenset({"read"}),
            permission="read-only clock",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_time_now_preview,
            run_fn=_time_now_run,
            verify_fn=_time_now_verify,
            timeout_s=10.0,
            examples=(
                ("what time is it", {}),
                ("what time is it now", {}),
                ("what's the time", {}),
                ("what is the time", {}),
                ("tell me the time", {}),
                ("what time is it in tokyo", {"timezone": "tokyo"}),
                ("what time is it in new york", {"timezone": "new york"}),
                ("what time is it in kathmandu", {"timezone": "kathmandu"}),
                ("what is the time in tokyo", {"timezone": "tokyo"}),
                ("what time in tokyo", {"timezone": "tokyo"}),
                ("what is the date", {}),
                ("what is the date today", {}),
                ("what day is it", {}),
                ("what day is it today", {}),
                ("what is today's date", {}),
                ("current time", {}),
                ("time now", {}),
                ("what time is it right now", {}),
                ("what is the current time", {}),
                ("what is the current date", {}),
                ("what is today", {}),
                ("what is the day today", {}),
                ("current date", {}),
                ("date now", {}),
                ("what year is it", {}),
                ("what month is it", {}),
                ("what is the time right now", {}),
                ("what is the date right now", {}),
                ("what is today's date today", {}),
            ),
            answer_fn=_time_now_answer,
        )
    )

    registry.register(
        Capability(
            id="time.convert",
            description="Convert a clock time or date-time from one time zone to another (default: this computer's zone).",
            args={
                "when": ArgSpec(
                    "str",
                    "a time such as 15:00 or 3pm, or a date and time such as 2026-12-25 15:00",
                    required=True,
                    pattern=r"(?:[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?: ?[AaPp][Mm])?|[0-9]{1,2} ?[AaPp][Mm]|[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?)",
                ),
                "from_zone": ArgSpec(
                    "str",
                    "time zone such as Europe/Berlin, a city, or here",
                    required=True,
                    pattern=r"[A-Za-z][A-Za-z0-9_+/ -]{0,63}",
                ),
                "to_zone": ArgSpec(
                    "str",
                    "target time zone or city; leave out for this computer's own",
                    pattern=r"[A-Za-z][A-Za-z0-9_+/ -]{0,63}",
                ),
            },
            risk=frozenset({"read"}),
            permission="read-only time zone conversion",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_time_convert_preview,
            run_fn=_time_convert_run,
            verify_fn=_time_convert_verify,
            timeout_s=5.0,
            on_shelf=True,
            examples=(
                ("what is 15:00 berlin here", {"when": "15:00", "from_zone": "berlin", "to_zone": "here"}),
                ("what time is 15:00 in berlin here", {"when": "15:00", "from_zone": "berlin", "to_zone": "here"}),
                ("what is 15:00 berlin in tokyo", {"when": "15:00", "from_zone": "berlin", "to_zone": "tokyo"}),
                ("what time is 15:00 in berlin in tokyo", {"when": "15:00", "from_zone": "berlin", "to_zone": "tokyo"}),
                ("what is 09:30 new york in kathmandu", {"when": "09:30", "from_zone": "new york", "to_zone": "kathmandu"}),
                ("what is 3pm berlin here", {"when": "3pm", "from_zone": "berlin", "to_zone": "here"}),
                ("convert 15:00 berlin to tokyo", {"when": "15:00", "from_zone": "berlin", "to_zone": "tokyo"}),
            ),
            answer_fn=_time_convert_answer,
        )
    )

    registry.register(
        Capability(
            id="shell.run",
            description=(
                "Run a free-form shell command on this computer when no typed tool can do the job. "
                "The exact command and folder are shown for your approval every time; it cannot be put in a plan, task or job."
            ),
            args={
                "command": ArgSpec("text", "the shell command to run, exactly as approved", required=True, max_length=4000),
                "cwd": ArgSpec("str", "folder to run it in", default="."),
                "timeout_s": ArgSpec("int", "seconds before the command is stopped", default=120, min_value=1, max_value=600),
            },
            risk=frozenset({"modify"}),
            permission="run a free-form shell command on this computer (exact approval every time)",
            idempotency="not safe to repeat",
            rollback="none; the exact command and folder are bound to the approval",
            preview_fn=_shell_preview,
            run_fn=_shell_run,
            verify_fn=_shell_verify,
            timeout_s=610.0,
            path_args=("cwd",),
            model_local_only=True,
            alone=True,
            always_approval=True,
            on_shelf=True,
        )
    )
    return registry
