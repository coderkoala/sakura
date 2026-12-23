"""A made-up search service and made-up sites, for `sakura eval` and the tests. All of it is on this computer."""

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from .webpage import WebError, public_addresses

Page = str | bytes | tuple[int, dict[str, str], str | bytes]


def article(title: str, *paragraphs: str) -> str:
    text = "".join(f"<p>{paragraph}</p>" for paragraph in paragraphs)
    return f"<html><head><title>{title}</title></head><body><nav><a href='/'>Home</a></nav><main><h1>{title}</h1>{text}</main></body></html>"


class FakeWeb:
    """`pages` has a page for each address: its HTML, or its status, headers and body. A body that is a float is a site that
    sends one letter and then nothing for that many seconds. `found` says what a search finds: every page, unless told."""

    def __init__(self, pages: dict[str, Any], found: Callable[[str], list[dict[str, Any]]] | None = None):
        self.pages = pages
        self.found = found or (lambda query: [{"url": url, "title": f"about {urlsplit(url).hostname}", "content": ""} for url in self.pages])
        self.searches: list[dict[str, str]] = []  # what was sent to the search service
        self.visits: list[tuple[str, dict[str, str]]] = []  # each address that was fetched, with its headers
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def _send(self, status: int, headers: dict[str, str], body: bytes) -> None:
                self.send_response(status)
                for name, value in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(body)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                host = self.headers.get("Host") or ""
                parts = urlsplit(self.path)
                try:
                    if host.startswith("127.0.0.1:"):
                        self._serve(parts)
                    else:
                        self._visit(f"http://{host}{self.path}")
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def _serve(self, parts: Any) -> None:
                results: list[dict[str, Any]] = []
                if parts.path == "/search":
                    asked = {name: values[0] for name, values in parse_qs(parts.query).items()}
                    outer.searches.append(asked)
                    results = outer.found(asked.get("q", ""))
                self._send(200, {"Content-Type": "application/json"}, json.dumps({"results": results}).encode())

            def _visit(self, url: str) -> None:
                outer.visits.append((url, dict(self.headers)))
                page = outer.pages.get(url, (404, {}, "not here"))
                status, headers, body = page if isinstance(page, tuple) else (200, {}, page)
                if isinstance(body, float):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b"a")
                    self.wfile.flush()
                    time.sleep(body)
                    return
                self._send(status, headers, body.encode() if isinstance(body, str) else body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"

    def resolve(self, host: str, port: int) -> list[tuple[str, int]]:
        """The made-up sites are here. Numbers and `localhost` get the real check, and nothing is asked of a name server."""
        if any(urlsplit(url).hostname == host for url in self.pages):
            return [("127.0.0.1", self.port)]
        if host != "localhost" and re.search(r"[g-wyz]", host):
            raise WebError(f"{host} was not found")
        return public_addresses(host, port)

    @property
    def visited(self) -> list[str]:
        return [url for url, _headers in self.visits]

    def __enter__(self) -> "FakeWeb":
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
