"""Does the local model find the right tool? It is asked each phrase and stopped at its first choice from the library.

Nothing from the library is run, and nothing is changed. Built-in tools that only look do run, so that a model which first
looks for a file can go on. All of it happens in a folder of its own, with made-up files for the paths that are asked about.
"""

import copy
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .capabilities import PATH_ARGUMENT_KEYS, resolve_path_arguments
from .library import Library
from .shelf import Shelf


@dataclass
class Asked:
    phrase: str
    tools: list[str]  # any of these is right. None at all: no library tool may be called
    args: dict[str, Any] = field(default_factory=dict)  # what the first right call must have


@dataclass
class Result:
    phrase: str
    wanted: list[str]
    wanted_args: dict[str, Any]
    offered: list[str]  # what Sakura listed below the message
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    first: list[str] = field(default_factory=list)  # the built-in tools it used before, such as tools.find
    status: str = ""  # what policy says about the call, or how the ask ended without one
    answer: str = ""
    seconds: float = 0.0
    right: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ModelMissing(RuntimeError):
    """The model did not answer, so nothing can be said about what it would choose."""


class _Chosen(Exception):
    pass


class _Choosing:
    """Stands in for the executor: it notes the choice and ends the ask."""

    def __init__(self, executor: Any, result: Result):
        self._executor, self._result = executor, result

    def __getattr__(self, name: str) -> Any:
        return getattr(self._executor, name)

    def execute(self, capability_id: str, args: Any = None, **options: Any) -> Any:
        checked = self._executor.execute(capability_id, args, **{**options, "dry_run": True})
        chosen = capability_id in self._result.wanted or self._executor.registry.get(capability_id).on_shelf
        if not chosen and (checked.policy or {}).get("decision") != "approval_required":  # it looks, or it is refused
            self._result.first.append(capability_id)
            return self._executor.execute(capability_id, args, **options)
        self._result.tool, self._result.args = capability_id, checked.args
        self._result.status = (checked.policy or {}).get("decision") or checked.status
        raise _Chosen


def phrases_of(library: Library, subjects: Iterable[str] = ()) -> list[Asked]:
    wanted = set(subjects)
    return [
        Asked(phrase, [definition.id], args or {})
        for definition in library.definitions.values() if not wanted or definition.id.partition(".")[0] in wanted
        for phrase, args in definition.phrases
    ]


def _make_up(names: Iterable[str]) -> None:
    """Files for the paths that are asked about, and a folder where the name has no ending."""
    for name in map(Path, names):
        if name.is_absolute() or ".." in name.parts:
            continue
        name.parent.mkdir(parents=True, exist_ok=True)
        name.write_text("made up\n") if name.suffix else name.mkdir(exist_ok=True)


def try_phrases(
    app: Any, asked: list[Asked], on_result: Callable[[Result], None] = lambda result: None, files: Iterable[str] = ()
) -> list[Result]:
    """Raises `ModelMissing` as soon as the model fails to answer: silence must never count as a right answer."""
    before = os.getcwd()
    paths = [
        item
        for each in asked
        for name, value in each.args.items()
        if name in PATH_ARGUMENT_KEYS and name != "output"
        for item in ([value] if isinstance(value, str) else value if isinstance(value, (list, tuple)) else [])
    ]
    with tempfile.TemporaryDirectory(prefix="sakura-try-") as folder:
        os.chdir(folder)
        try:
            _make_up([*files, *paths])
            return _try_phrases(app, asked, on_result)
        finally:
            os.chdir(before)


def _try_phrases(app: Any, asked: list[Asked], on_result: Callable[[Result], None]) -> list[Result]:
    shelf: Shelf = app.planner.shelf
    results = []
    for each in asked:
        offered = [row.split()[1] for row in shelf.offer(each.phrase).splitlines()[1:]]
        result = Result(each.phrase, each.tools, each.args, offered)
        planner = copy.copy(app.planner)
        planner.executor = _Choosing(app.executor, result)
        started = time.monotonic()
        try:
            answered = planner.ask(each.phrase, save=False)
            if not answered.ok:
                raise ModelMissing(f"{each.phrase!r}: {answered.error or answered.status}")
            result.status, result.answer = answered.status, answered.answer or ""
        except _Chosen:
            pass
        result.seconds = round(time.monotonic() - started, 2)
        if each.tools:
            wanted = resolve_path_arguments(each.args, os.getcwd())
            result.right = result.tool in each.tools and all(result.args.get(name) == value for name, value in wanted.items())
        else:
            result.right = result.tool not in shelf.capabilities
        results.append(result)
        on_result(result)
    return results


def report(result: Result) -> str:
    did = f"{result.tool} {result.args or ''}".strip() if result.tool else f"no tool: {result.answer[:80]!r}"
    wanted = "" if result.right else f", wanted {' or '.join(result.wanted) or 'no library tool'} {result.wanted_args or ''}".rstrip()
    return f"{'ok  ' if result.right else 'MISS'} {result.seconds:5.1f} s  {result.phrase!r} -> {did}{wanted}"
