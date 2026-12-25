"""The last command and its exit code from the user's shell, and never its output.

The Bash integration sets `SAKURA_LAST_COMMAND` and `SAKURA_LAST_STATUS` before each prompt (only in an
interactive shell, and not when `SAKURA_SHELL_CONTEXT` is off). Sakura shows that small fact to the local
model and to `?why`; it never includes command output unless the user pipes it.
"""

import os
from typing import Any, Mapping

from .privacy import redact_secrets
from .words import visible

COMMAND_ENV = "SAKURA_LAST_COMMAND"
STATUS_ENV = "SAKURA_LAST_STATUS"
OFF_VALUES = ("0", "off", "false", "no")
MOST_CHARS = 500


def from_env(env: Mapping[str, str] | None = None) -> dict[str, Any] | None:
    values = os.environ if env is None else env
    raw = str(values.get(COMMAND_ENV) or "")
    if not raw.strip():
        return None
    command, _ = redact_secrets(visible(raw))
    command = " ".join(command.split()).strip()
    if not command:
        return None
    if len(command) > MOST_CHARS:
        command = command[: MOST_CHARS - 1].rstrip() + "…"
    status_raw = str(values.get(STATUS_ENV) or "").strip()
    try:
        status = int(status_raw)
    except ValueError:
        status = None
    return {"command": command, "exit_code": status}


def prompt_note(context: dict[str, Any] | None) -> str:
    """What the local model is told about the shell, clearly from Sakura and not from the user."""
    if not context:
        return ""
    code = f" and exited with code {context['exit_code']}" if context.get("exit_code") is not None else ""
    return (
        f"[From Sakura's shell, not the user: the last shell command was {context['command']!r}{code}. "
        "Its output was not shared.]"
    )


def why_line(context: dict[str, Any] | None) -> str:
    if not context:
        return ""
    code = f" (exit code {context['exit_code']})" if context.get("exit_code") is not None else ""
    return f"Last shell command: {context['command']}{code}. Its output was not shared."
