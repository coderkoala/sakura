"""Gateway command handlers, split out of the interactive gateway without changing behavior."""

import json
from typing import Any

from .approvals import approve_command
from .manifest_bridge import (
    bridge_provenance,
    format_bridge_catalog,
    format_bridge_payload,
)
from .calendar import format_event as calendar_event_lines, availability_lines
from .captures import capture_summary
from .commitments import commitment_summary
from .contacts import city_today, format_card, summary_line, summary_of
from .drafts import summary_line as draft_summary_line
from .mail import mail_summary, triage_lines
from .renewals import format_renewal, radar_lines
from .selfhealth import health_lines
from .nepal import bs_to_ad, calendar_lines, date_payload, parse_ad, parse_bs
from .waiting import waiting_summary
from .watchers import event_line as watcher_event_line, folder_summary_line, inbox_lines as watcher_inbox_lines
from .goals import format_goal, goals_lines, review_lines
from .ledger import ledger_lines, trust_lines
from .wellbeing import format_checkin, trend_lines
from .privacy_status import privacy_lines
from .brief import brief_lines
from .spending import spending_lines
from .discord_worker import DiscordStore, discord_lines, log_lines as discord_log_lines
from .voice import (
    extract_voice_suggestions,
    format_memo,
    suggestion_lines,
    voice_actions_lines,
    voice_memos_lines,
)
from .render import (
    capability_lines,
    json_block,
    provenance_documents,
    provenance_memory,
    provenance_request,
)
from .tasks import TaskError


class GatewayCommands:
    def write_help(self) -> None:
        lines = [
                "provenance: local command discovery (deterministic help)",
                "Commands:",
                "  help                     this help",
                "  capabilities [WORDS|ID]  list, find or inspect what Sakura can do",
                "  permissions              show policy and approval rules",
                "  models                   show model roles and availability (local-only by default)",
                "  jobs [status|logs ID|notifications|pause ID|resume ID|retry ID|cancel ID]  persistent jobs/reminders",
                "  local [list|template|run NAME [key=value ...]]  commands on this computer declared in local.toml",
                "  routines [list|show NAME|run NAME [key=value ...]|template]  named routines (morning, full-disk, share)",
                "  tasks [list|show ID|run ID|resume ID|pause ID|cancel ID|retry ID]  durable multi-step tasks",
                "  docs [list|status|search QUERY|verify]  opt-in local document index",
                "  memory [search Q|add SCOPE TEXT|delete ID]  explicit user/project memory",
                "  contacts [list|search Q|show NAME|due]  local contact cards and reach-out cadence (add/edit via CLI)",
                "  drafts [list|show ID|check ID]  local draft outbox review (approve via CLI with exact body SHA-256)",
                "  calendar [list|free [MINUTES]]  local ICS calendar events and free slots (writes via CLI with preview/undo)",
                "  waiting [list|show ID]  questions sent and still awaiting a reply (add/nudge via CLI)",
                "  commitments [list|show ID]  open promised tasks and deadlines (extract/accept via CLI)",
                "  renewals [list|radar|show ID]  renewals and document-expiry metadata with lead-time alerts (add/edit via CLI)",
                "  mail [triage|list|show ID|thread REF]  local mail index and unread triage queue (import/add via CLI)",
                "  capture [inbox|show ID]  quick-capture inbox and triage suggestions (add/accept via CLI or hotkey)",
                "  self-health              PA self-health: timer/worker, model endpoints, overdue/failed jobs, reminder delivery",
                "  nepal [date [DATE]|calendar [DAYS]|festival NAME|today]  Bikram Sambat dates and Nepal festival calendar (remind via CLI)",
                "  watchers [list|inbox [FOLDER]|show NAME]  explicitly watched local folders and pending new/changed files (add/scan via CLI)",
                "  goals [list|show ID|due]  local goals with progress, target dates and due states (add/update via CLI)",
                "  review [weekly]          deterministic weekly review of goals, commitments, waiting, renewals, captures, watchers and calendar",
                "  ledger [today|week|approvals]  read-only action ledger from audit, approvals, undo and jobs records",
                "  trust                    read-only trust levels: what runs without asking, what needs approval, usage history",
                "  wellbeing [list|show DATE|trend [DAYS]]  local self-reported check-ins and trend summaries (add/edit via CLI)",
                "  privacy                  read-only privacy/encryption boundaries: storage modes, egress, secrets, guardrails",
                "  voice [list [DAYS]|show ID|actions [DAYS]]  local voice/phone transcripts and deterministic action suggestions (add/import/transcribe/record/accept via CLI)",
                "  brief [today|week|DAYS]  read-only deterministic daily brief across calendar, reminders, commitments, goals, waiting, mail, captures, watchers and wellbeing",
                "  spending [today|week|month|DAYS]  read-only local expense summary by currency with previous-period comparison",
                "  discord [status|log]     local Discord draft/auto-send worker config, policy, token status and decision log (worker via CLI)",
                "  conversations [show ID|resume ID|delete ID]  explicitly saved conversation records",
                "  new                      start a new conversation (cleared, never saved)",
                "  resume [ID]              load a saved conversation into this session",
                "  remember <text>          save a note for later conversations",
                "  remember this [as TITLE] save the previous answer as a search-only note",
                "  remember secret NAME VALUE  encrypt a credential in the age dotfiles store (never in sakura.db)",
                "  remember this as secret NAME  encrypt the previous answer in the age dotfiles store",
                "  secrets                  list names in the age-encrypted dotfiles store (no values)",
                "  forget secret NAME       remove an encrypted secret",
                "  ?continue [question]     continue the live or latest saved conversation",
                "  forget <id>              delete a note",
                "  audit [verify|show ID]   independent execution records and hash chain",
                "  approvals                pending/decided approvals",
                "  approve [ID]             review a waiting request and decide",
                "  remote [fleet]           other computers and what Sakura may run there; fleet = read-only report",
                "  mcp                      tools from other programs (MCP servers), and which of them you trust",
                "  web [off|ask|on]         whether Sakura may look things up on the web, and what it looked up",
                "  screen [status|on|ask|off]  read the screen with OCR (exact approval every capture, no image kept)",
                "  ssh to <host>, then <command>, then ...  run declared remote commands in order",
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
                "  reasoning [show|display MODE|effort LEVEL|toggle|reset]  reasoning display/effort (Ctrl+O panel)",
                "  ?reasoning [show|display off|summary|full|effort LEVEL|toggle|reset]  same as ?reasoning",
                "  ?persona [list|show NAME|use NAME|active|off|reset]  installed local personas and active one",
                "  ?checkup                 is this computer all right (read-only)",
                "  ?disk [PATH]             what fills the disk (read-only)",
                "  ?backup [PATH]           can the last backup be read (read-only)",
                "  ?project [PATH]          what is going on in this project (read-only)",
                "  ?log FILE|APP            what an app's log says (read-only)",
                "  ?compare FILE1 FILE2     compare two documents or spreadsheets (read-only)",
                "  ?tidy sort PATH [by kind|extension|date]   sort files into subfolders (approval required)",
                "  ?tidy clean PATH [--older-than N] [--ext a,b] [--max N]  move old files to the trash (approval required)",
                "  ?tidy convert PATH to FORMAT               convert many media files (approval required)",
                "  ?pdf merge OUT.pdf IN1.pdf IN2.pdf ...     merge PDFs (approval required)",
                "  ?pdf split IN.pdf [OUTDIR]                 split PDF pages (approval required)",
                "  ?undo                    take back the last undoable change Sakura made",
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

    def write_capabilities(self, text: str = "") -> None:
        found = self.app.registry.search(text)
        if not found:
            self.write(f"No capability matches {text!r}. To see them all: capabilities")
            return
        self.emit_block(["provenance: local typed capability registry (policy enforced)", *capability_lines(found)])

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

    def write_local(self, tokens: list[str]) -> None:
        from .local_commands import TEMPLATE, local_lines

        if tokens and tokens[0].lower() == "template":
            self.emit_block(TEMPLATE.rstrip("\n").splitlines())
            return
        if tokens and tokens[0].lower() == "run":
            if len(tokens) < 2:
                self.write("usage: local run NAME [key=value ...]")
                return
            name, args = tokens[1], {}
            for item in tokens[2:]:
                if "=" not in item:
                    self.write("usage: local run NAME [key=value ...]")
                    return
                key, value = item.split("=", 1)
                args[key] = value
            self._print_execution(self._execute(f"local.{name}", args))
            return
        lines = ["provenance: declared local commands (read-only list)", *local_lines(self.app.local)]
        self.emit_block(lines)

    def handle_routines(self, tokens: list[str]) -> None:
        from .routines import TEMPLATE, routine_lines

        if tokens and tokens[0].lower() == "template":
            self.emit_block(TEMPLATE.rstrip("\n").splitlines())
            return
        if tokens and tokens[0].lower() == "show" and len(tokens) >= 2:
            routine = self.app.routines.routines.get(tokens[1])
            if routine is None:
                self.write(f"error: there is no routine named {tokens[1]!r}")
                return
            lines = [
                f"{routine.name}: {routine.description}",
                f"capability: {routine.capability_id}",
                f"arguments: {', '.join(routine.argument_names()) or 'none'}",
            ]
            for index, step in enumerate(routine.steps, 1):
                lines.append(f"  {index}. {step['capability_id']} {step.get('args') or ''}".rstrip())
            self.emit_block(lines)
            return
        if tokens and tokens[0].lower() == "run":
            if len(tokens) < 2:
                self.write("usage: routines run NAME [key=value ...]")
                return
            name, args = tokens[1], {}
            for item in tokens[2:]:
                if "=" not in item:
                    self.write("usage: routines run NAME [key=value ...]")
                    return
                key, value = item.split("=", 1)
                args[key] = value
            self._print_execution(self._execute(f"routine.{name}", args))
            return
        lines = ["provenance: named routines (read-only list)", *routine_lines(self.app.routines)]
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
            elif tokens[0] == "retry" and len(tokens) >= 2:
                lines.extend(json_block(self.app.jobs.retry(tokens[1]), sort_keys=False))
            elif tokens[0] == "pause" and len(tokens) >= 2:
                lines.extend(json_block(self.app.jobs.pause(tokens[1]), sort_keys=False))
            elif tokens[0] == "resume" and len(tokens) >= 2:
                lines.extend(json_block(self.app.jobs.resume(tokens[1]), sort_keys=False))
            elif tokens[0] == "notifications":
                for item in self.app.jobs.notifications(limit=20):
                    lines.append(f"[{item['ts']}] {item['job_id']}: {item['line']}")
                if len(lines) == 1:
                    lines.append("No notifications.")
            else:
                lines.append("usage: jobs | jobs status ID | jobs logs ID | jobs cancel|pause|resume|retry ID | jobs notifications")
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
                preview = self.app.approvals.get(step["approval_id"])["preview"]
                lines.append(f"     approve: {approve_command(step['approval_id'], step.get('args_digest'), preview)}")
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
                        + ("unrestricted" if allowed is None else ", ".join(allowed) or "none")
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
                    allowed_text = "unrestricted" if allowed is None else ",".join(allowed) or "none"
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

    def handle_contacts(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                today = city_today()
                contacts = self.app.contacts.list()
                for contact in contacts:
                    lines.append(summary_line(summary_of(contact, today)))
                if not contacts:
                    lines.append("No contacts.")
            elif tokens[0] == "search" and len(tokens) >= 2:
                today = city_today()
                results = self.app.contacts.search(" ".join(tokens[1:]), limit=10)
                for contact in results:
                    lines.append(summary_line(summary_of(contact, today)))
                if not results:
                    lines.append("No contacts match that search.")
            elif tokens[0] == "show" and len(tokens) >= 2:
                card = self.app.contacts.card(" ".join(tokens[1:]))
                lines.extend(format_card(card))
            elif tokens[0] == "due":
                contacts = self.app.contacts.due()
                for contact in contacts:
                    overdue = contact.get("reach_out_overdue_days")
                    when = f" ({overdue} day(s) overdue)" if overdue and overdue > 0 else ""
                    lines.append(f"{summary_line(contact)} — due {contact.get('reach_out_due')}{when}")
                if not contacts:
                    lines.append("No contacts are due for a reach-out.")
            else:
                lines.append("usage: contacts | contacts search QUERY | contacts show NAME | contacts due")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_drafts(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                drafts = self.app.drafts.list(state="waiting")
                for draft in drafts:
                    lines.append(draft_summary_line(draft))
                if not drafts:
                    lines.append("No drafts in the outbox.")
            elif tokens[0] == "show" and len(tokens) >= 2:
                draft = self.app.drafts.get(int(tokens[1]))
                report = self.app.drafts.check(draft["id"], contacts=self.app.contacts)
                lines.append(draft_summary_line(draft))
                lines.append(f"to: {', '.join(draft['to']) or '(none)'}")
                lines.append(f"subject: {draft['subject'] or '(none)'}")
                if draft["attachments"]:
                    lines.append("attachments: " + ", ".join(draft["attachments"]))
                lines.append(f"body SHA-256: {draft['body_sha256']}")
                lines.append("--- body ---")
                lines.extend(draft["body"].splitlines() or ["(empty)"])
                lines.extend(self._draft_check_lines(report))
            elif tokens[0] == "check" and len(tokens) >= 2:
                report = self.app.drafts.check(int(tokens[1]), contacts=self.app.contacts)
                lines.extend(self._draft_check_lines(report))
            else:
                lines.append("usage: drafts | drafts show ID | drafts check ID  (approve via sakura drafts approve ID --sha256 ...)")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    @staticmethod
    def _draft_check_lines(report: dict[str, Any]) -> list[str]:
        state = "passed" if report.get("passed") else "needs attention"
        lines = [f"send-check: {state} (as of {report.get('as_of')})"]
        for item in [*report.get("blockers", []), *report.get("warnings", [])]:
            lines.append(f"  {item['severity']} [{item['code']}]: {item['message']}")
        for card in report.get("recipient_cards") or []:
            lines.append(f"  recipient: {summary_line(card)}")
        return lines

    def handle_calendar(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "list":
                events = self.app.calendar.list_events(
                    from_date=tokens[1] if len(tokens) > 1 else None,
                    to_date=tokens[2] if len(tokens) > 2 else None,
                )
                for event in events:
                    lines.extend(calendar_event_lines(event))
                if not events:
                    lines.append("No calendar events.")
            elif tokens[0] == "free":
                payload: dict[str, Any] = {"duration_minutes": 60, "period": "this_week"}
                if len(tokens) > 1 and tokens[1].isdigit():
                    payload["duration_minutes"] = int(tokens[1])
                result = self.app.executor.execute("calendar.available", payload, actor="user", source="cli")
                if result.status == "succeeded" and result.output:
                    lines.extend(availability_lines(result.output))
                else:
                    lines.append(f"error: {result.error or result.status}")
            else:
                lines.append("usage: calendar | calendar list [FROM TO] | calendar free [MINUTES]  (writes via sakura calendar add/edit/delete)")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_waiting(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            today = city_today()
            if not tokens or tokens[0] == "list":
                items = self.app.waiting.list(state="waiting", today=today)
                for item in items:
                    summary = waiting_summary(item, today)
                    question = " ".join(str(summary["question"]).split())
                    lines.append(f"#{summary['id']} {summary['person']} — {summary['age_days']} day(s) waiting: {question} (sent {summary['sent_at']})")
                if not items:
                    lines.append("Nothing is waiting.")
            elif tokens[0] == "show" and len(tokens) >= 2:
                item = waiting_summary(self.app.waiting.get(int(tokens[1])), today)
                lines.append(f"#{item['id']} {item['person']} — {item['age_days']} day(s) waiting")
                lines.append("question: " + " ".join(str(item["question"]).split()))
                if item.get("expected_by"):
                    lines.append(f"expected: {item['expected_by']}")
                if item.get("note"):
                    lines.append(f"note: {item['note']}")
            else:
                lines.append("usage: waiting | waiting show ID  (add/answer/close/nudge via sakura waiting ...)")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_commitments(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            today = city_today()
            if not tokens or tokens[0] == "list":
                items = self.app.commitments.list(status="open", today=today)
                for item in items:
                    summary = commitment_summary(item, today)
                    due = f"due {summary['due_date']}" if summary.get("due_date") else "no deadline"
                    lines.append(f"#{summary['id']} {summary['task']} — {due}")
                if not items:
                    lines.append("No open commitments.")
            elif tokens[0] == "show" and len(tokens) >= 2:
                item = commitment_summary(self.app.commitments.get(int(tokens[1])), today)
                lines.append(f"#{item['id']} {item['task']} — {item['due_state']}")
                if item.get("due_date"):
                    lines.append(f"due: {item['due_date']}")
                if item.get("text"):
                    lines.append("from: " + item["text"])
            else:
                lines.append("usage: commitments | commitments show ID  (extract/accept/add via sakura commitments ...)")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_renewals(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            today = city_today()
            if not tokens or tokens[0] == "list":
                items = self.app.renewals.list(today=today)
                for item in items:
                    lines.append(format_renewal(item, today))
                if not items:
                    lines.append("No renewal records.")
            elif tokens[0] == "radar":
                items = self.app.renewals.radar(today=today)
                summaries = []
                from .renewals import renewal_summary
                summaries = [renewal_summary(item, today) for item in items]
                lines.extend(radar_lines({"within_days": None, "items": summaries}))
            elif tokens[0] == "show" and len(tokens) >= 2:
                item = self.app.renewals.get(int(tokens[1]))
                lines.append(format_renewal(item, today))
                if item.get("notes"):
                    lines.append("notes: " + item["notes"])
            else:
                lines.append("usage: renewals | renewals list | renewals radar | renewals show ID  (add/edit via sakura renewals ...)")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_mail(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            today = city_today()
            if not tokens or tokens[0] == "triage":
                lines.extend(triage_lines(self.app.mail.triage(limit=20, today=today)))
            elif tokens[0] == "list":
                messages = self.app.mail.list(limit=30)
                for message in messages:
                    item = mail_summary(message, today)
                    lines.append(f"#{item['id']} [{item['category'].upper()}] {item['from']} — {item['subject'] or '(no subject)'} — {item['age_days']}d")
                if not messages:
                    lines.append("No messages.")
            elif tokens[0] == "show" and len(tokens) >= 2:
                message = self.app.mail.get(int(tokens[1]))
                item = mail_summary(message, today)
                lines.append(f"#{item['id']} [{item['category'].upper()}] {item['from']} — {item['subject'] or '(no subject)'}")
                lines.append(f"reason: {item['reason']}")
                lines.append("--- body ---")
                lines.extend((message["body"] or "(empty)").splitlines())
            elif tokens[0] == "thread" and len(tokens) >= 2:
                thread = self.app.mail.thread(" ".join(tokens[1:]), today=today)
                lines.append(f"thread {thread['thread_id']} — {thread['count']} message(s) — {', '.join(thread['participants'])}")
                for item in thread["messages"]:
                    lines.append(f"#{item['id']} [{item['category'].upper()}] {item['from']} — {item['subject'] or '(no subject)'} — {item['received_at']}")
            else:
                lines.append("usage: mail | mail triage | mail list | mail show ID | mail thread REF  (import/add via CLI)")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_capture(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            if not tokens or tokens[0] == "inbox":
                items = self.app.captures.list(state="inbox")
                for item in items:
                    lines.append(capture_summary(item))
                if not items:
                    lines.append("Your capture inbox is empty.")
            elif tokens[0] == "show" and len(tokens) >= 2:
                item = self.app.captures.get(int(tokens[1]))
                lines.append(capture_summary(item))
                lines.append("text: " + item["text"])
                if item.get("destination"):
                    lines.append(f"destination: {item['destination']} target={item.get('target_ref')}")
            else:
                lines.append("usage: capture | capture inbox | capture show ID  (add/accept/route via CLI or sakura hotkey --capture)")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_self_health(self, tokens: list[str]) -> None:
        result = self.app.executor.execute("pa.health", {}, actor="user", source="cli")
        if result.status == "succeeded" and result.output:
            lines = health_lines(result.output)
        else:
            lines = [f"error: {result.error or result.status}"]
        self.emit_block(lines)

    def handle_nepal(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            sub = tokens[0] if tokens else "date"
            if sub in ("date", "convert"):
                raw = tokens[1] if len(tokens) > 1 else "today"
                if raw in ("--bs",) and len(tokens) > 2:
                    raw = tokens[2]
                    ad = bs_to_ad(*parse_bs(raw))
                    info = date_payload(ad, input_kind="bs")
                elif raw.lower() == "today":
                    info = date_payload(city_today(), input_kind="today")
                else:
                    info = date_payload(parse_ad(raw), input_kind="ad")
                lines.append("provenance: local Bikram Sambat date conversion (built-in table)")
                lines.append(
                    f"{info['ad']} ({info['weekday']}) = {info['bs']} BS = "
                    f"{info['bs_formatted']} = {info['bs_nepali']}"
                )
                if info["bs_provisional"]:
                    lines.append("(BS 2084+ is a provisional calendar projection)")
            elif sub == "calendar":
                payload: dict[str, Any] = {}
                if len(tokens) > 1 and tokens[1].isdigit():
                    payload["within_days"] = int(tokens[1])
                result = self.app.executor.execute("nepal.calendar", payload, actor="user", source="cli")
                if result.status == "succeeded" and result.output:
                    lines = calendar_lines(result.output)
                    if result.verification:
                        lines.append(
                            "verification: passed" if result.verification.get("passed") else "verification: failed"
                        )
                else:
                    lines.append(f"error: {result.error or result.status}")
            elif sub == "festival" and len(tokens) > 1:
                result = self.app.executor.execute(
                    "nepal.calendar", {"query": " ".join(tokens[1:])}, actor="user", source="cli"
                )
                if result.status == "succeeded" and result.output:
                    lines = calendar_lines(result.output)
                    if result.verification:
                        lines.append(
                            "verification: passed" if result.verification.get("passed") else "verification: failed"
                        )
                else:
                    lines.append(f"error: {result.error or result.status}")
            elif sub == "today":
                result = self.app.executor.execute(
                    "nepal.calendar", {"today_only": True}, actor="user", source="cli"
                )
                if result.status == "succeeded" and result.output:
                    lines = calendar_lines(result.output)
                    if result.verification:
                        lines.append(
                            "verification: passed" if result.verification.get("passed") else "verification: failed"
                        )
                else:
                    lines.append(f"error: {result.error or result.status}")
            else:
                lines.append(
                    "usage: nepal [date [DATE]|calendar [DAYS]|festival NAME|today]  "
                    "(schedule lead-up reminders with: sakura nepal remind NAME)"
                )
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_watchers(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            sub = tokens[0] if tokens else "list"
            if sub == "list":
                folders = self.app.watchers.list()
                if not folders:
                    lines.append("No watched folders. Add one with: sakura watchers add NAME PATH")
                else:
                    lines.append("provenance: explicit local watched folders (metadata only; no file contents read)")
                    for folder in folders:
                        lines.append(folder_summary_line(folder))
            elif sub == "inbox":
                payload: dict[str, Any] = {}
                if len(tokens) > 1:
                    payload["folder"] = tokens[1]
                result = self.app.executor.execute("watchers.inbox", payload, actor="user", source="cli")
                if result.status == "succeeded" and result.output:
                    lines = watcher_inbox_lines(result.output)
                    if result.verification:
                        lines.append(
                            "verification: passed" if result.verification.get("passed") else "verification: failed"
                        )
                else:
                    lines.append(f"error: {result.error or result.status}")
            elif sub == "show" and len(tokens) > 1:
                folder = self.app.watchers.get(tokens[1])
                pending = self.app.watchers.list_events(folder=folder["name"], state="new", limit=100)
                lines.append("provenance: explicit local watched folders (metadata only; no file contents read)")
                lines.append(folder_summary_line(folder))
                if pending:
                    lines.append(f"Pending events ({len(pending)}):")
                    for event in pending:
                        lines.append("  " + watcher_event_line(event))
                else:
                    lines.append("No pending events.")
            else:
                lines.append(
                    "usage: watchers | watchers list | watchers inbox [FOLDER] | watchers show NAME  "
                    "(add/scan/ack via CLI)"
                )
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_goals(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            sub = tokens[0] if tokens else "list"
            if sub in ("list", "due"):
                payload: dict[str, Any] = {"status": "active"}
                if sub == "due":
                    payload["within_days"] = 7
                result = self.app.executor.execute("goals.list", payload, actor="user", source="cli")
                if result.status == "succeeded" and result.output:
                    lines.extend(goals_lines(result.output))
                    if result.verification:
                        lines.append(
                            "verification: passed" if result.verification.get("passed") else "verification: failed"
                        )
                else:
                    lines.append(f"error: {result.error or result.status}")
            elif sub == "show" and len(tokens) > 1:
                goal = self.app.goals.get(int(tokens[1]))
                today = city_today()
                lines.append(format_goal(goal, today))
                if goal.get("notes"):
                    lines.append("notes: " + goal["notes"].replace("\n", "\n       "))
                updates = goal.get("updates") or []
                if updates:
                    lines.append(f"updates ({len(updates)}):")
                    for update in updates:
                        note = f" — {update['note']}" if update.get("note") else ""
                        lines.append(f"  {update['created_at']}  {update['progress']}%{note}")
                else:
                    lines.append("No progress updates yet.")
            else:
                lines.append("usage: goals [list|show ID|due]  (add/update/status via CLI: sakura goals ...)")
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_review(self, tokens: list[str]) -> None:
        if tokens and tokens[0] not in ("weekly",):
            self.emit_block(["usage: review [weekly]"])
            return
        result = self.app.executor.execute("review.weekly", {}, actor="user", source="cli")
        if result.status == "succeeded" and result.output:
            lines = review_lines(result.output)
            if result.verification:
                lines.append(
                    "verification: passed" if result.verification.get("passed") else "verification: failed"
                )
        else:
            lines = [f"error: {result.error or result.status}"]
        self.emit_block(lines)

    def handle_ledger(self, tokens: list[str]) -> None:
        sub = tokens[0].lower() if tokens else ""
        payload: dict[str, Any] = {}
        if sub == "today":
            payload["days"] = 1
        elif sub == "week":
            payload["days"] = 7
        elif sub == "approvals":
            payload["approvals_only"] = True
        elif tokens:
            self.emit_block(["usage: ledger | ledger today | ledger week | ledger approvals"])
            return
        result = self.app.executor.execute("ledger.actions", payload, actor="user", source="cli")
        if result.status == "succeeded" and result.output:
            lines = ledger_lines(result.output)
            if result.verification:
                lines.append(
                    "verification: passed" if result.verification.get("passed") else "verification: failed"
                )
        else:
            lines = [f"error: {result.error or result.status}"]
        self.emit_block(lines)

    def handle_trust(self, tokens: list[str]) -> None:
        result = self.app.executor.execute("trust.levels", {}, actor="user", source="cli")
        if result.status == "succeeded" and result.output:
            lines = trust_lines(result.output)
            if result.verification:
                lines.append(
                    "verification: passed" if result.verification.get("passed") else "verification: failed"
                )
        else:
            lines = [f"error: {result.error or result.status}"]
        self.emit_block(lines)

    def handle_wellbeing(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            sub = tokens[0].lower() if tokens else "list"
            if sub == "list":
                items = self.app.wellbeing.list(limit=30)
                lines.append("provenance: explicit local wellbeing check-ins (stored only on this computer)")
                for item in items:
                    lines.append(format_checkin(item))
                if not items:
                    lines.append("No wellbeing check-ins. Add one with: sakura wellbeing add --mood 1-5")
            elif sub == "show" and len(tokens) > 1:
                item = self.app.wellbeing.resolve(tokens[1])
                lines.append(format_checkin(item))
                if item.get("note"):
                    lines.append("note: " + item["note"].replace("\n", "\n       "))
            elif sub == "trend":
                payload: dict[str, Any] = {}
                if len(tokens) > 1:
                    if not tokens[1].isdigit():
                        lines.append("usage: wellbeing [list|show DATE|trend [DAYS]]")
                        self.emit_block(lines)
                        return
                    payload["days"] = int(tokens[1])
                result = self.app.executor.execute(
                    "wellbeing.trends", payload, actor="user", source="cli"
                )
                if result.status == "succeeded" and result.output:
                    lines = trend_lines(result.output)
                    if result.verification:
                        lines.append(
                            "verification: passed" if result.verification.get("passed") else "verification: failed"
                        )
                else:
                    lines.append(f"error: {result.error or result.status}")
            else:
                lines.append(
                    "usage: wellbeing | wellbeing list | wellbeing show DATE|ID | "
                    "wellbeing trend [DAYS]  (add/edit/delete via CLI)"
                )
        except Exception as exc:
            lines.append(f"error: {exc}")
        self.emit_block(lines)

    def handle_discord(self, tokens: list[str]) -> None:
        sub = tokens[0].lower() if tokens else "status"
        if sub == "status":
            result = self.app.executor.execute("discord.status", {}, actor="user", source="cli")
            if result.status == "succeeded" and result.output:
                lines = discord_lines(result.output)
                if result.verification:
                    lines.append(
                        "verification: passed"
                        if result.verification.get("passed")
                        else "verification: failed"
                    )
            else:
                lines = [f"error: {result.error or result.status}"]
            self.emit_block(lines)
            return
        if sub == "log":
            limit = 20
            if len(tokens) > 2 or (len(tokens) == 2 and not tokens[1].isdigit()):
                self.emit_block(["usage: discord | discord status | discord log [LIMIT]"])
                return
            if len(tokens) == 2:
                limit = max(1, min(int(tokens[1]), 200))
            rows = DiscordStore(self.app.db).log(limit=limit)
            self.emit_block(discord_log_lines(rows))
            return
        self.emit_block(["usage: discord | discord status | discord log [LIMIT]"])

    def handle_spending(self, tokens: list[str]) -> None:
        payload: dict[str, Any] = {}
        if tokens:
            if len(tokens) > 1:
                self.emit_block(["usage: spending | spending today | spending week | spending month | spending DAYS"])
                return
            sub = tokens[0].lower()
            if sub == "today":
                payload["days"] = 1
            elif sub == "week":
                payload["days"] = 7
            elif sub == "month":
                payload["days"] = 30
            elif sub.isdigit() and 1 <= int(sub) <= 366:
                payload["days"] = int(sub)
            else:
                self.emit_block(["usage: spending | spending today | spending week | spending month | spending DAYS"])
                return
        result = self.app.executor.execute("spending.summary", payload, actor="user", source="cli")
        if result.status == "succeeded" and result.output:
            lines = spending_lines(result.output)
            if result.verification:
                lines.append(
                    "verification: passed" if result.verification.get("passed") else "verification: failed"
                )
        else:
            lines = [f"error: {result.error or result.status}"]
        self.emit_block(lines)

    def handle_brief(self, tokens: list[str]) -> None:
        payload: dict[str, Any] = {}
        if tokens:
            if len(tokens) > 1:
                self.emit_block(["usage: brief | brief today | brief week | brief DAYS"])
                return
            sub = tokens[0].lower()
            if sub == "today":
                payload["days"] = 1
            elif sub == "week":
                payload["days"] = 7
            elif sub.isdigit() and 1 <= int(sub) <= 14:
                payload["days"] = int(sub)
            else:
                self.emit_block(["usage: brief | brief today | brief week | brief DAYS"])
                return
        result = self.app.executor.execute("brief.daily", payload, actor="user", source="cli")
        if result.status == "succeeded" and result.output:
            lines = brief_lines(result.output)
            if result.verification:
                lines.append(
                    "verification: passed" if result.verification.get("passed") else "verification: failed"
                )
        else:
            lines = [f"error: {result.error or result.status}"]
        self.emit_block(lines)

    def handle_privacy(self, tokens: list[str]) -> None:
        result = self.app.executor.execute("privacy.status", {}, actor="user", source="cli")
        if result.status == "succeeded" and result.output:
            lines = privacy_lines(result.output)
            if result.verification:
                lines.append(
                    "verification: passed" if result.verification.get("passed") else "verification: failed"
                )
        else:
            lines = [f"error: {result.error or result.status}"]
        self.emit_block(lines)

    def handle_voice(self, tokens: list[str]) -> None:
        lines: list[str] = []
        try:
            sub = tokens[0].lower() if tokens else "list"
            if sub in ("list", "recent", "memos"):
                payload: dict[str, Any] = {}
                if len(tokens) > 1:
                    if not tokens[1].isdigit():
                        lines.append("usage: voice [list [DAYS]|show ID|actions [DAYS]]")
                        self.emit_block(lines)
                        return
                    payload["days"] = int(tokens[1])
                result = self.app.executor.execute(
                    "voice.memos", payload, actor="user", source="cli"
                )
                if result.status == "succeeded" and result.output:
                    lines = voice_memos_lines(result.output)
                    if result.verification:
                        lines.append(
                            "verification: passed"
                            if result.verification.get("passed")
                            else "verification: failed"
                        )
                else:
                    lines.append(f"error: {result.error or result.status}")
            elif sub == "show" and len(tokens) > 1:
                item = self.app.voice.resolve(tokens[1])
                lines.append(format_memo(item))
                lines.append("transcript:")
                lines.extend("  " + line for line in item["transcript"].splitlines())
                lines.append("action suggestions:")
                lines.extend("  " + line for line in suggestion_lines(extract_voice_suggestions(item)))
            elif sub == "actions":
                payload = {}
                if len(tokens) > 1:
                    if not tokens[1].isdigit():
                        lines.append("usage: voice [list [DAYS]|show ID|actions [DAYS]]")
                        self.emit_block(lines)
                        return
                    payload["days"] = int(tokens[1])
                result = self.app.executor.execute(
                    "voice.actions", payload, actor="user", source="cli"
                )
                if result.status == "succeeded" and result.output:
                    lines = voice_actions_lines(result.output)
                    if result.verification:
                        lines.append(
                            "verification: passed"
                            if result.verification.get("passed")
                            else "verification: failed"
                        )
                else:
                    lines.append(f"error: {result.error or result.status}")
            else:
                lines.append(
                    "usage: voice [list [DAYS]|show ID|actions [DAYS]] "
                    "(add/import/accept via CLI)"
                )
        except Exception as exc:
            lines.append(f"error: {exc}")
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
            elif tokens[0] == "resume" and len(tokens) >= 2:
                self.resume(tokens[1])
                return
            else:
                lines.append(
                    "usage: conversations | conversations show ID | conversations resume ID | conversations delete ID"
                )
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
                record = self.app.audit.get(int(tokens[1])) if tokens[1].isdigit() else None
                if record is None:
                    lines.append(f"There is no audit record {tokens[1]}.")
                else:
                    lines.append("provenance: local hash-chained audit records")
                    lines.extend(self._audit_record(record))
            else:
                lines.append("usage: audit | audit verify | audit show ID")
        except Exception as exc:
            lines.append(str(exc))
        self.emit_block(lines)

    @staticmethod
    def _audit_record(record: dict[str, Any]) -> list[str]:
        """A record as JSON, then what the program printed, line by line."""
        printed = ""
        try:
            output = json.loads(record["output_summary"] or "null")
            if isinstance(output, dict) and isinstance(output.get("output"), str):
                printed = output.pop("output")
            record = {**record, "output_summary": output}
        except ValueError:
            pass  # it was cut when it was recorded
        return json_block(record, sort_keys=False) + (["output:", *("  " + line for line in printed.split("\n"))] if printed else [])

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
