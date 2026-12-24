"""The rules for the library, checked by code: `sakura kit check`.

They catch honest mistakes by an author in a hurry. They are no jail for hostile code: whoever takes a file into the
library reads it first, and the report names every program that it runs.
"""

import importlib.util
import io
import sys
import unittest
from dataclasses import dataclass, field
from pathlib import Path

from .capabilities import CapabilityError
from .context import estimate_tokens
from .instant import find_match
from .kit import Definition
from .kit_rules import code_problems
from .library import FOLDER, Library, files, load
from .shelf import Shelf, line

LINE_TOKENS = 80  # what one tool may cost when it is listed below a message
PHRASES = 3


@dataclass
class Report:
    file: Path
    capabilities: list[str] = field(default_factory=list)
    programs: list[str] = field(default_factory=list)
    tests: int = 0
    problems: list[str] = field(default_factory=list)


def definition_problems(definition: Definition, shelf: Shelf, others: list | None = None) -> list[str]:
    """What is missing or unclear about one capability."""
    problems = []
    capability = definition.build()
    if not (10 <= len(definition.does) <= 100) or definition.does.endswith(".") or not definition.does[0].isupper():
        problems.append("what it does has to be one line of 10 to 100 characters, with a capital and no full stop")
    if "external" in definition.risk:
        problems.append("nothing in the library may use the network yet")
    if definition.risk == frozenset({"read"}) and definition._answer is None:
        problems.append("a capability that only looks needs an @answer for instant answers")
    if len(definition.phrases) < PHRASES:
        problems.append(f"it needs at least {PHRASES} phrases in `says`")
    if definition.args and sum(args is not None for _phrase, args in definition.phrases) < 2:
        problems.append("at least two phrases in `says` have to give the arguments that should come out of them")
    for phrase, args in definition.phrases:
        try:
            wanted = capability.validate(args or {})
        except CapabilityError as exc:
            problems.append(f"the phrase {phrase!r}: {exc}")
            wanted = None
        if f"- {definition.id} " not in shelf.offer(phrase):
            problems.append(f"the phrase {phrase!r} does not lead to it. Use words that no other tool has")
        if wanted is not None:
            universe = [*(others or []), capability]
            found = find_match(phrase, universe, require_ready=False)
            if found is None:
                problems.append(f"the example {phrase!r} does not reach one capability")
            elif found.capability.id != definition.id:
                problems.append(f"the example {phrase!r} reaches {found.capability.id}, not {definition.id}")
            elif found.args != wanted:
                problems.append(f"the example {phrase!r} gives {found.args}, not the declared arguments {args or {}}")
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
    try:
        from .builtins import default_registry

        for capability in default_registry().list():
            if capability.examples:
                everything.setdefault(capability.id, capability)
    except Exception:
        pass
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
        others = [capability for capability in everything.values() if capability.id not in {each.id for each in definitions}]
        for definition in definitions:
            report.problems += [f"{definition.id}: {problem}" for problem in definition_problems(definition, shelf, others)]
        test = tests / f"test_{file.stem}.py"
        if not test.is_file():
            report.problems.append(f"it has no tests: {test} is missing")
        elif definitions:
            report.tests, failed, exercised = run_tests(test, support)
            report.problems += [f"test failed: {each}" for each in failed]
            for missing in sorted(set(report.capabilities) - exercised):
                report.problems.append(f"{missing} is never tested with `looks` or `changes`")
    return reports
