import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from support import make_app

from sakura.contacts import ContactAmbiguous, ContactError, ContactNotFound, ContactStore
from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.instant import answer_now

REPO = Path(__file__).resolve().parents[1]


class ContactsCase(unittest.TestCase):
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


class ContactsStoreTests(ContactsCase):
    def test_add_search_card_edit_alias_ambiguous_and_delete(self):
        app = self.open_app()
        store = app.contacts
        today = date.today()
        priya = store.add(
            "Priya Sharma",
            aliases=["Priya", "PS"],
            emails=["Priya@Example.com", "priya@example.com"],
            phones=["+977-98-0000-0000"],
            org="Acme",
            role="Product lead",
            how_met="met at a conference",
            notes="prefers tea; kids: Maya",
            timezone="Asia/Kathmandu",
            language="Nepali",
            reply_latency_hours=4,
            last_contacted=(today - timedelta(days=4)).isoformat(),
            birthday="05-14",
            cadence_weeks=2,
            tags=["work", "work"],
            vip=True,
        )
        self.assertEqual(priya["emails"], ["Priya@Example.com"])
        self.assertEqual(priya["tags"], ["work"])
        self.assertTrue(priya["vip"])
        self.assertEqual(store.count(), 1)
        self.assertEqual(store.resolve("Priya")["id"], priya["id"])
        self.assertEqual(store.resolve("priya@example.com")["id"], priya["id"])
        card = store.card("Priya", today=today)
        self.assertEqual(card["last_spoke_days_ago"], 4)
        self.assertEqual(card["reach_out_due"], (today + timedelta(days=10)).isoformat())
        self.assertIsNone(card["reach_out_overdue_days"])
        self.assertIn("kids: Maya", card["notes"])

        self.assertEqual([item["id"] for item in store.search("Priya")], [priya["id"]])
        self.assertEqual([item["id"] for item in store.search("Acme")], [priya["id"]])
        self.assertEqual([item["id"] for item in store.search("Maya")], [priya["id"]])
        self.assertEqual(store.search("unrelated words"), [])

        edited = store.edit(
            priya["id"], org="Acme Labs", notes="", cadence_weeks=0,
            last_contacted=(today - timedelta(days=1)).isoformat(),
        )
        self.assertEqual(edited["org"], "Acme Labs")
        self.assertEqual(edited["notes"], "")
        self.assertEqual(edited["cadence_weeks"], 0)
        self.assertIsNone(store.card("Priya", today=today)["reach_out_due"])
        self.assertEqual(store.search("Maya"), [])

        second = store.add("Priya Patel", aliases=["Priya"], emails=["priya.patel@example.com"])
        with self.assertRaises(ContactAmbiguous) as caught:
            store.resolve("Priya")
        self.assertEqual({item["id"] for item in caught.exception.matches}, {priya["id"], second["id"]})
        self.assertEqual(store.resolve(str(second["id"]))["id"], second["id"])
        with self.assertRaises(ContactNotFound):
            store.resolve("Nobody")

        self.assertTrue(store.delete(priya["id"]))
        self.assertFalse(store.delete(priya["id"]))
        self.assertEqual(store.search("Acme Labs"), [])
        self.assertTrue(app.data.verify_live()["ok"])
        raw = app.paths.db_path.read_bytes()
        self.assertNotIn(b"kids: Maya", raw)
        self.assertNotIn(b"Priya Sharma", raw)

    def test_validation_rejects_bad_contacts_and_clear_errors(self):
        app = self.open_app()
        store: ContactStore = app.contacts
        for kwargs in (
            {"name": ""},
            {"name": "X", "emails": ["not-an-email"]},
            {"name": "X", "phones": ["abc"]},
            {"name": "X", "timezone": "Mars/Olympus"},
            {"name": "X", "birthday": "02-31"},
            {"name": "X", "birthday": "5-14"},
            {"name": "X", "last_contacted": "yesterday"},
            {"name": "X", "reply_latency_hours": 0},
            {"name": "X", "cadence_weeks": -1},
            {"name": "X", "notes": "bad\x00note"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ContactError):
                    store.add(**kwargs)
        item = store.add("X")
        with self.assertRaises(ContactError):
            store.edit(item["id"], unknown=1)
        with self.assertRaises(ContactNotFound):
            store.get(9999)
        with self.assertRaises(ContactError):
            store.add("Line\nBreak")
        self.assertEqual(store.count(), 1)

    def test_reach_out_cadence_due_list(self):
        app = self.open_app()
        store = app.contacts
        today = date.today()
        overdue = store.add(
            "Overdue Olive", cadence_weeks=2,
            last_contacted=(today - timedelta(days=21)).isoformat(),
        )
        today_due = store.add(
            "Today Tara", cadence_weeks=2,
            last_contacted=(today - timedelta(days=14)).isoformat(),
        )
        soon = store.add(
            "Soon Sam", cadence_weeks=1,
            last_contacted=(today - timedelta(days=3)).isoformat(),
        )
        later = store.add(
            "Later Lee", cadence_weeks=4,
            last_contacted=today.isoformat(),
        )
        never = store.add("Never Nina", cadence_weeks=1)
        store.add("No Cadence Ned")
        due_today = store.due(today=today)
        self.assertEqual([item["id"] for item in due_today], [overdue["id"], today_due["id"]])
        self.assertEqual(due_today[0]["reach_out_overdue_days"], 7)
        self.assertEqual(due_today[1]["reach_out_overdue_days"], 0)
        self.assertNotIn(never["id"], [item["id"] for item in due_today])
        within = store.due(today=today, within_days=4)
        self.assertIn(soon["id"], [item["id"] for item in within])
        self.assertNotIn(later["id"], [item["id"] for item in within])
        # A never-contacted contact is due after its cadence from when it was added.
        old = store.add(
            "Old Omar", cadence_weeks=1,
            now=(datetime.now(timezone.utc) - timedelta(days=10)).isoformat(timespec="seconds"),
        )
        self.assertIn(old["id"], [item["id"] for item in store.due(today=today)])


class ContactsCliAndCapabilityTests(ContactsCase):
    def test_cli_contacts_add_show_search_edit_due_list_delete(self):
        today = date.today()
        res = self.run_cli(
            "contacts", "add", "Priya Sharma",
            "--alias", "Priya", "--email", "priya@example.com",
            "--phone", "+977-98-0000-0000", "--org", "Acme", "--role", "Product lead",
            "--how-met", "met at conference", "--notes", "prefers tea",
            "--timezone", "Asia/Kathmandu", "--language", "Nepali",
            "--reply-latency-hours", "4", "--last-contacted", "today",
            "--birthday", "05-14", "--cadence-weeks", "2", "--tag", "work",
            "--vip", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        created = json.loads(res.stdout)
        self.assertEqual(created["name"], "Priya Sharma")
        self.assertEqual(created["emails"], ["priya@example.com"])
        res = self.run_cli("contacts", "show", "Priya", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        card = json.loads(res.stdout)
        self.assertEqual(card["org"], "Acme")
        self.assertEqual(card["last_spoke_days_ago"], 0)
        self.assertEqual(card["reach_out_due"], (today + timedelta(weeks=2)).isoformat())
        res = self.run_cli("contacts", "show", "Priya")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Priya Sharma (VIP)", res.stdout)
        self.assertIn("Remember: prefers tea", res.stdout)
        res = self.run_cli("contacts", "search", "Acme", "--json")
        self.assertEqual([item["id"] for item in json.loads(res.stdout)], [created["id"]])
        res = self.run_cli("contacts", "list", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 1)
        res = self.run_cli(
            "contacts", "edit", "Priya", "--org", "Acme Labs",
            "--clear", "notes", "--clear", "birthday", "--cadence-weeks", "0",
            "--last-contacted", "yesterday", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        edited = json.loads(res.stdout)
        self.assertEqual(edited["org"], "Acme Labs")
        self.assertEqual(edited["notes"], "")
        self.assertIsNone(edited["birthday"])
        self.assertEqual(edited["cadence_weeks"], 0)
        self.assertEqual(edited["last_contacted"], (today - timedelta(days=1)).isoformat())
        # Make it overdue and check the due command and instant answer.
        res = self.run_cli(
            "contacts", "edit", "Priya", "--cadence-weeks", "1",
            "--last-contacted", (today - timedelta(days=10)).isoformat(), "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("contacts", "due", "--json")
        due = json.loads(res.stdout)
        self.assertEqual([item["id"] for item in due], [created["id"]])
        self.assertEqual(due[0]["reach_out_overdue_days"], 3)
        res = self.run_cli("contacts", "delete", "Priya", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["deleted"])
        res = self.run_cli("contacts", "show", "Priya")
        self.assertEqual(res.returncode, 1)
        self.assertIn("no contact matches", res.stderr)
        res = self.run_cli("contacts", "add", "Bad", "--email", "nope", "--json")
        self.assertEqual(res.returncode, 1)
        self.assertIn("invalid email", res.stderr)
        res = self.run_cli("contacts", "edit", "Nobody")
        self.assertEqual(res.returncode, 1)
        res = self.run_cli("contacts", "add", "Bad Date", "--last-contacted", "2026-99-99", "--json")
        self.assertEqual(res.returncode, 1)

    def test_instant_answers_and_typed_capabilities_with_verification(self):
        app = self.open_app()
        today = date.today()
        priya = app.contacts.add(
            "Priya Sharma", aliases=["Priya"], emails=["priya@example.com"],
            org="Acme", role="Product lead", how_met="conference",
            notes="prefers tea", timezone="Asia/Kathmandu", language="Nepali",
            reply_latency_hours=4, last_contacted=(today - timedelta(days=21)).isoformat(),
            cadence_weeks=2, vip=True,
        )
        answer = answer_now(app, "who is Priya")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "contacts.card")
        self.assertIn("Priya Sharma (VIP)", answer.answer)
        self.assertIn("Email: priya@example.com", answer.answer)
        self.assertIn("Last spoke:", answer.answer)
        self.assertIn("(21 days ago)", answer.answer)
        self.assertIn("Asia/Kathmandu / Nepali", answer.answer)
        self.assertIn("7 day(s) overdue", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        self.assertEqual(answer.result.status, "succeeded")

        find = answer_now(app, "look up contact Priya")
        self.assertIsNotNone(find)
        self.assertEqual(find.capability_id, "contacts.find")
        self.assertIn("Priya Sharma", find.answer)
        self.assertTrue(find.result.verification["passed"])
        self.assertIsNone(answer_now(app, "who is Nobody At All"))

        due = answer_now(app, "who should I reach out to")
        self.assertIsNotNone(due)
        self.assertEqual(due.capability_id, "contacts.due")
        self.assertIn("Priya Sharma", due.answer)
        self.assertIn("7 day(s) overdue", due.answer)
        self.assertTrue(due.result.verification["passed"])

        # Ambiguous names do not pick one silently.
        app.contacts.add("Priya Patel", aliases=["Priya"], emails=["priya.patel@example.com"])
        ambiguous = answer_now(app, "who is Priya")
        self.assertIsNotNone(ambiguous)
        self.assertIn("More than one contact matches", ambiguous.answer)
        self.assertIn("Priya Patel", ambiguous.answer)

        # A model gets read-only typed tools; verification fails if the store changes mid-check.
        result = app.executor.execute(
            "contacts.find", {"query": "Acme"}, actor="model", source="model"
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["contacts"][0]["id"], priya["id"])
        preview = app.executor.execute(
            "contacts.card", {"name": "Priya"}, dry_run=True
        )
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        self.assertTrue(app.registry.get("contacts.find").model_local_only)
        # Missing contact is a normal failed-by-nothing lookup: capability succeeds with found=false.
        missing = app.executor.execute("contacts.card", {"name": "Nobody"}, actor="user", source="cli")
        self.assertEqual(missing.status, "succeeded", missing.error)
        self.assertFalse(missing.output["found"])
        self.assertFalse(missing.output["ambiguous"])


class ContactsDataBundleTests(ContactsCase):
    def test_bundle_export_verify_restore_and_delete_contacts(self):
        app = self.open_app()
        app.contacts.add(
            "Priya Sharma", emails=["priya@example.com"], org="Acme",
            notes="prefers tea", timezone="Asia/Kathmandu",
        )
        app.memory.add("user", "normal note")
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v11")
        self.assertEqual(len(bundle["contacts"]), 1)
        bundle_path = self.tmp / "bundle.json"
        app.data.export_to(bundle_path)
        self.assertEqual(stat.S_IMODE(bundle_path.stat().st_mode), 0o600)
        report = app.data.verify_file(bundle_path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"]["contacts"], 1)
        self.assertTrue(app.data.verify_live()["ok"])
        preview = app.data.delete("contacts", apply=False)
        self.assertEqual(preview["contacts"], 1)
        deleted = app.data.delete("contacts", apply=True)
        self.assertTrue(deleted["applied"])
        self.assertEqual(app.contacts.count(), 0)
        self.assertEqual(app.data.restore_from(bundle_path, apply=True)["contacts"]["to_add"], 1)
        self.assertEqual(app.contacts.search("Priya")[0]["org"], "Acme")
        # Merge a second time skips the existing contact.
        again = app.data.restore_from(bundle_path, apply=True)
        self.assertEqual(again["contacts"]["to_add"], 0)
        self.assertEqual(again["contacts"]["skipped_existing"], 1)
        # Replace deletes contacts not in the bundle when explicitly confirmed.
        app.contacts.add("Extra Person")
        with self.assertRaises(DataError):
            app.data.restore_from(bundle_path, apply=True, replace=True)
        replaced = app.data.restore_from(
            bundle_path, apply=True, replace=True, confirm_replace=True
        )
        self.assertEqual(replaced["added"]["contacts"], 1)
        self.assertIsNone((app.contacts.search("Extra Person") or [None])[0])
        self.assertTrue(app.data.verify_live()["ok"])
        # Invalid contact in a correctly signed bundle fails before any writes.
        bad = app.data.export_data()
        bad["contacts"].append(
            {
                "name": "Broken", "aliases": [], "emails": ["bad"], "phones": [],
                "org": "", "role": "", "how_met": "", "notes": "", "timezone": "",
                "language": "", "reply_latency_hours": None, "last_contacted": None,
                "birthday": None, "cadence_weeks": 0, "tags": [], "vip": False,
                "created_at": "2026-12-25T00:00:00+00:00",
                "updated_at": "2026-12-25T00:00:00+00:00",
            }
        )
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad-contacts.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        before = app.contacts.count()
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        self.assertEqual(app.contacts.count(), before)

    def test_legacy_v1_bundle_still_restores(self):
        app = self.open_app()
        app.contacts.add("Keep Me")
        payload = {
            "schema_version": "sakura.data-export/v1",
            "exported_at": "2026-12-25T10:00:00+00:00",
            "memories": [
                {
                    "scope": "user", "project_path": None, "content": "legacy bundle note",
                    "created_at": "2026-12-25T10:00:00+00:00",
                    "updated_at": "2026-12-25T10:00:00+00:00",
                    "source": "old", "sensitivity": "normal", "expires_at": None,
                }
            ],
            "conversations": [],
        }
        payload["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(payload)}
        path = self.tmp / "legacy-bundle.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        path.chmod(0o600)
        self.assertTrue(app.data.verify_file(path)["ok"])
        result = app.data.restore_from(path, apply=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["added"]["contacts"], 0)
        self.assertEqual(app.memory.search("legacy bundle note")[0]["content"], "legacy bundle note")
        self.assertEqual(app.contacts.count(), 1)


if __name__ == "__main__":
    unittest.main()
