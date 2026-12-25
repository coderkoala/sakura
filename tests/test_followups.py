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

from sakura.commitments import (
    CommitmentError,
    commitment_summary,
    decorate_commitment,
    extract_commitments,
)
from sakura.contacts import city_today
from sakura.data import DATA_EXPORT_SCHEMA, DataError, _bundle_digest
from sakura.instant import answer_now
from sakura.waiting import WaitingError, decorate_waiting, waiting_summary

REPO = Path(__file__).resolve().parents[1]


class FollowupsCase(unittest.TestCase):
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


class ExtractionTests(FollowupsCase):
    def test_extract_commitments_relative_and_absolute_deadlines(self):
        base = date(2026, 12, 26)  # Saturday
        text = (
            "I'll send the quote by Friday.\n"
            "Can you send the invoice by 2026-12-30?\n"
            "Please review the draft before December 31, 2026.\n"
            "I will call the bank tomorrow.\n"
            "I need to submit the tax form in 5 days.\n"
            "We'll finish the report by end of week.\n"
            "I promised to pay the fee by next Friday.\n"
            "Nothing to do here."
        )
        items = extract_commitments(text, base=base, source="mail")
        by_task = {item["task"]: item for item in items}
        self.assertEqual(by_task["send the quote"]["due_date"], "2027-01-01")
        self.assertEqual(by_task["send the quote"]["due_text"].lower(), "by friday")
        self.assertEqual(by_task["send the quote"]["direction"], "sent")
        self.assertEqual(by_task["send the quote"]["source"], "mail")
        self.assertEqual(by_task["send the invoice"]["due_date"], "2026-12-30")
        self.assertEqual(by_task["send the invoice"]["direction"], "incoming")
        self.assertEqual(by_task["review the draft"]["due_date"], "2026-12-31")
        self.assertEqual(by_task["review the draft"]["direction"], "incoming")
        self.assertEqual(by_task["call the bank"]["due_date"], "2026-12-27")
        self.assertEqual(by_task["submit the tax form"]["due_date"], "2026-12-31")
        self.assertEqual(by_task["finish the report"]["due_date"], "2027-01-01")
        self.assertEqual(by_task["pay the fee"]["due_date"], "2027-01-08")
        self.assertEqual(len(items), 7)
        self.assertEqual(extract_commitments("Nothing to do here.", base=base), [])
        self.assertEqual(
            extract_commitments("I'll send the quote by Friday. I'll send the quote by Friday.", base=base),
            [extract_commitments("I'll send the quote by Friday.", base=base)[0]],
        )
        # Explicit direction override and curly-apostrophe normalization.
        incoming = extract_commitments("I\u2019ll send it by tomorrow.", base=base, direction="incoming")
        self.assertEqual(incoming[0]["direction"], "incoming")
        self.assertEqual(incoming[0]["due_date"], "2026-12-27")
        with self.assertRaises(CommitmentError):
            extract_commitments("hi", direction="sideways")


class WaitingStoreTests(FollowupsCase):
    def test_waiting_store_ages_status_and_validation(self):
        app = self.open_app()
        store = app.waiting
        today = city_today()
        priya = store.add(
            "Priya Sharma", "Did you get a chance to send the quote?",
            sent_at=(today - timedelta(days=4)).isoformat(),
            expected_by=(today - timedelta(days=1)).isoformat(),
            channel="email", note="asked after the call",
        )
        sam = store.add("Sam Lee", "Are you joining Friday?", sent_at=today.isoformat())
        self.assertEqual(priya["state"], "waiting")
        waiting_items = store.list(state="waiting", today=today)
        self.assertEqual([item["id"] for item in waiting_items], [priya["id"], sam["id"]])
        decorated = decorate_waiting(priya, today)
        self.assertEqual(decorated["age_days"], 4)
        self.assertEqual(decorated["overdue_days"], 1)
        summary = waiting_summary(priya, today)
        self.assertEqual(summary["age_days"], 4)
        self.assertEqual(summary["overdue_days"], 1)
        self.assertIn("quote", summary["question"])
        self.assertEqual([item["id"] for item in store.list(person="priya", today=today)], [priya["id"]])
        self.assertEqual(store.list(older_than_days=4, today=today)[0]["id"], priya["id"])
        self.assertEqual(store.list(older_than_days=5, today=today), [])
        answered = store.answer(priya["id"], when=today)
        self.assertEqual(answered["state"], "answered")
        self.assertEqual(answered["answered_at"], today.isoformat())
        self.assertEqual(store.answer(priya["id"], when=today)["state"], "answered")
        self.assertEqual(store.list(state="waiting"), [sam])
        self.assertEqual(store.list(state="answered")[0]["id"], priya["id"])
        closed = store.close(sam["id"])
        self.assertEqual(closed["state"], "closed")
        with self.assertRaises(WaitingError):
            store.close(priya["id"])
        with self.assertRaises(WaitingError):
            store.answer(sam["id"])
        self.assertTrue(store.delete(priya["id"]))
        self.assertFalse(store.delete(priya["id"]))
        self.assertNotIn(b"Did you get a chance", app.paths.db_path.read_bytes())
        for kwargs in (
            {"person": "", "question": "x", "sent_at": today.isoformat()},
            {"person": "X", "question": "", "sent_at": today.isoformat()},
            {"person": "X", "question": "x", "sent_at": "not-a-date"},
            {"person": "X", "question": "x", "sent_at": today.isoformat(), "expected_by": (today - timedelta(days=1)).isoformat()},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WaitingError):
                    store.add(**kwargs)
        with self.assertRaises(WaitingError):
            store.get(999)


class CommitmentStoreTests(FollowupsCase):
    def test_commitment_store_accept_list_due_done_drop_and_validation(self):
        app = self.open_app()
        store = app.commitments
        today = city_today()
        base = date(2026, 12, 26)
        suggestions = extract_commitments("I'll send the quote by 2026-12-30.", base=base, source="mail")
        self.assertEqual(len(suggestions), 1)
        self.assertEqual(store.export_data(), [])  # extraction saved nothing
        saved = store.accept(suggestions[0], source="mail")
        self.assertEqual(saved["task"], "send the quote")
        self.assertEqual(saved["due_date"], "2026-12-30")
        self.assertEqual(saved["status"], "open")
        manual = store.add("renew passport", due_date=(today + timedelta(days=20)).isoformat(), source="cli")
        overdue = store.add("pay invoice", due_date=(today - timedelta(days=2)).isoformat())
        no_due = store.add("think about holiday")
        decorated = decorate_commitment(overdue, today)
        self.assertEqual(decorated["due_state"], "overdue")
        self.assertEqual(decorated["overdue_days"], 2)
        self.assertEqual(decorate_commitment(manual, today)["due_state"], "upcoming")
        self.assertEqual(decorate_commitment(no_due, today)["due_state"], "no_deadline")
        listed = store.list(status="open", today=today)
        self.assertEqual([item["id"] for item in listed], [overdue["id"], saved["id"], manual["id"], no_due["id"]])
        self.assertEqual(
            [item["id"] for item in store.list(status="open", within_days=7, today=today)],
            [overdue["id"], saved["id"]] if saved["due_date"] <= (today + timedelta(days=7)).isoformat() else [overdue["id"]],
        )
        summary = commitment_summary(saved, today)
        self.assertEqual(summary["task"], "send the quote")
        done = store.done(manual["id"])
        self.assertEqual(done["status"], "done")
        self.assertIsNotNone(done["done_at"])
        self.assertEqual(store.done(manual["id"])["status"], "done")
        dropped = store.drop(no_due["id"])
        self.assertEqual(dropped["status"], "dropped")
        with self.assertRaises(CommitmentError):
            store.drop(manual["id"])
        with self.assertRaises(CommitmentError):
            store.done(no_due["id"])
        self.assertTrue(store.delete(saved["id"]))
        self.assertFalse(store.delete(saved["id"]))
        with self.assertRaises(CommitmentError):
            store.get(999)
        for kwargs in (
            {"task": ""},
            {"task": "x", "due_date": "not-a-date"},
            {"task": "x", "direction": "sideways"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(CommitmentError):
                    store.add(**kwargs)


class FollowupsCliAndCapabilityTests(FollowupsCase):
    def test_cli_waiting_nudge_draft_flow_and_commitments(self):
        today = city_today()
        sent = (today - timedelta(days=4)).isoformat()
        res = self.run_cli(
            "contacts", "add", "Priya Sharma", "--email", "priya@example.com",
            "--org", "Acme", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.run_cli(
            "waiting", "add", "--person", "Priya Sharma",
            "--question", "Did you send the quote?", "--sent", sent,
            "--expected-by", (today - timedelta(days=1)).isoformat(),
            "--channel", "email", "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        added = json.loads(res.stdout)
        self.assertEqual(added["age_days"], 4)
        self.assertEqual(added["overdue_days"], 1)
        res = self.run_cli("waiting", "list", "--json")
        self.assertEqual([item["id"] for item in json.loads(res.stdout)], [added["id"]])
        res = self.run_cli("waiting", "list", "--person", "Priya", "--older-than-days", "4", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 1)
        # Nudge creates a draft in the existing outbox; it is not sent.
        res = self.run_cli("waiting", "nudge", str(added["id"]), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        nudge = json.loads(res.stdout)
        draft = nudge["draft"]
        self.assertEqual(draft["state"], "draft")
        self.assertEqual(draft["to"], ["priya@example.com"])
        self.assertIn("Following up", draft["subject"])
        self.assertIn(sent, draft["body"])
        self.assertTrue(nudge["check"]["passed"], nudge["check"])
        self.assertEqual(nudge["check"]["recipient_cards"][0]["name"], "Priya Sharma")
        self.assertEqual(draft["body_sha256"], hashlib.sha256(draft["body"].encode()).hexdigest())
        res = self.run_cli("drafts", "list", "--json")
        self.assertEqual([item["id"] for item in json.loads(res.stdout)], [draft["id"]])
        # Answer and close/delete.
        res = self.run_cli("waiting", "answer", str(added["id"]), "--json")
        self.assertEqual(json.loads(res.stdout)["state"], "answered")
        res = self.run_cli("waiting", "delete", str(added["id"]), "--json")
        self.assertTrue(json.loads(res.stdout)["deleted"])
        res = self.run_cli(
            "waiting", "add", "--person", "Unknown Person", "--question", "Hello?",
            "--sent", "today", "--json",
        )
        unknown = json.loads(res.stdout)
        res = self.run_cli("waiting", "nudge", str(unknown["id"]))
        self.assertEqual(res.returncode, 1)
        self.assertIn("no email", res.stderr)
        res = self.run_cli("waiting", "nudge", str(unknown["id"]), "--to", "other@example.com", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        # Commitments: extract saves nothing; accept saves one explicitly.
        text = "I'll send the quote by Friday."
        res = self.run_cli("commitments", "extract", "--as-of", "2026-12-26", "--source", "mail", "--json", text)
        self.assertEqual(res.returncode, 0, res.stderr)
        extracted = json.loads(res.stdout)
        self.assertEqual(extracted["count"], 1)
        self.assertEqual(extracted["suggestions"][0]["due_date"], "2027-01-01")
        res = self.run_cli("commitments", "list", "--json")
        self.assertEqual(json.loads(res.stdout), [])
        res = self.run_cli("commitments", "accept", "--as-of", "2026-12-26", "--index", "1", "--source", "mail", "--json", text)
        self.assertEqual(res.returncode, 0, res.stderr)
        saved = json.loads(res.stdout)
        self.assertEqual(saved["task"], "send the quote")
        self.assertEqual(saved["due_date"], "2027-01-01")
        res = self.run_cli("commitments", "add", "--task", "renew passport", "--due", "2027-06-01", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        manual = json.loads(res.stdout)
        res = self.run_cli("commitments", "list", "--json")
        self.assertEqual(len(json.loads(res.stdout)), 2)
        res = self.run_cli("commitments", "done", str(manual["id"]), "--json")
        self.assertEqual(json.loads(res.stdout)["status"], "done")
        res = self.run_cli("commitments", "drop", str(saved["id"]), "--json")
        self.assertEqual(json.loads(res.stdout)["status"], "dropped")
        res = self.run_cli("commitments", "delete", str(manual["id"]), "--json")
        self.assertTrue(json.loads(res.stdout)["deleted"])
        res = self.run_cli("commitments", "accept", "--as-of", "2026-12-26", "--index", "9", "--json", text)
        self.assertEqual(res.returncode, 1)
        res = self.run_cli("commitments", "extract", "--as-of", "2026-12-26", "--json", "No promise here.")
        self.assertEqual(json.loads(res.stdout)["count"], 0)

    def test_instant_answers_and_typed_capabilities(self):
        app = self.open_app()
        today = city_today()
        item = app.waiting.add(
            "Priya Sharma", "Did you send the quote?",
            sent_at=(today - timedelta(days=4)).isoformat(),
        )
        answer = answer_now(app, "what am I waiting on")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "waiting.list")
        self.assertIn("Priya Sharma", answer.answer)
        self.assertIn("4 day(s) waiting", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        specific = answer_now(app, "waiting on Priya for 4 days")
        self.assertIsNotNone(specific)
        self.assertEqual(specific.capability_id, "waiting.list")
        self.assertIn("Priya Sharma", specific.answer)
        self.assertEqual(specific.result.status, "succeeded", specific.result.error)
        self.assertTrue(specific.result.verification["passed"])
        none = answer_now(app, "waiting on Nobody")
        self.assertIsNotNone(none)
        self.assertIn("nothing is waiting on nobody", none.answer.lower())
        # Commitments instant and model-read verification.
        suggestion = extract_commitments("I'll send the quote by tomorrow.", base=today)[0]
        saved = app.commitments.accept(suggestion)
        answer = answer_now(app, "what did I promise")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "commitments.list")
        self.assertIn("send the quote", answer.answer)
        self.assertIn("due", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        result = app.executor.execute("waiting.list", {}, actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["items"][0]["id"], item["id"])
        result = app.executor.execute("commitments.list", {}, actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["commitments"][0]["id"], saved["id"])
        preview = app.executor.execute("waiting.list", {}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])


class FollowupDataBundleTests(FollowupsCase):
    def test_bundle_v4_roundtrip_delete_restore_and_v3_legacy(self):
        app = self.open_app()
        today = city_today()
        app.waiting.add("Priya", "Quote?", sent_at=(today - timedelta(days=2)).isoformat())
        app.commitments.add("send the quote", due_date=(today + timedelta(days=3)).isoformat())
        bundle = app.data.export_data()
        self.assertEqual(bundle["schema_version"], "sakura.data-export/v10")
        self.assertEqual(bundle["schema_version"], DATA_EXPORT_SCHEMA)
        self.assertEqual((len(bundle["waiting"]), len(bundle["commitments"])), (1, 1))
        path = self.tmp / "bundle.json"
        app.data.export_to(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        report = app.data.verify_file(path)
        self.assertTrue(report["ok"], report)
        self.assertEqual((report["summary"]["waiting"], report["summary"]["commitments"]), (1, 1))
        self.assertTrue(app.data.verify_live()["ok"])
        deleted = app.data.delete("waiting", apply=True)
        self.assertEqual((deleted["applied"], deleted["waiting"], deleted["commitments"]), (True, 1, 0))
        deleted = app.data.delete("commitments", apply=True)
        self.assertEqual((deleted["applied"], deleted["commitments"]), (True, 1))
        self.assertEqual((app.waiting.list(state="all"), app.commitments.list(status="all")), ([], []))
        restored = app.data.restore_from(path, apply=True)
        self.assertTrue(restored["applied"])
        self.assertEqual((restored["added"]["waiting"], restored["added"]["commitments"]), (1, 1))
        self.assertEqual(len(app.waiting.list(state="all")), 1)
        self.assertEqual(app.commitments.list(status="all")[0]["task"], "send the quote")
        again = app.data.restore_from(path, apply=True)
        self.assertEqual((again["waiting"]["to_add"], again["commitments"]["to_add"]), (0, 0))
        app.commitments.add("extra commitment")
        with self.assertRaises(DataError):
            app.data.restore_from(path, apply=True, replace=True)
        replaced = app.data.restore_from(path, apply=True, replace=True, confirm_replace=True)
        self.assertEqual((replaced["added"]["waiting"], replaced["added"]["commitments"]), (1, 1))
        self.assertEqual(len(app.commitments.list(status="all")), 1)
        # Invalid waiting row with valid bundle checksum fails before any writes.
        bad = app.data.export_data()
        bad["waiting"][0]["expected_by"] = "2000-01-01"
        bad["waiting"][0]["sent_at"] = "2026-12-25"
        bad["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(bad)}
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        bad_path.chmod(0o600)
        with self.assertRaises(DataError) as caught:
            app.data.restore_from(bad_path, apply=True)
        self.assertEqual(caught.exception.code, "backup_invalid_entry")
        # A v3 bundle without waiting/commitments still verifies and restores.
        legacy = {
            "schema_version": "sakura.data-export/v3",
            "exported_at": "2026-12-26T10:00:00+00:00",
            "memories": [],
            "conversations": [],
            "contacts": [],
            "drafts": [],
        }
        legacy["integrity"] = {"algorithm": "sha256", "digest": _bundle_digest(legacy)}
        legacy_path = self.tmp / "v3.json"
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        legacy_path.chmod(0o600)
        self.assertTrue(app.data.verify_file(legacy_path)["ok"])
        result = app.data.restore_from(legacy_path, apply=True, replace=True, confirm_replace=True)
        self.assertTrue(result["applied"])
        self.assertEqual((result["added"]["waiting"], result["added"]["commitments"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
