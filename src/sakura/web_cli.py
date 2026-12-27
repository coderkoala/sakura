"""`sakura web`: whether Sakura may look things up, what came of it lately, and the switch. Only the user gets here."""

import argparse
import json
from datetime import datetime
from typing import Any

from .config import WEB_MODES, write_setting
from .web import READ_ID, SEARCH_ID

MEANING = {
    "off": "Sakura answers from memory, and says so when that may be out of date",
    "ask": "Sakura asks once in each conversation before it looks something up",
    "on": "Sakura looks things up by itself",
}
RECENT = 5


def switch(app: Any, mode: str) -> list[str]:
    """Write the mode to the settings and use it from now on."""
    write_setting(app.config_file, "web", "mode", mode)
    app.set_web(mode)
    lines = [f"web: {mode}. {MEANING[mode]}.", f"  written to {app.config_file}"]
    problem = app.web.problem() if app.web.enabled else ""
    return lines + ([f"warning: {problem}, so nothing can be looked up yet. docs/guide/web-and-programs.md says how to start one"] if problem else [])


def recent(app: Any) -> list[dict[str, str]]:
    """What was looked up last, from the log."""
    rows = app.db.conn.execute(
        "SELECT started_at, capability_id, args_json, status FROM execution_records WHERE capability_id IN (?, ?) ORDER BY id DESC LIMIT ?",
        (SEARCH_ID, READ_ID, RECENT),
    ).fetchall()
    return [
        {
            "at": row["started_at"],
            "did": row["capability_id"].removeprefix("web."),
            "what": (args := json.loads(row["args_json"] or "{}")).get("query") or args.get("page") or "",
            "status": row["status"],
        }
        for row in rows
    ]


def status(app: Any) -> dict[str, Any]:
    return {"mode": app.web.mode, "search_url": app.web.search_url, "problem": app.web.problem(), "recent": recent(app)}


def status_lines(facts: dict[str, Any]) -> list[str]:
    lines = [
        f"web: {facts['mode']}. {MEANING[facts['mode']]}.",
        f"  search service: {facts['problem'] or 'answers at ' + facts['search_url']}",
        "  what leaves this computer: the words of a search, and a visit to each page that is read",
        f"  to change it: sakura web {'|'.join(WEB_MODES)}",
    ]
    if facts["recent"]:
        lines.append("  looked up last:")
    for row in facts["recent"]:
        when = datetime.fromisoformat(row["at"]).astimezone().strftime("%m-%d %H:%M")
        lines.append(f"    {when}  {row['did']:6}  {row['what']}" + ("" if row["status"] == "succeeded" else f"  ({row['status'].replace('_', ' ')})"))
    return lines


def _web(app: Any, args: argparse.Namespace) -> int:
    if args.mode:
        print("\n".join(switch(app, args.mode)))
        return 0
    facts = status(app)
    print(json.dumps(facts, indent=2, ensure_ascii=False) if args.json else "\n".join(status_lines(facts)))
    return 0


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("web", help="whether Sakura may look things up on the web, and what it looked up")
    parser.add_argument("mode", nargs="?", choices=WEB_MODES, help="switch to this")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--details", action="store_true", default=argparse.SUPPRESS)
    parser.set_defaults(func=_web)
