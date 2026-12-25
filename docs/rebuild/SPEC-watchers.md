# Explicit local folder watchers

Implemented 26 December 2026 as the next personal-assistant slice (folder watchers /
watched-folder inbox). Sakura watches only folders the owner explicitly adds, and only
when `sakura watchers scan` runs (nothing runs in the background). Scans read **directory
metadata only** — file names, sizes and mtimes — never file contents, and record new,
changed or missing files as local events in an inbox until acknowledged or dismissed.

## Data model (SQLite migration 16)

- `watched_folders`: `id`, unique `name`, resolved absolute `path`, `patterns_json`
  (default `["*"]`), `recursive` (default off), `enabled` (pause/resume), `notes`,
  `last_scan_at`, `last_scan_counts_json`, `created_at`, `updated_at`.
- `watched_files`: snapshot keyed by `(folder_name, rel_path)` with `size`, `mtime_ns`,
  `seen_at`; `folder_name` references `watched_folders(name)` with `ON UPDATE CASCADE
  ON DELETE CASCADE`.
- `watcher_events`: `id`, `folder_name`, `kind` (`new`/`changed`/`missing`), `rel_path`,
  full `path`, `size` (null for missing), `mtime_ns`, `detected_at`, `state`
  (`new`/`acknowledged`/`dismissed`), `note`.

Validation/refusal rules:

- Names are non-empty one-line text up to 80 chars, unique; duplicate names fail clearly.
- Adding/editing a path resolves it (`~` expanded), requires an existing directory and
  refuses the filesystem root, the whole home folder, sensitive paths (`.ssh`, `.gnupg`,
  `.aws`, `.password-store`, `.config/sakura`, sensitive file names, etc.) and system
  folders (`/proc`, `/sys`, `/dev`, `/run`).
- Patterns are 1..20 single-line globs (<=100 chars); a pattern without `/` matches the
  file name, one with `/` matches the relative path.
- Relative paths stored in snapshots/events reject absolute paths, `..`, backslashes and
  sensitive names.
- `edit` changes path/patterns/recursive/notes; changing `path` clears the snapshot and
  resets `last_scan_at` so the next scan re-baselines. `pause`/`resume` toggle scanning;
  `delete` cascades snapshot/events and secure-vacuums the database.
- No file contents are ever opened, hashed, stored or printed. Tests check a secret file
  body never appears in the database or CLI/capability output.

## Scanning

`sakura watchers scan [REF]` scans one watcher or all enabled watchers:

- Walk uses `os.scandir` (metadata only), sorted for deterministic results. Hidden
  entries (leading `.`), symlinks (files or folders), non-regular files, ignored heavy
  folders (`.git`, `node_modules`, `__pycache__`, `.cache`, `.venv`, etc.), and sensitive
  paths are skipped. Subfolders are visited only with `recursive`; nesting deeper than
  8 or more than 5000 matching files raises a clear limit error.
- **First scan of a folder** (`last_scan_at` null) is a **baseline**: matching files are
  recorded in `watched_files`, `baseline_files` is reported and no events are created
  (so adding an existing Downloads folder does not flood the inbox with old files).
- Later scans compare `(size, mtime_ns)` per relative path:
  - unseen path → `new` event and snapshot insert;
  - same path, different size/mtime → `changed` event and snapshot update;
  - snapshot path no longer present → `missing` event (size/mtime null) and snapshot
    removal; scanning again does not repeat the missing event.
  - unchanged files are counted only; a pending `new`/`changed` event for the same
    folder+path is updated in place instead of producing duplicates.
- Scan-all skips paused folders and collects per-folder errors (for example a folder
  deleted from disk) while scanning the others; scanning a specific paused/missing folder
  fails with a clear error. CLI exit is 1 when scan-all has errors.
- Scan result JSON: `scanned_at`, `folders` (folder, path, baseline, counts
  `baseline_files/new/changed/missing/unchanged/skipped`, events), `errors`, and aggregate
  `counts`. Each folder stores `last_scan_at` and `last_scan_counts`. No watched file is
  ever modified or moved.

## Inbox, ack/dismiss and read-only capability

Events start in state `new`; `ack` marks them `acknowledged` and `dismiss` marks them
`dismissed` (both idempotent for existing ids, clear error for unknown ids). Inbox lists
new events newest first with optional folder filter and limit.

Read-only local-only shelf capability `watchers.inbox {folder?, limit?, folders_only?}`:

- returns `folder` filter (or null), `folders_only`, `folder_count`, `folders` (id, name,
  path, patterns, recursive, enabled, notes, last scan/counts, pending and file counts),
  `count`, and `events` (`id`, folder, kind, rel_path, path, size, mtime_ns, detected_at,
  state); metadata only.
- verified by re-reading the same store/args and comparing the full payload; preview says
  read-only. Instant examples: `what new files are in my watched folders`,
  `what arrived in my watched folders`, `what files changed in my watched folders`,
  `any new files in my watched folders`, `check my watched folders`, `watcher inbox`,
  `watched folder inbox`, `what are my watched folders`, `list my watched folders`,
  `what folders am I watching`.
- answer text lists folders and pending `NEW/CHANGED/MISSING rel_path — Folder (size)`
  lines (capped at 10 with `... and N more`); folders-only lists folders with patterns,
  recursion, pending count and paused state.

## CLI and gateway

```text
sakura watchers add NAME PATH [--pattern GLOB]... [--recursive] [--notes TEXT]
sakura watchers list | show REF
sakura watchers edit REF [--path PATH] [--pattern GLOB]... [--recursive|--no-recursive]
  [--notes TEXT]
sakura watchers pause REF | resume REF | delete REF
sakura watchers scan [REF] [--json]
sakura watchers inbox [--folder REF] [--limit N] [--json]   # via verified watchers.inbox
sakura watchers ack ID [ID ...] | dismiss ID [ID ...] [--json]
```

`watchers add` reminds the owner to run the first baseline scan. `watchers inbox` uses the
executor capability (audit + independent verification + provenance). Gateway read-only:
`watchers` / `watchers list`, `watchers inbox [FOLDER]`, `watchers show NAME`; `watchers`
is registered in the gateway command table and help.

## Data lifecycle (bundle v8, migration 16)

- `data export` became `sakura.data-export/v8` with this slice, adding `watched_folders`,
  `watched_files` and `watcher_events`; v1–v7 bundles remain accepted (missing arrays are
  empty). (The later goals slice bumped the current bundle to v9; all older bundles stay
  accepted.)
- Bundle validation normalizes watcher rows (including timestamps), rejects duplicate
  folder names and watched files/events referencing an unknown folder. Restore merge
  skips existing folders by name and existing snapshot/event keys; replace requires
  `--confirm-replace` and deletes/reinserts watcher rows atomically in order
  folders → snapshot files → events.
- `data delete --scope watchers|all` previews by default and secure-deletes folders,
  snapshot files and events with vacuum. Live verification validates every watcher row
  (`watchers_invalid` on failure) and reports `watchers`, `watched_files` and
  `watcher_events` counts; `data verify FILE` reports bundle counts.

## Tests and live smoke

`tests/test_watchers.py` adds **5 tests**:

- `test_add_validation_baseline_and_new_changed_missing_events`: refusals (missing path,
  file path, `.ssh`, root, bad pattern, non-bool recursive), baseline skips hidden,
  non-matching, subfolders and symlink, new/changed/missing detection, secret contents
  never in DB/output, dedupe on rescan, ack/dismiss/invalid ids/state, notes edit and
  secure delete with vacuum.
- `test_patterns_recursion_edit_pause_missing_folder_and_limits`: pattern + recursive
  baseline and new subfolder event, edit path resets baseline/snapshot, invalid edits,
  pause skips scan-all/errors on specific scan, missing folder errors, max-files and
  max-depth limits.
- `test_instant_answers_verified_capability_and_gateway`: empty and populated instant
  answers, verified `watchers.inbox`/folders-only/executor preview, invalid folder and
  limit, gateway `watchers`, `watchers inbox`, `watchers show` and error path.
- `test_cli_add_scan_inbox_ack_edit_pause_delete`: CLI add/list/show/scan/inbox/ack/
  dismiss/edit/pause/resume/delete, JSON/human output, duplicates/sensitive/missing
  errors, secret content absent, verified inbox provenance.
- `test_data_bundle_v8_roundtrip_delete_restore_and_v7_legacy`: v8 export/verify/delete/
  restore/merge/replace, invalid event kind and orphan folder reference refused, v7 legacy
  bundle still restores with zero watcher rows.

Live throwaway-home smoke (`/tmp/opencode/run_watchers_smoke.py`; temp `HOME`/
`SAKURA_HOME`, no model; removed afterward) on 26 December 2026:

```text
watchers add Downloads PATH --pattern *.pdf --pattern *.txt -> id 1, pending 0
baseline scan --json -> baseline_files 2, new 0, skipped 1 (symlink); human scan showed
  unchanged 2, skipped 1
created invoice.pdf (secret marker) -> scan --json new 1 event (new, invoice.pdf, 25 bytes);
  watchers inbox --json succeeded verified count 1; human inbox printed
  "#1 NEW invoice.pdf — Downloads (25 bytes)" and "verification: passed"; secret marker
  absent from output; instant "what new files are in my watched folders" printed NEW
  invoice.pdf; instant "what are my watched folders" listed Downloads with patterns/pending
ack 1 -> acknowledged; inbox count 0
modified a.pdf -> scan changed 1; dismiss changed event
deleted b.txt -> scan missing 1 event b.txt size null; human inbox printed MISSING b.txt
edit --notes "tax papers"; pause -> scan Downloads exit 1 "paused"; resume
duplicate add -> exit 1 "already exists"; add ~/.ssh -> exit 1 "sensitive"
data export --out bundle.json -> v8, watched_folders=1, watched_files=2, watcher_events=3,
  secret marker not in bundle; data verify FILE ok; data verify live ok
data delete --scope watchers --apply -> 1 folder / 2 files / 3 events deleted;
  watchers list empty; data restore --apply added 1/2/3; restored inbox count 1 (missing
  b.txt); data verify live ok
temp home and fixtures removed; smoke_cleanup=ok
```

## Not in this slice

No background daemon/systemd timer (the owner still has not approved enabling
`sakura jobs timer`; scans are explicit), no automatic triage/routing of watched files
into commitments/drafts, no content indexing or hashing of watched files (the separate
opt-in document index and checksum capabilities exist), and no watching network/remote
mounts beyond local filesystem paths the owner declares.
