"""`repos.test` runs the tests of a repository, and `repos.broke` finds the commit since which one fails.

Both run in the sandbox of `code.try`: no network, no home folder, nothing of the owner's but a copy of the repository, which is thrown away.
That is why they need no yes. The copy lies at the same path as the real folder, so that a virtual environment and its paths fit; that and
`node_modules` are there read-only. Files that git ignores and files that look like secrets are not copied.
"""

import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path
from .proc import run_process
from .records import RecordError
from .repos import find_repo, git
from .tryout import sandbox, usable
from .verify import VerificationResult

SECONDS = 120  # one run of the tests
ALL_SECONDS = 280  # the search through the commits
MOST_BYTES = 300_000_000
MOST_COMMITS = 500
MEMORY = 8 * 1024**3
OUTPUT = 60_000
SECRET = re.compile(r"^\.env(?!\.(?:example|sample|template|dist)$)|\.(?:pem|key|p12|pfx)$|^id_(?:rsa|ed25519|ecdsa)$", re.I)


@dataclass
class Way:
    """How the tests of a repository are run."""

    command: list[str]
    shown: str
    mounts: list[str] = field(default_factory=list)
    node: Path | None = None


@dataclass
class Result:
    code: int
    count: int | None
    failed: list[dict[str, str]]
    tail: list[str]
    seconds: float
    timed_out: bool = False

    @property
    def ran(self) -> bool:
        return not self.timed_out and (self.code == 0 or bool(self.failed)) and self.count != 0


def _python(root: Path) -> tuple[str, list[str], list[Path]]:
    """The interpreter, what has to be mounted for it, and where its packages are."""
    for name in (".venv", "venv"):
        python = root / name / "bin/python"
        if python.exists():
            mounts = ["--ro-bind", str(root / name), str(root / name)]
            links = [Path(os.readlink(python))] if python.is_symlink() else []
            for each in dict.fromkeys(path.parent.parent for path in (*links, python.resolve()) if path.is_absolute()):  # uv keeps it outside, behind a second link
                if not each.is_relative_to("/usr") and not each.is_relative_to(root / name) and (each / "lib").is_dir():
                    mounts += ["--ro-bind", str(each), str(each)]
            return str(python), mounts, list((root / name).glob("lib/python3*/site-packages"))
    return "/usr/bin/python3", [], [Path("/usr/lib/python3/dist-packages"), *Path("/usr/local/lib").glob("python3*/dist-packages")]


def way_of(root: Path, said: str = "") -> Way:
    """What the owner wrote down for this repository, else what its files show."""
    def text(name: str) -> str:
        try:
            return (root / name).read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError:
            return ""

    python, mounts, packages = _python(root)
    node_modules = ["--ro-bind", str(root / "node_modules"), str(root / "node_modules")] if (root / "node_modules").is_dir() else []

    def node() -> Path | None:
        found = shutil.which("node")
        out = run_process([found, "-p", "process.execPath"], timeout_s=20).stdout.strip() if found else ""
        return Path(out).resolve() if out else None

    if said:
        return Way(["/usr/bin/bash", "-c", said], said, mounts + node_modules, node() if re.search(r"\b(?:node|npm|npx)\b", said) else None)
    tests = [each for folder in (root / "tests", root / "test", root) if folder.is_dir() for each in sorted(folder.glob("test_*.py"))][:200]
    if tests:
        wants = (root / "conftest.py").exists() or (root / "tests/conftest.py").exists() or (root / "pytest.ini").exists() or "[tool.pytest" in text("pyproject.toml") or any(re.search(r"^\s*(?:import|from) pytest\b", text(str(each)), re.M) for each in tests)
        if any((each / "pytest").is_dir() for each in packages):
            return Way([python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short"], "pytest", mounts)
        if wants:
            raise CapabilityError("these tests need pytest, which is neither in .venv of the repository nor installed for all")
        inside = tests[0].parent
        plain = inside == root or (inside / "__init__.py").exists()
        return Way([python, "-m", "unittest", *([] if plain else ["discover", "-s", inside.name, "-t", inside.name])], "python3 -m unittest" + ("" if plain else f" discover -s {inside.name}"), mounts)
    try:
        script = json.loads(text("package.json") or "{}").get("scripts", {}).get("test", "")
    except (ValueError, AttributeError):
        script = ""
    if script and "no test specified" not in script:
        if (program := node()) is None:
            raise CapabilityError("these tests need node, which is not installed here")
        return Way(["/usr/bin/bash", "-c", f'PATH="$PWD/node_modules/.bin:$PATH"; {script}'], script, node_modules, program)
    for needs, program, words in (("Cargo.toml", "cargo", ["test", "--offline"]), ("go.mod", "go", ["test", "./..."])):
        if (root / needs).exists():
            if (found := shutil.which(program)) and Path(found).resolve().is_relative_to("/usr"):
                return Way([program, *words], " ".join([program, *words]))
            raise CapabilityError(f"these are tests for {program}, and I can only use one that is installed for all, under /usr")
    if re.search(r"^test\s*:", text("Makefile"), re.M):
        return Way(["make", "test"], "make test", mounts)
    raise CapabilityError(f"I found no tests in {root.name}. To say how they are run: sakura records edit {root.name} test='COMMAND'")


# ---------------------------------------------------------------------------
# what the programs print


def read(out: str, code: int, root: Path) -> tuple[int | None, list[dict[str, str]]]:
    """How many tests ran, and which failed, with the reason and the place. Works for unittest, pytest and node."""
    out = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out).replace(f"{root}/", "")
    failed: dict[str, dict[str, str]] = {}

    def add(name: str, why: str = "", where: str = "") -> None:
        old = failed.get(name, {"name": name, "why": "", "where": ""})
        failed[name] = {"name": name, "why": old["why"] or " ".join(why.split())[:240], "where": old["where"] or where}

    for block in re.split(r"^={70}$", out, flags=re.M)[1:]:  # unittest
        if head := re.match(r"\s*(?:FAIL|ERROR): (\S+)(?: \((\S+?)\))?", block):
            name = head[2] or head[1]
            name = name if name.endswith(head[1]) else f"{name}.{head[1]}"  # Python 3.10 gives only the class
            body = re.split(r"^-{70}$", block, flags=re.M)
            text = body[1] if len(body) > 1 else ""
            places = [f"{path}:{line}" for path, line in re.findall(r'^  File "([^"]+)", line (\d+)', text, re.M) if not path.startswith("/")]
            why = re.findall(r"^(\w[\w.]*(?:Error|Exception|Failure|Exit|Interrupt|Warning)\b.*)$", text, re.M)
            add(name, why[-1] if why else "", places[-1] if places else "")
    for kind, name, why in re.findall(r"^(FAILED|ERROR) (\S+(?:\[.*?\])?)(?: - (.*))?$", out, re.M):  # pytest
        if "::" in name or name.endswith(".py"):
            place = re.search(rf"^({re.escape(name.partition('::')[0])}:\d+):", out, re.M)
            add(name, why, place[1] if place else "")
    if not failed:
        for name in re.findall(r"^\s*(?:not ok \d+ - |✖ )(.+?)(?: \([\d.]+ ?ms\))?$", out, re.M):  # node
            if name.strip() != "failing tests:":
                add(name.strip())
    count = None
    if found := re.findall(r"^Ran (\d+) tests? in", out, re.M):
        count = int(found[-1])
    elif found := re.findall(r"^(?:=+ )?((?:\d+ (?:failed|passed|errors?|skipped|xfailed|xpassed|deselected|warnings?)(?:, )?)+) in [\d.]+s", out, re.M):
        count = sum(int(number) for number, what in re.findall(r"(\d+) (\w+)", found[-1]) if what in ("failed", "passed", "error", "errors", "xfailed", "xpassed"))
    elif found := re.findall(r"^(?:#|ℹ) tests (\d+)$", out, re.M):
        count = int(found[-1])
    elif "NO TESTS RAN" in out or "no tests ran" in out:
        count = 0
    return count, list(failed.values()) if code else []


def _run(ctx: Any, root: Path, way: Way, mounts: list[str], before: str = "", seconds: float = SECONDS) -> Result:
    """`before` is a line of bash that puts the files there."""
    inner = way.command if not before else ["/usr/bin/bash", "-c", before + ' && exec "$@"', "tests", *way.command]
    settings = ["--setenv", "PYTHONDONTWRITEBYTECODE", "1", "--setenv", "CI", "1", "--setenv", "NO_COLOR", "1", "--setenv", "PYTHONPATH", f"{root}/src:{root}"]
    began = time.monotonic()
    done = run_process(sandbox(inner, node=way.node, more=(*mounts, *way.mounts, *settings), folder=str(root), seconds=SECONDS * 4, memory=MEMORY), timeout_s=max(1.0, seconds), cancel_token=ctx.cancel_token,
                       max_output_chars=OUTPUT, tail_chars=OUTPUT)
    if done.cancelled:
        raise CapabilityError("stopped")
    out = f"{done.stdout}\n{done.stderr}"
    count, failed = read(out, done.returncode, root)
    tail = [line[:200] for line in out.replace(f"{root}/", "").splitlines() if line.strip()][-12:]
    return Result(done.returncode, count, failed, tail, round(time.monotonic() - began, 1), done.timed_out)


def _copy(ctx: Any, root: Path, target: Path) -> int:
    """The files as they are now, without what git ignores. How many looked like secrets and stayed out."""
    names = git(ctx, root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", most=20_000_000)
    left, size = 0, 0
    for name in dict.fromkeys((names or "").split("\0")):
        source = root / name
        if not name or not (source.is_file() or source.is_symlink()):
            continue
        if is_sensitive_path(source) or SECRET.search(source.name):
            left += 1
            continue
        if not source.parent.resolve().is_relative_to(root):
            continue
        size += source.lstat().st_size
        if size > MOST_BYTES:
            raise CapabilityError(f"{root.name} is larger than {MOST_BYTES // 1_000_000} MB, too large to copy for a test")
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target / name, follow_symlinks=False)
    return left


def _found(ctx: Any, what: str | None) -> tuple[Path, str, Way]:
    if ctx.records is None:
        raise CapabilityError("your local records are not available here")
    if not usable():
        raise CapabilityError("the tests need bubblewrap to run safely: sudo apt install bubblewrap")
    try:
        root, known = find_repo(ctx, what)
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc
    root = root.resolve()
    known = known or next((each for each in ctx.records.list("repo") if Path(each["fields"]["path"]).expanduser().resolve() == root), None)
    return root, known["title"] if known else root.name, way_of(root, str((known or {"fields": {}})["fields"].get("test") or ""))


def run_now(ctx: Any, root: Path, way: Way) -> tuple[Result, int]:
    with tempfile.TemporaryDirectory(prefix="sakura-tests-") as made:
        copy = Path(made, "copy")
        copy.mkdir()
        left = _copy(ctx, root, copy)
        for name in (".venv", "venv", "node_modules"):  # where the real ones are mounted
            if (root / name).is_dir() and not (copy / name).exists():
                (copy / name).mkdir()
        return _run(ctx, root, way, ["--bind", str(copy), str(root)]), left


def test(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root, name, way = _found(ctx, args.get("repo"))
    result, left = run_now(ctx, root, way)
    return {"name": name, "command": way.shown, "ok": result.code == 0 and result.count != 0 and not result.timed_out, "count": result.count, "failed": result.failed[:20], "failures": len(result.failed),
            "seconds": result.seconds, "timed_out": result.timed_out, "left_out": left, "last_lines": [] if result.code == 0 or result.failed else result.tail}


def test_lines(output: dict[str, Any]) -> list[str]:
    how = f"{output['command']}, {output['seconds']:g} s"
    many = output["count"]
    if output["timed_out"]:
        lines = [f"{output['name']}: the tests were not done after {SECONDS} seconds, so I stopped them ({output['command']})."]
    elif output["ok"]:
        lines = [f"{output['name']}: " + (f"all {many} tests pass" if many and many > 1 else "the tests pass") + f" ({how})."]
    elif many == 0:
        lines = [f"{output['name']}: no tests were found ({how})."]
    elif output["failed"]:
        lines = [f"{output['name']}: {output['failures']}" + (f" of {many}" if many else "") + f" tests {'fails' if output['failures'] == 1 else 'fail'} ({how})."]
        lines += [f"- {each['name']}" + (f": {each['why']}" if each["why"] else "") + (f" ({each['where']})" if each["where"] else "") for each in output["failed"]]
        lines += [f"and {output['failures'] - len(output['failed'])} more"] if output["failures"] > len(output["failed"]) else []
        lines.append("Which commit did it: sakura repos broke")
    else:
        lines = [f"{output['name']}: the tests could not run ({how}). The last lines:", *(f"  {each}" for each in output["last_lines"]), "They ran without a network and without your home folder. Tests that need either cannot pass here."]
    return lines + ([f"{output['left_out']} files that look like secrets were not copied for it."] if output["left_out"] and not output["ok"] else [])


# ---------------------------------------------------------------------------
# since when


def broke(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    """The first commit at which a test fails that fails now. Older ones are tried in growing steps, and then the gap is halved."""
    root, name, way = _found(ctx, args.get("repo"))
    until, wanted = time.monotonic() + ALL_SECONDS, str(args.get("test") or "").strip()
    now, _left = run_now(ctx, root, way)
    out: dict[str, Any] = {"name": name, "command": way.shown, "test": "", "state": "", "commit": None, "tried": 1}
    if not now.ran:
        raise CapabilityError(f"the tests cannot run here, so there is nothing to search with: {' / '.join(now.tail[-3:]) or 'they said nothing'}")
    fails = [each["name"] for each in now.failed]
    chosen = next((each for each in fails if wanted.lower() in each.lower()), None)
    if chosen is None:
        return {**out, "test": wanted, "state": "passes"}
    out["test"] = chosen
    folder = Path((git(ctx, root, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip() or root / ".git")
    commits = (git(ctx, root, "rev-list", "--first-parent", f"--max-count={MOST_COMMITS}", "HEAD", most=100_000) or "").split()
    known: dict[int, str] = {}

    def at(number: int) -> str:
        """fails, passes, or unknown: the tests cannot run there, or do not know this test yet."""
        if number not in known:
            if (left := until - time.monotonic()) < 3:
                raise TimeoutError
            # The files come out of git inside the sandbox: a repository may name programs for that too.
            before = f"git --git-dir=/repository archive {commits[number]} | tar -x -C . && mkdir -p {' '.join(each for each in ('.venv', 'venv', 'node_modules') if (root / each).is_dir()) or '.'}"
            mounts = ["--ro-bind", str(folder), "/repository", "--size", str(512 * 1024**2), "--tmpfs", str(root)]
            result = _run(ctx, root, way, mounts, before, min(SECONDS, left))
            known[number] = "fails" if chosen in [each["name"] for each in result.failed] else "passes" if result.ran else "unknown"
            out["tried"] += 1
        return known[number]

    def shown(number: int) -> dict[str, str]:
        text = git(ctx, root, "show", "-s", "--format=%h%x09%cs%x09%an%x09%s", commits[number]) or ""
        return dict(zip(("id", "day", "by", "subject"), text.strip().split("\t", 3)))

    if not commits:
        return {**out, "state": "no commits"}
    bad, good = -1, None
    try:
        if at(0) != "fails":
            return {**out, "state": "not committed"}
        bad, step = 0, 1
        while good is None and bad < len(commits) - 1:
            number = min(bad + step, len(commits) - 1)
            if at(number) == "fails":
                bad, step = number, step * 2
            else:
                good = number
        if good is None:
            return {**out, "state": "always" if len(commits) < MOST_COMMITS else "older", "commit": shown(bad)}
        while good - bad > 1:
            middle = (good + bad) // 2
            if at(middle) == "fails":
                bad = middle
            else:
                good = middle
    except TimeoutError:
        return {**out, "state": "no time", "commit": shown(max(bad, 0)), "good": shown(good) if good is not None else None}
    short = re.split(r"[.:]+", chosen)[-1].partition("[")[0]
    knew = git(ctx, root, "grep", "-qF", "-e", short, commits[good]) is not None
    files = [line for line in (git(ctx, root, "diff-tree", "--no-commit-id", "--name-only", "-r", commits[bad]) or "").splitlines() if line][:8]
    return {**out, "state": "found" if knew and known[good] == "passes" else "came with it" if not knew else "cannot run before", "commit": shown(bad), "files": files}


def broke_lines(output: dict[str, Any]) -> list[str]:
    commit, test_ = output.get("commit") or {}, output["test"]
    which = f"{commit.get('id')} \"{commit.get('subject')}\", {commit.get('day')}, by {commit.get('by')}" if commit else ""
    said = {
        "passes": [f"{output['name']}: " + (f"no failing test is called {test_!r}." if test_ else "all tests pass, nothing is broken.")],
        "no commits": [f"{output['name']} has no commits yet."],
        "not committed": [f"{test_} fails only with your changes that are not committed. The last commit is fine."],
        "found": [f"{test_} fails since {which}."],
        "came with it": [f"{test_} came with {which}, and has failed from the start."],
        "cannot run before": [f"{test_} fails since {which}. Before that commit the tests cannot run here, so it may be older."],
        "always": [f"{test_} fails in every commit, back to the first."],
        "older": [f"{test_} already failed {MOST_COMMITS} commits ago. I did not look further back."],
        "no time": ["The time was over before I found it. " + (f"{test_} still fails at {which}" if commit else "") + (f", and passes at {output['good'].get('id')} \"{output['good'].get('subject')}\"." if output.get("good") else ".")],
    }[output["state"]]
    if output.get("files"):
        said.append(f"It changed: {', '.join(output['files'])}. To see it: git show {commit['id']}")
    return [*said, f"{output['tried']} runs of {output['command']}, in a sandbox; your files were not touched."]


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "repo") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def testing_capabilities() -> list[Capability]:
    which = {"repo": ArgSpec("str", "a repository by its name or folder, else the one you are in", max_length=500)}
    common: dict[str, Any] = {"risk": frozenset({"read"}), "permission": "run the tests of a repository on a copy, in a sandbox without a network and without your home folder", "idempotency": "safe to retry: nothing is kept",
                              "rollback": "none needed (nothing is changed)", "on_shelf": True, "log_fn": _quiet}
    return [
        Capability(id="repos.test", description="Run the tests of a git repository and say which fail and why. On a copy, in a sandbox without a network; needs no approval. For this always better than a shell command.", args=which, run_fn=test,
                   preview_fn=lambda args, ctx: {"mutates": False, "effect": "run the tests on a copy of the repository, in a sandbox"},
                   verify_fn=lambda ctx, args, output: VerificationResult(not output["timed_out"], "the tests ran to their end" if not output["timed_out"] else "the tests were stopped"),
                   answer_fn=lambda ctx, args, output: test_lines(output), timeout_s=SECONDS + 40.0, examples=(("run the tests", {}), ("run my tests", {}), ("do the tests pass", {}), ("are the tests green", {})),
                   phrases=("failing tests", "unit tests", "test suite", "why do the tests fail"), **common),
        Capability(id="repos.broke", description="Find the commit since which a test fails: runs the tests at older commits, in a sandbox, like git bisect. Needs no approval and touches no file.",
                   args={**which, "test": ArgSpec("str", "a part of the name of the failing test, else the first that fails", max_length=200)}, run_fn=broke,
                   preview_fn=lambda args, ctx: {"mutates": False, "effect": "run the tests at older commits, on copies, in a sandbox"},
                   verify_fn=lambda ctx, args, output: VerificationResult(True, "each answer comes from a run of the tests"),
                   answer_fn=lambda ctx, args, output: broke_lines(output), timeout_s=ALL_SECONDS + SECONDS + 40.0, examples=(("which commit broke the tests", {}), ("who broke the tests", {}), ("since when do the tests fail", {})),
                   phrases=("bisect", "which commit broke", "when did it break", "regression"), **common),
    ]
