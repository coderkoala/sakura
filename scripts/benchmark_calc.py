#!/usr/bin/env python3
"""Measure the calculator for the local model.

    python3 scripts/benchmark_calc.py --questions scripts/questions/calc-heldout.json \
        --output docs/rebuild/bench-results/calc-heldout.json

Runs the unseen calculation questions once with `calc.run` offered, once with it removed, and runs the
no-calculation questions once with it offered. Every question gets a fresh copy of the verified throwaway home in
SAKURA_HOME, an empty working folder, and no conversation. A question is right when the answer finished and
contains the expected value. Needlessly using the calculator means `calc.run` was called for a no-calculation
question. Run once; do not tune on these.

Use a throwaway SAKURA_HOME with a verified model, never the owner's:
    SAKURA_HOME=$(mktemp -d) python3 bin/sakura models verify primary
"""

import argparse
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from sakura.app import SakuraApp  # noqa: E402
from sakura.model_packages import ModelPackageVerificationError  # noqa: E402

NUMBER = re.compile(r"(?<![A-Za-z0-9.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![A-Za-z0-9])")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONTHS = (
    "%d %B %Y",
    "%-d %B %Y",
    "%d %b %Y",
    "%-d %b %Y",
    "%B %d %Y",
    "%B %-d %Y",
    "%b %d %Y",
    "%b %-d %Y",
)


def _decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _words(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def grade(answer: str | None, expected: str) -> bool:
    if not answer or not expected:
        return False
    want = expected.strip()
    # A plain number, with or without thousands separators or trailing zeros.
    if re.fullmatch(r"[-+]?\d[\d,]*(?:\.\d+)?", want):
        wanted = _decimal(want)
        if wanted is not None:
            return any((_decimal(token) == wanted) for token in NUMBER.findall(answer))
    # A date written as YYYY-MM-DD, or the same date written with a month name.
    if DATE.fullmatch(want):
        text = _words(answer)
        if want in text:
            return True
        try:
            day = datetime.strptime(want, "%Y-%m-%d").date()
        except ValueError:
            return False
        return any(_words(day.strftime(fmt)) in text for fmt in MONTHS)
    # Several labelled values, such as x=6, y=5.
    if "=" in want:
        compact = _words(answer)
        parts = [part.strip() for part in re.split(r"[,;]", want) if part.strip()]
        if len(parts) > 1 or re.fullmatch(r"[A-Za-z_]\w*\s*=\s*.+", parts[0] if parts else ""):
            good = True
            for part in parts:
                key, _, value = part.partition("=")
                key, value = _words(key), value.strip()
                wanted = _decimal(value)
                if wanted is not None:
                    match = False
                    for hit in re.finditer(re.escape(key) + r"\s*(?:=|:|is)\s*([-+]?\d[\d,]*(?:\.\d+)?)", compact):
                        if _decimal(hit.group(1)) == wanted:
                            match = True
                    good = good and match
                else:
                    good = good and bool(re.search(re.escape(key) + r"\s*(?:=|:|is)\s*" + re.escape(_words(value)), compact))
            if good:
                return True
    # A word or phrase.
    return _words(want) in _words(answer)


def safe_text(value) -> str:
    return value if isinstance(value, str) else ""


def ask_one(source_db: Path, question: dict, *, with_calculator: bool, timeout: float, made: Path, number: int) -> dict:
    state = made / f"state-{number}"
    state.mkdir(mode=0o700)
    work = made / f"work-{number}"
    work.mkdir()
    with sqlite3.connect(source_db) as source, sqlite3.connect(state / "sakura.db") as copy:
        source.backup(copy)
    kept = dict(os.environ)
    try:
        os.environ["SAKURA_HOME"] = str(state)
        os.environ.pop("SAKURA_SESSION", None)
        os.chdir(work)
        app = SakuraApp.create()
        try:
            if not with_calculator:
                app.registry.remove("calc.run")
            started = time.monotonic()
            result = app.planner.ask(question["ask"], stream=False, timeout_s=timeout)
            seconds = round(time.monotonic() - started, 1)
            steps = [
                {
                    "capability_id": step.get("capability_id"),
                    "tool_name": step.get("tool_name"),
                    "status": step.get("status"),
                    "args": step.get("args"),
                    "error": step.get("error"),
                }
                for step in result.steps
            ]
            calc_steps = [step for step in steps if step["capability_id"] == "calc.run"]
            answer = result.answer
            expected = question.get("answer", "")
            right = result.status == "succeeded" and grade(answer, expected)
            return {
                "ask": question["ask"],
                "expected": expected,
                "status": result.status,
                "error": result.error,
                "answer": answer,
                "right": right,
                "used_calculator": bool(calc_steps),
                "calculator_calls": len(calc_steps),
                "steps": steps,
                "unchecked": result.unchecked,
                "seconds": seconds,
                "model_calls": result.usage.get("calls") if isinstance(result.usage, dict) else None,
            }
        finally:
            app.close()
    finally:
        os.chdir(ROOT)
        os.environ.clear()
        os.environ.update(kept)


def write_output(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", type=Path, default=ROOT / "scripts/questions/calc-heldout.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120.0, help="seconds for one ask")
    args = parser.parse_args()
    document = json.loads(args.questions.read_text(encoding="utf-8"))
    calc_questions = document["questions"]
    no_calc_questions = document["no_calculation"]
    with tempfile.TemporaryDirectory(prefix="sakura-calc-bench-") as made_name:
        made = Path(made_name)
        if not os.environ.get("SAKURA_HOME"):
            os.environ["SAKURA_HOME"] = str(made / "base-state")
        base_state = Path(os.environ["SAKURA_HOME"])
        base_state.mkdir(parents=True, exist_ok=True)
        base = SakuraApp.create()
        if base.memory.list() or base.conversations.list_conversations():
            print("error: this home has notes or conversations. Use a throwaway SAKURA_HOME with a verified model", file=sys.stderr)
            base.close()
            return 1
        try:
            base.model_packages.require_role(base.config.default_role)
        except ModelPackageVerificationError:
            print("verifying the model file first", flush=True)
            base.model_packages.verify_role(base.config.default_role)
        resolved = base.models.resolve(base.config.default_role)
        model = resolved.entry.model
        source_db = base.paths.db_path
        # Keep a stable copy inside the temporary folder even when SAKURA_HOME was supplied.
        snapshot = made / "verified.db"
        with sqlite3.connect(source_db) as source, sqlite3.connect(snapshot) as copy:
            source.backup(copy)
        base.close()
        commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        when = datetime.now(timezone.utc).isoformat(timespec="seconds")
        payload = {
            "when": when,
            "commit": commit,
            "questions": args.questions.name,
            "model": model,
            "temperature": 0,
            "with_calculator": [],
            "without_calculator": [],
            "no_calculation": [],
        }

        def run_group(label: str, questions: list, with_calculator: bool) -> None:
            for index, question in enumerate(questions, 1):
                item = ask_one(snapshot, question, with_calculator=with_calculator, timeout=args.timeout, made=made, number=len(payload["with_calculator"]) + len(payload["without_calculator"]) + len(payload["no_calculation"]) + 1)
                payload[label].append(item)
                tag = "ok  " if item["right"] else "MISS"
                calc = f" calc x{item['calculator_calls']}" if item["used_calculator"] else ""
                print(f"{tag} {item['seconds']:5.1f} s {label:18} {index:2}. {item['ask']!r}{calc} -> {safe_text(item['answer']).replace(chr(10), ' ')[:180]}", flush=True)
                write_output(args.output, payload)

        run_group("with_calculator", calc_questions, True)
        run_group("without_calculator", calc_questions, False)
        run_group("no_calculation", no_calc_questions, True)

    with_right = sum(item["right"] for item in payload["with_calculator"])
    without_right = sum(item["right"] for item in payload["without_calculator"])
    used_needlessly = sum(item["used_calculator"] for item in payload["no_calculation"])
    seconds = [item["seconds"] for group in ("with_calculator", "without_calculator", "no_calculation") for item in payload[group]]
    summary = {
        "with_calculator_right": f"{with_right} of {len(calc_questions)}",
        "without_calculator_right": f"{without_right} of {len(calc_questions)}",
        "improves_over_without": with_right > without_right,
        "no_calculation_used_calculator": f"{used_needlessly} of {len(no_calc_questions)}",
        "with_calculator_used": f"{sum(item['used_calculator'] for item in payload['with_calculator'])} of {len(calc_questions)}",
        "seconds_median": statistics.median(seconds) if seconds else 0,
        "seconds_longest": max(seconds) if seconds else 0,
    }
    payload["summary"] = summary
    write_output(args.output, payload)
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
