"""Optional versioned machine-profile reader (sakura.machine-profile v1).

The private dotfiles repository may optionally export this local JSON profile
(default: $XDG_CONFIG_HOME/sakura/machine-profile.json). Sakura never sources or
executes it, reads it as untrusted JSON data only, and starts/works when it is absent,
malformed, outdated or incompatible. It never reads age-encrypted files or secrets.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PROFILE_SCHEMA = "sakura.machine-profile"
PROFILE_VERSION = 1
MAX_MANIFEST_BYTES = 1024 * 1024
DEFAULT_MAX_AGE_DAYS = 30


@dataclass
class ManifestLoad:
    status: str  # ok | absent | invalid | outdated | incompatible
    path: str
    manifest: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)
    usable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "path": self.path,
            "manifest": self.manifest,
            "warnings": list(self.warnings),
            "usable": self.usable,
            "schema": PROFILE_SCHEMA,
            "schema_version": PROFILE_VERSION,
        }

    def commands(self) -> list[dict[str, Any]]:
        """Deterministic dotfiles commands declared in the explicit contract."""
        if not self.usable or not self.manifest:
            return []
        commands = self.manifest.get("commands")
        if not isinstance(commands, list):
            return []
        return [item for item in commands if isinstance(item, dict)]


def _check_for_secret_keys(data: Any, errors: list[str]) -> None:
    forbidden_keys = {
        "password",
        "passphrase",
        "secret",
        "token",
        "api_key",
        "apikey",
        "private_key",
        "credentials",
        "secrets",
    }
    allowed_contract_keys = {"secrets_omitted", "encrypted_files_indexed"}

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for key, value in obj.items():
                lowered_key = str(key).lower()
                if lowered_key in allowed_contract_keys:
                    continue
                if lowered_key in forbidden_keys or "secret" in lowered_key or "password" in lowered_key:
                    errors.append(f"profile contains forbidden secret-like field: {key}")
                else:
                    walk(value)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(data)


def _validate_profile_v1(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if data.get("schema") != PROFILE_SCHEMA:
        errors.append(f"schema must be {PROFILE_SCHEMA!r}, got {data.get('schema')!r}")
    version = data.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        errors.append("schema_version must be an integer")
    elif version < 1:
        errors.append("schema_version must be >= 1")
    elif version > PROFILE_VERSION:
        errors.append(
            f"unsupported machine-profile schema_version {version} (supported: {PROFILE_VERSION})"
        )
    required = (
        "schema",
        "schema_version",
        "producer",
        "machine",
        "hardware",
        "runtimes",
        "tooling",
        "commands",
        "gateway_namespaces",
        "inference",
        "policy",
    )
    for key in required:
        if key not in data:
            errors.append(f"missing required field: {key}")
    producer = data.get("producer")
    if isinstance(producer, dict):
        for key in ("tool", "version"):
            if not isinstance(producer.get(key), str) or not producer.get(key, "").strip():
                errors.append(f"producer.{key} must be a non-empty string")
    elif "producer" in data:
        errors.append("producer must be an object")
    machine = data.get("machine")
    if isinstance(machine, dict):
        if not isinstance(machine.get("hostname"), str) or not machine.get("hostname", "").strip():
            errors.append("machine.hostname must be a non-empty string")
        os_info = machine.get("os")
        if not isinstance(os_info, dict):
            errors.append("machine.os must be an object")
        else:
            for key in ("name", "version", "kernel", "arch"):
                if key in os_info and not isinstance(os_info.get(key), str):
                    errors.append(f"machine.os.{key} must be a string")
    elif "machine" in data:
        errors.append("machine must be an object")
    hardware = data.get("hardware")
    if isinstance(hardware, dict):
        for key in ("cpu", "memory", "gpus", "storage", "container_runtimes"):
            if key not in hardware:
                errors.append(f"hardware.{key} is required")
        if "memory" in hardware and not isinstance(hardware.get("memory"), dict):
            errors.append("hardware.memory must be an object")
        if "gpus" in hardware and not isinstance(hardware.get("gpus"), list):
            errors.append("hardware.gpus must be an array")
        if "storage" in hardware and not isinstance(hardware.get("storage"), list):
            errors.append("hardware.storage must be an array")
    elif "hardware" in data:
        errors.append("hardware must be an object")
    for key in ("producer", "runtimes", "tooling", "inference", "policy"):
        if key in data and not isinstance(data.get(key), dict):
            errors.append(f"{key} must be an object")
    for key in ("commands", "gateway_namespaces"):
        if key in data and not isinstance(data.get(key), list):
            errors.append(f"{key} must be an array")
    policy = data.get("policy")
    if isinstance(policy, dict):
        if policy.get("secrets_omitted") is not True:
            errors.append("policy.secrets_omitted must be true")
        if policy.get("encrypted_files_indexed") is not False:
            errors.append("policy.encrypted_files_indexed must be false")
        if "no_shell_sourcing" in policy and not isinstance(policy.get("no_shell_sourcing"), bool):
            errors.append("policy.no_shell_sourcing must be a boolean")
    inference = data.get("inference")
    if isinstance(inference, dict):
        if inference.get("cloud_fallback") is not False:
            errors.append("inference.cloud_fallback must be false")
        if inference.get("auto_download_on_shell_start") is not False:
            errors.append("inference.auto_download_on_shell_start must be false")
        for key in ("endpoints", "models"):
            if key in inference and not isinstance(inference.get(key), list):
                errors.append(f"inference.{key} must be an array")
        for key in ("roles", "resource_budget"):
            if key in inference and not isinstance(inference.get(key), dict):
                errors.append(f"inference.{key} must be an object")
    _check_for_secret_keys(data, errors)
    return errors


def validate_manifest(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["machine profile must be a JSON object"]
    if data.get("schema") != PROFILE_SCHEMA:
        return [f"schema must be {PROFILE_SCHEMA!r}, got {data.get('schema')!r}"]
    return _validate_profile_v1(data)


def load_manifest(
    path: Path | str,
    *,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    now: datetime | None = None,
) -> ManifestLoad:
    p = Path(path).expanduser()
    if p.suffix.lower() == ".age":
        return ManifestLoad(
            status="invalid",
            path=str(p),
            warnings=["refusing to read age-encrypted file as machine profile"],
        )
    if not p.exists():
        return ManifestLoad(status="absent", path=str(p), warnings=["machine profile not present"])
    try:
        if p.is_dir():
            return ManifestLoad(status="invalid", path=str(p), warnings=["profile path is a directory"])
        stat = p.stat()
        with p.open("rb") as fh:
            raw = fh.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES:
            return ManifestLoad(status="invalid", path=str(p), warnings=["profile file too large"])
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return ManifestLoad(status="invalid", path=str(p), warnings=[f"malformed machine profile: {exc}"])

    if not isinstance(data, dict):
        return ManifestLoad(status="invalid", path=str(p), warnings=["machine profile must be a JSON object"])

    version = data.get("schema_version")
    if data.get("schema") == PROFILE_SCHEMA and isinstance(version, int) and not isinstance(version, bool):
        if version != PROFILE_VERSION:
            return ManifestLoad(
                status="incompatible",
                path=str(p),
                manifest=data,
                warnings=[
                    f"machine-profile schema_version {version} is not supported (need {PROFILE_VERSION})"
                ],
            )
    elif data.get("schema") == PROFILE_SCHEMA and isinstance(version, str):
        return ManifestLoad(
            status="incompatible",
            path=str(p),
            manifest=data,
            warnings=[f"machine-profile schema_version {version} is not supported"],
        )

    errors = validate_manifest(data)
    if errors:
        return ManifestLoad(status="invalid", path=str(p), warnings=errors)

    now = now or datetime.now(timezone.utc)
    mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
    if now - mtime > timedelta(days=max(0, max_age_days)):
        return ManifestLoad(
            status="outdated",
            path=str(p),
            manifest=data,
            warnings=[f"profile file is older than {max_age_days} days; regenerate with dotfiles export"],
            usable=False,
        )
    return ManifestLoad(status="ok", path=str(p), manifest=data, warnings=[], usable=True)
