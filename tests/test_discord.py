import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

from support import make_app

from sakura.discord_worker import (
    DEFAULT_REPLY_TEMPLATE,
    TEMPLATE,
    DiscordError,
    DiscordStore,
    collect_discord_status,
    discord_lines,
    install_discord_unit,
    load_discord_config,
    readiness_issues,
    render_discord_unit,
    resolve_token,
    run_worker_cycle,
    token_status,
)
from sakura.gateway import Gateway
from sakura.instant import answer_now

REPO = Path(__file__).resolve().parents[1]


class _DiscordHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _reply(self, status, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _auth_ok(self):
        return self.headers.get("Authorization") == f"Bot {self.server.token}"

    def do_GET(self):
        self.server.requests.append(
            {"method": "GET", "path": self.path, "headers": dict(self.headers), "body": b""}
        )
        if not self._auth_ok():
            self._reply(401, {"message": "401: Unauthorized"})
            return
        if self.server.fail_get:
            status, payload = self.server.fail_get
            self._reply(status, payload)
            return
        parsed = urlparse(self.path)
        match = re.fullmatch(r"/api/v10/channels/(\d+)/messages", parsed.path)
        if not match:
            self._reply(404, {"message": "not found"})
            return
        self._reply(200, list(self.server.messages.get(match.group(1), [])))

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.requests.append(
            {"method": "POST", "path": self.path, "headers": dict(self.headers), "body": body}
        )
        if not self._auth_ok():
            self._reply(401, {"message": "401: Unauthorized"})
            return
        if self.server.fail_post:
            status, payload = self.server.fail_post
            self._reply(status, payload)
            return
        parsed = urlparse(self.path)
        match = re.fullmatch(r"/api/v10/channels/(\d+)/messages", parsed.path)
        if not match:
            self._reply(404, {"message": "not found"})
            return
        data = json.loads(body.decode("utf-8"))
        self.server.next_id += 1
        self.server.sent.append({"channel": match.group(1), "body": data})
        self._reply(200, {"id": f"9{self.server.next_id:03d}", "content": data.get("content", "")})


class DiscordCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.sakura_home)
        self.env["SAKURA_CONFIG"] = str(self.sakura_home / "config.toml")
        self.env["TZ"] = "UTC"
        self.addCleanup(self._tmp.cleanup)

    def open_app(self):
        app = make_app(self.tmp)
        self.addCleanup(app.close)
        return app

    def start_server(self, token="test-bot-token"):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _DiscordHandler)
        server.token = token
        server.requests = []
        server.messages = {}
        server.fail_get = None
        server.fail_post = None
        server.sent = []
        server.next_id = 0
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def api_base(self, server):
        return f"http://127.0.0.1:{server.server_port}/api/v10"

    def write_config(self, **overrides):
        config = {
            "enabled": True,
            "mode": "draft",
            "api_base": "http://127.0.0.1:1/api/v10",
            "token_env": "TEST_DISCORD_TOKEN",
            "allowed_channels": ["111"],
            "allowed_authors": ["101", "202"],
            "bot_user_id": "999",
            "trigger": "mention",
            "poll_limit": 50,
            "poll_interval_seconds": 15,
            "max_drafts_per_window": 3,
            "window_seconds": 3600,
            "author_cooldown_seconds": 86400,
            "persona": "",
            "reply_template": DEFAULT_REPLY_TEMPLATE,
            "request_timeout_s": 5.0,
        }
        config.update(overrides)
        lines = ["[discord]"]
        for key, value in config.items():
            if isinstance(value, bool):
                lines.append(f"{key} = {'true' if value else 'false'}")
            elif isinstance(value, (int, float)):
                lines.append(f"{key} = {value}")
            elif isinstance(value, list):
                lines.append(f"{key} = {json.dumps(value)}")
            else:
                lines.append(f"{key} = {json.dumps(value)}")
        path = self.sakura_home / "discord.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        path.chmod(0o600)
        return path

    def run_cli(self, *args, env_override=None):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=env_override or self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )

    def message(self, mid, channel, author_id, content, *, username=None, bot=False, webhook=None, timestamp="2026-12-26T09:00:00+00:00"):
        msg = {
            "id": str(mid),
            "channel_id": str(channel),
            "content": content,
            "timestamp": timestamp,
            "author": {
                "id": str(author_id),
                "username": username or f"user{author_id}",
                "bot": bot,
            },
            "mentions": [],
        }
        if webhook:
            msg["webhook_id"] = webhook
        return msg


class DiscordConfigTests(DiscordCase):
    def test_config_template_token_validation_and_systemd_unit(self):
        app = self.open_app()
        missing = load_discord_config(app.paths.discord_path)
        self.assertFalse(missing.configured)
        self.assertFalse(missing.valid)
        self.assertIn("not found", missing.problem)
        status = collect_discord_status(app)
        self.assertFalse(status["configured"])
        self.assertFalse(status["ready"])
        self.assertIn("not configured", "\n".join(discord_lines(status)))

        path = app.paths.discord_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TEMPLATE, encoding="utf-8")
        path.chmod(0o600)
        config = load_discord_config(path)
        self.assertTrue(config.configured)
        self.assertTrue(config.valid, config.problem)
        self.assertFalse(config.enabled)
        self.assertEqual((config.mode, config.trigger, config.poll_limit, config.max_drafts_per_window), ("draft", "mention", 50, 3))
        self.assertEqual(DEFAULT_REPLY_TEMPLATE, config.reply_template)
        self.assertTrue(any("disabled" in item for item in readiness_issues(config, False, "no token")))
        self.assertTrue(any("allowed_channels is empty" in item for item in readiness_issues(config, False, "no token")))

        for overrides, expected in (
            ({"mode": "send_all"}, "mode must be one of"),
            ({"trigger": "sometimes"}, "trigger must be one of"),
            ({"api_base": "http://discord.com/api/v10"}, "discord.com api_base must use https"),
            ({"api_base": "https://example.com/api/v10"}, "api_base must be"),
            ({"api_base": "https://discord.com/api/v10?x=1"}, "credentials, query or fragment"),
            ({"allowed_channels": ["not-an-id"]}, "allowed_channels entry"),
            ({"allowed_authors": [True]}, "allowed_authors entries"),
            ({"bot_user_id": "abc"}, "bot_user_id"),
            ({"allowed_channels": ["1"] * 101}, "at most 100"),
            ({"poll_limit": 0}, "poll_limit"),
            ({"poll_limit": 101}, "poll_limit"),
            ({"max_drafts_per_window": -1}, "max_drafts_per_window"),
            ({"window_seconds": 59}, "window_seconds"),
            ({"author_cooldown_seconds": -1}, "author_cooldown_seconds"),
            ({"request_timeout_s": 100}, "request_timeout_s"),
            ({"persona": "bad\x01persona"}, "persona"),
            ({"reply_template": "Hi {unknown}"}, "only supports"),
            ({"reply_template": "Hi {author.__class__}"}, "only supports"),
            ({"reply_template": "{persona}"}, "must contain text"),
            ({"reply_template": ""}, "must not be empty"),
            ({"token_env": "", "token_file": ""}, "configure token_env or token_file"),
            ({"unknown_key": 1}, "unknown settings"),
        ):
            with self.subTest(overrides=overrides):
                self.write_config(**overrides)
                bad = load_discord_config(path)
                self.assertFalse(bad.valid)
                self.assertIn(expected, bad.problem)

        self.write_config(
            mode="send",
            api_base="https://discord.com/api/v10",
            allowed_channels=["111", "222"],
            allowed_authors=["101"],
            trigger="all",
            bot_user_id="",
            persona="Deeply disappointed.",
            reply_template="{persona} {author}, I am away.",
        )
        config = load_discord_config(path)
        self.assertTrue(config.valid, config.problem)
        self.assertEqual((config.mode, config.trigger, config.allowed_channels, config.persona), ("send", "all", ("111", "222"), "Deeply disappointed."))
        self.assertEqual(readiness_issues(config, True, ""), [])

        # Token env vs owner-only file, never exposing the value.
        env_config = load_discord_config(path)
        env = {}
        present, source, problem = token_status(env_config, env=env)
        self.assertFalse(present)
        self.assertIn("TEST_DISCORD_TOKEN", problem)
        env["TEST_DISCORD_TOKEN"] = "env-token-value"
        present, source, problem = token_status(env_config, env=env)
        self.assertTrue(present)
        self.assertEqual((source, problem), ("env:TEST_DISCORD_TOKEN", ""))
        self.assertEqual(resolve_token(env_config, env=env), "env-token-value")
        self.assertNotIn("env-token-value", json.dumps(status))

        token_path = self.sakura_home / "discord.token"
        self.write_config(token_file=str(token_path))
        file_config = load_discord_config(path)
        token_path.write_text("file-token-value\n", encoding="utf-8")
        token_path.chmod(0o644)
        present, source, problem = token_status(file_config, env=env)
        self.assertFalse(present)
        self.assertIn("owner-only 0600", problem)
        self.assertNotIn("file-token-value", problem)
        token_path.chmod(0o600)
        present, source, problem = token_status(file_config, env=env)
        self.assertTrue(present)
        self.assertEqual(source, f"file:{token_path}")
        self.assertEqual(resolve_token(file_config, env=env), "file-token-value")
        token_path.write_text("", encoding="utf-8")
        self.assertFalse(token_status(file_config, env=env)[0])
        token_path.unlink()
        with self.assertRaises(DiscordError):
            resolve_token(file_config, env=env)

        unit = render_discord_unit(app)
        self.assertIn("Description=Sakura Discord draft/auto-send worker", unit)
        self.assertIn(f"ExecStart={REPO / 'bin' / 'sakura'} discord worker", unit)
        self.assertNotIn("TOKEN", unit)
        target_dir = self.tmp / "systemd"
        dry = install_discord_unit(app, target_dir, dry_run=True)
        self.assertTrue(dry["changed"])
        self.assertFalse((target_dir / "sakura-discord.service").exists())
        installed = install_discord_unit(app, target_dir)
        unit_path = target_dir / "sakura-discord.service"
        self.assertTrue(installed["written"])
        self.assertEqual(unit_path.read_text(encoding="utf-8"), unit)
        self.assertEqual(stat.S_IMODE(unit_path.stat().st_mode), 0o600)
        again = install_discord_unit(app, target_dir)
        self.assertFalse(again["written"])
        self.assertFalse(again["changed"])
        unit_path.write_text("changed\n", encoding="utf-8")
        with self.assertRaises(DiscordError):
            install_discord_unit(app, target_dir)
        forced = install_discord_unit(app, target_dir, force=True)
        self.assertTrue(forced["written"])
        self.assertEqual(unit_path.read_text(encoding="utf-8"), unit)


class DiscordWorkerTests(DiscordCase):
    def test_draft_worker_policy_limits_cooldown_dedupe_and_persona(self):
        app = self.open_app()
        server = self.start_server()
        self.write_config(
            api_base=self.api_base(server),
            allowed_channels=["111"],
            allowed_authors=["101", "202"],
            bot_user_id="999",
            trigger="mention",
            poll_limit=10,
            max_drafts_per_window=2,
            window_seconds=3600,
            author_cooldown_seconds=86400,
            persona="Deeply disappointed in you.",
            reply_template="{persona} {author}, I am away; try not to need me.",
        )
        config = load_discord_config(app.paths.discord_path)
        self.assertTrue(config.valid, config.problem)
        server.messages["111"] = [
            self.message(8, 111, 202, "<@999> more", username="bob"),
            self.message(7, 111, 202, "<@!999> hi", username="bob"),
            self.message(6, 111, 101, "<@999> again", username="alice"),
            self.message(5, 111, 101, "<@999> hook", username="alice", webhook="w1"),
            self.message(4, 111, 101, "<@999> bot", username="alice", bot=True),
            self.message(3, 111, 303, "<@999> stranger", username="eve"),
            self.message(2, 111, 101, "no mention", username="alice"),
            self.message(1, 111, 101, "<@999> hello", username="alice"),
        ]
        now = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
        env = {"TEST_DISCORD_TOKEN": "test-bot-token"}
        summary = run_worker_cycle(app, config, now=now, env=env)
        self.assertEqual(
            (summary["mode"], summary["polls"], summary["fetched"], summary["new"], summary["seen"],
             summary["drafted"], summary["sent"], summary["skipped"]),
            ("draft", 1, 8, 8, 0, 2, 0, 6),
        )
        self.assertEqual(
            [(d["message_id"], d["action"], d["reason"]) for d in summary["decisions"]],
            [
                ("1", "draft", "drafted"),
                ("2", "skip", "not_mentioned"),
                ("3", "skip", "author_not_allowed"),
                ("4", "skip", "bot_author"),
                ("5", "skip", "webhook_message"),
                ("6", "skip", "author_cooldown"),
                ("7", "draft", "drafted"),
                ("8", "skip", "rate_limited"),
            ],
        )
        drafts = app.drafts.list()
        self.assertEqual(len(drafts), 2)
        self.assertEqual(
            (drafts[0]["to"], drafts[0]["subject"], drafts[0]["in_reply_to"], drafts[0]["state"]),
            (["101@discord.invalid"], "Discord reply to alice in #111", "discord:111:1", "draft"),
        )
        self.assertEqual(drafts[0]["body"], "Deeply disappointed in you. alice, I am away; try not to need me.")
        self.assertEqual(drafts[1]["to"], ["202@discord.invalid"])
        self.assertEqual(drafts[1]["body"], "Deeply disappointed in you. bob, I am away; try not to need me.")
        self.assertEqual(len(server.requests), 1)
        request = server.requests[0]
        self.assertEqual((request["method"], request["path"]), ("GET", "/api/v10/channels/111/messages?limit=10"))
        headers = {key.lower(): value for key, value in request["headers"].items()}
        self.assertEqual(headers["authorization"], "Bot test-bot-token")
        self.assertEqual(server.sent, [])

        store = DiscordStore(app.db)
        rows = store.log()
        self.assertEqual(len(rows), 8)
        self.assertEqual(store.counts(), {"total": 8, "drafted": 2, "sent": 0, "skipped": 6})
        self.assertIn("<@999> hello", rows[-1]["content_preview"])
        self.assertIn("not_mentioned", [row["reason"] for row in rows])
        with mock.patch.dict(os.environ, env):
            status = collect_discord_status(app)
            self.assertEqual(
                (status["mode"], status["ready"], status["token_configured"], status["persona"],
                 status["log"]["drafted"], status["drafts_waiting"]),
                ("draft", True, True, "Deeply disappointed in you.", 2, 2),
            )
        self.assertEqual(status["worker"]["last_poll_at"], "2026-12-26T10:00:00+00:00")
        self.assertEqual(status["worker"]["last_error"], "")
        self.assertNotIn("test-bot-token", json.dumps(status))
        self.assertIn("Discord worker status — draft-only", "\n".join(discord_lines(status)))

        again = run_worker_cycle(app, config, now=now + timedelta(seconds=30), env=env)
        self.assertEqual((again["new"], again["seen"], again["drafted"], again["skipped"]), (0, 8, 0, 0))
        self.assertEqual(len(app.drafts.list()), 2)
        self.assertEqual(len(store.log()), 8)

        # After the cooldown/window, a new message from the same author can be handled again.
        server.messages["111"].append(self.message(9, 111, 101, "<@999> later", username="alice"))
        later = run_worker_cycle(app, config, now=now + timedelta(seconds=86401), env=env)
        self.assertEqual(
            [(d["message_id"], d["action"], d["reason"]) for d in later["decisions"]],
            [("9", "draft", "drafted")],
        )
        self.assertEqual(len(app.drafts.list()), 3)

        # Disabled config never contacts Discord.
        self.write_config(enabled=False, api_base=self.api_base(server), allowed_channels=["111"], allowed_authors=["101"])
        disabled = load_discord_config(app.paths.discord_path)
        before = len(server.requests)
        result = run_worker_cycle(app, disabled, env={})
        self.assertFalse(result["enabled"])
        self.assertEqual((result["polls"], result["fetched"], result["decisions"]), (0, 0, []))
        self.assertEqual(len(server.requests), before)

    def test_send_mode_auto_replies_and_failures_are_audited(self):
        app = self.open_app()
        server = self.start_server()
        self.write_config(
            mode="send",
            api_base=self.api_base(server),
            allowed_channels=["111", "222"],
            allowed_authors=["101"],
            bot_user_id="999",
            trigger="all",
            max_drafts_per_window=5,
            author_cooldown_seconds=0,
            persona="Deeply disappointed.",
            reply_template="{persona} {author}, I'm away; I'll answer when I can be bothered.",
        )
        config = load_discord_config(app.paths.discord_path)
        self.assertTrue(config.valid, config.problem)
        env = {"TEST_DISCORD_TOKEN": "test-bot-token"}
        server.messages["111"] = [self.message(1, 111, 101, "hello", username="alice")]
        server.messages["222"] = [self.message(2, 222, 101, "second", username="alice")]
        now = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
        summary = run_worker_cycle(app, config, now=now, env=env)
        self.assertEqual(
            (summary["mode"], summary["polls"], summary["fetched"], summary["new"],
             summary["drafted"], summary["sent"], summary["skipped"]),
            ("send", 2, 2, 2, 0, 2, 0),
        )
        self.assertEqual(
            [(d["message_id"], d["action"], d["reason"], d["external_id"]) for d in summary["decisions"]],
            [("1", "sent", "sent", "9001"), ("2", "sent", "sent", "9002")],
        )
        self.assertEqual(app.drafts.list(), [])
        posts = [request for request in server.requests if request["method"] == "POST"]
        self.assertEqual([urlparse(item["path"]).path for item in posts],
                         ["/api/v10/channels/111/messages", "/api/v10/channels/222/messages"])
        sent_body = json.loads(posts[0]["body"].decode("utf-8"))
        self.assertEqual(sent_body["content"], "Deeply disappointed. alice, I'm away; I'll answer when I can be bothered.")
        self.assertEqual(
            sent_body["message_reference"],
            {"message_id": "1", "channel_id": "111", "fail_if_not_exists": False},
        )
        self.assertEqual(sent_body["allowed_mentions"], {"parse": []})
        headers = {key.lower(): value for key, value in posts[0]["headers"].items()}
        self.assertEqual(headers["authorization"], "Bot test-bot-token")
        rows = DiscordStore(app.db).log()
        self.assertEqual([(row["action"], row["reason"], row["external_id"]) for row in rows],
                         [("sent", "sent", "9002"), ("sent", "sent", "9001")])
        self.assertEqual(DiscordStore(app.db).counts(), {"total": 2, "drafted": 0, "sent": 2, "skipped": 0})

        # Send failure records skip send_failed with redacted detail and makes no draft.
        server.fail_post = (500, {"message": "500: boom"})
        server.messages["111"].append(self.message(3, 111, 101, "third", username="alice"))
        failed = run_worker_cycle(app, config, now=now + timedelta(minutes=1), env=env)
        self.assertEqual(
            (failed["new"], failed["sent"], failed["skipped"]),
            (1, 0, 1),
        )
        decision = failed["decisions"][0]
        self.assertEqual((decision["message_id"], decision["action"], decision["reason"]),
                         ("3", "skip", "send_failed"))
        self.assertIn("HTTP 500", decision["detail"])
        self.assertEqual(len(app.drafts.list()), 0)
        self.assertEqual(DiscordStore(app.db).log(limit=1)[0]["reason"], "send_failed")

        # Fetch auth error: cycle fails, records last_error redacted, never leaks token.
        server.fail_post = None
        server.fail_get = (401, {"message": "401: Unauthorized"})
        with self.assertRaises(DiscordError) as caught:
            run_worker_cycle(app, config, now=now + timedelta(minutes=2), env=env)
        self.assertIn("rejected the bot token", str(caught.exception))
        self.assertNotIn("test-bot-token", str(caught.exception))
        status = collect_discord_status(app)
        self.assertIn("rejected the bot token", status["worker"]["last_error"])
        self.assertNotIn("test-bot-token", json.dumps(status))
        server.fail_get = None
        ok = run_worker_cycle(app, config, now=now + timedelta(minutes=3), env=env)
        self.assertEqual(status["mode"], "send")
        self.assertEqual((ok["new"], ok["seen"]), (0, 3))
        self.assertEqual(collect_discord_status(app)["worker"]["last_error"], "")


class DiscordCliGatewayTests(DiscordCase):
    def test_cli_status_log_worker_gateway_instant_errors(self):
        app = self.open_app()
        server = self.start_server(token="supersecret-token")
        self.write_config(
            api_base=self.api_base(server),
            allowed_channels=["111"],
            allowed_authors=["101"],
            bot_user_id="999",
            trigger="mention",
            max_drafts_per_window=3,
            persona="Deeply disappointed in you.",
            reply_template="{persona} {author}, I'm away.",
        )
        server.messages["111"] = [self.message(1, 111, 101, "<@999> hello", username="alice")]
        self.env["TEST_DISCORD_TOKEN"] = "supersecret-token"
        res = self.run_cli("discord", "template")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("[discord]", res.stdout)
        self.assertIn('mode = "draft"', res.stdout)
        self.assertIn("never a user token", res.stdout)

        res = self.run_cli("discord", "status", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        before = json.loads(res.stdout)
        self.assertEqual(before["status"], "succeeded")
        self.assertTrue(before["verification"]["passed"])
        self.assertTrue(before["output"]["ready"])
        self.assertTrue(before["output"]["token_configured"])
        self.assertNotIn("supersecret-token", res.stdout)

        res = self.run_cli("discord", "worker", "--once", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        summary = json.loads(res.stdout)
        self.assertEqual((summary["mode"], summary["drafted"], summary["sent"], summary["skipped"]), ("draft", 1, 0, 0))
        self.assertEqual(app.drafts.count(), 1)
        res = self.run_cli("discord", "worker", "--once", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["seen"], 1)

        res = self.run_cli("discord", "log", "--limit", "5", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        rows = json.loads(res.stdout)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["action"], rows[0]["reason"], rows[0]["draft_id"]), ("draft", "drafted", 1))
        res = self.run_cli("discord", "log", "--action", "sent", "--json")
        self.assertEqual(json.loads(res.stdout), [])
        human_log = self.run_cli("discord", "log")
        self.assertEqual(human_log.returncode, 0, human_log.stderr)
        self.assertIn("[draft/drafted]", human_log.stdout)
        self.assertIn("author=alice (101)", human_log.stdout)

        res = self.run_cli("discord", "status", "--json")
        after = json.loads(res.stdout)["output"]
        self.assertEqual((after["mode"], after["log"]["drafted"], after["log"]["total"], after["drafts_waiting"]), ("draft", 1, 1, 1))
        self.assertEqual(after["worker"]["last_poll_at"], after["worker"]["last_summary"]["at"])
        human = self.run_cli("discord", "status").stdout
        self.assertIn("Discord worker status — draft-only", human)
        self.assertIn("verification: passed", human)
        self.assertIn("Persona: Deeply disappointed in you.", human)

        with mock.patch.dict(os.environ, {"TEST_DISCORD_TOKEN": "supersecret-token"}):
            answer = answer_now(app, "discord status")
            self.assertIsNotNone(answer)
            self.assertEqual(answer.capability_id, "discord.status")
            self.assertIn("Discord worker status — draft-only", answer.answer)
            self.assertNotIn("supersecret-token", answer.answer)
            self.assertTrue(answer.result.verification["passed"])

        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        with mock.patch.dict(os.environ, {"TEST_DISCORD_TOKEN": "supersecret-token"}):
            self.assertTrue(gateway.handle_line("discord status"))
            text = "\n".join(said)
            self.assertIn("Discord worker status — draft-only", text)
            self.assertIn("verification: passed", text)
            said.clear()
            self.assertTrue(gateway.handle_line("discord log 2"))
            self.assertIn("[draft/drafted]", "\n".join(said))
            said.clear()
            self.assertTrue(gateway.handle_line("discord nonsense"))
            self.assertIn("usage: discord", "\n".join(said))

        # Disabled config exits 0 without contacting the mock API.
        before_requests = len(server.requests)
        self.write_config(enabled=False, api_base=self.api_base(server), allowed_channels=["111"], allowed_authors=["101"])
        disabled = self.run_cli("discord", "worker", "--once")
        self.assertEqual(disabled.returncode, 0, disabled.stderr)
        self.assertIn("disabled", disabled.stdout)
        self.assertEqual(len(server.requests), before_requests)

        # Missing token/config errors are clear and never leak token-like values.
        self.write_config(api_base=self.api_base(server), allowed_channels=["111"], allowed_authors=["101"], bot_user_id="999")
        env = dict(self.env)
        env.pop("TEST_DISCORD_TOKEN", None)
        missing = self.run_cli("discord", "worker", "--once", env_override=env)
        self.assertEqual(missing.returncode, 1)
        self.assertIn("no Discord bot token", missing.stderr)
        self.write_config(api_base="https://example.com/api/v10")
        bad_config = self.run_cli("discord", "worker", "--once")
        self.assertEqual(bad_config.returncode, 1)
        self.assertIn("api_base", bad_config.stderr)
        res = self.run_cli("discord", "status", "--json")
        bad_status = json.loads(res.stdout)
        self.assertEqual(bad_status["status"], "succeeded")
        self.assertFalse(bad_status["output"]["valid"])
        self.assertIn("api_base", bad_status["output"]["problem"])
        self.assertFalse(bad_status["output"]["ready"])

        # Systemd CLI render/install in a throwaway directory.
        render = self.run_cli("discord", "systemd", "render")
        self.assertEqual(render.returncode, 0, render.stderr)
        self.assertIn("discord worker", render.stdout)
        target = self.tmp / "systemd-cli"
        install = self.run_cli("discord", "systemd", "install", "--dir", str(target), "--json")
        self.assertEqual(install.returncode, 0, install.stderr)
        payload = json.loads(install.stdout)
        self.assertTrue(payload["written"])
        self.assertTrue((target / "sakura-discord.service").is_file())
        dry = self.run_cli("discord", "systemd", "install", "--dir", str(target), "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("Would keep", dry.stdout)


if __name__ == "__main__":
    unittest.main()
