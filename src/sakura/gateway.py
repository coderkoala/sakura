"""The interactive gateway: ask in plain words, or use commands.

It prints line by line, so scrollback, copying and ssh keep working; it is not a full-screen program. At a real
terminal it adds colour, live status, rendered markdown and line editing (`terminal.py`). Anywhere else, and with
`[gateway] style = "plain"`, output is plain text.
"""

import glob
import json
import os
import re
import shlex
import shutil
import signal
import sys
import textwrap
import threading
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from typing import Any, Callable, Iterator

from . import __version__
from .app import SakuraApp
from .approvals import approve_command
from .browser import BROWSER_IDS
from .browser_cli import IN_GATEWAY
from .browser_cli import in_gateway as browser_lines
from .capabilities import CapabilityError
from .config import WEB_MODES, ConfigError
from .conversations import ConversationStore, MemoryConversationStore
from .executor import ExecutionResult
from .instant import InstantAnswer, answer_now
from .manifest_bridge import (
    bridge_provenance,
    format_bridge_catalog,
    format_bridge_payload,
)
from .mcp import mcp_lines, mcp_problem
from .memory import MemoryError as NoteError
from .namespace import NAMESPACES, note_to_remember, route_argv, route_text
from .planner import Paused, PlanResult
from .plans import PLAN_ID, route_remote
from .proc import CancelToken, sigint_cancel
from .remote import remote_lines
from .render import (
    Renderer,
    capability_lines,
    json_block,
    provenance_documents,
    provenance_execution,
    provenance_memory,
    provenance_plan,
    provenance_request,
    sources_and_doubts,
)
from .tasks import TaskError
from .terminal import (
    AskView,
    LineEditor,
    Status,
    Theme,
    call_text,
    clean,
    describe_output,
    describe_status,
    echo,
    is_screen,
    last_lines,
    paint_prompt,
)
from .web_cli import status as web_status
from .web_cli import status_lines, switch

# Each command and what may follow it. A line that starts with one of these words but does not fit is a question
# if it reads like one: "help me write an email", "do you know ...".
COMMANDS: dict[str, tuple[str, ...]] = {
    "approvals": (),
    "approve": (),
    "audit": ("list", "show", "verify"),
    "browser": IN_GATEWAY,
    "capabilities": (),
    "conversations": ("delete", "list", "resume", "show"),
    "docs": ("list", "search", "status", "verify"),
    "exit": (),
    "forget": (),
    "help": ("all",),
    "jobs": ("cancel", "logs", "status"),
    "manifest": ("bridge", "commands", "namespaces", "resolve", "show", "status"),
    "mcp": ("list",),
    "memory": ("add", "delete", "list", "search"),
    "models": (),
    "new": (),
    "permissions": (),
    "quit": (),
    "remote": ("list",),
    "resume": (),
    "session": ("list", "status"),
    "status": (),
    "tasks": ("cancel", "list", "pause", "resume", "retry", "run", "show"),
    "web": WEB_MODES,
}
ALIASES = {"caps": "capabilities", "convs": "conversations", "policy": "permissions"}
REMOTE_LINES = 20  # of a remote command's output on the screen
CAPABILITY_ID = re.compile(r"[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)+")
HELP = """Ask in your own words. Sakura picks a tool, and asks before changing anything.

  Remember   remember TEXT, memory, forget ID
  Talk       new, resume, conversations (sessions are not saved; remember saves notes)
  Look       status, models, capabilities, docs search WORDS
  Act        ?sysadmin restart nginx    ?files find large PDFs
             ?git status                ?music convert a.mp3 to opus
  Elsewhere  ssh to HOST, then COMMAND, then COMMAND    remote, mcp
  Approve    approve, approvals, permissions
  Web        web, web on, web off
  Browser    browser, browser open, browser pause
  Later      jobs, tasks
  Check      audit, session, manifest

Tab completes, and the up arrow brings back earlier questions.
Ctrl-C stops an answer. Ctrl-D leaves. help all lists every command in full."""
PAINT = (
    ("provenance:", "dim"),
    ("usage:", "dim"),
    ("error", "bad"),
    ("warning", "warn"),
    ("status: succeeded", "good"),
    ("status: ", "warn"),
    ("next: ", "accent"),
    ("then: ", "accent"),
)


def reads_like_a_question(tokens: list[str]) -> bool:
    return len(tokens) >= 4 or tokens[-1].endswith("?")


@contextmanager
def _interruptible() -> Iterator[None]:
    """Let Ctrl-C interrupt a prompt, even while a running command has taken it over."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


def for_the_user(result: ExecutionResult) -> Any:
    """What a result has to say to the user. A page is in the window next to them, and names with "_" are Sakura's own notes."""
    if not isinstance(result.output, dict):
        return result.output
    return {} if result.capability_id in BROWSER_IDS else {name: value for name, value in result.output.items() if not name.startswith("_")}


class Gateway:
    def __init__(
        self,
        app: SakuraApp,
        *,
        input_fn: Callable[[str], str] | None = None,
        output_fn: Callable[[str], None] | None = None,
        interactive: bool | None = None,
    ):
        self.app = app
        self.interactive = sys.stdin.isatty() if interactive is None else interactive
        self._default_output = output_fn is None
        self.output_fn = output_fn or (lambda text: print(text))
        self.screen = (
            self.interactive
            and input_fn is None
            and output_fn is None
            and app.config.gateway_style == "auto"
            and is_screen(sys.stdin)
            and is_screen(sys.stdout)
        )
        self.theme = Theme(self.screen and not os.environ.get("NO_COLOR"))
        self.editor = LineEditor(self._complete, app.conversations.recent_questions()) if self.screen else None
        self.input_fn = input_fn or (self.editor.read if self.editor else input)
        self.renderer = Renderer(
            self.write,
            self.input_fn,
            interactive=self.interactive,
            page_lines=app.config.gateway_page_lines,
            width=app.config.gateway_width,
        )
        self.conversation_id: str | None = None
        self.history = MemoryConversationStore()  # this gateway's live turns; never written to disk
        self._waiting: str | None = None  # the approval the model asked for last
        self._paused: Paused | None = None  # and the question that led to it, until another one is asked

    def write(self, text: str = "") -> None:
        """Show plain text. At a terminal it is made safe, and coloured when the screen is on."""
        if self.interactive:
            text = clean(text)
        self.output_fn(self._paint(text) if self.screen else text)

    def _paint(self, line: str) -> str:
        """Colour for a finished plain line, so that no command has to know about the screen."""
        theme = self.theme
        if line.startswith("+") and line.endswith("+"):
            title = line.strip("+-").strip()
            left, right = ("╭", "╮") if title else ("╰", "╯")
            title = f" {title} " if title else ""
            rest = "─" * (len(line) - len(title) - 2)
            return theme("dim", left) + theme("bold", title) + theme("dim", rest + right)
        if line.startswith("| ") and line.endswith(" |"):
            return theme("dim", "│ ") + self._paint(line[2:-2]) + theme("dim", " │")
        painted = next((theme(style, line) for start, style in PAINT if line.startswith(start)), None)
        if painted is not None:
            return painted
        label = re.match(r" *[a-z][a-z /]{0,20}:(?= )", line)
        return theme("dim", label.group()) + line[label.end():] if label else line

    def _fit_screen(self) -> None:
        if self.screen:
            size = shutil.get_terminal_size()
            self.renderer.width = max(40, min(size.columns, self.app.config.gateway_width))
            self.renderer.page_lines = max(self.app.config.gateway_page_lines, size.lines - 2)

    def _show(self, lines: list[str]) -> None:
        """Show lines that are already clean and coloured, a page at a time."""
        renderer = self.renderer
        Renderer(
            lambda text: self.output_fn(text),
            self.input_fn,
            interactive=self.interactive,
            page_lines=renderer.page_lines,
            width=renderer.width,
        ).emit(lines)

    def emit_block(self, lines: list[str]) -> bool:
        return self.renderer.emit(lines)

    def card_lines(self, title: str, lines: list[str]) -> list[str]:
        return self.renderer.card(title, lines)

    def write_chunk(self, text: str) -> None:
        if not text:
            return
        if self._default_output:
            sys.stdout.write(clean(text) if self.interactive else text)
            sys.stdout.flush()
        else:
            self.output_fn(text)

    def banner(self) -> list[str]:
        status = self.app.models.active_status(probe=False)
        model_text = status.model or "unconfigured"
        if status.locality:
            model_text += f" via {status.provider_id} ({status.locality})"
        manifest = self.app.manifest()
        return [
            f"Sakura {__version__} — local-first personal assistant gateway",
            f"Active role/model: primary ({model_text})",
            f"Capabilities: {len(self.app.registry.list())}  Memory items: {self.app.memory.count()}  Jobs: {len(self.app.jobs.list(limit=100))}",
            f"Optional machine manifest: {manifest.status}",
            *(f"warning: {problem}" for problem in self._ignored()),
            "Works offline. Type 'help' for commands, 'quit' to exit.",
        ]

    def _ignored(self) -> list[str]:
        """What the owner declared and Sakura does not use."""
        remote, servers = self.app.remote, mcp_problem(self.app.mcp)
        return [f"{remote.path} is ignored: {remote.problem}"] * bool(remote.problem) + [f"MCP servers: {servers}"] * bool(servers)

    def welcome(self) -> list[str]:
        """The banner for a real terminal: what is running, where, and what is waiting."""
        theme, status = self.theme, self.app.models.active_status(probe=False)
        model = clean(status.model or "no model configured").rsplit("/", 1)[-1]
        where = {"local": ", on this computer"}.get(status.locality or "", "")
        home = os.path.expanduser("~")
        folder = os.getcwd()
        if folder == home or folder.startswith(home + os.sep):
            folder = "~" + folder[len(home):]
        counts = [
            (self.app.memory.count(), "note", "notes"),
            (len(self.app.jobs.list(limit=100)), "job", "jobs"),
            (len(self.app.approvals.list("pending")), "request waiting for approval", "requests waiting for approval"),
            (len(self.app.remote.hosts), "other computer", "other computers"),
        ]
        facts = [clean(folder), datetime.now().strftime("%a %-d %b %H:%M")]
        facts += [f"{count} {one if count == 1 else many}" for count, one, many in counts if count]
        return [
            theme("accent", "✿ Sakura") + f" {__version__}  " + theme("dim", model + where),
            theme("dim", "  " + ", ".join(facts)),
            *(theme("warn", clean(f"  {problem}")) for problem in self._ignored()),
            theme("dim", "  Ask anything, or type help. Ctrl-C stops an answer, Ctrl-D leaves."),
        ]

    def run(self) -> int:
        try:
            self._run()
        except KeyboardInterrupt:  # a second Ctrl-C, before the prompt was back
            self.write("")
        return 0

    def _run(self) -> None:
        if self.screen:
            self._fit_screen()
            self._show([*self.welcome(), ""])
            preload = self.app.planner.preload() if self.app.config.gateway_preload_model else None
            if preload is not None:
                threading.Thread(target=preload, daemon=True).start()
        else:
            for line in self.banner():
                self.write(line)
        prompt = paint_prompt(self.theme, "accent", "sakura>") + " "
        leaving = False
        while True:
            try:
                line = self.input_fn(prompt)
            except EOFError:
                self.write("")
                break
            except KeyboardInterrupt:
                self.write("")
                if self.editor and self.editor.typed().strip():
                    leaving = False  # as in a shell, this only clears the line
                    continue
                if leaving or not self.screen:
                    break
                leaving = True
                self._show([self.theme("dim", "Ctrl-C again, or Ctrl-D, to leave.")])
                continue
            leaving = False
            if self.editor:
                self.editor.remember(line)
            self._fit_screen()
            if not self._handle_safely(line):
                break
            if self.screen and line.strip():
                self.write("")

    def _handle_safely(self, line: str) -> bool:
        """At a terminal, one failing command must not end the session."""
        if not self.screen:
            return self.handle_line(line)
        try:
            return self.handle_line(line)
        except KeyboardInterrupt:
            self.write("")
            self.write("error: stopped")
        except Exception as exc:
            self.write(f"error: {type(exc).__name__}: {exc}")
        return True

    def _earlier(self) -> str | None:
        """The most recent other conversation."""
        ids = [item["conversation_id"] for item in self.app.conversations.list_conversations(limit=2)]
        return next((item for item in ids if item != self.conversation_id), None)

    def _complete(self, text: str, before: list[str]) -> list[str]:
        app = self.app
        if not before:
            options = [*COMMANDS, "ask", "capability", "do", "preview", "remember", "?files", "?git", "?music", "?sysadmin"]
        elif before[0] in ("capabilities", "capability", "do", "preview") and len(before) == 1:
            options = [cap.id for cap in app.registry.list()]
        elif before[0] == "approve":
            options = [item["id"] for item in app.approvals.list("pending")]
        elif len(before) == 1 and before[0] != "resume":
            options = list(COMMANDS.get(ALIASES.get(before[0], before[0]), ()))
        elif before[0] in ("conversations", "convs", "resume"):
            options = [item["conversation_id"] for item in app.conversations.list_conversations()]
        elif before[0] == "tasks":
            options = [item["id"] for item in app.tasks.list(limit=20)]
        elif before[0] == "jobs":
            options = [item["id"] for item in app.jobs.list(limit=20)]
        else:
            options = []
        matches = [option + " " for option in sorted(options) if option.startswith(text)]
        if matches or not text.startswith(("/", "~", "./", "../")):
            return matches
        found = sorted(glob.glob(glob.escape(os.path.expanduser(text)) + "*"))
        home = os.path.expanduser("~")
        shown = ["~" + path[len(home):] if text.startswith("~") else path for path in found]
        return [name + ("/" if os.path.isdir(path) else " ") for name, path in zip(shown, found)]

    # ---- helpers ---------------------------------------------------------

    def _facts(self, facts: list[tuple[str, Any]], indent: str = "") -> list[str]:
        """`name: value` lines with the values in one column, without what is empty."""
        texts = [
            (name, clean(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)).replace("\n", " "))
            for name, value in facts
            if value not in (None, "", [], {})
        ]
        size = max((len(name) for name, _ in texts), default=0) + 2
        lines = []
        for name, value in texts:
            lines += textwrap.wrap(
                f"{indent}{name + ':':<{size}}{value}",
                width=self.renderer.width - 4,
                subsequent_indent=indent + " " * size,
                break_on_hyphens=False,
            )
        return lines

    @staticmethod
    def _preview_facts(preview: dict[str, Any]) -> tuple[str, list[tuple[str, Any]]]:
        """What a preview says would happen, and the facts behind it."""
        rest = {
            key: value
            for key, value in preview.items()
            if key not in ("argv", "capability", "confirm", "effect", "idempotency", "mutates", "permission", "risk", "rollback", "step", "steps")
        }
        argv = preview.get("argv")
        facts = [("runs", shlex.join(map(str, argv)) if argv else None)]
        facts += [(key.replace("_", " "), value) for key, value in rest.items()]
        return clean(preview.get("effect") or "").replace("\n", " "), facts

    def _request_lines(self, payload: dict[str, Any]) -> list[str]:
        """A card's text at a terminal: what will happen first, then every value an approval is bound to."""
        preview, expires_at = payload.get("preview") or {}, payload.get("expires_at")
        effect, facts = self._preview_facts(preview)
        lines = [effect[:1].upper() + effect[1:], ""] if effect else []
        steps = preview.get("steps")
        for number, step in enumerate(steps or [], start=1):
            effect, about = self._preview_facts(step)
            if step.get("mutates"):
                about.append(("undo", step.get("rollback")))
            lines += [f"{number}. {clean(step['step'])}", *self._facts([("does", effect), *about], "   "), ""]
        if not steps:
            facts.insert(1, ("arguments", payload.get("args")))
        return lines + self._facts([
            *facts,
            ("risk", ", ".join(payload.get("risk") or []) or "unspecified"),
            ("undo", None if steps else preview.get("rollback")),
            ("asked by", "the model" if payload.get("source") == "model" else "you"),
            ("reasons", "; ".join(payload.get("reasons") or [])),
            ("expires", datetime.fromisoformat(expires_at).astimezone().strftime("%H:%M:%S") if expires_at else None),
            ("decision", payload.get("decision")),
            ("digest", payload.get("args_digest")),
        ])

    def _confirm(self, payload: dict[str, Any]) -> bool | str:
        """Show the request and let the user decide: yes or no, or the text that production asks for."""
        if not self.interactive:
            return False
        wanted = (payload.get("preview") or {}).get("confirm")
        capability_id = payload.get("capability_id")
        approval_id = payload.get("approval_id")
        expires_at = None
        if approval_id:
            try:
                expires_at = self.app.approvals.get(approval_id).get("expires_at")
            except Exception:
                expires_at = None
        lines = [
            provenance_request(
                payload.get("actor"),
                payload.get("source"),
                capability_id,
                pending=True,
            ),
            f"capability: {capability_id}",
            f"risk: {', '.join(payload.get('risk') or []) or 'unspecified'}",
        ]
        if approval_id:
            lines.append(f"approval id: {approval_id}")
        if expires_at:
            lines.append(f"expires: {expires_at}")
        lines.append(f"args digest: {payload.get('args_digest')}")
        lines.append("args:")
        lines.extend("  " + line for line in json_block(payload.get("args") or {}))
        lines.append("preview:")
        lines.extend("  " + line for line in json_block(payload.get("preview") or {}))
        reasons = payload.get("reasons") or []
        if reasons:
            lines.append("reasons:")
            lines.extend(f"  - {reason}" for reason in reasons)
        how = f"[type {wanted}]" if wanted else "[y/N]"
        lines.append(f"nothing is executed unless you explicitly confirm below {how}.")
        if self.screen:
            lines = self._request_lines({**payload, "expires_at": expires_at})
        card = self.card_lines(f"Approval required: {capability_id}", lines)
        if not self.emit_block(card):
            self.write("Approval card paging stopped; no approval recorded.")
            return False
        question = f"This changes production. To approve, type {wanted}: " if wanted else "Approve these exact arguments? [y/N] "
        try:
            answer = self.input_fn(question).strip()
        except (EOFError, KeyboardInterrupt):
            return False
        if wanted:
            if answer != wanted:
                self.write(f"That is not {wanted}.")
            return answer if answer == wanted else False
        return answer.lower() in ("y", "yes")

    def _execute(self, capability_id: str, args: dict[str, Any], *, dry_run: bool = False, ask: bool = True,
                 approval_id: str | None = None, lookups: Any = None) -> ExecutionResult:
        """Run a capability for the user. Ctrl-C stops it, and the stop is recorded."""
        token = CancelToken()
        status = Status(sys.stdout, self.theme) if self.screen and not dry_run else None
        label = call_text(capability_id, args, self.app.registry)
        context = self.app.executor.context(token, lookups)

        def on_event(name: str, data: dict[str, Any]) -> None:
            """A plan's steps, shown as they happen."""
            if name == "step":
                call = call_text(data["capability_id"], data["args"], self.app.registry)
                status.show(f"{data['number']}/{data['total']} {call}")
            elif name == "step_done":
                status.clear()
                for line in self._result_lines(data["result"]):  # not paged: the next step is about to run
                    self.output_fn(line)

        if status:
            context.on_event = on_event

        def approver(payload: dict[str, Any]) -> bool | str:
            if status:
                status.clear()
            with _interruptible(), echo(True):
                approved = self._confirm(payload)
            if status and approved:
                status.show(label)
            return approved

        if status:
            status.show(label)
        try:
            with echo(not self.screen), sigint_cancel(token):
                return self.app.executor.execute(
                    capability_id,
                    args,
                    actor="user",
                    source="deterministic",
                    ctx=context,
                    dry_run=dry_run,
                    approval_id=approval_id,
                    interactive_approver=approver if self.interactive and ask else None,
                )
        finally:
            if status:
                status.clear()

    def _result_lines(self, result: ExecutionResult) -> list[str]:
        theme, good = self.theme, result.status == "succeeded"
        message = (result.verification or {}).get("message") or ""
        if result.capability_id == PLAN_ID and result.output:  # its steps are on the screen already
            left = [step["step"] for step in result.output["steps"] if step["status"] == "not run"]
            done = sum(step["status"] == "succeeded" for step in result.output["steps"])
            text = message if good else f"stopped: {done} of {len(result.output['steps'])} steps done"
            lines = ["", (theme("good", "✓ ") if good else theme("bad", "✗ ")) + theme("bold", clean(text))]
            return lines + [theme("dim", "  not run: " + clean(step)) for step in left]
        note = message if good else f"{result.status.replace('_', ' ')}: {result.error or message}"
        call = theme("bold", call_text(result.capability_id, result.args, self.app.registry))
        took = theme("dim", f"  {result.duration_ms / 1000:.1f} s") if result.duration_ms >= 100 else ""
        lines = [f"{theme('good', '✓') if good else theme('bad', '✗')} {call}{took}", "  " + theme("dim", clean(note))]
        if isinstance(result.output, dict):
            output = for_the_user(result)
            if "load_average" in output:
                lines += describe_status(output, theme)
            elif result.capability_id.startswith("remote."):
                # The name says where it ran, and the line above how it ended.
                said = {key: output.get(key) or "" for key in ("output", "errors")}
                more = f"audit show {result.audit_id}"
                lines += describe_output(
                    {key: last_lines(text, REMOTE_LINES, more) for key, text in said.items() if text not in note}, theme
                )
            else:
                lines += describe_output(output, theme, result.args)
        return lines

    def _print_execution(self, result: ExecutionResult) -> None:
        if self.screen and result.status not in ("preview", "approval_required"):
            self._show(self._result_lines(result))
            return
        if self.screen and result.status == "preview":
            policy = result.policy or {}
            decision = str(policy.get("decision") or "").replace("_", " ")
            facts = {
                "args": result.args,
                "args_digest": result.args_digest,
                "decision": {"allow": "would run without asking"}.get(decision, decision),
                "preview": result.preview,
                "reasons": policy.get("reasons"),
                "risk": (result.preview or {}).get("risk"),
            }
            self.emit_block(self.card_lines(f"Preview, not run: {result.capability_id}", self._request_lines(facts)))
            return
        if result.status == "preview":
            lines = [
                provenance_execution(result),
                f"capability: {result.capability_id}",
                f"args digest: {result.args_digest}",
                "nothing executed (dry-run preview)",
                "args:",
                *["  " + line for line in json_block(result.args or {})],
                "preview:",
                *["  " + line for line in json_block(result.preview or {})],
                "policy:",
                *["  " + line for line in json_block(result.policy or {})],
            ]
            self.emit_block(self.card_lines(f"Preview: {result.capability_id}", lines))
            return
        if result.status == "approval_required":
            lines = [
                provenance_execution(result),
                f"capability: {result.capability_id}",
                f"approval id: {result.approval_id}",
                f"args digest: {result.args_digest}",
            ]
            if result.policy and result.policy.get("reasons"):
                lines.append("reasons:")
                lines.extend(f"  - {reason}" for reason in result.policy["reasons"])
            lines.append("args:")
            lines.extend("  " + line for line in json_block(result.args or {}))
            lines.append("preview:")
            lines.extend("  " + line for line in json_block(result.preview or {}))
            lines.append(f"next: {approve_command(result.approval_id, result.args_digest, result.preview)}")
            arguments = shlex.quote(json.dumps(result.args, ensure_ascii=False, sort_keys=True))
            lines.append(f"then: sakura do {result.capability_id} --args {arguments} --approval-id {result.approval_id}")
            self.emit_block(self.card_lines(f"Approval required: {result.capability_id}", lines))
            return
        lines = [
            provenance_execution(result),
            f"capability: {result.capability_id}",
            f"status: {result.status}",
        ]
        if result.error:
            lines.append(f"error: {result.error}")
        if result.verification:
            lines.append(
                f"verification: {'passed' if result.verification.get('passed') else 'failed'} — {result.verification.get('message')}"
            )
        if result.output is not None:
            lines.append("output:")
            lines.extend("  " + line for line in json_block(for_the_user(result), sort_keys=False))
        self.emit_block(self.card_lines(f"Execution: {result.capability_id}", lines))

    def _print_plan(self, result: PlanResult, *, suppress_answer: bool = False) -> None:
        provenance = provenance_plan(result)
        if result.status == "succeeded":
            under = sources_and_doubts(result)
            if suppress_answer:
                self.emit_block([*under, provenance])
            else:
                answer_lines = (result.answer or "").splitlines() or [""]
                self.emit_block([provenance, *answer_lines, *under])
            return
        if result.status == "approval_required":
            approval = result.approval or {}
            approval_id = approval.get("approval_id")
            record = None
            if approval_id:
                try:
                    record = self.app.approvals.get(approval_id)
                except Exception:
                    record = None
            capability_id = approval.get("capability_id") or "unknown"
            lines = [provenance, f"capability: {capability_id}"]
            if approval_id:
                lines.append(f"approval id: {approval_id}")
            if record and record.get("expires_at"):
                lines.append(f"expires: {record.get('expires_at')}")
            lines.append(f"args digest: {approval.get('args_digest')}")
            policy = approval.get("policy") if isinstance(approval.get("policy"), dict) else {}
            reasons = policy.get("reasons") or []
            if reasons:
                lines.append("reasons:")
                lines.extend(f"  - {reason}" for reason in reasons)
            if record and isinstance(record.get("args"), dict):
                lines.append("args:")
                lines.extend("  " + line for line in json_block(record["args"]))
            lines.append("preview:")
            lines.extend("  " + line for line in json_block(approval.get("preview") or {}))
            lines.append(f"next: {approve_command(approval_id, approval.get('args_digest'), approval.get('preview'))}")
            if record and isinstance(record.get("args"), dict):
                arguments = shlex.quote(json.dumps(record["args"], ensure_ascii=False, sort_keys=True))
                lines.append(f"then: sakura do {capability_id} --args {arguments} --approval-id {approval_id}")
            if self.interactive and approval_id:
                lines.append(f"or here: approve {approval_id}")
            self.emit_block(self.card_lines(f"Approval required: {capability_id}", lines))
            return
        lines = [provenance, f"status: {result.status}"]
        if result.error:
            lines.append(f"error: {result.error}")
        if result.status == "model_unavailable":
            lines.append("Local model unavailable. Deterministic commands still work: help, capabilities, status, files, git, memory, jobs, audit.")
        if result.status == "model_verification_failed":
            lines.append("Model package failed verification. Run: sakura models verify [ROLE] (no fallback/substitution).")
        self.emit_block(lines)

    def _ask_planner(self, text: str) -> None:
        if self.conversation_id is None:
            self.conversation_id = ConversationStore.new_id()
        self._run_planner(partial(self.app.planner.ask, text, conversation_id=self.conversation_id, conversation_store=self.history))

    def _run_planner(self, ask: Callable[..., PlanResult]) -> None:
        if self.screen:
            result = ask_on_screen(self.app, ask, self.theme, self.renderer.width)
        else:
            result = self._ask_plainly(ask)
        self._paused = result.paused
        if result.paused:
            self._waiting = result.paused.approval_id

    def _ask_plainly(self, ask: Callable[..., PlanResult]) -> PlanResult:
        token = CancelToken()
        chunks = 0

        def on_text(chunk: str) -> None:
            nonlocal chunks
            if chunk:
                chunks += 1
                self.write_chunk(chunk)

        with sigint_cancel(token):
            result = ask(on_text=on_text, cancel_token=token)
        if chunks:
            self.write("")
        self._print_plan(result, suppress_answer=bool(chunks))
        if result.status in (
            "succeeded",
            "approval_required",
            "cancelled",
            "timed_out",
            "max_steps_exceeded",
        ):
            ttft = f"{result.ttft_ms}ms" if result.ttft_ms is not None else "n/a"
            elapsed = f"{result.elapsed_ms}ms" if result.elapsed_ms is not None else "n/a"
            streamed = "yes" if result.streamed else "no"
            completion = result.usage.get("completion_tokens") if isinstance(result.usage, dict) else None
            tokens = str(completion) if isinstance(completion, (int, float)) else "n/a"
            self.write(
                f"[sakura ask] ttft={ttft} total={elapsed} streamed={streamed} tokens={tokens}"
            )
        return result

    # ---- approving what the model asked for --------------------------------

    def handle_approve(self, tokens: list[str]) -> None:
        """Show one waiting request in full and let the user decide. Only typing this gets here.

        If the model asked for it just now, it then goes on with the rest of what the user wanted. Otherwise it learns
        the outcome from the records the next time it is asked (`context.approval_outcome`).
        """
        if not self.interactive:
            self.write("approve needs a terminal. Use: sakura approvals approve ID --digest DIGEST")
            return
        pending = {item["id"]: item for item in self.app.approvals.list("pending")}
        wanted = tokens[0] if tokens else self._waiting if self._waiting in pending else next(reversed(pending), None)
        record = pending.get(wanted) if wanted else None
        if record is None:
            self.write(f"No request {wanted} is waiting." if wanted else "Nothing is waiting for approval.")
            return
        capability_id, args = record["capability_id"], record["args"]
        context = self.app.executor.context()
        try:
            capability = self.app.registry.get(capability_id)
            risk = sorted(capability.dynamic_risk(args, context))
            now = self.app.policy.evaluate(capability, args, context, actor=record["actor"], source=record["source"])
            changed = "" if now.digest == record["args_digest"] else "what it is about has changed since Sakura asked"
        except CapabilityError as exc:
            changed = str(exc) if self.app.registry.has(capability_id) else f"there is no {capability_id} any more"
        paused = self._paused if self._paused and self._paused.approval_id == record["id"] else None
        if changed:  # the card would show something that is not there any more
            self.app.approvals.withdraw(record["id"], changed)
            self.write(f"This can no longer be approved: {changed}. Nothing was run.")
            result = ExecutionResult("", capability_id, "failed", record["actor"], record["source"], args, error=f"nothing was run: {changed}")
        else:
            decision = self._confirm({**record, "approval_id": record["id"], "risk": risk, "reasons": now.reasons})
            if not decision:
                self.app.approvals.deny(record["id"], record["args_digest"])
                self.write("Declined. Nothing was run.")
                return
            self.app.approvals.approve(
                record["id"], record["args_digest"], confirm=decision if isinstance(decision, str) else ""
            )
            result = self._execute(capability_id, args, ask=False, approval_id=record["id"], lookups=paused.lookups if paused else None)
            self._print_execution(result)
        if paused and result.status in ("succeeded", "failed", "verification_failed"):
            self._run_planner(partial(self.app.planner.carry_on, paused, result))

    def _route(self, route) -> None:
        if route.kind == "gateway":
            self.write("Already in the Sakura gateway. Type 'help' for commands.")
        elif route.kind == "capability":
            self._print_execution(self._execute(route.capability_id, route.args))
        elif route.kind == "ask":
            self._ask(route.text or "")
        elif route.kind == "message":
            self.write(route.message or "")
        elif route.kind == "remember":
            self.remember(route.text or "")
        elif route.kind == "manifest":
            lines = [bridge_provenance()]
            lines.extend(format_bridge_payload(route.manifest or {}))
            self.emit_block(lines)
        else:
            self.write(route.message or "Unknown request")
            self.write("Type 'help' for deterministic commands and capability discovery.")

    def _print_instant(self, instant: InstantAnswer) -> None:
        self.emit_block([*instant.lines, instant.provenance])

    def _ask(self, text: str) -> None:
        """A line in the user's own words. "ssh to HOST, then ..." needs no model when all of it is declared."""
        route = route_remote(text, self.app.registry, self.app.remote)
        if route:
            self._route(route)
        else:
            instant = answer_now(self.app, text)
            if instant is not None:
                self._print_instant(instant)
            else:
                self._ask_planner(text)

    # ---- command dispatch ------------------------------------------------

    def handle_line(self, line: str) -> bool:
        stripped = line.strip()
        if not stripped:
            return True
        if stripped.startswith("?"):
            bridge = self.app.manifest_bridge()
            self._route(route_text(stripped, cwd=os.getcwd(), manifest_bridge=bridge))
            return True
        tokens = stripped.split()
        command = ALIASES.get(tokens[0].lower(), tokens[0].lower())
        note = note_to_remember(tokens)
        if note:
            self.remember(note)
            return True
        if not self._is_command(command, tokens):
            self._ask(stripped)
            return True
        if command in ("quit", "exit"):
            return False
        if command == "new":
            self.conversation_id = self._waiting = self._paused = None
            self.history = MemoryConversationStore()
            self.write("New conversation. This run's earlier turns are cleared; nothing is saved unless you ask Sakura to remember it.")
            return True
        if command == "resume":
            self.resume(tokens[1] if len(tokens) > 1 else None)
            return True
        if command == "approve":
            self.handle_approve(tokens[1:])
            return True
        if command == "forget":
            self.forget(tokens[1:])
            return True
        if command == "help":
            if self.screen and tokens[1:] != ["all"]:
                self._show([re.sub("^  [A-Z][a-z]+", lambda name: self.theme("bold", name.group()), line) for line in HELP.split("\n")])
            else:
                self.write_help()
            return True
        if command == "capabilities":
            if self.app.registry.has(tokens[-1]):
                self.write_capability(tokens[-1])
            else:
                self.write_capabilities(" ".join(tokens[1:]))
            return True
        if command == "capability" and len(tokens) >= 2:
            self.write_capability(tokens[1])
            return True
        if command == "permissions":
            self.write_permissions()
            return True
        if command == "models":
            self.write_models()
            return True
        if command == "jobs":
            self.handle_jobs(tokens[1:])
            return True
        if command == "tasks":
            self.handle_tasks(tokens[1:])
            return True
        if command == "docs":
            self.handle_docs(tokens[1:])
            return True
        if command == "session":
            self.handle_session(tokens[1:])
            return True
        if command == "memory":
            self.handle_memory(tokens[1:])
            return True
        if command == "conversations":
            self.handle_conversations(tokens[1:])
            return True
        if command == "audit":
            self.handle_audit(tokens[1:])
            return True
        if command == "approvals":
            self.handle_approvals()
            return True
        if command == "manifest":
            self.handle_manifest(tokens[1:])
            return True
        if command == "remote":
            self.emit_block(remote_lines(self.app.remote))
            return True
        if command == "mcp":
            self.emit_block(mcp_lines(self.app.mcp))
            return True
        if command == "browser":
            try:
                self.emit_block(browser_lines(self.app, tokens[1:]))
            except (CapabilityError, ConfigError, OSError) as exc:
                self.write(f"error: {exc}")
            return True
        if command == "web":
            try:
                self.emit_block(switch(self.app, tokens[1]) if len(tokens) > 1 else status_lines(web_status(self.app)))
            except (ConfigError, OSError) as exc:
                self.write(f"error: {exc}")
            return True
        if command == "status":
            result = self.app.executor.execute(
                "system.status", {}, actor="user", source="deterministic"
            )
            if result.status == "succeeded" and result.output and not self.screen:
                out = result.output
                mem = out.get("memory", {})
                disk = out.get("disk") or {}
                self.write(provenance_execution(result))
                self.write(f"host: {out.get('hostname')}  kernel: {out.get('kernel')}  cpus: {out.get('cpu_count')}")
                self.write(
                    f"memory: {round(mem.get('available_bytes', 0) / 1024**3, 1)} GiB available / {round(mem.get('total_bytes', 0) / 1024**3, 1)} GiB"
                )
                if disk:
                    self.write(
                        f"disk /: {round(disk.get('free_bytes', 0) / 1024**3, 1)} GiB free / {round(disk.get('total_bytes', 0) / 1024**3, 1)} GiB"
                    )
                for gpu in out.get("gpus", []):
                    self.write(
                        f"gpu: {gpu.get('name')}  vram {gpu.get('memory_free_mib')}/{gpu.get('memory_total_mib')} MiB  temp {gpu.get('temperature_c')} C"
                    )
            else:
                self._print_execution(result)
            return True
        if command in ("preview", "do") and len(tokens) >= 2:
            self.handle_do_or_preview(command, *stripped.split(None, 2)[1:])
            return True
        if command == "ask":
            text = stripped[len("ask"):].strip()
            if not text:
                self.write("usage: ask <request>")
            else:
                self._ask_planner(text)
            return True
        route = route_argv(tokens, cwd=os.getcwd(), manifest_bridge=self.app.manifest_bridge())
        if route.kind == "unknown" and reads_like_a_question(tokens):
            self._ask_planner(stripped)
        else:
            self._route(route)
        return True

    @staticmethod
    def _is_command(command: str, tokens: list[str]) -> bool:
        """Whether this line is one of Sakura's commands. Everything else is a question for the model."""
        if command in ("ask", *NAMESPACES) or len(tokens) == 1:
            return command in ("ask", "capability", "do", "preview", *COMMANDS, *NAMESPACES)
        following = tokens[1].lower()
        if command in ("capability", "do", "preview"):
            return bool(CAPABILITY_ID.fullmatch(following)) or not reads_like_a_question(tokens)
        if command == "capabilities":
            return not reads_like_a_question(tokens)
        if command == "forget":
            return following.lstrip("#").isdigit() and len(tokens) == 2
        if command in ("approve", "resume"):
            return len(tokens) == 2 and following.startswith(("apr_", "conv_"))
        if command not in COMMANDS:
            return False
        if not COMMANDS[command]:
            return False
        return following in COMMANDS[command] or not reads_like_a_question(tokens)

    # ---- notes and conversations -------------------------------------------

    def remember(self, text: str) -> None:
        try:
            item = self.app.memory.add("user", text, source="gateway")
        except NoteError as exc:
            self.write(f"error: {exc}")
            return
        self.write(f"Saved as note {item['id']}. To remove it: forget {item['id']}")

    def forget(self, tokens: list[str]) -> None:
        if not tokens:
            self.write("usage: forget ID (memory lists your notes)")
            return
        note_id = int(tokens[0].lstrip("#"))
        self.write(f"Note {note_id} is deleted." if self.app.memory.delete(note_id) else f"There is no note {note_id}.")

    def resume(self, conversation_id: str | None) -> None:
        wanted = conversation_id or self._earlier()
        messages = self.app.conversations.get_messages(wanted) if wanted else []
        if not messages:
            self.write(f"There is no conversation {wanted}." if wanted else "There is no earlier conversation.")
            return
        self.conversation_id, self._waiting, self._paused = wanted, None, None
        self.history = MemoryConversationStore()
        self.history.seed(wanted, messages)
        asked = [message for message in messages if message["role"] == "user"]
        when = datetime.fromisoformat(messages[-1]["created_at"]).astimezone().strftime("%a %-d %b %H:%M")
        self.write(f"Back in the conversation of {when} ({len(asked)} question{'s' if len(asked) != 1 else ''}).")
        if asked:
            self.write(f"You last asked: {' '.join(asked[-1]['content'].split())[:200]}")

    def handle_do_or_preview(self, command: str, capability_id: str, raw: str = "") -> None:
        args: dict[str, Any] = {}
        if raw:
            try:
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    raise ValueError("arguments must be a JSON object")
                args = parsed
            except (json.JSONDecodeError, ValueError) as exc:
                self.write(f"invalid JSON arguments: {exc}")
                return
        self._print_execution(self._execute(capability_id, args, dry_run=command == "preview"))

    def write_help(self) -> None:
        lines = [
                "provenance: local command discovery (deterministic help)",
                "Commands:",
                "  help                     this help",
                "  capabilities [WORDS|ID]  list, find or inspect what Sakura can do",
                "  permissions              show policy and approval rules",
                "  models                   show model roles and availability (local-only by default)",
                "  jobs [status|logs ID|cancel ID]  persistent jobs/reminders",
                "  tasks [list|show ID|run ID|resume ID|pause ID|cancel ID|retry ID]  durable multi-step tasks",
                "  docs [list|status|search QUERY|verify]  opt-in local document index",
                "  memory [search Q|add SCOPE TEXT|delete ID]  explicit user/project memory",
                "  conversations [show ID|resume ID|delete ID]  explicitly saved conversation records",
                "  new                      start a new conversation (cleared, never saved)",
                "  resume [ID]              load a saved conversation into this session",
                "  remember <text>          save a note for later conversations",
                "  forget <id>              delete a note",
                "  audit [verify|show ID]   independent execution records and hash chain",
                "  approvals                pending/decided approvals",
                "  approve [ID]             review a waiting request and decide",
                "  remote                   other computers and what Sakura may run there",
                "  mcp                      tools from other programs (MCP servers), and which of them you trust",
                "  web [off|ask|on]         whether Sakura may look things up on the web, and what it looked up",
                "  ssh to <host>, then <command>, then ...  run declared remote commands in order",
                "  manifest [status|commands|namespaces|bridge|resolve CMD OP [args]]  optional manifest bridge (read-only)",
                "  status                   local system status (read-only)",
                "  preview <id> <json>      dry-run capability preview",
                "  do <id> <json>           execute capability (approval enforced)",
                "  ask <text>               optional model planning over typed capabilities",
                "  quit                     exit",
                "",
                "Shell namespace examples (work offline, no model required):",
                "  ?sysadmin restart nginx",
                "  ?sysadmin status",
                "  ?music convert podcast.mp3 to opus",
                "  ?files find large PDFs",
                "  ?files find pdf in ~/Documents",
                "  ?git status",
                "  ?sakura",
        ]
        bridge = self.app.manifest_bridge()
        if bridge.usable and bridge.namespaces:
            lines.append("")
            lines.append("Manifest namespaces (read-only bridge; nothing executes automatically):")
            for namespace in bridge.namespaces:
                shadow = " (built-in wins)" if namespace.shadowed_by_builtin else ""
                commands = (
                    " commands=" + ",".join(namespace.commands)
                    if namespace.commands
                    else ""
                )
                lines.append(
                    f"  {namespace.alias:12} {namespace.description[:80]}{commands}{shadow}"
                )
        self.emit_block(lines)

    def write_capabilities(self, text: str = "") -> None:
        found = self.app.registry.search(text)
        if not found:
            self.write(f"No capability matches {text!r}. To see them all: capabilities")
            return
        self.emit_block(["provenance: local typed capability registry (policy enforced)", *capability_lines(found)])

    def write_capability(self, capability_id: str) -> None:
        try:
            cap = self.app.registry.get(capability_id)
        except Exception as exc:
            self.write(str(exc))
            return
        self.emit_block(
            [
                "provenance: local typed capability registry (schema/metadata)",
                *json_block(cap.describe(), sort_keys=False),
            ]
        )

    def write_permissions(self) -> None:
        self.emit_block(
            [
                "provenance: local policy/approval rules (model-independent)",
                "Policy rules (model-independent, enforced before execution):",
                "  - destructive, privileged, external and irreversible actions require exact-argument approval.",
                "  - model-proposed modifications also require approval; model cannot self-approve.",
                "  - approvals are SHA-256 digest-bound to canonical capability arguments, single-use, and expiring.",
                "  - model-proposed path arguments are restricted to the current workspace; sensitive paths are denied.",
                "  - capability arguments are typed; arbitrary shell command strings are never accepted.",
                "  - local providers must be loopback; no silent cloud fallback; cloud requires explicit --provider invocation.",
                f"  - pending approvals: {len(self.app.approvals.list('pending'))}",
            ]
        )

    def write_models(self) -> None:
        from .profiles import PROFILES

        statuses = self.app.models.status(probe=True, timeout_s=0.5)
        lines = ["provenance: configured model roles (availability probed)"]
        for status in statuses:
            marker = "*" if status.role == self.app.config.default_role else " "
            state = "available" if status.available else "unavailable"
            locality = status.locality or "unknown"
            lines.append(
                f"{marker} {status.role:10} {status.catalog_entry or '-':18} {status.model or '-'} "
                f"[{status.provider_id or '-'} {locality}] {state}: {status.detail}"
            )
            package = self.app.model_packages.inspect_role(status.role)
            if package.get("applicable"):
                lines.append(
                    f"    package={package.get('status')} license={package.get('license') or '-'} "
                    f"digest={package.get('package_digest') or '-'}"
                )
        lines.append(
            f"Inference profile: {self.app.config.inference_profile} "
            f"(available: {', '.join(sorted(PROFILES))})"
        )
        self.emit_block(lines)

    def handle_jobs(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            lines.append("provenance: local persistent job store")
            if not tokens:
                jobs = self.app.jobs.list(limit=20)
                if not jobs:
                    lines.append("No jobs.")
                for job in jobs:
                    lines.append(
                        f"{job['id']}  {job['state']:20} {job['kind']:10} due={job.get('due_at') or '-'} "
                        f"attempts={job.get('attempts', 0)}"
                    )
            elif tokens[0] == "status" and len(tokens) >= 2:
                lines.extend(json_block(self.app.jobs.get(tokens[1]), sort_keys=False))
            elif tokens[0] == "logs" and len(tokens) >= 2:
                for line in self.app.jobs.logs(tokens[1]):
                    lines.append(f"[{line['ts']}] {line['stream']}: {line['line']}")
            elif tokens[0] == "cancel" and len(tokens) >= 2:
                lines.extend(
                    json_block(self.app.jobs.cancel(tokens[1]), sort_keys=False)
                )
            else:
                lines.append("usage: jobs | jobs status ID | jobs logs ID | jobs cancel ID")
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    def _task_lines(self, task: dict[str, Any]) -> list[str]:
        progress = task["progress"]
        lines = [
            "provenance: local durable task state (explicit checkpoints)",
            f"{task['id']}  {task['state']}  {progress['completed']}/{progress['total']}  {task['name']}",
        ]
        if task.get("error"):
            lines.append(f"  error: {task['error']}")
        for step in task["steps"]:
            line = (
                f"  {step['step_index'] + 1}. {step['step_id']} [{step['status']}] "
                f"{step['capability_id']} attempts={step['attempts']}"
            )
            if step.get("error"):
                line += f" error={step['error']}"
            lines.append(line)
            if step.get("approval_id") and step["status"] == "waiting_approval":
                preview = self.app.approvals.get(step["approval_id"])["preview"]
                lines.append(f"     approve: {approve_command(step['approval_id'], step.get('args_digest'), preview)}")
        return lines

    def handle_tasks(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                tasks = self.app.tasks.list(limit=20)
                if not tasks:
                    lines.append("No tasks.")
                else:
                    lines.append("provenance: local durable task state (explicit checkpoints)")
                    for task in tasks:
                        progress = task["progress"]
                        lines.append(
                            f"{task['id']}  {task['state']:16} "
                            f"{progress['completed']}/{progress['total']}  {task['name']}"
                        )
                self.emit_block(lines)
                return
            sub = tokens[0]
            if sub == "show" and len(tokens) >= 2:
                lines.extend(self._task_lines(self.app.tasks.get(tokens[1])))
            elif sub in ("run", "resume") and len(tokens) >= 2:
                max_steps = None
                if len(tokens) >= 4 and tokens[2] == "--max-steps":
                    max_steps = int(tokens[3])
                if sub == "run":
                    task = self.app.tasks.run(tokens[1], max_steps=max_steps)
                else:
                    task = self.app.tasks.resume(tokens[1], max_steps=max_steps)
                lines.extend(self._task_lines(task))
            elif sub in ("pause", "cancel") and len(tokens) >= 2:
                task = (
                    self.app.tasks.pause(tokens[1])
                    if sub == "pause"
                    else self.app.tasks.cancel(tokens[1])
                )
                lines.extend(self._task_lines(task))
            elif sub == "retry" and len(tokens) >= 2:
                step = None
                max_steps = None
                rest = tokens[2:]
                index = 0
                while index < len(rest):
                    if rest[index] == "--step" and index + 1 < len(rest):
                        step = rest[index + 1]
                        index += 2
                    elif rest[index] == "--max-steps" and index + 1 < len(rest):
                        max_steps = int(rest[index + 1])
                        index += 2
                    else:
                        raise TaskError(f"unknown retry option: {rest[index]}")
                task = self.app.tasks.retry(tokens[1], step=step, max_steps=max_steps)
                lines.extend(self._task_lines(task))
            else:
                lines.append(
                    "usage: tasks | tasks show ID | tasks run ID [--max-steps N] | "
                    "tasks resume ID [--max-steps N] | tasks pause ID | tasks cancel ID | "
                    "tasks retry ID [--step STEP] [--max-steps N]"
                )
        except (TaskError, ValueError, OSError) as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_session(self, tokens: list[str]) -> None:
        try:
            lines: list[str] = ["provenance: local persistent session store"]
            if not tokens or tokens[0] == "status":
                record = self.app.sessions.current()
                if record is None:
                    lines.append("No session active (unlimited defaults).")
                else:
                    allowed = record.get("allowed_capabilities")
                    lines.append(f"session: {record['name']} (current)")
                    lines.append(
                        "allowed capabilities: "
                        + ("unrestricted" if allowed is None else ", ".join(allowed) or "none")
                    )
                    usage = record.get("usage", {})
                    lines.append(
                        f"usage: model_calls={usage.get('model_calls', 0)} "
                        f"tool_calls={usage.get('tool_calls', 0)} "
                        f"mutating_calls={usage.get('mutating_calls', 0)}"
                    )
            elif tokens[0] == "list":
                records = self.app.sessions.list()
                if not records:
                    lines.append("No sessions.")
                for record in records:
                    marker = "*" if record.get("current") else " "
                    allowed = record.get("allowed_capabilities")
                    allowed_text = "unrestricted" if allowed is None else ",".join(allowed) or "none"
                    lines.append(
                        f"{marker} {record['name']:24} allowed={allowed_text}"
                    )
            else:
                lines.append("usage: session | session status | session list")
            self.emit_block(lines)
        except Exception as exc:
            self.write(f"error: {exc}")

    def handle_docs(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                roots = self.app.documents.list_roots()
                if not roots:
                    lines.append("No document roots granted.")
                else:
                    lines.append("provenance: local document index snapshot (explicit root grants)")
                    for root in roots:
                        lines.append(
                            f"{root['root_path']}  documents={root['documents']} chunks={root['chunks']} "
                            f"vectors={root['vectors']} embeddings={'on' if root['embeddings_enabled'] else 'off'}"
                        )
            elif tokens[0] == "status":
                status = self.app.documents.status()
                lines.append("provenance: local document index snapshot (explicit root grants)")
                lines.append(
                    f"roots: {status['roots']}  documents: {status['documents']}  "
                    f"chunks: {status['chunks']}  vectors: {status['vectors']}"
                )
                embeddings = status["embeddings"]
                if embeddings.get("configured"):
                    lines.append(f"embeddings: model={embeddings['model']} local_only=true")
                else:
                    lines.append(f"embeddings: unavailable ({embeddings.get('detail')})")
            elif tokens[0] == "search" and len(tokens) >= 2:
                result = self.app.documents.search(" ".join(tokens[1:]), limit=10)
                embeddings = result.get("embeddings", {})
                lines.append(provenance_documents(result))
                if str(embeddings.get("status", "")).startswith("unavailable:"):
                    lines.append(f"warning: embeddings {embeddings['status']}")
                if not result["results"]:
                    lines.append("No matching documents.")
                for item in result["results"]:
                    lines.append(f"{item['citation']}  score={item['score']}  {item['snippet']}")
            elif tokens[0] == "verify":
                report = self.app.documents.verify()
                lines.append("provenance: local document index integrity check")
                lines.append(f"ok: {report['ok']}")
                for error in report.get("errors", []):
                    lines.append(f"  error [{error['code']}]: {error['message']}")
            else:
                lines.append("usage: docs | docs list | docs status | docs search QUERY | docs verify")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_memory(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                items = self.app.memory.list()
                if not items:
                    lines.append("No explicit memories.")
                else:
                    lines.append(provenance_memory())
                for item in items:
                    location = f" project={item['project_path']}" if item.get("project_path") else ""
                    lines.append(f"{item['id']:4} [{item['scope']}]{location}: {item['content']}")
                self.emit_block(lines)
                return
            sub = tokens[0]
            if sub == "search" and len(tokens) >= 2:
                results = self.app.memory.search(
                    " ".join(tokens[1:]),
                    include_sensitive=True,
                    reveal_sensitive=False,
                )
                if not results:
                    lines.append("No matching memories.")
                else:
                    lines.append(provenance_memory())
                for item in results:
                    lines.append(f"{item['id']:4} [{item['scope']}]: {item['content']}")
            elif sub == "add" and len(tokens) >= 4 and tokens[1] in ("user", "project"):
                scope = tokens[1]
                if scope == "project":
                    if len(tokens) < 5:
                        lines.append("usage: memory add project <project-path> <text>")
                        self.emit_block(lines)
                        return
                    project = tokens[2]
                    text = " ".join(tokens[4:])
                else:
                    project = None
                    text = " ".join(tokens[2:])
                item = self.app.memory.add(scope, text, project_path=project)
                lines.append(provenance_memory(item.get("source")))
                lines.append(f"Stored memory {item['id']} ({item['scope']}).")
            elif sub == "delete" and len(tokens) >= 2:
                removed = self.app.memory.delete(int(tokens[1]))
                lines.append(provenance_memory())
                lines.append("Deleted." if removed else "Memory not found.")
            else:
                lines.append("usage: memory | memory search QUERY | memory add user|project [PATH] TEXT | memory delete ID")
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    def handle_conversations(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                convs = self.app.conversations.list_conversations()
                if not convs:
                    lines.append("No conversations.")
                else:
                    lines.append("provenance: explicit local conversations (never auto-promoted to memory)")
                for item in convs:
                    lines.append(f"{item['conversation_id']}  messages={item['messages']} last={item['last_at']}")
            elif tokens[0] == "show" and len(tokens) >= 2:
                lines.append("provenance: explicit local conversations (never auto-promoted to memory)")
                for message in self.app.conversations.get_messages(tokens[1]):
                    lines.append(f"[{message['created_at']}] {message['role']}: {message['content']}")
            elif tokens[0] == "delete" and len(tokens) >= 2:
                lines.append(provenance_memory())
                lines.append(f"Deleted {self.app.conversations.delete(tokens[1])} message(s).")
            elif tokens[0] == "resume" and len(tokens) >= 2:
                self.resume(tokens[1])
                return
            else:
                lines.append(
                    "usage: conversations | conversations show ID | conversations resume ID | conversations delete ID"
                )
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    def handle_audit(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                lines.append("provenance: local hash-chained audit records")
                for record in self.app.audit.list(limit=10):
                    lines.append(
                        f"{record['id']:4} {record['started_at']} {record['status']:16} {record['capability_id']} "
                        f"actor={record['actor']} policy={record['policy_decision']}"
                    )
            elif tokens[0] == "verify":
                lines.append("provenance: local hash-chained audit records")
                lines.extend(json_block(self.app.audit.verify_chain(), sort_keys=False))
            elif tokens[0] == "show" and len(tokens) >= 2:
                record = self.app.audit.get(int(tokens[1])) if tokens[1].isdigit() else None
                if record is None:
                    lines.append(f"There is no audit record {tokens[1]}.")
                else:
                    lines.append("provenance: local hash-chained audit records")
                    lines.extend(self._audit_record(record))
            else:
                lines.append("usage: audit | audit verify | audit show ID")
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    @staticmethod
    def _audit_record(record: dict[str, Any]) -> list[str]:
        """A record as JSON, then what the program printed, line by line."""
        printed = ""
        try:
            output = json.loads(record["output_summary"] or "null")
            if isinstance(output, dict) and isinstance(output.get("output"), str):
                printed = output.pop("output")
            record = {**record, "output_summary": output}
        except ValueError:
            pass  # it was cut when it was recorded
        return json_block(record, sort_keys=False) + (["output:", *("  " + line for line in printed.split("\n"))] if printed else [])

    def handle_approvals(self) -> None:
        items = self.app.approvals.list()
        lines = [provenance_request("user", "cli", "approvals", pending=False)]
        if not items:
            lines.append("No approvals.")
        for item in items:
            lines.append(
                f"{item['id']}  {item['status']:9} {item['capability_id']} digest={item['args_digest'][:16]}… expires={item['expires_at']}"
            )
        self.emit_block(lines)

    def write_manifest(self) -> None:
        loaded = self.app.manifest()
        bridge = self.app.manifest_bridge()
        self.emit_block(
            [
                "provenance: optional local machine manifest (read-only, untrusted data)",
                *json_block(
                    {
                        "status": loaded.status,
                        "usable": loaded.usable,
                        "path": loaded.path,
                        "warnings": loaded.warnings,
                        "bridge": {
                            "schema_version": "sakura.manifest-bridge/v1",
                            "namespaces": len(bridge.namespaces),
                            "commands": len(bridge.commands),
                            "execution": "disabled",
                        },
                    },
                    sort_keys=False,
                ),
            ]
        )

    def handle_manifest(self, tokens: list[str]) -> None:
        action = tokens[0].lower() if tokens else "show"
        if action in ("show", "status"):
            self.write_manifest()
            return
        bridge = self.app.manifest_bridge()
        if action in ("bridge", "commands", "namespaces"):
            include_commands = action in ("bridge", "commands")
            lines = [bridge_provenance()]
            lines.extend(
                format_bridge_catalog(
                    bridge.to_dict(include_commands=include_commands),
                    include_commands=include_commands,
                )
            )
            self.emit_block(lines)
            return
        if action == "resolve" and len(tokens) >= 3:
            payload = bridge.resolve_command(
                tokens[1], tokens[2], extra_args=tokens[3:]
            )
            self.emit_block(
                [bridge_provenance(), *format_bridge_payload(payload)]
            )
            return
        self.write(
            "usage: manifest | manifest commands | manifest namespaces | manifest bridge | manifest resolve COMMAND OPERATION [args...]"
        )


def ask_on_screen(
    app: SakuraApp, ask: Callable[..., PlanResult], theme: Theme, width: int, *, decide: str = "type approve"
) -> PlanResult:
    """Show a whole exchange with the model at a terminal. `ask` is `Planner.ask` or `carry_on` with its request."""
    token = CancelToken()
    view = AskView(sys.stdout, theme, min(width, shutil.get_terminal_size().columns), app.registry)
    try:
        with echo(False), sigint_cancel(token):
            result = ask(on_text=view.on_text, on_event=view.on_event, cancel_token=token)
    finally:
        view.status.clear()
    view.finish(result)
    for line in explain(result, theme, app.registry, decide):
        print(line)
    return result


def explain(result: PlanResult, theme: Theme, registry: Any, decide: str) -> list[str]:
    """What the user needs to know when an ask did not simply succeed."""
    error = clean(result.error or result.status.replace("_", " "))
    bad = theme("bad", "✗")
    if result.status == "succeeded":
        return []
    if result.status == "cancelled":
        return [theme("dim", f"Stopped after {(result.elapsed_ms or 0) / 1000:.1f} s.")]
    if result.status == "approval_required":
        approval = result.approval or {}
        preview = approval.get("preview") or {}
        if preview.get("steps"):
            lines = [" Sakura wants to run these steps, in this order:"]
            for number, step in enumerate(preview["steps"], start=1):
                lines.append(f"  {number}. {theme('bold', clean(step['step']))}  {theme('dim', 'on ' + clean(step['on']))}")
        else:
            args = next((step.get("args") for step in reversed(result.steps) if step.get("args")), {})
            call = call_text(approval.get("capability_id") or "", args, registry)
            lines = [f" Sakura wants to run {theme('bold', call)} on {clean(preview.get('on') or '?')}"]
        return [
            theme("warn", "?") + lines[0],
            *lines[1:],
            "  Nothing has run. To see exactly what would, and decide: " + theme("accent", decide),
        ]
    if result.status == "model_unavailable":
        return [
            f"{bad} The model is not answering. To start it: sakura models service start",
            theme("dim", "  " + error),
            theme("dim", "  Commands such as status, ?files, ?git, memory and jobs work without it."),
        ]
    if result.status == "model_verification_failed":
        return [f"{bad} The model's files have not been verified. Run: sakura models verify", theme("dim", "  " + error)]
    return [f"{bad} {error[:1].upper()}{error[1:]}"]
