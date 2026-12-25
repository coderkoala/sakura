"""Local draft/auto-send-ready Discord worker scaffold.

Reads only from explicitly allowed channels through the official Discord REST API
(`/channels/{id}/messages`) using an official bot token, applies a fail-closed local
policy (allowed channels/authors, trigger, bot/webhook/self loop prevention, per-message
dedupe, rolling rate limit and per-author cooldown), and either:

- mode = "draft" (default): never sends anything to Discord; creates local drafts in the
  draft outbox for owner review/approval, or
- mode = "send": replies automatically through the official bot API
  (`POST /channels/{id}/messages` with message_reference and no mentions parsed).

Personal user-account tokens/self-bots are not supported. No token or message content is
logged in status output; the worker stores its decision audit log locally (`discord_seen`)
and operational state (`discord_worker_state`), neither of which is included in the data
bundle (drafts created in draft mode are included via the existing draft outbox).
"""

from __future__ import annotations

import json
import os
import re
import string
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import declared
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .drafts import DraftError
from .net import open_url
from .privacy import (
    file_mode,
    is_owner_only,
    mode_string,
    redact_secrets,
    write_private_text,
)
from .verify import VerificationResult

DEFAULT_API_BASE = "https://discord.com/api/v10"
DEFAULT_IDENTITY = "mewa"
DEFAULT_PERSONA = "highly disdained, completely disappointed, uninterested"
DEFAULT_REPLY_TEMPLATE = (
    "I'm away, {author}. I'm completely disappointed this needed my attention, "
    "and I'm not interested in discussing it right now. I'll respond when I can be bothered. — {identity}"
)
USER_AGENT = "mewaDiscordWorker/0.1 (local; official bot API; Sakura cowl)"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
ID_RE = re.compile(r"^\d{1,32}$")
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
MODES = ("draft", "send")
TRIGGERS = ("mention", "all")
STATE_LAST_POLL = "last_poll_at"
STATE_LAST_ERROR = "last_error"
STATE_LAST_SUMMARY = "last_summary"

TEMPLATE = """\
# Draft/auto-send-ready Discord worker for Sakura (official bot API only; never a user token).
# The outward-facing bot identity is mewa; Sakura is only the local cowl/worker and is not
# named in replies unless you put it in reply_template yourself.
# Default mode "draft" sends nothing to Discord: eligible messages become local drafts in
# Sakura's draft outbox. mode = "send" replies automatically via the official bot API.
# Keep the bot token in an owner-only 0600 token_file or an environment variable.
# Set allowed_channels and allowed_authors explicitly; an empty list fails closed.

[discord]
enabled = false
mode = "draft"                                      # "draft" (outbox only) or "send" (official bot auto-replies)
api_base = "https://discord.com/api/v10"             # https://discord.com/api/v10 or loopback mock
token_env = "SAKURA_DISCORD_TOKEN"                   # used when token_file is empty
# token_file = "~/.config/sakura/discord.token"      # optional 0600 file; takes precedence over token_env
allowed_channels = []                                # Discord channel IDs (digit strings)
allowed_authors = []                                 # Discord user IDs allowed to get replies
bot_user_id = ""                                     # required for trigger = "mention"; used for self-loop skip
trigger = "mention"                                  # "mention" (only messages mentioning the bot) or "all"
poll_limit = 50                                      # messages fetched per channel per poll (1-100)
poll_interval_seconds = 15                           # continuous worker sleep (1-300)
max_drafts_per_window = 3                            # max drafts/replies per rolling window (0 disables replies)
window_seconds = 3600                                # rolling rate-limit window (60-86400)
author_cooldown_seconds = 86400                      # at most one reply per author per cooldown (0-2592000)
identity = "mewa"                                    # outward-facing bot identity used in {identity}
persona = "highly disdained, completely disappointed, uninterested"  # voice description/prompt metadata
reply_template = "I'm away, {author}. I'm completely disappointed this needed my attention, and I'm not interested in discussing it right now. I'll respond when I can be bothered. — {identity}"
request_timeout_s = 15.0                             # Discord API timeout in seconds (1-60)
"""


class DiscordError(RuntimeError):
    pass


class DiscordAPIError(DiscordError):
    pass


@dataclass(frozen=True)
class DiscordConfig:
    path: Path
    configured: bool = False
    valid: bool = False
    problem: str = ""
    enabled: bool = False
    mode: str = "draft"
    api_base: str = DEFAULT_API_BASE
    token_env: str = "SAKURA_DISCORD_TOKEN"
    token_file: str = ""
    allowed_channels: tuple[str, ...] = ()
    allowed_authors: tuple[str, ...] = ()
    bot_user_id: str = ""
    trigger: str = "mention"
    poll_limit: int = 50
    poll_interval_seconds: int = 15
    max_drafts_per_window: int = 3
    window_seconds: int = 3600
    author_cooldown_seconds: int = 86400
    identity: str = DEFAULT_IDENTITY
    persona: str = DEFAULT_PERSONA
    reply_template: str = DEFAULT_REPLY_TEMPLATE
    request_timeout_s: float = 15.0


def _clean_text(value: Any, field: str, max_length: int, *, multiline: bool = False, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n") if multiline else value
    if (not multiline and ("\n" in text or "\r" in text or "\t" in text)) or any(ch in BAD_CHARS for ch in text):
        raise ValueError(f"{field} contains control characters or line breaks")
    text = text.strip()
    if required and not text:
        raise ValueError(f"{field} must not be empty")
    if len(text) > max_length:
        raise ValueError(f"{field} exceeds {max_length} characters")
    return text


def _bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be true or false")
    return value


def _int(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{field} must be an integer from {low} to {high}")
    return value


def _float(value: Any, field: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= float(value) <= high:
        raise ValueError(f"{field} must be a number from {low} to {high}")
    return float(value)


def _ids(value: Any, field: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of Discord IDs")
    if len(value) > 100:
        raise ValueError(f"{field} allows at most 100 IDs")
    out: list[str] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (str, int)):
            raise ValueError(f"{field} entries must be Discord ID strings or integers")
        text = str(item).strip()
        if not ID_RE.fullmatch(text):
            raise ValueError(f"{field} entry is not a Discord ID: {item!r}")
        if text not in out:
            out.append(text)
    return tuple(out)


def _api_base(value: Any) -> str:
    if value is None:
        return DEFAULT_API_BASE
    if not isinstance(value, str) or not value.strip():
        raise ValueError("api_base must be a URL")
    text = value.strip().rstrip("/")
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("api_base must be an http(s) URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("api_base must not contain credentials, query or fragment")
    host = parsed.hostname.lower()
    loopback = host in ("127.0.0.1", "localhost", "::1")
    if host == "discord.com":
        if parsed.scheme != "https":
            raise ValueError("discord.com api_base must use https")
    elif not loopback:
        raise ValueError("api_base must be https://discord.com/api/v10 or a loopback mock server")
    if not parsed.path or not parsed.path.startswith("/"):
        raise ValueError("api_base must include a path such as /api/v10")
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"


def _template(value: Any) -> tuple[str, str]:
    if value is None:
        return DEFAULT_REPLY_TEMPLATE, ""
    if not isinstance(value, str):
        raise ValueError("reply_template must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError("reply_template must not be empty")
    if len(text) > 2000:
        raise ValueError("reply_template exceeds 2000 characters")
    if any(ch in BAD_CHARS for ch in text):
        raise ValueError("reply_template contains control characters")
    formatter = string.Formatter()
    try:
        parsed = list(formatter.parse(text))
    except ValueError as exc:
        raise ValueError(f"reply_template is invalid: {exc}") from exc
    for _literal, field_name, format_spec, conversion in parsed:
        if field_name is None:
            continue
        if field_name not in ("author", "persona", "identity") or format_spec or conversion:
            raise ValueError("reply_template only supports {author}, {persona} and {identity} placeholders")
    try:
        sample = text.format(author="Author", persona="Persona", identity="mewa")
        empty = text.format(author="Author", persona="", identity="mewa")
    except (KeyError, ValueError, IndexError) as exc:
        raise ValueError(f"reply_template is invalid: {exc}") from exc
    if not sample.strip() or not empty.strip():
        raise ValueError("reply_template must contain text in addition to placeholders")
    return text, ""


def _invalid(path: Path, configured: bool, problem: str) -> DiscordConfig:
    return DiscordConfig(path=path, configured=configured, valid=False, problem=problem)


def load_discord_config(path: str | Path) -> DiscordConfig:
    p = Path(path).expanduser()
    try:
        data = declared.read(p)
    except declared.DeclarationError as exc:
        return _invalid(p, p.exists(), str(exc))
    if data is None:
        return _invalid(
            p, False,
            f"discord config not found: {p} (run: sakura discord template > {p})",
        )
    try:
        declared.only_keys(data, {"discord"}, "the file")
        table = declared.table(data.get("discord", {}), "discord")
        allowed = {
            "enabled", "mode", "api_base", "token_env", "token_file",
            "allowed_channels", "allowed_authors", "bot_user_id", "trigger",
            "poll_limit", "poll_interval_seconds", "max_drafts_per_window",
            "window_seconds", "author_cooldown_seconds", "identity", "persona",
            "reply_template", "request_timeout_s",
        }
        declared.only_keys(table, allowed, "discord")
        enabled = _bool(table.get("enabled", False), "enabled")
        mode = table.get("mode", "draft")
        if not isinstance(mode, str) or mode not in MODES:
            raise ValueError(f"mode must be one of: {', '.join(MODES)}")
        api_base = _api_base(table.get("api_base", DEFAULT_API_BASE))
        token_env = table.get("token_env", "SAKURA_DISCORD_TOKEN")
        if token_env is None:
            token_env = ""
        if not isinstance(token_env, str):
            raise ValueError("token_env must be a string")
        token_env = token_env.strip()
        if token_env and not ENV_RE.fullmatch(token_env):
            raise ValueError("token_env must be a valid environment variable name")
        token_file = table.get("token_file", "")
        if token_file is None:
            token_file = ""
        if not isinstance(token_file, str) or any(ch in token_file for ch in ("\x00", "\n", "\r")):
            raise ValueError("token_file must be a one-line path string")
        token_file = token_file.strip()
        if not token_env and not token_file:
            raise ValueError("configure token_env or token_file for the Discord bot token")
        allowed_channels = _ids(table.get("allowed_channels", []), "allowed_channels")
        allowed_authors = _ids(table.get("allowed_authors", []), "allowed_authors")
        bot_user_id = table.get("bot_user_id", "")
        if bot_user_id is None:
            bot_user_id = ""
        if isinstance(bot_user_id, bool) or not isinstance(bot_user_id, (str, int)):
            raise ValueError("bot_user_id must be a Discord ID string or integer")
        bot_user_id = str(bot_user_id).strip()
        if bot_user_id and not ID_RE.fullmatch(bot_user_id):
            raise ValueError("bot_user_id is not a Discord ID")
        trigger = table.get("trigger", "mention")
        if not isinstance(trigger, str) or trigger not in TRIGGERS:
            raise ValueError(f"trigger must be one of: {', '.join(TRIGGERS)}")
        poll_limit = _int(table.get("poll_limit", 50), "poll_limit", 1, 100)
        poll_interval = _int(table.get("poll_interval_seconds", 15), "poll_interval_seconds", 1, 300)
        max_replies = _int(table.get("max_drafts_per_window", 3), "max_drafts_per_window", 0, 100)
        window_seconds = _int(table.get("window_seconds", 3600), "window_seconds", 60, 86400)
        cooldown = _int(table.get("author_cooldown_seconds", 86400), "author_cooldown_seconds", 0, 2592000)
        identity = _clean_text(table.get("identity", DEFAULT_IDENTITY), "identity", 80, required=True)
        persona = _clean_text(table.get("persona", DEFAULT_PERSONA), "persona", 500)
        reply_template, _ = _template(table.get("reply_template", DEFAULT_REPLY_TEMPLATE))
        timeout_s = _float(table.get("request_timeout_s", 15.0), "request_timeout_s", 1.0, 60.0)
    except (declared.DeclarationError, ValueError) as exc:
        return _invalid(p, True, f"discord config error: {exc}")
    return DiscordConfig(
        path=p,
        configured=True,
        valid=True,
        problem="",
        enabled=enabled,
        mode=mode,
        api_base=api_base,
        token_env=token_env,
        token_file=token_file,
        allowed_channels=allowed_channels,
        allowed_authors=allowed_authors,
        bot_user_id=bot_user_id,
        trigger=trigger,
        poll_limit=poll_limit,
        poll_interval_seconds=poll_interval,
        max_drafts_per_window=max_replies,
        window_seconds=window_seconds,
        author_cooldown_seconds=cooldown,
        identity=identity,
        persona=persona,
        reply_template=reply_template,
        request_timeout_s=timeout_s,
    )


def _token_details(config: DiscordConfig, env: dict[str, str] | None = None) -> tuple[bool, str, str, str]:
    environment = os.environ if env is None else env
    if not config.valid:
        return False, "unavailable", "", config.problem
    if config.token_file:
        p = Path(config.token_file).expanduser()
        source = f"file:{p}"
        if not p.is_file():
            return False, source, "", f"Discord token file not found: {p}"
        try:
            mode = file_mode(p)
        except OSError as exc:
            return False, source, "", f"could not stat Discord token file {p}: {exc}"
        if not is_owner_only(mode):
            return False, source, "", (
                f"Discord token file {p} has mode {mode_string(mode)}; expected owner-only 0600"
            )
        try:
            token = p.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            return False, source, "", f"could not read Discord token file {p}: {exc}"
        if not token:
            return False, source, "", f"Discord token file {p} is empty"
        return True, source, token, ""
    if config.token_env:
        source = f"env:{config.token_env}"
        token = str(environment.get(config.token_env) or "").strip()
        if token:
            return True, source, token, ""
        return False, source, "", (
            f"no Discord bot token: set environment variable {config.token_env} or configure token_file"
        )
    return False, "missing", "", "no Discord token_env or token_file configured"


def token_status(config: DiscordConfig, env: dict[str, str] | None = None) -> tuple[bool, str, str]:
    present, source, _token, problem = _token_details(config, env)
    return present, source, problem


def resolve_token(config: DiscordConfig, env: dict[str, str] | None = None) -> str:
    present, _source, token, problem = _token_details(config, env)
    if not present:
        raise DiscordError(problem or "Discord token is not configured")
    return token


def readiness_issues(config: DiscordConfig, token_present: bool, token_problem: str = "") -> list[str]:
    if not config.valid:
        return []
    issues: list[str] = []
    if not config.enabled:
        issues.append("worker is disabled (set enabled = true)")
    if not config.allowed_channels:
        issues.append("allowed_channels is empty")
    if not config.allowed_authors:
        issues.append("allowed_authors is empty")
    if config.trigger == "mention" and not config.bot_user_id:
        issues.append("bot_user_id is required for trigger = 'mention'")
    if not token_present:
        issues.append(token_problem or "Discord token is not configured")
    return issues


def _stamp(now: str | datetime | None = None) -> str:
    if now is None:
        parsed = datetime.now(timezone.utc)
    elif isinstance(now, datetime):
        parsed = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    else:
        parsed = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _one_line(value: str, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _preview(content: str) -> str:
    text = " ".join(str(content or "").split())
    text = redact_secrets(text)[0]
    return text if len(text) <= 200 else text[:197] + "..."


def _redact(text: str, token: str) -> str:
    out = redact_secrets(str(text or ""))[0]
    if token:
        out = out.replace(token, "[redacted]")
    return out


def _message_sort_key(message: dict[str, Any]) -> tuple[Any, ...]:
    mid = str(message.get("id") or "")
    return (int(mid) if mid.isdigit() else -1, mid)


class DiscordStore:
    def __init__(self, db: Any):
        self.db = db

    def seen(self, message_id: str) -> bool:
        row = self.db.conn.execute(
            "SELECT 1 FROM discord_seen WHERE message_id = ?", (message_id,)
        ).fetchone()
        return row is not None

    def record(self, entry: dict[str, Any]) -> int:
        cur = self.db.conn.execute(
            """INSERT INTO discord_seen(
                   message_id, channel_id, author_id, author_name, content_preview,
                   message_ts, processed_at, action, reason, detail, draft_id, external_id
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                entry["message_id"], entry["channel_id"], entry["author_id"],
                entry.get("author_name", ""), entry.get("content_preview", ""),
                entry.get("message_ts", ""), entry["processed_at"],
                entry["action"], entry.get("reason", ""), entry.get("detail", ""),
                entry.get("draft_id"), entry.get("external_id", ""),
            ),
        )
        self.db.conn.commit()
        return int(cur.lastrowid)

    def log(self, *, limit: int = 50, action: str | None = None) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise DiscordError("limit must be between 1 and 500")
        if action is not None and action not in ("draft", "sent", "skip"):
            raise DiscordError("action filter must be draft, sent or skip")
        if action:
            rows = self.db.conn.execute(
                "SELECT * FROM discord_seen WHERE action = ? ORDER BY id DESC LIMIT ?",
                (action, limit),
            ).fetchall()
        else:
            rows = self.db.conn.execute(
                "SELECT * FROM discord_seen ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "message_id": row["message_id"],
                "channel_id": row["channel_id"],
                "author_id": row["author_id"],
                "author_name": row["author_name"],
                "content_preview": row["content_preview"],
                "message_ts": row["message_ts"],
                "processed_at": row["processed_at"],
                "action": row["action"],
                "reason": row["reason"],
                "detail": row["detail"],
                "draft_id": int(row["draft_id"]) if row["draft_id"] is not None else None,
                "external_id": row["external_id"] or "",
            }
            for row in rows
        ]

    def counts(self) -> dict[str, int]:
        rows = self.db.conn.execute(
            "SELECT action, COUNT(*) AS n FROM discord_seen GROUP BY action"
        ).fetchall()
        counts = {str(row["action"]): int(row["n"]) for row in rows}
        return {
            "total": sum(counts.values()),
            "drafted": counts.get("draft", 0),
            "sent": counts.get("sent", 0),
            "skipped": counts.get("skip", 0),
        }

    def reply_count_since(self, cutoff_iso: str) -> int:
        return int(
            self.db.conn.execute(
                """SELECT COUNT(*) FROM discord_seen
                   WHERE action IN ('draft','sent') AND processed_at >= ?""",
                (cutoff_iso,),
            ).fetchone()[0]
        )

    def last_reply_at(self, author_id: str) -> str | None:
        row = self.db.conn.execute(
            """SELECT MAX(processed_at) AS last FROM discord_seen
               WHERE author_id = ? AND action IN ('draft','sent')""",
            (author_id,),
        ).fetchone()
        return row["last"] if row and row["last"] else None

    def state_get(self, key: str) -> str | None:
        row = self.db.conn.execute(
            "SELECT value FROM discord_worker_state WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def state_set(self, key: str, value: str) -> None:
        self.db.conn.execute(
            "INSERT OR REPLACE INTO discord_worker_state(key, value) VALUES(?, ?)",
            (key, value),
        )

    def state_commit(self) -> None:
        self.db.conn.commit()


def _checked_author(message: dict[str, Any]) -> tuple[str, str, bool]:
    author = message.get("author") if isinstance(message.get("author"), dict) else {}
    author_id = str(author.get("id") or "").strip()
    name = _one_line(str(author.get("global_name") or author.get("username") or author_id or "unknown"), 80)
    return author_id, name, author.get("bot") is True


def _mentioned(message: dict[str, Any], bot_user_id: str) -> bool:
    if not bot_user_id:
        return False
    content = str(message.get("content") or "")
    if f"<@{bot_user_id}>" in content or f"<@!{bot_user_id}>" in content:
        return True
    mentions = message.get("mentions")
    if isinstance(mentions, list):
        for item in mentions:
            if isinstance(item, dict) and str(item.get("id") or "") == bot_user_id:
                return True
    return False


def _visible_content(content: str, bot_user_id: str) -> str:
    text = str(content or "")
    if bot_user_id:
        text = text.replace(f"<@{bot_user_id}>", " ").replace(f"<@!{bot_user_id}>", " ")
    return text.strip()


def _reply_body(config: DiscordConfig, author_name: str) -> str:
    rendered = config.reply_template.format(
        author=author_name, persona=config.persona, identity=config.identity
    )
    rendered = re.sub(r"[ \t]+", " ", rendered)
    lines = [line.strip() for line in rendered.split("\n")]
    return "\n".join(lines).strip()


def _api_error(url: str, exc: urllib.error.HTTPError, token: str, *, send: bool = False) -> DiscordAPIError:
    detail = ""
    try:
        detail = exc.read(2048).decode("utf-8", errors="replace")
        exc.close()
    except Exception:
        pass
    detail = _redact(detail, token).strip().replace("\n", " ")[:300]
    if exc.code == 401:
        prefix = "Discord API rejected the bot token (HTTP 401)"
    elif exc.code == 403:
        prefix = "Discord API refused access (HTTP 403); check bot channel permissions"
    elif exc.code == 429:
        prefix = "Discord API rate limited the worker (HTTP 429)"
    else:
        prefix = f"Discord API returned HTTP {exc.code}"
    if send:
        prefix = prefix.replace("access", "send access")
    return DiscordAPIError(prefix + (f": {detail}" if detail else ""))


def fetch_channel_messages(
    api_base: str,
    token: str,
    channel_id: str,
    *,
    limit: int = 50,
    timeout_s: float = 15.0,
) -> list[dict[str, Any]]:
    url = f"{api_base.rstrip('/')}/channels/{channel_id}/messages?limit={int(limit)}"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bot {token}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    try:
        with open_url(request, timeout=float(timeout_s)) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise _api_error(url, exc, token) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DiscordError(
            f"could not reach Discord API at {api_base}: {_redact(str(exc), token)}"
        ) from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise DiscordError("Discord API response exceeds 4 MiB")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiscordAPIError("Discord API returned invalid JSON") from exc
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise DiscordAPIError("Discord API message list response is invalid")
    return payload


def send_channel_message(
    api_base: str,
    token: str,
    channel_id: str,
    content: str,
    *,
    reply_to_message_id: str,
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    url = f"{api_base.rstrip('/')}/channels/{channel_id}/messages"
    body = json.dumps(
        {
            "content": content,
            "message_reference": {
                "message_id": reply_to_message_id,
                "channel_id": channel_id,
                "fail_if_not_exists": False,
            },
            "allowed_mentions": {"parse": []},
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bot {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with open_url(request, timeout=float(timeout_s)) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise _api_error(url, exc, token, send=True) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DiscordError(
            f"could not reach Discord API at {api_base}: {_redact(str(exc), token)}"
        ) from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise DiscordError("Discord API response exceeds 4 MiB")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiscordAPIError("Discord API returned invalid JSON") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("id"), str) or not payload["id"].strip():
        raise DiscordAPIError("Discord API send response is missing a message id")
    return payload


def process_message(
    app: Any,
    store: DiscordStore,
    config: DiscordConfig,
    requested_channel: str,
    message: dict[str, Any],
    now_dt: datetime,
    *,
    token: str,
    send_fn: Any = send_channel_message,
) -> dict[str, Any] | None:
    message_id = str(message.get("id") or "").strip()
    if not ID_RE.fullmatch(message_id):
        return None
    channel_id = str(message.get("channel_id") or requested_channel)
    author_id, author_name, is_bot = _checked_author(message)
    content = str(message.get("content") or "")
    preview = _preview(content)
    message_ts = _one_line(str(message.get("timestamp") or ""), 80)
    stamp = _stamp(now_dt)
    action = "skip"
    reason = ""
    detail = ""
    draft_id = None
    external_id = ""

    if channel_id not in config.allowed_channels:
        reason = "channel_not_allowed"
    elif message.get("webhook_id"):
        reason = "webhook_message"
    elif is_bot:
        reason = "bot_author"
    elif config.bot_user_id and author_id == config.bot_user_id:
        reason = "self_message"
    elif not author_id or author_id not in config.allowed_authors:
        reason = "author_not_allowed"
    elif config.trigger == "mention" and not _mentioned(message, config.bot_user_id):
        reason = "not_mentioned"
    elif not _visible_content(content, config.bot_user_id):
        reason = "empty_message"
    elif config.max_drafts_per_window == 0:
        reason = "replies_disabled"
    else:
        cutoff = (now_dt - timedelta(seconds=config.window_seconds)).isoformat(timespec="seconds")
        if store.reply_count_since(cutoff) >= config.max_drafts_per_window:
            reason = "rate_limited"
        else:
            last = _parse_ts(store.last_reply_at(author_id))
            if (
                config.author_cooldown_seconds > 0
                and last is not None
                and last > now_dt - timedelta(seconds=config.author_cooldown_seconds)
            ):
                reason = "author_cooldown"
    if not reason:
        body = _reply_body(config, author_name)
        if config.mode == "send":
            try:
                sent = send_fn(
                    config.api_base, token, channel_id, body,
                    reply_to_message_id=message_id,
                    timeout_s=config.request_timeout_s,
                )
                action = "sent"
                reason = "sent"
                external_id = str(sent.get("id") or "")
            except DiscordError as exc:
                action = "skip"
                reason = "send_failed"
                detail = _redact(str(exc), token)[:300]
        else:
            subject = _one_line(f"Discord reply to {author_name} in #{channel_id}", 500)
            try:
                draft = app.drafts.add(
                    body=body,
                    to=[f"{author_id}@discord.invalid"],
                    subject=subject,
                    in_reply_to=f"discord:{channel_id}:{message_id}",
                    now=now_dt,
                )
                action = "draft"
                reason = "drafted"
                draft_id = int(draft["id"])
            except DraftError as exc:
                action = "skip"
                reason = "draft_failed"
                detail = _redact(str(exc), token)[:300]

    store.record(
        {
            "message_id": message_id,
            "channel_id": channel_id,
            "author_id": author_id,
            "author_name": author_name,
            "content_preview": preview,
            "message_ts": message_ts,
            "processed_at": stamp,
            "action": action,
            "reason": reason,
            "detail": detail,
            "draft_id": draft_id,
            "external_id": external_id,
        }
    )
    decision = {
        "message_id": message_id,
        "channel_id": channel_id,
        "author_id": author_id,
        "author_name": author_name,
        "action": action,
        "reason": reason,
        "draft_id": draft_id,
        "external_id": external_id,
    }
    if detail:
        decision["detail"] = detail
    return decision


def run_worker_cycle(
    app: Any,
    config: DiscordConfig,
    *,
    now: str | datetime | None = None,
    store: DiscordStore | None = None,
    fetch_fn: Any = fetch_channel_messages,
    send_fn: Any = send_channel_message,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    if not config.valid:
        raise DiscordError(config.problem or "Discord config is not valid")
    now_dt = datetime.fromisoformat(_stamp(now))
    stamp = _stamp(now_dt)
    if not config.enabled:
        return {
            "enabled": False,
            "mode": config.mode,
            "at": stamp,
            "channels": len(config.allowed_channels),
            "polls": 0,
            "fetched": 0,
            "new": 0,
            "seen": 0,
            "drafted": 0,
            "sent": 0,
            "skipped": 0,
            "decisions": [],
        }
    token_present, _token_source, token_problem = token_status(config, env=env)
    issues = readiness_issues(config, token_present, token_problem)
    if issues:
        raise DiscordError("discord worker is not ready: " + "; ".join(issues))
    token = resolve_token(config, env=env)
    db_store = store or DiscordStore(app.db)
    summary: dict[str, Any] = {
        "enabled": True,
        "mode": config.mode,
        "at": stamp,
        "channels": len(config.allowed_channels),
        "polls": 0,
        "fetched": 0,
        "new": 0,
        "seen": 0,
        "drafted": 0,
        "sent": 0,
        "skipped": 0,
        "decisions": [],
    }
    try:
        for channel_id in config.allowed_channels:
            messages = fetch_fn(
                config.api_base,
                token,
                channel_id,
                limit=config.poll_limit,
                timeout_s=config.request_timeout_s,
            )
            summary["polls"] += 1
            summary["fetched"] += len(messages)
            for message in sorted(messages, key=_message_sort_key):
                mid = str(message.get("id") or "").strip()
                if not ID_RE.fullmatch(mid):
                    continue
                if db_store.seen(mid):
                    summary["seen"] += 1
                    continue
                decision = process_message(
                    app, db_store, config, channel_id, message, now_dt,
                    token=token, send_fn=send_fn,
                )
                if decision is None:
                    continue
                summary["new"] += 1
                if decision["action"] == "draft":
                    summary["drafted"] += 1
                elif decision["action"] == "sent":
                    summary["sent"] += 1
                else:
                    summary["skipped"] += 1
                summary["decisions"].append(decision)
    except DiscordError as exc:
        detail = _redact(str(exc), token)
        db_store.state_set(STATE_LAST_POLL, stamp)
        db_store.state_set(STATE_LAST_ERROR, detail)
        db_store.state_commit()
        raise DiscordError(detail) from exc
    stored = {key: value for key, value in summary.items() if key != "decisions"}
    db_store.state_set(STATE_LAST_POLL, stamp)
    db_store.state_set(STATE_LAST_ERROR, "")
    db_store.state_set(STATE_LAST_SUMMARY, json.dumps(stored, ensure_ascii=False, sort_keys=True))
    db_store.state_commit()
    return summary


def collect_discord_status(app: Any) -> dict[str, Any]:
    config = load_discord_config(app.paths.discord_path)
    token_present, token_source, token_problem = token_status(config)
    issues = readiness_issues(config, token_present, token_problem) if config.valid else []
    store = DiscordStore(app.db)
    counts = store.counts()
    recent = [
        {
            key: item[key]
            for key in (
                "message_id", "channel_id", "author_id", "author_name",
                "action", "reason", "draft_id", "external_id", "processed_at",
            )
        }
        for item in store.log(limit=10)
    ]
    last_summary = None
    raw_summary = store.state_get(STATE_LAST_SUMMARY)
    if raw_summary:
        try:
            parsed = json.loads(raw_summary)
            if isinstance(parsed, dict):
                last_summary = parsed
        except json.JSONDecodeError:
            last_summary = None
    return {
        "configured": config.configured,
        "valid": config.valid,
        "problem": config.problem,
        "enabled": config.enabled if config.valid else False,
        "ready": bool(config.valid and config.enabled and not issues),
        "issues": issues,
        "mode": config.mode if config.valid else "draft",
        "api_base": config.api_base if config.valid else "",
        "token_configured": bool(token_present),
        "token_source": token_source,
        "allowed_channels": len(config.allowed_channels) if config.valid else 0,
        "allowed_authors": len(config.allowed_authors) if config.valid else 0,
        "trigger": config.trigger if config.valid else "",
        "bot_user_id_configured": bool(config.bot_user_id) if config.valid else False,
        "identity": config.identity if config.valid else "",
        "persona": config.persona if config.valid else "",
        "poll_limit": config.poll_limit if config.valid else 0,
        "poll_interval_seconds": config.poll_interval_seconds if config.valid else 0,
        "max_drafts_per_window": config.max_drafts_per_window if config.valid else 0,
        "window_seconds": config.window_seconds if config.valid else 0,
        "author_cooldown_seconds": config.author_cooldown_seconds if config.valid else 0,
        "log": {"total": counts["total"], "drafted": counts["drafted"], "sent": counts["sent"], "skipped": counts["skipped"], "recent": recent},
        "drafts_waiting": app.drafts.count("draft") + app.drafts.count("approved"),
        "worker": {
            "last_poll_at": store.state_get(STATE_LAST_POLL) or "",
            "last_error": store.state_get(STATE_LAST_ERROR) or "",
            "last_summary": last_summary,
        },
    }


def discord_lines(output: dict[str, Any]) -> list[str]:
    mode = output.get("mode") or "draft"
    mode_label = "auto-send (official bot API)" if mode == "send" else "draft-only (never sends to Discord)"
    lines = [f"Discord worker status — {mode_label}"]
    configured = "configured" if output.get("configured") else "not configured"
    valid = "valid" if output.get("valid") else "invalid"
    enabled = "enabled" if output.get("enabled") else "disabled"
    ready = "ready" if output.get("ready") else "not ready"
    lines.append(f"Config: {configured}, {valid}, {enabled}, {ready}")
    if output.get("problem"):
        lines.append(f"Problem: {output['problem']}")
    for issue in output.get("issues") or []:
        lines.append(f"Issue: {issue}")
    if output.get("valid"):
        lines.append(
            f"Policy: {output.get('allowed_channels', 0)} channel(s), "
            f"{output.get('allowed_authors', 0)} allowed author(s), trigger={output.get('trigger')}, "
            f"bot id configured={'yes' if output.get('bot_user_id_configured') else 'no'}"
        )
        if output.get("identity"):
            lines.append(f"Identity: {output['identity']}")
        if output.get("persona"):
            lines.append(f"Persona: {output['persona']}")
        lines.append(
            f"Limits: max {output.get('max_drafts_per_window', 0)} replies per "
            f"{output.get('window_seconds', 0)}s, author cooldown "
            f"{output.get('author_cooldown_seconds', 0)}s, poll limit {output.get('poll_limit', 0)}, "
            f"poll interval {output.get('poll_interval_seconds', 0)}s"
        )
        lines.append(f"API: {output.get('api_base', '')}")
        token_line = f"Token: {'configured' if output.get('token_configured') else 'missing'} ({output.get('token_source', '')})"
        lines.append(token_line)
    log = output.get("log") or {}
    lines.append(
        f"Log: {log.get('total', 0)} total ({log.get('drafted', 0)} drafted, "
        f"{log.get('sent', 0)} sent, {log.get('skipped', 0)} skipped); "
        f"drafts waiting {output.get('drafts_waiting', 0)}"
    )
    worker = output.get("worker") or {}
    if worker.get("last_poll_at"):
        lines.append(f"Worker: last poll {worker['last_poll_at']}")
    else:
        lines.append("Worker: never polled")
    if worker.get("last_error"):
        lines.append(f"Worker error: {worker['last_error']}")
    recent = log.get("recent") or []
    if recent:
        lines.append("Recent decisions:")
        for item in recent:
            extra = ""
            if item.get("draft_id") is not None:
                extra = f" draft=#{item['draft_id']}"
            if item.get("external_id"):
                extra = f" external={item['external_id']}"
            lines.append(
                f"- {item.get('processed_at')} [{item.get('action')}/{item.get('reason')}] "
                f"{item.get('author_name') or item.get('author_id')} "
                f"(ch {item.get('channel_id')}, msg {item.get('message_id')}){extra}"
            )
    return lines


def log_lines(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return ["No Discord worker log entries."]
    lines = []
    for row in rows:
        extra = ""
        if row.get("draft_id") is not None:
            extra += f" draft=#{row['draft_id']}"
        if row.get("external_id"):
            extra += f" external={row['external_id']}"
        if row.get("detail"):
            extra += f" ({row['detail']})"
        preview = f" — {row.get('content_preview')}" if row.get("content_preview") else ""
        lines.append(
            f"#{row['id']} {row['processed_at']} [{row['action']}/{row['reason']}] "
            f"ch={row['channel_id']} author={row['author_name']} ({row['author_id']})"
            f"{extra}{preview}"
        )
    return lines


def render_discord_unit(app: Any) -> str:
    binary = Path(app.paths.repo_root) / "bin" / "sakura"
    return (
        "[Unit]\n"
        "Description=Sakura Discord draft/auto-send worker\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={Path(app.paths.repo_root)}\n"
        f"ExecStart={binary} discord worker\n"
        "Environment=PYTHONUNBUFFERED=1\n"
        "Restart=on-failure\n"
        "RestartSec=10\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def install_discord_unit(app: Any, directory: str | Path, *, dry_run: bool = False, force: bool = False) -> dict[str, Any]:
    folder = Path(directory).expanduser()
    path = folder / "sakura-discord.service"
    unit = render_discord_unit(app)
    existing = path.read_text(encoding="utf-8") if path.is_file() else None
    changed = existing != unit
    if existing is not None and changed and not force:
        raise DiscordError(
            f"{path} already exists with different contents; pass --force to replace it"
        )
    result = {
        "path": str(path),
        "dry_run": bool(dry_run),
        "written": False,
        "changed": changed,
        "existed": existing is not None,
        "unit": unit,
    }
    if dry_run:
        return result
    if changed:
        write_private_text(path, unit)
        result["written"] = True
    return result


def _status_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read local Discord worker config, policy and audit summary"}


def _app(ctx: CapabilityContext) -> Any:
    app = getattr(ctx, "app", None)
    if app is None:
        raise CapabilityError("application context is not available")
    return app


def _status_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        return collect_discord_status(_app(ctx))
    except DiscordError as exc:
        raise CapabilityError(str(exc)) from exc


def _status_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        fresh = collect_discord_status(_app(ctx))
    except (DiscordError, CapabilityError) as exc:
        return VerificationResult(False, f"discord status output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "discord worker state changed during verification", {})
    return VerificationResult(
        True,
        f"Discord worker status checked (mode={output.get('mode')}, ready={output.get('ready')}, "
        f"log {output.get('log', {}).get('total', 0)})",
        {"ready": output.get("ready"), "mode": output.get("mode"), "log_total": output.get("log", {}).get("total", 0)},
    )


def _status_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return discord_lines(output)


def discord_capabilities() -> list[Capability]:
    return [
        Capability(
            id="discord.status",
            description="Show local Discord worker configuration, policy, limits, token availability (never the token) and audit summary.",
            args={},
            risk=frozenset({"read"}),
            permission="read local Discord worker config, policy and audit summary",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_status_preview,
            run_fn=_status_run,
            verify_fn=_status_verify,
            timeout_s=10.0,
            on_shelf=True,
            examples=(
                ("discord status", {}),
                ("discord worker status", {}),
                ("is my discord worker on", {}),
                ("show discord worker status", {}),
            ),
            phrases=("discord worker", "discord status"),
            answer_fn=_status_answer,
        )
    ]
