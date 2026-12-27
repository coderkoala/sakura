import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.ledger import (
    LedgerError,
    approval_lines,
    build_action_ledger,
    build_trust_payload,
    ledger_lines,
    resolve_ledger_window,
    trust_lines,
)

REPO = Path(__file__).resolve().parents[1]


def add_audit(
    app,
    capability_id,
    *,
    actor="user",
    source="cli",
    status="succeeded",
    started_at,
    finished_at=None,
    policy_decision="allow",
    approval_id=None,
    verification=None,
    error=None,
):
    details = json.dumps({"error": error}) if error else None
    record_id, _hash = app.audit.append(
        request_id=f"req_{capability_id}_{started_at}",
        capability_id=capability_id,
        args_digest="0" * 64,
        args_json="{}",
        actor=actor,
        source=source,
        policy_decision=policy_decision,
        approval_id=approval_id,
        started_at=started_at,
        finished_at=finished_at or started_at,
        status=status,
        exit_code=0 if status == "succeeded" else 1,
        verification_json=json.dumps(verification) if verification else None,
        output_summary=None,
        details_json=details,
    )
    return record_id


def add_approval(
    app,
    approval_id,
    capability_id,
    *,
    status="pending",
    actor="user",
    source="cli",
    created_at="2026-12-26T14:00:00+00:00",
    expires_at="2026-12-26T15:00:00+00:00",
    decided_at=None,
    used_at=None,
    effect="run action",
    mutates=True,
):
    app.db.conn.execute(
        """INSERT INTO approvals(
               id, capability_id, args_json, args_digest, actor, source, preview_json,
               status, created_at, expires_at, decided_at, used_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            approval_id, capability_id, "{}", "digest_" + approval_id, actor, source,
            json.dumps({"effect": effect, "mutates": mutates}), status,
            created_at, expires_at, decided_at, used_at,
        ),
    )
    app.db.conn.commit()


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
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


class LedgerBuildTests(LedgerCase):
    def test_action_ledger_window_filters_approvals_undo_and_jobs(self):
        app = self.open_app()
        add_audit(
            app, "system.status", started_at="2026-12-24T10:00:00+00:00",
            verification={"passed": True, "message": "status checked"},
        )
        cal_id = add_audit(
            app, "calendar.add_event", started_at="2026-12-26T12:00:00+00:00",
            policy_decision="approval_required", approval_id="apr_used",
            verification={"passed": True, "message": "event verified"},
        )
        denied_id = add_audit(
            app, "shell.run", actor="model", source="model", status="denied",
            policy_decision="deny", started_at="2026-12-26T13:00:00+00:00",
            error="Bearer SECRET-TOKEN-9999 refused",
        )
        add_audit(
            app, "memory.save", actor="model", source="model",
            status="approval_required", policy_decision="approval_required",
            started_at="2026-12-20T12:00:00+00:00",
        )

        add_approval(
            app, "apr_pending", "calendar.edit_event", created_at="2026-12-26T14:00:00+00:00",
            effect="edit calendar event Team sync",
        )
        add_approval(
            app, "apr_used", "calendar.add_event", status="used",
            created_at="2026-12-26T11:00:00+00:00", decided_at="2026-12-26T11:30:00+00:00",
            used_at="2026-12-26T12:00:00+00:00", effect="add calendar event",
        )
        add_approval(
            app, "apr_denied", "shell.run", status="denied",
            created_at="2026-12-26T15:00:00+00:00", decided_at="2026-12-26T15:05:00+00:00",
            effect="restart service",
        )

        action_path = self.tmp / "event.txt"
        action_path.write_text("old", encoding="utf-8")
        undo_id = app.undo.record(
            audit_id=cal_id, capability_id="calendar.add_event",
            summary="Add event Team sync",
            actions=[{"kind": "file_restore", "path": str(action_path), "content": "old"}],
        )
        undone_id = app.undo.record(
            audit_id=None, capability_id="tidy.clean", summary="Trash old.log",
            actions=[{"kind": "file_restore", "path": str(action_path), "content": "old"}],
        )
        app.undo.mark_undone(undone_id)

        active_job = app.jobs.submit_reminder("active reminder", due_at="2030-01-01T09:00:00Z")
        failed_job = app.jobs.submit_reminder("failed reminder", due_at="2030-01-02T09:00:00Z")
        app.db.conn.execute(
            "UPDATE jobs SET state = 'failed', finished_at = ?, error = ? WHERE id = ?",
            ("2026-12-26T16:00:00+00:00", "command failed", failed_job["id"]),
        )
        app.db.conn.commit()

        output = build_action_ledger(
            app, date(2026, 12, 26), date(2026, 12, 26), as_of=date(2026, 12, 26)
        )
        self.assertEqual((output["from_date"], output["to_date"], output["as_of"]),
                         ("2026-12-26", "2026-12-26", "2026-12-26"))
        self.assertEqual(
            {key: output["counts"][key] for key in ("total", "returned", "succeeded", "failed", "denied", "approval_required", "other", "mutating")},
            {"total": 2, "returned": 2, "succeeded": 1, "failed": 0, "denied": 1, "approval_required": 0, "other": 0, "mutating": 2},
        )
        self.assertEqual(output["counts"]["by_actor"], {"user": 1, "model": 1, "other": 0})
        by_id = {item["id"]: item for item in output["actions"]}
        self.assertEqual(set(by_id), {cal_id, denied_id})
        cal_action = by_id[cal_id]
        self.assertEqual(cal_action["capability_id"], "calendar.add_event")
        self.assertEqual(cal_action["verification"], {"passed": True, "message": "event verified"})
        self.assertEqual(cal_action["approval_id"], "apr_used")
        self.assertEqual(cal_action["undo"], {"id": undo_id, "state": "active"})
        self.assertTrue(cal_action["mutating"])
        self.assertTrue(cal_action["approval_required"])
        denied_action = by_id[denied_id]
        self.assertIn("<redacted-token>", denied_action["error"])
        self.assertNotIn("SECRET-TOKEN", denied_action["error"])
        self.assertIsNone(denied_action["verification"])

        approvals = output["approvals"]
        self.assertEqual(approvals["counts"], {"pending": 1, "approved": 0, "denied": 1, "used": 1, "expired": 0})
        self.assertEqual([item["id"] for item in approvals["pending"]], ["apr_pending"])
        self.assertEqual(approvals["pending"][0]["preview_effect"], "edit calendar event Team sync")
        self.assertTrue(approvals["pending"][0]["preview_mutates"])
        self.assertEqual(approvals["requests_in_window"], 3)
        self.assertEqual(output["undo"]["counts"], {"active": 1, "undone": 1, "failed": 0})
        self.assertEqual(output["undo"]["active"][0]["id"], undo_id)
        self.assertEqual(output["undo"]["active"][0]["summary"], "Add event Team sync")
        jobs = output["jobs"]
        self.assertEqual(jobs["counts"]["scheduled"], 1)
        self.assertEqual(jobs["counts"]["failed"], 1)
        self.assertEqual((jobs["active_count"], jobs["failed_count"]), (1, 1))
        self.assertEqual(jobs["active"][0]["id"], active_job["id"])
        self.assertEqual(jobs["active"][0]["label"], "reminder")
        self.assertEqual(jobs["recent_failed"][0]["id"], failed_job["id"])
        self.assertEqual(jobs["recent_failed"][0]["error"], "command failed")

        week = build_action_ledger(
            app, date(2026, 12, 20), date(2026, 12, 26), as_of=date(2026, 12, 26)
        )
        self.assertEqual(week["counts"]["total"], 4)
        self.assertEqual(week["counts"]["approval_required"], 1)
        self.assertEqual(
            [item["id"] for item in build_action_ledger(
                app, date(2026, 12, 24), date(2026, 12, 25)
            )["actions"]],
            [1],
        )
        self.assertEqual(
            build_action_ledger(app, date(2026, 12, 26), date(2026, 12, 26), capability="calendar.add_event")["counts"]["total"],
            1,
        )
        self.assertEqual(
            [item["id"] for item in build_action_ledger(
                app, date(2026, 12, 26), date(2026, 12, 26), status="denied"
            )["actions"]],
            [denied_id],
        )
        self.assertEqual(
            [item["id"] for item in build_action_ledger(
                app, date(2026, 12, 26), date(2026, 12, 26), actor="model"
            )["actions"]],
            [denied_id],
        )
        limited = build_action_ledger(app, date(2026, 12, 26), date(2026, 12, 26), limit=1)
        self.assertEqual((limited["counts"]["total"], limited["counts"]["returned"], len(limited["actions"])), (2, 1, 1))
        self.assertIn("Action ledger — 2026-12-26 (as of 2026-12-26)", ledger_lines(output)[0])
        lines = ledger_lines(output)
        self.assertTrue(any("calendar.add_event" in line and "approval apr_used" in line for line in lines))
        self.assertTrue(any("apr_pending" in line for line in lines))
        self.assertIn("Approvals: pending 1, approved 0, denied 1, used 1, expired 0", lines)
        approvals_only = build_action_ledger(
            app, date(2026, 12, 26), date(2026, 12, 26), as_of=date(2026, 12, 26), approvals_only=True
        )
        approval_text = "\n".join(ledger_lines(approvals_only))
        self.assertIn("Pending approvals (1):", approval_text)
        self.assertIn("apr_pending calendar.edit_event", approval_text)
        self.assertEqual(
            approval_lines({"approvals": {"counts": {"pending": 0}, "pending": [], "requests_in_window": 0}}),
            ["Approvals: pending 0, approved 0, denied 0, used 0, expired 0",
             "Requests in this window: 0", "No pending approvals."],
        )

        # Window resolution and validation.
        today = date(2026, 12, 26)
        self.assertEqual(resolve_ledger_window(today), (date(2026, 12, 20), today))
        self.assertEqual(resolve_ledger_window(today, days=1), (today, today))
        self.assertEqual(resolve_ledger_window(today, on="2026-12-24"), (date(2026, 12, 24), date(2026, 12, 24)))
        self.assertEqual(resolve_ledger_window(today, since="2026-12-24", until="2026-12-25"), (date(2026, 12, 24), date(2026, 12, 25)))
        for kwargs in (
            {"on": "2026-12-26", "days": 1},
            {"days": 0},
            {"days": 366},
            {"days": True},
            {"days": 7, "since": "2026-12-20"},
            {"since": "2026-12-26", "until": "2026-12-20"},
            {"on": "2026-02-30"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(LedgerError):
                    resolve_ledger_window(today, **kwargs)

        # Verified capability execution with filters that exclude ledger.actions itself.
        with mock.patch("sakura.ledger.city_today", return_value=date(2026, 12, 26)):
            result = app.executor.execute(
                "ledger.actions", {"on": "2026-12-26", "capability": "calendar.add_event"},
                actor="user", source="cli",
            )
            self.assertEqual(result.status, "succeeded", result.error)
            self.assertTrue(result.verification["passed"])
            self.assertEqual(result.output["counts"]["total"], 1)
            pending_result = app.executor.execute(
                "ledger.actions", {"on": "2026-12-26", "approvals_only": True},
                actor="user", source="cli",
            )
            self.assertEqual(pending_result.status, "succeeded", pending_result.error)
            self.assertTrue(pending_result.verification["passed"])
            self.assertEqual(pending_result.output["approvals"]["pending"][0]["id"], "apr_pending")
            for args in (
                {"on": "2026-02-30"},
                {"on": "2026-12-26", "days": 1},
                {"since": "2026-12-26", "until": "2026-12-20"},
                {"limit": 201},
                {"days": 0},
                {"actor": "robot"},
            ):
                with self.subTest(args=args):
                    bad = app.executor.execute("ledger.actions", args, actor="user", source="cli")
                    self.assertNotEqual(bad.status, "succeeded")


class TrustAndEntryPointTests(LedgerCase):
    def test_trust_payload_levels_history_guards_and_verification(self):
        app = self.open_app()
        self.assertTrue(
            add_audit(
                app, "calendar.add_event", started_at="2026-12-26T12:00:00+00:00",
                policy_decision="approval_required", approval_id="apr_used",
                verification={"passed": True, "message": "ok"},
            )
        )
        add_audit(
            app, "calendar.add_event", actor="model", source="model", status="denied",
            policy_decision="deny", started_at="2026-12-26T13:00:00+00:00",
        )
        add_audit(app, "nepal.date", started_at="2026-12-26T14:00:00+00:00", verification={"passed": True, "message": "ok"})
        add_approval(app, "apr_pending", "calendar.add_event", status="pending")
        add_approval(
            app, "apr_used", "calendar.add_event", status="used",
            decided_at="2026-12-26T11:30:00+00:00", used_at="2026-12-26T12:00:00+00:00",
        )
        add_approval(app, "apr_denied", "shell.run", status="denied", decided_at="2026-12-26T15:00:00+00:00")
        action_path = self.tmp / "event.txt"
        action_path.write_text("old", encoding="utf-8")
        app.undo.record(
            audit_id=1, capability_id="calendar.add_event", summary="Add event",
            actions=[{"kind": "file_restore", "path": str(action_path), "content": "old"}],
        )
        app.jobs.submit_reminder("active reminder", due_at="2030-01-01T09:00:00Z")

        output = build_trust_payload(app)
        self.assertEqual([item["name"] for item in output["levels"]], ["observe", "confirm", "owner_only"])
        counts = output["counts"]
        self.assertEqual(counts["capabilities"], len(app.registry.list()))
        self.assertEqual(counts["observe"] + counts["confirm"] + counts["owner_only"], counts["capabilities"])
        self.assertEqual(counts["requires_approval"], counts["confirm"] + counts["owner_only"])
        self.assertEqual(counts["runs_without_asking"], counts["observe"])
        self.assertEqual(counts["audit_records"], 3)
        self.assertEqual((counts["actions_succeeded"], counts["actions_denied"]), (2, 1))
        self.assertEqual(
            (counts["approvals_pending"], counts["approvals_used"], counts["approvals_denied"]),
            (1, 1, 1),
        )
        self.assertEqual((counts["undo_active"], counts["jobs_active"]), (1, 1))
        entries = {item["id"]: item for item in output["capabilities"]}
        self.assertEqual(entries["system.status"]["trust_level"], "observe")
        self.assertTrue(entries["system.status"]["runs_without_asking"])
        self.assertFalse(entries["system.status"]["requires_approval"])
        self.assertEqual(entries["nepal.date"]["trust_level"], "observe")
        self.assertEqual(entries["calendar.add_event"]["trust_level"], "confirm")
        self.assertTrue(entries["calendar.add_event"]["requires_approval"])
        self.assertEqual(entries["calendar.add_event"]["uses"], 2)
        self.assertEqual(entries["calendar.add_event"]["succeeded"], 1)
        self.assertEqual(entries["calendar.add_event"]["denied"], 1)
        self.assertEqual(entries["calendar.add_event"]["pending_approvals"], 1)
        self.assertEqual(entries["calendar.add_event"]["approvals_used"], 1)
        self.assertEqual(entries["calendar.add_event"]["active_undo"], 1)
        for cap_id in ("memory.save", "shell.run", "service.restart", "undo.last"):
            self.assertEqual(entries[cap_id]["trust_level"], "owner_only", cap_id)
        self.assertTrue(entries["memory.save"]["always_approval"])
        self.assertTrue(entries["shell.run"]["alone"])
        guardrails = output["guardrails"]
        self.assertTrue(guardrails["exact_argument_digest"])
        self.assertTrue(guardrails["single_use_approvals"])
        self.assertTrue(guardrails["audit_chain_ok"])
        self.assertEqual(guardrails["approval_ttl_seconds"], app.config.approval_ttl_seconds)
        self.assertEqual(guardrails["modes"], {"web": "off", "browser": "off", "screen": "off"})
        lines = trust_lines(output)
        self.assertEqual(lines[0], "Trust levels (read-only view; policy is unchanged)")
        self.assertTrue(any(line.startswith("Observe — runs without approval") for line in lines))
        self.assertTrue(any(line.startswith("Confirm — requires exact approval") for line in lines))
        self.assertTrue(any(line.startswith("Owner-only — special rights") for line in lines))
        self.assertTrue(any(line.startswith("History: audit 3") for line in lines))

        preview = app.executor.execute("trust.levels", {}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        result = app.executor.execute("trust.levels", {}, actor="user", source="cli")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["counts"]["capabilities"], counts["capabilities"])
        self.assertEqual(result.output["counts"]["audit_records"], 3)

    def test_instant_cli_and_gateway_ledger_and_trust(self):
        app = self.open_app()
        executed = app.executor.execute("nepal.date", {"date": "2026-12-26"}, actor="user", source="cli")
        self.assertEqual(executed.status, "succeeded", executed.error)
        pending = app.approvals.create_request(
            capability_id="calendar.add_event", args={"summary": "Team sync"},
            digest="digest_pending", actor="user", source="cli",
            preview={"effect": "add calendar event Team sync", "mutates": True},
        )
        answer = answer_now(app, "what did sakura do today")
        self.assertIsNotNone(answer)
        self.assertEqual(answer.capability_id, "ledger.actions")
        self.assertIn("Action ledger —", answer.answer)
        self.assertIn("nepal.date", answer.answer)
        self.assertTrue(answer.result.verification["passed"])
        pending_answer = answer_now(app, "what is waiting for my approval")
        self.assertIsNotNone(pending_answer)
        self.assertEqual(pending_answer.capability_id, "ledger.actions")
        self.assertEqual(pending_answer.args.get("approvals_only"), True)
        self.assertIn("Pending approvals (1):", pending_answer.answer)
        self.assertIn(pending["id"], pending_answer.answer)
        self.assertIn("add calendar event Team sync", pending_answer.answer)
        self.assertTrue(pending_answer.result.verification["passed"])
        self.assertEqual(answer_now(app, "pending approvals").capability_id, "ledger.actions")
        trust_answer = answer_now(app, "what are sakura's trust levels")
        self.assertIsNotNone(trust_answer)
        self.assertEqual(trust_answer.capability_id, "trust.levels")
        self.assertIn("Trust levels (read-only view; policy is unchanged)", trust_answer.answer)
        self.assertIn("Observe —", trust_answer.answer)
        self.assertTrue(trust_answer.result.verification["passed"])
        self.assertEqual(answer_now(app, "what can sakura do without asking").capability_id, "trust.levels")
        self.assertEqual(answer_now(app, "what needs my approval").capability_id, "trust.levels")
        for cap_id in ("ledger.actions", "trust.levels"):
            cap = app.registry.get(cap_id)
            self.assertTrue(cap.model_local_only)
            self.assertTrue(cap.on_shelf)
            preview = app.executor.execute(cap_id, {}, dry_run=True)
            self.assertEqual(preview.status, "preview")
            self.assertFalse(preview.preview["mutates"])

        res = self.run_cli("ledger", "--days", "1", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        result = json.loads(res.stdout)
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue(result["verification"]["passed"])
        self.assertGreaterEqual(result["output"]["counts"]["total"], 1)
        res = self.run_cli("ledger", "--days", "1", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (ledger.actions)", res.stdout)
        self.assertIn("Action ledger —", res.stdout)
        self.assertIn("verification: passed", res.stdout)
        res = self.run_cli("ledger", "--approvals", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        approval_result = json.loads(res.stdout)
        self.assertTrue(approval_result["output"]["approvals_only"])
        self.assertEqual(approval_result["output"]["approvals"]["pending"][0]["id"], pending["id"])
        utc_today = datetime.now(timezone.utc).date().isoformat()
        res = self.run_cli("ledger", "--on", utc_today, "--capability", "nepal.date", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["output"]["counts"]["total"], 1)
        for args in (
            ("ledger", "--on", "2026-02-30"),
            ("ledger", "--on", "2026-12-26", "--days", "1"),
            ("ledger", "--since", "2026-12-26", "--until", "2026-12-20"),
            ("ledger", "--days", "0"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
        res = self.run_cli("trust", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        trust_result = json.loads(res.stdout)
        self.assertEqual(trust_result["status"], "succeeded")
        self.assertTrue(trust_result["verification"]["passed"])
        self.assertIn("capabilities", trust_result["output"]["counts"])
        res = self.run_cli("trust", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Trust levels (read-only view; policy is unchanged)", res.stdout)
        self.assertIn("verification: passed", res.stdout)

        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        self.assertTrue(gateway.handle_line("ledger"))
        text = "\n".join(said)
        self.assertIn("Action ledger —", text)
        self.assertIn("verification: passed", text)
        said.clear()
        self.assertTrue(gateway.handle_line("ledger approvals"))
        text = "\n".join(said)
        self.assertIn("Approvals: pending 1", text)
        self.assertIn(pending["id"], text)
        said.clear()
        self.assertTrue(gateway.handle_line("trust"))
        text = "\n".join(said)
        self.assertIn("Trust levels (read-only view; policy is unchanged)", text)
        self.assertIn("Guardrails:", text)
        self.assertIn("verification: passed", text)


if __name__ == "__main__":
    unittest.main()
