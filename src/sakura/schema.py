"""A small checker for JSON Schema: what a model wrote for somebody else's tool, before the user is asked about it.

It knows what tools use to describe their arguments. What it does not know it lets pass, since the tool checks its arguments itself. A `$ref` is
followed only inside the schema, never to another place. The schema comes from a stranger too: whatever is in it, this ends soon and raises nothing.
"""

from typing import Any

from .words import visible

TYPES = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: not isinstance(value, bool) and (isinstance(value, int) or isinstance(value, float) and value.is_integer()),
    "number": lambda value: not isinstance(value, bool) and isinstance(value, (int, float)),
    "boolean": lambda value: isinstance(value, bool),
    "array": lambda value: isinstance(value, list),
    "object": lambda value: isinstance(value, dict),
    "null": lambda value: value is None,
}
IN_WORDS = {"string": "text", "integer": "a whole number", "number": "a number", "boolean": "true or false", "array": "a list", "object": "an object", "null": "null"}
SHORT = {"string": "text", "integer": "number", "number": "number", "boolean": "true|false", "array": "list", "object": "object", "null": "null"}
DEEPEST = 24
MOST_STEPS = 20_000  # a schema may name itself in several places
LIMITS = (
    ("minimum", (int, float), lambda value, limit: value >= limit, "at least {}"),
    ("maximum", (int, float), lambda value, limit: value <= limit, "at most {}"),
    ("exclusiveMinimum", (int, float), lambda value, limit: value > limit, "more than {}"),
    ("exclusiveMaximum", (int, float), lambda value, limit: value < limit, "less than {}"),
    ("minLength", str, lambda value, limit: len(value) >= limit, "at least {} characters long"),
    ("maxLength", str, lambda value, limit: len(value) <= limit, "at most {} characters long"),
    ("minItems", list, lambda value, limit: len(value) >= limit, "at least {} long"),
    ("maxItems", list, lambda value, limit: len(value) <= limit, "at most {} long"),
)


def resolved(schema: Any, root: Any) -> Any:
    """Where a `$ref` inside the same schema leads. Anything else leads nowhere, and nothing is checked there."""
    for _ in range(DEEPEST):
        reference = schema.get("$ref") if isinstance(schema, dict) else None
        if reference is None:
            return schema
        if not isinstance(reference, str) or not reference.startswith("#"):
            return True
        schema = root
        for part in filter(None, reference[1:].split("/")):
            schema = schema.get(part.replace("~1", "/").replace("~0", "~")) if isinstance(schema, dict) else None
        if schema is None:
            return True
    return True


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def problem(value: Any, schema: Any) -> str:
    """The first thing that is wrong with a value, in words, or nothing."""
    return _problem(value, schema, schema, "", 0, [MOST_STEPS])


def _problem(value: Any, schema: Any, root: Any, where: str, depth: int, left: list[int]) -> str:
    schema, name = resolved(schema, root), where or "the value"
    left[0] -= 1
    if schema is False:
        return f"{name} may not be there"
    if not isinstance(schema, dict) or depth > DEEPEST or left[0] < 0:
        return ""
    kinds = schema.get("type")
    kinds = [kinds] if isinstance(kinds, str) else _list(kinds)
    if kinds and all(isinstance(kind, str) and kind in TYPES for kind in kinds) and not any(TYPES[kind](value) for kind in kinds):
        return f"{name} must be {' or '.join(IN_WORDS[kind] for kind in kinds)}"
    choices = [schema["const"]] if "const" in schema else schema.get("enum")
    if isinstance(choices, list) and not any(type(value) is type(each) and value == each for each in choices):
        return f"{name} must be one of: {', '.join(map(str, choices[:20]))}"
    for key, kind, holds, words in LIMITS:
        limit = schema.get(key)
        if isinstance(limit, (int, float)) and isinstance(value, kind) and not isinstance(value, bool) and not holds(value, limit):
            return f"{name} must be {words.format(limit)}"

    def inside(each: Any, of: Any, at: str) -> str:
        return _problem(each, of, root, at, depth + 1, left)

    if isinstance(value, dict):
        known = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        lacking = [key for key in _list(schema.get("required")) if isinstance(key, str) and key not in value]
        if lacking:
            return f"{', '.join(lacking)} {'is' if len(lacking) == 1 else 'are'} missing" + (f" in {where}" if where else "")
        others = schema.get("additionalProperties", True)
        for key, each in value.items():
            at = f"{where}.{key}" if where else str(key)
            if key not in known and others is False and "patternProperties" not in schema:
                return f"there is no argument {at}" + (f"; there are: {', '.join(known)}" if known else "")
            if said := inside(each, known.get(key, others if "patternProperties" not in schema else True), at):
                return said
    if isinstance(value, list):
        first = _list(schema.get("prefixItems"))
        for number, each in enumerate(value):
            if said := inside(each, first[number] if number < len(first) else schema.get("items", True), f"{where}[{number}]"):
                return said
    for part in _list(schema.get("allOf")):
        if said := inside(value, part, where):
            return said
    for key in ("anyOf", "oneOf"):
        said = [inside(value, way, where) for way in _list(schema.get(key))]
        if said and all(said):
            return said[0] if len(said) == 1 else f"{name} fits none of its {len(said)} forms: {'; '.join(dict.fromkeys(said))}"
    return ""


def in_short(schema: Any, root: Any = None) -> str:
    """What a value may be, on part of a line: `text`, `a|b`, `list of {x: number, y?: number}`. `root` is where a `$ref` in it leads."""
    return " ".join(visible(_short(schema, schema if root is None else root, 0)).split())


def _short(schema: Any, root: Any, depth: int) -> str:
    schema = resolved(schema, root)
    if not isinstance(schema, dict) or depth > 4:
        return "anything"
    choices = [schema["const"]] if "const" in schema else schema.get("enum")
    if isinstance(choices, list) and choices:
        return "|".join(map(str, choices[:12])) + ("|..." if len(choices) > 12 else "")
    ways = _list(schema.get("anyOf")) or _list(schema.get("oneOf"))
    if ways:
        return " or ".join(dict.fromkeys(_short(way, root, depth + 1) for way in ways[:4]))
    kind = schema.get("type")
    if isinstance(kind, list):
        return " or ".join(SHORT.get(str(each), "anything") for each in kind)
    if kind == "array":
        return f"list of {_short(schema.get('items', True), root, depth + 1)}" if depth < 3 else "list"
    if kind == "object" or "properties" in schema:
        properties = schema.get("properties")
        if not isinstance(properties, dict) or not properties or depth >= 3:
            return "object"
        needed = _list(schema.get("required"))
        return "{" + ", ".join(f"{key}{'' if key in needed else '?'}: {_short(each, root, depth + 1)}" for key, each in list(properties.items())[:8]) + "}"
    return SHORT.get(str(kind), "anything")
