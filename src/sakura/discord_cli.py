"""CLI for the local draft/auto-send-ready Discord worker scaffold."""

import signal
import sys
import threading
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json, provenance_execution
from .discord_worker import (
    TEMPLATE,
    DiscordError,
    DiscordStore,
    discord_lines,
    install_discord_unit,
    load_discord_config,
    log_lines,
    render_discord_unit,
    run_worker_cycle,
)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "discord",
        help="local Discord draft/auto-send worker scaffold (official bot API; mockable loopback API)",
    )
    ds = parser.add_subparsers(dest="discord_command")

    sp = ds.add_parser("template", help="print an annotated discord.toml template")
    sp.add_argument("--json", action="store_true", help="accepted for consistency; prints text")

    sp = ds.add_parser("status", help="read-only worker configuration, policy, token availability and audit summary")
    _add_json(sp)

    sp = ds.add_parser("log", help="show the local Discord worker decision audit log")
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--action", choices=("draft", "sent", "skip"))
    _add_json(sp)

    sp = ds.add_parser("worker", help="poll allowed Discord channels once or continuously")
    sp.add_argument("--once", action="store_true", help="poll once and exit")
    sp.add_argument("--poll", type=int, default=None, help="seconds between polls in continuous mode (1-300)")
    _add_json(sp)

    sys_parser = ds.add_parser("systemd", help="render or install the separate sakura-discord.service unit")
    ss = sys_parser.add_subparsers(dest="discord_systemd_command")
    sp = ss.add_parser("render", help="print the systemd user unit")
    sp = ss.add_parser("install", help="install the unit file (owner-only 0600; never runs systemctl)")
    sp.add_argument("--dir", help="target directory (default: user systemd dir)")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--force", action="store_true")
    _add_json(sp)

    parser.set_defaults(func=_cmd_discord)


def _print_summary(summary: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        _emit_json(summary)
        return
    if not summary.get("enabled"):
        print("Discord worker is disabled (set enabled = true in discord.toml).")
        return
    print(
        f"Discord {summary.get('mode')} worker at {summary.get('at')}: "
        f"polls {summary.get('polls', 0)}, fetched {summary.get('fetched', 0)}, "
        f"new {summary.get('new', 0)}, drafted {summary.get('drafted', 0)}, "
        f"sent {summary.get('sent', 0)}, skipped {summary.get('skipped', 0)}, "
        f"already seen {summary.get('seen', 0)}"
    )
    for decision in summary.get("decisions") or []:
        extra = ""
        if decision.get("draft_id") is not None:
            extra = f" -> draft #{decision['draft_id']}"
        elif decision.get("external_id"):
            extra = f" -> sent {decision['external_id']}"
        if decision.get("detail"):
            extra += f" ({decision['detail']})"
        print(
            f"- [{decision.get('action')}/{decision.get('reason')}] "
            f"msg {decision.get('message_id')} ch {decision.get('channel_id')} "
            f"author {decision.get('author_name')} ({decision.get('author_id')}){extra}"
        )


def _run_worker(app: SakuraApp, args: Any) -> int:
    config = load_discord_config(app.paths.discord_path)
    if not config.valid:
        raise DiscordError(config.problem or "Discord config is not valid")
    if args.once:
        summary = run_worker_cycle(app, config)
        _print_summary(summary, as_json=args.json)
        return 0
    poll = args.poll if args.poll is not None else config.poll_interval_seconds
    if not 1 <= int(poll) <= 300:
        raise DiscordError("--poll must be between 1 and 300 seconds")
    stop = threading.Event()

    def _stop(_signum: int, _frame: Any) -> None:
        stop.set()

    old_int = signal.getsignal(signal.SIGINT)
    old_term = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    try:
        while not stop.is_set():
            try:
                summary = run_worker_cycle(app, config)
                _print_summary(summary, as_json=args.json)
                if not summary.get("enabled"):
                    return 0
            except DiscordError as exc:
                print(f"error: {exc}", file=sys.stderr)
            if stop.wait(float(poll)):
                break
    finally:
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)
    return 0


def _cmd_discord(app: SakuraApp, args: Any) -> int:
    try:
        sub = getattr(args, "discord_command", None)
        if sub is None:
            raise DiscordError("usage: sakura discord template|status|log|worker|systemd ...")
        if sub == "template":
            print(TEMPLATE, end="")
            return 0
        if sub == "status":
            result = app.executor.execute("discord.status", {}, actor="user", source="cli")
            if args.json:
                _emit_json(result.to_dict())
            else:
                print(provenance_execution(result))
                if result.status == "succeeded" and result.output:
                    for line in discord_lines(result.output):
                        print(line)
                    if result.verification:
                        state = "passed" if result.verification.get("passed") else "failed"
                        print(f"verification: {state} — {result.verification.get('message')}")
                elif result.error:
                    print(f"error: {result.error}")
            return 0 if result.status in ("succeeded", "preview") else 1
        if sub == "log":
            rows = DiscordStore(app.db).log(limit=args.limit, action=getattr(args, "action", None))
            if args.json:
                _emit_json(rows)
            else:
                for line in log_lines(rows):
                    print(line)
            return 0
        if sub == "worker":
            return _run_worker(app, args)
        if sub == "systemd":
            action = getattr(args, "discord_systemd_command", None)
            if action == "render":
                print(render_discord_unit(app), end="")
                return 0
            if action == "install":
                result = install_discord_unit(
                    app,
                    args.dir or app.paths.systemd_user_dir,
                    dry_run=bool(args.dry_run),
                    force=bool(args.force),
                )
                payload = {key: value for key, value in result.items() if key != "unit"}
                if args.json:
                    _emit_json(payload)
                else:
                    if result["dry_run"]:
                        state = "Would write" if result["changed"] else "Would keep"
                    elif result["written"]:
                        state = "Installed"
                    else:
                        state = "Unchanged"
                    print(f"{state}: {result['path']}")
                return 0
            raise DiscordError("usage: sakura discord systemd render|install [--dir DIR] [--dry-run] [--force]")
        return 2
    except (DiscordError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
