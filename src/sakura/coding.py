"""`sakura code`: the pi coding agent on the local model, free inside one project folder.

Pi asks for nothing before it runs a command, so the walls are around it, not in it. It runs in bubblewrap: the project
is writable, the system is read-only, the rest of the home folder is not there, and there is no network. Two Unix
sockets lead out. One is a plain relay to the local model server. The other is the broker below, which carries out four
requests through Sakura's executor: two searches, a suggested note, and one shell command outside the project. The last
two need the owner's yes, which is asked for on this side: what runs in the sandbox cannot answer for the owner.
Contract: docs/rebuild/SPEC-code.md.
"""

import hashlib
import json
import os
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .context import notes_for_prompt
from .model_packages import ModelPackageVerificationError
from .privacy import ensure_private_dir

PI = Path("node_modules/@earendil-works/pi-coding-agent")
NODE = (22, 19)
PORT = 18473  # inside the sandbox's own network; only --net shares the computer's
OPS = {"recall": "memory.search", "search_documents": "docs.search", "remember": "memory.save", "outside": "shell.run"}
MAX_REQUEST = 64_000
MAX_REPLY = 24_000
SYSTEM_DIRS = ("/usr", "/etc", "/opt")
SYSTEM_LINKS = ("/bin", "/sbin", "/lib", "/lib64")
RESOLVER = "/run/systemd/resolve"

PROMPT = """You are Sakura's coding side, working in {project} on the user's own computer.
You may read, change and run anything in this folder without asking. You are in a sandbox{network}: what is outside this folder
looks as if it did not exist, even when it does. So never tell the user that a path outside is missing because read or bash did not
find it, and do not trust a list of a folder above this one: it shows only what the sandbox needs. Use the `outside` tool for it: the user is asked and may say no, which is final.
Before you guess how the user wants something, use `recall`. Check your work by running it, and say plainly what you did not check."""


class CodingError(RuntimeError):
    pass


@dataclass(frozen=True)
class Grant:
    path: Path
    write: bool


@dataclass
class Sandbox:
    project: Path
    state: Path
    sockets: Path
    package: Path
    node: Path
    home: Path
    grants: list[Grant] = field(default_factory=list)
    net: bool = False


# ---------------------------------------------------------------------------
# what may be opened


def _holds(outer: Path, inner: Path) -> bool:
    return inner == outer or outer in inner.parents


def check_folder(path: Path, home: Path, private: list[Path], *, what: str = "project") -> Path:
    """The real folder, when it is one that may be handed to an agent that asks for nothing."""
    real = path.expanduser().resolve()
    if what == "project" and not real.is_dir():
        raise CodingError(f"no such folder: {real}")
    if not real.exists():
        raise CodingError(f"no such path: {real}")
    home = home.resolve()
    if _holds(real, home):
        raise CodingError(f"{real} holds your whole home folder. Open the folder of one project")
    for each in (*map(Path, (*SYSTEM_DIRS, "/proc", "/sys", "/dev", "/run", "/boot", "/var")),):
        if _holds(each, real):
            raise CodingError(f"{real} belongs to the system")
    for each in private:
        each = each.expanduser().resolve()
        if _holds(real, each) or _holds(each, real):
            raise CodingError(f"{real} would open {each}, which stays closed")
    return real


def private_folders(home: Path, *sakura: Path) -> list[Path]:
    """Keys, sign-ins and Sakura's own data. Never opened, whatever was asked for."""
    names = (".ssh", ".gnupg", ".aws", ".kube", ".docker", ".mozilla", ".password-store", ".local/share/keyrings",
             ".config/google-chrome", ".config/chromium", ".config/gh", ".config/age", ".config/sops",
             ".config/systemd", ".config/autostart", ".sakura")
    return [*(home / name for name in names), *sakura]


def git_guards(project: Path) -> list[Path]:
    """Git runs what stands in these on the next command, outside the sandbox. So they are read-only in it."""
    git = project / ".git"
    if git.is_symlink():
        raise CodingError(f"{git} is a link. Sakura does not follow it")
    if not git.is_dir():
        return []
    # A missing hooks folder could be made in there, so there has to be one to guard.
    if not (git / "hooks").is_symlink():
        (git / "hooks").mkdir(exist_ok=True)
    guarded = []
    for name in ("hooks", "config", "config.worktree"):
        path = git / name
        if path.is_symlink():
            raise CodingError(f"{path} is a link. Sakura does not follow it")
        if path.exists():
            guarded.append(path)
    return guarded


# ---------------------------------------------------------------------------
# the sandbox


def sandbox_argv(box: Sandbox, inner: list[str], env: dict[str, str]) -> list[str]:
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--hostname", "sakura-code",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run", "--tmpfs", "/var"]
    if box.net:
        argv.append("--share-net")
        if Path(RESOLVER).is_dir():
            argv += ["--ro-bind", RESOLVER, RESOLVER]
    for path in SYSTEM_DIRS:
        argv += ["--ro-bind-try", path, path]
    for path in map(Path, SYSTEM_LINKS):
        if path.is_symlink():
            argv += ["--symlink", os.readlink(path), str(path)]
        elif path.is_dir():
            argv += ["--ro-bind", str(path), str(path)]
    argv += ["--tmpfs", str(box.home)]
    # Read-only first, so that a project inside one of these stays writable.
    toolchain = box.node.parent.parent
    if not any(_holds(Path(path), toolchain) for path in SYSTEM_DIRS):
        argv += ["--ro-bind", str(toolchain), str(toolchain)]
    argv += ["--ro-bind", str(box.package), str(box.package), "--bind", str(box.state), str(box.state),
             "--ro-bind", str(box.sockets), str(box.sockets)]
    for grant in sorted(box.grants, key=lambda each: len(each.path.parts)):
        argv += ["--bind" if grant.write else "--ro-bind", str(grant.path), str(grant.path)]
    argv += ["--bind", str(box.project), str(box.project)]
    guarded = git_guards(box.project)
    if guarded:  # a mount of its own cannot be renamed away and replaced
        argv += ["--bind", str(box.project / ".git"), str(box.project / ".git")]
    for path in guarded:
        argv += ["--ro-bind", str(path), str(path)]
    # What stands in for the hidden folders is empty memory. Writing there has to fail, or the work is lost without a word.
    argv += ["--remount-ro", str(box.home), "--remount-ro", "/run", "--remount-ro", "/var"]
    if _holds(Path("/tmp"), box.project):
        argv += ["--remount-ro", "/tmp"]
    argv += ["--remount-ro", "/"]
    if not _keyboard_is_safe():
        argv.append("--new-session")
    argv += ["--chdir", str(box.project)]
    for name, value in env.items():
        argv += ["--setenv", name, value]
    return [*argv, "--", *inner]


def _keyboard_is_safe() -> bool:
    """Whether the kernel refuses a program that types into the terminal it runs in (TIOCSTI)."""
    try:
        return Path("/proc/sys/dev/tty/legacy_tiocsti").read_text().strip() == "0"
    except OSError:
        return False


# ---------------------------------------------------------------------------
# the way to the model


class _Relay(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    target: tuple[str, int]


class _Pipe(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        try:
            out = socket.create_connection(self.server.target, timeout=10)  # type: ignore[attr-defined]
        except OSError:
            return
        out.settimeout(None)

        def copy(source: socket.socket, sink: socket.socket) -> None:
            try:
                while data := source.recv(65536):
                    sink.sendall(data)
            except OSError:
                pass
            finally:
                # One side is done: tell the other, so that a stopped answer also stops at the server.
                for each in (source, sink):
                    try:
                        each.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

        with out:
            back = threading.Thread(target=copy, args=(out, self.request), daemon=True)
            back.start()
            copy(self.request, out)
            back.join()


def model_relay(path: Path, base_url: str) -> _Relay:
    url = urlparse(base_url)
    if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise CodingError("the coding model has to be on this computer")
    server = _Relay(str(path), _Pipe)
    server.target = (url.hostname, url.port or 80)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ---------------------------------------------------------------------------
# the broker


class Broker:
    """Carries out the four requests. One at a time, in a thread that owns its own database connection."""

    def __init__(self, path: Path, make_app: Callable[[], Any], project: Path,
                 approve: Callable[[Any, dict[str, Any]], bool | str | None]):
        self.path, self.make_app, self.project, self.approve = path, make_app, project, approve
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(path))
        self.listener.listen(8)
        self.stopped = False
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.stopped = True
        try:
            self.listener.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.listener.close()

    def _serve(self) -> None:
        app = self.make_app()
        while not self.stopped:
            try:
                client, _ = self.listener.accept()
            except OSError:
                return
            with client:
                try:
                    client.settimeout(10)
                    reply = self.answer(app, self._read(client))
                except (OSError, ValueError) as exc:
                    reply = {"ok": False, "text": f"Sakura could not read that request: {exc}"}
                except Exception as exc:  # one bad request must not end the session's way out
                    reply = {"ok": False, "text": f"Sakura could not do that: {type(exc).__name__}"}
                try:
                    client.settimeout(10)
                    client.sendall(json.dumps(reply, ensure_ascii=False).encode())
                except OSError:
                    pass

    @staticmethod
    def _read(client: socket.socket) -> Any:
        data = b""
        while not data.endswith(b"\n"):
            chunk = client.recv(65536)
            if not chunk:
                break
            data += chunk
            if len(data) > MAX_REQUEST:
                raise ValueError("too long")
        return json.loads(data)

    def _args(self, op: str, given: dict[str, Any]) -> dict[str, Any]:
        if op == "outside":
            folder = str(given.get("folder") or self.project)
            if not os.path.isabs(folder):
                raise ValueError("the folder has to be an absolute path")
            return {"command": given.get("command"), "cwd": folder, "timeout_s": 600}
        if op == "remember":
            return {"content": given.get("content")}
        return {"query": given.get("query"), "limit": 8}

    def answer(self, app: Any, request: Any) -> dict[str, Any]:
        if not isinstance(request, dict) or request.get("op") not in OPS or not isinstance(request.get("args"), dict):
            return {"ok": False, "text": "there is no such request"}
        op, capability = request["op"], OPS[request["op"]]
        args = self._args(op, request["args"])
        context = app.executor.context()
        # A model may name no path outside its working folder. Leaving the project is what `outside` is for, so there the
        # folder it asks for is the working one: the owner sees it and says yes, and private places stay refused.
        context.cwd = args["cwd"] if op == "outside" else str(self.project)
        result = app.executor.execute(capability, args, actor="model", source="code", ctx=context)
        if result.status == "approval_required" and result.approval_id:
            record = app.approvals.get(result.approval_id)
            said = self.approve(app, record)
            if not said:
                if app.approvals.get(record["id"])["status"] == "pending":
                    app.approvals.deny(record["id"], record["args_digest"])
                return {"ok": False, "text": "The user said no. Nothing was run. Do not ask for the same thing again."}
            if app.approvals.get(record["id"])["status"] == "pending":
                app.approvals.approve(record["id"], record["args_digest"], confirm=said if isinstance(said, str) else "")
            result = app.executor.execute(capability, record["args"], actor="user", source="code", ctx=context,
                                          approval_id=record["id"])
        output = result.output if isinstance(result.output, dict) else {}
        if op == "outside" and output:
            text = f"exit code {output.get('returncode')}\n{output.get('stdout') or ''}{output.get('stderr') or ''}"
        elif result.ok:
            text = json.dumps(output, ensure_ascii=False, indent=1, default=str)
        else:
            text = result.error or result.status
        return {"ok": result.ok, "text": text[:MAX_REPLY]}


def ask_owner(app: Any, record: dict[str, Any]) -> bool | str | None:
    """A window on the owner's desktop. Without one, the request waits for `sakura approvals approve` in another terminal."""
    from .hotkey import HotkeySession, ask_kdialog_approval

    if (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and shutil.which("kdialog"):
        payload = HotkeySession(app).approval_payload(record)
        if payload["changed"]:
            return None
        try:
            return ask_kdialog_approval(payload)
        except subprocess.TimeoutExpired:
            return None
    while (status := app.approvals.get(record["id"])["status"]) == "pending":
        app.approvals.expire_stale()
        time.sleep(1)
    return status == "approved"


# ---------------------------------------------------------------------------
# pi's own files


def write_settings(state: Path, *, model: str, context: int) -> None:
    """Written anew each time, so that nothing a session changed there lasts."""
    agent = ensure_private_dir(state / "agent")
    answer = min(16384, context // 4)
    (agent / "models.json").write_text(json.dumps({"providers": {"sakura": {
        "name": "Sakura", "baseUrl": f"http://127.0.0.1:{PORT}/v1", "api": "openai-completions", "apiKey": "local",
        "compat": {"supportsStore": False, "supportsDeveloperRole": False, "supportsReasoningEffort": True,
                   "maxTokensField": "max_tokens"},
        "models": [{"id": model, "name": "Sakura's local model", "reasoning": True, "input": ["text"],
                    "contextWindow": context, "maxTokens": answer,
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}]}}}, indent=1))
    (agent / "settings.json").write_text(json.dumps({
        "defaultProvider": "sakura", "defaultModel": model, "defaultThinkingLevel": "low",
        "compaction": {"enabled": True, "reserveTokens": answer, "keepRecentTokens": context // 4}}, indent=1))


def state_folder(data_dir: Path, project: Path) -> Path:
    """Sessions are kept for each project by itself: one project's agent does not read another's."""
    ensure_private_dir(data_dir / "code")
    return ensure_private_dir(data_dir / "code" / (project.name[:40] + "-" + hashlib.sha256(str(project).encode()).hexdigest()[:12]))


def missing(package: Path) -> str:
    """What `sakura code` still needs, or nothing."""
    if not shutil.which("bwrap"):
        return "bubblewrap is not installed (sudo apt install bubblewrap)"
    if not find_node():
        return f"Node {NODE[0]}.{NODE[1]} or newer is not installed"
    if not (package / PI / "package.json").is_file():
        return "pi is not installed yet: sakura code setup"
    return ""


def find_node() -> Path | None:
    found = shutil.which("node")
    if not found:
        return None
    try:
        # A version manager's `node` is a small script or link: ask the real one where it is.
        said = subprocess.run([found, "-p", "process.execPath + ' ' + process.versions.node"], capture_output=True,
                              text=True, timeout=20, check=False).stdout.strip()
        path, version = said.rsplit(" ", 1)
        return Path(path).resolve() if tuple(map(int, version.split(".")[:2])) >= NODE else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def pi_program(package: Path) -> Path:
    facts = json.loads((package / PI / "package.json").read_text())
    program = facts["bin"] if isinstance(facts["bin"], str) else facts["bin"]["pi"]
    return package / PI / program


def run(app: Any, make_app: Callable[[], Any], *, project: Path, grants: list[Grant], net: bool, pi_args: list[str],
        approve: Callable[[Any, dict[str, Any]], bool | str | None] = ask_owner) -> int:
    package = app.paths.repo_root / "coding"
    if problem := missing(package):
        raise CodingError(problem)
    home = Path.home()
    private = private_folders(home, app.paths.config_dir, app.paths.data_dir)
    project = check_folder(project, home, private)
    grants = [Grant(check_folder(each.path, home, private, what="path"), each.write) for each in grants]
    resolved = app.models.resolve("coding")
    entry, provider = resolved.entry, resolved.provider_config
    if provider.locality != "local":
        raise CodingError("the coding model has to be on this computer")
    try:
        app.model_packages.require_role("coding")
    except ModelPackageVerificationError as exc:
        raise CodingError(str(exc)) from exc
    wake(app, provider.base_url)
    state = state_folder(app.paths.data_dir, project)
    write_settings(state, model=entry.model, context=app.config.role_context_length("coding"))
    node = find_node()
    assert node is not None
    prompt = PROMPT.format(project=project, network="" if net else " without a network")
    notes = notes_for_prompt(app.memory.list(), str(project))
    if notes:
        prompt += "\nThe user's own notes:\n" + "\n".join(notes)
    with tempfile.TemporaryDirectory(prefix="sakura-code-") as folder:
        sockets = Path(folder)
        relay = model_relay(sockets / "model", provider.base_url)
        broker = Broker(sockets / "broker", make_app, project, approve)
        box = Sandbox(project=project, state=state, sockets=sockets, package=package, node=node, home=home,
                      grants=grants, net=net)
        # Tools keep caches and settings in a home of the project's own. The real one is not there.
        env = {"HOME": str(ensure_private_dir(state / "home")), "TMPDIR": str(ensure_private_dir(state / "tmp")), "USER": os.environ.get("USER", "user"), "PATH": f"{node.parent}:/usr/local/bin:/usr/bin:/bin",
               "TERM": os.environ.get("TERM", "dumb"), "LANG": os.environ.get("LANG", "C.UTF-8"), "PI_OFFLINE": "1",
               "PI_CODING_AGENT_DIR": str(state / "agent"), "SAKURA_CODE_PORT": str(PORT),
               "SAKURA_CODE_PROJECT": str(project), "SAKURA_CODE_OPEN": json.dumps([str(each.path) for each in grants]),
               "SAKURA_CODE_MODEL_SOCKET": str(sockets / "model"), "SAKURA_CODE_BROKER_SOCKET": str(sockets / "broker"),
               **git_identity(project)}
        for name in ("COLORTERM", "TZ"):
            if os.environ.get(name):
                env[name] = os.environ[name]
        inner = [str(node), str(pi_program(package)), "--offline", "--no-extensions", "--extension", str(package / "sakura.js"),
                 "--provider", "sakura", "--model", entry.model, "--append-system-prompt", prompt, *pi_args]
        had_git = (project / ".git").exists()
        try:
            return subprocess.call(sandbox_argv(box, inner, env))
        finally:
            if not had_git and (project / ".git").exists():
                print("This session made a git repository here. Git runs what its .git/config and .git/hooks say: look at them first.")
            broker.close()
            relay.shutdown()
            relay.server_close()


def git_identity(project: Path) -> dict[str, str]:
    """The name and address for commits. The rest of the owner's git settings can hold sign-ins and stay outside."""
    env = {}
    for key, names in (("user.name", ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME")), ("user.email", ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"))):
        try:
            value = subprocess.run(["git", "config", "--get", key], cwd=project, capture_output=True, text=True, timeout=10,
                                   check=False).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            value = ""
        if value:
            env.update(dict.fromkeys(names, value))
    return env


def _answers(base_url: str) -> bool:
    url = urlparse(base_url)
    try:
        with socket.create_connection((url.hostname or "", url.port or 80), timeout=2):
            return True
    except OSError:
        return False


def wake(app: Any, base_url: str, wait_s: float = 90.0) -> None:
    """Start the installed model service once, as a question to Sakura does."""
    if _answers(base_url):
        return
    from .service import ModelServiceError

    try:
        app.model_service.start()
    except (ModelServiceError, OSError) as exc:
        raise CodingError(f"the local model is off and did not start: {exc}") from exc
    until = time.monotonic() + wait_s
    while not _answers(base_url):
        if time.monotonic() > until:
            raise CodingError("the local model was started but does not answer yet. Try again in a minute")
        time.sleep(1)
