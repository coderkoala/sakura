#!/usr/bin/env python3
"""Let the local model do everyday requests of several steps in a made-up home, and keep what is needed to check them by hand.

    SAKURA_HOME=... python3 scripts/benchmark_tasks.py --output docs/rebuild/bench-results/tasks-heldout.json

This measures the loop around the model: several calls, a call that failed, a follow-up question, a request that nothing here can do. The
home, its projects, services and sound are made up (`make_home`), so nothing of yours is read or changed. The user is made up as well, and
strict: of what needs a yes, only what the task's `acts` and `optional` name gets one, and each of them once, unless it failed. What was done is
taken from the log, not from the answer. Needs the model server and a SAKURA_HOME that has a verified model and nothing else.

A task has `ask` (one message, or several of one conversation), `acts` ([capability, the arguments that matter], all of them needed), `optional`
(allowed, not needed), and `answer`: every group needs one of its texts in what the user was shown after their last message. That is what a terminal
shows: the answer, and what the model wrote before it asked for a yes.
"""

import argparse
import json
import os
import shutil
import sqlite3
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
from sakura.plans import PLAN_ID, parse_step  # noqa: E402

SYSTEMCTL = """#!/bin/sh
state="$HOME/.made-up/services"
for name; do :; done
name=${name%.service}
case "$*" in
  *restart*) if [ -f "$state/$name.stuck" ]; then echo "Job for $name.service failed because the control process exited with error code." >&2; exit 1; fi
     [ -f "$state/$name" ] || { echo "Failed to restart $name.service: Unit $name.service not found." >&2; exit 5; }; echo active > "$state/$name";;
  *show*) if [ -f "$state/$name" ]; then s=$(cat "$state/$name"); echo LoadState=loaded; echo ActiveState=$s; [ $s = active ] && echo SubState=running || echo SubState=failed; echo UnitFileState=enabled
     else echo LoadState=not-found; echo ActiveState=inactive; echo SubState=dead; echo UnitFileState=; fi;;
  *is-active*) cat "$state/$name" 2>/dev/null || { echo inactive; exit 3; };;
esac
"""
WPCTL = """#!/bin/sh
state="$HOME/.made-up/volume"
case "$1" in
  get-volume) read level muted < "$state"; printf 'Volume: 0.%02d%s\\n' "$level" "$([ "$muted" = 1 ] && echo ' [MUTED]')";;
  set-volume) read level muted < "$state"; echo "${3%\\%} $muted" > "$state";;
  set-mute) read level muted < "$state"; case "$3" in 1) muted=1;; 0) muted=0;; *) muted=$((1 - muted));; esac; echo "$level $muted" > "$state";;
esac
"""
NMCLI = """#!/bin/sh
case "$*" in
  *connectivity*) echo full;;
  *"wifi list"*) echo '*:71';;
  *) printf 'GENERAL.DEVICE:lo\\nGENERAL.TYPE:loopback\\nGENERAL.STATE:100 (connected)\\nGENERAL.CONNECTION:lo\\nIP4.ADDRESS[1]:127.0.0.1/8\\n';;
esac
"""
DOCUMENTS = {
    "evenings.md": "# House rules\n\nAfter nine in the evening the music stays at 25 percent, because of the neighbours.\nBins go out on Tuesday.\n",
    "bike.md": "# Bike\n\nThe chain was changed on 14 August 2026. The next service is due after 1,500 km.\nTyres: 700x35, 4.5 bar.\n",
    "lease.md": "# Lease\n\nThe flat in Sanepa is rented until 31 March 2027. Notice period: 35 days.\nRent: Rs 42,000, due on the 5th.\n",
    "servers.md": "# Servers at home\n\nnginx serves the photo album. postgresql holds the photo album's data. redis is only a cache and may be restarted at any time.\n",
    "recipes.md": "# Dal\n\nTwo cups of lentils, soaked for an hour. Jimbu at the end.\n",
}
FILES = {
    "Documents/camera-manual.pdf": 9_400_000, "Documents/rent-october.pdf": 121_000, "Documents/rent-november.pdf": 118_500, "Documents/thesis-draft.pdf": 2_300_000,
    "Downloads/installer-old.iso": 48_000_000, "Downloads/ticket-pokhara.pdf": 88_000, "Downloads/song-list.txt": 900, "Pictures/tihar.jpg": 3_100_000,
    "Pictures/passport-scan.png": 1_200_000,
}


def make_home(home: Path, models: Path) -> None:
    """A home with a little of everything. The only thing in it that is not made up is a link to the model's files."""
    (home / ".local/share/sakura").mkdir(parents=True)
    (home / ".local/share/sakura/models").symlink_to(models)
    made_up = home / ".made-up"
    (made_up / "services").mkdir(parents=True)
    (made_up / "bin").mkdir()
    for name, text in (("systemctl", SYSTEMCTL), ("wpctl", WPCTL), ("nmcli", NMCLI)):
        (made_up / "bin" / name).write_text(text)
        (made_up / "bin" / name).chmod(0o755)
    (made_up / "volume").write_text("60 0\n")
    for name, state in (("nginx", "active"), ("postgresql", "failed"), ("redis", "active"), ("cups", "failed")):
        (made_up / "services" / name).write_text(state + "\n")
    (made_up / "services/cups.stuck").touch()
    for name, size in FILES.items():
        (home / name).parent.mkdir(exist_ok=True)
        with open(home / name, "wb") as out:
            out.truncate(size)
    (home / "Notes").mkdir()
    for name, text in DOCUMENTS.items():
        (home / "Notes" / name).write_text(text)
    git = ["git", "-c", "user.name=x", "-c", "user.email=x@example.org", "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false"]
    for name, changed in (("atlas", ()), ("kite", ("app.py", "README.md")), ("reed", ("notes.txt",))):
        folder = home / "projects" / name
        folder.mkdir(parents=True)
        (folder / "README.md").write_text(f"{name}\n")
        for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "first"]):
            subprocess.run([*git, *command], cwd=folder, check=True, capture_output=True)
        for each in changed:
            (folder / each).write_text("changed\n")
    (home / "Music").mkdir()
    for name in ("intro", "rain"):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=duration=1", str(home / "Music" / f"{name}.wav")], check=True)


def said(text: str) -> str:
    return " ".join(text.replace(",", "").split()).casefold()


def fits(act: list[Any], capability_id: str, args: dict[str, Any]) -> bool:
    """The capability, and each argument that the task names. A path is compared by its end."""
    return act[0] == capability_id and all(str(args.get(name)).casefold().removesuffix(".service").endswith(str(value).casefold()) for name, value in act[1].items())


def without(left: list[list[Any]], parts: list[tuple[str, dict[str, Any]]]) -> tuple[list[list[Any]], list[tuple[str, dict[str, Any]]]]:
    """What remains of the acts when each of these used one up, and which of these had none to use."""
    left, extra = list(left), []
    for part in parts:
        act = next((place for place, act in enumerate(left) if fits(act, *part)), None)
        if act is None:
            extra.append(part)
        else:
            left.pop(act)
    return left, extra


def do_task(home: Path, task: dict[str, Any]) -> dict[str, Any]:
    app = SakuraApp.create()
    app.documents.add(home / "Notes")
    count = lambda: app.db.conn.execute("SELECT COUNT(*) FROM model_calls").fetchone()[0]  # noqa: E731
    calls_before, changes = count(), lambda part: app.registry.get(part[0]).risk != {"read"}

    def done() -> list[tuple[str, dict[str, Any]]]:
        return [(row["capability_id"], json.loads(row["args_json"])) for row in app.db.conn.execute(
            "SELECT capability_id, args_json FROM execution_records WHERE status = 'succeeded' ORDER BY rowid")]

    started, steps, declined, conversation, approvals, result = time.monotonic(), [], None, None, 0, None
    answers, shown = [], []
    for message in [task["ask"]] if isinstance(task["ask"], str) else task["ask"]:
        shown = []
        result = app.planner.ask(message, conversation_id=conversation, on_text=shown.append)
        while result.status == "approval_required" and approvals < 12:
            steps += result.steps
            record = app.approvals.get(result.approval["approval_id"])
            if record["capability_id"] == PLAN_ID:
                parts = [(capability.id, args) for capability, args in (parse_step(step, app.registry) for step in record["args"]["steps"])]
            else:
                parts = [(record["capability_id"], record["args"])]
            left, _ = without([*task["acts"], *task.get("optional", [])], done())
            _, wrong = without(left, [part for part in parts if changes(part)])
            if wrong:
                app.approvals.deny(record["id"], record["args_digest"])
                declined = wrong
                break
            approvals += 1
            app.approvals.approve(record["id"], record["args_digest"])
            outcome = app.executor.execute(record["capability_id"], record["args"], source="deterministic",
                                           ctx=app.executor.context(None, result.paused.lookups), approval_id=record["id"])
            result = app.planner.carry_on(result.paused, outcome, on_text=shown.append)
        steps += result.steps
        conversation = result.conversation_id
        answers.append(result.answer or "")
        if declined or result.status != "succeeded":
            break
    seconds = round(time.monotonic() - started, 1)
    model_calls = count() - calls_before
    missing, _ = without(task["acts"], done())
    app.close()
    lacking = [group for group in task["answer"] if not any(said(each) in said("".join(shown)) for each in group)]
    return {
        "ask": task["ask"], "status": result.status, "answers": answers, "shown_last": "".join(shown), "error": result.error,
        "right": result.status == "succeeded" and not missing and not lacking and not declined,
        "missing": missing, "not_in_the_answer": lacking, "declined": declined, "approvals": approvals, "model_calls": model_calls,
        "steps": [{key: step.get(key) for key in ("capability_id", "tool_name", "args", "status", "error")} for step in steps], "seconds": seconds,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tasks", type=Path, default=ROOT / "scripts/questions/tasks-heldout.json")
    parser.add_argument("--only", type=int, nargs="+", help="for practice: these tasks, by number")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    tasks = json.loads(args.tasks.read_text())["tasks"]
    chosen = [tasks[number - 1] for number in args.only] if args.only else tasks
    app = SakuraApp.create()
    if app.memory.list() or app.conversations.list_conversations():
        print("error: this home has notes or conversations. Use a throwaway SAKURA_HOME with a verified model", file=sys.stderr)
        return 1
    (app.planner.preload() or (lambda: None))()
    source = app.paths.db_path
    entry, context = app.models.resolve(app.config.default_role).entry, app.config.role_context_length(app.config.default_role)
    app.close()
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    kept, results, models = dict(os.environ), [], (Path.home() / ".local/share/sakura/models").resolve(strict=True)
    for task in chosen:
        with tempfile.TemporaryDirectory(prefix="sakura-task-") as folder:
            home, state = Path(folder) / "kiran", Path(folder) / "state"
            make_home(home, models)
            state.mkdir()
            with sqlite3.connect(source) as before, sqlite3.connect(state / "sakura.db") as copy:  # with the model's verification
                before.backup(copy)
            os.environ.update(HOME=str(home), SAKURA_HOME=str(state), PATH=f"{home / '.made-up/bin'}:{kept['PATH']}")
            os.environ.pop("XDG_DATA_HOME", None)
            os.chdir(home)
            try:
                result = do_task(home, task)
            finally:
                os.chdir(ROOT)
                os.environ.clear()
                os.environ.update(kept)
        results.append(result)
        print(f"{'ok  ' if result['right'] else 'MISS'} {result['seconds']:5.1f} s {result['model_calls']:2} calls  {task['ask']!r}\n       "
              f"{[(step['capability_id'] or step['tool_name'], step['status']) for step in result['steps']]}\n       "
              f"{' '.join((result['answers'] or [''])[-1].split())[:170] or result['error']}"
              + (f"\n       declined {result['declined']}" if result["declined"] else "") + (f"\n       missing {result['missing']} {result['not_in_the_answer']}" if not result["right"] else ""), flush=True)
    summary = {
        "done_right": f"{sum(r['right'] for r in results)} of {len(results)}",
        "wrong_things_asked_for": sum(bool(r["declined"]) for r in results),
        "no_answer": sum(r["status"] not in ("succeeded", "approval_required") for r in results),
        "model_calls": sum(r["model_calls"] for r in results),
        "seconds_median": median(r["seconds"] for r in results),
        "seconds_longest": max(r["seconds"] for r in results),
    }
    args.output.write_text(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M"), "commit": commit, "model": entry.model, "context": context,
                                       "summary": summary, "results": results}, indent=1, ensure_ascii=False, default=str) + "\n")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
