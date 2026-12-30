"""One Docker container: how it is, why it stopped, and what its log complains about. It can be restarted, after a yes.

Docker is asked for named fields only. Its settings often hold passwords, so they are never read.
"""

import re
from collections import Counter
from datetime import datetime
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .kit import wait
from .privacy import redact_secrets
from .proc import run_process
from .verify import VerificationResult

FIELDS = ("ID", "Name", "State.Status", "State.ExitCode", "State.OOMKilled", "RestartCount", "State.StartedAt", "State.FinishedAt", "HostConfig.RestartPolicy.Name", "Config.Image")
FORMAT = "\t".join(f"{{{{.{each}}}}}" for each in FIELDS) + "\t{{if .State.Health}}{{.State.Health.Status}}{{end}}\t{{range .Mounts}}{{.Source}} as {{.Destination}}|{{end}}"
LOG_LINES = 400
BAD = re.compile(r"\b(?:error|errors|fatal|panic|exception|traceback|critical|failed|failure|refused|denied|not found|no such|unable to|cannot|can't|timed? ?out|out of memory|killed)\b", re.I)
WHY = {
    0: "it ended by itself, without an error", 1: "the program in it ended with an error", 125: "Docker could not start it", 126: "its start command may not be run", 127: "its start command does not exist in the image",
    130: "it was interrupted", 134: "the program in it gave up", 137: "it was killed: by hand, by `docker stop` after waiting, or for lack of memory", 139: "the program in it crashed", 143: "it was asked to stop, and did",
    255: "it broke off, often because the computer was shut down",
}


def _docker(ctx: Any, *args: str, seconds: float = 15.0) -> Any:
    done = run_process(["docker", *args], timeout_s=seconds, env=ctx.env, cancel_token=getattr(ctx, "cancel_token", None), max_output_chars=2000, tail_chars=200_000)
    if done.cancelled:
        raise CapabilityError("cancelled")
    if done.error or done.timed_out or done.returncode != 0:
        said = (done.stderr or done.error or "").strip().splitlines()
        raise CapabilityError("Docker does not answer: " + (redact_secrets(said[-1])[0][:200] if said else "it took too long" if done.timed_out else "it is not installed or not running"))
    return done


def find(ctx: Any, name: str) -> tuple[str, str]:
    """Id and name of the container that is meant: its very name, or the only one that has these words in it."""
    rows = [row.split("\t") for row in _docker(ctx, "ps", "--all", "--no-trunc", "--format", "{{.ID}}\t{{.Names}}").stdout.splitlines() if "\t" in row]
    want = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
    want = re.sub(r"^(?:the|my) | container$", "", want)
    plain = [(each, title, re.sub(r"[^a-z0-9]+", " ", title.lower())) for each, title in rows]
    found = [row for row in plain if row[2] == want] or [row for row in plain if want and all(word in row[2] for word in want.split())]
    if not found:
        raise CapabilityError(f"no container is called {name}" + (f". There are: {', '.join(title for _, title in rows[:12])}" if rows else ". There is none on this computer"))
    if len(found) > 1:
        raise CapabilityError(f"several containers fit {name}: {', '.join(row[1] for row in found[:8])}. Say which one")
    return found[0][0], found[0][1]


def state(ctx: Any, which: str) -> dict[str, Any]:
    row = _docker(ctx, "inspect", "--type", "container", "--format", FORMAT, which).stdout.strip("\n").split("\t")
    if len(row) != len(FIELDS) + 2:
        raise CapabilityError("Docker answered in a way I do not know")
    return {"id": row[0], "name": row[1].lstrip("/"), "state": row[2], "code": int(row[3]), "memory": row[4] == "true", "restarts": int(row[5]), "started": row[6], "ended": row[7], "policy": row[8], "image": row[9], "health": row[10],
            "folders": [each for each in row[11].split("|") if each][:12]}


def complaints(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """What a log complains about, the same thing once with its count, and its last lines. Secrets are taken out."""
    clean = redact_secrets(re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text))[0]
    lines = ["".join(each for each in line if each.isprintable()).strip()[:240] for line in clean.splitlines()]
    lines = [line for line in lines if line]
    count: Counter[str] = Counter()
    last: dict[str, tuple[int, str]] = {}
    for at, line in enumerate(lines):
        if BAD.search(line):
            alike = re.sub(r"\d+", "#", line)
            count[alike] += 1
            last[alike] = (at, line)
    often = sorted(count, key=lambda each: (-count[each], -last[each][0]))[:5]
    return [{"line": last[each][1], "times": count[each]} for each in often], lines[-6:]


def look(ctx: Any, name: str) -> dict[str, Any]:
    which, _ = find(ctx, name)
    about = state(ctx, which)
    since = ("--since", about["started"]) if about["started"][:4] > "0001" else ()  # what an earlier run said is over
    log = _docker(ctx, "logs", "--tail", str(LOG_LINES), *since, which)
    bad, last = complaints(log.stdout + "\n" + log.stderr)
    return {**about, "complaints": bad, "last": last}


def _when(stamp: str) -> str:
    try:
        return f"{datetime.fromisoformat(re.sub(r'[.][0-9]+', '', stamp).replace('Z', '+00:00')).astimezone():%-d %b %Y, %H:%M}"
    except ValueError:
        return "an unknown time"


def lines(output: dict[str, Any]) -> list[str]:
    if output["state"] == "running":
        first = f"{output['name']} runs since {_when(output['started'])}" + {"healthy": ", and says it is healthy", "unhealthy": ", but its own health check fails", "starting": ", and is still starting"}.get(output["health"], "") + "."
    elif output["state"] == "restarting":
        first = f"{output['name']} starts and falls over again and again. Exit code {output['code']}: {WHY.get(output['code'], 'an error of its own')}."
    elif output["state"] == "exited":
        why = "it needed more memory than it may use" if output["memory"] else WHY.get(output["code"], "an error of its own")
        first = f"{output['name']} stopped on {_when(output['ended'])}. Exit code {output['code']}: {why}."
    else:
        first = f"{output['name']} is {output['state']}."
    said = [first]
    if output["restarts"]:
        said.append(f"Docker restarted it {output['restarts']} times.")
    if output["state"] == "exited" and output["policy"] in ("", "no"):
        said.append("It does not start by itself after a restart of the computer.")
    if output["complaints"]:
        said += [f"Its last {LOG_LINES} log lines complain about:", *(f"- {each['line']}" + (f" ({each['times']} times)" if each["times"] > 1 else "") for each in output["complaints"])]
    elif output["last"]:
        said += ["Its log has no complaint. The last lines:", *(f"- {each}" for each in output["last"][-3:])]
    else:
        said.append("Its log is empty since it was started.")
    if output["folders"] and output["complaints"]:
        said.append("Its folders on this computer: " + ", ".join(output["folders"]))
    return said


def _restart(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    which, name = find(ctx, args["name"])
    before = state(ctx, which)
    _docker(ctx, "restart", which, seconds=60.0)
    wait(ctx, lambda: state(ctx, which)["state"] != "running", 3.0)  # one that falls over does so at once
    return {"id": which, "name": name, "before": before["state"], "state": state(ctx, which)["state"]}


def _restarted(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    now = state(ctx, output["id"])
    return VerificationResult(now["state"] == "running", f"{output['name']} runs" if now["state"] == "running" else f"{output['name']} is {now['state']} again, exit code {now['code']}")


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "id", "name", "state", "code") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def container_capabilities() -> list[Capability]:
    which = {"name": ArgSpec("str", "name of the container, or a part that only it has", required=True, max_length=128)}
    return [
        Capability(
            id="programs.container", description="What is wrong with one Docker container here: how it is, why it stopped, what its log complains about.", args=which, risk=frozenset({"read"}),
            permission="read the state and the log of a container", idempotency="read-only; safe to retry", rollback="none needed (read-only)", timeout_s=45.0, on_shelf=True, log_fn=_quiet,
            preview_fn=lambda args, ctx: {"mutates": False, "effect": "read the state and the log of a container"}, run_fn=lambda ctx, args: look(ctx, args["name"]),
            verify_fn=lambda ctx, args, output: VerificationResult(state(ctx, output["id"])["id"] == output["id"], "the container is there"), answer_fn=lambda ctx, args, output: lines(output),
            phrases=("container", "why did the container stop", "container logs", "docker"), examples=(("what is wrong with the container shop-db", {"name": "shop-db"}), ("why did the container shop-db stop", {"name": "shop-db"})),
        ),
        Capability(
            id="programs.container_restart", description="Restart one Docker container on this computer, or start it when it is stopped.", args=which, risk=frozenset({"modify"}),
            permission="restart a container", idempotency="it runs afterwards, each time", rollback="none (what it was doing is interrupted)", timeout_s=90.0, on_shelf=True, always_approval=True, log_fn=_quiet,
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"restart the container {find(ctx, args['name'])[1]}"}, run_fn=_restart, verify_fn=_restarted, binding_fn=lambda args, ctx: find(ctx, args["name"])[0],
            answer_fn=lambda ctx, args, output: f"{output['name']} runs again.", phrases=("restart the container", "start the container"),
        ),
    ]
