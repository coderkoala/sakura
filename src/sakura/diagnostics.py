"""Redacted local diagnostics bundle (`sakura diagnostics`).

Only allowlisted metadata is copied into the bundle: host summaries, config-safe model
settings, cached verification/health state, counts and tool availability. User content
(memories, conversations, documents, prompts, logs, audit args/previews) is never read
into the bundle, and no network or systemctl probes are made. A recursive redaction pass
is still applied to every emitted string, with only category counts recorded.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import stat
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import PRODUCT_NAME, __version__
from .app import SakuraApp
from .config import Config, is_loopback_url
from .privacy import file_mode, mode_string, write_private_json
from .system import collect_status

DIAGNOSTICS_SCHEMA = "sakura.diagnostics/v1"


class DiagnosticsError(RuntimeError):
    pass


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def diagnostics_digest(bundle: dict[str, Any]) -> str:
    body = {key: value for key, value in bundle.items() if key != "integrity"}
    return hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()


def verify_diagnostics_bundle(bundle: Any) -> dict[str, Any]:
    if not isinstance(bundle, dict):
        return {"ok": False, "error": "bundle is not an object"}
    if bundle.get("schema_version") != DIAGNOSTICS_SCHEMA:
        return {
            "ok": False,
            "error": f"unsupported diagnostics schema: {bundle.get('schema_version')!r}",
        }
    integrity = bundle.get("integrity")
    if (
        not isinstance(integrity, dict)
        or integrity.get("algorithm") != "sha256"
        or not isinstance(integrity.get("digest"), str)
    ):
        return {"ok": False, "error": "diagnostics bundle has no SHA-256 integrity digest"}
    expected = diagnostics_digest(bundle)
    return {
        "ok": expected == integrity["digest"].lower(),
        "expected": expected,
        "stored": integrity["digest"],
    }


# ---------------------------------------------------------------------------
# redaction


_SECRET_KEY_VALUE = re.compile(
    r"(?i)(?<![A-Za-z0-9])((?:[A-Za-z0-9]+[_-])*(?:api[_-]?key|auth(?:orization)?|token|secret|password|passwd))"
    r"[\"']?\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-=]+")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)
_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|"
    r"AKIA[0-9A-Z]{16}|AGE-SECRET-KEY-1[0-9A-Z]{20,}|age1[0-9a-z]{20,})(?![A-Za-z0-9])"
)
_EMAIL = re.compile(r"(?i)\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_URL = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)
_ABS_PATH = re.compile(
    r"(?<![A-Za-z0-9._-])/(?:[A-Za-z0-9._+-]+/)+[A-Za-z0-9._+-]*"
)


def _add_count(counts: dict[str, int], category: str, amount: int = 1) -> None:
    if amount:
        counts[category] = counts.get(category, 0) + int(amount)


def _boundary_pattern(value: str, *, domain_suffix: bool = False) -> re.Pattern[str]:
    after = r"(?![A-Za-z0-9_-])" if domain_suffix else r"(?![A-Za-z0-9_.-])"
    return re.compile(r"(?<![A-Za-z0-9_.-])" + re.escape(value) + after)


def _redact_string(
    text: str,
    *,
    paths: list[tuple[str, str]],
    usernames: list[re.Pattern[str]],
    hostnames: list[re.Pattern[str]],
    counts: dict[str, int],
) -> str:
    result = text
    for raw, placeholder in paths:
        # The boundary keeps /home/al from matching inside /home/alice.
        result, count = re.subn(
            re.escape(raw) + r"(?![A-Za-z0-9_-])", lambda _match: placeholder, result
        )
        _add_count(counts, "path", count)
    tilde_home = re.compile(r"(?<![A-Za-z0-9_])~/")
    result, count = tilde_home.subn("$HOME/", result)
    _add_count(counts, "path", count)
    for pattern in usernames:
        result, count = pattern.subn("<user>", result)
        _add_count(counts, "username", count)
    for pattern in hostnames:
        result, count = pattern.subn("<hostname>", result)
        _add_count(counts, "hostname", count)
    result, count = _PRIVATE_KEY.subn("<redacted-private-key>", result)
    _add_count(counts, "private_key", count)
    result, count = _BEARER.subn("Bearer <redacted-token>", result)
    _add_count(counts, "token", count)
    result, count = _SECRET_KEY_VALUE.subn(
        lambda match: f"{match.group(1)}=<redacted-secret>", result
    )
    _add_count(counts, "secret", count)
    result, count = _TOKEN.subn("<redacted-token>", result)
    _add_count(counts, "token", count)
    result, count = _URL.subn("<redacted-url>", result)
    _add_count(counts, "url", count)
    result, count = _EMAIL.subn("<redacted-email>", result)
    _add_count(counts, "email", count)
    result, count = _ABS_PATH.subn("<path>", result)
    _add_count(counts, "path", count)
    return result


def redact_data(
    value: Any,
    *,
    paths: list[tuple[str, str]] | None = None,
    usernames: list[str] | None = None,
    hostnames: list[str] | None = None,
) -> tuple[Any, dict[str, int]]:
    """Recursively redact strings and return (redacted_value, category_counts)."""
    normalized_paths = sorted(
        {
            (str(raw), str(placeholder))
            for raw, placeholder in (paths or [])
            if len(str(raw)) > 1 and str(raw) != str(placeholder)
        },
        key=lambda item: len(item[0]),
        reverse=True,
    )
    user_patterns = [
        _boundary_pattern(name)
        for name in dict.fromkeys(str(item) for item in (usernames or []) if len(str(item)) >= 3)
    ]
    host_patterns = [
        _boundary_pattern(name, domain_suffix=True)
        for name in dict.fromkeys(
            str(item) for item in (hostnames or []) if len(str(item)) >= 3
        )
    ]
    counts: dict[str, int] = {}

    def walk(item: Any) -> Any:
        if isinstance(item, str):
            return _redact_string(
                item,
                paths=normalized_paths,
                usernames=user_patterns,
                hostnames=host_patterns,
                counts=counts,
            )
        if isinstance(item, list):
            return [walk(value) for value in item]
        if isinstance(item, tuple):
            return [walk(value) for value in item]
        if isinstance(item, dict):
            output: dict[Any, Any] = {}
            for key, child in item.items():
                # Plain identifiers are schema keys: a user called "disk" must not rename them.
                if isinstance(key, str) and not re.fullmatch(r"[A-Za-z0-9_]+", key):
                    base = key = walk(key)
                    number = 2
                    while key in output:
                        key = f"{base}#{number}"
                        number += 1
                output[key] = walk(child)
            return output
        return item

    redacted = walk(value)
    return redacted, {key: value for key, value in sorted(counts.items()) if value}


def _redaction_roots(app: SakuraApp) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    path_map: dict[str, str] = {}

    def add(path: Path | str | None, placeholder: str) -> None:
        if path is None:
            return
        raw = str(path)
        if not raw or raw == "/":
            return
        path_map.setdefault(raw, placeholder)
        try:
            resolved = str(Path(raw).expanduser().resolve(strict=False))
        except OSError:
            resolved = raw
        if resolved and resolved != "/":
            path_map.setdefault(resolved, placeholder)

    add(app.paths.config_dir, "$SAKURA_CONFIG_DIR")
    add(app.paths.data_dir, "$SAKURA_DATA_DIR")
    add(app.paths.config_file, "$SAKURA_CONFIG")
    add(app.paths.db_path, "$SAKURA_DB")
    add(app.paths.manifest_path, "$SAKURA_MANIFEST")
    add(app.paths.systemd_user_dir, "$SAKURA_SYSTEMD_DIR")
    add(app.paths.repo_root, "$SAKURA_REPO")
    try:
        add(Path.home(), "$HOME")
    except Exception:
        pass
    try:
        add(Path.cwd(), "$CWD")
    except OSError:
        pass
    usernames = []
    for candidate in (getpass.getuser(), os.environ.get("USER"), os.environ.get("LOGNAME")):
        if candidate and len(candidate) >= 3:
            usernames.append(candidate)
    hostnames = [socket.gethostname()]
    return list(path_map.items()), usernames, hostnames


# ---------------------------------------------------------------------------
# curated bundle construction


def _provider_summary(pid: str, provider: Any) -> dict[str, Any]:
    parsed = urlparse(provider.base_url)
    try:
        port = parsed.port
    except ValueError:
        port = None
    return {
        "id": pid,
        "type": provider.type,
        "locality": provider.locality,
        "loopback_url": is_loopback_url(provider.base_url),
        "scheme": parsed.scheme,
        "port": port,
        "timeout_s": provider.timeout_s,
        "binary_configured": bool(provider.binary),
        "model_path_configured": bool(provider.model_path),
        "api_key_env_configured": bool(provider.api_key_env),
        "extra_body_key_count": len(provider.extra_body),
    }


def _catalog_summary(entry: Any) -> dict[str, Any]:
    return {
        "name": entry.name,
        "provider": entry.provider,
        "model": entry.model,
        "revision": entry.revision,
        "context_length": entry.context_length,
        "context_extended": entry.context_extended,
        "quantization": entry.quantization,
        "license": entry.license,
        "model_path_configured": bool(entry.model_path),
        "package_files": [
            {
                "role": item.role,
                "sha256": item.sha256,
                "size_bytes": item.size_bytes,
            }
            for item in entry.package_files
        ],
    }


def _config_summary(config: Config) -> dict[str, Any]:
    return {
        "models": {
            "default_role": config.default_role,
            "context_mode": config.context_mode,
            "inference_profile": config.inference_profile,
            "providers": [
                _provider_summary(pid, provider)
                for pid, provider in sorted(config.providers.items())
            ],
            "catalog": [
                _catalog_summary(entry)
                for _, entry in sorted(config.catalog.items())
            ],
            "roles": dict(sorted(config.roles.items())),
        },
        "planner": {
            "max_steps": config.planner_max_steps,
            "max_tool_output_chars": config.max_tool_output_chars,
            "ask_timeout_s": config.ask_timeout_s,
        },
        "jobs": {
            "poll_interval": config.job_poll_interval,
            "default_timeout_s": config.job_default_timeout_s,
        },
        "privacy": {
            "memory_default_ttl_days": config.memory_default_ttl_days,
            "conversation_retention_days": config.conversation_retention_days,
        },
        "gateway": {
            "page_lines": config.gateway_page_lines,
            "preload_model": config.gateway_preload_model,
            "style": config.gateway_style,
            "width": config.gateway_width,
        },
        "session_defaults": dict(sorted(config.session_defaults.items())),
    }


def _host_summary() -> dict[str, Any]:
    raw = collect_status(include_gpu=True)
    return {
        "platform": raw.get("platform"),
        "architecture": platform.machine(),
        "kernel": raw.get("kernel"),
        "python": raw.get("python"),
        "cpu_count": raw.get("cpu_count"),
        "load_average": raw.get("load_average"),
        "uptime_seconds": raw.get("uptime_seconds"),
        "memory": raw.get("memory"),
        "disk": raw.get("disk"),
        "gpus": raw.get("gpus") or [],
    }


def _storage_summary(report: dict[str, Any]) -> dict[str, Any]:
    checks = report.get("checks") or {}
    paths = {}
    for label, item in (checks.get("paths") or {}).get("items", {}).items():
        paths[label] = {
            "kind": item.get("kind"),
            "exists": item.get("exists"),
            "mode": item.get("mode"),
            "expected": item.get("expected"),
            "ok": item.get("ok"),
        }
    return {
        "ok": report.get("ok"),
        "checks": {
            "paths": {"ok": (checks.get("paths") or {}).get("ok"), "items": paths},
            "database": checks.get("database"),
            "fts": checks.get("fts"),
            "audit_chain": checks.get("audit_chain"),
        },
        "errors": report.get("errors") or [],
        "warnings": report.get("warnings") or [],
        "summary": report.get("summary") or {},
    }


def _documents_summary(status: dict[str, Any]) -> dict[str, Any]:
    embeddings = status.get("embeddings") or {}
    return {
        "roots": len(status.get("roots") or []),
        "documents": status.get("documents"),
        "chunks": status.get("chunks"),
        "vectors": status.get("vectors"),
        "fts_rows": status.get("fts_rows"),
        "embeddings": {
            "configured": bool(embeddings.get("configured")),
            "model": embeddings.get("model"),
            "provider_id": embeddings.get("provider_id"),
            "local_only": embeddings.get("local_only"),
            "vector_models": embeddings.get("vector_models") or {},
            "detail": embeddings.get("detail") or "",
        },
    }


def _package_summary(raw: dict[str, Any]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for name, item in sorted(raw.items()):
        output[name] = {
            "catalog_entry": item.get("catalog_entry"),
            "model": item.get("model"),
            "status": item.get("status"),
            "ok": item.get("ok"),
            "verified": item.get("verified"),
            "metadata_complete": item.get("metadata_complete"),
            "missing_metadata": item.get("missing_metadata") or [],
            "license": item.get("license"),
            "package_digest": item.get("package_digest"),
            "verified_at": item.get("verified_at"),
            "checked_at": item.get("checked_at"),
            "error": item.get("error"),
            "expected_files": [
                {
                    "path": Path(str(file.get("path") or "")).name,
                    "role": file.get("role"),
                    "sha256": file.get("sha256"),
                    "size_bytes": file.get("size_bytes"),
                }
                for file in item.get("expected_files") or []
            ],
            "files": [
                {
                    "path": Path(str(file.get("path") or "")).name,
                    "role": file.get("role"),
                    "sha256": file.get("sha256"),
                    "size_bytes": file.get("size_bytes"),
                    "expected_sha256": file.get("expected_sha256"),
                    "expected_size_bytes": file.get("expected_size_bytes"),
                    "ok": file.get("ok"),
                    "error": file.get("error"),
                }
                for file in item.get("files") or []
            ],
        }
    return output


def _role_summaries(app: SakuraApp) -> list[dict[str, Any]]:
    output = []
    for status in app.models.status(probe=False):
        output.append(
            {
                "role": status.role,
                "catalog_entry": status.catalog_entry,
                "model": status.model,
                "revision": status.revision,
                "provider_id": status.provider_id,
                "provider_type": status.provider_type,
                "locality": status.locality,
                "context_length": status.context_length,
                "context_extended": status.context_extended,
                "quantization": status.quantization,
                "probe": "not_probed",
            }
        )
    return output


def _tools_summary(app: SakuraApp) -> dict[str, bool]:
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
    return {
        "systemctl": shutil.which("systemctl") is not None,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
        "git": shutil.which("git") is not None,
        "atuin": shutil.which("atuin") is not None,
        "ble_sh": shutil.which("ble.sh") is not None,
        "llama_server": any(binary_present(binary) for binary in llama_binaries),
    }


def build_diagnostics(app: SakuraApp, *, generated_at: str | None = None) -> dict[str, Any]:
    """Build and self-sign a redacted diagnostics bundle from allowlisted metadata only."""
    from .db import utc_now

    storage_raw = app.data.verify_live()
    manifest = app.manifest()
    database_counts = {
        "jobs": int(app.db.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]),
        "tasks": int(app.db.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]),
        "sessions": int(app.db.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]),
        "audit_records": int(
            app.db.conn.execute("SELECT COUNT(*) FROM execution_records").fetchone()[0]
        ),
        "approvals": int(app.db.conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]),
        "model_calls": int(
            app.db.conn.execute("SELECT COUNT(*) FROM model_calls").fetchone()[0]
        ),
    }
    raw: dict[str, Any] = {
        "schema_version": DIAGNOSTICS_SCHEMA,
        "generated_at": generated_at or utc_now(),
        "application": {
            "name": PRODUCT_NAME,
            "version": __version__,
            "python": platform.python_version(),
        },
        "host": _host_summary(),
        "config": _config_summary(app.config),
        "model_roles": _role_summaries(app),
        "model_packages": _package_summary(app.model_packages.summary()),
        "capabilities": {
            "count": len(app.registry.list()),
            "ids": sorted(cap.id for cap in app.registry.list()),
        },
        "storage": _storage_summary(storage_raw),
        "documents": _documents_summary(app.documents.status()),
        "audit_chain": app.audit.verify_chain(),
        "manifest": {
            "status": manifest.status,
            "usable": manifest.usable,
            "warnings": list(manifest.warnings),
        },
        "database_counts": database_counts,
        "tools": _tools_summary(app),
    }
    paths, usernames, hostnames = _redaction_roots(app)
    redacted, counts = redact_data(
        raw, paths=paths, usernames=usernames, hostnames=hostnames
    )
    bundle = dict(redacted)
    bundle["redactions"] = {
        "applied": bool(counts),
        "categories": counts,
    }
    bundle["integrity"] = {
        "algorithm": "sha256",
        "digest": diagnostics_digest(bundle),
    }
    return bundle


# ---------------------------------------------------------------------------
# private file output


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _prepare_output_parent(app: SakuraApp, parent: Path) -> None:
    resolved = parent.expanduser().resolve(strict=False)
    if resolved.exists() and not resolved.is_dir():
        raise DiagnosticsError(f"output parent is not a directory: {resolved}")
    missing: list[Path] = []
    current = resolved
    while not current.exists() and current != current.parent:
        missing.append(current)
        current = current.parent
    if current.exists() and not current.is_dir():
        raise DiagnosticsError(f"output parent is not a directory: {current}")
    try:
        for directory in reversed(missing):
            directory.mkdir(mode=0o700)
            os.chmod(directory, 0o700)
    except OSError as exc:
        raise DiagnosticsError(f"could not create output directory {parent}: {exc}") from exc
    owned_roots = [app.paths.config_dir.resolve(strict=False), app.paths.data_dir.resolve(strict=False)]
    if any(_is_within(resolved, owned) for owned in owned_roots):
        try:
            os.chmod(resolved, 0o700)
        except OSError:
            pass


def write_diagnostics_bundle(
    app: SakuraApp,
    bundle: dict[str, Any],
    path: str | Path,
    *,
    force: bool = False,
) -> dict[str, Any]:
    target = Path(path).expanduser()
    if target.exists() or target.is_symlink():
        if target.is_dir():
            raise DiagnosticsError(f"output path is a directory: {target}")
        if not force:
            raise DiagnosticsError(
                f"output file already exists: {target} (use --force to overwrite)"
            )
    _prepare_output_parent(app, target.parent)
    try:
        written = write_private_json(target, bundle)
        mode = stat.S_IMODE(written.stat().st_mode)
    except OSError as exc:
        raise DiagnosticsError(f"could not write diagnostics bundle {target}: {exc}") from exc
    text = json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
    return {
        "ok": True,
        "path": str(written),
        "mode": mode_string(file_mode(written)) if mode else "0600",
        "schema_version": bundle["schema_version"],
        "digest": bundle["integrity"]["digest"],
        "bytes": len(text.encode("utf-8")),
    }
