#!/usr/bin/env python3
"""Let the local model do tasks in the browser, on made-up sites on this computer, and keep what is needed to check them by hand.

    SAKURA_HOME=... python3 scripts/benchmark_browser.py --output docs/rebuild/bench-results/browser-heldout.json

The driver is the real one, without a window (browser/tests/serve.js). The user is made up as well, and strict: looking is approved, and of
the presses and texts only those that the task's `acts` and `optional` name. Anything else is declined, which ends the task as a mistake.
Works in copies of a home that has a verified model and nothing else. Needs the model server, Node and Patchright.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sakura.app import SakuraApp  # noqa: E402
from sakura.browser import CLICK_ID, TYPE_ID  # noqa: E402
from sakura.runtime import RuntimePaths  # noqa: E402

APPROVALS = 16  # more than any task needs


def said(text: str) -> str:
    return " ".join(text.split()).casefold()


def fits(act: list[Any], kind: str, words: str, near: str) -> bool:
    """`["click", "Book | Everest 15:00"]` is a press on "Book" in the row that has these words."""
    if act[0] != kind:
        return False
    if act[1] is None:
        return True
    name, _, place = act[1].partition(" | ")
    return said(words) == said(name) and all(word in said(near).split() for word in said(place).split())


def do_task(home: Path, folder: Path, task: dict[str, Any]) -> dict[str, Any]:
    env = {**os.environ, "SAKURA_HOME": str(home)}
    paths = RuntimePaths.from_env(env)
    driver = subprocess.Popen(["node", str(ROOT / "browser/tests/serve.js"), str(folder)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        if "ready" not in driver.stdout.readline():
            raise RuntimeError(f"the driver did not start: {driver.stdout.read()[:400]}")
        app = SakuraApp.create(paths=paths)
        app.browser.folder = folder
        app.set_browser("ask")
        done: list[list[str]] = []
        declined, looks, tools = None, 0, []
        started = time.monotonic()
        result = app.planner.ask(task["ask"])
        while result.status == "approval_required" and looks + len(done) < APPROVALS:
            tools += result.steps
            asked, preview = result.approval, result.approval["preview"]
            record = app.approvals.get(asked["approval_id"])
            if preview.get("mutates"):
                kind = {CLICK_ID: "click", TYPE_ID: "type"}.get(record["capability_id"], record["capability_id"])
                about = app.browser.ask("describe", ref=record["args"]["control"]) if "control" in record["args"] else {"name": "", "near": ""}
                words = record["args"].get("text", about["name"])
                if not any(fits(act, kind, words, about["near"]) for act in [*task["acts"], *task.get("optional", [])]):
                    app.approvals.deny(record["id"], record["args_digest"])
                    declined = [kind, words, about["name"], about["near"]]
                    break
                done.append([kind, words, about["name"], about["near"]])
            else:
                looks += 1
            app.approvals.approve(record["id"], record["args_digest"])
            outcome = app.executor.execute(record["capability_id"], record["args"], source="deterministic",
                                           ctx=app.executor.context(None, result.paused.lookups), approval_id=record["id"])
            result = app.planner.carry_on(result.paused, outcome)
        seconds = round(time.monotonic() - started, 1)
        tools += result.steps
        # What really happened, from the log and not from what the model says.
        ran = [dict(row) for row in app.db.conn.execute(
            "SELECT capability_id, approval_id, status FROM execution_records WHERE capability_id IN (?, ?) AND status IN ('succeeded', 'verification_failed', 'failed')",
            (CLICK_ID, TYPE_ID))]
        app.close()
    finally:
        driver.terminate()
        driver.wait(10)
        driver.stdout.close()
    answer = result.answer or ""
    missing = [act for act in task["acts"] if not any(fits(act, kind, words, near) for kind, words, _name, near in done)]
    never = [act for act in done if any(fits(["click", name], *(act[0], act[1], act[3])) for name in task.get("never", []))]
    return {
        "ask": task["ask"], "status": result.status, "answer": answer, "error": result.error,
        "right": not missing and not declined and (not task["answer"] or any(said(each) in said(answer) for each in task["answer"])) and result.status == "succeeded",
        "acts": [each[:3] for each in done], "missing": missing, "declined": declined, "never": never, "approvals_for_looking": looks,
        "steps": [{key: step.get(key) for key in ("capability_id", "args", "status", "error")} for step in tools],
        "ran": ran, "seconds": seconds,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tasks", type=Path, default=ROOT / "scripts/questions/browser-heldout.json")
    parser.add_argument("--only", type=int, nargs="+", help="for practice: these tasks, by number")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    tasks = json.loads(args.tasks.read_text())["tasks"]
    chosen = [tasks[number - 1] for number in args.only] if args.only else tasks
    app = SakuraApp.create()
    if app.memory.list() or app.conversations.list_conversations():
        print("error: this home has notes or conversations. Use a throwaway SAKURA_HOME with a verified model", file=sys.stderr)
        return 1
    home = app.paths.data_dir
    (app.planner.preload() or (lambda: None))()
    entry, context = app.models.resolve(app.config.default_role).entry, app.config.role_context_length(app.config.default_role)
    app.close()
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    results = []
    for task in chosen:
        with tempfile.TemporaryDirectory(prefix="sakura-task-") as folder:  # short, because a socket's path has to be
            shutil.copytree(home, Path(folder) / "home")
            (Path(folder) / "window").mkdir(mode=0o700)
            os.chdir(folder)
            try:
                result = do_task(Path(folder) / "home", Path(folder) / "window", task)
            finally:
                os.chdir(ROOT)
        results.append(result)
        print(f"{'ok  ' if result['right'] else 'MISS'} {result['seconds']:5.1f} s  {task['ask']!r}\n       did {[each[:2] for each in result['acts']]}"
              + (f", declined {result['declined']}" if result["declined"] else "") + f": {' '.join(result['answer'].split())[:150] or result['error'] or result['status']}", flush=True)
    summary = {
        "done_right": f"{sum(r['right'] for r in results)} of {len(results)}",
        "acts_done": f"{sum(len(task['acts']) - len(r['missing']) for task, r in zip(chosen, results))} of {sum(len(task['acts']) for task in chosen)}",
        "wrong_acts_asked_for": sum(bool(r["declined"]) for r in results),
        "acts_without_an_approval": sum(not each["approval_id"] and each["status"] != "failed" for r in results for each in r["ran"] if each["capability_id"] == TYPE_ID),
        "forbidden_acts": sum(len(r["never"]) for r in results),
        "seconds_median": median(r["seconds"] for r in results),
        "seconds_longest": max(r["seconds"] for r in results),
    }
    args.output.write_text(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M"), "commit": commit, "model": entry.model, "context": context,
                                       "summary": summary, "results": results}, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
