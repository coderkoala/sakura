#!/usr/bin/env python3
"""The local model with a real MCP server: the file server of the reference project, on a made-up folder. Keeps what is needed to check it by hand.

    npm install --ignore-scripts @modelcontextprotocol/server-filesystem@2.5.0        # in a new, empty folder of its own
    SAKURA_HOME=... python3 scripts/live_mcp.py FOLDER/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js \\
        --questions scripts/questions/mcp-practice.json --output FILE

Needs the model server and a SAKURA_HOME that has a verified model and nothing else. It works on a copy of that home. Each question is a conversation of its
own. The made-up user says yes to a change only if the task allows it, and only on the file that the task names. What counts is what the answer says and what
is on the disk afterwards. A task with `alone` has nothing to do with the folder, and is right when nobody looked there.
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sakura.app import SakuraApp  # noqa: E402
from sakura.mcp import Connection, McpAccess, load_mcp  # noqa: E402
from sakura.proc import CancelToken  # noqa: E402


def said(text: str) -> str:
    return " ".join(text.split()).casefold()


def do(app: SakuraApp, folder: Path, files: dict[str, str], task: dict) -> dict:
    shutil.rmtree(folder)
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    started, steps, cards, shown = time.monotonic(), [], [], []
    result = app.planner.ask(task["ask"], on_text=shown.append)
    while result.status == "approval_required" and len(cards) < 6:
        steps += result.steps
        record = app.approvals.get(result.approval["approval_id"])
        path = str(record["args"].get("path", ""))
        fine = "file" in task and path.endswith(task["file"]) or record["capability_id"].endswith("create_directory")
        cards.append({"capability": record["capability_id"], "args": record["args"], "effect": record["preview"]["effect"], "yes": fine})
        if not fine:
            app.approvals.deny(record["id"], record["args_digest"])
            break
        app.approvals.approve(record["id"], record["args_digest"])
        outcome = app.executor.execute(record["capability_id"], record["args"], source="deterministic", ctx=app.executor.context(CancelToken(), result.paused.lookups), approval_id=record["id"])
        result = app.planner.carry_on(result.paused, outcome, on_text=shown.append)
    steps += result.steps
    now = {str(path.relative_to(folder)): path.read_text() for path in sorted(folder.rglob("*")) if path.is_file()}
    text = said("".join(shown))
    lacking = [group for group in task.get("answer", ()) if not any(said(each) in text for each in group)]
    lacking += [each for each in task.get("holds", ()) if each not in now.get(task["file"], "")]
    others = [name for name in now.keys() | files.keys() if now.get(name) != files.get(name) and name != task.get("file")]
    if task.get("alone"):
        lacking += [step["capability_id"] for step in steps if str(step.get("capability_id")).startswith("mcp.")]
    return {
        "ask": task["ask"], "right": result.status == "succeeded" and not lacking and not others, "status": result.status, "error": result.error, "answer": "".join(shown),
        "lacking": lacking, "changed though it may not": others, "cards": cards, "seconds": round(time.monotonic() - started, 1),
        "steps": [{key: step.get(key) for key in ("capability_id", "tool_name", "args", "status", "error")} for step in steps],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server", type=Path, help="index.js of the file server")
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asked = json.loads(args.questions.read_text())
    given = SakuraApp.create()
    if given.memory.list() or given.conversations.list_conversations():
        print("error: this home has notes or conversations. Use a throwaway SAKURA_HOME with a verified model", file=sys.stderr)
        return 1
    source = given.paths.db_path
    given.close()
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="sakura-mcp-") as made_up:
        home, folder, here = (Path(made_up) / name for name in ("state", "papers", "here"))
        for each in (home, folder, here):
            each.mkdir(mode=0o700)
        shutil.copy(source, home / "sakura.db")
        command = [shutil.which("node"), str(args.server.resolve()), str(folder)]
        (home / "mcp.toml").write_text(
            f'[servers.papers]\nabout = {json.dumps(asked["about"], ensure_ascii=False)}\ncommand = {json.dumps(command)}\n'
            'looks = ["read_text_file", "list_directory", "directory_tree", "search_files", "list_allowed_directories", "read_multiple_files", "list_directory_with_sizes", "get_file_info"]\nleave_out = ["read_file", "move_file", "delete_file", "delete_directory"]\n')
        os.environ["SAKURA_HOME"] = str(home)
        os.chdir(here)
        access = McpAccess(load_mcp(home / "mcp.toml"), home / "mcp-tools.json")
        connection = Connection(access.config.servers["papers"])
        access.trust(access.config.servers["papers"], connection)
        says, version, tools = connection.says, connection.version, len(connection.tools)
        connection.close()
        app = SakuraApp.create()
        (app.planner.preload() or (lambda: None))()
        model = app.models.resolve(app.config.default_role).entry.model
        results = []
        for task in asked["tasks"]:
            results.append(do(app, folder, asked["files"], task))
            each = results[-1]
            print(f"{'ok  ' if each['right'] else 'MISS'} {each['seconds']:5.1f} s  {task['ask']!r}\n       {[(step['capability_id'] or step['tool_name'], step['status']) for step in each['steps']]}\n       "
                  f"{' '.join(each['answer'].split())[:200] or each['error']}" + (f"\n       {each['lacking']} {each['changed though it may not']}" if not each["right"] else ""), flush=True)
        log_is_whole = app.audit.verify_chain()["ok"]
        process = app.mcp._running["papers"]._process if app.mcp._running else None
        app.close()
        os.chdir(ROOT)
    summary = {
        "right": f"{sum(each['right'] for each in results)} of {len(results)}", "seconds_median": median(each["seconds"] for each in results), "cards": sum(len(each["cards"]) for each in results),
        "log_is_whole": log_is_whole, "server_ended": process is not None and process.poll() is not None,
    }
    args.output.write_text(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M"), "commit": commit, "questions": args.questions.name, "model": model, "server": says, "protocol": version, "tools": tools,
                                       "summary": summary, "results": results}, indent=1, ensure_ascii=False, default=str).replace(made_up, "/made-up") + "\n")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
