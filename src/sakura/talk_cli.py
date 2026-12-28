"""`sakura talk` and `sakura listen`."""

from __future__ import annotations

import fcntl
import os
import re
import select
import shutil
import subprocess
import sys
import threading
import time
from contextlib import suppress
from difflib import SequenceMatcher
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .config import VOICE_CHOICES, ConfigError, load_config, write_setting
from .desk import switch
from .ears import Ears, EarsError, home, missing
from .hotkey import ask_kdialog_approval
from .talk import Talk, locked, tidy, words

SETTINGS = (*VOICE_CHOICES, "name")


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("talk", help="talk with Sakura: she listens until you say goodbye; --once for one question, as for a shortcut")
    sp.add_argument("--once", action="store_true", help="one question and its answer")
    sp.add_argument("--try", dest="tryout", action="store_true", help="read six sentences aloud and see what she hears: nothing is carried out or kept")
    group = sp.add_mutually_exclusive_group()
    group.add_argument("--aloud", action="store_true", help="answer with a voice this time")
    group.add_argument("--silent", action="store_true", help="answer in writing this time")
    sp.set_defaults(func=_cmd_talk)
    sp = sub.add_parser("listen", help="hands free: Sakura answers when you say \"Hey Sakura\". on, off, and set for the voice")
    sp.add_argument("what", nargs="?", choices=("status", "on", "off", "set", "run"), default="status", help="run is for its service")
    sp.add_argument("setting", nargs="?", choices=SETTINGS, help="for set: what to change")
    sp.add_argument("value", nargs="?", help="for set: the new value, as in: sakura listen set reply on")
    _add_json(sp)
    sp.set_defaults(func=_cmd_listen)


# ---------------------------------------------------------------------------
# where the conversation is shown


def _pop_up(title: str, text: str) -> None:
    if (binary := shutil.which("notify-send")) and text:
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run([binary, "--app-name=Sakura", "--transient", "--", title, text.replace("&", "&amp;").replace("<", "&lt;")[:600]], timeout=5, check=False)


def on_desktop(who: str, text: str) -> None:
    _pop_up({"you": "You said", "asks": "Sakura asks"}.get(who, "Sakura"), text)


def at_terminal(who: str, text: str) -> None:
    print({"you": f"\nYou: {text}", "asks": f"\n{text}\n"}.get(who, f"Sakura: {text}"), flush=True)


def _decide_on_desktop(payload: dict[str, Any], withdrawn: threading.Event) -> bool | str | None:
    def show(argv: list[str]) -> subprocess.CompletedProcess[str]:
        """The dialog closes when somebody says no."""
        with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as dialog:
            for _ in range(3000):  # ten minutes
                with suppress(subprocess.TimeoutExpired):
                    typed, _nothing = dialog.communicate(timeout=0.2)
                    return subprocess.CompletedProcess(argv, dialog.returncode, typed, "")
                if withdrawn.is_set():
                    break
            dialog.kill()
            dialog.communicate()
        return subprocess.CompletedProcess(argv, 1, "", "")

    return ask_kdialog_approval(payload, show) if shutil.which("kdialog") else False


def _typed(question: str, withdrawn: threading.Event) -> str:
    """One line from the keyboard, or nothing when somebody says no instead."""
    if not sys.stdin.isatty():
        return input(question)
    print(question, end="", flush=True)
    while not withdrawn.is_set():
        if select.select([sys.stdin], [], [], 0.2)[0]:
            return sys.stdin.readline()
    print()
    return ""


def _decide_at_terminal(payload: dict[str, Any], withdrawn: threading.Event) -> bool | str | None:
    """Typed, because this cannot be undone or reaches further than this computer. The request itself has just been printed."""
    wanted = (payload.get("preview") or {}).get("confirm")
    try:
        typed = _typed(f"This changes production. To approve, type {wanted}: " if wanted else "Approve exactly this? Type y or n: ", withdrawn).strip()
    except EOFError:
        return False
    if wanted:
        return typed if typed == wanted else False
    return typed.lower() in ("y", "yes")


# ---------------------------------------------------------------------------
# one microphone, one conversation


class Turn:
    """While `sakura talk` runs, the one that waits for its name keeps still."""

    def __init__(self) -> None:
        self.file: Any = None

    def take(self) -> bool:
        self.file = open(home() / "talk.lock", "w")  # noqa: SIM115  (held for as long as the conversation)
        try:
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            return False
        return True

    @staticmethod
    def taken() -> bool:
        turn = Turn()
        free = turn.take()
        if free:
            turn.file.close()
        return not free


def _say_error(exc: Exception, terminal: bool) -> int:
    print(f"error: {exc}", file=sys.stderr)
    if not terminal:
        _pop_up("Sakura cannot listen", str(exc))
    return 1


# Shown, and how it is written down when it was heard well.
SENTENCES = (("Remind me in twenty minutes to call home.", "remind me in 20 minutes to call home"), ("Set the volume to thirty percent.", "set the volume to 30 percent"), ("I spent four hundred and fifty rupees on lunch.", "i spent 450 rupees on lunch"),
             ("What do I have tomorrow?", "what do i have tomorrow"), ("Wake me up at seven in the morning.", "wake me up at 7 in the morning"), ("Yes, please.", "yes please"))
QUIET = -40.0  # decibels below full loudness; speech at a desk is around -25


def _missed(heard: str, wanted: str) -> int:
    """How many words of it did not arrive."""
    said = heard.lower().replace("%", " percent").replace("7:00", "7").replace("per cent", "percent")
    said = re.sub(r"\b(?:twenty|thirty|seven|four hundred and fifty)\b", lambda each: {"twenty": "20", "thirty": "30", "seven": "7"}.get(each[0], "450"), said)
    given = words(tidy(said)).split()
    return len(wanted.split()) - sum(block.size for block in SequenceMatcher(None, given, wanted.split(), autojunk=False).get_matching_blocks())


def _try(ears: Any) -> None:
    """Read aloud and see what arrives. Nothing goes to the conversation, to a tool or to a file."""
    print("Read each sentence aloud, as you would say it to somebody. Nothing is carried out and nothing is kept.")
    missed, levels, silent = 0, [], 0
    for number, (shown, wanted) in enumerate(SENTENCES, start=1):
        print(f"\n{number} of {len(SENTENCES)}. Say: {shown}", flush=True)
        parts, until = [], time.monotonic() + 15.0
        while (left := until - time.monotonic()) > 0 and (event := ears.next(left)) is not None:
            if event["event"] == "heard" and event["text"]:
                parts.append(event["text"])
                levels += [event["level"]] if event.get("level") is not None else []
                if not (gone := _missed(" ".join(parts), wanted)):
                    break
                until = min(until, time.monotonic() + 3.0)  # a pause within the sentence cuts it in two
        gone = _missed(" ".join(parts), wanted)
        silent += not parts
        missed += gone
        print(f"   I heard: {' '.join(parts) or 'nothing'}" + ("" if not parts else "   ✓" if not gone else f"   ({gone} of {len(wanted.split())} words are missing or different)"), flush=True)
    whole = sum(len(wanted.split()) for _shown, wanted in SENTENCES)
    print(f"\nI understood {whole - missed} of {whole} words.")
    if silent == len(SENTENCES):
        print("Nothing arrived at all. Look in the sound settings whether the right microphone is chosen and switched on.")
    elif levels and sorted(levels)[len(levels) // 2] < QUIET:
        print("Your voice arrives very quietly. Turn the microphone up in the sound settings, or go nearer.")
    elif missed * 10 > whole * 2:
        print("That is not enough to rely on. Try a headset, or a quieter room. What I repeat before a yes shows what I understood.")
    else:
        print("That is good enough to talk: sakura talk --aloud")


def _cmd_talk(app: SakuraApp, args: Any) -> int:
    terminal = sys.stdin.isatty() and sys.stdout.isatty()
    aloud = args.aloud or (app.config.voice_reply == "on" and not args.silent)
    turn = Turn()
    try:
        if problem := missing():
            raise EarsError(problem)
        if not turn.take():
            raise EarsError("there is a conversation already")
        with Ears(voice=app.config.voice_voice, speed=app.config.voice_speed) as ears:
            if args.tryout:
                _try(ears)
                return 0
            talk = _make(app, ears, aloud, terminal)
            if terminal:
                print("Sakura listens. " + ("Ask one thing." if args.once else 'Say "goodbye" or press Ctrl+C to end, "stop" to interrupt.'), flush=True)
            else:
                _pop_up("Sakura", "I am listening.")
            ears.ring()
            talk.converse(once=args.once, patience=12.0 if args.once else 120.0)
    except EOFError as exc:
        return _say_error(exc, terminal)
    except EarsError as exc:
        return _say_error(exc, terminal)
    except KeyboardInterrupt:
        print()
    return 0


def _make(app: SakuraApp, ears: Any, aloud: bool, terminal: bool, **more: Any) -> Talk:
    withdrawn, ask = threading.Event(), _decide_at_terminal if terminal else _decide_on_desktop
    talk = Talk(app, ears, withdrawn=withdrawn, aloud=aloud, name=app.config.voice_name, tell=at_terminal if terminal else on_desktop, decide=lambda payload: ask(payload, withdrawn), **more)
    talk.session.aloud = aloud
    os.chdir(os.path.expanduser("~"))  # somebody who speaks does not mean the folder of a terminal
    if app.config.gateway_preload_model and (preload := app.planner.preload(aloud)) is not None:
        talk._loads = preload if aloud else None
        threading.Thread(target=preload, daemon=True).start()
    return talk


def _run(app: SakuraApp) -> int:
    """The service. It ends when the microphone goes away, and systemd starts it again."""
    terminal = sys.stdout.isatty()
    try:
        with Ears(voice=app.config.voice_voice, speed=app.config.voice_speed) as ears:
            _make(app, ears, app.config.voice_reply == "on", terminal, is_locked=lambda: Turn.taken() or locked()).wait_to_be_called()
    except (EOFError, EarsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    return 0


def _is_on(app: SakuraApp) -> bool:
    return os.path.exists(os.path.join(app.paths.systemd_user_dir, "sakura-listen.service"))


def _status(app: SakuraApp) -> dict[str, Any]:
    return {"listens": _is_on(app), "missing": missing(), **{name: getattr(app.config, f"voice_{name}") for name in SETTINGS}}


def _cmd_listen(app: SakuraApp, args: Any) -> int:
    if args.what != "set" and args.setting:
        print("error: did you mean: sakura listen set ...", file=sys.stderr)
        return 2
    if args.what == "run":
        return _run(app)
    name = app.config.voice_name.capitalize()
    if args.what == "on":
        if problem := missing():
            return _say_error(EarsError(problem), True)
        if problem := switch(app, "listen", True):
            return _say_error(EarsError(problem), True)
        print(f'The microphone is on, also after the next login. Say "Hey {name}" and what you want. What you say without the name is dropped at once,\n'
              "nothing is recorded, and nothing leaves this computer. To end it: sakura listen off")
        return 0
    if args.what == "off":
        if problem := switch(app, "listen", False):
            return _say_error(EarsError(problem), True)
        print("The microphone is off.")
        return 0
    if args.what == "set":
        if not args.setting or not args.value:
            print("\n".join(["What to set, as in: sakura listen set reply on", *(f"- {each}: {', '.join(VOICE_CHOICES.get(each, ('one word, what she is called',)))}" for each in SETTINGS)]))
            return 0 if not args.setting else 2
        try:
            write_setting(app.config_file, "voice", args.setting, args.value.lower())
        except ConfigError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if _is_on(app) and (problem := switch(app, "listen", True)):  # it reads its settings when it starts
            return _say_error(EarsError(problem), True)
        app.config = load_config(app.config_file)
        print(f"{args.setting} is now {getattr(app.config, f'voice_{args.setting}')}." + (" To hear it: sakura say hello" if args.setting in ("voice", "speed") else ""))
        return 0
    now = _status(app)
    if args.json:
        _emit_json(now)
        return 0
    print("\n".join([
        f'The microphone is {"on: say “Hey " + name + "”" if now["listens"] else "off"}.',
        *([f"To talk, {now['missing']}."] if now["missing"] else [] if now["listens"] else ["To talk now: sakura talk. Hands free: sakura listen on"]),
        f"Answers are {'read out' if now['reply'] == 'on' else 'written, not read out. To hear them: sakura listen set reply on'}.",
        f"Reminders are {'read out' if now['reminders'] == 'on' else 'not read out. To hear them: sakura listen set reminders on'}.",
        f"The voice is {now['voice']}, speed {now['speed']}. Others: {', '.join(each for each in VOICE_CHOICES['voice'] if each != now['voice'])}.",
    ]))
    return 0
