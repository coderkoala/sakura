"""The documentation, held against the program: examples have to parse, links have to lead somewhere, the reference has to be current."""

from __future__ import annotations

import argparse
import contextlib
import io
import re
import shlex
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

import sakura
from sakura import cli
from sakura.config import config_from_dict

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "CHANGELOG.md", ROOT / "SECURITY.md", *sorted((ROOT / "docs").glob("*.md"))]
PAGES += [each for name in ("guide", "reference", "integration") for each in sorted((ROOT / "docs" / name).glob("*.md"))]
WRITTEN = [each for each in PAGES if each.parent.name != "reference"]
FENCE = re.compile(r"^```(\w*)\n(.*?)^```$", re.M | re.S)


def blocks(page: Path, *languages: str) -> list[str]:
    return [body for language, body in FENCE.findall(page.read_text(encoding="utf-8")) if language in languages]


def anchors(page: Path) -> set[str]:
    text = FENCE.sub("", page.read_text(encoding="utf-8"))
    return {re.sub(r"[^\w\- ]", "", title.lower()).strip().replace(" ", "-") for title in re.findall(r"^#+ (.+)$", text, re.M)}


def calls(line: str) -> list[list[str]]:
    """The arguments of each `sakura` in one line of shell."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=";|&<>")
    lexer.whitespace_split = True
    lexer.commenters = ""
    words: list[str] = []
    found = []
    for word in [*lexer, ";"]:
        if not re.fullmatch(r"[;|&<>]+", word):
            words.append(word)
            continue
        while words and re.fullmatch(r"[A-Z_]+=.*", words[0]):
            words = words[1:]
        if words and words[0] in ("sakura", "./bin/sakura"):
            found.append(words[1:])
        words = []
    return found


def without_comment(line: str) -> str:
    """Up to a `#` that starts a word outside quotes."""
    quote = ""
    for place, sign in enumerate(line):
        if quote:
            quote = "" if sign == quote else quote
        elif sign in "'\"":
            quote = sign
        elif sign == "#" and (place == 0 or line[place - 1].isspace()):
            return line[:place]
    return line


PARSER = cli.build_parser()


def problem_with(arguments: list[str]) -> str:
    said = io.StringIO()
    if arguments[:1] == ["capture"] and arguments[1:] and " " in arguments[1]:  # as `main` does
        arguments = ["capture", "add", *arguments[1:]]
    try:
        with contextlib.redirect_stderr(said), contextlib.redirect_stdout(io.StringIO()):
            PARSER.parse_args(arguments)
    except SystemExit as exc:
        text = said.getvalue().strip().splitlines()[-1:] or [""]
        placeholder = re.search(r"invalid \w+ value: '[A-Z_]+'", text[0])  # `sakura capture accept ID`
        return "" if exc.code == 0 or placeholder else text[0]
    return ""


class DocumentationTests(unittest.TestCase):
    def test_every_example_is_a_command_that_exists(self):
        seen = 0
        for page in WRITTEN:
            for block in blocks(page, "bash", "console", "sh"):
                for line in block.replace("\\\n", " ").splitlines():
                    line = without_comment(re.sub(r"^\$ ", "", line)).replace("$(mktemp -d)", "/tmp/x")
                    if "sakura" not in line or line.startswith(("?", "git ", "cd ", "source ")):
                        continue
                    for arguments in calls(line):
                        seen += 1
                        with self.subTest(page=page.name, line=line):
                            self.assertEqual(problem_with(arguments), "")
        self.assertGreater(seen, 300)

    def test_every_command_named_in_the_text_exists(self):
        root = next(each for each in PARSER._actions if isinstance(each, argparse._SubParsersAction)).choices
        for page in WRITTEN:
            text = FENCE.sub("", page.read_text(encoding="utf-8"))
            for name, rest in re.findall(r"`sakura ([a-z][a-z-]*)([^`]*)`", text):
                with self.subTest(page=page.name, name=name, rest=rest):
                    self.assertIn(name, root)
                    below = next((each for each in root[name]._actions if isinstance(each, argparse._SubParsersAction)), None)
                    second = re.match(r" ([a-z][a-z-]*)(?= |$)", rest)
                    if below and second:
                        self.assertIn(second.group(1), below.choices)

    def test_one_version_is_named_everywhere(self):
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        self.assertEqual(sakura.__version__, version)
        self.assertIn(f"## {version} (", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        for page in (ROOT / "README.md", ROOT / "docs" / "getting-started.md"):
            named = re.findall(r"^git (?:clone --depth 1 --branch|checkout) v(\S+)", page.read_text(encoding="utf-8"), re.M)
            self.assertEqual(set(named), {version}, page.name)

    def test_what_is_downloaded_is_pinned(self):
        for action in re.findall(r"uses: (\S+)", (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")):
            self.assertRegex(action, r"@[0-9a-f]{40}$")
        for script in sorted((ROOT / "scripts").glob("install*.sh")):
            self.assertNotRegex(script.read_text(encoding="utf-8"), r"(?:raw|resolve)/(?:main|master)/|releases/latest", script.name)

    def test_every_link_leads_somewhere(self):
        for page in PAGES:
            text = FENCE.sub("", page.read_text(encoding="utf-8"))
            for target in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"`[^`\n]*`", "", text)):
                if re.match(r"[a-z]+:", target):
                    continue
                name, _, anchor = target.partition("#")
                with self.subTest(page=page.name, target=target):
                    there = (page.parent / name).resolve() if name else page
                    self.assertTrue(there.exists())
                    if anchor:
                        self.assertIn(anchor, anchors(there))

    def test_every_toml_example_can_be_read(self):
        for page in WRITTEN:
            for block in blocks(page, "toml"):
                with self.subTest(page=page.name, block=block[:60]):
                    tomllib.loads(block)
        quick = next(each for each in blocks(ROOT / "docs" / "models.md", "toml") if "my-model" in each)
        config = config_from_dict(tomllib.loads(quick))
        self.assertEqual(config.roles["primary"], "my-model")

    def test_the_reference_is_what_the_program_says(self):
        made = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_docs.py"), "--check"], capture_output=True, text=True, timeout=60)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        count = re.search(r"The (\d+) things", (ROOT / "docs" / "reference" / "capabilities.md").read_text(encoding="utf-8")).group(1)
        self.assertIn(f"There are {count}", " ".join((ROOT / "README.md").read_text(encoding="utf-8").split()))


if __name__ == "__main__":
    unittest.main()
