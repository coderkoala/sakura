import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from sakura.recorder import (
    RecorderError,
    available_recorders,
    find_recorder,
    record_audio,
    recorder_argv,
)

REPO = Path(__file__).resolve().parents[1]

FAKE_RECORDER = """#!/bin/sh
log="${FAKE_REC_LOG:-}"
if [ -n "$log" ]; then
  : > "$log"
  for a in "$@"; do printf '%s\\n' "$a" >> "$log"; done
fi
for last in "$@"; do :; done
if [ "${FAKE_REC_NOWRITE:-0}" = "1" ]; then exit 0; fi
if [ "${FAKE_REC_EXIT:-0}" != "0" ]; then
  echo "${FAKE_REC_ERR:-recorder failed}" >&2
  exit "${FAKE_REC_EXIT}"
fi
printf 'RIFF-FAKE-AUDIO-MARKER' > "$last"
if [ "${FAKE_REC_SLEEP:-0}" = "1" ]; then /bin/sleep 5; fi
exit 0
"""


class _SpeechHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.requests.append(
            {"path": self.path, "headers": dict(self.headers), "body": body}
        )
        self.send_response(self.server.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.server.payload)))
        self.end_headers()
        self.wfile.write(self.server.payload)


class RecorderCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.fake_bin = self.tmp / "fake-bin"
        self.fake_bin.mkdir()
        self.rec_log = self.tmp / "recorder-argv.log"
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.sakura_home)
        self.env["SAKURA_CONFIG"] = str(self.sakura_home / "config.toml")
        self.env["TZ"] = "UTC"
        self.env["FAKE_REC_LOG"] = str(self.rec_log)
        self.addCleanup(self._tmp.cleanup)

    def add_fake_recorder(self, name):
        path = self.fake_bin / name
        path.write_text(FAKE_RECORDER, encoding="utf-8")
        path.chmod(0o755)
        return path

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

    def start_speech(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _SpeechHandler)
        server.requests = []
        server.status = 200
        server.payload = b'{"text": "ok"}'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.speech_server = server
        return server

    def write_speech_config(self, base_url):
        path = self.sakura_home / "config.toml"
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


class RecorderHelperTests(RecorderCase):
    def test_detection_argv_recording_timeout_and_errors(self):
        env_path = os.environ.get("PATH", "")
        with mock.patch.dict(os.environ, {"PATH": str(self.fake_bin)}):
            self.assertEqual(available_recorders(), [])
            self.assertIsNone(find_recorder())
            with self.assertRaises(RecorderError) as caught:
                record_audio(self.tmp / "none.wav", 1)
            self.assertIn("no microphone recorder found", str(caught.exception))
            for name in ("arecord", "parecord", "pw-record"):
                self.add_fake_recorder(name)
                self.assertEqual(find_recorder(), "pw-record" if name in ("arecord", "parecord", "pw-record") and (self.fake_bin / "pw-record").exists() else name)
            self.assertEqual(available_recorders(), ["pw-record", "parecord", "arecord"])
            self.assertEqual(find_recorder(), "pw-record")
            with self.assertRaises(RecorderError):
                record_audio(self.tmp / "bad.wav", 1, recorder="sox")
            for bad in (0, -1, True, 301):
                with self.subTest(bad=bad):
                    with self.assertRaises(RecorderError):
                        record_audio(self.tmp / "bad.wav", bad, recorder="pw-record")

            log_env = {"PATH": str(self.fake_bin), "FAKE_REC_LOG": str(self.rec_log)}
            with mock.patch.dict(os.environ, log_env):
                target = self.tmp / "pw.wav"
                result = record_audio(target, 1, recorder="pw-record")
                self.assertEqual(result["recorder"], "pw-record")
                self.assertEqual(result["bytes"], target.stat().st_size)
                self.assertEqual(target.read_bytes(), b"RIFF-FAKE-AUDIO-MARKER")
                self.assertEqual(
                    self.rec_log.read_text(encoding="utf-8").splitlines(),
                    ["--rate", "16000", "--channels", "1", str(target)],
                )
                self.assertEqual(
                    recorder_argv("parecord", target),
                    [str(self.fake_bin / "parecord"), "--rate=16000", "--channels=1", "--file-format=wav", str(target)],
                )
                self.assertEqual(
                    recorder_argv("arecord", target),
                    [str(self.fake_bin / "arecord"), "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", str(target)],
                )
                pare = self.tmp / "pare.wav"
                self.assertEqual(record_audio(pare, 1, recorder="parecord")["recorder"], "parecord")
                self.assertEqual(
                    self.rec_log.read_text(encoding="utf-8").splitlines(),
                    ["--rate=16000", "--channels=1", "--file-format=wav", str(pare)],
                )
                are = self.tmp / "are.wav"
                self.assertEqual(record_audio(are, 1, recorder="arecord")["recorder"], "arecord")
                self.assertEqual(
                    self.rec_log.read_text(encoding="utf-8").splitlines(),
                    ["-q", "-f", "S16_LE", "-r", "16000", "-c", "1", str(are)],
                )

                # A recorder that keeps running is stopped after the requested seconds.
                sleeper = self.tmp / "sleep.wav"
                started = time.monotonic()
                with mock.patch.dict(os.environ, {"FAKE_REC_SLEEP": "1"}):
                    result = record_audio(sleeper, 0.2, recorder="pw-record")
                elapsed = time.monotonic() - started
                self.assertEqual(result["recorder"], "pw-record")
                self.assertLess(elapsed, 3.0)
                self.assertEqual(sleeper.read_bytes(), b"RIFF-FAKE-AUDIO-MARKER")

                with mock.patch.dict(
                    os.environ, {"FAKE_REC_EXIT": "2", "FAKE_REC_ERR": "mic boom"}
                ):
                    with self.assertRaises(RecorderError) as caught:
                        record_audio(self.tmp / "fail.wav", 1, recorder="pw-record")
                    self.assertIn("wrote no audio", str(caught.exception))
                    self.assertIn("mic boom", str(caught.exception))
                    self.assertFalse((self.tmp / "fail.wav").exists())
                with mock.patch.dict(os.environ, {"FAKE_REC_NOWRITE": "1"}):
                    with self.assertRaises(RecorderError):
                        record_audio(self.tmp / "empty.wav", 1, recorder="pw-record")
        with mock.patch.dict(os.environ, {"PATH": env_path}):
            installed = [name for name in ("pw-record", "parecord", "arecord") if shutil.which(name)]
            self.assertEqual(available_recorders(), installed)


class VoiceRecordCliTests(RecorderCase):
    def test_cli_record_confirmation_out_modes_and_errors(self):
        self.add_fake_recorder("pw-record")
        cli_path = f"{self.fake_bin}:{os.environ.get('PATH', '')}"
        self.env["PATH"] = cli_path
        out_dir = self.tmp / "recordings"
        out = out_dir / "nested" / "memo.wav"

        cancelled = self.run_cli(
            "voice", "record", "--seconds", "1", "--out", str(out), "--json",
            input_text="n\n",
        )
        self.assertEqual(cancelled.returncode, 1)
        self.assertIn("Microphone recording: 1s with pw-record", cancelled.stderr)
        self.assertIn("Record from microphone? [y/N]", cancelled.stderr)
        self.assertIn("cancelled", cancelled.stderr)
        self.assertFalse(out.exists())
        self.assertFalse(self.rec_log.exists())

        recorded = self.run_cli(
            "voice", "record", "--seconds", "1", "--out", str(out), input_text="yes\n"
        )
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        self.assertIn(f"Recorded 1s to {out}", recorded.stdout)
        self.assertIn("with pw-record.", recorded.stdout)
        self.assertIn(f"Transcribe later with: sakura voice transcribe {out}", recorded.stdout)
        self.assertTrue(out.is_file())
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(out.parent.stat().st_mode), 0o700)
        self.assertEqual(out.read_bytes(), b"RIFF-FAKE-AUDIO-MARKER")
        argv = self.rec_log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(argv[:4], ["--rate", "16000", "--channels", "1"])
        self.assertTrue(argv[-1].endswith("recording.wav"))

        again = self.run_cli("voice", "record", "--seconds", "1", "--out", str(out), "--yes", "--json")
        self.assertEqual(again.returncode, 1)
        self.assertIn("output already exists", again.stderr)

        out2 = self.tmp / "json.wav"
        payload = json.loads(self.run_cli(
            "voice", "record", "--seconds", "1", "--out", str(out2), "--yes", "--json"
        ).stdout)
        self.assertEqual(payload["recorded_to"], str(out2))
        self.assertEqual(payload["recorder"], "pw-record")
        self.assertEqual(payload["seconds"], 1)
        self.assertEqual(payload["bytes"], len(b"RIFF-FAKE-AUDIO-MARKER"))

        for args, expected in (
            (("voice", "record", "--seconds", "1", "--out", str(self.home / ".ssh" / "x.wav"), "--yes"), "sensitive path"),
            (("voice", "record", "--seconds", "1", "--out", str(self.tmp / "x.mp3"), "--yes"), "must be saved as a .wav"),
            (("voice", "record", "--seconds", "0", "--out", str(self.tmp / "x.wav"), "--yes"), "between 1 and 300"),
            (("voice", "record", "--seconds", "301", "--out", str(self.tmp / "x.wav"), "--yes"), "between 1 and 300"),
            (("voice", "record", "--seconds", "1", "--yes"), "pass --out FILE or --transcribe"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
                self.assertIn(expected, bad.stderr)

        empty_path = self.tmp / "empty-bin"
        empty_path.mkdir()
        env = dict(self.env)
        env["PATH"] = str(empty_path)
        missing = self.run_cli(
            "voice", "record", "--seconds", "1", "--out", str(self.tmp / "missing.wav"), "--yes",
            env=env,
        )
        self.assertEqual(missing.returncode, 1)
        self.assertIn("no microphone recorder found", missing.stderr)

    def test_cli_record_transcribe_uses_local_speech_and_deletes_temp(self):
        self.add_fake_recorder("pw-record")
        self.env["PATH"] = f"{self.fake_bin}:{os.environ.get('PATH', '')}"
        subprocess_tmp = self.tmp / "tmp"
        subprocess_tmp.mkdir()
        self.env["TMPDIR"] = str(subprocess_tmp)
        server = self.start_speech()
        self.write_speech_config(f"http://127.0.0.1:{server.server_port}/v1")
        server.payload = json.dumps(
            {"text": "I'll send the report by 2026-12-31.\nremind: stretch @ 2030-01-01T09:00Z"}
        ).encode("utf-8")
        res = self.run_cli(
            "voice", "record", "--seconds", "1", "--transcribe", "--yes",
            "--source", "voice", "--title", "Mic memo", "--recorded-at", "2026-12-26",
            "--language", "en", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        memo = json.loads(res.stdout)
        self.assertEqual(
            (memo["id"], memo["title"], memo["source"], memo["origin"], memo["language"],
             memo["duration_s"], memo["recorded_at"]),
            (1, "Mic memo", "voice", "microphone", "en", 1, "2026-12-26T00:00:00+00:00"),
        )
        self.assertEqual(
            memo["transcript"],
            "I'll send the report by 2026-12-31.\nremind: stretch @ 2030-01-01T09:00Z",
        )
        self.assertEqual([s["destination"] for s in memo["suggestions"]], ["todo", "reminder"])
        self.assertNotIn("audio_saved_to", memo)
        self.assertEqual(list(subprocess_tmp.iterdir()), [])
        request = server.requests[-1]
        self.assertEqual(request["path"], "/v1/audio/transcriptions")
        body = request["body"]
        self.assertIn(b'name="model"\r\n\r\nwhisper-test', body)
        self.assertIn(b'name="language"\r\n\r\nen', body)
        self.assertIn(b'name="file"; filename="recording.wav"', body)
        self.assertIn(b"RIFF-FAKE-AUDIO-MARKER", body)
        db_bytes = (self.sakura_home / "sakura.db").read_bytes()
        self.assertNotIn(b"RIFF-FAKE-AUDIO-MARKER", db_bytes)

        saved = self.tmp / "saved.wav"
        server.payload = json.dumps({"text": "Saved mic transcript."}).encode("utf-8")
        res = self.run_cli(
            "voice", "record", "--seconds", "1", "--transcribe", "--out", str(saved),
            "--yes", "--recorded-at", "2026-12-26", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        second = json.loads(res.stdout)
        self.assertEqual((second["id"], second["transcript"], second["origin"]),
                         (2, "Saved mic transcript.", "microphone"))
        self.assertEqual(second["audio_saved_to"], str(saved))
        self.assertTrue(saved.is_file())
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)
        self.assertEqual(saved.read_bytes(), b"RIFF-FAKE-AUDIO-MARKER")
        self.assertEqual(list(subprocess_tmp.iterdir()), [])
        self.assertIn(b"RIFF-FAKE-AUDIO-MARKER", server.requests[-1]["body"])

        human_saved = self.tmp / "human.wav"
        server.payload = json.dumps({"text": "Human mic transcript."}).encode("utf-8")
        res = self.run_cli(
            "voice", "record", "--seconds", "1", "--transcribe", "--out", str(human_saved),
            "--yes", "--recorded-at", "2026-12-26",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Transcribed voice memo #3: Human mic transcript.", res.stdout)
        self.assertIn("(voice, 21 chars, 0 action suggestion(s), from microphone)", res.stdout)
        self.assertIn(f"Saved recording to {human_saved}.", res.stdout)

        # A transcription failure with --out keeps the explicit saved audio and stores no memo.
        server.status = 500
        server.payload = b'{"error":"speech boom"}'
        failed_out = self.tmp / "failed.wav"
        res = self.run_cli(
            "voice", "record", "--seconds", "1", "--transcribe", "--out", str(failed_out),
            "--yes", "--json",
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("HTTP 500", res.stderr)
        self.assertTrue(failed_out.is_file())
        self.assertEqual(json.loads(self.run_cli("voice", "list", "--json").stdout).__len__(), 3)
        self.assertEqual(list(subprocess_tmp.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
