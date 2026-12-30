"""`code.try`: a short program, run where it can do no harm, so that an answer can be tested instead of believed.

It runs in bubblewrap with the programs of this computer read-only, an empty folder in memory to work in, no network, no
home folder and nothing of the owner's, except one file that is named, read-only. Everything is gone afterwards. That is
why it needs no yes: it looks at one file at most and changes nothing.
"""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .proc import run_process
from .verify import VerificationResult

SECONDS = 30
MEMORY = 2 * 1024**3
OUTPUT = 8000
MAX_FILE = 200_000_000
LANGUAGES = {"python": ["/usr/bin/python3", "-I", "-"], "bash": ["/usr/bin/bash", "--noprofile", "--norc", "-s"], "node": ["node", "-"]}
ETC = ("alternatives", "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "localtime", "passwd", "nsswitch.conf")
_works: bool | None = None


def usable() -> bool:
    """Whether bubblewrap may make a sandbox here. Some systems forbid it, and then there is no such tool."""
    global _works
    if _works is None:
        try:
            _works = bool(shutil.which("bwrap") and shutil.which("prlimit")) and subprocess.run(
                sandbox(["/usr/bin/true"]), capture_output=True, timeout=10, check=False, stdin=subprocess.DEVNULL).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _works = False
    return _works


def sandbox(inner: list[str], file: Path | None = None, node: Path | None = None, more: tuple[str, ...] = (), folder: str = "/work", seconds: int = SECONDS, memory: int = MEMORY) -> list[str]:
    """`more` are further mounts of bubblewrap; the program begins in `folder`."""
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--hostname", "try", "--ro-bind", "/usr", "/usr", "--proc", "/proc", "--dev", "/dev"]
    for name in ("bin", "sbin", "lib", "lib64"):
        path = Path("/", name)
        if path.is_symlink():
            argv += ["--symlink", os.readlink(path), str(path)]
        elif path.is_dir():
            argv += ["--ro-bind", str(path), str(path)]
    for name in ETC:
        argv += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
    path = "/usr/local/bin:/usr/bin:/bin"
    if node and not str(node).startswith("/usr/"):
        argv += ["--ro-bind", str(node), "/opt/node"]
        path = "/opt:" + path
    argv += ["--size", str(512 * 1024**2), "--tmpfs", "/tmp", "--size", str(512 * 1024**2), "--tmpfs", "/work"]
    if file:
        argv += ["--ro-bind", str(file), f"/data/{file.name}", "--symlink", f"/data/{file.name}", f"/work/{file.name}"]  # also by its bare name
    for name, value in {"PATH": path, "HOME": "/work", "TMPDIR": "/tmp", "LANG": "C.UTF-8", "TERM": "dumb"}.items():
        argv += ["--setenv", name, value]
    return [*argv, *more, "--remount-ro", "/", "--chdir", folder, "--", "prlimit", f"--as={memory if not node else 'unlimited'}", f"--cpu={seconds}", "--nproc=512", "--core=0", "--", *inner]


def _file(args: dict[str, Any]) -> Path | None:
    if not args.get("path"):
        return None
    path = Path(args["path"])
    if not path.is_file():
        raise CapabilityError(f"there is no file {path}")
    if path.stat().st_size > MAX_FILE:
        raise CapabilityError(f"{path} is larger than {MAX_FILE // 1_000_000} MB")
    return path


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    language, node = args["language"], None
    if language == "node":
        found = shutil.which("node")
        said = subprocess.run([found, "-p", "process.execPath"], capture_output=True, text=True, timeout=20, check=False, stdin=subprocess.DEVNULL).stdout.strip() if found else ""
        if not said:
            raise CapabilityError("node is not installed here. Use python")
        node = Path(said).resolve()
    argv = [str(node) if node and str(node).startswith("/usr/") else each for each in LANGUAGES[language][:1]] + LANGUAGES[language][1:]
    done = run_process(sandbox(argv, _file(args), node), timeout_s=SECONDS, cancel_token=ctx.cancel_token, input_text=args["code"], max_output_chars=OUTPUT // 2, tail_chars=OUTPUT // 2)
    said = {"exit_code": done.returncode, "output": done.stdout, "errors": done.stderr[-OUTPUT // 2:]}
    if done.timed_out:
        said["stopped"] = f"after {SECONDS} seconds"
    return said


def tryout_capability() -> Capability:
    return Capability(
        id="code.try",
        description="Run a short program to test an idea, check a calculation or work through a file: python, bash or node. "
                    "No network, nothing is kept, and only the file in `path` is there, read-only as /data/NAME. Print what you want to see.",
        args={
            "language": ArgSpec("str", "what it is written in", default="python", choices=tuple(LANGUAGES)),
            "code": ArgSpec("text", "the program", required=True, max_length=40_000),
            "path": ArgSpec("str", "one file of the user it may read"),
        },
        risk=frozenset({"read"}),
        permission="run a program in a sandbox without a network and without the owner's files, except one to read",
        idempotency="safe to retry: nothing is kept",
        rollback="none needed (nothing is changed)",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": f"run a {args['language']} program in an empty sandbox" + (f" that can read {args['path']}" if args.get("path") else "")},
        run_fn=_run,
        verify_fn=lambda ctx, args, output: VerificationResult("stopped" not in output, f"it ended with {output['exit_code']}" if "stopped" not in output else f"it was stopped {output['stopped']}"),
        timeout_s=SECONDS + 10,
        phrases=("run this python code", "test a program", "work out something from a csv file", "check with code"),
        on_shelf=True,
    )
