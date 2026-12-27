import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.voice import (
    MAX_FILE_BYTES,
    VoiceError,
    build_voice_actions,
    build_voice_memos,
    clean_transcript_bytes,
    extract_voice_suggestions,
    format_memo,
    normalize_source,
    normalize_voice_entry,
    read_transcript_file,
    suggestion_lines,
    suggestion_summary,
    voice_actions_lines,
    voice_memos_lines,
)

REPO = Path(__file__).resolve().parents[1]


class VoiceCase(unittest.TestCase):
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

    def open_app(self, root=None):
        app = make_app(root or self.tmp)
        self.addCleanup(app.close)
        return app

    def run_cli(self, *args, input_text=None, env=None):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=env or self.env,
            cwd=str(self.tmp),
            text=True,
            input=input_text,
            capture_output=True,
            timeout=30,
        )


class VoiceStoreTests(VoiceCase):
    def test_store_add_import_captions_edit_validation_and_secure_delete(self):
        app = self.open_app()
        store = app.voice
        first = store.add(
            "Hello team.\nWe ship Friday.",
            title="Standup",
            source="Phone",
            recorded_at="2026-12-26",
            language="en",
            duration_s=45,
            origin="memo.txt",
            now="2026-12-26T10:00:00Z",
        )
        self.assertEqual(
            (first["id"], first["title"], first["source"], first["recorded_at"]),
            (1, "Standup", "phone", "2026-12-26T00:00:00+00:00"),
        )
        self.assertEqual(
            (first["language"], first["duration_s"], first["origin"]),
            ("en", 45, "memo.txt"),
        )
        self.assertEqual(
            (first["transcript"], first["created_at"], first["updated_at"]),
            ("Hello team.\nWe ship Friday.", "2026-12-26T10:00:00+00:00", "2026-12-26T10:00:00+00:00"),
        )
        derived = store.add(
            "\n\n  - First line of the memo  \nSecond line.",
            now="2026-12-25T09:00:00Z",
        )
        self.assertEqual((derived["title"], derived["source"], derived["recorded_at"]),
                         ("First line of the memo", "voice", "2026-12-25T09:00:00+00:00"))
        self.assertEqual((derived["duration_s"], derived["language"], derived["origin"]), (None, "", ""))
        long_title = store.add("x" * 120, now="2026-12-24T09:00:00Z")
        self.assertEqual(len(long_title["title"]), 80)
        self.assertTrue(long_title["title"].endswith("..."))

        for kwargs in (
            {"transcript": ""},
            {"transcript": "   \n  "},
            {"transcript": "bad\x00note"},
            {"transcript": 42},
            {"transcript": "ok", "title": "x" * 201},
            {"transcript": "ok", "title": "bad\x01title"},
            {"transcript": "ok", "source": "Bad/Source"},
            {"transcript": "ok", "source": "line\nbreak"},
            {"transcript": "ok", "language": "x" * 41},
            {"transcript": "ok", "origin": "x" * 301},
            {"transcript": "ok", "duration_s": 0},
            {"transcript": "ok", "duration_s": -5},
            {"transcript": "ok", "duration_s": True},
            {"transcript": "ok", "duration_s": "45"},
            {"transcript": "ok", "recorded_at": "2026-02-30"},
            {"transcript": "ok", "recorded_at": "not-a-time"},
            {"transcript": "x" * 120001},
        ):
            with self.subTest(kwargs={k: (v[:20] if isinstance(v, str) else v) for k, v in kwargs.items()}):
                with self.assertRaises(VoiceError):
                    store.add(**kwargs)
        self.assertEqual(normalize_source(None), "voice")
        self.assertEqual(normalize_source("  Meeting Room "), "meeting room")

        self.assertEqual(
            [item["id"] for item in store.list()],
            [first["id"], derived["id"], long_title["id"]],
        )
        self.assertEqual([item["id"] for item in store.list(source="PHONE")], [first["id"]])
        self.assertEqual([item["id"] for item in store.list(limit=1)], [first["id"]])
        for limit in (0, 5001, True):
            with self.assertRaises(VoiceError):
                store.list(limit=limit)
        self.assertEqual(store.resolve(str(first["id"]))["title"], "Standup")
        for bad_id in (999, "abc", 0, True):
            with self.assertRaises(VoiceError):
                store.get(bad_id)

        srt = (
            "1\n"
            "00:00:00,000 --> 00:00:02,000\n"
            "<i>Hello team.</i>\n\n"
            "2\n"
            "00:00:02,000 --> 00:00:04,000\n"
            "Hello team.\n\n"
            "3\n"
            "00:00:04,000 --> 00:00:06,000\n"
            "{\\an8}Let's ship the report by Friday.\n"
        )
        srt_path = self.tmp / "talk.srt"
        srt_path.write_text(srt, encoding="utf-8")
        imported = store.import_file(srt_path, source="phone", now="2026-12-26T11:00:00Z")
        self.assertEqual(imported["transcript"], "Hello team. Let's ship the report by Friday.")
        self.assertEqual(imported["origin"], "talk.srt")
        self.assertEqual(imported["title"], "Hello team. Let's ship the report by Friday.")
        vtt = (
            "WEBVTT\n\n"
            "NOTE this is a comment\n"
            "spanning two lines\n\n"
            "00:00:00.000 --> 00:00:02.000 align:start\n"
            "Hello &amp; welcome\n\n"
            "00:00:02.000 --> 00:00:04.000\n"
            "Hello & welcome\n"
            "World\n"
        )
        vtt_path = self.tmp / "call.vtt"
        vtt_path.write_text(vtt, encoding="utf-8")
        vtt_memo = store.import_file(vtt_path, origin="from phone")
        self.assertEqual(vtt_memo["transcript"], "Hello & welcome World")
        self.assertEqual(vtt_memo["origin"], "from phone")
        plain_path = self.tmp / "plain.txt"
        plain_path.write_text("  first line   \n\n\n\nsecond line  \n", encoding="utf-8")
        plain = store.import_file(plain_path)
        self.assertEqual(plain["transcript"], "first line\n\nsecond line")
        self.assertEqual(plain["origin"], "plain.txt")

        missing = self.tmp / "missing.txt"
        directory = self.tmp / "folder"
        directory.mkdir()
        binary = self.tmp / "audio.mp3"
        binary.write_bytes(b"ID3\x00\x01binary")
        bad_utf8 = self.tmp / "bad.txt"
        bad_utf8.write_bytes(b"\xff\xfe\xfd")
        big = self.tmp / "big.txt"
        big.write_bytes(b"a" * (MAX_FILE_BYTES + 1))
        sensitive = self.home / ".ssh" / "id_rsa"
        sensitive.parent.mkdir(parents=True)
        sensitive.write_text("secret", encoding="utf-8")
        for path in (missing, directory, binary, bad_utf8, big, sensitive):
            with self.subTest(path=path.name):
                with self.assertRaises(VoiceError):
                    read_transcript_file(path)
        with self.assertRaises(VoiceError):
            clean_transcript_bytes(b"a" * (MAX_FILE_BYTES + 1))
        with self.assertRaises(VoiceError):
            clean_transcript_bytes(b"\x00")

        edited = store.edit(
            first["id"],
            title="Standup notes",
            transcript=srt,
            source="meeting",
            recorded_at="2026-12-25T10:00:00+05:45",
            language="",
            duration_s=None,
            origin="",
        )
        self.assertEqual(
            (edited["title"], edited["transcript"], edited["source"], edited["recorded_at"]),
            ("Standup notes", "Hello team. Let's ship the report by Friday.", "meeting", "2026-12-25T04:15:00+00:00"),
        )
        self.assertEqual((edited["language"], edited["duration_s"], edited["origin"]), ("", None, ""))
        self.assertEqual(edited["created_at"], first["created_at"])
        self.assertNotEqual(edited["updated_at"], first["updated_at"])
        rederived = store.edit(first["id"], title="")
        self.assertEqual(rederived["title"], "Hello team. Let's ship the report by Friday.")
        for call in (
            lambda: store.edit(first["id"]),
            lambda: store.edit(first["id"], unknown=1),
            lambda: store.edit(first["id"], source="bad/source"),
            lambda: store.edit(999, title="x"),
        ):
            with self.assertRaises(VoiceError):
                call()
        self.assertTrue(any("Standup" in format_memo(rederived) or "Hello team" in format_memo(rederived) for _ in [0]))

        self.assertTrue(store.delete(derived["id"]))
        self.assertFalse(store.delete(derived["id"]))
        self.assertFalse(store.delete(999))
        secret = store.add("SECRET-VOICE-MARKER-9481", now="2026-12-23T10:00:00Z")
        self.assertTrue(store.delete(secret["id"]))
        self.assertNotIn(b"SECRET-VOICE-MARKER-9481", app.paths.db_path.read_bytes())

        for raw in (
            {},
            {"title": "Missing transcript"},
            {"title": "Bad", "transcript": "ok", "duration_s": 0},
            {"title": "", "transcript": "ok"},
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(VoiceError):
                    normalize_voice_entry(raw, require_timestamps=True)


class VoiceSuggestionTests(VoiceCase):
    def test_suggestions_are_deterministic_and_save_nothing(self):
        app = self.open_app()
        transcript = "\n".join(
            [
                "Morning standup notes.",
                "I'll send the report by Friday.",
                "todo: call the bank tomorrow.",
                "remind: stretch @ 2030-01-01T09:00Z",
                "note: remember the milk",
                "event: Team meeting @ 2030-01-02 10:00-11:00 UTC",
                "expense: 450 NPR lunch on 2026-12-25",
                "expense: lunch without amount",
                "We need to review the budget by 2026-12-31.",
                "Please send the invoice by 2026-12-28.",
                "I'll send the report by Friday.",
                "nothing to do here",
            ]
        )
        memo = app.voice.add(transcript, source="meeting", recorded_at="2026-12-26T08:00:00Z")
        fixed_today = date(2026, 12, 26)
        fixed_now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        suggestions = extract_voice_suggestions(memo, today=fixed_today, now=fixed_now)
        self.assertEqual([s["index"] for s in suggestions], list(range(1, len(suggestions) + 1)))
        self.assertEqual([s["destination"] for s in suggestions],
                         ["todo", "todo", "reminder", "note", "event", "expense", "todo", "todo"])
        self.assertEqual([s["kind"] for s in suggestions],
                         ["commitment", "capture", "capture", "capture", "capture", "capture", "commitment", "commitment"])
        report, bank, remind, note, event, expense, budget, invoice = suggestions
        self.assertEqual(
            (report["task"], report["due_date"], report["direction"]),
            ("send the report", "2027-01-01", "sent"),
        )
        self.assertIn("send the report by Friday", report["quote"])
        self.assertEqual((bank["destination"], bank["fields"]["task"], bank["fields"]["due_date"]),
                         ("todo", "call the bank", "2026-12-27"))
        self.assertEqual(remind["fields"]["text"], "stretch")
        self.assertTrue(str(remind["fields"]["at"]).startswith("2030-01-01T09:00"))
        self.assertEqual(note["fields"]["text"], "remember the milk")
        self.assertEqual(event["fields"]["summary"], "Team meeting")
        self.assertTrue(event["fields"]["start"].startswith("2030-01-02T10:00"))
        self.assertEqual(
            (expense["fields"]["amount"], expense["fields"]["currency"], expense["fields"]["note"], expense["fields"]["spent_on"]),
            ("450", "NPR", "lunch", "2026-12-25"),
        )
        self.assertEqual((budget["task"], budget["due_date"], budget["direction"]),
                         ("review the budget", "2026-12-31", "sent"))
        self.assertEqual((invoice["task"], invoice["due_date"], invoice["direction"]),
                         ("send the invoice", "2026-12-28", "incoming"))
        self.assertIn("send the report by Friday", " ".join(s["quote"] for s in suggestions))
        self.assertTrue(any("#1 [todo] send the report — due 2027-01-01 (sent)" == suggestion_summary(s) for s in suggestions))
        self.assertTrue(any("#3 [reminder] stretch — at " in suggestion_summary(s) for s in suggestions))
        self.assertTrue(any("#6 [expense] NPR 450 lunch (2026-12-25)" == suggestion_summary(s) for s in suggestions))
        lines = suggestion_lines(suggestions)
        self.assertEqual(len(lines), len(suggestions) + 1)
        self.assertEqual(lines[-1], "Accept one with: sakura voice accept MEMO_ID INDEX")
        self.assertEqual(suggestion_lines([]), ["No action suggestions found in this transcript."])
        again = extract_voice_suggestions(memo, today=fixed_today, now=fixed_now)
        self.assertEqual(again, suggestions)

        quiet = app.voice.add("Just a quiet walk in the park.", recorded_at="2026-12-26T09:00:00Z")
        self.assertEqual(extract_voice_suggestions(quiet, today=fixed_today, now=fixed_now), [])

        self.assertEqual(app.commitments.list(), [])
        self.assertEqual(app.captures.list(state="all"), [])
        self.assertEqual(app.memory.list(), [])
        self.assertEqual(app.jobs.list(), [])
        self.assertEqual(app.calendar.list_events(), [])


class VoiceCapabilityTests(VoiceCase):
    def seed(self, app):
        app.voice.add(
            "I'll send the report by 2026-12-31.\nremind: stretch @ 2030-01-01T09:00Z",
            title="Standup",
            source="phone",
            recorded_at="2026-12-24T12:00:00Z",
        )
        app.voice.add(
            "Please call the bank by 2026-12-28.",
            title="Bank call",
            source="voice",
            recorded_at="2026-12-26T08:00:00Z",
        )
        app.voice.add(
            "I'll archive the old files by 2026-11-10.",
            title="Old memo",
            source="meeting",
            recorded_at="2026-11-01T12:00:00Z",
        )

    def test_verified_capabilities_and_instant_answers(self):
        app = self.open_app()
        self.seed(app)
        memos = build_voice_memos(app.voice, end_date=date(2026, 12, 26), days=7)
        self.assertEqual(
            (memos["on"], memos["from_date"], memos["to_date"], memos["days"], memos["limit"]),
            ("2026-12-26", "2026-12-20", "2026-12-26", 7, 20),
        )
        self.assertEqual((memos["count"], memos["returned"], memos["source"]), (2, 2, None))
        self.assertEqual([m["title"] for m in memos["memos"]], ["Bank call", "Standup"])
        self.assertEqual([m["suggestion_count"] for m in memos["memos"]], [1, 2])
        self.assertEqual(memos["memos"][0]["source"], "voice")
        self.assertIn("Please call the bank", memos["memos"][0]["preview"])
        filtered = build_voice_memos(
            app.voice, end_date=date(2026, 12, 26), days=7, source="PHONE", limit=1
        )
        self.assertEqual((filtered["source"], filtered["count"], filtered["returned"]), ("phone", 1, 1))
        limited = build_voice_memos(app.voice, end_date=date(2026, 12, 26), days=7, limit=1)
        self.assertEqual((limited["count"], limited["returned"]), (2, 1))
        empty = build_voice_memos(app.voice, end_date=date(2027, 1, 10), days=7)
        self.assertEqual((empty["count"], empty["returned"], empty["memos"]), (0, 0, []))
        self.assertIn("No voice memos in the 7 day(s) ending 2027-01-10", "\n".join(voice_memos_lines(empty)))
        lines = voice_memos_lines(memos)
        self.assertIn("Voice memos — last 7 day(s) ending 2026-12-26: 2 memo(s)", lines[0])
        self.assertTrue(any("Bank call" in line and "1 action suggestion(s)" in line for line in lines))

        actions = build_voice_actions(app.voice, end_date=date(2026, 12, 26), days=7)
        self.assertEqual(
            (actions["count"], actions["memos"], actions["memos_with_actions"], actions["returned"]),
            (3, 2, 2, 3),
        )
        self.assertEqual([a["memo_title"] for a in actions["actions"]], ["Bank call", "Standup", "Standup"])
        self.assertEqual([a["destination"] for a in actions["actions"]], ["todo", "todo", "reminder"])
        self.assertEqual(actions["actions"][1]["task"], "send the report")
        self.assertEqual(actions["actions"][1]["due_date"], "2026-12-31")
        action_filtered = build_voice_actions(
            app.voice, end_date=date(2026, 12, 26), days=7, source="phone", limit=1
        )
        self.assertEqual((action_filtered["count"], action_filtered["returned"]), (2, 1))
        empty_actions = build_voice_actions(app.voice, end_date=date(2027, 1, 10), days=7)
        self.assertEqual((empty_actions["count"], empty_actions["memos_with_actions"]), (0, 0))
        self.assertIn(
            "No voice action suggestions in the 7 day(s) ending 2027-01-10",
            "\n".join(voice_actions_lines(empty_actions)),
        )
        lines = voice_actions_lines(actions)
        self.assertIn(
            "Voice actions — last 7 day(s) ending 2026-12-26: 3 suggestion(s) in 2 memo(s)",
            lines[0],
        )
        self.assertEqual(lines[-1], "Accept one with: sakura voice accept MEMO_ID INDEX")
        for func, kwargs in (
            (build_voice_memos, {"days": 0}),
            (build_voice_memos, {"days": 366}),
            (build_voice_memos, {"days": True}),
            (build_voice_memos, {"limit": 0}),
            (build_voice_memos, {"limit": 201}),
            (build_voice_actions, {"days": 0}),
            (build_voice_actions, {"limit": 201}),
        ):
            with self.subTest(func=func.__name__, kwargs=kwargs):
                with self.assertRaises(VoiceError):
                    func(app.voice, end_date=date(2026, 12, 26), **kwargs)

        with mock.patch("sakura.voice.city_today", return_value=date(2026, 12, 26)):
            recent = answer_now(app, "what are my voice memos")
            self.assertIsNotNone(recent)
            self.assertEqual(recent.capability_id, "voice.memos")
            self.assertIn("Voice memos — last 7 day(s) ending 2026-12-26: 2 memo(s)", recent.answer)
            self.assertTrue(recent.result.verification["passed"])
            actions_answer = answer_now(app, "what actions are in my voice memos")
            self.assertIsNotNone(actions_answer)
            self.assertEqual(actions_answer.capability_id, "voice.actions")
            self.assertIn("Voice actions — last 7 day(s) ending 2026-12-26: 3 suggestion(s)", actions_answer.answer)
            self.assertTrue(actions_answer.result.verification["passed"])
            phone_notes = answer_now(app, "show my phone notes")
            self.assertIsNotNone(phone_notes)
            self.assertEqual(phone_notes.capability_id, "voice.memos")
            said_todo = answer_now(app, "what did I say I need to do")
            self.assertIsNotNone(said_todo)
            self.assertEqual(said_todo.capability_id, "voice.actions")

        for cap_id in ("voice.memos", "voice.actions"):
            cap = app.registry.get(cap_id)
            self.assertTrue(cap.model_local_only)
            self.assertTrue(cap.on_shelf)
            self.assertEqual(cap.risk, frozenset({"read"}))
        preview = app.executor.execute("voice.memos", {}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        result = app.executor.execute(
            "voice.memos", {"on": "2026-12-26", "days": 7}, actor="user", source="cli"
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual((result.output["count"], result.output["returned"]), (2, 2))
        actions_result = app.executor.execute(
            "voice.actions", {"on": "2026-12-26", "days": 7, "limit": 2}, actor="user", source="cli"
        )
        self.assertEqual(actions_result.status, "succeeded", actions_result.error)
        self.assertTrue(actions_result.verification["passed"])
        self.assertEqual(
            (actions_result.output["count"], actions_result.output["returned"]),
            (3, 2),
        )
        for cap_id, args in (
            ("voice.memos", {"on": "2026-02-30"}),
            ("voice.memos", {"days": 0}),
            ("voice.memos", {"limit": 201}),
            ("voice.actions", {"on": "2026-02-30"}),
            ("voice.actions", {"days": 366}),
        ):
            with self.subTest(cap_id=cap_id, args=args):
                bad = app.executor.execute(cap_id, args, actor="user", source="cli")
                self.assertNotEqual(bad.status, "succeeded")

        empty_root = self.tmp / "empty"
        (empty_root / "home").mkdir(parents=True)
        empty_app = self.open_app(empty_root)
        with mock.patch("sakura.voice.city_today", return_value=date(2026, 12, 26)):
            empty_answer = answer_now(empty_app, "what are my voice memos")
            self.assertIsNotNone(empty_answer)
            self.assertIn("No voice memos", empty_answer.answer)
            self.assertTrue(empty_answer.result.verification["passed"])
            empty_actions_answer = answer_now(empty_app, "what actions are in my voice memos")
            self.assertIsNotNone(empty_actions_answer)
            self.assertIn("No voice action suggestions", empty_actions_answer.answer)


class VoiceCliGatewayTests(VoiceCase):
    def test_cli_accept_gateway_and_v11_bundle(self):
        app = self.open_app()
        res = self.run_cli(
            "voice", "add",
            "I'll send the report by 2026-12-31.\nremind: stretch @ 2030-01-01T09:00Z\nnote: remember the milk",
            "--source", "phone", "--recorded-at", "2026-12-26", "--language", "en",
            "--duration", "45", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        first = json.loads(res.stdout)
        self.assertEqual(
            (first["id"], first["source"], first["recorded_at"], first["language"], first["duration_s"]),
            (1, "phone", "2026-12-26T00:00:00+00:00", "en", 45),
        )
        self.assertEqual([s["destination"] for s in first["suggestions"]], ["todo", "reminder", "note"])
        self.assertEqual(first["title"], "I'll send the report by 2026-12-31.")

        srt = (
            "1\n00:00:00,000 --> 00:00:02,000\nCall Priya tomorrow.\n\n"
            "2\n00:00:02,000 --> 00:00:04,000\n"
            "event: Team meeting @ 2030-01-02 10:00-11:00 UTC\n\n"
            "3\n00:00:04,000 --> 00:00:06,000\n"
            "expense: 450 NPR lunch on 2026-12-25\n"
        )
        srt_path = self.tmp / "phone-notes.srt"
        srt_path.write_text(srt, encoding="utf-8")
        res = self.run_cli(
            "voice", "import", str(srt_path), "--source", "phone",
            "--recorded-at", "2026-12-25", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        second = json.loads(res.stdout)
        self.assertEqual((second["id"], second["origin"], second["title"]),
                         (2, "phone-notes.srt", "Call Priya tomorrow."))
        self.assertIn("Team meeting", second["transcript"])
        self.assertEqual([s["destination"] for s in second["suggestions"]], ["event", "expense"])

        res = self.run_cli(
            "voice", "import", "-", "--source", "voice", "--recorded-at", "2026-12-19", "--json",
            input_text="I need to water the plants by 2026-12-31.\n",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        stdin_memo = json.loads(res.stdout)
        self.assertEqual((stdin_memo["id"], stdin_memo["origin"], stdin_memo["source"]), (3, "stdin", "voice"))
        self.assertEqual(stdin_memo["suggestions"][0]["task"], "water the plants")
        self.assertEqual(stdin_memo["suggestions"][0]["due_date"], "2026-12-31")

        res = self.run_cli("voice", "list", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        listed = json.loads(res.stdout)
        self.assertEqual([item["id"] for item in listed], [1, 2, 3])
        self.assertNotIn("transcript", listed[0])
        self.assertIn("Call Priya", listed[1]["preview"])
        res = self.run_cli("voice", "list")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("#1 [phone]", res.stdout)
        res = self.run_cli("voice", "list", "--source", "phone", "--json")
        self.assertEqual([item["id"] for item in json.loads(res.stdout)], [1, 2])

        res = self.run_cli("voice", "show", "1", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        shown = json.loads(res.stdout)
        self.assertEqual(shown["transcript"], first["transcript"])
        self.assertEqual(len(shown["suggestions"]), 3)
        res = self.run_cli("voice", "show", "1")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("transcript:", res.stdout)
        self.assertIn("remind: stretch", res.stdout)
        self.assertIn("action suggestions:", res.stdout)
        self.assertIn("Accept one with: sakura voice accept MEMO_ID INDEX", res.stdout)

        res = self.run_cli("voice", "extract", "2", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        extracted = json.loads(res.stdout)
        self.assertEqual((extracted["memo_id"], len(extracted["suggestions"])), (2, 2))
        res = self.run_cli("voice", "extract", "3")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Action suggestions for voice memo #3", res.stdout)
        self.assertIn("#1 [todo] water the plants — due 2026-12-31 (sent)", res.stdout)

        res = self.run_cli("voice", "edit", "3", "--title", "Phone notes", "--transcript",
                           "Call Priya tomorrow.\nnote: updated", "--language", "none", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        edited = json.loads(res.stdout)
        self.assertEqual((edited["title"], edited["language"], edited["transcript"]),
                         ("Phone notes", "", "Call Priya tomorrow.\nnote: updated"))
        self.assertEqual(self.run_cli("voice", "edit", "3").returncode, 1)
        self.assertEqual(self.run_cli("voice", "edit", "3", "--duration", "abc").returncode, 1)
        res = self.run_cli("voice", "edit", "3", "--duration", "none", "--origin", "none", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual((json.loads(res.stdout)["duration_s"], json.loads(res.stdout)["origin"]), (None, ""))
        self.assertEqual(self.run_cli("voice", "edit", "3", "--file", str(self.tmp / "missing.txt")).returncode, 1)

        for args in (
            ("voice", "add", "", "--json"),
            ("voice", "add", "hello", "--source", "bad/source", "--json"),
            ("voice", "add", "hello", "--duration", "0", "--json"),
            ("voice", "import", str(self.tmp / "missing.txt")),
            ("voice", "show", "999"),
            ("voice", "extract", "999"),
            ("voice", "accept", "1", "99"),
            ("voice", "delete", "999"),
            ("voice", "recent", "--on", "2026-02-30"),
            ("voice", "recent", "--days", "0"),
            ("voice", "actions", "--on", "2026-02-30"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1, bad.stdout)
                message = bad.stderr + bad.stdout
                self.assertTrue("error:" in message or "not found" in message, message)

        res = self.run_cli("voice", "accept", "1", "1", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        accepted = json.loads(res.stdout)
        self.assertEqual((accepted["kind"], accepted["destination"], accepted["created"]["task"], accepted["created"]["due_date"]),
                         ("commitment", "todo", "send the report", "2026-12-31"))
        self.assertEqual(accepted["created"]["source"], "voice:1")
        res = self.run_cli("voice", "accept", "1", "2", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        reminder = json.loads(res.stdout)
        self.assertEqual((reminder["kind"], reminder["destination"]), ("capture", "reminder"))
        self.assertEqual(reminder["capture"]["state"], "triaged")
        job = app.jobs.get(reminder["target_ref"])
        self.assertEqual(job["kind"], "reminder")
        self.assertIn("stretch", json.dumps(job))
        res = self.run_cli("voice", "accept", "1", "3", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        note = json.loads(res.stdout)
        self.assertEqual(note["destination"], "note")
        self.assertEqual(app.memory.get(int(note["target_ref"]))["content"], "remember the milk")
        self.assertEqual(app.captures.get(int(note["capture"]["id"]))["source"], "voice:1")

        res = self.run_cli("voice", "accept", "2", "1", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        event = json.loads(res.stdout)
        self.assertEqual(event["destination"], "event")
        event_row = app.calendar.get_event(event["target_ref"])
        self.assertEqual(event_row["summary"], "Team meeting")
        res = self.run_cli("voice", "accept", "2", "2", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        expense = json.loads(res.stdout)
        self.assertEqual(expense["destination"], "expense")
        expense_rows = app.captures.expenses()
        self.assertEqual((expense_rows[0]["amount"], expense_rows[0]["currency"], expense_rows[0]["note"]),
                         ("450", "NPR", "lunch"))

        res = self.run_cli("voice", "recent", "--on", "2026-12-26", "--days", "7", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        recent = json.loads(res.stdout)
        self.assertEqual(recent["status"], "succeeded")
        self.assertTrue(recent["verification"]["passed"])
        self.assertEqual(recent["output"]["count"], 2)
        res = self.run_cli("voice", "recent", "--on", "2026-12-26", "--days", "7", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (voice.memos)", res.stdout)
        self.assertIn("Voice memos — last 7 day(s) ending 2026-12-26: 2 memo(s)", res.stdout)
        self.assertIn("verification: passed", res.stdout)
        res = self.run_cli("voice", "actions", "--on", "2026-12-26", "--days", "7", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        actions = json.loads(res.stdout)
        self.assertTrue(actions["verification"]["passed"])
        self.assertEqual(actions["output"]["count"], 5)
        res = self.run_cli("voice", "actions", "--on", "2026-12-26", "--days", "7", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Voice actions — last 7 day(s) ending 2026-12-26: 5 suggestion(s) in 2 memo(s)", res.stdout)
        self.assertIn("verification: passed", res.stdout)

        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        with mock.patch("sakura.voice.city_today", return_value=date(2026, 12, 26)):
            self.assertTrue(gateway.handle_line("voice list 7"))
        text = "\n".join(said)
        self.assertIn("Voice memos — last 7 day(s)", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("voice show 1"))
        text = "\n".join(said)
        self.assertIn("transcript:", text)
        self.assertIn("remind: stretch", text)
        self.assertIn("action suggestions:", text)
        said.clear()
        with mock.patch("sakura.voice.city_today", return_value=date(2026, 12, 26)):
            self.assertTrue(gateway.handle_line("voice actions 7"))
        text = "\n".join(said)
        self.assertIn("Voice actions — last 7 day(s)", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("voice show 999"))
        self.assertIn("error:", "\n".join(said))
        said.clear()
        self.assertTrue(gateway.handle_line("voice nonsense"))
        self.assertIn("usage: voice", "\n".join(said))

        # Data bundle v11 round-trip, delete, restore, replace and v10 legacy.
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v12")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(len(bundle["voice_memos"]), 3)
        self.assertEqual(bundle["voice_memos"][0]["transcript"], first["transcript"])
        path = self.tmp / "bundle.json"
        res = self.run_cli("data", "export", "--out", str(path), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        exported = json.loads(res.stdout)
        self.assertEqual((exported["schema_version"], exported["voice_memos"]), ("sakura.data-export/v12", 3))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"]["voice_memos"], 3)
        live = app.data.verify_live()
        self.assertTrue(live["ok"], live)
        self.assertEqual(live["summary"]["voice_memos"], 3)
        deleted = app.data.delete("voice", apply=True)
        self.assertEqual((deleted["applied"], deleted["voice_memos"]), (True, 3))
        self.assertEqual(app.voice.list(), [])
        restored = app.data.restore_from(path, apply=True)
        self.assertEqual(restored["added"]["voice_memos"], 3)
        restored_by_title = {item["title"]: item for item in app.voice.list()}
        self.assertEqual(restored_by_title[first["title"]]["transcript"], first["transcript"])
        again = app.data.restore_from(path, apply=True)
        self.assertEqual(again["voice_memos"]["to_add"], 0)
        app.voice.add("Extra memo", recorded_at="2026-12-27T09:00:00Z")
        with self.assertRaises(DataError):
            app.data.restore_from(path, apply=True, replace=True)
        replaced = app.data.restore_from(path, apply=True, replace=True, confirm_replace=True)
        self.assertEqual(replaced["added"]["voice_memos"], 3)
        self.assertEqual(len(app.voice.list()), 3)
        self.assertEqual(replaced["added"]["commitments"], 1)
        self.assertEqual(replaced["added"]["memories"], 1)

        bad = app.data.export_data()
        bad["voice_memos"][0]["transcript"] = ""
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        duplicate = app.data.export_data()
        duplicate["voice_memos"].append(dict(duplicate["voice_memos"][0]))
        duplicate["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(duplicate)}
        duplicate_path = self.tmp / "duplicate.json"
        duplicate_path.write_text(json.dumps(duplicate), encoding="utf-8")
        duplicate_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(duplicate_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        legacy = {
            "schema_version": "sakura.data-export/v10",
            "exported_at": "2026-12-26T10:00:00+00:00",
            "memories": [],
            "conversations": [],
            "contacts": [],
            "drafts": [],
            "waiting": [],
            "commitments": [],
            "renewals": [],
            "mail": [],
            "captures": [],
            "expenses": [],
            "watched_folders": [],
            "watched_files": [],
            "watcher_events": [],
            "goals": [],
            "wellbeing": [],
        }
        legacy["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(legacy)}
        legacy_path = self.tmp / "v10.json"
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        legacy_path.chmod(0o600)
        self.assertTrue(app.data.verify_file(legacy_path)["ok"])
        result = app.data.restore_from(legacy_path, apply=True, replace=True, confirm_replace=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["added"]["voice_memos"], 0)
        self.assertEqual(result["added"]["wellbeing"], 0)

        res = self.run_cli("data", "verify", str(path), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["summary"]["voice_memos"], 3)
        res = self.run_cli("data", "verify", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["summary"]["voice_memos"], 0)


if __name__ == "__main__":
    unittest.main()
