"""The library: one file per subject, and every file here is found by itself.

How to add one: examples/capabilities/README.md. A file that breaks the rules (`kit_rules.py`), does not load or still says TODO is left
out as a whole and reported by `sakura health`, so it cannot stop anything else.
"""

import importlib.util
from dataclasses import dataclass, field
from pathlib import Path

from ..capabilities import Capability
from ..kit import Definition
from ..kit_rules import code_problems

FOLDER = Path(__file__).parent


@dataclass
class Library:
    definitions: dict[str, Definition] = field(default_factory=dict)  # by capability id
    capabilities: list[Capability] = field(default_factory=list)
    problems: dict[str, str] = field(default_factory=dict)  # by file name


def files(folder: Path = FOLDER) -> list[Path]:
    return [file for file in sorted(folder.glob("*.py")) if not file.name.startswith(("_", "test_"))]


def load(folder: Path = FOLDER) -> Library:
    library = Library()
    for file in files(folder):
        try:
            source = file.read_text(encoding="utf-8")
            if "TODO" in source:
                raise ValueError("it still says TODO")
            broken, _programs = code_problems(source)  # before anything in it runs
            if broken:
                raise ValueError("; ".join(broken[:3]))
            spec = importlib.util.spec_from_file_location(f"sakura.library.{file.stem}", file)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            found = [value for value in vars(module).values() if isinstance(value, Definition)]
            built = [definition.build() for definition in found]
            ids = [definition.id for definition in found]
            if not found:
                raise ValueError("it defines no capability")
            if len(set(ids)) < len(ids) or any(each.partition(".")[0] != file.stem for each in ids):
                raise ValueError(f"its capabilities have to be called {file.stem}.something, each name once")
        except Exception as exc:  # whatever is wrong with one file must not stop Sakura
            library.problems[file.name] = f"{type(exc).__name__}: {exc}" if not isinstance(exc, ValueError) else str(exc)
            continue
        library.definitions.update(zip(ids, found))
        library.capabilities += built
    return library
