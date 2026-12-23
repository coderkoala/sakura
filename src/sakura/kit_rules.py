"""What the code of a library file may do. The loader applies this before a file runs, and `sakura kit check` reports it.

These rules catch honest mistakes by an author in a hurry. They are no jail for hostile code: whoever takes a file into the library
reads it first.
"""

import ast

KIT = frozenset(
    "capability number choice yes_no text path run read find wait missing Fail".split()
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
