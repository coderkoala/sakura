"""`sakura machine`."""

import sys
from datetime import datetime, timezone
from typing import Any

from .app import SakuraApp
from .capabilities import CapabilityError
from .cli_common import _add_json, _emit_json
from .focus_cli import _run
from .machine import certificate, network, network_lines, take_reading

NAMES = {"updates": "packages.updates", "clean": "tidy.leftovers", "keys": "system.keys", "timers": "programs.timers", "servers": "programs.servers"}
PARTS = {"network": "where a network problem is", "updates": "waiting updates and restarts", "clean": "what takes room and can go; deletes nothing", "keys": "age and end of SSH and GPG keys",
         "timers": "timers and containers", "servers": "programs you started that still listen on a port"}


def add_parser(sub: Any) -> None:
    machine = sub.add_parser("machine", help="this computer: what is wrong, what changed, when a disk is full")
    commands = machine.add_subparsers(dest="machine_command")
    for name, about in PARTS.items():
        _add_json(commands.add_parser(name, help=about))
    sp = commands.add_parser("container", help="one container: how it is, why it stopped, what its log complains about")
    sp.add_argument("name")
    sp.add_argument("--restart", action="store_true", help="restart it, after you said yes")
    _add_json(sp)
    _add_json(commands.add_parser("heat", help="how warm it got each day, and this week against the last"))
    sp = commands.add_parser("cert", help="when the certificate of a site ends; connects to that site")
    sp.add_argument("host")
    _add_json(sp)
    from .clearing import CACHES, TRASH
    sp = commands.add_parser("clear", help="empty the trash or one cache, after you said yes")
    sp.add_argument("what", choices=(TRASH, *CACHES))
    _add_json(sp)
    _add_json(machine)
    machine.set_defaults(func=_cmd_machine)


def _cmd_machine(app: SakuraApp, args: Any) -> int:
    if args.machine_command == "cert":
        try:
            found = certificate(args.host)
        except CapabilityError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        _emit_json(found) if args.json else print(f"The certificate of {found['host']} ends on {found['ends']}, in {found['days']} days.")
        return 0
    if args.machine_command == "heat":
        from .pictures import heat

        found = heat(app.db, datetime.now(timezone.utc))
        if args.json:
            _emit_json(found)
        else:
            print("\n".join(f"{day}  {value:g} C" for day, value in found["days"].items()) or "There are no readings yet. The jobs timer takes one every six hours.")
            if found["change"] is not None:
                print(f"This week is {abs(found['change']):g} degrees {'warmer' if found['change'] > 0 else 'cooler'} than the last." + (" Dust, a fan or a program that runs all the time?" if found["change"] >= 8 else ""))
        return 0
    if args.machine_command == "network":
        found = network(app.executor.context(), look=True)
        _emit_json(found) if args.json else print("\n".join(network_lines(found)))
        return 0
    if args.machine_command == "container":
        return _run(app, args, "programs.container_restart" if args.restart else "programs.container", {"name": args.name})
    if args.machine_command == "clear":
        return _run(app, args, "tidy.clear", {"what": args.what})
    if args.machine_command:
        return _run(app, args, NAMES[args.machine_command], {})
    code = _run(app, args, "system.board", {})
    take_reading(app.executor.context(), datetime.now(timezone.utc))
    return code
