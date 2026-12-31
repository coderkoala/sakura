"""Several steps as one request, approved once: `plan.run`.

A step is a capability id with `name=value` arguments, such as `remote.staging.deploy ref=abc1234`. A typed line like
"ssh to staging, then status, then deploy abc1234" is turned into steps here, without a model, and only when every
part of it is something that was declared.

A model may ask for a plan like it asks for any other capability, but it never runs one: the task that carries the plan
out is made after the user approved it.
"""

import json
import re
import shlex
from typing import Any, Iterable

from .capabilities import (
    ArgSpec,
    ArgValidationError,
    Capability,
    CapabilityContext,
    CapabilityError,
    CapabilityRegistry,
    resolve_path_arguments,
)
from .namespace import RouteResult
from .remote import RemoteConfig
from .tasks import TaskError, TaskManager
from .verify import VerificationResult

PLAN_ID = "plan.run"
MAX_STEPS = 20


def _typed(spec: ArgSpec, name: str, text: str) -> Any:
    """A `name=value` value in the type the capability wants."""
    if spec.type == "int":
        try:
            return int(text)
        except ValueError:
            raise ArgValidationError(f"argument {name!r} must be a whole number") from None
    if spec.type == "bool":
        if text.lower() not in ("true", "false"):
            raise ArgValidationError(f"argument {name!r} must be true or false")
        return text.lower() == "true"
    if spec.type == "list[str]":
        plain = text.strip()
        if plain.startswith("[") and plain.endswith("]"):  # as JSON, or as a model writes it: [rice, two pens]
            try:
                given = json.loads(plain)
            except ValueError:
                given = [each.strip(" \"'") for each in plain[1:-1].split(",")]
            if isinstance(given, list) and all(isinstance(each, str) for each in given):
                return [each for each in given if each.strip()]
        return [each.strip() for each in text.split(",")]
    return text


def _whole_json(text: str) -> str:
    """fields={"amount": 1500} as one word with its quotes: a model does not write them the way a shell wants it."""
    out, at = "", 0
    for match in re.finditer(r"(?<=\s)\w+=(?=[{\[])", text):
        if match.start() < at:
            continue
        try:
            _value, end = json.JSONDecoder().raw_decode(text, match.end())
        except ValueError:
            continue
        if end == len(text) or text[end].isspace():
            out, at = out + text[at : match.start()] + shlex.quote(text[match.start() : end]), end
    return out + text[at:]


def _split(text: str) -> list[str]:
    text = _whole_json(text)
    try:
        return shlex.split(text)
    except ValueError:  # an apostrophe, as in message=Don't forget
        return shlex.split(re.sub(r"(?<=\w)'(?=\w)", r"\'", text))


def _as_written(value: str, text: str) -> bool:
    """Whether a text stands in the step just so, in any of the ways to quote it. Without quotes the line breaks, the spaces of a line and the quotes in it are gone."""
    ways = (value, value.replace("'", "'\"'\"'"), value.replace("'", "'\\''"), re.sub(r'(["\\$`])', r"\\\1", value))
    return any(each in text for each in ways)


def parse_step(text: str, registry: CapabilityRegistry) -> tuple[Capability, dict[str, Any]]:
    """`git.status path=~/work` as a capability and its checked arguments."""
    try:
        words = _split(text)
    except ValueError as exc:
        raise ArgValidationError(f"step {text!r}: {exc}") from exc
    if not words:
        raise ArgValidationError("a step may not be empty")
    try:
        capability = registry.get(words[0])
        if capability.steps_fn is not None:
            raise ArgValidationError("a plan may not contain a plan")
        if capability.alone:
            raise ArgValidationError(f"{capability.id} is not for plans. Call it by itself, one step at a time")
        given: list[str] = []
        for word in words[1:]:  # a model writes message=Go shopping, without quotes. What the yes is about is shown with them
            if word.endswith(":") and word[:-1] in capability.args and capability.args[word[:-1]].required and not any(each.startswith(f"{word[:-1]}=") for each in (*given, *words[1:])):
                given.append(f"{word[:-1]}=")  # when: 2027-01-10
                continue
            name = given[-1].partition("=")[0] if given else ""
            if given and given[-1] == f"{name}=" and "=" not in word:
                given[-1] += word
                continue
            if "=" not in word and name in capability.args and capability.args[name].type in ("str", "text", "list[str]"):
                given[-1] += f" {word}"
            else:
                given.append(word)
        args: dict[str, Any] = {}
        for word in given:
            name, equals, value = word.partition("=")
            if not equals or name not in capability.args:
                known = ", ".join(capability.args) or "none"
                raise ArgValidationError(f"{word!r} is not name=value with a known name (known: {known})")
            if name in args:
                raise ArgValidationError(f"argument {name!r} is given twice")
            args[name] = _typed(capability.args[name], name, value)
            spec = capability.args[name]
            if spec.type == "text" and not spec.as_json and ("\n" in text or capability.id.startswith("files.")) and not _as_written(value, text):
                raise ArgValidationError(f"{name} would not arrive as it is written. Put all of {name}=... in single quotes, or call {capability.id} by itself, without a plan")
        return capability, capability.validate(args)
    except CapabilityError as exc:
        raise ArgValidationError(f"step {text!r}: {exc}") from exc


def format_step(capability: Capability, args: dict[str, Any]) -> str:
    """The one way to write a step, leaving out arguments at their default."""
    words = [capability.id]
    for name, value in sorted(args.items()):
        if value == capability.args[name].default:
            continue
        text = (json.dumps(list(value), ensure_ascii=False) if any("," in each or each.startswith("[") for each in value) else ",".join(value)) if isinstance(value, (list, tuple)) else str(value).lower() if isinstance(value, bool) else str(value)
        words.append(shlex.quote(f"{name}={text}"))
    return " ".join(words)


def _what_happened(state: str, done: list[dict[str, Any]]) -> str:
    """Why a plan stopped, what was done by then and what was not."""
    finished = sum(item["status"] == "succeeded" for item in done)
    stopped = next((item for item in done if item["status"] not in ("succeeded", "not run")), None)
    left = [item["step"] for item in done if item["status"] == "not run"]
    text = f"stopped after {finished} of {len(done)} steps"
    text += f". {stopped['step']}: {stopped.get('error') or stopped['status']}" if stopped else f": {state}"
    return text + (f". Not run: {'; '.join(left)}" if left else "")


def plan_capability(registry: CapabilityRegistry, tasks: TaskManager) -> Capability:
    def steps(args: dict[str, Any], ctx: CapabilityContext) -> list[tuple[Capability, dict[str, Any]]]:
        parsed = [parse_step(text, registry) for text in args["steps"]]
        return [(capability, resolve_path_arguments(values, ctx.cwd, capability.path_args) if capability.paths else values) for capability, values in parsed]

    def normalize(args: dict[str, Any]) -> dict[str, Any]:
        if not args["steps"]:
            raise ArgValidationError("a plan needs at least one step")
        try:
            return {"steps": [format_step(*parse_step(text, registry)) for text in args["steps"]]}
        except ArgValidationError as exc:
            raise ArgValidationError(f"{exc}. No step of this plan ran") from exc

    def preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        shown: list[dict[str, Any]] = []
        for text, (capability, values) in zip(args["steps"], steps(args, ctx)):
            try:
                shown.append({"step": text.replace("\n", " ⏎ "), **capability.preview(values, ctx)})
            except CapabilityError as exc:
                if not any(facts.get("mutates") for facts in shown):
                    raise
                raise CapabilityError(f"step {len(shown) + 1}, {capability.id}: {exc}. Every step is looked at before the first one runs, so none can use what an earlier step only makes or moves. "
                                      "Nothing ran. Call plan.run with the steps before this one, and this one by itself afterwards") from exc
        # A line break within a step is shown as a sign: it could look like one more step.
        names = sorted({facts["confirm"] for facts in shown if facts.get("confirm")})
        return {
            "mutates": any(facts.get("mutates") for facts in shown),
            "effect": f"run {len(shown)} steps in order and stop at the first one that fails",
            "steps": shown,
            **({"confirm": " ".join(names)} if names else {}),
        }

    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        if ctx.actor == "model" and not ctx.approval_id:  # only a plan that changes nothing gets here without an approval
            raise CapabilityError("these steps only read, so no plan is needed: call the tools one by one")
        planned = steps(args, ctx)
        try:
            task = tasks.create_plan(
                {
                    "name": f"plan: {', '.join(capability.id for capability, _values in planned)}"[:200],
                    "steps": [{"capability_id": capability.id, "args": values} for capability, values in planned],
                },
                cwd=ctx.cwd,
            )
            if ctx.approval_id:
                tasks.approve_steps(task["id"], ctx.approval_id)
            task = tasks.run(task["id"], cancel_token=ctx.cancel_token, on_event=ctx.on_event)
            if task["state"] == "waiting_approval":
                task = tasks.cancel(task["id"])
        except TaskError as exc:
            raise CapabilityError(str(exc)) from exc
        done = []
        for text, step in zip(args["steps"], task["steps"]):
            facts = {"step": text, "status": "not run" if step["status"] == "pending" else step["status"]}
            facts.update({name: step[key] for name, key in (("error", "error"), ("output", "result")) if step.get(key)})
            done.append(facts)
        output = {"task": task["id"], "steps": done}
        if task["state"] != "succeeded":
            raise CapabilityError(_what_happened(task["state"], done), output)
        return output

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        """Each step was verified when it ran. This reads that back from the task and the audit log."""
        task = tasks.get(output["task"])
        records = [tasks.executor.audit.get(step["audit_id"]) for step in task["steps"] if step.get("audit_id")]
        checked = sum(bool(((record or {}).get("verification") or {}).get("passed")) for record in records)
        wanted = len(args["steps"])
        return VerificationResult(
            task["state"] == "succeeded" and checked == wanted, f"{checked} of {wanted} steps done and checked"
        )

    return Capability(
        id=PLAN_ID,
        description=(
            "Run several steps in order and stop at the first one that fails. Use this when the user asks for one thing and "
            "then another and any of them changes something: they approve the whole plan once."
        ),
        args={
            "steps": ArgSpec(
                "list[str]",
                "each step is a capability id, as shown in [brackets] in the other tools, then name=value for each argument",
                required=True,
                max_items=MAX_STEPS,
                lines=True,
            )
        },
        risk=frozenset({"read"}),  # what a plan really does is decided by its steps
        permission="run the listed steps",
        idempotency="depends on the steps",
        rollback="none for the plan as a whole; finished steps stay done",
        preview_fn=preview,
        run_fn=run,
        verify_fn=verify,
        normalize_fn=normalize,
        steps_fn=steps,
    )


# ---------------------------------------------------------------------------
# "ssh to staging, then status, then deploy abc1234"

_BETWEEN = re.compile(r"\s*[,;]\s*(?:and\s+)?(?:then\s+)?|\s+(?:and\s+)?then\s+|\s+and\s+|\s*&&\s*", re.IGNORECASE)
_CONNECT = re.compile(r"(?:ssh|connect|log\s?in)\s+(?:(?:in\s*)?to\s+)?(\S+)", re.IGNORECASE)
_SSH_TO = re.compile(r"ssh\s+(?:in\s*)?to\s+([A-Za-z0-9_.@-]+)", re.IGNORECASE)
_VERB = re.compile(r"\A(?:run|do|show|check)\s+", re.IGNORECASE)


def _parts(text: str) -> list[str]:
    """The pieces of a line. Long gaps are folded first: the pattern tried each of a thousand empty lines anew."""
    return _BETWEEN.split(re.sub(r"\s{2,}", " ", text.strip().rstrip(".")))


def parse_chain(text: str, registry: CapabilityRegistry, hosts: Iterable[str]) -> list[str] | None:
    """The steps in a typed line, or None when it is not made only of declared hosts and commands.

    The line has to start with a connection to a declared host, so ordinary sentences are never taken for a plan.
    """
    hosts = set(hosts)
    parts = [part.strip() for part in _parts(text) if part.strip()]
    host, steps = None, []
    for part in parts:
        connect = _CONNECT.fullmatch(part)
        if connect:
            host = connect[1].lower()
            if host not in hosts:
                return None
            continue
        step = host and (_step_on(host, part, registry) or _step_on(host, _VERB.sub("", part), registry))
        if not step:
            return None
        steps.append(step)
    return steps if host else None


def route_remote(text: str, registry: CapabilityRegistry, remote: RemoteConfig) -> RouteResult | None:
    """What "ssh to HOST, then ..." means when it can be read without a model. None: it is a question for the model."""
    steps = parse_chain(text, registry, remote.hosts)
    if steps and len(steps) == 1:
        capability, args = parse_step(steps[0], registry)
        return RouteResult("capability", capability.id, args)
    if steps:
        return RouteResult("capability", PLAN_ID, {"steps": steps})
    connect = _SSH_TO.fullmatch(_parts(text)[0])
    name = connect[1].lower() if connect else ""
    host, misplaced = _misplaced_step(text, registry) if steps is None else (name, "")
    if host in remote.hosts:
        usage = ", ".join(["status", *(command.usage for command in remote.hosts[host].commands.values())])
        can = f"On {host} Sakura can run: {usage}."
        if misplaced:
            return RouteResult("message", message=f"{misplaced} does not run on {host}, so nothing was done. {can}")
        return RouteResult("message", message=f"{can} For example: ssh to {host}, then status")
    if name and name not in remote.hosts:
        why = f"That file is ignored now: {remote.problem}. " if remote.problem else ""
        return RouteResult(
            "message",
            message=f"Sakura reaches only computers declared in {remote.path}, and {connect[1]} is not one of them. {why}"
            "An example to start from: sakura remote template",
        )
    return None


def _misplaced_step(text: str, registry: CapabilityRegistry) -> tuple[str, str]:
    """The host and the step, when a line that connects to a host goes on with something that runs elsewhere."""
    known, host = {capability.id for capability in registry.list()}, ""
    for part in map(str.strip, _parts(text)):
        connect, words = _CONNECT.fullmatch(part), _VERB.sub("", part).split()
        if connect:
            host = connect[1].lower()
        elif host and words and words[0] in known and not words[0].startswith(f"remote.{host}."):
            return host, words[0]
    return "", ""


def _step_on(host: str, text: str, registry: CapabilityRegistry) -> str | None:
    """`deploy abc1234`, `deploy ref=abc1234` or `remote.staging.deploy ref=abc1234`, on this host and nowhere else."""
    try:
        words = shlex.split(text)
    except ValueError:
        return None
    if not words:
        return None
    prefix = f"remote.{host}."
    for capability_id in (prefix + words[0].lower(), words[0] if words[0].startswith(prefix) else ""):
        try:
            names = list(registry.get(capability_id).args)
        except CapabilityError:
            continue
        values = words[1:]
        if len(names) == 1 and len(values) == 1 and not values[0].startswith(f"{names[0]}="):
            values = [f"{names[0]}={values[0]}"]
        try:
            return format_step(*parse_step(shlex.join([capability_id, *values]), registry))
        except ArgValidationError:
            return None
    return None
