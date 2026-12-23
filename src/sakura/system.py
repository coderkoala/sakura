"""Read-only host facts (no network, no privilege)."""

import os
import platform
import socket
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any
from zoneinfo import available_timezones

from .proc import run_process


@lru_cache(maxsize=1)
def timezone_names() -> frozenset[str]:
    return frozenset(available_timezones())


def local_timezone_name() -> str:
    """This computer's time zone, as Area/City when that can be told, else its abbreviation."""
    name = os.environ.get("TZ", "").lstrip(":")
    if not name:
        try:
            name = os.readlink("/etc/localtime").partition("/zoneinfo/")[2]
        except OSError:
            name = _read_text("/etc/timezone").strip()
    if name in timezone_names():
        return name
    return datetime.now().astimezone().tzname() or "UTC"


def utc_offset(when: datetime) -> str:
    text = when.strftime("%z")
    return f"{text[:3]}:{text[3:5]}"


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _meminfo() -> dict[str, int]:
    values: dict[str, int] = {}
    for line in _read_text("/proc/meminfo").splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.strip().split()
        if parts and parts[0].isdigit():
            values[key] = int(parts[0])  # kB in /proc/meminfo
    total_kb = values.get("MemTotal", 0)
    available_kb = values.get("MemAvailable", values.get("MemFree", 0))
    swap_total_kb = values.get("SwapTotal", 0)
    swap_free_kb = values.get("SwapFree", 0)
    return {
        "total_bytes": total_kb * 1024,
        "available_bytes": available_kb * 1024,
        "swap_total_bytes": swap_total_kb * 1024,
        "swap_free_bytes": swap_free_kb * 1024,
    }


def _gpu_status(env: dict[str, str]) -> list[dict[str, Any]]:
    argv = [
        "nvidia-smi",
        "--query-gpu=name,memory.total,memory.used,memory.free,power.limit,power.max_limit,power.default_limit,driver_version,temperature.gpu,temperature.gpu.tlimit",
        "--format=csv,noheader,nounits",
    ]
    result = run_process(argv, timeout_s=2.0, env=env)
    if result.returncode != 0 or result.error:
        return []
    gpus: list[dict[str, Any]] = []
    for line in result.stdout.splitlines():
        fields = [part.strip() for part in line.split(",")]
        if len(fields) < 10:
            continue
        gpus.append(
            {
                "name": fields[0],
                "memory_total_mib": _number(fields[1]),
                "memory_used_mib": _number(fields[2]),
                "memory_free_mib": _number(fields[3]),
                "power_limit_w": _number(fields[4]),
                "power_max_limit_w": _number(fields[5]),
                "power_default_limit_w": _number(fields[6]),
                "driver_version": fields[7],
                "temperature_c": _number(fields[8]),
                # nvidia-smi's "tlimit" is the degrees left below the maximum operating temperature.
                "temperature_headroom_c": _number(fields[9]),
            }
        )
    return gpus


def _number(value: str):
    try:
        parsed = float(value)
        return int(parsed) if parsed.is_integer() else parsed
    except ValueError:
        return None


def collect_status(env: dict[str, str] | None = None, include_gpu: bool = True) -> dict[str, Any]:
    env = dict(os.environ if env is None else env)
    mem = _meminfo()
    disk = None
    try:
        usage = os.statvfs("/")
        disk = {
            "mount": "/",
            "total_bytes": usage.f_blocks * usage.f_frsize,
            "free_bytes": usage.f_bavail * usage.f_frsize,
        }
    except OSError:
        pass
    uptime = _read_text("/proc/uptime").split()
    load = list(os.getloadavg()) if hasattr(os, "getloadavg") else []
    now = datetime.now(timezone.utc)
    return {
        "timestamp": now.isoformat(timespec="seconds"),
        "local_time": now.astimezone().isoformat(timespec="seconds"),
        "timezone": local_timezone_name(),
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count() or 0,
        "load_average": load,
        "uptime_seconds": float(uptime[0]) if uptime else None,
        "memory": mem,
        "disk": disk,
        "gpus": _gpu_status(env) if include_gpu else [],
    }
