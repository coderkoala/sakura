"""Commands on other computers that the owner declared by name, run over ssh.

Nothing else can run there. The host, the command, the shape of its arguments and how to check the result all come from
`remote.toml`, which only the user edits. Each command becomes a typed capability `remote.<host>.<command>`, so policy,
approval, audit, tasks and jobs treat it like any other.

ssh ends with the exit code of the remote command, or 255 when the connection failed, and a command may exit with 255
too. So the remote side prints a random marker before and after the command. No end marker means that nobody knows how
it ended, and Sakura says so.
"""

import hashlib
import json
import re
import secrets
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Sequence

from . import declared
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .declared import CONTROL, NAME, NAME_RULE, DeclarationError
from .fleet import evaluate_status, summary_of, verdict_of
from .fleet import lines as fleet_lines
from .policy import PATH_ARG_KEYS
from .privacy import redact_secrets
from .proc import run_process
from .verify import VerificationResult

ENVIRONMENTS = ("development", "staging", "production")
ARG_NAME = re.compile(r"[a-z][a-z0-9_]{0,23}")
SSH_TARGET = re.compile(r"(?:ssh://)?[A-Za-z0-9_][A-Za-z0-9_.@:%-]{0,252}")
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
# The word after one of these is a program in some language. An argument placed in it would become code.
CODE_FLAG = re.compile(r"-[A-Za-z]*c|-e|-E|-exec|--(?:command|eval|exec|execute)")
CODE_FLAG_WITH_TEXT = re.compile(r"--(?:command|eval|exec|execute)=.*")  # the same in one word
INTERPRETER = re.compile(r"(?:ba|da|z|k|c|tc|fi)?sh|python[\d.]*|perl[\d.]*|ruby[\d.]*|php[\d.]*|node|deno|bun|lua[\d.]*|g?awk|mawk|osascript|tclsh")
SHELL_WORDS = frozenset({"|", "||", "&", "&&", ";", "<", ">", ">>"})
KEEP_OUTPUT = 6000
KEEP_ERRORS = 2000
CHECK_EVERY_S = 3.0

# The user's own ~/.ssh/config still supplies addresses, keys and jump hosts. These override it: never ask, never
# accept an unknown host key, forward nothing and share no connection.
SSH_OPTIONS = {
    "BatchMode": "yes",
    "CanonicalizeHostname": "no",
    "ClearAllForwardings": "yes",
    "ConnectTimeout": "10",
    "ControlMaster": "no",
    "ControlPath": "none",
    "ForwardAgent": "no",
    "ForwardX11": "no",
    "LogLevel": "ERROR",
    "PermitLocalCommand": "no",
    "RemoteCommand": "none",
    "RequestTTY": "no",
    "ServerAliveCountMax": "4",
    "ServerAliveInterval": "15",
    "StrictHostKeyChecking": "yes",
    "UpdateHostKeys": "no",
}

TEMPLATE = """\
# Commands Sakura may run on other computers. Nothing outside this file can run there.
# Reopen Sakura after a change. `sakura remote list` shows what it understood, `sakura remote check` connects.

[hosts.staging]
ssh = "staging"              # a Host from ~/.ssh/config, or user@address. The key must work without a password.
environment = "staging"      # development, staging or production. Left out, it counts as production.

# Every host has `status` (load, memory, disk, failed services) without declaring it.

[hosts.staging.commands.version]
description = "Show the deployed version"
run = ["/srv/app/deploy.sh", "--current"]
changes = false              # only reads, so it runs without asking. Left out, it counts as changing something.

[hosts.staging.commands.deploy]
description = "Deploy {ref}"
run = ["/srv/app/deploy.sh", "{ref}"]             # one word each. There is no shell to interpret them.
check = ["/srv/app/deploy.sh", "--current"]       # run afterwards. This decides whether it worked.
expect = "{ref}.*"                                # a regular expression for one whole line of the check's output
timeout_s = 600
check_wait_s = 30                                 # keep checking this long before calling it failed

[hosts.staging.commands.deploy.args]
ref = "[0-9a-f]{7,40}"                            # every argument needs the exact shape it may have
"""


@dataclass(frozen=True)
class RemoteCommand:
    name: str
    run: tuple[str, ...]
    description: str
    changes: bool
    args: dict[str, str]
    check: tuple[str, ...]
    expect: str
    timeout_s: float
    check_wait_s: float

    @property
    def usage(self) -> str:
        """`deploy REF`"""
        return " ".join([self.name, *(name.upper() for name in self.args)])


@dataclass(frozen=True)
class RemoteHost:
    name: str
    ssh: str
    environment: str
    commands: dict[str, RemoteCommand]


@dataclass(frozen=True)
class RemoteConfig:
    path: Path
    hosts: dict[str, RemoteHost] = field(default_factory=dict)
    problem: str = ""  # why the file was ignored


# ---------------------------------------------------------------------------
# remote.toml


def load_remote(path: Path) -> RemoteConfig:
    """The declared hosts. A file with any mistake in it gives no hosts at all, and says why."""
    try:
        data = declared.read(path) or {}
        declared.only_keys(data, {"hosts"}, "the file")
        hosts = declared.table(data.get("hosts", {}), "hosts")
        return RemoteConfig(path, {name: _host(name, value) for name, value in hosts.items()})
    except DeclarationError as exc:
        return RemoteConfig(path, problem=str(exc))


def _host(name: str, value: Any) -> RemoteHost:
    where = f"host {name!r}"
    if not NAME.fullmatch(name):
        raise DeclarationError(f"{where}: {NAME_RULE}")
    table = declared.table(value, where)
    declared.only_keys(table, {"ssh", "environment", "commands"}, where)
    target = table.get("ssh", name)
    if not isinstance(target, str) or not SSH_TARGET.fullmatch(target):
        raise DeclarationError(f"{where}: ssh must be a Host from ~/.ssh/config or user@address")
    environment = table.get("environment", "production")
    if environment not in ENVIRONMENTS:
        raise DeclarationError(f"{where}: environment must be one of {', '.join(ENVIRONMENTS)}")
    commands = declared.table(table.get("commands", {}), f"{where}: commands")
    return RemoteHost(name, target, environment, {key: _command(name, key, item) for key, item in commands.items()})


def _command(host: str, name: str, value: Any) -> RemoteCommand:
    where = f"{host}.{name}"
    if not NAME.fullmatch(name):
        raise DeclarationError(f"command {where}: {NAME_RULE}")
    if name == "status":
        raise DeclarationError(f"command {where}: status is built in, choose another name")
    table = declared.table(value, where)
    declared.only_keys(table, {"args", "changes", "check", "check_wait_s", "description", "expect", "run", "timeout_s"}, where)
    changes = table.get("changes", True)
    if not isinstance(changes, bool):
        raise DeclarationError(f"{where}: changes must be true or false")

    patterns = declared.table(table.get("args", {}), f"{where}: args")
    for arg, pattern in patterns.items():
        if not ARG_NAME.fullmatch(arg):
            raise DeclarationError(f"{where}: argument {arg!r} must be lowercase letters, digits and underscores")
        if arg in PATH_ARG_KEYS:
            raise DeclarationError(f"{where}: argument {arg!r} would be taken for a path on this computer, rename it")
        if _matches_nothing(pattern, f"{where}: argument {arg!r}"):
            raise DeclarationError(f"{where}: argument {arg!r} may not be allowed to be empty")

    run = _words(table.get("run"), patterns, f"{where}: run")
    check = _words(table["check"], patterns, f"{where}: check") if "check" in table else ()
    if changes and not check:
        raise DeclarationError(f"{where}: a command that changes something needs check, a second command that shows it worked")
    expect = table.get("expect", "")
    if not isinstance(expect, str) or (expect and not check):
        raise DeclarationError(f"{where}: expect is text that the output of check must match")
    _known_placeholders(expect, patterns, f"{where}: expect")
    if expect and _matches_nothing(PLACEHOLDER.sub("x", expect), f"{where}: expect"):
        raise DeclarationError(f"{where}: expect matches an empty line, so it proves nothing")
    unused = sorted(set(patterns) - {arg for word in run for arg in PLACEHOLDER.findall(word)})
    if unused:
        raise DeclarationError(f"{where}: run does not use argument {', '.join(unused)}")

    description = table.get("description", f"Run {shlex.join(run)}")
    if not isinstance(description, str) or CONTROL.search(description):
        raise DeclarationError(f"{where}: description must be one line of text")
    _known_placeholders(description, patterns, f"{where}: description")
    return RemoteCommand(
        name=name,
        run=run,
        description=description[:200],
        changes=changes,
        args=dict(patterns),
        check=check,
        expect=expect,
        timeout_s=declared.seconds(table.get("timeout_s", 600 if changes else 60), 1, 3600, f"{where}: timeout_s"),
        check_wait_s=declared.seconds(table.get("check_wait_s", 0), 0, 600, f"{where}: check_wait_s"),
    )


def _matches_nothing(pattern: Any, where: str) -> bool:
    try:
        return re.fullmatch(pattern, "") is not None
    except (re.error, TypeError) as exc:
        raise DeclarationError(f"{where} must be a regular expression: {exc}") from exc


def _known_placeholders(text: str, patterns: dict[str, str], where: str) -> None:
    unknown = sorted(set(PLACEHOLDER.findall(text)) - set(patterns))
    if unknown:
        raise DeclarationError(f"{where} uses {{{unknown[0]}}}, which is not under args")


def _words(value: Any, patterns: dict[str, str], where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or not all(isinstance(word, str) and word for word in value):
        raise DeclarationError(f'{where} must be a list of words, for example ["systemctl", "restart", "app"]')
    previous, interpreter = "", False
    for word in value:
        if CONTROL.search(word):
            raise DeclarationError(f"{where} may not contain line breaks or control characters")
        if word in SHELL_WORDS or word.startswith("~"):
            raise DeclarationError(
                f"{where}: {word!r} means something only to a shell, and there is none. Commands start in the home folder "
                "of the login; for anything longer, put a script on the host"
            )
        _known_placeholders(word, patterns, where)
        if PLACEHOLDER.search(word):
            before = word[: PLACEHOLDER.search(word).start()]
            # `python3 -c{x}` reads it as code too. Which short flags do that is the interpreter's business, so none may have an argument attached.
            attached = CODE_FLAG_WITH_TEXT.fullmatch(before) or (interpreter and before.startswith("-") and not before.startswith("--"))
            if attached or CODE_FLAG.fullmatch(previous):
                raise DeclarationError(f"{where}: an argument after {before if attached else previous} would be run as code; pass it as a word of its own")
        interpreter = interpreter or bool(INTERPRETER.fullmatch(word.rsplit("/", 1)[-1]))
        previous = word
    if PLACEHOLDER.search(value[0]):
        raise DeclarationError(f"{where}: the program itself may not be an argument")
    return tuple(value)


def remote_lines(config: RemoteConfig) -> list[str]:
    """What is declared, for people."""
    if config.problem:
        return [f"error: {config.path} is ignored: {config.problem}"]
    if not config.hosts:
        return [f"No other computers are declared in {config.path}.", "An example to start from: sakura remote template"]
    lines = []
    for host in config.hosts.values():
        lines.append(f"{host.name}: {host.environment}, ssh {host.ssh}")
        rows = [("status", STATUS_TEXT, "only reads")]
        for command in host.commands.values():
            asks = "asks for the name" if host.environment == "production" else "asks first"
            text = PLACEHOLDER.sub(lambda match: match[1].upper(), command.description)
            rows.append((command.usage, text, asks if command.changes else "only reads"))
        widths = [max(len(row[i]) for row in rows) for i in range(2)]
        lines += [f"  {usage:<{widths[0]}}  {text:<{widths[1]}}  ({asks})" for usage, text, asks in rows]
    return lines


def remote_facts(config: RemoteConfig) -> dict[str, Any]:
    """What is declared, as data."""
    hosts = [
        {"name": host.name, "ssh": host.ssh, "environment": host.environment, "commands": [
            {**vars(command), "capability": f"remote.{host.name}.{command.name}"} for command in host.commands.values()
        ]}
        for host in config.hosts.values()
    ]
    return {"path": str(config.path), "problem": config.problem, "hosts": hosts}


# ---------------------------------------------------------------------------
# ssh


@dataclass
class RemoteRun:
    code: int | None  # None: it is not known how the command ended
    output: str
    errors: str
    started: bool  # the command began to run there
    problem: str = ""  # what went wrong with the connection, for the user


def _ssh(*words: str) -> list[str]:
    return ["ssh", *(f"-o{name}={value}" for name, value in SSH_OPTIONS.items()), *words]


def resolve_target(host: RemoteHost, ctx: CapabilityContext) -> dict[str, str]:
    """Where ssh would really connect, from the user's ssh config. This makes no connection."""
    res = run_process(_ssh("-G", "--", host.ssh), timeout_s=5.0, env=ctx.env, cancel_token=ctx.cancel_token)
    facts = dict(line.split(" ", 1) for line in res.stdout.splitlines() if " " in line)
    if res.returncode != 0 or not facts.get("hostname"):
        raise CapabilityError(f"ssh cannot use {host.ssh!r}: {(res.error or res.stderr).strip()[:300] or 'no answer'}")
    wanted = ("hostname", "user", "port", "proxyjump", "proxycommand", "hostkeyalias")
    return {name: facts[name] for name in wanted if facts.get(name) not in (None, "", "none")}


def describe_target(host: RemoteHost, target: dict[str, str]) -> str:
    via = f" through {target['proxyjump']}" if "proxyjump" in target else ""
    return f"{target.get('user', '?')}@{target['hostname']}:{target.get('port', '22')}{via} ({host.environment})"


def _explain_ssh(host: RemoteHost, stderr: str) -> str:
    """ssh's own words, turned into what to do about it."""
    text = stderr.strip()
    lower = text.lower()
    if "identification has changed" in lower:
        advice = "its host key has CHANGED. Find out why before connecting again"
    elif "host key verification failed" in lower or "host key is known" in lower:
        advice = f"its host key is not known yet. Connect once by hand, `ssh {host.ssh}`, and compare the fingerprint"
    elif "permission denied" in lower:
        advice = "the login was refused. The key must work without a password: try `ssh-add -l`"
    else:
        advice = "no connection"
    return f"{host.name}: {advice}" + (f" ({text.splitlines()[-1][:200]})" if text else "")


def run_remote(host: RemoteHost, command: Sequence[str], ctx: CapabilityContext, timeout_s: float) -> RemoteRun:
    """Run one command on a host. `command` is a list of words; the remote shell sees each of them quoted."""
    token = secrets.token_hex(8)
    begin, end = f"begin-{token}", f"end-{token}"
    script = f"printf '\\n%s\\n' {begin}; {shlex.join(command)}; printf '\\n%s\\n' \"{end} $?\""
    res = run_process(
        _ssh("--", host.ssh, f"sh -c {shlex.quote(script)}"),
        timeout_s=timeout_s,
        env=ctx.env,
        cancel_token=ctx.cancel_token,
        tail_chars=65536,  # the end marker comes last
    )
    _, started, body = res.stdout.partition(f"\n{begin}\n")
    body, _, after = body.partition(f"\n{end} ")
    code = int(after.split()[0]) if after.split() and after.split()[0].isdigit() else None
    run = RemoteRun(code, _tail(body, KEEP_OUTPUT), _tail(res.stderr, KEEP_ERRORS), bool(started))
    if code is None:
        if res.cancelled:
            run.problem = f"{host.name}: stopped"
        elif res.timed_out:
            run.problem = f"{host.name}: no answer after {timeout_s:g} s"
        elif res.error:
            run.problem = res.error
        elif started:
            run.problem = f"{host.name}: the connection was lost"
        else:
            run.problem = _explain_ssh(host, res.stderr)
        if started:
            run.problem += "; the command may still be running there"
    return run


def _tail(text: str, limit: int) -> str:
    """The end of a long output, without secrets."""
    text = redact_secrets(text.strip("\n"))[0]
    return text if len(text) <= limit else "...[earlier output left out]\n" + text[-limit:]


# ---------------------------------------------------------------------------
# capabilities


def remote_capabilities(config: RemoteConfig) -> Iterator[Capability]:
    for host in config.hosts.values():
        yield _status_capability(host)
        for command in host.commands.values():
            yield _command_capability(host, command)
    if config.hosts:
        yield _fleet_capability(config)


def _fill(text: str, args: dict[str, Any], quote: Any = str) -> str:
    return PLACEHOLDER.sub(lambda match: quote(args[match[1]]), text)


def _check_values(args: dict[str, Any]) -> dict[str, Any]:
    """Refused whatever the pattern in remote.toml allows."""
    for name, value in args.items():
        if not value.isprintable() or "\\" in value:  # some login shells read a backslash even inside quotes
            raise CapabilityError(f"argument {name!r} may not contain control characters or backslashes")
        if value.startswith("-"):
            raise CapabilityError(f"argument {name!r} may not start with a hyphen: the command would take it for an option")
        if ".." in value.split("/"):
            raise CapabilityError(f"argument {name!r} may not step out of its folder with ..")
    return args


def _command_capability(host: RemoteHost, command: RemoteCommand) -> Capability:
    def binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
        """An approval is void when the declaration or the real address changes."""
        try:
            target = resolve_target(host, ctx)
        except CapabilityError as exc:
            target = {"problem": str(exc)}
        facts = [host.ssh, host.environment, command.run, command.check, command.expect, command.timeout_s, target]
        return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()

    def preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        facts: dict[str, Any] = {
            "mutates": command.changes,
            "effect": f"{_fill(command.description, args)} on {host.name}",
            "argv": [_fill(word, args) for word in command.run],
            "on": describe_target(host, resolve_target(host, ctx)),
        }
        if command.check:
            facts["check"] = shlex.join(_fill(word, args) for word in command.check)
            if command.expect:
                facts["expect"] = _fill(command.expect, args, re.escape)
        if command.changes and host.environment == "production":
            facts["confirm"] = host.name
        return facts

    def check(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[bool, str]:
        """Whether the declared check passes, asking again until `check_wait_s` is over."""
        words = [_fill(word, args) for word in command.check]
        wanted = re.compile(_fill(command.expect, args, re.escape)) if command.expect else None
        deadline = time.monotonic() + command.check_wait_s
        while True:
            run = run_remote(host, words, ctx, 60.0)
            lines = [line.strip() for line in run.output.splitlines()]
            if run.code == 0 and (wanted is None or any(wanted.fullmatch(line) for line in lines)):
                return True, f"checked on {host.name}: {shlex.join(words)}"
            left = deadline - time.monotonic()
            if left <= 0 or ctx.cancel_token.event.wait(min(left, CHECK_EVERY_S)) or ctx.cancel_token.is_cancelled():
                break
        if run.problem:
            return False, f"the check could not run: {run.problem}"
        seen = next((line for line in reversed(lines) if line), "nothing")[:200]
        reason = f"it printed {seen!r}, not {wanted.pattern}" if run.code == 0 and wanted else f"exit code {run.code}, {seen!r}"
        return False, f"the check on {host.name} did not pass: {reason}"

    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        words = [_fill(word, args) for word in command.run]
        result = run_remote(host, words, ctx, command.timeout_s)
        output = {"host": host.name, "returncode": result.code, "output": result.output, "errors": result.errors}
        if result.problem:
            note = ""
            if result.started and command.check and not ctx.cancel_token.is_cancelled():
                passed, message = check(ctx, args)
                note = ". The check passes, so it may have worked" if passed else f". Now {message}"
            raise CapabilityError(result.problem + note, output)
        if result.code != 0:
            said = (result.errors or result.output).strip().splitlines()[-1:]
            raise CapabilityError(f"exit code {result.code} on {host.name}" + (f": {said[0][:300]}" if said else ""), output)
        return output

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        if command.check:
            passed, message = check(ctx, args)
            return VerificationResult(passed, message)
        return VerificationResult(output.get("returncode") == 0, f"ran to its end on {host.name}")

    return Capability(
        id=f"remote.{host.name}.{command.name}",
        description=f"On {host.name} ({host.environment}): {command.description}",
        args={
            name: ArgSpec("str", f"must match {pattern}", required=True, pattern=pattern)
            for name, pattern in command.args.items()
        },
        risk=frozenset({"modify", "external"} if command.changes else {"read"}),
        permission=f"run a declared command on {host.name}",
        idempotency="depends on the declared command" if command.changes else "read-only; safe to retry",
        rollback="not known to Sakura" if command.changes else "none needed (read-only)",
        preview_fn=preview,
        run_fn=run,
        verify_fn=verify,
        timeout_s=command.timeout_s,
        binding_fn=binding,
        normalize_fn=_check_values,
    )


STATUS_TEXT = "Show load, memory, disk and failed services"
# One request for everything, so that a look at a host is one login.
STATUS_SCRIPT = (
    "uname -n; uname -r; nproc; cat /proc/loadavg /proc/uptime; grep -E '^(MemTotal|MemAvailable):' /proc/meminfo; "
    "df -Pk / | tail -1; systemctl --failed --plain --no-legend --no-pager 2>/dev/null | head -20; echo --gpu; "
    "nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu --format=csv,noheader,nounits 2>/dev/null; "
    "for d in /sys/class/drm/card[0-9]*/device; do if [ -r $d/mem_info_vram_total ]; then "
    "echo amdgpu, $(cat $d/mem_info_vram_total), $(cat $d/mem_info_vram_used), $(cat $d/gpu_busy_percent 2>/dev/null || echo 0); fi; done; true"
)


def _gpus(lines: list[str]) -> list[dict[str, Any]]:
    """nvidia-smi counts in MiB, the amdgpu driver in bytes."""
    out = []
    for line in lines:
        name, *numbers = [each.strip() for each in line.rsplit(",", 3)]
        if len(numbers) != 3 or not all(each.isdigit() for each in numbers):
            continue  # a card without that number says [N/A]
        size = 1 if name == "amdgpu" else 1024 * 1024
        total, used, busy = (int(each) for each in numbers)
        out.append({"name": name, "total_bytes": total * size, "free_bytes": max(0, total - used) * size, "busy_percent": busy})
    return out


def _parse_status(text: str) -> dict[str, Any]:
    text, _, cards = text.partition("\n--gpu")
    lines = text.splitlines()
    load, uptime = lines[3].split(), lines[4].split()
    memory = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in lines[5:7]}
    disk = lines[7].split()
    return {
        "hostname": lines[0],
        "kernel": lines[1],
        "cpu_count": int(lines[2]),
        "load_average": [float(value) for value in load[:3]],
        "uptime_seconds": float(uptime[0]),
        "memory": {"total_bytes": memory["MemTotal"], "available_bytes": memory["MemAvailable"]},
        "disk": {"mount": "/", "total_bytes": int(disk[1]) * 1024, "free_bytes": int(disk[3]) * 1024},
        "failed_units": [line.split()[0] for line in lines[8:] if line.strip()],
        "gpus": _gpus(cards.splitlines()),
    }


def _status_output(host: RemoteHost, ctx: CapabilityContext) -> dict[str, Any]:
    result = run_remote(host, ["sh", "-c", STATUS_SCRIPT], ctx, 30.0)
    if result.problem:
        raise CapabilityError(result.problem)
    try:
        return {"host": host.name, **_parse_status(result.output)}
    except (IndexError, KeyError, ValueError) as exc:
        raise CapabilityError(f"{host.name} answered in an unexpected form (is it Linux?): {result.output[:200]!r}") from exc


def _fleet_capability(config: RemoteConfig) -> Capability:
    names = ", ".join(config.hosts)

    def preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        return {
            "mutates": False,
            "effect": f"read-only status report for {len(config.hosts)} computers: {names}",
            "on": "the declared remote computers; only their status, no files or secrets",
        }

    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        hosts: list[dict[str, Any]] = []
        for host in config.hosts.values():
            try:
                output = _status_output(host, ctx)
            except CapabilityError as exc:
                hosts.append({
                    "name": host.name, "environment": host.environment, "verdict": "unreachable",
                    "findings": [str(exc)], "facts": {},
                })
            else:
                hosts.append(evaluate_status(host.name, host.environment, output))
        summary = summary_of(hosts)
        return {"hosts": hosts, "summary": summary, "verdict": verdict_of(summary)}

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        hosts = output.get("hosts") or []
        answered = sum(item.get("verdict") != "unreachable" for item in hosts)
        return VerificationResult(
            bool(hosts) and answered == len(hosts),
            f"{answered} of {len(hosts)} computers answered with a read-only status",
        )

    return Capability(
        id="remote.fleet",
        description=f"Read-only status report for all declared remote computers ({len(config.hosts)}): load, memory, disk and failed services; no files or secrets",
        args={},
        risk=frozenset({"read"}),
        permission="read-only look at the declared remote computers",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=preview,
        run_fn=run,
        verify_fn=verify,
        answer_fn=lambda ctx, args, output: fleet_lines(output),
        timeout_s=30.0 * max(1, len(config.hosts)),
    )


def _status_capability(host: RemoteHost) -> Capability:
    def preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        return {
            "mutates": False,
            "effect": f"{STATUS_TEXT} on {host.name}",
            "on": describe_target(host, resolve_target(host, ctx)),
        }

    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        return _status_output(host, ctx)

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        memory, disk = output["memory"], output["disk"]
        sane = (
            0 < memory["available_bytes"] <= memory["total_bytes"]
            and 0 <= disk["free_bytes"] <= disk["total_bytes"]
            and output["cpu_count"] > 0
        )
        return VerificationResult(sane, f"{host.name} answered" if sane else f"{host.name} gave impossible numbers")

    return Capability(
        id=f"remote.{host.name}.status",
        description=f"On {host.name} ({host.environment}): {STATUS_TEXT}",
        args={},
        risk=frozenset({"read"}),
        permission=f"read-only look at {host.name}",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=preview,
        run_fn=run,
        verify_fn=verify,
        timeout_s=30.0,
    )
