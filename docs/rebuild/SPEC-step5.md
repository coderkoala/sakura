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
   shape, the five-finding cap and that the verdict matches the highest severity.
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
