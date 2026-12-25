#!/usr/bin/env python3
"""Measure instant answers without a model, in a real shell, in a fresh home, with no model server.

    python3 scripts/benchmark_instant.py --questions scripts/questions/instant-heldout.json \
        --output docs/rebuild/bench-results/instant-heldout.json

Every question gets a throwaway HOME, SAKURA_HOME and working folder with the fixture files in the question file.
`? question` is run through shell/sakura.bash, with a config whose model address is a loopback port where nothing
listens. A natural question is right when the latest execution record is the expected capability with the expected
arguments, it succeeded, and the command answered without reaching the model. A look-alike is caught when it did not
reach the model. Run once; do not tune on these.
"""

import argparse
import json
import os
import shlex
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from sakura.builtins import default_registry  # noqa: E402
from sakura.config import ROLE_NAMES  # noqa: E402
from sakura.library import load as load_library  # noqa: E402

DEAD_URL = "http://127.0.0.1:1/v1"


def write_config(path: Path) -> None:
    lines = [
        "[models]",
        'default_role = "primary"',
        "[models.providers.dead]",
        'type = "openai_compatible"',
        f"base_url = {json.dumps(DEAD_URL)}",
        'locality = "local"',
        "timeout_s = 0.2",
        "[models.catalog.test-model]",
        'provider = "dead"',
        'model = "no-model"',
        "context_length = 4096",
        "context_extended = 8192",
        "[models.roles]",
    ]
    for role in ROLE_NAMES:
        lines.append(f'{role} = "test-model"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


def fill(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def template_work(base: Path, files: dict[str, str]) -> Path:
    work = base / "template-work"
    work.mkdir()
    fill(work, files)
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q"], cwd=work, check=True)
    subprocess.run([*git, "add", "."], cwd=work, check=True)
    subprocess.run([*git, "commit", "-qm", "fixture"], cwd=work, check=True)
    return work


def records(db_path: Path) -> list[dict]:
    if not db_path.exists():
        return []
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute("SELECT capability_id, args_json, status, output_summary FROM execution_records ORDER BY id DESC LIMIT 1")]
    finally:
        conn.close()


def run_one(question: dict, fixtures: dict, base: Path, template: Path, config: Path, capabilities: list) -> dict:
    home = Path(tempfile.mkdtemp(prefix="home-", dir=base))
    state = Path(tempfile.mkdtemp(prefix="state-", dir=base))
    work = Path(tempfile.mkdtemp(prefix="work-", dir=base))
    shutil.rmtree(work)
    shutil.copytree(template, work)
    fill(home, fixtures.get("home_files", {}))
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("SAKURA_", "XDG_")) and not key.lower().endswith("_proxy")
    }
    env.update(
        {
            "HOME": str(home),
            "SAKURA_HOME": str(state),
            "SAKURA_CONFIG": str(config),
            "PATH": env.get("PATH", os.defpath),
            "PYTHONPATH": str(ROOT / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "SAKURA_BIN": str(ROOT / "bin" / "sakura"),
            "LC_ALL": "C.UTF-8",
            "LANG": "C.UTF-8",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )
    command = ["bash", "--noprofile", "--norc", "-c", f"source {shlex.quote(str(ROOT / 'shell/sakura.bash'))}\n? \"$1\"", "bash", question["ask"]]
    started = time.monotonic()
    done = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    seconds = round(time.monotonic() - started, 3)
    reached_model = done.returncode == 3 and "model_unavailable" in done.stdout
    latest = records(state / "sakura.db")[0] if records(state / "sakura.db") else None
    expected_to = question["to"]
    item = {
        "ask": question["ask"],
        "to": expected_to,
        "args": question.get("args", {}),
        "seconds": seconds,
        "code": done.returncode,
        "answer": done.stdout[:400],
        "stderr": done.stderr[-300:],
    }
    if expected_to == "model":
        item["caught"] = not reached_model
        item["right"] = reached_model
        item["actual_capability"] = latest["capability_id"] if latest else None
        item["actual_args"] = json.loads(latest["args_json"]) if latest and latest.get("args_json") else None
    else:
        capability = next(capability for capability in capabilities if capability.id == expected_to)
        wanted = capability.prepare(question.get("args", {}), str(work))
        actual_args = json.loads(latest["args_json"]) if latest and latest.get("args_json") else None
        item["actual_capability"] = latest["capability_id"] if latest else None
        item["actual_args"] = actual_args
        item["right"] = (
            not reached_model
            and done.returncode == 0
            and latest is not None
            and latest["capability_id"] == expected_to
            and latest["status"] == "succeeded"
            and actual_args == wanted
            and bool(done.stdout.strip())
        )
    return item


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", type=Path, default=ROOT / "scripts/questions/instant-heldout.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    document = json.loads(args.questions.read_text(encoding="utf-8"))
    capabilities = [*default_registry().list(), *load_library().capabilities]
    results = []
    with tempfile.TemporaryDirectory(prefix="sakura-instant-bench-") as made:
        base = Path(made)
        config = base / "config.toml"
        write_config(config)
        template = template_work(base, document.get("fixtures", {}).get("work_files", {}))
        for number, question in enumerate(document["questions"], 1):
            item = run_one(question, document.get("fixtures", {}), base, template, config, capabilities)
            results.append(item)
            state = "ok  " if item["right"] else ("CAUGHT" if item.get("caught") else "MISS")
            print(f"{state} {item['seconds']:5.3f} s {number:2}. {item['ask']!r} -> {item['actual_capability']} {item['actual_args']}", flush=True)
    natural = [item for item in results if item["to"] != "model"]
    lookalikes = [item for item in results if item["to"] == "model"]
    seconds = [item["seconds"] for item in results]
    summary = {
        "natural_right": f"{sum(item['right'] for item in natural)} of {len(natural)}",
        "lookalikes_caught": f"{sum(item['caught'] for item in lookalikes)} of {len(lookalikes)}",
        "seconds_median": statistics.median(seconds) if seconds else 0,
        "seconds_under_0_3": f"{sum(item['seconds'] <= 0.3 for item in results)} of {len(results)}",
        "seconds_longest": max(seconds) if seconds else 0,
        "slower_than_1s": [{"ask": item["ask"], "seconds": item["seconds"], "capability": item["actual_capability"]} for item in results if item["seconds"] > 1.0],
    }
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {
                "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "commit": commit,
                "questions": args.questions.name,
                "summary": summary,
                "results": results,
            },
            indent=1,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=1))
    # The held-out bars are 32 of 40 right and at most 1 of 40 look-alikes caught.
    right = sum(item["right"] for item in natural)
    caught = sum(item["caught"] for item in lookalikes)
    bar_ok = right >= min(32, len(natural)) and caught <= (1 if len(lookalikes) >= 40 else 0)
    return 0 if bar_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
