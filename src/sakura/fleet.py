"""A read-only report across the remote computers declared in remote.toml.

Only the facts that `remote.<host>.status` already collects are read: hostname, kernel, CPU count, load,
memory, disk and failed services. No files, commands, secrets or changes are fetched. One unreachable host
never hides the others.
"""

from typing import Any

from .terminal import human_bytes

MAX_FINDINGS = 5
LOW_MEMORY_BYTES = 256 * 1024 * 1024
LOW_DISK_BYTES = 1024 * 1024 * 1024


def _uptime(seconds: Any) -> str:
    try:
        value = int(float(seconds))
    except (TypeError, ValueError):
        return "-"
    days, remainder = divmod(max(0, value), 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    return (f"{days}d " if days else "") + f"{hours}h {minutes}m"


def evaluate_status(host: str, environment: str, output: dict[str, Any]) -> dict[str, Any]:
    """A verdict first, then at most five findings, from one host's read-only status output."""
    memory = output.get("memory") if isinstance(output.get("memory"), dict) else {}
    disk = output.get("disk") if isinstance(output.get("disk"), dict) else {}
    load = output.get("load_average") if isinstance(output.get("load_average"), list) else []
    failed = [str(item) for item in (output.get("failed_units") or [])]
    findings: list[str] = []
    if failed:
        findings.append("failed services: " + ", ".join(failed))
    total_memory = memory.get("total_bytes") or 0
    available_memory = memory.get("available_bytes") or 0
    if total_memory and available_memory < max(LOW_MEMORY_BYTES, total_memory * 0.10):
        findings.append(f"low memory: {human_bytes(available_memory)} available of {human_bytes(total_memory)}")
    total_disk = disk.get("total_bytes") or 0
    free_disk = disk.get("free_bytes") or 0
    if total_disk and free_disk < max(LOW_DISK_BYTES, total_disk * 0.10):
        findings.append(f"low disk space on /: {human_bytes(free_disk)} free of {human_bytes(total_disk)}")
    cpus = output.get("cpu_count") or 0
    if cpus and load and isinstance(load[0], (int, float)) and load[0] > cpus * 2:
        findings.append(f"high load: {load[0]:.2f} on {cpus} CPUs")
    return {
        "name": host,
        "environment": environment,
        "verdict": "warning" if findings else "ok",
        "findings": findings[:MAX_FINDINGS],
        "facts": {
            "hostname": output.get("hostname"),
            "kernel": output.get("kernel"),
            "cpu_count": cpus,
            "load_average": load,
            "uptime_seconds": output.get("uptime_seconds"),
            "memory": memory,
            "disk": disk,
            "failed_units": failed,
            "gpus": output.get("gpus") or [],
        },
    }


def summary_of(hosts: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "hosts": len(hosts),
        "ok": sum(item.get("verdict") == "ok" for item in hosts),
        "warning": sum(item.get("verdict") == "warning" for item in hosts),
        "unreachable": sum(item.get("verdict") == "unreachable" for item in hosts),
    }


def verdict_of(summary: dict[str, int]) -> str:
    if not summary["hosts"]:
        return "empty"
    if summary["unreachable"]:
        return "attention"
    if summary["warning"]:
        return "warning"
    return "ok"


def report(app: Any, host: str | None = None) -> dict[str, Any]:
    """Run the read-only status capability for each declared host, or one of them."""
    config = app.remote
    if config.problem:
        return {"path": str(config.path), "problem": config.problem, "hosts": [], "summary": summary_of([]), "verdict": "ignored"}
    names = [host] if host else list(config.hosts)
    hosts: list[dict[str, Any]] = []
    for name in names:
        server = config.hosts[name]
        result = app.executor.execute(f"remote.{name}.status", {}, actor="user", source="cli")
        if result.ok and isinstance(result.output, dict):
            item = {**evaluate_status(name, server.environment, result.output), "ssh": server.ssh, "status": result.status, "error": None}
        else:
            item = {
                "name": name,
                "environment": server.environment,
                "ssh": server.ssh,
                "verdict": "unreachable",
                "findings": [result.error or result.status],
                "facts": {},
                "status": result.status,
                "error": result.error,
            }
        hosts.append(item)
    summary = summary_of(hosts)
    return {"path": str(config.path), "problem": "", "hosts": hosts, "summary": summary, "verdict": verdict_of(summary)}


def _worth(card: dict[str, Any]) -> float:
    """Free memory, and half of it when somebody is computing on the card."""
    return card["free_bytes"] * (0.5 if card["busy_percent"] > 50 else 1)


def order(payload: dict[str, Any], names: list[str]) -> list[dict[str, Any]]:
    """The computers that answered, the one with the most free GPU memory first. A busy card counts half; without cards the load decides."""
    out = []
    for host in payload["hosts"]:
        if host["name"] not in names or host["verdict"] == "unreachable":
            continue
        cards = host["facts"]["gpus"]
        best = max(cards, key=_worth, default=None)
        load = host["facts"]["load_average"][0] / max(1, host["facts"]["cpu_count"]) if host["facts"]["load_average"] else 0.0
        out.append({"name": host["name"], "gpu": best, "load": round(load, 2), "findings": host["findings"]})
    return sorted(out, key=lambda each: (-_worth(each["gpu"]) if each["gpu"] else 0, each["load"], each["name"]))


def order_line(each: dict[str, Any]) -> str:
    card = each["gpu"]
    return f"{each['name']}: " + (f"{human_bytes(card['free_bytes'])} of {human_bytes(card['total_bytes'])} free on {card['name']}, {card['busy_percent']}% busy, " if card else "no GPU seen, ") + f"load {each['load']:g} per CPU"


def lines(payload: dict[str, Any]) -> list[str]:
    """Plain lines for the fleet report, summary first and each host separately."""
    if payload.get("problem"):
        return [f"error: {payload['path']} is ignored: {payload['problem']}"]
    hosts = payload.get("hosts") or []
    if not hosts:
        return [f"No other computers are declared in {payload.get('path', 'remote.toml')}."]
    summary = payload["summary"]
    out = [
        f"Fleet report ({summary['hosts']} computers): {summary['ok']} ok, {summary['warning']} warning, "
        f"{summary['unreachable']} unreachable."
    ]
    for item in hosts:
        verdict = item.get("verdict", "unreachable")
        out.append(f"{item['name']} ({item['environment']}): {verdict}")
        if verdict == "unreachable":
            out.extend(f"  ! {finding}" for finding in item.get("findings", [])[:MAX_FINDINGS])
            continue
        facts = item.get("facts") or {}
        memory, disk = facts.get("memory") or {}, facts.get("disk") or {}
        load = facts.get("load_average") or []
        load_text = f"{load[0]:.2f} on {facts.get('cpu_count', '?')} CPUs" if load else "-"
        out.append(
            f"  memory: {human_bytes(memory.get('available_bytes', 0))} free of {human_bytes(memory.get('total_bytes', 0))}; "
            f"disk /: {human_bytes(disk.get('free_bytes', 0))} free of {human_bytes(disk.get('total_bytes', 0))}"
        )
        out.append(f"  load: {load_text}; up {_uptime(facts.get('uptime_seconds'))}")
        if facts.get("failed_units"):
            out.append("  failed services: " + ", ".join(facts["failed_units"][:5]))
        out.extend(f"  ! {finding}" for finding in item.get("findings", [])[:MAX_FINDINGS])
    return out
