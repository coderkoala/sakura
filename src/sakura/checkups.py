"""Read-only check-ups: this computer, what fills the disk, backups, projects and logs.

Every capability here only looks. None writes, deletes, starts or stops anything.
The computer check-up puts a verdict first, at most five findings, and a next step.
"""

import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import stat
import tarfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .plural import many
from .capabilities import (
    ArgSpec,
    Capability,
    CapabilityContext,
    CapabilityError,
    check_sensitive_path,
    is_sensitive_path,
    resolve_path,
)
from .proc import run_process
from .system import collect_status
from .verify import VerificationResult

MAX_FINDINGS = 5
DISK_WARN_PERCENT = 90
DISK_CRITICAL_PERCENT = 96
MEMORY_WARN_RATIO = 0.10
MEMORY_CRITICAL_RATIO = 0.05
TEMP_WARN_C = 85
TEMP_CRITICAL_C = 95
BACKUP_MAX_BYTES = 20 * 1024 * 1024
LOG_TAIL_BYTES = 256 * 1024
LOG_SAMPLE_LINES = 8
TROUBLE_RE = re.compile(
    r"\b(error|err|fail(?:ed|ure)?|fatal|panic|exception|traceback|critical|denied|refused|timeout|timed out)\b",
    re.IGNORECASE,
)
WARNING_RE = re.compile(r"\bwarn(?:ing)?\b", re.IGNORECASE)
SERVICE_UNIT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@:-]{0,127}")
TARGET_RE = re.compile(r"[A-Za-z0-9_~./ -][A-Za-z0-9_.@:/~ -]{0,255}")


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


def _read_text(path: Path, limit: int = 4096) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read(limit).strip()
    except OSError:
        return ""


def _read_temperature(path: Path) -> float | None:
    raw = _read_text(path)
    try:
        value = float(raw)
    except ValueError:
        return None
    value /= 1000.0  # both kinds of sensors give thousandths of a degree
    if not -50.0 <= value <= 200.0:
        return None
    return round(value, 1)


def _thermal_readings() -> list[dict[str, Any]]:
    readings: list[dict[str, Any]] = []
    thermal = Path("/sys/class/thermal")
    try:
        zones = sorted(thermal.glob("thermal_zone*"))
    except OSError:
        zones = []
    for zone in zones:
        value = _read_temperature(zone / "temp")
        if value is None:
            continue
        label = _read_text(zone / "type") or zone.name
        readings.append({"source": "thermal", "label": label, "temperature_c": value})
    hwmon = Path("/sys/class/hwmon")
    try:
        chips = sorted(hwmon.glob("hwmon*"))
    except OSError:
        chips = []
    for chip in chips:
        name = _read_text(chip / "name") or chip.name
        try:
            inputs = sorted(chip.glob("temp*_input"))
        except OSError:
            inputs = []
        for item in inputs:
            value = _read_temperature(item)
            if value is None:
                continue
            label_path = item.with_name(item.name.replace("_input", "_label"))
            label = _read_text(label_path) or name
            readings.append({"source": "hwmon", "label": label, "temperature_c": value})
    return readings


PROCESSOR = ("k10temp", "coretemp", "zenpower", "cpu_thermal", "x86_pkg_temp")


def processor_temperature(root: Path = Path("/sys/class")) -> float | None:
    """The warmest sensor of the processor now, or None where it has none that Linux knows."""
    found = [_read_temperature(item) for chip in root.glob("hwmon/hwmon*") if _read_text(chip / "name") in PROCESSOR for item in chip.glob("temp*_input")]
    found += [_read_temperature(zone / "temp") for zone in root.glob("thermal/thermal_zone*") if _read_text(zone / "type") in PROCESSOR]
    return max((each for each in found if each is not None), default=None)


def _temperature_readings(gpus: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    readings = _thermal_readings()
    for gpu in gpus or []:
        value = gpu.get("temperature_c")
        if isinstance(value, (int, float)) and -50 <= value <= 200:
            readings.append(
                {
                    "source": "gpu",
                    "label": gpu.get("name") or "GPU",
                    "temperature_c": round(float(value), 1),
                }
            )
    return readings


def by_kind(units: list[str]) -> list[str]:
    """x@1.service and x@2.service are one service that failed twice."""
    counted: dict[str, int] = {}
    for unit in units:
        name = re.sub(r"@.+(?=\.\w+$)", "@", unit)
        counted[name] = counted.get(name, 0) + 1
    return [name if count == 1 else f"{name} ({count} times since the last start)" for name, count in counted.items()]


def _failed_services(env: dict[str, str], cancel_token: Any = None) -> dict[str, Any]:
    if not shutil.which("systemctl", path=env.get("PATH")):
        return {"available": False, "reason": "systemctl is not installed", "units": []}
    argv = ["systemctl", "--failed", "--no-legend", "--plain", "--no-pager"]
    result = run_process(argv, timeout_s=3.0, env=env, cancel_token=cancel_token)
    if result.cancelled:
        raise CapabilityError("check-up cancelled")
    if result.error or result.timed_out or result.returncode != 0:
        detail = (result.error or ("timed out" if result.timed_out else result.stderr) or "systemctl failed").strip()
        return {"available": False, "reason": detail[:160], "units": []}
    units: list[str] = []
    for line in result.stdout.splitlines():
        parts = line.replace("●", " ").split()
        if not parts:
            continue
        unit = parts[0]
        if unit in ("0", "loaded") or "loaded" in unit:
            continue
        if SERVICE_UNIT_RE.fullmatch(unit) and unit not in units:
            units.append(unit)
        if len(units) >= 1000:
            break
    return {"available": True, "reason": "", "units": units}


def _recent_log_errors(env: dict[str, str], cancel_token: Any = None) -> dict[str, Any]:
    if not shutil.which("journalctl", path=env.get("PATH")):
        return {"available": False, "reason": "journalctl is not installed", "count": 0, "latest": ""}
    argv = ["journalctl", "--no-pager", "-p", "err", "--since", "24 hours ago", "-n", "50", "-o", "short-iso"]
    result = run_process(argv, timeout_s=3.0, env=env, cancel_token=cancel_token)
    if result.cancelled:
        raise CapabilityError("check-up cancelled")
    if result.error or result.timed_out or result.returncode != 0:
        detail = (result.error or ("timed out" if result.timed_out else result.stderr) or "journalctl failed").strip()
        return {"available": False, "reason": detail[:160], "count": 0, "latest": ""}
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip() and not line.strip().startswith("-- ")]
    return {
        "available": True,
        "reason": "",
        "count": len(lines),
        "latest": (lines[-1][:240] if lines else ""),
    }


def _disk_rows(status: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    filesystems = status.get("filesystems") or []
    if not filesystems and status.get("disk"):
        disk = status["disk"]
        filesystems = [
            {
                "mount": disk.get("mount", "/"),
                "total_bytes": disk.get("total_bytes", 0),
                "free_bytes": disk.get("free_bytes", 0),
            }
        ]
    for row in filesystems:
        total = int(row.get("total_bytes") or 0)
        if total <= 0:
            continue
        free = int(row.get("free_bytes") or 0)
        used = int(row.get("used_bytes", max(0, total - free)))
        rows.append(
            {
                "mount": str(row.get("mount") or "/"),
                "total_bytes": total,
                "free_bytes": free,
                "used_bytes": used,
                "used_percent": round(100 * used / total, 1),
            }
        )
    return rows


def _assess(
    status: dict[str, Any],
    temperature: list[dict[str, Any]],
    services: dict[str, Any],
    logs: dict[str, Any],
) -> dict[str, Any]:
    """Turn the measured facts into a verdict, at most five findings, and a next step."""
    checks: dict[str, Any] = {}
    findings: list[dict[str, str]] = []
    unavailable: list[str] = []

    disks = _disk_rows(status)
    checks["disk"] = {"filesystems": disks}
    full = [
        row
        for row in disks
        if row["used_percent"] >= DISK_WARN_PERCENT
    ]
    if full:
        worst = max(full, key=lambda row: (row["used_percent"], -row["free_bytes"]))
        severity = (
            "critical"
            if worst["used_percent"] >= DISK_CRITICAL_PERCENT
            or (worst["used_percent"] >= DISK_WARN_PERCENT and worst["free_bytes"] < 256 * 1024 * 1024)
            else "warning"
        )
        listed = ", ".join(
            f"{row['mount']} {row['used_percent']:g}% full ({_human_bytes(row['free_bytes'])} free)"
            for row in sorted(full, key=lambda row: row["used_percent"], reverse=True)[:3]
        )
        findings.append(
            {
                "check": "disk",
                "severity": severity,
                "summary": "Disk space is low: " + listed,
                "next": 'ask "what fills the disk"',
            }
        )
    if not disks:
        unavailable.append("disk")

    memory = status.get("memory") or {}
    total_mem = int(memory.get("total_bytes") or 0)
    available_mem = int(memory.get("available_bytes") or 0)
    if total_mem > 0:
        ratio = available_mem / total_mem
        checks["memory"] = {
            "total_bytes": total_mem,
            "available_bytes": available_mem,
            "available_percent": round(ratio * 100, 1),
        }
        if ratio < MEMORY_WARN_RATIO or available_mem < 512 * 1024 * 1024:
            severity = (
                "critical"
                if ratio < MEMORY_CRITICAL_RATIO or available_mem < 256 * 1024 * 1024
                else "warning"
            )
            findings.append(
                {
                    "check": "memory",
                    "severity": severity,
                    "summary": (
                        f"Memory is low: {_human_bytes(available_mem)} available of "
                        f"{_human_bytes(total_mem)} ({round(ratio * 100)}% free)"
                    ),
                    "next": 'ask "what programs are using the most memory"',
                }
            )
    else:
        unavailable.append("memory")

    if temperature:
        hottest = max(temperature, key=lambda item: item["temperature_c"])
        checks["temperature"] = {"readings": temperature[:12], "max_c": hottest["temperature_c"]}
        if hottest["temperature_c"] >= TEMP_WARN_C:
            severity = "critical" if hottest["temperature_c"] >= TEMP_CRITICAL_C else "warning"
            findings.append(
                {
                    "check": "temperature",
                    "severity": severity,
                    "summary": (
                        f"Temperature stays high: {hottest['temperature_c']:g}°C on {hottest['label']} "
                        f"(limit before warning: {TEMP_WARN_C}°C)"
                    ),
                    "next": "close heavy programs and check that fans are running",
                }
            )
    else:
        unavailable.append("temperature")

    checks["failed_services"] = {
        "available": bool(services.get("available")),
        "units": by_kind(list(services.get("units") or [])),
        **({"reason": services.get("reason")} if services.get("reason") else {}),
    }
    if services.get("available"):
        units = list(services.get("units") or [])
        if units:
            kinds = by_kind(units)
            shown = ", ".join(kinds[:5]) + (f" and {len(kinds) - 5} more" if len(kinds) > 5 else "")
            if all(re.match(r"(?:drkonqi|apport)-coredump", each) for each in kinds):
                shown += ". They only report crashes of other programs"
            findings.append(
                {
                    "check": "failed_services",
                    "severity": "warning",
                    "summary": f"{len(kinds)} failed service{'s' if len(kinds) != 1 else ''}: {shown}",
                    "next": f"look at its log with: ?log {units[0]}",
                }
            )
    else:
        unavailable.append("failed services")

    checks["log_errors"] = {
        "available": bool(logs.get("available")),
        "count": int(logs.get("count") or 0),
        "latest": str(logs.get("latest") or ""),
        **({"reason": logs.get("reason")} if logs.get("reason") else {}),
    }
    if logs.get("available"):
        count = int(logs.get("count") or 0)
        if count:
            latest = str(logs.get("latest") or "")
            suffix = f" (latest: {latest[:160]})" if latest else ""
            findings.append(
                {
                    "check": "log_errors",
                    "severity": "warning",
                    "summary": f"{count} log error{'s' if count != 1 else ''} in the last 24 hours{suffix}",
                    "next": "read the recent errors with: journalctl -p err --since '24 hours ago' --no-pager",
                }
            )
    else:
        unavailable.append("log errors")

    severity_order = {"critical": 0, "warning": 1}
    findings.sort(key=lambda item: severity_order.get(item["severity"], 2))
    findings = findings[:MAX_FINDINGS]
    if any(item["severity"] == "critical" for item in findings):
        verdict = "problem"
    elif findings:
        verdict = "attention"
    else:
        verdict = "ok"
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": verdict,
        "checks": checks,
        "findings": findings,
        "unavailable": unavailable,
        "next_step": (findings[0]["next"] if findings else "nothing needed now"),
    }


def _checkup_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read disk, memory, temperature, failed services and recent log errors; change nothing"}


def _used_so_far(proc: Path) -> dict[tuple[str, str], tuple[int, int]]:
    """Processor ticks and memory of every process, by its number and its name. Never its command line: that may hold a password."""
    out: dict[tuple[str, str], tuple[int, int]] = {}
    for folder in proc.glob("[0-9]*"):
        try:
            head, _, rest = (folder / "stat").read_text(encoding="utf-8", errors="replace").rpartition(")")
        except OSError:  # it has ended meanwhile
            continue
        fields = rest.split()
        out[folder.name, head.partition("(")[2]] = (int(fields[11]) + int(fields[12]), int(fields[21]) * os.sysconf("SC_PAGE_SIZE"))
    return out


def busiest(seconds: float = 1.0, proc: Path = Path("/proc")) -> list[dict[str, Any]]:
    """The five programs that work most now, with their memory. Processes of one name count together."""
    before, began = _used_so_far(proc), time.monotonic()
    time.sleep(seconds)
    after, passed = _used_so_far(proc), max(0.01, time.monotonic() - began)
    found: dict[str, list[float]] = {}
    for key, (ticks, memory) in after.items():
        row = found.setdefault(key[1], [0.0, 0])
        row[0] += max(0, ticks - before.get(key, (ticks, 0))[0]) / os.sysconf("SC_CLK_TCK") / passed
        row[1] += memory
    rows = [{"program": name, "cores": round(cores, 1), "memory": _human_bytes(int(memory))} for name, (cores, memory) in sorted(found.items(), key=lambda each: -each[1][0])]
    return [row for row in rows if row["cores"] >= 0.1][:5]


def _steady(first: list[dict[str, Any]], again: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The cooler of two looks for each sensor: a processor jumps to its limit for a moment, and that is how it is built."""
    later: dict[tuple[str, str], list[float]] = {}
    for each in again:
        later.setdefault((each["source"], each["label"]), []).append(each["temperature_c"])
    out = []
    for each in first:
        rest = later.get((each["source"], each["label"]))
        out.append({**each, "temperature_c": min(each["temperature_c"], rest.pop(0))} if rest else each)
    return out


def _checkup_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    status = collect_status(env=ctx.env, include_gpu=True)
    temperature = _temperature_readings(status.get("gpus") or [])
    busy = busiest()
    for _again in range(2):
        if max((each["temperature_c"] for each in temperature), default=0) < TEMP_WARN_C:
            break
        time.sleep(1.5)
        temperature = _steady(temperature, _temperature_readings(status.get("gpus") or []))
    services = _failed_services(ctx.env, ctx.cancel_token)
    logs = _recent_log_errors(ctx.env, ctx.cancel_token)
    result = _assess(status, temperature, services, logs)
    result["checks"]["busiest"] = {"programs": busy, "cores": os.cpu_count() or 1}
    return result


def _checkup_summary(output: dict[str, Any]) -> str:
    checks = output.get("checks") or {}
    parts: list[str] = []
    disks = (checks.get("disk") or {}).get("filesystems") or []
    root = next((row for row in disks if row.get("mount") == "/"), disks[0] if disks else None)
    if root:
        parts.append(
            f"disk {root['mount']} {root['used_percent']:g}% used ({_human_bytes(root['free_bytes'])} free)"
        )
    memory = checks.get("memory") or {}
    if memory:
        parts.append(
            f"memory {_human_bytes(memory['available_bytes'])} free of {_human_bytes(memory['total_bytes'])} "
            f"({memory['available_percent']:g}%)"
        )
    busy = (checks.get("busiest") or {}).get("programs") or []
    if busy:
        parts.append("busiest: " + ", ".join(f"{each['program']} ({each['cores']:g} of {checks['busiest']['cores']} cores, {each['memory']})" for each in busy[:3]))
    temp = checks.get("temperature") or {}
    if temp:
        readings = temp.get("readings") or []
        label = max(readings, key=lambda item: item["temperature_c"])["label"] if readings else "sensor"
        parts.append(f"temperature {temp['max_c']:g}°C ({label})")
    services = checks.get("failed_services") or {}
    if services.get("available"):
        units = services.get("units") or []
        parts.append("no failed services" if not units else f"{many(len(units), 'failed service')}")
    logs = checks.get("log_errors") or {}
    if logs.get("available"):
        count = int(logs.get("count") or 0)
        parts.append("no log errors in the last 24h" if not count else f"{many(count, 'log error')} in the last 24h")
    return "; ".join(parts) or "no facts could be read"


def _checkup_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    status = str(output.get("status") or "ok")
    findings = output.get("findings") or []
    if status == "problem":
        verdict = f"Verdict: needs help soon — {len(findings)} finding{'s' if len(findings) != 1 else ''}."
    elif status == "attention":
        verdict = f"Verdict: needs attention — {len(findings)} finding{'s' if len(findings) != 1 else ''}."
    else:
        verdict = "Verdict: all right."
    lines = [verdict]
    if findings:
        for item in findings[:MAX_FINDINGS]:
            lines.append(f"Finding: {item['summary']} (next: {item['next']})")
    else:
        lines.append(f"Finding: none — {_checkup_summary(output)}.")
    unavailable = output.get("unavailable") or []
    if unavailable:
        lines.append("Not checked: " + ", ".join(str(name) for name in unavailable) + ".")
    lines.append(f"Next step: {output.get('next_step') or 'nothing needed now'}.")
    return lines


def _checkup_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    status = output.get("status")
    findings = output.get("findings")
    if status not in ("ok", "attention", "problem"):
        return VerificationResult(False, "check-up verdict is missing or invalid")
    if not isinstance(findings, list) or len(findings) > MAX_FINDINGS:
        return VerificationResult(False, f"check-up must give at most {MAX_FINDINGS} findings")
    for item in findings:
        if not isinstance(item, dict) or not item.get("summary") or item.get("severity") not in ("warning", "critical"):
            return VerificationResult(False, "check-up finding record invalid")
    expected = (
        "problem"
        if any(item.get("severity") == "critical" for item in findings)
        else "attention" if findings else "ok"
    )
    if status != expected:
        return VerificationResult(False, f"verdict {status!r} does not match findings ({expected!r})")
    try:
        stamp = datetime.fromisoformat(str(output.get("timestamp")))
    except (TypeError, ValueError):
        return VerificationResult(False, "check-up timestamp invalid")
    if stamp.tzinfo is None or abs((datetime.now(timezone.utc) - stamp).total_seconds()) > 300:
        return VerificationResult(False, "check-up timestamp is stale")
    checks = output.get("checks")
    if not isinstance(checks, dict) or not isinstance(checks.get("disk"), dict) or not isinstance(checks.get("memory"), dict):
        return VerificationResult(False, "check-up checks are incomplete")
    return VerificationResult(True, f"check-up structure validated: verdict {status}, {many(len(findings), 'finding')}")


def system_checkup_capability() -> Capability:
    return Capability(
        id="system.checkup",
        description="Check this computer's disk, memory, temperature, failed services and recent log errors; verdict first.",
        args={},
        risk=frozenset({"read"}),
        permission="read-only local check-up (disk, memory, temperature, services, logs)",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_checkup_preview,
        run_fn=_checkup_run,
        verify_fn=_checkup_verify,
        timeout_s=15.0,
        on_shelf=True,
        examples=(
            ("is this computer all right", {}),
            ("is my computer all right", {}),
            ("is this computer ok", {}),
            ("is my computer ok", {}),
            ("is everything all right", {}),
            ("is everything okay", {}),
            ("is the computer healthy", {}),
            ("is my computer healthy", {}),
            ("check this computer", {}),
            ("check my computer", {}),
            ("check up on this computer", {}),
            ("run a checkup", {}),
            ("run a check up", {}),
            ("do a checkup", {}),
            ("how is this computer doing", {}),
            ("how is my computer", {}),
            ("any problems with this computer", {}),
            ("is anything wrong with this computer", {}),
        ),
        answer_fn=_checkup_answer,
    )


# ---------------------------------------------------------------------------
# what fills the disk


def _mount_for(path: Path) -> str:
    best = "/"
    best_len = 0
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) >= 2:
                    mount = parts[1].replace("\\040", " ")
                    if path == Path(mount) or str(path).startswith(mount.rstrip("/") + "/"):
                        if len(mount) > best_len:
                            best, best_len = mount, len(mount)
    except OSError:
        pass
    return best


def _space_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root = resolve_path(args["path"], ctx.cwd)
    check_sensitive_path(root)
    if not root.exists():
        raise CapabilityError(f"there is no {root}")
    started = time.monotonic()
    deadline = started + 4.0
    max_entries = 60000
    usage = os.statvfs(root if root.is_dir() else root.parent)
    total = usage.f_blocks * usage.f_frsize
    free = usage.f_bavail * usage.f_frsize
    used = max(0, (usage.f_blocks - usage.f_bfree) * usage.f_frsize)
    disk = {
        "mount": _mount_for(root),
        "total_bytes": total,
        "free_bytes": free,
        "used_bytes": used,
        "used_percent": round(100 * used / total, 1) if total else 0.0,
    }
    if not root.is_dir():
        size = root.stat().st_size
        return {
            "root": str(root),
            "kind": "file",
            "disk": disk,
            "total_bytes": size,
            "buckets": [{"name": root.name, "bytes": size}],
            "largest_files": [{"path": str(root), "bytes": size}],
            "truncated": False,
            "entries": 1,
            "seconds": round(time.monotonic() - started, 2),
        }
    buckets: dict[str, int] = {}
    largest: list[tuple[int, str]] = []
    entries = 0
    truncated = False
    skipped = 0
    stack = [root]
    while stack:
        if ctx.cancel_token is not None and ctx.cancel_token.is_cancelled():
            raise CapabilityError("disk check cancelled")
        if entries >= max_entries or time.monotonic() > deadline:
            truncated = True
            break
        current = stack.pop()
        try:
            children = list(os.scandir(current))
        except OSError:
            skipped += 1
            continue
        for entry in children:
            entries += 1
            if entries >= max_entries or time.monotonic() > deadline:
                truncated = True
                break
            path = Path(entry.path)
            try:
                if entry.is_symlink() or is_sensitive_path(path):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    try:
                        relative_dir = path.relative_to(root)
                    except ValueError:
                        continue
                    if root == Path("/") and len(relative_dir.parts) == 1 and path.name in {"proc", "sys", "dev", "run"}:
                        continue
                    stack.append(path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                relative = path.relative_to(root)
                size = entry.stat(follow_symlinks=False).st_size
            except (OSError, ValueError):
                skipped += 1
                continue
            bucket = relative.parts[0] if len(relative.parts) > 1 else "(files here)"
            buckets[bucket] = buckets.get(bucket, 0) + size
            largest.append((size, str(path)))
            if len(largest) > 200:
                largest = sorted(largest, key=lambda item: item[0], reverse=True)[:10]
        if truncated:
            break
    largest = sorted(largest, key=lambda item: (-item[0], item[1]))[:5]
    ordered = sorted(buckets.items(), key=lambda item: (-item[1], item[0]))[:8]
    return {
        "root": str(root),
        "kind": "directory",
        "disk": disk,
        "total_bytes": sum(buckets.values()),
        "buckets": [{"name": name, "bytes": size} for name, size in ordered],
        "largest_files": [{"path": path, "bytes": size} for size, path in largest],
        "truncated": truncated,
        "entries": entries,
        "skipped": skipped,
        "seconds": round(time.monotonic() - started, 2),
    }


def _space_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    root = resolve_path(args["path"], ctx.cwd)
    return {"mutates": False, "root": str(root), "effect": f"measure directory sizes under {root}; change nothing"}


def _space_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    disk = output.get("disk") or {}
    lines = [
        f"Disk {disk.get('mount', '/')} is {disk.get('used_percent', 0):g}% full "
        f"({_human_bytes(disk.get('free_bytes'))} free of {_human_bytes(disk.get('total_bytes'))})."
    ]
    if output.get("kind") == "file":
        lines.append(f"{output['root']} is {_human_bytes(output.get('total_bytes'))}.")
        lines.append("Nothing was changed.")
        return lines
    buckets = output.get("buckets") or []
    if buckets:
        shown = ", ".join(f"{item['name']} {_human_bytes(item['bytes'])}" for item in buckets)
        lines.append(f"Largest in {output['root']}: {shown}.")
    else:
        lines.append(f"No readable files were found under {output['root']}.")
    files = output.get("largest_files") or []
    if files:
        lines.append("Largest files: " + "; ".join(f"{item['path']} ({_human_bytes(item['bytes'])})" for item in files[:5]) + ".")
    if output.get("truncated"):
        lines.append(f"Scan stopped at {output.get('entries')} entries/time limit; sizes may be incomplete.")
    lines.append("Nothing was changed.")
    return lines


def _space_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    root = Path(str(output.get("root") or ""))
    if not root.exists() or is_sensitive_path(root):
        return VerificationResult(False, f"disk check root is missing or sensitive: {root}")
    buckets = output.get("buckets")
    files = output.get("largest_files")
    if not isinstance(buckets, list) or not isinstance(files, list):
        return VerificationResult(False, "disk check output structure invalid")
    for item in buckets:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(item.get("bytes"), int) or item["bytes"] < 0:
            return VerificationResult(False, "invalid disk bucket")
        if "/" in item["name"] or "\\" in item["name"]:
            return VerificationResult(False, "disk bucket leaks a path")
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("bytes"), int):
            return VerificationResult(False, "invalid large file record")
        path = Path(item["path"])
        if is_sensitive_path(path) or not path.is_file():
            return VerificationResult(False, f"large file is missing or sensitive: {path}")
    disk = output.get("disk") or {}
    if not 0 <= float(disk.get("used_percent", -1)) <= 100:
        return VerificationResult(False, "disk usage percentage invalid")
    return VerificationResult(True, f"disk sizes verified for {root} ({len(buckets)} buckets)")


def disk_space_capability() -> Capability:
    return Capability(
        id="disk.space",
        description="Show what fills a disk or folder: largest directories and files, read-only.",
        args={
            "path": ArgSpec("str", "directory or file to measure (default: home)", default="~"),
        },
        risk=frozenset({"read"}),
        permission="read-only file sizes under the requested folder",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_space_preview,
        run_fn=_space_run,
        verify_fn=_space_verify,
        timeout_s=15.0,
        on_shelf=True,
        examples=(
            ("what fills the disk", {}),
            ("what is filling the disk", {}),
            ("what is taking up disk space", {}),
            ("what is using all the disk space", {}),
            ("what takes up the most space", {}),
            ("what is using the most space", {}),
            ("what is using disk space", {}),
            ("show the largest folders", {}),
            ("largest folders", {}),
            ("what fills my disk", {}),
            ("what fills my home folder", {}),
        ),
        answer_fn=_space_answer,
    )


# ---------------------------------------------------------------------------
# is the last backup readable?


def _backup_like(name: str) -> bool:
    lower = name.casefold()
    if lower.startswith(".") or is_sensitive_path(Path(name)):
        return False
    if "backup" in lower or lower.endswith(".bak"):
        return True
    if lower.startswith(("sakura-", "sakura_", "export-")) and lower.endswith(
        (".json", ".zip", ".tar", ".tar.gz", ".tgz", ".gz", ".db", ".sqlite", ".sqlite3")
    ):
        return True
    return False


def _backup_candidates(roots: list[Path]) -> list[Path]:
    found: dict[str, Path] = {}
    for root in roots:
        if root.is_file() and not is_sensitive_path(root):
            found[str(root.resolve(strict=False))] = root
            continue
        if not root.is_dir() or is_sensitive_path(root):
            continue
        depth_limit = 1 if root == Path.home() else 3
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            current, depth = stack.pop()
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for entry in entries:
                path = Path(entry.path)
                try:
                    if entry.is_symlink() or is_sensitive_path(path):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < depth_limit and not entry.name.startswith("."):
                            stack.append((path, depth + 1))
                        continue
                    if entry.is_file(follow_symlinks=False) and _backup_like(entry.name):
                        found[str(path.resolve(strict=False))] = path
                except OSError:
                    continue
    return sorted(found.values(), key=lambda path: (path.stat().st_mtime_ns if path.exists() else 0), reverse=True)


def _check_json_backup(raw: bytes) -> tuple[bool, str, dict[str, Any]]:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return False, f"not valid JSON: {exc}", {}
    details: dict[str, Any] = {"format": "json"}
    if isinstance(payload, dict):
        if isinstance(payload.get("memories"), list):
            details["memories"] = len(payload["memories"])
        if isinstance(payload.get("conversations"), list):
            details["conversations"] = len(payload["conversations"])
        integrity = payload.get("integrity")
        if isinstance(integrity, dict):
            algorithm = integrity.get("algorithm")
            digest = str(integrity.get("digest") or "").lower()
            details["checksum"] = algorithm
            if algorithm != "sha256" or not re.fullmatch(r"[0-9a-f]{64}", digest):
                details["checksum_status"] = "bad"
                return False, "integrity record is invalid", details
            body = {key: value for key, value in payload.items() if key != "integrity"}
            canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            actual = hashlib.sha256(canonical).hexdigest()
            if not hmac.compare_digest(actual, digest):
                details["checksum_status"] = "bad"
                return False, "SHA-256 checksum mismatch (file was modified or corrupt)", details
            details["checksum_status"] = "ok"
        else:
            details["checksum_status"] = "none"
    return True, "", details


def _inspect_backup(path: Path) -> dict[str, Any]:
    check_sensitive_path(path)
    if not path.exists():
        raise CapabilityError(f"backup path does not exist: {path}")
    if not path.is_file():
        raise CapabilityError(f"backup path is not a file: {path}")
    info = path.stat()
    result: dict[str, Any] = {
        "checked": True,
        "path": str(path),
        "size_bytes": info.st_size,
        "modified_at": datetime.fromtimestamp(info.st_mtime, timezone.utc).astimezone().isoformat(timespec="seconds"),
        "owner_only": stat.S_IMODE(info.st_mode) & 0o077 == 0,
        "readable": False,
        "format": "unknown",
        "checks": [],
        "reason": "",
    }
    if info.st_size > BACKUP_MAX_BYTES:
        result["reason"] = f"file is larger than {_human_bytes(BACKUP_MAX_BYTES)} (too large to verify safely)"
        return result
    name = path.name.casefold()
    try:
        if name.endswith(".age"):
            result.update(
                format="age",
                readable=True,
                reason="",
                checks=["encrypted age file is present (Sakura does not decrypt it)"],
            )
            return result
        if name.endswith(".json"):
            raw = path.read_bytes()
            ok, reason, details = _check_json_backup(raw)
            result.update(details)
            result["format"] = "json"
            if not ok:
                result["reason"] = reason
                return result
            result["checks"].append("JSON valid")
            if details.get("checksum_status") == "ok":
                result["checks"].append("SHA-256 integrity matches")
            elif details.get("checksum_status") == "none":
                result["checks"].append("no integrity checksum in file")
            if "memories" in details or "conversations" in details:
                result["checks"].append(
                    f"{details.get('memories', 0)} memories and {details.get('conversations', 0)} conversations"
                )
            result["readable"] = True
            return result
        if name.endswith(".zip"):
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                bad = archive.testzip()
                if bad is not None:
                    result.update(format="zip", reason=f"corrupt entry: {bad}")
                    return result
                result.update(format="zip", entries=len(names))
                result["checks"].append(f"ZIP archive opens ({len(names)} entries, CRC OK)")
                result["readable"] = True
                return result
        if name.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")):
            with tarfile.open(path, "r:*") as archive:
                members = []
                for member in archive:
                    members.append(member)
                    if len(members) >= 10000:
                        break
                total_read = 0
                for member in members[:20]:
                    if member.isfile():
                        stream = archive.extractfile(member)
                        if stream is not None:
                            while total_read < 1024 * 1024:
                                chunk = stream.read(65536)
                                if not chunk:
                                    break
                                total_read += len(chunk)
            result.update(format="tar", entries=len(members))
            result["checks"].append(f"TAR archive reads ({len(members)} entries)")
            result["readable"] = True
            return result
        if name.endswith((".sqlite", ".sqlite3", ".db")):
            uri = f"file:{path}?mode=ro"
            conn = sqlite3.connect(uri, uri=True)
            try:
                row = conn.execute("PRAGMA quick_check").fetchone()
            finally:
                conn.close()
            if not row or str(row[0]).lower() != "ok":
                result.update(format="sqlite", reason=f"SQLite quick_check: {row[0] if row else 'no result'}")
                return result
            result.update(format="sqlite", checks=["SQLite opens read-only; quick_check OK"], readable=True)
            return result
        if name.endswith(".gz"):
            import gzip

            with gzip.open(path, "rb") as handle:
                handle.read(65536)
            result.update(format="gzip", checks=["gzip opens and decompresses"], readable=True)
            return result
        with path.open("rb") as handle:
            handle.read(1)
        result.update(format="file", checks=["file opens for reading"], readable=True)
        return result
    except (OSError, zipfile.BadZipFile, tarfile.TarError, sqlite3.DatabaseError, RuntimeError, EOFError) as exc:
        result["reason"] = f"{type(exc).__name__}: {exc}"[:240]
        result["checks"].append("read failed")
        return result


def _backup_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    raw = (args.get("path") or "").strip()
    searched: list[str] = []
    if raw:
        target = resolve_path(raw, ctx.cwd)
        check_sensitive_path(target)
        if not target.exists():
            raise CapabilityError(f"there is no {target}")
        if target.is_dir():
            searched = [str(target)]
            candidates = _backup_candidates([target])
        else:
            candidates = [target]
            searched = [str(target.parent)]
    else:
        home = Path(ctx.env.get("HOME") or "~").expanduser()
        roots = [
            home,
            home / "backups",
            home / "Backups",
            home / ".local" / "share" / "sakura" / "backups",
            home / ".local" / "share" / "sakura",
        ]
        searched = [str(root) for root in roots if root.exists()]
        candidates = _backup_candidates(roots)
    if not candidates:
        return {"checked": False, "found": False, "path": None, "searched": searched, "readable": False}
    chosen = candidates[0]
    inspected = _inspect_backup(chosen)
    inspected["found"] = True
    inspected["searched"] = searched
    return inspected


def _backup_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "find the newest backup and open it read-only to check that it can be read"}


def _backup_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    if not output.get("found"):
        searched = ", ".join(output.get("searched") or []) or "the home folder"
        return [
            "Backup check: no backup found.",
            f"Looked in: {searched}.",
            "Next step: make one with: sakura data export --out ~/sakura-backup.json",
        ]
    path = output.get("path")
    size = _human_bytes(output.get("size_bytes"))
    when = output.get("modified_at") or "-"
    if output.get("readable"):
        lines = [f"Backup check: READABLE — {path} ({size}, modified {when})."]
        if output.get("checks"):
            lines.append("Checks: " + "; ".join(output["checks"]) + ".")
        if output.get("owner_only") is False:
            lines.append("Warning: this file is readable by other users; run chmod 600 on it.")
        if str(path).endswith(".json"):
            lines.append(f"Next step: preview a restore with: sakura data restore {path}   (changes nothing)")
        else:
            lines.append("Nothing was changed.")
        return lines
    lines = [f"Backup check: NOT READABLE — {path} ({size}, modified {when})."]
    if output.get("reason"):
        lines.append(f"Reason: {output['reason']}.")
    lines.append("Next step: make a fresh backup with: sakura data export --out ~/sakura-backup.json")
    return lines


def _backup_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    if not output.get("checked"):
        searched = output.get("searched")
        if not isinstance(searched, list):
            return VerificationResult(False, "backup search record invalid")
        return VerificationResult(True, "no backup was found to verify")
    path = Path(str(output.get("path") or ""))
    if is_sensitive_path(path) or not path.is_file():
        return VerificationResult(False, f"backup file missing or sensitive: {path}")
    if path.stat().st_size != output.get("size_bytes"):
        return VerificationResult(False, "backup changed during check")
    fresh = _inspect_backup(path)
    if bool(fresh.get("readable")) != bool(output.get("readable")):
        return VerificationResult(False, "backup readability changed during check")
    return VerificationResult(True, f"backup readability checked for {path}")


def backup_check_capability() -> Capability:
    return Capability(
        id="backup.check",
        description="Find the last backup and check read-only whether it can be opened (JSON checksum, zip, tar, sqlite).",
        args={"path": ArgSpec("str", "backup file or folder to search (default: home and usual backup folders)")},
        risk=frozenset({"read"}),
        permission="open the newest backup read-only and verify it can be read",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_backup_preview,
        run_fn=_backup_run,
        verify_fn=_backup_verify,
        timeout_s=20.0,
        on_shelf=True,
        examples=(
            ("can my last backup be read", {}),
            ("can the last backup be read", {}),
            ("is my last backup readable", {}),
            ("is the last backup readable", {}),
            ("is my backup readable", {}),
            ("is the backup readable", {}),
            ("check my last backup", {}),
            ("check the last backup", {}),
            ("check my backup", {}),
            ("verify my last backup", {}),
            ("verify the backup", {}),
            ("test the last backup", {}),
            ("was my last backup good", {}),
            ("is my backup good", {}),
        ),
        answer_fn=_backup_answer,
    )


# ---------------------------------------------------------------------------
# what is going on in this project


def _git(root: Path, env: dict[str, str], cancel_token: Any, *args: str, timeout_s: float = 5.0, most: int = 65536) -> tuple[int | None, str, str]:
    result = run_process(["git", "-C", str(root), *args], timeout_s=timeout_s, env=env, cancel_token=cancel_token, max_output_chars=most)
    if result.cancelled:
        raise CapabilityError("project check cancelled")
    return result.returncode, result.stdout, result.stderr or (result.error or "")


def _recent_files(root: Path, limit: int = 6) -> list[str]:
    cutoff = time.time() - 7 * 24 * 3600
    rows: list[tuple[float, str]] = []
    stack = [root]
    seen = 0
    while stack and seen < 3000:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if seen >= 3000:
                break
            path = Path(entry.path)
            if entry.is_symlink() or is_sensitive_path(path):
                continue
            if entry.name in {".git", "node_modules", "__pycache__", "venv", ".venv", "dist", "build"}:
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.startswith("."):
                        continue
                    stack.append(path)
                elif entry.is_file(follow_symlinks=False):
                    info = entry.stat(follow_symlinks=False)
                    if info.st_mtime >= cutoff:
                        rows.append((info.st_mtime, str(path.relative_to(root))))
            except OSError:
                continue
    rows.sort(reverse=True)
    return [name for _, name in rows[:limit]]


def _project_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root = resolve_path(args["path"], ctx.cwd)
    check_sensitive_path(root)
    if not root.is_dir():
        raise CapabilityError(f"project path is not a directory: {root}")
    is_git = False
    branch = ""
    upstream = ""
    ahead = behind = 0
    entries: list[dict[str, str]] = []
    commits: list[dict[str, str]] = []
    if shutil.which("git", path=ctx.env.get("PATH")):
        code, out, _ = _git(root, ctx.env, ctx.cancel_token, "rev-parse", "--show-toplevel")
        if code == 0 and out.strip():
            is_git = True
            repo = Path(out.strip().splitlines()[0])
            code, out, _ = _git(repo, ctx.env, ctx.cancel_token, "status", "--porcelain=v1", "--branch")
            lines = out.splitlines()
            if lines and lines[0].startswith("## "):
                header = lines[0][3:]
                match = re.match(r"([^.\s]+)(?:\.\.\.(\S+))?(?: \[(.+)\])?", header)
                if match:
                    branch = match.group(1) or ""
                    upstream = match.group(2) or ""
                    extra = match.group(3) or ""
                    for label, target in (("ahead", "ahead"), ("behind", "behind")):
                        found = re.search(rf"{label} (\d+)", extra)
                        if found:
                            if target == "ahead":
                                ahead = int(found.group(1))
                            else:
                                behind = int(found.group(1))
                lines = lines[1:]
            for line in lines[:100]:
                if len(line) < 3:
                    continue
                status_code, name = line[:2], line[3:]
                if is_sensitive_path(repo / name):
                    name = "(private path)"
                entries.append({"status": status_code, "path": name})
            code, out, _ = _git(repo, ctx.env, ctx.cancel_token, "log", "-6", "--date=short", "--pretty=format:%h%x09%ad%x09%s")
            if code == 0:
                for line in out.splitlines():
                    parts = line.split("\t", 2)
                    if len(parts) == 3:
                        commits.append({"id": parts[0], "date": parts[1], "subject": parts[2]})
    top: list[str] = []
    try:
        for entry in sorted(os.scandir(root), key=lambda item: item.name):
            if entry.name.startswith(".") or is_sensitive_path(Path(entry.path)):
                continue
            top.append(entry.name + ("/" if entry.is_dir(follow_symlinks=False) else ""))
            if len(top) >= 12:
                break
    except OSError:
        pass
    return {
        "path": str(root),
        "git": is_git,
        "branch": branch,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "changes": entries,
        "commits": commits,
        "top": top,
        "recent_files": _recent_files(root),
    }


def _project_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    root = resolve_path(args["path"], ctx.cwd)
    return {"mutates": False, "root": str(root), "effect": "read git status/log and recent file names; change nothing"}


def _project_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    path = output["path"]
    if output.get("git"):
        branch = output.get("branch") or "(detached)"
        extra = ""
        if output.get("upstream"):
            extra = f", upstream {output['upstream']}"
            if output.get("ahead") or output.get("behind"):
                extra += f" ({output.get('ahead', 0)} ahead, {output.get('behind', 0)} behind)"
        lines = [f"Project: {path} — git branch {branch}{extra}."]
        commits = output.get("commits") or []
        if commits:
            latest = commits[0]
            lines.append(f"Latest commit: {latest['id']} {latest['date']} {latest['subject']}.")
            if len(commits) > 1:
                lines.append("Earlier: " + "; ".join(f"{each['id']} {each['subject'][:70]}" for each in commits[1:4]) + ".")
        else:
            lines.append("No commits yet.")
        changes = output.get("changes") or []
        if changes:
            shown = ", ".join(f"{item['status'].strip() or '?'} {item['path']}" for item in changes[:8])
            more = f" and {len(changes) - 8} more" if len(changes) > 8 else ""
            lines.append(f"Uncommitted changes: {len(changes)} ({shown}{more}).")
            lines.append("Next step: review these changes, then commit or stash them when you are ready.")
        else:
            lines.append("Working tree is clean.")
            lines.append("Next step: nothing uncommitted; ask about the latest commit or what to work on next.")
        return lines
    lines = [f"Project: {path} (not a git repository)."]
    top = output.get("top") or []
    if top:
        lines.append("Top level: " + ", ".join(top) + ".")
    recent = output.get("recent_files") or []
    if recent:
        lines.append("Changed in the last 7 days: " + ", ".join(recent) + ".")
    lines.append("Next step: initialize git with `git init` if you want change history, or ask about one of these files.")
    return lines


def _project_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    root = Path(str(output.get("path") or ""))
    if not root.is_dir() or is_sensitive_path(root):
        return VerificationResult(False, f"project path missing or sensitive: {root}")
    if output.get("git"):
        code, out, _ = _git(root, ctx.env, ctx.cancel_token, "rev-parse", "--show-toplevel")
        if code != 0 or not out.strip():
            return VerificationResult(False, "folder is no longer a git repository")
    if not isinstance(output.get("changes"), list) or not isinstance(output.get("commits"), list):
        return VerificationResult(False, "project overview structure invalid")
    return VerificationResult(True, f"project overview verified for {root}")


def project_overview_capability() -> Capability:
    return Capability(
        id="project.overview",
        description="Summarize what is going on in a project folder: git branch, latest commits, uncommitted changes, recent files.",
        args={"path": ArgSpec("str", "project folder (default: current folder)", default=".")},
        risk=frozenset({"read"}),
        permission="read project folder listing and git status/log",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_project_preview,
        run_fn=_project_run,
        verify_fn=_project_verify,
        timeout_s=15.0,
        on_shelf=True,
        examples=(
            ("what is going on in this project", {}),
            ("what is happening in this project", {}),
            ("what is the state of this project", {}),
            ("what is going on in the project", {}),
            ("what is going on here", {}),
            ("what is the status here", {}),
            ("overview of this project", {}),
            ("summarize this project", {}),
            ("what changed in this project", {}),
        ),
        answer_fn=_project_answer,
    )


# ---------------------------------------------------------------------------
# what an app's log says


def _unit_exists(unit: str, env: dict[str, str], cancel_token: Any) -> bool:
    if not SERVICE_UNIT_RE.fullmatch(unit):
        return False
    result = run_process(
        ["systemctl", "show", "-p", "LoadState", "--value", unit],
        timeout_s=2.0,
        env=env,
        cancel_token=cancel_token,
    )
    if result.cancelled:
        raise CapabilityError("log check cancelled")
    if result.error or result.timed_out or result.returncode != 0:
        return False
    state = result.stdout.strip().splitlines()
    return bool(state and state[0] not in ("", "not-found"))


def _read_journal(unit: str, env: dict[str, str], cancel_token: Any) -> dict[str, Any]:
    result = run_process(
        ["journalctl", "-u", unit, "--no-pager", "-n", "200", "-o", "short-iso"],
        timeout_s=4.0,
        env=env,
        cancel_token=cancel_token,
    )
    if result.cancelled:
        raise CapabilityError("log check cancelled")
    if result.error or result.timed_out or result.returncode != 0:
        detail = result.error or ("timed out" if result.timed_out else result.stderr)
        raise CapabilityError(f"could not read journal for {unit}: {detail.strip()[:200]}")
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip() and not line.strip().startswith("-- ")]
    return {"lines": lines, "unit": unit, "truncated": len(lines) >= 200}


def _troubles(lines: list[str]) -> dict[str, Any]:
    """The errors and warnings of a log, the same one only once, and what stood around them: the cause is often the line before the first."""
    samples: list[dict[str, Any]] = []
    errors = warnings = first = last = 0
    alike: dict[str, dict[str, Any]] = {}
    for number, line in enumerate(map(str.strip, lines), 1):
        if TROUBLE_RE.search(line):
            errors, severity = errors + 1, "error"
            first, last = first or number, number
        elif WARNING_RE.search(line):
            warnings, severity = warnings + 1, "warning"
        else:
            continue
        shape = re.sub(r"\d+", "0", line)[:240]
        if shape in alike:
            alike[shape].update(times=alike[shape].get("times", 1) + 1, last_line=number, last_text=line[:60])
        elif len(samples) < LOG_SAMPLE_LINES:
            alike[shape] = {"line": number, "severity": severity, "text": line[:240]}
            samples.append(alike[shape])
    around = {"before_first_error": [line.strip()[:240] for line in lines[max(0, first - 4) : first - 1]], "after_last_error": [line.strip()[:240] for line in lines[last : last + 2]]} if first else {}
    return {"errors": errors, "warnings": warnings, "samples": samples, **around}


def _log_file_result(path: Path) -> dict[str, Any]:
    check_sensitive_path(path)
    try:
        info = path.stat()
    except OSError as exc:
        raise CapabilityError(f"could not read log file {path}: {exc}") from exc
    start = max(0, info.st_size - LOG_TAIL_BYTES)
    try:
        with path.open("rb") as handle:
            handle.seek(start)
            raw = handle.read(LOG_TAIL_BYTES)
    except OSError as exc:
        raise CapabilityError(f"could not read log file {path}: {exc}") from exc
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if start > 0 and lines:
        lines = lines[1:]
    return {
        "kind": "file",
        "source": str(path),
        "path": str(path),
        "lines_checked": len(lines),
        "truncated": start > 0,
        "size_bytes": info.st_size,
        **_troubles(lines),
        "modified_at": datetime.fromtimestamp(info.st_mtime, timezone.utc).astimezone().isoformat(timespec="seconds"),
    }


def _log_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    raw = args["target"].strip()
    if not raw or "\x00" in raw or raw.startswith("-"):
        raise CapabilityError("log target must not start with '-' or be empty")
    expanded = Path(raw).expanduser()
    path_candidate = expanded if expanded.is_absolute() else Path(ctx.cwd) / expanded
    try:
        path = path_candidate.resolve(strict=False)
    except OSError:
        path = path_candidate
    if path.is_dir():
        candidates = sorted(
            (
                item
                for item in path.iterdir()
                if item.is_file() and not item.is_symlink() and not is_sensitive_path(item)
                and (".log" in item.name.casefold() or item.suffix == "")
            ),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        if not candidates:
            raise CapabilityError(f"no log files found in {path}")
        return _log_file_result(candidates[0])
    if path.is_file():
        return _log_file_result(path)
    if "/" not in raw and raw.endswith(".log"):
        raise CapabilityError(f"log file not found: {path}")
    if "/" in raw or raw.startswith("~"):
        raise CapabilityError(f"log file not found: {path}")
    if not shutil.which("journalctl", path=ctx.env.get("PATH")):
        raise CapabilityError(f"no log file {raw} here, and journalctl is not installed")
    units = [raw] if "." in raw else [raw, raw + ".service"]
    systemctl = shutil.which("systemctl", path=ctx.env.get("PATH"))
    unit = None
    if systemctl:
        for candidate in units:
            if _unit_exists(candidate, ctx.env, ctx.cancel_token):
                unit = candidate
                break
    if unit is None:
        raise CapabilityError(f"no log file or systemd service named {raw!r} was found")
    journal = _read_journal(unit, ctx.env, ctx.cancel_token)
    lines = journal["lines"]
    return {
        "kind": "journal",
        "source": f"systemd unit {unit}",
        "path": None,
        "unit": unit,
        "lines_checked": len(lines),
        "truncated": journal["truncated"],
        **_troubles(lines),
    }


def _log_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    target = args["target"].strip()
    return {"mutates": False, "target": target, "effect": "read the tail of a log file or systemd journal; change nothing"}


def _log_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    errors = int(output.get("errors") or 0)
    warnings = int(output.get("warnings") or 0)
    checked = int(output.get("lines_checked") or 0)
    where = "the last 256 KiB" if output.get("truncated") else "the whole file"
    scope = where if output.get("kind") == "file" else "the last 200 lines"
    if not errors and not warnings:
        lines = [f"Log {output['source']}: no errors or warnings in {scope} ({checked} lines checked)."]
        lines.append("Nothing was changed.")
        return lines
    noun = "error" if errors == 1 else "errors"
    warning_noun = "warning" if warnings == 1 else "warnings"
    lines = [f"Log {output['source']}: {errors} {noun}, {warnings} {warning_noun} in {scope} ({checked} lines checked)."]
    for item in output.get("samples") or []:
        again = f" ({item['times']} times, the last in line {item['last_line']})" if item.get("times") else ""
        lines.append(f"  {item['severity']} line {item['line']}: {item['text']}{again}")
    if hidden := errors + warnings - sum(item.get("times", 1) for item in output.get("samples") or []):
        lines.append(f"  ... and {hidden} more.")
    if output.get("before_first_error"):
        lines += ["Before the first error:", *(f"  {each}" for each in output["before_first_error"])]
    lines.append("Nothing was changed.")
    return lines


def _log_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    if output.get("kind") not in ("file", "journal"):
        return VerificationResult(False, "log result kind invalid")
    if not isinstance(output.get("errors"), int) or not isinstance(output.get("warnings"), int):
        return VerificationResult(False, "log counts missing")
    samples = output.get("samples")
    if not isinstance(samples, list) or len(samples) > output["errors"] + output["warnings"]:
        return VerificationResult(False, "log samples invalid")
    if output.get("kind") == "file":
        path = Path(str(output.get("path") or ""))
        if is_sensitive_path(path) or not path.is_file():
            return VerificationResult(False, f"log file missing or sensitive: {path}")
        fresh = _log_file_result(path)
        if fresh["errors"] != output["errors"] or fresh["warnings"] != output["warnings"]:
            return VerificationResult(False, "log counts changed during check")
    return VerificationResult(True, f"log analysis verified for {output.get('source')}")


def log_check_capability() -> Capability:
    return Capability(
        id="log.check",
        description="Say what an app's log says: summarize errors and warnings from a log file or systemd unit.",
        args={
            "target": ArgSpec(
                "str",
                "log file path or systemd unit/app name",
                required=True,
                pattern=TARGET_RE.pattern,
                max_length=256,
            )
        },
        risk=frozenset({"read"}),
        permission="read the tail of one log file or systemd journal read-only",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_log_preview,
        run_fn=_log_run,
        verify_fn=_log_verify,
        timeout_s=15.0,
        on_shelf=True,
        examples=(
            ("what does the app log say", {"target": "app"}),
            ("what does nginx log say", {"target": "nginx"}),
            ("what does the nginx log say", {"target": "nginx"}),
            ("what is in the nginx log", {"target": "nginx"}),
            ("what does the ssh log say", {"target": "ssh"}),
            ("what does the sshd log say", {"target": "sshd"}),
            ("what does the backup log say", {"target": "backup"}),
            ("read the app log", {"target": "app"}),
            ("show errors in the nginx log", {"target": "nginx"}),
            ("any errors in the nginx log", {"target": "nginx"}),
            ("check the app log", {"target": "app"}),
            ("check the nginx log", {"target": "nginx"}),
        ),
        answer_fn=_log_answer,
    )


def checkup_capabilities() -> list[Capability]:
    return [
        system_checkup_capability(),
        disk_space_capability(),
        backup_check_capability(),
        project_overview_capability(),
        log_check_capability(),
    ]
