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
from . import reasoning
from .app import SakuraApp
from .approvals import approve_command
from .browser_cli import IN_GATEWAY
from .browser_cli import in_gateway as browser_lines
from .screen_cli import in_gateway as screen_lines
from .capabilities import CapabilityError
from .config import WEB_MODES, ConfigError
from .conversations import ConversationStore, MemoryConversationStore
from .executor import ExecutionResult
from .gateway_commands import GatewayCommands
from .gateway_render import ask_on_screen, for_the_user, may_stand, reads_like_a_question, undoable
from .instant import InstantAnswer, answer_now
from .manifest_bridge import (
    bridge_provenance,
    format_bridge_payload,
)
from . import fleet as fleet_report
from .mcp import ask_question_terminal, mcp_lines, mcp_problem
from .memory import MemoryError as NoteError
from .namespace import NAMESPACES, note_to_remember, remember_this, route_argv, route_text
from .planner import Paused, PlanResult
from .personas import command_lines as persona_lines
from .plans import PLAN_ID, route_remote
from .proc import CancelToken, sigint_cancel
from .reasoning import command_lines as reasoning_lines
from .remote import remote_lines
from .reports import report_lines
from .suggestions import examples_for, mark_tour_seen, should_show_tour, tour_lines
from . import secrets as secret_store
from .render import (
    Renderer,
    capability_route_lines,
    json_block,
    provenance_execution,
    provenance_plan,
    provenance_request,
    sources_and_doubts,
)
from .terminal import (
    LineEditor,
    Status,
    Theme,
    call_text,
    clean,
    describe_output,
    describe_pages,
    describe_status,
    echo,
    is_screen,
    last_lines,
    paint_prompt,
    read_answer,
    read_key,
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
    "screen": ("status", "on", "off", "ask"),
    "capabilities": (),
    "conversations": ("delete", "list", "resume", "show"),
    "docs": ("list", "search", "status", "verify"),
    "exit": (),
    "forget": (),
    "help": ("all",),
    "jobs": ("cancel", "logs", "notifications", "pause", "resume", "status"),
    "local": ("list", "run", "template"),
    "manifest": ("bridge", "commands", "namespaces", "resolve", "show", "status"),
    "mcp": ("list",),
    "memory": ("add", "delete", "list", "search"),
    "models": (),
    "new": (),
    "nepal": ("date", "convert", "calendar", "festival", "today"),
    "watchers": ("list", "inbox", "show"),
    "goals": ("list", "show", "due"),
    "review": ("weekly",),
    "ledger": ("today", "week", "approvals"),
    "trust": (),
    "wellbeing": ("list", "show", "trend"),
    "records": ("due", "list", "show"),
    "privacy": (),
    "voice": ("list", "show", "actions", "recent"),
    "brief": ("today", "week"),
    "spending": ("today", "week", "month"),
    "permissions": (),
    "quit": (),
    "remote": ("list",),
    "reasoning": ("show", "display", "effort", "toggle", "reset"),
    "resume": (),
    "routines": ("list", "run", "show", "template"),
    "secrets": (),
    "session": ("list", "status"),
    "status": (),
    "tasks": ("cancel", "list", "pause", "resume", "retry", "run", "show"),
    "web": WEB_MODES,
}
ALIASES = {"caps": "capabilities", "convs": "conversations", "policy": "permissions"}
REMOTE_LINES = 20  # of a remote command's output on the screen
STANDING_RUNS = 20  # after so many without a word from the owner, a card is shown again
QUIET = frozenset(("before", "changes", "check", "end", "expect", "invitations", "start", "timezone"))  # facts of a step that its call or its effect has said
GIST = 10  # lines of a result that the model is about to read itself
CAPABILITY_ID = re.compile(r"[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)+")
HELP = """Ask in your own words. Sakura picks a tool, and asks before changing anything.

  Remember   remember TEXT, remember this, remember secret NAME VALUE, secrets, forget ID
  Continue   ?continue [question], resume
  Talk       new, resume, conversations (sessions are not saved; remember saves notes)
  Look       status, models, capabilities, docs search WORDS
  Act        ?sysadmin restart nginx    ?files find large PDFs
             ?git status                ?music convert a.mp3 to opus
             ?tidy sort/clean/convert   ?pdf merge/split   ?undo
  Elsewhere  ssh to HOST, then COMMAND, then COMMAND    remote, mcp
  Approve    approve, approvals, permissions
  Web        web, web on, web off
  Browser    browser, browser open, browser pause
  Screen     screen, screen on, screen off
  Later      jobs, tasks, routines, local
  Check      audit, session, manifest
  Reasoning  Ctrl+O (panel), reasoning, ?reasoning display|effort|toggle|reset

Tab completes, and the up arrow brings back earlier questions.
Ctrl-C stops an answer. Ctrl+O opens reasoning settings. Ctrl-D leaves. help all lists every command in full."""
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


YES = frozenset(("y", "yes", "yeah", "yep", "ok", "okay", "sure", "do it", "go ahead", "yes please", "please do", "approved", "हो", "हुन्छ", "गर", "ho", "huncha"))
NO = frozenset(("n", "no", "nope", "no thanks", "don't", "dont", "do not", "cancel", "never mind", "nevermind", "stop", "होइन", "पर्दैन", "हुन्न", "hoina", "pardaina"))


def _reply(line: str) -> str:
    said = " ".join(line.lower().strip(" .!,").split())
    return "yes" if said in YES else "no" if said in NO else ""


class Gateway(GatewayCommands):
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
        self.editor = (
            LineEditor(
                self._complete,
                app.conversations.recent_questions(),
                control_o=app.config.gateway_control_o,
                on_control_o=self._open_reasoning_panel,
            )
            if self.screen
            else None
        )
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
        self._typed = ""  # the last answer below a card, when it was none of its keys
        self._standing: set[str] = set()  # what the owner allowed for the rest of this conversation
        self._words: set[str] = set()  # words from here that the owner let a search carry out, for as long
        self._looping = False  # whether a prompt follows
        self._stood = 0  # how often that was used since the owner last typed something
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
            "Try: " + " | ".join(examples_for(os.getcwd())),
            f"Optional machine manifest: {manifest.status}",
            *(f"warning: {problem}" for problem in self._ignored()),
            "Works offline. Type 'help' for commands, 'quit' to exit.",
        ]

    def _ignored(self) -> list[str]:
        """What the owner declared and Sakura does not use."""
        remote, servers = self.app.remote, mcp_problem(self.app.mcp)
        return [f"{remote.path} is ignored: {remote.problem}"] * bool(remote.problem) + [f"MCP servers: {servers}"] * bool(servers)

    def _open_reasoning_panel(self) -> None:
        """Ctrl+O panel: one key cycles display or effort, or resets; Esc/q closes."""
        if not self.screen:
            return
        display = reasoning.display_name(self.app.db, self.app.config)
        effort = reasoning.effort_name(self.app.db, self.app.config)
        sys.stdout.write("\x1b[1A\r\x1b[K")
        for line in reasoning.panel_lines(display, effort):
            sys.stdout.write(self.theme("accent" if line == reasoning.PANEL_TITLE else "dim", line) + "\n")
        sys.stdout.flush()
        key = read_key(sys.stdin)
        message = ""
        if key in ("d", "D", "", "\r", "\n"):
            display = reasoning.set_display(self.app.db, reasoning.cycle_display(display))
            message = f"Reasoning display: {display}."
        elif key in ("e", "E"):
            effort = reasoning.set_effort(self.app.db, reasoning.cycle_effort(effort))
            message = f"Reasoning effort: {effort}."
        elif key in ("r", "R"):
            reasoning.reset(self.app.db)
            display = reasoning.display_name(self.app.db, self.app.config)
            effort = reasoning.effort_name(self.app.db, self.app.config)
            message = "Reasoning settings reset to config defaults."
        if message:
            sys.stdout.write(self.theme("dim", "  " + message) + "\n")
        else:
            sys.stdout.write(self.theme("dim", "  Reasoning panel closed.") + "\n")
        sys.stdout.write(
            self.theme("dim", f"  display: {display} | effort: {effort}") + "\n"
        )
        sys.stdout.flush()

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
            theme("dim", "  Try: " + " | ".join(clean(example) for example in examples_for(os.getcwd()))),
            *(theme("warn", clean(f"  {problem}")) for problem in self._ignored()),
            theme("dim", "  Ask anything, or type help. Ctrl-C stops an answer, Ctrl+O reasoning, Ctrl-D leaves."),
        ]

    def run(self) -> int:
        try:
            self._run()
        except KeyboardInterrupt:  # a second Ctrl-C, before the prompt was back
            self.write("")
        return 0

    def _run(self) -> None:
        tour = tour_lines() if should_show_tour(self.app) else []
        if tour:
            mark_tour_seen(self.app)
        if self.screen:
            self._fit_screen()
            self._show([*self.welcome(), *tour, ""])
            preload = self.app.planner.preload() if self.app.config.gateway_preload_model else None
            if preload is not None:
                threading.Thread(target=preload, daemon=True).start()
        else:
            for line in self.banner():
                self.write(line)
            for line in tour:
                self.write(line)
        prompt = paint_prompt(self.theme, "accent", "sakura>") + " "
        leaving, self._looping = False, True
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
            if self.editor and self._secret_command(line) is None:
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
            options = [*COMMANDS, "ask", "capability", "do", "preview", "remember", "?files", "?git", "?music", "?sysadmin", "?why", "?recap", "?status", "?continue", "?persona", "?checkup", "?disk", "?backup", "?project", "?log", "?compare", "?tidy", "?pdf", "?undo", "?reasoning", "?local", "?routine"]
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
            room = self.renderer.width - 4 - len(indent)
            if " " not in value and room - size < len(value) <= room - 2:  # a digest or an address stays in one piece
                lines += [f"{indent}{name}:", f"{indent}  {value}"]
                continue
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

    def _card(self, payload: dict[str, Any]) -> list[str]:
        """A request in short, for the screen: what will happen, every value of it, and in red when there is no way back. `d` shows the rest."""
        theme, preview, approval_id = self.theme, payload.get("preview") or {}, payload.get("approval_id")
        effect, facts = self._preview_facts(preview)
        safe = bool(approval_id) and undoable(self.app, approval_id)
        head, steps = effect or f"run {payload.get('capability_id')}", preview.get("steps")
        lines = textwrap.wrap(head[:1].upper() + head[1:], width=self.renderer.width - 4) or [""]
        if steps and head.startswith("run ") and "steps in order" in head:
            lines = [f"Do these {len(steps)} things, in this order"]
        out = [f"{theme('warn' if safe else 'bad', '?')} {theme('bold', lines[0])}", *(f"  {theme('bold', line)}" for line in lines[1:])]
        if steps:
            rows = []
            for number, step in enumerate(steps, start=1):
                does, about = self._preview_facts(step)
                # The call has every value already. What else a step says is shown when it is new, and `d` has the rest.
                about = [(name, value) for name, value in about if name not in QUIET and (name, value) != ("on", "this computer") and str(value) not in step["step"]]
                back = [("undo", step.get("rollback"))] if step.get("mutates") and re.match(r"(?i)none|not ", str(step.get("rollback") or "none")) else []
                rows += [f"{number}. {does[:1].upper()}{does[1:]}", *textwrap.wrap(clean(step["step"]), width=self.renderer.width - 8, initial_indent="   ", subsequent_indent="     ", break_on_hyphens=False), *self._facts([*about, *back], "   ")]
        else:
            shown = {str(value) for _, value in facts}
            args = [(name.replace("_", " "), value) for name, value in (payload.get("args") or {}).items() if str(value) not in shown]
            rows = self._facts([("tool", payload.get("capability_id")), *args, *(fact for fact in facts if fact != ("on", "this computer") and fact[0] not in ("scope",)), ("undo", preview.get("rollback"))])
        for row in rows:
            label = re.match(r" *(?:\d+\.|[a-z][\w /]*:)(?= |$)", row)
            out.append("  " + (theme("dim", label.group()) + row[label.end():] if label else row))
        if not safe and not steps and set(payload.get("risk") or []) & {"destructive", "irreversible"}:
            out.append("  " + theme("bad", "This cannot be undone."))
        return out

    def _choose(self, payload: dict[str, Any]) -> bool:
        """One key decides: q, w and e, as in `sakura chat`, or y and n. Anything else that is typed declines, and goes on as the next thing the owner says."""
        theme, approval_id = self.theme, payload.get("approval_id")
        stand = bool(approval_id) and payload.get("source") == "model" and may_stand(self.app, approval_id)
        keys = [("q", "approve"), ("w", "deny"), ("e", "steer"), *([("a", "always, in this conversation")] if stand else []), ("d", "details")]
        self._typed = ""
        self._show(self._card(payload))
        while True:
            asked = "  " + "   ".join(f"{theme('accent', key)} {theme('dim', text)}" for key, text in keys) + " "

            def ask(asked: str = asked) -> None:
                sys.stdout.write(asked)
                sys.stdout.flush()

            try:
                said = read_answer(ask)
            except KeyboardInterrupt:
                said = ("", "")
            sys.stdout.write("\r\x1b[K")
            sys.stdout.flush()
            if said is None:
                return False
            typed, early = said
            if self.editor and self._looping:
                self.editor.offer(early)
            key = typed.strip().lower()
            if key == "d":
                self.emit_block(self.card_lines(f"In full: {payload.get('capability_id')}", self._request_lines(payload)))
                continue
            if key == "a" and stand:
                self._standing.add(payload["capability_id"])
                self._words |= self._carried(payload)
                return True
            if key == "q" or _reply(key) == "yes":
                return True
            if key in ("w", "e"):  # after e the prompt is there again, and what is typed goes to the model, which knows that this was declined
                if key == "e":
                    self.write("Not done. What should Sakura do instead?")
                return False
            if key and not key.startswith("\x1b") and not _reply(key):
                self._typed = typed
            return False

    @staticmethod
    def _carried(payload: dict[str, Any]) -> set[str]:
        """The words of a search that the owner did not type."""
        return set(filter(None, str((payload.get("preview") or {}).get("not typed by you") or "").split(", ")))

    def _stands(self, record: dict[str, Any]) -> bool:
        """Whether the owner's yes for the rest of the conversation covers this too. New words from notes or files are always asked about."""
        return (record["capability_id"] in self._standing and record["source"] == "model" and self._stood < STANDING_RUNS
                and may_stand(self.app, record["id"]) and self._carried(record) <= self._words)

    def _start_over(self) -> None:
        self._waiting = self._paused = None
        self._standing, self._words = set(), set()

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
        if self.screen and not wanted:
            return self._choose({**payload, "expires_at": expires_at})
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
        if answer and not _reply(answer):
            self._typed = answer + "\n"
        return answer.lower() in ("y", "yes")

    def _execute(self, capability_id: str, args: dict[str, Any], *, dry_run: bool = False, ask: bool = True,
                 approval_id: str | None = None, lookups: Any = None, read_on: bool = False) -> ExecutionResult:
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
                for line in self._result_lines(data["result"], read_on):  # not paged: the next step is about to run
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

        def questioner(question: dict[str, Any]) -> dict[str, Any]:
            if status:
                status.clear()
            answered = self._ask_server_question(question)
            if status and answered.get("action") != "cancel":
                status.show(label)
            return answered

        if self.interactive:
            context.ask_user = questioner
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

    def _ask_server_question(self, question: dict[str, Any]) -> dict[str, Any]:
        """Show an MCP server's own question on a card, ask for its fields, and return the answer to send back."""
        if not self.interactive:
            return {"action": "cancel"}
        title = f"MCP server question: {question['server']}"
        with _interruptible(), echo(True):
            return ask_question_terminal(
                question,
                self.input_fn,
                lambda lines: self.emit_block(self.card_lines(title, lines)),
                self.write,
            )

    def _result_lines(self, result: ExecutionResult, read_on: bool = False) -> list[str]:
        """`read_on`: the model reads the result next and answers, so the screen needs only the gist of it."""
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
        if isinstance(result.output, dict) and not (read_on and good and not {"stdout", "output", "errors"} & set(result.output)):
            output = for_the_user(result)
            if "load_average" in output:
                lines += describe_status(output, theme)
            elif result.capability_id == "web.search" and output.get("pages"):
                lines += describe_pages(output["pages"], theme, self.renderer.width)
            elif result.capability_id.startswith("remote."):
                # The name says where it ran, and the line above how it ended.
                said = {key: output.get(key) or "" for key in ("output", "errors")}
                more = f"audit show {result.audit_id}"
                lines += describe_output(
                    {key: last_lines(text, REMOTE_LINES, more) for key, text in said.items() if text not in note}, theme
                )
            else:
                told = describe_output(output, theme, result.args)
                if read_on and good and len(told) > GIST + 1:
                    told = [*told[:GIST], theme("dim", f"  … {len(told) - GIST} more lines, which the model reads")]
                lines += told
        return lines

    def _print_execution(self, result: ExecutionResult, read_on: bool = False) -> None:
        if self.screen and result.status not in ("preview", "approval_required"):
            self._show([*self._result_lines(result, read_on), *([""] if read_on else [])])  # what the model says next stands apart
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
            started = result.model_start or {}
            if started.get("ok"):
                lines.append("The local model was not running; Sakura started it. Ask again in a moment.")
            elif started:
                lines.append(f"Could not start the local model: {started.get('error') or 'unknown error'}")
            if result.suggestions:
                lines.append("Without the model, these work here:")
                lines.extend(f"  {example}" for example in result.suggestions)
        if result.status == "model_verification_failed":
            lines.append("Model package failed verification. Run: sakura models verify [ROLE] (no fallback/substitution).")
            if result.suggestions:
                lines.append("Without the model, these work here:")
                lines.extend(f"  {example}" for example in result.suggestions)
        self.emit_block(lines)

    def _ask_planner(self, text: str) -> None:
        self._stood = 0
        if self.conversation_id is None:
            self.conversation_id = ConversationStore.new_id()
        extra = {"ask_user": self._ask_server_question} if self.interactive else {}
        self._run_planner(partial(self.app.planner.ask, text, conversation_id=self.conversation_id, conversation_store=self.history, **extra))

    def _run_planner(self, ask: Callable[..., PlanResult]) -> None:
        if self.screen:
            result = ask_on_screen(self.app, ask, self.theme, self.renderer.width)
        else:
            result = self._ask_plainly(ask)
        self._paused = result.paused
        if result.paused:
            self._waiting = result.paused.approval_id
            if self.interactive and self.screen and result.status == "approval_required":
                self.handle_approve([])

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

    def decline(self) -> None:
        """The owner said no to what the model has just asked for."""
        record = next((item for item in self.app.approvals.list("pending") if self._paused and item["id"] == self._paused.approval_id), None)
        self._paused = None
        if record is None:
            self.write("Nothing is waiting for approval.")
            return
        self.app.approvals.deny(record["id"], record["args_digest"])
        self.write("Declined. Nothing was run.")

    def handle_approve(self, tokens: list[str]) -> None:
        """Show one waiting request and let the user decide.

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
            stands = paused is not None and self._stands(record)
            self._stood += stands
            decision = stands or self._confirm({**record, "approval_id": record["id"], "risk": risk, "reasons": now.reasons})
            if not decision:
                self.app.approvals.deny(record["id"], record["args_digest"])
                self.write("Declined. Nothing was run.")
                said, self._typed = self._typed, ""
                self._paused = None
                if said.endswith("\n") or (said and not self.editor):
                    self.handle_line(said)
                elif said:  # the beginning of a sentence: it goes on at the prompt
                    self.editor.offer(said)
                    if not self._looping:  # a single question from the shell has no prompt of its own
                        self.handle_line(self.editor.read(paint_prompt(self.theme, "accent", "sakura>") + " "))
                return
            self.app.approvals.approve(
                record["id"], record["args_digest"], confirm=decision if isinstance(decision, str) else ""
            )
            result = self._execute(capability_id, args, ask=False, approval_id=record["id"], lookups=paused.lookups if paused else None, read_on=paused is not None)
            self._print_execution(result, read_on=paused is not None)
        if paused and result.status in ("succeeded", "failed", "verification_failed"):
            self._run_planner(partial(self.app.planner.carry_on, paused, result))

    def _route(self, route) -> None:
        if route.kind == "gateway":
            self.write("Already in the Sakura gateway. Type 'help' for commands.")
        elif route.kind == "capability":
            self._print_route_capability(self._execute(route.capability_id, route.args))
        elif route.kind == "ask":
            self._ask(route.text or "")
        elif route.kind == "report":
            self.emit_block(report_lines(self.app, route.text or ""))
        elif route.kind == "persona":
            lines, _ok = persona_lines(self.app, route.text or "")
            self.emit_block(lines)
        elif route.kind == "reasoning":
            lines, _ok = reasoning_lines(self.app, route.text or "")
            self.emit_block(lines)
        elif route.kind == "remember_last":
            self.remember_last(route.text or None)
        elif route.kind == "continue":
            self.continue_last(route.text)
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

    def _print_route_capability(self, result: ExecutionResult) -> None:
        """A deterministic `?` route with a short human answer shows it, not the raw JSON card."""
        lines = capability_route_lines(result, self.app.registry, self.app.executor.context())
        if lines:
            self.emit_block(lines)
            return
        self._print_execution(result)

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

    @staticmethod
    def _secret_command(line: str) -> tuple[str, str, str | None] | None:
        text = line.strip()
        if text.startswith("?"):
            text = text[1:].lstrip()
        lower = text.casefold()
        if lower.startswith("remember secret "):
            rest = text[len("remember secret "):].strip()
            parts = rest.split(None, 1)
            if len(parts) == 2:
                return ("value", parts[0], parts[1])
            return None
        if lower.startswith("remember this as secret "):
            name = text[len("remember this as secret "):].strip().strip("\"'")
            return ("answer", name, None) if name else None
        return None

    def _handle_secret_command(self, line: str) -> bool:
        parsed = self._secret_command(line)
        if parsed is None:
            return False
        mode, name, value = parsed
        if mode == "answer":
            answer = self._last_answer()
            if not answer:
                self.write("There is no answer to remember yet. Ask something first, then type: remember this as secret NAME")
                return True
            value = answer
        try:
            target = secret_store.save_secret(name, value)
        except secret_store.SecretError as exc:
            self.write(f"error: {exc}")
            return True
        self.write(f"Saved secret {name} in the age-encrypted dotfiles store ({target}). The value is not in sakura.db and is never sent to a model.")
        return True

    def _last_answer(self) -> str | None:
        messages = self.history.get_messages(self.conversation_id) if self.conversation_id else []
        return next(
            (message["content"] for message in reversed(messages)
             if message.get("role") == "assistant"
             and message.get("content")
             and not message["content"].startswith("Approval required for ")),
            None,
        )

    def handle_line(self, line: str) -> bool:
        stripped = line.strip()
        if not stripped:
            return True
        if self._handle_secret_command(stripped):
            return True
        if stripped.startswith("?"):
            bridge = self.app.manifest_bridge()
            self._route(route_text(stripped, cwd=os.getcwd(), manifest_bridge=bridge))
            return True
        if self._paused and self.interactive and (reply := _reply(stripped)):
            # Sakura has just asked. A yes shows the whole request, and only the yes below that one approves it.
            if reply == "yes":
                self.handle_approve([])
            else:
                self.decline()
            return True
        tokens = stripped.split()
        command = ALIASES.get(tokens[0].lower(), tokens[0].lower())
        if tokens and tokens[0].lower() == "remember":
            try:
                words = shlex.split(stripped)
            except ValueError:
                words = tokens
            matched, title = remember_this(words)
            if matched:
                self.remember_last(title)
                return True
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
            self.conversation_id = None
            self._start_over()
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
            if len(tokens) == 3 and tokens[1].lower() == "secret":
                try:
                    removed = secret_store.forget_secret(tokens[2])
                except secret_store.SecretError as exc:
                    self.write(f"error: {exc}")
                    return True
                self.write(f"Deleted secret {tokens[2]}." if removed else f"There is no secret {tokens[2]}.")
                return True
            self.forget(tokens[1:])
            return True
        if command == "reasoning":
            lines, _ok = reasoning_lines(self.app, " ".join(tokens[1:]))
            self.emit_block(lines)
            return True
        if command == "secrets":
            try:
                names = secret_store.list_secrets()
            except Exception as exc:
                self.write(f"error: {exc}")
                return True
            if not names:
                self.write("No saved secrets.")
            else:
                self.write("Secrets in the age-encrypted dotfiles store:")
                for name in names:
                    self.write(f"  {name}")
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
        if command == "local":
            self.write_local(tokens[1:])
            return True
        if command == "routines":
            self.handle_routines(tokens[1:])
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
        if command == "contacts":
            self.handle_contacts(tokens[1:])
            return True
        if command == "drafts":
            self.handle_drafts(tokens[1:])
            return True
        if command == "calendar":
            self.handle_calendar(tokens[1:])
            return True
        if command == "waiting":
            self.handle_waiting(tokens[1:])
            return True
        if command == "commitments":
            self.handle_commitments(tokens[1:])
            return True
        if command == "renewals":
            self.handle_renewals(tokens[1:])
            return True
        if command == "mail":
            self.handle_mail(tokens[1:])
            return True
        if command == "capture":
            self.handle_capture(tokens[1:])
            return True
        if command == "self-health":
            self.handle_self_health(tokens[1:])
            return True
        if command == "nepal":
            self.handle_nepal(tokens[1:])
            return True
        if command == "watchers":
            self.handle_watchers(tokens[1:])
            return True
        if command == "goals":
            self.handle_goals(tokens[1:])
            return True
        if command == "review":
            self.handle_review(tokens[1:])
            return True
        if command == "ledger":
            self.handle_ledger(tokens[1:])
            return True
        if command == "trust":
            self.handle_trust(tokens[1:])
            return True
        if command == "wellbeing":
            self.handle_wellbeing(tokens[1:])
            return True
        if command == "records":
            self.handle_records(tokens[1:])
            return True
        if command == "privacy":
            self.handle_privacy(tokens[1:])
            return True
        if command == "voice":
            self.handle_voice(tokens[1:])
            return True
        if command == "brief":
            self.handle_brief(tokens[1:])
            return True
        if command == "spending":
            self.handle_spending(tokens[1:])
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
            if tokens[1:2] == ["fleet"]:
                payload = fleet_report.report(self.app)
                self.emit_block(fleet_report.lines(payload))
            else:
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
        if command == "screen":
            self.emit_block(screen_lines(self.app, tokens[1:]))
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
            if len(tokens) == 3 and tokens[1].lower() == "secret":
                return True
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

    def remember_last(self, title: str | None = None) -> None:
        """Save the previous answer as a search-only note (not added to every prompt)."""
        answer = self._last_answer()
        if not answer:
            self.write("There is no answer to remember yet. Ask something first, then type: remember this")
            return
        content = f"{title}\n\n{answer}" if title else answer
        if len(content) > 8000:
            content = content[:7999] + "…"
        try:
            item = self.app.memory.add("user", content, source="remember")
        except NoteError as exc:
            self.write(f"error: {exc}")
            return
        label = f" as “{title}”" if title else ""
        self.write(
            f"Saved answer as note {item['id']}{label}. It stays searchable and is shown only when a question matches it. "
            f"To remove: forget {item['id']}"
        )

    def continue_last(self, text: str | None = None) -> None:
        """Continue the current live conversation, or load the latest explicitly saved one."""
        if self.conversation_id is None:
            wanted = self._earlier()
            if wanted is None:
                self.write("There is no earlier conversation. Save one first (for example with: sakura ask --save ...)")
                return
            self.resume(wanted)
            if self.conversation_id is None:
                return
        if text:
            self._ask(text)
        else:
            self.write("Continuing this conversation. Ask the next question, or type new to start over.")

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
        self.conversation_id = wanted
        self._start_over()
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
