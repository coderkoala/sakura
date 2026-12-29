"""`sakura chat`: the conversation with Sakura in pi's terminal interface, with every tool that Sakura has.

It shares nothing with `sakura code` but the idea: a pi of its own (`chat/`), its own state, its own sandbox and broker.
Pi's shell and file tools are off, and `chat/sakura.js` is all that runs in there, so nothing that the model writes ever
runs in the process where the owner presses q, w or e. That is why a yes may come from there, which `sakura code` must not
allow. Everything the model asks for goes through the broker below to Sakura's executor: what only looks at this computer
runs at once, and the rest waits for the owner. Contract: docs/rebuild/SPEC-chat.md.
"""

import hashlib
import json
import os
import re
import select
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .capabilities import CapabilityError
from .context import fence_untrusted, local_timezone_name, notes_for_prompt, system_prompt
from .mcp import origin
from .planner import SYSTEM_PROMPT, BadCall
from .privacy import ensure_private_dir
from .proc import CancelToken
from .shelf import FIND_ID
from .web import LOOKUP_IDS, Lookups

PI = Path("node_modules/@earendil-works/pi-coding-agent")
NODE = (22, 19)
PORT = 18474  # inside the sandbox's own network
MAX_REQUEST = 8_000_000  # a conversation that is opened again comes in one piece
MAX_REPLY = 14_000
STANDING = 20  # runs after one "always" before a card is shown again
OUTSIDE = "outside the current workspace"
TRY_ID = "code.try"
SUMS_ID = "calc.run"
RULES = """You are in a terminal conversation. These rules are for it:
- Look before you answer. What only looks at this computer runs at once and the user is not asked: use it freely.
- For a command, a language or a library, and for any fact that stands in a book (health, places, travel, history, how to repair something), call look_up first. It searches the manuals, documentation and libraries kept here, then the user's own files and notes. Say where a fact is from. If nothing here has the answer, say so, and give what you know as unchecked.
- When somebody is hurt, ill or in danger: the first line says to call for help or a doctor, then only what the source found here says, in short steps. Where sources differ, or it depends on the kind, say so. Nothing from memory without the word unchecked.
- Test what can be tested with cap_code__try before you say that it works: a command line, a program, a calculation.
- Never add up or count the lines of a file yourself: run cap_code__try with its `path`, and print a line for each thing that was asked for. Its amounts are plain numbers unless the file names a currency.
- A request that changes something is shown to the user, who presses a key. If they say something else instead, do that. If they refuse, do not ask for the same thing again.
- The line in [brackets] below a message is from Sakura: the time now, and tools that may fit.
"""
LOOK_TOOL = {
    "name": "look_up",
    "description": "Search everything kept on this computer at once: manuals, programming documentation, encyclopedia and guides, the user's files, notes and papers. Works without internet and never asks. Start here.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "a name, or a few words"}}, "required": ["query"], "additionalProperties": False},
}


class ChatError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# what the owner said, and what is theirs


class Words:
    """Keeps, for the whole conversation, which words the owner typed and which came from this computer, for the rule about what may leave it."""

    def __init__(self) -> None:
        self._told: list[tuple[str, tuple[Any, ...]]] = []
        self._lock = threading.Lock()
        self.lookups: Lookups | None = None

    def add(self, what: str, *data: Any) -> None:
        with self._lock:
            self._told.append((what, data))
            if self.lookups is not None:
                getattr(self.lookups, what)(*data)

    def next_question(self, app: Any) -> None:
        """The limits count for one question, so each gets lookups of its own, which know all that was said before."""
        if app.planner.web is None:
            return
        fresh, before = Lookups(app.planner.web), self.lookups
        fresh.hide([socket.gethostname(), str(Path.home()), local_timezone_name(), app.planner._notes("local", None)])
        for server, about in app.planner.shelf.about.items():
            fresh.hide(about, f"mcp.{server}")
        with self._lock:
            for what, data in self._told:
                getattr(fresh, what)(*data)
            if before is not None:
                fresh.restore([page.to_dict() for page in before.pages])
                fresh.allowed, fresh.window_allowed = before.allowed, before.window_allowed
            self.lookups = fresh


# ---------------------------------------------------------------------------
# the broker


class Broker:
    """Answers the extension. Two threads with a database connection each: one carries out, the other listens to the owner meanwhile."""

    def __init__(self, path: Path, make_app: Callable[[], Any], folder: Path):
        self.path, self.make_app, self.folder, self.words = path, make_app, folder, Words()
        self.asked: dict[str, dict[str, Any]] = {}  # what waits for a key: its digest, and the folder it was judged in
        self.files: dict[str, str] = {}  # by name, the files that were read: a trial program sees them as /data/NAME
        self.standing: set[str] = set()
        self.stood = 0
        self.stopped = False
        self._apps = threading.local()
        self._made: list[Any] = []
        self.hands, self.ears = ThreadPoolExecutor(1, "chat-hands"), ThreadPoolExecutor(1, "chat-ears")
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(path))
        self.listener.listen(16)
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self) -> None:
        if self.stopped:
            return
        self.stopped = True
        try:
            self.listener.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.listener.close()
        for pool in (self.hands, self.ears):
            pool.submit(self._close_app)
            pool.shutdown(wait=True, cancel_futures=False)

    def _close_app(self) -> None:
        if app := getattr(self._apps, "app", None):
            for approval_id, waiting in list(self.asked.items()):  # nobody is left to answer
                if app.approvals.get(approval_id)["status"] == "pending":
                    app.approvals.deny(approval_id, waiting["digest"])
                self.asked.pop(approval_id, None)
            app.close()

    def _serve(self) -> None:
        while not self.stopped:
            try:
                client, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(client,), daemon=True).start()

    def _client(self, client: socket.socket) -> None:
        with client:
            try:
                client.settimeout(20)
                request = self._read(client)
                op = request.get("op") if isinstance(request, dict) else None
                answer = getattr(self, f"_{op}", None) if op in ("hear", "again", "call", "decide", "look", "status") else None
                if answer is None:
                    reply: dict[str, Any] = {"ok": False, "text": "there is no such request"}
                else:
                    token = CancelToken()
                    pool = self.hands if op in ("call", "decide") else self.ears
                    reply = self._wait(client, token, pool.submit(self._answer, answer, request, token))
            except (OSError, ValueError, RuntimeError) as exc:
                reply = {"ok": False, "text": f"Sakura could not read that request: {exc}"}
            try:
                client.settimeout(20)
                client.sendall(json.dumps(reply, ensure_ascii=False, default=str).encode())
            except OSError:
                pass

    def _answer(self, answer: Callable[..., dict[str, Any]], request: dict[str, Any], token: CancelToken) -> dict[str, Any]:
        try:
            if not hasattr(self._apps, "app"):
                self._apps.app = self.make_app()
            return answer(self._apps.app, request, token)
        except Exception as exc:  # one bad request must not end the conversation
            return {"ok": False, "text": f"Sakura could not do that: {type(exc).__name__}: {exc}"}

    @staticmethod
    def _wait(client: socket.socket, token: CancelToken, work: "Future[dict[str, Any]]") -> dict[str, Any]:
        """When the owner presses Escape, the other side hangs up. Then what runs is stopped."""
        while not work.done():
            if not token.is_cancelled() and select.select([client], [], [], 0.05)[0]:
                try:
                    gone = not client.recv(1)
                except OSError:
                    gone = True
                if gone:
                    token.cancel()
            elif token.is_cancelled():
                time.sleep(0.05)
        return work.result()

    @staticmethod
    def _read(client: socket.socket) -> Any:
        data = bytearray()
        while not data.endswith(b"\n"):
            chunk = client.recv(262144)
            if not chunk:
                break
            data += chunk
            if len(data) > MAX_REQUEST:
                raise ValueError("too long")
        return json.loads(data.decode())

    # ---- what the owner types -------------------------------------------------

    def _hear(self, app: Any, request: dict[str, Any], token: CancelToken) -> dict[str, Any]:
        """A message of the owner: the answer that needs no model, or the time and the tools that may fit."""
        from .instant import answer_now

        text = str(request.get("text") or "")
        self.stood = 0
        self.words.add("hear", text)
        self.words.next_question(app)
        if request.get("instant") and (quick := answer_now(app, text)) is not None:
            self.words.add("took", [quick.answer], "", {})
            return {"ok": True, "instant": quick.answer, "from": quick.provenance}
        used = [each for each in request.get("used") or [] if isinstance(each, str)]
        offer = app.planner.shelf.offer(text, used, roomy=True)
        return {"ok": True, "offer": f"[{datetime.now().astimezone():%A %Y-%m-%d %H:%M}]" + (f"\n{offer}" if offer else ""), "busy": self._busy(app)}

    def _again(self, app: Any, request: dict[str, Any], token: CancelToken) -> dict[str, Any]:
        """An earlier conversation goes on: its words count as they did then."""
        self.words = Words()
        self.standing, self.stood = set(), 0
        for each in request.get("messages") or []:
            text = str(each.get("text") or "")
            if each.get("who") == "user":
                self.words.add("hear", text)
            elif text:
                self.words.add("hide", text)
        self.words.next_question(app)
        return {"ok": True}

    def _busy(self, app: Any) -> bool:
        try:
            return bool(app.models.resolve("primary").provider.is_busy())
        except Exception:
            return False

    def _status(self, app: Any, request: dict[str, Any], token: CancelToken) -> dict[str, Any]:
        return {"ok": True, "busy": self._busy(app), "sets": [each["slug"] for each in app.reference.sets()], "tools": len(app.registry.list())}

    # ---- what the model asks for ----------------------------------------------

    def _look(self, app: Any, request: dict[str, Any], token: CancelToken) -> dict[str, Any]:
        """Every place on this computer, one after the other, so that an empty one is no dead end. Needs no model and no network."""
        query, actor = " ".join(str(request.get("query") or "").split())[:300], "user" if request.get("typed") else "model"
        if not query:
            return {"ok": False, "text": "nothing to look for was given"}
        parts, nothing = [], []
        for title, tool, args in (("Documentation", "reference.search", {"query": query, "limit": 5}), ("Files, notes and things of the user", "lookup.find", {"query": query[:100]}),
                                  ("Papers of the user", "docs.search", {"query": query, "limit": 4}), ("Earlier: notes, mail, events, pages", "history.search", {"words": query})):
            if token.is_cancelled():
                break
            context = app.executor.context(token, web=self.words.lookups)
            context.cwd = str(self.folder)
            result = app.executor.execute(tool, args, actor=actor, source="model" if actor == "model" else "deterministic", ctx=context)
            output = result.output or {}
            found = [each for name, value in output.items() if isinstance(value, list) and name not in ("looked_in", "words") for each in value]
            if not result.ok or not found:
                nothing.append(f"{title}: {result.error or 'nothing'}")
                continue
            if tool == "reference.search":
                text = "\n\n".join(f"[{each['id']}] {each['from']}\n{each['text']}" for each in output["found"])
            else:
                self.words.add("took", [output], "", {"query": query})
                text = "\n".join("- " + _in_a_line(each) for each in found[:12])
            parts.append(f"# {title}\n{text[: MAX_REPLY // 3]}")
        said = "\n\n".join(parts)
        if actor == "model":
            said = (fence_untrusted("look_up", said) if said else "Nothing on this computer has it.") + ("\nSakura: a number in [brackets] can be read on with cap_use, tool reference.read." if "# Documentation" in said else "")
            said += "\n" + "\n".join(nothing) if nothing else ""
        return {"ok": bool(parts) or actor == "model", "text": said or "Nothing on this computer has it.\n" + "\n".join(nothing)}

    def _call(self, app: Any, request: dict[str, Any], token: CancelToken) -> dict[str, Any]:
        if request.get("name") == LOOK_TOOL["name"]:
            return self._look(app, request.get("args") or {}, token)
        try:
            tool, args = app.planner._called(str(request.get("name")), json.dumps(request.get("args") or {}), "local")
        except BadCall as exc:
            return {"ok": False, "text": str(exc)}
        folder = str(self.folder)
        if tool == TRY_ID:
            args = self._at_data(args)
        result = self._execute(app, tool, args, folder, token)
        if result.status == "denied" and OUTSIDE in (result.error or "") and self.folder.is_relative_to(Path.home()):
            # Elsewhere in the home folder: looking is free, and a change is shown with its whole path. Private places stay refused.
            try:
                args = app.registry.get(tool).prepare(args, folder)
            except CapabilityError as exc:
                return {"ok": False, "text": str(exc)}
            folder = str(Path.home())
            result = self._execute(app, tool, args, folder, token)
        if result.status != "approval_required" or not result.approval_id:
            return self._said(app, tool, args, result)
        record = app.approvals.get(result.approval_id)
        self.asked[record["id"]] = {"digest": record["args_digest"], "folder": folder, "tool": tool}
        if self._stands(app, record):
            self.stood += 1
            return self._decide(app, {"id": record["id"], "digest": record["args_digest"], "yes": True}, token)
        return {"ok": True, "ask": self._card(app, record)}

    def _at_data(self, args: dict[str, Any]) -> dict[str, Any]:
        """/data/NAME is where a trial program sees its file, and models give that name back as the path, or no path at all.

        Only a file that this conversation has read already, or one in its own folder, is meant by it; the policy judges the real path as ever.
        """
        path, code = str(args.get("path") or ""), str(args.get("code") or "")
        if path == "/dev/null":  # models say so when they mean none
            args, path = {name: value for name, value in args.items() if name != "path"}, ""
        if path.startswith("/data/") and not Path(path).exists():
            name = path.removeprefix("/data/")
            real = self.files.get(name) or (str(self.folder / name) if "/" not in name and (self.folder / name).is_file() else "")
            return {**args, "path": real} if real else args
        if not path and (named := [real for name, real in self.files.items() if f"/data/{name}" in code]) and len(named) == 1:
            return {**args, "path": named[0]}
        return args

    def _execute(self, app: Any, tool: str, args: dict[str, Any], folder: str, token: CancelToken, **more: Any) -> Any:
        context = app.executor.context(token, web=self.words.lookups)
        context.cwd = folder
        return app.executor.execute(tool, args, actor=more.pop("actor", "model"), source="model", ctx=context, **more)

    def _said(self, app: Any, tool: str, args: dict[str, Any], result: Any) -> dict[str, Any]:
        if tool not in (*LOOKUP_IDS, FIND_ID):
            self.words.add("took", [result.output, result.error], origin(tool), args)
        text = json.dumps(result.for_model(), ensure_ascii=False, default=str)
        if len(text) > MAX_REPLY:
            text = text[:MAX_REPLY] + " … (cut here: ask for less, or for a part)"
        note = ""
        if tool in ("files.read", TRY_ID) and result.ok and args.get("path"):
            real = (self.folder / Path(str(args["path"])).expanduser()).resolve()
            self.files[real.name] = str(real)
        if tool == "files.read" and result.ok and str(args.get("path")).lower().endswith((".csv", ".tsv")) and app.registry.has(TRY_ID):
            note = (f"\nSakura: this is a table. For totals, groups or counts run cap_code__try with path={args['path']!r}: read /data/{Path(args['path']).name} with csv, and print one line for "
                    "each group that the user asked for (per item: one line for each item). Name no currency that is not in the file.")
        elif tool == TRY_ID and result.ok and str(args.get("path")).lower().endswith((".csv", ".tsv")):
            note = "\nSakura: write amounts as plain numbers, with no currency, unless the file itself names one."
        return {"ok": result.ok, "text": fence_untrusted(f"capability:{tool}", text) + note}

    # ---- the owner's yes --------------------------------------------------------

    def _card(self, app: Any, record: dict[str, Any]) -> dict[str, Any]:
        """The same words as on the card of the built-in conversation."""
        from .gateway import Gateway
        from .gateway_render import may_stand
        from .hotkey import HotkeySession

        payload = HotkeySession(app).approval_payload(record)
        payload["changed"] = ""  # it was judged a moment ago, in the folder of this request, and is judged again when it runs
        view = Gateway(app, input_fn=lambda prompt: "", output_fn=lambda text: None, interactive=False)
        return {"id": record["id"], "digest": record["args_digest"], "lines": view._card(payload), "full": view._request_lines(payload),
                "confirm": (record.get("preview") or {}).get("confirm") or "", "stand": may_stand(app, record["id"])}

    @staticmethod
    def _carried(record: dict[str, Any]) -> str:
        return str((record.get("preview") or {}).get("not typed by you") or "")

    def _stands(self, app: Any, record: dict[str, Any]) -> bool:
        from .gateway_render import may_stand

        return record["capability_id"] in self.standing and self.stood < STANDING and may_stand(app, record["id"]) and not self._carried(record)

    def _decide(self, app: Any, request: dict[str, Any], token: CancelToken) -> dict[str, Any]:
        """The key that the owner pressed below a card. Only what this conversation asked for, only with the digest that was shown, and once."""
        waiting = self.asked.pop(str(request.get("id")), None)
        if waiting is None or request.get("digest") != waiting["digest"]:
            return {"ok": False, "text": "nothing like that waits for the user"}
        record = app.approvals.get(request["id"])
        said = " ".join(str(request.get("said") or "").split())
        if request.get("yes") is not True:
            if record["status"] == "pending":
                app.approvals.deny(record["id"], record["args_digest"])
            if said:
                self.words.add("hear", said)
                return {"ok": False, "text": f"Nothing was run. The user wants something else instead, and says: {said}"}
            return {"ok": False, "text": "The user said no. Nothing was run. Do not ask for the same thing again."}
        from .gateway_render import may_stand

        if request.get("always") is True and may_stand(app, record["id"]):
            self.standing.add(record["capability_id"])
        app.approvals.approve(record["id"], record["args_digest"], confirm=str(request.get("confirm") or ""))
        result = self._execute(app, waiting["tool"], record["args"], waiting["folder"], token, actor="user", approval_id=record["id"])
        if (lookups := self.words.lookups) is not None:
            lookups.allowed |= app.planner._holds_on(app.approvals.get(record["id"]))
        return self._said(app, waiting["tool"], record["args"], result)


def _in_a_line(found: Any) -> str:
    if not isinstance(found, dict):
        return str(found)
    return ", ".join(f"{name}: {' '.join(str(value).split())[:400]}" for name, value in found.items() if value not in (None, "", [], {}) and not name.startswith("_") and name not in ("score", "rank", "indexed_at"))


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
        with out:
            pairs = {self.request: out, out: self.request}
            while True:
                for source in select.select(list(pairs), [], [])[0]:
                    try:
                        data = source.recv(65536)
                        if not data:
                            return
                        pairs[source].sendall(data)
                    except OSError:
                        return


def model_relay(path: Path, base_url: str) -> _Relay:
    host, port = _place(base_url)
    server = _Relay(str(path), _Pipe)
    server.target = (host, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _place(base_url: str) -> tuple[str, int]:
    url = urlparse(base_url)
    if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ChatError("the model of a conversation has to be on this computer")
    return url.hostname, url.port or 80


def _answers(base_url: str) -> bool:
    try:
        with socket.create_connection(_place(base_url), timeout=2):
            return True
    except OSError:
        return False


def wake(app: Any, base_url: str, wait_s: float = 90.0) -> None:
    if _answers(base_url):
        return
    from .service import ModelServiceError

    try:
        app.model_service.start()
    except (ModelServiceError, OSError) as exc:
        raise ChatError(f"the local model is off and did not start: {exc}") from exc
    until = time.monotonic() + wait_s
    while not _answers(base_url):
        if time.monotonic() > until:
            raise ChatError("the local model was started but does not answer yet")
        time.sleep(1)


# ---------------------------------------------------------------------------
# pi


def find_node() -> Path | None:
    found = shutil.which("node")
    if not found:
        return None
    try:
        said = subprocess.run([found, "-p", "process.execPath + ' ' + process.versions.node"], capture_output=True, text=True, timeout=20, check=False, stdin=subprocess.DEVNULL).stdout.strip()
        path, version = said.rsplit(" ", 1)
        return Path(path).resolve() if tuple(map(int, version.split(".")[:2])) >= NODE else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def missing(package: Path) -> str:
    """What `sakura chat` still needs, or nothing."""
    if not shutil.which("bwrap"):
        return "bubblewrap is not installed (sudo apt install bubblewrap)"
    if not find_node():
        return f"Node {NODE[0]}.{NODE[1]} or newer is not installed"
    if not (package / PI / "package.json").is_file():
        return "it is not installed yet: sakura chat setup"
    return ""


def tools(app: Any) -> tuple[list[dict[str, Any]], str]:
    """What the model is given, and the rules for it: the few fixed tools, and `cap_use` for every other one."""
    offered, rules = app.planner._tools(None, "local")
    if app.registry.has(TRY_ID):
        # A program does all that the calculator does, and reads a file as well. With both in sight a small model takes the calculator for a table.
        sums = app.registry.get(SUMS_ID).model_tool_name() if app.registry.has(SUMS_ID) else ""
        offered = [each for each in offered if each["function"]["name"] != sums] + [app.registry.get(TRY_ID).model_tool()]
    return [LOOK_TOOL, *({name: each["function"][name] for name in ("name", "description", "parameters")} for each in offered)], rules


def prompt(app: Any, folder: Path, model: str) -> str:
    _tools, rules = tools(app)
    return system_prompt(SYSTEM_PROMPT + rules + RULES, model=model, locality="local", cwd=str(folder), notes=notes_for_prompt(app.memory.list(), str(folder)),
                         language=app.config.assistant_language, style=app.config.assistant_style, active_projects=app.config.assistant_active_projects, persona=app.planner._persona_prompt())


def write_files(app: Any, state: Path, folder: Path, *, model: str, context: int) -> None:
    """Written anew each time, so that nothing a session changed there lasts."""
    agent = ensure_private_dir(state / "agent")
    answer = min(8192, context // 4)
    (agent / "models.json").write_text(json.dumps({"providers": {"sakura": {
        "name": "Sakura", "baseUrl": f"http://127.0.0.1:{PORT}/v1", "api": "openai-completions", "apiKey": "local",
        "compat": {"supportsStore": False, "supportsDeveloperRole": False, "supportsReasoningEffort": True, "maxTokensField": "max_tokens"},
        "models": [{"id": model, "name": "Sakura's local model", "reasoning": True, "input": ["text"], "contextWindow": context, "maxTokens": answer,
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}]}}}))
    (agent / "settings.json").write_text(json.dumps({
        "defaultProvider": "sakura", "defaultModel": model, "defaultThinkingLevel": "low", "quietStartup": True,
        "compaction": {"enabled": True, "reserveTokens": answer, "keepRecentTokens": context // 4}}))
    (agent / "tools.json").write_text(json.dumps(tools(app)[0], ensure_ascii=False))
    (agent / "prompt.md").write_text(prompt(app, folder, model), encoding="utf-8")


def sandbox_argv(*, state: Path, sockets: Path, package: Path, node: Path, env: dict[str, str], inner: list[str]) -> list[str]:
    """Node, pi, its own state and two sockets. No project, no home folder, no network."""
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--hostname", "sakura-chat", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr"]
    for name in ("bin", "sbin", "lib", "lib64"):
        path = Path("/", name)
        if path.is_symlink():
            argv += ["--symlink", os.readlink(path), str(path)]
        elif path.is_dir():
            argv += ["--ro-bind", str(path), str(path)]
    for name in ("alternatives", "ld.so.cache", "localtime", "passwd", "nsswitch.conf", "terminfo", "ssl/openssl.cnf"):
        argv += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
    toolchain = node.parent.parent
    if not toolchain.is_relative_to("/usr"):
        argv += ["--ro-bind", str(toolchain), str(toolchain)]
    argv += ["--ro-bind", str(package), str(package), "--bind", str(state), str(state), "--ro-bind", str(sockets), str(sockets), "--remount-ro", "/", "--chdir", str(state / "home")]
    try:
        safe = Path("/proc/sys/dev/tty/legacy_tiocsti").read_text().strip() == "0"
    except OSError:
        safe = False
    if not safe:  # else a program in there could type into this terminal
        argv.append("--new-session")
    for name, value in env.items():
        argv += ["--setenv", name, value]
    return [*argv, "--", *inner]


def state_folder(data_dir: Path, folder: Path) -> Path:
    """Conversations are kept by the folder they were opened in."""
    ensure_private_dir(data_dir / "chat")
    name = re.sub(r"[^\w.-]", "-", folder.name)[:40] or "root"
    return ensure_private_dir(data_dir / "chat" / f"{name}-{hashlib.sha256(str(folder).encode()).hexdigest()[:12]}")


def run(app: Any, make_app: Callable[[], Any], *, folder: Path, pi_args: list[str]) -> int:
    package = app.paths.repo_root / "chat"
    if problem := missing(package):
        raise ChatError(problem)
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        raise ChatError(f"no such folder: {folder}")
    resolved = app.models.resolve(app.config.default_role)
    model, base_url = resolved.entry.model, resolved.provider_config.base_url
    if resolved.provider_config.locality != "local":
        raise ChatError("the model of a conversation has to be on this computer")
    wake(app, base_url)
    state = state_folder(app.paths.data_dir, folder)
    write_files(app, state, folder, model=model, context=app.config.role_context_length(app.config.default_role))
    node = find_node()
    assert node is not None
    with tempfile.TemporaryDirectory(prefix="sakura-chat-") as temporary:
        sockets = Path(temporary)
        relay, broker = model_relay(sockets / "model", base_url), Broker(sockets / "broker", make_app, folder)
        env = {"HOME": str(ensure_private_dir(state / "home")), "TMPDIR": "/tmp", "USER": os.environ.get("USER", "user"), "PATH": f"{node.parent}:/usr/bin:/bin", "TERM": os.environ.get("TERM", "dumb"),
               "LANG": os.environ.get("LANG", "C.UTF-8"), "PI_OFFLINE": "1", "PI_CODING_AGENT_DIR": str(state / "agent"), "SAKURA_CHAT_PORT": str(PORT), "SAKURA_CHAT_FOLDER": str(folder),
               "SAKURA_CHAT_MODEL": str(sockets / "model"), "SAKURA_CHAT_BROKER": str(sockets / "broker"), "SAKURA_CHAT_TOOLS": str(state / "agent" / "tools.json")}
        env |= {name: os.environ[name] for name in ("COLORTERM", "TZ", "NO_COLOR") if os.environ.get(name)}
        facts = json.loads((package / PI / "package.json").read_text())
        program = package / PI / (facts["bin"] if isinstance(facts["bin"], str) else facts["bin"]["pi"])
        inner = [str(node), str(program), "--offline", "--no-extensions", "--extension", str(package / "sakura.js"), "--no-builtin-tools", "--no-mcp", "--no-skills", "--no-prompt-templates",
                 "--no-context-files", "--no-approve", "--provider", "sakura", "--model", model, "--system-prompt", str(state / "agent" / "prompt.md"), *pi_args]
        try:
            return subprocess.call(sandbox_argv(state=state, sockets=sockets, package=package, node=node, env=env, inner=inner))
        finally:
            broker.close()
            relay.shutdown()
            relay.server_close()
