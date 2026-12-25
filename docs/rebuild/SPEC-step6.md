# Spec: step 6 — tidying up, with a way back

Rules and practice questions for PLAN step 6. They were written before the code that implements them.

## Contract

1. **Preview, exact approval, check.** Every tidying capability is a typed read-only preview first
   (`--dry-run` / approval card), then requires the owner's exact-argument approval even for direct owner calls
   (`always_approval=True`), and verifies the resulting filesystem state independently before reporting success
   (`status=succeeded` only with verification passed). Rejection, denial or an invalid approval changes nothing.
2. **Approval is bound to the current plan.** Each capability has a `binding_fn` hashing the files and exact
   planned moves/conversions/output paths. If the folder or inputs change between preview/approval and execution,
   the approval is invalid and nothing runs.
3. **Sorting files (`tidy.sort`).** The top level of a chosen folder is sorted into subfolders:
   `by="kind"` (Documents, Images, Audio, Video, Archives, Code, Other), `by="extension"` (PDF, TXT, ... or
   `No extension`), or `by="date"` (`YYYY-MM`). Hidden entries, sensitive paths, symlinks and subfolders are left
   alone. Existing files are never overwritten: collisions become `name (2).ext`. At most 500 files at once.
   Preview lists the planned moves; files that fail midway are rolled back; verification checks source gone and
   destination present; undo moves every file back.
4. **Cleaning the disk (`tidy.clean`).** Recursively finds files under a chosen folder (up to four levels, hidden
   files/folders, sensitive paths, symlinks and common build/cache dirs skipped) older than `older_than_days`
   (default 30, 0 = any age) and optionally matching `extensions`, up to `max_files`. Preview shows the files,
   sizes and total; `total_matching` notes if more matched. Execution moves each to the freedesktop Trash at
   `$HOME/.local/share/Trash/files/<name>` with `$HOME/.local/share/Trash/info/<name>.trashinfo`
   (`Path=` and `DeletionDate=`). No user file is unlinked. Failure restores already-moved files from their trash
   entries; verification checks the originals are gone, the trash copies and notes exist and `Path=` matches;
   undo restores every file and removes its trash note.
5. **Converting many files (`tidy.convert`).** Top-level media files in a folder are converted to one target
   format with the same fixed `ffmpeg` argv/codecs and `_verify_media_output` check as `media.convert`; existing
   outputs and same-format files are skipped, nested folders ignored, at most 30 files. Every converted output is
   written to a hidden `.sakura-*` temporary file, verified before any final name appears, then renamed into place.
   Any failure unlinks only Sakura's temporary files and moves already-created outputs to Trash. Preview lists the
   planned conversions; verification re-probes every output and checks sources remain; undo moves the new outputs to
   Trash.
6. **Merging and splitting PDFs (`pdf.merge`, `pdf.split`).** `pdf.merge` needs at least two existing PDFs (with
   `%PDF-` headers) and a new `.pdf` output path; an existing output, duplicate input, mixed/sensitive path or
   missing `pdfunite` is refused. `pdf.split` splits one PDF into `<stem>-page-N.pdf` files in an existing folder
   (default: input folder) with `pdfseparate`, refusing existing targets. Both use fixed argv, write temporary
   files/directories, probe results (`%PDF-` header, plus `pdfinfo` page count and `qpdf --check` when installed),
   move results into place only after checks, verify page counts when available, and record undo that moves the
   new PDFs to Trash.
7. **Undo (`?undo` / `undo.last`).** Reversible successful changes record private `_undo` actions before the result
   is returned; the Executor stores them in SQLite `undo_records` (migration 7) only after verification passes.
   `?undo` (gateway/shell), `sakura undo` and `undo.last` apply the newest active record in reverse
   (move / trash / restore_trash), after preflighting every action; a failure rolls back applied steps where
   possible and keeps or fails the record clearly. Undo itself is checked independently and marks the record
   undone. Repeated `?undo` undoes the next earlier record; nothing to undo is an explicit failure. `?undo` is not
   for jobs/tasks (`alone=True`), and a model request for undo is bound to the current newest record. Recorded
   users include `tidy.sort`, `tidy.clean`, `tidy.convert`, `pdf.merge`, `pdf.split`, `media.convert` (new output
   only), and library `trash.put`. Nothing is decrypted or sent to a model; undo history lives in owner-only SQLite.
8. **Deleting only goes to Trash.** No step-6 path unlinks a user file or uses `rm`/`shred`/`unlink` on user data;
   cleaning and undo move files under `$HOME/.local/share/Trash`; only Sakura's own `*.sakura-*` temporary files are
   unlinked on failure. Sensitive paths remain refused by policy and each capability.

## Practice routes (not a held-out set)

`scripts/questions/step6-practice.json` lists practice routes and behaviours used while building.
