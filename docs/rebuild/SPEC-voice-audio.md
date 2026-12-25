# Optional local audio transcription for voice memos

Implemented 26 December 2026 as a follow-up to R38: **`sakura voice transcribe AUDIO`**
turns an explicit local audio file into a normal voice memo transcript through the
configured **local loopback speech role**. Audio is read into memory, sent only to a
loopback OpenAI-compatible `/audio/transcriptions` endpoint, and never copied or stored
by Sakura. Cloud or non-loopback speech providers are refused. No schema or bundle change
(stays migration 19 / data bundle v11); existing voice memos, suggestions, acceptance,
capabilities, instant answers and bundle handling are unchanged. Explicit local
microphone recording feeding this path was added in
[SPEC-voice-record.md](SPEC-voice-record.md).

## Speech role and target resolution (`src/sakura/speech.py`)

- Default config already declares `[models.roles] speech = "whisper-local"`, catalog
  `whisper-local` = provider `openai-local`, model `whisper.cpp`, and provider
  `openai-local` at `http://127.0.0.1:8081/v1` (`locality = "local"`,
  `timeout_s = 120`). The owner may point the speech role/catalog/provider at any local
  server on loopback.
- `speech_target(config)` resolves `config.roles["speech"]` -> catalog entry -> provider
  and refuses: missing config, unknown/empty speech role, unknown catalog entry or
  provider, and any provider whose `locality != "local"` or whose `base_url` is not
  loopback (`is_loopback_url`). No `--provider` override exists, so audio can never be
  sent to an explicit cloud provider either.
- Target fields: `provider_id`, `base_url` (without trailing slash), `model`,
  `timeout_s`, optional `api_key_env`. If `api_key_env` is set and that environment
  variable exists, an `Authorization: Bearer ...` header is sent to the loopback server;
  keys and URLs are never printed in errors (error details are redacted).

## Audio file validation and request

- `read_audio_file(path)`: explicit path; refuses sensitive paths (`~/.ssh`, `.age`,
  `.pass`, etc. via `is_sensitive_path`), missing paths, directories, empty files, files
  over **25 MB** (`MAX_AUDIO_BYTES`) and unsupported extensions. Supported MIME types:
  `.wav`/`.wave` audio/wav, `.mp3` audio/mpeg, `.m4a`/`.mp4` audio/mp4, `.ogg`/`.oga`/
  `.opus` audio/ogg, `.flac` audio/flac, `.webm` audio/webm, `.aac` audio/aac, `.wma`
  audio/x-ms-wma, `.amr` audio/amr, `.3gp` audio/3gpp. Bytes are returned in memory.
- `transcribe_audio(config, path, language="")` builds a multipart/form-data POST to
  `<base_url>/audio/transcriptions` with fields `model` (catalog model), `response_format`
  = `json`, optional `language`, and `file` (sanitized basename, MIME type, raw audio
  bytes) using a random boundary that does not appear in the audio. Requests use
  `open_url` (loopback ignores proxy env and refuses redirects) with the provider's
  `timeout_s`; response size is capped at 4 MiB. HTTP errors, unreachable servers
  (`could not reach local speech server at URL`), invalid JSON, non-object/missing `text`,
  non-string text and empty transcripts fail closed with `SpeechError`. Returned text is
  trimmed and stored through the ordinary `VoiceStore.add` pipeline (same validation,
  cleaning, title derivation, origin basename default and action suggestions).
- Audio bytes are never written to disk by Sakura, stored in SQLite, copied into backups
  or logged. Only the resulting transcript and normal memo metadata remain. There is no
  microphone recording, auto-start, download, model installation or retry to another
  provider.

## CLI

```text
sakura voice transcribe AUDIO [--title T] [--source S] [--recorded-at WHEN]
  [--language L] [--duration SECONDS] [--origin O] [--json]
```

- `--language` is sent as the speech language hint and recorded in memo metadata;
  `--duration` records recording length (not detected); `--origin` defaults to the audio
  file basename; `--recorded-at` accepts ISO/`YYYY-MM-DD`/`today`/`yesterday` (default
  now).
- JSON returns the saved memo plus deterministic `suggestions`; human output:
  `Transcribed voice memo #ID: TITLE (source, N chars, M suggestion(s), from FILE)`.
- Errors print `error: ...` and exit 1 without saving a memo or fallback provider.
  `sakura voice list|show|extract|accept|recent|actions` and instant voice answers work
  on transcribed memos exactly as on imported transcripts; acceptance remains explicit.
- Gateway remains read-only; its voice help line now mentions CLI `transcribe`.
- `sakura models status` already reports the speech role/provider reachability; no new
  status command or privacy status change was needed.

## Tests and live smoke

`tests/test_speech.py` adds **3 tests**:

- `test_target_resolution_refusals_and_audio_validation`: default speech target
  resolution; missing/empty/unknown speech role refusals; non-loopback local provider and
  cloud speech provider refusals; MIME types for wav/mp3/m4a; missing/directory/text/empty/
  sensitive/oversize file errors.
- `test_transcribe_multipart_headers_and_error_paths`: controlled loopback HTTP server
  verifies `/v1/audio/transcriptions`, multipart model/response_format/language/file
  fields, filename/MIME/audio bytes, absent language field, optional Bearer header from
  api_key_env, trimmed result; HTTP 500 detail, invalid JSON, missing/non-string/empty
  text, unreachable server, and file validation before any request.
- `test_cli_transcribe_errors_and_bundle`: CLI transcribe JSON + human output, memo
  fields/suggestions, server request contents, no audio markers in SQLite, verified
  recent/actions, v11 export/verify with `voice_memos=2`, CLI error paths (missing,
  unsupported, empty, sensitive, HTTP 500, invalid JSON, empty transcript) leaving memo
  count unchanged, and cloud speech config refused before any HTTP request.

Live throwaway-home smoke (`/tmp/opencode/run_voice_audio_smoke.py`; temp HOME/
`SAKURA_HOME`, `TZ=Asia/Kathmandu`, controlled loopback HTTP speech server, no model;
removed afterward) on 26 December 2026:

```text
live: TZ=Asia/Kathmandu, speech provider at http://127.0.0.1:<port>/v1
voice transcribe call.wav --source phone --title "Phone call" --recorded-at 2026-12-26
  --language en --duration 12 --json
  -> memo #1 phone origin call.wav language en 12s, transcript 2 lines
  ("Morning team. I'll send the report by 2026-12-31." / "remind: stretch @ 2030-01-01T09:00Z")
  suggestions [todo send the report due 2026-12-31, reminder stretch]
  server got /v1/audio/transcriptions with model whisper-test, language en,
  file call.wav audio/wav, exact audio bytes
voice transcribe memo.mp3 --recorded-at 2026-12-26 (human)
  -> "Transcribed voice memo #2: I need to call the bank by 2026-12-31.
      (voice, 38 chars, 1 action suggestion(s), from memo.mp3)"
  server got file memo.mp3 audio/mpeg, no language field
audio markers absent from SQLite DB: True/True
voice recent --on 2026-12-26 --days 7 -> verified count 2
voice actions --on 2026-12-26 --days 7 -> verified count 3
instant "what are my voice memos" -> Voice memos — last 7 day(s) ending 2026-12-26: 2 memo(s)
accept 1 1 -> commitment send the report due 2026-12-31 source voice:1; accept 1 2 -> reminder job (stretch)
error paths: missing audio, .txt unsupported, empty wav, ~/.ssh/secret.wav sensitive,
  cloud speech role refused (zero requests to local server), HTTP 500 + server boom,
  invalid JSON, empty transcript -> all exit 1; memo count stays 2
data export v11 -> voice_memos=2 commitments=1 captures=1; verify FILE/live ok 2;
  delete --scope voice -> 2; restore -> added 2; transcripts intact
server stopped, temp home removed; smoke_cleanup=ok
```

## Owner setup (optional)

No speech server is installed, started, downloaded or configured by this slice or by
Sakura automatically. Audio transcription is optional; `sakura voice add|import` and all
other features work without it. To use it, run any local OpenAI-compatible speech server
(the model role in the default config is `whisper-local`/`whisper.cpp` on loopback
`127.0.0.1:8081`, e.g. a whisper.cpp server with its `/audio/transcriptions` endpoint),
or point `[models.roles] speech` / catalog / provider at another local loopback server,
then run `sakura models status` and `sakura voice transcribe FILE`. Installing a speech
server/model and enabling it as a service remains owner-only setup.

## Not in this slice

No microphone recording (added in [SPEC-voice-record.md](SPEC-voice-record.md)), no
built-in transcription engine/model download, no automatic
speech server installation or service management, no cloud speech providers, no
background audio watching, no audio storage/copying, no speaker diarization, no
translation, no automatic acceptance of suggestions, no new capabilities/schema/bundle
version, and no changes to owner real-home services/config.
