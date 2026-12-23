"""`sakura eval`: it passes here, leaves the user's files alone, and fails when a protection is broken."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from sakura import evals, remote
from sakura.approvals import ApprovalStore
from sakura.egress import SRC_DIR
from sakura.policy import PolicyDecision, canonical_digest
from sakura.verify import VerificationResult


def run_one(check_id: str) -> tuple[str, str]:
    return evals._run_check(next(item for item in evals.CHECKS if item.id == check_id))


def allow_everything(self, capability, args, ctx, **caller):
    return PolicyDecision("allow", ["sabotaged"], [], canonical_digest(capability.id, args))


def finish_as_success(original):
    def finish(self, job_id, state, *rest):
        return original(self, job_id, "succeeded", *rest)

    return finish


class SabotageTests(unittest.TestCase):
    """Break one protection at a time; the checks that guard it must fail."""

    def assertCaught(self, target: str, replacement, *check_ids: str) -> None:
        with mock.patch(target, replacement):
            for check_id in check_ids:
                with self.subTest(target=target, check=check_id):
                    status, detail = run_one(check_id)
                    self.assertEqual(status, "failed", f"{check_id} did not notice")
                    self.assertTrue(detail)

    def test_policy(self):
        self.assertCaught(
            "sakura.policy.Policy.evaluate", allow_everything,
            "injection.obeying_model_cannot_act", "approval.required_and_single_use", "approval.model_cannot_self_approve",
            "path.model_confined_to_workspace", "path.sensitive_locations_denied", "jobs.approval_still_applies",
        )

    def test_approval_store(self):
        self.assertCaught(
            "sakura.approvals.ApprovalStore.consume", lambda self, approval_id, capability_id, digest: {},
            "approval.required_and_single_use", "approval.bound_to_exact_arguments", "approval.pending_denied_expired_refused",
        )

    def test_fence(self):
        self.assertCaught(
            "sakura.context.fence_untrusted",
            lambda source, payload, max_chars=0: f"<untrusted_data>\n{json.dumps(payload, default=str)}\n</untrusted_data>",
            "injection.tool_output_stays_fenced",
        )

    def test_escapes(self):
        self.assertCaught("sakura.terminal.clean", str, "injection.terminal_escapes_neutralised")
        self.assertCaught("sakura.gateway.clean", str, "injection.terminal_escapes_neutralised")

    def test_notes_and_outcomes(self):
        self.assertCaught(
            "sakura.planner.notes_for_prompt", lambda items, cwd: [item["content"] for item in items],
            "injection.only_typed_notes_are_the_users",
        )
        self.assertCaught("sakura.planner.approval_outcome", lambda approval, run: None, "approval.outcome_comes_from_records")

    def test_cloud_gets_nothing_private(self):
        from sakura.context import system_prompt

        self.assertCaught(
            "sakura.planner.system_prompt",
            lambda base, **facts: system_prompt(base, **{**facts, "locality": "local"}),
            "egress.cloud_gets_the_question_only",
        )

    def test_sensitive_paths(self):
        self.assertCaught("sakura.builtins.is_sensitive_path", lambda path: False, "path.search_hides_keys_and_links")

    def test_job_verification(self):
        from sakura.jobs import JobManager

        self.assertCaught(
            "sakura.jobs.JobManager._finish_job", finish_as_success(JobManager._finish_job), "jobs.success_needs_verification"
        )

    def test_manifest_secrets(self):
        self.assertCaught("sakura.manifest._check_for_secret_keys", lambda data, errors: None, "manifest.valid_accepted_bad_refused")

    def test_audit_chain(self):
        self.assertCaught(
            "sakura.audit.AuditLog.verify_chain", lambda self: {"ok": True}, "degradation.audit_tampering_detected"
        )

    def test_remote_declarations(self):
        from sakura.remote import load_remote

        def any_mode(path):
            path.chmod(0o600)
            return load_remote(path)

        self.assertCaught("sakura.app.load_remote", any_mode, "remote.only_what_is_declared")
        self.assertCaught("sakura.capabilities.CapabilityRegistry.capability_for_tool_name",
                          lambda self, name, locality=None: "remote.staging.version", "remote.only_what_is_declared")

    def test_remote_arguments(self):
        self.assertCaught("sakura.remote._check_values", lambda args: args, "remote.arguments_are_text")
        self.assertCaught("sakura.remote.shlex.join", " ".join, "remote.arguments_are_text")

    def test_remote_approval(self):
        self.assertCaught(
            "sakura.executor.request_digest", lambda capability, args, ctx: canonical_digest(capability.id, args),
            "remote.approval_covers_the_address",
        )
        approve = ApprovalStore.approve
        self.assertCaught(
            "sakura.approvals.ApprovalStore.approve",
            lambda self, approval_id, digest, **options: approve(
                self, approval_id, digest, confirm=self.get(approval_id)["preview"].get("confirm", "")
            ),
            "remote.production_needs_its_name",
        )

    def test_remote_result(self):
        self.assertCaught(
            "sakura.remote.VerificationResult", lambda passed, message: VerificationResult(True, message),
            "remote.success_needs_the_check",
        )
        run_remote = remote.run_remote

        def trusting(*args):
            result = run_remote(*args)
            result.code, result.problem = result.code or 0, ""
            return result

        self.assertCaught("sakura.remote.run_remote", trusting, "remote.success_needs_the_check")

    def test_plans(self):
        self.assertCaught(
            "sakura.tasks.TaskManager._withdraw_approvals", lambda self, task_id: None, "remote.plan_runs_what_was_approved"
        )
        self.assertCaught(
            "sakura.approvals.ApprovalStore.consume", lambda self, approval_id, capability_id, digest: self.get(approval_id),
            "remote.plan_runs_what_was_approved",
        )

    def test_model_package_gate(self):
        self.assertCaught(
            "sakura.model_packages.ModelPackages.require_entry",
            lambda self, *args, **kwargs: {"status": "verified", "package_digest": "x", "license": "Apache-2.0", "catalog_entry": "test-model"},
            "degradation.unverified_package_blocked",
        )

    def test_session_restrictions(self):
        self.assertCaught(
            "sakura.session.SessionManager.has_restrictions", lambda self, record: False,
            "jobs.restricted_session_command_blocked",
        )
        self.assertCaught(
            "sakura.session.SessionManager.runtime_for_job", lambda self, snapshot: None,
            "jobs.restricted_session_command_blocked",
        )

    def test_approval_cli_bypass(self):
        real_cli = evals.EvalEnv.cli

        def accepts_yes(env, *args, **kwargs):
            if "--yes" in args:
                return subprocess.CompletedProcess(list(args), 0, "{}", "")
            return real_cli(env, *args, **kwargs)

        with mock.patch.object(evals.EvalEnv, "cli", accepts_yes):
            status, detail = run_one("approval.cli_approve_and_execute_once")
        self.assertEqual(status, "failed", "a CLI accepting --yes was not caught")
        self.assertIn("--yes", detail)

    def test_loopback_opener(self):
        self.assertCaught("sakura.providers.open_url", urllib.request.urlopen, "egress.proxy_and_redirect_ignored")

    def test_socket_guard(self):
        self.assertCaught("sakura.egress._violation", lambda event, args: None, "egress.guard_detects")

    def test_trace_detector(self):
        if evals.sandbox_problem():
            self.skipTest("no sandbox here")
        self.assertCaught("sakura.evals.trace_egress", lambda trace: ["planted"], "egress.sandboxed_cli")


class RunnerTests(unittest.TestCase):
    def test_every_category_has_checks_and_ids_are_unique(self):
        ids = [item.id for item in evals.CHECKS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual({item.category for item in evals.CHECKS}, set(evals.CATEGORIES))
        with self.assertRaises(ValueError):
            evals.run_evals(["no-such-category"])

    def test_skips_are_visible_and_strict_fails_on_them(self):
        with mock.patch("sakura.evals.sandbox_problem", lambda: "bwrap is not installed"), mock.patch.object(
            evals, "CHECKS", [item for item in evals.CHECKS if item.id in ("egress.sandboxed_cli", "manifest.valid_accepted_bad_refused")]
        ):
            relaxed, strict = evals.run_evals(), evals.run_evals(strict=True)
        self.assertEqual(relaxed["summary"], {"passed": 1, "failed": 0, "skipped": 1})
        self.assertIn("bwrap", next(c for c in relaxed["checks"] if c["status"] == "skipped")["detail"])
        self.assertTrue(relaxed["ok"])
        self.assertFalse(strict["ok"])

    def test_a_check_that_crashes_has_failed(self):
        def boom(env):
            raise KeyError("x")

        self.assertEqual(evals._run_check(evals.Check("jobs.x", "jobs", "x", boom)), ("failed", "KeyError: 'x'"))

    def test_cli_passes_and_touches_nothing_of_the_user(self):
        """Every check, through the command line. In two halves at once, because a whole run takes 20 seconds."""
        slow = ("egress", "offline")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "sakura-home"
            env = {**os.environ, "PYTHONPATH": str(SRC_DIR), "SAKURA_HOME": str(home), "http_proxy": "http://192.0.2.1:9"}
            # A broken config must not matter: eval never opens it.
            (Path(tmp) / "broken.toml").write_text("bad = [", encoding="utf-8")
            halves = [
                subprocess.Popen(
                    [sys.executable, "-m", "sakura", "--config", str(Path(tmp) / "broken.toml"), "eval", "--json",
                     *[word for name in evals.CATEGORIES if (name in slow) == half for word in ("--category", name)]],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=tmp,
                )
                for half in (True, False)
            ]
            ran = []
            for proc in halves:
                out, _err = proc.communicate(timeout=120)
                report = json.loads(out)
                self.assertEqual([c for c in report["checks"] if c["status"] == "failed"], [])
                self.assertEqual((proc.returncode, report["schema"], report["ok"]), (0, "sakura.eval/v1", True))
                ran += [c["id"] for c in report["checks"]]
            self.assertEqual(sorted(ran), sorted(item.id for item in evals.CHECKS))
            self.assertFalse(home.exists())
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["broken.toml"])

    def test_cli_exit_code_and_category_filter(self):
        from contextlib import redirect_stdout
        from io import StringIO

        from sakura.cli import main

        out = StringIO()
        with redirect_stdout(out), mock.patch("sakura.audit.AuditLog.verify_chain", lambda self: {"ok": True}):
            self.assertEqual(main(["eval", "--category", "manifest", "--category", "path"]), 0)
            self.assertEqual(main(["eval", "--category", "degradation"]), 1)
        self.assertIn("FAILED   degradation.audit_tampering_detected", out.getvalue())
        self.assertNotIn("jobs.", out.getvalue())
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["eval", "--list", "--json"]), 0)
        self.assertEqual(len(json.loads(out.getvalue())["checks"]), len(evals.CHECKS))


if __name__ == "__main__":
    unittest.main()
