"""The clipboard as a tool: read after a yes each time, and copy a text.

What a password manager marks as secret is never read, what looks like a password or key is taken out, and the log keeps none of the text.
A text to be copied is in its approval, like the arguments of every approval.
"""

import shutil
import subprocess
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .desk import read_clipboard
from .privacy import redact_secrets
from .verify import VerificationResult
from .words import visible

MOST = 12_000


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "mutates") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def _there(program: str) -> str:
    if not (found := shutil.which(program)):
        raise CapabilityError(f"this needs {program}: sudo apt install wl-clipboard")
    return found


def _read(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    _there("wl-paste")
    text = read_clipboard()
    if not text or not text.strip():
        raise CapabilityError("there is no text to read: the clipboard is empty, or holds a picture, or something that is marked as secret")
    text = redact_secrets(visible(text))[0].strip()
    return {"text": text[:MOST], "cut_short": len(text) > MOST}


def _copy(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    # It stays behind to hand the text out, so nothing may wait for its output.
    try:
        done = subprocess.run([_there("wl-copy"), "--type", "text/plain;charset=utf-8"], input=args["text"].encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CapabilityError("the desktop did not take the text") from exc
    if done.returncode:
        raise CapabilityError("the desktop did not take the text")
    return {"chars": len(args["text"])}


def clipboard_capabilities() -> list[Capability]:
    return [
        Capability(id="screen.copied", description="Read the text that the owner copied. Asked for each time.", args={}, risk=frozenset({"read"}), permission="read what is copied (a yes each time)",
                   idempotency="safe to retry, with a new yes each time", rollback="none needed", preview_fn=lambda args, ctx: {"mutates": False, "effect": "read the text that is copied now"}, run_fn=_read,
                   verify_fn=lambda ctx, args, output: VerificationResult(bool(output["text"]), "a text was there"), timeout_s=12.0, model_local_only=True, alone=True, always_approval=True, on_shelf=True, log_fn=_quiet,
                   phrases=("read my clipboard", "what did I copy", "what I copied", "the copied text", "clipboard")),
        Capability(id="screen.copy", description="Copy a text to the clipboard, so that the owner can paste it.", args={"text": ArgSpec("text", "exactly what to copy", required=True, max_length=MOST)}, risk=frozenset({"modify"}),
                   permission="replace what is copied", idempotency="safe to retry", rollback="copy the earlier text again, from the clipboard history of the desktop",
                   preview_fn=lambda args, ctx: {"mutates": True, "effect": f"copy {len(args['text'])} characters to the clipboard, in place of what is there"}, run_fn=_copy,
                   verify_fn=lambda ctx, args, output: VerificationResult((read_clipboard() or "").strip() == args["text"].strip(), "compared with what is copied now"),
                   answer_fn=lambda ctx, args, output: "It is copied. You can paste it.", timeout_s=20.0, on_shelf=True, log_fn=_quiet, phrases=("copy that", "copy it", "copy this to the clipboard", "put it on the clipboard")),
    ]
