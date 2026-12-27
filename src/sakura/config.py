"""Single authoritative Sakura configuration.

Model roles and provider definitions live only here. No competing env/systemd/dotfiles
model authority is read. Local providers are constrained to loopback URLs; cloud
providers require explicit configuration and explicit invocation.
"""

import copy
import difflib
import ipaddress
import math
import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

from .privacy import atomic_write_text
from .profiles import DEFAULT_PROFILE, PROFILES


class ConfigError(ValueError):
    pass


ROLE_NAMES = ("primary", "coding", "fast", "heavy", "embeddings", "vision", "speech")
Q4_K_M_MODEL = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q4_K_M"
Q4_K_M_REVISION = "sha256:7201e1de0e1dac6fb4fe06261cd7ad0288bd42c2d1bb3aff90545867d3a5d2e2"
IQ4_XS_MODEL = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ4_XS"
IQ4_XS_REVISION = "sha256:e8f0534dd2d1f6332151ff8f03c724034f57182370bb2ec99695073878c38d03"
PREFERRED_MODEL = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS"
PREFERRED_REVISION = "sha256:bba9912b0b7ac3027746f47668cee08df06f88ab7c3b4558b75dee4b767ca530"
PREFERRED_MODEL_PATH = "~/.local/share/sakura/models/qwen4-iq3-xxs/qwen4-iq3-xxs-00001-of-00002.gguf"
PROVIDER_TYPES = ("llama_cpp", "openai_compatible", "cloud_openai_compatible")
LOCALITIES = ("local", "cloud")
WEB_MODES = ("off", "ask", "on")
BROWSER_MODES = ("off", "ask")
BROWSER_CHANNELS = ("chromium", "chrome")
SCREEN_MODES = ("off", "ask")
VOICE_CHOICES = {  # Sakura is a woman: only female voices (the owner, 27 December 2026)
    "reply": ("off", "on"), "reminders": ("off", "on"), "speed": ("slow", "normal", "fast"),
    "voice": ("bella", "nicole", "sarah", "sky", "emma", "isabella"),
}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Verified package metadata for the default Qwen4 catalog entries (from the neutral
# model store manifests; shared second shard/projector files are symlinked per quant).
_QWEN4_LICENSE = "Apache-2.0"
# Where these weights stop knowing events, measured with scripts/questions/knowledge-end.json.
_QWEN4_KNOWS_UNTIL = "2025-10"
_QWEN4_SHARED_FILES = (
    {
        "path": "{prefix}-00002-of-00002.gguf",
        "sha256": "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4",
        "size_bytes": 11520258240,
        "role": "model",
    },
    {
        "path": "{prefix}-mmproj.gguf",
        "sha256": "db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e",
        "size_bytes": 902822144,
        "role": "projector",
    },
)


def _qwen4_package_files(prefix: str, first_sha256: str, first_size: int) -> list[dict[str, Any]]:
    return [
        {
            "path": f"{prefix}-00001-of-00002.gguf",
            "sha256": first_sha256,
            "size_bytes": first_size,
            "role": "model",
        },
        *[
            {**item, "path": item["path"].format(prefix=prefix)}
            for item in _QWEN4_SHARED_FILES
        ],
    ]


_QWEN4_PACKAGES = {
    "qwen4-iq3-xxs": _qwen4_package_files(
        "qwen4-iq3-xxs",
        "3a85f7f0f05de65cd2fded85d732eddeba26f4a8c5039ecc1ccc8911f3963834",
        17214963808,
    ),
    "qwen4": _qwen4_package_files(
        "qwen4",
        "b565fa2e0fab71d01e987948ac17048089072b2dbbf97dfa4d137088141997e0",
        23664328800,
    ),
    "qwen4-iq4-xs": _qwen4_package_files(
        "qwen4-iq4-xs",
        "4870d37aadc34474bbe00b3013c33a3b43cb5cfb61201227da5ba8a64060a0df",
        20516282464,
    ),
}


def _default_dict() -> dict[str, Any]:
    return {
        "models": {
            "default_role": "primary",
            "context_mode": "default",
            "inference_profile": DEFAULT_PROFILE,
            "providers": {
                "llama-cpp-local": {
                    "type": "llama_cpp",
                    "base_url": "http://127.0.0.1:8080/v1",
                    "locality": "local",
                    "binary": "llama-server",
                    "timeout_s": 120.0,
                    # The model thinks before every answer. "low" gave the same results with less thinking, so the first
                    # words come sooner (docs/rebuild/CAPABILITY-BENCHMARK.md).
                    "extra_body": {"reasoning_effort": "low"},
                },
                "openai-local": {
                    "type": "openai_compatible",
                    "base_url": "http://127.0.0.1:8081/v1",
                    "locality": "local",
                    "timeout_s": 120.0,
                },
            },
            "catalog": {
                "qwen4-35b-a3b": {
                    "provider": "llama-cpp-local",
                    "model": PREFERRED_MODEL,
                    "revision": PREFERRED_REVISION,
                    "model_path": PREFERRED_MODEL_PATH,
                    # Measured: docs/rebuild/CONTEXT-BENCHMARK.md
                    "context_length": 32768,
                    "context_extended": 65536,
                    "quantization": "UD-IQ3_XXS",
                    "license": _QWEN4_LICENSE,
                    "knows_until": _QWEN4_KNOWS_UNTIL,
                    "package_files": _QWEN4_PACKAGES["qwen4-iq3-xxs"],
                },
                "qwen4-35b-a3b-q4-k-m": {
                    "provider": "llama-cpp-local",
                    "model": Q4_K_M_MODEL,
                    "revision": Q4_K_M_REVISION,
                    "model_path": "~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf",
                    "context_length": 8192,
                    "context_extended": 16384,
                    "quantization": "UD-Q4_K_M",
                    "license": _QWEN4_LICENSE,
                    "knows_until": _QWEN4_KNOWS_UNTIL,
                    "package_files": _QWEN4_PACKAGES["qwen4"],
                },
                "qwen4-35b-a3b-iq4-xs": {
                    "provider": "llama-cpp-local",
                    "model": IQ4_XS_MODEL,
                    "revision": IQ4_XS_REVISION,
                    "model_path": "~/.local/share/sakura/models/qwen4-iq4-xs/qwen4-iq4-xs-00001-of-00002.gguf",
                    "context_length": 8192,
                    "context_extended": 16384,
                    "quantization": "UD-IQ4_XS",
                    "license": _QWEN4_LICENSE,
                    "knows_until": _QWEN4_KNOWS_UNTIL,
                    "package_files": _QWEN4_PACKAGES["qwen4-iq4-xs"],
                },
                "qwen3-embedding-local": {
                    "provider": "openai-local",
                    "model": "qwen3-embedding",
                    "context_length": 8192,
                },
                "whisper-local": {
                    "provider": "openai-local",
                    "model": "whisper.cpp",
                    "context_length": 8192,
                },
            },
            "roles": {
                "primary": "qwen4-35b-a3b",
                "coding": "qwen4-35b-a3b",
                "fast": "qwen4-35b-a3b",
                "heavy": "qwen4-35b-a3b",
                "embeddings": "qwen3-embedding-local",
                "vision": "qwen4-35b-a3b",
                "speech": "whisper-local",
            },
        },
        "assistant": {
            "language": "auto",  # auto | english | nepali
            "style": "concise",  # concise | normal | detailed
            "active_projects": [],
            "persona": "",  # installed persona/skill name; empty = none
            "reasoning_effort": "default",  # default | none | minimal | low | medium | high
        },
        "policy": {"approval_ttl_seconds": 600},
        "planner": {"max_steps": 4, "max_tool_output_chars": 12000, "ask_timeout_s": 300.0},
        "jobs": {"poll_interval": 1.0, "default_timeout_s": 300.0},
        "privacy": {"memory_default_ttl_days": 0, "conversation_retention_days": 0},
        "gateway": {
            "page_lines": 20,
            "width": 88,
            "style": "auto",
            "preload_model": True,
            "reasoning": "summary",  # off | summary | full
            "control_o": True,  # Ctrl+O opens the reasoning panel at a terminal prompt
        },
        # Looking things up: "off", "ask" (one approval for each conversation) or "on". Searches go to a SearXNG on this computer.
        "web": {"mode": "off", "search_url": "http://127.0.0.1:8888"},
        # The window next to the user (sakura browser setup): "off" or "ask". Patchright's Chromium, or an installed Google Chrome.
        "browser": {"mode": "off", "channel": "chromium"},
        # Reading the screen with OCR (sakura screen): "off" or "ask" (exact approval every capture; no image is kept).
        "screen": {"mode": "off"},
        # Talking (sakura talk, sakura listen): whether answers and reminders are read out, with which voice, and what she is called.
        "voice": {"reply": "off", "reminders": "off", "voice": "bella", "speed": "normal", "name": "sakura"},
        "session": {
            "allow_capabilities": [],
            "max_model_calls_per_ask": 0,
            "max_tool_calls_per_ask": 0,
            "max_mutating_calls_per_ask": 0,
            "max_task_calls": 0,
            "rate_window_seconds": 60,
            "max_model_calls_per_window": 0,
            "max_tool_calls_per_window": 0,
            "max_mutating_calls_per_window": 0,
        },
    }


def is_loopback_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class ProviderConfig:
    id: str
    type: str
    base_url: str
    locality: str = "local"
    timeout_s: float = 120.0
    binary: str | None = None
    model_path: str | None = None
    api_key_env: str | None = None
    extra_body: dict[str, Any] = field(default_factory=dict)

    @property
    def is_local(self) -> bool:
        return self.locality == "local"


@dataclass(frozen=True)
class ModelPackageFile:
    path: str
    sha256: str
    size_bytes: int
    role: str = "model"

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "role": self.role,
        }


@dataclass(frozen=True)
class ModelEntry:
    name: str
    provider: str
    model: str
    revision: str | None = None
    model_path: str | None = None
    context_length: int = 8192
    context_extended: int = 16384
    quantization: str | None = None
    license: str | None = None
    knows_until: str | None = None  # YYYY-MM: the last month it knows events of
    package_files: tuple[ModelPackageFile, ...] = ()


@dataclass(frozen=True)
class Config:
    providers: dict[str, ProviderConfig]
    catalog: dict[str, ModelEntry]
    roles: dict[str, str]
    default_role: str = "primary"
    context_mode: str = "default"
    inference_profile: str = DEFAULT_PROFILE
    approval_ttl_seconds: int = 600
    planner_max_steps: int = 4
    max_tool_output_chars: int = 12000
    ask_timeout_s: float = 300.0
    job_poll_interval: float = 1.0
    job_default_timeout_s: float = 300.0
    memory_default_ttl_days: int = 0
    conversation_retention_days: int = 0
    gateway_page_lines: int = 20
    gateway_width: int = 88
    gateway_style: str = "auto"  # "plain" turns colour, live status and markdown off
    gateway_preload_model: bool = True
    gateway_reasoning: str = "summary"
    gateway_control_o: bool = True
    assistant_language: str = "auto"
    assistant_style: str = "concise"
    assistant_active_projects: tuple[str, ...] = ()
    assistant_persona: str = ""
    assistant_reasoning_effort: str = "default"
    web_mode: str = "off"
    web_search_url: str = "http://127.0.0.1:8888"
    browser_mode: str = "off"
    browser_channel: str = "chromium"
    screen_mode: str = "off"
    voice_reply: str = "off"
    voice_reminders: str = "off"
    voice_voice: str = "bella"
    voice_speed: str = "normal"
    voice_name: str = "sakura"
    session_defaults: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)

    def provider_for_model(self, model_name: str) -> ProviderConfig:
        entry = self.catalog[model_name]
        return self.providers[entry.provider]

    def role_model(self, role: str) -> ModelEntry:
        if role not in self.roles:
            raise ConfigError(f"unknown model role: {role} (known: {', '.join(ROLE_NAMES)})")
        category = self.roles[role]
        if not category:
            raise ConfigError(f"model role {role!r} is not configured")
        if category not in self.catalog:
            raise ConfigError(f"role {role!r} references unknown catalog entry {category!r}")
        return self.catalog[category]

    def role_context_length(self, role: str, extended_context: bool | None = None) -> int:
        entry = self.role_model(role)
        use_extended = (extended_context is True) or (
            extended_context is None and self.context_mode == "extended"
        )
        return entry.context_extended if use_extended else entry.context_length

    def to_dict(self) -> dict[str, Any]:
        return {
            "models": {
                "default_role": self.default_role,
                "context_mode": self.context_mode,
                "inference_profile": self.inference_profile,
                "providers": {
                    pid: {
                        "type": p.type,
                        "base_url": p.base_url,
                        "locality": p.locality,
                        "timeout_s": p.timeout_s,
                        **({"binary": p.binary} if p.binary else {}),
                        **({"model_path": p.model_path} if p.model_path else {}),
                        **({"api_key_env": p.api_key_env} if p.api_key_env else {}),
                        **({"extra_body": p.extra_body} if p.extra_body else {}),
                    }
                    for pid, p in self.providers.items()
                },
                "catalog": {
                    name: {
                        "provider": m.provider,
                        "model": m.model,
                        **({"revision": m.revision} if m.revision else {}),
                        **({"model_path": m.model_path} if m.model_path else {}),
                        "context_length": m.context_length,
                        "context_extended": m.context_extended,
                        **({"quantization": m.quantization} if m.quantization else {}),
                        **({"license": m.license} if m.license else {}),
                        **({"knows_until": m.knows_until} if m.knows_until else {}),
                        **(
                            {"package_files": [item.to_dict() for item in m.package_files]}
                            if m.package_files
                            else {}
                        ),
                    }
                    for name, m in self.catalog.items()
                },
                "roles": dict(self.roles),
            },
            "policy": {"approval_ttl_seconds": self.approval_ttl_seconds},
            "planner": {
                "max_steps": self.planner_max_steps,
                "max_tool_output_chars": self.max_tool_output_chars,
                "ask_timeout_s": self.ask_timeout_s,
            },
            "jobs": {
                "poll_interval": self.job_poll_interval,
                "default_timeout_s": self.job_default_timeout_s,
            },
            "privacy": {
                "memory_default_ttl_days": self.memory_default_ttl_days,
                "conversation_retention_days": self.conversation_retention_days,
            },
            "gateway": {
                "page_lines": self.gateway_page_lines,
                "width": self.gateway_width,
                "style": self.gateway_style,
                "preload_model": self.gateway_preload_model,
                "reasoning": self.gateway_reasoning,
                "control_o": self.gateway_control_o,
            },
            "assistant": {
                "language": self.assistant_language,
                "style": self.assistant_style,
                "active_projects": list(self.assistant_active_projects),
                "persona": self.assistant_persona,
                "reasoning_effort": self.assistant_reasoning_effort,
            },
            "web": {"mode": self.web_mode, "search_url": self.web_search_url},
            "browser": {"mode": self.browser_mode, "channel": self.browser_channel},
            "screen": {"mode": self.screen_mode},
            "voice": {name: getattr(self, f"voice_{name}") for name in ("reply", "reminders", "voice", "speed", "name")},
            "session": dict(self.session_defaults),
        }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _known(table: dict[str, Any], names: Iterable[str], where: str = "") -> None:
    """A misspelt setting would otherwise be ignored, and the default used without a word."""
    names = list(names)
    for name in table:
        if name not in names:
            close = difflib.get_close_matches(str(name), names, 1)
            raise ConfigError(f"unknown setting {where}{name}" + (f" (did you mean {close[0]}?)" if close else ""))


def _number(table: dict[str, Any], where: str, name: str, default: int | float) -> Any:
    """A number of the type of its default."""
    value = table.get(name, default)
    whole = isinstance(default, int)
    if isinstance(value, bool) or not isinstance(value, int if whole else (int, float)) or not math.isfinite(value):
        raise ConfigError(f"{where}.{name} must be a {'whole ' if whole else ''}number")
    return value if whole else float(value)


def _require_dict(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be a table/object")
    return value


def _parse_provider(pid: str, data: Any) -> ProviderConfig:
    item = _require_dict(data, f"models.providers.{pid}")
    _known(item, [each.name for each in fields(ProviderConfig) if each.name != "id"], f"models.providers.{pid}.")
    ptype = item.get("type")
    if ptype not in PROVIDER_TYPES:
        raise ConfigError(f"provider {pid!r} has unsupported type {ptype!r} (supported: {', '.join(PROVIDER_TYPES)})")
    base_url = str(item.get("base_url", "")).strip().rstrip("/")
    if not base_url:
        raise ConfigError(f"provider {pid!r} requires base_url")
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ConfigError(f"provider {pid!r} base_url must be an http(s) URL")
    locality = str(item.get("locality", "local"))
    if locality not in LOCALITIES:
        raise ConfigError(f"provider {pid!r} locality must be one of {LOCALITIES}")
    if ptype == "cloud_openai_compatible" and locality != "cloud":
        raise ConfigError(f"provider {pid!r} cloud type requires locality='cloud'")
    if locality == "local" and not is_loopback_url(base_url):
        raise ConfigError(
            f"local provider {pid!r} base_url must be loopback (127.0.0.1/localhost/::1); got {base_url!r}"
        )
    if locality == "cloud" and ptype == "cloud_openai_compatible":
        if not item.get("api_key_env"):
            # Key is optional for local auth-free gateways, but cloud must be deliberate.
            pass
    timeout_s = _number(item, f"models.providers.{pid}", "timeout_s", 120.0)
    if timeout_s <= 0:
        raise ConfigError(f"provider {pid!r} timeout_s must be positive")
    extra_body = item.get("extra_body", {})
    if not isinstance(extra_body, dict):
        raise ConfigError(f"provider {pid!r} extra_body must be a table/object")
    return ProviderConfig(
        id=pid,
        type=ptype,
        base_url=base_url,
        locality=locality,
        timeout_s=timeout_s,
        binary=item.get("binary"),
        model_path=item.get("model_path"),
        api_key_env=item.get("api_key_env"),
        extra_body=extra_body,
    )


def _parse_sha256(value: Any, context: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{context} sha256 must be a string")
    text = value.strip().lower()
    if text.startswith("sha256:"):
        text = text[7:]
    if not SHA256_RE.fullmatch(text):
        raise ConfigError(f"{context} sha256 must be 64 hex characters (optional sha256: prefix)")
    return text


def _parse_package_files(name: str, raw: Any) -> tuple[ModelPackageFile, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"catalog entry {name!r} package_files must be a non-empty array")
    files: list[ModelPackageFile] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        context = f"catalog entry {name!r} package_files[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{context} must be a table/object")
        _known(item, [each.name for each in fields(ModelPackageFile)], f"models.catalog.{name}.package_files.")
        path_raw = item.get("path")
        if not isinstance(path_raw, str) or not path_raw.strip():
            raise ConfigError(f"{context}.path must be a non-empty relative path")
        path_text = path_raw.strip()
        rel = Path(path_text)
        if rel.is_absolute() or path_text.startswith("~") or ".." in rel.parts:
            raise ConfigError(
                f"{context}.path must be relative to the primary model_path directory without '..': {path_text!r}"
            )
        normalized_path = rel.as_posix()
        if normalized_path in ("", ".") or normalized_path.startswith("../"):
            raise ConfigError(f"{context}.path must name a package file: {path_text!r}")
        if normalized_path in seen:
            raise ConfigError(f"{context}.path duplicates another package file: {normalized_path!r}")
        seen.add(normalized_path)
        sha256 = _parse_sha256(item.get("sha256"), context)
        size_raw = item.get("size_bytes")
        if isinstance(size_raw, bool) or not isinstance(size_raw, int) or size_raw <= 0:
            raise ConfigError(f"{context}.size_bytes must be a positive integer")
        role_raw = item.get("role", "model")
        if not isinstance(role_raw, str) or not role_raw.strip():
            raise ConfigError(f"{context}.role must be a non-empty string")
        files.append(
            ModelPackageFile(
                path=normalized_path,
                sha256=sha256,
                size_bytes=size_raw,
                role=role_raw.strip(),
            )
        )
    return tuple(files)


def _parse_model_entry(name: str, data: Any, providers: dict[str, ProviderConfig]) -> ModelEntry:
    item = _require_dict(data, f"models.catalog.{name}")
    _known(item, [each.name for each in fields(ModelEntry) if each.name != "name"], f"models.catalog.{name}.")
    provider = item.get("provider")
    if provider not in providers:
        raise ConfigError(f"catalog entry {name!r} references unknown provider {provider!r}")
    model = item.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ConfigError(f"catalog entry {name!r} requires non-empty model")
    context_length = _number(item, f"models.catalog.{name}", "context_length", 8192)
    context_extended = _number(item, f"models.catalog.{name}", "context_extended", max(16384, context_length))
    if context_length < 512 or context_extended < context_length:
        raise ConfigError(f"catalog entry {name!r} has invalid context lengths")
    revision = item.get("revision")
    if revision is not None and not isinstance(revision, str):
        raise ConfigError(f"catalog entry {name!r} revision must be a string")
    model_path = item.get("model_path")
    if model_path is not None and (not isinstance(model_path, str) or not model_path.strip()):
        raise ConfigError(f"catalog entry {name!r} model_path must be a non-empty string")
    license_raw = item.get("license")
    if license_raw is not None and (
        not isinstance(license_raw, str) or not license_raw.strip()
    ):
        raise ConfigError(f"catalog entry {name!r} license must be a non-empty string")
    license_value = license_raw.strip() if isinstance(license_raw, str) else None
    knows_until = item.get("knows_until")
    if knows_until is not None and not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", str(knows_until)):
        raise ConfigError(f"catalog entry {name!r} knows_until must be a month such as \"2025-10\"")
    package_files: tuple[ModelPackageFile, ...] = ()
    if "package_files" in item:
        package_files = _parse_package_files(name, item.get("package_files"))
        if not model_path:
            raise ConfigError(
                f"catalog entry {name!r} package_files requires model_path"
            )
    return ModelEntry(
        name=name,
        provider=provider,
        model=model.strip(),
        revision=revision,
        model_path=model_path,
        context_length=context_length,
        context_extended=context_extended,
        quantization=item.get("quantization"),
        license=license_value,
        knows_until=knows_until,
        package_files=package_files,
    )


def config_from_dict(data: dict[str, Any]) -> Config:
    defaults = _default_dict()
    merged = _deep_merge(defaults, data)
    _known(merged, defaults)
    for section, known in defaults.items():
        _known(_require_dict(merged[section], section), known, f"{section}.")
    models = merged["models"]
    providers_raw = _require_dict(models.get("providers"), "models.providers")
    providers = {pid: _parse_provider(pid, pdata) for pid, pdata in providers_raw.items()}
    catalog_raw = _require_dict(models.get("catalog"), "models.catalog")
    catalog = {
        name: _parse_model_entry(name, mdata, providers)
        for name, mdata in catalog_raw.items()
    }
    roles_raw = _require_dict(models.get("roles"), "models.roles")
    unknown_roles = sorted(set(roles_raw) - set(ROLE_NAMES))
    if unknown_roles:
        raise ConfigError(f"unknown model role(s): {', '.join(unknown_roles)}")
    roles: dict[str, str] = {}
    for role in ROLE_NAMES:
        value = roles_raw.get(role, "")
        if not isinstance(value, str):
            raise ConfigError(f"model role {role!r} must be a catalog entry name string")
        if value and value not in catalog:
            raise ConfigError(f"model role {role!r} references unknown catalog entry {value!r}")
        roles[role] = value
    default_role = str(models.get("default_role", "primary"))
    if default_role not in ROLE_NAMES:
        raise ConfigError(f"default_role must be one of {ROLE_NAMES}")
    context_mode = str(models.get("context_mode", "default"))
    if context_mode not in ("default", "extended"):
        raise ConfigError("models.context_mode must be 'default' (the model's context_length) or 'extended' (its context_extended)")
    inference_profile = str(models.get("inference_profile", DEFAULT_PROFILE))
    if inference_profile not in PROFILES:
        raise ConfigError(
            f"models.inference_profile must be one of: {', '.join(sorted(PROFILES))}"
        )
    assistant, policy, planner, jobs, privacy, gateway, session_raw = (
        merged[section]
        for section in ("assistant", "policy", "planner", "jobs", "privacy", "gateway", "session")
    )
    assistant_language = assistant.get("language", "auto")
    if assistant_language not in ("auto", "english", "nepali"):
        raise ConfigError("assistant.language must be one of: auto, english, nepali")
    assistant_style = assistant.get("style", "concise")
    if assistant_style not in ("concise", "normal", "detailed"):
        raise ConfigError("assistant.style must be one of: concise, normal, detailed")
    active_raw = assistant.get("active_projects", [])
    if not isinstance(active_raw, list) or len(active_raw) > 20:
        raise ConfigError("assistant.active_projects must be a list of at most 20 folders")
    active_projects: list[str] = []
    for item in active_raw:
        if not isinstance(item, str) or not item.strip() or "\x00" in item or len(item) > 1024:
            raise ConfigError("assistant.active_projects entries must be non-empty paths")
        raw = item.strip()
        if not raw.startswith("~") and not Path(raw).is_absolute():
            raise ConfigError("assistant.active_projects entries must be absolute or start with ~")
        resolved = str(Path(raw).expanduser().resolve(strict=False))
        if resolved not in active_projects:
            active_projects.append(resolved)
    persona_raw = assistant.get("persona", "")
    if not isinstance(persona_raw, str):
        raise ConfigError("assistant.persona must be a persona name string or empty")
    assistant_persona = persona_raw.strip()
    if assistant_persona and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", assistant_persona):
        raise ConfigError(
            "assistant.persona must start with a letter or digit and use letters, digits, '_', '-' or '.' (max 64)"
        )
    ttl = _number(policy, "policy", "approval_ttl_seconds", 600)
    if ttl <= 0:
        raise ConfigError("policy.approval_ttl_seconds must be positive")
    max_steps = _number(planner, "planner", "max_steps", 4)
    if max_steps < 1:
        raise ConfigError("planner.max_steps must be >= 1")
    ask_timeout_s = _number(planner, "planner", "ask_timeout_s", 300.0)
    if ask_timeout_s <= 0:
        raise ConfigError("planner.ask_timeout_s must be positive")
    max_tool_output_chars = _number(planner, "planner", "max_tool_output_chars", 12000)
    if max_tool_output_chars < 1000:
        raise ConfigError("planner.max_tool_output_chars must be >= 1000")
    poll_interval = _number(jobs, "jobs", "poll_interval", 1.0)
    default_timeout_s = _number(jobs, "jobs", "default_timeout_s", 300.0)
    if poll_interval <= 0 or default_timeout_s <= 0:
        raise ConfigError("jobs.poll_interval and jobs.default_timeout_s must be positive")
    memory_default_ttl_days = _number(privacy, "privacy", "memory_default_ttl_days", 0)
    conversation_retention_days = _number(privacy, "privacy", "conversation_retention_days", 0)
    if memory_default_ttl_days < 0 or conversation_retention_days < 0:
        raise ConfigError("privacy retention values must be >= 0 (0 means opt-in only)")
    gateway_page_lines = _number(gateway, "gateway", "page_lines", 20)
    gateway_width = _number(gateway, "gateway", "width", 88)
    if gateway_page_lines < 1:
        raise ConfigError("gateway.page_lines must be >= 1")
    if gateway_width < 40 or gateway_width > 200:
        raise ConfigError("gateway.width must be between 40 and 200")
    gateway_style = gateway.get("style", "auto")
    if gateway_style not in ("auto", "plain"):
        raise ConfigError('gateway.style must be "auto" or "plain"')
    gateway_preload_model = gateway.get("preload_model", True)
    if not isinstance(gateway_preload_model, bool):
        raise ConfigError("gateway.preload_model must be true or false")
    gateway_reasoning = gateway.get("reasoning", "summary")
    if gateway_reasoning not in ("off", "summary", "full"):
        raise ConfigError("gateway.reasoning must be one of: off, summary, full")
    gateway_control_o = gateway.get("control_o", True)
    if not isinstance(gateway_control_o, bool):
        raise ConfigError("gateway.control_o must be true or false")
    assistant_reasoning_effort = assistant.get("reasoning_effort", "default")
    if assistant_reasoning_effort not in ("default", "none", "minimal", "low", "medium", "high"):
        raise ConfigError(
            "assistant.reasoning_effort must be one of: default, none, minimal, low, medium, high"
        )
    web = merged["web"]
    web_mode, web_search_url = web.get("mode"), web.get("search_url")
    if web_mode not in WEB_MODES:
        raise ConfigError(f"web.mode must be one of: {', '.join(WEB_MODES)}")
    if not isinstance(web_search_url, str) or not is_loopback_url(web_search_url):
        raise ConfigError("web.search_url must be a search service on this computer, for example http://127.0.0.1:8888")
    browser_mode, browser_channel = merged["browser"].get("mode"), merged["browser"].get("channel")
    if browser_mode not in BROWSER_MODES:
        raise ConfigError(f"browser.mode must be one of: {', '.join(BROWSER_MODES)}")
    if browser_channel not in BROWSER_CHANNELS:
        raise ConfigError(f"browser.channel must be one of: {', '.join(BROWSER_CHANNELS)}")
    screen_mode = merged["screen"].get("mode")
    if screen_mode not in SCREEN_MODES:
        raise ConfigError(f"screen.mode must be one of: {', '.join(SCREEN_MODES)}")
    talking = merged["voice"]
    for name, choices in VOICE_CHOICES.items():
        if talking.get(name) not in choices:
            raise ConfigError(f"voice.{name} must be one of: {', '.join(choices)}")
    if not isinstance(talking.get("name"), str) or not re.fullmatch(r"[a-z]{4,20}", talking["name"].lower()):
        raise ConfigError("voice.name must be one word of 4 to 20 letters")
    allow_caps_raw = session_raw.get("allow_capabilities", [])
    if not isinstance(allow_caps_raw, list) or not all(
        isinstance(item, str) and item.strip() for item in allow_caps_raw
    ):
        raise ConfigError("session.allow_capabilities must be a list of non-empty capability ids")
    session_numeric = {}
    for key in (
        "max_model_calls_per_ask",
        "max_tool_calls_per_ask",
        "max_mutating_calls_per_ask",
        "max_task_calls",
        "max_model_calls_per_window",
        "max_tool_calls_per_window",
        "max_mutating_calls_per_window",
        "rate_window_seconds",
    ):
        value = session_raw.get(key, _default_dict()["session"][key])
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"session.{key} must be an integer")
        minimum = 1 if key == "rate_window_seconds" else 0
        if value < minimum:
            raise ConfigError(f"session.{key} must be >= {minimum}")
        session_numeric[key] = value
    session_defaults = {
        "allow_capabilities": [item.strip() for item in allow_caps_raw],
        **session_numeric,
    }
    return Config(
        providers=providers,
        catalog=catalog,
        roles=roles,
        default_role=default_role,
        context_mode=context_mode,
        inference_profile=inference_profile,
        approval_ttl_seconds=ttl,
        planner_max_steps=max_steps,
        max_tool_output_chars=max_tool_output_chars,
        ask_timeout_s=ask_timeout_s,
        job_poll_interval=poll_interval,
        job_default_timeout_s=default_timeout_s,
        memory_default_ttl_days=memory_default_ttl_days,
        conversation_retention_days=conversation_retention_days,
        gateway_page_lines=gateway_page_lines,
        gateway_width=gateway_width,
        gateway_style=gateway_style,
        gateway_preload_model=gateway_preload_model,
        gateway_reasoning=gateway_reasoning,
        gateway_control_o=gateway_control_o,
        assistant_language=assistant_language,
        assistant_style=assistant_style,
        assistant_active_projects=tuple(active_projects),
        assistant_persona=assistant_persona,
        assistant_reasoning_effort=assistant_reasoning_effort,
        web_mode=web_mode,
        web_search_url=web_search_url.rstrip("/"),
        browser_mode=browser_mode,
        browser_channel=browser_channel,
        screen_mode=screen_mode,
        **{f"voice_{name}": str(talking[name]).lower() for name in ("reply", "reminders", "voice", "speed", "name")},
        session_defaults=session_defaults,
        raw=merged,
    )


def default_config() -> Config:
    return config_from_dict({})


def write_setting(path: Path, section: str, name: str, value: str) -> None:
    """Change one text setting in a settings file. Everything else in it stays as it is, comments too."""
    path = path.expanduser().resolve()  # the file itself, not a link to it
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    line, lines = f'{name} = "{value}"', text.splitlines()
    start = next((i for i, each in enumerate(lines) if re.fullmatch(rf"\s*\[\s*{section}\s*\]\s*(#.*)?", each)), None)
    if start is None:
        lines += [*([""] if lines else []), f"[{section}]", line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
        at = next((i for i in range(start + 1, end) if re.match(rf"\s*{name}\s*=", lines[i])), None)
        if at is None:
            lines.insert(start + 1, line)
        else:
            lines[at] = re.sub(r"=\s*(\"[^\"]*\"|'[^']*'|[^#\s]*)", f'= "{value}"', lines[at], count=1)
    changed = "\n".join(lines) + "\n"
    try:
        before = tomllib.loads(text)
        wanted = {**before, section: {**before.get(section, {}), name: value}}
        right = tomllib.loads(changed) == wanted
    except tomllib.TOMLDecodeError:
        right = False
    if not right:
        raise ConfigError(f"{path} is written in a way that Sakura cannot change safely. Put {line} under [{section}] there yourself")
    config_from_dict(wanted)
    atomic_write_text(path, changed)


def load_config(path: Path | str | None = None, *, missing_ok: bool = False) -> Config:
    """The settings in a file, or the defaults. `missing_ok` is for the usual place, which need not exist."""
    if path is None or (missing_ok and not Path(path).exists()):
        return default_config()
    p = Path(path)
    try:
        with p.open("rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"could not read config {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config {p} must be a TOML table")
    return config_from_dict(data)
