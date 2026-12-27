#!/usr/bin/env python3
"""Write docs/reference/ from the program itself. `--check` writes nothing and exits 1 when a file is out of date."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

MADE = "<!-- Made by scripts/build_docs.py from the program. Do not edit. -->"


def cell(text: object) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def subcommands(parser: argparse.ArgumentParser) -> argparse._SubParsersAction | None:
    return next((each for each in parser._actions if isinstance(each, argparse._SubParsersAction)), None)


def helps(action: argparse._SubParsersAction) -> dict[str, str]:
    return {each.dest: each.help or "" for each in action._choices_actions}


def shape(action: argparse.Action) -> str:
    """How an argument is written. Not argparse's own text, which differs between versions of Python."""
    name = action.metavar if isinstance(action.metavar, str) else action.dest.upper()
    if action.choices is not None:
        name = "|".join(str(each) for each in action.choices)
    many = action.nargs in ("*", "+", argparse.REMAINDER) or (isinstance(action.nargs, int) and action.nargs > 1)
    if action.option_strings:
        value = "" if action.nargs == 0 else f" {name}" + (" ..." if many else "")
        return ", ".join(action.option_strings) + value
    return (f"[{name}]" if action.nargs in ("?", "*", argparse.REMAINDER) else name) + (" ..." if many else "")


def arguments(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    return [
        each for each in parser._actions
        if not isinstance(each, (argparse._HelpAction, argparse._SubParsersAction)) and each.help != argparse.SUPPRESS and each.dest not in ("json", "details")
    ]


def describe(parser: argparse.ArgumentParser, words: str, about: str, level: int) -> list[str]:
    lines = [f"{'#' * level} `{words}`", ""]
    if about:
        lines += [about[0].upper() + about[1:].rstrip(".") + ".", ""]
    given = arguments(parser)
    if given:
        lines += ["| Argument | Meaning |", "| --- | --- |"]
        for each in given:
            default = each.default
            said = (each.help or "").replace("%(default)s", str(default)).replace("%%", "%")
            if each.required and each.option_strings:
                said = f"{said} (required)".strip()
            lines.append(f"| `{cell(shape(each))}` | {cell(said)} |")
        lines.append("")
    action = subcommands(parser)
    if action:
        known = helps(action)
        for name, sub in action.choices.items():
            if known.get(name) != argparse.SUPPRESS:
                lines += describe(sub, f"{words} {name}", known.get(name, ""), min(level + 1, 4))
    return lines


def commands() -> str:
    from sakura import cli

    parser = cli.build_parser()
    action = subcommands(parser)
    assert action is not None
    known = {name: text for name, text in helps(action).items() if text != argparse.SUPPRESS}
    lines = [
        "# Commands", "", MADE, "",
        "Every command with its arguments. `sakura COMMAND --help` shows the same. Square brackets mean that something can be left out, `...` that",
        "there can be several. Most commands take `--json`, which prints data for scripts instead of text.", "",
        "The [guides](../README.md#guides) show what to use them for.", "", "## Before the command", "",
        "| Argument | Meaning |", "| --- | --- |",
        *[f"| `{cell(shape(each))}` | {cell(each.help or '')} |" for each in arguments(parser)],
        "| `--json` | data instead of text; works before or after most commands |", "| `--details` | also how an answer came about and was checked |", "", "## All commands", "", "| Command | |", "| --- | --- |",
        *[f"| [`{name}`](#sakura-{name}) | {cell(text)} |" for name, text in sorted(known.items())], "",
    ]
    for name in sorted(known):
        lines += describe(action.choices[name], f"sakura {name}", known[name], 2)
    return "\n".join(lines).rstrip() + "\n"


def capabilities() -> str:
    from sakura.app import SakuraApp

    with tempfile.TemporaryDirectory() as folder:
        before = dict(os.environ)
        os.environ.update(SAKURA_HOME=f"{folder}/sakura", HOME=folder)
        for name in [each for each in os.environ if each.startswith("SAKURA_") and each != "SAKURA_HOME"]:
            del os.environ[name]
        try:
            app = SakuraApp.create()
            try:
                every = sorted(app.registry.list(), key=lambda each: each.id)
            finally:
                app.close()
        finally:
            os.environ.clear()
            os.environ.update(before)
    families: dict[str, list] = {}
    for each in every:
        families.setdefault(each.id.split(".")[0], []).append(each)
    lines = [
        "# Capabilities", "", MADE, "",
        f"The {len(every)} things Sakura can do out of the box, for you and for a local model. Commands that you declare for this or other computers, routines of",
        "your own and tools of MCP servers come on top.", "",
        "```bash", "sakura capabilities sound                 # what fits a word", "sakura capabilities sound.set_volume      # everything about one",
        "sakura preview sound.set_volume --args '{\"percent\": 40}'", "sakura do sound.set_volume --args '{\"percent\": 40}'", "```", "",
        "**Risk.** `read` only looks. `modify` changes something. `privileged` needs special rights, `external` reaches beyond this computer, `destructive` and",
        "`irreversible` cannot be taken back. **Asks**: `always` means also when you run it yourself; `model` means when a model wants it; `no` means never. What",
        "is `external` can be allowed beforehand in a few cases: see [Privacy and safety](../privacy-and-safety.md#approving).", "",
        "An argument with `*` is needed.", "",
        " · ".join(f"[{name}](#{name})" for name in sorted(families)), "",
    ]
    for name in sorted(families):
        lines += [f"## {name}", "", "| Capability | What it does | Arguments | Risk | Asks |", "| --- | --- | --- | --- | --- |"]
        for each in families[name]:
            risk = sorted(str(getattr(one, "value", one)) for one in each.risk)
            asks = "always" if each.always_approval or set(risk) & {"privileged", "external", "destructive", "irreversible"} else "model" if set(risk) - {"read"} else "no"
            given = ", ".join(f"`{key}`" + ("\\*" if spec.required else "") for key, spec in each.args.items())
            lines.append(f"| `{each.id}` | {cell(each.description)} | {given} | {', '.join(risk)} | {asks} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    check = "--check" in sys.argv[1:]
    old = []
    for name, make in (("commands.md", commands), ("capabilities.md", capabilities)):
        path, text = ROOT / "docs" / "reference" / name, make()
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        old.append(name)
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    if old:
        print(("out of date, run scripts/build_docs.py: " if check else "written: ") + ", ".join(old))
    return 1 if check and old else 0


if __name__ == "__main__":
    raise SystemExit(main())
