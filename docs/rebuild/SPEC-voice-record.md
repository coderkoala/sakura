# Explicit local microphone voice-memo recording

Implemented 26 December 2026 as a follow-up to R38/R39: **`sakura voice record`** records
a bounded voice memo from the local microphone through an installed recorder
(`pw-record`, `parecord` or `arecord`) with an explicit preview/confirmation, saves the
WAV only when the owner passes `--out`, and optionally transcribes locally through the
configured loopback speech role and stores the transcript as an ordinary voice memo.
No schema or bundle change (stays migration 19 / data bundle v11); no model capability is
added, so a model cannot start the microphone.

## Recorder adapter (`src/sakura/recorder.py`)

- Recorder detection order: `pw-record`, then `parecord`, then `arecord`
  (`available_recorders()`/`find_recorder()`). If none is installed, the command fails
  clearly (`no microphone recorder found; install one of: pw-record, parecord, arecord`)
  before asking to record.
- Fixed argv, no shell:
  - `pw-record --rate 16000 --channels 1 TARGET`
  - `parecord --rate=16000 --channels=1 --file-format=wav TARGET`
  - `arecord -q -f S16_LE -r 16000 -c 1 TARGET`
- `record_audio(target, seconds, recorder=None)` accepts 0 < seconds <= 300, starts the
  recorder with stderr captured to an anonymous temp file (no deadlock), waits up to
  `seconds`; if still running it sends terminate, waits up to 3 s, then kills. Early
  clean exit is accepted if a non-empty file was written. Missing/empty output or a
  non-zero early failure raises `RecorderError` with recorder stderr detail. Returns
  `{recorder, seconds, bytes, path}`. No microphone audio is stored in SQLite or logs.

## CLI and privacy boundaries

```text
sakura voice record --seconds N (1-300) [--out FILE.wav] [--transcribe] [--yes]
  [--title T] [--source S] [--recorded-at WHEN] [--language L] [--duration S]
  [--origin O] [--json]
```

- At least one of `--out` or `--transcribe` is required before recording starts; other
  refusal paths (missing recorder, sensitive `--out` path, non-`.wav` output, existing
  output file, bad seconds) exit 1 without starting the recorder.
- Without `--yes`, Sakura prints a preview to stderr (`Microphone recording: Ns with
  RECORDER, ..., save WAV to ...` or `temporary WAV deleted after transcription`) and
  asks `Record from microphone? [y/N]` on stdin. Anything other than `y`/`yes`
  (including EOF) cancels with exit 1 and starts no recorder. `--yes` is the explicit
  non-interactive confirmation for scripts/owner use.
- Recording goes into a fresh `0700` `sakura-voice-*` temp directory
  (`recording.wav`); the directory is always removed in `finally`, including errors.
- `--out FILE.wav` (`.wav`/`.wave` only) must not be sensitive (`is_sensitive_path`) and
  must not already exist. On success the recording is copied into a `0600` temp file in
  the target folder (new parent folders created `0700`), atomically replaced and chmod
  `0600`; the file is kept. Existing targets are never overwritten.
- `--transcribe` uses the existing local loopback speech role
  (`speech.transcribe_audio`, SPEC-voice-audio.md) on the saved or temporary WAV; cloud
  or non-loopback speech providers remain refused. On success the transcript is stored
  via `VoiceStore.add` with `origin` default `microphone`, `duration_s` = `--duration`
  or `--seconds`, `--language` sent as a hint and recorded, and normal deterministic
  action suggestions. `--out` plus `--transcribe` keeps the audio and stores the memo
  (JSON adds `audio_saved_to`); without `--out` the temporary audio is deleted.
- If transcription fails, the command exits 1 and stores no memo; an explicit `--out`
  recording is kept, while a temp-only recording is deleted.
- Output: `--out` only prints/JSON-returns `recorded_to`, `seconds`, `recorder`, `bytes`
  and a transcribe-later hint; `--transcribe` prints/JSON-returns the memo + suggestions
  (+ saved path when `--out`). Existing `voice list/show/edit/extract/accept/delete/
  recent/actions`, instant answers, gateway read-only commands and data bundle v11
  handle recorded memos unchanged.

## Tests and live smoke

`tests/test_recorder.py` adds **3 tests**:

- `test_detection_argv_recording_timeout_and_errors`: fake recorder scripts in a
  controlled PATH verify detection order and missing-recorder error, fixed argv for
  pw-record/parecord/arecord, marker/bytes result, early clean exit, terminate-after-
  duration stop within a bound, non-zero exit with stderr detail, recorder writing
  nothing, invalid recorder/durations.
- `test_cli_record_confirmation_out_modes_and_errors`: cancellation preview/no recorder
  start, confirmed recording to nested `--out` with human output/hint, `0600` file and
  `0700` parent, argv log, existing-output refusal, JSON payload, sensitive/non-WAV/
  bad-duration/no-target/missing-recorder errors.
- `test_cli_record_transcribe_uses_local_speech_and_deletes_temp`: fake recorder + loopback
  HTTP speech server + `TMPDIR`: record+transcribe JSON creates memo (origin microphone,
  duration 1, language en, suggestions), multipart file/bytes received, temp dir empty,
  audio marker absent from SQLite; record+save+transcribe keeps `0600` WAV and adds
  `audio_saved_to`; human output; HTTP 500 keeps explicit saved audio, stores no memo and
  leaves no temp file.

Live throwaway-home smoke (`/tmp/opencode/run_record_smoke.py`; temp HOME/`SAKURA_HOME`/
`TMPDIR`, `TZ=Asia/Kathmandu`, controlled fake `pw-record`/`parecord`/`arecord` scripts in
a controlled PATH and a controlled loopback HTTP speech server; **no owner microphone was
recorded**; removed afterward) on 26 December 2026:

```text
cancelled preview: Microphone recording: 1s with pw-record, no transcription, save WAV to
  .../recordings/nested/memo.wav; stdin n -> cancelled, no recorder log/no file
recorded human (stdin yes):
  Recorded 1s to .../memo.wav (30 bytes) with pw-record.
  Transcribe later with: sakura voice transcribe .../memo.wav
  file 0600 marker bytes, parent 0700, fake argv [--rate,16000,--channels,1,.../recording.wav]
record+transcribe --json -> memo #1 phone origin microphone duration 1 language en,
  transcript 2 lines, suggestions todo + reminder, temp TMPDIR empty, server received
  /v1/audio/transcriptions multipart model whisper-test/language en/recording.wav/marker,
  marker absent from SQLite, no audio_saved_to
record+transcribe --out saved-mic.wav --json -> memo #2 transcript, audio_saved_to path,
  saved file 0600 marker, TMPDIR empty
speech HTTP 500 with --out kept-on-error.wav -> exit 1, error detail, saved audio kept,
  TMPDIR empty, memo list still 2
voice recent verified count 2; voice actions verified count 3; instant voice memos answer;
  accept 1 1 -> commitment send the report due 2026-12-31 source voice:1
v11 export voice_memos=2 and verify ok
error paths: existing out refused, missing recorder refused, sensitive path, .mp3 output,
  seconds 0/301, no --out/--transcribe -> exit 1 with clear errors
temp home/TMPDIR/server cleaned; smoke_cleanup=ok
```

## Owner / environment notes

- Actual microphone capture requires a running desktop audio stack and one of the supported
  recorders (`pw-record`, `parecord`, `arecord`); `pw-record`, `parecord` and `arecord`
  are installed on this machine. Sakura never records automatically or exposes recording
  to the model; every recording requires an explicit CLI command and confirmation (or
  `--yes`). Live smoke used a controlled fake recorder so no owner audio was captured;
  real microphone audio remains an owner test.
- Optional transcription needs a local loopback speech server as documented in
  SPEC-voice-audio.md; recording to `--out` works without it.

## Not in this slice

No continuous/background recording, no wake word, no model/agent capability for the
microphone, no automatic transcription server install/start/download, no audio editing or
format conversion (WAV only), no overwriting existing files, no cloud speech, no phone
sync, and no schema/bundle/capability-count change.
