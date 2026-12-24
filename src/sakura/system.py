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


def _filesystems() -> list[dict[str, Any]]:
    """Real mounted file systems, the root first. A separate /home or data disk is shown too."""
    rows: list[dict[str, Any]] = []
    seen_mounts: set[str] = set()
    seen_devices: set[str] = set()

    def add(mount: str, device: str, fstype: str) -> None:
        if mount in seen_mounts or (device and device in seen_devices and device != "overlay"):
            return
        try:
            usage = os.statvfs(mount)
        except OSError:
            return
        total = usage.f_blocks * usage.f_frsize
        free = usage.f_bavail * usage.f_frsize
        used = max(0, (usage.f_blocks - usage.f_bfree) * usage.f_frsize)
        if total <= 0:
            return
        rows.append(
            {
                "mount": mount,
                "device": device,
                "fstype": fstype,
                "total_bytes": total,
                "free_bytes": free,
                "used_bytes": used,
            }
        )
        seen_mounts.add(mount)
        if device:
            seen_devices.add(device)

    add("/", "", "root")
    real_types = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "vfat", "ntfs", "ntfs3", "f2fs", "exfat"}
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) < 3:
                    continue
                device, mount, fstype = parts[0], parts[1].replace("\\040", " "), parts[2]
                if mount == "/" or mount.startswith(("/snap/", "/proc", "/sys", "/dev", "/run")):
                    continue
                if device.startswith("/dev/") or fstype in real_types:
                    add(mount, device, fstype)
    except OSError:
        pass
    return rows


def collect_status(env: dict[str, str] | None = None, include_gpu: bool = True) -> dict[str, Any]:
    env = dict(os.environ if env is None else env)
    mem = _meminfo()
    filesystems = _filesystems()
    first = next((row for row in filesystems if row["mount"] == "/"), None)
    disk = None
    if first is not None:
        disk = {"mount": "/", "total_bytes": first["total_bytes"], "free_bytes": first["free_bytes"]}
    else:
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
        "filesystems": filesystems,
        "gpus": _gpu_status(env) if include_gpu else [],
    }
