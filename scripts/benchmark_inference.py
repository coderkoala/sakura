#!/usr/bin/env python3
"""Benchmark a loopback OpenAI-compatible local backend (direct llama.cpp by default).

Measures cold/ready server behavior externally (use shell timing for load), TTFT,
generation/prompt rates, prompt-cache reuse, realistic Sakura tool-call tasks,
structured-argument validity, policy/verification outcomes, GPU/RAM/swap/CPU peaks.

Usage:
  python3 scripts/benchmark_inference.py \
    --base-url http://127.0.0.1:8080/v1 \
    --output docs/rebuild/bench-results/llama-qwen4.json \
    --server-log /tmp/opencode/llama-server.log \
    --label "llama.cpp v1.2.0 fit-auto ctx8192"
"""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _http_json(method: str, url: str, payload=None, timeout: float = 15.0):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(4 * 1024 * 1024)
        return json.loads(raw.decode("utf-8")) if raw else {}


def _nvidia():
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.free,temperature.gpu,power.draw,utilization.gpu,clocks.sm",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=3,
        ).strip().splitlines()[0]
        p = [x.strip() for x in out.split(",")]
        return {
            "mem_used_mib": float(p[0]),
            "mem_free_mib": float(p[1]),
            "temp_c": float(p[2]),
            "power_w": None if p[3] in ("[N/A]", "") else float(p[3]),
            "util_gpu_pct": float(p[4]),
            "clocks_sm_mhz": None if p[5] in ("[N/A]", "") else float(p[5]),
        }
    except Exception as exc:
        return {"error": str(exc)}


def _proc_mem():
    d = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        if key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree", "Cached"):
            d[key] = int(value.strip().split()[0]) * 1024
    return d


def _cpu_times():
    parts = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
    return sum(parts), parts[3] + parts[4]


class Monitor(threading.Thread):
    def __init__(self, interval: float = 0.5):
        super().__init__(daemon=True)
        self.interval = interval
        self.samples = []
        self.stop_flag = False
        self.t0 = time.monotonic()

    def run(self):
        last_total, last_idle = _cpu_times()
        while not self.stop_flag:
            total, idle = _cpu_times()
            dt = total - last_total
            cpu_pct = round(100.0 * (1.0 - (idle - last_idle) / dt), 1) if dt > 0 else None
            last_total, last_idle = total, idle
            self.samples.append(
                {
                    "t": round(time.monotonic() - self.t0, 2),
                    "gpu": _nvidia(),
                    "mem": _proc_mem(),
                    "cpu_pct": cpu_pct,
                }
            )
            time.sleep(self.interval)


def _peaks(samples):
    if not samples:
        return {}
    gpus = [s["gpu"] for s in samples if "mem_used_mib" in s["gpu"]]
    mems = [s["mem"] for s in samples]
    return {
        "vram_peak_mib": max((g.get("mem_used_mib", 0) for g in gpus), default=None),
        "vram_min_free_mib": min((g.get("mem_free_mib", 0) for g in gpus), default=None),
        "gpu_temp_max_c": max((g.get("temp_c", 0) for g in gpus), default=None),
        "gpu_power_max_w": max(((g.get("power_w") or 0) for g in gpus), default=None),
        "gpu_util_max_pct": max((g.get("util_gpu_pct", 0) for g in gpus), default=None),
        "cpu_max_pct": max((s.get("cpu_pct") or 0 for s in samples), default=None),
        "min_mem_available_bytes": min((m.get("MemAvailable", 0) for m in mems), default=None),
        "min_mem_available_gib": round(
            min((m.get("MemAvailable", 0) for m in mems), default=0) / 1024**3, 2
        ),
        "min_swap_free_bytes": min((m.get("SwapFree", 0) for m in mems), default=None),
        "swap_used_peak_bytes": max(
            (m.get("SwapTotal", 0) - m.get("SwapFree", 0) for m in mems), default=None
        ),
        "swap_used_peak_gib": round(
            max((m.get("SwapTotal", 0) - m.get("SwapFree", 0) for m in mems), default=0) / 1024**3,
            2,
        ),
    }


def _log_lines_since(path: Path | None, offset: int):
    if path is None or not path.exists():
        return [], offset
    try:
        raw = path.read_bytes()
    except OSError:
        return [], offset
    if offset > len(raw):
        offset = 0
    text = raw[offset:].decode("utf-8", errors="replace")
    return [line for line in text.splitlines() if line.strip()], len(raw)


def _parse_timings(lines):
    out = []
    for line in lines:
        if "print_timing" in line or "draft acceptance" in line or "prompt processing" in line:
            out.append(line.strip())
    return out


def _stream_chat(
    base_url: str,
    model: str,
    messages,
    *,
    tools=None,
    max_tokens: int = 128,
    temperature: float = 0.0,
    top_p: float = 0.95,
    seed: int = 42,
    timeout: float = 300.0,
):
    body = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": top_p,
        "seed": seed,
    }
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    first_delta = None
    first_content = None
    first_tool = None
    content = ""
    tool_calls = []
    usage = None
    finish_reason = None
    events = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    continue
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                events += 1
                if obj.get("usage"):
                    usage = obj["usage"]
                for choice in obj.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
                    text = delta.get("content") or ""
                    if text:
                        now = time.monotonic()
                        if first_delta is None:
                            first_delta = now - started
                        if first_content is None:
                            first_content = now - started
                        content += text
                    if delta.get("tool_calls"):
                        now = time.monotonic()
                        if first_delta is None:
                            first_delta = now - started
                        if first_tool is None:
                            first_tool = now - started
                        for tc in delta["tool_calls"]:
                            idx = tc.get("index", 0)
                            while len(tool_calls) <= idx:
                                tool_calls.append({"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                tool_calls[idx]["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                tool_calls[idx]["name"] += fn["name"]
                            if fn.get("arguments"):
                                tool_calls[idx]["arguments"] += fn["arguments"]
    except urllib.error.HTTPError as exc:
        body_text = ""
        try:
            body_text = exc.read(2000).decode("utf-8", errors="replace")
        except Exception:
            pass
        return {
            "error": f"HTTP {exc.code}: {body_text}",
            "wall_seconds": round(time.monotonic() - started, 3),
        }
    except Exception as exc:
        return {"error": str(exc), "wall_seconds": round(time.monotonic() - started, 3)}
    wall = time.monotonic() - started
    completion_tokens = (usage or {}).get("completion_tokens") if usage else None
    prompt_tokens = (usage or {}).get("prompt_tokens") if usage else None
    gen_rate = (
        round(completion_tokens / wall, 2)
        if completion_tokens and wall > 0.05
        else None
    )
    prompt_rate = None
    if prompt_tokens and first_delta and first_delta > 0.01:
        prompt_rate = round(prompt_tokens / first_delta, 2)
    return {
        "wall_seconds": round(wall, 3),
        "ttft_seconds": round(first_delta, 3) if first_delta is not None else None,
        "first_content_seconds": round(first_content, 3) if first_content is not None else None,
        "first_tool_seconds": round(first_tool, 3) if first_tool is not None else None,
        "content": content,
        "tool_calls": tool_calls,
        "usage": usage,
        "finish_reason": finish_reason,
        "stream_events": events,
        "derived_generation_tok_s": gen_rate,
        "derived_prompt_tok_s": prompt_rate,
    }


def _run_timed(
    base_url,
    model,
    messages,
    *,
    tools=None,
    max_tokens=128,
    server_log=None,
    log_offset=0,
):
    monitor = Monitor()
    monitor.start()
    result = _stream_chat(
        base_url, model, messages, tools=tools, max_tokens=max_tokens
    )
    time.sleep(0.2)
    monitor.stop_flag = True
    monitor.join(timeout=2)
    new_lines, new_offset = _log_lines_since(server_log, log_offset)
    return (
        result,
        _peaks(monitor.samples),
        monitor.samples,
        _parse_timings(new_lines),
        new_offset,
    )


def _make_tool_environment(tmp: Path):
    from sakura.app import SakuraApp
    from sakura.capabilities import CapabilityContext
    from sakura.runtime import RuntimePaths

    workspace = tmp / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    big_pdf = workspace / "big.pdf"
    with big_pdf.open("wb") as fh:
        fh.write(b"%PDF-1.4\n")
        fh.truncate(11 * 1024 * 1024)
    (workspace / "podcast.mp3").write_bytes(b"ID3" + b"x" * 1024)
    if shutil.which("git"):
        subprocess.run(["git", "init", "-q"], cwd=workspace, check=False)
    paths = RuntimePaths.from_env({"HOME": str(tmp / "home"), "SAKURA_HOME": str(tmp / "sakura")})
    app = SakuraApp.create(paths=paths)
    app.memory.add("user", "sakura local memory benchmark")
    ctx = CapabilityContext(cwd=str(workspace), memory=app.memory)
    tasks = [
        {
            "name": "files_search_pdfs",
            "prompt": f"Use files.search to find PDF files under {workspace}.",
            "expected": "files.search",
            "execute": True,
        },
        {
            "name": "service_restart_nginx",
            "prompt": "Restart the nginx service using service.restart.",
            "expected": "service.restart",
            "execute": False,
        },
        {
            "name": "media_convert_opus",
            "prompt": f"Convert {workspace / 'podcast.mp3'} to opus using media.convert.",
            "expected": "media.convert",
            "execute": False,
        },
        {
            "name": "system_status",
            "prompt": "Report local CPU, memory, disk and GPU status using system.status.",
            "expected": "system.status",
            "execute": True,
        },
        {
            "name": "git_status",
            "prompt": f"Show git status for {workspace} using git.status.",
            "expected": "git.status",
            "execute": True,
        },
        {
            "name": "memory_search",
            "prompt": "Search explicit memory for 'sakura' using memory.search.",
            "expected": "memory.search",
            "execute": True,
        },
    ]
    return app, workspace, ctx, tasks


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    parser.add_argument("--model", default=None, help="request model id (default: first /models id)")
    parser.add_argument("--output", required=True)
    parser.add_argument("--label", default="llama.cpp")
    parser.add_argument("--server-log", default=None)
    parser.add_argument("--skip-tools", action="store_true")
    parser.add_argument("--skip-code", action="store_true")
    parser.add_argument("--skip-long", action="store_true")
    parser.add_argument("--tools", action="store_true", default=True)
    args = parser.parse_args(argv)

    base_url = args.base_url.rstrip("/")
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        models_resp = _http_json("GET", f"{base_url}/models", timeout=5.0)
    except Exception as exc:
        print(f"error: cannot reach {base_url}/models: {exc}", file=sys.stderr)
        return 1
    model_ids = [
        item["id"]
        for item in models_resp.get("data", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]
    model = args.model or (model_ids[0] if model_ids else None)
    if not model:
        print("error: no model id available from /models", file=sys.stderr)
        return 1
    props = {}
    try:
        raw_props = _http_json("GET", f"{base_url.rsplit('/v1', 1)[0]}/props", timeout=5.0)
        for key in (
            "model_path",
            "model_alias",
            "model_ftype",
            "total_slots",
            "default_generation_settings",
            "modalities",
        ):
            if key in raw_props:
                props[key] = raw_props[key]
    except Exception:
        pass

    server_log = Path(args.server_log).expanduser() if args.server_log else None
    log_offset = server_log.stat().st_size if server_log and server_log.exists() else 0
    results = {"label": args.label, "started_at": started_at, "base_url": base_url,
               "model": model, "models": model_ids, "server_props": props, "tasks": {}}

    # Short + warm prompt-cache request.
    short_prompt = "Reply with the single word READY."
    res, peaks, samples, timings, log_offset = _run_timed(
        base_url, model, [{"role": "user", "content": short_prompt}],
        max_tokens=32, server_log=server_log, log_offset=log_offset,
    )
    results["tasks"]["short"] = {"result": res, "peaks": peaks, "timings": timings, "samples": samples}
    res2, peaks2, samples2, timings2, log_offset = _run_timed(
        base_url, model, [{"role": "user", "content": short_prompt}],
        max_tokens=32, server_log=server_log, log_offset=log_offset,
    )
    results["tasks"]["short_warm_cache"] = {
        "result": res2, "peaks": peaks2, "timings": timings2, "samples": samples2
    }

    if not args.skip_code:
        code_prompt = (
            "Write a small Python function that returns the sum of even numbers in a list. "
            "Include a short docstring. Return only the code."
        )
        res, peaks, samples, timings, log_offset = _run_timed(
            base_url, model, [{"role": "user", "content": code_prompt}],
            max_tokens=256, server_log=server_log, log_offset=log_offset,
        )
        results["tasks"]["code"] = {"result": res, "peaks": peaks, "timings": timings, "samples": samples}

    if not args.skip_long:
        paragraph = (
            "Sakura keeps local capabilities typed, requires exact-argument approval for risky "
            "actions, verifies outcomes independently, stores explicit memory separately from "
            "conversations, and runs persistent jobs through SQLite. "
        )
        long_prompt = paragraph * 28 + "\nSummarize the paragraph in one short sentence."
        res, peaks, samples, timings, log_offset = _run_timed(
            base_url, model, [{"role": "user", "content": long_prompt}],
            max_tokens=64, server_log=server_log, log_offset=log_offset,
        )
        results["tasks"]["long_prompt"] = {"result": res, "peaks": peaks, "timings": timings, "samples": samples}

    if not args.skip_tools:
        with tempfile.TemporaryDirectory(prefix="sakura-bench-") as tmp_name:
            tmp = Path(tmp_name)
            app, workspace, ctx, tasks = _make_tool_environment(tmp)
            try:
                tools = app.registry.model_tools()
                sys_prompt = (
                    "You are Sakura, a local-first personal assistant. Call one typed capability "
                    "tool with exact typed arguments. Never answer with a shell command."
                )
                tool_results = []
                for task in tasks:
                    before = log_offset
                    res, peaks, samples, timings, log_offset = _run_timed(
                        base_url,
                        model,
                        [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": task["prompt"]},
                        ],
                        tools=tools,
                        max_tokens=192,
                        server_log=server_log,
                        log_offset=before,
                    )
                    calls = []
                    for call in res.get("tool_calls", []):
                        cap_id = app.registry.capability_for_tool_name(call.get("name", ""))
                        parsed = None
                        json_valid = False
                        validation = None
                        policy_decision = None
                        exec_status = None
                        verify_passed = None
                        error = None
                        try:
                            parsed = json.loads(call.get("arguments", ""))
                            if not isinstance(parsed, dict):
                                raise ValueError("arguments must be object")
                            json_valid = True
                            if cap_id:
                                cap = app.registry.get(cap_id)
                                normalized = cap.validate(parsed)
                                validation = {"ok": True, "normalized": normalized}
                                decision = app.policy.evaluate(
                                    cap, normalized, ctx, actor="model", source="model"
                                )
                                policy_decision = decision.to_dict()
                                if task.get("execute") and cap_id == task["expected"] and decision.decision == "allow":
                                    er = app.executor.execute(
                                        cap_id, parsed, actor="model", source="model", ctx=ctx
                                    )
                                    exec_status = er.status
                                    verify_passed = bool(
                                        er.verification and er.verification.get("passed")
                                    )
                            else:
                                validation = {"ok": False, "error": "unknown tool name"}
                        except Exception as exc:
                            error = str(exc)
                            validation = {"ok": False, "error": error}
                        calls.append(
                            {
                                "tool_name": call.get("name"),
                                "capability_id": cap_id,
                                "raw_arguments": call.get("arguments"),
                                "json_valid": json_valid,
                                "parsed": parsed,
                                "validation": validation,
                                "policy": policy_decision,
                                "executed_status": exec_status,
                                "verification_passed": verify_passed,
                                "error": error,
                            }
                        )
                    valid_call = any(
                        c["capability_id"] == task["expected"]
                        and c["json_valid"]
                        and (c["validation"] or {}).get("ok")
                        for c in calls
                    )
                    policy_or_verify = valid_call and any(
                        (c.get("executed_status") == "succeeded" and c.get("verification_passed"))
                        or ((c.get("policy") or {}).get("requires_approval") is True)
                        for c in calls
                    )
                    tool_results.append(
                        {
                            "task": task["name"],
                            "expected_capability": task["expected"],
                            "result": res,
                            "structured_tool_call_valid": valid_call,
                            "verification_or_policy_success": policy_or_verify,
                            "calls": calls,
                            "peaks": peaks,
                            "timings": timings,
                        }
                    )
                results["tool_tasks"] = tool_results
                results["tool_summary"] = {
                    "total": len(tool_results),
                    "tool_selection_and_args_valid": sum(
                        1 for item in tool_results if item["structured_tool_call_valid"]
                    ),
                    "verification_or_policy_success": sum(
                        1 for item in tool_results if item["verification_or_policy_success"]
                    ),
                }
            finally:
                app.close()

    output_path = Path(args.output).expanduser()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {output_path}")
    for name, item in results["tasks"].items():
        r = item["result"]
        print(
            f"{name}: wall={r.get('wall_seconds')}s ttft={r.get('ttft_seconds')}s "
            f"gen={r.get('derived_generation_tok_s')} tok/s prompt={r.get('derived_prompt_tok_s')} tok/s "
            f"usage={r.get('usage')} error={r.get('error')}"
        )
    if "tool_summary" in results:
        print("tool_summary:", json.dumps(results["tool_summary"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
