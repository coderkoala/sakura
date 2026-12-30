"""Reasoning display and effort settings, with the Ctrl+O panel in the gateway.

Two user-facing knobs:
- display: `off`, `summary` (the default: one live sentence next to the spinner) or `full`
  (streams the model's reasoning text above the answer, muted, slanted and behind a bar; reasoning is never saved in
  conversations);
- effort: `default` (the provider's `extra_body`, e.g. llama.cpp `reasoning_effort = "low"`),
  or an explicit request override: `none`, `minimal`, `low`, `medium`, `high`.

Runtime choices live in owner-only SQLite `session_state` (`ui.reasoning_display`,
`assistant.reasoning_effort`). Config defaults are `[gateway] reasoning` and
`[assistant] reasoning_effort`. `[gateway] control_o = true` (the default) binds Ctrl+O at
the interactive terminal prompt to the settings panel.
"""

from typing import Any

DISPLAY_MODES = ("off", "summary", "full")
EFFORT_LEVELS = ("default", "none", "minimal", "low", "medium", "high")
DISPLAY_KEY = "ui.reasoning_display"
EFFORT_KEY = "assistant.reasoning_effort"
PANEL_TITLE = "Reasoning settings (Ctrl+O)"


def _row(db: Any, key: str) -> str | None:
    if db is None:
        return None
    try:
        row = db.conn.execute(
            "SELECT value FROM session_state WHERE key = ?", (key,)
        ).fetchone()
    except Exception:
        return None
    return str(row["value"]) if row is not None else None


def _set(db: Any, key: str, value: str) -> None:
    db.conn.execute(
        "INSERT OR REPLACE INTO session_state(key, value) VALUES(?, ?)", (key, value)
    )
    db.conn.commit()


def _delete(db: Any, key: str) -> None:
    db.conn.execute("DELETE FROM session_state WHERE key = ?", (key,))
    db.conn.commit()


def display_name(db: Any, config: Any) -> str:
    value = _row(db, DISPLAY_KEY)
    if value is None:
        value = str(getattr(config, "gateway_reasoning", "summary") or "summary")
    return value if value in DISPLAY_MODES else "summary"


def effort_name(db: Any, config: Any) -> str:
    value = _row(db, EFFORT_KEY)
    if value is None:
        value = str(getattr(config, "assistant_reasoning_effort", "default") or "default")
    return value if value in EFFORT_LEVELS else "default"


def display_source(db: Any, config: Any) -> str:
    if _row(db, DISPLAY_KEY) is not None:
        return "session"
    return "config"


def effort_source(db: Any, config: Any) -> str:
    if _row(db, EFFORT_KEY) is not None:
        return "session"
    return "config"


def set_display(db: Any, mode: str) -> str:
    mode = str(mode or "").strip().lower()
    if mode not in DISPLAY_MODES:
        raise ValueError(f"reasoning display must be one of: {', '.join(DISPLAY_MODES)}")
    _set(db, DISPLAY_KEY, mode)
    return mode


def set_effort(db: Any, level: str) -> str:
    level = str(level or "").strip().lower()
    if level not in EFFORT_LEVELS:
        raise ValueError(f"reasoning effort must be one of: {', '.join(EFFORT_LEVELS)}")
    _set(db, EFFORT_KEY, level)
    return level


def reset(db: Any) -> None:
    _delete(db, DISPLAY_KEY)
    _delete(db, EFFORT_KEY)


def cycle_display(current: str) -> str:
    """summary -> full -> off -> summary (first press turns full reasoning on)."""
    order = ("summary", "full", "off")
    try:
        return order[(order.index(current) + 1) % len(order)]
    except ValueError:
        return "summary"


def cycle_effort(current: str) -> str:
    try:
        return EFFORT_LEVELS[(EFFORT_LEVELS.index(current) + 1) % len(EFFORT_LEVELS)]
    except ValueError:
        return "default"


MOST_THINKING = {True: 700, False: 1800}  # tokens, for an answer that is spoken and for one that is read. One call in a hundred needs more than 800 with its answer; one ran on for 97 seconds
ENOUGH = "\n\nThat is enough thinking. I go on with what I have. Whatever I have not checked to the end, I call unsure in my answer.\n"


def with_an_end(extra: dict[str, Any] | None, provider: Any, aloud: bool) -> dict[str, Any] | None:
    """An end to the thinking before one answer, for our own model server. Not where the owner chose an effort or a limit."""
    if provider.type != "llama_cpp" or extra is not None or any("budget" in name for name in provider.extra_body):
        return extra
    return {"reasoning_budget_tokens": MOST_THINKING[aloud], "reasoning_budget_message": ENOUGH}


def request_extra(db: Any, config: Any) -> dict[str, Any] | None:
    """The request body override for this ask, or None to keep the provider's configured value."""
    effort = effort_name(db, config)
    if effort == "default":
        return None
    return {"reasoning_effort": effort}


def panel_lines(display: str, effort: str) -> list[str]:
    return [
        PANEL_TITLE,
        f"  display: {display}   [d or Enter] cycle summary -> full -> off",
        f"  effort:  {effort}   [e] cycle default -> none -> minimal -> low -> medium -> high",
        "  [r] reset to config defaults   [q or Esc] close",
        "  Changes apply to later model calls; reasoning text is never saved.",
    ]


def panel_status_lines(display: str, effort: str) -> list[str]:
    return [
        f"Reasoning display: {display}. Reasoning effort: {effort}.",
        "Ctrl+O opens the panel; ?reasoning shows or changes these settings too.",
    ]


def command_lines(app: Any, raw: str) -> tuple[list[str], bool]:
    """Handle `?reasoning [show|display MODE|effort LEVEL|toggle|reset]`."""
    tokens = str(raw or "").split()
    action = tokens[0].lower() if tokens else "show"
    display = display_name(app.db, app.config)
    effort = effort_name(app.db, app.config)
    if action in ("show", "status") and len(tokens) <= 1:
        return (
            [
                f"Reasoning display: {display} ({display_source(app.db, app.config)}; choices: {', '.join(DISPLAY_MODES)})",
                f"Reasoning effort: {effort} ({effort_source(app.db, app.config)}; choices: {', '.join(EFFORT_LEVELS)})",
                f"Ctrl+O at the gateway prompt opens the reasoning panel (enabled: {str(bool(getattr(app.config, 'gateway_control_o', True))).lower()}).",
                "Change: ?reasoning display off|summary|full | ?reasoning effort LEVEL | ?reasoning toggle | ?reasoning reset",
            ],
            True,
        )
    if action == "display" and len(tokens) == 2:
        try:
            display = set_display(app.db, tokens[1])
        except ValueError as exc:
            return ([f"error: {exc}"], False)
        return ([f"Reasoning display: {display}."], True)
    if action == "effort" and len(tokens) == 2:
        try:
            effort = set_effort(app.db, tokens[1])
        except ValueError as exc:
            return ([f"error: {exc}"], False)
        return ([f"Reasoning effort: {effort}."], True)
    if action == "toggle" and len(tokens) == 1:
        display = set_display(app.db, cycle_display(display))
        return ([f"Reasoning display: {display}."], True)
    if action == "reset" and len(tokens) == 1:
        reset(app.db)
        return (
            [
                f"Reasoning settings reset: display {display_name(app.db, app.config)}, effort {effort_name(app.db, app.config)}.",
            ],
            True,
        )
    return (
        [
            "usage: ?reasoning [show|display off|summary|full|effort default|none|minimal|low|medium|high|toggle|reset]"
        ],
        False,
    )
