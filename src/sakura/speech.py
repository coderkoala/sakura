"""Optional local audio transcription through the configured loopback speech role.

Audio is read into memory from an explicit owner file, sent only to the local speech
provider's OpenAI-compatible `/audio/transcriptions` endpoint over loopback, and never
copied or stored by Sakura. Cloud/non-loopback speech providers are refused. The
returned transcript is cleaned and stored as a voice memo by the caller.
"""

import json
import os
import re
import secrets
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .capabilities import is_sensitive_path
from .config import ConfigError, is_loopback_url
from .net import open_url
from .privacy import redact_secrets

MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
AUDIO_TYPES = {
    ".wav": "audio/wav",
    ".wave": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
    ".aac": "audio/aac",
    ".wma": "audio/x-ms-wma",
    ".amr": "audio/amr",
    ".3gp": "audio/3gpp",
}
AUDIO_SUFFIXES_TEXT = ", ".join(sorted(AUDIO_TYPES))


class SpeechError(RuntimeError):
    pass


class NoServer(SpeechError):
    """No speech server is set up, or none answers."""


@dataclass(frozen=True)
class SpeechTarget:
    provider_id: str
    base_url: str
    model: str
    timeout_s: float
    api_key_env: str | None = None


def speech_target(config: Any) -> SpeechTarget:
    """Resolve the local loopback speech role, refusing cloud or non-loopback targets."""
    if config is None:
        raise SpeechError("model configuration is not available")
    try:
        category = config.roles.get("speech")
        if not category:
            raise NoServer(
                "no speech model role is configured; set [models.roles] speech to a local speech model"
            )
        entry = config.role_model("speech")
        provider = config.providers[entry.provider]
    except SpeechError:
        raise
    except (ConfigError, KeyError, TypeError) as exc:
        raise SpeechError(f"speech model role is not usable: {exc}") from exc
    if provider.locality != "local" or not is_loopback_url(provider.base_url):
        raise SpeechError(
            f"speech role points at non-local provider {provider.id!r}; "
            "audio transcription uses only a local loopback speech server"
        )
    return SpeechTarget(
        provider_id=provider.id,
        base_url=provider.base_url.rstrip("/"),
        model=entry.model,
        timeout_s=float(provider.timeout_s),
        api_key_env=provider.api_key_env,
    )


def _audio_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix not in AUDIO_TYPES:
        raise SpeechError(
            f"unsupported audio file type {suffix or '(none)'!r}; supported: {AUDIO_SUFFIXES_TEXT}"
        )
    return AUDIO_TYPES[suffix]


def read_audio_file(path: str | Path) -> tuple[bytes, str, str]:
    """Read an explicit audio file into memory; return bytes, basename and MIME type."""
    p = Path(path).expanduser()
    if is_sensitive_path(p) or is_sensitive_path(p.resolve(strict=False)):
        raise SpeechError(f"refusing to read a sensitive path: {p}")
    content_type = _audio_type(p)
    try:
        stat = p.stat()
    except OSError as exc:
        raise SpeechError(f"could not read audio file {p}: {exc}") from exc
    if not p.is_file():
        raise SpeechError(f"audio path is not a file: {p}")
    if stat.st_size <= 0:
        raise SpeechError(f"audio file is empty: {p}")
    if stat.st_size > MAX_AUDIO_BYTES:
        raise SpeechError(f"audio file exceeds {MAX_AUDIO_BYTES} bytes")
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise SpeechError(f"could not read audio file {p}: {exc}") from exc
    return raw, p.name, content_type


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", name).strip(".")
    return cleaned or "audio"


def _multipart(
    fields: list[tuple[str, str]],
    file_field: tuple[str, str, str, bytes],
) -> tuple[bytes, str]:
    field_name, filename, content_type, content = file_field
    while True:
        boundary = "----SakuraSpeech" + secrets.token_hex(16)
        marker = boundary.encode("ascii")
        if marker not in content:
            break
    parts: list[bytes] = []
    for name, value in fields:
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{_safe_filename(filename)}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), boundary


def _detail(text: str) -> str:
    cleaned = redact_secrets(str(text or ""))[0].strip().replace("\n", " ")
    return cleaned[:300]


def transcribe_audio(config: Any, path: str | Path, *, language: str = "") -> dict[str, Any]:
    """With the speech server when one answers, else with the program of `scripts/install-nepali.sh`. Both are on this computer."""
    from .nepali import hear, hearing

    try:
        return _ask_server(config, path, language=language)
    except NoServer:
        if hearing() is None:
            raise
    read_audio_file(path)  # what may be read is the same for both
    try:
        text = hear(Path(path).expanduser(), str(language or "").strip())
    except ValueError as exc:
        raise SpeechError(str(exc)) from exc
    return {"text": text, "provider_id": "whisper-program", "model": "whisper.cpp", "filename": Path(path).name}


def _ask_server(
    config: Any,
    path: str | Path,
    *,
    language: str = "",
) -> dict[str, Any]:
    """Send explicit audio to the local speech provider and return its transcript text."""
    target = speech_target(config)
    raw, filename, content_type = read_audio_file(path)
    fields: list[tuple[str, str]] = [
        ("model", target.model),
        ("response_format", "json"),
    ]
    clean_language = str(language or "").strip()
    if clean_language:
        fields.append(("language", clean_language))
    body, boundary = _multipart(fields, ("file", filename, content_type, raw))
    url = f"{target.base_url}/audio/transcriptions"
    headers = {
        "Accept": "application/json",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    }
    if target.api_key_env:
        key = os.environ.get(target.api_key_env)
        if key:
            headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with open_url(request, timeout=target.timeout_s) as response:
            response_body = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = _detail(exc.read(2048).decode("utf-8", errors="replace"))
            exc.close()
        except Exception:
            pass
        suffix = f": {detail}" if detail else ""
        raise SpeechError(
            f"local speech server returned HTTP {exc.code} for {url}{suffix}"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise NoServer(f"could not reach local speech server at {url}: {_detail(str(exc))}") from exc
    if len(response_body) > MAX_RESPONSE_BYTES:
        raise SpeechError("local speech server response exceeds 4 MiB")
    try:
        payload = json.loads(response_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SpeechError("local speech server returned invalid JSON") from exc
    text = payload.get("text") if isinstance(payload, dict) else None
    if not isinstance(text, str):
        raise SpeechError("local speech server response is missing a text transcript")
    text = text.strip()
    if not text:
        raise SpeechError("local speech server returned an empty transcript")
    return {
        "text": text,
        "provider_id": target.provider_id,
        "model": target.model,
        "filename": filename,
    }
