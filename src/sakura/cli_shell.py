"""CLI shell integration, config, completion, and shell diagnostics."""

import os
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .app import SakuraApp
from .browser_cli import COMMANDS as BROWSER_COMMANDS
from .config import WEB_MODES
from .mcp_cli import ACTIONS as MCP_ACTIONS
from .namespace import NAMESPACES, REPORTS
from .privacy import create_private_folders, ensure_private_dir, write_private_text
from .cli_common import SUBCOMMANDS, _emit_json, _toml_dumps


def _shell_integration(app: SakuraApp) -> tuple[Path | None, str | None]:
    repo_script = app.paths.repo_root / "shell" / "sakura.bash"
    if repo_script.is_file():
        return repo_script, repo_script.read_text(encoding="utf-8")
    try:
        from importlib import resources

        resource = resources.files("sakura").joinpath("sakura.bash")
        if resource.is_file():
            return Path(str(resource)), resource.read_text(encoding="utf-8")
    except Exception:
        pass
    return None, None


def _shell_ble_paths() -> list[Path]:
    home = Path.home()
    xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (home / ".local" / "share")).expanduser()
    candidates = [
        xdg_data / "blesh" / "ble.sh",
        home / ".local" / "share" / "blesh" / "ble.sh",
        home / ".local" / "share" / "ble.sh" / "ble.sh",
        home / ".local" / "share" / "ble" / "ble.sh",
        Path("/usr/share/blesh/ble.sh"),
        Path("/usr/local/share/blesh/ble.sh"),
        home / ".ble.sh",
    ]
    seen: set[str] = set()
    paths: list[Path] = []
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            paths.append(candidate)
    return paths


def _shell_ble_config_paths() -> list[Path]:
    home = Path.home()
    xdg_config = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config")).expanduser()
    return [home / ".blerc", xdg_config / "blesh" / "init.sh"]


def _atuin_config_path() -> tuple[Path, bool]:
    home = Path.home()
    candidates: list[Path] = []
    config_dir = os.environ.get("ATUIN_CONFIG_DIR")
    if config_dir:
        candidates.append(Path(config_dir).expanduser() / "config.toml")
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        candidates.append(Path(xdg_config).expanduser() / "atuin" / "config.toml")
    candidates.append(home / ".config" / "atuin" / "config.toml")
    candidates.append(home / ".atuin" / "config.toml")
    for candidate in candidates:
        if candidate.exists():
            return candidate, True
    return candidates[0], False


def _is_loopback_address(value: Any) -> bool | None:
    if not isinstance(value, str) or not value.strip():
        return None
    parsed = urlparse(value if "://" in value else f"//{value}")
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return host in {"localhost", "127.0.0.1", "::1"} or host.startswith("127.")


def _atuin_shell_diagnostics(
    atuin_installed: bool,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    config_path, config_present = _atuin_config_path()
    settings: dict[str, Any] = {
        "auto_sync": None,
        "update_check": None,
        "sync_address_loopback": None,
        "hub_address_loopback": None,
        "ai_enabled": None,
        "secrets_filter": None,
    }
    info: dict[str, Any] = {
        "config_path": str(config_path),
        "config_present": config_present,
        "local_only": None,
        "settings": settings,
    }
    warnings: list[dict[str, str]] = []
    if not config_present:
        if atuin_installed:
            warnings.append(
                {
                    "code": "atuin_config_missing",
                    "severity": "warning",
                    "message": "Atuin is installed but no config.toml was found; local-only and ?-key posture is unverified.",
                    "hint": "Set auto_sync=false, update_check=false, loopback sync/hub addresses and disable AI in Atuin config.",
                }
            )
        return info, warnings
    try:
        data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        warnings.append(
            {
                "code": "atuin_config_unreadable",
                "severity": "warning",
                "message": f"Could not read Atuin config ({type(exc).__name__}); local-only posture is unverified.",
                "hint": f"Check that {config_path} is readable valid TOML.",
            }
        )
        return info, warnings
    if not isinstance(data, dict):
        data = {}
    auto_sync = data.get("auto_sync")
    update_check = data.get("update_check")
    secrets_filter = data.get("secrets_filter")
    settings["auto_sync"] = auto_sync if isinstance(auto_sync, bool) else None
    settings["update_check"] = update_check if isinstance(update_check, bool) else None
    settings["secrets_filter"] = secrets_filter if isinstance(secrets_filter, bool) else None
    sync_loopback = _is_loopback_address(data.get("sync_address"))
    hub_loopback = _is_loopback_address(data.get("hub_address"))
    settings["sync_address_loopback"] = sync_loopback
    settings["hub_address_loopback"] = hub_loopback
    ai = data.get("ai")
    ai_enabled = (
        ai.get("enabled") if isinstance(ai, dict) and isinstance(ai.get("enabled"), bool) else None
    )
    settings["ai_enabled"] = ai_enabled

    if settings["auto_sync"] is not False:
        warnings.append(
            {
                "code": "atuin_auto_sync_not_disabled",
                "severity": "warning",
                "message": "Atuin auto_sync is not explicitly disabled.",
                "hint": "Set auto_sync = false in the Atuin config for a local-only setup.",
            }
        )
    if settings["update_check"] is not False:
        warnings.append(
            {
                "code": "atuin_update_check_not_disabled",
                "severity": "warning",
                "message": "Atuin update_check is not explicitly disabled.",
                "hint": "Set update_check = false to avoid update-check egress.",
            }
        )
    if sync_loopback is not True:
        warnings.append(
            {
                "code": "atuin_sync_address_not_loopback",
                "severity": "warning",
                "message": "Atuin sync_address is not an explicit loopback address.",
                "hint": "Use a loopback address such as http://127.0.0.1:1 (and keep auto_sync disabled).",
            }
        )
    if hub_loopback is not True:
        warnings.append(
            {
                "code": "atuin_hub_address_not_loopback",
                "severity": "warning",
                "message": "Atuin hub_address is not an explicit loopback address.",
                "hint": "Use a loopback address such as http://127.0.0.1:1.",
            }
        )
    if ai_enabled is True:
        warnings.append(
            {
                "code": "atuin_ai_enabled",
                "severity": "warning",
                "message": "Atuin AI is enabled and may compete for `?` or call its configured endpoint.",
                "hint": "Set [ai] enabled = false and pass --disable-ai to `atuin init bash` where supported.",
            }
        )
    if settings["secrets_filter"] is False:
        warnings.append(
            {
                "code": "atuin_secrets_filter_disabled",
                "severity": "warning",
                "message": "Atuin secrets_filter is disabled.",
                "hint": "Set secrets_filter = true to keep recognized credentials out of history.",
            }
        )
    info["local_only"] = bool(
        settings["auto_sync"] is False
        and settings["update_check"] is False
        and sync_loopback is True
        and hub_loopback is True
    )
    return info, warnings


def _cmd_shell(app: SakuraApp, args) -> int:
    sub = args.shell_command
    script, text = _shell_integration(app)
    if sub == "init":
        if text is None:
            print("error: shell integration asset missing from installation", file=sys.stderr)
            return 1
        sys.stdout.write(text)
        return 0
    if sub == "status":
        atuin_path = shutil.which("atuin")
        atuin_installed = atuin_path is not None
        atuin_active = (
            os.environ.get("SAKURA_SHELL_ATUIN_ACTIVE") == "1"
            or bool(os.environ.get("ATUIN_SESSION"))
            or bool(os.environ.get("ATUIN_SHELL"))
        )
        ble_path = next((path for path in _shell_ble_paths() if path.exists()), None)
        ble_installed = ble_path is not None
        ble_active = (
            os.environ.get("SAKURA_SHELL_BLE_ACTIVE") == "1"
            or bool(os.environ.get("BLE_VERSION"))
            or os.environ.get("SAKURA_SHELL_LINE_EDITOR") == "ble.sh"
        )
        line_editor = os.environ.get("SAKURA_SHELL_LINE_EDITOR")
        if line_editor not in {"ble.sh", "readline"}:
            line_editor = "ble.sh" if ble_active else "readline"
        history_backend = os.environ.get("SAKURA_HISTORY_BACKEND")
        if history_backend not in {"atuin", "shell"}:
            history_backend = "atuin" if (atuin_installed or atuin_active) else "shell"
        order = os.environ.get("SAKURA_SHELL_ATUIN_BLE_ORDER")
        if order not in {"ok", "conflict", "not_applicable"}:
            order = "not_applicable" if not (atuin_active and ble_active) else "unknown"
        atuin_info, warnings = _atuin_shell_diagnostics(atuin_installed)
        atuin_info.update(
            {"installed": atuin_installed, "path": atuin_path, "active": atuin_active}
        )
        ble_info = {
            "installed": ble_installed,
            "installed_path": str(ble_path) if ble_path else None,
            "active": ble_active,
            "version": os.environ.get("SAKURA_SHELL_BLE_VERSION") or None,
            "config_present": any(path.exists() for path in _shell_ble_config_paths()),
        }
        if order == "conflict":
            warnings.append(
                {
                    "code": "atuin_blesh_source_order",
                    "severity": "warning",
                    "message": "Atuin was initialized before ble.sh; bash-preexec fallback is present alongside ble.sh.",
                    "hint": "Source ble.sh with --attach=none before `atuin init bash` (or defer Atuin init until integration/fzf-key-bindings loads), then call ble-attach.",
                }
            )
        payload = {
            "shell": "bash",
            "script": str(script) if script else None,
            "exists": text is not None,
            "atuin_installed": atuin_installed,
            "ble_sh_installed": ble_installed,
            "history_storage": "none added by Sakura; shell history/Atuin remains authoritative",
            "shell_integration_loaded": os.environ.get("SAKURA_SHELL_LOADED") == "bash",
            "history_backend": history_backend,
            "line_editor": line_editor,
            "sakura_history_writes": False,
            "sakura_keybindings_changed": False,
            "atuin": atuin_info,
            "ble_sh": ble_info,
            "keybindings": {
                "sakura_owned": [],
                "atuin_blesh_order": order,
            },
            "warnings": warnings,
        }
        if args.json:
            _emit_json(payload)
        else:
            print(f"shell: {payload['shell']}")
            print(f"script: {payload['script']}")
            print(f"exists: {payload['exists']}")
            print(f"atuin_installed: {payload['atuin_installed']}")
            print(f"ble_sh_installed: {payload['ble_sh_installed']}")
            print(f"history_storage: {payload['history_storage']}")
            print(f"shell_integration_loaded: {payload['shell_integration_loaded']}")
            print(f"history_backend: {payload['history_backend']}")
            print(f"line_editor: {payload['line_editor']}")
            print(
                "sakura_history_writes: "
                f"{payload['sakura_history_writes']}  sakura_keybindings_changed: "
                f"{payload['sakura_keybindings_changed']}"
            )
            print(f"atuin_active: {atuin_info['active']}")
            print(
                f"atuin_config: {atuin_info['config_path']} "
                f"(present={atuin_info['config_present']}, local_only={atuin_info['local_only']})"
            )
            print(
                f"ble_sh_active: {ble_info['active']} "
                f"(version={ble_info['version'] or '-'}, config_present={ble_info['config_present']})"
            )
            print(f"atuin_blesh_order: {order}")
            if warnings:
                print("warnings:")
                for warning in warnings:
                    print(f"  - [{warning['code']}] {warning['message']}")
                    if warning.get("hint"):
                        print(f"    hint: {warning['hint']}")
            else:
                print("warnings: none")
        return 0
    return 2


def _cmd_config(app: SakuraApp, args) -> int:
    if args.config_command == "init":
        toml_text = _toml_dumps(app.config.to_dict())
        if args.stdout:
            sys.stdout.write(toml_text)
            return 0
        path = app.paths.config_file
        if path.exists() and not args.force:
            print(f"config already exists: {path} (use --force to overwrite)", file=sys.stderr)
            return 1
        config_dir = app.paths.config_dir.resolve(strict=False)
        if path.resolve(strict=False).parent == config_dir:
            ensure_private_dir(path.parent)
        else:
            create_private_folders(path.parent)
        write_private_text(path, toml_text)
        print(f"Wrote default config to {path}")
        return 0
    return 2


def _completion_candidates(app: SakuraApp, words: list[str]) -> list[str]:
    bridge = app.manifest_bridge()
    builtin_aliases = ["?" + ns for ns in (*NAMESPACES, *REPORTS, "continue", "reasoning", "persona", "checkup", "disk", "backup", "project", "log", "compare", "local", "routine")]
    manifest_aliases = [
        ns.alias
        for ns in bridge.namespaces
        if not ns.shadowed_by_builtin and ns.alias not in builtin_aliases
    ]
    all_aliases = builtin_aliases + manifest_aliases
    if not words:
        return SUBCOMMANDS + all_aliases
    prefix = words[-1]
    prior = words[:-1]
    candidates: list[str] = []
    if not prior or prior[-1] == "sakura":
        if prior and prior[0] in NAMESPACES:
            pass
        candidates.extend(SUBCOMMANDS)
        candidates.extend(all_aliases)
    elif prior[0] == "sakura" and len(prior) >= 2:
        sub = prior[1]
        if sub in ("do", "preview", "capability"):
            candidates.extend(cap.id for cap in app.registry.list())
        elif sub == "models":
            candidates.extend(
                [
                    "status",
                    "roles",
                    "show",
                    "endpoint",
                    "profiles",
                    "launch-command",
                    "service",
                    "verify",
                ]
            )
            if len(prior) >= 3 and prior[2] == "service":
                candidates.extend(
                    [
                        "render",
                        "install",
                        "start",
                        "stop",
                        "restart",
                        "status",
                        "enable",
                        "disable",
                        "uninstall",
                    ]
                )
        elif sub == "memory":
            candidates.extend(["add", "list", "search", "show", "edit", "delete", "export", "import"])
        elif sub == "conversations":
            candidates.extend(["list", "show", "delete", "export", "prune"])
        elif sub == "data":
            candidates.extend(["export", "restore", "delete", "prune", "verify"])
        elif sub == "jobs":
            candidates.extend(["submit", "list", "status", "logs", "cancel", "retry", "worker", "systemd"])
        elif sub == "tasks":
            candidates.extend(["create", "list", "show", "run", "resume", "pause", "cancel", "retry", "delete"])
        elif sub == "docs":
            candidates.extend(["add", "list", "status", "search", "refresh", "rebuild", "remove", "clear", "verify"])
        elif sub == "session":
            candidates.extend(["start", "use", "stop", "status", "list", "reset", "delete"])
        elif sub == "shell":
            candidates.extend(["init", "status"])
        elif sub == "audit":
            candidates.extend(["list", "show", "verify"])
        elif sub == "approvals":
            candidates.extend(["list", "show", "approve", "deny"])
        elif sub == "remote":
            candidates.extend(app.remote.hosts if prior[-1] == "check" else ["list", "check", "template"])
        elif sub == "mcp":
            candidates.extend(app.mcp.config.servers if prior[-1] in ("check", "trust", "forget") else MCP_ACTIONS)
        elif sub == "web":
            candidates.extend(WEB_MODES)
        elif sub == "browser":
            candidates.extend(BROWSER_COMMANDS)
        elif sub == "manifest":
            candidates.extend(["show", "validate", "commands", "bridge", "namespaces", "resolve"])
        elif sub == "diagnostics":
            candidates.extend(["--out", "--force"])
        elif sub == "eval":
            candidates.extend(["--list", "--category", "--strict"])
    elif prior and prior[0].startswith("?"):
        namespace = bridge.find_namespace(prior[0])
        if namespace is not None:
            commands = bridge.namespace_commands(namespace)
            if len(prior) == 1:
                if len(commands) == 1:
                    candidates.extend(commands[0].operations)
                else:
                    candidates.extend(command.name for command in commands)
            elif len(commands) > 1 and len(prior) == 2:
                command = next(
                    (item for item in commands if item.name == prior[1].lower()), None
                )
                if command is not None:
                    candidates.extend(command.operations)
            elif len(commands) == 1:
                candidates.extend(commands[0].operations)
        else:
            candidates.extend(all_aliases)
    elif prior[0] in NAMESPACES:
        candidates.extend(all_aliases)
    else:
        candidates.extend(SUBCOMMANDS + all_aliases)
    seen: set[str] = set()
    result = []
    for item in candidates:
        if prefix and not item.startswith(prefix):
            continue
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _cmd_complete(app: SakuraApp, args) -> int:
    words = list(args.words)
    if words and words[0] == "--":
        words = words[1:]
    # Shell passes COMP_WORDS including command name; drop leading `sakura` for lookup
    # while keeping `?` namespace forms.
    if words and words[0] == "sakura":
        pass
    for item in _completion_candidates(app, words):
        print(item)
    return 0
