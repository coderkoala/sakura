"""Read-only privacy and encryption boundary status.

Summarizes owner-only storage modes, sensitive-data counts, egress modes/providers,
secret-store and encrypted-export boundaries, and approval/audit guardrails from local
configuration and records. No values, secrets or provider URLs are printed.
"""

from pathlib import Path
from typing import Any

from .plural import many
from . import secrets
from .capabilities import (
    SENSITIVE_CONFIG_DIRS,
    SENSITIVE_NAMES,
    SENSITIVE_PARTS,
    Capability,
    CapabilityContext,
    CapabilityError,
)
from .encryption import age_available, age_keygen_available
from .privacy import file_mode, is_owner_only, mode_string
from .verify import VerificationResult

BOUNDARIES = (
    "Local-only by default: cloud providers are used only when explicitly configured and selected.",
    "Web, browser and screen tools follow their modes and are off by default.",
    "Model tools are local-only by default; cloud models get no local capability tools.",
    "Secrets belong in the age-encrypted dotfiles store, never in sakura.db.",
    "Data export is plaintext only when asked; --encrypt writes an age-encrypted bundle with explicit recipients.",
    "Sensitive memories are hidden and excluded from default exports; sensitive paths are refused.",
    "Approvals are exact-argument, single-use and expire; every execution is hash-chain audited.",
)


def _path_item(label: str, path: str | Path, *, is_dir: bool) -> dict[str, Any]:
    target = Path(path)
    item: dict[str, Any] = {
        "label": label,
        "path": str(target),
        "kind": "directory" if is_dir else "file",
        "exists": target.exists(),
        "mode": None,
        "expected": "0700" if is_dir else "0600",
        "ok": True,
    }
    if target.exists():
        try:
            mode = file_mode(target)
            item["mode"] = mode_string(mode)
            item["ok"] = is_owner_only(mode)
        except OSError as exc:
            item["ok"] = False
            item["error"] = str(exc)
    return item


def collect_privacy_status(app: Any) -> dict[str, Any]:
    storage_items = [
        _path_item("config_dir", app.paths.config_dir, is_dir=True),
        _path_item("data_dir", app.paths.data_dir, is_dir=True),
        _path_item("config_file", app.paths.config_file, is_dir=False),
        _path_item("database", app.paths.db_path, is_dir=False),
    ]
    conn = app.db.conn
    secure_row = conn.execute("PRAGMA secure_delete").fetchone()
    secure_delete = bool(secure_row and int(secure_row[0]) == 1)
    memories_total = int(conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0])
    sensitive_memories = int(
        conn.execute("SELECT COUNT(*) FROM memories WHERE sensitivity = 'sensitive'").fetchone()[0]
    )
    conversation_messages = int(conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0])
    conversations = int(
        conn.execute("SELECT COUNT(DISTINCT conversation_id) FROM conversations").fetchone()[0]
    )

    try:
        secret_names = secrets.list_secrets()
        secrets_root = secrets.secrets_dir()
        secrets_store_present = (secrets_root / "recipients.txt").is_file()
    except OSError:
        secret_names = []
        secrets_store_present = False

    providers = [
        {
            "id": provider.id,
            "type": provider.type,
            "locality": provider.locality,
            "local": provider.is_local,
        }
        for provider in sorted(app.config.providers.values(), key=lambda item: item.id)
    ]
    capabilities = app.registry.list()
    local_only = [capability.id for capability in capabilities if capability.model_local_only]
    not_local_only = [capability.id for capability in capabilities if not capability.model_local_only]
    audit_chain = app.audit.verify_chain()
    shell_run = app.registry.get("shell.run") if app.registry.has("shell.run") else None

    return {
        "storage": {
            "owner_only_ok": all(item["ok"] for item in storage_items),
            "secure_delete": secure_delete,
            "items": storage_items,
        },
        "data": {
            "memories_total": memories_total,
            "sensitive_memories": sensitive_memories,
            "conversations": conversations,
            "conversation_messages": conversation_messages,
            "memory_default_ttl_days": int(app.config.memory_default_ttl_days),
            "conversation_retention_days": int(app.config.conversation_retention_days),
        },
        "secrets": {
            "age_available": age_available(),
            "age_keygen_available": age_keygen_available(),
            "store_present": secrets_store_present,
            "encrypted_items": len(secret_names),
        },
        "egress": {
            "web_mode": app.config.web_mode,
            "browser_mode": app.config.browser_mode,
            "screen_mode": app.config.screen_mode,
            "microphone": "on, for her name" if (Path(app.paths.systemd_user_dir) / "sakura-listen.service").exists() else "off",
            "providers": providers,
            "local_provider_ids": [item["id"] for item in providers if item["local"]],
            "cloud_provider_ids": [item["id"] for item in providers if not item["local"]],
            "model_local_only_capabilities": len(local_only),
            "not_model_local_only_capabilities": not_local_only,
        },
        "guardrails": {
            "exact_argument_approvals": True,
            "single_use_approvals": True,
            "approval_ttl_seconds": int(app.config.approval_ttl_seconds),
            "audit_chain_ok": bool(audit_chain.get("ok")),
            "audit_records": int(audit_chain.get("records", 0)),
            "shell_run_always_approval": bool(shell_run.always_approval) if shell_run is not None else None,
            "sensitive_path_parts": sorted(SENSITIVE_PARTS),
            "sensitive_path_names": sorted(SENSITIVE_NAMES),
            "sensitive_config_dirs": list(SENSITIVE_CONFIG_DIRS),
            "encrypted_export": {
                "available": age_available(),
                "format": "age",
                "requires_recipient": True,
                "requires_identity": True,
            },
        },
        "boundaries": list(BOUNDARIES),
    }


def privacy_lines(output: dict[str, Any]) -> list[str]:
    storage = output.get("storage") or {}
    modes = []
    for item in storage.get("items") or []:
        modes.append(f"{item['label']}={item['mode'] or 'missing'}")
    ok_text = "yes" if storage.get("owner_only_ok") else "NO"
    lines = [
        "Privacy and encryption boundaries (read-only)",
        f"Storage: {', '.join(modes)} — owner-only: {ok_text}; secure_delete={storage.get('secure_delete')}",
    ]
    data = output.get("data") or {}
    lines.append(
        f"Data: {data.get('memories_total', 0)} memories "
        f"({data.get('sensitive_memories', 0)} sensitive); "
        f"{many(data.get('conversations', 0), 'saved conversation')}, "
        f"{many(data.get('conversation_messages', 0), 'message')}; retention memory="
        f"{data.get('memory_default_ttl_days', 0)}d conversations="
        f"{data.get('conversation_retention_days', 0)}d"
    )
    secrets_info = output.get("secrets") or {}
    lines.append(
        f"Secrets: age-encrypted dotfiles store "
        f"{'present' if secrets_info.get('store_present') else 'not configured'}, "
        f"{many(secrets_info.get('encrypted_items', 0), 'encrypted item')}; "
        f"age {'available' if secrets_info.get('age_available') else 'missing'}"
    )
    egress = output.get("egress") or {}
    total_caps = (
        int(egress.get("model_local_only_capabilities", 0))
        + len(egress.get("not_model_local_only_capabilities") or [])
    )
    cloud = egress.get("cloud_provider_ids") or []
    lines.append(
        f"Egress: web={egress.get('web_mode')} browser={egress.get('browser_mode')} "
        f"screen={egress.get('screen_mode')}; microphone={egress.get('microphone')}; providers local="
        f"{len(egress.get('local_provider_ids') or [])} cloud={len(cloud)}"
        + (f" ({', '.join(cloud)})" if cloud else "")
        + f"; model-local-only capabilities {egress.get('model_local_only_capabilities', 0)}/{total_caps}"
    )
    guardrails = output.get("guardrails") or {}
    encrypted = guardrails.get("encrypted_export") or {}
    lines.append(
        f"Encrypted export: age {'available' if encrypted.get('available') else 'not installed'} "
        f"(format {encrypted.get('format', 'age')}; export requires --recipient, "
        "restore/verify require --identity)"
    )
    shell_approval = guardrails.get("shell_run_always_approval")
    shell_text = "not registered" if shell_approval is None else ("always approval" if shell_approval else "no")
    lines.append(
        f"Guardrails: exact-argument approvals={guardrails.get('exact_argument_approvals')}, "
        f"single-use={guardrails.get('single_use_approvals')}, "
        f"TTL={guardrails.get('approval_ttl_seconds')}s, "
        f"audit chain {'ok' if guardrails.get('audit_chain_ok') else 'FAILED'} "
        f"({guardrails.get('audit_records', 0)} records), shell.run={shell_text}"
    )
    boundaries = output.get("boundaries") or []
    if boundaries:
        lines.append("Boundaries:")
        for item in boundaries:
            lines.append(f"- {item}")
    return lines


def _app(ctx: CapabilityContext) -> Any:
    app = getattr(ctx, "app", None)
    if app is None:
        raise CapabilityError("application context is not available")
    return app


def _preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read local privacy, encryption, egress and guardrail boundaries"}


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        return collect_privacy_status(_app(ctx))
    except OSError as exc:
        raise CapabilityError(f"could not read privacy status: {exc}") from exc


def _verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    fresh = collect_privacy_status(_app(ctx))
    if fresh != output:
        return VerificationResult(False, "privacy status changed during verification", {})
    storage = fresh["storage"]
    data = fresh["data"]
    return VerificationResult(
        True,
        f"privacy status checked (owner-only {'ok' if storage['owner_only_ok'] else 'FAILED'}, "
        f"{data['memories_total']} memories, {data['sensitive_memories']} sensitive)",
        {
            "owner_only_ok": storage["owner_only_ok"],
            "sensitive_memories": data["sensitive_memories"],
            "age_available": fresh["guardrails"]["encrypted_export"]["available"],
        },
    )


def _answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return privacy_lines(output)


def privacy_capabilities() -> list[Capability]:
    return [
        Capability(
            id="privacy.status",
            description="Show local privacy and encryption boundaries: storage modes, sensitive data, egress, secrets and encrypted exports.",
            args={},
            risk=frozenset({"read"}),
            permission="read local storage modes, counts, config modes and guardrails",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_preview,
            run_fn=_run,
            verify_fn=_verify,
            timeout_s=15.0,
            on_shelf=True,
            examples=(
                ("privacy status", {}),
                ("privacy boundaries", {}),
                ("what are my privacy boundaries", {}),
                ("what can leave my computer", {}),
                ("is my data private", {}),
                ("show privacy settings", {}),
            ),
            phrases=("privacy boundaries", "privacy status", "encryption boundaries", "egress"),
            answer_fn=_answer,
        )
    ]
