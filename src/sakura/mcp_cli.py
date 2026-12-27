"""`sakura mcp`: the servers in mcp.toml, what the owner trusted of them, and the question whether to trust them. Only the user gets here."""

import argparse
import json
import shutil
import sys
import textwrap
from typing import Any

from .capabilities import CapabilityError
from .mcp import TEMPLATE, Connection, McpServer, capability_id, mcp_lines, strings
from .schema import in_short
from .words import visible

HINTS = {"readOnlyHint": "it only looks", "destructiveHint": "it may destroy something", "idempotentHint": "doing it twice changes nothing more", "openWorldHint": "it reaches other places"}


def chosen(app: Any, name: str) -> McpServer:
    config = app.mcp.config
    if config.problem:
        raise CapabilityError(f"{config.path} is ignored: {config.problem}")
    if name not in config.servers:
        raise CapabilityError(f"there is no server {name!r} in {config.path}" + (f". There are: {', '.join(config.servers)}" if config.servers else ""))
    return config.servers[name]


def differences(before: dict[str, dict[str, Any]], now: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Each tool, and how it compares with what the owner saw the last time."""
    states = {name: "new" if name not in before else "as before" if before[name] == tool else "CHANGED" for name, tool in now.items()}
    return {**states, **{name: "gone" for name in before if name not in now}}


def tool_lines(server: McpServer, tool: dict[str, Any], state: str) -> list[str]:
    """All that a model would be told about a tool, and what the server says of it."""
    name, description = tool["name"], tool.get("description") or ""
    use = "Sakura does not get it" if name in server.leave_out else "runs WITHOUT asking, because `looks` names it" if name in server.looks else "asks every time"
    lines = [f"{name}" + (f"  ({state})" if state else ""), f"    {use}. Its name here: {capability_id(server.name, name)}"]
    for paragraph in visible(description).splitlines() or [""]:
        lines += textwrap.wrap(paragraph, 100, initial_indent="    | ", subsequent_indent="    | ") or (["    |"] if paragraph else [])
    hidden = sum(len(each) - len(visible(each)) for each in (text.replace("\r\n", "\n") for text in strings(tool)))
    if hidden:
        lines.append(f"    CAREFUL: it has {hidden} characters that cannot be seen, here or in its arguments. They were taken out")
    schema = tool["inputSchema"]
    required = schema["required"] if isinstance(schema.get("required"), list) else ()
    for key, each in (schema["properties"] if isinstance(schema.get("properties"), dict) else {}).items():
        about = " ".join(visible(str(each.get("description") or "") if isinstance(each, dict) else "").split())
        lines += textwrap.wrap(f"{visible(key)}{'' if key in required else '?'}: {in_short(each, schema)}" + (f" ({about})" if about else ""), 100, initial_indent="    - ", subsequent_indent="      ")
    hints = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}
    says = [text for hint, text in HINTS.items() if hints.get(hint) is True]
    return lines + ([f"    the server says: {', '.join(says)}. Nobody has checked that"] if says else [])


def trust(app: Any, name: str) -> int:
    server = chosen(app, name)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise CapabilityError("this needs a terminal: you have to read what the server offers, and decide")
    print(f"Starting {server.name}: {' '.join(server.command)}")
    connection = Connection(server)
    try:
        before = app.mcp.trusted(server)
        states = differences(before, connection.tools)
        called = " ".join(str(connection.says.get(key) or "") for key in ("name", "version")).strip()
        print(f"It answers as {visible(called)[:80] or 'nobody'}, speaks version {connection.version} and offers {len(connection.tools)} tools:\n")
        for tool_name, tool in connection.tools.items():
            print("\n".join(tool_lines(server, tool, states[tool_name] if before else "")) + "\n")
        for tool_name in [each for each, state in states.items() if state == "gone"]:
            print(f"{tool_name}  (gone)\n")
        if connection.unusable:
            print(f"{connection.unusable} more cannot be used here, because of their names, their arguments or their size.\n")
        if not connection.tools:
            raise CapabilityError(f"{server.name} offers no tool that Sakura could use")
        print("These descriptions are what the model will read, so they can also give it orders. The program itself runs with your rights, and")
        print("Sakura cannot see what it sends elsewhere.")
        if before and set(states.values()) == {"as before"}:
            print("Nothing has changed since you trusted it.")
        try:
            answer = input(f"Let Sakura use {server.name} as shown? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("Nothing was changed.")
            return 1
        app.mcp.trust(server, connection)
    finally:
        connection.close()
    print(f"{server.name} is trusted. A Sakura that is open already sees it after a restart.")
    return 0


def check(app: Any, names: list[str]) -> int:
    """Start servers and compare what they offer with what was trusted."""
    failed = 0
    for server in [chosen(app, name) for name in names] or list(app.mcp.config.servers.values()):
        try:
            connection = Connection(server)
        except CapabilityError as exc:
            print(f"{server.name}: {exc}")
            failed += 1
            continue
        try:
            state = app.mcp.state(server)
            others = {name: state for name, state in differences(app.mcp.trusted(server), connection.tools).items() if state != "as before"}
            said = state or (", ".join(f"{name} is {how}" for name, how in others.items()) if others else "as you trusted it")
            print(f"{server.name}: answers, speaks version {connection.version}, {len(connection.tools)} tools, {said}")
            if state or others:
                print(f"  to look and decide: sakura mcp trust {server.name}")
                failed += 1
        finally:
            connection.close()
    return 1 if failed else 0


def facts(app: Any) -> dict[str, Any]:
    access = app.mcp
    return {"path": str(access.config.path), "problem": access.config.problem, "servers": [
        {"name": server.name, "about": server.about, "command": list(server.command), "env": list(server.env), "state": access.state(server) or "trusted", "tools": [
            {"name": name, "capability": capability_id(server.name, name), "only_looks": name in server.looks} for name in access.trusted(server) if name not in server.leave_out
        ]} for server in access.config.servers.values()
    ]}


def _mcp(app: Any, args: argparse.Namespace) -> int:
    try:
        if args.action == "template":
            print(TEMPLATE.replace('"/usr/bin/npx"', json.dumps(shutil.which("npx") or "/usr/bin/npx")), end="")
        elif args.action == "trust":
            if len(args.names) != 1:
                raise CapabilityError("name one server: sakura mcp trust NAME")
            return trust(app, args.names[0])
        elif args.action == "check":
            return check(app, args.names)
        elif args.action == "forget":
            if len(args.names) != 1:
                raise CapabilityError("name one server: sakura mcp forget NAME")
            print(f"{args.names[0]} is not trusted any more." if app.mcp.forget(args.names[0]) else f"{args.names[0]} was not trusted.")
        elif args.json:
            print(json.dumps(facts(app), indent=2, ensure_ascii=False))
        else:
            print("\n".join(mcp_lines(app.mcp)))
            return 1 if app.mcp.config.problem else 0
    except CapabilityError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


ACTIONS = ("list", "check", "trust", "forget", "template")


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("mcp", help="tools from other programs (MCP servers): which you declared, and which of them you trust")
    parser.add_argument("action", nargs="?", choices=ACTIONS, default="list", help="list what is declared, check that it answers, trust or forget one, or print an example of mcp.toml")
    parser.add_argument("names", nargs="*", metavar="NAME", help="a server from mcp.toml")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--details", action="store_true", default=argparse.SUPPRESS)
    parser.set_defaults(func=_mcp)
