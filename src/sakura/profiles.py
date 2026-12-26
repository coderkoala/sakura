"""Named direct-llama.cpp inference profiles.

A profile is a deterministic launch configuration for a loopback llama-server:
context length, memory fit/offload strategy, MoE placement/cache, prompt cache and
batch/thread settings. Sakura's model roles remain authoritative in config.toml;
profiles only describe how the local backend process is launched.
"""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class InferenceProfile:
    name: str
    description: str
    context_length: int = 8192
    fit: bool = True
    fit_target_mib: int = 768
    parallel: int = 1
    cache_reuse: int = 256
    threads: int = 8
    threads_batch: int = 16
    cpu_moe: bool = False
    n_gpu_layers: int | None = None
    n_cpu_moe: int | None = None
    moe_cache_mib: int | None = None
    moe_cache_cpu_share: float | None = None
    spec_type: str | None = None
    batch_size: int | None = None
    ubatch_size: int | None = None
    flash_attn: str = "on"
    cache_type_k: str = "q8_0"
    cache_type_v: str = "q8_0"
    # Unload the model after this many idle seconds, so an idle server does not hold ~7 GiB of VRAM.
    # The next request reloads it. 0 keeps the model loaded.
    sleep_idle_seconds: int = 1200
    extra_flags: tuple[str, ...] = ()

    def flags(self) -> list[str]:
        """Return llama-server flags after --model/--alias, without host/port."""
        args: list[str] = [
            "--host",
            "127.0.0.1",
            "--no-webui",
            "--offline",
            "--jinja",
            "--ctx-size",
            str(int(self.context_length)),
            "--flash-attn",
            self.flash_attn,
            "--cache-type-k",
            self.cache_type_k,
            "--cache-type-v",
            self.cache_type_v,
        ]
        if self.fit:
            args.extend(["--fit", "on", "--fit-target", str(int(self.fit_target_mib))])
        if self.cpu_moe:
            args.append("--cpu-moe")
        if self.n_gpu_layers is not None:
            args.extend(["-ngl", str(int(self.n_gpu_layers))])
        if self.n_cpu_moe is not None:
            args.extend(["--n-cpu-moe", str(int(self.n_cpu_moe))])
        if self.moe_cache_mib is not None:
            args.extend(["--moe-cache-mib", str(int(self.moe_cache_mib))])
        if self.moe_cache_cpu_share is not None:
            args.extend(["--moe-cache-cpu-share", str(self.moe_cache_cpu_share)])
        if self.spec_type:
            args.extend(["--spec-type", self.spec_type])
        if self.batch_size is not None:
            args.extend(["--batch-size", str(int(self.batch_size))])
        if self.ubatch_size is not None:
            args.extend(["--ubatch-size", str(int(self.ubatch_size))])
        if self.parallel != 1:
            args.extend(["--parallel", str(int(self.parallel))])
        elif self.parallel == 1:
            args.extend(["--parallel", "1"])
        if self.cache_reuse:
            args.extend(["--cache-reuse", str(int(self.cache_reuse))])
        args.extend(["--threads", str(int(self.threads)), "--threads-batch", str(int(self.threads_batch))])
        if self.sleep_idle_seconds > 0:
            args.extend(["--sleep-idle-seconds", str(int(self.sleep_idle_seconds))])
        args.extend(self.extra_flags)
        return args

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "context_length": self.context_length,
            "fit": self.fit,
            "fit_target_mib": self.fit_target_mib,
            "parallel": self.parallel,
            "cache_reuse": self.cache_reuse,
            "threads": self.threads,
            "threads_batch": self.threads_batch,
            "cpu_moe": self.cpu_moe,
            "n_gpu_layers": self.n_gpu_layers,
            "n_cpu_moe": self.n_cpu_moe,
            "moe_cache_mib": self.moe_cache_mib,
            "moe_cache_cpu_share": self.moe_cache_cpu_share,
            "spec_type": self.spec_type,
            "batch_size": self.batch_size,
            "ubatch_size": self.ubatch_size,
            "flash_attn": self.flash_attn,
            "cache_type_k": self.cache_type_k,
            "cache_type_v": self.cache_type_v,
            "sleep_idle_seconds": self.sleep_idle_seconds,
            "extra_flags": list(self.extra_flags),
        }


PROFILES: dict[str, InferenceProfile] = {
    "fit-auto-8k": InferenceProfile(
        name="fit-auto-8k",
        description="Automatic fit on 8 GiB VRAM without MoE expert cache; 8K context, 8/16 threads, 1 slot, prompt cache reuse.",
        context_length=8192,
    ),
    "fit-auto-16k": InferenceProfile(
        name="fit-auto-16k",
        description="Explicit 16K context with automatic fit; otherwise same as fit-auto-8k.",
        context_length=16384,
    ),
    "expert-cache-32k": InferenceProfile(
        name="expert-cache-32k",
        description="Default: automatic fit + 3 GiB MoE expert cache (~7 GiB VRAM), 32K context at the speed of 8K.",
        context_length=32768,
        moe_cache_mib=3072,
    ),
    "expert-cache-64k": InferenceProfile(
        name="expert-cache-64k",
        description="Like expert-cache-32k with 64K context; writes about 15 % slower.",
        context_length=65536,
        moe_cache_mib=3072,
    ),
    "expert-cache-8k": InferenceProfile(
        name="expert-cache-8k",
        description="Automatic fit + 3 GiB MoE expert cache (~7 GiB VRAM), 8K context. The default until 26 December 2026.",
        context_length=8192,
        moe_cache_mib=3072,
    ),
    "cpu-moe-8k": InferenceProfile(
        name="cpu-moe-8k",
        description="Keep all MoE experts on CPU (-ngl 99 --cpu-moe) to free GPU memory; 8K context.",
        context_length=8192,
        cpu_moe=True,
        n_gpu_layers=99,
    ),
}

DEFAULT_PROFILE = "expert-cache-32k"


def get_profile(name: str | None = None) -> InferenceProfile:
    key = name or DEFAULT_PROFILE
    if key not in PROFILES:
        raise ValueError(
            f"unknown inference profile {key!r}; available: {', '.join(sorted(PROFILES))}"
        )
    return PROFILES[key]
