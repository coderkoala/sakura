import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from support import env_with_fake_bin, make_app, make_paths, write_executable

from sakura.gateway_render import undoable
from sakura.approvals import ApprovalError
from sakura.capabilities import (
    ArgSpec,
    ArgValidationError,
    Capability,
    CapabilityContext,
    CapabilityRegistry,
)
from sakura.config import default_config
from sakura.db import Database
from sakura.policy import Policy, canonical_digest
from sakura.runtime import RuntimePaths

FAKE_SYSTEMCTL = """#!/usr/bin/env python3
import os, pathlib, sys
state = pathlib.Path(os.environ["FAKE_SYSTEMCTL_STATE"])
verify_fail = pathlib.Path(os.environ["FAKE_SYSTEMCTL_VERIFY_FAIL"])
restart_fail = pathlib.Path(os.environ["FAKE_SYSTEMCTL_RESTART_FAIL"])
args = sys.argv[1:]
if args and args[0] == "--user":
    args = args[1:]
if not args:
    sys.exit(2)
cmd = args[0]
active = state.exists()
if cmd == "show":
    print("LoadState=loaded")
    print("ActiveState=" + ("active" if active else "inactive"))
    print("SubState=" + ("running" if active else "dead"))
    print("UnitFileState=enabled")
    sys.exit(0)
if cmd == "is-active":
    if active:
        print("active")
        sys.exit(0)
    print("inactive")
    sys.exit(3)
if cmd == "restart":
    if restart_fail.exists():
        print("restart failed", file=sys.stderr)
        sys.exit(1)
    if not verify_fail.exists():
        state.write_text("active")
        print("restarted")
    else:
        print("pretend success")
    sys.exit(0)
print("unsupported", file=sys.stderr)
sys.exit(2)
"""

FAKE_FFMPEG = """#!/usr/bin/env python3
import os, pathlib, sys
args = sys.argv[1:]
if "-i" not in args:
    sys.exit(2)
inp = pathlib.Path(args[args.index("-i") + 1])
out = pathlib.Path(args[-1])
if not inp.exists():
    print("missing input", file=sys.stderr)
    sys.exit(1)
if os.environ.get("SAKURA_FAKE_BAD"):
    out.write_bytes(b"not-media")
    sys.exit(0)
ext = out.suffix.lstrip(".")
prefix = {"opus": b"OggS", "mp3": b"ID3", "wav": b"RIFF", "flac": b"fLaC"}.get(ext, b"data")
if ext == "wav":
    out.write_bytes(b"RIFF" + b"\\x00" * 12)
else:
    out.write_bytes(prefix + b"fake-media")
sys.exit(0)
"""

FAKE_FFPROBE = """#!/usr/bin/env python3
import pathlib, sys
path = pathlib.Path(sys.argv[-1])
if not path.exists():
    sys.exit(1)
head = path.read_bytes()[:16]
if head.startswith(b"OggS"):
    print("ogg")
elif head.startswith(b"ID3"):
    print("mp3")
elif head.startswith(b"RIFF"):
    print("wav")
elif head.startswith(b"fLaC"):
    print("flac")
else:
    print("unknown")
sys.exit(0)
"""


class CapabilityRegistryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.app = make_app(self.tmp)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.app.close)

    def test_required_capability_contract_and_metadata(self):
        (self.tmp / "a.mp3").write_bytes(b"ID3")
        registry = self.app.registry
        ids = {cap.id for cap in registry.list()}
        for required in (
            "service.restart",
            "media.convert",
            "files.search",
            "system.status",
            "git.status",
        ):
            self.assertIn(required, ids)
        for cap in registry.list():
            described = cap.describe()
            self.assertTrue(described["description"])
            self.assertTrue(described["risk"])
            self.assertTrue(described["permission"])
            self.assertTrue(described["idempotency"])
            self.assertTrue(described["rollback"])
            self.assertGreater(described["timeout_s"], 0)
            if cap.on_shelf:  # tests/library tries these on a made-up computer
                continue
            preview = cap.preview(cap.validate({} if not self._required(cap) else self._valid_args(cap.id)), CapabilityContext(cwd=str(self.tmp)))
            self.assertIn("capability", preview)
            self.assertIn("mutates", preview)
        tools = registry.model_tools()
        names = {tool["function"]["name"] for tool in tools}
        for cap in registry.list():
            self.assertEqual(cap.model_tool_name() in names, not cap.on_shelf and not cap.owner_only)
            self.assertEqual(registry.capability_for_tool_name(cap.model_tool_name()), None if cap.owner_only else cap.id)
        self.assertEqual([cap.id for cap in registry.list() if cap.owner_only], ["keys.press", "keys.write", "programs.site", "voice.keep"])
        # Free-form shell exists only as the owner-approved shell.run (exact approval every time).
        shell = registry.get("shell.run")
        self.assertTrue(shell.always_approval and shell.alone and shell.model_local_only)
        self.assertNotIn("exec", ids)
        self.assertFalse(any(cap_id.endswith(".exec") for cap_id in ids))

    @staticmethod
    def _required(cap):
        return any(spec.required for spec in cap.args.values())

    @staticmethod
    def _valid_args(cap_id):
        return {
            "programs.site": {"site": "YouTube"},
            "keys.press": {"which": "down"},
            "voice.keep": {"text": "hello"},
            "keys.write": {"text": "hello"},
            "service.restart": {"service": "nginx"},
            "service.status": {"service": "nginx"},
            "media.convert": {"input": "a.mp3", "format": "opus"},
            "memory.search": {"query": "x"},
            "memory.save": {"content": "a note"},
            "contacts.find": {"query": "x"},
            "contacts.card": {"name": "Priya"},
            "docs.search": {"query": "x"},
            "tools.find": {"about": "sound"},
            "files.search": {},
            "system.status": {},
            "git.status": {},
            "time.now": {},
            "calc.run": {"code": "1 + 1"},
            "plan.run": {"steps": ["git.status", "system.status"]},
            "shell.run": {"command": "true"},
        }[cap_id]

    def test_typed_validation_rejects_unknown_wrong_types_and_injection(self):
        files = self.app.registry.get("files.search")
        with self.assertRaises(ArgValidationError):
            files.validate({"unknown": 1})
        with self.assertRaises(ArgValidationError):
            files.validate({"min_size": "big"})
        with self.assertRaises(ArgValidationError):
            self.app.registry.get("service.restart").validate({"service": "nginx; rm -rf /"})
        with self.assertRaises(ArgValidationError):
            self.app.registry.get("service.restart").validate({"service": "--help"})
        with self.assertRaises(ArgValidationError):
            self.app.registry.get("media.convert").validate({"input": "a.mp3", "format": "exe"})
        with self.assertRaises(ArgValidationError):
            files.validate({"root": "/tmp/a\x00b"})
        with self.assertRaises(ArgValidationError):
            files.validate({"extensions": ["pdf\n"]})
        with self.assertRaises(ArgValidationError):
            files.validate({"extensions": ["../../etc"]})
        # Custom capability schema unknown type is rejected at registration/validation.
        registry = CapabilityRegistry()
        cap = Capability(
            id="test.noop",
            description="test",
            args={"x": ArgSpec("int", min_value=1, max_value=3)},
            risk=frozenset({"read"}),
            permission="none",
            idempotency="yes",
            rollback="none",
            preview_fn=lambda a, c: {"mutates": False},
            run_fn=lambda c, a: {},
            verify_fn=lambda c, a, o: None,
        )
        with self.assertRaises(ArgValidationError):
            cap.validate({"x": 9})
        with self.assertRaises(ArgValidationError):
            cap.validate({"x": True})


class ExecutorPolicyApprovalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.fakebin = self.tmp / "fakebin"
        self.fakebin.mkdir()
        write_executable(self.fakebin / "systemctl", FAKE_SYSTEMCTL)
        write_executable(self.fakebin / "ffmpeg", FAKE_FFMPEG)
        write_executable(self.fakebin / "ffprobe", FAKE_FFPROBE)
        self.state_file = self.tmp / "service.state"
        self.verify_fail = self.tmp / "verify_fail"
        self.restart_fail = self.tmp / "restart_fail"
        self.env = env_with_fake_bin(self.fakebin)
        self.env.update(
            {
                "FAKE_SYSTEMCTL_STATE": str(self.state_file),
                "FAKE_SYSTEMCTL_VERIFY_FAIL": str(self.verify_fail),
                "FAKE_SYSTEMCTL_RESTART_FAIL": str(self.restart_fail),
            }
        )
        self.app = make_app(self.tmp)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.app.close)

    def ctx(self, cwd=None):
        return CapabilityContext(
            env=dict(self.env), cwd=str(cwd or self.work), memory=self.app.memory
        )

    def test_read_only_capabilities_and_preview(self):
        ctx = self.ctx()
        status = self.app.executor.execute("system.status", {}, actor="user", source="deterministic", ctx=ctx)
        self.assertEqual(status.status, "succeeded", status.error)
        self.assertGreater(status.output["memory"]["total_bytes"], 0)
        self.assertTrue(status.verification["passed"])
        self.assertIsNotNone(status.audit_id)

        # files.search filters, excludes sensitive paths, preview has no mutation.
        big = self.work / "big.pdf"
        with big.open("wb") as fh:
            fh.truncate(11 * 1024 * 1024)
        (self.work / "small.pdf").write_bytes(b"%PDF")
        (self.work / ".ssh").mkdir()
        (self.work / ".ssh" / "secret.pdf").write_bytes(b"secret")
        (self.work / "secret.age").write_bytes(b"age")
        preview = self.app.executor.execute(
            "files.search",
            {"root": str(self.work), "extensions": ["pdf"], "min_size": 10 * 1024 * 1024},
            actor="user",
            source="deterministic",
            ctx=ctx,
            dry_run=True,
        )
        self.assertEqual(preview.status, "preview")
        self.assertEqual(preview.policy["decision"], "allow")
        result = self.app.executor.execute(
            "files.search",
            {"root": str(self.work), "extensions": ["pdf"], "min_size": 10 * 1024 * 1024},
            actor="user",
            source="deterministic",
            ctx=ctx,
        )
        self.assertEqual(result.status, "succeeded", result.error)
        paths = [item["path"] for item in result.output["results"]]
        self.assertEqual(paths, [str(big)])
        self.assertTrue(result.verification["passed"])

        # sensitive root denied before execution
        denied = self.app.executor.execute(
            "files.search",
            {"root": str(self.work / ".ssh")},
            actor="user",
            source="deterministic",
            ctx=ctx,
        )
        self.assertEqual(denied.status, "denied")
        # model cannot search outside its workspace
        outside = self.tmp / "outside"
        outside.mkdir()
        denied_model = self.app.executor.execute(
            "files.search",
            {"root": str(outside)},
            actor="model",
            source="model",
            ctx=ctx,
        )
        self.assertEqual(denied_model.status, "denied")
        self.assertIn("outside the current workspace", denied_model.error)

    def test_git_status(self):
        if not shutil_which("git"):
            self.skipTest("git not installed")
        subprocess.run(["git", "init", "-q"], cwd=self.work, check=True)
        (self.work / "a.txt").write_text("hello", encoding="utf-8")
        ctx = self.ctx()
        result = self.app.executor.execute(
            "git.status", {"path": str(self.work)}, actor="user", source="deterministic", ctx=ctx
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertTrue(any(e["path"].endswith("a.txt") for e in result.output["entries"]))

    def test_memory_search_capability(self):
        self.app.memory.add("user", "prefers opus audio")
        ctx = self.ctx()
        result = self.app.executor.execute(
            "memory.search", {"query": "opus"}, actor="user", source="deterministic", ctx=ctx
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(len(result.output["results"]), 1)
        self.assertIn("opus", result.output["results"][0]["content"])

    def test_service_restart_requires_exact_approval_and_verifies(self):
        ctx = self.ctx()
        preview = self.app.executor.execute(
            "service.restart", {"service": "nginx"}, actor="user", source="deterministic", ctx=ctx, dry_run=True
        )
        self.assertEqual(preview.status, "preview")
        self.assertFalse(self.state_file.exists())
        self.assertEqual(preview.preview["argv"], ["systemctl", "restart", "nginx"])

        pending = self.app.executor.execute(
            "service.restart", {"service": "nginx"}, actor="user", source="deterministic", ctx=ctx
        )
        self.assertEqual(pending.status, "approval_required")
        self.assertIsNotNone(pending.approval_id)
        self.assertFalse(self.state_file.exists())

        # Wrong digest cannot approve; mismatched args cannot consume.
        with self.assertRaises(ApprovalError):
            self.app.approvals.approve(pending.approval_id, "0" * 64)
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        with self.assertRaises(ApprovalError):
            self.app.approvals.consume(pending.approval_id, "service.restart", canonical_digest("service.restart", {"service": "redis", "scope": "system"}))

        executed = self.app.executor.execute(
            "service.restart",
            {"service": "nginx"},
            actor="user",
            source="deterministic",
            ctx=ctx,
            approval_id=pending.approval_id,
        )
        self.assertEqual(executed.status, "succeeded", executed.error)
        self.assertTrue(executed.verification["passed"])
        self.assertEqual(self.state_file.read_text(), "active")
        # approval is single-use
        reused = self.app.executor.execute(
            "service.restart",
            {"service": "nginx"},
            actor="user",
            source="deterministic",
            ctx=ctx,
            approval_id=pending.approval_id,
        )
        self.assertEqual(reused.status, "approval_invalid")

    def test_exit_zero_but_verification_failure_is_not_success(self):
        ctx = self.ctx()
        pending = self.app.executor.execute(
            "service.restart", {"service": "nginx"}, actor="user", source="deterministic", ctx=ctx
        )
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        self.verify_fail.write_text("1")
        result = self.app.executor.execute(
            "service.restart",
            {"service": "nginx"},
            actor="user",
            source="deterministic",
            ctx=ctx,
            approval_id=pending.approval_id,
        )
        self.assertEqual(result.status, "verification_failed")
        self.assertFalse(result.verification["passed"])
        self.assertEqual(result.exit_code, 0)

    def test_restart_nonzero_exit_is_failure(self):
        ctx = self.ctx()
        pending = self.app.executor.execute(
            "service.status", {"service": "nginx"}, actor="user", source="deterministic", ctx=ctx
        )
        self.assertEqual(pending.status, "succeeded")
        pending = self.app.executor.execute(
            "service.restart", {"service": "nginx"}, actor="user", source="deterministic", ctx=ctx
        )
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        self.restart_fail.write_text("1")
        result = self.app.executor.execute(
            "service.restart",
            {"service": "nginx"},
            actor="user",
            source="deterministic",
            ctx=ctx,
            approval_id=pending.approval_id,
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("restart", result.error)

    def test_model_cannot_self_approve_or_bypass_policy(self):
        ctx = self.ctx()
        calls = []

        def approver(payload):
            calls.append(payload)
            return True

        result = self.app.executor.execute(
            "service.restart",
            {"service": "nginx"},
            actor="model",
            source="model",
            ctx=ctx,
            interactive_approver=approver,
        )
        self.assertEqual(result.status, "approval_required")
        self.assertEqual(calls, [])
        self.assertFalse(self.state_file.exists())
        # model cannot pass approval token through capability arguments
        injected = self.app.executor.execute(
            "service.restart",
            {"service": "nginx", "approval_id": "fake"},
            actor="model",
            source="model",
            ctx=ctx,
        )
        self.assertEqual(injected.status, "invalid_arguments")

    def test_interactive_user_approval_paths(self):
        ctx = self.ctx()
        result = self.app.executor.execute(
            "service.restart",
            {"service": "nginx"},
            actor="user",
            source="deterministic",
            ctx=ctx,
            interactive_approver=lambda payload: True,
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(self.state_file.exists())
        declined = self.app.executor.execute(
            "service.restart",
            {"service": "nginx"},
            actor="user",
            source="deterministic",
            ctx=ctx,
            interactive_approver=lambda payload: False,
        )
        self.assertEqual(declined.status, "denied")

    def test_all_risky_flags_require_approval_and_model_policy_is_external(self):
        from sakura.policy import Policy

        def cap(risk):
            return Capability(
                id=f"test.{risk}",
                description="policy test",
                args={},
                risk=frozenset({risk}),
                permission="test",
                idempotency="test",
                rollback="test",
                preview_fn=lambda a, c: {"mutates": risk != "read"},
                run_fn=lambda c, a: {"returncode": 0},
                verify_fn=lambda c, a, o: None,
            )

        policy = Policy()
        ctx = self.ctx()
        for risk in ("destructive", "privileged", "external", "irreversible"):
            for actor, source in (("user", "deterministic"), ("model", "model")):
                decision = policy.evaluate(cap(risk), {}, ctx, actor=actor, source=source)
                self.assertEqual(decision.decision, "approval_required", (risk, actor))
                self.assertTrue(decision.requires_approval)
                self.assertTrue(any(risk in reason for reason in decision.reasons))
        read_decision = policy.evaluate(cap("read"), {}, ctx, actor="model", source="model")
        self.assertEqual(read_decision.decision, "allow")
        modify_user = policy.evaluate(cap("modify"), {}, ctx, actor="user", source="deterministic")
        self.assertEqual(modify_user.decision, "allow")
        modify_model = policy.evaluate(cap("modify"), {}, ctx, actor="model", source="model")
        self.assertEqual(modify_model.decision, "approval_required")

    def test_approval_expiry_and_single_use(self):
        request = self.app.approvals.create_request(
            capability_id="service.restart",
            args={"service": "nginx", "scope": "system"},
            digest=canonical_digest("service.restart", {"service": "nginx", "scope": "system"}),
            actor="user",
            source="cli",
            preview={"mutating": True},
            ttl_seconds=-5,
        )
        with self.assertRaises(ApprovalError):
            self.app.approvals.approve(request["id"], canonical_digest("service.restart", {"service": "nginx", "scope": "system"}))

    def test_approval_is_bound_to_effective_absolute_path(self):
        dir_a = self.work / "a"
        dir_b = self.work / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        for d in (dir_a, dir_b):
            (d / "podcast.mp3").write_bytes(b"ID3" + b"x")
            (d / "podcast.opus").write_bytes(b"old-" + d.name.encode())
        ctx_a = self.ctx(cwd=dir_a)
        pending = self.app.executor.execute(
            "media.convert",
            {"input": "podcast.mp3", "format": "opus", "output": "podcast.opus", "force": True},
            actor="user",
            source="deterministic",
            ctx=ctx_a,
        )
        self.assertEqual(pending.status, "approval_required")
        self.assertIn(str(dir_a / "podcast.opus"), pending.args["output"])
        self.app.approvals.approve(pending.approval_id, pending.args_digest)
        # Same relative args from a different cwd resolve to a different absolute target,
        # so the approval digest must not match there.
        ctx_b = self.ctx(cwd=dir_b)
        reused = self.app.executor.execute(
            "media.convert",
            {"input": "podcast.mp3", "format": "opus", "output": "podcast.opus", "force": True},
            actor="user",
            source="deterministic",
            ctx=ctx_b,
            approval_id=pending.approval_id,
        )
        self.assertEqual(reused.status, "approval_invalid")
        self.assertEqual((dir_b / "podcast.opus").read_bytes(), b"old-b")

    def test_media_convert_and_verification(self):
        input_path = self.work / "podcast.mp3"
        input_path.write_bytes(b"ID3" + b"original")
        output_path = self.work / "podcast.opus"
        ctx = self.ctx()
        result = self.app.executor.execute(
            "media.convert",
            {"input": str(input_path), "format": "opus", "output": str(output_path)},
            actor="user",
            source="deterministic",
            ctx=ctx,
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(output_path.exists())
        self.assertTrue(output_path.read_bytes().startswith(b"OggS"))
        self.assertEqual(input_path.read_bytes(), b"ID3original")
        self.assertTrue(result.verification["passed"])

        # Refuses overwrite without force (no approval bypass).
        old = output_path.read_bytes()
        refused = self.app.executor.execute(
            "media.convert",
            {"input": str(input_path), "format": "opus", "output": str(output_path)},
            actor="user",
            source="deterministic",
            ctx=ctx,
        )
        self.assertEqual(refused.status, "denied")
        self.assertIn("is there already", refused.error)
        self.assertEqual(output_path.read_bytes(), old)

        # Force is destructive/irreversible and needs exact approval.
        forced = self.app.executor.execute(
            "media.convert",
            {"input": str(input_path), "format": "opus", "output": str(output_path), "force": True},
            actor="user",
            source="deterministic",
            ctx=ctx,
        )
        self.assertEqual(forced.status, "approval_required")
        self.assertFalse(undoable(self.app, forced.approval_id), "not by a spoken yes")
        fresh = self.app.executor.execute("media.convert", {"input": str(input_path), "format": "opus", "output": str(self.work / "new.opus")}, actor="model", source="model", ctx=ctx)
        self.assertTrue(undoable(self.app, fresh.approval_id), "a new file goes back to the trash")
        self.assertEqual(output_path.read_bytes(), old)
        self.app.approvals.approve(forced.approval_id, forced.args_digest)
        forced_ok = self.app.executor.execute(
            "media.convert",
            {"input": str(input_path), "format": "opus", "output": str(output_path), "force": True},
            actor="user",
            source="deterministic",
            ctx=ctx,
            approval_id=forced.approval_id,
        )
        self.assertEqual(forced_ok.status, "succeeded", forced_ok.error)

        # ffmpeg exits 0 but output format verification fails -> not success.
        bad_output = self.work / "bad.opus"
        bad_ctx = self.ctx()
        bad_ctx.env["SAKURA_FAKE_BAD"] = "1"
        bad = self.app.executor.execute(
            "media.convert",
            {"input": str(input_path), "format": "opus", "output": str(bad_output)},
            actor="user",
            source="deterministic",
            ctx=bad_ctx,
        )
        self.assertEqual(bad.status, "verification_failed")
        self.assertFalse(bad_output.exists())

    def test_preview_does_not_write_and_validation_failure_audited(self):
        ctx = self.ctx()
        result = self.app.executor.execute(
            "media.convert",
            {"input": "missing.mp3", "format": "opus"},
            actor="user",
            source="deterministic",
            ctx=ctx,
            dry_run=True,
        )
        self.assertEqual(result.status, "preview")
        self.assertFalse((self.work / "missing.opus").exists())
        bad = self.app.executor.execute(
            "service.restart",
            {"service": "bad name;ls"},
            actor="user",
            source="cli",
            ctx=ctx,
        )
        self.assertEqual(bad.status, "invalid_arguments")
        records = self.app.audit.list()
        self.assertTrue(any(r["status"] == "invalid_arguments" for r in records))

    def test_audit_hash_chain_detects_tampering(self):
        ctx = self.ctx()
        self.app.executor.execute("system.status", {}, actor="user", source="cli", ctx=ctx)
        self.app.executor.execute("files.search", {"root": str(self.work)}, actor="user", source="cli", ctx=ctx)
        result = self.app.audit.verify_chain()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["records"], 2)
        self.app.db.conn.execute(
            "UPDATE execution_records SET status='succeeded' WHERE id=1"
        )
        self.app.db.conn.execute(
            "UPDATE execution_records SET status='tampered' WHERE id=1"
        )
        self.app.db.conn.commit()
        tampered = self.app.audit.verify_chain()
        self.assertFalse(tampered["ok"])
        self.assertEqual(tampered["first_bad_id"], 1)


def shutil_which(name):
    from shutil import which

    return which(name)


class RealSystemdTests(unittest.TestCase):
    """The fakes above can only repeat our own idea of systemctl, so ask the real one too."""

    @unittest.skipUnless(
        Path("/run/systemd/system").is_dir() and shutil.which("systemctl"), "needs a running systemd"
    )
    def test_service_status_reads_real_systemd(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(Path(tmp))
            self.addCleanup(app.close)
            # init.scope holds PID 1: always there, always running, and reading it changes nothing.
            result = app.executor.execute("service.status", {"service": "init.scope"})
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.output["active"])
        self.assertEqual(
            [result.output[key] for key in ("load_state", "active_state", "sub_state")],
            ["loaded", "active", "running"],
        )


if __name__ == "__main__":
    unittest.main()
