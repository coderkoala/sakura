"""Tasks that wait for a place or for somebody's answer, and come back by themselves. And a release made on this computer."""

import re
import socket
from datetime import datetime, timezone
from typing import Any

from .feeds import _get, _set
from .proc import run_process
from .records import RecordError
from .repos import find_repo, git, main_branch, release_notes

HERE = "focus.here"


def places(ctx: Any) -> set[str]:
    """Where this is: the name of the computer and of the networks it is on."""
    from .machine import _ask

    said = _ask(ctx, "nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active") or ""
    return {socket.gethostname().lower(), *(row.rsplit(":", 1)[0].replace("\\:", ":").lower() for row in said.splitlines() if row.endswith(("wireless", "ethernet")))}


def elsewhere(ctx: Any, tasks: list[dict[str, Any]]) -> set[int]:
    """The tasks that can only be done somewhere else. The network is looked at only when a task asks for it."""
    bound = {each["id"]: str(each["fields"]["only"]).lower() for each in tasks if each["fields"].get("only")}
    if not bound:
        return set()
    here = places(ctx)
    return {number for number, place in bound.items() if place not in here}


def come_back(app: Any, now: datetime | None = None) -> list[str]:
    """What the worker tells: tasks for the place just reached, and tasks whose answer came by mail."""
    moment, told = now or datetime.now(timezone.utc), []
    tasks = app.records.list("task")
    bound = [each for each in tasks if each["fields"].get("only")]
    before = set(_get(app.db, HERE, []))
    if bound:
        here = places(app.executor.context())
        for place in sorted(here - before):
            names = [each["title"] for each in bound if str(each["fields"]["only"]).lower() == place]
            if names:
                told.append(f"You are at {place}: {', '.join(names)}")
        if here != before:
            _set(app.db, HERE, sorted(here))
    elif before:
        _set(app.db, HERE, None)
    waits = [each for each in tasks if each["fields"].get("waiting")]
    if waits:
        mails = [each for each in app.mail.list(limit=200) if each["mailbox"] != "sent"]
        people = app.contacts.export_data()
        for task in waits:
            words = str(task["fields"]["waiting"]).lower()
            known = [each for each in people if words in (each["name"].lower(), *(alias.lower() for alias in each["aliases"]), *(mail.lower() for mail in each["emails"]))]
            addresses = {mail.lower() for each in known for mail in each["emails"]} | ({words} if "@" in words else set())
            since = datetime.fromisoformat(task["updated_at"])
            came = next((each for each in mails if str(each["from_email"]).lower() in addresses and since < datetime.fromisoformat(str(each["received_at"]).replace("Z", "+00:00")) <= moment), None)
            if came:
                app.records.edit(task["id"], fields={"waiting": ""})
                told.append(f"{task['title']}: {came['from_name'] or came['from_email']} wrote ({came['subject'][:80]}), so it is among your tasks again")
    for each in told:
        app.jobs.announce("Back again", each)
    return told


# ---------------------------------------------------------------------------
# a release

FILES = (("pyproject.toml", r'(?m)^(version\s*=\s*")([^"\n]+)(")'), ("package.json", r'(?m)^(\s{0,4}"version"\s*:\s*")([^"\n]+)(")'), ("Cargo.toml", r'(?m)^(version\s*=\s*")([^"\n]+)(")'), ("VERSION", r"\A()(\S+)(\s*)\Z"))


def next_version(old: str, asked: str) -> str:
    if asked in ("major", "minor", "patch"):
        match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", old)
        if not match:
            raise RecordError(f"I cannot count on from {old or 'no version'}. Say the version itself, such as 1.2.0")
        numbers = [int(each) for each in match.groups()]
        at = ("major", "minor", "patch").index(asked)
        return ".".join(str(each) for each in [*numbers[:at], numbers[at] + 1, *([0] * (2 - at))])
    if not re.fullmatch(r"v?\d+\.\d+\.\d+(?:[-+.][0-9A-Za-z.-]{1,40})?", asked):
        raise RecordError("say the version as 1.2.0, or major, minor, patch")
    return asked.removeprefix("v")


def _without_password(address: str) -> str:
    return re.sub(r"(://)[^/@]+@", r"\1", address)


def _upstream(ctx: Any, root: Any, branch: str) -> tuple[str, str]:
    """The server and the branch there that this branch belongs to, or nothing."""
    remote = (git(ctx, root, "config", f"branch.{branch}.remote") or "").strip() if branch else ""
    target = (git(ctx, root, "config", f"branch.{branch}.merge") or "").strip().removeprefix("refs/heads/") if branch else ""
    return (remote, target) if remote and target and remote != "." else ("", "")


def release(ctx: Any, repo: str | None, asked: str, *, yes: bool = False, push: bool = False) -> dict[str, Any]:
    """The version in the project's files, one commit and a tag with the notes. It is only pushed when the owner says so in the command."""
    root, known = find_repo(ctx, repo)
    notes = release_notes(ctx, root)
    branch = (git(ctx, root, "branch", "--show-current") or "").strip()
    found = []
    for name, pattern in FILES:
        path = root / name
        if path.is_file() and not path.is_symlink() and (match := re.search(pattern, text := path.read_text(encoding="utf-8"))):
            found.append((path, text, match))
    old = found[0][2][2] if found else notes["since"].removeprefix("v")
    new = next_version(old, asked)
    tag = f"v{new}" if not notes["since"] or notes["since"].startswith("v") else new
    main = main_branch(ctx, root, known)
    problems = [f"{root.name} is on {branch or 'no branch'}, not on {main}"] if branch != main else []
    problems += ["there are changes that are not committed"] if not notes["clean"] else []
    problems += [f"nothing was committed since {notes['since']}"] if notes["since"] and not notes["count"] else []
    problems += [f"the tag {tag} is there already"] if git(ctx, root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}") else []
    remote, target = _upstream(ctx, root, branch) if push else ("", "")
    problems += [f"{branch or 'this'} has no branch on a server to push to: git push -u origin {branch or 'BRANCH'}"] if push and not target else []
    out = {"repo": str(root), "to": f"{_without_password((git(ctx, root, 'remote', 'get-url', '--push', remote) or '').strip())} {target}" if target else None, "pushed": False, "old": old, "new": new, "tag": tag, "files": [path.name for path, _, _ in found], "problems": problems, "notes": notes, "made": False}
    if not yes:
        return out
    if problems:
        raise RecordError("; ".join(problems))
    text = "\n".join([f"{root.name} {new}", "", *(line for title, rows in notes["groups"].items() for line in (f"{title}:", *(f"- {row}" for row in rows), ""))]).strip() + "\n"

    def do(*argv: str) -> None:
        # The owner's own hooks run here, as they would by hand.
        done = run_process(["git", "-C", str(root), *argv], timeout_s=300.0, env={**ctx.env, "GIT_TERMINAL_PROMPT": "0"})
        if done.returncode != 0:
            raise RecordError((done.stderr or done.error or done.stdout or "git failed").strip()[-400:])

    before = (git(ctx, root, "rev-parse", "HEAD") or "").strip()
    changed = [(path, old_text, old_text[: match.start(2)] + new + old_text[match.end(2):]) for path, old_text, match in found if match[2] != new]
    try:
        for path, _, new_text in changed:
            path.write_text(new_text, encoding="utf-8")
        if changed:
            do("commit", "-m", f"Release {new}", "--", *(path.name for path, _, _ in changed))
        do("tag", "-a", tag, "-m", text, "--cleanup=verbatim")
    except (RecordError, OSError) as exc:
        if (git(ctx, root, "rev-parse", "HEAD") or "").strip() == before:
            for path, old_text, _ in changed:
                path.write_text(old_text, encoding="utf-8")
            if changed:
                git(ctx, root, "reset", "-q", "--", *(path.name for path, _, _ in changed))
            raise RecordError(f"no release was made, and the files are as before: {exc}") from exc
        raise RecordError(f"the commit is there, the tag is not: {exc}") from exc
    if (git(ctx, root, "rev-parse", f"{tag}^{{commit}}") or "x").strip() != (git(ctx, root, "rev-parse", "HEAD") or "").strip():
        raise RecordError(f"the tag {tag} is not where it should be")
    if push:
        try:
            # Both or none, and never with force: when somebody else pushed meanwhile, the server refuses.
            do("push", "--atomic", remote, f"HEAD:refs/heads/{target}", f"refs/tags/{tag}")
        except RecordError as exc:
            raise RecordError(f"the release is made here, but it was not pushed: {exc}\nTo try again: git -C {root} push --atomic {remote} HEAD:{target} {tag}") from exc
        there = dict(reversed(row.split("\t")) for row in (git(ctx, root, "ls-remote", remote, f"refs/heads/{target}", f"refs/tags/{tag}^{{}}") or "").splitlines())
        here = (git(ctx, root, "rev-parse", "HEAD") or "").strip()
        if there != {f"refs/heads/{target}": here, f"refs/tags/{tag}^{{}}": here}:
            raise RecordError("it was pushed, but the server does not show this commit and this tag")
    return {**out, "made": True, "pushed": push}
