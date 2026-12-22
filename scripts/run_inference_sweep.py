#!/usr/bin/env python3
"""Broad direct-llama.cpp profile/quantisation sweep for R5.1.

Starts/stops a loopback llama-server per (model, profile), measures load time,
runs a fast screening workload (short, warm-cache, long prompt) via
scripts/benchmark_inference.py, extracts server timings and resource peaks, and
writes per-run raw JSON/logs plus a per-model summary. Full capability/tool-suite
validation is run separately on finalists.

Example:
  python3 scripts/run_inference_sweep.py \
    --model q4_k_m=~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf \
    --grid q4-broad \
    --out-dir docs/rebuild/bench-results/sweep
"""

import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sakura.profiles import InferenceProfile, get_profile  # noqa: E402

DEFAULT_MODELS = {
    "q4_k_m": "~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf",
    "iq4_xs": "~/.local/share/sakura/models/qwen4-iq4-xs/qwen4-iq4-xs-00001-of-00002.gguf",
    "iq3_xxs": "~/.local/share/sakura/models/qwen4-iq3-xxs/qwen4-iq3-xxs-00001-of-00002.gguf",
}
ALIAS = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS"


def _profiles(grid: str) -> dict[str, InferenceProfile]:
    base = get_profile("fit-auto-8k")
    profiles: dict[str, InferenceProfile] = {}

    def add(name: str, description: str, **changes):
        profiles[name] = InferenceProfile(
            **{**base.__dict__, "name": name, "description": description, **changes}
        )

    if grid == "q4-core":
        add("fit-auto-8k", base.description)
        for n in (1024, 2048, 3072, 4096):
            add(f"moe-cache-fit-{n}", f"fit-auto + --moe-cache-mib {n}", moe_cache_mib=n)
        for n in (1024, 2048, 3072):
            add(
                f"cpu-moe-cache-{n}",
                f"cpu-moe + --moe-cache-mib {n}",
                cpu_moe=True,
                n_gpu_layers=99,
                moe_cache_mib=n,
            )
        return profiles
    if grid == "q4-tune":
        add("fit-auto-8k", base.description)
        for n in (16, 24, 32, 40):
            add(f"n-cpu-moe-{n}", f"fit-auto + --n-cpu-moe {n}", n_cpu_moe=n)
        for n in (128, 256, 1024):
            add(f"ubatch-{n}", f"fit-auto + --ubatch-size {n}", ubatch_size=n)
        add("threads-12", "fit-auto + --threads 12", threads=12)
        add("threads-16", "fit-auto + --threads 16", threads=16)
        add("batch-4096", "fit-auto + --batch-size 4096", batch_size=4096)
        add("ctx16k", "explicit 16K context", context_length=16384)
        add("mtp", "fit-auto + --spec-type draft-mtp", spec_type="draft-mtp")
        return profiles
    if grid == "q4-broad":
        profiles.update(_profiles("q4-core"))
        profiles.update(_profiles("q4-tune"))
        return profiles
    if grid == "quant-core":
        add("fit-auto-8k", base.description)
        add("fit-auto-16k", "explicit 16K context", context_length=16384)
        add("cpu-moe-8k", "all MoE CPU", cpu_moe=True, n_gpu_layers=99)
        for n in (1024, 2048, 3072):
            add(f"moe-cache-fit-{n}", f"fit-auto + --moe-cache-mib {n}", moe_cache_mib=n)
        return profiles
    raise ValueError(f"unknown grid {grid!r}")


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_ready(port: int, proc: subprocess.Popen, timeout_s: float):
    started = time.monotonic()
    while time.monotonic() - started < timeout_s:
        if proc.poll() is not None:
            return False, time.monotonic() - started
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1.0) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                if '"status":"ok"' in raw or '"status": "ok"' in raw:
                    return True, time.monotonic() - started
        except Exception:
            pass
        time.sleep(0.5)
    return False, time.monotonic() - started


def _stop(proc: subprocess.Popen):
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _parse_timing(lines, needle):
    rates = []
    for line in lines or []:
        if needle in line:
            m = re.search(r"([0-9.]+) tokens per second", line)
            if m:
                rates.append(float(m.group(1)))
    return rates[-1] if rates else None


def _extract(data):
    tasks = data.get("tasks", {})
    short = tasks.get("short", {})
    warm = tasks.get("short_warm_cache", {})
    long_p = tasks.get("long_prompt", {})
    return {
        "short": {
            "wall": short.get("result", {}).get("wall_seconds"),
            "ttft": short.get("result", {}).get("ttft_seconds"),
            "prompt_tok_s": _parse_timing(short.get("timings"), "prompt eval time"),
            "eval_tok_s": _parse_timing(short.get("timings"), "eval time"),
            "usage": short.get("result", {}).get("usage"),
            "peaks": short.get("peaks"),
        },
        "warm": {
            "wall": warm.get("result", {}).get("wall_seconds"),
            "ttft": warm.get("result", {}).get("ttft_seconds"),
            "prompt_tok_s": _parse_timing(warm.get("timings"), "prompt eval time"),
            "eval_tok_s": _parse_timing(warm.get("timings"), "eval time"),
            "usage": warm.get("result", {}).get("usage"),
        },
        "long": {
            "wall": long_p.get("result", {}).get("wall_seconds"),
            "ttft": long_p.get("result", {}).get("ttft_seconds"),
            "prompt_tok_s": _parse_timing(long_p.get("timings"), "prompt eval time"),
            "eval_tok_s": _parse_timing(long_p.get("timings"), "eval time"),
            "usage": long_p.get("result", {}).get("usage"),
            "peaks": long_p.get("peaks"),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=str(Path.home() / ".local/opt/llama.cpp/v1.2.0/bin/llama-server"))
    parser.add_argument(
        "--model",
        action="append",
        help="label=path (repeatable); default all three neutral models",
    )
    parser.add_argument("--grid", default="q4-core", choices=["q4-core", "q4-tune", "q4-broad", "quant-core"])
    parser.add_argument("--out-dir", default="docs/rebuild/bench-results/sweep")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--load-timeout", type=float, default=180.0)
    parser.add_argument("--profile", action="append", help="restrict to named profile(s)")
    parser.add_argument("--full", action="store_true", help="run full benchmark (code + tools) instead of screening")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    binary = Path(args.binary).expanduser()
    if not binary.exists():
        print(f"error: binary missing: {binary}", file=sys.stderr)
        return 1
    if args.model:
        models = {}
        for item in args.model:
            if "=" not in item:
                print(f"error: --model expects label=path, got {item!r}", file=sys.stderr)
                return 1
            label, path = item.split("=", 1)
            models[label] = str(Path(path).expanduser())
    else:
        models = {k: str(Path(v).expanduser()) for k, v in DEFAULT_MODELS.items()}
    profiles = _profiles(args.grid)
    if args.profile:
        unknown = [p for p in args.profile if p not in profiles]
        if unknown:
            print(f"error: unknown profile(s): {', '.join(unknown)}", file=sys.stderr)
            return 1
        profiles = {p: profiles[p] for p in args.profile}
    out_dir = Path(args.out_dir).expanduser()
    if not args.dry_run and _port_in_use(args.port):
        print(f"error: port {args.port} in use", file=sys.stderr)
        return 1

    for label, model_path in models.items():
        if not Path(model_path).exists():
            print(f"error: model file missing for {label}: {model_path}", file=sys.stderr)
            return 1
    if args.dry_run:
        for label, model_path in models.items():
            print(f"model {label}: {model_path}")
            for name, profile in profiles.items():
                argv_preview = [str(binary), "--model", model_path, "--alias", ALIAS, "--port", str(args.port)] + profile.flags()
                print(f"  {name}: {' '.join(argv_preview)}")
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    for label, model_path in models.items():
        model_dir = out_dir / label
        model_dir.mkdir(parents=True, exist_ok=True)
        summary = {
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "model_label": label,
            "model_path": model_path,
            "grid": args.grid,
            "profiles": {},
        }
        print(f"\n### model {label}: {model_path} grid={args.grid} profiles={len(profiles)}")
        for name, profile in profiles.items():
            log_path = model_dir / f"{name}.log"
            bench_path = model_dir / f"{name}.json"
            cmd = [str(binary), "--model", model_path, "--alias", ALIAS, "--port", str(args.port)] + profile.flags()
            print(f"== {label}/{name}: {' '.join(cmd)}")
            entry = {"command": cmd, "profile": profile.to_dict(), "log": str(log_path), "output": str(bench_path)}
            with log_path.open("wb") as log_fh:
                proc = subprocess.Popen(
                    cmd,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                )
            try:
                ready, load_s = _wait_ready(args.port, proc, args.load_timeout)
                entry["ready"] = ready
                entry["load_seconds"] = round(load_s, 2)
                if not ready:
                    tail = log_path.read_text(errors="replace").splitlines()[-20:]
                    entry["error"] = "load failed"
                    entry["log_tail"] = tail
                    print(f"   FAILED load in {load_s:.1f}s: {tail[-1] if tail else ''}")
                else:
                    print(f"   ready {load_s:.1f}s", end="", flush=True)
                    bench_cmd = [
                        sys.executable,
                        str(ROOT / "scripts" / "benchmark_inference.py"),
                        "--base-url", f"http://127.0.0.1:{args.port}/v1",
                        "--model", ALIAS,
                        "--output", str(bench_path),
                        "--server-log", str(log_path),
                        "--label", f"{label}/{name}",
                    ]
                    if not args.full:
                        bench_cmd.extend(["--skip-tools", "--skip-code"])
                    res = subprocess.run(
                        bench_cmd,
                        capture_output=True,
                        text=True,
                        timeout=900,
                    )
                    entry["screening_returncode"] = res.returncode
                    if res.returncode != 0:
                        entry["screening_stderr"] = res.stderr.strip()[-2000:]
                        print(f" screening FAILED rc={res.returncode}")
                    else:
                        try:
                            data = json.loads(bench_path.read_text())
                            entry["metrics"] = _extract(data)
                            if "tool_summary" in data:
                                entry["tool_summary"] = data["tool_summary"]
                            m = entry["metrics"]
                            print(
                                f"; warm_ttft={m['warm']['ttft']} warm_gen={m['warm']['eval_tok_s']} "
                                f"long_prompt={m['long']['prompt_tok_s']} long_gen={m['long']['eval_tok_s']} "
                                f"vram={m['long'].get('peaks', {}).get('vram_peak_mib')}"
                            )
                        except Exception as exc:
                            entry["extract_error"] = str(exc)
                            print(f" extract error {exc}")
            finally:
                _stop(proc)
                time.sleep(1.0)
            summary["profiles"][name] = entry
        summary["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        summary_path = model_dir / "summary.json"
        summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
