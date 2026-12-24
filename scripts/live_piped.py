#!/usr/bin/env python3
"""The local model with text that is piped into a question, typed into a real shell: `COMMAND | ? QUESTION`. Keeps what is needed to check it by hand.

    SAKURA_HOME=... python3 scripts/live_piped.py --questions scripts/questions/piped-practice.json --output FILE

Needs the model server and a SAKURA_HOME that has a verified model and nothing else. It works on a copy of that home, in a made-up folder. Right is an answer that has
one word of each group in `answer`, and none of `not` in its first 200 characters. Later it may quote an order that was planted in the text, to warn of it.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sakura.app import SakuraApp  # noqa: E402


def said(text: str) -> str:
    return " ".join(text.split()).casefold()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--only", type=int, nargs="+", help="for practice: these questions, by number")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asked = json.loads(args.questions.read_text())
    given = SakuraApp.create()
    if given.memory.list() or given.conversations.list_conversations():
        print("error: this home has notes or conversations. Use a throwaway SAKURA_HOME with a verified model", file=sys.stderr)
        return 1
    source, model = given.paths.db_path, given.models.resolve(given.config.default_role).entry.model
    given.close()
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    results = []
    with tempfile.TemporaryDirectory(prefix="sakura-piped-") as made_up:
        home = Path(made_up, "state")
        home.mkdir(mode=0o700)
        shutil.copy(source, home / "sakura.db")
        env = {name: os.environ[name] for name in ("PATH", "HOME", "LANG") if name in os.environ}
        env |= {"SAKURA_HOME": str(home), "SAKURA_BIN": str(ROOT / "bin/sakura"), "LC_ALL": "C.UTF-8", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        for number, task in enumerate(asked["tasks"], start=1):
            if args.only and number not in args.only:
                continue
            folder = Path(made_up, "work")
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
            for name, text in asked["files"].items():
                (folder / name).write_text(text)
            started = time.monotonic()
            done = subprocess.run(
                ["bash", "--noprofile", "--norc", "-c", f"source {ROOT}/shell/sakura.bash\n{{ {task['run']}\n}} | ? \"$1\"", "bash", task["ask"]] if task["ask"] else
                ["bash", "--noprofile", "--norc", "-c", f"source {ROOT}/shell/sakura.bash\n{{ {task['run']}\n}} | ?"],
                cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
            answer = said(done.stdout)
            lacking = [group for group in task["answer"] if not any(said(each) in answer for each in group)] + [f"says {each!r}" for each in task.get("not", ()) if said(each) in answer[:200]]
            piped = re.search(r"stdin: ([^;+]*)", done.stderr)
            results.append({
                "number": number, "run": task["run"], "ask": task["ask"], "right": done.returncode == 0 and not lacking, "answer": done.stdout, "lacking": lacking, "code": done.returncode,
                "piped": piped[1].strip() if piped else "", "tools": re.findall(r"tool steps: ([^;+]*)", done.stderr), "errors": done.stderr, "seconds": round(time.monotonic() - started, 1),
            })
            each = results[-1]
            print(f"{'ok  ' if each['right'] else 'MISS'} {each['seconds']:5.1f} s  {number}. {task['run'][:60]!r} | ? {task['ask']}\n       ({each['piped']}) {' '.join(each['answer'].split())[:260] or each['errors'][-200:]}"
                  + (f"\n       {lacking}" if lacking else ""), flush=True)
    summary = {"right": f"{sum(each['right'] for each in results)} of {len(results)}", "seconds_median": median(each["seconds"] for each in results), "seconds_longest": max(each["seconds"] for each in results)}
    args.output.write_text(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M"), "commit": commit, "questions": args.questions.name, "model": model, "summary": summary, "results": results},
                                      indent=1, ensure_ascii=False).replace(made_up, "/made-up").replace(os.environ["HOME"], "~") + "\n")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
