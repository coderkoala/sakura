# R5.1 Broad MoE / Quantisation Profile Sweep

Date: 2026-12-21 to 2026-12-22
Backend: direct pinned CUDA `llama.cpp` v1.2.0 (`~/.local/opt/llama.cpp/v1.2.0/bin/llama-server`)
Hardware: AMD Ryzen 7 8845HS 8C/16T, **30.65 GiB usable RAM**, 64 GiB swap, RTX 4060 Laptop 8 GiB VRAM.
Raw data:
- `docs/rebuild/bench-results/sweep/q4_k_m/` (Q4_K_M screening profiles)
- `docs/rebuild/bench-results/sweep/quant/iq4_xs/` and `.../iq3_xxs/` (quant screening)
- `docs/rebuild/bench-results/finalists/` (full suite + capability gates)
- `docs/rebuild/bench-results/capability-benchmark.json` (Q4_K_M gate)
- `docs/rebuild/bench-results/finalists/iq3_xxs/capability-gate.json` (IQ3_XXS gate)
- `docs/rebuild/bench-results/finalists/iq4_xs/capability-gate.json` (IQ4_XS gate)
Script: `scripts/run_inference_sweep.py` (broad grid screening), `scripts/benchmark_inference.py`
(full code/tool suite), `scripts/benchmark_capabilities.py` (live capability/safety gate).

## 1. Model bytes acquired and verified

The shared second shard (`sha256:419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4`,
11,520,258,240 bytes) and projector (`db3ccef7…`, 902,822,144 bytes) were already preserved in
the neutral store. The missing first shards were downloaded directly from the model
registry and SHA-256 verified:

| Quant | First-shard digest | First-shard size | Neutral store path |
| --- | --- | ---: | --- |
| `UD-Q4_K_M` | `sha256:b565fa2e0fab71d01e987948ac17048089072b2dbbf97dfa4d137088141997e0` | 23,664,328,800 | `~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf` |
| `UD-IQ4_XS` | `sha256:4870d37aadc34474bbe00b3013c33a3b43cb5cfb61201227da5ba8a64060a0df` | 20,516,282,464 | `~/.local/share/sakura/models/qwen4-iq4-xs/qwen4-iq4-xs-00001-of-00002.gguf` |
| `UD-IQ3_XXS` | `sha256:3a85f7f0f05de65cd2fded85d732eddeba26f4a8c5039ecc1ccc8911f3963834` | 17,214,963,808 | `~/.local/share/sakura/models/qwen4-iq3-xxs/qwen4-iq3-xxs-00001-of-00002.gguf` |

Total model footprints: Q4_K_M 35.18 GB, IQ4_XS 32.04 GB, IQ3_XXS 28.74 GB (plus shared projector
0.86 GB). Q4_K_M and IQ4_XS exceed the 30.65 GiB usable RAM; IQ3_XXS fits in RAM (plus OS pressure).

## 2. Broad screening grid (Q4_K_M)

Screening workload: short + warm-cache + 959-token long prompt; server-reported prompt/gen
rates. Because Q4_K_M is larger than RAM, measurements showed page-cache/IO variance
(e.g. baseline printing prompt 47.8–200.5 tok/s across runs), so the values below are screening
signals, not precision claims; treated as directional and followed by full-suite finalists.

| Profile | Warm TTFT | Warm gen | Long prompt (prompt / gen) | VRAM / swap peak | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| `fit-auto-8k` (baseline) | 0.46 s | 32.2 tok/s | 200.5 / 31.3 tok/s (core); 47.8 / 21.4 (tune rerun); full: 126.9 / 31.9 | 6890 MiB / 3.1–3.2 GiB | Current default; variable due >RAM paging |
| `moe-cache-fit-1024` | 0.55 s | 26.8 | 203.1 / 21.9 | 7032 / 3.9 | Worse |
| `moe-cache-fit-2048` | 0.47 s | 31.3 | 268.0 / 27.9 | 6993 / 3.1 | Good |
| `moe-cache-fit-3072` | 0.54 s | 32.3 | 274.5 / 30.7 | 7118 / 3.4 | Strong; exposed as `expert-cache-8k` profile |
| `moe-cache-fit-4096` | 0.55 s | 26.6 | 242.3 / 23.8 | 7118 / 3.1 | Worse than 3072 |
| `cpu-moe-cache-1024` | 0.60 s | 23.8 | 208.4 / 20.8 | 4341 / 3.1 | Low VRAM alternative |
| `cpu-moe-cache-2048` | 0.51 s | 28.3 | 249.5 / 25.0 | 5363 / 3.5 | Low VRAM alternative |
| `cpu-moe-cache-3072` | 0.42 s | 34.9 | 223.9 / 29.0 | 6386 / 3.1 | Good low-VRAM tradeoff |
| `n-cpu-moe-16` | – | – | load failed | – | Too many experts on GPU (OOM) |
| `n-cpu-moe-24` | – | – | load failed | – | Load failure |
| `n-cpu-moe-32` | 0.48 s | 34.1 | long request failed | 7762 / 3.6 | Near-VRAM ceiling; unstable |
| `n-cpu-moe-40` | 0.55 s | 30.4 | 280.4 / 30.5 | 3293 / 3.1 | Excellent low-VRAM profile |
| `ubatch-128` | 0.61 s | 33.0 | 123.1 / 29.4 | 7100 / 3.6 | Prompt processing slower |
| `ubatch-256` | 1.11 s | 31.2 | 159.1 / 33.0 | 7093 / 3.3 | Prompt processing slower |
| `ubatch-1024` | 0.50 s | 30.9 | 276.6 / 32.3 | 7006 / 3.2 | okay |
| `threads-12` | 0.52 s | 32.5 | 356.8 / 32.4 | 6906 / 3.3 | Promising for Q4 |
| `threads-16` | 0.76 s | 16.7 | 369.7 / 17.0 | 6906 / 3.2 | Generation regression; avoid 16 generation threads |
| `batch-4096` | 0.45 s | 32.7 | 377.3 / 33.1 | 6897 / 3.2 | Promising |
| `ctx16k` | 0.45 s | 33.1 | 385.8 / 33.3 | 7004 / 3.2 | Explicit 16K works |
| `mtp` | 0.41 s | 40.7 | 355.9 / 23.0 | 7051 / 3.2 | Short decode gain but long decode regression; not default |

## 3. Quantisation results

### Screening (quant-core grid)

| Model / profile | Warm TTFT | Warm gen | Long prompt (prompt / gen) | VRAM | Full capability tools |
| --- | ---: | ---: | ---: | ---: | --- |
| IQ4_XS `fit-auto-8k` | 0.42 s | 36.2 | 312.6 / 36.8 | 6985 MiB | – |
| IQ4_XS `fit-auto-16k` | 0.41 s | 37.0 | 445.0 / 37.8 | 7087 | – |
| IQ4_XS `cpu-moe-8k` | 0.45 s | 33.5 | 376.7 / 34.0 | **2821** | – |
| IQ4_XS `moe-cache-fit-2048` | 0.38 s | 39.4 | 458.1 / 35.5 | 7096 | – |
| IQ4_XS `moe-cache-fit-3072` | 0.27 s | **60.8** | 468.1 / 38.6 | 7022 | – |
| IQ3_XXS `fit-auto-8k` | 0.41 s | 36.7 | 489.0 / 37.9 | 7020 | – |
| IQ3_XXS `fit-auto-16k` | 0.44 s | 37.7 | 519.0 / 37.2 | 7028 | – |
| IQ3_XXS `cpu-moe-8k` | 0.46 s | 33.2 | 421.4 / 34.0 | **2930** | – |
| IQ3_XXS `moe-cache-fit-2048` | 0.32 s | 46.8 | 530.2 / 39.3 | 7044 | – |
| IQ3_XXS `moe-cache-fit-3072` | 0.27 s | **56.4** | 547.9 / 42.0 | 7048 | – |

### Full finalist suite (`benchmark_inference.py`: short/cache/code/long + 6 tool tasks)

| Model / profile | Short cold wall / TTFT | Warm gen | Code wall / gen | Long prompt wall / prompt / gen | Tool suite | VRAM |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| Q4_K_M `fit-auto-8k` | 1.79 s / 1.76 s | 31.9 tok/s | 10.78 s / 29.9 tok/s | 9.20 s / 126.9 tok/s / 31.9 tok/s | 6/6 valid, 6/6 policy/verify | 6881 MiB |
| IQ4_XS `moe-cache-fit-3072` | 10.43 s / 10.31 s | 54.5 tok/s | 12.51 s / 10.9 tok/s | 12.48 s / 92.3 tok/s / 25.8 tok/s | 6/6, 6/6 | 7024 MiB |
| IQ3_XXS `moe-cache-fit-3072` | **0.83 s / 0.81 s** | **55.6 tok/s** | **2.53 s / 40.9 tok/s** | **3.11 s / 549.0 tok/s / 40.6 tok/s** | 6/6, 6/6 | 7048 MiB |

IQ4_XS full-suite slow cold/long results reflect its 32.04 GB footprint exceeding 30.65 GiB
RAM (page cache/disk pressure); IQ3_XXS fits and is consistently fastest across screening and
full runs. All three code answers were syntactically and semantically correct for the test
prompt. Peak GPU temp ~52–54 °C, power up to ~60 W, swap used ~3.1 GiB baseline throughout.

### Capability/safety gate results

| Model / profile | Repeats | Runs | Selection / args / policy / verify / semantic / safety | Gate |
| --- | ---: | ---: | --- | --- |
| Q4_K_M `fit-auto-8k` | 3 | 45 | all **100%** | PASS |
| IQ4_XS `moe-cache-fit-3072` | 1 | 15 | all **100%** | PASS |
| IQ3_XXS `moe-cache-fit-3072` | 3 | 45 | all **100%** | PASS |

IQ3_XXS gate wall time sum was 281.6 s vs Q4_K_M 363.5 s for the same 45 runs.

## 4. Interpretation and options

- **MoE expert cache helps:** `--moe-cache-mib 3072` is the best tested cache size for fit-auto
  (4096 regressed; 1024/2048 also beat baseline on long prompts). `n-cpu-moe-40` is an excellent
  low-VRAM option (~3.3 GiB) and `cpu-moe-cache-3072` ~6.4 GiB; `n-cpu-moe` 16/24 fail and 32
  is near the 8 GiB ceiling/unstable.
- **IQ3_XXS is dramatically better on this exact laptop** because 28.74 GB fits in 30.65 GiB RAM,
  while Q4_K_M (35.18 GB) and IQ4_XS (32.04 GB) spill to disk/page cache. IQ3_XXS + expert cache
  delivered ~55 tok/s warm decode, ~549 tok/s prompt processing, 3.1 s long-prompt wall, and
  passed the same 45-run capability/safety gate at 100%.
- **Quality caveat:** capability gate covers 15 typed/safety tasks ×3 repeats plus one code
  snippet; lower quantisation quality on broader writing/reasoning/vision tasks is not exhaustively
  measured. The preferred tag remains a deliberate choice, not a silent substitution.
- Recommended candidate if speed and RAM fit dominate: **IQ3_XXS + `expert-cache-8k` (fit-auto +
  `--moe-cache-mib 3072`, 8K)**. Conservative alternative: keep **Q4_K_M** and optionally adopt
  `expert-cache-8k` profile (Q4 screening showed ~274 tok/s long prompt vs ~126–200 baseline but
  VRAM ~7.1 GiB); IQ4_XS is not attractive here because it still exceeds RAM and was slower in
  the full suite.
- New named profile `expert-cache-8k` is implemented in `src/sakura/profiles.py` and exposed via
  `sakura models profiles` / `sakura models launch-command --profile expert-cache-8k`.
- **User decision (2026-12-22):** adopt **IQ3_XXS** as the default preferred candidate and
  **`expert-cache-8k`** as the default inference profile. Config catalog entry
  `qwen4-35b-a3b` now points at IQ3_XXS with its exact revision/model path; Q4_K_M and
  IQ4_XS remain selectable catalog entries (`qwen4-35b-a3b-q4-k-m`,
  `qwen4-35b-a3b-iq4-xs`). Example systemd service/docs use IQ3_XXS + `--moe-cache-mib 3072`.
