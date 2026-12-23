"""The rules for the library, checked by code: `sakura kit check`.

They catch honest mistakes by an author in a hurry. They are no jail for hostile code: whoever takes a file into the
library reads it first, and the report names every program that it runs.
"""

import ast
import importlib.util
import io
import sys
import unittest
from dataclasses import dataclass, field
from pathlib import Path

from .capabilities import CapabilityError
from .context import estimate_tokens
from .kit import Definition
from .library import FOLDER, Library, files, load
from .shelf import Shelf, line

LINE_TOKENS = 80  # what one tool may cost when it is listed below a message
PHRASES = 3
KIT = frozenset(
    "capability number choice yes_no text path run read find wait Fail".split()
)
MODULES = frozenset(
    "calendar collections configparser csv dataclasses datetime decimal enum fractions functools hashlib itertools json math "
    "pathlib re statistics string textwrap tomllib typing unicodedata urllib.parse zoneinfo".split()
)
NAMES = frozenset(
    "eval exec compile open input print breakpoint globals locals vars getattr setattr delattr __import__ __builtins__".split()
)
# Changing files is left to programs (mkdir, cp, gio), so that a test can show what happens when one only claims success.
METHODS = frozenset(
    "write_text write_bytes unlink rmdir mkdir touch rename chmod lchmod symlink_to hardlink_to open copy_into move move_into".split()
)
PROGRAMS = {
    "a shell or another way to run any program": "sh bash dash zsh fish ksh env xargs nohup setsid timeout nice ionice watch script make "
    "find parallel systemd-run at batch crontab docker podman flatpak snap-run tmux screen konsole expect busybox",
    "an interpreter": "python python3 node deno bun perl ruby php lua awk gawk mawk sed osascript java tclsh",
    "a program that uses the network": "curl wget ssh scp sftp rsync nc ncat netcat socat ftp telnet ping dig nslookup host git gh "
    "yt-dlp himalaya aria2c",
    "a way to other rights": "sudo su pkexec doas run0 runuser",
    "a way to delete for good": "rm shred dd mkfs wipefs unlink",
}
REFUSED = {program: why for why, programs in PROGRAMS.items() for program in programs.split()}


@dataclass
class Report:
    file: Path
    capabilities: list[str] = field(default_factory=list)
    programs: list[str] = field(default_factory=list)
    tests: int = 0
    problems: list[str] = field(default_factory=list)


def _imports(node: ast.Import | ast.ImportFrom) -> list[str]:
    if isinstance(node, ast.Import):
        return [each.name for each in node.names if each.name not in MODULES or "." in each.name]
    if node.level == 0 and node.module == "sakura" and [each.name for each in node.names] == ["kit"] and not node.names[0].asname:
        return []
    return [] if node.level == 0 and node.module in MODULES else ["." * node.level + (node.module or "")]


def code_problems(source: str) -> tuple[list[str], set[str]]:
    """What a file does that it may not, and the programs that it runs."""
    problems, programs = [], set()
    tree = ast.parse(source)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}

    def refuse(node: ast.AST, why: str) -> None:
        problems.append(f"line {node.lineno}: {why}")

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for name in _imports(node):
                refuse(node, f"it may not import {name}")
        elif isinstance(node, ast.Name) and node.id in NAMES:
            refuse(node, f"it may not use {node.id}")
        elif isinstance(node, ast.Attribute):
            of_kit = isinstance(node.value, ast.Name) and node.value.id == "kit"
            if of_kit and node.attr not in KIT:
                refuse(node, f"kit.{node.attr} is not for capabilities")
            elif of_kit and node.attr == "run" and id(node) not in called:
                refuse(node, "kit.run may only be called directly")
            elif node.attr.startswith("__") or (not of_kit and node.attr in METHODS):
                refuse(node, f".{node.attr} is not allowed. Files are changed by programs, through kit.run")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "replace" and len(node.args) == 1 and not node.keywords:
                refuse(node, "a path may not be replaced. Files are changed by programs, through kit.run")
            if node.func.attr == "copy" and node.args:
                refuse(node, ".copy is not allowed for files. Files are changed by programs, through kit.run")
            if isinstance(node.func.value, ast.Name) and (node.func.value.id, node.func.attr) == ("kit", "run"):
                program = node.args[1] if len(node.args) > 1 else None
                if not (isinstance(program, ast.Constant) and isinstance(program.value, str)):
                    refuse(node, "the program has to stand in the code as a plain name")
                elif program.value in REFUSED or "/" in program.value:
                    refuse(node, f"it may not run {program.value}: {REFUSED.get(program.value, 'use the name without a path')}")
                else:
                    programs.add(program.value)
    return problems, programs


def definition_problems(definition: Definition, shelf: Shelf) -> list[str]:
    """What is missing or unclear about one capability."""
    problems = []
    capability = definition.build()
    if not (10 <= len(definition.does) <= 100) or definition.does.endswith(".") or not definition.does[0].isupper():
        problems.append("what it does has to be one line of 10 to 100 characters, with a capital and no full stop")
    if "external" in definition.risk:
        problems.append("nothing in the library may use the network yet")
    if len(definition.phrases) < PHRASES:
        problems.append(f"it needs at least {PHRASES} phrases in `says`")
    if definition.args and sum(args is not None for _phrase, args in definition.phrases) < 2:
        problems.append("at least two phrases in `says` have to give the arguments that should come out of them")
    for phrase, args in definition.phrases:
        try:
            capability.validate(args)
        except CapabilityError as exc:
            problems.append(f"the phrase {phrase!r}: {exc}")
        if f"- {definition.id} " not in shelf.offer(phrase):
            problems.append(f"the phrase {phrase!r} does not lead to it. Use words that no other tool has")
    for name, spec in definition.args.items():
        if not spec.description:
            problems.append(f"the argument {name} needs a description")
    cost = estimate_tokens(line(capability))
    if cost > LINE_TOKENS:
        problems.append(f"it costs {cost} tokens when it is listed, and {LINE_TOKENS} is the limit. Shorten the descriptions")
    if definition.timeout_s > 120:
        problems.append("it may not take longer than 120 seconds")
    return problems


def run_tests(file: Path, support: Path) -> tuple[int, list[str], set[str]]:
    """Run one test file. Returns how many tests there were, what failed, and which capabilities they really used."""
    for folder in (support, file.parent):
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
    from library_case import LibraryCase  # the tests' own helper, next to the test folders

    LibraryCase.exercised.clear()
    spec = importlib.util.spec_from_file_location(f"kit_check_{file.stem}", file)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        return 0, [f"{file.name} does not load: {type(exc).__name__}: {exc}"], set()
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    failed = [
        f"{test.id().rpartition('.')[2]}: {trace.strip().splitlines()[-1][:300]}" for test, trace in [*result.failures, *result.errors]
    ]
    return result.testsRun, failed, set(LibraryCase.exercised)


def check(folder: Path, tests: Path, support: Path, subjects: list[str] | None = None, *, library: Library | None = None) -> list[Report]:
    """Check every file of a folder of capabilities, or those about some subjects.

    `support` is the folder with library_case.py. The phrases are tried against the whole library, whatever is checked.
    """
    loaded = load(folder)
    everything = {capability.id: capability for capability in (library or load(FOLDER)).capabilities}
    everything.update({capability.id: capability for capability in loaded.capabilities})
    shelf, reports = Shelf(everything.values()), []
    for file in files(folder):
        if subjects and file.stem not in subjects:
            continue
        report = Report(file)
        reports.append(report)
        if file.name in loaded.problems:
            report.problems.append(loaded.problems[file.name])
        try:
            problems, programs = code_problems(file.read_text(encoding="utf-8"))
        except SyntaxError:
            continue  # said above
        report.problems += problems
        report.programs = sorted(programs)
        definitions = [each for each in loaded.definitions.values() if each.id.partition(".")[0] == file.stem]
        report.capabilities = [definition.id for definition in definitions]
        declared = {program for definition in definitions for program in definition.needs}
        if definitions and declared != programs:
            for program in sorted(programs - declared):
                report.problems.append(f"it runs {program}, which is not in `needs`")
            for program in sorted(declared - programs):
                report.problems.append(f"{program} is in `needs`, but it is not run")
        for definition in definitions:
            report.problems += [f"{definition.id}: {problem}" for problem in definition_problems(definition, shelf)]
        test = tests / f"test_{file.stem}.py"
        if not test.is_file():
            report.problems.append(f"it has no tests: {test} is missing")
        elif definitions:
            report.tests, failed, exercised = run_tests(test, support)
            report.problems += [f"test failed: {each}" for each in failed]
            for missing in sorted(set(report.capabilities) - exercised):
                report.problems.append(f"{missing} is never tested with `looks` or `changes`")
    return reports
