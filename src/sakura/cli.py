"""Canonical `sakura` CLI: shell-first, deterministic offline behavior, optional models."""

import argparse
import os
import re
import sys
from pathlib import Path

from . import PRODUCT_NAME, __version__
from .app import SakuraApp
from .browser_cli import add_parser as add_browser_parser
from .screen_cli import add_parser as add_screen_parser
from .chat_cli import add_parser as add_chat_parser
from .coding_cli import add_parser as add_code_parser
from .hotkey_cli import add_parser as add_hotkey_parser
from .config import ConfigError, ROLE_NAMES
from .db import DatabaseUnavailable
from .front import Parser, asks_for_help, complete, print_help
from .piped import left_unread
from .render import show_details
from .terminal import safe_output
from .evals import CATEGORIES
from .web_cli import add_parser as add_web_parser
from .contacts_cli import add_parser as add_contacts_parser
from .discord_cli import add_parser as add_discord_parser
from .drafts_cli import add_parser as add_drafts_parser
from .calendar_cli import add_parser as add_calendar_parser
from .followups_cli import add_parser as add_followups_parser
from .renewals_cli import add_parser as add_renewals_parser
from .mail_cli import add_parser as add_mail_parser
from .capture_cli import add_parser as add_capture_parser
from .selfhealth_cli import add_parser as add_selfhealth_parser
from .nepal_cli import add_parser as add_nepal_parser
from .watchers_cli import add_parser as add_watchers_parser
from .goals_cli import add_parser as add_goals_parser
from .ledger_cli import add_parser as add_ledger_parser
from .wellbeing_cli import add_parser as add_wellbeing_parser
from .focus_cli import add_parser as add_focus_parser
from .history_cli import add_parser as add_history_parser
from .sheets_cli import add_parser as add_sheets_parser
from .steady_cli import add_parser as add_steady_parser
from .reading_cli import add_parser as add_reading_parser
from .hints_cli import add_parser as add_hints_parser
from .onpages_cli import add_parser as add_onpages_parser
from .pictures_cli import add_parser as add_pictures_parser
from .portrait_cli import add_parser as add_portrait_parser
from .study_cli import add_parser as add_study_parser
from .kitchen_cli import add_parser as add_kitchen_parser
from .workshop_cli import add_parser as add_workshop_parser
from .threads_cli import add_parser as add_threads_parser
from .rounds_cli import add_parser as add_rounds_parser
from .devices_cli import add_parser as add_devices_parser
from .forge_cli import add_parser as add_forge_parser
from .filing_cli import add_parser as add_filing_parser
from .desk_cli import add_parser as add_desk_parser
from .talk_cli import add_parser as add_talk_parser
from .rules_cli import add_parser as add_rules_parser
from .journeys_cli import add_parser as add_journeys_parser
from .feeds_cli import add_parser as add_feeds_parser
from .faces_cli import add_parser as add_faces_parser
from .upkeep_cli import add_parser as add_upkeep_parser
from .machine_cli import add_parser as add_machine_parser
from .reference_cli import add_parser as add_reference_parser
from .repos_cli import add_parser as add_repos_parser
from .records_cli import add_parser as add_records_parser
from .privacy_cli import add_parser as add_privacy_parser
from .voice_cli import add_parser as add_voice_parser
from .brief_cli import add_parser as add_brief_parser
from .spending_cli import add_parser as add_spending_parser
from .kit_cli import add_parser as add_kit_parser
from .mcp_cli import add_parser as add_mcp_parser
from .namespace import NAMESPACES
from .session import SessionError

from .cli_common import (
    _toml_dumps,
    SUBCOMMANDS,
    _run_dispatch,
    _add_json,
    _cmd_approvals,
    _cmd_ask,
    _cmd_capabilities,
    _cmd_dispatch,
    _cmd_do,
    _cmd_permissions,
    _cmd_remote,
    _cmd_undo,
    _open_gateway,
)
from .cli_data import _cmd_conversations, _cmd_data, _cmd_memory
from .cli_work import _cmd_local, _cmd_routines
from .cli_models import (
    _add_service_spec_args,
    _cmd_models,
)
from .cli_shell import (
    _cmd_complete,
    _cmd_config,
    _cmd_shell,
)
from .cli_system import (
    _cmd_audit,
    _cmd_diagnostics,
    _cmd_eval,
    _cmd_health,
    _cmd_manifest,
    _cmd_status,
)
__all__ = ["main", "build_parser", "_toml_dumps", "SUBCOMMANDS"]

from .cli_tasks import (
    _cmd_docs,
    _cmd_jobs,
    _cmd_session,
    _cmd_tasks,
)


# parser construction

argparse._ = str  # type: ignore[attr-defined]  # there are no translations, and looking for them took thousands of files at every start


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(
        prog="sakura",
        description="Sakura: local-first personal assistant with typed capabilities, policy, memory, jobs and shell UX.",
        epilog=(
            "Examples:\n"
            "  sakura                                  open discoverable interactive gateway\n"
            "  sakura capabilities                     list typed capabilities (works offline)\n"
            "  sakura status                           local system status (read-only)\n"
            "  make 2>&1 | ? why did this fail          in the shell: ask about what a command says\n"
            "  sakura dispatch -- ?files find large PDFs\n"
            "  sakura dispatch -- ?music convert podcast.mp3 to opus\n"
            "  sakura dispatch -- ?sysadmin restart nginx   (approval required)\n"
            "  sakura do files.search --args '{\"root\":\".\"}'\n"
            "  sakura preview media.convert --args '{\"input\":\"a.mp3\",\"format\":\"opus\"}'\n"
            "  sakura memory add --scope user \"prefers tea\"\n"
            "  sakura jobs submit --reminder \"stretch\" --at '+10m'\n"
            "  sakura jobs on                           let reminders and alarms come by themselves\n"
            "  sakura shell init bash\n"
            "  sakura diagnostics [--out FILE]         redacted local support bundle\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", help="path to Sakura config.toml")
    parser.add_argument("--session", help="persistent named session to attach")
    parser.add_argument("--json", action="store_true", default=False, help="JSON output")
    parser.add_argument("--details", action="store_true", default=False, help="also say how the answer came about and was checked")
    parser.add_argument("--version", action="version", version=f"{PRODUCT_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_gateway = sub.add_parser("gateway", help="open the discoverable interactive gateway")
    _add_json(p_gateway)
    p_gateway.set_defaults(func=lambda app, args: _open_gateway(app, interactive=True))

    p_dispatch = sub.add_parser("dispatch", help="route ?namespace tokens or free-form request offline")
    p_dispatch.add_argument("--dry-run", action="store_true")
    p_dispatch.add_argument("--approval-id")
    _add_json(p_dispatch)
    p_dispatch.add_argument("tokens", nargs=argparse.REMAINDER)
    p_dispatch.set_defaults(func=_cmd_dispatch)

    p_ask = sub.add_parser("ask", help="ask optional local model to plan over typed capabilities")
    p_ask.add_argument("--role", choices=list(ROLE_NAMES), default=None)
    p_ask.add_argument("--provider", default=None, help="explicit provider id (required to invoke a cloud provider)")
    save_group = p_ask.add_mutually_exclusive_group()
    save_group.add_argument("--save", action="store_true", help="store this question and answer in the local conversation log (off by default)")
    save_group.add_argument("--no-save", action="store_true", help="kept for compatibility: conversations are not saved by default")
    p_ask.add_argument("--extended-context", action="store_true", help="the model's extended context (64K; the default is 32K)")
    p_ask.add_argument("--timeout", type=float, help="overall ask deadline in seconds (default: planner.ask_timeout_s)")
    p_ask.add_argument("--no-stream", action="store_true", help="disable SSE streaming (blocking request)")
    p_ask.add_argument("--piped", action="store_true", help="also read what is piped in, to its end, as the text that the question is about")
    p_ask.add_argument("--conversation", metavar="ID|last", default=None, help="continue a saved conversation (its new turns are saved there); 'last' picks the latest saved one")
    p_ask.add_argument("--persona", default=None, help="use this installed persona for this ask only (see ?persona)")
    _add_json(p_ask)
    p_ask.add_argument("text", nargs="+")
    p_ask.set_defaults(func=_cmd_ask)

    p_do = sub.add_parser("do", help="execute a typed capability")
    p_do.add_argument("capability")
    p_do.add_argument("--args", default="{}", help="JSON object arguments")
    p_do.add_argument("--arg", action="append", default=[], help="key=value argument (repeatable)")
    p_do.add_argument("--approval-id")
    p_do.add_argument("--dry-run", action="store_true")
    _add_json(p_do)
    p_do.set_defaults(func=_cmd_do)

    p_preview = sub.add_parser("preview", help="dry-run preview of a capability")
    p_preview.add_argument("capability")
    p_preview.add_argument("--args", default="{}")
    p_preview.add_argument("--arg", action="append", default=[])
    _add_json(p_preview)
    p_preview.set_defaults(func=lambda app, args: _cmd_do(app, args, force_preview=True))

    p_caps = sub.add_parser("capabilities", help="list, find or inspect what Sakura can do")
    p_caps.add_argument("words", nargs="*", help="one id for its details, or words to look for")
    _add_json(p_caps)
    p_caps.set_defaults(func=_cmd_capabilities)

    add_kit_parser(sub)
    add_mcp_parser(sub)
    add_web_parser(sub)
    add_contacts_parser(sub)
    add_drafts_parser(sub)
    add_calendar_parser(sub)
    add_followups_parser(sub)
    add_renewals_parser(sub)
    add_mail_parser(sub)
    add_capture_parser(sub)
    add_selfhealth_parser(sub)
    add_nepal_parser(sub)
    add_watchers_parser(sub)
    add_goals_parser(sub)
    add_ledger_parser(sub)
    add_wellbeing_parser(sub)
    add_records_parser(sub)
    add_focus_parser(sub)
    add_history_parser(sub)
    add_sheets_parser(sub)
    add_repos_parser(sub)
    add_machine_parser(sub)
    add_upkeep_parser(sub)
    add_feeds_parser(sub)
    add_faces_parser(sub)
    add_journeys_parser(sub)
    add_rules_parser(sub)
    add_desk_parser(sub)
    add_talk_parser(sub)
    add_discord_parser(sub)
    add_filing_parser(sub)
    add_forge_parser(sub)
    add_devices_parser(sub)
    add_rounds_parser(sub)
    add_threads_parser(sub)
    add_pictures_parser(sub)
    add_portrait_parser(sub)
    add_study_parser(sub)
    add_workshop_parser(sub)
    add_kitchen_parser(sub)
    add_onpages_parser(sub)
    add_hints_parser(sub)
    add_steady_parser(sub)
    add_reading_parser(sub)
    add_privacy_parser(sub)
    add_voice_parser(sub)
    add_brief_parser(sub)
    add_spending_parser(sub)
    add_browser_parser(sub)
    add_screen_parser(sub)
    add_hotkey_parser(sub)
    add_code_parser(sub)
    add_chat_parser(sub)
    add_reference_parser(sub)

    p_perm = sub.add_parser("permissions", help="show policy/approval rules")
    _add_json(p_perm)
    p_perm.set_defaults(func=_cmd_permissions)

    p_appr = sub.add_parser("approvals", help="list/show/approve/deny exact-argument approvals")
    appr_sub = p_appr.add_subparsers(dest="approvals_command")
    sp = appr_sub.add_parser("list")
    sp.add_argument("--status")
    _add_json(sp)
    sp = appr_sub.add_parser("show")
    sp.add_argument("id")
    _add_json(sp)
    for action in ("approve", "deny"):
        sp = appr_sub.add_parser(action)
        sp.add_argument("id")
        sp.add_argument("--digest", required=True)
        if action == "approve":
            sp.add_argument("--confirm", default="", metavar="HOST", help="the production host's name, when the request asks for it")
        _add_json(sp)
    p_appr.set_defaults(func=_cmd_approvals)

    p_local = sub.add_parser("local", help="commands on this computer declared in local.toml")
    local_sub = p_local.add_subparsers(dest="local_command")
    _add_json(local_sub.add_parser("list", help="declared local commands"))
    local_sub.add_parser("template", help="print an example local.toml")
    sp = local_sub.add_parser("run", help="run a declared local command")
    sp.add_argument("name")
    sp.add_argument("--arg", action="append", default=[], help="key=value argument (repeatable)")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    p_local.set_defaults(func=_cmd_local)

    p_routines = sub.add_parser("routines", help="named routines such as morning, full-disk and share")
    routines_sub = p_routines.add_subparsers(dest="routines_command")
    _add_json(routines_sub.add_parser("list", help="available routines"))
    sp = routines_sub.add_parser("show", help="show one routine and its steps")
    sp.add_argument("name")
    _add_json(sp)
    sp = routines_sub.add_parser("run", help="run a routine")
    sp.add_argument("name")
    sp.add_argument("--arg", action="append", default=[], help="key=value argument (repeatable)")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    routines_sub.add_parser("template", help="print an example routines.toml")
    p_routines.set_defaults(func=_cmd_routines)

    p_remote = sub.add_parser("remote", help="other computers: what Sakura may run there (remote.toml)")
    remote_sub = p_remote.add_subparsers(dest="remote_command")
    _add_json(p_remote)
    _add_json(remote_sub.add_parser("list", help="declared hosts and commands"))
    sp = remote_sub.add_parser("check", help="connect to every declared host, or to one, and show its status")
    sp.add_argument("host", nargs="?")
    _add_json(sp)
    sp = remote_sub.add_parser("fleet", help="read-only status report for every declared computer, verdict first")
    sp.add_argument("host", nargs="?")
    _add_json(sp)
    sp = remote_sub.add_parser("pick", help="run a declared command on the computer with the most free GPU memory, or the least load; asks first as always")
    sp.add_argument("command_name", metavar="command")
    sp.add_argument("--args", default="{}")
    sp.add_argument("--arg", action="append", default=[])
    sp.add_argument("--look", action="store_true", help="only show the order")
    _add_json(sp)
    remote_sub.add_parser("template", help="print an example remote.toml")
    p_remote.set_defaults(func=_cmd_remote)

    p_models = sub.add_parser("models", help="show model roles, providers and availability")
    models_sub = p_models.add_subparsers(dest="models_command")
    for action in ("status", "roles"):
        sp = models_sub.add_parser(action)
        sp.add_argument("--no-probe", action="store_true")
        _add_json(sp)
    sp = models_sub.add_parser("show")
    sp.add_argument("role", choices=list(ROLE_NAMES))
    sp.add_argument("--no-probe", action="store_true")
    _add_json(sp)
    sp = models_sub.add_parser("endpoint")
    sp.add_argument("role", nargs="?", choices=list(ROLE_NAMES), default="primary")
    _add_json(sp)
    sp = models_sub.add_parser("profiles", help="list named direct llama.cpp inference profiles")
    _add_json(sp)
    sp = models_sub.add_parser("launch-command", help="print direct llama.cpp launch command")
    sp.add_argument("role", nargs="?", choices=list(ROLE_NAMES), default="primary")
    sp.add_argument("--model-path")
    sp.add_argument("--alias")
    sp.add_argument("--profile", help="named inference profile (see `sakura models profiles`)")
    sp.add_argument("--port", type=int, default=8080)
    sp.add_argument("--extended-context", action="store_true")
    _add_json(sp)
    service_parser = models_sub.add_parser(
        "service", help="manage the user systemd unit for the local llama.cpp server"
    )
    service_sub = service_parser.add_subparsers(dest="service_command", required=True)
    sp = service_sub.add_parser("render", help="print the generated user unit without writing")
    _add_service_spec_args(sp, allow_missing_model=True)
    _add_json(sp)
    sp = service_sub.add_parser("install", help="install the user unit (does not start/enable it)")
    _add_service_spec_args(sp, allow_missing_model=True)
    sp.add_argument("--dir", help="target directory (default: user systemd unit directory)")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--force", action="store_true", help="replace an existing different unit file")
    _add_json(sp)
    sp = service_sub.add_parser("status", help="show unit state and probe the local endpoint")
    _add_service_spec_args(sp)
    sp.add_argument("--no-probe", action="store_true")
    _add_json(sp)
    for action in ("start", "stop", "restart", "enable", "disable", "uninstall"):
        sp = service_sub.add_parser(action)
        sp.add_argument("--dry-run", action="store_true")
        _add_json(sp)
    service_parser.set_defaults(func=_cmd_models)

    sp = models_sub.add_parser(
        "verify", help="verify local model package digest/size/license metadata and cache proof"
    )
    sp.add_argument("role", nargs="?", choices=list(ROLE_NAMES))
    sp.add_argument("--all", action="store_true", help="verify all local model catalog packages")
    _add_json(sp)
    p_models.add_argument("--no-probe", action="store_true", default=False)
    _add_json(p_models)
    p_models.set_defaults(func=_cmd_models)

    p_memory = sub.add_parser("memory", help="explicit local user/project memory")
    mem_sub = p_memory.add_subparsers(dest="memory_command")
    sp = mem_sub.add_parser("add")
    sp.add_argument("--scope", choices=("user", "project"), required=True)
    sp.add_argument("--project")
    sp.add_argument("--sensitive", action="store_true", help="mark memory sensitive (hidden/redacted by default)")
    sp.add_argument("--source", help="provenance label (default: cli)")
    exp = sp.add_mutually_exclusive_group()
    exp.add_argument("--expires-in", help="expire after a duration such as 7d or 12h")
    exp.add_argument("--expires-at", help="expire at ISO time or relative form such as +2h")
    _add_json(sp)
    sp.add_argument("content", nargs="+")
    sp = mem_sub.add_parser("list")
    sp.add_argument("--scope", choices=("user", "project"))
    sp.add_argument("--project")
    sp.add_argument("--include-expired", action="store_true")
    _add_json(sp)
    sp = mem_sub.add_parser("search")
    sp.add_argument("--scope", choices=("user", "project"))
    sp.add_argument("--project")
    sp.add_argument("--limit", type=int, default=20)
    sp.add_argument("--include-expired", action="store_true")
    _add_json(sp)
    sp.add_argument("query", nargs="+")
    sp = mem_sub.add_parser("show")
    sp.add_argument("id", type=int)
    sp.add_argument("--reveal", action="store_true", help="reveal sensitive content")
    _add_json(sp)
    sp = mem_sub.add_parser("edit")
    sp.add_argument("id", type=int)
    sens = sp.add_mutually_exclusive_group()
    sens.add_argument("--sensitive", action="store_const", const="sensitive", dest="sensitivity")
    sens.add_argument("--normal", action="store_const", const="normal", dest="sensitivity")
    exp = sp.add_mutually_exclusive_group()
    exp.add_argument("--expires-in")
    exp.add_argument("--expires-at")
    exp.add_argument("--clear-expiry", action="store_true")
    _add_json(sp)
    sp.add_argument("content", nargs="+")
    sp = mem_sub.add_parser("delete")
    sp.add_argument("id", type=int)
    _add_json(sp)
    sp = mem_sub.add_parser("export")
    sp.add_argument("--out")
    sp.add_argument("--include-sensitive", action="store_true")
    _add_json(sp)
    sp = mem_sub.add_parser("import")
    sp.add_argument("file")
    _add_json(sp)
    p_memory.set_defaults(func=_cmd_memory)

    p_conv = sub.add_parser("conversations", help="inspect/delete/export/prune local conversations")
    conv_sub = p_conv.add_subparsers(dest="conversations_command")
    sp = conv_sub.add_parser("list")
    _add_json(sp)
    sp = conv_sub.add_parser("show")
    sp.add_argument("id")
    _add_json(sp)
    sp = conv_sub.add_parser("delete")
    sp.add_argument("id")
    _add_json(sp)
    sp = conv_sub.add_parser("export")
    sp.add_argument("id", nargs="?")
    sp.add_argument("--out")
    _add_json(sp)
    sp = conv_sub.add_parser("prune")
    sp.add_argument("--older-than", required=True, help="delete messages older than a duration such as 30d or 12h")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    p_conv.set_defaults(func=_cmd_conversations)

    p_data = sub.add_parser("data", help="private data export/restore/delete/prune/verify")
    data_sub = p_data.add_subparsers(dest="data_command", required=True)
    sp = data_sub.add_parser("export")
    sp.add_argument("--out")
    sp.add_argument("--include-sensitive", action="store_true")
    sp.add_argument("--encrypt", action="store_true", help="write an age-encrypted export (requires --out and --recipient)")
    sp.add_argument("--recipient", action="append", default=None, help="age public key recipient age1... (repeatable; requires --encrypt)")
    _add_json(sp)
    sp = data_sub.add_parser("restore")
    sp.add_argument("file")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--replace", action="store_true")
    sp.add_argument("--confirm-replace", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--identity", help="age identity file for an age-encrypted export")
    _add_json(sp)
    sp = data_sub.add_parser("delete")
    sp.add_argument(
        "--scope",
        choices=("memories", "conversations", "contacts", "drafts", "waiting", "commitments", "renewals", "mail", "captures", "expenses", "watchers", "goals", "wellbeing", "records", "voice", "all"),
        required=True,
    )
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    sp = data_sub.add_parser("prune")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    sp = data_sub.add_parser("verify")
    sp.add_argument("file", nargs="?")
    sp.add_argument("--identity", help="age identity file for an age-encrypted export")
    _add_json(sp)
    p_data.set_defaults(func=_cmd_data)

    p_jobs = sub.add_parser("jobs", help="persistent local jobs and reminders")
    jobs_sub = p_jobs.add_subparsers(dest="jobs_command")
    sp = jobs_sub.add_parser("submit")
    group = sp.add_mutually_exclusive_group(required=True)
    group.add_argument("--capability")
    group.add_argument("--reminder")
    group.add_argument("--exec", action="store_true")
    sp.add_argument("--args", default="{}")
    sp.add_argument("--arg", action="append", default=[])
    sp.add_argument("--verify-argv", help="JSON argv list for independent verification of --exec jobs")
    sp.add_argument("--cwd")
    sp.add_argument("--at", help="when: ISO-8601, 'at 22:00', 'tomorrow 9:30', '+10m' or 'in 2 hours'")
    sp.add_argument("--every")
    sp.add_argument("--approval-id")
    sp.add_argument("--attempts", type=int, default=1, help="maximum attempts including automatic retries (1-20)")
    sp.add_argument("--retry-base", default="60", help="retry backoff base seconds (doubles each attempt)")
    sp.add_argument("--no-notify", action="store_true", help="do not record/desktop notify when this job runs")
    sp.add_argument("--online", action="store_true", help="wait until there is a network; jobs on other computers do so anyway")
    _add_json(sp)
    sp.add_argument("rest", nargs=argparse.REMAINDER)
    sp = jobs_sub.add_parser("list")
    sp.add_argument("--state")
    sp.add_argument("--limit", type=int, default=100)
    _add_json(sp)
    sp = jobs_sub.add_parser("status")
    sp.add_argument("id")
    _add_json(sp)
    sp = jobs_sub.add_parser("logs")
    sp.add_argument("id")
    sp.add_argument("--tail", type=int)
    _add_json(sp)
    sp = jobs_sub.add_parser("cancel")
    sp.add_argument("id")
    _add_json(sp)
    sp = jobs_sub.add_parser("retry")
    sp.add_argument("id")
    _add_json(sp)
    sp = jobs_sub.add_parser("pause")
    sp.add_argument("id")
    _add_json(sp)
    sp = jobs_sub.add_parser("resume")
    sp.add_argument("id")
    _add_json(sp)
    sp = jobs_sub.add_parser("notifications")
    sp.add_argument("--limit", type=int, default=50)
    _add_json(sp)
    sp = jobs_sub.add_parser("worker")
    sp.add_argument("--once", action="store_true")
    sp.add_argument("--daemon", action="store_true")
    sp.add_argument("--poll", type=float, default=1.0)
    sp.add_argument("--max-jobs", type=int)
    _add_json(sp)
    jobs_sub.add_parser("on", help="let reminders, alarms and jobs come by themselves: a timer that looks once a minute")
    sp = jobs_sub.add_parser("systemd")
    systemd_sub = sp.add_subparsers(dest="systemd_command", required=True)
    r = systemd_sub.add_parser("render")
    _add_json(r)
    i = systemd_sub.add_parser("install")
    i.add_argument("--dir")
    i.add_argument("--dry-run", action="store_true")
    _add_json(i)
    p_jobs.set_defaults(func=_cmd_jobs)

    p_tasks = sub.add_parser("tasks", help="durable multi-step typed capability tasks")
    tasks_sub = p_tasks.add_subparsers(dest="tasks_command")
    sp = tasks_sub.add_parser("create")
    sp.add_argument("--plan", required=True, help="task plan JSON file (or '-' for stdin)")
    _add_json(sp)
    sp = tasks_sub.add_parser("list")
    sp.add_argument("--state")
    sp.add_argument("--limit", type=int, default=50)
    _add_json(sp)
    sp = tasks_sub.add_parser("show")
    sp.add_argument("id")
    _add_json(sp)
    for action in ("run", "resume"):
        sp = tasks_sub.add_parser(action)
        sp.add_argument("id")
        sp.add_argument("--max-steps", type=int)
        _add_json(sp)
    for action in ("pause", "cancel", "delete"):
        sp = tasks_sub.add_parser(action)
        sp.add_argument("id")
        _add_json(sp)
    sp = tasks_sub.add_parser("retry")
    sp.add_argument("id")
    sp.add_argument("--step", help="step id or 1-based index (default: first incomplete step)")
    sp.add_argument("--max-steps", type=int)
    _add_json(sp)
    p_tasks.set_defaults(func=_cmd_tasks)

    p_docs = sub.add_parser("docs", help="opt-in local document index with citations")
    docs_sub = p_docs.add_subparsers(dest="docs_command")
    sp = docs_sub.add_parser("add")
    sp.add_argument("root")
    sp.add_argument("--embeddings", action="store_true")
    _add_json(sp)
    sp = docs_sub.add_parser("list")
    _add_json(sp)
    sp = docs_sub.add_parser("status")
    _add_json(sp)
    sp = docs_sub.add_parser("search")
    sp.add_argument("--limit", type=int, default=10)
    sp.add_argument("--root")
    sp.add_argument("--no-embeddings", action="store_true")
    _add_json(sp)
    sp.add_argument("query", nargs="+")
    for action in ("refresh", "rebuild"):
        sp = docs_sub.add_parser(action)
        sp.add_argument("root", nargs="?")
        group = sp.add_mutually_exclusive_group()
        group.add_argument("--embeddings", dest="embeddings", action="store_true")
        group.add_argument("--no-embeddings", dest="embeddings", action="store_false")
        sp.set_defaults(embeddings=None)
        _add_json(sp)
    sp = docs_sub.add_parser("remove")
    sp.add_argument("root")
    _add_json(sp)
    sp = docs_sub.add_parser("clear")
    _add_json(sp)
    sp = docs_sub.add_parser("verify")
    _add_json(sp)
    p_docs.set_defaults(func=_cmd_docs)

    p_session = sub.add_parser("session", help="persistent named capability-ceiling/budget sessions")
    session_sub = p_session.add_subparsers(dest="session_command")
    sp = session_sub.add_parser("start")
    sp.add_argument("name")
    allow = sp.add_mutually_exclusive_group()
    allow.add_argument("--allow-capability", action="append", dest="allow_capability", help="allowed capability id (repeatable)")
    allow.add_argument("--allow-none", action="store_true", help="allow no capability at all: Sakura can only talk")
    sp.add_argument("--max-model-calls", dest="max_model_calls_per_ask", type=int)
    sp.add_argument("--max-tool-calls", dest="max_tool_calls_per_ask", type=int)
    sp.add_argument("--max-mutating-calls", dest="max_mutating_calls_per_ask", type=int)
    sp.add_argument("--max-task-calls", dest="max_task_calls", type=int)
    sp.add_argument("--rate-window-seconds", dest="rate_window_seconds", type=int)
    sp.add_argument("--rate-model-calls", dest="max_model_calls_per_window", type=int)
    sp.add_argument("--rate-tool-calls", dest="max_tool_calls_per_window", type=int)
    sp.add_argument("--rate-mutating-calls", dest="max_mutating_calls_per_window", type=int)
    sp.add_argument("--no-use", action="store_true")
    _add_json(sp)
    sp = session_sub.add_parser("use")
    sp.add_argument("name")
    _add_json(sp)
    sp = session_sub.add_parser("stop")
    _add_json(sp)
    sp = session_sub.add_parser("status")
    sp.add_argument("name", nargs="?")
    _add_json(sp)
    sp = session_sub.add_parser("list")
    _add_json(sp)
    sp = session_sub.add_parser("reset")
    sp.add_argument("name", nargs="?")
    _add_json(sp)
    sp = session_sub.add_parser("delete")
    sp.add_argument("name")
    _add_json(sp)
    p_session.set_defaults(func=_cmd_session)

    p_audit = sub.add_parser("audit", help="independent execution audit records and hash-chain verification")
    audit_sub = p_audit.add_subparsers(dest="audit_command")
    sp = audit_sub.add_parser("list")
    sp.add_argument("--limit", type=int, default=20)
    _add_json(sp)
    sp = audit_sub.add_parser("show")
    sp.add_argument("id", type=int)
    _add_json(sp)
    sp = audit_sub.add_parser("verify")
    _add_json(sp)
    p_audit.set_defaults(func=_cmd_audit)

    p_manifest = sub.add_parser("manifest", help="optional dotfiles machine manifest status/validation")
    manifest_sub = p_manifest.add_subparsers(dest="manifest_command")
    for action in ("show", "validate", "commands", "bridge", "namespaces"):
        sp = manifest_sub.add_parser(action)
        sp.add_argument("--path")
        sp.add_argument("--max-age-days", type=int, default=30)
        _add_json(sp)
    sp = manifest_sub.add_parser("resolve")
    sp.add_argument("command")
    sp.add_argument("operation")
    sp.add_argument("--arg", action="append", dest="extra_args", default=[])
    sp.add_argument("--path")
    sp.add_argument("--max-age-days", type=int, default=30)
    _add_json(sp)
    p_manifest.set_defaults(func=_cmd_manifest)

    p_status = sub.add_parser("status", help="local system status (read-only)")
    _add_json(p_status)
    p_status.set_defaults(func=_cmd_status)

    p_undo = sub.add_parser("undo", help="take back the last undoable change Sakura made")
    p_undo.add_argument("--dry-run", action="store_true")
    _add_json(p_undo)
    p_undo.set_defaults(func=_cmd_undo)

    p_health = sub.add_parser("health", help="check installation, storage, roles, tools and manifest")
    _add_json(p_health)
    p_health.set_defaults(func=_cmd_health)

    p_diagnostics = sub.add_parser(
        "diagnostics", help="produce a redacted local diagnostics bundle (stdout or --out FILE)"
    )
    p_diagnostics.add_argument("--out", help="write JSON bundle to FILE (owner-only 0600; refuses overwrite without --force)")
    p_diagnostics.add_argument("--force", action="store_true", help="overwrite an existing --out file")
    _add_json(p_diagnostics)
    p_diagnostics.set_defaults(func=_cmd_diagnostics)

    p_eval = sub.add_parser("eval", help="offline safety and reliability checks in a throwaway home (no model needed)")
    p_eval.add_argument("--category", action="append", choices=CATEGORIES, help="run only this category (repeatable)")
    p_eval.add_argument("--strict", action="store_true", help="fail when a check has to be skipped")
    p_eval.add_argument("--list", action="store_true", help="list checks without running them")
    _add_json(p_eval)

    p_shell = sub.add_parser("shell", help="Bash shell integration (`?` namespace + completion)")
    shell_sub = p_shell.add_subparsers(dest="shell_command", required=True)
    sp = shell_sub.add_parser("init")
    sp.add_argument("shell_name", nargs="?", choices=("bash",), default="bash")
    _add_json(sp)
    sp = shell_sub.add_parser("status")
    _add_json(sp)
    p_shell.set_defaults(func=_cmd_shell)

    p_config = sub.add_parser("config", help="configuration helpers")
    config_sub = p_config.add_subparsers(dest="config_command", required=True)
    sp = config_sub.add_parser("init")
    sp.add_argument("--stdout", action="store_true")
    sp.add_argument("--force", action="store_true")
    _add_json(sp)
    p_config.set_defaults(func=_cmd_config)

    p_complete = sub.add_parser("complete", help=argparse.SUPPRESS)
    _add_json(p_complete)
    p_complete.add_argument("words", nargs=argparse.REMAINDER)
    p_complete.set_defaults(func=_cmd_complete)

    return parser


def _open_app(config_path: str | None, session_name: str | None = None) -> SakuraApp:
    # A missing default config means defaults; a missing file the user named is a mistake to report.
    if config_path is not None and not Path(config_path).expanduser().is_file():
        raise ConfigError(f"config file not found: {config_path}")
    return SakuraApp.create(config_path=config_path, session_name=session_name)


def main(argv: list[str] | None = None) -> int:
    raw_argv = complete(list(sys.argv[1:] if argv is None else argv))
    if len(raw_argv) == 1 and re.search(r"\S\s+\S", raw_argv[0]) and not raw_argv[0].startswith(("-", "?")):  # sakura "what time is it": no command has a space in it
        raw_argv = ["?", raw_argv[0]]
    if which := asks_for_help(raw_argv):
        print_help(build_parser(), which)
        return 0
    # Convenience: `sakura capture "call Priya tomorrow"` is `sakura capture add ...`.
    capture_subs = {"add", "inbox", "list", "show", "accept", "route", "drop", "delete", "expenses", "hotkey"}
    if (
        len(raw_argv) >= 2
        and raw_argv[0] == "capture"
        and raw_argv[1] not in capture_subs
        and not raw_argv[1].startswith("-")
    ):
        raw_argv = ["capture", "add", *raw_argv[1:]]
    # Convenience: `sakura ?sysadmin ...`, `sakura ?sakura`, `sakura files ...` route offline.
    if raw_argv and (
        raw_argv[0].startswith("?") or raw_argv[0] in NAMESPACES
    ):
        json_output = "--json" in raw_argv
        dry_run = "--dry-run" in raw_argv
        tokens = [token for token in raw_argv if token not in ("--json", "--dry-run")]
        config_path = None
        if "--config" in tokens:
            idx = tokens.index("--config")
            if idx + 1 < len(tokens):
                config_path = tokens[idx + 1]
                tokens = tokens[:idx] + tokens[idx + 2 :]
        try:
            app = _open_app(config_path)
        except (ConfigError, DatabaseUnavailable) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        try:
            with safe_output():
                return _run_dispatch(
                    app, tokens, dry_run=dry_run, approval_id=None, json_output=json_output
                )
        finally:
            app.close()

    parser = build_parser()
    args = parser.parse_args(raw_argv)
    if not getattr(args, "command", None):
        if args.json or not (sys.stdin.isatty() and sys.stdout.isatty()):
            if left_unread():
                print("What is piped in was not read. To ask about it: ... | sakura ask --piped your question", file=sys.stderr)
            print_help(parser)
            return 0
        args = parser.parse_args([*raw_argv, "gateway"])
    show_details(args.details or os.environ.get("SAKURA_DETAILS") == "1")
    if args.command == "eval":
        return _cmd_eval(args)  # never opens the user's config or database
    try:
        app = _open_app(args.config, args.session)
    except (ConfigError, DatabaseUnavailable) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        try:
            app.sessions.current_name()
        except SessionError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        with safe_output():
            return int(args.func(app, args) or 0)
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
