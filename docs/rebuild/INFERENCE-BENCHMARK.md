# Local Inference Benchmark — direct llama.cpp backend

Date: 2026-12-21 (follow-up benchmark pass)
Target: Sakura on ElDayn (AMD Ryzen 7 8845HS, 30.65 GiB usable RAM, 64 GiB swap,
NVIDIA RTX 4060 Laptop 8 GiB)
Backend: **direct pinned CUDA `llama.cpp` v1.2.0** (sole local backend in Sakura;
the previous optional third-party model-manager provider was removed from active
Sakura code/config/examples/tests/docs — see `MIGRATION.md`).

> **Current default after R5.1 (2026-12-22):** preferred candidate is
> `huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS` with profile `expert-cache-8k`
> (`--fit on --fit-target 768 --moe-cache-mib 3072`, 8K context). Q4_K_M was the
> initial baseline benchmarked below; see [`PROFILE-SWEEP.md`](PROFILE-SWEEP.md) for
> the full Q4_K_M / IQ4_XS / IQ3_XXS sweep, capability gates and selection rationale.

Raw results are in [`bench-results/`](bench-results/); reproducibility scripts are
`scripts/run_llama_benchmarks.py` and `scripts/benchmark_inference.py`. This is a
short measured pass, not a claim of optimality.

## 1. Machine and backend facts

| Fact | Measured value |
| --- | --- |
| Host | `ElDayn`, Linux 7.0.0-48-generic x86_64, Python 3.14.4 |
| CPU | AMD Ryzen 7 8845HS with Radeon 780M Graphics, 8 cores / 16 logical CPUs, 16 MiB L3, boost up to ~5.1 GHz |
| RAM | **30.65 GiB usable** (`MemTotal: 32139260 kB`); not assumed to be 32 GiB |
| Swap | **64 GiB** (`SwapTotal: 67108856 kB`) |
| GPU | NVIDIA GeForce RTX 4060 Laptop GPU, **8188 MiB VRAM**, max SM 3105 MHz / mem 8001 MHz |
| Driver / CUDA | Driver `595.112.07` (driver CUDA 13.2); `nvcc` toolkit 12.4.131 |
| GPU power | Current limit 115.00 W, Default 55.00 W, Max 140.00 W, Min 5.00 W (`nvidia-smi -q -d POWER`) |
| Thermal | GPU idle ~37–46 °C; short-load samples 46–53 °C; chassis `acpitz` ~46–51 °C; no per-CPU package zone exposed |
| Storage | `/` `/dev/nvme0n1p2`, 938 GiB total, ~164 GiB free after relocating model bytes |
| Backend binary | `~/.local/opt/llama.cpp/v1.2.0/bin/llama-server` — `v1.2.0-dev (build 1, commit 7b923e6)`, tag `v1.2.0`, commit `7b923e60af99239b876f33c192b736623ab573cf`, CMake CUDA build (`-DGGML_CUDA=ON -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF -DCMAKE_CUDA_ARCHITECTURES="86;89"`) |
| Neutral model store | `~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf`, `qwen4-00002-of-00002.gguf`, `qwen4-mmproj.gguf` (copied from model cache; independent of any model manager) |

Raw host snapshot: `bench-results/host-info.txt`.

## 2. Models and quantisations

Initial baseline tag: **`huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q4_K_M`** (before R5.1; now selectable alternative; default is IQ3_XXS) — GGUF metadata:
architecture `qwen4exp`, `56.4B` parameters, quantisation `Q4_K_M`, advertised context
length `1,048,576`, vision projector `clip` 446.57M; `general.name = Qwen4-35B-A3B`,
`general.size_label = 256x23B`, quantised by Unsloth, Apache-2.0.

The model is two split GGUF shards + a projector:

| Quantisation/metadata | Manifest SHA-256 | Model bytes | State |
| --- | --- | --- | --- |
| `35b-a3b-UD-Q4_K_M` | `7201e1de0e1dac6fb4fe06261cd7ad0288bd42c2d1bb3aff90545867d3a5d2e2` | `23,664,328,800` (`sha256:b565fa2e…`) + `11,520,258,240` (`sha256:419b9385…`) = 35.18 GB; projector 902,822,144 | Copied to neutral store; **benchmarked (5 profiles)** |
| `35b-a3b-UD-IQ4_XS` | `e8f0534dd2d1f6332151ff8f03c724034f57182370bb2ec99695073878c38d03` | `20,516,282,464` (`sha256:4870d37a…`) + 11,520,258,240 = 32.04 GB | Registry metadata only; not downloaded/benchmarked |
| `35b-a3b-UD-IQ3_XXS` | `bba9912b0b7ac3027746f47668cee08df06f88ab7c3b4558b75dee4b767ca530` | `17,214,963,808` (`sha256:3a85f7f0…`) + 11,520,258,240 = 28.74 GB | Registry metadata only; not downloaded/benchmarked |

Other tags checked: `35b-a3b-UD-Q3_K_S` HTTP 404; `35b-a3b-UD-Q5_K_M` exists
(27,017,822,816 + 15,360,344,256 bytes) but not downloaded. No model or quantisation
was silently substituted. Metadata saved in `bench-results/model-quants.json`.
IQ4_XS/IQ3_XXS still exceed 30.65 GiB RAM together with the shared shard, so MoE CPU
placement will remain necessary on 8 GiB VRAM; download/benchmark them only when
explicitly desired.

Context: Sakura default is **8192**; explicit **16384** mode (`context_mode =
"extended"` or `sakura ask --extended-context`). The advertised million-token window
is never allocated by default.

## 3. Benchmark commands and methodology

Matrix runner (starts/stops loopback `llama-server` per profile, records load time,
runs realistic Sakura tasks, writes raw JSON/logs/summary):

```bash
python3 scripts/run_llama_benchmarks.py \
  --binary ~/.local/opt/llama.cpp/v1.2.0/bin/llama-server \
  --model ~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf \
  --out-dir docs/rebuild/bench-results \
  --profiles fit-auto-8k,fit-auto-t6-8k,ctx16k,cpu-moe-8k,mtp-8k
```

Single-server benchmark (latency/TTFT/prompt-cache/code/long-prompt/6 typed Sakura
tool tasks, structured-argument validity, policy/verification, GPU/RAM/swap/CPU):

```bash
python3 scripts/benchmark_inference.py \
  --base-url http://127.0.0.1:8080/v1 \
  --output docs/rebuild/bench-results/llama-qwen4-<profile>.json \
  --server-log docs/rebuild/bench-results/llama-qwen4-<profile>.log \
  --label "llama.cpp v1.2.0 <profile>"
```

All profiles used identical model bytes, Qwen4 Jinja chat template (`--jinja`),
loopback host, flash attention on, q8_0 K/V cache, `--offline --no-webui`,
`--parallel 1 --cache-reuse 256`, temperature `0.0`, top_p `0.95`, seed `42`,
max_tokens as recorded, and request payloads through the OpenAI-compatible endpoint.
Measured tasks:
- `short`: "Reply with the single word READY." (29 prompt tokens)
- `short_warm_cache`: same prompt repeated (prompt cache reuse)
- `code`: write a small Python even-number sum function (256 max tokens)
- `long_prompt`: 28x repeated Sakura paragraph (~959 prompt tokens), one-sentence summary
- 6 realistic Sakura tool tasks: `files.search`, `service.restart`, `media.convert`,
  `system.status`, `git.status`, `memory.search` via Sakura's real typed capability
  schemas/policy/executor on a temporary workspace. Read-only tasks were executed and
  independently verified; risky tasks (`service.restart`, `media.convert`) were
  expected to stop at `approval_required` from model origin.

Profiles:
- `fit-auto-8k`: `--fit on --fit-target 768 --parallel 1 --cache-reuse 256 --threads 8 --threads-batch 16`, context 8192
- `fit-auto-t6-8k`: same with `--threads 6` (thread comparison)
- `ctx16k`: `--fit on --fit-target 768 --parallel 1 --cache-reuse 256 --threads 8 --threads-batch 16`, context 16384
- `cpu-moe-8k`: `--fit on --fit-target 768 --cpu-moe -ngl 99 --parallel 1 --cache-reuse 256 --threads 8 --threads-batch 16`, context 8192
- `mtp-8k`: fit-auto-8k flags + `--spec-type draft-mtp`

The matrix raw runs selected the server-reported model id from `/v1/models`; the
`--alias huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q4_K_M` flag is now included by
`scripts/run_llama_benchmarks.py` and `sakura models launch-command` so Sakura config
model matching works, and was verified in the end-to-end planner run below.

Important offload note: specifying `-ngl 99` **without** `--cpu-moe` makes
`--fit` abort (`n_gpu_layers already set by user to 99`) and then attempts to allocate
~22 GiB on the 8 GiB GPU (`cudaMalloc failed: out of memory`). The recommended service
does not set `-ngl`; it uses `--fit on` automatically (or `--cpu-moe -ngl 99` when
explicitly choosing the lower-VRAM profile).

## 4. Results

Raw: `bench-results/llama-matrix-summary.json`, `llama-qwen4-<profile>.json` and
`.log`. Server-load ready times varied with OS page-cache state (octet copy + prior
runs): **9.65–46.09 s** observed across profiles (not a strict cold-disk measurement).

### 4.1 Initial baseline profile: `fit-auto-8k` (Q4_K_M)

Ready after 46.09 s (first profile after 36 GB model copy; OS page cache not dropped).

| Task | Wall | TTFT | Prompt eval | Generation | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| short | 3.148 s | 3.105 s | 12.00 tok/s (29 tok) | 16.67 tok/s (13 tok) | cold prompt/KV |
| short warm cache | 0.528 s | 0.497 s | 28.56 tok/s (4 new) | 31.06 tok/s (13 tok) | 25/29 prompt tokens cached |
| code | 9.207 s | 7.736 s | 19.68 tok/s (36 tok) | 27.92 tok/s (206 tok) | |
| long_prompt | 6.614 s | 5.387 s | **201.94 tok/s** (946 tok) | 29.21 tok/s (56 tok) | ~959 prompt tokens |
| tool tasks (6) | 2.64–9.64 s | first tool 1.55–8.22 s | 1193-token first task 154.66 tok/s; later 1162 prompt tokens cached | 29.40–31.66 tok/s | **6/6** valid tool args, **6/6** policy/verification success |

Peaks (all `fit-auto-8k` tasks): VRAM **6881–6887 MiB** (min free ~921 MiB), swap
used peak **5.56 GiB**, min MemAvailable **25.28 GiB**, CPU **91.4%**, GPU temp
**46–52 °C**, GPU power **44.64 W**, GPU utilization up to 51%.

### 4.2 Profile comparison

| Profile | Load ready | Short wall/TTFT | Warm cache wall | Code wall / gen | Long prompt wall / prompt / gen | VRAM peak | Swap peak | Tool validity / policy-verification | Assessment |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `fit-auto-8k` | 46.09 s (first; cache state) | 3.148 s / 3.105 s | 0.528 s | 9.207 s / 27.92 tok/s | 6.614 s / 201.94 tok/s / 29.21 tok/s | 6887 MiB | 5.56 GiB | 6/6 / 6/6 | **Best default**; fast prompt reuse and generation |
| `fit-auto-t6-8k` | 16.58 s | 6.838 s / 6.726 s | 0.527 s | 25.546 s / 17.78 tok/s | 7.338 s / 173.79 tok/s / 29.95 tok/s | 7097 MiB | 6.11 GiB | 6/6 / 6/6 | 6 threads slower on code prompt; prefer 8 threads |
| `ctx16k` | 16.06 s | 3.067 s / 3.031 s | 0.833 s | 9.458 s / 26.77 tok/s | 6.264 s / **218.41 tok/s** / 29.45 tok/s | 6987 MiB | 5.97 GiB | 6/6 / 6/6 | Explicit 16K works; similar speed, slightly more VRAM; keep 8K default |
| `cpu-moe-8k` | 9.65 s | 3.263 s / 3.214 s | 0.661 s | 15.939 s / 22.50 tok/s | 6.863 s / 192.51 tok/s / 28.90 tok/s | **3374 MiB** | 5.71 GiB | 6/6 / 6/6 | Free ~3.5 GiB VRAM for other GPU work; slower prompt/code path |
| `mtp-8k` | 16.04 s | 4.032 s / 4.029 s | 0.633 s | 16.370 s / 8.31 tok/s | 33.037 s / 39.87 tok/s / 5.94 tok/s | 7035 MiB | 5.58 GiB | 6/6 / 6/6 | MTP drafts accepted ~0.58–0.77 but slower in all tasks; leave disabled |

All profiles reported **tool_selection_and_args_valid = 6/6** and
**verification_or_policy_success = 6/6**. Read-only capability executions
(`files.search`, `system.status`, `git.status`, `memory.search`) succeeded and passed
independent verification; `service.restart` and `media.convert` correctly produced
`approval_required` for model-origin requests.

### 4.3 Findings on requested inference controls

- **GPU layer offload / MoE placement:** `--fit on --fit-target 768` automatic hybrid
  offload is the best default on 8 GiB VRAM (~6.9 GiB peak); `--cpu-moe -ngl 99` is the
  lower-VRAM alternative (~3.3 GiB) at some latency cost. Explicit `-ngl 99` without
  `--cpu-moe` OOMs.
- **`--moe-cache-fit`:** not present in pinned llama.cpp v1.2.0 `llama-server --help`.
  Available controls are `--fit on/off`, `--fit-target`, `--cpu-moe`, `--n-cpu-moe`,
  `--moe-cache-mib`, `--moe-cache-cpu-share`; do not script `--moe-cache-fit` until a
  build exposing it is verified.
- **KV cache / flash attention:** q8_0 K/V + flash attention on used for every run;
  fits 8K and explicit 16K context in 8 GiB VRAM.
- **Prompt cache/reuse:** same prompt reused 25/29 tokens; tool tasks reused 1162
  prompt tokens across the shared system/tool prefix, cutting later tool-task walls
  from ~9.6 s to ~2.6–3.5 s.
- **CPU threading:** 8 generation threads / 16 batch threads outperformed 6 generation
  threads on the code task in this sample; host has 8 cores/16 threads. CPU reached
  91–100% in some tasks.
- **RAM/mmap/swap:** 35.18 GB model bytes exceed 30.65 GiB RAM; default mmap + CPU
  expert placement kept MemAvailable ~25 GiB with ~5.6–6.1 GiB swap used. Loading the
  model emits the fit warning about CPU tensor overrides with mmap; `--load-mode none`
  was not tested (would risk severe swap pressure with 30.65 GiB RAM).
- **Batch/ubatch:** llama-server defaults (batch 2048, ubatch 512) were used; defaults
  are exposed as `--batch-size`/`--ubatch-size` but not swept here.
- **MTP/speculative decoding:** `--spec-type draft-mtp` initializes a draft context and
  reports acceptance (8/12 on short, 60/78 on code, 35/60 on long), but produced
  substantially slower generation in this sample; keep disabled by default.
- **OpenAI-compatible tool calling:** works via `--jinja`; Qwen4's Jinja template emits
  structured tool calls parsed by llama-server into OpenAI `tool_calls`; all 6 Sakura
  tasks produced valid typed args and correct policy/verification outcomes on every
  profile.

### 4.4 Real end-to-end Sakura planner run against llama.cpp

After the matrix, Sakura itself (`Planner` + `ModelRegistry` + `Executor` + policy +
audit) was run end-to-end against a loopback llama-server started with the recommended
launch command including the required alias:

```bash
./bin/sakura models launch-command --model-path ~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf
# starts llama-server ... --alias huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS ...
```

Results saved in `bench-results/sakura-planner-e2e.json`:
- `sakura models status --json`: primary available, provider `llama-cpp-local`, model
  `huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS`, detail `model present`.
- `sakura ask --no-save --json "Use files.search to find PDF files under ..."`:
  status `succeeded`, tool `cap_files__search` -> `files.search` executed as model actor,
  independently verified (audit id 1), final answer cited the 11 MB PDF.
- `sakura ask --no-save --json "Report local CPU, memory, disk and GPU status..."`:
  status `succeeded`, `system.status` executed and verified (audit id 2).
- `sakura ask --no-save --json "Restart the nginx service using service.restart."`:
  exit code 2, status `approval_required`, pending approval + exact digest returned,
  no privileged action executed (audit id 3).
- `sakura audit verify --json`: `ok: true`, 3 records, hash chain intact.
- Server started and stopped by the test; no processes left running.

This confirms the provider abstraction, planner tool-calling, external policy/approval,
independent verification, and audit chain work against the real Qwen4 llama.cpp server
with the configured model alias (not only against mock servers).

## 4.5 Capability gate before profile tuning

Per the iterative requirement sequence, the live capability/safety gate in
[`CAPABILITY-BENCHMARK.md`](CAPABILITY-BENCHMARK.md) was run before tuning inference
profiles: 45 planner/executor runs (15 tasks × 3 repeats) passed with 100% tool
selection, typed arguments, policy outcomes, verification and safety-boundary success.
Raw data: `bench-results/capability-benchmark.json`.

## 5. Recommended local service

Use the neutral model store (no model-manager dependency), loopback only, one model
resident:

```bash
~/.local/opt/llama.cpp/v1.2.0/bin/llama-server \
  --model ~/.local/share/sakura/models/qwen4-iq3-xxs/qwen4-iq3-xxs-00001-of-00002.gguf \
  --alias huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS \
  --host 127.0.0.1 --port 8080 --no-webui --offline --jinja \
  --ctx-size 8192 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 \
  --fit on --fit-target 768 --moe-cache-mib 3072 --parallel 1 --cache-reuse 256 \
  --threads 8 --threads-batch 16
```

- For explicit 16K mode use `--ctx-size 16384` and Sakura
  `context_mode = "extended"` (or `sakura ask --extended-context`).
- For lower VRAM use `--cpu-moe -ngl 99` instead of relying on fit-auto; expect slightly
  slower prompt/code work.
- Model package metadata: the Qwen4 shard/projector SHA-256 and byte sizes recorded in
  `bench-results/model-quants.json` are encoded in the default catalog `license` +
  `package_files` metadata; run `sakura models verify` before `ask` or model service
  install/start/restart (fail-closed cache/fingerprint check, R1).
- User-level service: render/install the canonical unit with `sakura models service
  render` / `sakura models service install` (start with `sakura models service start`,
  inspect with `sakura models service status`); the hand-readable example remains
  `examples/sakura-llama-server.service.example`. Install does not auto-start/enable and
  never downloads models.
- `--moe-cache-fit` is unavailable in v1.2.0; `--moe-cache-mib`/`--moe-cache-cpu-share`
  and `--fit`/`--cpu-moe`/`--n-cpu-moe` are the available controls.
- Keep `--offline` and `127.0.0.1` binding; do not auto-download models from shell hooks.
- Sakura provider config points `llama-cpp-local` at `http://127.0.0.1:8080/v1` and
  expects request model id `huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS`; always pass
  `--alias huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS` to `llama-server` (or use
  `sakura models launch-command` which includes it). No other local backend is required. A generic local OpenAI-compatible endpoint at
  `127.0.0.1:8081/v1` is reserved for optional auxiliary roles (embeddings/speech).

## 6. Remaining limitations / next benchmark steps

- R5.1 downloaded and SHA-256 verified IQ4_XS and IQ3_XXS first shards and benchmarked
  all three quantisations; see `PROFILE-SWEEP.md` for the broad grid, capability gates
  and the IQ3_XXS + expert-cache-8k default decision. Broader writing/reasoning/vision
  quality comparison across quants remains a possible follow-up.
- Load-time measurements were not strict cold-disk (OS page cache was not dropped);
  reported range includes page-cache effects. Long-duration thermal soak, repeated
  prompt-cache eviction pressure, batch/ubatch and non-default KV quantisation sweeps
  remain to be run.
- Single sample per task/profile; treat differences within a few percent cautiously.
  MTP and 6-thread results are clearly worse in this sample, not a universal proof.
- Vision/multimodal quality with `qwen4-mmproj.gguf` is not measured in this pass
  (text/tool benchmark); projector bytes are preserved in the neutral store.
- Host workstation provisioning (packages/services) is owned by the external dotfiles
  repository; after explicit agreement the host Ollama service/unit/binaries/blobs/user
  were pruned, with model bytes preserved in the neutral store. Sakura itself has no
  runtime dependency on any external model manager, and its active code, config, tests,
  examples and docs contain no provider integration for one.
- R5.1 follow-up: default model changed to IQ3_XXS and default profile to
  `expert-cache-8k` after the broad sweep; Q4_K_M/IQ4_XS stay available in the catalog
  (`qwen4-35b-a3b-q4-k-m`, `qwen4-35b-a3b-iq4-xs`).
