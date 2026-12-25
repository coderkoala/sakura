"""Step 6: tidying with preview, exact approval, verification, Trash-only deletion and ?undo."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, write_executable
from test_offline_ux import unreachable_config

from sakura.namespace import route_argv, route_text

FAKE_FFMPEG = """#!/bin/sh
if [ -n "$SAKURA_FAKE_FAIL" ]; then
  echo "fake failure" >&2
  exit 1
fi
out=""
while [ $# -gt 0 ]; do
  case "$1" in
    -i) shift 2 ;;
    *) out="$1"; shift ;;
  esac
done
if [ -n "$SAKURA_FAKE_BAD" ]; then
  printf 'not-media' > "$out"
  exit 0
fi
case "$out" in
  *.opus) printf 'OggSfake-media' > "$out" ;;
  *.mp3) printf 'ID3fake-media' > "$out" ;;
  *.wav) printf 'RIFFfake-media' > "$out" ;;
  *.flac) printf 'fLaCfake-media' > "$out" ;;
  *) printf 'fake-media' > "$out" ;;
esac
"""

FAKE_FFPROBE = """#!/bin/sh
path=""
for arg in "$@"; do path="$arg"; done
line=""
IFS= read -r line < "$path" || true
case "$line" in
  *not-media*) echo unknown; exit 0 ;;
esac
case "$path" in
  *.opus|*.ogg) echo ogg ;;
  *.mp3) echo mp3 ;;
  *.wav) echo wav ;;
  *.flac) echo flac ;;
  *) echo unknown ;;
esac
"""

FAKE_PDFUNITE = """#!/bin/sh
out=""
for arg in "$@"; do out="$arg"; done
: > "$out"
first=1
for arg in "$@"; do
  [ "$arg" = "$out" ] && continue
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      "%PDF"*)
        if [ "$first" -eq 1 ]; then printf '%s\\n' "$line" >> "$out"; first=0; fi ;;
      "%%EOF"*) ;;
      *) printf '%s\\n' "$line" >> "$out" ;;
    esac
  done < "$arg"
done
printf '%%%%EOF\\n' >> "$out"
"""

FAKE_PDFSEPARATE = """#!/bin/sh
in="$1"
pattern="$2"
base="${pattern%\\%d.pdf}"
page=0
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in
    "% page "*)
      page=$((page+1))
      printf '%%PDF-1.4\\n%s\\n%%%%EOF\\n' "$line" > "${base}${page}.pdf" ;;
  esac
done < "$in"
"""


class Step6Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.fakebin = self.tmp / "fakebin"
        self.fakebin.mkdir()
        write_executable(self.fakebin / "ffmpeg", FAKE_FFMPEG)
        write_executable(self.fakebin / "ffprobe", FAKE_FFPROBE)
        write_executable(self.fakebin / "pdfunite", FAKE_PDFUNITE)
        write_executable(self.fakebin / "pdfseparate", FAKE_PDFSEPARATE)
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.fakebin)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)
        self.app = make_app(self.tmp, config=unreachable_config())
        self.addCleanup(self.app.close)

    def execute(self, capability_id, args, *, actor="user", source="deterministic", **options):
        return self.app.executor.execute(capability_id, args, actor=actor, source=source, **options)

    def approve(self, capability_id, args, *, actor="user", source="deterministic"):
        pending = self.execute(capability_id, args, actor=actor, source=source)
        self.assertEqual(pending.status, "approval_required", pending.error)
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        return self.execute(capability_id, args, actor=actor, source=source, approval_id=pending.approval_id)

    def undo(self):
        return self.execute("undo.last", {})

    def trash(self):
        return self.home / ".local" / "share" / "Trash"


class SortTests(Step6Case):
    def test_sort_preview_approval_verification_and_undo(self):
        folder = self.work / "mixed"
        folder.mkdir()
        (folder / "report.pdf").write_text("pdf")
        (folder / "photo.jpg").write_text("image")
        (folder / "song.mp3").write_text("audio")
        (folder / "notes.txt").write_text("note")
        (folder / ".hidden.pdf").write_text("hidden")
        (folder / ".ssh").mkdir()
        (folder / ".ssh" / "secret.pdf").write_text("secret")
        (folder / "Documents").mkdir()
        (folder / "Documents" / "report.pdf").write_text("already here")

        preview = self.execute("tidy.sort", {"path": str(folder)}, dry_run=True)
        self.assertEqual(preview.status, "preview", preview.error)
        self.assertTrue(preview.preview["mutates"])
        self.assertIn("sort 4 file(s)", preview.preview["effect"])
        self.assertIn("nothing is overwritten", preview.preview["effect"])
        self.assertTrue(any("report (2).pdf" in line for line in preview.preview["moves"]), preview.preview)
        self.assertEqual((folder / "report.pdf").read_text(), "pdf")

        pending = self.execute("tidy.sort", {"path": str(folder)})
        self.assertEqual(pending.status, "approval_required")
        self.assertEqual((folder / "report.pdf").exists(), True)
        self.app.approvals.deny(pending.approval_id, pending.args_digest)
        denied = self.execute("tidy.sort", {"path": str(folder)}, approval_id=pending.approval_id)
        self.assertNotEqual(denied.status, "succeeded")
        self.assertTrue((folder / "report.pdf").exists())

        done = self.approve("tidy.sort", {"path": str(folder)})
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        self.assertEqual((folder / "Documents" / "report.pdf").read_text(), "already here")
        self.assertEqual((folder / "Documents" / "report (2).pdf").read_text(), "pdf")
        self.assertEqual((folder / "Images" / "photo.jpg").read_text(), "image")
        self.assertEqual((folder / "Audio" / "song.mp3").read_text(), "audio")
        self.assertEqual((folder / ".hidden.pdf").read_text(), "hidden")
        self.assertEqual((folder / ".ssh" / "secret.pdf").read_text(), "secret")
        record = self.app.undo.latest_active()
        self.assertIsNotNone(record)
        self.assertEqual(record["capability_id"], "tidy.sort")
        self.assertEqual(len(record["actions"]), 4)

        undone = self.undo()
        self.assertEqual(undone.status, "succeeded", undone.error)
        self.assertTrue(undone.verification["passed"])
        self.assertEqual((folder / "report.pdf").read_text(), "pdf")
        self.assertEqual((folder / "photo.jpg").read_text(), "image")
        self.assertEqual((folder / "song.mp3").read_text(), "audio")
        self.assertEqual((folder / "notes.txt").read_text(), "note")
        self.assertEqual((folder / "Documents" / "report.pdf").read_text(), "already here")
        again = self.undo()
        self.assertNotEqual(again.status, "succeeded")
        self.assertIn("nothing to undo", again.error)

    def test_sort_by_extension_and_date_and_binding_on_change(self):
        folder = self.work / "byext"
        folder.mkdir()
        (folder / "a.pdf").write_text("a")
        (folder / "b.txt").write_text("b")
        (folder / "noext").write_text("c")
        done = self.approve("tidy.sort", {"path": str(folder), "by": "extension"})
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue((folder / "PDF" / "a.pdf").is_file())
        self.assertTrue((folder / "TXT" / "b.txt").is_file())
        self.assertTrue((folder / "No extension" / "noext").is_file())
        self.assertEqual(self.undo().status, "succeeded")

        dates = self.work / "bydate"
        dates.mkdir()
        item = dates / "old.txt"
        item.write_text("old")
        stamp = time.mktime((2025, 3, 15, 12, 0, 0, 0, 0, -1))
        os.utime(item, (stamp, stamp))
        done = self.approve("tidy.sort", {"path": str(dates), "by": "date"})
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue((dates / "2025-03" / "old.txt").is_file())

        changed = self.work / "changed"
        changed.mkdir()
        (changed / "one.pdf").write_text("one")
        pending = self.execute("tidy.sort", {"path": str(changed)})
        self.assertEqual(pending.status, "approval_required")
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        (changed / "two.pdf").write_text("two")
        result = self.execute("tidy.sort", {"path": str(changed)}, approval_id=pending.approval_id)
        self.assertEqual(result.status, "approval_invalid")
        self.assertTrue((changed / "one.pdf").is_file())
        self.assertTrue((changed / "two.pdf").is_file())

    def test_model_paths_are_restricted_and_sensitive_paths_denied(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "x.pdf").write_text("x")
        denied = self.execute("tidy.sort", {"path": str(outside)}, actor="model", source="model")
        self.assertEqual(denied.status, "denied")
        secret = self.work / ".ssh"
        secret.mkdir()
        denied_secret = self.execute("tidy.sort", {"path": str(secret)}, actor="user", source="deterministic")
        self.assertNotEqual(denied_secret.status, "succeeded")
        self.assertIn("sensitive", str(denied_secret.error).lower())


class CleanTests(Step6Case):
    def test_clean_moves_old_files_only_to_trash_and_undo_restores(self):
        folder = self.work / "downloads"
        (folder / "sub").mkdir(parents=True)
        old_a = folder / "old.tmp"
        old_b = folder / "sub" / "old.log"
        new = folder / "new.tmp"
        hidden = folder / ".hidden.tmp"
        old_a.write_text("old a")
        old_b.write_text("old b")
        new.write_text("new")
        hidden.write_text("hidden")
        old_time = time.time() - 60 * 86400
        os.utime(old_a, (old_time, old_time))
        os.utime(old_b, (old_time, old_time))
        os.utime(hidden, (old_time, old_time))

        preview = self.execute("tidy.clean", {"path": str(folder), "older_than_days": 30}, dry_run=True)
        self.assertEqual(preview.status, "preview", preview.error)
        self.assertTrue(preview.preview["mutates"])
        self.assertEqual(preview.preview["count"], 2)
        self.assertIn("to the trash", preview.preview["effect"])
        self.assertFalse(self.trash().exists())

        pending = self.execute("tidy.clean", {"path": str(folder), "older_than_days": 30})
        self.assertEqual(pending.status, "approval_required")
        done = self.approve("tidy.clean", {"path": str(folder), "older_than_days": 30})
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        for path in (old_a, old_b):
            self.assertFalse(path.exists())
        self.assertTrue(new.exists())
        self.assertTrue(hidden.exists())
        trash_files = list((self.trash() / "files").iterdir())
        self.assertEqual(len(trash_files), 2)
        infos = list((self.trash() / "info").glob("*.trashinfo"))
        self.assertEqual(len(infos), 2)
        self.assertTrue(any("Path=" in info.read_text() for info in infos))
        self.assertTrue(all(info.read_text().startswith("[Trash Info]") for info in infos))

        undone = self.undo()
        self.assertEqual(undone.status, "succeeded", undone.error)
        self.assertTrue(undone.verification["passed"])
        self.assertEqual(old_a.read_text(), "old a")
        self.assertEqual(old_b.read_text(), "old b")
        self.assertEqual(hidden.read_text(), "hidden")
        self.assertEqual(list((self.trash() / "files").iterdir()), [])
        self.assertEqual(list((self.trash() / "info").glob("*.trashinfo")), [])

    def test_clean_extension_filter_max_and_no_matches(self):
        folder = self.work / "logs"
        folder.mkdir()
        one = folder / "a.log"
        two = folder / "b.tmp"
        one.write_text("1")
        two.write_text("2")
        old_time = time.time() - 10 * 86400
        os.utime(one, (old_time, old_time))
        os.utime(two, (old_time, old_time))
        preview = self.execute(
            "tidy.clean",
            {"path": str(folder), "older_than_days": 1, "extensions": ["log"], "max_files": 5},
            dry_run=True,
        )
        self.assertEqual(preview.preview["count"], 1)
        self.assertIn("a.log", preview.preview["files"][0])
        self.assertNotIn("b.tmp", preview.preview["files"][0])
        done = self.approve(
            "tidy.clean", {"path": str(folder), "older_than_days": 1, "extensions": ["log"]}
        )
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertFalse(one.exists())
        self.assertTrue(two.exists())
        self.assertEqual(self.undo().status, "succeeded")

        empty = self.work / "empty"
        empty.mkdir()
        (empty / "fresh.log").write_text("new")
        no = self.approve("tidy.clean", {"path": str(empty), "older_than_days": 30})
        self.assertEqual(no.status, "succeeded", no.error)
        self.assertEqual(no.output["count"], 0)
        self.assertTrue((empty / "fresh.log").exists())
        self.assertIsNone(self.app.undo.latest_active())


class ConvertTests(Step6Case):
    def test_batch_convert_preview_verify_and_undo(self):
        folder = self.work / "music"
        folder.mkdir()
        (folder / "a.wav").write_bytes(b"RIFFaaaa")
        (folder / "b.flac").write_bytes(b"fLaCbbbb")
        (folder / "song.mp3").write_bytes(b"ID3cccc")
        (folder / "existing.wav").write_bytes(b"RIFFdddd")
        (folder / "existing.mp3").write_bytes(b"ID3old")
        (folder / "sub").mkdir()
        (folder / "sub" / "nested.wav").write_bytes(b"RIFFnested")

        preview = self.execute("tidy.convert", {"root": str(folder), "format": "mp3"}, dry_run=True)
        self.assertEqual(preview.status, "preview", preview.error)
        self.assertEqual(preview.preview["count"], 2)
        self.assertEqual(preview.preview["skipped_existing"], 1)
        self.assertIn("a.wav -> a.mp3", preview.preview["conversions"])
        self.assertFalse((folder / "a.mp3").exists())

        done = self.approve("tidy.convert", {"root": str(folder), "format": "mp3"})
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        self.assertTrue((folder / "a.mp3").read_bytes().startswith(b"ID3"))
        self.assertTrue((folder / "b.mp3").read_bytes().startswith(b"ID3"))
        self.assertEqual((folder / "existing.mp3").read_bytes(), b"ID3old")
        self.assertEqual((folder / "a.wav").read_bytes(), b"RIFFaaaa")
        self.assertFalse((folder / "sub" / "nested.mp3").exists())
        self.assertEqual(list(folder.glob(".sakura-*")), [])

        undone = self.undo()
        self.assertEqual(undone.status, "succeeded", undone.error)
        self.assertTrue(undone.verification["passed"])
        self.assertFalse((folder / "a.mp3").exists())
        self.assertFalse((folder / "b.mp3").exists())
        self.assertTrue((folder / "a.wav").exists())
        trashed = {path.name for path in (self.trash() / "files").iterdir()}
        self.assertEqual(trashed, {"a.mp3", "b.mp3"})

    def test_bad_conversion_fails_verification_and_leaves_nothing(self):
        folder = self.work / "musicbad"
        folder.mkdir()
        (folder / "one.wav").write_bytes(b"RIFFaaaa")
        pending = self.execute("tidy.convert", {"root": str(folder), "format": "mp3"})
        self.assertEqual(pending.status, "approval_required")
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        with mock.patch.dict(os.environ, {"SAKURA_FAKE_BAD": "1"}):
            bad = self.execute("tidy.convert", {"root": str(folder), "format": "mp3"}, approval_id=pending.approval_id)
        self.assertEqual(bad.status, "verification_failed")
        self.assertFalse((folder / "one.mp3").exists())
        self.assertEqual(list(folder.glob(".sakura-*")), [])
        self.assertIsNone(self.app.undo.latest_active())

    def test_failed_conversion_leaves_nothing_behind(self):
        folder = self.work / "music2"
        folder.mkdir()
        (folder / "one.wav").write_bytes(b"RIFFaaaa")
        pending = self.execute("tidy.convert", {"root": str(folder), "format": "mp3"})
        self.assertEqual(pending.status, "approval_required")
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        with mock.patch.dict(os.environ, {"SAKURA_FAKE_FAIL": "1"}):
            failed = self.execute("tidy.convert", {"root": str(folder), "format": "mp3"}, approval_id=pending.approval_id)
        self.assertEqual(failed.status, "failed")
        self.assertFalse((folder / "one.mp3").exists())
        self.assertEqual(list(folder.glob(".sakura-*")), [])
        self.assertIsNone(self.app.undo.latest_active())


class PdfTests(Step6Case):
    def make_pdf(self, path, pages):
        lines = ["%PDF-1.4"]
        lines += [f"% page {index}" for index in range(1, pages + 1)]
        lines += ["%%EOF"]
        path.write_text("\n".join(lines) + "\n")

    def test_merge_split_preview_verify_and_undo(self):
        one = self.work / "one.pdf"
        two = self.work / "two.pdf"
        self.make_pdf(one, 1)
        self.make_pdf(two, 2)
        out = self.work / "combined.pdf"

        preview = self.execute("pdf.merge", {"inputs": [str(one), str(two)], "output": str(out)}, dry_run=True)
        self.assertEqual(preview.status, "preview", preview.error)
        self.assertIn("merge 2 PDFs", preview.preview["effect"])
        self.assertIn("pdfunite", " ".join(preview.preview["argv"]))
        self.assertFalse(out.exists())

        done = self.approve("pdf.merge", {"inputs": [str(one), str(two)], "output": str(out)})
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        merged = out.read_text()
        self.assertTrue(merged.startswith("%PDF-"))
        self.assertIn("% page 1", merged)
        self.assertIn("% page 2", merged)
        self.assertTrue(one.exists() and two.exists())
        existing_content = out.read_text()
        existing_preview = self.execute("pdf.merge", {"inputs": [str(one), str(two)], "output": str(out)}, dry_run=True)
        self.assertNotEqual(existing_preview.status, "preview")
        self.assertEqual(out.read_text(), existing_content)
        self.assertEqual(self.undo().status, "succeeded")
        self.assertFalse(out.exists())
        self.assertTrue(any(item.name == "combined.pdf" for item in (self.trash() / "files").iterdir()))

        outdir = self.work / "pages"
        outdir.mkdir()
        preview_split = self.execute("pdf.split", {"input": str(two), "output": str(outdir)}, dry_run=True)
        self.assertEqual(preview_split.status, "preview", preview_split.error)
        self.assertIn("one file per page", preview_split.preview["effect"])
        split = self.approve("pdf.split", {"input": str(two), "output": str(outdir)})
        self.assertEqual(split.status, "succeeded", split.error)
        self.assertTrue(split.verification["passed"])
        page1 = outdir / "two-page-1.pdf"
        page2 = outdir / "two-page-2.pdf"
        self.assertEqual(split.output["pages"], 2)
        self.assertTrue(page1.read_text().startswith("%PDF-"))
        self.assertTrue(page2.read_text().startswith("%PDF-"))
        self.assertIn("% page 1", page1.read_text())
        self.assertIn("% page 2", page2.read_text())
        self.assertEqual(self.undo().status, "succeeded")
        self.assertFalse(page1.exists())
        self.assertFalse(page2.exists())
        self.assertTrue(two.exists())

    def test_pdf_routes_and_errors(self):
        route = route_argv(["?pdf", "merge", "out.pdf", "a.pdf", "b.pdf"])
        self.assertEqual(route.capability_id, "pdf.merge")
        self.assertEqual(route.args, {"output": "out.pdf", "inputs": ["a.pdf", "b.pdf"]})
        split_route = route_text("?pdf split in.pdf pages")
        self.assertEqual((split_route.capability_id, split_route.args), ("pdf.split", {"input": "in.pdf", "output": "pages"}))
        not_pdf = self.work / "fake.pdf"
        not_pdf.write_text("not a pdf")
        self.make_pdf(self.work / "b.pdf", 1)
        refused_preview = self.execute(
            "pdf.merge", {"inputs": [str(not_pdf), str(self.work / "b.pdf")], "output": str(self.work / "x.pdf")}, dry_run=True
        )
        self.assertNotEqual(refused_preview.status, "preview")
        self.make_pdf(self.home / "a.pdf", 1)
        self.make_pdf(self.home / "b.pdf", 1)
        denied = self.execute(
            "pdf.merge",
            {"inputs": [str(self.home / "a.pdf"), str(self.home / "b.pdf")], "output": "x.pdf"},
            actor="model",
            source="model",
        )
        self.assertEqual(denied.status, "denied")


class UndoTests(Step6Case):
    def test_routes_cli_and_nothing_to_undo(self):
        self.assertEqual(route_argv(["?undo"]).capability_id, "undo.last")
        route = route_argv(["?tidy", "sort", str(self.work), "by", "extension"])
        self.assertEqual((route.capability_id, route.args), ("tidy.sort", {"path": str(self.work), "by": "extension"}))
        clean = route_argv(["?tidy", "clean", str(self.work), "--older-than", "10", "--ext", "tmp,log", "--max", "3"])
        self.assertEqual(
            (clean.capability_id, clean.args),
            ("tidy.clean", {"path": str(self.work), "older_than_days": 10, "extensions": ["tmp", "log"], "max_files": 3}),
        )
        convert = route_argv(["?tidy", "convert", str(self.work), "to", "mp3"])
        self.assertEqual((convert.capability_id, convert.args), ("tidy.convert", {"root": str(self.work), "format": "mp3"}))
        from sakura.cli import build_parser

        args = build_parser().parse_args(["undo"])
        self.assertEqual(args.command, "undo")

        nothing = self.undo()
        self.assertEqual(nothing.status, "failed")
        self.assertIn("nothing to undo", nothing.error)
        preview = self.execute("undo.last", {}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertIn("nothing to undo", preview.preview["effect"])

    def test_library_trash_put_records_and_undo_restores(self):
        notes = self.work / "notes.txt"
        notes.write_text("remember me")
        trash = self.trash()
        (trash / "files").mkdir(parents=True)
        (trash / "info").mkdir()

        def fake_gio(argv, **options):
            from sakura.proc import ProcessResult
            from urllib.parse import quote

            if argv[:2] == ["gio", "trash"]:
                source = Path(argv[2])
                source.rename(trash / "files" / source.name)
                (trash / "info" / f"{source.name}.trashinfo").write_text(
                    f"[Trash Info]\nPath={quote(str(source))}\nDeletionDate=2026-12-25T10:00:00\n"
                )
                return ProcessResult(0, "", "", False, False, 1)
            return ProcessResult(1, "", "no", False, False, 1)

        from sakura.proc import ProcessResult  # noqa: F401

        with mock.patch("sakura.kit.tool_available", return_value=True), mock.patch("sakura.kit.run_process", side_effect=fake_gio):
            done = self.execute("trash.put", {"path": str(notes)}, actor="user", source="cli")
            self.assertEqual(done.status, "succeeded", done.error)
            self.assertFalse(notes.exists())
            undone = self.undo()
            self.assertEqual(undone.status, "succeeded", undone.error)
            self.assertEqual(notes.read_text(), "remember me")

    def test_undo_goes_back_one_change_at_a_time(self):
        first = self.work / "first"
        second = self.work / "second"
        first.mkdir()
        second.mkdir()
        (first / "a.pdf").write_text("a")
        (second / "b.pdf").write_text("b")
        self.assertEqual(self.approve("tidy.sort", {"path": str(first)}).status, "succeeded")
        self.assertEqual(self.approve("tidy.sort", {"path": str(second)}).status, "succeeded")
        self.assertEqual(self.undo().status, "succeeded")
        self.assertTrue((second / "b.pdf").is_file())
        self.assertTrue((first / "Documents" / "a.pdf").is_file())
        self.assertEqual(self.undo().status, "succeeded")
        self.assertTrue((first / "a.pdf").is_file())
        self.assertEqual(self.undo().status, "failed")

    def test_model_undo_approval_is_bound_to_the_newest_record(self):
        first = self.work / "first-model"
        second = self.work / "second-model"
        first.mkdir()
        second.mkdir()
        (first / "a.pdf").write_text("a")
        (second / "b.pdf").write_text("b")
        self.assertEqual(self.approve("tidy.sort", {"path": str(first)}).status, "succeeded")
        pending = self.execute("undo.last", {}, actor="model", source="model")
        self.assertEqual(pending.status, "approval_required")
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        self.assertEqual(self.approve("tidy.sort", {"path": str(second)}).status, "succeeded")
        stale = self.execute("undo.last", {}, actor="model", source="model", approval_id=pending.approval_id)
        self.assertEqual(stale.status, "approval_invalid")
        self.assertTrue((second / "Documents" / "b.pdf").is_file())
        self.assertTrue((first / "Documents" / "a.pdf").is_file())

    def test_undo_persists_across_app_reopen(self):
        folder = self.work / "persist"
        folder.mkdir()
        (folder / "a.pdf").write_text("a")
        done = self.approve("tidy.sort", {"path": str(folder)})
        self.assertEqual(done.status, "succeeded", done.error)
        fresh = make_app(self.tmp, config=unreachable_config())
        self.addCleanup(fresh.close)
        recent = fresh.undo.latest_active()
        self.assertIsNotNone(recent)
        result = fresh.executor.execute("undo.last", {}, actor="user", source="deterministic")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue((folder / "a.pdf").is_file())


if __name__ == "__main__":
    unittest.main()
