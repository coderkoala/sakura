# Spec: step 5 — check-ups that only look

Rules and practice questions for PLAN step 5. They were written before the code that implements them.

## Contract

1. **A computer check-up puts the verdict first.** `system.checkup` (natural: `is this computer all right`,
   `?checkup`) reads, read-only: disk usage for real filesystems, memory availability, thermal/hwmon and NVIDIA GPU
   temperatures, failed systemd units (`systemctl --failed --no-legend --plain --no-pager`) and recent log errors
   (`journalctl -p err --since '24 hours ago' -n 50`). It returns `ok`, `attention` (any warning) or `problem` (any
   critical finding). The answer has:
   - a `Verdict:` line first;
   - at most five `Finding:` lines (disk, memory, temperature, failed services, log errors), sorted critical first,
     each with a concrete fact and a next action;
   - a `Not checked:` line whenever a probe is unavailable (never silently call it healthy);
   - a `Next step:` line last.
   Read-only capabilities, fixed argv, bounded timeouts; nothing is changed. Verification re-checks the finding
   shape, the five-finding cap and that the verdict matches the highest severity. In the gateway and shell dispatch,
   deterministic `?` routes show the capability's short human answer lines (for example `Verdict:`, capped `Finding:`
   lines, `Next step:`) followed by its verification and provenance, not the raw execution JSON card; `--json` keeps
   the structured record.
2. **What fills the disk.** `disk.space` (`what fills the disk`, `?disk [PATH]`) reports the filesystem fullness and
   the largest top-level directories and files under the requested folder (default: home). Scans are bounded by entry
   count and wall time, skip symlinks and sensitive paths, show sizes only, and state when truncated. Nothing is
   changed or deleted.
3. **Whether the last backup can be read.** `backup.check` (`can my last backup be read`, `?backup [PATH]`) finds
   the newest backup-like file in home/usual backup folders (or in the given path), opens it read-only and reports
   READABLE or NOT READABLE with reasons. JSON exports are parsed and any `integrity` SHA-256 digest is verified
   against the canonical payload; ZIP (CRC), TAR, gzip, SQLite (`PRAGMA quick_check` read-only) and age files are
   recognized. `.age` files are reported as encrypted and never decrypted; sensitive paths are refused. The answer
   gives a next step, e.g. the dry-run restore preview for Sakura exports.
4. **What is going on in this project.** `project.overview` (`what is going on in this project`, `?project [PATH]`)
   reads the git branch/upstream/ahead/behind, latest commits, uncommitted changes (private paths masked) and
   recently changed files; for non-git folders it lists top-level entries and recent files. It changes nothing.
5. **What an app's log says.** `log.check` (`what does the nginx log say`, `?log FILE|APP`) reads at most the last
   256 KiB of a log file (or the last 200 lines of a systemd unit's journal), counts error-like and warning lines,
   shows up to eight samples and says when the file was truncated. It refuses sensitive paths and changes nothing.
6. **Comparing two documents or two spreadsheets.** `docs.compare` (`compare old.xlsx and new.xlsx`,
   `?compare FILE1 FILE2`) accepts two documents (text/Markdown/code/PDF/DOCX/EPUB through the same local extractors
   as the document index) or two spreadsheets (CSV/TSV/XLSX, stdlib XLSX XML reader). Documents are compared line by
   line with counts and bounded samples; spreadsheets are compared cell by cell per sheet with counts and bounded
   samples. Mixed document/spreadsheet pairs and sensitive paths are refused. Nothing is changed.

## Practice questions (not a held-out set)

`scripts/questions/step5-practice.json` lists practice phrasings and checks used while building.

## Route output fix and live daily-workflow smoke (25 December 2026, KDE Plasma Wayland)

A live local-model smoke in a fresh throwaway home (`SAKURA_HOME`, `SAKURA_CONFIG`, `SAKURA_PERSONAS_DIR`, 3 local
llama.cpp model calls, no owner database) drove the real gateway on the owner's KDE Plasma Wayland session. It exposed
a gap: `?checkup` bypassed `system.checkup`'s short answer and printed the entire raw execution card (full JSON with
all 50 failed systemd units), contradicting the contract above. `render.capability_answer_lines` and
`capability_route_lines` now render a successful capability route's short answer plus `verification` and provenance;
the gateway `_route` and CLI `_run_dispatch` capability branch both use it. `tests/test_step5.py` covers both paths,
and `scripts/break_rules.py step5` catches the route falling back to raw JSON (23/23 rules caught).

After the fix the same live workflow showed:

1. `?persona list`, `?persona show lighthouse`, `?persona use lighthouse`, `?persona active` listed and selected the
   test persona, persisted `session_state['assistant.persona'] = 'lighthouse'`, and the local model answered `What is
   your codeword?` with `KEEPER-8341-LANTERN` (a codeword present only in the persona file).
2. A user note (`The lighthouse launch code is amber-otter-77; keep it for the autumn delivery.`) seeded with
   `sakura memory add`; asking `What is the lighthouse launch code?` returned `amber-otter-77 (user note 1...)` with
   `local sources: note 1 (user) 2026-12-25: ...`, provenance `local model ... streamed`, and no unrelated project
   files (neutral working folder).
3. `?checkup` returned `Verdict: needs attention — 2 findings.`, two concise `Finding:` lines, `Next step:`, then
   `verification: passed — check-up structure validated...` and provenance; the raw card and JSON were gone.
   The throwaway database recorded `system.checkup` as `actor=user`, `source=deterministic`, `policy_decision=allow`,
   `status=succeeded`, `verification.passed=true`; zero approvals and zero conversations (gateway stays ephemeral).
   `sakura dispatch -- '?checkup'` printed the same short answer.
