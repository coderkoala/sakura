import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from support import make_app

from sakura.contacts import city_today
from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.instant import answer_now
from sakura.mail import MailError, classify_message, mail_summary, parse_eml

REPO = Path(__file__).resolve().parents[1]


def eml_bytes(*, sender="Priya Sharma <priya@example.com>", to="Me <me@example.com>",
              subject="Question", body="Hello there", date="Sat, 26 Dec 2026 09:00:00 +0000",
              message_id="<m1@example.com>", in_reply_to=None, references=None,
              attachment=None, html=False, cc=None):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subject
    msg["Date"] = date
    if message_id:
        msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    if html:
        msg.set_content(body, subtype="html")
    else:
        msg.set_content(body)
    if attachment:
        filename, content = attachment
        msg.add_attachment(content.encode("utf-8"), maintype="application", subtype="octet-stream", filename=filename)
    return msg.as_bytes()


class MailCase(unittest.TestCase):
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


class MailImportAndStoreTests(MailCase):
    def test_eml_import_threading_search_and_attachments_ignored(self):
        app = self.open_app()
        store = app.mail
        maildir = self.tmp / "mail"
        maildir.mkdir()
        first = maildir / "01-quote.eml"
        first.write_bytes(eml_bytes(
            subject="Quote for website?",
            body="Hi, could you confirm the quote by Friday?\n\nThanks, Priya",
            message_id="<m1@example.com>",
            attachment=("secret.bin", "SECRET-ATTACHMENT-CONTENT-7777"),
        ))
        reply = maildir / "02-reply.eml"
        reply.write_bytes(eml_bytes(
            sender="Me <me@example.com>", to="Priya <priya@example.com>",
            subject="Re: Quote for website?", body="Could you confirm the numbers?",
            date="Sat, 26 Dec 2026 10:00:00 +0000", message_id="<m2@example.com>",
            in_reply_to="<m1@example.com>", references="<m1@example.com>",
        ))
        duplicate = maildir / "03-dup.eml"
        duplicate.write_bytes(first.read_bytes())
        result = store.import_eml(maildir)
        self.assertEqual((result["files"], result["imported_count"], result["skipped_duplicates"]), (3, 2, 1))
        messages = store.list()
        self.assertEqual(len(messages), 2)
        by_id = {item["message_id"]: item for item in messages}
        one = by_id["m1@example.com"]
        self.assertEqual(one["from_name"], "Priya Sharma")
        self.assertEqual(one["from_email"], "priya@example.com")
        self.assertEqual(one["to"], ["me@example.com"])
        self.assertEqual(one["thread_id"], "m1@example.com")
        self.assertTrue(one["unread"])
        self.assertIn("confirm the quote", one["body"])
        self.assertNotIn("SECRET-ATTACHMENT-CONTENT-7777", one["body"])
        self.assertNotIn(b"SECRET-ATTACHMENT-CONTENT-7777", app.paths.db_path.read_bytes())
        two = by_id["m2@example.com"]
        self.assertEqual(two["mailbox"], "inbox")
        self.assertEqual(two["thread_id"], "m1@example.com")  # references root from in-reply-to
        self.assertEqual(store.get(one["id"])["message_id"], "m1@example.com")
        both = [item["id"] for item in store.search("confirm")]
        self.assertIn(one["id"], both)
        self.assertIn(two["id"], both)
        self.assertEqual([item["id"] for item in store.search("confirm the numbers")], [two["id"]])
        self.assertEqual(store.search("SECRET-ATTACHMENT-CONTENT-7777"), [])
        # HTML-only and manual/sent imports.
        html_path = self.tmp / "html.eml"
        html_path.write_bytes(eml_bytes(subject="HTML", body="<p>Hello <b>world</b></p>", message_id="<h1@example.com>", html=True))
        self.assertEqual(store.import_eml(html_path)["imported_count"], 1)
        html_msg = store.find_by_message_id("h1@example.com")
        self.assertIn("Hello", html_msg["body"])
        self.assertIn("world", html_msg["body"])
        self.assertNotIn("<b>", html_msg["body"])
        sent_path = self.tmp / "sent.eml"
        sent_path.write_bytes(eml_bytes(sender="Me <me@example.com>", to="Priya <priya@example.com>", subject="Re: Quote", body="Any update?", message_id="<s1@example.com>"))
        self.assertEqual(store.import_eml(sent_path, mailbox="sent")["imported_count"], 1)
        sent = store.find_by_message_id("s1@example.com")
        self.assertFalse(sent["unread"])
        # Thread groups both messages.
        thread = store.thread("m1@example.com")
        self.assertEqual(thread["thread_id"], "m1@example.com")
        self.assertEqual(thread["count"], 2)
        self.assertEqual([item["message_id"] for item in thread["messages"]], ["m1@example.com", "m2@example.com"])
        self.assertEqual(thread["participants"], ["Priya Sharma", "Me"])
        with self.assertRaises(MailError):
            store.thread("no-such-thread")
        with self.assertRaises(MailError):
            store.import_eml(self.tmp / "missing.eml")
        with self.assertRaises(MailError):
            parse_eml(b"not really an email", mailbox="inbox")

    def test_classification_categories_triage_read_label_and_secure_delete(self):
        app = self.open_app()
        store = app.mail
        today = city_today()
        needs = store.add(
            from_email="boss@example.com", from_name="Boss", to=["me@example.com"],
            subject="Budget approval", body="Please review and approve the budget by Friday.",
            received_at=(today - timedelta(days=1)).isoformat() + "T09:00:00+00:00",
        )
        waiting_sent = store.add(
            from_email="me@example.com", to=["client@example.com"], mailbox="sent",
            subject="Contract", body="Could you send the signed contract?",
            received_at=today.isoformat() + "T10:00:00+00:00", message_id="<wait-sent@example.com>",
        )
        waiting_incoming = store.add(
            from_email="vendors@example.com", to=["me@example.com"],
            subject="Checking", body="I am looking into it and will get back to you tomorrow.",
            received_at=today.isoformat() + "T11:00:00+00:00",
        )
        fyi = store.add(
            from_email="shop@example.com", to=["me@example.com"],
            subject="Order confirmation", body="Your order is confirmed and ready for pickup.",
            received_at=today.isoformat() + "T12:00:00+00:00",
        )
        junk = store.add(
            from_email="no-reply@promos.example.com", to=["me@example.com"],
            subject="Big sale", body="Unsubscribe or manage preferences here.",
            received_at=today.isoformat() + "T13:00:00+00:00",
        )
        manual = store.add(
            from_email="friend@example.com", to=["me@example.com"],
            subject="Hello", body="Just saying hi.", received_at=today.isoformat() + "T14:00:00+00:00",
        )
        self.assertEqual(classify_message(needs)[0], "needs-you")
        self.assertIn("asks you", classify_message(needs)[1])
        self.assertEqual(classify_message(waiting_sent)[0], "waiting")
        self.assertIn("await a reply", classify_message(waiting_sent)[1])
        self.assertEqual(classify_message(waiting_incoming)[0], "waiting")
        self.assertIn("follow up", classify_message(waiting_incoming)[1])
        self.assertEqual(classify_message(fyi)[0], "fyi")
        self.assertEqual(classify_message(junk)[0], "junk")
        self.assertIn("automated", classify_message(junk)[1])
        # Manual label overrides and auto clears.
        labelled = store.set_label(manual["id"], "needs-you")
        self.assertEqual(classify_message(labelled), ("needs-you", "manual label"))
        self.assertEqual(classify_message(store.set_label(manual["id"], "auto"))[0], "fyi")
        with self.assertRaises(MailError):
            store.set_label(manual["id"], "important")
        # Unread triage includes inbox unread messages (sent message defaults read).
        triage = store.triage(today=today, limit=50)
        self.assertEqual(triage["unread_total"], 5)
        self.assertEqual(triage["counts"]["needs-you"], 1)
        self.assertEqual(triage["counts"]["waiting"], 1)
        self.assertEqual(triage["counts"]["fyi"], 2)
        self.assertEqual(triage["counts"]["junk"], 1)
        ids = {cat: [item["id"] for item in triage["groups"][cat]] for cat in triage["groups"]}
        self.assertEqual(ids["needs-you"], [needs["id"]])
        self.assertEqual(ids["waiting"], [waiting_incoming["id"]])
        self.assertNotIn(waiting_sent["id"], sum(ids.values(), []))
        summary = mail_summary(needs, today)
        self.assertEqual(summary["age_days"], 1)
        self.assertTrue(summary["reason"])
        # Read state moves messages in/out of triage; include_read shows all.
        store.mark_read(needs["id"])
        after = store.triage(today=today)
        self.assertEqual(after["unread_total"], 4)
        self.assertEqual(after["counts"]["needs-you"], 0)
        self.assertIn(needs["id"], [item["id"] for item in store.triage(today=today, include_read=True)["groups"]["needs-you"]])
        store.mark_read(needs["id"], unread=True)
        self.assertEqual(store.triage(today=today)["unread_total"], 5)
        # Secure delete removes body bytes.
        self.assertTrue(store.delete(fyi["id"]))
        self.assertFalse(store.delete(fyi["id"]))
        self.assertNotIn(b"ready for pickup", app.paths.db_path.read_bytes())
        for kwargs in (
            {"from_email": "bad-email", "to": ["x@example.com"]},
            {"from_email": "x@example.com", "to": ["bad"]},
            {"from_email": "x@example.com", "mailbox": "drafts"},
            {"from_email": "x@example.com", "manual_category": "urgent"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(MailError):
                    store.add(**kwargs)


class MailCliAndCapabilityTests(MailCase):
    def test_cli_import_add_triage_thread_search_read_label_delete(self):
        today = city_today()
        eml = self.tmp / "priya.eml"
        eml.write_bytes(eml_bytes(
            subject="Quote?", body="Could you please confirm the quote?",
            date="Sat, 26 Dec 2026 09:00:00 +0000", message_id="<cli1@example.com>",
        ))
        res = self.run_cli("mail", "import", str(eml), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        imported = json.loads(res.stdout)
        self.assertEqual(imported["imported_count"], 1)
        res = self.run_cli(
            "mail", "add", "--from-email", "client@example.com", "--from-name", "Client",
            "--to", "me@example.com", "--subject", "Invoice", "--body", "Please confirm payment.",
            "--received", today.isoformat() + "T10:00:00+00:00", "--message-id", "<cli2@example.com>",
            "--in-reply-to", "<cli1@example.com>", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        added = json.loads(res.stdout)
        self.assertEqual(added["thread_id"], "cli1@example.com")
        res = self.run_cli("mail", "triage", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        triage = json.loads(res.stdout)
        self.assertEqual(triage["status"], "succeeded")
        self.assertTrue(triage["verification"]["passed"])
        self.assertEqual(triage["output"]["counts"]["needs-you"], 2)
        res = self.run_cli("mail", "triage")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NEEDS-YOU", res.stdout)
        self.assertIn("Quote?", res.stdout)
        res = self.run_cli("mail", "list", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 2)
        res = self.run_cli("mail", "show", str(added["id"]))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Please confirm payment.", res.stdout)
        self.assertIn("NEEDS-YOU", res.stdout)
        res = self.run_cli("mail", "thread", "cli1@example.com")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("2 message(s)", res.stdout)
        res = self.run_cli("mail", "search", "confirm", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(json.loads(res.stdout)), 2)
        res = self.run_cli("mail", "label", str(added["id"]), "junk", "--json")
        self.assertEqual(json.loads(res.stdout)["manual_category"], "junk")
        res = self.run_cli("mail", "triage", "--json")
        self.assertEqual(json.loads(res.stdout)["output"]["counts"]["junk"], 1)
        res = self.run_cli("mail", "read", str(added["id"]), "--json")
        self.assertFalse(json.loads(res.stdout)["unread"])
        res = self.run_cli("mail", "triage", "--json")
        self.assertEqual(json.loads(res.stdout)["output"]["counts"]["junk"], 0)
        res = self.run_cli("mail", "unread", str(added["id"]), "--json")
        self.assertTrue(json.loads(res.stdout)["unread"])
        res = self.run_cli("mail", "delete", str(added["id"]), "--json")
        self.assertTrue(json.loads(res.stdout)["deleted"])
        for bad in (
            ("mail", "import", str(self.tmp / "nope.eml")),
            ("mail", "add", "--from-email", "bad", "--body", "x"),
            ("mail", "show", "999"),
            ("mail", "label", "1", "important"),
        ):
            res = self.run_cli(*bad)
            self.assertEqual(res.returncode, 2 if bad[1] == "label" else 1, (bad, res.stdout, res.stderr))

    def test_instant_mail_triage_capability_verification(self):
        app = self.open_app()
        today = city_today()
        message = app.mail.add(
            from_email="priya@example.com", from_name="Priya", to=["me@example.com"],
            subject="Quote?", body="Could you confirm the quote?",
            received_at=today.isoformat() + "T09:00:00+00:00",
        )
        answer = answer_now(app, "triage my mail")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "mail.triage")
        self.assertIn("NEEDS-YOU", answer.answer)
        self.assertIn("Quote?", answer.answer)
        self.assertIn("asks", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        result = app.executor.execute("mail.triage", {}, actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["groups"]["needs-you"][0]["id"], message["id"])
        preview = app.executor.execute("mail.triage", {"limit": 5}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        self.assertTrue(app.registry.get("mail.triage").model_local_only)
        app.mail.mark_read(message["id"])
        empty = answer_now(app, "what needs my attention in mail")
        self.assertIsNotNone(empty)
        self.assertIn("triage queue is empty", empty.answer)


class MailDataBundleTests(MailCase):
    def test_bundle_v6_roundtrip_delete_restore_and_v5_legacy(self):
        app = self.open_app()
        today = city_today()
        app.mail.add(
            from_email="priya@example.com", to=["me@example.com"], subject="Quote?",
            body="Could you confirm?", received_at=today.isoformat() + "T09:00:00+00:00",
            message_id="<bundle1@example.com>",
        )
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v12")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual(len(bundle["mail"]), 1)
        path = self.tmp / "bundle.json"
        app.data.export_to(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"]["mail"], 1)
        live = app.data.verify_live()
        self.assertTrue(live["ok"], live)
        self.assertEqual(live["checks"]["fts"]["mail"], {"table": 1, "fts": 1})
        deleted = app.data.delete("mail", apply=True)
        self.assertEqual((deleted["applied"], deleted["mail"]), (True, 1))
        self.assertEqual(app.mail.list(), [])
        restored = app.data.restore_from(path, apply=True)
        self.assertEqual(restored["added"]["mail"], 1)
        self.assertEqual(app.mail.list()[0]["subject"], "Quote?")
        again = app.data.restore_from(path, apply=True)
        self.assertEqual(again["mail"]["to_add"], 0)
        app.mail.add(from_email="x@example.com", subject="extra", body="extra")
        with self.assertRaises(DataError):
            app.data.restore_from(path, apply=True, replace=True)
        replaced = app.data.restore_from(path, apply=True, replace=True, confirm_replace=True)
        self.assertEqual(replaced["added"]["mail"], 1)
        self.assertEqual(len(app.mail.list()), 1)
        bad = app.data.export_data()
        bad["mail"][0]["from_email"] = "not-an-email"
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        legacy = {
            "schema_version": "sakura.data-export/v5",
            "exported_at": "2026-12-26T10:00:00+00:00",
            "memories": [],
            "conversations": [],
            "contacts": [],
            "drafts": [],
            "waiting": [],
            "commitments": [],
            "renewals": [],
        }
        legacy["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(legacy)}
        legacy_path = self.tmp / "v5.json"
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        legacy_path.chmod(0o600)
        self.assertTrue(app.data.verify_file(legacy_path)["ok"])
        result = app.data.restore_from(legacy_path, apply=True, replace=True, confirm_replace=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["added"]["mail"], 0)


if __name__ == "__main__":
    unittest.main()
