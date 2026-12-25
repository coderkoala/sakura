"""CLI model and model-service commands."""

import argparse
import json
import shlex
import sys
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .config import ROLE_NAMES
from .model_packages import ModelPackageError
from .service import ModelServiceError
from .profiles import PROFILES, get_profile
from .providers import LlamaCppProvider
from .cli_common import _emit_json


def _service_status_lines(payload: dict[str, Any]) -> list[str]:
    if payload.get("installed"):
        match = "matches config" if payload.get("unit_matches_config") else "differs from config"
        lines = [
            f"unit: {payload['unit_name']} at {payload['unit_path']} (installed, {match})"
        ]
    else:
        lines = [f"unit: {payload['unit_name']} at {payload['unit_path']} (not installed)"]
    package = payload.get("package_verification")
    if isinstance(package, dict):
        lines.append(
            "package verification: "
            f"{package.get('status')} license={package.get('license') or '-'} "
            f"digest={package.get('package_digest') or '-'}"
        )
    lines.extend(
        [
            f"role: {payload['role']} provider={payload['provider_id']} model={payload['model']}",
            f"alias: {payload['alias']}",
            f"profile: {payload['profile']} context={payload['context_length']} port={payload['port']}",
            f"binary: {payload['binary']}",
            f"model path: {payload['model_path']} ({'exists' if payload.get('model_exists') else 'missing'})",
        ]
    )
    systemd = payload.get("systemd") or {}
    if systemd.get("available"):
        lines.append(
            "systemd: "
            f"load={systemd.get('load_state') or '-'} "
            f"active={systemd.get('active_state') or '-'} "
            f"substate={systemd.get('sub_state') or '-'} "
            f"enabled={'yes' if systemd.get('enabled') else 'no'} "
            f"file_state={systemd.get('unit_file_state') or '-'}"
        )
    else:
        lines.append(f"systemd: unavailable ({systemd.get('error') or 'unknown error'})")
    health = payload.get("health") or {}
    endpoint = health.get("endpoint_url") or payload.get("endpoint_url")
    if health.get("probed"):
        if health.get("ok"):
            present = health.get("model_present")
            present_text = "unknown" if present is None else ("yes" if present else "no")
            lines.append(
                f"endpoint: {endpoint} reachable (model_present={present_text})"
            )
        else:
            lines.append(f"endpoint: {endpoint} unavailable ({health.get('detail')})")
    else:
        lines.append(f"endpoint: {endpoint} (probe disabled)")
    return lines


def _cmd_models_service(app: SakuraApp, args) -> int:
    action = args.service_command
    spec_kwargs = {
        "profile": getattr(args, "profile", None),
        "model_path": getattr(args, "model_path", None),
        "alias": getattr(args, "alias", None),
        "port": getattr(args, "port", None),
        "extended_context": bool(getattr(args, "extended_context", False)),
    }
    role = getattr(args, "role", None) or "primary"
    try:
        if action == "render":
            result = app.model_service.render(
                role,
                allow_missing_model=bool(getattr(args, "allow_missing_model", False)),
                **spec_kwargs,
            )
            if args.json:
                _emit_json(result)
            else:
                sys.stdout.write(result["unit"])
            return 0
        if action == "install":
            target = Path(args.dir).expanduser() if getattr(args, "dir", None) else None
            result = app.model_service.install(
                role,
                directory=target,
                dry_run=bool(getattr(args, "dry_run", False)),
                force=bool(getattr(args, "force", False)),
                allow_missing_model=bool(getattr(args, "allow_missing_model", False)),
                **spec_kwargs,
            )
            if args.json:
                _emit_json(result)
            else:
                if result["dry_run"]:
                    if not result["existing"]:
                        state = "Would install"
                    else:
                        state = "Would update" if result["changed"] else "Already up to date"
                elif result["written"]:
                    state = "Installed"
                elif result["unchanged"]:
                    state = "Already up to date"
                else:
                    state = "Not written"
                print(f"{state}: {result['unit_path']}")
                print(f"digest: {result['digest']}")
                for step in result.get("next_steps", []):
                    print(f"  next: {step}")
            return 0
        if action == "status":
            result = app.model_service.status(
                role,
                probe=not bool(getattr(args, "no_probe", False)),
                **spec_kwargs,
            )
            if args.json:
                _emit_json(result)
            else:
                for line in _service_status_lines(result):
                    print(line)
            return 0

        lifecycle = getattr(app.model_service, action)
        result = lifecycle(dry_run=bool(getattr(args, "dry_run", False)))
        if args.json:
            _emit_json(result)
        else:
            state = "dry-run" if result["dry_run"] else ("ok" if result["ok"] else "failed")
            print(f"{action}: {state} ({result['unit_name']})")
            for command in result.get("commands", []):
                print(f"  command: {shlex.join(command)}")
            for path in result.get("planned_removals", []):
                if result.get("removed"):
                    note = "removed"
                elif result["dry_run"]:
                    note = "planned removal"
                else:
                    note = "not removed"
                print(f"  remove: {path} ({note})")
            for record in result.get("results", []):
                if record.get("stdout"):
                    print(f"  stdout: {record['stdout']}")
                if record.get("stderr"):
                    print(f"  stderr: {record['stderr']}")
            if result.get("error"):
                print(f"error: {result['error']}", file=sys.stderr)
        return 0 if result["ok"] else 1
    except ModelServiceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _package_verify_lines(result: dict[str, Any]) -> list[str]:
    role = result.get("role")
    label = result.get("catalog_entry") or "-"
    if role:
        label = f"{label} (role={role})"
    if not result.get("applicable"):
        return [f"model package: {label} — not applicable (no local package)"]
    lines = [
        f"model package: {label} model={result.get('model') or '-'}",
        f"status: {result.get('status')} ok={'yes' if result.get('ok') else 'no'}",
        f"license: {result.get('license') or '-'}",
        f"package digest: {result.get('package_digest') or '-'}",
        f"model path: {result.get('model_path') or '-'}",
    ]
    if result.get("verified_at"):
        lines.append(f"verified at: {result['verified_at']}")
    if result.get("error"):
        lines.append(f"error: {result['error']}")
    files = result.get("files") or result.get("expected_files") or []
    for item in files:
        expected_sha = item.get("expected_sha256") or item.get("sha256") or "-"
        actual_sha = item.get("sha256") if "expected_sha256" in item else None
        expected_size = item.get("expected_size_bytes", item.get("size_bytes"))
        actual_size = item.get("size_bytes") if "expected_sha256" in item else None
        detail = f"  {item.get('path')} [{item.get('role', 'model')}]"
        if "ok" in item:
            detail += f" ok={'yes' if item.get('ok') else 'no'}"
        if actual_size is not None:
            detail += f" size={actual_size}/{expected_size}"
        if expected_sha != "-":
            detail += f" sha256={expected_sha}"
            if actual_sha and actual_sha != expected_sha:
                detail += f" actual={actual_sha}"
        if item.get("error"):
            detail += f" error={item['error']}"
        lines.append(detail)
    return lines


def _cmd_models_verify(app: SakuraApp, args) -> int:
    try:
        if args.all:
            if args.role:
                print("error: --all cannot be combined with a role", file=sys.stderr)
                return 1
            results = app.model_packages.verify_all()
            payload = {
                "ok": all(item.get("ok") for item in results),
                "packages": results,
            }
            if args.json:
                _emit_json(payload)
            else:
                for item in results:
                    for line in _package_verify_lines(item):
                        print(line)
                if not results:
                    print("No local model packages configured.")
            return 0 if payload["ok"] else 1
        role = args.role or app.config.default_role
        result = app.model_packages.verify_role(role)
        if args.json:
            _emit_json(result)
        else:
            for line in _package_verify_lines(result):
                print(line)
        return 0 if result.get("ok") else 1
    except ModelPackageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_models(app: SakuraApp, args) -> int:
    sub = getattr(args, "models_command", None) or "status"
    if sub == "service":
        return _cmd_models_service(app, args)
    if sub == "verify":
        return _cmd_models_verify(app, args)
    if sub == "endpoint":
        role = args.role
        try:
            resolved = app.models.resolve(role)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        payload = {
            "role": role,
            "model": resolved.entry.model,
            "revision": resolved.entry.revision,
            "provider_id": resolved.provider_config.id,
            "provider_type": resolved.provider_config.type,
            "locality": resolved.provider_config.locality,
            "base_url": resolved.provider_config.base_url,
            "api_style": "openai-compatible",
            "context_length": resolved.entry.context_length,
            "context_extended": resolved.entry.context_extended,
            "context_mode": app.config.context_mode,
            "effective_context_length": app.config.role_context_length(role),
            "note": "Aider/other OpenAI-compatible clients can use base_url + model; no Pi dependency",
            "package_verification": app.model_packages.inspect_role(role),
        }
        if args.json:
            _emit_json(payload)
        else:
            print(f"role: {payload['role']}")
            print(f"model: {payload['model']}")
            print(f"provider: {payload['provider_id']} ({payload['provider_type']}, {payload['locality']})")
            print(f"openai-compatible base URL: {payload['base_url']}")
            print(f"context: {payload['context_length']} (explicit extended mode: {payload['context_extended']})")
        return 0
    if sub == "profiles":
        profiles = []
        for name in sorted(PROFILES):
            item = PROFILES[name].to_dict()
            item["default"] = name == app.config.inference_profile
            profiles.append(item)
        if args.json:
            _emit_json({"default_profile": app.config.inference_profile, "profiles": profiles})
        else:
            for item in profiles:
                marker = "*" if item["default"] else " "
                print(f"{marker} {item['name']:18} {item['description']}")
        return 0
    if sub == "launch-command":
        role = args.role
        try:
            resolved = app.models.resolve(role)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if not isinstance(resolved.provider, LlamaCppProvider):
            print(
                f"error: role {role!r} uses provider {resolved.provider_config.id!r} "
                f"({resolved.provider_config.type}); launch-command is for type='llama_cpp' providers",
                file=sys.stderr,
            )
            return 1
        model_path = (
            args.model_path
            or resolved.entry.model_path
            or resolved.provider_config.model_path
        )
        if not model_path:
            print(
                "error: no model_path configured for provider and --model-path not supplied",
                file=sys.stderr,
            )
            return 1
        profile_name = args.profile or app.config.inference_profile
        try:
            profile = get_profile(profile_name)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        context_length = profile.context_length
        if args.extended_context:
            context_length = app.config.role_model(role).context_extended
        elif args.profile is None:
            context_length = app.config.role_context_length(role)
        argv = resolved.provider.launch_command(
            model_path,
            port=args.port,
            profile=profile,
            context_length=context_length,
            model_alias=args.alias or resolved.entry.model,
        )
        payload = {
            "role": role,
            "provider_id": resolved.provider_config.id,
            "model": resolved.entry.model,
            "alias": args.alias or resolved.entry.model,
            "profile": profile.name,
            "model_path": str(Path(model_path).expanduser()),
            "base_url": resolved.provider_config.base_url,
            "context_length": context_length,
            "argv": argv,
            "command": " ".join(shlex.quote(part) for part in argv),
            "package_verification": app.model_packages.inspect_role(role),
        }
        if args.json:
            _emit_json(payload)
        else:
            print(payload["command"])
        return 0
    if sub == "show":
        role = args.role
        try:
            status = app.models.active_status(role=role, probe=not args.no_probe)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        payload = status.to_dict()
        payload["package_verification"] = app.model_packages.inspect_role(role)
        if args.json:
            _emit_json(payload)
        else:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    statuses = app.models.status(probe=not args.no_probe)
    rows = [
        {**status.to_dict(), "package_verification": app.model_packages.inspect_role(status.role)}
        for status in statuses
    ]
    if args.json:
        _emit_json(rows)
    else:
        for row in rows:
            marker = "*" if row["role"] == app.config.default_role else " "
            state = "available" if row["available"] else "unavailable"
            package = row.get("package_verification") or {}
            package_text = f" package={package.get('status')}" if package.get("applicable") else ""
            print(
                f"{marker} {row['role']:10} {row['model'] or '-':58} provider={row['provider_id'] or '-'} "
                f"locality={row['locality'] or '-'} {state}: {row['detail']}{package_text}"
            )
    return 0


def _add_service_spec_args(sp: argparse.ArgumentParser, *, allow_missing_model: bool = False) -> None:
    sp.add_argument("role", nargs="?", choices=list(ROLE_NAMES), default="primary")
    sp.add_argument("--profile", help="named inference profile (see `sakura models profiles`)")
    sp.add_argument("--model-path")
    sp.add_argument("--alias")
    sp.add_argument("--port", type=int)
    sp.add_argument("--extended-context", action="store_true")
    if allow_missing_model:
        sp.add_argument(
            "--allow-missing-model",
            action="store_true",
            help="render/install even when the configured model file is missing",
        )
