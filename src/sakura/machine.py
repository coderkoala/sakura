"""This computer over time and in detail: what changed, when a disk is full, the network step by step, updates, keys, timers, forgotten servers.

Everything here reads. The one thing it keeps is a small reading (disks, temperature, failed services), so that there is something to compare.
"""

import ipaddress
import json
import os
import re
import shutil
import socket
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .checkups import _checkup_run, _disk_rows, _failed_services, _human_bytes, _temperature_readings
from .instant_caps import _ports_run
from .proc import run_process
from .system import collect_status
from .verify import VerificationResult

KEY, KEPT = "machine.readings", 500
SOON = 60  # days: a disk that fills later than this is not worth a line


def _ask(ctx: Any, *argv: str, seconds: float = 8.0, limit: int = 400_000) -> str | None:
    """What a program prints, or None when it is missing, fails or takes too long."""
    if not shutil.which(argv[0], path=ctx.env.get("PATH")):
        return None
    done = run_process(list(argv), timeout_s=seconds, env=ctx.env, cancel_token=getattr(ctx, "cancel_token", None), max_output_chars=limit)
    if done.cancelled:
        raise CapabilityError("cancelled")
    return None if done.error or done.timed_out or done.returncode != 0 else done.stdout


# ---------------------------------------------------------------------------
# readings


def readings(db: Any) -> list[dict[str, Any]]:
    row = db.conn.execute("SELECT value FROM session_state WHERE key = ?", (KEY,)).fetchone()
    return json.loads(row["value"]) if row else []


def take_reading(ctx: Any, now: datetime) -> dict[str, Any]:
    """Keep how it is now. Within one hour the newer reading replaces the older."""
    status = collect_status(env=ctx.env, include_gpu=True)
    heat = [each["temperature_c"] for each in _temperature_readings(status.get("gpus") or [])]
    new = {"at": now.isoformat(timespec="seconds"), "used": {row["mount"]: row["used_bytes"] for row in _disk_rows(status)}, "hot": max(heat) if heat else None,
           "failed": sorted(_failed_units(ctx))}
    kept = readings(ctx.records.db)
    if kept and now - datetime.fromisoformat(kept[-1]["at"]) < timedelta(hours=1):
        kept.pop()
    kept = [*kept, new][-KEPT:]
    db = ctx.records.db
    db.conn.execute("DELETE FROM session_state WHERE key = ?", (KEY,))
    db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (KEY, json.dumps(kept)))
    db.conn.commit()
    return new


def _failed_units(ctx: Any) -> list[str]:
    mine = _ask(ctx, "systemctl", "--user", "--failed", "--no-legend", "--plain", "--no-pager") or ""
    # One name for all runs of a template: x@1.service and x@2.service are x@.service.
    units = [*_failed_services(ctx.env)["units"], *(f"{row.split()[0]} (yours)" for row in mine.splitlines() if row.split())]
    return list(dict.fromkeys(re.sub(r"@.*?(?=\.\w+(?: |$))", "@", unit) for unit in units))


def full_in(kept: list[dict[str, Any]], mount: str, free: int, now: datetime) -> tuple[float, float] | None:
    """Days until a disk is full and bytes a day, by a straight line through the last two weeks. None without a rise or with too little to go by."""
    points = [((datetime.fromisoformat(each["at"]) - now).total_seconds() / 86400, each["used"][mount]) for each in kept if mount in each["used"]]
    points = [(day, used) for day, used in points if day >= -14]
    if len(points) < 3 or points[-1][0] - points[0][0] < 2:
        return None
    middle_day, middle_used = sum(day for day, _ in points) / len(points), sum(used for _, used in points) / len(points)
    rate = sum((day - middle_day) * (used - middle_used) for day, used in points) / sum((day - middle_day) ** 2 for day, _ in points)
    return (free / rate, rate) if rate > 0 else None


def _missing_mounts() -> list[str]:
    """Places in /etc/fstab that should be mounted by themselves and are not."""
    try:
        rows = [row.split() for row in Path("/etc/fstab").read_text().splitlines() if row.strip() and not row.lstrip().startswith("#")]
    except OSError:
        return []
    places = [(row[1].replace("\\040", " "), row[3].split(",") if len(row) > 3 else []) for row in rows if len(row) > 1 and row[1].startswith("/")]
    return [place for place, options in places if "noauto" not in options and "x-systemd.automount" not in options and not os.path.ismount(place)]


def board(ctx: Any, now: datetime) -> dict[str, Any]:
    """The check-up, and what only shows over time."""
    checkup = _checkup_run(ctx, {})
    kept, disks = readings(ctx.records.db), checkup["checks"]["disk"]["filesystems"]
    says = [each["summary"] for each in checkup["findings"]]
    failed = _failed_units(ctx)
    says += [f"your service {unit.removesuffix(' (yours)')} failed" for unit in failed if unit.endswith("(yours)")]
    says += [f"{place} is in /etc/fstab and not mounted" for place in _missing_mounts()]
    for row in disks:
        if (found := full_in(kept, row["mount"], row["free_bytes"], now)) and found[0] <= SOON:
            says.append(f"{row['mount']} is full in about {max(1, round(found[0]))} days if it goes on like this ({_human_bytes(found[1])} a day)")
    if Path("/run/reboot-required").exists():
        says.append("a restart is needed to finish updates")
    before = next((each for each in reversed(kept) if now - datetime.fromisoformat(each["at"]) >= timedelta(hours=20)), None)
    changed = []
    if before:
        changed += [f"{unit} failed since" for unit in failed if unit not in before["failed"]] + [f"{unit} is all right again" for unit in before["failed"] if unit not in failed]
        for row in disks:
            grown = row["used_bytes"] - before["used"].get(row["mount"], row["used_bytes"])
            if abs(grown) >= 1 << 30:
                changed.append(f"{row['mount']} has {_human_bytes(abs(grown))} {'more' if grown > 0 else 'less'} on it")
    return {"says": says, "changed": changed, "since": before["at"] if before else None, "readings": len(kept), "disks": disks}


# ---------------------------------------------------------------------------
# details


def network(ctx: Any, *, look: bool = False) -> dict[str, Any]:
    """From near to far: a connection, the router, names, the internet. The first that fails is where to look.

    Only with `look`, which is the owner's own command, something is sent beyond the router. Else NetworkManager's last check counts.
    """
    try:
        routes = json.loads(_ask(ctx, "ip", "-j", "route", "show", "default") or "[]")
    except ValueError:
        routes = []
    router = next((each["gateway"] for each in routes if each.get("gateway")), None)
    answers = _ask(ctx, "ping", "-c", "1", "-W", "2", router) is not None if router else False
    names = _ask(ctx, "resolvectl", "query", "--legend=no", "--cache=no", "example.org") is not None if routes and look else None
    online = (_ask(ctx, "nmcli", "networking", "connectivity", *(("check",) if look else ())) or "unknown").strip() if routes else "none"
    if not routes:
        where = "This computer is not connected to a network."
    elif online == "portal":
        where = "A sign-in page of this network is waiting in the browser."
    elif online == "full":
        where = "The internet works." if names is not False else "The internet works, but names are not found: the name server (DNS) is the trouble."
    elif names:
        where = "Names are found, but the check of the internet did not pass."
    elif answers and names is None:
        where = "The router answers, and the last check of the internet did not pass. To test names as well: sakura machine network"
    elif answers:
        where = "The router answers and nothing beyond it does: the line or the provider is the trouble."
    else:
        where = "The router does not answer: look at the Wi-Fi, the cable or the router."
    peers = []
    if text := _ask(ctx, "tailscale", "status", "--json"):
        try:
            peers = [{"name": each.get("HostName", "?"), "online": bool(each.get("Online"))} for each in (json.loads(text).get("Peer") or {}).values()]
        except ValueError:
            peers = []
    return {"where": where, "router": router, "router_answers": answers, "names": names, "online": online, "peers": sorted(peers, key=lambda each: each["name"])[:50]}


PORTS = {22: "SSH", 80: "a web page", 443: "a secure web page", 445: "shared files", 631: "printing"}  # what tells that a computer is there, when it does not answer a ping
A_HOST = r"[A-Za-z0-9](?:[A-Za-z0-9.:-]{0,250}[A-Za-z0-9])?"
SHARED = ipaddress.ip_network("100.64.0.0/10")  # where Tailscale has its addresses


def reach(ctx: Any, given: dict[str, Any]) -> dict[str, Any]:
    """Whether another computer of the owner's own network answers. Nothing out on the internet is knocked at."""
    host, port = given["host"], given.get("port")
    try:
        found = sorted({each[4][0].partition("%")[0] for each in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}, key=lambda each: (":" in each, each))
    except (OSError, UnicodeError):
        return {"host": host, "address": None, "answers": False, "open": [], "asked": port}
    addresses = [ipaddress.ip_address(each) for each in found]
    if any(each.is_multicast or each.is_unspecified or not (each.is_private or each.is_link_local or each.version == 4 and each in SHARED) for each in addresses):
        raise CapabilityError(f"{host} is not in your own network. I knock only at computers at home; for a website, open it or ask me to look it up")
    address, there, refused = found[0], [], False
    for each in [port] if port else PORTS:
        try:
            with socket.create_connection((address, each), timeout=1.0):
                there.append(each)
        except ConnectionRefusedError:
            refused = True  # a refusal is an answer too
        except OSError:
            continue
    ping = _ask(ctx, "ping", "-c", "1", "-W", "1", address) is not None
    return {"host": host, "address": address, "answers": ping or refused or bool(there), "open": there, "asked": port}


def reach_lines(output: dict[str, Any]) -> list[str]:
    host, port = output["host"], output["asked"]
    if output["address"] is None:
        return [f"No computer called {host} is known in this network. Its address, such as 192.168.1.20, works too."]
    named = host if host == output["address"] else f"{host} ({output['address']})"
    if not output["answers"]:
        return [f"{named} does not answer. It may be off, asleep, in another network, or it hides behind a firewall."]
    if port:
        return [f"{named} answers, and something listens on port {port}." if output["open"] else f"{named} is there, but nothing answers on port {port}."]
    offers = [f"{PORTS[each]} ({each})" for each in output["open"]]
    return [f"Yes, {named} answers." + (f" It offers {', '.join(offers)}." if offers else " None of the usual services is open on it.")]


def updates(ctx: Any) -> dict[str, Any]:
    rows = [row for row in (_ask(ctx, "apt", "list", "--upgradable", seconds=20) or "").splitlines() if "/" in row and "upgradable" in row]
    try:
        reasons = sorted(set(Path("/run/reboot-required.pkgs").read_text().split()))
    except OSError:
        reasons = []
    lists = Path("/var/lib/apt/lists")
    return {"known": shutil.which("apt", path=ctx.env.get("PATH")) is not None, "waiting": len(rows), "security": [row.split("/")[0] for row in rows if "-security" in row.split()[0]][:50],
            "restart": Path("/run/reboot-required").exists(), "because": reasons[:10], "up_days": int(float(Path("/proc/uptime").read_text().split()[0]) // 86400),
            "list_days": int((time.time() - lists.stat().st_mtime) // 86400) if lists.exists() else None}


def _size(ctx: Any, *paths: Path) -> dict[str, int]:
    there = [str(path) for path in paths if path.is_dir() and not path.is_symlink()]
    # `du` fails when it may not read one folder; what it could count is still printed.
    done = run_process(["du", "-sx", "--block-size=1", "--", *there], timeout_s=40.0, env=ctx.env, cancel_token=getattr(ctx, "cancel_token", None)) if there else None
    return {path: int(size) for size, _, path in (row.partition("\t") for row in (done.stdout.splitlines() if done else [])) if size.isdigit()}


def leftovers(ctx: Any, home: Path) -> list[dict[str, Any]]:
    """What takes room and can be fetched or built again, with the command that clears it. Nothing is cleared here."""
    from .clearing import CACHES

    found = []
    cache = home / ".cache"
    sizes = _size(ctx, *(path for path in cache.iterdir())) if cache.is_dir() else {}
    for path, size in sorted(sizes.items(), key=lambda each: -each[1])[:5]:
        found.append({"what": f"cache {Path(path).name}", "bytes": size, "how": next((f"sakura machine clear {name}" for name, (folder, _) in CACHES.items() if folder == Path(path).name), f"look first: du -h -d1 {path}")})
    for path, size in _size(ctx, home / ".local/share/Trash", Path("/var/cache/apt/archives")).items():
        trash = path.endswith("Trash")
        found.append({"what": "the trash" if trash else "downloaded packages", "bytes": size, "how": "sakura machine clear trash" if trash else "sudo apt clean"})
    if match := re.search(r"take up ([\d.]+)([BKMGT])", _ask(ctx, "journalctl", "--disk-usage") or ""):
        found.append({"what": "system logs", "bytes": int(float(match[1]) * 1024 ** "BKMGT".index(match[2])), "how": "sudo journalctl --vacuum-size=500M"})
    return sorted((each for each in found if each["bytes"] >= 100 << 20), key=lambda each: -each["bytes"])


def conflicts(home: Path) -> list[str]:
    """Files that Syncthing put aside because two devices changed them."""
    found: list[str] = []
    ends = time.monotonic() + 8
    for folder, folders, files in os.walk(home):
        folders[:] = [name for name in folders if not name.startswith(".") and name not in ("node_modules", "__pycache__")]
        found += [os.path.join(folder, name) for name in files if ".sync-conflict-" in name]
        if len(found) >= 50 or time.monotonic() > ends:
            break
    return sorted(found)[:50]


def keys(ctx: Any, home: Path, now: datetime) -> list[dict[str, Any]]:
    """Names, ages and ends of keys. No key is opened, only the public half is looked at."""
    out = []
    for path in sorted((home / ".ssh").glob("*.pub")):
        out.append({"what": f"SSH key {path.stem}", "age_days": int((now.timestamp() - path.stat().st_mtime) // 86400), "ends": None})
    who: dict[str, Any] | None = None
    for row in (_ask(ctx, "gpg", "--batch", "--no-auto-check-trustdb", "--list-secret-keys", "--with-colons") or "").splitlines() if (home / ".gnupg").is_dir() else []:
        part = row.split(":")
        if part[0] == "sec":
            who = {"what": f"GPG key {part[4][-8:]}", "age_days": int((now.timestamp() - int(part[5] or now.timestamp())) // 86400),
                   "ends": datetime.fromtimestamp(int(part[6]), timezone.utc).date().isoformat() if part[6].isdigit() else None}
            out.append(who)
    return out


def certificate(host: str, port: int = 443) -> dict[str, Any]:
    """The end of a site's certificate. This connects to the site, so only the owner's own command does it."""
    import socket
    import ssl

    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", host):
        raise CapabilityError(f"{host!r} is not the name of a computer")
    try:
        with socket.create_connection((host, port), timeout=8) as plain, ssl.create_default_context().wrap_socket(plain, server_hostname=host) as safe:
            ends = ssl.cert_time_to_seconds(safe.getpeercert()["notAfter"])
    except ssl.SSLCertVerificationError as exc:
        raise CapabilityError(f"the certificate of {host} is not valid: {exc.verify_message}") from exc
    except OSError as exc:
        raise CapabilityError(f"{host} could not be reached: {exc}") from exc
    return {"host": host, "ends": datetime.fromtimestamp(ends, timezone.utc).date().isoformat(), "days": int((ends - time.time()) // 86400)}


def timers(ctx: Any) -> dict[str, Any]:
    out = []
    for whose, extra in (("yours", ("--user",)), ("system", ())):
        try:
            rows = json.loads(_ask(ctx, "systemctl", *extra, "list-timers", "--no-pager", "-o", "json") or "[]")
        except ValueError:
            rows = []
        for row in rows:
            stamp = {name: datetime.fromtimestamp(row[name] / 1e6, timezone.utc).isoformat(timespec="seconds") if row.get(name) else None for name in ("next", "last")}
            out.append({"timer": row["unit"].removesuffix(".timer"), "whose": whose, **stamp})
    boxes = []
    for row in (_ask(ctx, "docker", "ps", "--all", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}") or "").splitlines():
        name, state, status = (row.split("\t") + ["", ""])[:3]
        boxes.append({"name": name, "state": state, "status": status})
    return {"timers": out, "containers": boxes[:50]}


def servers(ctx: Any) -> list[dict[str, Any]]:
    """Programs of this user that listen on a port and were started from a folder at home: often forgotten ones."""
    home, out = str(Path.home()), {}
    ticks, up = os.sysconf("SC_CLK_TCK"), float(Path("/proc/uptime").read_text().split()[0])
    for row in _ports_run(ctx, {})["listeners"]:
        for each in row["processes"]:
            base = Path("/proc") / str(each["pid"])
            try:
                folder, mine = os.readlink(base / "cwd"), base.stat().st_uid == os.getuid()
                started = int((base / "stat").read_text().rsplit(")", 1)[1].split()[19]) / ticks
            except (OSError, ValueError, IndexError):
                continue
            if mine and folder.startswith(home + "/"):
                out.setdefault(each["pid"], {"pid": each["pid"], "name": each["name"], "folder": folder, "hours": round((up - started) / 3600, 1), "ports": []})["ports"].append(row["port"])
    return sorted(out.values(), key=lambda each: -each["hours"])


# ---------------------------------------------------------------------------
# in words


def board_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"- {each}" for each in output["says"]] or ["This computer is all right."]
    if output["changed"]:
        lines += [f"Since {datetime.fromisoformat(output['since']).astimezone():%A %H:%M}:", *(f"- {each}" for each in output["changed"])]
    if output["readings"] < 3:
        lines.append("There are too few readings yet to say what changes. Each `sakura machine` keeps one.")
    return lines


def network_lines(output: dict[str, Any]) -> list[str]:
    def said(fine: bool | None) -> str:
        return "not tested" if fine is None else "yes" if fine else "no"
    lines = [output["where"], f"Router {output['router'] or 'none'}: answers {said(output['router_answers'])}. Names are found: {said(output['names'])}. Internet: {output['online']}."]
    if output["peers"]:
        lines.append("Tailscale: " + ", ".join(f"{each['name']} {'on' if each['online'] else 'off'}" for each in output["peers"]))
    return lines


def update_lines(output: dict[str, Any]) -> list[str]:
    if not output["known"]:
        return ["I can only read the updates of apt, and it is not here."]
    lines = [f"{output['waiting']} updates wait" + (f", {len(output['security'])} for security: {', '.join(output['security'][:8])}" if output["security"] else ", none marked as security") + "."]
    if output["list_days"]:
        lines.append(f"The list is {output['list_days']} days old. To renew it: sudo apt update")
    lines.append(f"Running for {output['up_days']} days." + (f" A restart is needed{' for ' + ', '.join(output['because'][:4]) if output['because'] else ''}." if output["restart"] else " No restart is needed."))
    return lines


def clean_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"- {_human_bytes(each['bytes'])} {each['what']}: {each['how']}" for each in output["items"]] or ["Nothing big is left over."]
    return [*lines, *(f"- two versions, compare them: {path}" for path in output["conflicts"]), "Nothing was deleted."]


def key_lines(output: dict[str, Any]) -> list[str]:
    return [f"- {each['what']}: from {each['age_days']} days ago" + (f", ends {each['ends']}" if each["ends"] else "") for each in output["items"]] or ["No SSH or GPG key of yours is on this computer."]


def timer_lines(output: dict[str, Any]) -> list[str]:
    def when(stamp: str | None) -> str:
        return f"{datetime.fromisoformat(stamp).astimezone():%a %-d %b %H:%M}" if stamp else "never"
    lines = [f"- {each['timer']} ({each['whose']}): last {when(each['last'])}, next {when(each['next'])}" for each in output["timers"]]
    return [*lines, *(f"- container {each['name']}: {each['status'] or each['state']}" for each in output["containers"])] or ["No timer and no container."]


def server_lines(output: dict[str, Any]) -> list[str]:
    return [f"- {each['name']} (pid {each['pid']}) on port {', '.join(map(str, each['ports']))}, for {each['hours']:g} hours, from {each['folder']}" for each in output["items"]] \
        or ["No program you started from a folder is listening."]


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "where", "waiting", "restart", "readings") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def machine_capabilities() -> list[Capability]:
    def make(name: str, says: str, work: Any, answer: Any, shape: tuple[str, ...], examples: Any, phrases: tuple[str, ...], effect: str = "read the state of this computer") -> Capability:
        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            # The state moves while it is read, so a second reading may differ. What is checked is that every part was read.
            missing = [each for each in shape if each not in output]
            return VerificationResult(not missing, f"not read: {', '.join(missing)}" if missing else "every part was read")

        return Capability(id=name, description=says, args={}, risk=frozenset({"read"}), permission=effect, idempotency="read-only; safe to retry", rollback="none needed (read-only)",
                          run_fn=lambda ctx, given: work(ctx), verify_fn=verify, answer_fn=lambda ctx, given, output: answer(output), timeout_s=90.0, on_shelf=True, examples=examples,
                          phrases=phrases, log_fn=_quiet, preview_fn=lambda given, ctx: {"mutates": False, "effect": effect})

    def now() -> datetime:
        return datetime.now(timezone.utc)

    def with_db(ctx: CapabilityContext) -> dict[str, Any]:
        if ctx.records is None:
            raise CapabilityError("earlier readings are not available here")
        return board(ctx, now())

    return [
        make("system.board", "What is wrong with this computer, what changed since yesterday, and when a disk is full.", with_db, board_lines, ("says", "changed", "disks"),
             (("what changed on this computer since yesterday", {}), ("when is my disk full", {}), ("when will my disk be full", {})), ("disk forecast",)),
        make("network.trouble", "Where a network problem is: connection, router, names or provider.", network, network_lines, ("where", "router", "names", "online"),
             (("why is the internet not working", {}), ("what is wrong with my internet", {}), ("is it the router or the provider", {})), ("network problem", "dns"),
             "look at the connection and ping the router"),
        Capability(id="network.reach", description="Whether another computer or device in the user's own network answers, by its name or address: a home server, a printer, a Raspberry Pi. Also whether one port is open on it. Never guess an address: that of the router comes from network.trouble.",
                   args={"host": ArgSpec("str", "its name or address, such as 192.168.1.20 or nas.local", required=True, max_length=253, pattern=A_HOST), "port": ArgSpec("int", "one port, when it was named", min_value=1, max_value=65535)},
                   risk=frozenset({"read"}), permission="ask a computer in your own network whether it is there", idempotency="read-only; safe to retry", rollback="none needed (read-only)", run_fn=reach,
                   verify_fn=lambda ctx, given, output: VerificationResult(output["host"] == given["host"], "it was asked"), answer_fn=lambda ctx, given, output: reach_lines(output), timeout_s=30.0, on_shelf=True,
                   phrases=("is my server reachable", "is the server up", "ping", "is my printer on", "is the pi online"), log_fn=_quiet,
                   preview_fn=lambda given, ctx: {"mutates": False, "effect": f"ask {given['host']} whether it is there"}),
        make("packages.updates", "Waiting updates, security ones among them, and whether a restart is needed.", updates, update_lines, ("waiting", "restart", "up_days"),
             (("are there updates", {}), ("do I have to restart this computer", {}), ("does this computer need a restart", {})), ("security updates",)),
        make("tidy.leftovers", "What takes room on this computer and can go: caches, trash, logs.", lambda ctx: {"items": leftovers(ctx, Path.home()), "conflicts": conflicts(Path.home())}, clean_lines,
             ("items", "conflicts"), (("what can I clean up", {}), ("what can I delete to free space", {})), ("clean up", "free space")),
        make("system.keys", "Age and end of the SSH and GPG keys here, never their content.", lambda ctx: {"items": keys(ctx, Path.home(), now())}, key_lines, ("items",),
             (("how old are my ssh keys", {}), ("when do my keys expire", {})), ("ssh keys", "gpg keys")),
        make("programs.timers", "Timers and containers on this computer, with the last and next run.", timers, timer_lines, ("timers", "containers"),
             (("which timers run here", {}), ("which containers are running", {})), ("timers", "containers")),
        make("programs.servers", "Programs you started from a folder that still listen on a port.", lambda ctx: {"items": servers(ctx)}, server_lines, ("items",),
             (("which dev servers are still running", {}), ("did I forget a server", {})), ("dev servers",)),
    ]
