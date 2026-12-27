"""CLI audit, manifest, status, health, diagnostics, and eval commands."""

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .config import ROLE_NAMES
from .diagnostics import (
    DiagnosticsError,
    build_diagnostics,
    write_diagnostics_bundle,
)
from .evals import run_evals
from .manifest import load_manifest
from .manifest_bridge import (
    bridge_provenance,
    build_manifest_bridge,
    format_bridge_catalog,
    format_bridge_payload,
)
from .mcp import mcp_problem
from .render import print_proof  # noqa: I001
from .cli_common import _emit_json, _print_execution


def _cmd_audit(app: SakuraApp, args) -> int:
    sub = args.audit_command or "list"
    if sub == "list":
        records = app.audit.list(limit=args.limit)
        if args.json:
            _emit_json(records)
        else:
            for record in records:
                suffix = ""
                details = record.get("details")
                if isinstance(details, dict):
                    package = details.get("model_package")
                    if isinstance(package, dict) and package.get("package_digest"):
                        suffix = f" model_pkg={package['package_digest']}"
                print(
                    f"{record['id']:4} {record['started_at']} {record['status']:18} "
                    f"{record['capability_id']} actor={record['actor']} policy={record['policy_decision']} "
                    f"approval={record.get('approval_id') or '-'}{suffix}"
                )
            if not records:
                print("No audit records.")
        return 0
    if sub == "show":
        record = app.audit.get(args.id)
        if record is None:
            print("Audit record not found.", file=sys.stderr)
            return 1
        if args.json:
            _emit_json(record)
        else:
            print(json.dumps(record, indent=2, ensure_ascii=False, default=str))
        return 0
    if sub == "verify":
        result = app.audit.verify_chain()
        if args.json:
            _emit_json(result)
        else:
            print(f"audit chain: {'OK' if result['ok'] else 'FAILED'} ({result['records']} records) — {result['message']}")
        return 0 if result["ok"] else 1
    return 2


def _cmd_manifest(app: SakuraApp, args) -> int:
    sub = args.manifest_command or "show"
    path = getattr(args, "path", None) or str(app.paths.manifest_path)
    loaded = load_manifest(path, max_age_days=getattr(args, "max_age_days", 30))
    payload = loaded.to_dict()
    bridge = build_manifest_bridge(loaded)
    if sub in ("bridge", "namespaces"):
        include_commands = sub == "bridge"
        bridge_payload = bridge.to_dict(include_commands=include_commands)
        if args.json:
            _emit_json(bridge_payload)
        else:
            for line in format_bridge_catalog(
                bridge_payload, include_commands=include_commands
            ):
                print(line)
        return 0
    if sub == "resolve":
        resolved = bridge.resolve_command(
            args.command,
            args.operation,
            extra_args=list(getattr(args, "extra_args", None) or []),
        )
        if args.json:
            _emit_json(resolved)
        else:
            print_proof(bridge_provenance())
            for line in format_bridge_payload(resolved):
                print(line)
        return 0 if resolved.get("ok") else 1
    if sub == "commands":
        commands = loaded.commands()
        if args.json:
            _emit_json(
                {
                    "status": loaded.status,
                    "usable": loaded.usable,
                    "path": loaded.path,
                    "warnings": loaded.warnings,
                    "commands": commands,
                }
            )
        else:
            if not loaded.usable:
                print(f"manifest: {loaded.status} ({loaded.path}) — no usable commands")
                for warning in loaded.warnings:
                    print(f"warning: {warning}")
            elif not commands:
                print("No deterministic dotfiles commands declared.")
            else:
                for command in commands:
                    print(
                        f"{command.get('name')} [{command.get('namespace')}] available={command.get('available')} "
                        f"invocation={command.get('invocation')} operations={','.join(command.get('operations') or [])}"
                    )
        return 0
    if args.json:
        _emit_json(payload)
    else:
        print(f"manifest: {loaded.status} ({loaded.path}) usable={loaded.usable}")
        for warning in loaded.warnings:
            print(f"warning: {warning}")
        if loaded.manifest is not None:
            print(json.dumps(loaded.manifest, indent=2, ensure_ascii=False))
    if sub == "validate":
        return 0 if loaded.status in ("ok", "absent", "outdated") else 1
    return 0


def _cmd_status(app: SakuraApp, args) -> int:
    result = app.executor.execute("system.status", {}, actor="user", source="deterministic")
    if args.json:
        _emit_json(result.to_dict())
    elif result.status == "succeeded" and result.output:
        out = result.output
        mem = out.get("memory", {})
        disk = out.get("disk") or {}
        print(f"host: {out.get('hostname')} kernel={out.get('kernel')} cpus={out.get('cpu_count')}")
        print(
            f"memory: {round(mem.get('available_bytes', 0) / 1024**3, 2)} GiB available / "
            f"{round(mem.get('total_bytes', 0) / 1024**3, 2)} GiB total; swap total "
            f"{round(mem.get('swap_total_bytes', 0) / 1024**3, 2)} GiB"
        )
        if disk:
            print(
                f"disk /: {round(disk.get('free_bytes', 0) / 1024**3, 2)} GiB free / "
                f"{round(disk.get('total_bytes', 0) / 1024**3, 2)} GiB total"
            )
        for gpu in out.get("gpus", []):
            print(
                f"gpu: {gpu.get('name')} vram={gpu.get('memory_free_mib')}/{gpu.get('memory_total_mib')} MiB "
                f"power_limit={gpu.get('power_limit_w')}W max={gpu.get('power_max_limit_w')}W "
                f"driver={gpu.get('driver_version')} temp={gpu.get('temperature_c')}C"
            )
        print(f"verification: {result.verification.get('message') if result.verification else '-'}")
    else:
        return _print_execution(result, False)
    return 0 if result.status == "succeeded" else 1


def _cmd_health(app: SakuraApp, args) -> int:
    checks: dict[str, Any] = {}
    checks["python"] = sys.version.split()[0]
    checks["config"] = "ok"
    checks["database"] = str(app.paths.db_path)
    checks["inference_profile"] = app.config.inference_profile
    checks["capabilities"] = len(app.registry.list())
    checks["library"] = {"capabilities": len(app.library.capabilities), "left_out": app.library.problems}
    checks["memory_items"] = app.memory.count()
    checks["conversations"] = len(app.conversations.list_conversations())
    checks["jobs"] = len(app.jobs.list(limit=1000))
    checks["tasks"] = len(app.tasks.list(limit=1000))
    doc_status = app.documents.status()
    checks["documents"] = {
        "roots": doc_status["roots"],
        "documents": doc_status["documents"],
        "chunks": doc_status["chunks"],
        "vectors": doc_status["vectors"],
    }
    checks["audit_chain"] = app.audit.verify_chain()
    manifest = app.manifest()
    checks["manifest"] = {"status": manifest.status, "warnings": manifest.warnings}
    checks["remote"] = {"hosts": len(app.remote.hosts), "problem": app.remote.problem}
    checks["local"] = {"commands": len(app.local.commands), "problem": app.local.problem}
    checks["routines"] = {"routines": len(app.routines.routines), "problem": app.routines.problem}
    checks["mcp"] = {"servers": len(app.mcp.config.servers), "problem": mcp_problem(app.mcp)}
    checks["web"] = {"mode": app.web.mode, "problem": app.web.problem() if app.web.enabled else ""}
    checks["browser"] = {"mode": app.browser.mode, "problem": app.browser.missing() if app.browser.enabled else ""}
    checks["model_roles"] = {
        role: {
            "configured": bool(app.config.roles.get(role)),
            "model": app.config.catalog[app.config.roles[role]].model if app.config.roles.get(role) else None,
        }
        for role in ROLE_NAMES
    }
    checks["providers"] = {
        status.role: {"provider": status.provider_id, "locality": status.locality, "available": status.available, "detail": status.detail}
        for status in app.models.status(probe=True, timeout_s=0.4)
    }
    checks["model_packages"] = app.model_packages.summary()
    checks["shell_integration"] = str(app.paths.repo_root / "shell" / "sakura.bash")
    checks["privacy"] = app.data.verify_live()

    def binary_present(binary: str) -> bool:
        expanded = Path(binary).expanduser()
        if os.sep in binary or binary.startswith("~"):
            return expanded.is_file() and os.access(expanded, os.X_OK)
        return shutil.which(binary) is not None

    llama_binaries = [
        provider.binary or "llama-server"
        for provider in app.config.providers.values()
        if provider.type == "llama_cpp"
    ]
    checks["tools"] = {
        "systemctl": shutil.which("systemctl") is not None,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
        "git": shutil.which("git") is not None,
        "atuin": shutil.which("atuin") is not None,
        "llama-server": any(binary_present(binary) for binary in llama_binaries),
    }
    if args.json:
        _emit_json(checks)
    else:
        print(f"python: {checks['python']}")
        print(f"config: {app.paths.config_file}")
        print(f"database: {checks['database']}")
        print(f"inference profile: {checks['inference_profile']}")
        print(f"capabilities: {checks['capabilities']}")
        left_out = app.library.problems
        count = f", {len(left_out)} file{'s' if len(left_out) > 1 else ''} left out" if left_out else ""
        print(f"library: {len(app.library.capabilities)} capabilities{count}")
        for file, problem in left_out.items():
            print(f"  - {file}: {problem}")
        print(f"memory items: {checks['memory_items']}  conversations: {checks['conversations']}  jobs: {checks['jobs']}  tasks: {checks['tasks']}")
        docs = checks["documents"]
        print(f"documents: roots={docs['roots']} documents={docs['documents']} chunks={docs['chunks']} vectors={docs['vectors']}")
        print(f"audit chain: {'OK' if checks['audit_chain']['ok'] else 'FAILED'}")
        privacy = checks["privacy"]
        print(f"privacy: {'OK' if privacy['ok'] else 'FAILED'}")
        for error in privacy.get("errors", []):
            print(f"  - [{error['code']}] {error['message']}")
        print(f"other computers: {f'{app.remote.path} is ignored: {app.remote.problem}' if app.remote.problem else len(app.remote.hosts)}")
        print(f"local commands: {f'{app.local.path} is ignored: {app.local.problem}' if app.local.problem else len(app.local.commands)}")
        print(f"routines: {len(app.routines.routines)}" + (f" ({app.routines.path} is ignored: {app.routines.problem})" if app.routines.problem else ""))
        print(f"mcp servers: {checks['mcp']['servers']}" + (f", {checks['mcp']['problem']}" if checks["mcp"]["problem"] else ""))
        for name in ("web", "browser"):
            print(f"{name}: {checks[name]['mode']}" + (f", but {checks[name]['problem']}" if checks[name]["problem"] else ""))
        print(f"manifest: {manifest.status}")
        print("model roles:")
        for role, info in checks["providers"].items():
            state = "available" if info["available"] else "unavailable"
            print(f"  {role:10} {info['provider'] or '-':16} {state}: {info['detail']}")
        print("model packages:")
        if not checks["model_packages"]:
            print("  none configured")
        for name, package in checks["model_packages"].items():
            print(
                f"  {name:24} {package['status']:18} "
                f"license={package.get('license') or '-'} "
                f"digest={package.get('package_digest') or '-'}"
            )
            if package.get("error"):
                print(f"    {package['error']}")
        print("tools:")
        for name, present in checks["tools"].items():
            print(f"  {name}: {'yes' if present else 'no'}")
    return 0


def _cmd_diagnostics(app: SakuraApp, args) -> int:
    try:
        bundle = build_diagnostics(app)
        if args.out:
            receipt = write_diagnostics_bundle(app, bundle, args.out, force=args.force)
            if args.json:
                _emit_json(receipt)
            else:
                print(
                    f"Wrote diagnostics bundle to {receipt['path']} "
                    f"(mode {receipt['mode']}, sha256 {receipt['digest']}, {receipt['bytes']} bytes)"
                )
            return 0
        _emit_json(bundle)
        return 0
    except (DiagnosticsError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_eval(args) -> int:
    json_output = bool(getattr(args, "json", False))
    if args.list:
        report = run_evals(list_only=True)
        if json_output:
            _emit_json(report)
        else:
            for check in report["checks"]:
                print(f"{check['id']:36} {check['title']}")
        return 0

    def show(check: dict[str, Any]) -> None:
        if json_output:
            return
        print(f"{check['status'].upper():8} {check['id']:36} {check['title']} ({check['duration_ms']} ms)", flush=True)
        if check["detail"]:
            print(f"         {check['detail']}", flush=True)

    report = run_evals(args.category, strict=args.strict, on_result=show)
    if json_output:
        _emit_json(report)
    else:
        summary = report["summary"]
        note = " (strict: skipped checks count as failures)" if args.strict and summary["skipped"] else ""
        print(f"{summary['passed']} passed, {summary['failed']} failed, {summary['skipped']} skipped{note}")
    return 0 if report["ok"] else 1
