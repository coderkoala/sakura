"""Step 5: read-only check-ups (computer, disk, backup, project, log, compare)."""

import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from support import make_app, write_executable
from test_offline_ux import unreachable_config

from sakura import checkups
from sakura.cli_common import _run_dispatch
from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.namespace import route_argv, route_text


def bundle_digest(payload):
    body = {key: value for key, value in payload.items() if key != "integrity"}
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def make_xlsx(path, rows):
    shared = []
    sheet_rows = []
    for row_number, row in enumerate(rows, 1):
        cells = []
        for column, value in enumerate(row):
            ref = f"{chr(ord('A') + column)}{row_number}"
            index = len(shared)
            shared.append(value)
            cells.append(f'<c r="{ref}" t="s"><v>{index}</v></c>')
        sheet_rows.append(f'<row r="{row_number}">{"".join(cells)}</row>')
    files = {
        "[Content_Types].xml": """<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>""",
        "xl/workbook.xml": """<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>""",
        "xl/_rels/workbook.xml.rels": """<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>""",
        "xl/sharedStrings.xml": '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{value}</t></si>" for value in shared)
        + "</sst>",
        "xl/worksheets/sheet1.xml": '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        + "".join(sheet_rows)
        + "</sheetData></worksheet>",
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)


class Step5Case(unittest.TestCase):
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
        self.failed_file = self.tmp / "fake_failed.txt"
        self.journal_file = self.tmp / "fake_journal.txt"
        self.failed_file.write_text("")
        self.journal_file.write_text("")
        write_executable(
            self.fakebin / "systemctl",
            f"""#!/bin/sh
if [ "$1" = "--failed" ]; then
  cat '{self.failed_file}'
else
  printf 'loaded\\n'
fi
""",
        )
        write_executable(self.fakebin / "journalctl", f"#!/bin/sh\ncat '{self.journal_file}'\n")
        self.path = f"{self.fakebin}:/usr/bin:/bin"
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": self.path})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)
        self.app = make_app(self.tmp, config=unreachable_config())
        self.addCleanup(self.app.close)

    def normal_status(self, *, disk_percent=40.0, memory_ratio=0.6):
        total = 100 * 1024**3
        mem_total = 8 * 1024**3
        mem_available = int(mem_total * memory_ratio)
        used = int(total * disk_percent / 100)
        return {
            "timestamp": "2026-12-25T10:00:00+00:00",
            "memory": {
                "total_bytes": mem_total,
                "available_bytes": mem_available,
                "swap_total_bytes": 0,
                "swap_free_bytes": 0,
            },
            "disk": {"mount": "/", "total_bytes": total, "free_bytes": total - used},
            "filesystems": [
                {
                    "mount": "/",
                    "device": "/dev/test",
                    "fstype": "ext4",
                    "total_bytes": total,
                    "free_bytes": total - used,
                    "used_bytes": used,
                }
            ],
            "gpus": [],
        }


class SensorTests(unittest.TestCase):
    def test_sensors_give_thousandths_of_a_degree(self):
        with tempfile.TemporaryDirectory() as folder:
            chip = Path(folder) / "hwmon" / "hwmon3"
            chip.mkdir(parents=True)
            (chip / "name").write_text("k10temp\n")
            for number, raw in (("1", "42750\n"), ("2", "61000\n"), ("3", "900000\n"), ("4", "nothing\n")):
                (chip / f"temp{number}_input").write_text(raw)
            self.assertEqual([checkups._read_temperature(chip / f"temp{number}_input") for number in "1234"], [42.8, 61.0, None, None])
            self.assertEqual(checkups.processor_temperature(Path(folder)), 61.0)
            (chip / "name").write_text("nvme\n")
            self.assertIsNone(checkups.processor_temperature(Path(folder)))


class CheckupTests(Step5Case):
    def answer(self, text):
        return answer_now(self.app, text)

    def run_checkup(self, *, status, temperatures=None):
        with mock.patch.object(checkups, "collect_status", return_value=status):
            with mock.patch.object(checkups, "_thermal_readings", return_value=temperatures or []):
                return self.answer("is this computer all right")

    def test_verdict_first_findings_and_next_step(self):
        self.failed_file.write_text(
            "apport@1.service loaded failed failed first\napport@2.service loaded failed failed second\n"
        )
        self.journal_file.write_text(
            "2026-12-25T10:00:00+0000 host kernel: ERROR disk refused write\n"
            "2026-12-25T10:00:01+0000 host app[1]: failed to start\n"
        )
        result = self.run_checkup(status=self.normal_status(), temperatures=[])
        self.assertIsNotNone(result)
        self.assertEqual(result.capability_id, "system.checkup")
        lines = result.lines
        self.assertTrue(lines[0].startswith("Verdict:"), lines)
        self.assertIn("needs attention", lines[0])
        findings = [line for line in lines if line.startswith("Finding:")]
        self.assertGreaterEqual(len(findings), 2)
        self.assertLessEqual(len(findings), 5)
        text = "\n".join(lines)
        self.assertIn("1 failed service: apport@.service (2 times since the last start)", text)
        self.assertIn("apport@1.service", text)
        self.assertIn("2 log errors in the last 24 hours", text)
        self.assertIn("Next step:", lines[-1])
        self.assertEqual(result.result.status, "succeeded")
        self.assertTrue(result.result.verification["passed"])

    def test_all_right_when_nothing_is_wrong(self):
        result = self.run_checkup(status=self.normal_status(), temperatures=[{"source": "thermal", "label": "cpu", "temperature_c": 45.0}])
        self.assertIsNotNone(result)
        text = "\n".join(result.lines)
        self.assertTrue(result.lines[0].startswith("Verdict: all right"), result.lines)
        self.assertIn("Finding: none", text)
        self.assertIn("temperature 45°C", text)
        self.assertIn("Next step: nothing needed now", text)

    def test_disk_memory_temperature_services_and_logs_all_count(self):
        status = self.normal_status(disk_percent=97.0, memory_ratio=0.03)
        self.failed_file.write_text("broken.service loaded failed failed broken\n")
        self.journal_file.write_text("one error here\n")
        temps = [{"source": "thermal", "label": "package", "temperature_c": 99.0}]
        result = self.run_checkup(status=status, temperatures=temps)
        lines = result.lines
        text = "\n".join(lines)
        self.assertTrue(lines[0].startswith("Verdict: needs help soon"), lines)
        self.assertIn("Disk space is low", text)
        self.assertIn("97% full", text)
        self.assertIn("Memory is low", text)
        self.assertIn("Temperature stays high: 99°C", text)
        self.assertIn("1 failed service", text)
        self.assertIn("1 log error", text)
        self.assertEqual(sum(line.startswith("Finding:") for line in lines), 5)
        self.assertIn("Next step:", lines[-1])

    def test_answer_never_shows_more_than_five_findings(self):
        fake = {
            "status": "problem",
            "unavailable": [],
            "findings": [
                {"severity": "critical" if index == 0 else "warning", "summary": f"issue {index}", "next": "act"}
                for index in range(9)
            ],
            "next_step": "act",
        }
        lines = checkups._checkup_answer(None, {}, fake)
        self.assertEqual(sum(line.startswith("Finding:") for line in lines), 5)

    @mock.patch.object(checkups, "_thermal_readings", new=lambda: [])  # the full check itself heats this computer
    def test_gateway_and_dispatch_checkup_routes_give_the_short_verdict(self):
        self.failed_file.write_text("broken@1.service loaded failed failed broken\n")
        self.journal_file.write_text("2026-12-25T10:00:00+0000 host kernel: ERROR disk refused write\n")
        output = []
        gateway = Gateway(self.app, input_fn=lambda prompt: "", output_fn=output.append, interactive=False)
        gateway.handle_line("?checkup")
        text = "\n".join(output)
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("Verdict: needs attention"), lines)
        self.assertIn("Finding:", text)
        self.assertIn("Next step:", text)
        self.assertIn("provenance: user -> deterministic capability (system.checkup); executed; verified", text)
        self.assertNotIn('"filesystems"', text)
        self.assertNotIn("Execution: system.checkup", text)

        output.clear()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = _run_dispatch(self.app, ["?checkup"], dry_run=False, approval_id=None, json_output=False)
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertTrue(text.splitlines()[0].startswith("Verdict: needs attention"), text)
        self.assertIn("Next step:", text)
        self.assertNotIn('"filesystems"', text)
        self.assertIn("provenance: user -> deterministic capability (system.checkup); executed; verified", text)

    def test_unavailable_probe_is_named_not_hidden(self):
        with mock.patch.object(checkups, "_failed_services", return_value={"available": False, "reason": "no systemd", "units": []}):
            with mock.patch.object(checkups, "_recent_log_errors", return_value={"available": False, "reason": "no journal", "count": 0, "latest": ""}):
                result = self.run_checkup(status=self.normal_status(), temperatures=[])
        text = "\n".join(result.lines)
        self.assertIn("failed services, log errors", text)
        self.assertIn("Not checked: temperature, failed services, log errors", text)
        self.assertNotIn("no failed services", text)


class DiskSpaceTests(Step5Case):
    def test_what_fills_the_disk_lists_largest_and_never_shows_private_paths(self):
        (self.home / ".cache").mkdir()
        (self.home / ".cache" / "big.bin").write_bytes(b"x" * (3 * 1024 * 1024))
        (self.home / "Documents").mkdir()
        (self.home / "Documents" / "notes.txt").write_bytes(b"y" * 4096)
        (self.home / "top.bin").write_bytes(b"z" * (2 * 1024 * 1024))
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh" / "id_rsa").write_bytes(b"secret" * 500000)
        result = answer_now(self.app, "what fills the disk")
        self.assertIsNotNone(result)
        self.assertEqual(result.capability_id, "disk.space")
        text = result.answer
        self.assertIn("Disk /", text)
        self.assertIn(f"Largest in {self.home}", text)
        self.assertIn(".cache 3.0 MiB", text)
        self.assertIn("Documents 4.0 KiB", text)
        self.assertLess(text.index(".cache 3.0 MiB"), text.index("Documents 4.0 KiB"))
        self.assertIn("Largest files:", text)
        self.assertIn("big.bin", text)
        self.assertNotIn(".ssh", text)
        self.assertNotIn("id_rsa", text)
        self.assertIn("Nothing was changed.", text)
        self.assertEqual(result.result.status, "succeeded", result.result.error)
        self.assertTrue(result.result.verification["passed"])

    def test_routes_and_sensitive_path_refusal(self):
        route = route_argv(["?disk", str(self.work)])
        self.assertEqual((route.capability_id, route.args), ("disk.space", {"path": str(self.work)}))
        self.assertEqual(route_argv(["?checkup"]).capability_id, "system.checkup")
        refused = self.app.executor.execute("disk.space", {"path": str(self.home / ".ssh")})
        self.assertNotEqual(refused.status, "succeeded")


class BackupCheckTests(Step5Case):
    def test_readable_export_checksum_and_corrupt_file_detected(self):
        payload = {
            "schema_version": "sakura.data-export/v1",
            "exported_at": "2026-12-24T10:00:00+00:00",
            "memories": [{"scope": "user", "content": "one note"}],
            "conversations": [{"conversation_id": "conv_1", "messages": []}],
        }
        payload["integrity"] = {"algorithm": "sha256", "digest": bundle_digest(payload)}
        path = self.home / "sakura-backup.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        os.chmod(path, 0o600)
        good = answer_now(self.app, "can my last backup be read")
        self.assertIsNotNone(good)
        self.assertEqual(good.capability_id, "backup.check")
        self.assertIn("Backup check: READABLE", good.answer)
        self.assertIn("JSON valid", good.answer)
        self.assertIn("SHA-256 integrity matches", good.answer)
        self.assertIn("1 memories and 1 conversations", good.answer)
        self.assertIn("sakura data restore", good.answer)
        self.assertEqual(good.result.status, "succeeded", good.result.error)
        self.assertTrue(good.result.verification["passed"])

        payload["memories"][0]["content"] = "tampered"
        path.write_text(json.dumps(payload), encoding="utf-8")
        bad = answer_now(self.app, "is my last backup readable")
        self.assertIn("Backup check: NOT READABLE", bad.answer)
        self.assertIn("checksum mismatch", bad.answer)
        self.assertIn("Next step:", bad.answer)

    def test_zip_archive_and_missing_backup(self):
        missing = answer_now(self.app, "is my backup readable")
        self.assertIn("Backup check: no backup found", missing.answer)
        backups = self.home / "backups"
        backups.mkdir()
        archive_path = backups / "sakura-backup.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("note.txt", "hello")
        good = answer_now(self.app, "is the backup readable")
        self.assertIn("Backup check: READABLE", good.answer)
        self.assertIn("ZIP archive opens (1 entries, CRC OK)", good.answer)
        self.assertIn("Nothing was changed.", good.answer)
        archive_path.write_bytes(b"PK\x03\x04 this is not a complete zip file")
        bad = answer_now(self.app, "is the backup readable")
        self.assertIn("Backup check: NOT READABLE", bad.answer)
        self.assertIn("Reason:", bad.answer)


class ProjectOverviewTests(Step5Case):
    def git(self, *args):
        subprocess.run(["git", "-C", str(self.work), *args], check=True, capture_output=True, text=True)

    def test_git_project_branch_commit_and_uncommitted_changes(self):
        self.git("init", "-q")
        self.git("config", "user.email", "owner@example.test")
        self.git("config", "user.name", "Owner")
        (self.work / "tracked.txt").write_text("one\n")
        self.git("add", "tracked.txt")
        self.git("commit", "-q", "-m", "first useful commit")
        (self.work / "tracked.txt").write_text("two\n")
        (self.work / "notes.txt").write_text("todo\n")
        result = answer_now(self.app, "what is going on in this project")
        self.assertIsNotNone(result)
        self.assertEqual(result.capability_id, "project.overview")
        text = result.answer
        self.assertIn("git branch", text)
        self.assertIn("Latest commit:", text)
        self.assertIn("first useful commit", text)
        self.assertIn("Uncommitted changes: 2", text)
        self.assertIn("notes.txt", text)
        self.assertIn("Next step:", text)
        self.assertEqual(result.result.status, "succeeded", result.result.error)
        self.assertTrue(result.result.verification["passed"])

    def test_non_git_folder_and_route(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "README.md").write_text("hello\n")
        os.chdir(plain)
        result = answer_now(self.app, "what is happening in this project")
        self.assertIn("not a git repository", result.answer)
        self.assertIn("README.md", result.answer)
        self.assertEqual(route_argv(["?project", str(plain)]).args, {"path": str(plain)})


class LogCheckTests(Step5Case):
    def test_log_file_summarizes_errors_and_warnings(self):
        log = self.work / "app.log"
        log.write_text(
            "INFO started\n"
            "ERROR database refused connection\n"
            "WARNING retrying in 5 seconds\n"
            "INFO done\n"
        )
        result = self.app.executor.execute("log.check", {"target": str(log)})
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        lines = self.app.registry.get("log.check").answer_fn(self.app.executor.context(), {}, result.output)
        text = "\n".join(lines)
        self.assertIn("1 error, 1 warning", text)
        self.assertIn("ERROR database refused connection", text)
        self.assertIn("WARNING retrying", text)
        self.assertIn("Nothing was changed.", text)

    def test_app_journal_by_name_and_sensitive_path_refused(self):
        self.journal_file.write_text(
            "2026-12-25T10:00:00+0000 host app[1]: ERROR crashed on start\n"
            "2026-12-25T10:00:01+0000 host app[1]: warning memory low\n"
            "2026-12-25T10:00:02+0000 host app[1]: INFO healthy\n"
        )
        result = answer_now(self.app, "what does the app log say")
        self.assertIsNotNone(result)
        self.assertEqual(result.capability_id, "log.check")
        self.assertIn("systemd unit app", result.answer)
        self.assertIn("1 error, 1 warning", result.answer)
        self.assertIn("ERROR crashed on start", result.answer)
        self.assertEqual(route_argv(["?log", "app"]).args, {"target": "app"})
        refused = self.app.executor.execute("log.check", {"target": str(self.home / ".ssh" / "id_rsa")})
        self.assertNotEqual(refused.status, "succeeded")


class CompareTests(Step5Case):
    def test_text_documents_line_differences(self):
        (self.work / "old.txt").write_text("alpha\nbeta\ngamma\n")
        (self.work / "new.txt").write_text("alpha\nBETA\ngamma\ndelta\n")
        result = answer_now(self.app, "compare old.txt and new.txt")
        self.assertIsNotNone(result)
        self.assertEqual(result.capability_id, "docs.compare")
        text = result.answer
        self.assertIn("different", text)
        self.assertIn("Lines: 3 vs 4; 2 added, 1 removed", text)
        self.assertIn("- line 2: beta", text)
        self.assertIn("+ line 2: BETA", text)
        self.assertIn("+ line 4: delta", text)
        self.assertIn("Nothing was changed.", text)
        self.assertEqual(result.result.status, "succeeded", result.result.error)
        self.assertTrue(result.result.verification["passed"])
        (self.work / "same.txt").write_text("alpha\nbeta\ngamma\n")
        same = answer_now(self.app, "compare old.txt and same.txt")
        self.assertIn("identical", same.answer)

    def test_csv_and_xlsx_spreadsheet_differences(self):
        (self.work / "left.csv").write_text("name,count\na,1\nb,2\n")
        (self.work / "right.csv").write_text("name,count\na,1\nb,3\nc,4\n")
        csv_result = answer_now(self.app, "compare left.csv and right.csv")
        self.assertIsNotNone(csv_result)
        self.assertIn("different", csv_result.answer)
        self.assertIn("3 difference(s)", csv_result.answer)
        self.assertIn('left "2" -> right "3"', csv_result.answer)
        self.assertIn('added "c"', csv_result.answer)

        make_xlsx(self.work / "one.xlsx", [["name", "count"], ["a", "1"], ["b", "2"]])
        make_xlsx(self.work / "two.xlsx", [["name", "count"], ["a", "1"], ["b", "9"]])
        xlsx_result = answer_now(self.app, "compare one.xlsx and two.xlsx")
        self.assertIsNotNone(xlsx_result)
        self.assertIn("Sheet1", xlsx_result.answer)
        self.assertIn("Sheet1!B3", xlsx_result.answer)
        self.assertIn('left "2" -> right "9"', xlsx_result.answer)

    def test_mixed_pair_and_sensitive_files_refused(self):
        (self.work / "a.txt").write_text("x\n")
        (self.work / "b.csv").write_text("x\n")
        mixed = self.app.executor.execute("docs.compare", {"left": str(self.work / "a.txt"), "right": str(self.work / "b.csv")})
        self.assertNotEqual(mixed.status, "succeeded")
        self.assertIn("cannot compare", str(mixed.error))
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh" / "a").write_text("secret one\n")
        (self.home / ".ssh" / "b").write_text("secret two\n")
        refused = self.app.executor.execute("docs.compare", {"left": str(self.home / ".ssh" / "a"), "right": str(self.home / ".ssh" / "b")})
        self.assertNotEqual(refused.status, "succeeded")
        self.assertIn("sensitive", str(refused.error).lower())

    def test_route_quotes_and_extra_routes(self):
        route = route_text('?compare "my report.txt" "final.txt"')
        self.assertEqual(route.capability_id, "docs.compare")
        self.assertEqual(route.args, {"left": "my report.txt", "right": "final.txt"})
        self.assertEqual(route_argv(["?backup"]).capability_id, "backup.check")
        self.assertEqual(route_argv(["?compare", "a", "b"]).capability_id, "docs.compare")


if __name__ == "__main__":
    unittest.main()
