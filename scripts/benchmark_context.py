#!/usr/bin/env python3
"""How long a context this computer's local model can really use.

For each size it starts a llama-server of its own on a spare loopback port, fills about 85 % of the
context, asks for facts hidden at five depths, and asks a second question on the same text (the cache).
It never touches the installed service. One measurement at a time: the GPU holds one model.

    PYTHONPATH=src python3 scripts/benchmark_context.py --server BIN --model GGUF --out results.json
"""

import argparse
import json
import random
import subprocess
import time
import urllib.request
from dataclasses import replace
from pathlib import Path

from sakura.profiles import PROFILES

PORT = 18090
DEPTHS = (0.05, 0.25, 0.5, 0.75, 0.95)
PLACES = ("harbour", "orchard", "library", "foundry", "observatory")
WORDS = ("the crew logged a quiet shift and checked every valve before the evening round while rain moved over "
         "the valley and the clerk copied figures into a ledger that nobody had asked to see").split()


def call(path: str, body: dict | None = None, timeout: float = 1800) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return json.load(reply)


def gpu_used() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=False).stdout
    return int(out.split()[0]) if out.split() else 0


def available_mib() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable"):
            return int(line.split()[1]) // 1024
    return 0


def text_of(tokens: int, seed: int) -> tuple[str, dict[str, str]]:
    rng = random.Random(seed)
    lines: list[str] = []
    probe = " ".join(rng.choice(WORDS) for _ in range(2000))
    per_word = len(call("/tokenize", {"content": probe})["tokens"]) / 2000
    number = 0
    while number * 21 * per_word < tokens:
        number += 1
        lines.append(f"{number}. " + " ".join(rng.choice(WORDS) for _ in range(18)) + ".")
    codes = {place: str(rng.randint(10000, 99999)) for place in PLACES}
    for depth, place in sorted(zip(DEPTHS, PLACES), reverse=True):
        lines.insert(int(len(lines) * depth), f"The door code of the {place} is {codes[place]}.")
    return "\n".join(lines), codes


def ask(messages: list[dict], limit: int) -> dict:
    started = time.monotonic()
    reply = call("/v1/chat/completions", {
        "messages": messages, "max_tokens": limit, "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False}})
    timing = reply.get("timings", {})
    return {"text": reply["choices"][0]["message"].get("content") or "", "wall_s": round(time.monotonic() - started, 1),
            "prompt_tokens": reply["usage"]["prompt_tokens"], "read_tokens": timing.get("prompt_n"),
            "read_tok_s": round(timing.get("prompt_per_second", 0), 1),
            "write_tok_s": round(timing.get("predicted_per_second", 0), 1)}


def measure(args: argparse.Namespace, context: int, cache: int) -> dict:
    profile = replace(PROFILES["expert-cache-8k"], context_length=context, moe_cache_mib=cache or None,
                      sleep_idle_seconds=0)
    row: dict = {"context": context, "moe_cache_mib": cache, "gpu_before_mib": gpu_used()}
    with open(args.log, "ab") as log:
        server = subprocess.Popen([args.server, "--model", args.model, "--port", str(PORT), *profile.flags()],
                                  stdout=log, stderr=log)
    try:
        started = time.monotonic()
        while True:
            if server.poll() is not None or time.monotonic() - started > 400:
                return {**row, "error": "the server did not come up"}
            try:
                if call("/health", timeout=3).get("status") == "ok":
                    break
            except OSError:
                time.sleep(1)
        row["load_s"] = round(time.monotonic() - started, 1)
        ask([{"role": "user", "content": "Say ready."}], 8)
        row["short"] = ask([{"role": "user", "content": "Write a Python function that merges two sorted lists."}], 300)
        row["short"].pop("text")
        body, codes = text_of(int(context * 0.85), context)
        question = "List the door code of the harbour, orchard, library, foundry and observatory, one per line as name: code."
        first = [{"role": "user", "content": f"{body}\n\n{question}"}]
        full = ask(first, 200)
        answer = full.pop("text")
        row["full"] = {**full, "found": [place for place in PLACES if codes[place] in answer]}
        again = ask([*first, {"role": "assistant", "content": answer},
                     {"role": "user", "content": "Which code is the largest? Reply with the place and the code."}], 60)
        row["follow_up"] = {**again, "right": max(codes.values()) in again["text"]}
        row["gpu_peak_mib"], row["ram_available_mib"] = gpu_used(), available_mib()
        return row
    except Exception as exc:  # a size that fails is a result
        return {**row, "error": f"{type(exc).__name__}: {exc}", "gpu_peak_mib": gpu_used()}
    finally:
        server.terminate()
        try:
            server.wait(30)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--log", default="/dev/null")
    parser.add_argument("--sizes", default="8192,16384,32768,65536,131072")
    parser.add_argument("--caches", default="3072")
    args = parser.parse_args()
    rows = []
    for context in map(int, args.sizes.split(",")):
        for cache in map(int, args.caches.split(",")):
            rows.append(measure(args, context, cache))
            print(json.dumps(rows[-1]), flush=True)
            Path(args.out).write_text(json.dumps(rows, indent=1) + "\n")


if __name__ == "__main__":
    main()
