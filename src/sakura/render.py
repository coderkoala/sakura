"""Plain-text cards, paging and provenance labels for the gateway and human CLI.

Cards are ASCII-only (no ANSI/color) and wrap deterministically to a configured width.
Paging only blocks in interactive TTY gateway mode; non-interactive output is complete.
"""

import json
import re
import textwrap
from typing import Any, Callable, Iterable

from . import knowledge
from .piped import counts
from .terminal import clean, text_width

DEFAULT_WIDTH = 88
DEFAULT_PAGE_LINES = 20


def _normalize_width(width: int | None) -> int:
    if not width:
        return DEFAULT_WIDTH
    return max(40, min(int(width), 200))


def _wrap_wide(text: str, width: int) -> list[str]:
    """Lines of at most `width` columns, for text whose characters are not all one column wide."""
    lines, line = [], ""
    for word in re.findall(r"\s+|\S+", text):
        if line and text_width(line + word) > width:
            lines, line = [*lines, line], ""
        for char in word:
            if text_width(line + char) > width:
                lines, line = [*lines, line], ""
            line += char
    return [*lines, line]


def make_card(title: str, lines: Iterable[str], *, width: int | None = None) -> list[str]:
    width = _normalize_width(width)
    inner = width - 4
    title_text = f" {title} " if title else ""
    if text_width(title_text) > width - 2:
        title_text = _wrap_wide(title_text, width - 4)[0] + ".."
    fill = max(0, width - 2 - text_width(title_text))
    top = "+" + title_text + "-" * fill + "+"
    bottom = "+" + "-" * (width - 2) + "+"

    def wrap(line: str) -> list[str]:
        text = str(line)
        if text == "":
            return [""]
        if text_width(text) != len(text):
            return _wrap_wide(text, inner)
        wrapped = textwrap.wrap(
            text,
            width=inner,
            break_long_words=True,
            break_on_hyphens=False,
            replace_whitespace=False,
            drop_whitespace=False,
        )
        return wrapped or [""]

    body: list[str] = []
    for line in lines:
        for part in wrap(line):
            body.append("| " + part + " " * (inner - text_width(part)) + " |")
    return [top, *body, bottom]


def capability_lines(capabilities: list[Any]) -> list[str]:
    """One line for each capability, in columns."""
    names = max(len(capability.id) for capability in capabilities)
    return [f"{capability.id:{names}} [{','.join(sorted(capability.risk))}] {capability.description}" for capability in capabilities]


def json_block(payload: Any, *, sort_keys: bool = True) -> list[str]:
    return json.dumps(
        payload,
        indent=2,
        ensure_ascii=False,
        sort_keys=sort_keys,
        default=str,
    ).splitlines()


_details = False


def show_details(on: bool) -> None:
    global _details
    _details = on


def print_proof(line: str, *, always: bool = False, file: Any = None) -> None:
    """How an answer came about and that its check passed: only for who wants it (--details). A check that failed is always said."""
    if always or _details:
        print(line, file=file)


def provenance_execution(result: Any) -> str:
    actor = getattr(result, "actor", "?")
    source = getattr(result, "source", "?")
    capability_id = getattr(result, "capability_id", "?")
    if source == "deterministic":
        origin = "user -> deterministic capability"
    elif source == "cli":
        origin = "user -> CLI capability"
    elif source == "job":
        origin = "user -> scheduled job"
    elif source == "task":
        origin = "user -> durable task step"
    elif source == "model":
        origin = "model proposal -> capability (untrusted proposal)"
    else:
        origin = f"{actor} -> {source}"
    status = getattr(result, "status", "")
    verification = getattr(result, "verification", None)
    if status == "preview":
        proof = "not executed (preview)"
        state = "dry-run preview"
    elif status == "approval_required":
        proof = "not executed (approval required)"
        state = "approval pending"
    elif status in ("capability_not_allowed", "budget_exceeded", "rate_limited", "session_invalid"):
        proof = "not executed"
        state = "not executed (session/budget denial)"
    elif status in ("denied", "approval_invalid"):
        proof = "not executed"
        state = "not executed (denied)"
    elif verification and verification.get("passed"):
        proof = "verified"
        state = "executed"
    elif verification:
        proof = "verification failed"
        state = "executed"
    else:
        proof = "not verified"
        state = "not executed" if status in ("invalid_arguments", "unknown_capability") else "executed"
    return f"provenance: {origin} ({capability_id}); {state}; {proof}"


def capability_answer_lines(result: Any, registry: Any, ctx: Any) -> list[str]:
    """The capability's short human answer for a successful execution, or [] when it has none."""
    if getattr(result, "status", "") != "succeeded" or getattr(result, "output", None) is None:
        return []
    try:
        capability = registry.get(result.capability_id)
    except Exception:
        return []
    answer_fn = getattr(capability, "answer_fn", None)
    if answer_fn is None:
        return []
    try:
        said = answer_fn(ctx, result.args, result.output or {})
    except Exception:
        return []
    if said is None:
        return []
    lines = [str(line) for line in said] if isinstance(said, (list, tuple)) else str(said).splitlines()
    return [line for line in lines if str(line).strip()]


def capability_route_lines(result: Any, registry: Any, ctx: Any) -> list[str]:
    """Short human answer for a successful capability route, then its verification and provenance."""
    lines = capability_answer_lines(result, registry, ctx)
    if not lines:
        return []
    verification = getattr(result, "verification", None) or {}
    if verification:
        state = "passed" if verification.get("passed") else "failed"
        message = verification.get("message") or ""
        lines.append(f"verification: {state}" + (f" — {message}" if message else ""))
    lines.append(provenance_execution(result))
    return lines


def provenance_request(
    actor: str | None,
    source: str | None,
    capability_id: str | None,
    *,
    pending: bool = True,
) -> str:
    if source == "model" or actor == "model":
        origin = "model proposal -> capability (untrusted proposal)"
    elif source == "task":
        origin = "user -> durable task step"
    elif source == "job":
        origin = "user -> scheduled job"
    else:
        origin = "user -> gateway capability request"
    state = "approval pending; not executed" if pending else "not executed"
    return f"provenance: {origin} ({capability_id or '?'}); {state}"


def provenance_plan(result: Any) -> str:
    status = getattr(result, "status", "")
    provider_id = getattr(result, "provider_id", None)
    if status == "model_unavailable":
        if not provider_id:
            return "provenance: none (model unavailable)"
        return (
            "provenance: model unavailable "
            f"(role={getattr(result, 'role', None) or '-'} "
            f"provider={provider_id} model={getattr(result, 'model', None) or '-'} "
            f"locality={getattr(result, 'locality', None) or 'unknown'}); no response generated"
        )
    if status == "model_verification_failed":
        package = getattr(result, "model_package", None) or {}
        return (
            "provenance: model verification failed "
            f"(role={getattr(result, 'role', None) or '-'} "
            f"provider={provider_id or '-'} model={getattr(result, 'model', None) or '-'} "
            f"package_digest={package.get('package_digest') or '-'}); no response generated"
        )
    if getattr(result, "web_handoff", ""):
        return "provenance: search handoff (web search is off); no model answer was produced"
    locality = getattr(result, "locality", None) or "unknown"
    role = getattr(result, "role", None) or "-"
    provider = provider_id or "-"
    model = getattr(result, "model", None) or "-"
    if locality == "cloud":
        base = (
            f"EXPLICIT CLOUD MODEL role={role} provider={provider} model={model} "
            "(request content leaves this machine)"
        )
    elif locality == "local":
        base = f"local model role={role} provider={provider} model={model}"
    else:
        base = f"model role={role} provider={provider} model={model} locality={locality}"
    tool_ids: list[str] = []
    for step in getattr(result, "steps", []) or []:
        capability_id = step.get("capability_id") if isinstance(step, dict) else None
        if capability_id and capability_id not in tool_ids:
            tool_ids.append(capability_id)
    if tool_ids:
        base += " + tool steps: " + ", ".join(tool_ids)
    else:
        base += "; no tool calls"
    if getattr(result, "piped", None):
        base += f" + stdin: {counts(result.piped)}"
    if getattr(result, "streamed", False):
        base += "; streamed"
    if status in ("cancelled", "timed_out"):
        base += f"; {status}"
    return f"provenance: {base}"


def provenance_documents(result: dict[str, Any] | None = None) -> str:
    result = result or {}
    mode = result.get("mode")
    embeddings = result.get("embeddings") if isinstance(result.get("embeddings"), dict) else {}
    status = str(embeddings.get("status") or "")
    if mode == "hybrid":
        detail = f"FTS5 + local embeddings model={embeddings.get('model') or '-'}"
    else:
        detail = "FTS5 only"
        if status.startswith("unavailable:"):
            detail += " (local embeddings unavailable; no cloud fallback)"
    return f"provenance: local document index snapshot ({detail}); citations path:start-end"


def provenance_memory(source: str | None = None) -> str:
    if source:
        return f"provenance: explicit local memory (source={source})"
    return "provenance: explicit local memory (user-managed records; no implicit ingestion)"


class Renderer:
    def __init__(
        self,
        write_fn: Callable[[str], None],
        input_fn: Callable[[str], str] | None = None,
        *,
        interactive: bool = False,
        page_lines: int = DEFAULT_PAGE_LINES,
        width: int = DEFAULT_WIDTH,
    ):
        self.write_fn = write_fn
        self.input_fn = input_fn or input
        self.interactive = bool(interactive)
        self.page_lines = max(1, int(page_lines))
        self.width = _normalize_width(width)

    def card(self, title: str, lines: Iterable[str]) -> list[str]:
        return make_card(title, lines, width=self.width)

    def emit(self, lines: Iterable[str]) -> bool:
        items = [str(line) for line in lines]
        if not items:
            return True
        if not self.interactive or len(items) <= self.page_lines:
            for line in items:
                self.write_fn(line)
            return True
        total = len(items)
        shown = 0
        while shown < total:
            end = min(shown + self.page_lines, total)
            for line in items[shown:end]:
                self.write_fn(line)
            shown = end
            if shown >= total:
                return True
            prompt = (
                f"-- more (lines 1-{shown} of {total}) [Enter=next, q=quit] -- "
            )
            try:
                answer = self.input_fn(prompt)
            except (EOFError, KeyboardInterrupt):
                self.write_fn("")
                self.write_fn(f"-- output stopped at line {shown} of {total} --")
                return False
            if str(answer).strip().lower() in ("q", "quit"):
                self.write_fn(f"-- output stopped at line {shown} of {total} --")
                return False
        return True


UNOPENED = " (not opened: only what the search service says about it)"


def sources_and_doubts(result: Any) -> list[str]:
    """What belongs under an answer: web pages, local sources, and what was not checked."""
    lines = [f"  [{source['n']}] {source['title'] or source['url']}: {source['url']}{UNOPENED if source.get('unopened') else ''}" for source in result.sources]
    local = [clean(line) for line in knowledge.format_lines(getattr(result, "local_sources", None) or [])]
    return (
        (["sources:", *lines] if lines else [])
        + (["local sources:", *local] if local else [])
        + ([f"warning: {result.unchecked}"] if result.unchecked else [])
    )
