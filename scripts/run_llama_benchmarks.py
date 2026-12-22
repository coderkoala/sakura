#!/usr/bin/env python3
"""Run a reproducible direct-llama.cpp benchmark matrix through the Sakura benchmark harness.

For each profile this starts a loopback llama-server, records load time, runs
scripts/benchmark_inference.py (latency/TTFT/prompt-cache/realistic Sakura tool tasks),
stops the server, and writes raw JSON + logs + a matrix summary.

Example:
  python3 scripts/run_llama_benchmarks.py \
    --binary ~/.local/opt/llama.cpp/v1.2.0/bin/llama-server \
    --model ~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf \
    --out-dir docs/rebuild/bench-results
"""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROFILES = {
    "fit-auto-8k": {
        "context": 8192,
        "flags": [
            "--fit", "on", "--fit-target", "768", "--parallel", "1",
            "--cache-reuse", "256", "--threads", "8", "--threads-batch", "16",
        ],
    },
    "fit-auto-t6-8k": {
        "context": 8192,
        "flags": [
            "--fit", "on", "--fit-target", "768", "--parallel", "1",
            "--cache-reuse", "256", "--threads", "6", "--threads-batch", "16",
        ],
    },
    "ctx16k": {
        "context": 16384,
        "flags": [
            "--fit", "on", "--fit-target", "768", "--parallel", "1",
            "--cache-reuse", "256", "--threads", "8", "--threads-batch", "16",
        ],
    },
    "cpu-moe-8k": {
        "context": 8192,
        "flags": [
            "--fit", "on", "--fit-target", "768", "--cpu-moe", "-ngl", "99", "--parallel", "1",
            "--cache-reuse", "256", "--threads", "8", "--threads-batch", "16",
        ],
    },
    "mtp-8k": {
        "context": 8192,
        "flags": [
            "--fit", "on", "--fit-target", "768", "--parallel", "1",
            "--cache-reuse", "256", "--threads", "8", "--threads-batch", "16",
            "--spec-type", "draft-mtp",
        ],
    },
}


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_ready(port: int, proc: subprocess.Popen, timeout_s: float) -> tuple[bool, float]:
    started = time.monotonic()
    url = f"http://127.0.0.1:{port}/health"
    while time.monotonic() - started < timeout_s:
        if proc.poll() is not None:
            return False, time.monotonic() - started
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                if '"status":"ok"' in raw or '"status": "ok"' in raw:
                    return True, time.monotonic() - started
        except Exception:
            pass
        time.sleep(0.5)
    return False, time.monotonic() - started


def _stop_server(proc: subprocess.Popen) -> None:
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=str(Path.home() / ".local/opt/llama.cpp/v1.2.0/bin/llama-server"))
    parser.add_argument("--model", required=True, help="first split GGUF shard (other shard auto-discovered)")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--alias",
        default="huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS",
        help="llama-server model alias matching Sakura config catalog model",
    )
    parser.add_argument("--out-dir", default="docs/rebuild/bench-results")
    parser.add_argument("--profiles", default=",".join(PROFILES))
    parser.add_argument("--load-timeout", type=float, default=180.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    binary = Path(args.binary).expanduser()
    model = Path(args.model).expanduser()
    if not binary.exists():
        print(f"error: llama-server binary not found: {binary}", file=sys.stderr)
        return 1
    if not model.exists():
        print(f"error: model shard not found: {model}", file=sys.stderr)
        return 1
    out_dir = Path(args.out_dir).expanduser()
    profiles = [name.strip() for name in args.profiles.split(",") if name.strip()]
    unknown = [name for name in profiles if name not in PROFILES]
    if unknown:
        print(f"error: unknown profiles: {', '.join(unknown)}", file=sys.stderr)
        return 1
    if not args.dry_run and _port_in_use(args.port):
        print(f"error: port {args.port} already in use; stop the other server first", file=sys.stderr)
        return 1

    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "binary": str(binary),
        "model": str(model),
        "profiles": {},
    }
    print(f"benchmark matrix: binary={binary} model={model} port={args.port}")
    for name in profiles:
        spec = PROFILES[name]
        log_path = out_dir / f"llama-qwen4-{name}.log"
        out_path = out_dir / f"llama-qwen4-{name}.json"
        cmd = [
            str(binary),
            "--model", str(model),
            "--alias", args.alias,
            "--host", "127.0.0.1",
            "--port", str(args.port),
            "--no-webui",
            "--offline",
            "--jinja",
            "--ctx-size", str(spec["context"]),
            "--flash-attn", "on",
            "--cache-type-k", "q8_0",
            "--cache-type-v", "q8_0",
            *spec["flags"],
        ]
        print(f"\n== {name}: {' '.join(cmd)}")
        entry = {"command": cmd, "context": spec["context"], "log": str(log_path), "output": str(out_path)}
        if args.dry_run:
            summary["profiles"][name] = entry
            continue
        with log_path.open("wb") as log_fh:
            proc = subprocess.Popen(
                cmd,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        try:
            ready, load_seconds = _wait_ready(args.port, proc, args.load_timeout)
            entry["ready"] = ready
            entry["load_seconds"] = round(load_seconds, 2)
            if not ready:
                tail = log_path.read_text(errors="replace").splitlines()[-20:]
                entry["error"] = "server failed to become ready"
                entry["log_tail"] = tail
                print(f"{name}: failed to load after {load_seconds:.1f}s")
            else:
                print(f"{name}: ready in {load_seconds:.2f}s")
                bench_cmd = [
                    sys.executable,
                    str(Path(__file__).resolve().parent / "benchmark_inference.py"),
                    "--base-url", f"http://127.0.0.1:{args.port}/v1",
                    "--output", str(out_path),
                    "--server-log", str(log_path),
                    "--label", f"llama.cpp v1.2.0 {name} ctx{spec['context']}",
                ]
                res = subprocess.run(
                    bench_cmd,
                    text=True,
                    capture_output=True,
                    timeout=900,
                )
                entry["benchmark_returncode"] = res.returncode
                entry["benchmark_stdout"] = res.stdout.strip().splitlines()[-20:]
                if res.returncode != 0:
                    entry["benchmark_stderr"] = res.stderr.strip()[-2000:]
                    print(f"{name}: benchmark failed rc={res.returncode}\n{res.stderr}")
                else:
                    try:
                        data = json.loads(out_path.read_text())
                        tasks = data.get("tasks", {})
                        entry["metrics"] = {
                            task: {
                                "wall_seconds": item["result"].get("wall_seconds"),
                                "ttft_seconds": item["result"].get("ttft_seconds"),
                                "derived_generation_tok_s": item["result"].get("derived_generation_tok_s"),
                                "derived_prompt_tok_s": item["result"].get("derived_prompt_tok_s"),
                                "usage": item["result"].get("usage"),
                                "peaks": item.get("peaks"),
                                "error": item["result"].get("error"),
                            }
                            for task, item in tasks.items()
                        }
                        entry["tool_summary"] = data.get("tool_summary")
                        print(f"{name}: tasks={list(tasks)} tool_summary={data.get('tool_summary')}")
                    except Exception as exc:
                        entry["summary_error"] = str(exc)
        finally:
            _stop_server(proc)
            time.sleep(1.0)
        summary["profiles"][name] = entry

    summary["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    summary_path = out_dir / "llama-matrix-summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nwrote {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
