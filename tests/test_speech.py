import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from support import make_config

from sakura.speech import (
    SpeechError,
    read_audio_file,
    speech_target,
    transcribe_audio,
)


class _SpeechHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.requests.append(
            {"path": self.path, "headers": dict(self.headers), "body": body}
        )
        delay = getattr(self.server, "delay", 0)
        if delay:
            import time

            time.sleep(delay)
        self.send_response(self.server.status)
        self.send_header("Content-Type", self.server.content_type)
        self.send_header("Content-Length", str(len(self.server.payload)))
        self.end_headers()
        try:
            self.wfile.write(self.server.payload)
        except (BrokenPipeError, ConnectionResetError):
            pass


class SpeechCase(unittest.TestCase):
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

    def start_server(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _SpeechHandler)
        server.requests = []
        server.status = 200
        server.content_type = "application/json"
        server.payload = b'{"text": "ok"}'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    def run_cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=env or self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )

    def write_config(self, base_url, path=None):
        path = path or (self.sakura_home / "config.toml")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"""[models.providers.speech-local]
type = "openai_compatible"
base_url = "{base_url}"
locality = "local"
timeout_s = 5.0

[models.catalog.speech-test]
provider = "speech-local"
model = "whisper-test"
context_length = 8192

[models.roles]
primary = "speech-test"
coding = "speech-test"
fast = "speech-test"
heavy = "speech-test"
embeddings = "speech-test"
vision = "speech-test"
speech = "speech-test"
""",
            encoding="utf-8",
        )
        path.chmod(0o600)
        return path

    def write_cloud_config(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"""[models.providers.speech-cloud]
type = "cloud_openai_compatible"
base_url = "https://example.invalid/v1"
locality = "cloud"
api_key_env = "EXAMPLE_SPEECH_KEY"
timeout_s = 5.0

[models.providers.speech-local]
type = "openai_compatible"
base_url = "{self.url}"
locality = "local"
timeout_s = 5.0

[models.catalog.speech-cloud-model]
provider = "speech-cloud"
model = "whisper-cloud"
context_length = 8192

[models.catalog.speech-local-model]
provider = "speech-local"
model = "whisper-test"
context_length = 8192

[models.roles]
primary = "speech-local-model"
coding = "speech-local-model"
fast = "speech-local-model"
heavy = "speech-local-model"
embeddings = "speech-local-model"
vision = "speech-local-model"
speech = "speech-cloud-model"
""",
            encoding="utf-8",
        )
        path.chmod(0o600)
        return path


REPO = Path(__file__).resolve().parents[1]


class SpeechTargetAndFileTests(SpeechCase):
    def test_target_resolution_refusals_and_audio_validation(self):
        config = make_config("http://127.0.0.1:8081/v1", model="whisper-test")
        target = speech_target(config)
        self.assertEqual(
            (target.provider_id, target.base_url, target.model, target.timeout_s, target.api_key_env),
            ("fake", "http://127.0.0.1:8081/v1", "whisper-test", 5.0, None),
        )
        with mock.patch.dict(config.roles, clear=False):
            config.roles.pop("speech")
            with self.assertRaises(SpeechError) as caught:
                speech_target(config)
            self.assertIn("no speech model role", str(caught.exception))
        with mock.patch.dict(config.roles, {"speech": ""}):
            with self.assertRaises(SpeechError):
                speech_target(config)
        with mock.patch.dict(config.roles, {"speech": "missing-catalog"}):
            with self.assertRaises(SpeechError) as caught:
                speech_target(config)
            self.assertIn("not usable", str(caught.exception))
        with self.assertRaises(SpeechError):
            speech_target(None)

        bad_local = replace(
            config,
            providers={
                **config.providers,
                "fake": replace(config.providers["fake"], base_url="http://10.0.0.5:8081/v1"),
            },
        )
        with self.assertRaises(SpeechError) as caught:
            speech_target(bad_local)
        self.assertIn("non-local", str(caught.exception))

        data = make_config("http://127.0.0.1:1/v1").to_dict()
        data["models"]["providers"]["speech-cloud"] = {
            "type": "cloud_openai_compatible",
            "base_url": "https://example.invalid/v1",
            "locality": "cloud",
            "api_key_env": "EXAMPLE_SPEECH_KEY",
        }
        data["models"]["catalog"]["speech-cloud-model"] = {
            "provider": "speech-cloud",
            "model": "whisper-cloud",
            "context_length": 8192,
        }
        data["models"]["roles"]["speech"] = "speech-cloud-model"
        from sakura.config import config_from_dict

        cloud = config_from_dict(data)
        with self.assertRaises(SpeechError) as caught:
            speech_target(cloud)
        self.assertIn("non-local", str(caught.exception))

        wav = self.tmp / "clip.wav"
        wav.write_bytes(b"RIFF-AUDIO")
        raw, name, content_type = read_audio_file(wav)
        self.assertEqual((raw, name, content_type), (b"RIFF-AUDIO", "clip.wav", "audio/wav"))
        mp3 = self.tmp / "memo.mp3"
        mp3.write_bytes(b"ID3-MP3")
        self.assertEqual(read_audio_file(mp3)[2], "audio/mpeg")
        m4a = self.tmp / "note.m4a"
        m4a.write_bytes(b"M4A")
        self.assertEqual(read_audio_file(m4a)[2], "audio/mp4")

        missing = self.tmp / "missing.wav"
        directory = self.tmp / "folder"
        directory.mkdir()
        text = self.tmp / "note.txt"
        text.write_text("not audio", encoding="utf-8")
        empty = self.tmp / "empty.wav"
        empty.write_bytes(b"")
        sensitive = self.home / ".ssh" / "call.wav"
        sensitive.parent.mkdir(parents=True)
        sensitive.write_bytes(b"RIFF-secret")
        for path in (missing, directory, text, empty, sensitive):
            with self.subTest(path=path.name):
                with self.assertRaises(SpeechError):
                    read_audio_file(path)
        big = self.tmp / "big.wav"
        big.write_bytes(b"123456")
        with mock.patch("sakura.speech.MAX_AUDIO_BYTES", 5):
            with self.assertRaises(SpeechError) as caught:
                read_audio_file(big)
            self.assertIn("exceeds", str(caught.exception))


class TranscribeAudioServerTests(SpeechCase):
    @mock.patch("sakura.nepali.hearing", lambda: None)  # what is installed here must not matter
    def test_transcribe_multipart_headers_and_error_paths(self):
        self.server = self.start_server()
        config = make_config(self.url, model="whisper-test")
        audio = self.tmp / "call.wav"
        audio_bytes = b"RIFF\x24\x00\x00\x00WAVEfmt AUDIO-MARKER-123\x00\xff"
        audio.write_bytes(audio_bytes)
        self.server.payload = json.dumps(
            {"text": "  Hello team. I'll send the report by 2026-12-31.  "}
        ).encode("utf-8")
        result = transcribe_audio(config, audio, language="en")
        self.assertEqual(
            result,
            {
                "text": "Hello team. I'll send the report by 2026-12-31.",
                "provider_id": "fake",
                "model": "whisper-test",
                "filename": "call.wav",
            },
        )
        self.assertEqual(len(self.server.requests), 1)
        request = self.server.requests[0]
        self.assertEqual(request["path"], "/v1/audio/transcriptions")
        headers = {key.lower(): value for key, value in request["headers"].items()}
        self.assertTrue(headers["content-type"].startswith("multipart/form-data; boundary="))
        self.assertNotIn("authorization", headers)
        body = request["body"]
        self.assertIn(b'name="model"\r\n\r\nwhisper-test', body)
        self.assertIn(b'name="response_format"\r\n\r\njson', body)
        self.assertIn(b'name="language"\r\n\r\nen', body)
        self.assertIn(b'name="file"; filename="call.wav"', body)
        self.assertIn(b"Content-Type: audio/wav", body)
        self.assertIn(audio_bytes, body)

        mp3 = self.tmp / "memo.mp3"
        mp3.write_bytes(b"ID3-MP3-DATA")
        self.server.payload = b'{"text": "Second transcript."}'
        second = transcribe_audio(config, mp3)
        self.assertEqual(second["text"], "Second transcript.")
        request = self.server.requests[-1]
        body = request["body"]
        self.assertNotIn(b'name="language"', body)
        self.assertIn(b'name="file"; filename="memo.mp3"', body)
        self.assertIn(b"Content-Type: audio/mpeg", body)
        self.assertIn(b"ID3-MP3-DATA", body)

        keyed_config = replace(
            config,
            providers={
                **config.providers,
                "fake": replace(config.providers["fake"], api_key_env="TEST_SPEECH_KEY"),
            },
        )
        with mock.patch.dict(os.environ, {"TEST_SPEECH_KEY": "speech-secret-123"}):
            transcribe_audio(keyed_config, audio)
        headers = {
            key.lower(): value
            for key, value in self.server.requests[-1]["headers"].items()
        }
        self.assertEqual(headers["authorization"], "Bearer speech-secret-123")

        for status, payload, expected in (
            (500, b'{"error":"boom"}', "HTTP 500"),
            (200, b"not json", "invalid JSON"),
            (200, b'{"text": ""}', "empty transcript"),
            (200, b'{"text": 123}', "missing a text transcript"),
            (200, b'{"result": "no text"}', "missing a text transcript"),
        ):
            self.server.status = status
            self.server.payload = payload
            with self.subTest(status=status, payload=payload):
                with self.assertRaises(SpeechError) as caught:
                    transcribe_audio(config, audio)
                self.assertIn(expected, str(caught.exception))
                if status == 500:
                    self.assertIn("boom", str(caught.exception))

        self.server.status = 200
        self.server.payload = b'{"text": "ok"}'
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        unreachable = make_config(f"http://127.0.0.1:{port}/v1", model="whisper-test")
        with self.assertRaises(SpeechError) as caught:
            transcribe_audio(unreachable, audio)
        self.assertIn("could not reach local speech server", str(caught.exception))

        before = len(self.server.requests)
        with self.assertRaises(SpeechError):
            transcribe_audio(unreachable, self.tmp / "missing.wav")
        self.assertEqual(len(self.server.requests), before)


class VoiceTranscribeCliTests(SpeechCase):
    def test_cli_transcribe_errors_and_bundle(self):
        self.server = self.start_server()
        self.write_config(self.url)
        audio = self.tmp / "call.wav"
        audio_bytes = b"RIFF\x00AUDIO-UNIQUE-BYTES-555"
        audio.write_bytes(audio_bytes)
        transcript = (
            "Morning team. I'll send the report by 2026-12-31.\n"
            "remind: stretch @ 2030-01-01T09:00Z"
        )
        self.server.payload = json.dumps({"text": transcript}).encode("utf-8")
        res = self.run_cli(
            "voice", "transcribe", str(audio), "--source", "phone", "--title", "Phone call",
            "--recorded-at", "2026-12-26", "--language", "en", "--duration", "12", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        first = json.loads(res.stdout)
        self.assertEqual(
            (first["id"], first["title"], first["source"], first["origin"], first["language"], first["duration_s"]),
            (1, "Phone call", "phone", "call.wav", "en", 12),
        )
        self.assertEqual(first["transcript"], transcript)
        self.assertEqual(first["recorded_at"], "2026-12-26T00:00:00+00:00")
        self.assertEqual([s["destination"] for s in first["suggestions"]], ["todo", "reminder"])
        self.assertEqual(first["suggestions"][0]["task"], "send the report")
        self.assertEqual(first["suggestions"][0]["due_date"], "2026-12-31")
        request = self.server.requests[-1]
        self.assertEqual(request["path"], "/v1/audio/transcriptions")
        headers = {key.lower(): value for key, value in request["headers"].items()}
        self.assertTrue(headers["content-type"].startswith("multipart/form-data; boundary="))
        body = request["body"]
        self.assertIn(b'name="model"\r\n\r\nwhisper-test', body)
        self.assertIn(b'name="language"\r\n\r\nen', body)
        self.assertIn(b'name="file"; filename="call.wav"', body)
        self.assertIn(audio_bytes, body)

        mp3 = self.tmp / "memo.mp3"
        mp3_bytes = b"ID3-MP3-UNIQUE-BYTES-666"
        mp3.write_bytes(mp3_bytes)
        self.server.payload = json.dumps(
            {"text": "I need to call the bank by 2026-12-31."}
        ).encode("utf-8")
        res = self.run_cli(
            "voice", "transcribe", str(mp3), "--recorded-at", "2026-12-26"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Transcribed voice memo #2: I need to call the bank by 2026-12-31.", res.stdout)
        self.assertIn("(voice, 38 chars, 1 action suggestion(s), from memo.mp3)", res.stdout)

        res = self.run_cli("voice", "show", "1", "--json")
        self.assertEqual(json.loads(res.stdout)["transcript"], transcript)
        recent = json.loads(self.run_cli(
            "voice", "recent", "--on", "2026-12-26", "--days", "7", "--json"
        ).stdout)
        self.assertEqual(recent["status"], "succeeded")
        self.assertTrue(recent["verification"]["passed"])
        self.assertEqual(recent["output"]["count"], 2)
        actions = json.loads(self.run_cli(
            "voice", "actions", "--on", "2026-12-26", "--days", "7", "--json"
        ).stdout)
        self.assertEqual(actions["output"]["count"], 3)
        self.assertTrue(actions["verification"]["passed"])

        db_path = self.sakura_home / "sakura.db"
        db_bytes = db_path.read_bytes()
        self.assertNotIn(b"AUDIO-UNIQUE-BYTES-555", db_bytes)
        self.assertNotIn(b"MP3-UNIQUE-BYTES-666", db_bytes)
        bundle_path = self.tmp / "bundle.json"
        exported = json.loads(self.run_cli(
            "data", "export", "--out", str(bundle_path), "--json"
        ).stdout)
        self.assertEqual((exported["schema_version"], exported["voice_memos"]),
                         ("sakura.data-export/v12", 2))
        verified = json.loads(self.run_cli(
            "data", "verify", str(bundle_path), "--json"
        ).stdout)
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["summary"]["voice_memos"], 2)

        text_file = self.tmp / "note.txt"
        text_file.write_text("text only", encoding="utf-8")
        empty_audio = self.tmp / "empty.wav"
        empty_audio.write_bytes(b"")
        sensitive = self.home / ".ssh" / "secret.wav"
        sensitive.parent.mkdir(parents=True)
        sensitive.write_bytes(b"RIFF-secret")
        missing = self.tmp / "missing.wav"
        self.server.status = 500
        self.server.payload = b'{"error":"server boom"}'
        self.server.content_type = "application/json"
        before_requests = len(self.server.requests)
        for args, expected in (
            (("voice", "transcribe", str(missing)), "could not read audio file"),
            (("voice", "transcribe", str(text_file)), "unsupported audio file type"),
            (("voice", "transcribe", str(empty_audio)), "audio file is empty"),
            (("voice", "transcribe", str(sensitive)), "sensitive path"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
                self.assertIn(expected, bad.stderr)
        bad = self.run_cli("voice", "transcribe", str(audio))
        self.assertEqual(bad.returncode, 1)
        self.assertIn("HTTP 500", bad.stderr)
        self.assertIn("server boom", bad.stderr)
        for payload, expected in (
            (b"not json", "invalid JSON"),
            (b'{"text": ""}', "empty transcript"),
            (b'{"text": 5}', "missing a text transcript"),
        ):
            self.server.status = 200
            self.server.payload = payload
            with self.subTest(payload=payload):
                bad = self.run_cli("voice", "transcribe", str(audio))
                self.assertEqual(bad.returncode, 1)
                self.assertIn(expected, bad.stderr)
        self.assertEqual(len(json.loads(self.run_cli("voice", "list", "--json").stdout)), 2)

        cloud_path = self.write_cloud_config(self.tmp / "cloud.toml")
        self.server.status = 200
        self.server.payload = json.dumps({"text": "should not be used"}).encode("utf-8")
        before_cloud = len(self.server.requests)
        cloud_env = dict(self.env)
        cloud_env["SAKURA_CONFIG"] = str(cloud_path)
        bad = self.run_cli(
            "voice", "transcribe", str(audio), "--json", env=cloud_env
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn("non-local", bad.stderr)
        self.assertEqual(len(self.server.requests), before_cloud)
        # Local provider still would have been called (proves the cloud refusal prevented a request).
        self.assertGreater(before_requests, 0)


if __name__ == "__main__":
    unittest.main()
