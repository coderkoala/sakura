"""How Sakura looks at a real terminal: colour, live status, light markdown and line editing.

Pipes, scripts, --json and TERM=dumb never come through here, so their output stays plain.

Text from a model, a file or another program goes through `clean` before it is shown. Otherwise an escape
sequence in it could redraw the screen, imitate an approval card or write to the clipboard.
"""

import os
import re
import select
import shutil
import sys
import textwrap
import threading
import time
import unicodedata
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from itertools import groupby
from typing import Any, Callable, Iterable, Iterator

from .piped import counts

# Colours come from the terminal's own palette, so they follow the user's theme.
STYLES = {
    "accent": "95",
    "bad": "31",
    "bold": "1",
    "code": "36",
    "dim": "2",
    "good": "32",
    "heading": "1;95",
    "slant": "3",
    "warn": "33",
}
THOUGHT_BAR = "┊ "
PROSE = 200  # a longer cell of a table is text to read, not a path to copy
FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
CONTROL_O_MARKER = "__SAKURA_CTRL_O__"
# Control characters, direction overrides and halves of surrogate pairs. Tab and newline are kept.
_UNSAFE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def clean(text: str) -> str:
    """Replace everything a terminal would act on instead of showing."""
    return _UNSAFE.sub("\ufffd", str(text).replace("\r\n", "\n"))


class SafeStream:
    """A terminal stream that shows text and obeys nothing in it."""

    def __init__(self, raw: Any):
        self.raw = raw

    def write(self, text: str) -> int:
        return self.raw.write(clean(text))

    def writelines(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.write(line)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.raw, name)


@contextmanager
def safe_output() -> Iterator[None]:
    """For commands that print what files, jobs and models wrote. A pipe or a file still gets the text as it is."""
    with ExitStack() as stack:
        for stream, redirect in ((sys.stdout, redirect_stdout), (sys.stderr, redirect_stderr)):
            if stream.isatty():
                stack.enter_context(redirect(SafeStream(stream)))
        yield


@contextmanager
def styled_output() -> Iterator[None]:
    """For code that adds colour itself and cleans everything it did not write."""
    with redirect_stdout(getattr(sys.stdout, "raw", sys.stdout)):
        yield


def char_width(char: str) -> int:
    if char < "\x7f":
        return 1
    if unicodedata.category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


def text_width(text: str) -> int:
    return sum(map(char_width, text))


def clip(text: str, width: int) -> str:
    """One line of at most `width` columns."""
    text = " ".join(text.split())
    if text_width(text) <= width:
        return text
    out, used = "", 0
    for char in text:
        used += char_width(char)
        if used > width - 1:
            break
        out += char
    return out + "…"


class Theme:
    def __init__(self, enabled: bool):
        self.enabled = enabled

    def __call__(self, style: str, text: str) -> str:
        """`style` is one or more names from STYLES. Empty means plain."""
        if not self.enabled or not style or not text:
            return text
        return f"\x1b[{';'.join(STYLES[name] for name in style.split())}m{text}\x1b[0m"


def is_screen(stream: Any = None, env: Any = None) -> bool:
    """Whether a person is reading this at a terminal that understands cursor movement."""
    stream, env = stream or sys.stdout, os.environ if env is None else env
    try:
        if "utf" not in (stream.encoding or "").lower():
            return False
        return bool(stream.isatty()) and env.get("TERM", "dumb") not in ("", "dumb")
    except (AttributeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# markdown

_MARK = re.compile(r"`+|\*")
# One star on each side of a few words. `*.py`, `src/*`, `2 * 3` and `*args` are none.
_SLANTED = re.compile(r"\*(?=\w)(?P<words>[^*`]{1,80})(?<=[^\s*])\*(?![\w*])")
_MAY_SLANT = re.compile(r"\*(?:\w[^*`]{0,79}\*?)?")
_SPAN = re.compile(
    r"(`++)(?P<code>.+?)(?<!`)\1(?!`)"
    r"|\*\*(?=[^\s*])(?P<bold>(?:`[^`]*`|[^`])+?)(?<=[^\s*])\*\*(?!\*)"
)
_NOT_BOLD = re.compile(r"\*\*[\s*]")
_MARKER = re.compile(r"`+|\*+")
_UNDECIDED = re.compile(r"\s*(?:#{1,6}\s*|\+\s*|(?:[-*_]\s*)*|\d{1,3}[.)]?\s*|>\s*|`{0,2}|~{0,2})")
_HEADING = re.compile(r"\s{0,3}#{1,6}\s+(?=\S)")
_ITEM = re.compile(r"(\s*)(?:[-*+]|(\d{1,3}[.)]))\s+(?=\S)")
_QUOTE = re.compile(r"\s{0,3}>\s?(?=\S)")
_RULE = re.compile(r"\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})")
_FENCE = re.compile(r"\s*(```|~~~)[^`]*")
_DIVIDER = re.compile(r":?-+:?")

Run = tuple[str, str]  # text, style


def scan(text: str, style: str, final: bool, before: str = "") -> tuple[list[Run], str]:
    """Split text into styled runs. Anything that may still become a span is returned as the rest.

    A marker that turns out not to open anything is shown as written, so `src/**/*.py` survives. `before` is what stands right before the text.
    """
    runs: list[Run] = []
    while text:
        mark = _MARK.search(text)
        if mark is None:
            runs.append((text, style))
            return runs, ""
        if mark.start():
            runs.append((text[: mark.start()], style))
            before, text = text[mark.start() - 1], text[mark.start():]
        if text[0] == "*" and text[1:2] != "*":
            may = not before or before.isspace() or before in "([\"'“‘—–"
            slanted = _SLANTED.match(text) if may else None
            if slanted and (final or slanted.end() < len(text)):
                runs.append((slanted["words"], f"{style} slant".strip()))
                before, text = "*", text[slanted.end():]
                continue
            if not final and (text == "*" or may and _MAY_SLANT.fullmatch(text)):
                return runs, text
            runs.append(("*", style))
            before, text = "*", text[1:]
            continue
        span = _SPAN.match(text)
        if span and (final or span.end() < len(text)):
            if span["code"] is not None:
                code = span["code"]
                if len(code) > 2 and code[0] == code[-1] == " ":
                    code = code[1:-1]
                runs.append((code, f"{style} code".strip()))
            else:
                runs += scan(span["bold"], f"{style} bold".strip(), True)[0]
            before, text = "*", text[span.end():]
            continue
        if not final and not _NOT_BOLD.match(text):
            return runs, text
        marker = _MARKER.match(text)
        runs.append((marker.group(), style))
        before, text = "*", text[marker.end():]
    return runs, ""


class Markdown:
    """Show a stream of markdown as wrapped, styled text while it arrives.

    How the stream is cut into chunks makes no difference to the result.
    """

    def __init__(self, write: Callable[[str], None], theme: Theme, width: int):
        self.write, self.theme, self.width = write, theme, max(20, width)
        self._out: list[str] = []
        self._reset()

    def _reset(self) -> None:
        self._line = ""  # the start of a line whose kind is not known yet
        self._open = False  # inside a line of text
        self._fence = ""
        self._table: list[str] = []
        self._shown = self._blank = False
        self._begin("", 0, "")

    def _begin(self, indent: str, indent_width: int, style: str) -> None:
        self._indent, self._indent_width, self._style = indent, indent_width, style
        self._column = indent_width
        self._pending = self._gap = ""
        self._word: list[Run] = []

    def feed(self, chunk: str) -> None:
        for char in clean(chunk):
            if self._open:
                self._end_line() if char == "\n" else self._inline(char)
            else:
                self._line += char
                self._decide()
        self._flush()

    def close(self) -> None:
        """Finish whatever is unfinished and get ready for new text."""
        if self._open:
            self._end_line()
        elif self._line:
            self._line += "\n"
            self._decide()
        self._end_table()
        self._flush()
        self._reset()

    def _flush(self) -> None:
        if self._out:
            self.write("".join(self._out))
            self._out = []

    # ---- lines -----------------------------------------------------------

    def _decide(self) -> None:
        line = self._line
        if line.endswith("\n"):
            self._line = ""
            self._whole_line(line[:-1])
        elif not (self._fence or line.lstrip().startswith(("|", "```", "~~~")) or _UNDECIDED.fullmatch(line)):
            self._line = ""
            self._start_text(line)

    def _whole_line(self, line: str) -> None:
        bare = line.strip()
        if self._fence:
            if bare.startswith(self._fence) and not bare.strip(self._fence[0]):
                self._fence = ""
            else:
                self._out.append("  " + self.theme("code", line) + "\n")
        elif not bare:
            self._end_table()
            self._blank = self._shown
        elif bare.startswith("|"):
            self._table.append(bare)
        elif _FENCE.fullmatch(line):
            self._space()
            self._fence, info = bare[:3], bare[3:].strip()
            if not re.fullmatch(r"[\w+#.-]*", info):  # more than the name of a language
                self._out.append("  " + self.theme("dim", info) + "\n")
        elif _RULE.fullmatch(line):
            self._space()
            self._out.append(self.theme("dim", "─" * min(self.width, 40)) + "\n")
        else:
            self._start_text(line)
            self._end_line()

    def _space(self) -> None:
        """What comes before new content: the table above it, then at most one blank line."""
        self._end_table()
        if self._blank:
            self._out.append("\n")
        self._blank, self._shown = False, True

    def _start_text(self, line: str) -> None:
        self._space()
        self._open = True
        heading, item, quote = _HEADING.match(line), _ITEM.match(line), _QUOTE.match(line)
        if heading:
            self._begin("", 0, "heading")
            line = line[heading.end():]
        elif item:
            marker = f"{item[1]}{item[2] or '•'} "
            self._out.append(self.theme("accent", marker))
            self._begin(" " * len(marker), len(marker), "")
            line = line[item.end():]
        elif quote:
            self._begin(self.theme("dim", "│ "), 2, "")
            self._out.append(self._indent)
            line = line[quote.end():]
        else:
            lead = len(line) - len(line.lstrip())
            self._begin(" " * lead, lead, "")
            self._out.append(self._indent)
            line = line[lead:]
        for char in line:
            self._inline(char)

    def _end_line(self) -> None:
        self._emit(scan(self._pending, self._style, True, self._before())[0])
        self._end_word()
        self._out.append("\n")
        self._open = False

    # ---- words -----------------------------------------------------------

    def _before(self) -> str:
        return self._word[-1][0][-1] if self._word else ""

    def _inline(self, char: str) -> None:
        runs, self._pending = scan(self._pending + char, self._style, False, self._before())
        self._emit(runs)

    def _emit(self, runs: Iterable[Run]) -> None:
        for text, style in runs:
            # A command that fits on a line is never split, so it can be copied whole.
            whole = "code" in style and text_width(text) <= self.width - self._indent_width
            for char in text:
                if char in " \t" and not whole:
                    self._end_word()
                    self._gap += " "
                elif char_width(char) == 2:  # scripts without spaces may break anywhere
                    self._end_word()
                    self._word.append((char, style))
                    self._end_word()
                else:
                    self._word.append((char, style))

    def _end_word(self) -> None:
        if not self._word:
            return
        width = sum(char_width(char) for char, _ in self._word)
        if self._column > self._indent_width and self._column + len(self._gap) + width > self.width:
            self._out.append("\n" + self._indent)
            self._column, self._gap = self._indent_width, ""
        self._out.append(self._gap + self._styled(self._word))
        self._column += len(self._gap) + width
        self._word, self._gap = [], ""

    def _styled(self, runs: Iterable[Run]) -> str:
        return "".join(
            self.theme(style, "".join(text for text, _ in group))
            for style, group in groupby(runs, key=lambda run: run[1])
        )

    # ---- tables ----------------------------------------------------------

    def _end_table(self) -> None:
        if not self._table:
            return
        rows = [
            [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip("|"))]
            for line in self._table
        ]
        self._table = []
        self._space()
        titled = len(rows) > 1 and all(_DIVIDER.fullmatch(cell) for cell in rows[1])
        rows = [row for row in rows if not all(_DIVIDER.fullmatch(cell) for cell in row)]
        cells = [
            [scan(cell, "bold" if titled and index == 0 else "", True)[0] for cell in row]
            for index, row in enumerate(rows)
        ]
        self._out += [line + "\n" for line in self._table_lines(cells, titled)]

    def _table_lines(self, cells: list[list[list[Run]]], titled: bool) -> list[str]:
        def width(cell: list[Run]) -> int:
            return sum(text_width(text) for text, _ in cell)

        widths = [
            max((width(row[column]) for row in cells if column < len(row)), default=0)
            for column in range(max(map(len, cells), default=0))
        ]
        if sum(widths) + 2 * (len(widths) - 1) <= self.width:
            lines = [
                "  ".join(self._styled(cell) + " " * (widths[i] - width(cell)) for i, cell in enumerate(row)).rstrip()
                for row in cells
            ]
            if titled:
                lines.insert(1, self.theme("dim", "  ".join("─" * size for size in widths)))
            return lines
        # Too wide for the screen: one block per row, a line per column.
        titles = cells[0] if titled else []
        lines = []
        for row in cells[1:] if titled else cells:
            if lines:
                lines.append("")
            for index, cell in enumerate(row):
                title = self._styled(titles[index]) + ": " if index < len(titles) else ""
                lines.append(title + self._styled(cell))
        return lines


# ---------------------------------------------------------------------------
# results


def human_bytes(count: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(count) < 1024 or unit == "TiB":
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.1f} {unit}"
        count /= 1024
    return ""


def last_lines(text: str, count: int, more: str) -> str:
    """The end of a long output, and where to read `more`."""
    lines = text.split("\n")
    left = len(lines) - count
    return text if left <= 0 else "\n".join([f"... {left} earlier lines: {more}", *lines[-count:]])


def _value(key: str, value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if key.endswith("_bytes") and isinstance(value, (int, float)):
        return human_bytes(value)
    if isinstance(value, float):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    if isinstance(value, list):
        return ", ".join(_value(key, item) for item in value)
    if isinstance(value, dict):
        return ", ".join(f"{name} {_value(name, item)}" for name, item in value.items() if item not in (None, "", [], {}))
    return clean(str(value))


LABELS = {"branch_header": "branch", "restart_returncode": "exit code", "returncode": "exit code"}


def _cell(name: str, value: Any) -> str:
    """One line for a table. A path stays whole; text of several lines, or a very long one, is cut."""
    text = "" if value is None else _value(name, value)
    return clip(text, 60) if "\n" in text or len(text) > PROSE else text


def describe_pages(pages: list[dict[str, Any]], theme: Theme, width: int, words: bool = True) -> list[str]:
    """What a search found: title and address of each page, and one line of its text when nobody else is going to read it."""
    lines, size = [], max((len(str(page.get("n", ""))) for page in pages), default=0) + 2
    for page in pages:
        number, note = f"[{page.get('n', '')}]".rjust(size), "  ".join(filter(None, [clean(page.get("updated") or ""), "not opened" if page.get("preview") else ""]))
        room = max(20, width - size - 4 - (len(note) + 2 if note else 0))
        pad = " " * (size + 3)
        lines.append(f"  {theme('dim', number)} {clip(clean(page.get('title') or page.get('url') or ''), room)}" + (f"  {theme('dim', note)}" if note else ""))
        lines.append(pad + theme("dim", clean(page.get("url") or "")))
        said = str(page.get("text") or page.get("preview") or "")
        if words and said.strip():
            lines.append(pad + clip(clean(said), max(20, width - len(pad))))
    return lines


def describe_output(output: dict[str, Any], theme: Theme, args: dict[str, Any] | None = None) -> list[str]:
    """A capability's output as aligned lines, without what only repeats the request in `args`.

    The full JSON stays available through `sakura do ... --json`.
    """
    args = args or {}

    def label(key: str) -> str:
        return LABELS.get(key, key.removesuffix("_bytes").replace("_", " "))

    def repeats(key: str, value: Any) -> bool:
        if isinstance(value, dict):
            return bool(value) and all(repeats(name, item) for name, item in value.items())
        return (key in args and args[key] == value) or value in (None, "", [], {}) or (key, value) == ("truncated", False)

    facts = {
        key: value
        for key, value in output.items()
        if key != "argv" and not repeats(key, value) and not _is_table(value)
    }
    lines = []
    size = max((len(label(key)) for key in facts), default=0)
    for key, value in facts.items():
        first, *rest = _value(key, value).split("\n")
        lines.append(f"  {theme('dim', label(key).ljust(size))}  {first}")
        lines += [" " * (size + 4) + line for line in rest]
    for key, rows in output.items():
        if not _is_table(rows):
            continue
        names = [name for name in rows[0] if not (name == "size_mb" and "size_bytes" in rows[0])]
        texts = [[_cell(name, row.get(name)) for name in names] for row in rows]
        widths = [max(len(label(name)), *(text_width(row[i]) for row in texts)) for i, name in enumerate(names)]
        order = sorted(range(len(names)), key=widths.__getitem__)  # the widest last: it may run past the edge
        lines += [""] if lines else []
        lines += ["  " + theme("dim", "  ".join(label(names[i]).ljust(widths[i]) for i in order).rstrip())]
        lines += ["  " + "  ".join(row[i] + " " * (widths[i] - text_width(row[i])) for i in order).rstrip() for row in texts]
    return lines


def _gauge(name: str, used: float, total: float, text: str, theme: Theme) -> str:
    share = min(max(used / total, 0), 1)
    full = round(share * 20)
    style = "bad" if share >= 0.9 else "warn" if share >= 0.75 else "good"
    return f"  {theme('dim', name.ljust(8))}{theme(style, '█' * full)}{theme('dim', '░' * (20 - full))}  {clean(text)}"


def describe_status(output: dict[str, Any], theme: Theme) -> list[str]:
    """The status of this or another computer as gauges: how much of each thing is in use."""
    hours, minutes = divmod(int(output.get("uptime_seconds") or 0) // 60, 60)
    lines = [f"  {clean(output.get('hostname'))}, kernel {clean(output.get('kernel'))}, up {hours} h {minutes} min"]
    load, cores = output.get("load_average"), output.get("cpu_count")
    if load and cores:
        lines.append(_gauge("load", load[0], cores, f"{load[0]:.1f} on {cores} threads", theme))
    memory, disk = output.get("memory") or {}, output.get("disk") or {}
    for name, facts, total, free in (
        ("memory", memory, "total_bytes", "available_bytes"),
        ("swap", memory, "swap_total_bytes", "swap_free_bytes"),
        (f"disk {disk.get('mount')}", disk, "total_bytes", "free_bytes"),
    ):
        if facts.get(total) and facts.get(free) is not None:
            used = facts[total] - facts[free]
            lines.append(_gauge(name, used, facts[total], f"{human_bytes(used)} of {human_bytes(facts[total])}", theme))
    for gpu in output.get("gpus") or []:
        if gpu.get("memory_total_mib") and gpu.get("memory_free_mib") is not None:
            total = gpu["memory_total_mib"]
            used = total - gpu["memory_free_mib"]
            heat = f", {gpu['temperature_c']} °C" if gpu.get("temperature_c") is not None else ""
            text = f"{human_bytes(used * 1024**2)} of {human_bytes(total * 1024**2)}{heat}, {gpu.get('name')}"
            lines.append(_gauge("gpu", used, total, text, theme))
    if "failed_units" in output:
        failed = ", ".join(map(clean, output["failed_units"]))
        lines.append(theme("bad", f"  failed services: {failed}") if failed else theme("dim", "  no failed services"))
    return lines


def _is_table(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)


def call_text(capability_id: str, args: dict[str, Any] | None, registry: Any = None) -> str:
    """`service.status nginx`: what is being run, on one line, leaving out arguments at their default. Long ones are cut: the card has them whole."""
    try:
        specs = registry.get(capability_id).args if registry is not None else {}
    except Exception:  # an unknown capability is still worth naming
        specs = {}
    values = [
        clip(_value(key, value), 100)
        for key, value in (args or {}).items()
        if value not in (None, "", [], {}, False) and not (key in specs and value == specs[key].default)
    ]
    return " ".join([clean(capability_id), *values])


# ---------------------------------------------------------------------------
# the screen


class Status:
    """One line that says what is going on and for how long. It is redrawn in place, then removed."""

    def __init__(self, stream: Any, theme: Theme):
        self.stream, self.theme = stream, theme
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._thoughts = ""

    def show(self, label: str) -> None:
        self.clear()
        self._stop, self._thoughts = threading.Event(), ""
        self._thread = threading.Thread(target=self._draw, args=(label, self._stop), daemon=True)
        self._thread.start()

    def think(self, chunk: str) -> None:
        """Add to what the model is thinking. The line shows the sentence it is on."""
        self._thoughts = (self._thoughts + clean(chunk))[-2000:]

    def _thought(self, room: int) -> str:
        sentences = [" ".join(part.split()) for part in re.split(r"(?<=[.!?:])\s|\n", self._thoughts)]
        current = next((part for part in reversed(sentences) if part), "")
        if not current or room < 16:
            return ""
        while text_width(current) > room:
            current = "…" + current[2:]
        return current

    def _draw(self, label: str, stop: threading.Event) -> None:
        started = time.monotonic()
        frame = 0
        while not stop.is_set():
            elapsed = time.monotonic() - started
            text = f"{FRAMES[frame % len(FRAMES)]} {label}" + (f" {elapsed:.0f} s" if elapsed >= 1 else "")
            columns = shutil.get_terminal_size().columns - 1
            thought = self._thought(columns - text_width(text) - 2)
            line = clip(text, columns) + (f"  {thought}" if thought else "")
            self.stream.write("\r" + self.theme("dim", line) + "\x1b[K")
            self.stream.flush()
            frame += 1
            stop.wait(0.1)

    def clear(self) -> None:
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join()
        self._thread = None
        self.stream.write("\r\x1b[K")
        self.stream.flush()


@contextmanager
def echo(shown: bool, stream: Any = None) -> Iterator[None]:
    """Whether typed keys appear on the screen.

    They are hidden while something else is being written there. Nothing is lost: the next prompt picks up
    what was typed ahead, and Ctrl-C still works.
    """
    stream = stream or sys.stdin
    try:
        import termios

        descriptor = stream.fileno() if stream.isatty() else None
    except (AttributeError, ImportError, OSError, ValueError):
        descriptor = None
    if descriptor is None:
        yield
        return
    before = termios.tcgetattr(descriptor)
    wanted = [*before]
    wanted[3] = wanted[3] | termios.ECHO if shown else wanted[3] & ~termios.ECHO
    termios.tcsetattr(descriptor, termios.TCSANOW, wanted)
    try:
        yield
    finally:
        termios.tcsetattr(descriptor, termios.TCSANOW, before)


def _seconds(milliseconds: int) -> str:
    return f"{milliseconds / 1000:.1f} s"


class AskView:
    """One question on screen: what Sakura is doing, the answer as it is written, then a summary line."""

    def __init__(
        self, stream: Any, theme: Theme, width: int, registry: Any = None, *,
        reasoning_mode: str = "summary",
    ):
        self.stream, self.theme, self.width, self.registry = stream, theme, width, registry
        self.reasoning_mode = reasoning_mode if reasoning_mode in ("off", "summary", "full") else "summary"
        self.status = Status(stream, theme)
        self.markdown = Markdown(self._write, theme, width)
        self._gap = False
        self._call = ""
        self._thought_active = False
        self._thought_word, self._thought_column = "", 0

    def _write(self, text: str) -> None:
        self.stream.write(text)
        self.stream.flush()

    def _full_thought(self, chunk: str) -> None:
        """Thinking stands apart from the answer: muted, slanted, behind a bar, and wrapped by whole words."""
        if not chunk:
            return
        if not self._thought_active:
            self.status.clear()
            if self._gap:
                self._write("\n")
                self._gap = False
            self._thought_active = True
        for part in re.findall(r"\n|[^\S\n]+|\S+", clean(chunk)):
            if part.isspace():
                self._thought_word_done()
                if part == "\n" and self._thought_column:
                    self._write("\n")
                    self._thought_column = 0
            else:
                self._thought_word += part

    def _thought_word_done(self) -> None:
        word, self._thought_word = self._thought_word, ""
        if not word:
            return
        size = text_width(word)
        if self._thought_column and self._thought_column + 1 + size > self.width:
            self._write("\n")
            self._thought_column = 0
        before = " " if self._thought_column else THOUGHT_BAR
        self._write(self.theme("dim slant", before + word))
        self._thought_column += len(before) + size

    def _end_full_thought(self) -> None:
        if not self._thought_active:
            return
        self._thought_word_done()
        if self._thought_column:
            self._write("\n")
        self._thought_column = 0
        self._thought_active = False
        self._gap = True

    def on_text(self, chunk: str) -> None:
        self._end_full_thought()
        self.status.clear()
        if self._gap and chunk.strip():
            self._write("\n")
            self._gap = False
        self.markdown.feed(chunk)

    def on_event(self, name: str, data: dict[str, Any]) -> None:
        if name == "thinking":
            if self.reasoning_mode == "off":
                return
            if self.reasoning_mode == "full":
                self._full_thought(data.get("text") or "")
                return
            self.status.think(data["text"])
            return
        self._end_full_thought()
        self.status.clear()
        self.markdown.close()
        if name == "model":
            self.status.show("loading the model" if data.get("asleep") else "thinking")
        elif name == "tool":
            self._call = clip(call_text(data["capability_id"], data.get("args"), self.registry), self.width - 12)
            self.status.show(self._call)
        elif name == "tool_done" and (data["capability_id"] == "tools.find" or data["status"] == "invalid_arguments"):
            pass  # looking through its own tools, or a call that it now puts right: nothing the user can use; the audit log has it
        elif name == "tool_done" and data["status"] != "approval_required":  # the card announces those
            good = data["status"] == "succeeded"
            mark = self.theme("good", "✓") if good else self.theme("bad", "✗")
            note = _seconds(data["duration_ms"]) if good else data["status"].replace("_", " ")
            self._write(f"{mark} {self.theme('dim', f'{self._call}  {note}')}\n")
            self._gap = True

    def _source(self, source: dict[str, Any]) -> str:
        """`[1] Title  address`. The address stays whole, on a line of its own if need be, so that it can be opened."""
        number, title, url = f"[{source['n']}] ", clean(source["title"] or ""), clean(source["url"])
        note = "  not opened" if source.get("unopened") else ""
        room = self.width - len(number) - len(url) - len(note) - 2
        shown = self.theme("dim", url) + (self.theme("warn", note) if note else "")
        if title and room < min(24, text_width(title)):
            return f"{number}{clip(title, self.width - len(number))}\n{' ' * len(number)}{shown}"
        return f"{number}{clip(title, room)}  {shown}" if title else f"{number}{shown}"

    def finish(self, result: Any) -> None:
        self._end_full_thought()
        self.status.clear()
        self.markdown.close()
        if result.locality == "cloud":
            self._write(self.theme("warn", f"CLOUD MODEL {clean(result.model or '')}: this request left your computer") + "\n")
        if result.truncated and result.status == "succeeded":
            self._write(self.theme("warn", "The answer hit the length limit. Say continue for the rest.") + "\n")
        for source in result.sources:
            self._write(self._source(source) + "\n")
        if result.unchecked:
            for line in textwrap.wrap(clean(result.unchecked), max(20, self.width)):
                self._write(self.theme("warn", line) + "\n")
        if result.status == "succeeded":
            parts = [f"{_seconds(result.elapsed_ms or 0)}"]
            if result.ttft_ms is not None:
                parts = [f"{_seconds(result.ttft_ms)} to the first words", f"{parts[0]} in all"]
            tokens = result.usage.get("completion_tokens") if isinstance(result.usage, dict) else None
            if isinstance(tokens, int):
                parts.append(f"{tokens} tokens")
            if result.piped:
                parts.append(counts(result.piped))
            self._write(self.theme("dim", ", ".join(parts)) + "\n")


class LineEditor:
    """The input line: editing, history and completion. Everything stays in memory; no file is written."""

    def __init__(
        self,
        complete: Callable[[str, list[str]], list[str]],
        history: Iterable[str] = (),
        *,
        control_o: bool = False,
        on_control_o: Callable[[], None] | None = None,
    ):
        try:
            import readline
        except ImportError:  # some Python builds have none
            readline = None
        self._readline = readline
        self._complete = complete
        self._matches: list[str] = []
        self._pending: str | None = None
        self.control_o = bool(control_o) and readline is not None
        self._on_control_o = on_control_o
        if readline is None:
            return
        readline.set_auto_history(False)  # answers to yes/no questions and the pager are not history
        for line in history:
            self.remember(line)
        readline.set_completer(self._next_match)
        readline.set_completer_delims(" \t\n")
        readline.parse_and_bind("tab: complete")
        # Python turns this off. With it, text pasted over several lines arrives as one message.
        readline.parse_and_bind("set enable-bracketed-paste on")
        if self.control_o:
            # Ctrl+O inserts a private marker and accepts the line; read() handles it and puts any
            # typed text back with the pre-input hook, then opens the reasoning panel.
            readline.parse_and_bind('"\\C-o": "\\C-e' + CONTROL_O_MARKER + '\\C-m"')

    def _next_match(self, text: str, state: int) -> str | None:
        if state == 0:
            before = self._readline.get_line_buffer()[: self._readline.get_begidx()].split()
            try:
                self._matches = self._complete(text, before)
            except Exception:  # a failing lookup must not break typing
                self._matches = []
        return self._matches[state] if state < len(self._matches) else None

    def remember(self, line: str) -> None:
        line = clean(" ".join(line.split()))
        if self._readline is None or not line:
            return
        last = self._readline.get_current_history_length()
        if not last or self._readline.get_history_item(last) != line:
            self._readline.add_history(line)

    def read(self, prompt: str) -> str:
        if self._readline is None:
            return input(prompt)
        while True:
            if self._pending is not None:
                text, self._pending = self._pending, None

                def restore() -> None:
                    try:
                        self._readline.insert_text(text)
                        self._readline.redisplay()
                    finally:
                        self._readline.set_pre_input_hook(None)

                self._readline.set_pre_input_hook(restore)
            try:
                line = input(prompt)
            finally:
                self._readline.set_pre_input_hook(None)
            if self.control_o and CONTROL_O_MARKER in line:
                self._pending = line.replace(CONTROL_O_MARKER, "")
                if self._on_control_o is not None:
                    try:
                        self._on_control_o()
                    except Exception:
                        pass
                continue
            return line

    def offer(self, text: str) -> None:
        """Put text on the next input line, as if it had been typed there."""
        text = " ".join(clean(text).split("\n")).lstrip()
        if self._readline is not None and text.strip():
            self._pending = (self._pending or "") + text

    def typed(self) -> str:
        """What was on the line when Ctrl-C interrupted it."""
        return self._readline.get_line_buffer() if self._readline else ""


def read_key(stream: Any = None) -> str:
    """One key without waiting for Enter, for small terminal panels. Restores the terminal mode."""
    stream = stream or sys.stdin
    try:
        import termios

        descriptor = stream.fileno() if stream.isatty() else None
    except (AttributeError, ImportError, OSError, ValueError):
        descriptor = None
    if descriptor is None:
        return ""
    before = termios.tcgetattr(descriptor)
    wanted = [*before]
    wanted[3] = wanted[3] & ~(termios.ICANON | termios.ECHO)
    wanted[6] = [*before[6]]
    wanted[6][termios.VMIN] = 1
    wanted[6][termios.VTIME] = 0
    termios.tcsetattr(descriptor, termios.TCSANOW, wanted)
    try:
        data = os.read(descriptor, 1)
        key = data.decode("utf-8", "ignore")
        if key == "\x1b":
            while select.select([descriptor], [], [], 0.02)[0]:
                if not os.read(descriptor, 32):
                    break
        return key
    finally:
        termios.tcsetattr(descriptor, termios.TCSANOW, before)


def read_answer(ask: Callable[[], None], stream: Any = None, patience: float = 0.25) -> tuple[str, str] | None:
    """What is typed below a question: one key, or everything when more keys follow at once. None: this is no terminal.

    `ask` shows the question. What was typed before that is no answer to it; it comes back second, for the next prompt.
    Whoever begins a sentence presses its second key sooner than `patience`, so "actually ..." is not the key `a`.
    """
    stream = stream or sys.stdin
    try:
        import termios

        descriptor = stream.fileno() if stream.isatty() else None
    except (AttributeError, ImportError, OSError, ValueError):
        descriptor = None
    if descriptor is None:
        return None
    before = termios.tcgetattr(descriptor)
    wanted = [*before]
    wanted[3] = wanted[3] & ~(termios.ICANON | termios.ECHO)
    wanted[6] = [*before[6]]
    wanted[6][termios.VMIN], wanted[6][termios.VTIME] = 1, 0
    early = typed = b""
    termios.tcsetattr(descriptor, termios.TCSANOW, wanted)
    try:
        while select.select([descriptor], [], [], 0)[0] and (more := os.read(descriptor, 1024)):
            early += more
        ask()
        while more := os.read(descriptor, 1024):
            typed += more
            if typed.endswith((b"\n", b"\r")) or not select.select([descriptor], [], [], patience)[0]:
                break
    finally:
        termios.tcsetattr(descriptor, termios.TCSANOW, before)
    return typed.decode("utf-8", "ignore").replace("\r", "\n"), clean(early.decode("utf-8", "ignore").replace("\r", "\n"))


def paint_prompt(theme: Theme, style: str, text: str) -> str:
    """Colour for a readline prompt, marked so that readline does not count it as visible."""
    return re.sub("(\x1b\\[[0-9;]*m)", "\x01\\1\x02", theme(style, text))
