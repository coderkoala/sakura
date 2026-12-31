"""`sakura hotkey`: a small always-available window for quick questions and exact approvals.

Owner choices (25 December 2026): KDE Plasma Wayland, shortcut Ctrl+Alt+Space, quick prompt plus a one-line
status, PyQt6 window with kdialog fallback, and approve/deny inside the window with the exact preview. Policy,
the executor, verification and the audit log stay the same as in the gateway; this module only presents them.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
from typing import Any, Callable

from .approvals import ApprovalError
from .capabilities import CapabilityError
from .context import local_times
from .conversations import ConversationStore, MemoryConversationStore
from .executor import ExecutionResult
from . import said as said_plainly, told
from .instant import COUNTED, answer_now
from .mcp import field_prompt, parse_field_answer, question_lines
from .planner import PlanResult
from .plans import route_remote
from .proc import CancelToken
from .reports import status_line as base_status_line
from .schema import problem
from .terminal import clean

# A request that may hold more than the one thing that was done: then the model goes on.
MORE_TO_DO = re.compile(r"\b(?:and|then|also|if|both|all|each|every\w*|them|these|those|rest|until|after|before|again)\b|[,?:;\n]|[.!]\s+\S|\b\d+\.\s", re.I)
ALREADY = re.compile(r"\bi(?:'ve| have)?(?: just| finally)? (?!(?:want|need|have|owe|lent|own|like|love|hate|got|bought|keep)\b)\w+(?:ed|ent|ept|ade|ook|an|id|ead|ote)\b|\blast (?:one|time|week|month|year|night)\b|\b(?:today|yesterday)\b|\bago\b", re.I)
GOES_ON = frozenset({"files", "repos", "plan", "shell", "browser", "desktop", "code", "run"})  # one step of a piece of work, more often than all of it


def status_line(app: Any) -> str:
    """One line: host/model/web facts plus how many approvals are pending."""
    pending = len(app.approvals.list("pending"))
    return f"{base_status_line(app)}; pending approvals {pending}"


def instructions() -> list[str]:
    return [
        "Add a KDE shortcut for Sakura (Sakura never edits your shortcut settings):",
        "1. Open System Settings -> Keyboard -> Shortcuts.",
        "2. Choose Custom Shortcuts (or Add New -> Global Shortcut -> Command or URL).",
        "3. Name it Sakura hotkey and set the command to: sakura hotkey",
        "4. Assign the shortcut Ctrl+Alt+Space (or another key you prefer).",
        "For Hyprland: bind = ALT CTRL, SPACE, exec, sakura hotkey",
        "For X11 window managers such as i3/sway: bind the same key to: exec sakura hotkey",
        "For quick capture, add another shortcut with command: sakura hotkey --capture (or sakura capture hotkey)",
        "The window keeps the conversation in memory only; risky actions ask for exact approval inside the window.",
    ]


def capture_instructions() -> list[str]:
    return [
        "Add a KDE shortcut for quick capture (Sakura never edits your shortcut settings):",
        "1. Open System Settings -> Keyboard -> Shortcuts.",
        "2. Add a Custom Shortcut with command: sakura hotkey --capture",
        "3. Assign a key (for example Ctrl+Alt+C).",
        "Typing text there saves it to the local capture inbox; triage later with `sakura capture inbox` / `sakura capture accept ID`.",
    ]


def run_kdialog_capture(app: Any, run: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None) -> int:
    """Prompt for one quick capture with kdialog and store it in the inbox (no model/approval needed)."""
    fake = run is not None
    run = run or _kdialog_run
    if not fake and not shutil.which("kdialog"):
        print("error: quick capture needs PyQt6 or kdialog", file=sys.stderr)
        return 1
    result = run([
        "kdialog", "--title", "Sakura — quick capture", "--inputbox",
        "Capture anything (todo:, remind:, note:, event:, expense:):", "", "--geometry", "640x150",
    ])
    if result.returncode != 0:
        return 0
    text = (result.stdout or "").strip()
    if not text:
        return 0
    from .captures import CaptureError, capture_summary
    try:
        item = app.captures.add(text, source="hotkey")
        message = capture_summary(item)
        code = 0
    except CaptureError as exc:
        message = f"Could not capture: {exc}"
        code = 1
    print(message)
    run(["kdialog", "--title", "Sakura — captured", "--msgbox", message, "--geometry", "560x180"])
    return code


def run_qt_capture(app: Any) -> int:
    from PyQt6 import QtWidgets
    from .captures import CaptureError, capture_summary
    app_qt = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    text, ok = QtWidgets.QInputDialog.getText(
        None, "Sakura — quick capture", "Capture anything (todo:, remind:, note:, event:, expense:):"
    )
    if not ok or not str(text).strip():
        return 0
    try:
        item = app.captures.add(str(text).strip(), source="hotkey")
        message = capture_summary(item)
        code = 0
    except CaptureError as exc:
        message = f"Could not capture: {exc}"
        code = 1
    print(message)
    QtWidgets.QMessageBox.information(None, "Sakura — captured", message)
    return code


def run_capture(app: Any, toolkit: str = "auto") -> int:
    chosen = choose_toolkit(toolkit)
    if chosen == "qt":
        return run_qt_capture(app)
    if chosen == "kdialog":
        return run_kdialog_capture(app)
    print("error: quick capture needs PyQt6 or kdialog, and a display", file=sys.stderr)
    return 1


def approval_text(payload: dict[str, Any]) -> str:
    """The same facts as the gateway approval card, in plain text for a dialog."""
    preview = payload.get("preview") or {}
    capability = payload.get("capability_id") or preview.get("capability") or "?"
    effect, steps = str(preview.get("effect") or ""), preview.get("steps") or []
    lines = [effect[:1].upper() + effect[1:] + ("" if effect.endswith(".") else ".")] if effect else []
    lines += [f"{number}. {step.get('step')} (on {step.get('on')})" for number, step in enumerate(steps, start=1)]
    if preview.get("rollback") and not steps:
        lines.append(f"To undo it: {preview['rollback']}")
    lines += ["", "In full:"] if lines else []
    lines += [
        f"Capability: {capability}",
        f"Asked by: {'the model' if payload.get('source') == 'model' or payload.get('actor') == 'model' else 'you'}",
        f"Risk: {', '.join(payload.get('risk') or preview.get('risk') or []) or 'unspecified'}",
        f"Approval id: {payload.get('id') or payload.get('approval_id') or '-'}",
        f"Expires: {local_times(payload.get('expires_at')) or '-'}",
        f"Digest: {payload.get('args_digest') or '-'}",
    ]
    reasons = payload.get("reasons") or []
    if reasons:
        lines.append("Reasons: " + "; ".join(clean(str(reason)) for reason in reasons))
    lines.append("")
    lines.append("Arguments:")
    lines.extend("  " + line for line in json.dumps(payload.get("args") or {}, indent=2, ensure_ascii=False, sort_keys=True, default=str).splitlines())
    lines.append("")
    lines.append("Preview:")
    lines.extend("  " + line for line in json.dumps(preview, indent=2, ensure_ascii=False, sort_keys=True, default=str).splitlines())
    lines.append("")
    lines.append("Nothing is run unless you explicitly approve this exact request.")
    return clean("\n".join(lines))


class HotkeySession:
    """One in-memory conversation in the hotkey window: deterministic routes, instant answers and the planner."""

    def __init__(
        self,
        app: Any,
        *,
        on_text: Callable[[str], None] | None = None,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        approval_callback: Callable[[dict[str, Any]], bool | str | None] | None = None,
        ask_user: Callable[[dict[str, Any]], Any] | None = None,
        aloud: bool = False,
    ):
        self.app = app
        self.aloud = aloud  # the answer is read out
        self.on_text = on_text or (lambda chunk: None)
        self.on_event = on_event
        self.approval_callback = approval_callback or (lambda payload: False)
        self.ask_user = ask_user
        self.conversation_id = ConversationStore.new_id()
        self.history = MemoryConversationStore()

    def approval_payload(self, record: dict[str, Any]) -> dict[str, Any]:
        """Re-evaluate the waiting request at the moment of decision, as the gateway card does."""
        context = self.app.executor.context(None, None, ask_user=self.ask_user)
        try:
            capability = self.app.registry.get(record["capability_id"])
            risk = sorted(capability.dynamic_risk(record["args"], context))
            now = self.app.policy.evaluate(capability, record["args"], context, actor=record["actor"], source=record["source"])
            changed = "" if now.digest == record["args_digest"] else "what it is about has changed since Sakura asked"
            reasons = now.reasons
        except CapabilityError as exc:
            risk = []
            reasons = []
            changed = str(exc) if self.app.registry.has(record["capability_id"]) else f"there is no {record['capability_id']} any more"
        payload = {**record, "approval_id": record["id"], "risk": risk, "reasons": reasons, "changed": changed}
        return payload

    def _execution_as_result(self, result: ExecutionResult, done: str = "") -> PlanResult:
        if result.ok:
            if done:
                answer = done
            elif isinstance(result.output, dict) and result.output:
                answer = json.dumps(result.output, ensure_ascii=False, indent=2, sort_keys=True, default=str)
            else:
                answer = (result.verification or {}).get("message") or "Done."
            self.on_text(answer)
            return PlanResult("succeeded", answer=answer)
        message = result.error or result.status
        self.on_text(message)
        return PlanResult(result.status, error=message)

    def ask(self, text: str, *, cancel_token: CancelToken | None = None) -> PlanResult:
        text = " ".join(str(text or "").split()) if "\n" not in str(text or "") else str(text or "").strip()
        if not text:
            return PlanResult("invalid_request", error="request text must be non-empty")
        token = cancel_token or CancelToken()
        route = route_remote(text, self.app.registry, self.app.remote)
        if route is not None:
            if route.kind == "capability":
                return self._run_capability(route.capability_id, route.args, None, token)
            if route.kind == "message":
                self.on_text(route.message or "")
                return PlanResult("succeeded", answer=route.message or "")
        instant = answer_now(self.app, text)
        if instant is not None:
            self.on_text(instant.answer + "\n" + instant.provenance)
            # So that "yes, turn it on" is understood. What a tool found may be somebody else's words: the model reads those only from the tool itself, marked as data.
            said = f"(Answered by {instant.capability_id}. Call it again to see what it says.)" if instant.result.ok and instant.capability_id != COUNTED else instant.answer[:400]
            self.history.append(self.conversation_id, "user", text)
            self.history.append(self.conversation_id, "assistant", said, {"tools": [instant.capability_id] if instant.capability_id != COUNTED else []})
            return PlanResult("succeeded", answer=instant.answer)
        if (content := said_plainly.note(text)) and self.app.registry.has("memory.save"):
            result = self._run_capability("memory.save", {"content": content}, None, token, f"Noted: {content}")
            self.history.append(self.conversation_id, "user", text)
            self.history.append(self.conversation_id, "assistant", result.answer or result.error or "It was not saved.", {"tools": ["memory.save"]})
            return result
        if (name := told.own_name(text)) and self.app.registry.has("memory.save"):  # a model took half a minute to come to the same question
            note = f"{told.MY_NAME}{name}."
            old = [each["id"] for each in self.app.memory.list("user", include_sensitive=False) if each["content"].startswith(told.MY_NAME)] if self.app.memory else []
            wanted = ("memory.change", {"what": str(old[-1]), "text": note}) if old and self.app.registry.has("memory.change") else ("memory.save", {"content": note})
            result = self._run_capability(*wanted, None, token, f"Nice to meet you, {name.split()[0]}. I'll remember your name." if not old else f"Your name is {name}. I'll remember it that way.")
            self.history.append(self.conversation_id, "user", text)
            self.history.append(self.conversation_id, "assistant", result.answer or result.error or "It was not saved.", {"tools": ["memory.save"]})
            return result
        result = self.app.planner.ask(
            text,
            conversation_id=self.conversation_id,
            conversation_store=self.history,
            save=False,
            stream=True,
            on_text=self.on_text,
            on_event=self.on_event,
            cancel_token=token,
            ask_user=self.ask_user,
            **({"aloud": True} if self.aloud else {}),
        )
        while result.status == "approval_required":
            approval = result.approval or {}
            approval_id = approval.get("approval_id")
            try:
                record = self.app.approvals.get(approval_id)
            except ApprovalError:
                return result
            payload = self.approval_payload(record)
            if payload["changed"]:
                self.app.approvals.withdraw(record["id"], payload["changed"])
                message = f"This can no longer be approved: {payload['changed']}. Nothing was run."
                self.on_text(message)
                return PlanResult("denied", error=message, steps=result.steps)
            decision = self.approval_callback(payload)
            if not decision:
                try:
                    self.app.approvals.deny(record["id"], record["args_digest"])
                except ApprovalError:
                    pass
                message = "Declined. Nothing was run."
                self.on_text(message)
                return PlanResult("denied", error="approval declined by user", steps=result.steps)
            try:
                self.app.approvals.approve(
                    record["id"], record["args_digest"], confirm=decision if isinstance(decision, str) else ""
                )
            except ApprovalError as exc:
                message = f"Approval failed: {exc}"
                self.on_text(message)
                return PlanResult("approval_invalid", error=str(exc), steps=result.steps)
            context = self.app.executor.context(token, result.paused.lookups if result.paused else None, ask_user=self.ask_user)
            outcome = self.app.executor.execute(
                record["capability_id"], record["args"], actor="user", source="deterministic",
                ctx=context, approval_id=record["id"], ask_user=self.ask_user,
            )
            if result.paused is None:
                return self._execution_as_result(outcome)
            if (said := self._said_at_once(text, record, outcome, context, result.steps)) is not None:
                self.on_text(said)
                return PlanResult("succeeded", answer=said, steps=result.steps)
            result = self.app.planner.carry_on(
                result.paused, outcome, stream=True, on_text=self.on_text, on_event=self.on_event, cancel_token=token
            )
        return result

    def _said_at_once(self, text: str, record: dict[str, Any], outcome: ExecutionResult, context: Any, steps: list[dict[str, Any]]) -> str | None:
        """How it went, in the tool's own words, when somebody asked for one thing and said yes to it. The model would need seconds to say the same."""
        output = outcome.output or {}
        if not outcome.ok or "note" in output or "also_set" in output or MORE_TO_DO.search(text):
            return None
        if record["capability_id"] == "records.stock_in" and re.search(r"\bfor (?:rs\.? ?|npr ?)?\d", text, re.I):  # what it cost is still to be written down
            return None
        if record["capability_id"] == "records.add" and ALREADY.search(text):  # the record is made, and what was done with it is still to be written down
            return None
        if record["capability_id"].partition(".")[0] in GOES_ON or any(step.get("status") == "succeeded" and self.app.registry.has(step.get("capability_id") or "") and self.app.registry.get(step["capability_id"]).changes for step in steps):
            return None
        capability = self.app.registry.get(record["capability_id"])
        if not capability.on_shelf or capability.answer_fn is None:
            return None
        try:
            answer = capability.answer_fn(context, outcome.args, output)
        except Exception:
            return None
        said = "\n".join(answer) if isinstance(answer, (list, tuple)) else str(answer or "")
        if not said.strip():
            return None
        self.history.append(self.conversation_id, "assistant", said, {"tools": [record["capability_id"]]})
        return said

    def take_up(self, capability_id: str, args: dict[str, Any], token: CancelToken, done: str = "") -> PlanResult:
        """What the model had proposed, asked about once more: it still needs its own yes."""
        result = self._run_capability(capability_id, args, None, token, done, source="model")
        self.history.append(self.conversation_id, "assistant", f"(Asked about {capability_id} once more.) {result.answer or result.error or ''}".strip(), {"tools": [capability_id]})
        return result

    def _run_capability(self, capability_id: str, args: dict[str, Any], lookups: Any, token: CancelToken, done: str = "", *, source: str = "deterministic") -> PlanResult:
        actor = "model" if source == "model" else "user"
        context = self.app.executor.context(token, lookups, ask_user=self.ask_user)
        result = self.app.executor.execute(capability_id, args, actor=actor, source=source, ctx=context)
        while result.status == "approval_required" and result.approval_id:
            record = self.app.approvals.get(result.approval_id)
            payload = self.approval_payload(record)
            if payload["changed"]:
                self.app.approvals.withdraw(record["id"], payload["changed"])
                message = f"This can no longer be approved: {payload['changed']}. Nothing was run."
                self.on_text(message)
                return PlanResult("denied", error=message)
            decision = self.approval_callback(payload)
            if not decision:
                self.app.approvals.deny(record["id"], record["args_digest"])
                self.on_text("Declined. Nothing was run.")
                return PlanResult("denied", error="approval declined by user")
            self.app.approvals.approve(record["id"], record["args_digest"], confirm=decision if isinstance(decision, str) else "")
            result = self.app.executor.execute(
                capability_id, args, actor=actor, source=source, ctx=context,
                approval_id=record["id"], ask_user=self.ask_user,
            )
        return self._execution_as_result(result, done)


# ---------------------------------------------------------------------------
# MCP server questions


def question_text(question: dict[str, Any]) -> str:
    return clean("MCP server question\n\n" + "\n".join(question_lines(question)))


def question_default_text(field: dict[str, Any]) -> str:
    if "default" not in field:
        return ""
    value = field["default"]
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(str(each) for each in value)
    return str(value)


def answer_question_fields(question: dict[str, Any], answers: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Turn typed or selected values into a validated ElicitResult content, or an error sentence."""
    content: dict[str, Any] = {}
    for field in question.get("fields") or []:
        try:
            present, value = parse_field_answer(field, answers.get(field["name"], ""))
        except ValueError as exc:
            return None, str(exc)
        if present:
            content[field["name"]] = value
    said = problem(content, question.get("schema") or {"type": "object", "properties": {}})
    if said:
        return None, said
    return content, ""


# ---------------------------------------------------------------------------
# kdialog fallback


def _kdialog_run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, check=False, timeout=600)


def ask_kdialog_approval(payload: dict[str, Any], run: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None) -> bool | str | None:
    run = run or _kdialog_run
    text = approval_text(payload)
    title = f"Approval required: {payload.get('capability_id') or 'request'}"
    wanted = (payload.get("preview") or {}).get("confirm")
    if wanted:
        result = run(["kdialog", "--title", title, "--inputbox", text + f"\n\nTo approve, type {wanted!r}:", "", "--geometry", "760x620"])
        if result.returncode != 0:
            return None
        answer = (result.stdout or "").strip()
        return answer if answer == wanted else False
    result = run(["kdialog", "--title", title, "--yesno", text, "--geometry", "760x620"])
    if result.returncode == 0:
        return True
    if result.returncode in (1, 255, -1):
        return False
    return None


def ask_kdialog_question(question: dict[str, Any], run: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None) -> dict[str, Any]:
    run = run or _kdialog_run
    title = f"MCP server question: {question.get('server') or 'server'}"
    fields = question.get("fields") or []
    if not fields:
        result = run(["kdialog", "--title", title, "--yesno", question_text(question) + "\n\nAccept this answer?", "--geometry", "720x540"])
        if result.returncode == 0:
            return {"action": "accept", "content": {}}
        return {"action": "decline"} if result.returncode == 1 else {"action": "cancel"}
    for _attempt in range(3):
        answers: dict[str, str] = {}
        for field in fields:
            prompt = f"{question.get('message', '')}\n\n{field_prompt(field)}"
            result = run([
                "kdialog", "--title", title, "--inputbox", prompt, question_default_text(field), "--geometry", "720x280",
            ])
            if result.returncode != 0:
                return {"action": "cancel"}
            answers[field["name"]] = (result.stdout or "").rstrip("\n")
        content, said = answer_question_fields(question, answers)
        if content is not None:
            return {"action": "accept", "content": content}
        run(["kdialog", "--title", title, "--msgbox", f"That answer did not fit the question: {said}", "--geometry", "720x240"])
    return {"action": "cancel"}


def run_kdialog(app: Any, run: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None) -> int:
    """A dialog-only fallback when PyQt6 is unavailable: input, exact approval dialogs and an answer box."""
    run = run or _kdialog_run
    if not shutil.which("kdialog"):
        print("error: sakura hotkey needs PyQt6 or kdialog", file=sys.stderr)
        return 1
    while True:
        prompt = run([
            "kdialog", "--title", f"Sakura — {status_line(app)}", "--inputbox",
            "Ask Sakura (Cancel/Esc to close):", "", "--geometry", "640x150",
        ])
        if prompt.returncode != 0:
            return 0
        text = (prompt.stdout or "").strip()
        if not text:
            return 0
        chunks: list[str] = []
        session = HotkeySession(
            app,
            on_text=chunks.append,
            approval_callback=lambda payload: ask_kdialog_approval(payload, run),
            ask_user=lambda question: ask_kdialog_question(question, run),
        )
        result = session.ask(text)
        answer = "".join(chunks).strip()
        if not answer:
            answer = result.answer or result.error or result.status
        run(["kdialog", "--title", "Sakura", "--msgbox", answer[:20000], "--geometry", "760x560"])


# ---------------------------------------------------------------------------
# PyQt6 window


def _qt_available() -> bool:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    try:
        from PyQt6 import QtWidgets  # noqa: F401
    except Exception:
        return False
    return True


def choose_toolkit(requested: str = "auto") -> str:
    """Which presentation to use, or an error name when none can run."""
    if requested in ("qt", "kdialog"):
        return requested
    if _qt_available():
        return "qt"
    if shutil.which("kdialog"):
        return "kdialog"
    return ""


def make_qt_question_dialog(question: dict[str, Any], warn: Callable[..., Any] | None = None) -> Any:
    """Build a PyQt6 dialog for one MCP server question; the caller reads `.answer` after exec()."""
    from PyQt6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout

    title = f"MCP server question: {question.get('server') or 'server'}"

    class QuestionDialog(QDialog):
        def __init__(self) -> None:
            super().__init__()
            self.question = question
            self.answer: dict[str, Any] = {"action": "cancel"}
            self.widgets: dict[str, Any] = {}
            self.setWindowTitle(title)
            self.resize(760, 620)
            layout = QVBoxLayout(self)
            body = QPlainTextEdit(question_text(question))
            body.setReadOnly(True)
            layout.addWidget(body, 1)
            for field in question.get("fields") or []:
                need = "required" if field.get("required") else "optional"
                if field.get("careful"):
                    need += "; looks like a secret"
                layout.addWidget(QLabel(f"{field.get('title') or field['name']} ({field['name']}, {need})"))
                if field.get("kind") in ("boolean", "choice"):
                    combo = QComboBox()
                    has_default = "default" in field
                    if not field.get("required") and not has_default:
                        combo.addItem("(omit)", "")
                    if field.get("kind") == "boolean":
                        combo.addItem("true", "true")
                        combo.addItem("false", "false")
                        default_data = ("true" if field.get("default") else "false") if has_default else ""
                    else:
                        for choice in field.get("choices") or []:
                            combo.addItem(str(choice["label"]), str(choice["value"]))
                        default_data = str(field.get("default", "")) if has_default else ""
                    if has_default:
                        index = combo.findData(default_data)
                        if index >= 0:
                            combo.setCurrentIndex(index)
                    self.widgets[field["name"]] = combo
                    layout.addWidget(combo)
                else:
                    edit = QLineEdit(question_default_text(field))
                    if field.get("kind") == "choices":
                        edit.setPlaceholderText("comma separated from: " + ", ".join(str(c["label"]) for c in field.get("choices") or []))
                    elif field.get("kind") == "json":
                        edit.setPlaceholderText("JSON")
                    self.widgets[field["name"]] = edit
                    layout.addWidget(edit)
            row = QHBoxLayout()
            decline, cancel, accept = QPushButton("Decline"), QPushButton("Cancel"), QPushButton("Accept")
            row.addStretch(1)
            row.addWidget(decline)
            row.addWidget(cancel)
            row.addWidget(accept)
            layout.addLayout(row)
            decline.clicked.connect(self.decline)
            cancel.clicked.connect(self.cancel)
            accept.clicked.connect(self.submit)
            decline.setDefault(True)

        def values(self) -> dict[str, str]:
            found: dict[str, str] = {}
            for name, widget in self.widgets.items():
                if isinstance(widget, QComboBox):
                    found[name] = str(widget.currentData() or "")
                elif isinstance(widget, QLineEdit):
                    found[name] = widget.text()
            return found

        def submit(self) -> bool:
            content, said = answer_question_fields(self.question, self.values())
            if content is None:
                (warn or QMessageBox.warning)(self, title, said)
                return False
            self.answer = {"action": "accept", "content": content}
            self.accept()
            return True

        def decline(self) -> None:
            self.answer = {"action": "decline"}
            self.accept()

        def cancel(self) -> None:
            self.answer = {"action": "cancel"}
            self.reject()

    return QuestionDialog()


def run_qt(app_factory: Callable[[], Any] | None = None, *, auto_close_ms: int | None = None) -> int:
    """Open the small PyQt6 window. The SakuraApp lives in the worker thread that uses it."""
    if not _qt_available():
        print("error: the hotkey window needs PyQt6 and a display (or install kdialog for the fallback)", file=sys.stderr)
        return 1
    from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
    from PyQt6.QtWidgets import (
        QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
    )
    from .app import SakuraApp

    app_factory = app_factory or SakuraApp.create

    class Worker(QThread):
        ready = pyqtSignal(str)
        chunk = pyqtSignal(str)
        notice = pyqtSignal(str)
        finished_result = pyqtSignal(dict)
        approval_requested = pyqtSignal(dict)
        question_requested = pyqtSignal(dict)
        status_changed = pyqtSignal(str)

        def __init__(self) -> None:
            super().__init__()
            self.requests: queue.Queue[tuple[str, Any]] = queue.Queue()
            self._approval_event = threading.Event()
            self._approval_result: bool | str | None = None
            self._question_event = threading.Event()
            self._question_result: dict[str, Any] = {"action": "cancel"}
            self._lock = threading.Lock()
            self._token: CancelToken | None = None

        def submit(self, text: str) -> None:
            self.requests.put(("ask", text))

        def cancel_current(self) -> None:
            with self._lock:
                if self._token is not None:
                    self._token.cancel()

        def stop(self) -> None:
            self.requests.put(("stop", None))

        def resolve_approval(self, decision: bool | str | None) -> None:
            with self._lock:
                self._approval_result = decision
            self._approval_event.set()

        def ask_approval(self, payload: dict[str, Any]) -> bool | str | None:
            self._approval_event.clear()
            self.approval_requested.emit(payload)
            self._approval_event.wait()
            with self._lock:
                return self._approval_result

        def resolve_question(self, answer: dict[str, Any]) -> None:
            with self._lock:
                self._question_result = answer
            self._question_event.set()

        def ask_question(self, question: dict[str, Any]) -> dict[str, Any]:
            self._question_event.clear()
            self.question_requested.emit(question)
            self._question_event.wait()
            with self._lock:
                return self._question_result

        def run(self) -> None:
            sakura = None
            try:
                sakura = app_factory()
                try:
                    self.ready.emit(status_line(sakura))
                except Exception as exc:
                    self.notice.emit(f"status unavailable: {type(exc).__name__}")
                while True:
                    kind, text = self.requests.get()
                    if kind == "stop":
                        break
                    token = CancelToken()
                    with self._lock:
                        self._token = token

                    def on_text(chunk: str) -> None:
                        self.chunk.emit(chunk)

                    def on_event(name: str, data: dict[str, Any]) -> None:
                        if name == "tool":
                            self.notice.emit(f"Using {data.get('capability_id') or 'tool'}…")
                        elif name == "tool_done":
                            self.notice.emit("Working…")
                        elif name == "model":
                            self.notice.emit("Thinking…")

                    self.notice.emit("Thinking…")
                    session = HotkeySession(
                        sakura, on_text=on_text, on_event=on_event,
                        approval_callback=self.ask_approval, ask_user=self.ask_question,
                    )
                    try:
                        result = session.ask(text, cancel_token=token)
                        payload = {"status": result.status, "answer": result.answer or "", "error": result.error}
                    except Exception as exc:
                        payload = {"status": "failed", "answer": "", "error": f"{type(exc).__name__}: {exc}"}
                    finally:
                        with self._lock:
                            self._token = None
                    try:
                        self.status_changed.emit(status_line(sakura))
                    except Exception:
                        pass
                    self.finished_result.emit(payload)
            finally:
                if sakura is not None:
                    sakura.close()

    class ApprovalDialog(QDialog):
        def __init__(self, payload: dict[str, Any]) -> None:
            super().__init__()
            self.decision: bool | str | None = None
            capability = payload.get("capability_id") or "request"
            self.setWindowTitle(f"Approval required: {capability}")
            self.resize(760, 620)
            layout = QVBoxLayout(self)
            body = QPlainTextEdit(approval_text(payload))
            body.setReadOnly(True)
            effect = clean(str((payload.get("preview") or {}).get("effect") or "")).replace("\n", " ")
            if effect:
                headline = QLabel(effect[:1].upper() + effect[1:])
                headline.setTextFormat(Qt.TextFormat.PlainText)  # a file name is no markup
                headline.setWordWrap(True)
                font = headline.font()
                font.setPointSizeF(font.pointSizeF() * 1.25)
                font.setBold(True)
                headline.setFont(font)
                layout.addWidget(headline)
            layout.addWidget(body, 1)
            wanted = (payload.get("preview") or {}).get("confirm")
            self.confirm = None
            if wanted:
                layout.addWidget(QLabel(f"To approve, type {wanted!r}:"))
                self.confirm = QLineEdit()
                layout.addWidget(self.confirm)
            row = QHBoxLayout()
            deny = QPushButton("Deny")
            approve = QPushButton("Approve")
            row.addStretch(1)
            row.addWidget(deny)
            row.addWidget(approve)
            layout.addLayout(row)
            deny.clicked.connect(self.reject)
            approve.clicked.connect(self.accept_clicked)

            def sync() -> None:
                approve.setEnabled(not wanted or (self.confirm is not None and self.confirm.text().strip() == wanted))

            if self.confirm is not None:
                self.confirm.textChanged.connect(sync)
                sync()
            deny.setDefault(True)

        def accept_clicked(self) -> None:
            if self.confirm is not None:
                self.decision = self.confirm.text().strip()
            else:
                self.decision = True
            self.accept()

        def reject(self) -> None:
            if self.decision is None:
                self.decision = False
            super().reject()

    class Window(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("Sakura")
            self.resize(720, 520)
            self.worker = Worker()
            layout = QVBoxLayout(self)
            self.status = QLabel("Starting Sakura…")
            self.status.setWordWrap(True)
            layout.addWidget(self.status)
            self.transcript = QPlainTextEdit()
            self.transcript.setReadOnly(True)
            layout.addWidget(self.transcript, 1)
            row = QHBoxLayout()
            self.input = QLineEdit()
            self.input.setPlaceholderText("Ask Sakura…")
            self.input.returnPressed.connect(self.send)
            self.ask_button = QPushButton("Ask")
            self.ask_button.clicked.connect(self.send)
            self.stop_button = QPushButton("Stop")
            self.stop_button.setEnabled(False)
            self.stop_button.clicked.connect(self.stop)
            row.addWidget(self.input, 1)
            row.addWidget(self.ask_button)
            row.addWidget(self.stop_button)
            layout.addLayout(row)
            self.busy = False
            self._streaming = False
            self._wrote_chunk = False
            self.worker.ready.connect(self.status.setText)
            self.worker.status_changed.connect(self.status.setText)
            self.worker.notice.connect(self.status.setText)
            self.worker.chunk.connect(self.append_chunk)
            self.worker.finished_result.connect(self.done)
            self.worker.approval_requested.connect(self.show_approval)
            self.worker.question_requested.connect(self.show_question)
            self.worker.start()

        def append_chunk(self, chunk: str) -> None:
            if not chunk:
                return
            self._wrote_chunk = True
            cursor = self.transcript.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            cursor.insertText(clean(chunk))
            self.transcript.setTextCursor(cursor)
            self.transcript.ensureCursorVisible()

        def send(self) -> None:
            text = self.input.text().strip()
            if not text or self.busy:
                return
            self.input.clear()
            if self.transcript.toPlainText():
                self.append_chunk("\n\n")
            self.append_chunk(f"You: {text}\nSakura: ")
            self.busy = True
            self._wrote_chunk = False
            self.ask_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            self.worker.submit(text)

        def stop(self) -> None:
            self.worker.cancel_current()
            self.worker.resolve_approval(False)

        def done(self, payload: dict[str, Any]) -> None:
            if payload.get("error") and not self._wrote_chunk:
                self.append_chunk(f"[{payload.get('status')}: {payload['error']}]")
            elif payload.get("error"):
                if payload["error"] != "approval declined by user":  # the window has said so already
                    self.append_chunk(f"\n[{payload['error']}]")
            self.busy = False
            self._wrote_chunk = False
            self._streaming = False
            self.ask_button.setEnabled(True)
            self.stop_button.setEnabled(False)
            self.input.setFocus()

        def show_approval(self, payload: dict[str, Any]) -> None:
            dialog = ApprovalDialog(payload)
            dialog.exec()
            self.worker.resolve_approval(dialog.decision)

        def show_question(self, question: dict[str, Any]) -> None:
            dialog = make_qt_question_dialog(question)
            dialog.exec()
            self.worker.resolve_question(dialog.answer)

        def closeEvent(self, event: Any) -> None:
            self.worker.cancel_current()
            self.worker.resolve_approval(False)
            self.worker.resolve_question({"action": "cancel"})
            self.worker.stop()
            self.worker.wait(3000)
            super().closeEvent(event)

    qt_app = QApplication.instance() or QApplication(sys.argv[:1])
    qt_app.setApplicationName("Sakura")
    window = Window()
    window.show()
    if auto_close_ms is not None:
        QTimer.singleShot(auto_close_ms, window.close)
    code = qt_app.exec()
    window.worker.wait(3000)
    return int(code)


def run_hotkey(*, toolkit: str = "auto", app_factory: Callable[[], Any] | None = None) -> int:
    """Open the hotkey window with the chosen implementation."""
    chosen = choose_toolkit(toolkit)
    if chosen == "qt":
        return run_qt(app_factory)
    if chosen == "kdialog":
        if app_factory is not None:
            sakura = app_factory()
            try:
                return run_kdialog(sakura)
            finally:
                sakura.close()
        from .app import SakuraApp
        sakura = SakuraApp.create()
        try:
            return run_kdialog(sakura)
        finally:
            sakura.close()
    print("error: sakura hotkey needs PyQt6 or kdialog, and a display", file=sys.stderr)
    return 1
