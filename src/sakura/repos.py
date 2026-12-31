"""The owner's repositories: how they stand, a week of work, notes for a release, what to look at before a review, a page to hand over,
branches that are done, and errors that were solved before.

Git runs with fixed arguments and never over the network, so "behind" means behind what was fetched last. What changes something asks
first, for exactly that: a commit, taking the last one back, and deleting branches whose commits are all in the main branch.
"""

import hashlib
import json
import os
import re
import shutil
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, check_sensitive_path, is_sensitive_path, resolve_path
from .checkups import _git
from .contacts import city_today
from .plural import many
from .proc import run_process
from .privacy import redact_secrets
from .records import RecordError
from .terminal import clean
from .verify import VerificationResult

PLACES = ("code", "Code", "projects", "Projects", "src", "dev", "git", "repos", "work", "Documents")  # where people keep code
STALE_DAYS = 60
MOST_REPOS, MOST_SHOWN = 40, 12_000
MOST_READ = 4 * 1024 * 1024  # of changes, before a commit
LASTING = {"main", "master", "develop", "dev", "trunk", "staging", "production", "gh-pages"}  # never listed as finished
MARK = re.compile(r"\b(?:TODO|FIXME|XXX)\b")
KINDS_OF_CHANGE = (("feat", "New"), ("fix", "Fixed"), ("perf", "Faster"), ("docs", "Documentation"))


def git(ctx: Any, root: Path, *args: str, most: int = 65536) -> str | None:
    return plain_git(root, ctx.env, *args, most=most, cancel=ctx.cancel_token)


def plain_git(root: Path, env: dict[str, str], *args: str, most: int = 65536, cancel: Any = None) -> str | None:
    # A repository may name programs to run in its configuration. None of them is wanted for looking.
    env = {**env, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    code, out, _ = _git(root, env, cancel, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "log.showSignature=false", *args, timeout_s=15.0, most=most)
    return out if code == 0 else None


def _lines(text: str | None) -> list[str]:
    return [line for line in (text or "").splitlines() if line.strip()]


def find_repo(ctx: Any, what: str | None) -> tuple[Path, dict[str, Any] | None]:
    """A repository by the title of its record, by its folder, or the one the user is in."""
    known = None
    if what:
        known = next((item for item in ctx.records.list("repo") if item["title"].lower() == what.lower()), None)
    root = resolve_path(known["fields"]["path"] if known else what or ".", ctx.cwd)
    if what and not known and not root.is_dir() and re.fullmatch(r"[\w.-]+", what):
        there = by_name(what)
        if len(there) > 1:
            raise RecordError(f"there are several called {what}: {', '.join(map(str, there))}. Give the folder")
        root = there[0] if there else root
    check_sensitive_path(root)
    top = git(ctx, root, "rev-parse", "--show-toplevel") if root.is_dir() else None
    if not top:
        raise RecordError(f"{what or root} is not a git repository. To name one: sakura records add repo NAME path=FOLDER")
    return Path(top.strip()), known


def by_name(name: str) -> list[Path]:
    """Repositories with this folder name, right in the home folder or in one of the folders where people keep code. So "the tests of atlas" works before anybody named it."""
    places = [Path.home(), *(Path.home() / each for each in PLACES)]
    found = {}
    for place in places:
        try:
            found.update({each.resolve(): each for each in place.iterdir() if each.name.lower() == name.lower() and (each / ".git").exists()})
        except OSError:
            continue
    return list(found.values())


def main_branch(ctx: Any, root: Path, known: dict[str, Any] | None = None) -> str:
    names = [known["fields"]["main"]] if known and known["fields"].get("main") else ["main", "master"]
    for name in names:
        if not name.startswith("-") and git(ctx, root, "show-ref", "--verify", f"refs/heads/{name}") is not None:
            return name
    raise RecordError(f"{root.name} has no branch {' or '.join(names)}. To say which it is: sakura records edit NAME main=BRANCH")


def card(ctx: Any, root: Path) -> dict[str, Any]:
    status = _lines(git(ctx, root, "status", "--porcelain=v1", "--branch"))
    header = status[0][3:] if status and status[0].startswith("## ") else ""
    ahead, behind = (int(found[1]) if (found := re.search(rf"\[.*{word} (\d+)", header)) else 0 for word in ("ahead", "behind"))
    branch = (git(ctx, root, "branch", "--show-current") or "").strip()
    last = (git(ctx, root, "log", "-1", "--format=%cs%x09%s") or "").strip().partition("\t")
    old = (datetime.now().astimezone() - timedelta(days=STALE_DAYS)).timestamp()
    stale = [name for name, _, when in (line.partition("\t") for line in _lines(git(ctx, root, "for-each-ref", "refs/heads", "--format=%(refname:short)%09%(committerdate:unix)")))
             if when.isdigit() and int(when) < old and name != branch]
    marks = [line for line in _lines(git(ctx, root, "grep", "-IcE", r"\b(TODO|FIXME|XXX)\b")) if line.rpartition(":")[2].isdigit()]
    return {"name": root.name, "path": str(root), "branch": branch or "no branch", "upstream": "..." in header, "ahead": ahead, "behind": behind, "changed": len(status) - bool(header),
            "last_day": last[0], "last": last[2], "stale": stale, "todos": sum(int(line.rpartition(":")[2]) for line in marks),
            "stashes": len(_lines(git(ctx, root, "stash", "list")))}


def overview(ctx: Any) -> dict[str, Any]:
    cards, missing = [], []
    for item in ctx.records.list("repo"):
        try:
            root, _ = find_repo(ctx, item["title"])
            cards.append({**card(ctx, root), "name": item["title"]})
        except (RecordError, CapabilityError):
            missing.append(item["title"])
    return {"repos": cards, "missing": missing}


def _mine(ctx: Any, root: Path, first: date, last: date, most: int = 65536) -> list[str]:
    email = (git(ctx, root, "config", "user.email") or "").strip()
    if not email:
        return []
    return _lines(git(ctx, root, "log", "--all", "--no-merges", "--fixed-strings", f"--author=<{email}>", f"--since={first}T00:00:00", f"--until={last}T23:59:59", "--format=%h%x09%cs%x09%s", most=most))


def code_folders(cwd: Any) -> list[Path]:
    """Where a repository may lie: here, at home, and in the folders people keep code in. The tests put something else in its place."""
    found = [Path(cwd), *Path(cwd).parents] if cwd else []
    for place in [Path.home(), *(Path.home() / each for each in PLACES)]:
        try:
            found += sorted(place.iterdir())
        except OSError:
            continue
    return found


def worked_in(ctx: Any, first: date) -> list[tuple[str, Path]]:
    """The named repositories, and those that lie where people keep code and in which something happened since that day. Nobody names each of them first."""
    found: dict[Path, str] = {}
    for item in ctx.records.list("repo") if getattr(ctx, "records", None) is not None else []:
        try:
            found.setdefault(find_repo(ctx, item["title"])[0].resolve(), item["title"])
        except (RecordError, CapabilityError):
            continue
    since = datetime.combine(first, datetime.min.time()).timestamp()
    for place in code_folders(getattr(ctx, "cwd", None)):
        try:
            if place.resolve() not in found and (place / ".git" / "logs" / "HEAD").stat().st_mtime >= since and not is_sensitive_path(place):
                found[place.resolve()] = place.name
        except OSError:
            continue
    return [(name, root) for root, name in list(found.items())[:MOST_REPOS]]


def look(ctx: Any, root: Path, words: str = "") -> dict[str, Any]:
    """What is not committed yet, or the lines with these words. Files that hold secrets are only named."""
    hidden: list[str] = []
    if words:
        alternatives = [each.strip() for each in words.split(",") if each.strip()]
        rows = []
        for line in _lines(git(ctx, root, "grep", "-nIiF", "--untracked", "--full-name", *(part for each in alternatives for part in ("-e", each)), "--", ":/", most=WHOLE)):
            name = line.split(":", 1)[0]
            if is_sensitive_path(root / name):
                hidden.append(name)
            else:
                rows.append(redact_secrets(clean(line))[0][:200])
        return {"name": root.name, "words": ", ".join(alternatives), "count": len(rows), "lines": rows[:60], "not_shown": sorted(set(hidden))}
    new = _lines(git(ctx, root, "ls-files", "--others", "--exclude-standard", "--full-name", "--", ":/"))
    against = ["HEAD"] if git(ctx, root, "rev-parse", "--verify", "-q", "HEAD") else ["--cached"]
    kept = []
    for part in re.split(r"(?m)^(?=diff --git )", git(ctx, root, "diff", "--no-ext-diff", "--no-textconv", "--no-color", *against, "--", most=WHOLE) or ""):
        name = found[1] if (found := re.match(r"diff --git a/.* b/(.*)", part)) else ""
        if name and is_sensitive_path(root / name):
            hidden.append(name)
        elif part.strip():
            kept.append(part)
    text = redact_secrets(clean("".join(kept)))[0]
    return {"name": root.name, "changes": text[:MOST_SHOWN], "cut": len(text) > MOST_SHOWN, "new_files": new[:40], "not_shown": hidden}


def look_lines(output: dict[str, Any]) -> list[str]:
    hidden = [f"Not shown, because it may hold secrets: {', '.join(output['not_shown'])}"] if output["not_shown"] else []
    if "lines" in output:
        head = f"{output['count']} line{'s' if output['count'] != 1 else ''} with {output['words']} in {output['name']}"
        return [f"{head}:" if output["lines"] else f"{head}.", *(f"- {each}" for each in output["lines"]), *([f"and {output['count'] - len(output['lines'])} more"] if output["count"] > len(output["lines"]) else []), *hidden]
    new = [f"New files: {', '.join(output['new_files'])}"] if output["new_files"] else []
    return [*output["changes"].splitlines(), *(["It goes on."] if output["cut"] else []), *new, *hidden] or [f"Nothing is uncommitted in {output['name']}."]


def commits_on(ctx: Any, day: date) -> list[dict[str, str]]:
    """The owner's commits of one day."""
    found, seen = [], set()
    for name, root in worked_in(ctx, day):
        found += [{"repo": name, **dict(zip(("id", "day", "subject"), line.split("\t", 2)))} for line in reversed(_mine(ctx, root, day, day)) if line not in seen and not seen.add(line)]  # two folders may hold the same repository
    return found


def counted(ctx: Any, first: date, last: date) -> dict[str, Any]:
    """How many commits of the owner in which repository, and the day with the most. One that lies in several folders counts once."""
    seen: set[str] = set()
    repos: dict[str, int] = {}
    days: Counter[str] = Counter()
    for name, root in worked_in(ctx, first):
        new = [line for line in _mine(ctx, root, first, last, WHOLE) if line not in seen and not seen.add(line)]
        if new:
            repos[name] = repos.get(name, 0) + len(new)
            days.update(line.split("\t", 2)[1] for line in new)
    return {"commits": sum(repos.values()), "repos": sorted(repos, key=lambda name: -repos[name]), "most": days.most_common(1)[0] if days else None}


def week(ctx: Any, today: date, days: int) -> dict[str, Any]:
    first, repos, seen = today - timedelta(days=days - 1), [], set()
    for name, root in worked_in(ctx, first):
        commits = [dict(zip(("id", "day", "subject"), line.split("\t", 2))) for line in _mine(ctx, root, first, today) if line not in seen and not seen.add(line)]
        if commits:
            repos.append({"name": name, "count": len(commits), "days": len({each["day"] for each in commits}), "commits": commits[:15]})
    return {"from": first.isoformat(), "to": today.isoformat(), "named": len(ctx.records.list("repo")), "repos": sorted(repos, key=lambda each: -each["count"])}


def release_notes(ctx: Any, root: Path) -> dict[str, Any]:
    """The commits since the last tag, sorted by what they say they are, and files that ask for care."""
    tag = (git(ctx, root, "describe", "--tags", "--abbrev=0") or "").strip()
    span = [f"{tag}..HEAD"] if tag else ["HEAD"]
    commits = [line.split("\t", 1) for line in _lines(git(ctx, root, "log", "--no-merges", "--format=%h%x09%s", "-n", "500", *span, "--"))]
    groups: dict[str, list[str]] = {}
    breaking = []
    for commit, subject in ((each[0], each[1] if len(each) > 1 else "") for each in commits):
        found = re.match(r"(\w+)(?:\([^)]*\))?(!)?:\s*(.+)", subject)
        title = dict(KINDS_OF_CHANGE).get(found[1].lower(), "Other") if found else "Other"
        groups.setdefault(title, []).append(f"{found[3] if found and title != 'Other' else subject} ({commit})")
        breaking += [f"{subject} ({commit})"] if found and found[2] else []
    files = _lines(git(ctx, root, "diff", "--name-only", tag, "HEAD", "--")) if tag else []
    care = [name for name in files if re.search(r"migration|schema|lock$|lock\.json$|requirements.*\.txt$|\.env", name, re.I)]
    return {"name": root.name, "since": tag, "count": len(commits), "groups": {title: groups[title][:40] for title in (*(each[1] for each in KINDS_OF_CHANGE), "Other") if title in groups},
            "breaking": breaking, "look_at": care[:20], "clean": not _lines(git(ctx, root, "status", "--porcelain=v1"))}


WHOLE = 8_000_000  # characters of a change that are looked at

# Security rules of ruff (they come from bandit) that are seldom a false alarm. It runs here, asks no site and runs none of the code.
RISKS = "S102,S105,S106,S107,S113,S202,S301,S302,S306,S307,S321,S323,S324,S501,S502,S503,S506,S507,S602,S604,S605,S608,S609,S612,S701"
LOOKS_RISKY = (
    (r"\.(js|jsx|ts|tsx|mjs|cjs|vue|svelte)$", (
        (r"(?<![\w.])eval\(|\bnew Function\(", "runs text as code"), (r"\.(?:inner|outer)HTML\s*=(?!=)|dangerouslySetInnerHTML|document\.write\(|v-html=", "puts text into the page as HTML"),
        (r"rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED", "trusts any certificate"), (r"\bexec(?:Sync)?\(\s*(?:`[^`]*\$\{|[\"'][^\"']*[\"']\s*\+)", "puts a value into a shell command"),
        (r"\bquery\(\s*`[^`]*\$\{", "puts a value into a database query"))),
    (r"\.(sh|bash|zsh)$|(^|/)Dockerfile", (
        (r"\b(?:curl|wget)\b[^|#]*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b", "runs what a site sends"), (r"\bchmod\s+(?:-R\s+)?(?:0?777|a\+rwx)\b", "lets everybody write"), (r"\bcurl\b[^#]*\s(?:-k|--insecure)\b", "trusts any certificate"),
        (r"(?<![\w-])eval\s+[\"']?\$", "runs text as code"))),
    (r"\.go$", (
        (r"InsecureSkipVerify\s*:\s*true", "trusts any certificate"), (r"exec\.Command(?:Context)?\([^)]*\"(?:ba|z)?sh\"\s*,\s*\"-c\"\s*,(?!\s*\"[^\"]*\"\s*\))", "puts a value into a shell command"),
        (r"\.(?:Query|QueryRow|Exec)(?:Context)?\([^)]*(?:fmt\.Sprintf\(|\"\s*\+)", "puts a value into a database query"), (r"\btemplate\.(?:HTML|JS)\((?!\s*[\"`])", "puts text into the page as HTML"),
        (r"\b(?:md5|sha1)\.(?:New|Sum)\w*\(", "uses a hash that is broken for security"))),
    (r"\.rs$", (
        (r"danger_accept_invalid_(?:certs|hostnames)\(\s*true", "trusts any certificate"), (r"\bunsafe\s*(?:\{|fn\b|impl\b)", "is not checked by the compiler (unsafe)"),
        (r"\bquery(?:_as|_scalar)?(?:::<[^>]*>)?\(\s*&?format!\(", "puts a value into a database query"), (r"\.arg\(\s*&?format!\(", "puts a value into a command; mind it when that is a shell"))),
    (r"\.(java|kt|kts)$", (
        (r"\.exec\(\s*\"[^\"]*\"\s*\+", "puts a value into a shell command"), (r"\b(?:executeQuery|executeUpdate|execute|prepareStatement|createQuery|createNativeQuery|rawQuery|execSQL)\(\s*\"(?:[^\"]*\"\s*\+|[^\"]*\$\{?\w)", "puts a value into a database query"),
        (r"\bnew\s+ObjectInputStream\(|\bObjectInputStream\(", "builds objects from foreign data"), (r"ALLOW_ALL_HOSTNAME|NoopHostnameVerifier|checkServerTrusted\([^)]*\)\s*(?:throws \w+\s*)?\{\s*\}", "trusts any certificate"),
        (r"MessageDigest\.getInstance\(\s*\"(?:MD5|SHA-?1)\"", "uses a hash that is broken for security"))),
    (r"\.(php|phtml)$", (
        (r"(?<![\w>:$])(?<!function )eval\((?!\))", "runs text as code"), (r"(?<![\w>:$])(?<!function )(?:exec|shell_exec|system|passthru|popen|proc_open)\s*\((?!\s*\[)[^;]*\$", "puts a value into a shell command"),
        # Only text that is SQL: `Model::query()->find($id)` and `$request->query("{$side}_code")` are none.
        (r"(?i)(?:->|::|\b)(?:query|exec|select|insert|update|delete|statement|unprepared|prepare|mysqli_query)\s*\([^\"';]*(?:\"\s*(?:select|insert|update|delete|with)\s[^\"]*\$|(?P<q>[\"'])\s*(?:select|insert|update|delete|with)\s(?:(?!(?P=q)).)*(?P=q)\s*\.(?!\s*(?:['\"]|(?:self|static|[A-Z]\w*)::[A-Z_]+\b|(?-i:[A-Z][A-Z_]+)\b)))"
         r"|(?:DB::raw|(?:where|select|orderBy|having|groupBy)Raw)\(\s*\"[^\"]*\$", "puts a value into a database query"),
        (r"\b(?:echo|print)\b(?![^;]*(?:htmlspecialchars|htmlentities|intval|\(int\)))[^;]*\$_(?:GET|POST|REQUEST|COOKIE)\b|<\?=\s*\$_(?:GET|POST|REQUEST|COOKIE)\b|\{!!\s*(?:\$_|request\()", "puts text into the page as HTML"),
        (r"(?<![\w>:$])(?<!function )unserialize\s*\(\s*\$(?!.*allowed_classes.{0,6}=>\s*false)", "builds objects from foreign data"), (r"(?<![\w>:$])(?:include|require)(?:_once)?\b[^;]*\$_(?:GET|POST|REQUEST|COOKIE)\b", "runs a file that a visitor names"),
        (r"CURLOPT_SSL_VERIFY(?:PEER|HOST)\s*(?:,|=>)\s*(?:false|0)\b", "trusts any certificate"))),
)


def risks(ctx: Any, root: Path, names: list[str], diff: str) -> tuple[list[str], str]:
    """What is risky in the lines that are new, and what was not looked at."""
    new: dict[str, dict[int, str]] = {}
    at, number = "", 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            at = line[6:]
        elif match := re.match(r"@@ -\S+ \+(\d+)", line):
            number = int(match[1])
        elif line.startswith("+"):
            new.setdefault(at, {})[number] = line[1:]
            number += 1
    names = [name for name in names if name in new and not is_sensitive_path(root / name) and (root / name).is_file() and not (root / name).is_symlink()]
    found = [(name, row, says) for name in names for files, rules in LOOKS_RISKY if re.search(files, name) for row, text in new[name].items() for pattern, says in rules
             if re.search(pattern, text) and not re.match(r"\s*(?://|#(?!\[)|/?\*|\|\s)", text)]
    python, missing = [name for name in names if name.endswith(".py")][:300], ""
    if python:
        tool = shutil.which("ruff", path=ctx.env.get("PATH"))
        done = run_process([tool, "check", "--isolated", "--no-cache", "--exit-zero", "--output-format=json", f"--select={RISKS}", "--", *python], timeout_s=30.0, env=ctx.env, cwd=str(root), max_output_chars=5_000_000) if tool else None
        try:
            for each in json.loads(done.stdout if done and done.returncode == 0 else ""):
                name, row = str(Path(each["filename"]).relative_to(root)), each["location"]["row"]
                if any(line in new.get(name, {}) for line in range(row, each["end_location"]["row"] + 1)):
                    found.append((name, row, str(each["message"])))
        except (ValueError, KeyError, TypeError):
            missing = "Python was not looked at for risks: " + ("ruff gave no answer" if tool else "ruff is not installed (uv tool install ruff)")
    return [f"{name}:{row} {says}" for name, row, says in sorted(set(found))][:30], missing


def review_prep(ctx: Any, root: Path, known: dict[str, Any] | None) -> dict[str, Any]:
    main = main_branch(ctx, root, known)
    base = (git(ctx, root, "merge-base", main, "HEAD") or "").strip()
    if not base:
        raise RecordError(f"this branch shares nothing with {main}")
    files, added = [], 0
    for line in _lines(git(ctx, root, "diff", "--no-ext-diff", "--no-textconv", "--numstat", base, "--", most=WHOLE)):
        if line.count("\t") != 2:  # where a very long list was cut
            continue
        plus, minus, name = line.split("\t", 2)
        files.append({"path": name, "added": int(plus) if plus.isdigit() else 0, "removed": int(minus) if minus.isdigit() else 0})
        added += files[-1]["added"]
    names = [each["path"] for each in files]
    tests = [name for name in names if re.search(r"(^|/)(tests?|spec|__tests__)(/|$)|(^|/)test_|[._-](test|spec)\.", name)]
    code = [name for name in names if name not in tests and re.search(r"\.(py|js|ts|tsx|jsx|go|rs|java|kt|c|cc|cpp|rb|php|sh)$", name)]
    said = " ".join(tests).lower()
    diff = git(ctx, root, "diff", "--no-ext-diff", "--no-textconv", "--unified=0", base, "--", most=WHOLE) or ""
    cut = "...[truncated]\n" in diff or diff.endswith("...[truncated]")
    notes, at = [], ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            at = line[6:]
        elif line.startswith("+") and not is_sensitive_path(root / at):
            if MARK.search(line):
                notes.append(f"{at}: {line[1:].strip()[:120]}")
            elif re.search(r"<<<<<<<|>>>>>>>|\bbreakpoint\(\)|\bdebugger\b|console\.log\(|\bpdb\b", line):
                notes.append(f"{at}: left over? {line[1:].strip()[:100]}")
    risky, unseen = risks(ctx, root, code, diff)
    if cut:
        unseen = ". ".join(each for each in (unseen, "The change is too large to look at all of it: the risks and notes are from its first part only") if each)
    return {"name": root.name, "branch": (git(ctx, root, "branch", "--show-current") or "").strip(), "against": main, "risks": risky, "not_looked_at": unseen, "files": len(files), "added": added,
            "removed": sum(each["removed"] for each in files), "biggest": sorted(files, key=lambda each: -(each["added"] + each["removed"]))[:8],
            "untested": [name for name in code if Path(name).stem.lower() not in said][:20], "notes": notes[:20]}


def handover(ctx: Any, root: Path, today: date) -> dict[str, Any]:
    """What somebody needs who goes on with it."""
    now, words = card(ctx, root), {root.name.lower()} | {item["title"].lower() for item in ctx.records.list("repo") if resolve_path(item["fields"]["path"], ctx.cwd) == root}

    def about(kind: str) -> list[dict[str, Any]]:
        return [item for item in ctx.records.list(kind, today=today) if str(item["fields"].get("project", "")).lower() in words]

    return {"card": now, "files": [line[3:] for line in _lines(git(ctx, root, "status", "--porcelain=v1")) if not is_sensitive_path(root / line[3:])][:20],
            "commits": _lines(git(ctx, root, "log", "-8", "--format=%cs %s")), "decisions": [f"{item['title']}: {item['fields']['why']}" for item in about("decision")],
            "tasks": [item["title"] for item in about("task")], "fixes": [f"{item['title']}: {item['fields']['fix']}" for item in about("fix")],
            "deploys": [f"{item['title']}, {item['last']['on_date'] if item['last'] else 'no date'}" for item in about("deploy")]}


def done_branches(ctx: Any, root: Path, known: dict[str, Any] | None) -> dict[str, str]:
    """Branches whose commits are all in the main branch and that no worktree has open, with the commit each points to."""
    main = main_branch(ctx, root, known)
    in_use = {line.removeprefix("branch refs/heads/") for line in _lines(git(ctx, root, "worktree", "list", "--porcelain")) if line.startswith("branch ")}
    rows = (line.split("\t", 1) for line in _lines(git(ctx, root, "for-each-ref", "refs/heads", f"--merged=refs/heads/{main}", "--format=%(refname:short)%09%(objectname)")))
    return {name: commit for name, commit in rows if name != main and name not in in_use and name not in LASTING}


def solved_before(ctx: Any, error: str) -> list[dict[str, Any]]:
    """Fixes whose error has the most words in common. Numbers, paths and addresses say nothing about an error."""
    def words(text: str) -> set[str]:
        return {word for word in re.findall(r"[a-z_]{3,}", re.sub(r"0x[0-9a-f]+|(?:/[\w.-]+)+|\d+", " ", text.lower())) if word not in {"the", "and", "for", "with", "line", "file", "error"}}
    wanted, found = words(error), []
    for item in ctx.records.list("fix"):
        known, more = words(item["fields"]["error"]), words(item["fields"]["error"] + " " + item["title"])
        share = max(len(wanted & each) / len(wanted | each) if wanted and each else 0 for each in (known, more))  # a long title is no reason to miss it
        if share >= 0.3 or (known and known <= wanted):
            found.append((share, item))
    return [{"id": item["id"], "title": item["title"], "fix": item["fields"]["fix"], "alike": round(share, 2)} for share, item in sorted(found, key=lambda each: -each[0])[:5]]


# ---------------------------------------------------------------------------
# in words


def overview_lines(output: dict[str, Any]) -> list[str]:
    lines = []
    for each in output["repos"]:
        said = [f"{each['changed']} changed" if each["changed"] else "", f"{each['ahead']} to push" if each["ahead"] else "", f"{each['behind']} behind" if each["behind"] else "",
                "" if each["upstream"] else "never pushed", f"{len(each['stale'])} old branches" if each["stale"] else "", f"{each['stashes']} stashed" if each["stashes"] else "",
                f"{each['todos']} TODO" if each["todos"] else ""]
        lines.append(f"{each['name']} on {each['branch']}: " + (", ".join(part for part in said if part) or "nothing open") + (f". Last: {each['last_day']} {each['last']}" if each["last"] else ""))
    lines += [f"{name}: its folder is not a git repository any more" for name in output["missing"]]
    return lines or ["No repository is named yet. To name one: sakura records add repo NAME path=FOLDER"]


def week_lines(output: dict[str, Any]) -> list[str]:
    lines = []
    for each in output["repos"]:
        lines += [f"{each['name']}: {each['count']} commit{'s' if each['count'] != 1 else ''}" + (f" on {each['days']} days" if each["days"] > 1 else ""), *(f"- {commit['day']} {commit['subject']}" for commit in each["commits"])]
    if not lines and not output["named"]:
        return ["You have not named a repository yet. Say: keep an eye on my repository ~/code/atlas"]
    return lines or [f"No commits of yours {'on' if output['from'] == output['to'] else 'from'} {output['from']}{'' if output['from'] == output['to'] else ' to ' + output['to']} in the repositories you named."]


def notes_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"{output['name']}: {output['count']} commits since {output['since'] or 'the beginning, there is no tag'}"]
    lines += ["Breaks something:", *(f"- {each}" for each in output["breaking"])] if output["breaking"] else []
    for title, rows in output["groups"].items():
        lines += [f"{title}:", *(f"- {row}" for row in rows)]
    lines += ["Look at before the release: " + ", ".join(output["look_at"])] if output["look_at"] else []
    return lines if output["clean"] else [*lines, "There are changes that are not committed."]


def review_lines(output: dict[str, Any]) -> list[str]:
    if not output["files"]:
        return [f"{output['branch'] or output['name']} has no changes against {output['against']}."]
    lines = [f"{output['branch']} against {output['against']}: {output['files']} files, +{output['added']} -{output['removed']}"]
    lines += [f"- {each['path']}  +{each['added']} -{each['removed']}" for each in output["biggest"]]
    lines += ["No test names these: " + ", ".join(output["untested"])] if output["untested"] else []
    lines += ["May be a security risk:", *(f"- {each}" for each in output["risks"])] if output.get("risks") else []
    lines += [output["not_looked_at"]] if output.get("not_looked_at") else []
    return lines + (["Look at:", *(f"- {each}" for each in output["notes"])] if output["notes"] else [])


def handover_lines(output: dict[str, Any]) -> list[str]:
    now = output["card"]
    lines = [f"# {now['name']}", "", f"Branch {now['branch']}, {now['ahead']} to push, {now['behind']} behind, {now['changed']} files changed."]
    for title, key in (("Not committed", "files"), ("Last commits", "commits"), ("Open tasks", "tasks"), ("Decisions", "decisions"), ("Known fixes", "fixes"), ("Deploys", "deploys")):
        lines += ["", f"## {title}", "", *(f"- {each}" for each in output[key])] if output[key] else []
    return lines


# ---------------------------------------------------------------------------
# what Sakura can do with it


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "days", "repo") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def _chosen(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[Path, dict[str, str]]:
    try:
        root, known = find_repo(ctx, args.get("repo"))
        return root, done_branches(ctx, root, known)
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc


def _tidy_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    root, branches = _chosen(ctx, args)
    if not branches:
        raise CapabilityError(f"{root.name} has no finished branches")
    return {"mutates": True, "effect": f"delete {len(branches)} local {'branch' if len(branches) == 1 else 'branches'} of {root}, already in the main branch: {', '.join(branches)}",
            "branches": [f"{name} ({commit[:9]})" for name, commit in branches.items()]}


def _tidy_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root, branches = _chosen(ctx, args)
    gone = {}
    for name, commit in branches.items():
        # Only while the branch still points to the commit that was approved.
        if git(ctx, root, "update-ref", "-d", f"refs/heads/{name}", commit) is not None:
            gone[name] = commit
    return {"path": str(root), "deleted": gone, "kept": sorted(set(branches) - set(gone))}


def _tidy_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    left = [name for name in output["deleted"] if git(ctx, Path(output["path"]), "show-ref", "--verify", f"refs/heads/{name}") is not None]
    return VerificationResult(not left and not output["kept"], "the branches are gone" if not left and not output["kept"] else f"still there: {', '.join([*left, *output['kept']])}")


def _last_commit(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    """The commit to take back, or why it stays. One that others may have is not taken back."""
    try:
        root, _ = find_repo(ctx, args.get("repo"))
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc
    branch = (git(ctx, root, "branch", "--show-current") or "").strip()
    commit, _, rest = (git(ctx, root, "log", "-1", "--format=%H%x09%P%x09%s") or "").strip().partition("\t")
    parents, _, subject = rest.partition("\t")
    if not commit:
        raise CapabilityError(f"{root.name} has no commit yet")
    if not branch:
        raise CapabilityError(f"{root.name} is on no branch right now, so there is no last commit to take back")
    folder = Path((git(ctx, root, "rev-parse", "--absolute-git-dir") or "").strip())
    if any((folder / each).exists() for each in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")):
        raise CapabilityError(f"a merge or rebase is not finished in {root.name}. Finish that first")
    if len(parents.split()) != 1:
        raise CapabilityError(f"\"{subject}\" is {'a merge' if parents else 'the first commit'}, and that is not taken back here")
    there = git(ctx, root, "for-each-ref", "--contains", commit, "--format=%(refname:short)", "refs/remotes", "refs/tags")
    if there is None:
        raise CapabilityError(f"it could not be seen whether \"{subject}\" was pushed, so it stays")
    if places := _lines(there):
        raise CapabilityError(f"\"{subject}\" is in {places[0]} already, so others may have it. A commit that reverses it is the way: git revert {commit[:9]}")
    files = _lines(git(ctx, root, "diff", "--no-ext-diff", "--name-only", parents, commit))
    return {"path": str(root), "branch": branch, "commit": commit, "before": parents, "subject": subject, "files": len(files)}


def _uncommit_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    last = _last_commit(args, ctx)
    return {"mutates": True, "effect": f"take back the last commit on {last['branch']} of {last['path']}: \"{last['subject']}\" ({last['commit'][:9]}, {last['files']} file{'' if last['files'] == 1 else 's'}). The files stay as they are"}


def _uncommit_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    last = _last_commit(args, ctx)
    # Only the branch moves, and only while it still points to the commit that was approved. Files and index are not touched.
    if git(ctx, Path(last["path"]), "update-ref", "-m", "sakura: last commit taken back", f"refs/heads/{last['branch']}", last["before"], last["commit"]) is None:
        raise CapabilityError("git did not move the branch, so the commit is still there")
    back = {"kind": "branch", "path": last["path"], "branch": last["branch"], "from": last["before"], "to": last["commit"]}
    told = {("now_at" if key == "before" else "taken_back" if key == "commit" else key): value for key, value in last.items()}
    return {**told, "to_get_it_back": "the user says: undo that, as long as nothing new was committed", "_undo": [back], "_undo_summary": f"take back the commit \"{last['subject']}\""}


def _uncommit_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    now = (git(ctx, Path(output["path"]), "rev-parse", f"refs/heads/{output['branch']}") or "").strip()
    return VerificationResult(now == output["now_at"], "the branch is at the commit before" if now == output["now_at"] else "the branch is somewhere else")


KEYS = re.compile(r"(?:^|/)(?:\.env(?:\.(?!example$|sample$|template$).+)?|id_[a-z0-9]+|.*\.(?:pem|key|p12|pfx|kdbx|age|pass)|credentials(?:\.json)?|\.netrc|secrets?\.(?:json|ya?ml|toml))$", re.I)


LEFTOVER = re.compile(r"\.(?:log|tmp|temp|bak|swp|swo|pyc|orig|rej)$|~$|(?:^|/)(?:__pycache__/|\.DS_Store$|Thumbs\.db$|nohup\.out$)", re.I)  # new files that nobody means with "commit that"


def _to_commit(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    """What a commit would hold: the files that were named, else all that changed. A file with a key stays out, and so does a password in the text."""
    try:
        root, _ = find_repo(ctx, args.get("repo"))
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc
    branch = (git(ctx, root, "branch", "--show-current") or "").strip()
    if not branch:
        raise CapabilityError(f"{root.name} is on no branch right now, so a commit could get lost")
    folder = Path((git(ctx, root, "rev-parse", "--absolute-git-dir") or "").strip())
    if any((folder / each).exists() for each in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")):
        raise CapabilityError(f"a merge or rebase is not finished in {root.name}. Finish that first")
    head = (git(ctx, root, "rev-parse", "--verify", "--quiet", "HEAD") or "").strip()
    if not head:
        raise CapabilityError(f"{root.name} has no commit yet. The first one is for the owner")
    if not all((git(ctx, root, "config", each) or "").strip() for each in ("user.name", "user.email")):
        raise CapabilityError("git does not know the owner's name and address yet: git config user.name and user.email")
    told = git(ctx, root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", most=MOST_READ)
    if told is None or len(told) >= MOST_READ:
        raise CapabilityError(f"git does not say what changed in {root.name}")
    changed = {each[3:]: each[:2] for each in told.split("\0") if len(each) > 3}
    named = []
    for each in args.get("files") or []:
        path = Path(each).expanduser()
        name = os.path.relpath(path if path.is_absolute() else root / path, root)
        if name not in changed:
            raise CapabilityError(f"{each} has not changed in {root.name}. Changed are: {', '.join(list(changed)[:20]) or 'none'}")
        named.append(name)
    files = sorted(set(named)) or sorted(name for name, how in changed.items() if how != "??" or not LEFTOVER.search(name))
    if changed and not files:
        raise CapabilityError(f"only logs and leftovers are new in {root.name}: {', '.join(sorted(changed)[:5])}. To commit them all the same, name them in `files`")
    if not files:
        raise CapabilityError(f"nothing has changed in {root.name}, so there is nothing to commit")
    if keys := [each for each in files if KEYS.search(each) or is_sensitive_path(root / each)]:
        raise CapabilityError(f"{', '.join(keys[:5])} may hold a key or password, so it is not committed here. Name the other files in `files`")
    if len(files) > 200:
        raise CapabilityError(f"{len(files)} files have changed. That is too much to look over: name those that belong together")
    prints = hashlib.sha256()
    for name in files:
        path = root / name
        data = os.readlink(path).encode() if path.is_symlink() else path.read_bytes() if path.is_file() else b"\0gone"
        if len(data) > 20 * 1024 * 1024:
            raise CapabilityError(f"{name} is larger than 20 MB. The owner commits such a file themselves")
        prints.update(f"{name}\0{len(data)}\0".encode() + data)
    new = [name for name in files if changed[name] == "??"]
    old = git(ctx, root, "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv", "HEAD", "--", *files, most=MOST_READ)
    if old is None or len(old) >= MOST_READ:
        raise CapabilityError("these changes are too large to look over, so a password in them could be missed. Name fewer files")
    diff = "\n".join([old, *("\n".join(f"+{line}" for line in _new_text(root / name).split("\n")) for name in new)])
    added = "\n".join(line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))
    if redact_secrets(added)[1]:
        raise CapabilityError("a password or key stands in these changes, so they are not committed here. The owner looks at them first")
    checks = _own_checks(ctx, root)
    for path in checks:
        prints.update(f"{path}\0".encode() + path.read_bytes())
    return {"path": str(root), "branch": branch, "head": head, "files": files, "checks": [path.name for path in checks], "new": new, "left_out": sorted(set(changed) - set(files)), "print": prints.hexdigest(), "diff": diff}


def _own_checks(ctx: CapabilityContext, root: Path) -> list[Path]:
    """The programs that this repository runs at a commit. They run here too, and the question names them."""
    told = run_process(["git", "-C", str(root), "rev-parse", "--git-path", "hooks"], timeout_s=15.0, env=dict(ctx.env), cancel_token=ctx.cancel_token)
    if told.returncode != 0:
        raise CapabilityError(f"git does not say which checks {root.name} runs at a commit")
    folder = root / told.stdout.strip()
    return [path for name in ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit") if (path := folder / name).is_file() and os.access(path, os.X_OK)]


def _new_text(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        return ""
    data = path.read_bytes()
    if b"\0" in data:
        return ""
    if len(data) > MOST_READ:
        raise CapabilityError(f"{path.name} is too long to look over. The owner commits such a file themselves")
    return data.decode("utf-8", "replace")


def _commit_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    it = _to_commit(args, ctx)
    many = len(it["files"])
    shown = clean(redact_secrets("\n".join(line for line in it["diff"].splitlines() if not line.startswith(("index ", "diff --git"))))[0])
    return {"mutates": True, "effect": f"commit {many} file{'' if many == 1 else 's'} on {it['branch']} of {it['path']}: \"{args['message'].strip().splitlines()[0]}\"", "message": args["message"].strip(),
            "files": [f"{name} (new)" if name in it["new"] else name for name in it["files"]], **({"left_out": it["left_out"][:20]} if it["left_out"] else {}), **({"runs": it["checks"]} if it["checks"] else {}),
            "diff": shown if len(shown) <= 4000 else f"{shown[:4000]}\n... and {len(shown) - 4000} more characters: git diff shows them"}


def _commit_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    it = _to_commit(args, ctx)
    root = Path(it["path"])
    if it["new"] and git(ctx, root, "--literal-pathspecs", "add", "--intent-to-add", "--", *it["new"]) is None:
        raise CapabilityError("git did not take the new files")
    # The checks of the repository run, as they would for the owner. What was staged besides stays staged and out of this commit.
    env = {**ctx.env, "GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true"}
    done = run_process(["git", "-C", str(root), "-c", "core.fsmonitor=false", "--literal-pathspecs", "commit", "--quiet", "--only", "-m", args["message"].strip(), "--", *it["files"]], timeout_s=100.0, env=env, cancel_token=ctx.cancel_token)
    if done.returncode != 0:
        if it["new"] and (git(ctx, root, "rev-parse", "HEAD") or "").strip() == it["head"]:
            git(ctx, root, "--literal-pathspecs", "reset", "--quiet", "--", *it["new"])
        why = clean(redact_secrets((done.stderr or done.stdout or done.error or "").strip())[0])[-1500:]
        raise CapabilityError(f"git refused the commit{', perhaps by its own check (' + ', '.join(it['checks']) + ')' if it['checks'] else ''}: {why or 'it does not say why'}")
    commit = (git(ctx, root, "rev-parse", "HEAD") or "").strip()
    return {"path": it["path"], "branch": it["branch"], "commit": commit, "before": it["head"], "subject": args["message"].strip().splitlines()[0], "files": it["files"], "left_out": it["left_out"][:20],
            "pushed": False, "_undo": [{"kind": "branch", "path": it["path"], "branch": it["branch"], "from": commit, "to": it["head"]}], "_undo_summary": f"commit \"{args['message'].strip().splitlines()[0]}\""}


def _commit_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    root = Path(output["path"])
    now = (git(ctx, root, "rev-parse", f"refs/heads/{output['branch']}") or "").strip()
    parent = (git(ctx, root, "rev-parse", f"{output['commit']}^") or "").strip()
    held = sorted((git(ctx, root, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", output["before"], output["commit"]) or "").strip("\0").split("\0"))
    good = now == output["commit"] != output["before"] and parent == output["before"] and held == output["files"]
    return VerificationResult(good, "the commit is there, with these files" if good else "the commit is not as it was asked for")


def _to_follow(args: dict[str, Any], ctx: CapabilityContext) -> tuple[str, Path]:
    if ctx.records is None:
        raise CapabilityError("your local records are not available here")
    try:
        root, known = find_repo(ctx, args["repo"])
    except RecordError as exc:
        raise CapabilityError(str(exc).partition(". To name one")[0]) from exc
    known = known or next((each for each in ctx.records.list("repo") if Path(each["fields"]["path"]).expanduser() == root), None)
    if known:
        raise CapabilityError(f"I keep an eye on it already, as {known['title']}. `repos.overview` says how it stands")
    return " ".join((args.get("name") or root.name).split()), root


def _follow_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    name, root = _to_follow(args, ctx)
    try:
        return {"id": ctx.records.add("repo", name, fields={"path": str(root)})["id"], "name": name, "path": str(root)}
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc


def who_wrote(ctx: Any, root: Path, words: str) -> dict[str, Any]:
    """The lines with these words, each with the commit it came with, and the commit that first brought the words."""
    lines = []
    for each in _lines(git(ctx, root, "grep", "-nIiF", "--no-textconv", "-e", words, "--", ".")):
        name, number, text = (each.split(":", 2) + ["", ""])[:3]
        if len(lines) == 5 or not number.isdecimal() or is_sensitive_path(root / name):
            continue
        told = git(ctx, root, "blame", "--porcelain", "-L", f"{number},{number}", "--", name) or ""
        facts = {key: found[1] if (found := re.search(rf"^{key} (.*)$", told, re.M)) else "" for key in ("author", "author-time", "summary")}
        lines.append({"file": name, "line": int(number), "text": redact_secrets(text.strip())[0][:200], "commit": "" if told.startswith("0" * 40) else told[:9], "who": facts["author"], "subject": facts["summary"],
                      "when": datetime.fromtimestamp(int(facts["author-time"])).strftime("%Y-%m-%d %H:%M") if facts["author-time"].isdecimal() else ""})
    first = _lines(git(ctx, root, "log", "--no-textconv", "--no-ext-diff", "--reverse", f"-S{words}", "--date=format-local:%Y-%m-%d %H:%M", "--format=%h%x09%an%x09%ad%x09%s"))[:1]
    return {"words": words, "lines": lines, "first": dict(zip(("commit", "who", "when", "subject"), first[0].split("\t", 3))) if first else {}}


def who_lines(output: dict[str, Any]) -> list[str]:
    out = [f"{each['file']}:{each['line']}  {each['text']}\n  " + (f"{each['who']}, {each['when']}: {each['subject']} ({each['commit']})" if each["commit"] else "changed and not committed yet") for each in output["lines"]]
    first = output["first"]
    return [*out, *([f"“{output['words']}” first came with {first['commit']}, by {first['who']}, {first['when']}: {first['subject']}"] if first else [])] or [f"No line has “{output['words']}”, and none ever had."]


def _branch(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if ctx.records is None:
        raise CapabilityError("your local records are not available here")
    try:
        root = find_repo(ctx, args.get("repo"))[0]
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc
    name, now = "-".join(args["name"].split()), (git(ctx, root, "branch", "--show-current") or "").strip()
    if name.startswith("-") or git(ctx, root, "check-ref-format", "--branch", name) is None:
        raise CapabilityError(f"{name!r} is no name for a branch")
    if name == now:
        raise CapabilityError(f"you are on {name} already")
    there = git(ctx, root, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}") is not None
    return {"path": str(root), "name": name, "before": now or (git(ctx, root, "rev-parse", "--short", "HEAD") or "").strip(), "new": not there, "changed": len(_lines(git(ctx, root, "status", "--porcelain")))}


def _branch_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    it = _branch(args, ctx)
    return {"mutates": True, "effect": f"{'make the branch' if it['new'] else 'go to the branch'} {it['name']} in {it['path']}{' and go to it' if it['new'] else ''}, from {it['before']}" + (f". {many(it['changed'], 'changed file')} not committed yet {'comes' if it['changed'] == 1 else 'come'} along" if it["changed"] else "")}


def _branch_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    it = _branch(args, ctx)
    # Its own hooks do not run: a branch is only another name, and a switch that would overwrite something is refused by git itself.
    done = run_process(["git", "-C", it["path"], "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "switch", "--quiet", "--no-guess", *(["-c"] if it["new"] else []), it["name"]], timeout_s=25.0, env={**ctx.env, "GIT_TERMINAL_PROMPT": "0"}, cancel_token=ctx.cancel_token)
    if done.returncode != 0:
        raise CapabilityError(f"git stayed on {it['before']}: {clean(redact_secrets((done.stderr or done.error or '').strip())[0])[-600:]}")
    return it


def repo_capabilities() -> list[Capability]:
    which = {"repo": ArgSpec("str", "a repository by its name or folder, else the one you are in", max_length=500)}

    def make(name: str, says: str, work: Any, answer: Any, args: dict[str, ArgSpec], examples: Any, phrases: tuple[str, ...]) -> Capability:
        def run(ctx: CapabilityContext, given: dict[str, Any]) -> dict[str, Any]:
            if ctx.records is None:
                raise CapabilityError("your local records are not available here")
            try:
                return work(ctx, given)
            except RecordError as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            same = run(ctx, given) == output
            return VerificationResult(same, "read again, the same" if same else "something changed meanwhile")

        return Capability(id=name, description=says, args=args, risk=frozenset({"read"}), permission="read your git repositories and records", idempotency="read-only; safe to retry",
                          rollback="none needed (read-only)", run_fn=run, verify_fn=verify, answer_fn=lambda ctx, given, output: answer(output),
                          preview_fn=lambda given, ctx: {"mutates": False, "effect": "read your git repositories and records"}, timeout_s=60.0, on_shelf=True, examples=examples,
                          phrases=phrases, log_fn=_quiet)

    return [
        make("repos.overview", "How all named git repositories stand: branch, changes, to push, old branches, TODO.", lambda ctx, given: overview(ctx), overview_lines, {},
             (("how are my repos", {}), ("show my repos", {}), ("what is not pushed", {})), ("repositories", "repos")),
        make("repos.week", "Your own commits of the last days, in the repositories you named and those in your code folders.", lambda ctx, given: week(ctx, city_today(), given.get("days", 7)), week_lines,
             {"days": ArgSpec("int", "how many days back", min_value=1, max_value=366)}, (("what did I commit this week", {}), ("what did I commit today", {"days": 1})), ("commits", "standup")),
        make("repos.look", "The changes that are not committed yet, or each line that has some words, such as TODO. For this no shell command is needed.", lambda ctx, given: look(ctx, find_repo(ctx, given.get("repo"))[0], given.get("words", "")), look_lines,
             {**which, "words": ArgSpec("str", "find these words in the code; several with commas: TODO, FIXME. Left out: the uncommitted changes", max_length=200)},
             (("what do I have uncommitted", {}), ("show my uncommitted changes", {}), ("are there any todos in the code", {"words": "TODO, FIXME, XXX"})), ("git diff", "diff", "grep the code", "search the code")),
        make("repos.who", "Who changed a line of the code last, when and with which commit, and when the words first came in.", lambda ctx, given: who_wrote(ctx, find_repo(ctx, given.get("repo"))[0], given["words"]), who_lines,
             {**which, "words": ArgSpec("str", "words that are in the line, as they stand there", required=True, max_length=200)}, (), ("who wrote this line", "who changed the line", "git blame", "when did this line come in")),
        make("repos.release", "What a release contains: the commits since the last tag, sorted, and files that need care.", lambda ctx, given: release_notes(ctx, find_repo(ctx, given.get("repo"))[0]),
             notes_lines, which, (("release notes", {}), ("what changed since the last release", {}), ("what changed since the last tag", {})), ("changelog", "release")),
        make("repos.review", "This branch before a review: size, files without tests, leftovers.", lambda ctx, given: review_prep(ctx, *find_repo(ctx, given.get("repo"))), review_lines, which,
             (("prepare my review", {}), ("is my branch ready for review", {})), ("code review", "branch")),
        make("repos.handover", "A page for somebody who goes on with a repository.", lambda ctx, given: handover(ctx, find_repo(ctx, given.get("repo"))[0], city_today()), handover_lines, which,
             (("write a handover", {}), ("where was I", {}), ("where was I in this project", {})), ("handover", "handoff")),
        make("repos.fixes", "Whether an error was solved before, and how.", lambda ctx, given: {"items": solved_before(ctx, given["error"])},
             lambda output: [f"#{each['id']} {each['title']}: {each['fix']}" for each in output["items"]] or ["Nothing like it is written down. To keep one: sakura records add fix TITLE error='...' fix='...'"],
             {"error": ArgSpec("text", "the error as it was printed", required=True, max_length=4000)}, (("have I seen the error no module named requests", {"error": "no module named requests"}),),
             ("known error", "seen before")),
        Capability(id="repos.follow", description="Keep an eye on one of the user's git repositories from now on: \"keep an eye on my repository ~/code/atlas\". Then its commits, branches and tests are found by its name, in the brief and the standup too.",
                   args={"repo": ArgSpec("str", "its folder as the user said it, or only its name", required=True, max_length=500), "name": ArgSpec("str", "a short name, else that of the folder", max_length=100)}, risk=frozenset({"modify"}),
                   permission="write down the name and folder of a repository", idempotency="a repository is followed once", rollback="sakura undo",
                   preview_fn=lambda args, ctx: {"mutates": True, "effect": "keep an eye on the repository {} in {}".format(*_to_follow(args, ctx))}, run_fn=_follow_run,
                   verify_fn=lambda ctx, args, output: VerificationResult(ctx.records.get(output["id"])["fields"]["path"] == output["path"], "it is written down"),
                   answer_fn=lambda ctx, args, output: f"I keep an eye on {output['name']} now. Ask: how are my repos?", phrases=("watch my repository", "keep an eye on", "add my repo", "track this repository"), timeout_s=20.0, on_shelf=True, log_fn=_quiet),
        Capability(id="repos.commit", description="Commit changes in a git repository of the owner, for \"commit the fix\". All that changed, or only `files`. It is not pushed.",
                   args={**which, "message": ArgSpec("text", "what was changed and why: a short first line, and more below an empty line if it needs that", required=True, max_length=4000),
                         "files": ArgSpec("list[str]", "only these, by their path in the repository. Leave out for all that changed, without new logs and leftovers", max_items=200)},
                   risk=frozenset({"modify"}), permission="make a commit in one repository", idempotency="not safe to repeat, though nothing is left to commit then", rollback="?undo, or repos.uncommit",
                   preview_fn=_commit_preview, run_fn=_commit_run, verify_fn=_commit_verify, binding_fn=lambda args, ctx: "{path}|{branch}|{head}|{print}".format(**_to_commit(args, ctx)),
                   answer_fn=lambda ctx, given, output: f"Committed on {output['branch']}: \"{output['subject']}\" ({output['commit'][:9]}). It is not pushed. ?undo takes it back, and the changes stay in the files.",
                   phrases=("commit the fix", "commit my changes", "make a commit", "git commit", "commit this"), timeout_s=120.0, on_shelf=True, always_approval=True, log_fn=_quiet),
        Capability(id="repos.branch", description="Make a new branch in a git repository and go to it, or go to one that is there.", args={**which, "name": ArgSpec("str", "the name of the branch", required=True, max_length=200)},
                   risk=frozenset({"modify"}), permission="make a branch in one repository and go to it", idempotency="the second time you are there already", rollback="go back to the branch from before; git branch -d NAME deletes an empty one",
                   preview_fn=_branch_preview, run_fn=_branch_run, verify_fn=lambda ctx, args, output: VerificationResult((git(ctx, Path(output["path"]), "branch", "--show-current") or "").strip() == output["name"], f"you are on {output['name']}"),
                   answer_fn=lambda ctx, given, output: f"You are on {output['name']} now{', a new branch' if output['new'] else ''}. Before, you were on {output['before']}.", phrases=("make a branch", "new branch", "switch to the branch", "git checkout", "go back to main"), timeout_s=30.0, on_shelf=True, log_fn=_quiet),
        Capability(id="repos.uncommit", description="Take back the last commit of a git repository; its changes stay in the files, ready to be committed again. For \"undo my last commit\". Not for one that was pushed.", args=which,
                   risk=frozenset({"modify"}), permission="move a branch back by one commit that was not pushed", idempotency="not safe to repeat: the next one would be taken back", rollback="git reset --soft COMMIT, with the commit from the preview",
                   preview_fn=_uncommit_preview, run_fn=_uncommit_run, verify_fn=_uncommit_verify, binding_fn=lambda args, ctx: "{path}|{branch}|{commit}".format(**_last_commit(args, ctx)),
                   answer_fn=lambda ctx, given, output: f"\"{output['subject']}\" is taken back. Its changes are still there, ready to be committed again. To get the commit back, say: undo that",
                   phrases=("undo my last commit", "take back the last commit", "uncommit", "git reset", "undo the commit"), timeout_s=30.0, on_shelf=True, always_approval=True, log_fn=_quiet),
        Capability(id="repos.tidy", description="Delete local git branches whose commits are all in the main branch.", args=which, risk=frozenset({"modify", "destructive"}),
                   permission="delete finished branches in one repository", idempotency="not safe to repeat", rollback="git branch NAME COMMIT, with the commits from the preview",
                   preview_fn=_tidy_preview, run_fn=_tidy_run, verify_fn=_tidy_verify, binding_fn=lambda args, ctx: "|".join(f"{name}:{commit}" for name, commit in sorted(_chosen(ctx, args)[1].items())),
                   answer_fn=lambda ctx, given, output: [f"deleted {name}, it was at {commit[:9]}" for name, commit in output["deleted"].items()], timeout_s=60.0, on_shelf=True, always_approval=True),
    ]
