"""Tools from MCP servers: programs that the owner named in `mcp.toml`, and whose tools they have seen.

The rules are in docs/rebuild/SPEC-mcp.md. In short: nothing starts that is not in that file, no tool exists that was not shown to the owner, every call
asks unless the owner said that the tool only looks, and what comes back is data.

The protocol (modelcontextprotocol.io) has two ways to begin. Since version 2026-07-28 there is no greeting: every request says which version it speaks.
Before that, a connection began with `initialize`. `Connection` tries the new way first, as the specification asks for.
"""

import hashlib
import json
import os
import re
import select
import signal
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator
from urllib.parse import unquote

from . import __version__, declared
from .capabilities import ArgSpec, ArgValidationError, Capability, CapabilityContext, CapabilityError, is_sensitive_path
from .declared import CONTROL, NAME, NAME_RULE, DeclarationError
from .db import utc_now
from .privacy import redact_secrets, write_private_json
from .proc import CancelToken
from .schema import problem
from .verify import VerificationResult
from .webpage import terms
from .words import visible

NEWEST = "2026-07-28"
WITH_GREETING = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
OTHER_VERSION, NO_SUCH_METHOD = -32022, -32601
CLIENT = {"name": "sakura", "version": __version__}
START_S = 60.0  # npx may have to fetch the server first
SILENT_S = 5.0  # an older server may say nothing before it was greeted
END_S = 1.5
MOST_BYTES = 8 * 1024 * 1024  # of one message
MOST_TOOLS, MOST_PAGES = 200, 20
MOST_ARGS, MOST_DEFINITION, MOST_TEXT, MOST_ABOUT = 64 * 1024, 24 * 1024, 12_000, 160
TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
ARGUMENT_NAME = re.compile(r"[A-Za-z0-9_.$-]{1,64}")
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# What every program needs, and nothing that could be a secret.
ENVIRONMENT = ("HOME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "USER", "LOGNAME", "SHELL", "TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME")
PINNED = ("name", "title", "description", "inputSchema", "annotations")  # of a tool: what the owner sees and what the model is told
CLIENT_CAPABILITIES = {"elicitation": {"form": {}}}  # modern per-request capability: form questions only
LEGACY_CAPABILITIES = {"elicitation": {}}  # older handshake: elicitation, form mode
MOST_QUESTION_ROUNDS = 5
MOST_QUESTION_FIELDS = 20
MOST_QUESTION_SCHEMA = 32 * 1024
MOST_QUESTION_MESSAGE = 1200
SECRET_FIELD = re.compile(r"pass(word|code)?|secret|token|api[ _-]?key|card|ccv|cvc|cvv|pin\b|one[- ]?time", re.I)

TEMPLATE = """\
# Programs that give Sakura more tools, over the Model Context Protocol (MCP). Each one runs on this computer with your rights.
# After a change: `sakura mcp trust NAME` starts one, shows its tools and asks you. Until then Sakura does not use it.

[servers.files]
about = "my documents: letters, lists, trips"                  # what it is for, in your words. This is how the model knows when to use it
# The whole path of the program (`command -v npx`), then one word each, there is no shell. npx downloads a package at its first start. Name the version:
# without one, it runs whatever is newest today.
command = ["/usr/bin/npx", "-y", "@modelcontextprotocol/server-filesystem@2.5.0", "/home/you/Documents"]
# Tools that only look. They run without asking, all others ask every time.
looks = [
  "read_text_file", "read_multiple_files", "list_directory", "list_directory_with_sizes", "directory_tree", "search_files", "get_file_info",
  "list_allowed_directories",
]
# Tools that Sakura does not get. Here: an old name of read_text_file, and two destructive tools.
leave_out = ["read_file", "delete_file", "delete_directory"]
env = []                                                       # names of variables to pass on, such as "GITHUB_TOKEN". Their values stay in your environment.
timeout_s = 60                                                 # for one call
"""


class McpError(CapabilityError):
    """A server could not be used. `code` is the number it gave for that, if any."""

    def __init__(self, message: str, code: int | None = None, data: Any = None):
        super().__init__(message)
        self.code, self.data = code, data


# ---------------------------------------------------------------------------
# mcp.toml


@dataclass(frozen=True)
class McpServer:
    name: str
    command: tuple[str, ...]
    env: tuple[str, ...] = ()
    about: str = ""  # what it is for, in the owner's words
    looks: frozenset[str] = frozenset()
    leave_out: frozenset[str] = frozenset()
    timeout_s: float = 60.0


@dataclass(frozen=True)
class McpConfig:
    path: Path
    servers: dict[str, McpServer] = field(default_factory=dict)
    problem: str = ""  # why the file was ignored


def load_mcp(path: Path) -> McpConfig:
    """The declared servers. A file with any mistake in it gives no servers at all, and says why."""
    try:
        data = declared.read(path) or {}
        declared.only_keys(data, {"servers"}, "the file")
        servers = declared.table(data.get("servers", {}), "servers")
        return McpConfig(path, {name: _server(name, value) for name, value in servers.items()})
    except DeclarationError as exc:
        return McpConfig(path, problem=str(exc))


def _server(name: str, value: Any) -> McpServer:
    where = f"server {name!r}"
    if not NAME.fullmatch(name):
        raise DeclarationError(f"{where}: {NAME_RULE}")
    table = declared.table(value, where)
    declared.only_keys(table, {"about", "command", "env", "looks", "leave_out", "timeout_s"}, where)
    about = table.get("about", "")
    if not isinstance(about, str) or CONTROL.search(about) or len(about) > MOST_ABOUT:
        raise DeclarationError(f"{where}: about must be one line of up to {MOST_ABOUT} characters")
    command = table.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(word, str) and word for word in command):
        raise DeclarationError(f'{where}: command must be a list of words, for example ["/usr/bin/npx", "-y", "a-server@1.2.3"]')
    if not command[0].startswith("/"):
        raise DeclarationError(f"{where}: the program needs its whole path, such as /usr/bin/npx")
    for word in command:
        if CONTROL.search(word):
            raise DeclarationError(f"{where}: command may not contain line breaks or control characters")
        if word.startswith("~") or re.search(r"\$\{?[A-Za-z_]", word):
            raise DeclarationError(f"{where}: {word!r} means something only to a shell, and there is none. Write it out")
        if redact_secrets(word)[1]:
            raise DeclarationError(f"{where}: command seems to hold a secret, which every program here could read. Pass it on with env")
    names = _texts(table, "env", where)
    for each in names:
        if not VARIABLE.fullmatch(each):
            raise DeclarationError(f"{where}: env has the names of variables only. Their values stay in your environment")
    looks, leave_out = frozenset(_texts(table, "looks", where)), frozenset(_texts(table, "leave_out", where))
    for each in looks | leave_out:
        if not TOOL_NAME.fullmatch(each):
            raise DeclarationError(f"{where}: {each!r} cannot be the name of a tool")
    if looks & leave_out:
        raise DeclarationError(f"{where}: {', '.join(sorted(looks & leave_out))} cannot be in looks and in leave_out")
    return McpServer(name, tuple(command), tuple(names), about.strip().rstrip("."), looks, leave_out, declared.seconds(table.get("timeout_s", 60), 1, 3600, f"{where}: timeout_s"))


def _texts(table: dict[str, Any], key: str, where: str) -> list[str]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(each, str) for each in value):
        raise DeclarationError(f"{where}: {key} must be a list of names")
    return value


# ---------------------------------------------------------------------------
# one running server


class Connection:
    """One server that was started. A thread takes in what it writes, and each request waits for its own answer."""

    def __init__(self, server: McpServer, cancel: CancelToken | None = None):
        self.server = server
        self.version = ""
        self.says = {}  # what the server calls itself
        self.tools: dict[str, dict[str, Any]] = {}
        self.tools_may_have_changed = False
        self.unusable = 0  # tools that cannot be used here
        self._silent = False  # it let a request run out of time and has said nothing since
        self._began = time.monotonic()
        try:
            self._spawn()
            self._agree(cancel)
            self.list_tools(cancel)
        except BaseException:
            self.close()
            raise

    # ---- the program ------------------------------------------------------

    def _spawn(self) -> None:
        env = {name: os.environ[name] for name in (*ENVIRONMENT, *self.server.env) if name in os.environ}
        lacking = [name for name in self.server.env if name not in env]
        if lacking:
            raise McpError(f"{self.server.name} needs {', '.join(lacking)} in the environment, and it is not set")
        try:
            self._process = subprocess.Popen(
                self.server.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=Path.home(), start_new_session=True,
            )
        except OSError as exc:
            raise McpError(f"{self.server.name} could not be started: {self.server.command[0]}: {exc.strerror}") from exc
        self._answers: dict[int, dict[str, Any]] = {}
        self._news = threading.Condition()
        self._writing = threading.Lock()
        self._number = 0
        self._ended = ""  # why nothing more will come
        self._closed = False
        self._errors: deque[str] = deque(maxlen=40)
        self._elicit_ask: Callable[[dict[str, Any]], Any] | None = None
        self._elicit_tool = ""
        self._calling = threading.Lock()
        os.set_blocking(self._process.stdin.fileno(), False)
        self._readers = [
            (threading.Thread(target=read, args=(stream,), daemon=True), stream)
            for read, stream in ((self._take_errors, self._process.stderr), (self._take_in, self._process.stdout))
        ]
        for reader, _ in self._readers:
            reader.start()

    def _take_errors(self, stream: Any) -> None:
        for line in iter(lambda: stream.readline(4096), b""):
            self._errors.append(line.decode("utf-8", "replace").rstrip())

    def _take_in(self, stream: Any) -> None:
        why = "it ended"
        for line in iter(lambda: stream.readline(MOST_BYTES + 1), b""):
            if len(line) > MOST_BYTES:
                why = f"it sent more than {MOST_BYTES // 1024 // 1024} MB at once"
                self._signal(signal.SIGTERM)
                break
            try:
                message = json.loads(line)
            except (ValueError, RecursionError):
                continue  # some servers print a greeting for people
            for each in message if isinstance(message, list) else [message]:
                if isinstance(each, dict):
                    self._handle(each)
        self._readers[0][0].join(0.3)  # its last words may explain it
        with self._news:
            self._ended = why
            self._news.notify_all()

    def _handle(self, message: dict[str, Any]) -> None:
        number, method, self._silent = message.get("id"), message.get("method"), False
        if method is None:
            with self._news:
                if isinstance(number, int) and ("result" in message or "error" in message):
                    self._answers[number] = message
                    self._news.notify_all()
        elif number is None:
            self.tools_may_have_changed |= method == "notifications/tools/list_changed"
        elif method == "elicitation/create" and self._elicit_ask is not None:
            self._answer_elicit(number, message.get("params"))
        else:  # it wants something from Sakura: to ask the model, to ask the user, to know folders
            refusal = {"error": {"code": NO_SUCH_METHOD, "message": "Sakura does not offer this"}}
            try:
                self._write({"jsonrpc": "2.0", "id": number, **({"result": {}} if method == "ping" else refusal)})
            except McpError:
                pass

    def _answer_elicit(self, number: Any, params: Any) -> None:
        """A server of the older kind asks the user directly. The question is shown, and its answer (or refusal) goes back."""
        ask = self._elicit_ask
        try:
            question = elicitation_question(self.server.name, self._elicit_tool, {"method": "elicitation/create", "params": params})
            given = ask(question) if ask is not None else None
            response = _validated_answer(question, given)
            payload: dict[str, Any] = {"jsonrpc": "2.0", "id": number, "result": response}
        except Exception as exc:  # no questioner, refused question or a bad answer: the server is told, and the turn goes on
            said = redact_secrets(visible(str(exc) or "Sakura could not show this question"))[0][:400]
            payload = {"jsonrpc": "2.0", "id": number, "error": {"code": NO_SUCH_METHOD if ask is None else -32602, "message": said}}
        try:
            self._write(payload)
        except McpError:
            pass

    def _write(self, message: dict[str, Any], within_s: float = 5.0) -> None:
        data, deadline = json.dumps(message, ensure_ascii=False).encode() + b"\n", time.monotonic() + within_s
        with self._writing:
            while data:
                try:
                    data = data[os.write(self._process.stdin.fileno(), data):]
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise McpError(f"{self.server.name} does not read what it is sent") from None
                    select.select([], [self._process.stdin], [], 0.05)
                except (OSError, ValueError) as exc:
                    raise McpError(self._why_it_ended()) from exc

    def _why_it_ended(self) -> str:
        # A write can fail with BrokenPipe as soon as the server closes stdin, often before the stderr reader has
        # collected the server's final words. Give the child and that reader a moment so its own explanation is kept.
        if hasattr(self, "_readers"):
            try:
                self._process.wait(0.5)
            except (subprocess.TimeoutExpired, OSError):
                pass
            errors_reader = self._readers[0][0]
            if errors_reader is not threading.current_thread():
                errors_reader.join(0.5)
        ended = self._ended
        said = redact_secrets(visible(" / ".join(line for line in list(self._errors)[-3:] if line)))[0]
        return f"{self.server.name} does not run any more: {ended or 'it ended'}" + (f". It said: {said[:400]}" if said else "")

    def _signal(self, which: int) -> None:
        try:
            os.killpg(self._process.pid, which)  # with everything it started
        except (ProcessLookupError, PermissionError):
            pass

    @property
    def alive(self) -> bool:
        """Whether to ask it again. One that hangs is started anew: it was told that nobody waits for that answer any more."""
        return not self._ended and not self._silent and self._process.poll() is None

    def close(self) -> None:
        """Its input ends, which tells it to end as well. What does not listen is stopped. Done once: later its number may belong to another program."""
        if not hasattr(self, "_process") or self._closed:
            return
        try:
            self._process.stdin.close()
        except OSError:
            pass
        for which in (None, signal.SIGTERM, signal.SIGKILL):
            if which is not None:
                self._signal(which)
            try:
                self._process.wait(END_S)
                break
            except subprocess.TimeoutExpired:
                continue
        for which in (signal.SIGTERM, signal.SIGKILL):  # what it left behind. Its output ends when the last of them has
            self._signal(which)
            for reader, stream in self._readers:
                reader.join(END_S / 3)
                if not reader.is_alive():
                    stream.close()
            if all(stream.closed for _, stream in self._readers):
                break
        self._closed = True

    # ---- the protocol -------------------------------------------------------

    def _send(self, method: str, params: dict[str, Any]) -> int:
        with self._news:
            self._number += 1
            number = self._number
        if self.version in ("", NEWEST) and method != "initialize":
            params = {**params, "_meta": {
                "io.modelcontextprotocol/protocolVersion": NEWEST, "io.modelcontextprotocol/clientInfo": CLIENT,
                "io.modelcontextprotocol/clientCapabilities": CLIENT_CAPABILITIES,
            }}
        self._write({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        return number

    def _wait(self, numbers: Iterable[int], within_s: float, cancel: CancelToken | None) -> tuple[int, dict[str, Any]] | None:
        """The first of these requests that is answered. None when the time is over."""
        numbers, deadline = tuple(numbers), time.monotonic() + within_s
        with self._news:
            while True:
                for number in numbers:
                    if number in self._answers:
                        return number, self._answers.pop(number)
                if self._ended:
                    raise McpError(self._why_it_ended())
                if cancel is not None and cancel.is_cancelled():
                    self._no_longer_wanted(numbers, "cancelled")
                    raise McpError("cancelled")
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                self._news.wait(min(left, 0.05))

    def _no_longer_wanted(self, numbers: Iterable[int], why: str) -> None:
        for number in numbers:
            try:
                self._write({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": number, "reason": why}}, 0.5)
            except McpError:
                return

    def _result(self, message: dict[str, Any], allow_input: bool = False) -> dict[str, Any]:
        error, result = message.get("error"), message.get("result")
        if error is not None:
            facts = error if isinstance(error, dict) else {}
            said = " ".join(redact_secrets(visible(str(facts.get("message") or "no reason given")))[0].split())
            raise McpError(f"{self.server.name} refused: {said[:400]}", facts.get("code"), facts.get("data"))
        if not isinstance(result, dict):
            raise McpError(f"{self.server.name} gave an answer that is not one")
        kind = result.get("resultType", "complete")
        if kind == "input_required":
            if allow_input:
                return result
            raise McpError(f"{self.server.name} wants to ask something back first, and Sakura does not offer that")
        if kind != "complete":
            raise McpError(f"{self.server.name} gave an answer of an unknown kind: {str(kind)[:40]!r}")
        return result

    def _request_raw(self, method: str, params: dict[str, Any], within_s: float, cancel: CancelToken | None = None, *, allow_input: bool = False) -> dict[str, Any]:
        number = self._send(method, params)
        answer = self._wait([number], within_s, cancel)
        if answer is None:
            self._silent = True
            self._no_longer_wanted([number], "no answer in time")
            raise McpError(f"{self.server.name} did not answer within {within_s:g} seconds. What it was asked to do may still happen")
        return self._result(answer[1], allow_input=allow_input)

    def request(self, method: str, params: dict[str, Any], within_s: float, cancel: CancelToken | None = None) -> dict[str, Any]:
        return self._request_raw(method, params, within_s, cancel)

    def _left(self) -> float:
        return max(0.0, self._began + START_S - time.monotonic())

    def _agree(self, cancel: CancelToken | None) -> None:
        """Find out which version the server speaks. The old way of beginning is only for a server that does not know the new one."""
        asked = self._send("server/discover", {})
        try:
            answer = self._wait([asked], min(SILENT_S, self._left()), cancel)
        except McpError:
            if cancel is not None and cancel.is_cancelled():
                raise
            self.close()  # an old one may end at a first word that it does not know
            self._spawn()
            return self._greet([], cancel)
        if answer is None:  # slow to start, or old and silent. Whichever answer comes first settles it
            return self._greet([asked], cancel)
        return self._settle(answer[1], cancel)

    def _settle(self, message: dict[str, Any], cancel: CancelToken | None) -> None:
        """What the answer to `server/discover` says."""
        try:
            result = self._result(message)
            versions = result.get("supportedVersions")
        except McpError as exc:
            if exc.code != OTHER_VERSION:
                return self._greet([], cancel)
            versions = exc.data.get("supported") if isinstance(exc.data, dict) else None
            result = {}
        versions = [visible(str(each)) for each in versions] if isinstance(versions, list) else []
        if result and NEWEST in versions:
            self.version, self.says = NEWEST, _dict((result.get("_meta") or {}).get("io.modelcontextprotocol/serverInfo"))
        elif set(versions) & set(WITH_GREETING):
            self._greet([], cancel)
        else:
            raise McpError(f"{self.server.name} speaks no version that Sakura knows: {', '.join(versions)[:200] or 'it names none'}")

    def _greet(self, also: list[int], cancel: CancelToken | None) -> None:
        greeted = self._send("initialize", {"protocolVersion": WITH_GREETING[0], "capabilities": LEGACY_CAPABILITIES, "clientInfo": CLIENT})
        while True:
            answer = self._wait([*also, greeted], self._left(), cancel)
            if answer is None:
                raise McpError(f"{self.server.name} did not say anything within {START_S:g} seconds")
            if answer[0] == greeted:
                break
            if "result" in answer[1]:  # it was only slow, and it knows the new way
                return self._settle(answer[1], cancel)
            also = []
        result = self._result(answer[1])
        version = visible(str(result.get("protocolVersion")))
        if version not in WITH_GREETING:
            raise McpError(f"{self.server.name} speaks no version that Sakura knows: {version[:40]}")
        self.version, self.says = version, _dict(result.get("serverInfo"))
        self._write({"jsonrpc": "2.0", "method": "notifications/initialized"})

    # ---- tools ----------------------------------------------------------------

    def list_tools(self, cancel: CancelToken | None = None) -> None:
        self.tools_may_have_changed = False
        self.unusable = 0
        found: dict[str, dict[str, Any]] = {}
        cursor: dict[str, Any] = {}
        for _ in range(MOST_PAGES):
            result = self.request("tools/list", cursor, max(5.0, self._left()), cancel)
            for tool in result.get("tools") if isinstance(result.get("tools"), list) else ():
                if usable(tool) and len(found) < MOST_TOOLS:
                    found.setdefault(tool["name"], {name: tool[name] for name in PINNED if name in tool})
                else:
                    self.unusable += 1
            if result.get("nextCursor") is None:
                break
            cursor = {"cursor": result["nextCursor"]}
        self.tools = found

    def call(self, name: str, args: dict[str, Any], cancel: CancelToken | None = None, ask: Callable[[dict[str, Any]], Any] | None = None) -> dict[str, Any]:
        """Call a tool. When it asks the user something first (MCP 2026-07-28 multi round-trip requests, or an older server's
        direct elicitation request), the question is shown through `ask`, its answer is validated and returned, and the call
        is tried again with `inputResponses` and the exact `requestState` the server gave."""
        with self._calling:
            self._elicit_ask, self._elicit_tool = ask, name
            try:
                payload: dict[str, Any] = {"name": name, "arguments": args}
                asked = 0
                while True:
                    result = self._request_raw("tools/call", payload, self.server.timeout_s, cancel, allow_input=True)
                    kind = result.get("resultType", "complete")
                    if kind == "complete":
                        return result
                    if kind != "input_required":
                        raise McpError(f"{self.server.name} gave an answer of an unknown kind: {str(kind)[:40]!r}")
                    asked += 1
                    if asked > MOST_QUESTION_ROUNDS:
                        raise McpError(f"{self.server.name} asked too many questions before running {name}")
                    requests = result.get("inputRequests")
                    has_state = "requestState" in result
                    if requests is None and not has_state:
                        raise McpError(f"{self.server.name} asked for more input without saying what it needs")
                    responses: dict[str, Any] = {}
                    if requests is not None:
                        if not isinstance(requests, dict) or not requests:
                            raise McpError(f"{self.server.name} asked for more input without saying what it needs")
                        if ask is None:
                            raise McpError(f"{self.server.name} wants to ask a question before and there is no terminal here to show it")
                        questions = [(str(key), elicitation_question(self.server.name, name, request)) for key, request in requests.items()]
                        for key, question in questions:
                            responses[key] = _validated_answer(question, ask(question))
                    payload = {"name": name, "arguments": args, "inputResponses": responses}
                    if has_state:
                        payload["requestState"] = result.get("requestState")
            finally:
                self._elicit_ask, self._elicit_tool = None, ""


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def usable(tool: Any) -> bool:
    """Whether this can be a tool at all: a name, arguments that are an object with plain names, and nothing of an unreasonable size."""
    return (
        isinstance(tool, dict) and isinstance(tool.get("name"), str) and TOOL_NAME.fullmatch(tool["name"]) is not None
        and isinstance(tool.get("inputSchema"), dict) and tool["inputSchema"].get("type", "object") == "object"
        and isinstance(tool.get("description", ""), str) and len(json.dumps(tool, default=str)) <= MOST_DEFINITION
        and all(ARGUMENT_NAME.fullmatch(key) for key in _dict(tool["inputSchema"].get("properties")))  # Sakura repeats these in its own words
    )


# ---------------------------------------------------------------------------
# what the owner has seen


class McpAccess:
    """The owner's servers, what they trusted of each, and those that run now."""

    def __init__(self, config: McpConfig, seen: Path):
        self.config = config
        self.seen = seen  # the file with the tools as they were shown
        self._running: dict[str, Connection] = {}
        self._lock = threading.Lock()

    def _load(self) -> dict[str, Any]:
        try:
            return _dict(_dict(json.loads(self.seen.read_text(encoding="utf-8"))).get("servers"))
        except (OSError, ValueError):
            return {}

    def trusted(self, server: McpServer) -> dict[str, dict[str, Any]]:
        """The tools as the owner saw them, by name. None of them when the program is another one now."""
        facts = _dict(self._load().get(server.name))
        if facts.get("command") != list(server.command) or facts.get("env") != list(server.env):
            return {}
        return {tool["name"]: tool for tool in facts.get("tools") or () if usable(tool)}

    def state(self, server: McpServer) -> str:
        """What keeps a server from being used, or nothing."""
        if server.name not in self._load():
            return "not trusted yet"
        return "" if self.trusted(server) else "not trusted: its command, its variables or its tools are others now"

    def trust(self, server: McpServer, connection: Connection) -> None:
        servers = {**self._load(), server.name: {
            "command": list(server.command), "env": list(server.env), "when": utc_now(), "version": connection.version, "tools": list(connection.tools.values()),
        }}
        write_private_json(self.seen, {"servers": servers})

    def forget(self, name: str) -> bool:
        servers = self._load()
        if servers.pop(name, None) is None:
            return False
        write_private_json(self.seen, {"servers": servers})
        return True

    def connection(self, server: McpServer, cancel: CancelToken | None = None) -> Connection:
        """The running server, started at the first use."""
        with self._lock:
            running = self._running.get(server.name)
            if running is not None and not running.alive:
                running.close()
                running = None
            if running is None:
                running = self._running[server.name] = Connection(server, cancel)
            if running.tools_may_have_changed:
                running.list_tools(cancel)
            return running

    def call(self, server: McpServer, tool: dict[str, Any], args: dict[str, Any], cancel: CancelToken | None,
             ask: Callable[[dict[str, Any]], Any] | None = None) -> dict[str, Any]:
        connection = self.connection(server, cancel)
        now = connection.tools.get(tool["name"])
        if now != tool:
            what = "does not offer this tool any more" if now is None else "describes this tool in other words than those you trusted"
            raise McpError(f"{server.name} {what}, so nothing was run. The user can look at it: sakura mcp trust {server.name}")
        return connection.call(tool["name"], args, cancel, ask=ask)

    def close(self) -> None:
        with self._lock:
            for connection in self._running.values():
                connection.close()
            self._running.clear()


# ---------------------------------------------------------------------------
# capabilities


def in_short(text: str, most: int = 240) -> str:
    """The beginning of a description, up to the end of a sentence."""
    text = " ".join(visible(text).split())
    if len(text) <= most:
        return text
    cut = text[:most]
    end = max(cut.rfind(mark) for mark in (". ", "! ", "? "))
    return cut[: end + 1] if end > most // 3 else cut.rsplit(" ", 1)[0] + " ..."


def origin(capability_id: str) -> str:
    """The server that a capability belongs to, as in mcp.github. What it returned is no secret to itself."""
    return ".".join(capability_id.split(".")[:2]) if capability_id.startswith("mcp.") else ""


def not_typed(capability: Capability, args: dict[str, Any], ctx: CapabilityContext) -> list[str]:
    """The words that such a request would carry out of here, although the user did not type them. One or two letters are no word: `md`."""
    if ctx.web is None:
        return []
    given = set(terms(capability.given))
    return [word for word in ctx.web.private_words(" ".join(strings(args)), origin(capability.id)) if word not in given and len(word) > 2]


def capability_id(server: str, tool: str) -> str:
    """`createIssue` of the server github is mcp.github.create_issue."""
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", tool).lower().replace(".", "_")
    return f"mcp.{server}.{name if name[0].isalpha() else 't' + name}"


def mcp_capabilities(access: McpAccess) -> Iterator[Capability]:
    taken: set[str] = set()
    for server in access.config.servers.values():
        for tool in access.trusted(server).values():
            name = capability_id(server.name, tool["name"])
            if tool["name"] not in server.leave_out and name not in taken:
                taken.add(name)
                yield _capability(access, server, tool, name)


def strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, each in value.items():
            yield str(key)
            yield from strings(each)
    elif isinstance(value, list):
        for each in value:
            yield from strings(each)


def names_a_secret(text: str) -> str:
    """The path to keys or passwords in an argument: all of it, or one of its words, as in `cat ~/.ssh/id_rsa`."""
    text = unquote(text)
    words = [word for word in re.split(r"[\s\"'`,;:=()<>|&]+", text) if "/" in word or word.startswith(".")]
    for word in [text, *words]:
        try:
            whole = Path(word).expanduser()
            if is_sensitive_path(whole) or word is text and is_sensitive_path(whole.resolve()):
                return word[:200]
        except (RuntimeError, ValueError, OSError):  # not a path at all
            continue
    return ""


def as_text(result: dict[str, Any]) -> tuple[str, list[str]]:
    """What a tool returned, as text, and what of it cannot be shown as text."""
    parts, left_out = [], []
    for item in result.get("content") if isinstance(result.get("content"), list) else ():
        kind, inner = _dict(item).get("type"), _dict(_dict(item).get("resource"))
        if kind == "text":
            parts.append(str(item.get("text", "")))
        elif kind == "resource" and "text" in inner:
            parts.append(f"{inner.get('uri', '')}\n{inner['text']}")
        elif kind == "resource_link":
            parts.append(f"{item.get('name', '')}: {item.get('uri', '')}")
        else:
            left_out.append(f"{str(kind)[:20]} ({str(_dict(item).get('mimeType') or inner.get('mimeType') or 'unknown kind')[:60]})")
    if not any(part.strip() for part in parts) and "structuredContent" in result:
        parts = [json.dumps(result["structuredContent"], ensure_ascii=False)]
    text = redact_secrets(visible("\n".join(parts)))[0]
    return text if len(text) <= MOST_TEXT else text[:MOST_TEXT] + f"\n...[{len(text) - MOST_TEXT:,} more characters]", left_out


def found_nothing(text: str) -> bool:
    """Whether a result reads like an empty one: `[]`, `0 results`, `No matches found for ...`. When this is wrong, the model only gets a hint too many."""
    return len(text) < 800 and re.match(r"\W*(?:(?:no|0(?![.,]\d)|zero|nothing|none|not)\b|$)", text, re.I) is not None


def _capability(access: McpAccess, server: McpServer, tool: dict[str, Any], name: str) -> Capability:
    looks, schema = tool["name"] in server.looks, tool["inputSchema"]
    properties = _dict(schema.get("properties"))
    required = schema.get("required") if isinstance(schema.get("required"), list) else []

    def check(args: dict[str, Any]) -> dict[str, Any]:
        said = problem(args, schema)
        if said:
            raise ArgValidationError(f"{tool['name']}: {said}")
        try:
            size = len(json.dumps(args, allow_nan=False))
        except (TypeError, ValueError) as exc:
            raise ArgValidationError(f"{tool['name']}: {exc}") from exc
        if size > MOST_ARGS:
            raise ArgValidationError(f"{tool['name']}: more than {MOST_ARGS // 1024} kB of arguments")
        for text in strings(args):
            secret = names_a_secret(text)
            if secret:
                raise ArgValidationError(f"refusing sensitive path: {secret}")
        return args

    def preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        return {
            "mutates": not looks,
            "effect": f"use {tool['name']} of the MCP server {server.name}: {in_short(tool.get('description', ''), 160) or 'it does not say what that does'}",
            "on": f"the program {Path(server.command[0]).name} here. Sakura cannot see what it sends elsewhere",
        }

    def binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
        """An approval is void when the program or what the owner saw of the tool is another one."""
        return hashlib.sha256(json.dumps([server.command, server.env, tool], sort_keys=True).encode()).hexdigest()

    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        result = access.call(server, tool, args, ctx.cancel_token, ask=getattr(ctx, "ask_user", None))
        text, left_out = as_text(result)
        output = {"server": server.name, "text": text, **({"not shown": left_out} if left_out else {})}
        if result.get("isError"):
            raise CapabilityError(f"{server.name} reported an error: {' '.join(text.split())[:400] or 'without a word'}", output)
        return output

    return Capability(
        id=name,
        description=in_short(tool.get("description", "")) or f"{tool['name']} of {server.name}",
        args={
            key: ArgSpec("json", in_short(str(_dict(each).get("description") or ""), 200), required=key in required, schema=each, root=schema)
            for key, each in properties.items()
        },
        risk=frozenset({"external"} if looks else {"external", "modify"}),
        permission=f"use the MCP server {server.name}, a program that runs with your rights",
        idempotency="not known to Sakura",
        rollback="not known to Sakura",
        preview_fn=preview,
        run_fn=run,
        verify_fn=lambda ctx, args, output: VerificationResult(True, f"{server.name} reported no error. Sakura cannot check what it did"),
        timeout_s=server.timeout_s + START_S,
        normalize_fn=check,
        binding_fn=binding,
        on_shelf=True,
        paths=False,
        only_looks=looks,
        given=" ".join([*server.command, str(Path.home())]),
    )


# ---------------------------------------------------------------------------
# a server's own question


def _question_text(value: Any, most: int) -> str:
    text = redact_secrets(visible(str(value or "")))[0].strip()
    return text if len(text) <= most else text[: most - 1].rstrip() + "…"


def _choice_value_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def question_choices(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Allowed values of a field, as value and label, from enum or oneOf/anyOf with const."""
    options: Any = spec.get("enum")
    if not isinstance(options, list):
        for key in ("oneOf", "anyOf"):
            ways = spec.get(key)
            if isinstance(ways, list) and ways and all(isinstance(way, dict) and "const" in way for way in ways):
                return [{"value": way["const"], "label": _question_text(way.get("title") or _choice_value_text(way["const"]), 120)} for way in ways[:50]]
        return []
    return [{"value": value, "label": _question_text(_choice_value_text(value), 120)} for value in options[:50]]


def elicitation_question(server: str, tool: str, request: Any) -> dict[str, Any]:
    """A safe, flattened form of one elicitation/create form request. Anything unsupported is refused by name."""
    if not isinstance(request, dict):
        raise McpError(f"{server} asked something that is not a question")
    method = request.get("method")
    if method != "elicitation/create":
        raise McpError(f"{server} asked for {str(method)[:60] or 'something unnamed'}, which Sakura does not offer")
    params = request.get("params")
    if not isinstance(params, dict):
        raise McpError(f"{server} asked a question without its words")
    mode = params.get("mode", "form")
    if mode != "form":
        raise McpError(f"{server} asked to use a web page for a question, which Sakura does not offer")
    schema = params.get("requestedSchema")
    if schema is None:
        schema = {"type": "object", "properties": {}}
    if not isinstance(schema, dict):
        raise McpError(f"{server} asked a question with fields Sakura cannot show")
    try:
        if len(json.dumps(schema, ensure_ascii=False)) > MOST_QUESTION_SCHEMA:
            raise ValueError
    except (TypeError, ValueError, RecursionError):
        raise McpError(f"{server} asked a question with fields Sakura cannot show") from None
    properties = schema.get("properties", {})
    if not isinstance(properties, dict) or len(properties) > MOST_QUESTION_FIELDS:
        raise McpError(f"{server} asked a question with fields Sakura cannot show")
    required = schema.get("required") if isinstance(schema.get("required"), list) else []
    fields: list[dict[str, Any]] = []
    for name, raw in properties.items():
        if not isinstance(name, str) or not name.strip() or len(name) > 64 or visible(name) != name or any(ch in name for ch in "\n\r\t"):
            raise McpError(f"{server} asked a question with a field name Sakura cannot show")
        if not isinstance(raw, dict):
            raise McpError(f"{server} asked a question with fields Sakura cannot show")
        raw_type = raw.get("type")
        if isinstance(raw_type, list):
            raw_type = next((kind for kind in raw_type if isinstance(kind, str) and kind != "null"), "json")
        choices = question_choices(raw)
        if raw_type == "array":
            items = raw.get("items") if isinstance(raw.get("items"), dict) else {}
            choices = question_choices(items)
            kind = "choices" if choices else "json"
        elif choices:
            kind = "choice"
        elif raw_type in ("string", "integer", "number", "boolean"):
            kind = raw_type
        else:
            kind = "json"
        title = _question_text(raw.get("title") or name, 160)
        description = _question_text(raw.get("description") or "", 400)
        careful = bool(SECRET_FIELD.search(" ".join([name, title, description])))
        fields.append({
            "name": name, "title": title, "description": description, "kind": kind, "choices": choices,
            "required": name in required, "careful": careful,
            **({"default": raw["default"]} if "default" in raw else {}),
        })
    message = _question_text(params.get("message") or "The server asks a question.", MOST_QUESTION_MESSAGE)
    return {"server": server, "tool": tool, "message": message, "fields": fields, "schema": schema}


def _default_text(value: Any) -> str:
    return _question_text(_choice_value_text(value), 120)


def question_lines(question: dict[str, Any]) -> list[str]:
    lines = [question["message"], "", f"Asked by the MCP server {question['server']} before running {question['tool']}."]
    if not question["fields"]:
        lines.append("It asks for a yes or no only.")
        return lines
    for field in question["fields"]:
        need = "required" if field["required"] else "optional"
        kind = {"choice": "one choice", "choices": "choices, comma separated", "boolean": "true or false", "integer": "whole number", "number": "number", "json": "JSON"}.get(field["kind"], "text")
        where = field["name"] if field["title"] == field["name"] else f"{field['name']}"
        label = field["title"] if field["title"] == field["name"] else f"{field['title']} ({where})"
        careful = "; looks like a secret, answer only if you trust this server" if field.get("careful") else ""
        lines.append(f"- {label}: {kind}, {need}{careful}")
        if field["description"]:
            lines.append(f"    {field['description']}")
        if field["choices"]:
            lines.append("    choices: " + " | ".join(choice["label"] for choice in field["choices"]))
        if "default" in field:
            lines.append(f"    default: {_default_text(field['default'])}")
    return lines


def _field_value(field: dict[str, Any], raw: str) -> Any:
    """One typed answer from a line the user typed."""
    text = raw.strip()
    method = field["kind"]
    if not text:
        if "default" in field:
            return field["default"]
        if not field["required"]:
            return _MISSING
        raise ValueError("this field is required")
    choices = field.get("choices") or []

    def pick(piece: str) -> Any:
        folded = piece.strip().casefold()
        for choice in choices:
            if folded == choice["label"].casefold() or folded == _choice_value_text(choice["value"]).casefold():
                return choice["value"]
        if not choices:
            return piece.strip()
        raise ValueError("choose one of: " + ", ".join(choice["label"] for choice in choices))

    if method == "boolean":
        lowered = text.casefold()
        if lowered in ("y", "yes", "true", "1"):
            return True
        if lowered in ("n", "no", "false", "0"):
            return False
        raise ValueError("answer true or false")
    if method == "integer":
        try:
            if text.lower().startswith("+"):
                text = text[1:]
            return int(text)
        except ValueError:
            raise ValueError("answer with a whole number") from None
    if method == "number":
        try:
            return int(text) if re.fullmatch(r"[+-]?\d+", text) else float(text)
        except ValueError:
            raise ValueError("answer with a number") from None
    if method == "choice":
        return pick(text)
    if method == "choices":
        return [pick(piece) for piece in text.split(",") if piece.strip()]
    if method == "json":
        try:
            return json.loads(text)
        except ValueError as exc:
            raise ValueError(f"answer with JSON: {exc}") from None
    return text


_MISSING = object()


def parse_field_answer(field: dict[str, Any], raw: Any) -> tuple[bool, Any]:
    """Parse one answer line for a question field; returns (present, value). Raises ValueError on a bad value."""
    value = _field_value(field, "" if raw is None else str(raw))
    if value is _MISSING:
        return False, None
    return True, value


def field_prompt(field: dict[str, Any]) -> str:
    return _field_prompt(field)


def _field_prompt(field: dict[str, Any]) -> str:
    if field["choices"]:
        hint = " | ".join(choice["label"] for choice in field["choices"])
    else:
        hint = {"boolean": "true/false", "integer": "whole number", "number": "number", "json": "JSON"}.get(field["kind"], "text")
    default = f" [default: {_default_text(field['default'])}]" if "default" in field else ""
    optional = "" if field["required"] else " (optional)"
    return f"  {field['title']} ({hint}){optional}{default}: "


def ask_question_terminal(question: dict[str, Any], input_fn: Callable[[str], str], show: Callable[[list[str]], Any], tell: Callable[[str], Any] | None = None) -> dict[str, Any]:
    """Show the server's question and its fields, ask the user, validate, and return an ElicitResult. A closed input is cancel."""
    for _attempt in range(3):
        if show(question_lines(question)) is False:
            return {"action": "cancel"}
        content: dict[str, Any] = {}
        try:
            if not question["fields"]:
                answer = input_fn("Accept this answer? [y/N] ").strip().casefold()
                return {"action": "accept", "content": {}} if answer in ("y", "yes") else {"action": "decline"}
            for field in question["fields"]:
                raw = input_fn(_field_prompt(field))
                value = _field_value(field, raw)
                if value is not _MISSING:
                    content[field["name"]] = value
        except (EOFError, KeyboardInterrupt):
            return {"action": "cancel"}
        except ValueError as exc:
            message = f"That answer did not work: {exc}"
            (tell or (lambda line: show([line])))(message)
            continue
        said = problem(content, question["schema"])
        if not said:
            return {"action": "accept", "content": content}
        (tell or (lambda line: show([line])))(f"That answer did not fit the question: {said}")
    return {"action": "cancel"}


def _validated_answer(question: dict[str, Any], given: Any) -> dict[str, Any]:
    if given is None:
        return {"action": "cancel"}
    if isinstance(given, str):
        given = {"action": given}
    if not isinstance(given, dict):
        raise McpError("the user's answer was not one Sakura could send")
    action = given.get("action")
    if action not in ("accept", "decline", "cancel"):
        raise McpError("the user's answer was not one Sakura could send")
    if action != "accept":
        return {"action": action}
    content = given.get("content") if isinstance(given.get("content"), dict) else {}
    said = problem(content, question["schema"])
    if said:
        raise McpError(f"the answer did not fit {question['server']}'s question: {said}")
    return {"action": "accept", "content": content}


# ---------------------------------------------------------------------------
# for people


def mcp_lines(access: McpAccess) -> list[str]:
    """What is declared and what of it Sakura uses."""
    config = access.config
    if config.problem:
        return [f"error: {config.path} is ignored: {config.problem}"]
    if not config.servers:
        return [f"No MCP servers are declared in {config.path}.", "An example to start from: sakura mcp template"]
    lines = []
    for server in config.servers.values():
        tools = [name for name in access.trusted(server) if name not in server.leave_out]
        state = access.state(server)
        lines.append(f"{server.name}: " + (f"{state}. To see its tools and decide: sakura mcp trust {server.name}" if state else f"{len(tools)} tools, trusted"))
        lines.append(f"  {' '.join(server.command)}")
        lines.append(f"  about: {server.about}" if server.about else "  mcp.toml does not say what it is for. With `about` the model knows when to use it")
        for name in tools:
            lines.append(f"  {capability_id(server.name, name).partition('.')[2]}  ({'only looks' if name in server.looks else 'asks every time'})")
        unknown = sorted((server.looks | server.leave_out) - set(access.trusted(server))) if tools else []
        if unknown:
            lines.append(f"  mcp.toml names tools that it does not have: {', '.join(unknown)}")
    return lines


def mcp_problem(access: McpAccess) -> str:
    """One sentence for `sakura health`, or nothing."""
    if access.config.problem:
        return f"{access.config.path} is ignored: {access.config.problem}"
    waiting = [server.name for server in access.config.servers.values() if access.state(server)]
    return f"not used until you trust them: {', '.join(waiting)} (sakura mcp trust NAME)" if waiting else ""
