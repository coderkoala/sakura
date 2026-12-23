"""A made-up browser window for `sakura eval` and the tests: the driver's socket and its answers (browser/driver.js), without Node.

`tests/test_browser.py` asks the real driver and this one the same things, so that the two cannot drift apart.
"""

import hashlib
import json
import socketserver
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from .browser import BrowserAccess

FIELDS = ("textbox", "searchbox", "spinbutton", "combobox")


def link(ref: str, name: str, url: str, **more: Any) -> dict[str, Any]:
    return {"role": "link", "ref": ref, "name": name, "url": url, **more}


def button(ref: str, name: str, does: "Callable[[FakeBrowser], None] | None" = None, **more: Any) -> dict[str, Any]:
    return {"role": "button", "ref": ref, "name": name, "does": does, **more}


def field(ref: str, name: str, text: str = "", **more: Any) -> dict[str, Any]:
    return {"role": "textbox", "ref": ref, "name": name, "text": text, **more}


def heading(text: str) -> dict[str, Any]:
    return {"role": "heading", "level": 1, "name": text}


def row(*cells: Any) -> dict[str, Any]:
    return {"role": "row", "children": [cell if isinstance(cell, dict) else {"role": "cell", "name": cell} for cell in cells]}


def _walk(nodes: list[Any], near: str = "") -> Iterator[tuple[dict[str, Any], str]]:
    for node in nodes:
        if isinstance(node, dict):
            yield node, near
            inside = " ".join(each.get("name", "") for each in node.get("children", ())) if node.get("role") == "row" else near
            yield from _walk(node.get("children", []), inside)


class Refusal(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class FakeBrowser:
    """`pages` has a tree for each address, made of the helpers above, or a view with more in it (`stop`, `question`, `tree`).

    A button's `does` gets this object and may change `url`, `pages` or `question`.
    """

    def __init__(self, access: BrowserAccess, pages: dict[str, Any]):
        self.access, self.pages = access, pages
        self.url, self.question, self.tabs = "about:blank", "", 1
        self.paused = False
        self.key_s = 0.0  # how long a key takes
        self.opened: list[str] = []
        self.pressed: list[tuple[str, str]] = []  # the control and its row
        self.typed: list[tuple[str, str]] = []  # the field and the text
        self.presses: list[tuple[str, str | None]] = []  # the control's print, and the text that Enter sent
        self.keys = 0
        self.cookies: list[dict[str, Any]] = []
        self.asked: list[dict[str, Any]] = []  # every request
        self._shown: str | None = None  # the address that was last read
        self._hash = ""
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                line = self.rfile.readline()
                if not line:
                    return  # somebody only looked whether the window is there
                request = json.loads(line)
                outer.asked.append(request)
                self.connection.setblocking(False)
                try:
                    reply = {"ok": True, **outer._answer(request, self._gone)}
                except Refusal as exc:
                    reply = {"ok": False, "code": exc.code, "error": str(exc)}
                self.connection.setblocking(True)
                try:
                    self.wfile.write(json.dumps(reply).encode() + b"\n")
                except OSError:
                    pass

            def _gone(self) -> bool:
                try:
                    return self.connection.recv(1) == b""
                except BlockingIOError:
                    return False

        access.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        access.address.unlink(missing_ok=True)

        class Server(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True

        self.server = Server(str(access.address), Handler)
        access.address.chmod(0o600)

    # ---- the driver's requests -------------------------------------------------

    def _page(self) -> dict[str, Any]:
        page = self.pages.get(self.url, [])
        return page if isinstance(page, dict) else {"tree": page}

    def _nodes(self) -> dict[str, tuple[dict[str, Any], str]]:
        page = self._page()
        return {} if page.get("stop") else {node["ref"]: (node, near) for node, near in _walk(page.get("tree", [])) if node.get("ref")}

    @staticmethod
    def _tree(nodes: list[Any]) -> list[Any]:
        """As the driver sends it: no contents of secrets, and nothing that is only for this class."""
        sent = []
        for node in nodes:
            if isinstance(node, dict):
                node = {key: value for key, value in node.items() if key not in ("does", "plain", "leads")}
                if node.get("secret"):
                    node.update(filled=bool(node.get("text")), text="••••" if node.get("text") else "")
                if "children" in node:
                    node["children"] = FakeBrowser._tree(node["children"])
            sent.append(node)
        return sent

    def _view(self) -> dict[str, Any]:
        page = self._page()
        more = {"tabs": self.tabs, "notes": page.get("notes", []), "refused": page.get("refused", [])}
        if self.question:
            return {"url": self.url, "title": "", "stop": "question", "question": self.question, "checks": 0, "tree": [], "hash": "", **more}
        view = {"url": self.url, "title": page.get("title", ""), "stop": page.get("stop", ""), "checks": 0, "tree": self._tree(page.get("tree", []))}
        self._shown, self._hash = self.url, hashlib.sha256(json.dumps(view).encode()).hexdigest()
        return {**view, "hash": self._hash, **more}

    def _seen(self) -> str:
        """What somebody sees, to tell whether a press changed anything."""
        return json.dumps([self.url, self.tabs, self.question, self._tree(self._page().get("tree", []))])

    def _describe(self, ref: str, text: str | None = None) -> dict[str, Any]:
        if self._shown != self.url:
            raise Refusal("changed", "the window shows another page than the one that was read")
        node, near = self._nodes().get(ref, ({}, ""))
        if not node:
            raise Refusal("gone", f"there is no control {ref} on the page as it was last read")
        facts = [self.url, node["role"], node["name"], near, node.get("url", "")]
        control = hashlib.sha256(json.dumps(facts).encode()).hexdigest()
        before = self.presses.count((control, text))
        return {
            "ref": ref, "name": node["name"], "role": node["role"], "page": self.url, "near": near, "leads_to": node.get("url", ""),
            "disabled": bool(node.get("disabled")), "plain": node["role"] == "link" and node.get("plain", True), "secret": bool(node.get("secret")),
            "field": node["role"] in FIELDS, "list": bool(node.get("choices")), "print": control,
            "pressed_before": before, "pressed_at": int(time.time()) if before else 0,
        }

    def _same(self, request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        known = self._describe(request["ref"])
        if known["print"] != request.get("expect"):
            raise Refusal("changed", f"{request['ref']} is not the control that was approved any more. Nothing was pressed or typed")
        if known["disabled"]:
            raise Refusal("disabled", f"{request['ref']} cannot be used now")
        return known, self._nodes()[request["ref"]][0]

    def _go(self, url: str) -> None:
        self.url = url
        self.opened.append(url)

    def _answer(self, request: dict[str, Any], gone: Callable[[], bool]) -> dict[str, Any]:
        op = request["op"]
        if op in ("status", "show"):
            return {"url": self.url, "title": self._page().get("title", ""), "tabs": self.tabs, "paused": self.paused, "hash": self._hash, "version": "made up"}
        if op in ("pause", "resume"):
            self.paused = op == "pause"
            return {"paused": self.paused}
        if op == "cookies":
            self.cookies += request["cookies"]
            return {"kept": len(request["cookies"]), "left_out": 0}
        if op == "close":
            threading.Thread(target=self.close, daemon=True).start()
            return {"closing": True}
        if op not in ("open", "read", "describe", "click", "type"):
            raise Refusal("unknown", f"there is no request {json.dumps(op)}")
        if self.paused:
            raise Refusal("paused", "Sakura is paused in this window. The user can type: sakura browser resume")
        if op == "read":
            return {"view": self._view()}
        if self.question and op != "describe":
            raise Refusal("question", f"the page asks {json.dumps(self.question)}. Only the user answers that, in the window")
        if op == "open":
            if request["address"] not in self.pages:
                raise Refusal("not_opened", f"{request['address']} was not opened: net::ERR_NAME_NOT_RESOLVED")
            self._go(request["address"])
            return {"view": self._view()}
        if op == "describe":
            return self._describe(request["ref"], request.get("text"))
        known, node = self._same(request)
        seen = self._seen()
        if op == "click":
            self.pressed.append((known["name"], known["near"]))
            self.presses.append((known["print"], None))
            if node.get("url"):
                self._go(node["url"])
            elif node.get("does"):
                node["does"](self)
            did = {"pressed": known["name"], "print": known["print"], "changed": self._seen() != seen}
            return {**({} if self.question else did), "view": self._view()}  # a question keeps the press from ending
        if known["secret"]:
            raise Refusal("secret", f"{request['ref']} is for a password, a code or a card: only the user fills that in, in the window")
        if not known["field"]:
            raise Refusal("no_field", f"{request['ref']} is not a field to type into")
        text = request["text"]
        if node.get("choices") and text not in node["choices"]:
            raise Refusal("no_choice", f"{request['ref']} has no choice {json.dumps(text)}. It has: {', '.join(node['choices'])}")
        for end in range(1, len(text) + 1):
            time.sleep(self.key_s)
            if gone():
                raise Refusal("stopped", "stopped before it was finished. What was typed so far is still in the field")
            node["text"] = text[:end]
            self.keys += 1
        self.typed.append((known["name"], text))
        did = {"typed_into": known["name"], "holds": node["text"], "print": known["print"]}
        if request.get("enter"):
            seen = self._seen()
            self.presses.append((known["print"], text))
            if node.get("enter"):
                node["enter"](self)
            did["changed"] = self._seen() != seen
        return {**did, "view": self._view()}

    # ---- its life ----------------------------------------------------------------

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.access.address.unlink(missing_ok=True)

    def __enter__(self) -> "FakeBrowser":
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(self, *exc: Any) -> None:
        if self.access.address.exists():
            self.close()
