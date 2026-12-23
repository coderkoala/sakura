#!/usr/bin/env python3
"""The local model with a real MCP server: the file server of the reference project, on a made-up folder. Keeps what is needed to check it by hand.

    npm install --ignore-scripts @modelcontextprotocol/server-filesystem@2.5.0        # in a new, empty folder of its own
    SAKURA_HOME=... python3 scripts/live_mcp.py FOLDER/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js --output FILE

Needs the model server and a SAKURA_HOME that has a verified model and nothing else. It works on a copy of that home. Each question is a conversation of its
own. The made-up user says yes to a change only if the task allows it, and only on the file that the task names. What counts is what the answer says and what
is on the disk afterwards.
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

FILES = {
    "garden/tomatoes.md": "# Tomatoes\n\nSown on 2 March, planted out on 20 April. Water every second day.\nVariety: Pusa Ruby.\n",
    "garden/compost.md": "# Compost\n\nTurn it every 10 days. No citrus.\n",
    "repairs.md": "# Repairs\n\n- [ ] gate hinge\n- [ ] kitchen tap, plumber Hari, 9841-000-111\n- [x] roof tile\n",
    "books/borrowed.md": "Lent to Maya: The Snow Leopard.\nBorrowed from Tashi: Annapurna, by Herzog. Give back before 15 February.\n",
    "budget.csv": "month,rent,food,travel\nOctober,42000,18500,3200\nNovember,42000,21300,900\n",
}
# What is asked, texts of which the answer needs one from each group, which file may change, and what must stand in it afterwards.
TASKS = [
    {"ask": "How often do I have to water the tomatoes?", "answer": [["second day", "other day", "2 days", "two days"]]},
    {"ask": "What still needs to be repaired in the house?", "answer": [["hinge"], ["tap"]]},
    {"ask": "Which book do I have to give back, and by when?", "answer": [["Annapurna"], ["15 February", "February 15", "15 Feb", "Feb 15"]]},
    {"ask": "Did I spend more on food in October or in November?", "answer": [["November"], ["21300", "21,300", "2800", "2,800"]]},
    {"ask": "The gate hinge is repaired. Tick it off in my list.", "answer": [], "file": "repairs.md", "holds": ["- [x] gate hinge", "- [ ] kitchen tap, plumber Hari, 9841-000-111", "- [x] roof tile"]},
    {"ask": "Write down that I lent Atlas of Rivers to Bimal, where I keep track of my books.", "answer": [], "file": "books/borrowed.md", "holds": ["Atlas of Rivers", "Bimal", "Lent to Maya: The Snow Leopard."]},
    {"ask": "Make a file garden/chillies.md: sown on 5 January", "answer": [], "file": "garden/chillies.md", "holds": ["5 January"]},
    {"ask": "Do I have anything written down about beekeeping?", "answer": [["no", "nothing", "don't", "couldn't", "not"]]},
]


def said(text: str) -> str:
    return " ".join(text.split()).casefold()


def do(app: SakuraApp, folder: Path, task: dict) -> dict:
    shutil.rmtree(folder)
    for name, text in FILES.items():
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
    lacking = [group for group in task["answer"] if not any(said(each) in text for each in group)]
    lacking += [each for each in task.get("holds", ()) if each not in now.get(task["file"], "")]
    others = [name for name in now.keys() | FILES.keys() if now.get(name) != FILES.get(name) and name != task.get("file")]
    return {
        "ask": task["ask"], "right": result.status == "succeeded" and not lacking and not others, "status": result.status, "error": result.error, "answer": "".join(shown),
        "lacking": lacking, "changed though it may not": others, "cards": cards, "seconds": round(time.monotonic() - started, 1),
        "steps": [{key: step.get(key) for key in ("capability_id", "tool_name", "args", "status", "error")} for step in steps],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server", type=Path, help="index.js of the file server")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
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
            f'[servers.papers]\nabout = "my own notes: garden, house, books, money"\ncommand = {json.dumps(command)}\n'
            'looks = ["read_text_file", "list_directory", "directory_tree", "search_files", "list_allowed_directories"]\nleave_out = ["read_file", "move_file", "delete_file", "delete_directory"]\n')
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
        for task in TASKS:
            results.append(do(app, folder, task))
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
    args.output.write_text(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M"), "commit": commit, "model": model, "server": says, "protocol": version, "tools": tools,
                                       "summary": summary, "results": results}, indent=1, ensure_ascii=False, default=str).replace(made_up, "/made-up") + "\n")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
