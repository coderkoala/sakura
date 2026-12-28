"""User-level systemd management for the direct llama.cpp server.

This module only renders/installs a fixed-name user unit and invokes fixed-argv
`systemctl --user` commands. It never downloads models/binaries, never writes root
units, and never changes Sakura's authoritative model-role configuration.
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

from .config import Config, ProviderConfig, is_loopback_url
from .model_packages import ModelPackageVerificationError
from .models import ModelRegistry
from .proc import run_process
from .profiles import get_profile
from .providers import LlamaCppProvider, ProviderError

UNIT_NAME = "sakura-llama-server.service"
SYSTEMCTL_TIMEOUT_S = 30.0


class ModelServiceError(RuntimeError):
    pass


def _systemd_quote(value: str) -> str:
    """Quote one ExecStart token for systemd unit syntax."""
    if re.fullmatch(r"[A-Za-z0-9_@+=:,./-]+", value):
        return value.replace("%", "%%")
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("%", "%%")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _resolve_binary(raw: str | None) -> Path:
    value = (raw or "").strip()
    if not value:
        raise ModelServiceError("no llama.cpp binary configured for provider")
    expanded = Path(value).expanduser()
    if expanded.is_absolute() or os.sep in value or (os.altsep and os.altsep in value):
        candidate = expanded.resolve(strict=False)
        if not candidate.exists():
            raise ModelServiceError(f"llama.cpp binary not found: {candidate}")
    else:
        found = shutil.which(value)
        if not found:
            raise ModelServiceError(
                f"llama.cpp binary not found in PATH: {value!r}; configure an absolute binary path"
            )
        candidate = Path(found).resolve(strict=False)
    if not candidate.is_file():
        raise ModelServiceError(f"llama.cpp binary is not a file: {candidate}")
    if not os.access(candidate, os.X_OK):
        raise ModelServiceError(f"llama.cpp binary is not executable: {candidate}")
    return candidate


def _resolve_model_path(raw: str | None, *, allow_missing: bool) -> tuple[Path, bool]:
    value = (raw or "").strip()
    if not value:
        raise ModelServiceError(
            "no model_path configured for provider; pass --model-path or set catalog model_path"
        )
    path = Path(value).expanduser().resolve(strict=False)
    exists = path.exists()
    if exists and not path.is_file():
        raise ModelServiceError(f"model path is not a file: {path}")
    if not exists and not allow_missing:
        raise ModelServiceError(
            f"model file not found: {path} (use --allow-missing-model to render/install anyway)"
        )
    return path, exists


def _endpoint_url(base_url: str, port: int) -> str:
    parsed = urlparse(base_url)
    if not is_loopback_url(base_url):
        raise ModelServiceError(f"local llama.cpp provider must use a loopback base_url: {base_url}")
    path = parsed.path.rstrip("/")
    if not path:
        path = "/v1"
    return urlunparse((parsed.scheme, f"127.0.0.1:{port}", path, "", "", ""))


def _proc_record(full_argv: list[str], proc: Any) -> dict[str, Any]:
    return {
        "argv": list(full_argv),
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "").strip(),
        "stderr": (proc.stderr or "").strip(),
        "timed_out": bool(proc.timed_out),
        "cancelled": bool(proc.cancelled),
        "error": proc.error,
    }


def _proc_failure(full_argv: list[str], proc: Any) -> tuple[dict[str, Any], int, str | None]:
    record = _proc_record(full_argv, proc)
    display = " ".join(shlex.quote(part) for part in full_argv)
    if proc.timed_out:
        rc = proc.returncode if proc.returncode not in (None, 0) else 124
        return record, rc, f"systemctl timed out after {int(SYSTEMCTL_TIMEOUT_S)}s: {display}"
    if proc.cancelled:
        rc = proc.returncode if proc.returncode not in (None, 0) else 130
        return record, rc, f"systemctl cancelled: {display}"
    if proc.returncode != 0:
        rc = proc.returncode if proc.returncode is not None else 1
        detail = (proc.error or proc.stderr or proc.stdout or "command failed").strip()
        return record, rc, f"systemctl failed (exit {rc}): {detail} [{display}]"
    return record, 0, None


class ModelServiceManager:
    """Render/install/operate the canonical loopback llama-server user unit."""

    def __init__(
        self,
        config: Config,
        models: ModelRegistry,
        systemd_dir: Path | str,
        package_manager: Any = None,
        prompts_dir: Path | None = None,
    ):
        self.config = config
        self.prompts_dir = prompts_dir.expanduser().resolve(strict=False) if prompts_dir is not None else None  # where the server may keep a prompt that it has read
        self.models = models
        self.systemd_dir = Path(systemd_dir).expanduser().resolve(strict=False)
        self.unit_path = self.systemd_dir / UNIT_NAME
        self.package_manager = package_manager

    def build_spec(
        self,
        role: str = "primary",
        *,
        profile: str | None = None,
        model_path: str | None = None,
        alias: str | None = None,
        port: int | None = None,
        extended_context: bool = False,
        allow_missing_model: bool = False,
    ) -> dict[str, Any]:
        try:
            resolved = self.models.resolve(role)
        except Exception as exc:
            raise ModelServiceError(str(exc)) from exc
        if not isinstance(resolved.provider, LlamaCppProvider):
            raise ModelServiceError(
                f"role {role!r} uses provider {resolved.provider_config.id!r} "
                f"({resolved.provider_config.type}); model service is for type='llama_cpp' providers"
            )
        if resolved.provider_config.locality != "local":
            raise ModelServiceError("model service only supports local loopback llama.cpp providers")

        binary = _resolve_binary(resolved.provider_config.binary or "llama-server")
        raw_model_path = (
            model_path
            or resolved.entry.model_path
            or resolved.provider_config.model_path
        )
        resolved_model_path, model_exists = _resolve_model_path(
            raw_model_path, allow_missing=allow_missing_model
        )

        profile_name = profile or self.config.inference_profile
        try:
            selected_profile = get_profile(profile_name)
        except ValueError as exc:
            raise ModelServiceError(str(exc)) from exc
        if extended_context:
            context_length = resolved.entry.context_extended
        elif profile is None:
            context_length = self.config.role_context_length(role)
        else:
            context_length = selected_profile.context_length

        if port is None:
            try:
                parsed_port = urlparse(resolved.provider_config.base_url).port
            except ValueError as exc:
                raise ModelServiceError(f"invalid provider base_url port: {exc}") from exc
            port = parsed_port or 8080
        if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
            raise ModelServiceError(f"port must be an integer between 1 and 65535, got {port!r}")

        model_alias = alias or resolved.entry.model
        argv = resolved.provider.launch_command(
            str(resolved_model_path),
            port=port,
            profile=selected_profile,
            context_length=context_length,
            model_alias=model_alias,
        )
        # The service unit must launch the resolved absolute executable, not a bare PATH name.
        argv[0] = str(binary)
        before = ""
        if self.prompts_dir is not None:
            argv += ["--slot-save-path", f"{self.prompts_dir}/"]
            before = f"ExecStartPre=/bin/mkdir -p -m 700 {_systemd_quote(str(self.prompts_dir))}\n"  # the server does not start without it
        exec_start = " ".join(_systemd_quote(part) for part in argv)
        unit = (
            "# Generated by `sakura models service`; loopback-only local llama.cpp backend.\n"
            "[Unit]\n"
            f"Description=Sakura local llama.cpp server (role: {role})\n"
            "After=default.target\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"{before}ExecStart={exec_start}\n"
            "Restart=on-failure\n"
            "RestartSec=5\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )
        digest = hashlib.sha256(unit.encode("utf-8")).hexdigest()
        command = " ".join(shlex.quote(part) for part in argv)
        package_verification = None
        if self.package_manager is not None:
            package_verification = self.package_manager.inspect_entry(
                resolved.entry, resolved.provider_config, role=role
            )
        return {
            "unit_name": UNIT_NAME,
            "role": role,
            "provider_id": resolved.provider_config.id,
            "model": resolved.entry.model,
            "alias": model_alias,
            "profile": selected_profile.name,
            "context_length": context_length,
            "port": port,
            "binary": str(binary),
            "model_path": str(resolved_model_path),
            "model_exists": model_exists,
            "base_url": resolved.provider_config.base_url,
            "endpoint_url": _endpoint_url(resolved.provider_config.base_url, port),
            "argv": argv,
            "command": command,
            "unit": unit,
            "digest": digest,
            "package_verification": package_verification,
        }

    def render(
        self,
        role: str = "primary",
        *,
        profile: str | None = None,
        model_path: str | None = None,
        alias: str | None = None,
        port: int | None = None,
        extended_context: bool = False,
        allow_missing_model: bool = False,
    ) -> dict[str, Any]:
        return self.build_spec(
            role,
            profile=profile,
            model_path=model_path,
            alias=alias,
            port=port,
            extended_context=extended_context,
            allow_missing_model=allow_missing_model,
        )

    def install(
        self,
        role: str = "primary",
        *,
        directory: Path | str | None = None,
        dry_run: bool = False,
        force: bool = False,
        profile: str | None = None,
        model_path: str | None = None,
        alias: str | None = None,
        port: int | None = None,
        extended_context: bool = False,
        allow_missing_model: bool = False,
    ) -> dict[str, Any]:
        spec = self.build_spec(
            role,
            profile=profile,
            model_path=model_path,
            alias=alias,
            port=port,
            extended_context=extended_context,
            allow_missing_model=allow_missing_model,
        )
        self._require_package_verified(role)
        target_dir = (
            Path(directory).expanduser().resolve(strict=False)
            if directory is not None
            else self.systemd_dir
        )
        target_path = target_dir / UNIT_NAME
        exists = target_path.exists() or target_path.is_symlink()
        same = False
        if exists:
            if target_path.is_dir():
                raise ModelServiceError(f"unit path is a directory: {target_path}")
            if not target_path.is_symlink():
                try:
                    same = target_path.read_text(encoding="utf-8") == spec["unit"]
                except OSError as exc:
                    raise ModelServiceError(f"could not read existing unit {target_path}: {exc}") from exc
        if exists and not same and not force:
            raise ModelServiceError(
                f"refusing to overwrite existing different unit {target_path} (use --force to replace it)"
            )
        changed = not same
        written = False
        permissions_changed = False
        if not dry_run and exists and same and not target_path.is_symlink():
            try:
                if stat.S_IMODE(target_path.stat().st_mode) != 0o600:
                    os.chmod(target_path, 0o600)
                    permissions_changed = True
            except OSError as exc:
                raise ModelServiceError(f"could not set unit permissions {target_path}: {exc}") from exc
        if not dry_run and changed:
            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                fd, tmp_name = tempfile.mkstemp(
                    prefix=f".{UNIT_NAME}.", suffix=".tmp", dir=str(target_dir)
                )
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as handle:
                        handle.write(spec["unit"])
                    os.chmod(tmp_name, 0o600)
                    os.replace(tmp_name, target_path)
                except BaseException:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
                    raise
            except OSError as exc:
                raise ModelServiceError(f"could not install unit {target_path}: {exc}") from exc
            written = True
        payload = dict(spec)
        payload.update(
            {
                "dry_run": bool(dry_run),
                "directory": str(target_dir),
                "unit_path": str(target_path),
                "existing": exists,
                "unchanged": bool(exists and same),
                "changed": changed,
                "written": written,
                "permissions_changed": permissions_changed,
                "force": bool(force),
                "next_steps": [
                    f"sakura models service start",
                    f"sakura models service status",
                    "systemctl --user enable sakura-llama-server.service  # optional at login",
                ],
            }
        )
        return payload

    def _require_package_verified(self, role: str) -> None:
        if self.package_manager is None:
            return
        try:
            self.package_manager.require_role(role)
        except ModelPackageVerificationError as exc:
            raise ModelServiceError(
                f"model package verification failed for role {role!r}: {exc}"
            ) from exc

    def _require_installed_package_verified(self) -> None:
        if self.package_manager is None:
            return
        try:
            text = self.unit_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ModelServiceError(f"could not read installed unit {self.unit_path}: {exc}") from exc
        match = re.search(
            r"^Description=.*\(role:\s*([A-Za-z0-9_-]+)\)\s*$", text, re.MULTILINE
        )
        if match:
            role = match.group(1)
            if role in self.config.roles and self.config.roles.get(role):
                self._require_package_verified(role)
                return
        model_arg = None
        for line in text.splitlines():
            if not line.startswith("ExecStart="):
                continue
            try:
                argv = shlex.split(line[len("ExecStart=") :])
            except ValueError:
                break
            for index, token in enumerate(argv):
                if token == "--model" and index + 1 < len(argv):
                    model_arg = argv[index + 1]
                    break
            if model_arg:
                break
        if model_arg:
            target = Path(model_arg).expanduser().resolve(strict=False)
            for entry in self.config.catalog.values():
                provider = self.config.providers.get(entry.provider)
                if provider is None:
                    continue
                raw = entry.model_path or provider.model_path
                if not raw:
                    continue
                if Path(str(raw)).expanduser().resolve(strict=False) != target:
                    continue
                try:
                    self.package_manager.require_entry(entry, provider)
                except ModelPackageVerificationError as exc:
                    raise ModelServiceError(
                        f"model package verification failed for unit {UNIT_NAME}: {exc}"
                    ) from exc
                return
        raise ModelServiceError(
            "could not determine the model package for installed unit "
            f"{UNIT_NAME}; reinstall with `sakura models service install`"
        )

    def _require_installed(self) -> None:
        if not self.unit_path.is_file():
            raise ModelServiceError(
                f"unit is not installed: {self.unit_path}; run `sakura models service install` first"
            )

    def _run_sequence(
        self, action: str, commands: list[list[str]], *, dry_run: bool
    ) -> dict[str, Any]:
        full_commands = [["systemctl", "--user", *command] for command in commands]
        results: list[dict[str, Any]] = []
        ok = True
        returncode = 0
        error = None
        if not dry_run:
            for full in full_commands:
                proc = run_process(full, timeout_s=SYSTEMCTL_TIMEOUT_S)
                record, rc, failure = _proc_failure(full, proc)
                results.append(record)
                if failure is not None:
                    ok = False
                    returncode = rc
                    error = failure
                    break
        return {
            "action": action,
            "dry_run": bool(dry_run),
            "ok": ok,
            "returncode": returncode,
            "unit_name": UNIT_NAME,
            "unit_path": str(self.unit_path),
            "installed": True,
            "commands": full_commands,
            "results": results,
            "error": error,
        }

    def start(self, *, dry_run: bool = False) -> dict[str, Any]:
        self._require_installed()
        self._require_installed_package_verified()
        return self._run_sequence(
            "start", [["daemon-reload"], ["start", UNIT_NAME]], dry_run=dry_run
        )

    def stop(self, *, dry_run: bool = False) -> dict[str, Any]:
        self._require_installed()
        return self._run_sequence("stop", [["stop", UNIT_NAME]], dry_run=dry_run)

    def restart(self, *, dry_run: bool = False) -> dict[str, Any]:
        self._require_installed()
        self._require_installed_package_verified()
        return self._run_sequence(
            "restart", [["daemon-reload"], ["restart", UNIT_NAME]], dry_run=dry_run
        )

    def enable(self, *, dry_run: bool = False) -> dict[str, Any]:
        self._require_installed()
        return self._run_sequence(
            "enable", [["daemon-reload"], ["enable", UNIT_NAME]], dry_run=dry_run
        )

    def disable(self, *, dry_run: bool = False) -> dict[str, Any]:
        self._require_installed()
        return self._run_sequence("disable", [["disable", UNIT_NAME]], dry_run=dry_run)

    def uninstall(self, *, dry_run: bool = False) -> dict[str, Any]:
        self._require_installed()
        commands = [
            ["systemctl", "--user", "disable", "--now", UNIT_NAME],
            ["systemctl", "--user", "daemon-reload"],
        ]
        payload: dict[str, Any] = {
            "action": "uninstall",
            "dry_run": bool(dry_run),
            "ok": True,
            "returncode": 0,
            "unit_name": UNIT_NAME,
            "unit_path": str(self.unit_path),
            "installed": True,
            "commands": commands,
            "planned_removals": [str(self.unit_path)],
            "results": [],
            "removed": False,
            "error": None,
        }
        if dry_run:
            return payload

        proc = run_process(commands[0], timeout_s=SYSTEMCTL_TIMEOUT_S)
        record, rc, failure = _proc_failure(commands[0], proc)
        payload["results"].append(record)
        if failure is not None:
            payload.update({"ok": False, "returncode": rc, "error": failure})
            return payload
        try:
            self.unit_path.unlink()
        except OSError as exc:
            payload.update(
                {
                    "ok": False,
                    "returncode": 1,
                    "error": f"could not remove unit file {self.unit_path}: {exc}",
                }
            )
            return payload
        payload["removed"] = True

        proc = run_process(commands[1], timeout_s=SYSTEMCTL_TIMEOUT_S)
        record, rc, failure = _proc_failure(commands[1], proc)
        payload["results"].append(record)
        if failure is not None:
            payload.update(
                {
                    "ok": False,
                    "returncode": rc,
                    "error": f"unit file removed but daemon-reload failed: {failure}",
                }
            )
        return payload

    def _systemctl_show(self) -> dict[str, Any]:
        full = [
            "systemctl",
            "--user",
            "show",
            UNIT_NAME,
            "--property=LoadState,ActiveState,SubState,UnitFileState,FragmentPath",
            "--no-pager",
        ]
        proc = run_process(full, timeout_s=5.0)
        result: dict[str, Any] = {
            "probed": True,
            "available": False,
            "returncode": proc.returncode,
            "load_state": None,
            "active_state": None,
            "sub_state": None,
            "unit_file_state": None,
            "fragment_path": None,
            "active": False,
            "enabled": False,
            "error": None,
        }
        if proc.returncode != 0 or proc.timed_out or proc.cancelled:
            _, rc, failure = _proc_failure(full, proc)
            result["returncode"] = rc
            result["error"] = failure
            return result
        props: dict[str, str] = {}
        for line in (proc.stdout or "").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                props[key.strip()] = value.strip()
        unit_file_state = props.get("UnitFileState") or None
        active_state = props.get("ActiveState") or None
        result.update(
            {
                "available": True,
                "load_state": props.get("LoadState") or None,
                "active_state": active_state,
                "sub_state": props.get("SubState") or None,
                "unit_file_state": unit_file_state,
                "fragment_path": props.get("FragmentPath") or None,
                "active": active_state == "active",
                "enabled": bool(unit_file_state and unit_file_state.startswith("enabled")),
            }
        )
        return result

    def _probe_endpoint(self, spec: dict[str, Any], *, timeout_s: float) -> dict[str, Any]:
        config = ProviderConfig(
            id=spec["provider_id"],
            type="llama_cpp",
            base_url=spec["endpoint_url"],
            locality="local",
            timeout_s=float(timeout_s),
        )
        provider = LlamaCppProvider(config)
        try:
            health = provider.health(timeout_s=max(0.05, float(timeout_s)))
        except (ProviderError, OSError, ValueError) as exc:
            return {
                "probed": True,
                "ok": False,
                "reachable": False,
                "model_present": False,
                "models": [],
                "detail": str(exc),
                "endpoint_url": spec["endpoint_url"],
            }
        models = list(health.models)
        model_present: bool | None = None
        if models:
            model_present = spec["model"] in models or spec["model"] + ":latest" in models
        ok = bool(health.ok and model_present is not False)
        detail = health.detail
        if models and not model_present:
            detail = f"endpoint reachable but model {spec['model']!r} not present"
        return {
            "probed": True,
            "ok": ok,
            "reachable": bool(health.ok),
            "model_present": model_present,
            "models": models,
            "detail": detail,
            "endpoint_url": spec["endpoint_url"],
        }

    def status(
        self,
        role: str = "primary",
        *,
        profile: str | None = None,
        model_path: str | None = None,
        alias: str | None = None,
        port: int | None = None,
        extended_context: bool = False,
        probe: bool = True,
        timeout_s: float = 1.5,
    ) -> dict[str, Any]:
        spec = self.build_spec(
            role,
            profile=profile,
            model_path=model_path,
            alias=alias,
            port=port,
            extended_context=extended_context,
            allow_missing_model=True,
        )
        path = self.unit_path
        installed = path.is_file()
        unit_digest = None
        if installed:
            try:
                unit_digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                raise ModelServiceError(f"could not read installed unit {path}: {exc}") from exc
        systemd = self._systemctl_show()
        if probe:
            health = self._probe_endpoint(spec, timeout_s=timeout_s)
        else:
            health = {
                "probed": False,
                "ok": False,
                "reachable": False,
                "model_present": None,
                "models": [],
                "detail": "probe disabled",
                "endpoint_url": spec["endpoint_url"],
            }
        payload = {key: value for key, value in spec.items() if key not in ("unit", "digest")}
        payload.update(
            {
                "unit_path": str(path),
                "installed": installed,
                "unit_digest": unit_digest,
                "expected_digest": spec["digest"],
                "unit_matches_config": bool(installed and unit_digest == spec["digest"]),
                "systemd": systemd,
                "health": health,
            }
        )
        return payload
