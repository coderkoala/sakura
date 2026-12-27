import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from support import make_app

from sakura.contacts import city_today
from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.instant import answer_now
from sakura.renewals import (
    KIND_DEFAULTS,
    RenewalError,
    decorate_renewal,
    format_renewal,
    renewal_summary,
)

REPO = Path(__file__).resolve().parents[1]


class RenewalsCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.sakura_home)
        self.env["SAKURA_CONFIG"] = str(self.sakura_home / "config.toml")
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


class RenewalStoreTests(RenewalsCase):
    def test_metadata_lead_times_status_radar_edit_delete_and_validation(self):
        app = self.open_app()
        store = app.renewals
        today = city_today()
        doc = self.tmp / "passport-scan.pdf"
        doc.write_text("SECRET-DOCUMENT-CONTENT-9999")
        passport = store.add(
            "Passport", kind="passport",
            expires_on=(today + timedelta(days=150)).isoformat(),
            reference="P1234567", file_path=str(doc), notes="renew at embassy",
        )
        licence = store.add(
            "Driving licence", kind="license",
            expires_on=(today + timedelta(days=10)).isoformat(),
        )
        insurance = store.add(
            "Home insurance", kind="insurance",
            expires_on=(today - timedelta(days=2)).isoformat(),
        )
        domain = store.add(
            "example.org", kind="domain",
            expires_on=(today + timedelta(days=120)).isoformat(),
        )
        early = store.add(
            "Passport renewal appointment", kind="passport",
            expires_on=(today + timedelta(days=200)).isoformat(),
            lead_days=250,
        )
        self.assertEqual(passport["lead_days"], KIND_DEFAULTS["passport"])
        self.assertEqual(licence["kind"], "licence")
        self.assertEqual(licence["lead_days"], 60)
        self.assertEqual(early["lead_days"], 250)
        decorated = decorate_renewal(passport, today)
        self.assertEqual(decorated["status"], "due")
        self.assertEqual(decorated["days_until_expiry"], 150)
        self.assertEqual(decorated["alert_on"], (today + timedelta(days=150 - KIND_DEFAULTS["passport"])).isoformat())
        self.assertEqual(decorate_renewal(insurance, today)["status"], "expired")
        self.assertEqual(decorate_renewal(insurance, today)["days_until_expiry"], -2)
        self.assertEqual(decorate_renewal(domain, today)["status"], "later")
        summary = renewal_summary(passport, today)
        self.assertEqual(summary["file_path"], str(doc))
        self.assertIn("due", format_renewal(licence, today))
        self.assertIn("expired", format_renewal(insurance, today))
        # Lists sort by expiry; filters by kind/status.
        all_items = store.list(today=today)
        self.assertEqual(
            [item["id"] for item in all_items],
            [insurance["id"], licence["id"], domain["id"], passport["id"], early["id"]],
        )
        self.assertEqual([item["id"] for item in store.list(kind="passport", today=today)],
                         [passport["id"], early["id"]])
        self.assertEqual([item["id"] for item in store.list(status="expired", today=today)], [insurance["id"]])
        self.assertEqual([item["id"] for item in store.list(status="due", today=today)],
                         [licence["id"], passport["id"], early["id"]])
        # Radar defaults to each item's lead window; within_days overrides.
        radar_ids = [item["id"] for item in store.radar(today=today)]
        self.assertEqual(radar_ids, [insurance["id"], licence["id"], passport["id"], early["id"]])
        self.assertEqual(
            [item["id"] for item in store.radar(today=today, within_days=15)],
            [insurance["id"], licence["id"]],
        )
        self.assertEqual(
            [item["id"] for item in store.radar(today=today, within_days=5)],
            [insurance["id"]],
        )
        self.assertEqual(
            [item["id"] for item in store.radar(today=today, kind="domain")],
            [],
        )
        # Document pointer never reads the pointed-to file contents.
        self.assertNotIn(b"SECRET-DOCUMENT-CONTENT-9999", app.paths.db_path.read_bytes())
        output = format_renewal(passport, today)
        self.assertNotIn("SECRET-DOCUMENT-CONTENT-9999", output)
        # Edit resets calculations; changing kind without lead_days picks the new kind default.
        edited = store.edit(
            licence["id"], kind="domain", expires_on=(today + timedelta(days=5)).isoformat(),
            notes="renew soon", reference="REG-1",
        )
        self.assertEqual(edited["kind"], "domain")
        self.assertEqual(edited["lead_days"], KIND_DEFAULTS["domain"])
        self.assertEqual(decorate_renewal(edited, today)["status"], "due")
        cleared = store.edit(licence["id"], notes="", reference="")
        self.assertEqual((cleared["notes"], cleared["reference"]), ("", ""))
        with self.assertRaises(RenewalError):
            store.edit(licence["id"])
        with self.assertRaises(RenewalError):
            store.edit(licence["id"], unknown=1)
        # Delete is secure.
        self.assertTrue(store.delete(passport["id"]))
        self.assertFalse(store.delete(passport["id"]))
        raw = app.paths.db_path.read_bytes()
        self.assertNotIn(b"P1234567", raw)
        self.assertNotIn(b"renew at embassy", raw)
        with self.assertRaises(RenewalError):
            store.get(999)
        for kwargs in (
            {"item": "", "expires_on": today.isoformat()},
            {"item": "X", "kind": "spaceship", "expires_on": today.isoformat()},
            {"item": "X", "expires_on": "not-a-date"},
            {"item": "X", "kind": "other", "expires_on": today.isoformat(), "lead_days": -1},
            {"item": "X", "kind": "other", "expires_on": today.isoformat(), "lead_days": True},
            {"item": "X", "kind": "other", "expires_on": today.isoformat(), "file_path": str(self.home / ".ssh" / "id_rsa")},
            {"item": "X", "kind": "other", "expires_on": today.isoformat(), "notes": "bad\x00note"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(RenewalError):
                    store.add(**kwargs)


class RenewalCapabilityAndCliTests(RenewalsCase):
    def test_instant_radar_and_verified_capability(self):
        app = self.open_app()
        today = city_today()
        app.renewals.add("Passport", kind="passport", expires_on=(today + timedelta(days=150)).isoformat())
        app.renewals.add("Car insurance", kind="insurance", expires_on=(today + timedelta(days=5)).isoformat())
        answer = answer_now(app, "what renewals are due")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "renewals.radar")
        self.assertIn("Passport", answer.answer)
        self.assertIn("Car insurance", answer.answer)
        self.assertIn("Renewals needing attention", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        within = answer_now(app, "what is expiring in 30 days")
        self.assertIsNotNone(within)
        self.assertIn("Car insurance", within.answer)
        self.assertNotIn("Passport", within.answer)
        self.assertTrue(within.result.verification["passed"])
        result = app.executor.execute("renewals.radar", {}, actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["count"], 2)
        preview = app.executor.execute("renewals.radar", {"within_days": 30}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        self.assertTrue(app.registry.get("renewals.radar").model_local_only)
        # Empty radar answer is clear.
        for item in app.renewals.list(today=today):
            app.renewals.delete(item["id"])
        empty = answer_now(app, "what renewals are due")
        self.assertIsNotNone(empty)
        self.assertIn("No renewals need attention", empty.answer)

    def test_the_model_can_record_an_expiry_from_talking(self):
        app = self.open_app()
        asked = app.executor.execute("renewals.add", {"item": "passport", "expires_on": "2028-03", "kind": "passport"}, actor="model", source="model")
        self.assertEqual(asked.status, "approval_required", asked.error)
        self.assertIn("2028-03-01", asked.preview["effect"])
        app.approvals.approve(asked.approval_id, asked.args_digest)
        done = app.executor.execute("renewals.add", {"item": "passport", "expires_on": "2028-03", "kind": "passport"}, actor="model", source="model", approval_id=asked.approval_id)
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertTrue(done.verification["passed"])
        self.assertEqual([r["item"] for r in app.renewals.list()], ["passport"])
        self.assertEqual(app.renewals.list()[0]["expires_on"], "2028-03-01")
        bad = app.executor.execute("renewals.add", {"item": "x", "expires_on": "whenever"}, actor="model", source="model")
        self.assertEqual(bad.status, "denied")

    def test_cli_add_list_radar_show_edit_delete_and_errors(self):
        today = city_today()
        doc = self.tmp / "insurance.pdf"
        doc.write_text("PRIVATE-POLICY-CONTENT")
        expires = (today + timedelta(days=12)).isoformat()
        res = self.run_cli(
            "renewals", "add", "Home insurance", "--kind", "insurance",
            "--expires", expires, "--reference", "POL-77",
            "--file", str(doc), "--notes", "annual policy", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        added = json.loads(res.stdout)
        self.assertEqual(added["kind"], "insurance")
        self.assertEqual(added["lead_days"], 30)
        self.assertEqual(added["status"], "due")
        self.assertEqual(added["days_until_expiry"], 12)
        self.assertNotIn("PRIVATE-POLICY-CONTENT", res.stdout)
        res = self.run_cli("renewals", "list", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 1)
        res = self.run_cli("renewals", "radar", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        radar = json.loads(res.stdout)
        self.assertEqual(radar["status"], "succeeded")
        self.assertTrue(radar["verification"]["passed"])
        self.assertEqual(radar["output"]["items"][0]["item"], "Home insurance")
        res = self.run_cli("renewals", "radar", "--within-days", "5", "--json")
        self.assertEqual(json.loads(res.stdout)["output"]["count"], 0)
        res = self.run_cli("renewals", "show", str(added["id"]))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Home insurance", res.stdout)
        self.assertNotIn("PRIVATE-POLICY-CONTENT", res.stdout)
        # Edit moves it far out so radar is empty, then back into the alert window.
        far = (today + timedelta(days=200)).isoformat()
        res = self.run_cli("renewals", "edit", str(added["id"]), "--expires", far, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "later")
        res = self.run_cli("renewals", "radar", "--json")
        self.assertEqual(json.loads(res.stdout)["output"]["count"], 0)
        res = self.run_cli("renewals", "edit", str(added["id"]), "--expires", expires, "--notes", "", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["notes"], "")
        res = self.run_cli("renewals", "delete", str(added["id"]), "--json")
        self.assertTrue(json.loads(res.stdout)["deleted"])
        res = self.run_cli("renewals", "add", "Bad", "--kind", "spaceship", "--expires", expires)
        self.assertEqual(res.returncode, 1)
        self.assertIn("kind", res.stderr)
        res = self.run_cli("renewals", "add", "Bad", "--expires", expires, "--file", str(self.home / ".ssh" / "id_rsa"))
        self.assertEqual(res.returncode, 1)
        self.assertIn("sensitive", res.stderr)
        res = self.run_cli("renewals", "edit", "999", "--expires", expires)
        self.assertEqual(res.returncode, 1)


class RenewalDataBundleTests(RenewalsCase):
    def test_bundle_v5_roundtrip_delete_restore_and_v4_legacy(self):
        app = self.open_app()
        today = city_today()
        app.renewals.add("Passport", kind="passport", expires_on=(today + timedelta(days=100)).isoformat(), file_path="/tmp/example-passport.pdf")
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v12")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(len(bundle["renewals"]), 1)
        path = self.tmp / "bundle.json"
        app.data.export_to(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"]["renewals"], 1)
        self.assertTrue(app.data.verify_live()["ok"])
        deleted = app.data.delete("renewals", apply=True)
        self.assertEqual((deleted["applied"], deleted["renewals"]), (True, 1))
        self.assertEqual(app.renewals.export_data(), [])
        restored = app.data.restore_from(path, apply=True)
        self.assertEqual(restored["added"]["renewals"], 1)
        self.assertEqual(app.renewals.list()[0]["item"], "Passport")
        again = app.data.restore_from(path, apply=True)
        self.assertEqual(again["renewals"]["to_add"], 0)
        app.renewals.add("Extra", kind="domain", expires_on=(today + timedelta(days=50)).isoformat())
        with self.assertRaises(DataError):
            app.data.restore_from(path, apply=True, replace=True)
        replaced = app.data.restore_from(path, apply=True, replace=True, confirm_replace=True)
        self.assertEqual(replaced["added"]["renewals"], 1)
        self.assertEqual(len(app.renewals.list()), 1)
        bad = app.data.export_data()
        bad["renewals"][0]["kind"] = "spaceship"
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        legacy = {
            "schema_version": "sakura.data-export/v4",
            "exported_at": "2026-12-26T10:00:00+00:00",
            "memories": [],
            "conversations": [],
            "contacts": [],
            "drafts": [],
            "waiting": [],
            "commitments": [],
        }
        legacy["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(legacy)}
        legacy_path = self.tmp / "v4.json"
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        legacy_path.chmod(0o600)
        self.assertTrue(app.data.verify_file(legacy_path)["ok"])
        result = app.data.restore_from(legacy_path, apply=True, replace=True, confirm_replace=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["added"]["renewals"], 0)


if __name__ == "__main__":
    unittest.main()
