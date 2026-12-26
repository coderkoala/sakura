"""What GitHub says about the owner's repositories, and notes for an incident.

Only commands of the owner get here: they ask GitHub with the login of `gh`, and they only read. What GitHub sends was written by
others, so it is shown as text and nothing in it is followed.
"""

import json
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .db import utc_now
from .privacy import redact_secrets, write_private_text
from .proc import run_process
from .records import RecordError
from .repos import find_repo, git, solved_before
from .terminal import clean

RED = {"failure", "timed_out", "startup_failure"}
WRONG = re.compile(r"##\[error\]|\berror\b[:\[ ]|\bFAILED\b|\bFAIL:|\bpanicked at\b|Traceback|AssertionError|\b\w+(?:Error|Exception):|npm ERR!|fatal:|exit code [1-9]", re.I)
DULL = re.compile(r"process completed with exit code|0 errors|no error|continue-on-error", re.I)
STALE = 7


class ForgeError(ValueError):
    pass


def ask(ctx: Any, root: Path, *argv: str, timeout_s: float = 60.0) -> str:
    if not shutil.which("gh", path=ctx.env.get("PATH")):
        raise ForgeError("this needs GitHub's own program: sudo apt install gh, then gh auth login")
    done = run_process(["gh", *argv], cwd=str(root), env={**ctx.env, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "NO_COLOR": "1"}, timeout_s=timeout_s, max_output_chars=4_000_000)
    if done.returncode != 0:
        raise ForgeError(clean((done.stderr or done.error or "gh failed").strip().splitlines()[0] if (done.stderr or done.error) else "GitHub did not answer in time")[:300])
    return done.stdout


def project(ctx: Any, root: Path) -> list[str]:
    """`--repo` for the project that the branch belongs to. Left to itself, `gh` asks the one a copy was made from."""
    branch = (git(ctx, root, "branch", "--show-current") or "").strip()
    remote = (git(ctx, root, "config", f"branch.{branch}.remote") or "").strip() if branch else ""
    address = (git(ctx, root, "remote", "get-url", remote or "origin") or "").strip()
    found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", address)
    return ["--repo", found[1]] if found else []


def _rows(text: str) -> list[dict[str, Any]]:
    try:
        rows = json.loads(text)
    except ValueError as exc:
        raise ForgeError("GitHub answered something else than a list") from exc
    if not isinstance(rows, list):
        raise ForgeError("GitHub answered something else than a list")
    return rows


# ---------------------------------------------------------------------------
# checks


def first_error(log: str) -> dict[str, Any] | None:
    """The job, the step and the lines where it first went wrong."""
    rows = [each.split("\t", 2) for each in log.splitlines()]
    rows = [(job, step, clean(re.sub(r"\x1b\[[0-9;]*m|^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?", "", text)).rstrip()) for job, step, text in (each for each in rows if len(each) == 3)]
    at = next((index for index, (_job, _step, text) in enumerate(rows) if WRONG.search(text) and not DULL.search(text)), None)
    if at is None:
        at = len(rows) - 1 if rows else None
    if at is None:
        return None
    job, step, _text = rows[at]
    return {"job": job, "step": step, "lines": [redact_secrets(text)[0][:240] for one, _step, text in rows[at: at + 8] if one == job and text]}


def checks(ctx: Any, root: Path, branch: str | None = None) -> dict[str, Any]:
    """The newest run of each workflow on the branch, and for a red one: where, since which commits, and whether it wavers."""
    branch = branch or (git(ctx, root, "branch", "--show-current") or "").strip()
    if not branch or branch.startswith("-"):
        raise ForgeError("say which branch: --branch NAME")
    place = project(ctx, root)
    runs = _rows(ask(ctx, root, "run", "list", *place, "--branch", branch, "--limit", "60", "--json", "databaseId,workflowName,status,conclusion,headSha,displayTitle,createdAt,attempt,url"))
    out: dict[str, Any] = {"project": place[-1] if place else root.name, "branch": branch, "workflows": []}
    for name in dict.fromkeys(str(each["workflowName"]) for each in runs):
        mine = sorted((each for each in runs if each["workflowName"] == name), key=lambda each: each["createdAt"], reverse=True)
        done = [each for each in mine if each["status"] == "completed" and each["conclusion"] in (*RED, "success")]
        row: dict[str, Any] = {"name": name, "running": mine[0]["status"] != "completed", "state": done[0]["conclusion"] if done else mine[0]["conclusion"] or mine[0]["status"], "at": mine[0]["createdAt"]}
        # The same commit both red and green: it is the test that wavers, not the code.
        seen: dict[str, set[bool]] = {}
        for each in done:
            seen.setdefault(each["headSha"], set()).add(each["conclusion"] == "success")
        row["wavers"] = sum(len(both) == 2 for both in seen.values()) + sum(1 for each in done if each["conclusion"] == "success" and int(each.get("attempt") or 1) > 1)
        if done and done[0]["conclusion"] in RED:
            row["url"] = done[0]["url"]
            good = next((each for each in done if each["conclusion"] == "success"), None)
            first = done[(done.index(good) if good else len(done)) - 1]
            row["red_since"] = {"commit": first["headSha"][:9], "at": first["createdAt"], "title": first["displayTitle"]}
            between = git(ctx, root, "log", "--format=%h %an: %s", "--max-count=10", f"{good['headSha']}..{first['headSha']}") if good and all(re.fullmatch(r"[0-9a-f]{40}", each["headSha"]) for each in (good, first)) else None
            row["suspects"] = [clean(each)[:200] for each in (between or "").splitlines()]
            try:
                row["error"] = first_error(ask(ctx, root, "run", "view", str(int(done[0]["databaseId"])), *place, "--log-failed", timeout_s=120.0))
            except ForgeError as exc:
                row["error"], row["no_log"] = None, str(exc)
            row["solved_before"] = solved_before(ctx, "\n".join(row["error"]["lines"])) if row["error"] else []
        out["workflows"].append(row)
    return out


def check_lines(output: dict[str, Any]) -> list[str]:
    lines = []
    for each in output["workflows"]:
        red = each["state"] in RED
        lines.append(f"{'RED ' if red else 'ok  ' if each['state'] == 'success' else '-   '}{each['name']}: {each['state'].replace('_', ' ')}" + (", another run is on" if each["running"] else "")
                     + (f", wavers: {each['wavers']} times red and green on the same commit" if each["wavers"] else ""))
        if not red:
            continue
        since = each["red_since"]
        lines.append(f"  red since {since['commit']}, {datetime.fromisoformat(since['at']).astimezone():%-d %b %H:%M}: {since['title']}")
        if each["error"]:
            lines += [f"  {each['error']['job']} / {each['error']['step']}", *(f"    {line}" for line in each["error"]["lines"])]
        elif each.get("no_log"):
            lines.append(f"  no log: {each['no_log']}")
        if each["suspects"]:
            lines += ["  came in since it was last green:", *(f"    {line}" for line in each["suspects"])]
        lines += [f"  solved before as #{one['id']} {one['title']}: {one['fix']}" for one in each["solved_before"][:1]]
        lines.append(f"  {each['url']}")
    return lines or [f"GitHub has no runs for {output['branch']} of {output['project']}."]


# ---------------------------------------------------------------------------
# pull requests


def _green(rollup: Any) -> bool | None:
    """True, False, or None while something runs or there are no checks."""
    states = [str(each.get("conclusion") or each.get("state") or "") for each in rollup or []]
    if any(each in ("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE") for each in states):
        return False
    return True if states and all(each in ("SUCCESS", "NEUTRAL", "SKIPPED") for each in states) else None


def pulls(ctx: Any, roots: list[Path], today: date) -> dict[str, Any]:
    """Open pull requests by what they wait for."""
    groups: dict[str, list[dict[str, Any]]] = {"yours to review": [], "changes wanted": [], "checks are red": [], "ready to merge": [], "waiting for a review": [], "drafts": [], "of others": []}
    problems, me = [], None
    for root in roots:
        try:
            me = me or ask(ctx, root, "api", "user", "--jq", ".login").strip()
            rows = _rows(ask(ctx, root, "pr", "list", *project(ctx, root), "--limit", "100", "--json", "number,title,author,isDraft,reviewDecision,reviewRequests,statusCheckRollup,mergeable,updatedAt,url"))
        except ForgeError as exc:
            problems.append(f"{root.name}: {exc}")
            continue
        for each in rows:
            mine, green = (each.get("author") or {}).get("login") == me, _green(each.get("statusCheckRollup"))
            old = (today - datetime.fromisoformat(each["updatedAt"]).astimezone().date()).days
            asked = any(one.get("login") == me for one in each.get("reviewRequests") or [])
            group = "yours to review" if asked and not mine else "of others" if not mine else "drafts" if each["isDraft"] else "changes wanted" if each["reviewDecision"] == "CHANGES_REQUESTED" \
                else "checks are red" if green is False else "ready to merge" if each["reviewDecision"] in ("APPROVED", "") and green and each["mergeable"] == "MERGEABLE" else "waiting for a review"
            groups[group].append({"repo": root.name, "number": int(each["number"]), "title": clean(str(each["title"]))[:160], "days": old, "conflict": each["mergeable"] == "CONFLICTING", "url": each["url"]})
    return {"groups": {name: sorted(rows, key=lambda each: -each["days"]) for name, rows in groups.items() if rows}, "problems": problems}


def pull_lines(output: dict[str, Any]) -> list[str]:
    lines = []
    for name, rows in output["groups"].items():
        lines += [f"{name[0].upper()}{name[1:]}:", *(f"- {each['repo']} #{each['number']} {each['title']}" + (", conflicts" if each["conflict"] else "") + (f", quiet for {each['days']} days" if each["days"] >= STALE else "")
                                                     for each in rows[:15])]
    return [*(lines or ["No pull request is open."] if not output["problems"] or lines else []), *(f"- could not ask: {each}" for each in output["problems"])]


# ---------------------------------------------------------------------------
# an incident


def incident(app: Any, title: str, target: Path, *, hours: float = 2.0, units: list[str] | None = None, now: datetime | None = None) -> dict[str, Any]:
    """A page with what happened around now, in order, and the questions a report has to answer."""
    ctx, now = app.executor.context(), now or datetime.now(timezone.utc)
    begin = now - timedelta(hours=hours)
    if target.exists():
        raise ForgeError(f"{target} is already there")
    for each in units or []:
        if not re.fullmatch(r"[A-Za-z0-9][\w@:.\\-]{0,120}", each):
            raise ForgeError(f"{each!r} is not the name of a service")
    found: list[tuple[datetime, str, str]] = []
    since = f"@{int(begin.timestamp())}"
    for own in ([], ["--user"]):
        # Named services with all they say from warnings on; else errors of everything.
        wanted = [argument for each in units for argument in ("--unit", each)] if units else []
        done = run_process(["journalctl", *own, "--since", since, "--until", f"@{int(now.timestamp())}", "--priority", "warning" if units else "err", "--output", "json", "--no-pager", "--lines", "400", *wanted],
                           env=dict(ctx.env), timeout_s=30.0, max_output_chars=4_000_000)
        for row in (done.stdout or "").splitlines():
            try:
                entry = json.loads(row)
                message, stamp = entry["MESSAGE"], datetime.fromtimestamp(int(entry["__REALTIME_TIMESTAMP"]) / 1e6, timezone.utc)
            except (ValueError, KeyError, TypeError):
                continue
            if isinstance(message, str):
                found.append((stamp, str(entry.get("_SYSTEMD_USER_UNIT") or entry.get("_SYSTEMD_UNIT") or entry.get("SYSLOG_IDENTIFIER") or "log"), message.splitlines()[0] if message.strip() else ""))
    for item in ctx.records.list("repo"):
        try:
            root, _known = find_repo(ctx, item["title"])
        except (RecordError, ValueError, RuntimeError):
            continue
        for row in (git(ctx, root, "log", "--all", f"--since={begin.isoformat()}", "--format=%cI%x09%h %an: %s", "--max-count=50") or "").splitlines():
            stamp, _, what = row.partition("\t")
            found.append((datetime.fromisoformat(stamp), f"commit in {item['title']}", what))
    for row in app.db.conn.execute("SELECT ts, title, body FROM notifications WHERE ts >= ?", (begin.isoformat(),)):
        found.append((datetime.fromisoformat(row["ts"]), "Sakura", f"{row['title']}: {row['body']}"))
    # The same line again and again is one line with a count.
    rows: list[list[Any]] = []
    seen: dict[tuple[str, str], list[Any]] = {}
    for stamp, where, what in sorted(found, key=lambda each: each[0]):
        what = redact_secrets(clean(" ".join(what.split())))[0][:300]
        key = (where, re.sub(r"\d+", "0", what))
        if key in seen:
            seen[key][3] += 1
        else:
            seen[key] = [stamp, where, what, 1]
            rows.append(seen[key])
    lines = [f"- {stamp.astimezone():%H:%M:%S}  {where}: {what}" + (f"  (and {count - 1} more like it)" if count > 1 else "") for stamp, where, what, count in rows[:200]]
    deployed = [f"- {entry['on_date']} {item['title']}" + (f": {entry['note']}" if entry["note"] else "") for item in ctx.records.list("deploy") for entry in ctx.records.log_of(item["id"])
                if entry["on_date"] >= (begin - timedelta(days=2)).astimezone().date().isoformat()]
    page = [f"# {title}", "", f"Written {now.astimezone():%Y-%m-%d %H:%M}, about the {hours:g} hours before. Machine-made timeline; please correct it.", "",
            "## Now", "", "- What is broken, and for whom:", "- What was tried:", "- Who knows:", "", "## Timeline", "", *(lines or ["Nothing was logged as an error."]), "",
            *(["## Deployed in the days before", "", *deployed, ""] if deployed else []),
            "## Afterwards", "", "- When it began, when it was noticed, when it was over:", "- What caused it:", "- What helped:", "- What would have shown it earlier:", "- What will change, who does it, until when:", ""]
    write_private_text(target, "\n".join(page))
    return {"file": str(target), "entries": len(rows), "written_at": utc_now()}
