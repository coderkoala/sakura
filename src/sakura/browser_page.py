"""A page in the browser window as text for a small model: what it says, and its controls with their numbers.

The driver sends the page as a tree (Patchright's accessibility snapshot, with secrets already taken out). A tree costs a model
several times what its text does, so this writes lines: `# Heading`, `text`, `[e12 button "Search"]`, one line for a table row.
"""

import re
from typing import Any, Iterator
from urllib.parse import urlsplit

from .context import chars_for_tokens, estimate_tokens
from .privacy import redact_secrets
from .webpage import site_of, terms

VIEW_TOKENS = 1500
CHOICES = 15  # of a list that are shown
NAME_CHARS = 120
FIELDS = frozenset({"textbox", "searchbox", "spinbutton"})
BUTTONS = {"button": "button", "menuitem": "menu item", "tab": "tab", "checkbox": "checkbox", "radio": "choice", "switch": "switch",
           "option": "option", "menuitemcheckbox": "menu item", "menuitemradio": "menu item", "slider": "slider", "treeitem": "item"}
STOPS = {
    "check": "This page asks whether its visitor is a person. Only the user answers that, in the window. Tell them, and stop here.",
    "refused": "This site refuses the visit. Leave it alone, and tell the user.",
    "question": "The page has put up a question, and only the user answers it, in the window",
    "unread": "That was done, but the page could not be read afterwards. Read it before anything else",
}


def _short(text: Any, most: int = NAME_CHARS) -> str:
    said = " ".join(str(text or "").split())
    return said if len(said) <= most else said[: most - 1].rstrip() + "…"


def _states(node: dict[str, Any]) -> str:
    states = [name for name in ("disabled", "pressed", "selected") if node.get(name)]
    if node.get("role") in ("checkbox", "radio", "switch", "menuitemcheckbox", "menuitemradio"):
        states.insert(0, "on" if node.get("checked") else "off")
    if "expanded" in node:
        states.append("open" if node["expanded"] else "closed")
    return "".join(f", {state}" for state in states)


class _Lines:
    def __init__(self, page: str):
        self.site = site_of(page)
        self.lines: list[str] = []
        self.line: list[str] = []

    def end(self) -> None:
        text = " ".join(part for part in self.line if part)
        self.line = []
        # A label stands before its field, whose name says the same.
        if text and self.lines and text.startswith("[") and f'"{self.lines[-1]}"' in text:
            self.lines.pop()
        if text and (not self.lines or self.lines[-1] != text):
            self.lines.append(text)

    def control(self, node: dict[str, Any]) -> str:
        """One control. Only one with a number can be used."""
        role, ref = node.get("role"), node.get("ref", "")
        name = _short(node.get("name") or (node.get("text") if role in BUTTONS else ""))
        if node.get("secret"):
            return f'[field "{name}"{", filled in" if node.get("filled") else ""}: only the user types here]'
        number = f"{ref} " if ref else ""
        if role in FIELDS:
            holds = _short(node.get("text"), 200)
            return f'[{number}field "{name or _short(node.get("placeholder")) or "without a name"}"{_states(node)}' + (f': "{holds}"]' if holds else "]")
        if role == "combobox":
            options = [child for child in _walk(node) if child.get("role") == "option"]
            if not options:
                holds = _short(node.get("text"), 200)
                return f'[{number}field "{name}"' + (f': "{holds}"]' if holds else "]")
            shown = [_short(option.get("name"), 40) + (" (chosen)" if option.get("selected") else "") for option in options[:CHOICES]]
            more = f" | and {len(options) - CHOICES} more" if len(options) > CHOICES else ""
            return f'[{number}list "{name}": {" | ".join(shown)}{more}]'
        if role == "link":
            leads = site_of(node.get("url") or "")
            away = f" to {leads}" if leads and leads != self.site else ""
            return f'[{number}link "{name or _short(urlsplit(node.get("url") or "").path) or "without a name"}"{away}]'
        return f'[{number}{BUTTONS[role]} "{name}"{_states(node)}]'

    def add(self, node: Any, *, inside: bool = False) -> None:
        """`inside` a row or a heading everything stays on one line."""
        if isinstance(node, str):
            self.line.append(" ".join(node.split()))
            return
        role = node.get("role")
        if role in FIELDS or role == "combobox" or role in BUTTONS or role == "link":
            self.line.append(self.control(node))
            return
        if role == "check":
            self.line.append("(a human check: only the user answers it, in the window)")
            return
        if role in ("img", "separator", "presentation", "none") and not node.get("children"):
            if role == "img" and node.get("name"):
                self.line.append(f"(picture: {_short(node['name'], 80)})")
            return
        alone = not inside and role not in ("emphasis", "strong", "code", "superscript", "subscript", "text", "time", "mark", "deletion", "insertion")
        if alone:
            self.end()
        children = node.get("children") or []
        if role == "heading":
            self.line.append("#" * min(int(node.get("level") or 2), 4))
            if not any(isinstance(child, dict) and child.get("ref") and child.get("role") in ("link", "button") for child in children):
                self.line.append(_short(node.get("name") or node.get("text"), 300))
                children = []
        elif node.get("text") or not children:  # a table cell has its words as a name
            self.line.append(" ".join(str(node.get("text") or node.get("name") or "").split()))
        for position, child in enumerate(children):
            if role == "row" and position and self.line:
                self.line.append("|")
            self.add(child, inside=inside or role in ("row", "heading", "paragraph"))
        if alone:
            self.end()


def _walk(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for child in node.get("children") or []:
            yield from _walk(child)


def page_lines(tree: list[Any], page: str) -> list[str]:
    lines = _Lines(page)
    for node in tree:
        lines.add(node)
        lines.end()
    return lines.lines


def _parts(lines: list[str]) -> list[str]:
    parts, part, room = [], [], VIEW_TOKENS
    for line in lines:
        line = line[: chars_for_tokens(line, VIEW_TOKENS // 2)]
        cost = estimate_tokens(line) + 1
        if part and cost > room:
            parts.append("\n".join(part))
            part, room = [], VIEW_TOKENS
        part.append(line)
        room -= cost
    return [*parts, "\n".join(part)]


def _about(lines: list[str], find: str) -> list[str]:
    """The lines that have words of `find`, each with its neighbours and the heading above it."""
    wanted = set(terms(find))
    hits = [(len(wanted & set(terms(line))), number) for number, line in enumerate(lines)]
    best = max((score for score, _ in hits), default=0)
    keep: set[int] = set()
    for score, number in hits:
        if score and score >= best * 0.6:
            keep.update(range(max(0, number - 1), min(len(lines), number + 3)))
            keep.update([above for above in range(number, -1, -1) if lines[above].startswith("#")][:1])
    chosen, before = [], -1
    for number in sorted(keep):
        if number > before + 1:
            chosen.append("…")
        chosen.append(lines[number])
        before = number
    return chosen


def page_text(view: dict[str, Any], *, find: str = "", part: int = 1) -> dict[str, Any]:
    """What a model is shown of the window. Never more than `VIEW_TOKENS` of the page's own text."""
    shown: dict[str, Any] = {"url": view["url"].split("#")[0][:300], "title": _short(view["title"])}
    for note in [*view.get("notes", ()), *view.get("refused", ())]:
        shown.setdefault("notes", []).append(_short(note, 200))
    if view.get("tabs", 1) > 1:
        shown["tabs"] = view["tabs"]
    if view.get("stop"):
        said = STOPS[view["stop"]] + (f': "{_short(view.get("question"), 300)}"' if view["stop"] == "question" else "")
        return {**shown, "stop": view["stop"], "text": said}
    lines = redact_secrets("\n".join(page_lines(view["tree"], view["url"])))[0].split("\n")
    if find:
        found = _about(lines, find)
        if not found:
            return {**shown, "text": f"(nothing on this page has the words {find!r}. Read it without them)"}
        return {**shown, "about": find, "text": _parts(found)[0]}
    parts = _parts(lines)
    if part > len(parts):
        return {**shown, "text": f"(this page has only {len(parts)} part{'s' if len(parts) > 1 else ''})"}
    return {**shown, **({"part": part, "parts": len(parts)} if len(parts) > 1 else {}), "text": parts[part - 1] or "(an empty page)"}


def without_query(url: str) -> str:
    """For the log: which page, without what somebody looked for on it."""
    return re.split(r"[?#]", url, maxsplit=1)[0][:300]
