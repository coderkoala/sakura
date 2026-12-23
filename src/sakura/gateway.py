"""Discoverable line-oriented interactive gateway (not a full-screen TUI)."""

import json
import os
import sys
from typing import Any, Callable

from . import __version__
from .app import SakuraApp
from .executor import ExecutionResult
from .manifest_bridge import (
    bridge_provenance,
    format_bridge_catalog,
    format_bridge_payload,
)
from .namespace import NAMESPACES, route_argv, route_text
from .planner import PlanResult
from .proc import CancelToken, sigint_cancel
from .render import (
    Renderer,
    json_block,
    provenance_documents,
    provenance_execution,
    provenance_memory,
    provenance_plan,
    provenance_request,
)
from .tasks import TaskError


class Gateway:
    def __init__(
        self,
        app: SakuraApp,
        *,
        input_fn: Callable[[str], str] | None = None,
        output_fn: Callable[[str], None] | None = None,
        interactive: bool | None = None,
    ):
        self.app = app
        self.input_fn = input_fn or input
        self._default_output = output_fn is None
        self.output_fn = output_fn or (lambda text: print(text))
        self.interactive = sys.stdin.isatty() if interactive is None else interactive
        self.renderer = Renderer(
            self.write,
            self.input_fn,
            interactive=self.interactive,
            page_lines=app.config.gateway_page_lines,
            width=app.config.gateway_width,
        )

    def write(self, text: str = "") -> None:
        self.output_fn(text)

    def emit_block(self, lines: list[str]) -> bool:
        return self.renderer.emit(lines)

    def card_lines(self, title: str, lines: list[str]) -> list[str]:
        return self.renderer.card(title, lines)

    def write_chunk(self, text: str) -> None:
        if not text:
            return
        if self._default_output:
            sys.stdout.write(text)
            sys.stdout.flush()
        else:
            self.output_fn(text)

    def banner(self) -> list[str]:
        status = self.app.models.active_status(probe=False)
        model_text = status.model or "unconfigured"
        if status.locality:
            model_text += f" via {status.provider_id} ({status.locality})"
        manifest = self.app.manifest()
        return [
            f"Sakura {__version__} — local-first personal assistant gateway",
            f"Active role/model: primary ({model_text})",
            f"Capabilities: {len(self.app.registry.list())}  Memory items: {self.app.memory.count()}  Jobs: {len(self.app.jobs.list(limit=100))}",
            f"Optional machine manifest: {manifest.status}",
            "Works offline. Type 'help' for commands, 'quit' to exit.",
        ]

    def run(self) -> int:
        for line in self.banner():
            self.write(line)
        while True:
            try:
                line = self.input_fn("sakura> ")
            except (EOFError, KeyboardInterrupt):
                self.write("")
                break
            if not self.handle_line(line):
                break
        return 0

    # ---- helpers ---------------------------------------------------------

    def _confirm(self, payload: dict[str, Any]) -> bool:
        if not self.interactive:
            return False
        capability_id = payload.get("capability_id")
        approval_id = payload.get("approval_id")
        expires_at = None
        if approval_id:
            try:
                expires_at = self.app.approvals.get(approval_id).get("expires_at")
            except Exception:
                expires_at = None
        lines = [
            provenance_request(
                payload.get("actor"),
                payload.get("source"),
                capability_id,
                pending=True,
            ),
            f"capability: {capability_id}",
            f"risk: {', '.join(payload.get('risk') or []) or 'unspecified'}",
        ]
        if approval_id:
            lines.append(f"approval id: {approval_id}")
        if expires_at:
            lines.append(f"expires: {expires_at}")
        lines.append(f"args digest: {payload.get('args_digest')}")
        lines.append("args:")
        lines.extend("  " + line for line in json_block(payload.get("args") or {}))
        lines.append("preview:")
        lines.extend("  " + line for line in json_block(payload.get("preview") or {}))
        reasons = payload.get("reasons") or []
        if reasons:
            lines.append("reasons:")
            lines.extend(f"  - {reason}" for reason in reasons)
        lines.append("nothing is executed unless you explicitly confirm below [y/N].")
        card = self.card_lines(f"Approval required: {capability_id}", lines)
        if not self.emit_block(card):
            self.write("Approval card paging stopped; no approval recorded.")
            return False
        try:
            answer = self.input_fn("Approve these exact arguments? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            return False
        return answer.strip().lower() in ("y", "yes")

    def _print_execution(self, result: ExecutionResult) -> None:
        if result.status == "preview":
            lines = [
                provenance_execution(result),
                f"capability: {result.capability_id}",
                f"args digest: {result.args_digest}",
                "nothing executed (dry-run preview)",
                "args:",
                *["  " + line for line in json_block(result.args or {})],
                "preview:",
                *["  " + line for line in json_block(result.preview or {})],
                "policy:",
                *["  " + line for line in json_block(result.policy or {})],
            ]
            self.emit_block(self.card_lines(f"Preview: {result.capability_id}", lines))
            return
        if result.status == "approval_required":
            lines = [
                provenance_execution(result),
                f"capability: {result.capability_id}",
                f"approval id: {result.approval_id}",
                f"args digest: {result.args_digest}",
            ]
            if result.policy and result.policy.get("reasons"):
                lines.append("reasons:")
                lines.extend(f"  - {reason}" for reason in result.policy["reasons"])
            lines.append("args:")
            lines.extend("  " + line for line in json_block(result.args or {}))
            lines.append("preview:")
            lines.extend("  " + line for line in json_block(result.preview or {}))
            lines.append(
                f"next: sakura approvals approve {result.approval_id} --digest {result.args_digest}"
            )
            lines.append(
                f"then: sakura do {result.capability_id} --args '{json.dumps(result.args, ensure_ascii=False, sort_keys=True)}' --approval-id {result.approval_id}"
            )
            self.emit_block(self.card_lines(f"Approval required: {result.capability_id}", lines))
            return
        lines = [
            provenance_execution(result),
            f"capability: {result.capability_id}",
            f"status: {result.status}",
        ]
        if result.error:
            lines.append(f"error: {result.error}")
        if result.verification:
            lines.append(
                f"verification: {'passed' if result.verification.get('passed') else 'failed'} — {result.verification.get('message')}"
            )
        if result.output is not None:
            lines.append("output:")
            lines.extend("  " + line for line in json_block(result.output, sort_keys=False))
        self.emit_block(self.card_lines(f"Execution: {result.capability_id}", lines))

    def _print_plan(self, result: PlanResult, *, suppress_answer: bool = False) -> None:
        provenance = provenance_plan(result)
        if result.status == "succeeded":
            if suppress_answer:
                self.write(provenance)
            else:
                answer_lines = (result.answer or "").splitlines() or [""]
                self.emit_block([provenance, *answer_lines])
            return
        if result.status == "approval_required":
            approval = result.approval or {}
            approval_id = approval.get("approval_id")
            record = None
            if approval_id:
                try:
                    record = self.app.approvals.get(approval_id)
                except Exception:
                    record = None
            capability_id = approval.get("capability_id") or "unknown"
            lines = [provenance, f"capability: {capability_id}"]
            if approval_id:
                lines.append(f"approval id: {approval_id}")
            if record and record.get("expires_at"):
                lines.append(f"expires: {record.get('expires_at')}")
            lines.append(f"args digest: {approval.get('args_digest')}")
            policy = approval.get("policy") if isinstance(approval.get("policy"), dict) else {}
            reasons = policy.get("reasons") or []
            if reasons:
                lines.append("reasons:")
                lines.extend(f"  - {reason}" for reason in reasons)
            if record and isinstance(record.get("args"), dict):
                lines.append("args:")
                lines.extend("  " + line for line in json_block(record["args"]))
            lines.append("preview:")
            lines.extend("  " + line for line in json_block(approval.get("preview") or {}))
            lines.append(
                f"next: sakura approvals approve {approval_id} --digest {approval.get('args_digest')}"
            )
            if record and isinstance(record.get("args"), dict):
                lines.append(
                    f"then: sakura do {capability_id} --args '{json.dumps(record['args'], ensure_ascii=False, sort_keys=True)}' --approval-id {approval_id}"
                )
            self.emit_block(self.card_lines(f"Approval required: {capability_id}", lines))
            return
        lines = [provenance, f"status: {result.status}"]
        if result.error:
            lines.append(f"error: {result.error}")
        if result.status == "model_unavailable":
            lines.append("Local model unavailable. Deterministic commands still work: help, capabilities, status, files, git, memory, jobs, audit.")
        if result.status == "model_verification_failed":
            lines.append("Model package failed verification. Run: sakura models verify [ROLE] (no fallback/substitution).")
        self.emit_block(lines)

    def _ask_planner(self, text: str) -> PlanResult:
        token = CancelToken()
        chunks = 0

        def on_text(chunk: str) -> None:
            nonlocal chunks
            if chunk:
                chunks += 1
                self.write_chunk(chunk)

        with sigint_cancel(token):
            result = self.app.planner.ask(
                text,
                stream=True,
                on_text=on_text,
                cancel_token=token,
            )
        if chunks:
            self.write("")
        self._print_plan(result, suppress_answer=bool(chunks))
        if result.status in (
            "succeeded",
            "approval_required",
            "cancelled",
            "timed_out",
            "max_steps_exceeded",
        ):
            ttft = f"{result.ttft_ms}ms" if result.ttft_ms is not None else "n/a"
            elapsed = f"{result.elapsed_ms}ms" if result.elapsed_ms is not None else "n/a"
            streamed = "yes" if result.streamed else "no"
            completion = result.usage.get("completion_tokens") if isinstance(result.usage, dict) else None
            tokens = str(completion) if isinstance(completion, (int, float)) else "n/a"
            self.write(
                f"[sakura ask] ttft={ttft} total={elapsed} streamed={streamed} tokens={tokens}"
            )
        return result

    def _route(self, route) -> None:
        if route.kind == "gateway":
            self.write("Already in the Sakura gateway. Type 'help' for commands.")
        elif route.kind == "capability":
            result = self.app.executor.execute(
                route.capability_id,
                route.args,
                actor="user",
                source="deterministic",
                interactive_approver=self._confirm if self.interactive else None,
            )
            self._print_execution(result)
        elif route.kind == "ask":
            self._ask_planner(route.text or "")
        elif route.kind == "manifest":
            lines = [bridge_provenance()]
            lines.extend(format_bridge_payload(route.manifest or {}))
            self.emit_block(lines)
        else:
            self.write(route.message or "Unknown request")
            self.write("Type 'help' for deterministic commands and capability discovery.")

    # ---- command dispatch ------------------------------------------------

    def handle_line(self, line: str) -> bool:
        stripped = line.strip()
        if not stripped:
            return True
        if stripped.startswith("?"):
            bridge = self.app.manifest_bridge()
            self._route(route_text(stripped, cwd=os.getcwd(), manifest_bridge=bridge))
            return True
        tokens = stripped.split()
        command = tokens[0].lower()
        if command in ("quit", "exit"):
            return False
        if command == "help":
            self.write_help()
            return True
        if command in ("capabilities", "caps"):
            self.write_capabilities()
            return True
        if command == "capability" and len(tokens) >= 2:
            self.write_capability(tokens[1])
            return True
        if command in ("permissions", "policy"):
            self.write_permissions()
            return True
        if command == "models":
            self.write_models()
            return True
        if command == "jobs":
            self.handle_jobs(tokens[1:])
            return True
        if command == "tasks":
            self.handle_tasks(tokens[1:])
            return True
        if command == "docs":
            self.handle_docs(tokens[1:])
            return True
        if command == "session":
            self.handle_session(tokens[1:])
            return True
        if command == "memory":
            self.handle_memory(tokens[1:])
            return True
        if command in ("conversations", "convs"):
            self.handle_conversations(tokens[1:])
            return True
        if command == "audit":
            self.handle_audit(tokens[1:])
            return True
        if command == "approvals":
            self.handle_approvals()
            return True
        if command == "manifest":
            self.handle_manifest(tokens[1:])
            return True
        if command == "status":
            result = self.app.executor.execute(
                "system.status", {}, actor="user", source="deterministic"
            )
            if result.status == "succeeded" and result.output:
                out = result.output
                mem = out.get("memory", {})
                disk = out.get("disk") or {}
                self.write(provenance_execution(result))
                self.write(f"host: {out.get('hostname')}  kernel: {out.get('kernel')}  cpus: {out.get('cpu_count')}")
                self.write(
                    f"memory: {round(mem.get('available_bytes', 0) / 1024**3, 1)} GiB available / {round(mem.get('total_bytes', 0) / 1024**3, 1)} GiB"
                )
                if disk:
                    self.write(
                        f"disk /: {round(disk.get('free_bytes', 0) / 1024**3, 1)} GiB free / {round(disk.get('total_bytes', 0) / 1024**3, 1)} GiB"
                    )
                for gpu in out.get("gpus", []):
                    self.write(
                        f"gpu: {gpu.get('name')}  vram {gpu.get('memory_free_mib')}/{gpu.get('memory_total_mib')} MiB  temp {gpu.get('temperature_c')} C"
                    )
            else:
                self._print_execution(result)
            return True
        if command in ("preview", "do") and len(tokens) >= 2:
            self.handle_do_or_preview(command, tokens[1:])
            return True
        if command == "ask":
            text = stripped[len("ask"):].strip()
            if not text:
                self.write("usage: ask <request>")
            else:
                self._ask_planner(text)
            return True
        if command in NAMESPACES or (command.startswith("?") and command not in ("?",)):
            self._route(
                route_argv(
                    tokens,
                    cwd=os.getcwd(),
                    manifest_bridge=self.app.manifest_bridge(),
                )
            )
            return True
        # Unknown free-form line: try optional model planner; offline behavior is explicit.
        self._ask_planner(stripped)
        return True

    def handle_do_or_preview(self, command: str, tokens: list[str]) -> None:
        capability_id = tokens[0]
        args: dict[str, Any] = {}
        if len(tokens) > 1:
            raw = " ".join(tokens[1:])
            try:
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    raise ValueError("arguments must be a JSON object")
                args = parsed
            except (json.JSONDecodeError, ValueError) as exc:
                self.write(f"invalid JSON arguments: {exc}")
                return
        result = self.app.executor.execute(
            capability_id,
            args,
            actor="user",
            source="deterministic",
            dry_run=(command == "preview"),
            interactive_approver=self._confirm if self.interactive and command == "do" else None,
        )
        self._print_execution(result)

    def write_help(self) -> None:
        lines = [
                "provenance: local command discovery (deterministic help)",
                "Commands:",
                "  help                     this help",
                "  capabilities [id]        list/inspect typed capabilities",
                "  permissions              show policy and approval rules",
                "  models                   show model roles and availability (local-only by default)",
                "  jobs [status|logs ID|cancel ID]  persistent jobs/reminders",
                "  tasks [list|show ID|run ID|resume ID|pause ID|cancel ID|retry ID]  durable multi-step tasks",
                "  docs [list|status|search QUERY|verify]  opt-in local document index",
                "  memory [search Q|add SCOPE TEXT|delete ID]  explicit user/project memory",
                "  conversations [show ID|delete ID]  local conversation records",
                "  audit [verify|show ID]   independent execution records and hash chain",
                "  approvals                pending/decided approvals",
                "  manifest [status|commands|namespaces|bridge|resolve CMD OP [args]]  optional manifest bridge (read-only)",
                "  status                   local system status (read-only)",
                "  preview <id> <json>      dry-run capability preview",
                "  do <id> <json>           execute capability (approval enforced)",
                "  ask <text>               optional model planning over typed capabilities",
                "  quit                     exit",
                "",
                "Shell namespace examples (work offline, no model required):",
                "  ?sysadmin restart nginx",
                "  ?sysadmin status",
                "  ?music convert podcast.mp3 to opus",
                "  ?files find large PDFs",
                "  ?files find pdf in ~/Documents",
                "  ?git status",
                "  ?sakura",
        ]
        bridge = self.app.manifest_bridge()
        if bridge.usable and bridge.namespaces:
            lines.append("")
            lines.append("Manifest namespaces (read-only bridge; nothing executes automatically):")
            for namespace in bridge.namespaces:
                shadow = " (built-in wins)" if namespace.shadowed_by_builtin else ""
                commands = (
                    " commands=" + ",".join(namespace.commands)
                    if namespace.commands
                    else ""
                )
                lines.append(
                    f"  {namespace.alias:12} {namespace.description[:80]}{commands}{shadow}"
                )
        self.emit_block(lines)

    def write_capabilities(self) -> None:
        lines = ["provenance: local typed capability registry (policy enforced)"]
        for cap in self.app.registry.list():
            risk = ",".join(sorted(cap.risk))
            lines.append(f"{cap.id:18} [{risk}] {cap.description}")
        self.emit_block(lines)

    def write_capability(self, capability_id: str) -> None:
        try:
            cap = self.app.registry.get(capability_id)
        except Exception as exc:
            self.write(str(exc))
            return
        self.emit_block(
            [
                "provenance: local typed capability registry (schema/metadata)",
                *json_block(cap.describe(), sort_keys=False),
            ]
        )

    def write_permissions(self) -> None:
        self.emit_block(
            [
                "provenance: local policy/approval rules (model-independent)",
                "Policy rules (model-independent, enforced before execution):",
                "  - destructive, privileged, external and irreversible actions require exact-argument approval.",
                "  - model-proposed modifications also require approval; model cannot self-approve.",
                "  - approvals are SHA-256 digest-bound to canonical capability arguments, single-use, and expiring.",
                "  - model-proposed path arguments are restricted to the current workspace; sensitive paths are denied.",
                "  - capability arguments are typed; arbitrary shell command strings are never accepted.",
                "  - local providers must be loopback; no silent cloud fallback; cloud requires explicit --provider invocation.",
                f"  - pending approvals: {len(self.app.approvals.list('pending'))}",
            ]
        )

    def write_models(self) -> None:
        from .profiles import PROFILES

        statuses = self.app.models.status(probe=True, timeout_s=0.5)
        lines = ["provenance: configured model roles (availability probed)"]
        for status in statuses:
            marker = "*" if status.role == self.app.config.default_role else " "
            state = "available" if status.available else "unavailable"
            locality = status.locality or "unknown"
            lines.append(
                f"{marker} {status.role:10} {status.catalog_entry or '-':18} {status.model or '-'} "
                f"[{status.provider_id or '-'} {locality}] {state}: {status.detail}"
            )
            package = self.app.model_packages.inspect_role(status.role)
            if package.get("applicable"):
                lines.append(
                    f"    package={package.get('status')} license={package.get('license') or '-'} "
                    f"digest={package.get('package_digest') or '-'}"
                )
        lines.append(
            f"Inference profile: {self.app.config.inference_profile} "
            f"(available: {', '.join(sorted(PROFILES))})"
        )
        self.emit_block(lines)

    def handle_jobs(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            lines.append("provenance: local persistent job store")
            if not tokens:
                jobs = self.app.jobs.list(limit=20)
                if not jobs:
                    lines.append("No jobs.")
                for job in jobs:
                    lines.append(
                        f"{job['id']}  {job['state']:20} {job['kind']:10} due={job.get('due_at') or '-'} "
                        f"attempts={job.get('attempts', 0)}"
                    )
            elif tokens[0] == "status" and len(tokens) >= 2:
                lines.extend(json_block(self.app.jobs.get(tokens[1]), sort_keys=False))
            elif tokens[0] == "logs" and len(tokens) >= 2:
                for line in self.app.jobs.logs(tokens[1]):
                    lines.append(f"[{line['ts']}] {line['stream']}: {line['line']}")
            elif tokens[0] == "cancel" and len(tokens) >= 2:
                lines.extend(
                    json_block(self.app.jobs.cancel(tokens[1]), sort_keys=False)
                )
            else:
                lines.append("usage: jobs | jobs status ID | jobs logs ID | jobs cancel ID")
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    def _task_lines(self, task: dict[str, Any]) -> list[str]:
        progress = task["progress"]
        lines = [
            "provenance: local durable task state (explicit checkpoints)",
            f"{task['id']}  {task['state']}  {progress['completed']}/{progress['total']}  {task['name']}",
        ]
        if task.get("error"):
            lines.append(f"  error: {task['error']}")
        for step in task["steps"]:
            line = (
                f"  {step['step_index'] + 1}. {step['step_id']} [{step['status']}] "
                f"{step['capability_id']} attempts={step['attempts']}"
            )
            if step.get("error"):
                line += f" error={step['error']}"
            lines.append(line)
            if step.get("approval_id") and step["status"] == "waiting_approval":
                lines.append(
                    f"     approve: sakura approvals approve {step['approval_id']} "
                    f"--digest {step.get('args_digest')}"
                )
        return lines

    def handle_tasks(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                tasks = self.app.tasks.list(limit=20)
                if not tasks:
                    lines.append("No tasks.")
                else:
                    lines.append("provenance: local durable task state (explicit checkpoints)")
                    for task in tasks:
                        progress = task["progress"]
                        lines.append(
                            f"{task['id']}  {task['state']:16} "
                            f"{progress['completed']}/{progress['total']}  {task['name']}"
                        )
                self.emit_block(lines)
                return
            sub = tokens[0]
            if sub == "show" and len(tokens) >= 2:
                lines.extend(self._task_lines(self.app.tasks.get(tokens[1])))
            elif sub in ("run", "resume") and len(tokens) >= 2:
                max_steps = None
                if len(tokens) >= 4 and tokens[2] == "--max-steps":
                    max_steps = int(tokens[3])
                if sub == "run":
                    task = self.app.tasks.run(tokens[1], max_steps=max_steps)
                else:
                    task = self.app.tasks.resume(tokens[1], max_steps=max_steps)
                lines.extend(self._task_lines(task))
            elif sub in ("pause", "cancel") and len(tokens) >= 2:
                task = (
                    self.app.tasks.pause(tokens[1])
                    if sub == "pause"
                    else self.app.tasks.cancel(tokens[1])
                )
                lines.extend(self._task_lines(task))
            elif sub == "retry" and len(tokens) >= 2:
                step = None
                max_steps = None
                rest = tokens[2:]
                index = 0
                while index < len(rest):
                    if rest[index] == "--step" and index + 1 < len(rest):
                        step = rest[index + 1]
                        index += 2
                    elif rest[index] == "--max-steps" and index + 1 < len(rest):
                        max_steps = int(rest[index + 1])
                        index += 2
                    else:
                        raise TaskError(f"unknown retry option: {rest[index]}")
                task = self.app.tasks.retry(tokens[1], step=step, max_steps=max_steps)
                lines.extend(self._task_lines(task))
            else:
                lines.append(
                    "usage: tasks | tasks show ID | tasks run ID [--max-steps N] | "
                    "tasks resume ID [--max-steps N] | tasks pause ID | tasks cancel ID | "
                    "tasks retry ID [--step STEP] [--max-steps N]"
                )
        except (TaskError, ValueError, OSError) as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_session(self, tokens: list[str]) -> None:
        try:
            lines: list[str] = ["provenance: local persistent session store"]
            if not tokens or tokens[0] == "status":
                record = self.app.sessions.current()
                if record is None:
                    lines.append("No session active (unlimited defaults).")
                else:
                    allowed = record.get("allowed_capabilities")
                    lines.append(f"session: {record['name']} (current)")
                    lines.append(
                        "allowed capabilities: "
                        + ("unrestricted" if allowed is None else ", ".join(allowed))
                    )
                    usage = record.get("usage", {})
                    lines.append(
                        f"usage: model_calls={usage.get('model_calls', 0)} "
                        f"tool_calls={usage.get('tool_calls', 0)} "
                        f"mutating_calls={usage.get('mutating_calls', 0)}"
                    )
            elif tokens[0] == "list":
                records = self.app.sessions.list()
                if not records:
                    lines.append("No sessions.")
                for record in records:
                    marker = "*" if record.get("current") else " "
                    allowed = record.get("allowed_capabilities")
                    allowed_text = "unrestricted" if allowed is None else ",".join(allowed)
                    lines.append(
                        f"{marker} {record['name']:24} allowed={allowed_text}"
                    )
            else:
                lines.append("usage: session | session status | session list")
            self.emit_block(lines)
        except Exception as exc:
            self.write(f"error: {exc}")

    def handle_docs(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                roots = self.app.documents.list_roots()
                if not roots:
                    lines.append("No document roots granted.")
                else:
                    lines.append("provenance: local document index snapshot (explicit root grants)")
                    for root in roots:
                        lines.append(
                            f"{root['root_path']}  documents={root['documents']} chunks={root['chunks']} "
                            f"vectors={root['vectors']} embeddings={'on' if root['embeddings_enabled'] else 'off'}"
                        )
            elif tokens[0] == "status":
                status = self.app.documents.status()
                lines.append("provenance: local document index snapshot (explicit root grants)")
                lines.append(
                    f"roots: {status['roots']}  documents: {status['documents']}  "
                    f"chunks: {status['chunks']}  vectors: {status['vectors']}"
                )
                embeddings = status["embeddings"]
                if embeddings.get("configured"):
                    lines.append(f"embeddings: model={embeddings['model']} local_only=true")
                else:
                    lines.append(f"embeddings: unavailable ({embeddings.get('detail')})")
            elif tokens[0] == "search" and len(tokens) >= 2:
                result = self.app.documents.search(" ".join(tokens[1:]), limit=10)
                embeddings = result.get("embeddings", {})
                lines.append(provenance_documents(result))
                if str(embeddings.get("status", "")).startswith("unavailable:"):
                    lines.append(f"warning: embeddings {embeddings['status']}")
                if not result["results"]:
                    lines.append("No matching documents.")
                for item in result["results"]:
                    lines.append(f"{item['citation']}  score={item['score']}  {item['snippet']}")
            elif tokens[0] == "verify":
                report = self.app.documents.verify()
                lines.append("provenance: local document index integrity check")
                lines.append(f"ok: {report['ok']}")
                for error in report.get("errors", []):
                    lines.append(f"  error [{error['code']}]: {error['message']}")
            else:
                lines.append("usage: docs | docs list | docs status | docs search QUERY | docs verify")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_memory(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                items = self.app.memory.list()
                if not items:
                    lines.append("No explicit memories.")
                else:
                    lines.append(provenance_memory())
                for item in items:
                    location = f" project={item['project_path']}" if item.get("project_path") else ""
                    lines.append(f"{item['id']:4} [{item['scope']}]{location}: {item['content']}")
                self.emit_block(lines)
                return
            sub = tokens[0]
            if sub == "search" and len(tokens) >= 2:
                results = self.app.memory.search(
                    " ".join(tokens[1:]),
                    include_sensitive=True,
                    reveal_sensitive=False,
                )
                if not results:
                    lines.append("No matching memories.")
                else:
                    lines.append(provenance_memory())
                for item in results:
                    lines.append(f"{item['id']:4} [{item['scope']}]: {item['content']}")
            elif sub == "add" and len(tokens) >= 4 and tokens[1] in ("user", "project"):
                scope = tokens[1]
                if scope == "project":
                    if len(tokens) < 5:
                        lines.append("usage: memory add project <project-path> <text>")
                        self.emit_block(lines)
                        return
                    project = tokens[2]
                    text = " ".join(tokens[4:])
                else:
                    project = None
                    text = " ".join(tokens[2:])
                item = self.app.memory.add(scope, text, project_path=project)
                lines.append(provenance_memory(item.get("source")))
                lines.append(f"Stored memory {item['id']} ({item['scope']}).")
            elif sub == "delete" and len(tokens) >= 2:
                removed = self.app.memory.delete(int(tokens[1]))
                lines.append(provenance_memory())
                lines.append("Deleted." if removed else "Memory not found.")
            else:
                lines.append("usage: memory | memory search QUERY | memory add user|project [PATH] TEXT | memory delete ID")
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    def handle_conversations(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                convs = self.app.conversations.list_conversations()
                if not convs:
                    lines.append("No conversations.")
                else:
                    lines.append("provenance: explicit local conversations (never auto-promoted to memory)")
                for item in convs:
                    lines.append(f"{item['conversation_id']}  messages={item['messages']} last={item['last_at']}")
            elif tokens[0] == "show" and len(tokens) >= 2:
                lines.append("provenance: explicit local conversations (never auto-promoted to memory)")
                for message in self.app.conversations.get_messages(tokens[1]):
                    lines.append(f"[{message['created_at']}] {message['role']}: {message['content']}")
            elif tokens[0] == "delete" and len(tokens) >= 2:
                lines.append(provenance_memory())
                lines.append(f"Deleted {self.app.conversations.delete(tokens[1])} message(s).")
            else:
                lines.append("usage: conversations | conversations show ID | conversations delete ID")
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    def handle_audit(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                lines.append("provenance: local hash-chained audit records")
                for record in self.app.audit.list(limit=10):
                    lines.append(
                        f"{record['id']:4} {record['started_at']} {record['status']:16} {record['capability_id']} "
                        f"actor={record['actor']} policy={record['policy_decision']}"
                    )
            elif tokens[0] == "verify":
                lines.append("provenance: local hash-chained audit records")
                lines.extend(json_block(self.app.audit.verify_chain(), sort_keys=False))
            elif tokens[0] == "show" and len(tokens) >= 2:
                lines.append("provenance: local hash-chained audit records")
                lines.extend(
                    json_block(self.app.audit.get(int(tokens[1])), sort_keys=False)
                )
            else:
                lines.append("usage: audit | audit verify | audit show ID")
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    def handle_approvals(self) -> None:
        items = self.app.approvals.list()
        lines = [provenance_request("user", "cli", "approvals", pending=False)]
        if not items:
            lines.append("No approvals.")
        for item in items:
            lines.append(
                f"{item['id']}  {item['status']:9} {item['capability_id']} digest={item['args_digest'][:16]}… expires={item['expires_at']}"
            )
        self.emit_block(lines)

    def write_manifest(self) -> None:
        loaded = self.app.manifest()
        bridge = self.app.manifest_bridge()
        self.emit_block(
            [
                "provenance: optional local machine manifest (read-only, untrusted data)",
                *json_block(
                    {
                        "status": loaded.status,
                        "usable": loaded.usable,
                        "path": loaded.path,
                        "warnings": loaded.warnings,
                        "bridge": {
                            "schema_version": "sakura.manifest-bridge/v1",
                            "namespaces": len(bridge.namespaces),
                            "commands": len(bridge.commands),
                            "execution": "disabled",
                        },
                    },
                    sort_keys=False,
                ),
            ]
        )

    def handle_manifest(self, tokens: list[str]) -> None:
        action = tokens[0].lower() if tokens else "show"
        if action in ("show", "status"):
            self.write_manifest()
            return
        bridge = self.app.manifest_bridge()
        if action in ("bridge", "commands", "namespaces"):
            include_commands = action in ("bridge", "commands")
            lines = [bridge_provenance()]
            lines.extend(
                format_bridge_catalog(
                    bridge.to_dict(include_commands=include_commands),
                    include_commands=include_commands,
                )
            )
            self.emit_block(lines)
            return
        if action == "resolve" and len(tokens) >= 3:
            payload = bridge.resolve_command(
                tokens[1], tokens[2], extra_args=tokens[3:]
            )
            self.emit_block(
                [bridge_provenance(), *format_bridge_payload(payload)]
            )
            return
        self.write(
            "usage: manifest | manifest commands | manifest namespaces | manifest bridge | manifest resolve COMMAND OPERATION [args...]"
        )
