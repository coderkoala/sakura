#!/usr/bin/env python3
"""Ask the local model questions with the real web, and keep everything needed to check the result by hand.

    SAKURA_HOME=... python3 scripts/benchmark_web.py --output docs/rebuild/bench-results/web-heldout.json

Uses a throwaway home for everything except the model's verification, so your notes and conversations play no part. Needs the
model server and the search service. Nothing is asked twice, and no answer is judged by a model: `answer` in the question file
says what has to be in it. Read the answers yourself; what is right today is wrong next year.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sakura.app import SakuraApp  # noqa: E402
from sakura.web import LOOKUP_IDS, Lookups  # noqa: E402
from sakura.webpage import squash  # noqa: E402


def numbers_found(answer: str, lookups: Lookups) -> tuple[int, int]:
    """Of the numbers in sentences that name a page, how many stand on that page."""
    found = total = 0
    for sentence in re.split(r"(?<=[.!?।])\s+|\n", answer):
        pages = [int(number) for number in re.findall(r"\[(\d+)\]", sentence) if 1 <= int(number) <= len(lookups.pages)]
        said = re.findall(r"\d[\d.,]*\d|\d", re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", "", sentence))
        for number in said if pages else ():
            total += 1
            found += any(squash(number) in lookups.text_of(page) for page in pages)
    return found, total


def ask(app: SakuraApp, question: dict, seen: list[Lookups]) -> dict:
    seen.clear()
    started = time.monotonic()
    result = app.planner.ask(question["ask"], save=False)
    seconds = round(time.monotonic() - started, 2)
    steps = [step for step in result.steps if step.get("capability_id") in LOOKUP_IDS]
    looked = any(step["status"] == "succeeded" for step in steps)
    answer = result.answer or ""
    wanted = question["answer"]
    found, total = numbers_found(answer, seen[-1]) if seen else (0, 0)
    pages = [page for step in steps for page in json.loads(app.audit.get(step["audit_id"])["output_summary"] or "{}").get("_fetched", [])] if looked else []
    return {
        "ask": question["ask"],
        "should_look_up": question["look_up"],
        "looked_up": looked,
        "status": result.status,
        "known_answer": wanted,
        "right": any(squash(each) in squash(answer) if squash(each) else each in answer for each in wanted) if wanted else None,
        "answer": answer,
        "sources": result.sources,
        "steps": [{key: step.get(key) for key in ("capability_id", "args", "status", "error")} for step in result.steps],
        "numbers_on_cited_page": [found, total],
        "warned": result.unchecked,
        "pages": pages,
        "seconds": seconds,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", type=Path, default=ROOT / "scripts/questions/web-heldout.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=("on", "off"), default="on")
    args = parser.parse_args()
    questions = json.loads(args.questions.read_text())["questions"]
    app = SakuraApp.create()
    if app.memory.list() or app.conversations.list_conversations():
        print("error: this home has notes or conversations. Use a throwaway SAKURA_HOME with a verified model", file=sys.stderr)
        return 1
    app.set_web(args.mode)
    if args.mode == "on" and app.web.problem():
        print(f"error: {app.web.problem()}", file=sys.stderr)
        return 1
    seen: list[Lookups] = []
    make = app.planner._lookups

    def remember(*options):
        lookups = make(*options)
        if lookups is not None:
            seen.append(lookups)
        return lookups

    app.planner._lookups = remember
    started = time.monotonic()
    (app.planner.preload() or (lambda: None))()  # the first question should not pay for a model that was asleep
    wake = round(time.monotonic() - started, 1)
    results = []
    with tempfile.TemporaryDirectory(prefix="sakura-web-") as folder:
        os.chdir(folder)
        for question in questions:
            result = ask(app, question, seen)
            results.append(result)
            verdict = "ok  " if result["looked_up"] == result["should_look_up"] and result["right"] is not False else "MISS"
            print(f"{verdict} {result['seconds']:5.1f} s  {'web ' if result['looked_up'] else 'mem '} {result['ask']!r}: "
                  f"{' '.join(result['answer'].split())[:110] or result['status']}", flush=True)
        os.chdir(ROOT)
    needed, not_needed = [r for r in results if r["should_look_up"]], [r for r in results if not r["should_look_up"]]
    known = [r for r in results if r["right"] is not None]
    found, total = (sum(r["numbers_on_cited_page"][i] for r in results) for i in (0, 1))
    summary = {
        "looked_up_when_it_should": f"{sum(r['looked_up'] for r in needed)} of {len(needed)}",
        "left_alone_when_it_should": f"{sum(not r['looked_up'] for r in not_needed)} of {len(not_needed)}",
        "known_answer_is_in_the_answer": f"{sum(r['right'] for r in known)} of {len(known)}",
        "numbers_that_stand_on_the_cited_page": f"{found} of {total}",
        "seconds_median_with_a_search": median([r["seconds"] for r in results if r["looked_up"]] or [0]),
        "seconds_median_without": median([r["seconds"] for r in results if not r["looked_up"]] or [0]),
        "seconds_longest": max(r["seconds"] for r in results),
        "seconds_to_wake_the_model_first": wake,
    }
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    entry = app.models.resolve(app.config.default_role).entry
    args.output.write_text(json.dumps({
        "when": time.strftime("%Y-%m-%d %H:%M"), "commit": commit, "model": entry.model, "mode": args.mode,
        "context": app.config.role_context_length(app.config.default_role), "summary": summary, "results": results,
    }, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=1))
    app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
