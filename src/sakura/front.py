"""The front door of the command line: help that fits a screen, what a command does without more words, and "did you mean"."""

from __future__ import annotations

import argparse
import difflib
import sys
from typing import Any, NoReturn

EVERY_DAY = (
    ("ask \"...\"", "ask anything; `sakura` alone opens a conversation"),
    ("brief", "today and the next two days"),
    ("todo", "tasks: add, done, later, what fits now"),
    ("remind", "remind \"call home\" at 18:00; alone: what is coming"),
    ("calendar", "events, free times"),
    ("capture \"...\"", "write it down now, sort it later"),
    ("records", "bills, habits, medicine, warranties and more"),
    ("spending", "where the money went"),
    ("contacts", "people, and what you know about them"),
    ("history search", "find it again: notes, mail, events, records, documents"),
    ("machine", "is this computer all right"),
    ("talk", "say it instead of typing it; `sakura listen on` for \"Hey Sakura\""),
    ("undo", "take back the last change"),
)

GROUPS = {
    "Your day": "todo remind calendar brief dash ahead cook deadlines missed evening top slot whatif focus rounds quiet mute sick goals buddy evidence wellbeing review template board tuning every",
    "Asking and finding": "ask chat reference history everywhere about again lasttime links palette docs paper",
    "Notes": "study memory capture journal pages bookmarks voice seal unseal scan keep conversations",
    "Workshop": "parts build filament",
    "Records and money": "records log take renewals spending month money dearer receipt invoices year taxdates trip nudges sheet forms claim lakh nepal",
    "People and mail": "contacts birthdays mail drafts waiting commitments after",
    "Files": "file shelve paint portrait photos media faces retire send undo",
    "This computer": "machine status up backups sites phone tray clip talk listen say hotkey screen",
    "Things that happen by themselves": "rules trial routines jobs tasks local watchers remote deploys",
    "Web and other programs": "web feeds watch browser mcp discord",
    "Code": "code repos ci prs advisories seen try incident",
    "Sakura itself": "health self-health config models privacy trust permissions never approvals ledger audit data logs session diagnostics eval shell prompt gateway dispatch do preview capabilities kit manifest",
}

# What a command does when nothing follows it.
ALONE = {
    "approvals": ["approvals", "list"],
    "audit": ["audit", "list"],
    "calendar": ["calendar", "list"],
    "capture": ["capture", "inbox"],
    "commitments": ["commitments", "list"],
    "contacts": ["contacts", "list"],
    "conversations": ["conversations", "list"],
    "docs": ["docs", "list"],
    "drafts": ["drafts", "list"],
    "goals": ["goals", "list"],
    "jobs": ["jobs", "list"],
    "mail": ["mail", "list"],
    "memory": ["memory", "list"],
    "pages": ["records", "list", "reading"],
    "renewals": ["renewals", "list"],
    "session": ["session", "status"],
    "tasks": ["tasks", "list"],
    "voice": ["voice", "list"],
    "waiting": ["waiting", "list"],
    "wellbeing": ["wellbeing", "trend"],
}
FLAGS = ("--json", "--details")


def nearest(word: str, choices: Any) -> list[str]:
    return difflib.get_close_matches(word.casefold(), [str(each) for each in choices], 2, 0.6)


class Parser(argparse.ArgumentParser):
    """Says what is wrong in a line or two. The list of all commands is no answer to a typing mistake."""

    def _check_value(self, action: argparse.Action, value: Any) -> None:
        if isinstance(action, argparse._SubParsersAction) and value not in action.choices:
            top = self.prog == "sakura"
            near = [f"{self.prog} {each}" for each in nearest(str(value), action.choices)]
            said = f"{self.prog} has no command {str(value)!r}."
            if near:
                said += f" Did you mean: {' or: '.join(near)}"
            elif top:
                said += " To ask it in words: sakura ask \"...\". All commands: sakura --help --all"
            else:
                said += f" There is: {', '.join(action.choices)}"
            self.exit(2, f"error: {said}\n")
        super()._check_value(action, value)

    def error(self, message: str) -> NoReturn:
        if self.prog == "sakura":  # its usage line names every command there is
            self.exit(2, f"error: {message}\nHelp: sakura --help\n")
        super().error(message)


def command_at(argv: list[str]) -> int:
    """Where the command stands, after the options for all of Sakura."""
    place = 0
    while place < len(argv) and argv[place].startswith("--"):
        place += 2 if argv[place] in ("--config", "--session") else 1
    return place


def complete(argv: list[str]) -> list[str]:
    """`sakura goals` means `sakura goals list`."""
    place = command_at(argv)
    if place < len(argv) and argv[place] in ALONE and all(each in FLAGS for each in argv[place + 1:]):
        return [*argv[:place], *ALONE[argv[place]], *argv[place + 1:]]
    return argv


def asks_for_help(argv: list[str]) -> str | None:
    """`every day`, `all`, or None. `sakura todo --help` is argparse's."""
    if not argv or argv[0] not in ("-h", "--help", "help") or any(each != "--all" for each in argv[1:]):
        return None
    return "all" if "--all" in argv[1:] else "every day"


def help_text(parser: argparse.ArgumentParser, which: str) -> str:
    lines = ["Sakura: a personal assistant in your terminal, on your own computer.", ""]
    if which == "every day":
        lines += [f"  sakura {name:<16} {about}" for name, about in EVERY_DAY]
        lines += ["", "More:", "  sakura --help --all     every command, by subject", "  sakura todo --help      one command", "  sakura capabilities WORDS   what fits some words"]
    else:
        action = next(each for each in parser._actions if isinstance(each, argparse._SubParsersAction))
        about = {each.dest: each.help or "" for each in action._choices_actions}
        for title, names in GROUPS.items():
            lines += [title, *(f"  {name:<14} {about.get(name, '')}" for name in names.split()), ""]
        lines += ["For all of them: --json prints data, --details says how an answer came about and was checked.", "One command: sakura todo --help"]
    return "\n".join(lines)


def print_help(parser: argparse.ArgumentParser, which: str = "every day") -> None:
    print(help_text(parser, which), file=sys.stdout)
