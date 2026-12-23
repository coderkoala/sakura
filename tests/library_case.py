"""A made-up computer for the tests of library capabilities. Nothing in here can touch the real one.

    class LampTests(LibraryCase):
        def setUp(self):
            super().setUp()
            self.computer["lamp"] = "off"           # what the made-up programs remember
            self.programs["lampctl"] = self.lampctl

        def lampctl(self, command, state=""):       # gets the arguments, returns what the program prints
            if command == "set":
                self.computer["lamp"] = state
            return self.computer["lamp"]            # or (exit code, message) when it fails

        def test_it_switches(self):
            self.changes("lamp.switch", on=True)
            self.assertEqual(self.computer["lamp"], "on")

`looks` and `changes` test more than they say, so that no author has to think of it: that looking changes nothing, that a
model has to ask before a change, and that a program which claims success but did nothing is not believed.
"""

import copy
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable
from unittest import mock

from sakura.capabilities import CapabilityContext
from sakura.executor import ExecutionResult
from sakura.library import FOLDER, load
from sakura.proc import ProcessResult
from support import make_app


def altered(value: Any) -> Any:
    """The same kind of value, but wrong."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, (int, float)):
        return value + 7
    if isinstance(value, str):
        return value + " (not true)"
    if isinstance(value, dict):
        return {name: altered(each) for name, each in value.items()}
    if isinstance(value, list):
        return [altered(each) for each in value]
    return value


class LibraryCase(unittest.TestCase):
    folder = FOLDER  # where the capabilities are
    exercised: set[str] = set()  # every capability that `looks` or `changes` was used on, for `sakura kit check`

    def setUp(self) -> None:
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve() / "home"
        self.root = self.home.parent / "root"
        self.home.mkdir()
        self.root.mkdir()
        self.computer: dict[str, Any] = {}
        self.programs: dict[str, Callable[..., Any]] = {}
        self._believed = True
        for patch in (
            mock.patch("sakura.kit.ROOT", self.root),
            mock.patch("sakura.kit.run_process", self._run),
            mock.patch("sakura.kit.tool_available", lambda program, env: program in self.programs),
            mock.patch("sakura.kit.wait", lambda ctx, so, seconds=5.0: so()),  # nothing takes time here
            mock.patch.dict(os.environ, {"HOME": str(self.home)}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.library = load(self.folder)
        with mock.patch("sakura.app.load_library", lambda: self.library):
            self.app = make_app(self.home.parent / "sakura")
        self.addCleanup(self.app.close)

    # -- the computer

    def file(self, name: str, text: str) -> None:
        """A system file, such as /sys/class/power_supply/BAT0/capacity."""
        target = self.root / name.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def _run(self, argv: list[str], **options: Any) -> ProcessResult:
        program, *args = argv
        if program not in self.programs:
            raise AssertionError(f"it ran {program}, which is not in `needs` or not in this test")
        before = self._state()
        said = self.programs[program](*args)
        if not self._believed:
            self._restore(before)
        code, text = (0, said or "") if not isinstance(said, tuple) else said
        return ProcessResult(code, text if code == 0 else "", "" if code == 0 else text, False, False, 1)

    def _state(self) -> tuple[dict[str, Any], dict[Path, bytes | None]]:
        files = {
            path: path.read_bytes() if path.is_file() else None
            for folder in (self.home, self.root) for path in sorted(folder.rglob("*"))
        }
        return copy.deepcopy(self.computer), files

    def _restore(self, state: tuple[dict[str, Any], dict[Path, bytes | None]]) -> None:
        self.computer.clear()
        self.computer.update(state[0])
        for path in sorted(self._state()[1].keys() - state[1].keys(), reverse=True):
            path.rmdir() if path.is_dir() else path.unlink()
        for path, content in state[1].items():
            path.mkdir(exist_ok=True) if content is None else path.write_bytes(content)

    # -- trying a capability

    def run_as(self, actor: str, id: str, args: dict[str, Any], **options: Any) -> ExecutionResult:
        context = CapabilityContext(cwd=str(self.home))
        return self.app.executor.execute(id, args, actor=actor, source="model" if actor == "model" else "cli", ctx=context, **options)

    def _approved(self, id: str, args: dict[str, Any]) -> ExecutionResult:
        asked = self.run_as("model", id, args)
        self.assertEqual(asked.status, "approval_required", f"{id}: {asked.error}")
        self.app.approvals.approve(asked.approval_id, asked.args_digest)
        return self.run_as("model", id, args, approval_id=asked.approval_id)

    def looks(self, id: str, **args: Any) -> dict[str, Any]:
        """Run a capability that only looks, and return what it found."""
        before = self._state()
        result = self.run_as("model", id, args)
        self.assertEqual(result.status, "succeeded", f"{id}: {result.error}")
        self.assertEqual(self._state(), before, f"{id} only looks, but something changed")
        if altered(result.output) != result.output:
            capability = self.app.registry.get(id)
            context = CapabilityContext(cwd=str(self.home))
            try:
                fooled = capability.verify(context, result.args, altered(result.output)).passed
            except Exception:
                fooled = False
            self.assertFalse(fooled, f"the check of {id} passes whatever the output says")
            self.exercised.add(id)
        return result.output

    def changes(self, id: str, **args: Any) -> dict[str, Any]:
        """Run a capability that changes something, once with programs that only claim it, then for real."""
        before = self._state()
        self.assertEqual(self.run_as("model", id, args).status, "approval_required", f"{id} did not ask first")
        self.assertEqual(self._state(), before, f"{id} changed something before it was approved")
        self._believed = False
        claimed = self._approved(id, args)
        self._believed = True
        self.assertEqual(claimed.status, "verification_failed", f"nothing had changed, but {id} did not notice")
        result = self._approved(id, args)
        self.assertEqual(result.status, "succeeded", f"{id}: {result.error}")
        self.assertNotEqual(self._state(), before, f"{id} changed nothing, so this test shows nothing")
        self.exercised.add(id)
        return result.output

    def preview(self, id: str, **args: Any) -> str:
        """What the approval card says would happen."""
        result = self.run_as("model", id, args, dry_run=True)
        self.assertIsNotNone(result.preview, f"{id}: {(result.policy or {}).get('reasons')}")
        return result.preview["effect"]

    def fails(self, id: str, **args: Any) -> str:
        """Why it did not work, in the words that the user sees."""
        result = self.run_as("user", id, args)
        self.assertNotEqual(result.status, "succeeded", f"{id} worked")
        self.assertNotRegex(result.error or "", r"^\w+(Error|Exception): ", f"{id} crashed: use kit.Fail for what can go wrong")
        return result.error or ""
