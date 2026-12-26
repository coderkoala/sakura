import hashlib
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

from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.drafts import DraftError, normalize_draft_entry
from sakura.instant import answer_now

REPO = Path(__file__).resolve().parents[1]


class DraftsCase(unittest.TestCase):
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

    def run_cli(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            input=input_text,
            text=True,
            capture_output=True,
            timeout=30,
        )


class DraftStoreAndCheckTests(DraftsCase):
    def test_add_edit_delete_and_validation(self):
        app = self.open_app()
        store = app.drafts
        body = "Hi Priya,\n\nHere is the exact body.  \n\nAsha"
        draft = store.add(
            to=["priya@example.com"],
            cc=["team@example.com"],
            bcc=["archive@example.com"],
            subject="Quote",
            body=body,
            attachments=["quote.pdf"],
            in_reply_to="<msg-1@example.com>",
            reply_all=True,
            now="2026-12-25T10:00:00+00:00",
        )
        self.assertEqual(draft["id"], 1)
        self.assertEqual(draft["state"], "draft")
        self.assertEqual(draft["body"], body)
        self.assertEqual(draft["body_sha256"], hashlib.sha256(body.encode()).hexdigest())
        self.assertEqual(draft["attachments"], ["quote.pdf"])
        self.assertTrue(draft["reply_all"])
        self.assertEqual(draft["created_at"], "2026-12-25T10:00:00+00:00")
        self.assertEqual([item["id"] for item in store.list(state="waiting")], [1])
        self.assertEqual([item["id"] for item in store.list(state="all")], [1])
        # CRLF is normalized before hashing so the stored body is exactly what was approved.
        crlf = store.add(to=["a@example.com"], subject="s", body="one\r\ntwo\rthree")
        self.assertEqual(crlf["body"], "one\ntwo\nthree")
        edited = store.edit(draft["id"], subject="Updated quote", attachments=["quote.pdf", "terms.pdf"])
        self.assertEqual(edited["subject"], "Updated quote")
        self.assertEqual(edited["attachments"], ["quote.pdf", "terms.pdf"])
        self.assertEqual(edited["state"], "draft")
        self.assertIsNone(edited["approved_at"])
        with self.assertRaises(DraftError):
            store.edit(draft["id"])
        with self.assertRaises(DraftError):
            store.edit(draft["id"], unknown=1)
        bad_cases = (
            {"body": ""},
            {"body": "   "},
            {"body": "x", "to": ["not-an-email"]},
            {"body": "x", "subject": "two\nlines"},
            {"body": "x\x00y"},
        )
        for kwargs in bad_cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(DraftError):
                    store.add(**kwargs)
        with self.assertRaises(DraftError):
            store.get(999)
        self.assertTrue(store.delete(draft["id"]))
        self.assertFalse(store.delete(draft["id"]))
        raw = app.paths.db_path.read_bytes()
        self.assertNotIn(b"Here is the exact body", raw)
        self.assertNotIn(b"Updated quote", raw)

    def test_send_check_guard_catches_common_mistakes(self):
        app = self.open_app()
        store = app.drafts
        app.contacts.add("Priya Sharma", emails=["priya@example.com"])
        today = date(2026, 12, 25)

        def codes(report):
            return {item["code"] for item in [*report["blockers"], *report["warnings"]]}

        draft = store.add(
            to=["priya@exmple.com"],
            cc=["team@example.com"],
            subject="",
            body=(
                "Hi [Name],\nPlease see attached and here is the link: \n"
                "Total {{amount}}, ref {invoice_no}, TODO.\nTalk tomorrow."
            ),
            now="2026-12-25T09:00:00+00:00",
        )
        report = store.check(draft["id"], contacts=app.contacts, today=today)
        found = codes(report)
        self.assertFalse(report["passed"])
        self.assertTrue(
            {
                "mentions_attachment_without_one",
                "mentions_link_without_url",
                "unresolved_placeholder",
                "relative_date",
                "no_subject",
                "reply_all_unconfirmed",
                "recipient_not_in_contacts",
                "possible_recipient_typo",
            }.issubset(found),
            found,
        )
        self.assertIn("2026-12-26", report["warnings"][0]["message"])  # tomorrow from drafted date
        self.assertEqual(report["blockers"][2]["matches"][:4], ["[Name]", "{{amount}}", "{invoice_no}", "TODO"])
        fixed = store.edit(
            draft["id"],
            to=["priya@example.com"],
            cc=[],
            subject="Invoice",
            attachments=["invoice.pdf"],
            body="Hi Priya,\nAttached is invoice 42 for 2026-12-26: https://example.com/inv/42\nThanks.",
            reply_all=False,
        )
        clean = store.check(fixed["id"], contacts=app.contacts, today=today)
        self.assertTrue(clean["passed"], clean)
        self.assertEqual([card["name"] for card in clean["recipient_cards"]], ["Priya Sharma"])
        # Markdown links and template-free braces are not placeholders.
        md = store.add(
            to=["priya@example.com"], subject="Links",
            body="See [the report](https://example.com/report) and [team].", reply_all=True,
        )
        md_report = store.check(md["id"], contacts=app.contacts, today=today)
        self.assertIn("[team]", {m for item in md_report["blockers"] for m in item.get("matches", [])})
        self.assertNotIn("[the report]", {m for item in md_report["blockers"] for m in item.get("matches", [])})
        # No recipient and duplicate recipients.
        none = store.add(subject="s", body="hello", now="2026-12-25T09:00:00+00:00")
        self.assertIn("no_recipient", codes(store.check(none["id"], today=today)))
        dup = store.add(
            to=["priya@example.com"], cc=["PRIYA@example.com"], bcc=["other@example.com"],
            subject="s", body="hello", reply_all=True,
        )
        self.assertIn("duplicate_recipient", codes(store.check(dup["id"], contacts=app.contacts, today=today)))

    def test_approval_by_exact_body_hash_warnings_and_mark_sent(self):
        app = self.open_app()
        store = app.drafts
        draft = store.add(
            to=["priya@example.com"], subject="Hello", body="Plain body without issues.",
            now="2026-12-25T10:00:00+00:00",
        )
        digest = draft["body_sha256"]
        with self.assertRaises(DraftError):
            store.approve(draft["id"], "0" * 64)
        with self.assertRaises(DraftError):
            store.approve(draft["id"], "not-a-digest")
        with self.assertRaises(DraftError):
            store.mark_sent(draft["id"], digest)  # still a draft
        approved = store.approve(draft["id"], digest, now="2026-12-25T10:05:00+00:00")
        self.assertEqual(approved["state"], "approved")
        self.assertEqual(approved["approved_sha256"], digest)
        self.assertEqual(approved["approved_at"], "2026-12-25T10:05:00+00:00")
        self.assertEqual(store.approve(draft["id"], digest)["state"], "approved")
        with self.assertRaises(DraftError):
            store.mark_sent(draft["id"], "0" * 64)
        sent = store.mark_sent(draft["id"], digest, now="2026-12-25T10:10:00+00:00")
        self.assertEqual(sent["state"], "sent")
        self.assertEqual(sent["sent_at"], "2026-12-25T10:10:00+00:00")
        with self.assertRaises(DraftError):
            store.mark_sent(draft["id"], digest)
        with self.assertRaises(DraftError):
            store.edit(draft["id"], subject="too late")
        with self.assertRaises(DraftError):
            store.approve(draft["id"], digest)
        # Warnings need acknowledgement; blockers never pass approval.
        warn = store.add(to=["a@example.com"], subject="", body="clear body")
        with self.assertRaises(DraftError) as caught:
            store.approve(warn["id"], warn["body_sha256"])
        self.assertIn("send-check warnings", str(caught.exception))
        self.assertEqual(
            store.approve(warn["id"], warn["body_sha256"], acknowledge_warnings=True)["state"],
            "approved",
        )
        # Editing an approved draft resets it to draft and clears approval.
        changed = store.edit(warn["id"], subject="Now titled")
        self.assertEqual(changed["state"], "draft")
        self.assertIsNone(changed["approved_at"])
        blocked = store.add(to=["a@example.com"], subject="s", body="See attached.")
        with self.assertRaises(DraftError) as caught:
            store.approve(blocked["id"], blocked["body_sha256"], acknowledge_warnings=True)
        self.assertIn("send-check blockers", str(caught.exception))
        self.assertEqual(store.get(blocked["id"])["state"], "draft")


class DraftCliAndCapabilityTests(DraftsCase):
    def test_cli_drafts_workflow_and_body_file(self):
        body_file = self.tmp / "body.txt"
        body_file.write_text("Hi Priya,\n\nBody from file.\n", encoding="utf-8")
        res = self.run_cli(
            "drafts", "add", "--to", "priya@example.com", "--subject", "Quote",
            "--body-file", str(body_file), "--attachment", "quote.pdf", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        draft = payload["draft"]
        digest = draft["body_sha256"]
        self.assertEqual(draft["body"], "Hi Priya,\n\nBody from file.\n")
        self.assertTrue(payload["check"]["passed"], payload["check"])
        res = self.run_cli("drafts", "list", "--json")
        self.assertEqual([item["id"] for item in json.loads(res.stdout)], [draft["id"]])
        res = self.run_cli("drafts", "show", str(draft["id"]))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"body SHA-256: {digest}", res.stdout)
        self.assertIn("Body from file.", res.stdout)
        res = self.run_cli("drafts", "check", str(draft["id"]), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["passed"])
        res = self.run_cli("drafts", "approve", str(draft["id"]), "--sha256", "0" * 64)
        self.assertEqual(res.returncode, 1)
        self.assertIn("does not match", res.stderr)
        res = self.run_cli(
            "drafts", "approve", str(draft["id"]), "--sha256", digest,
            "--acknowledge-warnings", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["state"], "approved")
        res = self.run_cli("drafts", "mark-sent", str(draft["id"]), "--sha256", digest, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["state"], "sent")
        res = self.run_cli("drafts", "list")  # waiting only by default
        self.assertIn("No drafts in the outbox.", res.stdout)
        res = self.run_cli("drafts", "list", "--state", "sent", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 1)
        # Editing an approved draft resets state; a blocking draft cannot be approved.
        res = self.run_cli(
            "drafts", "add", "--to", "a@example.com", "--subject", "s",
            "--body", "See attached.", "--json",
        )
        second = json.loads(res.stdout)
        self.assertFalse(second["check"]["passed"])
        res = self.run_cli("drafts", "check", str(second["draft"]["id"]))
        self.assertEqual(res.returncode, 1)
        res = self.run_cli(
            "drafts", "edit", str(second["draft"]["id"]),
            "--attachment", "file.pdf", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli(
            "drafts", "approve", str(second["draft"]["id"]),
            "--sha256", json.loads(res.stdout)["body_sha256"], "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("drafts", "add", "--subject", "s", "--body", "stdin body", "--to", "a@example.com", "--json", input_text="")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli("drafts", "delete", str(draft["id"]), "--json")
        self.assertTrue(json.loads(res.stdout)["deleted"])
        res = self.run_cli("drafts", "add", "--to", "bad", "--body", "x", "--json")
        self.assertEqual(res.returncode, 1)
        res = self.run_cli("drafts", "add", "--to", "a@example.com", "--json")
        self.assertEqual(res.returncode, 1)

    def test_instant_queue_and_check_capabilities(self):
        app = self.open_app()
        draft = app.drafts.add(
            to=["priya@example.com"], subject="Waiting", body="Hello Priya.",
            now="2026-12-25T09:00:00+00:00",
        )
        answer = answer_now(app, "what drafts are waiting")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "drafts.queue")
        self.assertIn("Waiting", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        check = answer_now(app, "check draft 1")
        self.assertIsNotNone(check)
        self.assertEqual(check.capability_id, "drafts.check")
        self.assertIn("passed send-check", check.answer)
        self.assertTrue(check.result.verification["passed"])
        result = app.executor.execute("drafts.queue", {}, actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["drafts"][0]["id"], draft["id"])
        preview = app.executor.execute("drafts.check", {"id": 1}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        blocked = app.drafts.add(to=["a@example.com"], subject="s", body="See attached.")
        answer = answer_now(app, "check draft 2")
        self.assertIsNotNone(answer)
        self.assertIn("needs attention", answer.answer)
        self.assertIn("mentions_attachment_without_one", answer.answer)
        self.assertTrue(answer.result.verification["passed"])


class DraftDataBundleTests(DraftsCase):
    def test_bundle_v3_export_verify_restore_delete_and_invalid_draft(self):
        app = self.open_app()
        draft = app.drafts.add(
            to=["priya@example.com"], subject="Bundle draft", body="Bundle body.",
            now="2026-12-25T09:00:00+00:00",
        )
        app.drafts.approve(draft["id"], draft["body_sha256"], now="2026-12-25T09:05:00+00:00")
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v12")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(len(bundle["drafts"]), 1)
        bundle_path = self.tmp / "bundle.json"
        app.data.export_to(bundle_path)
        self.assertEqual(stat.S_IMODE(bundle_path.stat().st_mode), 0o600)
        report = app.data.verify_file(bundle_path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"]["drafts"], 1)
        self.assertTrue(app.data.verify_live()["ok"])
        deleted = app.data.delete("drafts", apply=True)
        self.assertTrue(deleted["applied"])
        self.assertEqual(deleted["drafts"], 1)
        self.assertEqual(app.drafts.count(), 0)
        restored = app.data.restore_from(bundle_path, apply=True)
        self.assertEqual(restored["drafts"]["to_add"], 1)
        self.assertEqual(restored["added"]["drafts"], 1)
        restored_draft = app.drafts.get(app.drafts.list(state="all")[0]["id"])
        self.assertEqual(restored_draft["state"], "approved")
        self.assertEqual(restored_draft["body_sha256"], draft["body_sha256"])
        self.assertEqual(restored_draft["approved_sha256"], draft["body_sha256"])
        again = app.data.restore_from(bundle_path, apply=True)
        self.assertEqual(again["drafts"]["to_add"], 0)
        self.assertEqual(again["drafts"]["skipped_existing"], 1)
        app.drafts.add(to=["b@example.com"], subject="extra", body="extra")
        replaced = app.data.restore_from(
            bundle_path, apply=True, replace=True, confirm_replace=True
        )
        self.assertEqual(replaced["added"]["drafts"], 1)
        self.assertEqual(app.drafts.count(), 1)
        # Tampered body with an inconsistent stored hash is refused before any writes.
        bad = app.data.export_data()
        bad["drafts"][0]["body"] = "tampered body"
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad-draft.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        self.assertIn("SHA-256", str(caught.exception))
        # A live database tamper is reported by verify_live.
        app.db.conn.execute("UPDATE drafts SET body = 'changed outside' WHERE id = ?", (app.drafts.list()[0]["id"],))
        app.db.conn.commit()
        live = app.data.verify_live()
        self.assertFalse(live["ok"])
        self.assertIn("draft_checksum", {item["code"] for item in live["errors"]})

    def test_v2_bundle_without_drafts_still_restores(self):
        app = self.open_app()
        payload = {
            "schema_version": "sakura.data-export/v2",
            "exported_at": "2026-12-25T10:00:00+00:00",
            "memories": [],
            "conversations": [],
            "contacts": [
                {
                    "name": "Asha", "aliases": [], "emails": ["asha@example.com"],
                    "phones": [], "org": "", "role": "", "how_met": "", "notes": "",
                    "timezone": "", "language": "", "reply_latency_hours": None,
                    "last_contacted": None, "birthday": None, "cadence_weeks": 0,
                    "tags": [], "vip": False,
                    "created_at": "2026-12-25T10:00:00+00:00",
                    "updated_at": "2026-12-25T10:00:00+00:00",
                }
            ],
        }
        payload["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(payload)}
        path = self.tmp / "v2.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        path.chmod(0o600)
        self.assertTrue(app.data.verify_file(path)["ok"])
        result = app.data.restore_from(path, apply=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["added"]["contacts"], 1)
        self.assertEqual(result["added"]["drafts"], 0)
        self.assertEqual(app.contacts.count(), 1)


if __name__ == "__main__":
    unittest.main()
