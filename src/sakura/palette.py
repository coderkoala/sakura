"""`sakura palette`: one window over everything that is kept here, and over Sakura's own commands. What is chosen is shown or opened."""

import shutil
import subprocess
from pathlib import Path
from typing import Any

from .history import _sorted, everything
from .records import RecordError
from .terminal import clean


def entries(ctx: Any, commands: dict[str, str]) -> list[dict[str, str]]:
    out = [{"kind": item["kind"], "ref": item["ref"], "text": f"{item['day'] or ''}  {item['text']}".strip(), "more": item["more"]} for item in _sorted(everything(ctx))]
    out += [{"kind": "command", "ref": f"sakura {name}", "text": about, "more": ""} for name, about in commands.items()]
    if getattr(ctx, "documents", None) is not None:
        rows = ctx.records.db.conn.execute("SELECT path FROM doc_documents ORDER BY path LIMIT 20000").fetchall()
        out += [{"kind": "file", "ref": row["path"], "text": Path(row["path"]).name, "more": ""} for row in rows]
    return out


def as_row(number: int, item: dict[str, str]) -> str:
    """One line for the chooser. The long text stands at its end, so that it is searched too."""
    def flat(text: str, most: int) -> str:
        return " ".join(clean(text).split())[:most]
    return f"{number}\t{item['kind']:<10} {flat(item['text'], 200)}  [{flat(item['ref'], 200)}]\t{flat(item['more'], 600)}"


def choose(rows: list[dict[str, str]], words: str = "") -> dict[str, str] | None:
    tool = shutil.which("fzf")
    if not tool:
        raise RecordError("this needs fzf: sudo apt install fzf. Without it: sakura everywhere WORDS")
    done = subprocess.run([tool, "--delimiter=\t", "--with-nth=2..", "--layout=reverse", "--height=80%", "--prompt=Sakura> ", f"--query={words}"],
                          input="\n".join(as_row(number, each) for number, each in enumerate(rows)), text=True, stdout=subprocess.PIPE)
    number = done.stdout.partition("\t")[0]
    return rows[int(number)] if done.returncode == 0 and number.isdigit() and int(number) < len(rows) else None
