"""Independent verification helpers.

Verification runs after an action and never treats a zero process exit status as proof
of the intended effect.
"""

import shutil
from dataclasses import dataclass, field
from typing import Any

from .proc import CancelToken, run_process


@dataclass
class VerificationResult:
    passed: bool
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"passed": self.passed, "message": self.message, "details": self.details}


def systemctl_argv(scope: str, *args: str) -> list[str]:
    prefix = ["systemctl"]
    if scope == "user":
        prefix.append("--user")
    return prefix + list(args)


def verify_service_active(
    service: str,
    scope: str,
    env: dict[str, str],
    timeout_s: float = 10.0,
    cancel_token: CancelToken | None = None,
) -> VerificationResult:
    result = run_process(
        systemctl_argv(scope, "is-active", service),
        timeout_s=timeout_s,
        env=env,
        cancel_token=cancel_token,
    )
    state = result.stdout.strip()
    active = result.returncode == 0 and state == "active"
    details = {
        "check": "systemctl is-active",
        "argv": systemctl_argv(scope, "is-active", service),
        "returncode": result.returncode,
        "state": state,
        "stderr": result.stderr.strip(),
        "error": result.error,
    }
    if result.error:
        return VerificationResult(False, f"verification command error: {result.error}", details)
    if result.cancelled:
        return VerificationResult(False, "verification cancelled", details)
    if result.timed_out:
        return VerificationResult(False, "verification timed out", details)
    if active:
        return VerificationResult(True, f"service {service} is active", details)
    return VerificationResult(
        False,
        f"service {service} is not active after action (state={state or 'unknown'})",
        details,
    )


def verify_service_status_matches(
    service: str,
    scope: str,
    reported_active_state: str | None,
    env: dict[str, str],
    timeout_s: float = 10.0,
    cancel_token: CancelToken | None = None,
) -> VerificationResult:
    result = run_process(
        systemctl_argv(scope, "is-active", service),
        timeout_s=timeout_s,
        env=env,
        cancel_token=cancel_token,
    )
    state = result.stdout.strip()
    details = {
        "check": "systemctl is-active cross-check",
        "returncode": result.returncode,
        "state": state,
        "reported_active_state": reported_active_state,
    }
    if result.error or result.timed_out or result.cancelled:
        return VerificationResult(False, "service status verification query failed", details)
    if state != reported_active_state:
        return VerificationResult(
            False,
            f"service state changed during verification: reported={reported_active_state!r} queried={state!r}",
            details,
        )
    return VerificationResult(True, f"service state cross-checked: {state or 'unknown'}", details)


def verify_file_exists_nonempty(path) -> VerificationResult:
    from .capabilities import is_sensitive_path

    if not path.exists():
        return VerificationResult(False, f"output file missing: {path}", {"path": str(path)})
    if path.is_symlink():
        return VerificationResult(False, f"output is a symlink: {path}", {"path": str(path)})
    if not path.is_file():
        return VerificationResult(False, f"output is not a regular file: {path}", {"path": str(path)})
    size = path.stat().st_size
    if size <= 0:
        return VerificationResult(False, f"output file is empty: {path}", {"path": str(path), "size": size})
    if is_sensitive_path(path):
        return VerificationResult(False, f"refusing sensitive output path: {path}", {"path": str(path)})
    return VerificationResult(True, "output exists and is non-empty", {"path": str(path), "size": size})


def tool_available(name: str, env: dict[str, str]) -> bool:
    return shutil.which(name, path=env.get("PATH")) is not None
