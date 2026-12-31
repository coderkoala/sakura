"""`sakura discord`: set the Discord bot up, and look after it. The bot itself is in `discord-bot/` and has packages of its own."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .app import SakuraApp

BOT = Path(__file__).resolve().parents[2] / "discord-bot"
UNIT = "sakura-discord.service"
ORDERS = {"start": ["enable", "--now"], "stop": ["disable", "--now"], "restart": ["restart"]}


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("discord", help="Sakura on Discord: setup (again at any time), status, start, stop, restart, log")
    sp.add_argument("what", nargs="?", choices=("status", "setup", *ORDERS, "log"), default="status")
    sp.set_defaults(func=_cmd_discord)


def _systemctl(*words: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["systemctl", "--user", *words, UNIT], capture_output=True, text=True, timeout=60, check=False)


def _cmd_discord(_app: SakuraApp, args: Any) -> int:
    if not (BOT / "setup_bot.py").is_file():
        print("error: the bot is not here. It comes with the source: github.com/coderkoala/sakura, folder discord-bot", file=sys.stderr)
        return 1
    if args.what == "setup":
        return subprocess.run([sys.executable, str(BOT / "setup_bot.py")], check=False).returncode
    if not (BOT / ".env").is_file():
        print("Not set up yet. You need a Discord account, a language model that runs (sakura doctor says so) and a few minutes:\n\n  sakura discord setup\n")
        return 0 if args.what == "status" else 1
    if not shutil.which("systemctl"):
        print(f"There is no systemd here. Start it yourself: {BOT}/.venv/bin/python {BOT}/bot.py")
        return 0 if args.what == "status" else 1
    if args.what == "log":
        return subprocess.run(["journalctl", "--user", "-u", UNIT, "-n", "30", "--no-pager", "-o", "cat"], check=False).returncode
    if args.what in ORDERS:
        done = _systemctl(*ORDERS[args.what])
        if done.returncode:
            print(f"error: {done.stderr.strip()}", file=sys.stderr)
            return 1
    running = _systemctl("is-active").stdout.strip() == "active"
    print("Sakura is on Discord." if running else "Sakura is not on Discord. To start her: sakura discord start")
    print("In Discord, /settings shows and changes how she behaves. Here: sakura discord setup, stop, restart, log")
    return 0
