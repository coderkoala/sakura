import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.watchers import WatcherError

REPO = Path(__file__).resolve().parents[1]


class WatchersCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.downloads = self.tmp / "Downloads"
        self.downloads.mkdir()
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

    def open_app(self):
        app = make_app(self.tmp)
        self.addCleanup(app.close)
        return app

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )


class WatcherStoreTests(WatchersCase):
    def test_add_validation_baseline_and_new_changed_missing_events(self):
        app = self.open_app()
        store = app.watchers
        (self.downloads / "old.pdf").write_text("old pdf body")
        (self.downloads / "old.txt").write_text("old txt body")
        (self.downloads / ".hidden.pdf").write_text("hidden body")
        subdir = self.downloads / "sub"
        subdir.mkdir()
        (subdir / "inner.pdf").write_text("inner body")
        outside = self.tmp / "outside.txt"
        outside.write_text("OUTSIDE-SECRET-CONTENT")
        (self.downloads / "link.txt").symlink_to(outside)
        (self.home / ".ssh").mkdir()
        for kwargs in (
            {"name": "", "path": str(self.downloads)},
            {"name": "X", "path": str(self.tmp / "missing")},
            {"name": "X", "path": str(self.downloads / "old.pdf")},
            {"name": "X", "path": str(self.home / ".ssh")},
            {"name": "X", "path": "/"},
            {"name": "X", "path": str(self.downloads), "patterns": ["bad\npattern"]},
            {"name": "X", "path": str(self.downloads), "recursive": "yes"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WatcherError):
                    store.add(**kwargs)
        folder = store.add(
            "Downloads", str(self.downloads), patterns=["*.pdf", "*.txt"],
            notes="incoming files",
        )
        self.assertEqual(folder["name"], "Downloads")
        self.assertEqual(folder["path"], str(self.downloads))
        self.assertEqual(folder["patterns"], ["*.pdf", "*.txt"])
        self.assertEqual((folder["pending"], folder["file_count"]), (0, 0))
        with self.assertRaises(WatcherError):
            store.add("Downloads", str(self.downloads))
        with self.assertRaises(WatcherError):
            store.add("bad\nname", str(self.downloads))

        baseline = store.scan(now="2026-12-26T10:00:00Z")
        self.assertEqual(baseline["counts"]["baseline_files"], 2)
        self.assertEqual(baseline["counts"]["new"], 0)
        self.assertEqual(baseline["folders"][0]["baseline"], True)
        self.assertEqual(baseline["folders"][0]["events"], [])
        self.assertGreaterEqual(baseline["counts"]["skipped"], 1)  # symlink skipped
        self.assertEqual(store.get("Downloads")["last_scan_counts"]["baseline_files"], 2)
        again = store.scan("Downloads", now="2026-12-26T10:01:00Z")
        self.assertEqual((again["counts"]["unchanged"], again["counts"]["new"]), (2, 0))
        self.assertEqual(store.list_events(), [])

        (self.downloads / "new.pdf").write_text("SECRET-NEW-FILE-CONTENT-7777")
        created = store.scan(now="2026-12-26T10:05:00Z")
        self.assertEqual(created["counts"]["new"], 1)
        event = created["folders"][0]["events"][0]
        self.assertEqual(
            (event["kind"], event["rel_path"], event["folder"], event["state"]),
            ("new", "new.pdf", "Downloads", "new"),
        )
        self.assertEqual(event["path"], str(self.downloads / "new.pdf"))
        # Contents are never stored or printed.
        self.assertNotIn(b"SECRET-NEW-FILE-CONTENT-7777", app.paths.db_path.read_bytes())
        inbox = store.list_events()
        self.assertEqual([item["rel_path"] for item in inbox], ["new.pdf"])
        self.assertNotIn("SECRET-NEW-FILE-CONTENT", json.dumps(inbox))
        self.assertEqual(store.scan(now="2026-12-26T10:06:00Z")["counts"]["new"], 0)

        with (self.downloads / "old.pdf").open("a") as handle:
            handle.write(" more")
        changed = store.scan(now="2026-12-26T10:10:00Z")
        self.assertEqual(changed["counts"]["changed"], 1)
        changed_event = changed["folders"][0]["events"][0]
        self.assertEqual((changed_event["kind"], changed_event["rel_path"]), ("changed", "old.pdf"))
        self.assertEqual(
            [item["kind"] for item in store.list_events()],
            ["changed", "new"],
        )

        (self.downloads / "old.txt").unlink()
        missing = store.scan(now="2026-12-26T10:15:00Z")
        self.assertEqual(missing["counts"]["missing"], 1)
        missing_event = missing["folders"][0]["events"][0]
        self.assertEqual((missing_event["kind"], missing_event["rel_path"], missing_event["size"]), ("missing", "old.txt", None))
        self.assertEqual(store.scan(now="2026-12-26T10:16:00Z")["counts"]["missing"], 0)
        self.assertEqual(len(store.list_events()), 3)
        self.assertEqual(len(store.list_events(folder="Downloads")), 3)

        acked = store.ack([changed_event["id"]])
        self.assertEqual(acked[0]["state"], "acknowledged")
        self.assertEqual(store.list_events(folder="Downloads", state="acknowledged")[0]["id"], changed_event["id"])
        dismissed = store.dismiss([missing_event["id"]])
        self.assertEqual(dismissed[0]["state"], "dismissed")
        self.assertEqual(len(store.list_events()), 1)
        self.assertEqual(len(store.list_events(state="all")), 3)
        for bad in ([], [99999]):
            with self.subTest(bad=bad):
                with self.assertRaises(WatcherError):
                    store.ack(bad)
        with self.assertRaises(WatcherError):
            store.set_event_state([event["id"]], "bogus")
        with self.assertRaises(WatcherError):
            store.list_events(limit=0)
        with self.assertRaises(WatcherError):
            store.list_events(state="bogus")

        folder = store.edit("Downloads", notes="SECRET-WATCH-NOTE-9999")
        self.assertEqual(folder["notes"], "SECRET-WATCH-NOTE-9999")
        self.assertTrue(store.delete("Downloads"))
        self.assertFalse(store.delete("Downloads"))
        self.assertEqual(store.list(), [])
        self.assertEqual(store.list_events(state="all"), [])
        self.assertNotIn(b"SECRET-WATCH-NOTE-9999", app.paths.db_path.read_bytes())
        with self.assertRaises(WatcherError):
            store.get("Downloads")

    def test_patterns_recursion_edit_pause_missing_folder_and_limits(self):
        app = self.open_app()
        store = app.watchers
        (self.downloads / "top.pdf").write_text("a")
        (self.downloads / "top.txt").write_text("b")
        (self.downloads / ".hidden.pdf").write_text("hidden")
        subdir = self.downloads / "sub"
        subdir.mkdir()
        (subdir / "a.pdf").write_text("c")
        (subdir / "b.txt").write_text("d")
        pdfs = store.add("PDFs", str(self.downloads), patterns=["*.pdf"], recursive=True)
        flat = store.add("FlatText", str(self.downloads), patterns=["*.txt"], recursive=False)
        first = store.scan(now="2026-12-26T11:00:00Z")
        counts = {item["folder"]: item["counts"]["baseline_files"] for item in first["folders"]}
        self.assertEqual(counts, {"PDFs": 2, "FlatText": 1})
        (subdir / "c.pdf").write_text("c2")
        (subdir / "d.txt").write_text("d2")
        second = store.scan("PDFs", now="2026-12-26T11:05:00Z")
        self.assertEqual(
            [(item["kind"], item["rel_path"]) for item in second["folders"][0]["events"]],
            [("new", "sub/c.pdf")],
        )
        self.assertEqual(store.scan("FlatText", now="2026-12-26T11:06:00Z")["counts"]["new"], 0)

        other = self.tmp / "Inbox"
        other.mkdir()
        (other / "x.pdf").write_text("x")
        edited = store.edit("PDFs", path=str(other), patterns=["*.pdf"], recursive=False, notes="moved")
        self.assertEqual((edited["path"], edited["patterns"], edited["recursive"], edited["notes"]),
                         (str(other), ["*.pdf"], False, "moved"))
        self.assertIsNone(edited["last_scan_at"])
        self.assertEqual(edited["last_scan_counts"], {})
        self.assertEqual(edited["file_count"], 0)
        self.assertEqual(edited["pending"], 1)  # earlier pending event remains
        rebased = store.scan("PDFs", now="2026-12-26T11:10:00Z")
        self.assertEqual((rebased["folders"][0]["baseline"], rebased["counts"]["baseline_files"]), (True, 1))
        for kwargs in (
            {},
            {"unknown": 1},
            {"path": str(self.tmp / "nope")},
            {"recursive": "not-bool"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WatcherError):
                    store.edit("PDFs", **kwargs)

        paused = store.pause("PDFs")
        self.assertFalse(paused["enabled"])
        paused_scan = store.scan(now="2026-12-26T11:15:00Z")
        self.assertEqual([item["folder"] for item in paused_scan["folders"]], ["FlatText"])
        with self.assertRaises(WatcherError) as ctx:
            store.scan("PDFs")
        self.assertIn("paused", str(ctx.exception))
        resumed = store.resume("PDFs")
        self.assertTrue(resumed["enabled"])
        self.assertEqual(len(store.scan("PDFs", now="2026-12-26T11:20:00Z")["folders"]), 1)

        # A folder removed from disk reports an error for scan-all (specific scan raises).
        (other / "x.pdf").unlink()
        other.rmdir()
        all_scan = store.scan(now="2026-12-26T11:25:00Z")
        self.assertEqual(len(all_scan["errors"]), 1)
        self.assertEqual(all_scan["errors"][0]["folder"], "PDFs")
        self.assertEqual(len(all_scan["folders"]), 1)
        with self.assertRaises(WatcherError):
            store.scan("PDFs", now="2026-12-26T11:26:00Z")
        self.assertTrue(store.delete("FlatText"))
        self.assertIsNotNone(flat)

        # Safety limits: max files and nesting depth.
        limited = self.tmp / "Limited"
        limited.mkdir()
        for number in range(3):
            (limited / f"{number}.txt").write_text(str(number))
        store.add("Limited", str(limited))
        with mock.patch("sakura.watchers.MAX_FILES_PER_SCAN", 2):
            with self.assertRaises(WatcherError) as ctx:
                store.scan("Limited", now="2026-12-26T11:30:00Z")
            self.assertIn("more than 2", str(ctx.exception))
        deep_root = self.tmp / "Deep"
        deep_root.mkdir()
        current = deep_root
        for number in range(10):
            current = current / f"d{number}"
            current.mkdir()
        (current / "deep.txt").write_text("deep")
        store.add("Deep", str(deep_root), recursive=True, patterns=["*.txt"])
        with self.assertRaises(WatcherError) as ctx:
            store.scan("Deep", now="2026-12-26T11:35:00Z")
        self.assertIn("deeper than", str(ctx.exception))


class WatcherCapabilityCliTests(WatchersCase):
    def test_instant_answers_verified_capability_and_gateway(self):
        app = self.open_app()
        empty = answer_now(app, "what are my watched folders")
        self.assertIsNotNone(empty)
        self.assertEqual(empty.capability_id, "watchers.inbox")
        self.assertIn("No folders are being watched yet", empty.answer)
        self.assertTrue(empty.result.verification["passed"])
        no_files = answer_now(app, "what new files are in my watched folders")
        self.assertIsNotNone(no_files)
        self.assertIn("No folders are being watched yet", no_files.answer)

        (self.downloads / "old.pdf").write_text("old")
        app.watchers.add("Downloads", str(self.downloads), patterns=["*.pdf"])
        app.watchers.scan(now="2026-12-26T10:00:00Z")
        (self.downloads / "new.pdf").write_text("new content")
        app.watchers.scan(now="2026-12-26T10:05:00Z")
        new_answer = answer_now(app, "what new files are in my watched folders")
        self.assertIsNotNone(new_answer)
        self.assertEqual(new_answer.capability_id, "watchers.inbox")
        self.assertIn("NEW new.pdf", new_answer.answer)
        self.assertIn("Downloads", new_answer.answer)
        self.assertTrue(new_answer.result.verification["passed"])
        folders_answer = answer_now(app, "what are my watched folders")
        self.assertIsNotNone(folders_answer)
        self.assertIn("Watched folders:", folders_answer.answer)
        self.assertIn("Downloads", folders_answer.answer)
        self.assertTrue(folders_answer.result.verification["passed"])

        cap = app.registry.get("watchers.inbox")
        self.assertTrue(cap.model_local_only)
        self.assertTrue(cap.on_shelf)
        preview = app.executor.execute("watchers.inbox", {}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        result = app.executor.execute("watchers.inbox", {"folder": "Downloads"}, actor="user", source="cli")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual((result.output["folder"], result.output["count"]), ("Downloads", 1))
        self.assertEqual(result.output["events"][0]["rel_path"], "new.pdf")
        folders_only = app.executor.execute(
            "watchers.inbox", {"folders_only": True}, actor="model", source="model"
        )
        self.assertEqual(folders_only.status, "succeeded", folders_only.error)
        self.assertEqual((folders_only.output["events"], folders_only.output["count"]), ([], 0))
        self.assertEqual(folders_only.output["folders"][0]["pending"], 1)
        bad = app.executor.execute("watchers.inbox", {"folder": "Nope"}, actor="user", source="cli")
        self.assertNotEqual(bad.status, "succeeded")
        bad_limit = app.executor.execute("watchers.inbox", {"limit": 201}, actor="user", source="cli")
        self.assertNotEqual(bad_limit.status, "succeeded")

        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        self.assertTrue(gateway.handle_line("watchers"))
        text = "\n".join(said)
        self.assertIn("provenance: explicit local watched folders", text)
        self.assertIn("Downloads", text)
        said.clear()
        self.assertTrue(gateway.handle_line("watchers inbox"))
        text = "\n".join(said)
        self.assertIn("NEW new.pdf", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("watchers show Downloads"))
        text = "\n".join(said)
        self.assertIn("Pending events (1)", text)
        self.assertIn("NEW new.pdf", text)
        said.clear()
        self.assertTrue(gateway.handle_line("watchers inbox Nope"))
        self.assertIn("error:", "\n".join(said))

    def test_cli_add_scan_inbox_ack_edit_pause_delete(self):
        res = self.run_cli("watchers", "list")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("No watched folders", res.stdout)
        res = self.run_cli("watchers", "add", "Downloads", str(self.downloads), "--pattern", "*.pdf", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        folder = json.loads(res.stdout)
        self.assertEqual((folder["name"], folder["patterns"], folder["pending"]), ("Downloads", ["*.pdf"], 0))
        res = self.run_cli("watchers", "add", "Downloads", str(self.downloads))
        self.assertEqual(res.returncode, 1)
        self.assertIn("already exists", res.stderr)
        (self.home / ".ssh").mkdir()
        bad = self.run_cli("watchers", "add", "Sensitive", str(self.home / ".ssh"))
        self.assertEqual(bad.returncode, 1)
        self.assertIn("sensitive", bad.stderr)
        bad = self.run_cli("watchers", "add", "Missing", str(self.tmp / "missing"))
        self.assertEqual(bad.returncode, 1)
        self.assertIn("does not exist", bad.stderr)

        (self.downloads / "old.pdf").write_text("old")
        res = self.run_cli("watchers", "scan", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        baseline = json.loads(res.stdout)
        self.assertEqual(baseline["counts"]["baseline_files"], 1)
        res = self.run_cli("watchers", "scan")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("unchanged 1", res.stdout)
        res = self.run_cli("watchers", "list")
        self.assertIn("Downloads [enabled]", res.stdout)

        (self.downloads / "new.pdf").write_text("SECRET-CLI-CONTENT-5555")
        res = self.run_cli("watchers", "scan")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("new 1", res.stdout)
        self.assertIn("NEW new.pdf", res.stdout)
        self.assertNotIn("SECRET-CLI-CONTENT-5555", res.stdout)
        res = self.run_cli("watchers", "inbox", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        result = json.loads(res.stdout)
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue(result["verification"]["passed"])
        self.assertEqual(result["output"]["count"], 1)
        event_id = result["output"]["events"][0]["id"]
        res = self.run_cli("watchers", "inbox", "--details")
        self.assertIn("NEW new.pdf", res.stdout)
        self.assertIn("verification: passed", res.stdout)
        self.assertNotIn("SECRET-CLI-CONTENT-5555", res.stdout)
        res = self.run_cli("watchers", "show", "Downloads", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        shown = json.loads(res.stdout)
        self.assertEqual(len(shown["pending_events"]), 1)

        res = self.run_cli("watchers", "ack", str(event_id), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["state"], "acknowledged")
        self.assertEqual(self.run_cli("watchers", "inbox", "--json").returncode, 0)
        self.assertEqual(json.loads(self.run_cli("watchers", "inbox", "--json").stdout)["output"]["count"], 0)
        res = self.run_cli("watchers", "ack", "999")
        self.assertEqual(res.returncode, 1)
        res = self.run_cli("watchers", "dismiss", "999")
        self.assertEqual(res.returncode, 1)

        res = self.run_cli("watchers", "edit", "Downloads", "--notes", "tax papers", "--no-recursive", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        edited = json.loads(res.stdout)
        self.assertEqual((edited["notes"], edited["recursive"]), ("tax papers", False))
        res = self.run_cli("watchers", "edit", "Downloads")
        self.assertEqual(res.returncode, 1)
        res = self.run_cli("watchers", "pause", "Downloads", "--json")
        self.assertEqual(json.loads(res.stdout)["enabled"], False)
        res = self.run_cli("watchers", "scan", "Downloads")
        self.assertEqual(res.returncode, 1)
        self.assertIn("paused", res.stderr)
        res = self.run_cli("watchers", "resume", "Downloads", "--json")
        self.assertEqual(json.loads(res.stdout)["enabled"], True)
        res = self.run_cli("watchers", "delete", "Downloads", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["deleted"])
        self.assertEqual(json.loads(self.run_cli("watchers", "list", "--json").stdout), [])

    def test_data_bundle_v8_roundtrip_delete_restore_and_v7_legacy(self):
        app = self.open_app()
        (self.downloads / "old.pdf").write_text("old")
        app.watchers.add("Downloads", str(self.downloads), patterns=["*.pdf"])
        app.watchers.scan(now="2026-12-26T10:00:00Z")
        (self.downloads / "new.pdf").write_text("new")
        app.watchers.scan(now="2026-12-26T10:05:00Z")
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v12")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(
            (len(bundle["watched_folders"]), len(bundle["watched_files"]), len(bundle["watcher_events"])),
            (1, 2, 1),
        )
        path = self.tmp / "bundle.json"
        app.data.export_to(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(
            (report["summary"]["watched_folders"], report["summary"]["watched_files"], report["summary"]["watcher_events"]),
            (1, 2, 1),
        )
        live = app.data.verify_live()
        self.assertTrue(live["ok"], live)
        self.assertEqual(
            (live["summary"]["watchers"], live["summary"]["watched_files"], live["summary"]["watcher_events"]),
            (1, 2, 1),
        )
        deleted = app.data.delete("watchers", apply=True)
        self.assertEqual(
            (deleted["applied"], deleted["watchers"], deleted["watched_files"], deleted["watcher_events"]),
            (True, 1, 2, 1),
        )
        self.assertEqual((app.watchers.list(), app.watchers.list_events(state="all")), ([], []))
        restored = app.data.restore_from(path, apply=True)
        self.assertEqual(
            (restored["added"]["watched_folders"], restored["added"]["watched_files"], restored["added"]["watcher_events"]),
            (1, 2, 1),
        )
        self.assertEqual(app.watchers.get("Downloads")["notes"], "")
        self.assertEqual(app.watchers.list_events()[0]["rel_path"], "new.pdf")
        again = app.data.restore_from(path, apply=True)
        self.assertEqual(
            (again["watched_folders"]["to_add"], again["watched_files"]["to_add"], again["watcher_events"]["to_add"]),
            (0, 0, 0),
        )
        app.watchers.add("Extra", str(self.downloads))
        with self.assertRaises(DataError):
            app.data.restore_from(path, apply=True, replace=True)
        replaced = app.data.restore_from(path, apply=True, replace=True, confirm_replace=True)
        self.assertEqual(
            (replaced["added"]["watched_folders"], replaced["added"]["watched_files"], replaced["added"]["watcher_events"]),
            (1, 2, 1),
        )
        self.assertEqual(len(app.watchers.list()), 1)
        bad = app.data.export_data()
        bad["watcher_events"][0]["kind"] = "bogus"
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        orphan = app.data.export_data()
        orphan["watcher_events"][0]["folder"] = "MissingFolder"
        orphan["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(orphan)}
        orphan_path = self.tmp / "orphan.json"
        orphan_path.write_text(json.dumps(orphan), encoding="utf-8")
        orphan_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(orphan_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        legacy = {
            "schema_version": "sakura.data-export/v7",
            "exported_at": "2026-12-26T10:00:00+00:00",
            "memories": [],
            "conversations": [],
            "contacts": [],
            "drafts": [],
            "waiting": [],
            "commitments": [],
            "renewals": [],
            "mail": [],
            "captures": [],
            "expenses": [],
        }
        legacy["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(legacy)}
        legacy_path = self.tmp / "v7.json"
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        legacy_path.chmod(0o600)
        self.assertTrue(app.data.verify_file(legacy_path)["ok"])
        result = app.data.restore_from(legacy_path, apply=True, replace=True, confirm_replace=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["added"]["watched_folders"], 0)
        self.assertEqual(result["added"]["watcher_events"], 0)


if __name__ == "__main__":
    unittest.main()
