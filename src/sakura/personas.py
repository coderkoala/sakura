"""Local persona/skill access.

Personas are read-only local instruction files installed by the owner, usually as
`~/.agents/skills/<name>/SKILL.md` (YAML-like front matter with name/description and a body).
`~/.config/sakura/personas` may also hold `<name>.md` files or `<name>/SKILL.md`.
`SAKURA_PERSONAS_DIR` (os.pathsep-separated) overrides the search folders.

A selected persona is added only to local-model system prompts for the current session; it
never overrides Sakura's rules, tools, policy, verification or approval. Legacy tool sections
(stale external commands) are stripped before injecting. Cloud models never receive personas.
"""

import difflib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .plural import many
from .capabilities import (
    ArgSpec,
    Capability,
    CapabilityContext,
    CapabilityError,
    is_sensitive_path,
)
from .verify import VerificationResult

PERSONA_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
STATE_KEY = "assistant.persona"
MAX_PERSONA_FILE_BYTES = 200_000
MAX_PERSONA_CHARS = 4000
STALE_SECTIONS = re.compile(r"^(tools|curated sources.*|specialist model)$", re.IGNORECASE)
DEFAULT_DIRS = ("~/.agents/skills", "~/.config/sakura/personas")


class PersonaError(ValueError):
    pass


@dataclass(frozen=True)
class Persona:
    name: str
    description: str
    instructions: str
    path: str
    original_chars: int = 0

    def as_prompt(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "instructions": self.instructions,
            "path": self.path,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "instructions": self.instructions,
            "path": self.path,
            "chars": len(self.instructions),
        }


def persona_dirs() -> list[Path]:
    overridden = os.environ.get("SAKURA_PERSONAS_DIR")
    if overridden:
        return [Path(part).expanduser() for part in overridden.split(os.pathsep) if part.strip()]
    return [Path(part).expanduser() for part in DEFAULT_DIRS]


def _front_matter(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    meta: dict[str, str] = {}
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
        if ":" in lines[index]:
            key, value = lines[index].split(":", 1)
            meta[key.strip().lower()] = value.strip().strip("\"'")
    if end is None:
        return {}, text
    return meta, "\n".join(lines[end + 1 :]).strip()


def clean_instructions(body: str) -> str:
    """Drop legacy headings about external tools/curated search that Sakura does not provide."""
    kept: list[str] = []
    skip = False
    for line in body.splitlines():
        heading = re.match(r"^##\s+(.*?)\s*$", line)
        if heading:
            skip = bool(STALE_SECTIONS.fullmatch(heading.group(1)))
            if skip:
                continue
        if not skip:
            kept.append(line)
    text = "\n".join(kept).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) > MAX_PERSONA_CHARS:
        text = text[: MAX_PERSONA_CHARS - 1].rstrip() + "…"
    return text


def _read_persona(path: Path, fallback_name: str) -> Persona | None:
    if is_sensitive_path(path):
        return None
    try:
        resolved = path.resolve(strict=False)
        if is_sensitive_path(resolved):
            return None
        info = path.stat()
        if info.st_size > MAX_PERSONA_FILE_BYTES:
            return None
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    meta, body = _front_matter(raw)
    name = (meta.get("name") or "").strip() or fallback_name
    if not PERSONA_NAME_RE.fullmatch(name):
        return None
    description = (meta.get("description") or "").strip()
    if not description:
        first = next((line.strip() for line in body.splitlines() if line.strip()), "")
        description = first[:160]
    instructions = clean_instructions(body)
    if not instructions:
        return None
    if len(description) > 240:
        description = description[:239].rstrip() + "…"
    return Persona(
        name=name,
        description=description,
        instructions=instructions,
        path=str(path),
        original_chars=len(raw),
    )


class PersonaStore:
    def __init__(self, dirs: list[Path] | None = None):
        self._dirs = dirs

    def dirs(self) -> list[Path]:
        return list(self._dirs) if self._dirs is not None else persona_dirs()

    def list(self) -> list[Persona]:
        found: dict[str, Persona] = {}
        for folder in self.dirs():
            if is_sensitive_path(folder):
                continue
            try:
                entries = sorted(folder.iterdir(), key=lambda item: item.name)
            except OSError:
                continue
            for entry in entries:
                if entry.name.startswith(".") or is_sensitive_path(entry):
                    continue
                candidates: list[tuple[Path, str]] = []
                try:
                    if entry.is_dir():
                        skill = entry / "SKILL.md"
                        if skill.is_file():
                            candidates.append((skill, entry.name))
                    elif entry.is_file() and entry.suffix.lower() == ".md":
                        candidates.append((entry, entry.stem))
                except OSError:
                    continue
                for path, fallback in candidates:
                    persona = _read_persona(path, fallback)
                    if persona is not None and persona.name not in found:
                        found[persona.name] = persona
        return [found[name] for name in sorted(found)]

    def get(self, name: str) -> Persona:
        cleaned = str(name or "").strip()
        if not PERSONA_NAME_RE.fullmatch(cleaned):
            raise PersonaError("persona name must start with a letter or digit and use letters, digits, '_', '-' or '.'")
        personas = self.list()
        for persona in personas:
            if persona.name.casefold() == cleaned.casefold():
                return persona
        names = [persona.name for persona in personas]
        near = difflib.get_close_matches(cleaned, names, n=3)
        hint = f". Close matches: {', '.join(near)}" if near else ""
        if names:
            raise PersonaError(f"there is no persona named {cleaned!r}{hint}. Available: {', '.join(names[:12])}" + ("…" if len(names) > 12 else ""))
        raise PersonaError(f"there is no persona named {cleaned!r}; no personas are installed (looked in {', '.join(str(d) for d in self.dirs())})")

    def as_prompt(self, name: str) -> dict[str, Any] | None:
        if not name:
            return None
        try:
            return self.get(name).as_prompt()
        except PersonaError:
            return None


def selected_name(db: Any, config: Any) -> str:
    """Persisted runtime choice, else the configured default."""
    name = str(getattr(config, "assistant_persona", "") or "")
    if db is not None:
        try:
            row = db.conn.execute(
                "SELECT value FROM session_state WHERE key = ?", (STATE_KEY,)
            ).fetchone()
        except Exception:
            row = None
        if row is not None:
            name = str(row["value"] or "")
    return name.strip()


def set_selected(db: Any, name: str) -> None:
    db.conn.execute(
        "INSERT OR REPLACE INTO session_state(key, value) VALUES(?, ?)",
        (STATE_KEY, name),
    )
    db.conn.commit()


def reset_selected(db: Any) -> None:
    db.conn.execute("DELETE FROM session_state WHERE key = ?", (STATE_KEY,))
    db.conn.commit()


def active_persona(
    db: Any,
    config: Any,
    store: PersonaStore | None = None,
    *,
    override: str | None = None,
) -> Persona | None:
    store = store or PersonaStore()
    if override is not None:
        raw = override.strip()
        if raw.lower() in ("", "off", "none"):
            return None
        try:
            return store.get(raw)
        except PersonaError:
            return None
    name = selected_name(db, config)
    if not name:
        return None
    try:
        return store.get(name)
    except PersonaError:
        return None


def command_lines(app: Any, raw: str) -> tuple[list[str], bool]:
    """Handle `?persona [list|show NAME|use NAME|NAME|active|off|reset]`."""
    store = PersonaStore()
    tokens = str(raw or "").split()
    action = tokens[0].lower() if tokens else "list"
    current_name = selected_name(app.db, app.config)
    current = None
    if current_name:
        try:
            current = store.get(current_name)
        except PersonaError:
            current = None
    if action in ("list", "ls") or (action == "personas" and len(tokens) == 1):
        personas = store.list()
        if not personas:
            return (
                [
                    "No personas are installed.",
                    "Looked in: " + ", ".join(str(folder) for folder in store.dirs()) + ".",
                    "Add a SKILL.md folder under ~/.agents/skills or a Markdown file under ~/.config/sakura/personas.",
                ],
                True,
            )
        lines = [
            f"Available personas ({len(personas)}; active: {current.name if current else 'none'}):"
        ]
        for persona in personas:
            marker = "*" if current and persona.name == current.name else " "
            lines.append(f"{marker} {persona.name:24} {persona.description}")
        lines.append("Use one with: ?persona use NAME   Turn it off with: ?persona off")
        return lines, True
    if action in ("show", "info", "instructions"):
        if len(tokens) != 2:
            return (["usage: ?persona show NAME"], False)
        try:
            persona = store.get(tokens[1])
        except PersonaError as exc:
            return ([f"error: {exc}"], False)
        lines = [f"Persona: {persona.name} — {persona.description}", f"Source: {persona.path}"]
        lines.extend(persona.instructions.splitlines())
        lines.append(f"To use it: ?persona use {persona.name}   Or one ask: sakura ask --persona {persona.name} ...")
        return lines, True
    if action in ("use", "on", "set", "select"):
        if len(tokens) != 2:
            return (["usage: ?persona use NAME"], False)
        name = tokens[1]
    elif action == "active":
        if current:
            source = "session selection" if current_name else "config assistant.persona"
            return ([f"Active persona: {current.name} — {current.description} ({source})."], True)
        if current_name:
            return ([f"Active persona: {current_name} is not installed (looked in {', '.join(str(d) for d in store.dirs())})."], False)
        return (["No persona is active."], True)
    elif action == "off":
        if len(tokens) != 1:
            return (["usage: ?persona off"], False)
        set_selected(app.db, "")
        return (["Persona turned off."], True)
    elif action == "reset":
        if len(tokens) != 1:
            return (["usage: ?persona reset"], False)
        reset_selected(app.db)
        default = str(getattr(app.config, "assistant_persona", "") or "")
        if default:
            return ([f"Persona reset to the configured default: {default}."], True)
        return (["Persona reset; no persona is active."], True)
    elif len(tokens) == 1:
        name = tokens[0]
    else:
        return (["usage: ?persona [list|show NAME|use NAME|active|off|reset]"], False)
    try:
        persona = store.get(name)
    except PersonaError as exc:
        return ([f"error: {exc}"], False)
    set_selected(app.db, persona.name)
    return (
        [
            f"Active persona: {persona.name} — {persona.description}.",
            "It applies to local model answers from now on (state and local only; cloud models never get it).",
            "Turn it off with: ?persona off",
        ],
        True,
    )


# ---------------------------------------------------------------------------
# read-only capabilities (instant answers; not added to the fixed model prompt)


def _personas_list_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    personas = PersonaStore().list()
    return {
        "personas": [
            {"name": persona.name, "description": persona.description, "path": persona.path}
            for persona in personas
        ]
    }


def _personas_list_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "list installed local personas/skills (names and descriptions)"}


def _personas_list_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str | list[str]:
    personas = output.get("personas") or []
    if not personas:
        return "No personas are installed. Looked in: " + ", ".join(str(d) for d in PersonaStore().dirs()) + "."
    lines = [f"Installed personas ({len(personas)}):"]
    for persona in personas:
        lines.append(f"- {persona['name']}: {persona['description']}")
    lines.append("Use one with: ?persona use NAME   Show one with: ?persona show NAME")
    return lines


def _personas_list_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    personas = output.get("personas")
    if not isinstance(personas, list):
        return VerificationResult(False, "persona list missing")
    fresh = {persona.name for persona in PersonaStore().list()}
    listed = set()
    for item in personas:
        if not isinstance(item, dict) or not PERSONA_NAME_RE.fullmatch(str(item.get("name", ""))):
            return VerificationResult(False, "invalid persona record")
        listed.add(item["name"])
    if listed != fresh:
        return VerificationResult(False, "persona list changed during check")
    return VerificationResult(True, f"listed {many(len(personas), 'persona')}")


def persona_list_capability() -> Capability:
    return Capability(
        id="persona.list",
        description="List installed local personas/skills and what each is for.",
        args={},
        risk=frozenset({"read"}),
        permission="list persona names and descriptions from local skill folders",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_personas_list_preview,
        run_fn=_personas_list_run,
        verify_fn=_personas_list_verify,
        timeout_s=10.0,
        on_shelf=True,
        examples=(
            ("what personas do you have", {}),
            ("what personas are available", {}),
            ("what personas are there", {}),
            ("list personas", {}),
            ("list the personas", {}),
            ("list available personas", {}),
            ("show personas", {}),
            ("show available personas", {}),
            ("show the personas", {}),
            ("which personas do you have", {}),
            ("what skills do you have", {}),
            ("list skills", {}),
            ("what skills are available", {}),
        ),
        answer_fn=_personas_list_answer,
    )


def _persona_show_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        persona = PersonaStore().get(args["name"])
    except PersonaError as exc:
        raise CapabilityError(str(exc)) from exc
    return {"persona": persona.to_dict()}


def _persona_show_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "name": args["name"], "effect": "read one installed persona's instructions"}


def _persona_show_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    persona = output.get("persona") or {}
    lines = [f"Persona: {persona.get('name')} — {persona.get('description')}"]
    lines.extend(str(persona.get("instructions") or "").splitlines())
    lines.append(f"Source: {persona.get('path')}")
    lines.append(f"Use it with: ?persona use {persona.get('name')}   Or one ask: sakura ask --persona {persona.get('name')} ...")
    return lines


def _persona_show_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    persona = output.get("persona")
    if not isinstance(persona, dict) or not persona.get("name") or not persona.get("instructions"):
        return VerificationResult(False, "persona record incomplete")
    try:
        fresh = PersonaStore().get(persona["name"])
    except PersonaError as exc:
        return VerificationResult(False, str(exc))
    if fresh.instructions != persona.get("instructions"):
        return VerificationResult(False, "persona instructions changed during check")
    return VerificationResult(True, f"persona {fresh.name} read from {fresh.path}")


def persona_show_capability() -> Capability:
    return Capability(
        id="persona.show",
        description="Show the instructions of one installed local persona/skill (read-only).",
        args={
            "name": ArgSpec(
                "str",
                "persona/skill name such as data-analyst",
                required=True,
                pattern=PERSONA_NAME_RE.pattern,
                max_length=64,
            )
        },
        risk=frozenset({"read"}),
        permission="read one installed persona file",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_persona_show_preview,
        run_fn=_persona_show_run,
        verify_fn=_persona_show_verify,
        timeout_s=10.0,
        on_shelf=True,
        examples=(
            ("show the data-analyst persona", {"name": "data-analyst"}),
            ("show persona data-analyst", {"name": "data-analyst"}),
            ("show me the data-analyst persona", {"name": "data-analyst"}),
            ("what is the data-analyst persona", {"name": "data-analyst"}),
            ("show the author persona", {"name": "author"}),
            ("show persona author", {"name": "author"}),
            ("show the security-engineer persona", {"name": "security-engineer"}),
            ("show the sysadmin persona", {"name": "sysadmin"}),
            ("show the translator persona", {"name": "translator"}),
            ("show the xlsx persona", {"name": "xlsx"}),
        ),
        answer_fn=_persona_show_answer,
    )


def persona_capabilities() -> list[Capability]:
    return [persona_list_capability(), persona_show_capability()]
