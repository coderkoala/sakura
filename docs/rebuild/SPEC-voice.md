# Explicit local voice and phone transcripts

Implemented 26 December 2026 as the next personal-assistant slice: **explicit local
voice/phone memo transcripts** with deterministic **action suggestions** and a verified
read-only action view. Transcripts are supplied as text (typed, a UTF-8 text/SRT/VTT file
or stdin). Sakura does not record audio, does not transcribe audio, stores no audio file
and makes no network call in this slice. Action suggestions are pure deterministic rules;
nothing is created in commitments, captures, jobs, memory or the calendar until the owner
runs `sakura voice accept`. Optional audio transcription through the configured loopback
speech role was added as the follow-up slice in
[SPEC-voice-audio.md](SPEC-voice-audio.md), and explicit microphone recording in
[SPEC-voice-record.md](SPEC-voice-record.md).

## Data model (SQLite migration 19)

`voice_memos`:

- `id`, `title` (one line, required, <=200 chars; derived from the first line when not
  given, up to 80 chars with `...`), `source` (normalized lowercase label such as `voice`,
  `phone` or `meeting`; <=80; letters, digits, spaces, `_`, `-`, `.`), `recorded_at` (UTC
  ISO timestamp; accepts ISO-8601 or `YYYY-MM-DD` -> midnight UTC, default now),
  `language` (optional <=40), `duration_s` (optional integer 1–86400), `origin` (optional
  origin label <=300, e.g. the imported file basename or `stdin`), `transcript` (required
  local text, <=120000 chars, newlines/tabs allowed, control characters rejected),
  `created_at`, `updated_at`.
- `VoiceStore`: `add`, `import_file`, `get`/`resolve`, `list` (newest by `recorded_at`
  then id; optional `source`, limit 1–5000), `edit` (title, transcript, source,
  recorded-at, language, duration, origin; clearing optional values, empty title
  re-derives from the transcript; preserves `created_at`), `delete` (missing returns
  false; secure `secure_delete` + `VACUUM`), `export_data`.
- No duplicate-date constraint: multiple memos can share a date or time.

### Transcript input and caption cleaning

- Inline text (CLI `voice add`), `-` stdin, or `voice import FILE`.
- `clean_transcript_input` normalizes line endings/BOM, rejects control characters and
  enforces length. Plain text collapses runs of blank lines to one and trims trailing
  spaces. SRT/VTT captions (by `.srt`/`.vtt`/`.webvtt` suffix or when timing lines are
  present) strip `WEBVTT`, `NOTE`/`STYLE`/`REGION` blocks, cue indexes, timing lines,
  `<...>` tags, `{\an8}`-style tags and HTML entities; consecutive duplicate/rolling
  caption lines are skipped; normal cues are joined into paragraphs, while cues that begin
  with an explicit capture prefix (`todo:`, `remind:`, `note:`, `event:`, `expense:`) get
  their own line so deterministic action parsing still sees them.
- `read_transcript_file` refuses sensitive paths (`~/.ssh`, `.age`/`.pass`, etc.), missing
  paths, directories, files over 2,000,000 bytes, NUL/binary files (including audio) and
  invalid UTF-8. `origin` defaults to the file basename; `import -` records `origin=stdin`.

## Deterministic action suggestions

`extract_voice_suggestions(memo, today=None, now=None)` scans transcript lines in order:

- Lines starting with an explicit capture prefix are parsed with the existing
  `captures.parse_capture` rules (todo with deadline, reminder with `@ WHEN`, note, event
  with start/end/timezone, expense with amount/currency/note/date). Unparseable explicit
  lines (for example an expense without an amount) are skipped; the transcript is kept.
- Other lines are run through `commitments.extract_commitments` (obligation phrases with
  resolved deadlines, auto direction, no auto-save).
- Exact duplicate suggestions (same task/deadline/direction or same capture line) are
  dropped. Suggestions receive stable 1-based `index` values and carry `kind`
  (`commitment`/`capture`), `destination`, `task`/`text`/`fields`/`due_date`/`due_text`/
  `direction`, `quote` (<=400 chars) where present. Nothing is written.
- For verified capabilities, suggestions are computed with the report date (`on`, default
  today) as base date and local noon on that date as the reference time, so repeated runs
  and verification are deterministic. CLI `show`/`extract`/`accept` use the actual local
  current time.
- Human summaries: `#N [destination] task/text — due ...`, `— at ...`, `— start ...`,
  `NPR 450 lunch (2026-12-25)`; empty guidance; accept hint line.

### Explicit accept

`sakura voice accept MEMO_ID INDEX` accepts exactly one suggestion:

- **commitment** suggestion -> new commitment via `CommitmentStore.add` with `task`,
  `due_date`/`due_text`, `text=quote`, `direction`, `source="voice:MEMO_ID"`.
- **capture** suggestion -> capture inbox row with `source="voice:MEMO_ID"` immediately
  routed to its destination (todo -> commitment, reminder -> local job/reminder, note ->
  explicit user memory, event -> local ICS calendar, expense -> local expense record);
  the capture row ends `triaged` with `destination`, normalized fields and `target_ref`.
  If routing fails, the capture remains in the inbox and the command exits 1.
- Acceptance is explicit; the suggestions remain listed and accepting the same index
  again creates another item. Deleting a memo does not delete already created items.

## CLI and gateway

```text
sakura voice add TEXT... [--title T] [--source S] [--recorded-at WHEN] [--language L]
  [--duration SECONDS] [--origin O] [--json]
sakura voice import FILE|- [same metadata flags] [--json]
sakura voice list [--source S] [--limit N] [--json]
sakura voice show ID [--json]
sakura voice edit ID [--title T] [--transcript TEXT|--file FILE] [--source S]
  [--recorded-at WHEN] [--language L|none] [--duration N|none] [--origin O|none] [--json]
sakura voice extract ID [--json]
sakura voice accept ID INDEX [--json]
sakura voice delete ID [--json]
sakura voice recent [--days N] [--on DATE] [--source S] [--limit N] [--json]
sakura voice actions [--days N] [--on DATE] [--source S] [--limit N] [--json]
```

- `add`/`import` store only the memo and print its suggestion count (JSON includes the
  full memo plus `suggestions`). `list` returns summaries with a 200-char preview (no full
  transcript); `show` prints/writes the full transcript plus suggestions; `extract` is
  read-only suggestions.
- `recent` and `actions` execute `voice.memos` / `voice.actions` through the executor
  with provenance, audit and verification; exit 0 succeeded/preview, 1 otherwise.
- Gateway read-only: `voice [list [DAYS]|show ID|actions [DAYS]]` (default 7-day window),
  registered in the command table and help; `show` prints the transcript and suggestions.

## Read-only verified capabilities

Both capabilities are read-only, local-only, on the shelf, with read-only previews and a
`limit` 1–200 guard; `days` is 1–365 (default 7) and windows are local dates ending on
`on` (default today). Both re-run with the recorded `to_date`/`days`/`source`/`limit` and
fail verification if the payload changed.

- **`voice.memos {days?, on?, source?, limit?}`** (default limit 20): `on`, `from_date`,
  `to_date`, `days`, `source`, `limit`, `count` (memos in window), `returned`, and `memos`
  summaries (`id`, `title`, `source`, `recorded_at`, `language`, `duration_s`, `origin`,
  `chars`, `preview`, `suggestion_count`, timestamps). Human `voice_memos_lines`: `Voice
  memos — last N day(s) ending DATE: count memo(s)` plus id/source/recorded/title/chars/
  suggestion-count lines and previews; empty guidance.
- **`voice.actions {days?, on?, source?, limit?}`** (default limit 20): `on`, `from_date`,
  `to_date`, `days`, `source`, `limit`, `count` (all suggestions in window), `memos`,
  `memos_with_actions`, `returned`, and `actions` (memo id/title/source/recorded plus each
  suggestion with its memo-local index). Human `voice_actions_lines`: `Voice actions —
  last N day(s) ending DATE: count suggestion(s) in M memo(s)` plus one line per action
  and the accept hint.
- Instant examples: `what are my voice memos`, `show my voice memos`,
  `recent voice memos`, `what are my voice notes`, `show my phone notes`,
  `voice memo summary`; `what actions are in my voice memos`,
  `action items from my voice memos`, `action items from my voice notes`,
  `what are the actions in my voice notes`, `todos from my voice memos`,
  `what did I say I need to do`.

## Data lifecycle (bundle v11, migration 19)

- `data export` is now `sakura.data-export/v11`, adding `voice_memos` (memos with title,
  source, recorded_at, language, duration_s, origin, transcript, timestamps); v1–v10
  bundles remain accepted (missing `voice_memos` is empty). Duplicate
  `(source, recorded_at, transcript)` rows and invalid rows are rejected atomically.
- Merge skips existing memos by that key; replace requires `--confirm-replace` and
  deletes/reinserts atomically. `data delete --scope voice|all` previews by default and
  secure-deletes with vacuum. Live verification validates voice rows (`voice_invalid` on
  failure) and reports `voice_memos`; file verification reports its count. Existing schema
  version assertions were updated from v10 to v11 and the migration-set assertion to
  1..19.
- No schema/export change to other stores.

## Tests and live smoke

`tests/test_voice.py` adds **4 tests**:

- `test_store_add_import_captions_edit_validation_and_secure_delete`: add/defaults/derived
  title/validation, source normalization, list ordering/source/limit, resolve/get errors,
  SRT/VTT cleaning and duplicate caption lines, plain text, file import and error paths
  (missing/dir/binary/invalid UTF-8/oversize/sensitive), edit/clear/re-derive, delete and
  secure vacuum marker removal, stored-entry validation.
- `test_suggestions_are_deterministic_and_save_nothing`: mixed sentence obligations
  (sent/incoming deadlines), explicit todo/reminder/note/event/expense lines, malformed
  explicit line skipped, duplicate line deduped, stable indices/kinds/destinations,
  summary lines and accept hint, quiet transcript, deterministic rerun and zero side
  effects in commitments/captures/memory/jobs/calendar.
- `test_verified_capabilities_and_instant_answers`: memos window/filter/limit/empty and
  validation, actions window/limit/count/memos_with_actions and lines/empty, instant
  examples, local-only/read-only shelf metadata, preview and verified executor runs,
  invalid on/days/limit paths, empty-home guidance.
- `test_cli_accept_gateway_and_v11_bundle`: CLI add/import SRT/stdin/list/show/extract/
  edit/delete/error paths and verified recent/actions human+JSON, explicit accepts into
  commitments/reminders/notes/events/expenses, gateway list/show/actions/errors, v11
  export/verify-file/verify-live/delete/restore/dedupe/replace, invalid and duplicate
  bundle refusals, v10 legacy restore with zero voice memos, human/JSON data verify.

Live throwaway-home smoke (`/tmp/opencode/run_voice_smoke.py`; temp HOME/`SAKURA_HOME`,
`TZ=Asia/Kathmandu`, no model; removed afterward) on 26 December 2026:

```text
add inline -> #1 voice recorded 2026-12-26, 32s, suggestions [todo, reminder]
import phone-call.srt -> #2 phone origin phone-call.srt, 4 transcript lines:
  "Morning, this is Priya. I'll send the quote by 2026-12-31. Please confirm the meeting by 2026-12-28."
  "remind: call the bank @ 2030-01-01T09:00Z"
  "note: remember the milk"
  "expense: 450 NPR lunch on 2026-12-25"
  suggestions: 5 (2 commitments sent/incoming, reminder, note, expense); cue numbers/timestamps/tags gone
import meeting.vtt -> #3 meeting origin meeting.vtt; NOTE/WEBVTT gone; suggestions [todo, event]
import - stdin -> #4 phone origin stdin title Stdin memo; 1 suggestion
list -> ids [1, 2, 3, 4] newest recorded first; source phone [2, 4]; human list shows id/source/time/title/details
show 2 -> transcript + 5 suggestions + accept hint; extract 3 -> review the budget / Team sync
edit 4 -> title Bank reminder, language en, 2 suggestions; clear language/origin -> empty
recent --on 2026-12-26 --days 7 -> verified; window 2026-12-20..2026-12-26; count 3
  (memo ids 1,2,3 with suggestion counts 2,5,2); phone filter count 1; human lines + verification passed
actions --on 2026-12-26 --days 7 -> verified; count 9 in 3 memos (3 with actions); limit 2 ->
  returned 2; human header "(showing 3)" + lines + verification passed
instant: what are my voice memos / what actions are in my voice memos / show my phone notes /
  action items from my voice notes -> voice.memos or voice.actions lines with current memos
accept 1 1 -> commitment #1 send the report due 2026-12-31 source voice:1
accept 1 2 -> reminder job_... capture triaged source voice:1 (stretch job verified)
accept 2 2 -> commitment confirm the meeting due 2026-12-28 direction incoming source voice:2
accept 2 4 -> note (memory "remember the milk" source capture); accept 2 5 -> expense NPR 450 lunch
accept 3 2 -> event Team sync in local ICS calendar
accepted items: 2 commitments, 1 expense, Team sync event
error paths: empty transcript, bad source, duration 0, missing import file, accept index 99,
  bad on date, days 0, actions bad on, delete missing, edit no changes (all exit 1 with clear messages)
data export -> sakura.data-export/v11 voice_memos=4 commitments=2 captures=4 expenses=1
verify FILE/live -> ok True voice_memos=4
delete --scope voice --apply -> 4; restore --apply -> added voice_memos 4; transcript verified;
live verify ok
temp home removed; smoke_cleanup=ok
```

## Not in this slice

No microphone recording, no audio transcription/whisper integration (optional loopback
speech audio transcription is in [SPEC-voice-audio.md](SPEC-voice-audio.md)), no phone
sync/cloud import, no speaker diarization, no model summarization or advice generation,
no audio file storage or copying, no automatic acceptance/reminders, no transcript
translation, no full-text search over transcripts, and no change to existing
capture/commitment/calendar behavior.
