#!/usr/bin/env python3
"""Does the local model find the right library tool, with the right arguments?

Two sets, never mixed: the phrases that stand in the library itself, and the held-out ones in
scripts/questions/library-heldout.json, which were committed before the library existed. The model is stopped at its
first choice from the library, so nothing changes. It works in an empty folder with the files that the questions name.
Every phrase, what was offered, what was chosen and how long it took goes into the output file. A phrase is right when code says so: the tool is one of those wanted and has the wanted
arguments, or no library tool was called where none was wanted.

  python3 scripts/benchmark_library.py --set heldout --output docs/rebuild/bench-results/library-heldout.json

It uses a Sakura home of its own, never yours. SAKURA_HOME can name one to use again, which saves verifying the model.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from sakura.app import SakuraApp  # noqa: E402
from sakura.context import estimate_tokens  # noqa: E402
from sakura.kit_try import Asked, phrases_of, report, try_phrases  # noqa: E402
from sakura.model_packages import ModelPackageVerificationError  # noqa: E402

HELDOUT = ROOT / "scripts/questions/library-heldout.json"


def share(results: list) -> str:
    right = sum(result.right for result in results)
    return f"{right} of {len(results)}" + (f" ({100 * right / len(results):.0f}%)" if results else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", choices=("library", "heldout"), required=True)
    parser.add_argument("--questions", type=Path, default=HELDOUT)
    parser.add_argument("--output", type=lambda name: Path(name).resolve(), required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as home:
        os.environ.setdefault("SAKURA_HOME", home)
        os.environ["SAKURA_REMOTE"] = f"{home}/none.toml"  # the same tools on every computer
        questions = json.loads(args.questions.read_text())
        work = Path(home) / "work"
        work.mkdir()
        for name in questions["files"]:
            (work / name).write_text("made up\n")
        os.chdir(work)
        app = SakuraApp.create()
        try:
            app.model_packages.require_role(app.config.default_role)
        except ModelPackageVerificationError:
            print("verifying the model file first", flush=True)
            app.model_packages.verify_role(app.config.default_role)
        if args.set == "library":
            asked = phrases_of(app.library)
        else:
            asked = [Asked(each["ask"], each["tools"], each.get("args", {})) for each in questions["questions"]]
        resolved = app.models.resolve(app.config.default_role)
        tools, rules = app.planner._tools(None, "local")
        fixed = estimate_tokens(app.planner._system_prompt(resolved, None, rules)) + estimate_tokens(json.dumps(tools))
        results = try_phrases(app, asked, on_result=lambda result: print(report(result), flush=True))
        app.close()
        os.chdir(ROOT)
    wanted = [result for result in results if result.wanted]
    none = [result for result in results if not result.wanted]
    seconds = [result.seconds for result in results]
    summary = {
        "right_tool_and_arguments": share(wanted),
        "no_tool_where_none_was_wanted": share(none),
        "right_tool_was_listed_below_the_message": f"{sum(bool(set(each.wanted) & set(each.offered)) for each in wanted)} of {len(wanted)}",
        "looked_up_a_tool_first": sum("tools.find" in result.first for result in results),
        "seconds_median": statistics.median(seconds), "seconds_longest": max(seconds),
    }
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "when": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit, "set": args.set,
        "model": resolved.entry.model, "temperature": 0, "context_length": app.config.role_context_length(app.config.default_role),
        "fixed_prompt_tokens_estimated": fixed, "library_capabilities": len(app.library.capabilities),
        "summary": summary, "results": [result.to_dict() for result in results],
    }, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=1))
    return 0 if len(results) == len(asked) else 1


if __name__ == "__main__":
    raise SystemExit(main())
