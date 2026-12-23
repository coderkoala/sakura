#!/usr/bin/env python3
"""One question that needs the real browser window, asked in the real gateway, with a record of what happened.

    SAKURA_HOME=<a throwaway one with a verified model> python3 scripts/live_browser.py --output docs/rebuild/bench-results/browser-live-run.json

Opens a visible window on this display and goes out to the internet, so it is no test for every day. It types what a user would type: the
question, then `approve` for looking. A card for a press or a text is not approved: that ends the run. The window has a new profile without
any sign-in, and is closed at the end. Never run this with your own SAKURA_HOME: it refuses one that has notes or conversations.
"""

import argparse
import fcntl
import json
import os
import pty
import re
import select
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sakura.app import SakuraApp  # noqa: E402

ASK = "Open example.org in the browser window, follow the link on that page, and tell me in one sentence what the page behind it is about."
PROMPT, QUESTION = "sakura> ", "[y/N] "
CODES = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")


class Terminal:
    """The gateway in a terminal of its own, as text."""

    def __init__(self, env: dict[str, str]):
        self.process, self.master = pty.fork()
        if self.process == 0:
            os.execvpe(sys.executable, [sys.executable, str(ROOT / "bin/sakura")], env)
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", 60, 130, 0, 0))
        self.raw, self.start = "", time.monotonic()

    def until(self, wanted: str, seconds: float) -> str:
        """What appears until `wanted` stands at the end, without colours and with what was overwritten taken out."""
        began, deadline = len(self.raw), time.monotonic() + seconds
        while time.monotonic() < deadline:
            if select.select([self.master], [], [], 0.2)[0]:
                try:
                    self.raw += os.read(self.master, 65536).decode(errors="replace")
                except OSError:
                    break
            elif plain(self.raw[began:]).rstrip(" ").endswith(wanted.rstrip(" ")):
                return plain(self.raw[began:])
        raise SystemExit(f"error: {wanted!r} did not come within {seconds:g} s. The end of what was shown:\n{plain(self.raw)[-1500:]}")

    def type(self, line: str) -> None:
        os.write(self.master, line.encode() + b"\r")


def plain(raw: str) -> str:
    lines = CODES.sub("", raw).replace("\r\n", "\n").split("\n")
    return "\n".join(line.rsplit("\r", 1)[-1] for line in lines)


def on_the_display(folder: Path) -> dict[str, Any]:
    """Whether the browser behind this folder draws on the user's own display: not started hidden, and connected to what shows windows."""
    lines = {}
    for process in Path("/proc").glob("[0-9]*"):
        try:
            line = (process / "cmdline").read_bytes().decode(errors="replace").replace("\0", " ")
        except OSError:
            continue
        if f"--user-data-dir={folder}" in line:
            lines[process.name] = line
    # `ss` names both ends of a connection by number: the display's end has the path of its socket, the browser's end has the process.
    rows = [row.split() for row in subprocess.run(["ss", "-xpH"], capture_output=True, text=True, check=True).stdout.splitlines()]
    shows = {row[7]: "Wayland" if "wayland-" in row[4] else "X11" for row in rows if len(row) > 7 and re.search(r"/wayland-\d+$|\.X11-unix/X\d+$", row[4])}
    connected = {shows[row[5]] for row in rows if len(row) > 8 and row[5] in shows and any(f"pid={pid}," in row[8] for pid in lines)}
    return {"processes": len(lines), "started hidden": any("--headless" in line for line in lines.values()), "drawn by": sorted(connected)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ask", default=ASK)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    app = SakuraApp.create()
    own = app.memory.list() or app.conversations.list_conversations() or "SAKURA_HOME" not in os.environ
    problem = app.browser.missing()
    app.close()
    if own or problem:
        print(f"error: {problem or 'use a throwaway SAKURA_HOME with a verified model and nothing else'}", file=sys.stderr)
        return 1
    sakura = [sys.executable, str(ROOT / "bin/sakura")]
    subprocess.run([*sakura, "browser", "ask"], check=True, stdout=subprocess.DEVNULL)
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True, check=False).stdout.strip()
    terminal, shown, approvals = Terminal({**os.environ, "TERM": "xterm-256color"}), [], 0
    started = time.monotonic()
    try:
        terminal.until(PROMPT, 40)
        terminal.type(args.ask)
        while True:
            said = terminal.until(PROMPT, 240)
            shown.append(said)
            app = SakuraApp.create()
            waiting = app.approvals.list("pending")
            app.close()
            if not waiting or approvals == 3:
                break
            if waiting[0]["preview"].get("mutates"):
                print("a press or a text was asked for, which this run does not approve")
                break
            approvals += 1
            terminal.type("approve")
            shown.append(terminal.until(QUESTION, 30))
            terminal.type("y")
        app = SakuraApp.create()
        window: dict[str, Any] = {}
        if app.browser.running():
            status = app.browser.ask("status")
            window = {name: status.get(name) for name in ("url", "title", "tabs")}
            window |= {"display": on_the_display(app.browser.folder / "profile"), "socket": oct(app.browser.address.stat().st_mode & 0o777),
                       "profile": oct((app.browser.folder / "profile").stat().st_mode & 0o777)}
        log = [{"what": row["capability_id"], "status": row["status"], "details": json.loads(row["details_json"])} for row in app.db.conn.execute(
            "SELECT capability_id, status, details_json FROM execution_records ORDER BY rowid")]
        chain = app.audit.verify_chain()
        app.close()
    finally:
        subprocess.run([*sakura, "browser", "close"], check=False, stdout=subprocess.DEVNULL)
        terminal.type("exit")
    record = {"when": time.strftime("%Y-%m-%d %H:%M"), "commit": commit, "ask": args.ask, "seconds": round(time.monotonic() - started, 1), "approvals": approvals,
              "window": window, "shown": shown, "log": log, "log_is_whole": chain}
    args.output.write_text(json.dumps(record, indent=1, ensure_ascii=False, default=str) + "\n")
    print("\n".join(shown))
    print(json.dumps({"window": window, "approvals": approvals, "ran": [(each["what"], each["status"]) for each in log]}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
