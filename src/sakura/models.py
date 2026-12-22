"""Model role resolution and availability reporting.

Roles come from one authoritative config. Resolution never silently switches models
or providers; cloud providers are only selected by explicit invocation.
"""

from dataclasses import dataclass
from typing import Any

from .config import Config, ModelEntry, ProviderConfig
from .providers import ModelProvider, ProviderError, build_provider


class ModelResolutionError(RuntimeError):
    pass


@dataclass
class ResolvedModel:
    role: str
    entry: ModelEntry
    provider_config: ProviderConfig
    provider: ModelProvider
    explicit_cloud: bool = False


@dataclass
class RoleStatus:
    role: str
    catalog_entry: str | None
    model: str | None
    revision: str | None
    provider_id: str | None
    provider_type: str | None
    locality: str | None
    base_url: str | None
    context_length: int | None
    context_extended: int | None
    quantization: str | None
    available: bool
    detail: str
    models_seen: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "catalog_entry": self.catalog_entry,
            "model": self.model,
            "revision": self.revision,
            "provider_id": self.provider_id,
            "provider_type": self.provider_type,
            "locality": self.locality,
            "base_url": self.base_url,
            "context_length": self.context_length,
            "context_extended": self.context_extended,
            "quantization": self.quantization,
            "available": self.available,
            "detail": self.detail,
            "models_seen": self.models_seen,
        }


class ModelRegistry:
    def __init__(self, config: Config):
        self.config = config

    def resolve(
        self,
        role: str | None = None,
        explicit_provider: str | None = None,
    ) -> ResolvedModel:
        role = role or self.config.default_role
        entry = self.config.role_model(role)
        provider_id = explicit_provider or entry.provider
        if provider_id not in self.config.providers:
            raise ModelResolutionError(
                f"unknown provider {provider_id!r} (configured: {', '.join(sorted(self.config.providers))})"
            )
        provider_config = self.config.providers[provider_id]
        explicit_cloud = provider_config.locality == "cloud"
        if explicit_cloud and explicit_provider is None:
            # A role must never resolve to cloud implicitly, even if someone edits config.
            raise ModelResolutionError(
                f"role {role!r} points at cloud provider {provider_id!r}; "
                f"invoke explicitly with --provider {provider_id}"
            )
        return ResolvedModel(
            role=role,
            entry=entry,
            provider_config=provider_config,
            provider=build_provider(provider_config),
            explicit_cloud=explicit_cloud,
        )

    def status(self, probe: bool = True, timeout_s: float = 1.2) -> list[RoleStatus]:
        results: list[RoleStatus] = []
        cache: dict[str, tuple[bool, str, list[str]]] = {}
        for role in sorted(self.config.roles):
            category = self.config.roles[role]
            if not category:
                results.append(
                    RoleStatus(
                        role=role,
                        catalog_entry=None,
                        model=None,
                        revision=None,
                        provider_id=None,
                        provider_type=None,
                        locality=None,
                        base_url=None,
                        context_length=None,
                        context_extended=None,
                        quantization=None,
                        available=False,
                        detail="no model configured for role",
                        models_seen=[],
                    )
                )
                continue
            entry = self.config.catalog[category]
            provider_config = self.config.providers[entry.provider]
            available = False
            detail = ""
            seen: list[str] = []
            if provider_config.locality == "cloud":
                available = False
                detail = "cloud provider not probed; requires explicit --provider invocation"
            elif not probe:
                available = False
                detail = "probe disabled"
            else:
                if provider_config.id not in cache:
                    try:
                        provider = build_provider(provider_config)
                        health = provider.health(timeout_s=timeout_s)
                        cache[provider_config.id] = (health.ok, health.detail, health.models)
                    except ProviderError as exc:
                        cache[provider_config.id] = (False, str(exc), [])
                ok, pdetail, seen = cache[provider_config.id]
                if not ok:
                    available = False
                    detail = pdetail
                elif seen:
                    model_ok = entry.model in seen or entry.model + ":latest" in seen
                    if model_ok:
                        available = True
                        detail = "model present"
                    else:
                        available = False
                        detail = f"provider reachable but model {entry.model!r} not present"
                else:
                    available = True
                    detail = "provider reachable (model list unavailable)"
            results.append(
                RoleStatus(
                    role=role,
                    catalog_entry=category,
                    model=entry.model,
                    revision=entry.revision,
                    provider_id=provider_config.id,
                    provider_type=provider_config.type,
                    locality=provider_config.locality,
                    base_url=provider_config.base_url,
                    context_length=entry.context_length,
                    context_extended=entry.context_extended,
                    quantization=entry.quantization,
                    available=available,
                    detail=detail,
                    models_seen=seen,
                )
            )
        return results

    def active_status(self, role: str | None = None, probe: bool = True) -> RoleStatus:
        role = role or self.config.default_role
        for status in self.status(probe=probe):
            if status.role == role:
                return status
        raise ModelResolutionError(f"unknown model role: {role}")
