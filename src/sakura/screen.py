"""Reading the screen with OCR, only after exact approval and never keeping the image.

Owner choices: KDE Plasma Wayland (Spectacle + tesseract), ask each time whether to read the active window or
the whole screen, approval every capture, OCR text only, local models only. No image is stored in the database,
audit, conversation or export; the private temporary folder is removed before the result returns.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .config import Config
from .privacy import redact_secrets
from .nepali import ocr_options
from .proc import run_process
from .verify import VerificationResult
from .words import visible

SCREEN_ID = "screen.read"
SCREEN_SCOPES = ("active", "full")
CAPTURE_TIMEOUT_S = 20.0
OCR_TIMEOUT_S = 30.0
MOST_SCREEN_TEXT = 12000
SCOPE_LABEL = {"active": "active window", "full": "whole screen"}


class ScreenError(CapabilityError):
    pass


class ScreenAccess:
    """The owner's setting and the fixed Spectacle/tesseract path. One capture, one OCR, image deleted."""

    def __init__(self, config: Config):
        self.mode = config.screen_mode

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    def missing(self) -> str:
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return "there is no display to read on this computer"
        if not shutil.which("spectacle"):
            return "Spectacle is not installed"
        if not shutil.which("tesseract"):
            return "tesseract is not installed"
        return ""

    def usable(self) -> bool:
        return self.enabled and not self.missing()

    @staticmethod
    def capture_argv(scope: str, output: Path) -> list[str]:
        spectacle = shutil.which("spectacle")
        if not spectacle:
            raise ScreenError("Spectacle is not installed")
        flag = "--activewindow" if scope == "active" else "--fullscreen"
        return [spectacle, "--background", "--nonotify", "--output", str(output), flag]

    @staticmethod
    def ocr_argv(image: Path) -> list[str]:
        tesseract = shutil.which("tesseract")
        if not tesseract:
            raise ScreenError("tesseract is not installed")
        return [tesseract, str(image), "stdout", *ocr_options()]

    def _run_capture(self, scope: str, image: Path, ctx: CapabilityContext) -> None:
        result = run_process(
            self.capture_argv(scope, image),
            timeout_s=CAPTURE_TIMEOUT_S,
            env=ctx.env,
            cancel_token=ctx.cancel_token,
        )
        if result.cancelled:
            raise ScreenError("screen capture cancelled")
        if result.timed_out:
            raise ScreenError(f"Spectacle did not finish within {CAPTURE_TIMEOUT_S:g} seconds")
        if result.error:
            raise ScreenError(result.error)
        if result.returncode != 0:
            said = (result.stderr or result.stdout).strip().splitlines()
            raise ScreenError(f"Spectacle could not capture the {SCOPE_LABEL[scope]} (exit {result.returncode})" + (f": {said[-1][:300]}" if said else ""))
        if not image.is_file() or image.stat().st_size == 0:
            raise ScreenError(f"Spectacle did not write an image for the {SCOPE_LABEL[scope]}")

    def _run_ocr(self, image: Path, ctx: CapabilityContext) -> str:
        result = run_process(
            self.ocr_argv(image),
            timeout_s=OCR_TIMEOUT_S,
            env=ctx.env,
            cancel_token=ctx.cancel_token,
        )
        if result.cancelled:
            raise ScreenError("screen text reading cancelled")
        if result.timed_out:
            raise ScreenError(f"tesseract did not finish within {OCR_TIMEOUT_S:g} seconds")
        if result.error:
            raise ScreenError(result.error)
        if result.returncode != 0:
            said = (result.stderr or result.stdout).strip().splitlines()
            raise ScreenError(f"tesseract could not read the screen image (exit {result.returncode})" + (f": {said[-1][:300]}" if said else ""))
        return result.stdout

    def read(self, scope: str, ctx: CapabilityContext) -> dict[str, Any]:
        if not self.enabled:
            raise ScreenError("reading the screen is off. The user can turn it on with: sakura screen on")
        problem = self.missing()
        if problem:
            raise ScreenError(problem)
        with tempfile.TemporaryDirectory(prefix="sakura-screen-") as folder:  # 0700; removed before this returns
            image = Path(folder) / "screen.png"
            self._run_capture(scope, image, ctx)
            raw = self._run_ocr(image, ctx)
        text = visible(raw)
        text = redact_secrets(text)[0].strip()
        truncated = len(text) > MOST_SCREEN_TEXT
        if truncated:
            text = text[:MOST_SCREEN_TEXT] + "\n...[truncated]"
        return {
            "scope": scope,
            "reads": SCOPE_LABEL[scope],
            "text": text,
            "chars": len(text),
            "lines": len(text.splitlines()),
            "truncated": truncated,
            "kept": False,
            "backend": "KDE Spectacle + tesseract",
        }


def screen_capabilities(screen: ScreenAccess) -> list[Capability]:
    def preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        problem = screen.missing() if screen.enabled else "reading the screen is off"
        if problem:
            raise ScreenError(problem)
        scope = args["scope"]
        return {
            "mutates": False,
            "effect": f"capture the {SCOPE_LABEL[scope]} and read its text with OCR (no image is kept)",
            "scope": scope,
            "reads": SCOPE_LABEL[scope],
            "kept": "no image; OCR text only, returned to the local model",
            "backend": "KDE Spectacle + tesseract",
            "on": "this computer",
        }

    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        return screen.read(args["scope"], ctx)

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        okay = (
            output.get("scope") == args["scope"]
            and output.get("kept") is False
            and isinstance(output.get("text"), str)
            and isinstance(output.get("chars"), int)
            and output.get("chars") == len(output.get("text", ""))
        )
        return VerificationResult(
            okay,
            "OCR text returned and no image was kept; Sakura cannot check what was on the screen" if okay else "screen capture result invalid",
        )

    return [
        Capability(
            id=SCREEN_ID,
            description=(
                "Read the text on the screen with OCR: the active window or the whole screen. "
                "The exact screen scope is approved every time; no image is kept and only OCR text is returned."
            ),
            args={
                "scope": ArgSpec(
                    "str",
                    "what to read: the active window or the whole screen",
                    required=True,
                    choices=SCREEN_SCOPES,
                )
            },
            risk=frozenset({"read"}),
            permission="read the screen with OCR (exact approval every capture)",
            idempotency="read-only; safe to retry, with a fresh approval each time",
            rollback="none needed (no image is kept)",
            preview_fn=preview,
            run_fn=run,
            verify_fn=verify,
            timeout_s=CAPTURE_TIMEOUT_S + OCR_TIMEOUT_S + 5,
            model_local_only=True,
            alone=True,
            always_approval=True,
        )
    ]
