#!/usr/bin/env python3
"""Sets the Discord bot up: packages, token, your user ID, the message permission, the model, the invitation and a service that keeps it running.

The token is asked for without showing it and goes nowhere but into .env and to Discord. Run it again at any time: what is there stays.
"""

import getpass
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = "https://discord.com/api/v10"
READS_MESSAGES = 1 << 19  # the Message Content Intent of a bot in fewer than 100 servers
ALREADY = READS_MESSAGES | 1 << 18
# Add reactions, view channels, send messages, embed links, attach files, read history, send in threads, send voice messages
PERMISSIONS = sum(1 << bit for bit in (6, 10, 11, 14, 15, 16, 38, 46))
UNIT = """[Unit]
Description=Sakura on Discord
After=network-online.target

[Service]
WorkingDirectory={here}
ExecStart={here}/.venv/bin/python {here}/bot.py
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
"""


def ask_discord(token: str, method: str, path: str, body: dict | None = None) -> dict | list:
    request = urllib.request.Request(f"{API}{path}", method=method, data=json.dumps(body).encode() if body is not None else None, headers={
        "Authorization": f"Bot {token}", "Content-Type": "application/json", "User-Agent": "DiscordBot (https://github.com/coderkoala/sakura, 1)"})
    with urllib.request.urlopen(request, timeout=20) as reply:
        return json.load(reply)


def read_env(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return {name.strip(): value.strip() for name, sign, value in (line.partition("=") for line in lines) if sign and not name.lstrip().startswith("#")}


def write_env(path: Path, values: dict[str, str]) -> None:
    """The template with these values in it, for its owner's eyes only."""
    left, lines = dict(values), []
    for line in (HERE / ".env.example").read_text(encoding="utf-8").splitlines():
        name = line.partition("=")[0].strip()
        lines.append(f"{name}={left.pop(name)}" if not line.startswith("#") and name in left else line)
    lines += [f"{name}={value}" for name, value in left.items()]
    new = path.with_name(".env.new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        out.write("\n".join(lines) + "\n")
    os.replace(new, path)


def installs(application: dict) -> dict:
    """In a server as before, and on an account, so that the commands go wherever that account goes."""
    kept = application.get("integration_types_config") or {}
    return {"0": {}, "1": {}} if set(kept) != {"0", "1"} or any(kept.values()) else kept  # without the standard links, which a private application must not have


def install() -> None:
    python = HERE / ".venv" / "bin" / "python"
    if not python.exists():
        print("Making .venv ...")
        subprocess.run([sys.executable, "-m", "venv", *(["--without-pip"] if shutil.which("uv") else []), str(HERE / ".venv")], check=True)
    wanted = ["-r", str(HERE / "requirements.txt")]
    subprocess.run(["uv", "pip", "install", "-q", "--python", str(python), *wanted] if shutil.which("uv") else [str(python), "-m", "pip", "install", "-q", *wanted], check=True)
    print("Packages: there.")


def model_at(address: str) -> str:
    try:
        with urllib.request.urlopen(f"{address.rstrip('/')}/models", timeout=5) as reply:
            return str(json.load(reply)["data"][0]["id"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return ""


def token_and_application(kept: str) -> tuple[str, dict]:
    token = kept
    if not token:
        print("\n1. Open https://discord.com/developers/applications and choose New Application.\n2. Under Bot choose Reset Token and copy it.\n")
    while True:
        token = token or getpass.getpass("Token (it is not shown): ").strip()
        try:
            found = ask_discord(token, "GET", "/applications/@me")
            assert isinstance(found, dict)
            return token, found
        except urllib.error.HTTPError as exc:
            if exc.code != 401:
                raise
            print("Discord does not accept this token. Reset it once more and paste the new one.")
            token = ""


def main() -> int:
    install()
    path = HERE / ".env"
    values = {**read_env(HERE / ".env.example"), **read_env(path)}
    try:
        values["DISCORD_TOKEN"], application = token_and_application(values.get("DISCORD_TOKEN", ""))
        owner = application.get("owner") or {}
        team = application.get("team") or {}
        values["OWNER_ID"] = values.get("OWNER_ID") or str(team.get("owner_user_id") or owner.get("id") or "")
        values["OWNER_NAME"] = values.get("OWNER_NAME") or str("" if team else owner.get("global_name") or owner.get("username") or "")
        values["LLM_MODEL"] = values.get("LLM_MODEL") or model_at(values["LLM_BASE_URL"])
        write_env(path, values)
        if not int(application.get("flags") or 0) & ALREADY:
            ask_discord(values["DISCORD_TOKEN"], "PATCH", "/applications/@me", {"flags": int(application.get("flags") or 0) | READS_MESSAGES})
        ask_discord(values["DISCORD_TOKEN"], "PATCH", "/applications/@me", {"integration_types_config": installs(application), "install_params": None})
        guilds = ask_discord(values["DISCORD_TOKEN"], "GET", "/users/@me/guilds")
    except urllib.error.HTTPError as exc:
        print(f"error: Discord answered {exc.code}: {exc.read(300).decode('utf-8', 'replace')}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: Discord cannot be reached: {exc}", file=sys.stderr)
        return 1
    print(f"Bot: {application.get('name')}. You: {values['OWNER_NAME'] or 'name unknown'}, {values['OWNER_ID']}. It may read messages.")
    print(f"Model: {values['LLM_MODEL']}" if values["LLM_MODEL"] else f"Model: nothing answers at {values['LLM_BASE_URL']}. She does not start without one: start it, and run this again.")
    print("Servers: " + (", ".join(str(each.get("name")) for each in guilds) if guilds else "none yet"))
    print("\nTo take her along everywhere, open this and add her to your account:\n"
          f"https://discord.com/oauth2/authorize?client_id={application['id']}&integration_type=1&scope=applications.commands")
    print(f"\nTo have her read along in a server of yours, open this and choose the server:\nhttps://discord.com/oauth2/authorize?client_id={application['id']}&scope=bot&permissions={PERMISSIONS}\n")
    if application.get("bot_public"):
        print("Not private yet: whoever has the address could add her. Discord lets only you change that:\n"
              f"  https://discord.com/developers/applications/{application['id']}/bot  ->  Public Bot: off  ->  Save Changes\n")
    else:
        print("Private: only you can add her anywhere.\n")
    if shutil.which("systemctl"):
        unit = Path.home() / ".config" / "systemd" / "user" / "sakura-discord.service"
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text(UNIT.format(here=HERE), encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--quiet", unit.name], check=True)
        if not values["LLM_MODEL"]:
            return 1
        subprocess.run(["systemctl", "--user", "restart", unit.name], check=True)
        print("It runs now, and starts when you log in.\nWhat it says:  journalctl --user -fu sakura-discord\nTo stop it:    systemctl --user disable --now sakura-discord")
    else:
        print(f"To start it: {HERE}/.venv/bin/python {HERE}/bot.py")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Run it again to go on.")
    except subprocess.CalledProcessError as exc:
        sys.exit(f"error: {exc.cmd[0]} failed")
