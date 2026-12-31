"""Talking with Sakura: what counts as calling her, what is said aloud, how a yes is taken, and the conversation itself.

What is heard goes the same way as what is typed in the window (`HotkeySession`): the same policy, checks, approvals and audit log.
A spoken yes counts only for a change on this computer that can be undone, after every value of it was read out. Anything else is decided
on the screen, because a loudspeaker, a guest or a video can say yes too. What is heard without Sakura being called is dropped at once.
"""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import threading
import time
from collections import deque
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Iterator

from .later import Pattern
from . import alarm, asked, atdesk, each_day, filed, keys, music, own_voice, phrases, said, stopwatch, told, truth, working
from .capabilities import CapabilityError
from .away import planned, planned_acts
from .amend import its_reminders
from .amounts import ways as _ways
from .doing import _coming, _one_time, last_time_of, left_out, often
from .contacts import city_today
from .records import parse_day
from .jobs import JobError
from .focus import State
from .everyday import REMINDERS, bones, closest, finished, task
from .gateway_render import can_go_back, undoable
from .ears import EarsError
from .hotkey import HotkeySession, approval_text
from .ear import for_the_ear
from .instant import answer_now, find_match, is_looked_up
from .phonebox import _boards, board, board_of, list_meant
from .plans import PLAN_ID
from .proc import CancelToken
from .selfhealth import switch_timer_on, timer_is_off
from .system import local_timezone_name
from .urgent import call_first, danger
from .terminal import clean

GREETINGS = {"hey", "hi", "hei", "hello", "ok", "okay", "he", "a", "yo", "key", "say"}
STOP = Pattern(r"(?:please )?(?:stop(?: it| that| now| there| talking| speaking| please)?|stopping|stopped|(?:be |keep )?quiet|shut up|enough|that'?s enough|hush|silence|cancel(?: that| it)?|never ?mind)")
BYE = Pattern(r"(?:ok(?:ay)? )?(?:good ?bye|bye(?: bye)?|that'?s all|that is all|that will be all|stop listening|go to sleep|good ?night(?: sakura)?)(?: thanks?| thank you| for now)?")
YES = Pattern(r"(?:oh )?(?:yes|yeah|yep|yup|sure|ok|okay|correct|go ahead|do it|confirm|confirmed|please do|that'?s right)(?: (?:yes|please|sure|ok|okay|go ahead|do it|do that|that'?s right|correct|go for it|thank you|thanks))*")
NO = Pattern(r"(?:no|nope|nah|don'?t|do not|stop|cancel|never ?mind|wait|wrong|not now|hold on)\b.*")
AGAIN = Pattern(r"(?:(?:can|could) you )?(?:please )?(?:say (?:that|it) again|repeat(?: that| it)?|what did you say|pardon|come again)(?: please)?")
MORE = Pattern(r"(?:please )?(?:go on|carry on|read on|continue|the rest|read (?:me )?the rest|tell me more|and the rest)(?: please)?")
ASKED = Pattern(r"(?:and |so )?(?:who|whom|what|where|which|whose)\b.*\?$", re.IGNORECASE)  # "Who is it to?" is finished, although it ends like half a sentence
HANGS = Pattern(r"(?<!\b[b-z][ -])\b(?:to|the|a|an|and|or|my|of|because)$")  # but not "S-U-N-I-T-A"
FILLERS = Pattern(r"\b(?:um+|uh+|er+m*|hmm+)\b[,.]? ?", re.I)
ANSWER_WITHIN = 12.0
SAID_EARLY = 2.5  # after a yes that came too soon, nobody should sit in silence
# Said in just these words, these run at once, like a key on the keyboard: each is harmless, seen or heard right away, and taken back by saying the opposite.
AT_ONCE = ("player.control", "sound.set_volume", "sound.step", "sound.mute", "screen.set_brightness", "screen.set_theme", "screen.set_size", "screen.lock", "screen.shot", "camera.photo", "windows.arrange", "focus.quiet", "focus.loud", "power.stay")
OPEN = Pattern(r"(?:please )?(?:open|start|launch)(?: up)?(?: the)?(?: program| app)? (?P<program>[\w .+-]{2,40}?)(?: app| program)?(?: please)?")
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20,
           "twenty five": 25, "twenty-five": 25, "thirty": 30, "forty": 40, "forty five": 45, "forty-five": 45, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "half an": 0.5}
# While an alarm rings. Somebody who has just woken up does not say "stop the alarm", and calls nobody by name.
ALARM_OFF = Pattern(r"(?:ok(?:ay)? |please |alright |all right )?(?:(?:turn|switch|shut) (?:it|that|this|that thing)(?: alarm)? off|(?:turn|switch|shut) off(?: it| that)?|stop ringing|make it stop|off)(?: now)?(?: please)?")
ALARM_LATER = Pattern(r"(?:ok(?:ay)? |please )?(?:snooze(?: it| that)?(?: for)?(?: (?P<a>\w+)(?: more)? minutes?)?|(?:just |give me |only )?(?P<b>\w+)(?: more)? minutes?(?: more| longer)?|(?:again |wake me(?: up)?(?: again)? |ring(?: again)? )in (?P<c>\w+) minutes?|(?:let me sleep|not yet|later)(?: please)?)(?: please)?")
SNOOZED = 10  # minutes, like the first button of the pop-up
FAR = 14.0  # decibels: about five times as far away
LONG = {"half an hour": "30 minutes", "an hour and a half": "90 minutes", "one and a half hours": "90 minutes", "two hours": "120 minutes", "an hour": "60 minutes", "one hour": "60 minutes"}
LEVEL = Pattern(r"(?:please )?(?:(?:turn|set|put|change|bring) )?(?:(?:the|a|that) )?(?P<what>volume|sound|brightness|screen)(?: up| down)?(?: to| at)? (?P<n>\d{1,3}|[a-z]+(?:[ -]five)?)(?: per ?cent)?(?: please)?")
_A_BIT = r"(?: (?:a (?:little|bit|little bit)|slightly))?"
BRIGHTER = Pattern(rf"(?:please )?(?:(?:turn|bring) (?:(?:the |my )?(?:screen )?brightness (?:(?P<up>up)|down)|(?:(?P<up2>up)|down) (?:the |my )?(?:screen )?brightness)|make (?:the |my )?(?:screen|display|it){_A_BIT} (?:(?P<up3>brighter)|darker|dimmer)|dim (?:the |my )?(?:screen|display)){_A_BIT}(?: please)?")
TIMER = Pattern(r"(?:please )?(?:(?:set|start|make) )?(?:a |the )?(?:timer (?:for |of )?(?P<n>[\w -]+?)[ -](?P<u>minute|hour)s?|(?P<n2>[\w -]+?)[ -](?P<u2>minute|hour)s? timer)(?: please)?")
UNDO = Pattern(r"(?:(?:oh|no|oops|sorry|wait|actually) )*(?:please )?(?:undo|take back)(?: (?:that|it|this|the last (?:one|change|thing)|what you just did))?(?: please)?|(?:please )?take (?:that|it) back(?: please)?")
WRONG = Pattern(r"(?:oh )?(?:no|nope)(?: no)*(?: (?:that'?s|that is|it'?s) (?:wrong|not right|not it|not what i (?:said|meant)))?(?: sorry)?|(?:that'?s|that is) (?:wrong|not right|not what i (?:said|meant))|not that|wrong")
ONLY_THAT = Pattern(r"(?:no )?(?:only|just)(?= \w)(?: (?:the|this|that))?(?: next)?(?: (?:one|time))?|(?:only |just )?(?:the next (?:one|time)|this (?:one|time)|that (?:one|day)|once)(?: please)?|(?:only|just) (?:this|that) (?:one|time) please")
EVERY_TIME = Pattern(r"(?:every ?time|every (?:single )?(?:one|time)|all(?: of (?:them|it))?|all the times|everything|the whole (?:thing|series))(?: please)?")
DONE_AT_ONCE = {"reminder.set", "reminder.move", "reminder.cancel", "calendar.add_event", "calendar.move", "calendar.cancel", "time.later", "money.spent", "todo.board_add", "todo.board_done", "records.add", "records.log", "records.edit", "records.close", "wellbeing.add", "time.every", "time.not_every", "voice.set", "focus.start", "focus.stop", "contacts.edit"}  # without a yes before, so that a "no" after it takes it back
NOTHING = Pattern(r"(?:no|nope|nah|no thanks|no thank you|nothing|never ?mind|that'?s all|that is all|it'?s (?:fine|ok(?:ay)?|good))(?: sakura)?")
OFFERS = Pattern(r"(?i)\b(?:want me to|shall i|should i|would you like|do you want) [^?.!]*\?\s*$")
LEFT = Pattern(r"how (?:much time|long|many minutes) (?:is|are|do i have) (?:left|remaining)|how (?:much time|long|many minutes) (?:is|are|do i have) ?(?:left|remaining)?(?: (?:left|remaining))?(?: (?:on|for|of) (?:the|my) timer)")
ABOUT = Pattern(r"(?:what (?:can|could) you do(?: for me)?|what are you able to do|what do you do|help(?: me)?)")
CANNOT = Pattern(r"what (?:can(?:not|'t) you|can you not|are you not able to|are you unable to) do|what are your limits")
LIMITS = (
    "I do not send mail: I write it, and you press send. I do not pay, and I do not buy anything. "
    "I hear spoken English only, though I can say things in Nepali. For things from the internet you decide what I may look up. "
    "And whatever deletes or changes something important waits for your yes."
)
SLOWLY = Pattern(r"(?:(?:can|could) you )?(?:please )?(?:(?:say|repeat|read) (?:that|it)(?: again)?(?: a (?:bit|little))?|once more|again)(?: but)?(?: a (?:bit|little))? (?:slower|more slowly|slowly)(?: please)?")
WORN_OUT = Pattern(r"i(?:'m| am)(?: feeling)?(?: (?:so|very|really|a bit|a little|quite|just|pretty|too))* (?P<how>tired|exhausted|sleepy|worn out|stressed(?: out)?)(?: today| tonight| right now| now)?|i feel(?: (?:so|very|really|a bit|a little|quite))* (?P<how2>tired|exhausted|sleepy|worn out|stressed(?: out)?)(?: today| tonight)?")
SAD = Pattern(r"i(?:'m| am| feel| am feeling|'m feeling)(?: (?:so|very|really|a bit|a little|quite|just|pretty|kind of))* (?:sad|down|low|lonely|unhappy|miserable)(?: today| tonight| right now| now)?")
THAT_TIMER = Pattern(r"(?:please )?(?:cancel|stop|turn off|delete|end) the (?:(?P<name>.+?) (?:one|timer)|timer for the (?P<name2>.+?))(?: please)?")
THANKS = Pattern(r"(?:ok(?:ay)? |great |perfect |good )?(?:thanks|thank you)(?: (?:very much|so much|a lot))?")
WHO = Pattern(r"who are you|what are you|what is your name|what's your name|are you there|how are you(?: doing)?(?: today)?")
MORNING = Pattern(r"good morning")
ABILITIES = (
    "I keep your calendar, reminders, alarms, lists, expenses, contacts and notes, and undo what went wrong. "
    "I open programs, switch windows, set volume, music, Wi-Fi and do not disturb, and find, unpack and tidy files. "
    "Just say it, such as: remind me in ten minutes to call home."
)
JUST_NOW = timedelta(minutes=10)
LITTLE = 25  # words that are said at once and do not wait for a "go on"
MOST_WORDS = 50  # said in one go; the rest is on the screen, and "go on" reads it
MOST_TO_APPROVE = 60
MOST_OF_A_LETTER = 200  # a mail is read out before the yes, however it ends: that is how somebody checks it who does not look at the screen
MOST_LINES = 3
MOST_IN_A_ROW = 15  # short things of a list, such as what to buy
MOST_WHEN_IT_FAILS = 25
MODEL_STARTS_WITHIN = 180.0  # seconds; a large model is read from the disk first
STILL_WORKS = "Timers, reminders, lists and other plain requests still work. The reason is on the screen."
WITHOUT_A_MODEL = {
    "model_unavailable": f"The language model is not running, and I could not start it. {STILL_WORKS}",
    "model_verification_failed": f"The language model is not installed, or its files are not as they should be. {STILL_WORKS}",
}


def _reworded(text: str) -> str:
    """Another wording of something that is understood at once. As it was said when there is none."""
    figures = said.in_figures(text)
    plain = said.in_other_words(figures)
    if datetime.now().hour >= 12:  # noon is over: the next one is meant
        plain = re.sub(r"^((?:please )?remind me) at noon (?=to |that |about )", r"\1 tomorrow at noon ", plain, flags=re.I)
    return text if plain == figures else plain


def _as_one(text: str) -> str:
    """ "Good night" is also heard as "goodnight"."""
    return words(text).replace(" ", "")


def words(text: str) -> str:
    """Lower case, without punctuation: for comparing."""
    return " ".join(re.sub(r"[^\w' ]+", " ", text.lower().replace("’", "'")).split())


# Slips of the recogniser that can only mean one thing. Whatever could mean two is left for the model, which asks.
_PETG = r"(?:pet[ -]?g|p\.? ?e\.? ?t\.? ?g\b\.?|peck|pec|petk|pet|pick|pig)\b(?! (?:food|shop|store|toys?|sitter|insurance))"  # how PETG arrives. PLA, TPU and ABS are heard well
_HUE = r"(?:(?:black|white|gr[ae]y|red|blue|green|yellow|orange|clear|transparent|silver|purple|pink|brown) )"
SLIPS = tuple((Pattern(pattern, re.I), right) for pattern, right in (
    (rf"\b((?:spools?|rolls?|kilos?|kilograms?|kg|grams?|g) of (?:the |my )?{_HUE}?){_PETG}", r"\1PETG"),
    (rf"\b(how much {_HUE}?){_PETG}(?= (?:is (?:still )?left|do i (?:still )?have|have i got)\b)", r"\1PETG"),
    (r"\b(temperature (?:does|for|did i use for) (?:the )?)(?:pet[ -]?g|peck|pec|petk)\b", r"\1PETG"),
    (r"\bto morrow\b", "tomorrow"),
    (r"(?<!day )\bto day(?=[?.!]*$)", "today"),
    (r"^say it's (?:slower|lower)(?=[.!]?$)", "Say it slower"),
    (r"^how long\? until\b", "How long until"),
    (r"(?:, ?|(?<= )|^)(?:let'?s say|let us say|shall we say|you know), ?", " "),  # "for, let's say, ten minutes"; not "let's say ten"
    (r"^((?:please |so |ok(?:ay)?,? )?(?:can|could|would|will) you)(?:,| (?:um+|uh+)\b,?)+", r"\1"),
    (r"^(?:it|is|it's) spent (?=\d|[a-z]+ (?:hundred|thousand|rupees)\b)", "I spent "),
    (r"\b([1-9])00 and ([1-9]\d?)(?= rupees\b)", lambda each: str(int(each[1]) * 100 + int(each[2]))),  # "400 and 60 rupees", for one sum
    (r"^(?:search|said|sat|sent|such|seth)(?= (?:(?:a|the|that) )?(?:volume to|brightness to|timer for|alarm for)\b)", "Set"),
    (r"\b(?:crown|chrome|kron|cron) (?=(?:line|job|tab)s?\b)", "cron "),
    (r"^(?:lark|look|log|block|knock)(?= (?:the |my |your )?(?:screen|skin)\b)", "Lock"),
    (r"^(Lock (?:the |my )?)(?:your )?skin\b", r"\1screen"),
))


ON_OFF = Pattern(r"(?:turn|switch) (?:it|that)(?: back)? (?P<way>on|off)(?: again| now)?(?: please)?")  # right after do not disturb, or after "mute"
# When the computer is about to go off, these keep it on. "Be quiet" does not.
CALL_OFF = Pattern(r"(?:(?:oh|no|wait|please|sorry|actually) )*(?:no|wait|hold on|abort|don'?t|do not|(?:don'?t|do not) (?:do (?:it|that)|restart|shut (?:it )?down|turn (?:it )?off)|stop(?: it| that| now)?|(?:cancel|stop|abort)(?: (?:that|it|the (?:shut ?down|restart|reboot)))?|never ?mind|(?:leave|keep) (?:it|the computer) on|stay on)(?: please| now| again)?")
PLAY = Pattern(r"(?:(?:and|now|then|and now|and then) )?play (?:me )?(?P<what>(?!(?:it|this|that|them|these|those|one|again)\b|(?:the |a |my )?(?:next|previous|last|video|film|movie|game)\b).+)")
SOON_OFF = timedelta(minutes=3)
SCRAPS = 8.0  # decibels below the voice of who speaks with her: over music that is what is left of a song
CUT_NAME = Pattern(r"(?:hey )?\w?(?P<end>[a-z]{3}),\s+(?=\w)", re.I)
A_LITTLE = Pattern(r"(?<=\w) (?:just )?a (?:little|bit|tad)(?: bit)?(?: more)?(?=[.!?]*$)|(?<=it )a (?:little|bit) (?=louder|quieter)|^a (?:little|bit) (?=louder|quieter)", re.I)  # one step is a little
ASKS_NICELY = Pattern(r"^(?:so |ok(?:ay)?,? )?(?:can|could|would|will) you (?:please |just |quickly )*(?=\w)", re.I)  # "can you lock the screen" wants it locked


# "Six thirty" arrives as 6.30. It is a clock after these words or before those, and not where money or amounts are spoken of.
DOTTED = Pattern(r"(?:(?<=\bat )|(?<=\bfor )|(?<=\bfrom )|(?<=\bto )|(?<=\buntil )|(?<=\btill )|(?<=\bbefore )|(?<=\bafter )|(?<=\baround )|(?<=\bmake it ))([01]?\d|2[0-3])\.([0-5]\d)(?!\d|\.\d)|\b([01]?\d|2[0-3])\.([0-5]\d)(?= ?(?:[ap]\.?m\b|tomorrow|today|tonight|in the (?:morning|afternoon|evening)|o'clock))", re.I)
AMOUNTS = Pattern(r"[$€£%]|\b(?:percent|per cent|dollars?|euros?|pounds?|rupees|rs|npr|kilos?|kilograms?|kg|kilomet\w+|km|miles?|met(?:er|re)s?|lit(?:er|re)s?|degrees?|million|billion|spent|paid|pay|costs?|price|owes?|lent|divided|times|plus|minus|multipl\w+|convert|version|gigabytes?|average)\b", re.I)


# "Twelve hundred" arrives as $1,200, "twenty five thousand" as $25,000 and "three fifty" as $3.50, with and without the word dollars. $300 is mostly meant so.
ROUND = Pattern(r" ?\$ ?(?:(?P<much>[1-9]\d{0,2}(?:,\d{3})*,?\d00)|(?P<n>[1-9])\.(?P<m>[1-9][05]))\b(?![,.]\d)")
# "Stop." alone and short is often misheard. Only while she speaks or thinks, when nothing else can be meant.
LIKE_STOP = Pattern(r"(?:start|start then|start it|sta?p+(?:e[nd]|ing)?|stopen|stop then|stop him|stopped|top it|stob)")


def in_rupees(text: str) -> tuple[str, str]:
    """The text with its amounts as rupees, and what else could have been said. Both as they were when no amount is in doubt."""
    said = ""

    def plain(match: re.Match[str]) -> str:
        nonlocal said
        if match["much"]:
            amount = match["much"].replace(",", "")
            if int(amount) < 1000:
                return match[0]
            said = said or "dollars"
            return f" {amount}"
        said = f"{match['n']}.{match['m']} dollars"
        return f" {match['n']}{match['m']}"

    return ROUND.sub(plain, text), said


_SMALL = r"(?:i|i'm|i've|is|are|was|do|does|did|can|could|would|will|what|what's|when|where|who|how|the|a|an|my|to|in|on|at|for|put|add|set|remind me|we|it|it's|there|that|this|of|with)"
AGAIN_AND_AGAIN = Pattern(rf"\b({_SMALL}(?: [a-z']+){{0,3}}?)(?:,? \1\b)+", re.I)  # "I need to, I need to", "the the". Not "had had", nor the digits of a telephone number
DOUBLED = Pattern(r"(?:that|it|is|do|on)", re.I)  # "the one that that shop sells", "what it is is"
_COUNT = r"(?:\d[\d:]*|(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty)(?:[ -](?:one|two|three|four|five|six|seven|eight|nine|fifteen|thirty|forty|forty[ -]five))?)"
_UNIT = r"(?: ?[ap]\.?m\b\.?| o'?clock| minutes?| hours?| days?)"
_NO = r",? (?:(?:oh |uh )?no,?(?: wait,?| sorry,?| make (?:that|it)| i mean,?)?|sorry,?(?: i mean,?)?|i mean,?|make that|or rather) "
CORRECTED = Pattern(rf"\b(?P<old>{_COUNT})(?P<unit>{_UNIT})?{_NO}(?P<new>{_COUNT})(?P<unit2>{_UNIT})?(?![\w:])(?! (?:hundred|thousand|lakh))", re.I)
OTHER_DAY = Pattern(rf"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day{_NO}(?=(?:on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day\b)", re.I)
LEAD = Pattern(r"^(?:(?:hey|well|so|okay|ok|right|alright|now|yeah),? )+(?=(?:what|when|where|who|how|is|are|do|did|can|could|remind|put|add|set|wake|delete|cancel|turn|note|show|tell|i need|i spent|i paid)\b)", re.I)


def as_meant(text: str) -> str:
    """What somebody says who stumbles or corrects themselves: "set a timer for ten, no, fifteen minutes"."""
    text = LEAD.sub("", text)
    text = AGAIN_AND_AGAIN.sub(lambda each: each[0] if DOUBLED.fullmatch(each[1]) and "," not in each[0] else each[1], text)
    text = CORRECTED.sub(lambda each: f"{each['new']}{each['unit2'] or each['unit'] or ''}", text)
    text = OTHER_DAY.sub("", text)
    text = re.sub(r"\b(at|for|about|in) (?:like|around like) (?=\d|(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|half)\b)", r"\1 ", text, flags=re.I)
    text = re.sub(r"\b(can you|could you|would you) (?:like|just|maybe),? ", r"\1 ", text, flags=re.I)
    return re.sub(rf"\b({_COUNT})[ -]ish\b", r"\1", text, flags=re.I)


def tidy(text: str) -> str:
    """What the recogniser wrote, as somebody would have typed it."""
    text = text.replace("’", "'")
    if re.search(r"\b(?:paid|pay|spent|costs?|lent|borrowed|owes?|bought|bill)\b", text, re.I):
        text = re.sub(r"<unk>(?=\d)", " … ", text)  # a part of a sum was not heard, and "300" may have been 2,300: nothing is noted without asking
    text = re.sub(r"^" + FILLERS.pattern, "", text, flags=re.I)
    for slip, right in SLIPS:
        text = slip.sub(right, text)
    text = re.sub(r"\b(\d{1,2}(?::\d\d)?) um\b", r"\1 am", text)  # "seven am", heard as "7 um"
    text = re.sub(r"\bto-(?=(?:morrow|day|night)\b)", "to", text, flags=re.I)
    if not AMOUNTS.search(text):
        text = DOTTED.sub(lambda each: f"{each[1] or each[3]}:{each[2] or each[4]}", text)
    text = re.sub(r"(?<=[^\W\d_])(?=[$€£]\d)", " ", text)  # "What's$200"
    return as_meant(" ".join(FILLERS.sub("", text.replace("<unk>", " ")).split()))


def _is_name(word: str, name: str, greeted: bool) -> bool:
    if word == name:
        return True
    if bones(word) != bones(name) or word[:1] != name[:1] or "cc" in word or "ck" in word or word[-1] not in "aeiou" + name[-1]:  # soccer, sucker, Sarkar
        return False
    alike = SequenceMatcher(None, word, name).ratio()
    return alike >= 0.5 if greeted else alike >= 0.6 and word[-1:] == name[-1:]


# "Hey", as it arrives over music. After these the name has to be heard well, and "a sakura" is a tree.
LIKE_HEY = frozenset("pay hay ay ey eh a k p hang hand ping hel hell".split())
RUN_TOGETHER = Pattern(r"(?:hey|hei|hay|ae|ai|he|a|ten|in)(?=s)")  # "Aesakura, next song"


def _over_music(plain: list[str], name: str) -> int:
    """How many words are the call, when "Hey Sakura" was not heard well."""
    if len(plain) > 2 and plain[0] in LIKE_HEY and _is_name(plain[1], name, False) and not (plain[0] == "a" and plain[1] == name):
        return 2
    return 1 if len(plain) > 1 and name[0] == "s" and plain[0] != "a" + name and _is_name(RUN_TOGETHER.sub("", plain[0], count=1), name, False) else 0


NAME_OVER_MUSIC = Pattern(r"(?!insecure)\w{0,4}?s[aeiou]{1,2}[kc]h?[aeiou]{1,2}r[aeiou]{0,2}(?:th|t|h)?")  # also "Hey secureth"
NO_CALL = frozenset("the this that is are was were be been very more most not to so and or of your my his her our their for with it you we they feel keep make less".split())


def called_over_music(text: str) -> str | None:
    """Like `called`, for what is left of "Hey Sakura" while music plays: "Heng Sakura", "Hang secure", "Ninsecura". Only for the name she came with."""
    parts = tidy(text).split()
    if len(parts) > 1 and re.fullmatch(r"\w{0,3}s[aeiou]", words(parts[0])) and NAME_OVER_MUSIC.fullmatch(words(parts[0]) + words(parts[1])):
        parts[:2] = ["".join(parts[:2])]  # "Asa Cura"
    plain = [words(each) for each in parts]
    for at in (0, 1):
        if len(plain) > at and NAME_OVER_MUSIC.fullmatch(plain[at]) and (at == 0 or len(plain[0]) <= 5 and plain[0] not in NO_CALL) and not (at == 0 and plain[0] == "secure" and not parts[0].endswith((",", "."))):
            rest = " ".join(parts[at + 1 :]).lstrip(",.!?- ")
            return rest[:1].upper() + rest[1:]
    return None


def called(text: str, name: str = "sakura") -> str | None:
    """What was asked after "Sakura" or "Hey Sakura": nothing when she was only called, None when she was not."""
    parts = tidy(text).split()
    plain = [words(each) for each in parts]
    greeted = len(plain) > 1 and plain[0] in GREETINGS
    at = 1 if greeted else 0
    for width in (1, 2):  # "Sau Cora" is her too
        if len(plain) < at + width or not _is_name("".join(plain[at : at + width]), name, greeted) or width == 2 and len(plain[at]) > 4:
            continue
        rest = " ".join(parts[at + width :]).lstrip(",.!?- ")
        return rest[:1].upper() + rest[1:]
    if at := _over_music(plain, name):
        rest = " ".join(parts[at:]).lstrip(",.!?- ")
        return rest[:1].upper() + rest[1:]
    for at in range(len(plain) - 1, 1, -1):  # over a television: "It was really something. Hey Sakura, what is due today?"
        if plain[at - 1] in ("hey", "hei", "hi", "hello", "ok", "okay") and _is_name(plain[at], name, False):
            rest = " ".join(parts[at + 1 :]).lstrip(",.!?- ")
            return rest[:1].upper() + rest[1:]
    if len(plain) > 1 and plain[-1] == name and parts[-2].endswith(","):  # "What is due today, Sakura?"
        return " ".join(parts[:-1]).rstrip(",")
    return None


def level(text: str) -> tuple[str, dict[str, Any]] | None:
    """The new volume or brightness of "turn the volume down to thirty percent"."""
    match = LEVEL.fullmatch(words(text))
    if match is None:
        return None
    percent = int(match["n"]) if match["n"].isdigit() else NUMBERS.get(match["n"])
    if not isinstance(percent, int) or not 0 <= percent <= 100:
        return None
    return ("screen.set_brightness" if match["what"] in ("brightness", "screen") else "sound.set_volume"), {"percent": percent}


FOR_WHAT = Pattern(r"(?P<rest>.*\b(?:minute|hour)s?(?: timer)?) for (?:the |my )?(?P<name>[a-z][\w'-]*(?: [\w'-]+)?)")  # "... for the dal"
NAMED = Pattern(r"(?P<lead>(?:please )?(?:set|start|make) (?:a |an |the )?)(?P<name>(?!an?\b|the\b|my\b|new\b|another\b|second\b|timer\b|kitchen\b)[a-z][\w'-]*) (?P<rest>timer (?:for|of) .+)")  # "set a rice timer for ten minutes"
ANOTHER = Pattern(r"^(?:and |also |then )*(?:(?:set|start|make) )?(?:another|a second|one more|one)(?: (?:one|timer))?(?= for )")
STILL = Pattern(r"how (?:long|much|many)\b.*\b(?:still|left|more|longer|remaining|need|needs|to go)\b.*")


def _is_or_are(thing: str) -> str:
    return "are" if re.search(r"[^s]s$", thing) else "is"


def named_timer(text: str, again: bool = False) -> tuple[int, str] | None:
    """The minutes and what they are for: "set a timer for ten minutes for the rice". `again`: "another one for ten minutes", right after a timer."""
    plain, name = re.sub(r" please$| for me(?: please)?$", "", words(text)), ""
    if again or "timer" in plain:
        plain = ANOTHER.sub("set a timer", plain)
    if match := re.fullmatch(r"(?P<lead>(?:please )?(?:set |start |make )?(?:a |the )?timer for )(?:the |my )?(?P<name>[a-z][\w'-]*(?: [a-z][\w'-]*)?),? (?:for |of )?(?P<long>(?:[\w-]+ ){1,3}(?:minute|hour)s?)", plain):
        if said.number(match["name"]) is None and timer(f"timer for {match['long']}") and said.number(match["name"].split()[0]) is None:
            return timer(f"timer for {match['long']}"), re.sub(r" (?:for|of)$", "", match["name"])  # type: ignore[return-value]
    if match := NAMED.fullmatch(plain):
        plain, name = f"{match['lead']}{match['rest']}", match["name"]
    elif match := FOR_WHAT.fullmatch(plain):
        plain, name = match["rest"], match["name"]
    minutes = timer(plain)
    return None if minutes is None or name in NUMBERS else (minutes, name)


OTHER_TIME = Pattern(r"(?:(?:no|wait|sorry|actually|oh|i meant) )*(?:(?:make|change|set) (?:it|that|the timer)(?: to| for)? )?(?P<n>[\w -]+?)(?: (?P<u>minute|hour)s?)?(?: instead)?(?: please)?")


MORE_TIME = Pattern(r"(?:please )?(?:add|give (?:it|me)|make it) (?:another )?(?P<n>[\w -]+?) (?:more )?(?P<u>minute|hour)s?(?: (?:more|longer|extra))?(?: (?:to|on|for) (?:the|my) timer)?(?: please)?|(?P<n2>[\w-]+(?: [\w-]+)?) more (?P<u2>minute|hour)s?(?: please)?|another (?P<n3>[\w -]+?) (?P<u3>minute|hour)s?(?: please)?")
MORE_FOR = Pattern(r"(?:please )?(?:add|give) (?P<long>(?:[\w-]+ ){1,3}?(?:minute|hour)s?)(?: more)? (?:to|on|for) (?:the|my) (?P<name>[a-z][\w'-]*(?: [\w'-]+)?) timer(?: please)?")
HOW_LONG_ON = Pattern(r"how (?:long|much time) (?:is |are |is it |is there )?(?:on|for) (?:the |my )?[\w' -]+?(?: timer)?")
TIMER_WAITS = Pattern(r"(?:please )?(?:pause|hold|halt) (?:the |my )?(?:(?P<name>[\w-]+(?: [\w-]+)?) )?timer(?: for (?:the |my )?(?P<name2>[\w-]+))?(?: for now| now| please)*")
TIMER_GOES_ON = Pattern(r"(?:please )?(?:(?:resume|continue|unpause|restart) (?:the |my )?(?:(?P<name>[\w-]+(?: [\w-]+)?) )?timer(?: again| now| please)*|start (?:the |my )?(?:(?P<name2>[\w-]+(?: [\w-]+)?) )?timer again(?: please)?|let (?:the|my) (?:(?P<name3>[\w-]+) )?timer (?:go on|run)(?: again)?)")
TO_DO_LIST = {"to do", "to-do", "todo", "task", "tasks"}
TIMER_OFF = Pattern(r"(?:please )?(?:stop|cancel|end|turn off|switch off|delete) (?:the|my) timer(?: please)?")


def more_time(text: str) -> int | None:
    """The minutes in "add five minutes" and "five more minutes". "Make it five minutes" is another time and none on top."""
    plain = words(text)
    match = MORE_TIME.fullmatch(plain)
    if match is None or plain.removeprefix("please ").startswith("make it") and not re.search(r"\b(?:more|longer|extra)\b", plain):
        return None
    return timer(f"timer for {match['n'] or match['n2'] or match['n3']} {match['u'] or match['u2'] or match['u3']}s")


def other_timer(text: str) -> int | None:
    """"Actually, make that fifteen", when a timer was set just now."""
    plain = words(text)
    match = OTHER_TIME.fullmatch(plain)
    if match is None or not (match["u"] or re.search(r"\b(?:make|change|set|meant|instead)\b", plain)):
        return None
    return timer(f"timer for {match['n']} {match['u'] or 'minutes'}")


def timer(text: str) -> int | None:
    """The minutes of "set a timer for ten minutes"."""
    match = TIMER.fullmatch(words(text))
    if match is None:
        return None
    said, unit = match["n"] or match["n2"], match["u"] or match["u2"]
    number = float(said) if re.fullmatch(r"\d{1,3}", said) else NUMBERS.get(said)
    minutes = int(number * (60 if unit == "hour" else 1)) if number else 0
    return minutes if 1 <= minutes <= 24 * 60 else None


def _told(moment: str) -> str:
    at = datetime.fromisoformat(moment).astimezone()
    days = (at.date() - datetime.now().astimezone().date()).days
    return f"{'today' if days == 0 else 'tomorrow' if days == 1 else f'on {at:%A %-d %B}'} at {at:%-I:%M %p}".replace(":00 ", " ")


# "No, at ten" and "yes, but on Friday": not this, but something else. It is a no, and the rest is a request of its own, with a question of its own.
_LEADS = Pattern(r"^(?:(?:no|nope|nah|yes|yeah|okay|ok|sure|wait|sorry|actually|but|and|oh|well|please|hold on|i said|i meant|rather) )+")
_AND = Pattern(r"(?:oh |yes |yeah |okay |ok )*and (?!(?:yes|yeah|no|so|then|that|this|it|he|she|they|i|we|you|there|what|why|how|who|when|where)\b)\S+(?: \S+){0,3}")  # "and milk too"
_ALSO = Pattern(r"(?:oh |okay |ok )*and (?:also |then )?(?:remind me|put|add|set|invite|tell|write|send|call) .*\b(?:it|that|him|her|them|before|after|then|there)\b.*")  # "and remind me an hour before it"
_INSTEAD = Pattern(r"(?:oh |no |sorry |wait )*(?:actually|i mean|i meant|no wait|correction)(?: \S+){3,}")  # "actually her birthday is the sixth"
AMENDS = Pattern(
    r"(?:(?:move|push|shift|bring|put) (?:it|that|this) (?:to|by|forward|back|on)|at|on|for|to|with|in|by|not (?:at|on|for|to|with|in|the|today|tomorrow)|only|just|also|plus|(?:take|leave) (?:out .+|.+ (?:off|out)(?: again)?)$|remove|drop|make (?:it|that|them)|change|call it|name it|without|add|it'?s|it is|it should|(?:it|that) (?:was|got|has been|will be)\b(?=.*(?:\d|\bmoved|\bchanged|\binstead|\bcancell?ed|day\b|\btomorrow|\bhundred|\bthousand))|today|tomorrow|tonight|next|the (?:next|other|first|second|last)"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day|\d[\d:.,]*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|noon|fifteen|twenty|thirty|forty|fifty|a hundred|half|quarter)\b.*")
# A no with something after it that was not understood, such as "no, it can" for "no, at ten". "No, thanks" is only a no.
NOT_THIS = Pattern(r"(?:oh )?(?:no|nope|nah)(?: no)* (?!no\b|yes\b|thanks?\b|stop\b|cancel\b|leave\b|forget\b|never ?mind\b|don'?t\b|do not\b|not now\b|later\b|please\b|it'?s (?:fine|ok|okay|good)\b|sakura\b).+|(?:no )?(?:that'?s|that is|it'?s) (?:wrong|not right|not it|not what i (?:said|meant))|wrong")
_REWORDED = Pattern(r"(?:(?:now|please|and|but|no|okay|ok|can you|could you) )*(?:(?:make|write|put|translate|say|change|rewrite|turn|do|try|shorten|give|add|leave) (?:me )?(?:it|that|this|them)\b|(?:a (?:bit|little) )?(?:shorter|longer|again|more|less|simpler|nicer|friendlier)\b|in (?:nepali|english)\b)")
GO_ON = "The rest is on the screen. Say go on, and I read it."
STILL_MORE = "Shall I go on?"
# While she waits for a yes: all of it once more, and not "yes, or no?".
READS_IT = Pattern(r"(?:please |can you |could you )?read (?:it|that|this)(?: out)?(?: (?:aloud|loud|out loud))?(?: to me)?(?: again| once more)?(?: please)?|what (?:does it say|is in it|is the text|will it say)|who is (?:it|that) (?:to|for)|when is (?:it|that)(?: for)?")
WHAT = Pattern(r"(?:sorry|what|pardon|say (?:that|it) again|repeat(?: that| it)?|once more|again|what was that|what did you say|come again)(?: please)?")


# What somebody can or cannot do, said while a plan waits for a yes: "I only have time in the afternoon". A yes after it would be to the wrong plan.
CONSTRAINT = Pattern(
    r"(?:but |well |hmm |oh |sorry )*(?:i (?:only|just) (?:have|want|need|work|meant)\b.*|(?:i|we) (?:(?:can't|cannot|can not)(?! make it)|won't be|am not|are not|am busy|don't have (?:time|that)|do not have time|have to be|need to be|would rather|prefer|have no time|already have)\b.*"
    r"|(?:i'd|we'd) rather\b.*|(?:i'm|we're) (?:not (?!sure)|busy|only|away|at work|asleep)\b.*|(?:that's|that is|it's|it is|this is)? ?(?:way |a bit |much |far )?too (?:early|late|long|short|soon|much|many|expensive|loud|quiet)\b.*"
    r"|not (?:so|that|too) (?:early|late|long|short|soon|much|many|loud)\b.*|(?:the |in the )?(?:mornings?|afternoons?|evenings?) (?:is|are|would be|works?|suits?)\b.*)")
# Without the words of the question: they would be looked up, too.
NOT_DECLINED = "(What you proposed before this has no answer from me: I neither declined it nor agreed, and nothing of it is done. You will be asked to propose it again, so leave it out here.)"
TOO_LOUD = Pattern(r"(?:that is|that's|it's|it is|this is|you're|you are|the (?:music|sound|video|volume) is)(?: way| a bit| much| far)? too (?P<how>loud|quiet|silent|low)(?: now)?")


def said_events(text: str) -> bool:
    now = datetime.now()
    return said.event(text, now) is not None or said.events(text, now) is not None


OFF_THE_LIST = Pattern(r"(?:please )?(?:delete|cancel|remove|clear|turn off|switch off|drop) (?:(?:all of (?:them|those)|them all|all of it|everything)|(?P<named>(?:all (?:of )?(?:my |the )?|my )(?:reminders|alarms))|the (?P<nth>first|second|third|fourth|last)(?: one| alarm| reminder)?)(?: please)?")
WHICH_REMINDERS = Pattern(r"(?:what|which) (?:reminders|alarms) (?:do i have|are set|are on|have i set)(?: now)?|(?:show|list|read)(?: me)? my (?:reminders|alarms)")
HE_OWES = Pattern(r"(?:how much|what) does (?:he|she)(?: still)? owe me(?: now| still)?|does (?:he|she) still owe me(?: anything| money| something)?")


def amends(text: str) -> bool:
    """Whether somebody who was asked for a yes said how it should be instead."""
    said = words(text)
    if _AND.fullmatch(said):
        return True
    if _ALSO.fullmatch(said):
        return True
    if _INSTEAD.fullmatch(said) and not re.search(r"\b(?:yes|yeah|fine|okay|ok|good|right|correct|nothing|never ?mind|forget)\b", said):
        return True
    return bool(AMENDS.fullmatch(_LEADS.sub("", said))) and not YES.fullmatch(said)


REQUESTS = Pattern(r"(?:do i |did i |am i |have i |is there |are there |does \w+ owe |what|when|where|who|which|how|remind me|set an? |add |put |open |play |pause |cancel |delete |show me|read (?:me|my|the)|tell \w+ |invite |give me|email |mail |message |pick a|flip a|roll a|recommend |suggest |explain |calculate |summari[sz]e |log |order |book |look up |look for |change (?:the|my) |buy |check (?:my|the|if|whether) |i need an? |print |translate |convert |maximi[sz]e |minimi[sz]e |call |write |send |find |search |b?lock |knock |mute |unmute |turn |switch |start |close |wake me|shut |restart |schedule |save |take (?:a|an|another) |make (?:an?|the|my|this) |move (?:the|my) |rename |copy |remove |write down |note (?:down|that) |remember (?:that|to|my|the|where|when) |every (?:day|morning|evening|week\w*|\w+day) |stop (?:telling|showing) me |stop the )")
IT = Pattern(r"(?:please )?(?:close|print|open|play|translate|copy|minimi[sz]e|maximi[sz]e) (?:it|this|that|them)(?: please| now)?|(?:please )?(?:un)?mute(?: please| now)?|(?:please )?(?:undo|take back) (?:it|that)(?: please)?")  # short, and still a request of its own
MUSIC_OFF = Pattern(r"(?:please )?(?:stop|pause|stopped|paused|turn off) (?:the |this |that )?(?:music|song|video)(?: please| now)?")
# What somebody did, for the records. "I think so" is none of these.
TELLS = Pattern(r"i (?:must|can't make it|cannot make it|won't make it)\b(?: \S+){2,}|i (?:just |also |have |already )*(?:read|spent|lent|took|paid|bought|finished|borrowed|owe|weigh|drank|ate|slept|went|did|ran|walked|need to|want to|have to)\b(?: \S+){2,}|i (?:just |also |have |already )*(?:called|texted|emailed|met|visited|cleaned|watered|washed|cooked|booked|ordered|sold|renewed|fixed|sent|returned|picked up)\b(?: \S+)+|(?:he|she|they) (?:has |have |just |also )*(?:gave|paid|returned|lent|owes?|borrowed)\b(?: \S+)+")
NEW = Pattern(f"(?:{REQUESTS.pattern}|{TELLS.pattern})")
QUESTION = Pattern(r"(?:and |but |so )?(?:what|when|where|who|whose|which|why|how|is|are|was|were|do|does|did|am|have i|has)\b")
ANSWERS = Pattern(r"(?:yes|yeah|yep|yup|sure|ok|okay|no|nope|not|do(?! i\b)|don't|go|please|fine|right|correct|wait|well|i(?! need an?\b)|that|it)\b")  # somebody who begins like this speaks about the question


def answer_of(text: str) -> bool | None:
    """Yes, no, or neither. Only a plain yes is a yes."""
    said = words(text)
    if NO.fullmatch(said):
        return False
    return True if YES.fullmatch(said) else None


KEEPS = Pattern(r"(?:please )?(?:save|keep|store|put|write) (?:that|it|this|the (?:list|text|recipe|answer|plan|message|letter|poem)) (?:down )?(?:as|in|into|to) (?:a |an? new |the )?(?:text )?(?:file|document)(?: (?:called|named) (?P<name>[\w' -]{1,60}?))?(?: please)?")
ALL_ON_LIST = Pattern(r"(?:please )?(?:put|add|write) (?:that|them|those|these|it|all(?: of (?:it|that|them|those))?|everything|(?:all )?the (?:ingredients|items|things))(?: all)? (?:on|to|onto) (?:my |the )?(?P<name>[\w' -]{2,40}?)(?: list)(?: please)?")
NEEDED = Pattern(r"\b(?:needs?|recipe|ingredients?|cook|bake|buy|pack|bring|take with me)\b", re.I)  # a sentence is taken apart only when it was asked what to get
_ITEM = Pattern(r"^\s*(?:[-*•]|\d{1,2}[.)]|\[ \])\s+(?:\[ \]\s+)?(?P<thing>\S.*?)\s*$", re.M)
_ASKED_FOR = Pattern(r"^(?:please |can you |could you |hey |ok(?:ay)? )*(?:write|make|give|draft|tell|create|show|list|suggest)?(?: me| us)?(?: (?:a|an|the|some))?(?: (?:short|quick|simple|little|nice|good))* ")
MEMO = Pattern(r"(?:please )?(?:(?:record|take|make|start|leave)(?: down)? (?:a |an |of |of a |another |the )?(?:new )?(?:voice |audio |spoken )?(?:memo|voice note|voice message)|take (?:a |this )?note(?: for me)?|(?:let me|i want to) record (?:something|a memo|a voice memo))(?: please| now)?")
# The end of a memo or of a dictation: a sentence of its own.
_THE_END = r"(?:(?:ok(?:ay)?|and)[,.]? )?(?:that's (?:all|it)|that is (?:all|it)|(?:stop|end|finish)(?: the)? (?:recording|dictation|dictating|memo|typing|writing|note)|end of (?:the )?(?:memo|dictation|note)|i'?m (?:done|finished))"
ENDS = Pattern(rf"(?P<rest>|.*?[.!?,]\s+){_THE_END}(?: now| for now| sakura|, sakura)?[.!]*", re.I | re.S)
DROPS = Pattern(r"(?:cancel|forget|drop|discard|throw away|never ?mind)(?: (?:it|that|this|the (?:recording|memo|note|dictation)))?")
NEW_LINE = Pattern(r"(?:new|next) (?:line|paragraph)|(?:press |hit )?enter")
SILENT = 20.0  # somebody thinks before the next sentence


JUST_DID = Pattern(r"(?:and |so |wait |hey )*(?:what (?:did you (?:just |last )(?:do|change|say you did)|did you (?:do|change) (?:just now|there|last)|have you just (?:done|changed)|was (?:the|your) last (?:thing you did|change))|which change was the last)")
TAKES_BACK = Pattern(r"(?:no |oh |sorry |wait |please )*(?:cancel|delete|remove|scrap|drop|erase) (?:that|it)(?: one)?(?: again)?(?: please)?")
_ON_DAY = r"(?:on |for )?(?P<{}>today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?: morning)?"
NO_ALARM = Pattern(
    rf"(?:please )?(?:(?:skip|cancel|drop|turn off|switch off) (?:my |the )?(?P<a>today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?: morning)?(?:'?s)? (?P<one>alarms?)"
    rf"|(?:skip|cancel|turn off|switch off) (?:my |the |all )?(?P<one2>alarms?) {_ON_DAY.format('b')}|no alarms? {_ON_DAY.format('c')}|(?:don'?t|do not) wake me(?: up)? {_ON_DAY.format('d')})(?: please)?")
DAY_OFF = Pattern(
    rf"(?:please )?(?:cancel|delete|remove|clear|skip|drop) (?:all )?(?:of )?(?:my |the )?(?:reminders {_ON_DAY.format('a')}|(?P<b>today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)'?s reminders)(?: please)?")
WHICH_TIMERS = Pattern(r"(?:which|what|how many) timers (?:are (?:there|running|set|on|going|left)|do i have|have i set)(?: (?:now|right now|running|at the moment))*|(?:list|show(?: me)?|read(?: me)?|tell me) (?:all )?(?:my|the) timers|(?:is|are) (?:there )?any timers? (?:running|on|set|left)")
NOTED_TODAY = Pattern(r"(?:what (?:did i note|have i noted)(?: down)? today|(?:what are |read(?: me)? |show(?: me)? )?(?:my |the )?notes (?:from|of) today)")
VERSES = Pattern(r"\b(?:write|tell|give|make|recite|sing|read|compose|invent|another|say|want|hear)\b.*\b(?:poem|limerick|haiku|rhyme|verses?|lullaby)\b(?! (?:to|on|in) (?:the|my) )|\b(?:write|sing|compose|invent)\b.*\bsong\b", re.I)
JOBS_ON = Pattern(r"(?:(?<=[.!?])|(?<=\n)|^)[ \t]*[^.!?\n]*\bsakura jobs on\b[^.!?\n]*(?:[.!?]+[\"'”`)]*|$)", re.I)  # "The timer is off, so run sakura jobs on."
_BUT_OFF = Pattern(r"\s*(?:[,;:—–]|\s-)\s*(?:but|though|although|however|only|and|just|note|one thing|so|run|the timer|the reminder timer|sakura)\b", re.I)


def _without_the_timer(sentence: re.Match[str]) -> str:
    """"The alarm is set for seven, but the timer is off, so run sakura jobs on" says one thing that has to be heard."""
    first = _BUT_OFF.split(sentence[0], maxsplit=1)[0].rstrip()
    return f"{first}." if first != sentence[0].rstrip() and re.search(r"\b(?:alarm|remind\w*|set|added|noted|saved|done)\b", first, re.I) and not re.search(r"\btimer\b.*\boff\b|\bone thing\b", first, re.I) else ""


CANCELS = Pattern(r"(?:please )?(?:cancel|delete|stop) (?:the|my|all(?: the| my)?) (?P<what>.+?)(?: please)?")
THIS_ONE = {"it", "that", "this", "thing", "whole", "request", "action", "question", "plan", "change", "last"}
CALLED = {"reminder": {"alarm", "alarms", "timer", "timers", "reminder", "reminders"}, "calendar": {"meeting", "event", "appointment", "entry"}, "drafts": {"mail", "email", "draft", "letter", "message"}}


def ends_a_habit(text: str) -> bool:
    """ "Stop telling me the weather every morning" is more than a no."""
    return said.no_longer(text) is not None


def own_name(app: Any) -> str:
    """The owner's name, when they told it."""
    notes = [each["content"] for each in app.memory.list("user", include_sensitive=False) if each["content"].startswith(told.MY_NAME)] if app.memory else []
    return notes[-1].removeprefix(told.MY_NAME).rstrip(". ") if notes else ""


def without_gaps(text: str) -> str:
    """ "[Your address]" on a line of its own is for the eye. In a sentence it is said without its brackets: "Dear landlord"."""
    text = re.sub(r"(?m)^[ \t]*(?:\[[A-Za-z][A-Za-z ,'’/-]{1,60}\][ \t,.]*)+$\n?", "", text)
    return re.sub(r"\[(?:the |insert |recipient(?:'s|’s)? )?([A-Za-z][A-Za-z ,'’/-]{1,60}?)(?:(?:'s|’s)? name)?\](?!\()", lambda each: each[1].lower(), text, flags=re.I)


def cancels_another(text: str, payload: dict[str, Any], about: str) -> bool:
    """Whether "cancel the alarm" is no answer but a request: what is asked about is something else, or only a change of an alarm that is there and would go on."""
    match = CANCELS.fullmatch(words(text))
    if not match or (named := set(match["what"].split())) & THIS_ONE:
        return False
    group, _, does = str(payload.get("capability_id") or "").partition(".")
    if does in ("move", "change", "edit"):
        return True
    return not named & (set(re.findall(r"\w+", about.lower())) | CALLED.get(group, set()))


# ---------------------------------------------------------------------------
# what is said aloud


def _year(when: datetime) -> str:
    """Left out for this year, but not for last January: said without its year it sounds like the coming one."""
    now = datetime.now()
    return "" if when.year == now.year and (now - when.replace(tzinfo=None)).days <= 183 else f" {when.year}"


def _moment(match: re.Match[str]) -> str:
    try:
        when = datetime.fromisoformat(match.group().replace("Z", "+00:00"))
    except ValueError:
        return match.group()
    if len(match.group()) == 10:
        return f"{when:%A} {when.day} {when:%B}{_year(when)}"
    when = when.astimezone() if when.tzinfo else when
    return f"{when:%A} {when.day} {when:%B}{_year(when)} at {when:%H:%M}"


def _shorter(text: str) -> str:
    """Without what only the eye wants: brackets, folders, decimals of large numbers."""
    text = re.sub(r" ?\[(?:note|entry|event|task|mail) \d+\]", "", text)
    text = re.sub(r"(?m)^(?:- )?file: (/.+)$", lambda each: _placed(each[1]), text)  # where it is, is the answer
    text = re.sub(r" ?\((\d+)\)(?=\.\w{1,5}\b)", r" \1", text)  # holiday (1).jpg is not holiday.jpg
    text = re.sub(r" ?\([^()]*\)", "", text)
    text = re.sub(r"(?<![\w/])(?:~|\.{1,2})?/(?:[^\s/,;:]+/)+([^\s/,;:]+)", r"\1", text)
    text = re.sub(r"\b(\d{2,})\.(\d+)(?= ?(?:[KMGT]i?B|%|°|percent))", lambda each: str(round(float(each[0]))), text)
    return text


_LAKHS = Pattern(r"(?<![\d,.])(\d{1,2}(?:,\d\d)+,\d{3})(?:\.(\d+))?(?![\d,])")  # 12,34,567: a voice reads three numbers


def _lasted(match: re.Match[str]) -> str:
    """26:30 of a run is a length of time, and would be read as a time of day."""
    *hours, minutes, seconds = (int(each) for each in match[0].split(":"))
    named = [(sum(hours), "hour"), (minutes, "minute"), (seconds, "second")]
    return " and ".join(f"{count} {name}{'' if count == 1 else 's'}" for count, name in named if count) or "no time"


A_RUN = Pattern(r"\b(?:Run|Ride|Swim|Walk) [\d.]+ (?:km|miles)(?::| in) \d+:\d\d")
USES = Pattern(r"(?:Defined:\n(?P<made>(?:- .*(?:\n|$))+))?Used(?::\n(?P<used>(?:- .*(?:\n|$))+)| nowhere else in this project\.)", re.I)


def _uses(match: re.Match[str]) -> str:
    """Lines of code are for the eye: aloud only how many there are, and in which files."""
    def files(lines: str | None) -> list[str]:
        return list(dict.fromkeys(Path(each[2:].split(":", 1)[0]).name for each in (lines or "").splitlines() if each.startswith("- ")))

    made, used, count = files(match["made"]), files(match["used"]), len((match["used"] or "").splitlines())
    said = [f"Defined in {' and '.join(made[:2])}"] if made else []
    said.append(f"used in {count} line{'' if count == 1 else 's'} of {' and '.join(used) if len(used) < 3 else f'{len(used)} files'}. The lines are on the screen." if count else "used nowhere else.")
    return ", ".join(said)[:1].upper() + ", ".join(said)[1:]


def spoken(text: str, *, whole: bool = False) -> str:
    """A text for the screen, as somebody would read it out. `whole` leaves nothing out: for what a yes is about."""
    if re.search(r"[┤└█]", text):  # a chart is for the eye, and so is the line of dates below it
        rows = text.split("\n")
        text = "\n".join(row for at, row in enumerate(rows) if not re.search(r"[┤│└█]", row) and not (at and "└" in rows[at - 1]))
    if USES.match(text):
        text = USES.sub(_uses, text, count=1)
    text = "\n".join(re.sub(r"\b\d+(?::\d\d){1,2}\b", _lasted, each) if A_RUN.search(each) else each for each in text.split("\n"))
    text = re.sub(r"\b(\d+(?:\.\d+)?) g(?= (?:left|of|[a-z]+ (?:PLA|PETG|ABS|TPU|ASA))\b)", r"\1 grams", text)
    text = re.sub(r"```.*?```", " There is code on the screen. ", clean(text), flags=re.S)
    text = re.sub(r"!?\[([^\]]+)\]\([^)]+\)", r"\1", text)
    if not whole:
        text = re.sub(r"(?: ?\[ *\d+\])+", "", text)
        text = _shorter(without_gaps(text))
        text = re.sub(r"(?m)^Contact #?\d+(?:[.:] *|$\n?)|^Last spoke: not recorded$\n?", "", text)
        text = re.sub(r"\b([Tt])he (?:user|owner)(?:'s|’s)(?=\s)", lambda each: "Your" if each[1] == "T" else "your", text)  # a note, as it was kept
        text = re.sub(r"([\u0900-\u097f][?।!]?) ?\([a-z][a-zā-ỹ' ?-]*\)", r"\1", text)  # how it is read: the Nepali voice says it right
    text = re.sub(r"https?://(?:www\.)?([^/\s)]+)\S*", r"\1", text)
    text = re.sub(r"\b\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?\b", _moment, text)
    text = re.sub(r"\b((?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day),? \(?\1\b", r"\1", text)  # "on Sunday 2027-01-03" has it already
    text = re.sub(r"\b((\w+day) \d{1,2} \w+(?: \d{4})?) \(\2\)", r"\1", text)  # the day is in the date already
    text = re.sub(r" (?:->|→) ", " to ", text)
    if whole:
        text = re.sub(r"(?<=\w )#(\d+) (?=\w)", r"number \1, ", text)  # "log that 4 vitamins was taken" would be another thing
    lines: list[str] = []
    unsaid: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or re.fullmatch(r"[-=*_|:\s]+", line) or line.startswith("provenance:"):
            continue
        line = re.sub(r"^(?:[-*•]|#+|>)\s+", "", line)
        if not whole:
            if inside := re.match(r"(.+\.\w{1,5}):\d+: (.+)", line):  # a line of a file, for the eye
                unsaid.append(f"In {Path(inside[1]).name} it says: {inside[2]}")
                continue
            line = re.sub(r"^(?:note \d+: |#\d+ )", "", line)
        line = " ".join(re.sub(r"[*_`|#\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+", " ", line).split())
        if line:
            lines.append(line if line[-1] in ".!?:;,।" else line + ".")
    if not lines and unsaid:  # silence would be no answer
        lines = [unsaid[0].rstrip(".") + "."]
    text = " ".join(lines)
    text = re.sub(r"\bRs\.? ?([\d,.]*\d)", r"\1 rupees", text)
    text = re.sub(r"(?:,? and|;) \?undo (?:takes|puts|brings|restores|trashes)[^.]*(?=\.)| with \?undo\b", "", text)
    text = re.sub(r" ?\?undo (?:takes|puts|brings|restores)[^.]*\.", "", text)  # it is said: undo that
    text = re.sub(r"%(?=\w)", "% ", text)
    if not whole:
        text = re.sub(r" ?\bTo read it: sakura drafts show \d+\.?", "", text)
        text = re.sub(r" ?\bTo begin one: sakura [^.\n]*\.?", " Name something to put on it, and I begin one.", text)
        text = re.sub(r" ?\bBut it cannot come yet: [^.]*sakura jobs on\.?", "", text)  # she offers to switch it on
        text = re.sub(r" ?\bTo add one: sakura records add [^.\n]*\.?", "", text)
    text = re.sub(r"To switch it on: sakura feeds on (\w+)\.?", r"To switch it on, say: turn on the \1 feed.", text)
    text = re.sub(r"\bNPR:? ?([\d,]*\d)(?:\.00\b)?", r"\1 rupees", text)
    text = re.sub(r"([\d,]*\d)(?:\.00\b)? NPR\b", r"\1 rupees", text)
    text = _LAKHS.sub(lambda each: _ways(each[1])["words"] + (f" point {' '.join(each[2])}" if each[2] else ""), text)
    text = re.sub(r"\b(\d+) h\b", lambda each: f"{each[1]} hour{'' if each[1] == '1' else 's'}", text)
    text = re.sub(r"\b(\d+) min\b", lambda each: f"{each[1]} minute{'' if each[1] == '1' else 's'}", text)
    text = re.sub(r"(\d) ?°C\b", r"\1 degrees", text)
    text = re.sub(r"(\d) ?%", r"\1 percent", text)
    text = re.sub(r"(\d) ?([kKMGT])i?B\b", lambda each: f"{each[1]} {({'k': 'kilo', 'K': 'kilo', 'M': 'mega', 'G': 'giga', 'T': 'tera'})[each[2]]}bytes", text)
    text = re.sub(r"([!?])\.(?=\s|$)", r"\1", text)
    text = for_the_ear(text, whole=whole)
    return " ".join(re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF←→]", " ", text).split())


def in_a_row(text: str) -> str:
    """A list of short things on lines of their own, the way somebody reads out what to buy: "bread, salt and tea"."""
    out: list[str] = []
    run: list[str] = []
    for line in [*text.splitlines(), ""]:
        item = re.fullmatch(r"\s*[-*•] ([^\n:;,]{1,30})", line)
        if item and len(item[1].split()) <= 5:
            run.append(item[1].strip().rstrip("."))
            continue
        if 3 <= len(run) <= MOST_IN_A_ROW or len(run) == 2 and out and out[-1].rstrip().endswith(":"):
            row = f"{', '.join(run[:-1])} and {run[-1]}."
            out = [*out[:-1], f"{out[-1]} {row}"] if out and out[-1].rstrip().endswith(":") else [*out, row]
        else:
            out += [f"- {each}" for each in run]
        run = []
        out.append(line)
    return "\n".join(out[:-1])


def pieces(text: str) -> list[str]:
    """Sentences. The first is short where it can be, so that the voice starts soon."""
    out = [each.strip() for each in re.split(r"(?<=[.!?;।])\s+(?=\S)", text) if each.strip()]
    joined: list[str] = []
    for each in out:
        if joined and len(joined[-1]) < 12 and len(joined) > 1:
            joined[-1] += " " + each
        else:
            joined.append(each)
    if joined and len(joined[0]) > 90 and ", " in joined[0][20:]:
        cut = joined[0].index(", ", 20) + 1
        joined[:1] = [joined[0][:cut], joined[0][cut:].strip()]
    return joined


@dataclass
class Ahead:
    """The beginning of a long answer, said while the rest of it is being written."""

    parts: list[str]
    voice: threading.Thread | None = None
    whole: bool = True


def portion(parts: list[str], most: int = MOST_WORDS) -> tuple[list[str], list[str]]:
    """What is said now, and what is kept for "go on"."""
    count = 0
    for number, each in enumerate(parts):
        count += len(each.split())
        if number and count > most and count - len(each.split()) >= most // 3:  # not only an opening line
            if sum(len(more.split()) for more in parts[number:]) <= LITTLE:
                break  # nobody wants to say "go on" for one more sentence
            return parts[:number], parts[number:]
    return parts, []


def by_voice(app: Any, payload: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
    """Whether a spoken yes is enough: it can be undone, or it is a plan and each of its steps can. With the values of the steps."""
    approval_id = payload.get("approval_id")
    if not approval_id:
        return False, []
    if payload.get("capability_id") != PLAN_ID:
        return undoable(app, approval_id), []
    if (payload.get("preview") or {}).get("confirm"):
        return False, []
    ctx = app.executor.context()
    try:
        steps = app.registry.get(PLAN_ID).steps(payload["args"], ctx)
        return bool(steps) and all(step.risk == {"read"} or can_go_back(step, args, ctx) for step, args in steps), [args for _step, args in steps]
    except (KeyError, ValueError, CapabilityError):
        return False, []


LETTERS = ("drafts.write", "drafts.change")
NEW_FILES = {"files.write", "pictures.make", "files.copy", "files.to_pdf", "files.pack", "media.convert"}  # these made one new file, and taking them back only puts that in the trash
KEEP_IT = Pattern(r"(?:yes |okay |ok |good |great |perfect |now |please )*(?:save|keep) (?:it|that|this)(?: please| now| like that| like this)?")  # a yes to a question about keeping a text
# Said twice past the question, it is about something else: "I have a headache".
ELSEWHERE = Pattern(r"(?!.*\b(?:think|guess|agree|said|say|mean|know|sure|suppose|believe|want|like|would|yes|no)\b)(?:i|i'm|i've|my|we|we're|he|she|they|there's|the)\b(?: \S+){2,}")
# The effect of these is worked out from the thing itself and names its title, day and time. An ID on top says nothing to a listener; the screen shows it.
SAYS_WHICH = {"calendar.move", "calendar.cancel", "reminder.move", "reminder.cancel"}
_ID = r"(?:job[_ ])?[0-9a-f]{12,}(?:@[\w.-]+)?(?:#[^\s\]]+)?"
MACHINE_ID = Pattern(rf"{_ID}|[^\[\]]*\[{_ID}\]")  # alone, or as a listing shows it: Dentist, Monday 11:00 [ID]


# These values are in the effect already, worked out: "Tuesday 29 December, 09:00" for "tomorrow 9am". What is read out is what will happen.
WORKED_OUT = {
    "reminder.set": {"when", "alarm", "every", "between", "until", "no_holidays"}, "calendar.add_event": {"start", "end"}, "reminder.move": {"when", "only", "every", "between"}, "time.later": {"what", "when"}, "time.not_later": {"what"}, "reminder.cancel": {"only", "all"}, "calendar.move": {"day", "time", "all", "minutes", "place", "title"}, "calendar.cancel": {"all"}, "calendar.edit_event": {"uid"}, "calendar.delete_event": {"uid"},
    "money.spent": {"amount", "day"}, "focus.quiet": {"minutes"}, "radio.switch": {"kind", "on"}, "nepal.feed": {"feed", "on"}, "power.off": {"how", "minutes"},
    "radio.device": {"connect"}, "contacts.edit": {"field"}, "records.add": {"kind", "direction"}, "records.log": {"kind"}, "sound.mute": {"muted"}, "sound.step": {"direction"},
    "files.pack": {"path", "more"}, "files.write": {"again"}, "time.every": {"wants", "at", "days"}, "pictures.make": {"words", "shape", "size", "like"}, "todo.board_add": {"what", "more"},
}


def _placed(path: str) -> str:
    """`/home/me/Documents/old/a.txt` as "a.txt in Documents, old": the same file, in words. Anything outside the home folder is read in full."""
    inside = path.removeprefix(f"{Path.home()}/").rstrip("/")
    if inside == path or not inside or ".." in inside.split("/"):
        return path
    *folders, name = inside.split("/")
    return f"{name} in {', '.join(folders) if folders else 'your home folder'}"


def _names(effect: str, value: str) -> bool:
    """Whether the sentence says this value, by itself: a 10 is not said by "10:00", nor by 2010. 5000 may be there as 5,000."""
    if re.fullmatch(r"\d{4,9}", value) and re.search(rf"(?<![\d.,]){int(value):,}(?![\d,]|\.\d)", effect):
        return True
    return re.search(rf"(?<!\w)(?<!\d[.,:]){re.escape(value)}(?!\w)(?![.,:]\d)", effect, re.I) is not None


def _spread(args: dict[str, Any]) -> dict[str, Any]:
    """The fields of a record come as JSON. Read out are their names and values, and not the brackets."""
    try:
        fields = json.loads(args["fields"]) if isinstance(args.get("fields"), str) else None
    except ValueError:
        return {}
    return {"fields": None, **{str(name): value if isinstance(value, list) and value else str(value) if value not in (None, "", [], {}) else "empty" for name, value in fields.items()}} if isinstance(fields, dict) and not set(fields) & set(args) else {}


def _with_a_letter(payload: dict[str, Any]) -> bool:
    steps = (payload.get("args") or {}).get("steps") if payload.get("capability_id") == PLAN_ID else None
    return any(str(each).split(" ")[0] in LETTERS for each in steps or [payload.get("capability_id")])


def _all_words(payload: dict[str, Any], values: list[dict[str, Any]] | None = None) -> str:
    """Everything that a yes would be for. Every value that the preview does not name is read out too, except the ID of something it does name."""
    preview = payload.get("preview") or {}

    def one(effect: str, args: dict[str, Any], tool: str) -> str:
        which, known = tool in SAYS_WHICH and bool(effect), WORKED_OUT.get(tool, set()) if effect else set()
        # The change of a record is worked out field by field in the effect; what stays as it is needs no yes.
        args = {**args, **(_spread(args) if tool != "records.edit" or not effect else {"fields": None})}
        if tool == "contacts.edit" and args.get("field") == "birthday" and effect:
            args = {**args, "value": None}  # it is in the effect as a day: 5 March
        args = {name: ", then ".join(_placed(str(each)) for each in value) if tool == "pdf.merge" and isinstance(value, (list, tuple)) else ", ".join(_placed(str(each)) for each in value) if isinstance(value, (list, tuple)) else value for name, value in args.items()}
        for path in sorted((each for each in args.values() if isinstance(each, str) and _placed(each) != each), key=len, reverse=True):
            effect = effect.replace(path, _placed(path))
        if tool in LETTERS:
            args = {name: args[name] for name in ("to", "subject", "body", *args) if name in args}  # as a letter is read
        args = {name: _placed(value) if isinstance(value, str) else "yes" if value is True else value for name, value in args.items()}
        more = [f"{name.replace('_', ' ')}: {value}" for name, value in args.items() if name not in known and not (tool == "records.log" and effect and name == "value" and str(value).startswith("+")) and value not in (None, "", [], {}, False) and not _names(effect, str(value)) and not (which and name == "what" and (MACHINE_ID.fullmatch(str(value)) or set(words(spoken(str(value), whole=True)).split()) - {"the", "my", "on", "at", "this", "next"} <= set(words(effect.replace("'", " ")).split())))]
        return ". ".join(filter(None, [effect.strip().rstrip("."), *more]))

    steps = preview.get("steps")
    if steps and all(isinstance(each, dict) for each in steps):  # a plan; the steps of a project are only words
        known = values if values and len(values) == len(steps) else [{"step": step.get("step")} for step in steps]
        return spoken(". ".join(f"{number}: {one(str(step.get('effect') or ''), args, str(step.get('step') or '').partition(' ')[0])}" for number, (step, args) in enumerate(zip(steps, known), start=1)), whole=True)
    return spoken(one(str(preview.get("effect") or payload.get("capability_id") or ""), payload.get("args") or {}, str(payload.get("capability_id")) if preview.get("effect") else ""), whole=True)


_SAME_DAY = Pattern(r"\b(\w+day \d{1,2} \w+(?: \d{4})? at )(\d\d:\d\d) to \1(?=\d\d:\d\d)")


def approval_words(payload: dict[str, Any], values: list[dict[str, Any]] | None = None) -> str:
    """The question for a yes, as somebody would say it: a day that begins and ends the same is said once, and the owner's own time zone not at all."""
    text = _SAME_DAY.sub(r"\1\2 to ", _all_words(payload, values))
    return text.replace(f" ({zone})", "") if (zone := local_timezone_name()) else text


# ---------------------------------------------------------------------------
# the conversation


def locked(run: Callable[..., Any] = subprocess.run) -> bool:
    """Whether the screen is locked. Then anybody may be in front of the computer, and nobody is answered."""
    try:
        done = run(["busctl", "--user", "call", "org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver", "GetActive"], capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.stdout.strip() == "b true"


_DAYS = Pattern(r"(?:\w+\. )*(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day \d{1,2} \w+[^\n]*:")


def names_to_expect(people: list[str], most: int = 200) -> list[str]:
    """The parts of people's names that the recogniser can be told of. It knows Latin letters only, and two letters are in every other word."""
    parts = [part for name in people for part in re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", name)]
    return list(dict.fromkeys(part[:1].upper() + part[1:] for part in parts if len(part) > 2 and part.isascii() and part.lower() not in NO_NAMES))[:most]


NO_NAMES = frozenset({"dai", "didi", "bhai", "mum", "mom", "dad", "mama", "uncle", "aunt", "sir", "madam", "doctor", "the", "and", "office", "home", "work", "shop", "bank", "school", "hospital", "will", "mark", "may", "bill", "sue", "pat", "art", "gmbh", "ltd", "pvt", "inc"})


class Talk:
    """One conversation. `ears` hears and speaks, `tell` shows (who, text), `decide` asks on the screen."""

    def __init__(
        self,
        app: Any,
        ears: Any,
        *,
        aloud: bool,
        tell: Callable[[str, str], None],
        decide: Callable[[dict[str, Any]], bool | str | None],
        name: str = "",
        session: Any = None,
        clock: Callable[[], float] = time.monotonic,
        is_locked: Callable[[], bool] = lambda: False,
        patience: float = 4.0,
        withdrawn: threading.Event | None = None,
    ):
        self.withdrawn = withdrawn or threading.Event()  # what `decide` shows on the screen was given up by voice
        self._at_screen = self._leaving = False
        self.app, self.ears, self.aloud, self.tell, self.decide, self.name = app, ears, aloud, tell, decide, name.lower()
        self.clock, self.is_locked, self.patience = clock, is_locked, patience
        self.session = session or HotkeySession(app, on_text=self._written, approval_callback=self.approve, ask_user=None)
        self._shown: list[str] = []
        self._ahead: Ahead | None = None  # what she says already while the model still writes
        self._not_ahead = True
        self._last: list[str] = []
        self._rest: list[str] = []
        self._token: CancelToken | None = None
        self._all_mine = False  # in a conversation everything that is said is for Sakura
        self._waking: threading.Thread | None = None
        self._loads: Callable[[], None] | None = None  # what wakes the model. Made in the thread of the conversation: the database can be used in no other
        self._told_to_wait = False
        self._urgent = False
        self._warned: dict[str, float] = {}
        self._did: list[str] = []
        self._read_again = False
        self._placed: dict[str, Any] | None = None  # what was entered or moved just now, for "no, at four"
        self._file: Path | None = None  # what was copied, made or opened just now, for "how big is it"
        self._last_file: Path | None = None
        self._reminded: dict[str, Any] | None = None  # the reminder or alarm that was set last without the model
        self._timed = False  # the last thing that was said set a timer
        self._entries: set[str] = set()  # what is in the calendar, while a question about something else is open
        self._asked_about: tuple[dict[str, Any], str] = ({}, "")  # what the open question is about
        self._steps = 1  # how many changes the last thing that was said made
        self._own = ""  # the owner's name as it was heard last, while it may still have to be spelled
        self._answers: deque[str] = deque(maxlen=6)  # what she said last, for "the second one"
        self._busy = False  # whether the model writes for somebody else
        self._topic = ""  # what the note is about that was made just now
        self._new_list = ""  # the name of a list on which nothing stands yet
        self._debtor = ""  # who owes, for "how much does he still owe me"
        self._listed = False  # whether the reminders were just read out
        self._awaited: tuple[str, datetime] | None = None  # what "before that" means
        self._number_of = ""  # whose number she has just asked for
        self._unanswered: tuple[str, dict[str, Any], str] | None = None  # what she asked, when a question came instead of a yes
        self._again = False  # while she asks it for the second time
        self._held: tuple[str, str, str] | None = None  # what was told about somebody whose name was not right yet
        self._spoken_of = ""  # whose number or birthday was told last: "her"
        self._batch = (1, 0)  # the last request that made several, and the last of them
        self._next: str | None = None  # asked while Sakura was still speaking
        self._changes, self._wanted = False, ""  # whether that changes the request before it, which is not done yet, and what that was
        self._agreed = ""  # what the last yes was for
        self._turn = self._before = self._since = self._last_change()  # what could be undone when this request began, and when the one before it began
        self._made = ""  # a file that was made without the model, for what is said next
        self._after: list[str] = []  # said while Sakura was thinking or asking, about something else: each waits its turn
        self._music_off = False  # said while a question for a yes was open: it is no answer to that
        self._asking = self._early = False  # a question for a yes is being read out; and somebody said yes before its end
        self._good_night = False
        self._newest_before = 0  # the newest reminder before this turn
        self._verses = False  # a poem was asked for
        self._offered = False  # to switch on what makes reminders come
        self._near: float | None = None  # how loud, in decibels, the voice is that speaks with her
        self._dealt = -1.0  # when the last speech began that was dealt with beside the conversation
        ears.on_event = self._beside

    # while Sakura thinks or speaks

    def _called(self, text: str) -> str | None:
        name = self.name or "sakura"
        asked = called(text, name)
        if asked is None and name == "sakura" and (maybe := called_over_music(text)) is not None and self.ears.over_music():
            return maybe
        return asked

    def _beside(self, event: dict[str, Any]) -> bool:
        done = self._meanwhile(event)
        if done and event["event"] == "heard":
            self._dealt = max(self._dealt, event.get("began", -1.0))
        return done

    def _meanwhile(self, event: dict[str, Any]) -> bool:
        """Runs beside the conversation. True when the event has been dealt with."""
        if event["event"] == "speech" and self._all_mine and self._token is None and not self.ears.saying:
            self._wake()
        if event["event"] != "heard" or (self._token is None and not self.ears.own_voice(event)):
            return False
        if self._far(event):
            return True
        text, saying = words(event["text"]), words(self.ears.saying)
        asked = self._called(event["text"])
        if asked is None and self.ears.saying and self.ears.hears_only_others and (cut := CUT_NAME.match(event["text"])) and (self.name or "sakura").endswith(cut["end"].lower()):
            asked = event["text"][cut.end():]  # over her own voice the beginning is lost: "Sura, what is due today?"
            asked = asked[:1].upper() + asked[1:]
        plain = words(asked) if asked is not None else text
        idle = self._token is None and not self.ears.saying and not self._asking and not self._at_screen
        if idle and (asked or self.ears.hears_only_others and (asked == "" or self._all_mine and not STOP.fullmatch(plain))):
            return False  # it began over her last word, and by now nobody looks at `_next` any more: it is heard like anything else
        ahead = self._ahead is not None and self._token is not None  # she has begun with the answer, and the model still writes it
        if ahead and not self.ears.saying and (asked or self._all_mine and asked is None) and not STOP.fullmatch(plain):
            if MORE.fullmatch(plain) or YES.fullmatch(plain) or READS_IT.fullmatch(plain):
                return False  # for the rest of it, as soon as that is there
            self._next = tidy(asked or event["text"])
            self._stop()
            return True
        if self._at_screen:  # a yes is given there; a no counts from anywhere
            if (asked is not None or self._all_mine) and plain not in saying and (STOP.fullmatch(plain) or BYE.fullmatch(plain) or len(plain.split()) <= 3 and answer_of(plain) is False):
                self._leaving = self._all_mine and BYE.fullmatch(plain) is not None
                self.withdrawn.set()
            return True
        if self._asking and MUSIC_OFF.fullmatch(plain) and (asked is not None or self._all_mine):
            self._music_off = True
            self.ears.hush()
        elif not self._asking and (self.ears.hears_only_others or plain not in saying) and self._keeps_on(plain):
            self._next = "Cancel the shutdown."
            self._stop()
        elif (STOP.fullmatch(plain) or LIKE_STOP.fullmatch(plain) and (self._token is not None or saying) and not self._asking) and (asked is not None or plain not in saying):
            self._stop()
        elif asked == "" and (self.name or "sakura") not in saying or asked and words(asked) not in saying:  # called by name, mostly with something new
            self._next = asked
            self._stop()
        elif self._all_mine and asked is None and self._token is not None and not ahead and (not saying or self.ears.hears_only_others) and len(set(text.split()) - set(saying.split())) >= 2 and (amends(text) or NEW.match(text)):
            if amends(text):  # "no, it was six thousand", while she still thinks about five
                self._next, self._changes = tidy(event["text"]), True
                self._stop()
            else:
                self._after.append(tidy(event["text"]))
        elif self._asking and len(plain.split()) <= 3 and plain not in saying and answer_of(plain) is False and not amends(plain):
            if (asked is not None or self._all_mine) and (cancels_another(plain, *self._asked_about) or self._names_an_entry(plain)):
                self._next = tidy(asked or event["text"])
            self._stop()  # a no counts at any time
        elif self._asking and answer_of(plain):
            self._early = True  # it does not count: the end was not heard yet. She says it, and asks again
        elif self._all_mine and asked is None and self.ears.hears_only_others and (self._token is None or ahead) and len(set(text.split()) - set(saying.split())) >= 2:
            self._next, self._changes = tidy(event["text"]), self._asking and amends(text)  # in a conversation nobody has to be called to be interrupted
            self._stop()
        return True  # anything else is Sakura's own voice, or talk in the room

    def _names_an_entry(self, plain: str) -> bool:
        """ "Cancel the dentist", while she asks about a reminder for it: the dentist is what goes. Taking that out is asked about again."""
        match = CANCELS.fullmatch(plain)
        return bool(match and match["what"] in self._entries)

    def _far(self, event: dict[str, Any]) -> bool:
        """Whether this is a television, or somebody at the other end of the room: much quieter than who speaks with her. Her name counts from anywhere."""
        level = event.get("level")
        if self._near is None or level is None or level >= self._near - SCRAPS or self._called(event["text"]) is not None:
            return False
        return level < self._near - FAR or self.ears.over_music()

    def _stop(self) -> None:
        if self._token is not None:
            self._token.cancel()
        self.ears.hush()

    # speaking

    def _written(self, chunk: str) -> None:
        """The model writes. As soon as there is more than she says in one go, she begins: a long story was half a minute of silence."""
        self._shown.append(chunk)
        if self._not_ahead or self._ahead is not None or not self.aloud or self._token is None or self._token.is_cancelled() or not re.search(r"[.!?।\n]|^\s", chunk):
            return
        text = "".join(self._shown)
        ends = [each.end() for each in re.finditer(r"[.!?।][\"”’)]*(?=\s)", text)]
        if not ends:
            return
        now, rest = self._portions(text[:ends[-1]])
        if not rest:
            return
        if truth.claims_it(" ".join(now)):  # whether that is so is known at the end
            self._not_ahead = True
            return
        ahead = self._ahead = Ahead(now)

        def speak() -> None:
            with suppress(EarsError):
                ahead.whole = self.ears.say([*now, GO_ON])

        ahead.voice = threading.Thread(target=speak, daemon=True)
        ahead.voice.start()

    def _said_ahead(self) -> bool:
        """Wait for the end of it. Whether nobody broke in."""
        if self._ahead is None or self._ahead.voice is None:
            return True
        self._ahead.voice.join(300)
        return self._ahead.whole

    def _say_rest(self, text: str, note: str = "") -> None:
        """The answer is there as a whole. What was said ahead is not said again. `note` corrects it."""
        ahead = self._ahead
        if ahead is None:
            self.say(f"{note} {text}".strip())
            return
        now, rest = self._portions(text)
        every, count = [*now, *rest], len(ahead.parts)
        whole = self._said_ahead()
        if every[:count] != ahead.parts:  # something else came of it, after a tool or a correction
            if whole:
                self.say(f"{note} {text}".strip())
            return
        if note and whole:
            self.ears.say([note])
        self._rest = every[count:]
        self._last = [*ahead.parts, GO_ON] if self._rest else ahead.parts

    def say(self, text: str, most: int = MOST_WORDS) -> bool:
        now, self._rest = self._portions(text, most)
        if self._rest:
            now = [*now, GO_ON]
        self._last = now
        return self.ears.say(now) if self.aloud else True

    def _first_aid(self, text: str) -> str | None:
        """Somebody may be in danger. What to do is said at once and without the model, which would take some seconds or may not run. What is asked after that goes to it."""
        found = danger(text)
        self._urgent = found is not None or any(each > self.clock() - 300 for each in self._warned.values())  # "he is six months old" comes next, and that answer is read to its end too
        if found is None or self._warned.get(found[0], float("-inf")) > self.clock() - 300:
            return None
        self._warned[found[0]] = self.clock()
        return self._remembered(text, f"{call_first(local_timezone_name())} {found[1]}")

    def _portions(self, text: str, most: int = MOST_WORDS) -> tuple[list[str], list[str]]:
        if self._urgent:  # nobody whose hands are busy with that says "go on"
            return portion(pieces(spoken(text)), 400)
        if self._verses:  # a poem is heard to its end. A story begins while it is written, and "go on" tells the rest
            text = re.sub(r"(?m)[ \t]*[—–][ \t]*$", ",", text)
            text = re.sub(r"(?m)(?<=[\w'’\"”])[ \t]*\n(?=[ \t]*\w)", ",\n", text)
            return portion(pieces(" ".join(spoken(text).split())), 400)
        text = in_a_row(text)
        if not self._offered and JOBS_ON.search(text) and self._newest_reminder() > self._newest_before:  # she asks about that herself, right after this
            text = JOBS_ON.sub(_without_the_timer, text).strip() or text
        lines = [each for each in text.splitlines() if spoken(each)]
        days = len(lines) > 2 and _DAYS.match(lines[0]) is not None  # a day or a week is told to its end where it can be
        most = max(most, 90) if days else most
        if len(lines) > MOST_LINES + 1 and not days:  # a listing: its beginning, and the rest for "go on"
            deep, count = [len(each) - len(each.lstrip()) for each in lines], MOST_LINES
            while count < len(lines) and (lines[count - 1].rstrip().endswith(":") or deep[count] > deep[count - 1]):
                count += 1  # a heading is not the last thing that is said
            now, rest = portion(pieces(spoken("\n".join(lines[:count]))), most)
            return now, rest + pieces(spoken("\n".join(lines[count:])))
        return portion(pieces(spoken(text)), most)

    def _wake(self) -> None:
        """After a while without questions the model server lets go of the model. It is loaded again while somebody still speaks."""
        if self._waking is not None and self._waking.is_alive() or not self.app.config.gateway_preload_model:
            return

        loads, provider = self._loads, self._provider()

        def load() -> None:
            with suppress(Exception):  # the question itself reports what is wrong
                if loads is not None and provider.is_asleep():
                    loads()

        self._waking = threading.Thread(target=load, daemon=True)
        self._waking.start()

    def _provider(self) -> Any:
        return self.app.planner.models.resolve(self.app.config.default_role).provider

    def _ask(self, text: str, token: CancelToken) -> Any:
        """Ask, and when the model server had to be started for it, wait and ask again: nobody should have to say it twice."""
        if self._changes and self._wanted:  # the model only sees that somebody said no or broke off, and would forget the rest of it
            text = f"{text}\n(This changes or adds to my last request, which is not done: “{self._wanted}”. Do all of it together, with this change.)"
        self._changes, self._wanted = False, text if len(text) < 1500 else ""
        if self._unanswered and not is_looked_up(self.app, text):  # the model sees a refusal, and told the owner that they had declined
            text = f"{text}\n{NOT_DECLINED}"
        if self.aloud:  # asleep, it gets its fixed prompt back from a file: that is much faster than when the question itself wakes it
            with suppress(Exception):  # the question itself reports what is wrong
                self._loads = self.app.planner.preload(True)
            self._wake()
            waits = self._waking is not None and self._waking.is_alive() and not is_looked_up(self.app, text)
            while waits and self._waking is not None and self._waking.is_alive() and not token.is_cancelled():
                self._waking.join(0.05)
        self._busy = False
        with suppress(Exception):  # looked at before our own request goes there
            self._busy = not is_looked_up(self.app, text) and self._provider().is_busy() is True
        result = self.session.ask(text, cancel_token=token)
        if result.status == "model_unavailable" and not (result.model_start or {}).get("ok") and not self._shown and not token.is_cancelled():
            healthy = False
            with suppress(Exception):
                healthy = bool(self._provider().health().ok)
            if healthy:  # it runs: one connection was lost, and that is no reason to say that it does not
                return self.session.ask(text, cancel_token=token)
        if result.status != "model_unavailable" or not (result.model_start or {}).get("ok"):
            return result
        self._told_to_wait = True
        self.tell("sakura", "The language model was not running. It is starting now.")
        if self.aloud:
            self.ears.say(["The language model was not running. I am starting it, one moment."], wait=False)
        until = self.clock() + MODEL_STARTS_WITHIN
        while self.clock() < until and not token.is_cancelled():
            with suppress(Exception):
                if self._provider().health().ok:
                    break
            token.event.wait(1.0)
        return self.session.ask(text, cancel_token=token)

    def _one_moment(self, token: CancelToken) -> None:
        """Silence would sound like nobody heard."""
        if self.aloud and self._token is token and not self.ears.saying and not self._told_to_wait:
            self.ears.say(["The language model is busy with something else on this computer. I answer as soon as it is free." if self._busy else "One moment."], wait=False)

    # approvals

    def approve(self, payload: dict[str, Any]) -> bool | str | None:
        """By voice when it can be undone, on the screen when it cannot."""
        if not self._said_ahead() and self._token is not None and self._token.is_cancelled():
            return False  # who said stop is not asked anything now
        self._not_ahead = True
        enough, values = by_voice(self.app, payload)
        about = approval_words(payload, values)
        self._asked_about = (payload, about)
        self._entries = set() if str(payload.get("capability_id") or "").startswith("calendar.") else {words(each["title"]) for each in self._coming({"calendar"})}
        enough = self.aloud and enough and len(about.split()) <= (MOST_OF_A_LETTER if _with_a_letter(payload) else MOST_TO_APPROVE)
        self.tell("asks", approval_text(payload))
        if not enough:
            if self.aloud:
                self.ears.say(["This one needs you at the screen."])
            self.withdrawn.clear()
            self._at_screen = True
            try:
                decision = self.decide(payload)
                self._wanted = "" if decision else self._wanted
                self._agreed = str(payload.get("capability_id") or "") if decision else self._agreed
                return False if self.withdrawn.is_set() else decision
            finally:
                self._at_screen = False
        again = later = False
        for attempt in self._tries():
            question = f"{'Still open: ' if self._again else ''}{about.rstrip('.')}. Shall I?" if attempt == 0 or again else "I come to that next. But first: shall I? Yes, or no?" if later else "Yes, or no?"
            token, self._token = self._token, None  # now a "no" is an answer and not a stop
            try:
                self._asking, self._early = True, False
                if not self.ears.say(pieces(question)):
                    if self._music_off:
                        continue
                    return False
                self._asking = False
                heard = self.hear(SAID_EARLY if self._early else ANSWER_WITHIN)
                if heard is None and self._early:
                    continue
            finally:
                self._asking = False
                self._token = token
            if heard is None:
                break
            asked = called(heard, self.name or "sakura")
            said = answer_of(heard if not asked else asked)
            if said is None and payload.get("capability_id") in (*LETTERS, "files.write") and KEEP_IT.fullmatch(words(asked or heard)):
                said = True
            self.tell("you", heard)
            if self._music_off or MUSIC_OFF.fullmatch(words(asked or heard)):
                self._music_off = True
                continue
            if (asked or self._all_mine) and (cancels_another(asked or heard, payload, about) or self._names_an_entry(words(asked or heard)) or ends_a_habit(asked or heard)):
                self.ears.say(["I leave that, then."])
                self._next = tidy(asked or heard)
                return False
            if amends(asked or heard):
                self._next, self._changes = tidy(asked or heard), True
                return False
            if (asked or self._all_mine) and CONSTRAINT.fullmatch(words(asked or heard)) and not re.search(r"\b(?:hear|understand|remember|see|believe) (?:you|that|it)\b", heard):
                self._next, self._changes = tidy(asked or heard), True
                if self._again or len(self._wanted.split()) < 4:  # "yes" or a question in between is not what this changes
                    self._wanted = about
                return False
            if NOT_THIS.fullmatch(words(asked or heard)):
                self._instead()
                return False
            if said is not None:
                self._agreed = str(payload.get("capability_id") or "") if said else self._agreed
                self._wanted = "" if said else self._wanted  # from here on it is being done: a change after that is a request of its own
                return said
            if BYE.fullmatch(words(asked or heard)):
                self._good_night = "night" in words(heard)
                self.ears.say(["I leave that, then."])
                self._next = "Goodbye."
                return False
            again = self._read_again = bool(WHAT.fullmatch(words(asked or heard)) or READS_IT.fullmatch(words(asked or heard)))
            plan = tidy(asked or heard)
            if self._all_mine and not again and len(plan.split()) > 3 and (said_events(plan) or told.trip(plan, city_today()) is not None):  # an appointment told meanwhile
                later = True
                self._after.append(plan)
                continue
            if not asked and self._all_mine and TELLS.match(words(heard)):
                later = True
                self._after.append(tidy(heard))  # "I read twenty pages today": no answer, and not lost
            other = asked or (heard if self._all_mine and (REQUESTS.match(words(heard)) or IT.fullmatch(words(heard))) else "")
            if other and not again and (len(other.split()) > 2 or IT.fullmatch(words(other)) or re.fullmatch(r"(?:what|who|where|when|how)(?:'s| is) (?!(?:that|this|it|he|she|wrong|up)\b)\w+", words(other))) and not ANSWERS.match(words(other)):  # something else, with her name or in a conversation: that is no yes, and it is not lost
                if QUESTION.match(words(other)) and not self._again and hasattr(self.session, "take_up"):  # only a question in between: what was asked is not off the table
                    self.ears.say(["We'll come back to that."])
                    self._unanswered = (str(payload.get("capability_id") or ""), dict(payload.get("args") or {}), f"Done: {about.rstrip('.')}.")
                else:
                    self.ears.say(["I leave that, then."])
                self._next = tidy(other)
                return False
            if attempt and not again and not asked and self._all_mine and ELSEWHERE.fullmatch(words(heard)) and not TELLS.match(words(heard)):
                self.ears.say(["I leave that, then."])
                self._next = tidy(heard)
                return False
        return False

    def _tries(self) -> Iterator[int]:
        """The question and one more time. Music that is to stop meanwhile stops, and then she asks from the beginning."""
        self._music_off = self._read_again = False
        attempt = read = 0
        while attempt < 2:
            yield attempt
            if self._read_again and read < 4:  # who wants to hear it once more has not used up a try
                self._read_again, read = False, read + 1
                continue
            attempt += 1
            while self._music_off:
                self._music_off, did = False, self._did
                self._now("player.control", {"action": "pause"}, "")
                self._did = did
                yield 0

    def _instead(self) -> None:
        """Somebody said no and more than that. What they say now is the next request."""
        token, self._token = self._token, None
        try:
            if self.ears.say(["All right, not that. How should it be?"]) and (heard := self.hear(ANSWER_WITHIN)):
                asked = called(heard, self.name or "sakura")
                text = tidy(asked or heard)
                if not NO.fullmatch(words(text)) or amends(text):
                    self._next = text
        finally:
            self._token = token

    # hearing

    def hear(self, timeout: float, anybody: bool = False) -> str | None:
        """The next thing somebody says to the end, or None when it stays quiet. `anybody`: also from far away, for who waits to be called."""
        until, parts = self.clock() + timeout, []
        latest = until  # a television alone does not keep her waiting
        while True:
            left = until - self.clock()
            event = self.ears.next(max(0.0, left)) if left > 0 else None
            if event is None:
                return " ".join(parts) or None
            if event["event"] == "gone":
                raise EOFError(event.get("about") or "the program for speech stopped")
            if event["event"] == "speech" and event.get("began", 0.0) <= self._dealt:
                continue  # its words were heard while she spoke. Waiting for them was half a minute of silence after an early yes
            if event["event"] == "speech":
                until = max(until, self.clock() + 35)  # somebody speaks: let them finish
            elif event["event"] == "heard" and not anybody and self._far(event):
                until = max(latest, self.clock() + 0.3) if not parts else self.clock()  # who spoke over it comes right after
            elif event["event"] == "heard":
                text = tidy(event["text"])
                named = self._called(event["text"]) is not None  # also "A secura", over music: else nobody knows how loud the owner is, and a song is the request
                if text and event.get("level") is not None and (not anybody or named):
                    self._near = event["level"] if named or self._near is None else max(self._near, event["level"])
                until = self.clock() + timeout if not text and not parts else self.clock()
                if text:
                    parts.append(text)
                    if HANGS.search(words(text)) and not ASKED.fullmatch(text) and len(parts) < 4:  # "Remind me to …" and a breath
                        parts[-1] = text.rstrip(".,?!… ")
                        until = self.clock() + 2.5

    # one request

    def answer(self, text: str) -> str:
        """Do one thing that was said. What Sakura answered."""
        before, rules = self._newest_reminder(), len(self.app.rules.rules)
        self._newest_before = before
        self._verses = VERSES.search(text) is not None
        said = self._answer(text)
        self._tuned()
        if not self._offered and self._next is None and (self._newest_reminder() > before or len(self.app.rules.rules) > rules) and (why := timer_is_off(self.app)):
            self._offer_to_wake(why)
        return said

    def _tuned(self) -> None:
        """Her voice as it is set now: what she says next is already spoken with it."""
        from .config import ConfigError
        from .ears import SPEED
        from .rules import load_rules

        if "undo.last" in self._did:
            with suppress(ConfigError, OSError):
                own_voice.refresh(self.app)
            self.app.rules = load_rules(self.app.paths.rules_path)
        self._expects()
        self.ears.voice, self.ears.speed = self.app.config.voice_voice, SPEED[self.app.config.voice_speed]

    def _expects(self) -> None:
        """The names of the owner's contacts, for the ears."""
        with suppress(OSError, sqlite3.Error):
            self.ears.expect(names_to_expect([each["name"] for each in self.app.contacts.list()] if self.app.contacts else []))

    def _newest_reminder(self) -> int:
        return self.app.db.conn.execute("SELECT coalesce(max(rowid), 0) FROM jobs WHERE kind = 'reminder'").fetchone()[0]

    def _offer_to_wake(self, why: str) -> None:
        """A promise that cannot be kept yet. It is said, and put right after a yes."""
        self._offered = True
        question = "But nothing wakes me when it is time, so it would not come yet. Shall I switch that on?"
        self.tell("sakura", f"{question} ({why})")
        if self.aloud:
            self.ears.say(pieces(question))
        heard = self.hear(ANSWER_WITHIN)
        if heard:
            self.tell("you", heard)
        if heard and answer_of(called(heard, self.name or "sakura") or heard):
            problem = switch_timer_on(self.app)
            done = f"That did not work: {problem}" if problem else "It is on. Your reminders and alarms will come."
        else:
            done = "Then it will not come. To switch it on later, type: sakura jobs on."
            if heard and answer_of(heard) is None and len(heard.split()) > 2:
                self._next, self._offered = tidy(heard), False  # neither yes nor no: asked again with the next reminder
                done = "It would not come yet. I ask you again."
        self.tell("sakura", done)
        if self.aloud:
            self.ears.say([done if len(done.split()) < 30 else "That did not work. The reason is on the screen."])

    def _spelled(self, text: str) -> str:
        """ "No, it's spelled K-I-R-A-N": the owner's name is said again as it is right. Of somebody else see `_put_right`."""
        if not (found := told.spelled(text)):
            self._own = told.own_name(text) or ("" if not self._changes else self._own)
            return text
        whose, letters = found
        old = self._own or (own_name(self.app) if whose == "my" else "")
        if whose not in ("", "my", "the") or not old and whose != "my":
            return text
        name = told.put_right(old, letters) if old else letters
        if name is None:
            return text
        self._changes, self._own = False, name
        return f"My name is {name}."

    def _put_right(self, letters: str) -> str | None:
        """The name of who was spoken of, letter by letter."""
        old, known = self._spoken_of, [each["name"] for each in self.app.contacts.list()] if self.app.contacts else []
        if not old or (name := told.put_right(old, letters)) is None:
            return None
        self._spoken_of = name
        if self._held:
            held, self._held = self._held, None
            return self._about(name, *held)
        if name in known:
            return f"{name}: that is how I have it."
        if old not in known:
            self._number_of = name
            return f"{name}. What is the number? Say, for example: the number is 984 123 4567."
        return self._now("contacts.edit", {"who": old, "field": "name", "value": name}, f"{old} is {name} now.")

    def _answer(self, text: str) -> str:
        text = self._spelled(text)
        plain = words(text)
        if AGAIN.fullmatch(plain) and self._last:
            if self.aloud:
                self.ears.say(self._last)
            return " ".join(self._last)
        if SLOWLY.fullmatch(plain) and self._last:  # this once: her speed stays as it is set
            if self.aloud:
                was, self.ears.speed = getattr(self.ears, "speed", 1.0), 0.75
                try:
                    self.ears.say(self._last)
                finally:
                    self.ears.speed = was
            return " ".join(self._last)
        if self._rest and (MORE.fullmatch(plain) or self._last[-1:] in ([GO_ON], [STILL_MORE]) and (YES.fullmatch(plain) or "read" in plain.split() and READS_IT.fullmatch(plain))):
            now, self._rest = portion(self._rest, 120)  # who says go on wants to hear it, and not two sentences
            now = [*now, STILL_MORE] if self._rest else now
            self._last = now
            if self.aloud:
                self.ears.say(now)
            return " ".join(now)
        self.tell("you", text)
        self._ahead, self._not_ahead = None, True
        self._agreed = ""
        self._before, self._turn = self._turn, self._last_change()
        try:
            done = self._first_aid(text)
            if done is None and danger(text) is None:  # "I took too many pills" is nothing to be noted down
                text = _reworded(text)  # for the instant answers and the model too
                done = self._at_once(text)
        except (EOFError, EarsError):
            raise
        except Exception as exc:  # as below: a fault in one answer must not end the conversation
            done = "Something went wrong inside me, and I stopped there. The reason is on the screen. You can go on."
            self.tell("sakura", f"Something went wrong in Sakura itself: {type(exc).__name__}: {exc}")
        if done is not None:
            self._changes, self._wanted = False, ""
            self._answers.append(done)
            self.tell("sakura", done)
            self.say(done)
            return done
        since = truth.newest(self.app)
        self._shown, self._token, self._told_to_wait, self._not_ahead = [], CancelToken(), False, False
        patience = threading.Timer(self.patience, self._one_moment, args=(self._token,))
        patience.daemon = True
        patience.start()
        try:
            result = self._ask(text, self._token)
        except (EOFError, EarsError):
            raise  # nobody can be heard any more
        except Exception as exc:  # a fault in one answer must not end the conversation
            self.tell("sakura", f"Something went wrong in Sakura itself: {type(exc).__name__}: {exc}")
            self.say("Something went wrong inside me, and I stopped there. The reason is on the screen. You can go on.")
            return "Something went wrong."
        finally:
            self._token, self._not_ahead = None, True
            patience.cancel()
        # What she writes before and after a tool comes without a space between.
        said = re.sub(r"(?<=[a-z][.!?])(?=[A-Z][a-z']* )", " ", "".join(self._shown)).strip() or result.answer or result.error or ""
        if result.status == "cancelled":
            if self._ahead is not None and (history := getattr(self.session, "history", None)) is not None:  # "how old do they get?" is about what was heard
                history.append(self.session.conversation_id, "assistant", f"{said} (The user broke in here.)", {})
            said = "Stopped."
        self._steps = max(self._steps, self._made_after(self._turn))  # three pictures that were moved in one plan go back together
        note = truth.correction(self.app, since, text, result.answer or said, result.steps) if result.status == "succeeded" and danger(text) is None else ""
        aloud = result.answer or said
        if note:
            said, aloud = f"{note} {truth.without_claims(said)}".strip(), truth.without_claims(aloud)
        self.tell("sakura", said)
        self._answers.append(said)
        if self._next is None and result.status != "cancelled":
            if result.status == "succeeded":
                self._say_rest(aloud, note)
            elif result.status == "denied" and result.error == "approval declined by user":
                self.say("Okay, I won't do that.")
            elif result.status in WITHOUT_A_MODEL:
                self.say(WITHOUT_A_MODEL[result.status])
            elif not self._said_ahead():
                pass  # somebody broke in
            elif len(said.split()) <= MOST_WHEN_IT_FAILS:
                self.say(said)
            else:
                self.say("That did not work. The reason is on the screen.")
        return said

    def _at_once(self, text: str) -> str | None:
        """Do what needs no thinking and no yes. None when this is something else."""
        self._since = self._last_change()
        text = re.sub(r"^(stop|pause)p?e?d(?= the (?:music|song|video)[.!]?$)", r"\1", text, flags=re.IGNORECASE)  # over music "stop the" is easily "stopped the"
        if (plain := ASKS_NICELY.sub("", text)) != text:
            text = plain.rstrip(" ?")
        if (kept := self._phrases(text)) is not None:
            self._did = []
            return self._remembered(text, kept)
        text = said.in_figures(text)
        if (day := said.which_day(text, city_today())) is not None:
            self._did = []
            return self._remembered(text, day)
        before, self._did = self._did, []
        was_timer, self._timed = self._timed, False
        self._last_file, self._file = self._file, None
        if before and words(text) in ("and do that", "on do that", "un do that"):  # right after something was done
            text = "undo that"
        if before == ["focus.start"] and UNDO.fullmatch(words(text)):
            return self._remembered(text, self._now("focus.stop", {"drop": True}, "") or "That did not work.")
        if (done := self._undo_that(text, before)) is not None:
            return self._remembered(text, done)
        if NOTHING.fullmatch(words(text)) and (last := self._last_said()) and ("?" not in last or OFFERS.search(last)):  # to "which of the two?" a no means something
            self._did = before
            return self._remembered(text, "All right.")
        if (both := self._both(text)) is not None:
            return self._remembered(text, both)
        if before in (["focus.quiet"], ["sound.mute"]) and (match := ON_OFF.fullmatch(words(text))) and (match["way"] == "off") == (before == ["focus.quiet"]):
            text = "turn off do not disturb" if before == ["focus.quiet"] else "unmute"
        if before and set(before) <= DONE_AT_ONCE and YES.fullmatch(words(text)):  # a model would take it for a yes to doing it once more
            self._did, self._turn = before, self._before  # "undo that" still means it
            return self._remembered(text, "It is done already.")
        if self._steps > 1:
            self._batch = (self._steps, self._last_change())
        self._steps = 1
        if loud := TOO_LOUD.fullmatch(words(text)):
            text = f"turn the volume {'down' if loud['how'] == 'loud' else 'up'}"
        rupees, instead = in_rupees(text)
        if instead and "$" not in rupees and (said.expense(rupees) or said.expenses(rupees) or said.lent(rupees)):
            done = self._plainly(rupees)
            if done and done.startswith("Noted"):  # nobody can tell from what was heard, so she says what she took it for
                return self._remembered(rupees, f"{done} If you meant {instead}, say so.")
            return None if done is None else self._remembered(rupees, done)
        if (done := self._plainly(text)) is not None:
            return self._remembered(text, done)
        if was_timer and before == ["reminder.set"] and (minutes := other_timer(text)) is not None and self._undo_that("undo that", before) not in (None, "The last change cannot be taken back."):
            text, self._did = f"set a timer for {minutes} minutes", []
        if (reminded := self._reminded) and before == ["reminder.set"] and (args := said.another_time(text, reminded)) and self._undo_that("undo that", before) not in (None, "The last change cannot be taken back.", "I left it as it is."):
            self._did = []
            return self._remembered(text, self._remind(args) or "That did not work.")
        self._reminded = None
        placed, self._placed = self._placed, None
        if placed and len(before) == 1 and before[0] in ("calendar.add_event", "calendar.move", "reminder.move") and (other := said.corrects(text, datetime.now())):
            if (one := self._still(placed)) and (done := self._shift(one, *other)) is not None:
                return self._remembered(text, done)
        if placed and (pushed := said.pushed(text)) and pushed[0].lower() in ("it", "that") and (one := self._still(placed)) and (done := self._push(one, pushed[1])) is not None:
            return self._remembered(text, done)
        if placed and (more := said.longer(text)) and more[0].lower() in ("it", "that") and (one := self._still(placed)) and (done := self._stretch(one, more[1])) is not None:
            return self._remembered(text, done)
        if (changed := self._timer_changed(text)) is not None:
            self._timed = True
            return self._remembered(text, changed)
        self._timed = named_timer(text, was_timer) is not None
        done = self._like_a_key(text, was_timer)
        return None if done is None else self._remembered(text, done)

    def _known(self, text: str) -> bool:
        """Whether this is something small that is done without a model. Nothing is done here."""
        if working.meant(words(text)) or level(text) or named_timer(text) or said.alarm(text) or said.reminder(text) or said.reminder(said.next_hour(text, datetime.now())) or said.event(text, datetime.now()) or said.expense(text):
            return True
        if found := said.for_a_list(text):
            return found[0].lower() == "shopping" or board_of(self.app, found[0]) is not None
        simple = [self.app.registry.get(each) for each in AT_ONCE if self.app.registry.has(each)]
        return find_match(re.sub(r"^please | please$|[.!]+$", "", tidy(A_LITTLE.sub("", text)).lower()), simple, require_ready=False) is not None

    def _both(self, text: str) -> str | None:
        """Two small things in one sentence, when each of them is known: "Turn the volume up and set a timer for ten minutes"."""
        for parts in said.two_things(text):
            if not self._known(parts[0]) or not (self._known(parts[1]) or said.event(parts[0], datetime.now()) and told.before_that(parts[1])):
                continue
            answers, since = [], self._last_change()
            for part in parts:
                self._steps = 1
                answer = self._plainly(part) or self._like_a_key(part)
                if answer is None:
                    if not answers:
                        return None
                    answer = f"But this is not done: {part}. Please say that once more."
                answers.append(answer)
            made = self.app.db.conn.execute("SELECT count(*) FROM undo_records WHERE id > ?", (since,)).fetchone()[0]
            self._steps = max(1, made)
            return " ".join(answers)
        return None

    def _like_a_key(self, text: str, was_timer: bool = False) -> str | None:
        """A timer, the sound, a window, a program: small things that run as soon as they are said."""
        if (found := named_timer(text, was_timer)) is not None:
            minutes, name = found
            named = f"{minutes} minute{'s' if minutes > 1 else ''}"
            wanted, args = "reminder.set", {"message": f"The timer for {'the ' + name if name else named} is over", "when": f"+{minutes}m"}
            done = f"{named[:1].upper()}{named[1:]} for the {name}, from now." if name else f"A timer for {named}, from now."
        elif set_to := level(text) or self._brighter(text):
            wanted, args = set_to
            done = f"{'Volume' if wanted == 'sound.set_volume' else 'Brightness'} {args['percent']} percent."  # thirty is easily heard as twenty
        else:
            if (at_desk := self._at_desk(text)) is not None:
                return at_desk
            text = A_LITTLE.sub("", text)
            simple = [self.app.registry.get(each) for each in AT_ONCE if self.app.registry.has(each)]
            if (opened := self._open(text)) is not None or (opened := self._play(text)) is not None:
                return opened
            plain = re.sub(r"^please | please$|[.!]+$", "", tidy(text).lower().rstrip(".!"))
            match = find_match(plain, simple, require_ready=False) or find_match(re.sub(rf"(?<=for )(?:{'|'.join(LONG)})$", lambda each: LONG[each[0]], plain), simple, require_ready=False)
            if match is None:
                return None
            wanted, args, done = match.capability.id, match.args, "Done."
        return self._now(wanted, args, done)

    def _remembered(self, text: str, done: str) -> str:
        """The model hears of it with the next question, so that "make it an hour instead" can be understood."""
        if "undo.last" not in self._did:  # two alarms that were skipped with one sentence come back together
            self._steps = max(self._steps, self._made_after(self._since))
        if (history := getattr(self.session, "history", None)) is not None:
            history.append(self.session.conversation_id, "user", text)
            made, self._made = self._made, ""  # "show it to me" is about this very file
            history.append(self.session.conversation_id, "assistant", f"{done} (The file: {made})" if made else done, {"tools": list(dict.fromkeys(self._did))})
        return done

    def _plainly(self, text: str) -> str | None:
        """A reminder, an expense or things for a list, said in plain words. It is done, she says what she understood, and "undo that" takes it back."""
        has = self.app.registry.has
        awaited, self._awaited = self._awaited, None
        topic, self._topic = self._topic, ""
        listed, self._listed = self._listed, REMINDERS.fullmatch(words(text)) is not None or WHICH_REMINDERS.fullmatch(words(text)) is not None
        if alarm.STOP.fullmatch(words(text)):
            if alarm.stop(self.app):
                return "It is off."
        if LEFT.fullmatch(words(text)):
            left = self._time_left()
            return None if left == "No timer is running." and "timer" not in words(text) else left
        if (work := working.meant(words(text))) and has(work[0]):
            return self._now(*work, "")
        if (so_far := working.running(self.app, words(text))) is not None:
            return so_far
        if (STILL.fullmatch(words(text)) or HOW_LONG_ON.fullmatch(words(text))) and (name := next((each for each in self._timers() if re.search(rf"\b{re.escape(each)}\b", words(text))), "")):
            return self._time_left(name)
        if (match := KEEPS.fullmatch(words(text))) and has("files.write"):
            return self._as_file(match["name"] or "")
        if (match := ALL_ON_LIST.fullmatch(words(text))) and has("todo.board_add") and (done := self._all_on_list(match["name"])) is not None:
            return done
        if MEMO.fullmatch(words(text)) and has("voice.keep"):
            return self._memo()
        if keys.DICTATES.fullmatch(words(text)) and has(keys.WRITE):
            return self._dictation()
        if (press := keys.meant(words(text))) and has(keys.PRESS):
            return self._keys(keys.PRESS, press)
        if (dictated := keys.dictated(text)) and has(keys.WRITE):
            return self._keys(keys.WRITE, {"text": dictated})
        if (do := stopwatch.meant(words(text))) and has(stopwatch.ID):
            return self._now(stopwatch.ID, {"do": do}, "")
        if ABOUT.fullmatch(words(text)):
            return ABILITIES
        if CANNOT.fullmatch(words(text)):
            return LIMITS
        if WORN_OUT.fullmatch(words(text)) and has("wellbeing.add"):
            return self._worn_out()
        if (asked := told.measures(text)) and (made := answer_now(self.app, asked)):
            return re.sub(r"\d+\.\d+", lambda each: f"{float(each[0]):.4g}" if float(each[0]) < 1000 else f"{float(each[0]):,.0f}", made.answer)
        if (errands := told.errands(text)) and has("records.add"):
            for index, each in enumerate(errands):
                if (answer := self._now("records.add", {"kind": "task", "title": each}, "")) != "":
                    self._steps = max(1, index)
                    return answer if index == 0 else f"Only the first {index} of {len(errands)} are noted. {answer or 'The next one needs a yes on the screen.'}"
            self._steps = len(errands)
            return f"On your to do list, {len(errands)} things: {', '.join(each[:1].lower() + each[1:] for each in errands)}."
        if (worked := told.worked(text)) and has("records.log"):
            what, minutes = worked
            kept = lambda: next((each for each in self.app.records.list("time") if each["title"].lower() == what.lower()), None)  # noqa: E731
            if new := kept() is None:
                if (answer := self._now("records.add", {"kind": "time", "title": what}, "")) != "":
                    return answer
            if (item := kept()) is None:
                return None
            self._steps = 2 if new else 1
            return self._now("records.log", {"what": str(item["id"]), "value": str(minutes)}, f"Noted: {told.span(timedelta(minutes=minutes))} for {what[:1].lower()}{what[1:]}, today.")
        if (own := said.own_note(text)) and has("memory.save"):
            return self._write_note(f"{own.rstrip('.!')}.")
        if (about := told.note_about(text)) and has("memory.save"):
            heard = self._heard(f"What shall I write about {next((each for each in ('the ', 'my ') if f' {each}{about.lower()}' in text.lower()), '').replace('my ', 'your ')}{about[0].lower()}{about[1:]}?")
            if heard is None or answer_of(heard) is False:
                return "All right, no note."
            return self._write_about(about, tidy(heard))
        if topic and (more := told.adds_to_note(text)) and has("memory.save"):
            return self._write_about(topic, more)
        if (about := told.reads_note(text)) and self.app.memory and (kept := [each["content"].partition(": ")[2] for each in self.app.memory.list("user", include_sensitive=False) if each["content"].lower().startswith(f"{about.lower()}: ")]):
            return f"{about}: {' '.join(kept)}"
        if (match := OFF_THE_LIST.fullmatch(words(text))) and (listed or match["named"]) and has("reminder.cancel"):
            rows = sorted(self._coming({"reminder", "alarm"}), key=lambda each: each["at"])
            if match["nth"] and listed:
                at = {"first": 0, "second": 1, "third": 2, "fourth": 3, "last": -1}[match["nth"]]
                if at < len(rows) and rows:
                    return self._call_off(rows[at])
            elif not match["nth"] and not rows:
                return "No reminder is set."
            elif not match["nth"] and len(rows) <= 5:
                return self._call_off(rows[0]) if len(rows) == 1 else self._call_all_off(rows)
        if self._debtor and HE_OWES.fullmatch(words(text)) and (owed := answer_now(self.app, f"how much does {self._debtor} owe me")):
            return owed.answer
        if SAD.fullmatch(words(text)):  # nobody who says this wants to give a number
            return "I am sorry to hear that. Do you want to tell me about it?"
        if waits := told.until(text, datetime.now()):
            what, when, timed = waits
            self._awaited = (what, when) if timed else None
            near = f"{when:%A %-d %B}{_year(when.astimezone())}"
            if not timed:
                days = (when.date() - date.today()).days
                return f"{days} day{'' if days == 1 else 's'}, until {near}." if days else "That is today."
            return f"{told.span(when - datetime.now())}, until {near if when.date() != date.today() else 'today'} at {when:%H:%M}."
        if awaited and (ahead := told.before_that(text)) and has("reminder.set"):
            what, when = awaited
            if (at := when - ahead) <= datetime.now():
                return f"That would be {at:%H:%M} on {at:%A}, and it is past already."
            name = f"{what[:1].upper()}{what[1:]}" if what else "What you wait for"
            return self._remind({"message": f"{name}, {when:%A} at {when:%H:%M}", "when": f"{at:%Y-%m-%d %H:%M}"})
        if (exact := self._asked(text)) is not None:
            return exact
        if self.app.captures is not None and (most := told.most(text, self.app.captures.export_expenses(), date.today())):
            return most
        if (paid := told.paid_now(text)) and has("money.spent") and not any(set(paid[0].lower().split()) - {"bill"} <= set(words(each["title"]).split()) for each in self.app.records.list("bill")):
            return self._now("money.spent", {"amount": paid[1], "what": paid[0]}, f"Noted: {paid[1]} rupees for {paid[0]}.")
        if (looked := self._back(text)) is not None:
            return looked
        if THANKS.fullmatch(words(text)):
            return "You're welcome."
        if WHO.fullmatch(words(text)):
            return "I am here, and all is well. What can I do?" if "how" in words(text) or "there" in words(text) else "I am Sakura, your assistant on this computer. Ask what I can do, if you like."
        if MORNING.fullmatch(words(text)) and (day := answer_now(self.app, "what do I have today")):
            return f"Good morning. {day.answer}"
        if words(text) in ("playing", "was playing", "is playing") and (song := answer_now(self.app, "what is playing")):  # the beginning is easily lost over music
            return song.answer
        if letters := said.spelling(text):
            return letters
        if (args := own_voice.wanted(text, self.app.config)) and has("voice.set"):
            if getattr(self.app.config, f"voice_{args['setting']}") == args["value"]:  # no change, so "undo that" still means the one before
                return own_voice.answer(None, args, {**args, "same": True})
            return self._now("voice.set", args, "")
        if (both := said.each_day_and_also(text)) and has("time.every") and all(each_day.known(want) for one in both for want in one["wants"]):
            told_ = []
            for one in both:
                told_.append(self._now("time.every", one, "") or "The next one needs a yes on the screen.")
            return " ".join(told_)
        if (args := said.each_day(text)) and has("time.every") and all(each_day.known(each) for each in args["wants"]):
            return self._now("time.every", args, "")
        if (what := said.no_longer(text)) and has("time.not_every") and each_day.known(what):
            return self._now("time.not_every", {"what": what}, f"I no longer show you {each_day.known(what)[0]} by myself.")  # type: ignore[index]
        if (when := said.again_later(text)) and has("reminder.set") and (what := self._just_rang()):
            plain = f"Remind me {when} to {what}"
            if args := said.reminder(plain) or said.reminder(said.next_hour(plain, datetime.now())):
                return self._remind({**args, "message": what})
        if (what := said.reminder_when(text)) and (one := self._the_one(f"{what} reminder")):
            return f"{one['title']}: {_told(one['at'].astimezone(timezone.utc).isoformat())}{', and it repeats' if one['repeats'] else ''}."
        if (match := DAY_OFF.fullmatch(words(text))) and has("reminder.cancel"):
            return self._day_off(match["a"] or match["b"])
        if (match := NO_ALARM.fullmatch(words(text))) and has("reminder.cancel"):
            return self._no_alarm(match["a"] or match["b"] or match["c"] or match["d"], "alarm" in (match["one"], match["one2"]))
        if (what := said.remind_no_more(text)) and has("reminder.cancel") and (one := self._the_one(f"{what} reminder")):
            return self._call_off(one)
        if (several_ := said.reminders(text, datetime.now())) is not None and has("reminder.set"):
            return self._remind_all(several_) if several_ else None
        if said.NO_HOLIDAYS.search(text) and has("reminder.set"):
            plain = said.NO_HOLIDAYS.sub("", text)
            found = said.alarm(plain) or said.reminder(plain)
            if not found or not found.get("every"):
                return None  # the model has the whole sentence
            before = len(self.app.jobs.list("scheduled", limit=500))
            answer = self._remind({**found, "no_holidays": True})
            return f"Nothing is set: {answer.rstrip('.')}." if answer and len(self.app.jobs.list("scheduled", limit=500)) == before else answer
        if (args := said.alarm(text) or said.reminder(text) or said.reminder(said.next_hour(text, datetime.now()))) and has("reminder.set"):
            return self._remind(args)
        if (both := said.bare_alarm(text, datetime.now())) and has("reminder.set"):
            heard = self._heard(f"For {' or '.join(f'{moment:%-H:%M} {name}' for name, moment in both)}?")
            if (moment := said.which_of(heard, both) if heard else None) is None:
                return "No alarm is set. Say, for example: set an alarm for half past six in the evening."
            return self._remind({"message": "Alarm", "when": moment.astimezone().isoformat(timespec="seconds"), "alarm": True})
        if (later := said.unseen(text)) and has("reminder.set"):
            what, moment = later
            told_ = " ".join({"my": "your", "me": "you", "i": "you"}.get(each.lower(), each) for each in what.split())
            heard = self._heard(f"I cannot tell {moment.replace('if ', 'whether ', 1) if moment.startswith('if ') else moment}. At what time shall I remind you to {told_}?")
            if heard is None or answer_of(heard) is False:
                return "All right, no reminder."
            at = re.sub(r"[.!?]+$", "", tidy(heard)).strip()
            for each in (at, f"at {at}"):
                plain = f"Remind me {each[:1].lower()}{each[1:]} to {what}"
                if args := said.reminder(plain) or said.reminder(said.next_hour(plain, datetime.now())):
                    return self._remind(args)
            return f"I heard no time in that, so nothing is set. Say, for example: remind me at five to {what}."
        several = said.events(text, datetime.now()) if has("calendar.add_event") and self.app.calendar is not None else None
        if several and all(named := [self._with_whom(each) for each in several]):
            several = [each for each in named if each]
            for index, args in enumerate(several):
                if (answer := self._now("calendar.add_event", dict(args), "")) != "":
                    self._steps = max(1, index)
                    return answer if index == 0 else f"Only the first {index} of {len(several)} are in the calendar. {answer or 'The next one needs a yes on the screen.'}"
            self._steps = len(several)
            day = datetime.fromisoformat(several[0]["start"])
            return f"In the calendar for {day:%A %-d %B}{_year(day.astimezone())}: " + ", ".join(f"{each['summary']} at {each['start'][11:16]}" for each in several) + "."
        if (trip := told.trip(text, city_today())) and has("records.add"):
            where, first, last = trip
            return self._now("records.add", {"kind": "trip", "title": where, "fields": json.dumps({"from": first.isoformat(), "until": last.isoformat()})}, f"Noted: your trip to {where}, {first:%A %-d %B} to {last:%A %-d %B}{_year(datetime(last.year, last.month, last.day).astimezone())}.")
        if (args := said.event(text, datetime.now()) or said.repeating(text, datetime.now()) or said.blocks(text, datetime.now())) and has("calendar.add_event") and self.app.calendar is not None:
            return self._enter(args)
        if (what := said.alarm_off(text) or said.cancels(text)) and (one := self._the_one(what)):
            return self._call_off(one)
        if (at := said.alarm_to(text, datetime.now())) and (one := self._the_one("the alarm")) and (done := self._shift(one, *at)) is not None:
            return done
        if (pushed := said.pushed(text)) and (one := self._the_one(pushed[0])) and (done := self._push(one, pushed[1])) is not None:
            return done
        if (more := said.longer(text)) and (one := self._the_one(more[0])) and (done := self._stretch(one, more[1])) is not None:
            return done
        if moved := said.moves(text, datetime.now()):
            if (one := self._the_one(moved[0])) and (done := self._shift(one, moved[1], moved[2])) is not None:
                return done
            if one is None and moved[1] and not moved[2] and has("records.edit") and (task_ := self._task(moved[0])):
                return self._now("records.edit", {"what": str(task_["id"]), "due": moved[1].isoformat()}, f"{task_['title']}: by {moved[1]:%A %-d %B}{_year(datetime(moved[1].year, moved[1].month, moved[1].day))} now.")
        if (args := said.later(text)) and args["what"] != "sleep" and has("time.later"):  # sleep stops the alarms too, so it takes a yes
            done = self._now("time.later", args, "")
            if done == "":
                made = [each for each in planned_acts(self.app.executor.context()) if each["act"] == args["what"]]
                return f"I will {made[-1]['message']} {_told(made[-1]['at'])}." if made else "It is planned."
            return done
        if (args := said.expense(text)) and has("money.spent"):
            return self._now("money.spent", args, f"Noted: {args['amount']} rupees for {args['what']}{', yesterday' if args.get('day') else ''}.")
        if has("records.add") and has("records.log") and (saving := self._saving(text)) is not None:
            return saving
        if (several_debts := said.debts(text)) and has("records.add"):
            noted = []
            for each in several_debts:
                name = self._as_known(each["title"])
                fields = {**each["fields"], "who": name}
                if (answer := self._now("records.add", {**each, "title": name, "fields": json.dumps(fields)}, "")) != "":
                    return f"{f'Only the first {len(noted)} of {len(several_debts)} are noted. ' if noted else ''}{answer or 'The next one needs a yes on the screen.'}" if noted or answer else None
                noted.append(f"{name} owes you {fields['amount']}" if fields["direction"] == "to me" else f"you owe {name} {fields['amount']}")
            return f"Noted: {' and '.join([', '.join(noted[:-1]), noted[-1]])} rupees."
        if (drawn := told.made_up(text)) and has("records.add"):
            return self._now("records.add", {"kind": "figure", "title": drawn[0], "fields": json.dumps({"looks": drawn[1]})}, f"Noted. From now on {drawn[0]} looks the same in every picture. Say, for example: draw {drawn[0]} on a beach.")
        if (args := said.lent(text)) and has("records.add"):
            name = self._as_known(args["title"])
            self._debtor = name if args["fields"]["direction"] == "to me" else ""
            args = {**args, "title": name, "fields": {**args["fields"], "who": name}}
            done = f"{args['title']} owes you {args['fields']['amount']}" if args["fields"]["direction"] == "to me" else f"you owe {args['title']} {args['fields']['amount']}"
            when = f", to be paid back by {parse_day(args['due'], city_today()):%A %-d %B}" if args.get("due") else ""
            return self._now("records.add", {**args, "fields": json.dumps(args["fields"])}, f"Noted: {done} rupees{when}.")
        if (back := said.paid_back(text)) and has("records.log") and (item := self._debt(*back)):
            back = (*back[:2], back[2] or item["open_amount"])  # "Bikash paid me back": all of it
            left = item["open_amount"] - back[2]
            mine = item["fields"]["direction"] == "to me"
            self._debtor = str(item["fields"].get("who") or item["title"]) if mine else ""
            return self._now("records.log", {"what": str(item["id"]), "value": str(back[2])}, f"Noted: {back[2]} rupees {'back from' if mine else 'paid back to'} {item['title']}. {f'{left:g} are still open.' if left else 'All of it is settled.'}")
        if (several := said.expenses(text)) and has("money.spent"):
            for index, each in enumerate(several):
                if (answer := self._now("money.spent", each, "")) != "":
                    self._steps = max(1, index)
                    return answer if index == 0 else f"Only the first {index} of {len(several)} expenses are noted. {answer or 'The next one needs a yes on the screen.'}"
            self._steps = len(several)
            noted = [f"{each['amount']} rupees for {each['what']}" for each in several]
            return f"Noted: {' and '.join(noted)}."
        if (found := said.off_a_list(text)) and found[0].lower() in TO_DO_LIST and has("records.close") and not any(board_of(self.app, each) for each in TO_DO_LIST) and (task_ := self._task(found[1], coming=False)):
            ticked = re.match(r"(?:please )?(?:tick|cross)\b", words(text)) is not None  # that is done, and the rest is only gone
            return self._now("records.log" if ticked else "records.close", {"what": str(task_["id"])}, f"{'Done' if ticked else 'Off your to do list'}: {task_['title'][:1].lower()}{task_['title'][1:]}.")
        if (found := said.off_a_list(text)) and has("todo.board_done") and (where := self._list_with(*found) or (self._list_with(*found, loosely=True) if re.search(r"\b(?:off|from)\b", text, re.I) else None)):
            name, thing = where
            return self._now("todo.board_done", {"what": thing, "name": name}, f"{thing[:1].upper()}{thing[1:]}: off your {name} list.")
        if found and (things := said.got(f"I bought {found[1]}"))[1:] and has("todo.board_done") and all(places := [self._list_with(found[0], each) for each in things]):  # "bread and eggs"
            return self._tick_off(places)
        if (things := said.got(text)) and has("todo.board_done") and all(places := [self._list_with("", each) for each in things]):
            return self._tick_off(places)
        listed = said.to_do(text)
        if listed and has("records.add") and not any(board_of(self.app, each) for each in TO_DO_LIST):  # a list of that name is the owner's own, and goes first
            if (dated := task(f"I need to {listed}", city_today())) is None:
                listed = listed[:1].upper() + listed[1:]
                return self._now("records.add", {"kind": "task", "title": listed}, f"On your to do list: {listed[:1].lower()}{listed[1:]}.")
        else:
            dated = None
        if (found := dated or task(text, city_today())) and has("records.add"):
            what, day = found
            return self._now("records.add", {"kind": "task", "title": what, "due": day.isoformat()}, f"Noted as a task: {what[:1].lower()}{what[1:]}, by {day:%A %-d %B}.")
        if has("records.log") and (open_ := [each for each in self.app.records.list("task") if not each["closed_at"]]) and (title := finished(text, [each["title"] for each in open_])):
            [item] = [each for each in open_ if each["title"] == title]
            return self._now("records.log", {"what": str(item["id"])}, f"Done: {title[:1].lower()}{title[1:]}.")
        if (what := said.is_done(text)) and has("records.log") and (item := self._task(what, coming=False)):
            return self._now("records.log", {"what": str(item["id"])}, f"Done: {item['title'][:1].lower()}{item['title'][1:]}.")
        if (again := told.chore(text)) and has("records.add") and not self._chore(again[0]):
            count, unit = again[1][:-1], {"d": "day", "w": "week", "m": "month", "y": "year"}[again[1][-1]]
            done = self._now("records.add", {"kind": "routine", "title": again[0], "every": again[1]},
                             f"Noted: {again[0][:1].lower()}{again[0][1:]}, every {f'{count} {unit}s' if count != '1' else unit}. When it is done, tell me, and I count from there.")
            return self._offer_due(done) if done and done.startswith("Noted") else done
        if (touch := told.in_touch(text)) and has("records.log"):
            title, did, before = touch
            same = [each for each in self.app.records.list("routine") if not each["closed_at"] and each["title"].casefold() == title.casefold()]
            args = {"what": str(same[0]["id"]) if same else title, **({} if same else {"kind": "routine"}), **({"on": "yesterday"} if before else {})}
            if (done := self._now("records.log", args, "")) != "":
                return done
            day = city_today() - timedelta(days=before)
            who = title.split(" ", 1)[1].casefold()
            cards = [each for each in self.app.contacts.list() if who in (name.casefold() for name in (each["name"], each["name"].split()[0], *each["aliases"], *(f"my {alias}" for alias in each["aliases"])))] if self.app.contacts is not None else []
            if len(cards) == 1 and (cards[0]["last_contacted"] or "") < day.isoformat() and has("contacts.edit"):  # two of that name: it stays with the note
                self._now("contacts.edit", {"who": cards[0]["name"], "field": "last_spoke", "value": day.isoformat()}, "")
            return f"Noted: you {did.replace(' my ', ' your ', 1)} {'yesterday' if before else 'today'}."
        if (ask := told.about_chore(text)) and (kept := self._chore(ask[1]) or self._chore(finished(f"I {ask[1]}", [each["title"] for each in self.app.records.list("routine")]) or "?")):
            return self._chore_told(kept, ask[0])
        if has("records.log") and (due := self.app.records.list("routine")) and (title := finished(text, [each["title"] for each in due if not each["closed_at"]])) and (kept := self._chore(title)):
            done = self._now("records.log", {"what": str(kept["id"])}, "")
            return done if done != "" else f"Noted: {title[:1].lower()}{title[1:]}, done today. {self._chore_told(self._chore(title) or kept, 'next')}"
        if (found := told.spelled(text)) and has("contacts.edit") and (done := self._put_right(found[1])):
            return done
        if (name := told.new_contact(text)) and has("contacts.edit") and self.app.contacts is not None:
            self._spoken_of, self._held, self._number_of = name, None, name
            known = name in [each["name"] for each in self.app.contacts.list()]
            return f"{name} is in your contacts already." if known else f"{name}. What is the number? Say, for example: the number is 984 123 4567. If I have the name wrong, spell it."
        whose, self._number_of = self._number_of, ""
        if whose and (match := re.fullmatch(r"(?:(?:the|it'?s|it is|that'?s) )?(?:(?:the )?number(?:'s| is)? )?((?:\+|plus )?\d[\d ,-]{5,22}\d)[.!]?", text, re.I)):
            text = f"{whose}'s number is {match[1]}"
        if (found := told.phone(text)) and has("contacts.edit") and (done := self._about(found[0], "phone", found[1], f"number is {found[1]}")):
            return done
        if (found := told.mail(text)) and has("contacts.edit") and (done := self._about(found[0], "email", found[1], f"mail address is {found[1]}")):
            return done
        if (born := told.birthday(text, city_today())) and has("contacts.edit") and (done := self._about(born[0], "birthday", f"{born[1]:%m-%d}", f"birthday is {born[1]:%-d %B}")):
            return done
        if (bill := told.bill(text, city_today())) and has("records.add"):
            what, amount, day = bill
            if any(each["title"].lower() == what.lower() and not each["closed_at"] for each in self.app.records.list("bill")):
                return None  # the model asks what is to change
            return self._now("records.add", {"kind": "bill", "title": what, "due": day.isoformat(), **({"fields": json.dumps({"amount": f"{amount:g}"})} if amount else {})},
                             f"Noted: the {what[:1].lower()}{what[1:]}{f', {amount:g} rupees' if amount else ''}, due {day:%A %-d %B}{_year(datetime(day.year, day.month, day.day))}, and then every month.")
        if (what := told.paid(text)) and has("records.log"):
            due = [each for each in self.app.records.list("bill") if not each["closed_at"] and set(what.split()) <= set(each["title"].lower().split())]
            if len(due) == 1:
                return self._now("records.log", {"what": str(due[0]["id"])}, f"Noted: {due[0]['title'][:1].lower()}{due[0]['title'][1:]}, paid.")
        medicines = {each["title"].lower(): each for each in self.app.records.list("medicine") if not each["closed_at"]}
        if (dose := told.took(text, set(medicines))) and has("records.log"):
            what, count = dose
            kept = medicines.get(what.lower())
            done = self._now("records.log", {"what": str(kept["id"]) if kept else what, **({"value": f"{count:g}"} if count != 1 else {}), **({} if kept else {"kind": "medicine"})}, "")
            return done if done != "" else f"Noted: {kept['title'] if kept else what.lower()}{f', {count:g} of them' if count != 1 else ''}, taken at {datetime.now():%-H:%M}."
        if (what := told.last_dose(text, set(medicines))) is not None:
            return self._last_dose(what, medicines.get(what.lower()))
        if (did := told.counted(text)) and has("records.log"):
            return self._counted(*did)
        if (what := told.habit(text)) and has("records.log") and not ((kept := self._measure(what)) and kept["kind"] == "measure"):
            return self._went(what)
        if (often_ := told.how_often(text)) and (kept := self._measure(often_[0])):
            return self._how_often(kept, often_[1])
        if (what := told.went(text)) and has("records.log"):
            return self._went(what)
        if (name := told.own_name(text)) and name == own_name(self.app):
            return f"I know, {name.split()[0]}."
        if told.asks_own_name(text) and (name := own_name(self.app)):
            return f"Your name is {name}."
        if asked_for := told.moves_done(text):
            return self._moves_done(*asked_for)
        if (what := told.how_much(text)) and (kept := self._measure(what)):
            return self._sum(what, kept)
        if phrase := phrases.asked(text):
            return phrases.answer(phrase)
        if (hours := said.slept(text)) and has("wellbeing.add"):
            return self._slept(hours)
        if (kilos := said.weigh(text)) and has("records.log"):
            return self._now("records.log", {"what": "Weight", "value": f"{kilos:g}", "kind": "measure"}, f"Noted: {kilos:g} kilos.")
        if said.WEIGHED.fullmatch(words(text)) and has("records.last"):
            last = next((each["last"] for each in self.app.records.list("measure") if each["title"].lower() == "weight" and each["last"]), None)
            return f"{last['value']:g} kilos, on {date.fromisoformat(last['on_date']):%A %-d %B}." if last and last["value"] is not None else "Your weight is not noted yet. Say: I weigh, and the kilos."
        if (what := said.took(text)) and has("records.log"):
            fits = [each for each in self.app.records.list("medicine") if not each["closed_at"] and set(re.findall(r"\w+", what)) <= set(re.findall(r"\w+", each["title"].lower()))]
            if len(fits) == 1:
                return self._now("records.log", {"what": str(fits[0]["id"])}, f"Noted: {fits[0]['title']}, taken.")
        if (cleared := said.cleared(text)) is not None and has("todo.board_done"):
            lists = [list_meant(self.app, cleared)] if cleared else sorted(_boards(self.app).glob("*.txt"))
            full = [found for each in lists if each and not each.is_symlink() and (found := board(self.app, each.stem))["open"]]
            if cleared and lists[0] and not full:
                return f"Your {lists[0].stem} list is empty already."
            if len(full) == 1:
                [found] = full
                return self._now("todo.board_done", {"what": "everything", "name": found["name"]}, f"Your {found['name']} list is empty now. Off it: {', '.join(found['open'])}.")
        if (name := said.an_empty_list(text)) and has("todo.board_add"):
            if there := list_meant(self.app, name):
                return f"You have a {there.stem} list already."
            self._new_list = name.lower()
            return f"What goes on the {name} list first? Say, for example: add a pen to the {name} list."
        if (what := said.ran_out(text)) and has("todo.board_add"):
            if self._list_with("shopping", what):
                return f"{what[:1].upper()}{what[1:]} {_is_or_are(what)} on your shopping list already."
            text = f"add {what} to my shopping list"
        begun = said.a_new_list(text)
        if (found := begun or said.for_a_list(text)) and has("todo.board_add") and (begun or found[0].lower() in ("shopping", self._new_list) or board_of(self.app, found[0])):
            name, things = found
            self._new_list = ""
            name = name[:1].upper() + name[1:]
            for index, each in enumerate(things):
                answer = self._now("todo.board_add", {"what": each, "name": name}, "")
                if answer != "":  # what is on the list already is not said twice
                    return answer if index == 0 else f"Only {', '.join(things[:index])} went on the list. {answer or 'The next one needs a yes on the screen.'}"
            self._steps = len(things)
            both = f"{', '.join(things[:-1]) + ' and ' if things[1:] else ''}{things[-1]}"
            return f"{both[:1].upper()}{both[1:]} {'are' if things[1:] else _is_or_are(things[0])} on your {name} list."
        return self._with_a_file(text)

    def _asked(self, text: str) -> str | None:
        """What is only counted, or looked up in what is kept here."""
        if (counted := asked.settled(text) or asked.reckoned(text, date.today()) or asked.sunset(text, date.today())) is not None:
            return counted
        if self.app.captures is not None and (spent := asked.spent(text, self.app.captures.export_expenses(), date.today())):
            return spent
        if self.app.registry.has("records.log") and (owed := asked.owed(text, self.app.records.list("owed"))):
            return owed
        if (found := asked.on_a_list(text)) and self.app.registry.has("todo.board_add"):
            what, name = found
            if where := self._list_with(name, what) or (self._list_with(name, what, loosely=True) if what else None):
                return f"Yes, {where[1]} {_is_or_are(where[1])} on your {where[0]} list."
            there = list_meant(self.app, name or "shopping")
            open_ = board(self.app, there.stem)["open"] if there and not there.is_symlink() else []
            if not what:
                return f"On your {there.stem if there else 'Shopping'} list: {', '.join(open_)}." if open_ else "Nothing is on your shopping list."
            if not name or there:
                return f"No, {what} {_is_or_are(what)} not on {'any list' if not name else f'your {there.stem} list'}."  # type: ignore[union-attr]
        return asked.when_is(text, self._coming({"calendar"}), datetime.now())

    def _measure(self, what: str) -> dict[str, Any] | None:
        return next((each for kind in ("measure", "habit") for each in self.app.records.list(kind) if each["title"].lower() == what.lower() and not each["closed_at"]), None)

    def _counted(self, what: str, count: float, unit: str) -> str | None:
        kept = self._measure(what)
        done = self._now("records.log", {"what": str(kept["id"]) if kept else what, "value": f"{count:g}", "note": unit, **({} if kept else {"kind": "measure"})}, "")
        return done if done != "" else f"Noted: {told.units(count, unit)}{' of ' + what.lower() if unit not in ('kilometre', 'step', what.lower().removesuffix('s'), 'crunch') else ''}. {self._sum(what, self._measure(what))}"

    def _chore(self, what: str) -> dict[str, Any] | None:
        kept = [each for each in self.app.records.list("routine") if not each["closed_at"]]
        title = told.the_chore(what, [each["title"] for each in kept])
        return next((each for each in kept if each["title"] == title), None)

    def _offer_due(self, done: str) -> str:
        """A chore is of no use when nobody says that it is due. She offers it with the first one, and never again."""
        if not self.app.registry.has("time.every") or len(self.app.records.list("routine")) != 1 or any(rule.run == "records.due" for rule in self.app.rules.rules.values() if rule.do == "run"):
            return done
        if not self._really(f"{done} Shall I tell you every morning at eight what is due?"):
            return "All right." if self._next else "All right. You can always ask: what is due this week?"
        return self._now("time.every", {"wants": ["what is due"], "days": "day", "at": "08:00"}, "") or "That did not work."

    def _chore_told(self, kept: dict[str, Any], which: str) -> str:
        named = kept["last"]["on_date"] if which == "last" and kept["last"] else kept["next_due"] if which == "next" else None
        if not named and which == "next" and kept["last"]:
            return f"There is no fixed time for that. {self._chore_told(kept, 'last')}"
        if not named:
            return "Nothing is noted for that yet. When you have done it, just say so."
        day = date.fromisoformat(named)
        away = (day - city_today()).days
        if which == "next" and away < 0:
            return f"It is {-away} day{'' if away == -1 else 's'} late: it was due on {day:%A %-d %B}."
        when = {-1: "yesterday", 0: "today", 1: "tomorrow"}.get(away, f"on {day:%A %-d %B}")
        return f"{'The last time was' if which == 'last' else 'Next'} {when}{f', {-away} days ago' if away < -1 else ''}."

    def _last_dose(self, what: str, kept: dict[str, Any] | None) -> str:
        entries = self.app.records.log_of(kept["id"]) if kept else []
        if not entries:
            return f"No {what.lower()} is noted here. That does not mean that you took none."
        last = max(entries, key=lambda each: (each["on_date"], each["created_at"]))
        noted, day = datetime.fromisoformat(last["created_at"]).astimezone(), date.fromisoformat(last["on_date"])
        when = {0: "Today", -1: "Yesterday"}.get((day - city_today()).days, f"On {day:%A %-d %B}")
        today = sum(each["value"] or 1 for each in entries if each["on_date"] == city_today().isoformat())
        return f"{when}{f' at {noted:%-H:%M}' if noted.date() == day else ''}: {what.lower()}." + (f" That makes {today:g} today." if today > 1 else "")

    def _went(self, what: str) -> str | None:
        kept = self._measure(what)
        if kept and kept["kind"] == "measure":  # an entry there needs its number
            return f"How far was it? Say, for example: {told.EXAMPLE[what]}."
        return self._now("records.log", {"what": str(kept["id"]) if kept else what, **({} if kept else {"kind": "habit"})}, f"Noted: {what.lower()}, today.")

    def _how_often(self, kept: dict[str, Any], when: str) -> str:
        first, last = asked.window(when, date.today())
        days = {each["on_date"] for each in self.app.records.log_of(kept["id"]) if first.isoformat() <= each["on_date"] <= last.isoformat()}
        return f"{kept['title']}: on {len(days)} day{'' if len(days) == 1 else 's'} {when}."

    def _moves_done(self, unit: str, when: str) -> str:
        many = told.units(2, unit).split(" ", 1)[1]
        kept, today = self._measure(many.capitalize()), city_today()
        first = {"today": today, "this week": today - timedelta(days=today.weekday())}.get(when, today.replace(day=1))
        rows = [each for each in self.app.records.log_of(kept["id"]) if each["on_date"] >= first.isoformat() and each["value"]] if kept else []
        days = len({each["on_date"] for each in rows})
        return f"{told.units(sum(each['value'] for each in rows), unit)} {when}{f', on {days} days' if days > 1 else ''}." if rows else f"No {many} are noted {'for today' if when == 'today' else when}. Say: I did 20 {many}."

    def _sum(self, what: str, kept: dict[str, Any] | None) -> str:
        today = [each for each in self.app.records.log_of(kept["id"]) if each["on_date"] == city_today().isoformat() and each["value"]] if kept else []
        names = {each["note"] for each in today}
        if len(names) > 1 or not today:
            return f"Several kinds of {what.lower()} are noted today." if today else f"No {what.lower()} is noted for today."
        return f"{told.units(sum(each['value'] for each in today), names.pop() or 'time')} today."

    def _about(self, who: str, field: str, value: str, says: str) -> str | None:
        """Something about a person. Whose name is new is asked for: a recogniser spells a strange name as it likes."""
        name = who or self._spoken_of
        if not name or self.app.contacts is None:
            return None  # the model may know who "her" is
        known = [each["name"] for each in self.app.contacts.list()]
        if name not in known and (near := [each for each in known if each.lower() == name.lower() or each.split()[0].lower() == name.lower()]):
            if len(near) > 1:
                return None
            name = near[0]
        elif name not in known:
            name = closest(name, known) or name
        if name not in known and not self._really(f"{name} is not in your contacts yet. A new contact, and the {says}. Shall I?"):
            self._spoken_of, self._held = name, (field, value, says)
            if self._next and (again := told.spelled(self._next)):
                self._next = None
                return self._put_right(again[1]) or "I left it as it is."
            return "I left it as it is."
        self._held = None
        done = self._now("contacts.edit", {"who": name, "field": field, "value": value}, f"Noted: {name}'s {says}.")
        self._spoken_of = name
        return done

    def _with_a_file(self, text: str) -> str | None:
        """A file that its name makes plain. She says which one she found, and asks, but nobody waits for a model."""
        before = self._last_file
        if (chosen := filed.nth(text, list(self._answers), Path.home())) is not None:
            text, before = chosen
        meant = filed.wanted(text, Path.home(), before)
        if meant is None or not self.app.registry.has(meant.tool):
            return None
        capability, ctx = self.app.registry.get(meant.tool), self.app.executor.context()
        try:
            args = capability.prepare(meant.args, str(Path.home()))
            shown = capability.preview(args, ctx)
        except (CapabilityError, ValueError):
            return None  # the model says what stands in the way, and what else could be done
        for name in ("path", "folder"):  # "Household.xlsx in Documents", and not the whole path
            if args.get(name):
                shown = {**shown, "effect": str(shown.get("effect") or "").replace(args[name], _placed(args[name]))}
        changes = capability.changes
        if changes and not self._really(f"{approval_words({'capability_id': meant.tool, 'preview': shown, 'args': {}}).rstrip('.')}. Shall I?"):
            return "I left it as it is."
        self._did.append(meant.tool)
        result = self.app.executor.execute(meant.tool, args, actor="user", source="deterministic", ctx=ctx)
        if result.status == "approval_required":
            return None
        if not result.ok:
            return result.error or "That did not work."
        output = result.output or {}
        made = output.get("to") or output.get("file") or output.get("path") or args["path"]
        self._file = Path(str(made))
        told = capability.answer_fn(ctx, args, output) if capability.answer_fn else "Done."
        return spoken(" ".join(told) if isinstance(told, list) else str(told))

    def _list_with(self, name: str, thing: str, loosely: bool = False) -> tuple[str, str] | None:
        """The one list on which this is still open, and the thing as it is written there. `loosely`: "the balloons" are "Balloons and decorations" too."""
        meant = {each.rstrip("s") for each in words(thing).split()}
        found = []
        for each in filter(None, [list_meant(self.app, name)] if name else sorted(_boards(self.app).glob("*.txt"))):
            if not each.is_symlink():
                found += [(each.stem, one) for one in board(self.app, each.stem)["open"] if one.lower() == thing.lower() or loosely and meant <= {word.rstrip("s") for word in words(one).split()}]
        return found[0] if len(found) == 1 else None

    def _as_known(self, name: str) -> str:
        """The name of somebody she knows, when it was heard a little differently: "Bacash" is Bikash."""
        known = {str(each["fields"].get("who", "")) for each in self.app.records.list("owed")} | {each["name"].split()[0] for each in self.app.contacts.list() if each["name"].strip()}
        return name if name in known else closest(name, sorted(known), least=0.8) or name

    def _debt(self, who: str, direction: str, amount: int) -> dict[str, Any] | None:
        """The one open debt that fits. With none or several the model asks."""
        rows = [each for each in self.app.records.list("owed") if each["fields"].get("direction") == direction and each["fields"].get("currency", "NPR") == "NPR" and (each.get("open_amount") or 0) > 0]
        who = self._as_known(who) if who else ""
        rows = [each for each in rows if not who or who.lower() in (str(each["fields"].get("who", "")).lower(), str(each["title"]).lower())]
        return rows[0] if len(rows) == 1 and rows[0]["open_amount"] >= amount else None

    def _remind(self, args: dict[str, Any]) -> str | None:
        there = {each["id"] for each in self.app.jobs.list("scheduled", limit=500)}
        done = self._now("reminder.set", args, "")
        if done == "":
            self._reminded = args
            made = [each for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and each["id"] not in there]
            hours = f" between {' and '.join(args['between'].split('-'))}" if args.get("between") else ""
            every = f"every {often(args['every'])}{' except on public holidays' if args.get('no_holidays') else ''}{hours}, first " if args.get("every") else ""
            off = f" {left_out(args)}." if args.get("no_holidays") else ""
            last = f", for the last time {_told(end[1])}" if made and (end := last_time_of({**args, "when": made[0]["due_at"]})) else ""
            if made and args.get("alarm"):
                return f"The alarm rings {every}{_told(made[0]['due_at'])}{last}.{off} Leave the computer on and awake."
            done = f"I will remind you {every}{_told(made[0]['due_at'])}{last}: {args['message']}.{off}" if made else "The reminder is set."
        return done

    def _remind_all(self, several: list[dict[str, Any]]) -> str:
        told_: list[str] = []
        for each in several:
            answer = self._remind(each) or "The next one needs a yes on the screen."
            if not answer.startswith("I will remind you"):
                return " ".join([*told_, answer])
            told_.append(answer)
            self._steps = len(told_)
        self._reminded = None  # "make it seven" would be about nobody knows which
        return " ".join(told_)

    def _just_rang(self) -> str:
        """The message of the last reminder that came within the hour: that is what "again" and "snooze that" are about."""
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        rang = [(str(each.get("finished_at") or each["updated_at"]), str(each["payload"]["message"])) for each in self.app.jobs.list("succeeded", limit=100)
                if each["kind"] == "reminder" and not str(each["payload"]["message"]).startswith("The timer for ")]
        when, what = max(rang, default=("", ""))
        return what if when >= since else ""

    def _the_one(self, what: str) -> dict[str, Any] | None:
        """The one coming event or reminder that these words fit. Of an event that repeats nobody knows whether one time or all are meant."""
        said_of = words(what)
        if match := said.THE_ALARM.fullmatch(said_of):
            rung = [each for each in self._coming({"alarm"}) if not match["day"] or match["day"] in self._day_words(each["at"]).lower().split()]
            return rung[0] if len(rung) == 1 else None
        kinds = {"calendar"} if re.search(r"\b(?:meeting|appointment|event)\b", said_of) else {"reminder"} if "reminder" in said_of else {"calendar", "reminder"}
        rows = self._coming(kinds)
        asked = set(said_of.split()) - {"the", "my", "our", "a", "an", "to", "at", "on", "about", "for", "of", "reminder", "with"}
        for left in (asked, asked - {"meeting", "appointment", "event"}):
            fits = [each for each in rows if left and left <= set(words(f"{each['title']} {self._day_words(each['at'])}").split()) and left & set(words(each["title"]).split())]
            if kinds == {"calendar", "reminder"} and any(each["kind"] == "calendar" for each in fits):  # "Dentist at 15:00" rings for the dentist: it goes where that goes
                theirs = {ring["id"] for each in fits if each["kind"] == "calendar" for ring in self._ringing(each)}
                fits = [each for each in fits if each["id"] not in theirs]
            exact = [each for each in fits if set(words(each["title"]).split()) - {"the", "my"} == left]
            fits = exact if len(exact) == 1 and exact[0]["kind"] == "calendar" else fits  # "the dentist", when there is a "Dentist checkup" too
            if fits:
                if fits[0]["kind"] == "calendar" and fits[0]["repeats"] and len({each["id"].partition("#")[0] for each in fits}) == 1:
                    return fits[0]  # the next time of one that repeats. Who changes it asks which times are meant, or leaves it
                return fits[0] if len(fits) == 1 and not (fits[0]["repeats"] and "reminder" not in said_of) else None
        return None

    def _task(self, what: str, coming: bool = True) -> dict[str, Any] | None:
        """The one open task that has all these words. Not when something in the calendar or a reminder has them too: then nobody knows which is meant."""
        asked = set(words(what).split()) - {"the", "my", "our", "a", "an", "to", "task", "for", "of", "with"}
        fits = [each for each in self.app.records.list("task") if not each["closed_at"] and asked and asked <= set(words(each["title"]).split())]
        if len(fits) != 1 or coming and any(asked <= set(words(each["title"]).split()) for each in self._coming({"calendar", "reminder"})):
            return None
        return fits[0]

    def _still(self, placed: dict[str, Any]) -> dict[str, Any] | None:
        same = [each for each in self._coming({placed["kind"]}) if each["title"] == placed["title"] and each["at"] == placed["at"]]
        return same[0] if len(same) == 1 else None

    def _coming(self, kinds: set[str]) -> list[dict[str, Any]]:
        rows, today = [], datetime.now().date()
        if self.app.calendar is not None and "calendar" in kinds and self.app.registry.has("calendar.move"):
            rows += [{"kind": "calendar", "id": each["uid"], "title": each["summary"], "at": datetime.fromisoformat(each["start"]).astimezone(), "end": datetime.fromisoformat(each["end"]).astimezone(), "repeats": "#" in each["uid"]}
                     for each in self.app.calendar.list_events(from_date=today.isoformat()) if datetime.fromisoformat(each["end"]) > datetime.now(timezone.utc)]
        if kinds & {"reminder", "alarm"} and self.app.registry.has("reminder.move"):
            rows += [{"kind": "reminder", "id": each["id"], "title": str(each["payload"]["message"]), "at": datetime.fromisoformat(each["due_at"]).astimezone(), "end": None, "repeats": bool(each["interval_seconds"])}
                     for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and ("alarm" if each["payload"].get("alarm") else "reminder") in kinds]
            for each in rows if kinds == {"alarm"} else []:
                each["alarm"] = True
        return rows

    @staticmethod
    def _day_words(at: datetime) -> str:
        near = {0: "today", 1: "tomorrow"}.get((at.date() - datetime.now().date()).days, "")
        return f"{near} {at:%A} {at:%-d} {at:%B}"

    def _call_off(self, one: dict[str, Any]) -> str | None:
        """One wrong word would take away the wrong thing, so this is asked, but without waiting for a model."""
        when = "with all its times" if one["repeats"] else _told(one["at"].astimezone(timezone.utc).isoformat())
        if one["kind"] == "calendar" and one["repeats"]:
            next_one = f"{one['at']:%A %-d %B}{_year(one['at'])}"
            heard = words(self._heard(f"{one['title']} comes again and again. Cancel only {next_one}, or every time?") or "")
            every = EVERY_TIME.fullmatch(heard) is not None
            if not every and not (ONLY_THAT.fullmatch(heard) or heard in {f"{lead}{day}" for lead in ("", "only ", "just ", "only on ", "just on ", "on ") for day in (f"{one['at']:%A}".lower(), words(next_one))}):
                if heard and answer_of(heard) is None:
                    self._next = tidy(heard)
                return "I left it as it is." + (" Next time say: only the next one, or: every time." if answer_of(heard) else "")
            ringing = self._rings_for(one)
            done = self._now("calendar.cancel", {"what": one["id"], "all": every}, "")
            return done if done != "" else f"Cancelled: {one['title']}, {'every time' if every else f'only on {next_one}'}.{' Its reminder is off, too.' if ringing else ''}"
        name = "the alarm" if one.get("alarm") else one["title"]
        ringing = self._rings_for(one)
        if not self._really(f"Cancel {name}, {when}{', and its reminder' if ringing else ''}. Shall I?"):
            return "I left it as it is."
        done = self._now(f"{one['kind']}.cancel", {"what": one["id"]}, "")
        if done != "":
            return done
        return f"Cancelled: {name}, {when}{', and its reminder' if ringing else ''}."

    def _rings_for(self, one: dict[str, Any]) -> bool:
        return bool(self._ringing(one))

    def _ringing(self, one: dict[str, Any]) -> list[dict[str, Any]]:
        return its_reminders(self.app.executor.context(), {"uid": one["id"], "title": one["title"], "start": one["at"].isoformat()}) if one["kind"] == "calendar" else []

    def _stretch(self, one: dict[str, Any], more: int) -> str | None:
        """Longer or shorter: the begin stays."""
        if one["kind"] != "calendar" or one["repeats"]:
            return None
        end = one["end"] + timedelta(minutes=more)
        long = int((end - one["at"]).total_seconds() // 60)
        if long < 5 or end.date() != one["at"].date():
            return None
        there = self._at_that_time(one["at"], end, one["id"])
        done = self._now("calendar.move", {"what": one["id"], "minutes": long}, "")
        if done != "":
            return done
        self._placed = {"kind": "calendar", "title": one["title"], "at": one["at"]}
        return f"{one['title']} is now from {one['at']:%-H:%M} to {end:%-H:%M}, {_told(one['at'].astimezone(timezone.utc).isoformat()).partition(' at ')[0]}.{there}"

    def _push(self, one: dict[str, Any], minutes: int) -> str | None:
        to = one["at"] + timedelta(minutes=minutes)
        return self._shift(one, to.date(), (to.hour % 12 or 12, to.minute, "pm" if to.hour >= 12 else "am"))

    def _shift(self, one: dict[str, Any], day: date | None, time: tuple[int, int, str] | None) -> str | None:
        old = one["at"]
        if one["repeats"]:
            return None
        hour, minute = old.hour, old.minute
        if time:
            late = time[2] == "pm" if time[2] else old.hour >= 12 if one.get("alarm") else True if old.hour >= 17 and time[0] != 12 else said._pm(time[0], one["title"])
            if late is None:
                return None
            hour, minute = time[0] % 12 + (12 if late else 0), time[1]
        new = (day or old.date())
        begin = datetime(new.year, new.month, new.day, hour, minute).astimezone()
        if begin <= datetime.now().astimezone():
            return None
        if begin == old:
            return f"{one['title']} is there already."
        if one["kind"] == "reminder":
            done = self._now("reminder.move", {"what": one["id"], "when": begin.isoformat()}, "")
            self._placed = {"kind": "reminder", "title": one["title"], "at": begin}
            if done == "" and one.get("alarm"):
                self._placed = {**self._placed, "kind": "alarm"}
                return f"The alarm rings {_told(begin.astimezone(timezone.utc).isoformat())} now. Leave the computer on and awake."
            return done if done != "" else f"I will remind you {_told(begin.astimezone(timezone.utc).isoformat())} instead: {one['title']}."
        end = begin + (one["end"] - old)
        there = self._at_that_time(begin, end, one["id"]) + (" Its reminder moved with it." if self._rings_for(one) else "")
        done = self._now("calendar.move", {"what": one["id"], "day": begin.date().isoformat(), "time": f"{begin:%H:%M}"}, "")
        if done != "":
            return done
        self._placed = {"kind": "calendar", "title": one["title"], "at": begin}
        self._awaited = (one["title"], begin.replace(tzinfo=None))
        return f"{one['title']} is now {self._day_words(begin).split()[0] + ', ' if (begin.date() - datetime.now().date()).days in (0, 1) else 'on '}{begin:%A %-d %B}{_year(begin)}, {begin:%-H:%M} to {end:%-H:%M}.{there}"

    def _at_that_time(self, begin: datetime, end: datetime, but: str = "") -> str:
        there = [each["summary"] for each in self.app.calendar.list_events(from_date=begin.date().isoformat(), to_date=end.date().isoformat())
                 if each["uid"] != but and datetime.fromisoformat(each["start"]) < end and datetime.fromisoformat(each["end"]) > begin]
        return f" At that time there is also {' and '.join(there[:2])}." if there else ""

    def _write_about(self, topic: str, what: str) -> str:
        """A note on something, after its own yes like every note. What comes next may be added to it."""
        noted = self._write_note(f"{topic}: {what[:1].upper()}{what[1:].rstrip('.!')}.")
        self._topic = topic
        return noted

    def _write_note(self, content: str) -> str:
        before, self._token = self._token, CancelToken()
        try:
            result = self.session.take_up("memory.save", {"content": content}, self._token, f"Noted: {content}")
        finally:
            self._token = before
        return result.answer if result.status == "succeeded" else "I did not note it."

    def _saving(self, text: str) -> str | None:
        """Something to save up for, money put aside for it, and how far it is."""
        open_ = lambda what: [each for each in self.app.records.list("saving") if not each["closed_at"] and set(words(what).split()) <= set(words(each["title"]).split())]
        def stands(item: dict[str, Any]) -> str:
            if not item["missing"]:
                return f"You have all {said.figure(item['fields']['amount'])} rupees for the {item['title'].lower()}."
            more = f" That is about {said.figure(item['each_month'])} a month until {date.fromisoformat(item['next_due']):%-d %B %Y}." if item["each_month"] else ""
            return f"{said.figure(item['saved'])} of {said.figure(item['fields']['amount'])} rupees for the {item['title'].lower()}, {said.figure(item['missing'])} to go.{more}"
        if found := told.save_up(text, city_today()):
            what, amount, day = found
            if open_(what):
                return None  # there is one already: is it another, or a new amount?
            args = {"kind": "saving", "title": what[:1].upper() + what[1:], "fields": json.dumps({"amount": amount, "currency": "NPR"}), **({"due": day.isoformat()} if day else {})}
            if (answer := self._now("records.add", args, "")) != "":
                return answer
            return f"Noted, you save up. {stands(open_(what)[0])} Tell me when you put something aside."
        if (found_ := told.put_aside(text)) and len(rows := open_(found_[0])) == 1 and rows[0]["fields"].get("currency", "NPR") == "NPR":
            if (answer := self._now("records.log", {"what": str(rows[0]["id"]), "value": str(found_[1])}, "")) != "":
                return answer
            return f"Noted. {stands(self.app.records.get(rows[0]['id']))}"
        if (what := told.asks_saved(text)) and len(rows := open_(what)) == 1 and rows[0]["fields"].get("currency", "NPR") == "NPR":
            return stands(rows[0])
        return None

    def _tick_off(self, places: list[tuple[str, str]]) -> str | None:
        for name, thing in places:
            if (answer := self._now("todo.board_done", {"what": thing, "name": name}, "")) != "":
                return answer
        things = [thing for _name, thing in places]
        return f"Off your {places[0][0]} list: {' and '.join([', '.join(things[:-1]), things[-1]] if things[1:] else things)}."

    def _day_off(self, named: str) -> str | None:
        """All reminders of one day. One that repeats only skips that day, and comes again."""
        ctx, day = self.app.executor.context(), parse_day(named, city_today())
        near = f"{named}, {day:%A}" if named in ("today", "tomorrow") else f"on {day:%A %-d %B}"
        found = [(at, each) for at, each in self._on_day(day, ctx) if not str(each["message"]).startswith("The timer for ")]
        if not found:
            return f"No reminder is set {'for ' + named if named in ('today', 'tomorrow') else near}."
        if len(found) > 5:
            return None
        told_ = "; ".join(f"{'the alarm' if each.get('alarm') else each['message']} at {at:%H:%M}{', only that day' if each.get('every') else ''}" for at, each in found)
        if not self._really(f"Cancel {'this one' if len(found) == 1 else f'these {len(found)}'} {near}: {told_}. Shall I?"):
            return "I left them as they are."
        for index, (_at, each) in enumerate(found):
            if (answer := self._now("reminder.cancel", {"what": str(each["id"]), **({"only": day.isoformat()} if each.get("every") else {})}, "")) != "":
                return f"Only {index} of {len(found)} are cancelled. {answer or 'The next one needs a yes on the screen.'}"
        return f"Cancelled {near}: {'; '.join(('the alarm' if each.get('alarm') else str(each['message'])) for _at, each in found)}."

    def _on_day(self, day: date, ctx: Any) -> list[tuple[datetime, dict[str, Any]]]:
        """The reminders and alarms that come on that day, with their time there."""
        found = []
        for each in _coming(ctx):
            with suppress(JobError):  # it does not come on that day
                at = datetime.fromisoformat(_one_time(ctx, {"only": day.isoformat()}, each) or each["at"]).astimezone()
                if at.date() == day:
                    found.append((at, each))
        return sorted(found, key=lambda pair: pair[0])

    def _call_all_off(self, rows: list[dict[str, Any]]) -> str:
        """Each of them is named in the question."""
        named = [f"{'the alarm' if each['title'] == 'Alarm' else each['title']}, {'with all its times' if each['repeats'] else _told(each['at'].astimezone(timezone.utc).isoformat())}" for each in rows]
        if not self._really(f"Cancel all {len(rows)}: {'; '.join(named)}. Shall I?"):
            return "I left them as they are."
        for index, each in enumerate(rows):
            if (answer := self._now("reminder.cancel", {"what": each["id"]}, "")) != "":
                self._steps = max(1, index)
                return f"Only {index} of {len(rows)} are cancelled. {answer or 'The next one needs a yes on the screen.'}"
        self._steps = len(rows)
        return f"Cancelled, all {len(rows)}."

    def _with_whom(self, args: dict[str, str]) -> dict[str, str] | None:
        """The appointment with the name of somebody she knows, when it was heard a little differently."""
        if who := re.search(r"(?<=\bwith )(a )?([^\W\d_]+)$", args["summary"]):
            known = closest(who[0], sorted({each["name"].split()[0] for each in self.app.contacts.list() if each["name"].strip()}), least=0.75 if who[1] else 0.85)
            if known is None and who[1]:
                return None  # "with a share": a name that was not heard well, or a friend without one
            return {**args, "summary": args["summary"][:who.start()] + (known or who[0])}
        return args

    def _enter(self, args: dict[str, str]) -> str | None:
        """An appointment that was said plainly. What is there at that time already is named."""
        if (args := self._with_whom(args)) is None:
            return None
        begin, end = (datetime.fromisoformat(args[each]).astimezone() for each in ("start", "end"))
        there = [each for each in self.app.calendar.list_events(from_date=args["start"][:10], to_date=args["end"][:10]) if datetime.fromisoformat(each["start"]) < end and datetime.fromisoformat(each["end"]) > begin]
        if any(each["summary"].casefold() == args["summary"].casefold() for each in there):
            return f"{args['summary']} is in the calendar already at that time."
        day = {0: "today", 1: "tomorrow"}.get((begin.date() - datetime.now().date()).days, "")
        done = self._now("calendar.add_event", dict(args), "")
        if done != "":
            return done
        if args.get("repeats"):
            days = [each.capitalize() for each in args["repeats"].split(",")]
            return f"{args['summary']} is in the calendar every {' and '.join([', '.join(days[:-1]), days[-1]] if days[1:] else days)}, first {day or f'on {begin:%A %-d %B}{_year(begin)}'}, {begin:%-H:%M} to {end:%-H:%M}."
        self._placed = {"kind": "calendar", "title": args["summary"], "at": begin}
        self._awaited = (args["summary"], begin.replace(tzinfo=None))  # "and remind me an hour before"
        over = f" At that time there is also {' and '.join(each['summary'] for each in there[:2])}." if there else ""
        return f"{args['summary']} is in the calendar: {day + ', ' if day else ''}{begin:%A %-d %B}{'' if begin.year == datetime.now().year else f' {begin.year}'}, {begin:%-H:%M} to {end:%-H:%M}.{over}"

    def _timer_changed(self, text: str) -> str | None:
        """"Add five minutes" and "stop the timer", when just one is running."""
        if (done := self._timer_waits(text)) is not None:
            return done
        if (match := THAT_TIMER.fullmatch(words(text))) and (name := match["name"] or match["name2"]) in self._timers() and self.app.registry.has("reminder.cancel"):
            row = next(each for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and each["payload"].get("message") == f"The timer for the {name} is over")
            return self._now("reminder.cancel", {"what": str(row["id"])}, f"The timer for the {name} is off.")
        if (match := MORE_FOR.fullmatch(words(text))) and match["name"] in self._timers() and (minutes := timer(f"timer for {match['long']}")) and self.app.registry.has("reminder.move"):
            row = next(each for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and each["payload"].get("message") == f"The timer for the {match['name']} is over")
            later = (datetime.fromisoformat(row["due_at"]) + timedelta(minutes=minutes)).isoformat()
            return self._now("reminder.move", {"what": str(row["id"]), "when": later}, "") or self._time_left(match["name"])
        more, off = more_time(text), TIMER_OFF.fullmatch(words(text)) is not None
        if more is None and not off:
            return None
        rows = [each for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and str(each["payload"].get("message", "")).startswith("The timer for ")]
        if off and not rows and self._paused():
            State(self.app.db).set("timer paused", None)
            return "The timer is off."
        if len(rows) != 1 or not self.app.registry.has("reminder.move"):
            return None
        [row] = rows
        if off:
            return self._now("reminder.cancel", {"what": str(row["id"])}, "The timer is off.")
        later = (datetime.fromisoformat(row["due_at"]) + timedelta(minutes=more or 0)).isoformat()
        return self._now("reminder.move", {"what": str(row["id"]), "when": later}, "") or self._time_left()

    def _paused(self) -> dict[str, Any] | None:
        """The timer that waits, and its seconds. After half a day nobody means it any more, and one that runs again is not paused."""
        kept = State(self.app.db).get("timer paused")
        if kept and (time.time() - kept["at"] > 12 * 3600 or any(each["payload"].get("message") == kept["message"] for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder")):
            return None
        return kept

    def _timer_waits(self, text: str) -> str | None:
        """ "Pause the timer" and "resume the timer". The reminder goes, and what was left of it is kept."""
        wait, go = TIMER_WAITS.fullmatch(words(text)), TIMER_GOES_ON.fullmatch(words(text))
        if not (wait or go) or not self.app.registry.has("reminder.cancel"):
            return None
        name = next((each for each in (wait or go).groupdict().values() if each), "")  # type: ignore[union-attr]
        kept = self._paused()
        about = lambda message: re.sub(r"^The timer for (?:the )?(.+) is over$", r"\1", message)  # noqa: E731
        if go:
            if kept is None or name and name != about(kept["message"]):
                return "No timer is paused." if not name or kept is None else None
            when = (datetime.now(timezone.utc) + timedelta(seconds=kept["seconds"])).isoformat()
            if (done := self._now("reminder.set", {"message": kept["message"], "when": when}, "")) != "":
                return done
            State(self.app.db).set("timer paused", None)
            return f"It goes on. {self._time_left(name)}"
        rows = [each for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and str(each["payload"].get("message", "")).startswith("The timer for ") and (not name or about(each["payload"]["message"]) == name)]
        if not rows:
            return f"It is paused already, with {stopwatch.lasted(kept['seconds'])} left." if kept else "No timer is running."
        if rows[1:]:
            return f"Which one: {' or '.join(about(each['payload']['message']) for each in rows)}?"
        if kept:
            return "One timer is paused already, and I can hold only one."
        seconds = max(1, round((datetime.fromisoformat(rows[0]["due_at"]) - datetime.now(timezone.utc)).total_seconds()))
        if (done := self._now("reminder.cancel", {"what": str(rows[0]["id"])}, "")) != "":
            return done
        State(self.app.db).set("timer paused", {"message": rows[0]["payload"]["message"], "seconds": seconds, "at": time.time()})
        return f"Paused, with {stopwatch.lasted(seconds)} left. Say: resume the timer."

    def _timers(self) -> list[str]:
        """What the running timers are for."""
        told = [str(each["payload"].get("message", "")) for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder"]
        return [match[1] for each in told if (match := re.fullmatch(r"The timer for the (.+) is over", each))]

    def _no_alarm(self, named: str, one: bool) -> str | None:
        """The alarms of that day do not ring, and those that repeat come again. `one`: "the alarm", as if there were only one."""
        ctx, day = self.app.executor.context(), parse_day(named, city_today())
        near = f"{named}, {day:%A}" if named in ("today", "tomorrow") else f"on {day:%A %-d %B}"
        found = [(at, each) for at, each in self._on_day(day, ctx) if each.get("alarm")]
        if not found:
            return f"No alarm is set for {named}." if named in ("today", "tomorrow") else f"No alarm is set {near}."
        times = " and ".join(f"{at:%H:%M}" for at, _each in found)
        if one and len(found) > 1:
            return f"{len(found)} alarms ring {near}: {times}. For none of them, say: no alarm {named}."
        for _at, each in found:
            if (done := self._now("reminder.cancel", {"what": str(each["id"]), **({"only": day.isoformat()} if each.get("every") else {})}, "")) != "":
                return done
        rest = [datetime.fromisoformat(each["at"]).astimezone() for each in _coming(ctx) if each.get("alarm")]
        return f"No alarm {near}: {times} {'are' if found[1:] else 'is'} off. " + (f"The next one rings on {rest[0]:%A %-d %B} at {rest[0]:%H:%M}." if rest else "No other alarm is set.")

    def _each_timer(self) -> str:
        """Every running timer with what is left on it."""
        rows = sorted((each["due_at"], match[1]) for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and (match := re.fullmatch(r"The timer for (.+) is over", str(each["payload"].get("message", "")))))
        if len(rows) < 2:
            return self._time_left(rows[0][1].removeprefix("the ") if rows and rows[0][1].startswith("the ") else "")
        told_ = []
        for due, name in rows:
            minutes = round(max(0, (datetime.fromisoformat(due) - datetime.now(timezone.utc)).total_seconds()) / 60)
            told_.append(f"{name if name.startswith('the ') else 'the one of ' + name}, {minutes} minute{'' if minutes == 1 else 's'} left" if minutes else f"{name}, less than a minute left")
        return f"{len(rows)} timers: {'; '.join(told_)}."

    def _time_left(self, name: str = "") -> str:
        rows = sorted((each["due_at"], str(each["payload"]["message"])) for each in self.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and str(each["payload"]["message"]).startswith("The timer for "))
        rows = [each for each in rows if not name or each[1] == f"The timer for the {name} is over"]
        if not rows and (kept := self._paused()):
            return f"The timer is paused, with {stopwatch.lasted(kept['seconds'])} left."
        if not rows:
            return (None if name else working.left(self.app)) or "No timer is running."
        seconds = max(0, (datetime.fromisoformat(rows[0][0]) - datetime.now(timezone.utc)).total_seconds())
        left = f"{round(seconds / 60)} minutes" if seconds >= 90 else "about a minute" if seconds >= 45 else "less than a minute"
        return f"{left[:1].upper()}{left[1:]} left {'for the ' + name if name else 'on the timer'}{' that ends first' if rows[1:] else ''}."

    def _taken_back(self, text: str) -> str:
        """ "Cancel that", right after something was done without a question, means that and not "be quiet"."""
        if (kind := {"calendar.add_event": "event", "calendar.move": "event", "calendar.edit_event": "event", "reminder.set": "reminder", "reminder.move": "reminder"}.get(self._agreed)) and TAKES_BACK.fullmatch(words(text)):
            return f"Cancel that {kind}."  # right after a yes to it. It asks which one and whether, as always
        return "Undo that." if self._did and set(self._did) <= DONE_AT_ONCE and TAKES_BACK.fullmatch(words(text)) else text

    def _keeps_on(self, text: str) -> bool:
        """Whether this calls off a shutdown or restart: said right after it was agreed to, or in its last minutes. "Cancel that" was once only taken for "be quiet"."""
        if not CALL_OFF.fullmatch(words(text)):
            return False
        try:
            kind, at = planned(self.app.executor.context())
        except (CapabilityError, OSError, ValueError):
            return False
        return bool(kind and at) and (self._agreed == "power.off" or at - datetime.now(timezone.utc) < SOON_OFF)

    def _for_the_alarm(self, text: str) -> bool:
        """Whether an alarm rings and this was about it. It works without her name and on a locked screen: it only ends a sound."""
        plain = words(text)
        later = ALARM_LATER.fullmatch(plain)
        if not (later or STOP.fullmatch(plain) or ALARM_OFF.fullmatch(plain) or alarm.STOP.fullmatch(plain)):
            return False
        said, minutes = next(filter(None, later.groups()), "") if later else "", SNOOZED
        if said:
            minutes = int(said) if said.isdecimal() else NUMBERS.get(said, 0)
            if not 1 <= minutes <= 120:
                return False
        if not (alarm.snooze(self.app, minutes) if later else alarm.stop(self.app)):
            return False
        answer = f"All right. It rings again in {minutes} minute{'' if minutes == 1 else 's'}." if later else "It is off."
        self.tell("you", text)
        self.tell("sakura", answer)
        if self.aloud:
            self.ears.say([answer])
        return True

    def _undo_that(self, text: str, before: list[str]) -> str | None:
        """ "Undo that", right after a small change. Anything older is asked for on the screen. A file that was moved or renamed goes back as it went: with a spoken word."""
        if not UNDO.fullmatch(words(text)) and not (WRONG.fullmatch(words(text)) and before and set(before) <= DONE_AT_ONCE):
            return None
        store, back = self.app.undo, []
        if self._steps == 1 and self._batch[0] > 1 and self._batch[1] == self._last_change() and (last := store.latest_active()) and last["id"] == self._batch[1]:
            self._steps = self._batch[0]  # something was only asked meanwhile, and the eight things still belong together
        if store.newest_without():
            return "The last change cannot be taken back."  # and an older one is not what "that" means
        for _step in range(self._steps):
            record = store.latest_active()
            if record is None or store.newest_without() or {each["kind"] for each in record["actions"]} - {"row", "file_restore", "restore_trash", *(["trash"] if before == ["files.write"] or record["capability_id"] in NEW_FILES and len(record["actions"]) == 1 else []), *(["move"] if record["capability_id"] in ("files.move", "files.rename") else [])} or \
                    datetime.now(timezone.utc) - datetime.fromisoformat(record["created_at"]) > JUST_NOW:
                break
            if not back and record["id"] <= self._before and not self._means_that(record["summary"] + (f", and the {self._steps - 1} before it" if self._steps > 1 else "")):
                return "I left it as it is."
            answer = self._now("undo.last", {}, "")
            if answer != "":
                return answer
            back.append(re.sub(r"(?<= )#\d+ (?=\w)| \([\w.-]+@sakura\.local\)", "", record["summary"]))
        self._steps = 1
        if len(back) > 3:
            return f"Undone, all {len(back)}: from {spoken(back[-1], whole=True)} to {spoken(back[0], whole=True)}"
        return f"Undone: {spoken('; '.join(reversed(back)), whole=True)}" if back else None

    def _phrases(self, text: str) -> str | None:
        """Phrases of the owner's own. Only what they say themselves can make one: no tool of the model reaches this, because a phrase counts as their word."""
        plain = text.strip().rstrip(".!?")
        kept = State(self.app.db).get("phrases") or {}
        if said.WHICH_PHRASES.fullmatch(plain):
            return "; ".join(f"{each['phrase']}: {each['does']}" for each in kept.values()) + "." if kept else "You have none yet. Say, for example: when I say good night, turn on do not disturb."
        if match := said.FORGET_PHRASE.fullmatch(plain):
            if (gone := kept.pop(_as_one(match["phrase"]), None)) is None:
                return None  # a note about a phrase, perhaps
            State(self.app.db).set("phrases", kept)
            return f"Forgotten. {gone['phrase'][:1].upper()}{gone['phrase'][1:]} is only a word again."
        if (found := said.own_phrase(text)) is None:
            return None
        phrase, does = found
        if len(phrase.split()) > 6 or len(kept) >= 50:
            return "That is too long for a phrase. Take one of a few words." if len(phrase.split()) > 6 else "You have fifty phrases already. Forget one first."
        if any(each.fullmatch(words(phrase)) for each in (YES, NO, STOP)):
            return f"I need {phrase.lower()} for my own questions. Take another phrase, please."
        if said.own_phrase(does) or _as_one(does) in kept:
            return "A phrase cannot stand for another phrase."
        old = kept.get(_as_one(phrase))
        State(self.app.db).set("phrases", {**kept, _as_one(phrase): {"phrase": phrase.lower(), "does": does}})
        return f"From now on {phrase.lower()} means: {does}.{' It meant: ' + old['does'] + '.' if old else ''} I still ask where I always ask. To drop it, say: forget the phrase {phrase.lower()}."

    def _stands_for(self, text: str) -> str:
        """What a phrase of the owner's own means, or empty."""
        kept = State(self.app.db).get("phrases") if text else None
        return kept[_as_one(text)]["does"] if kept and _as_one(text) in kept else ""

    def _back(self, text: str) -> str | None:
        """What was only just said, done or noted."""
        if ago := asked.how_long_ago(text, self._answers[-1] if self._answers else "", date.today()):
            return ago
        if JUST_DID.fullmatch(words(text)):
            return self._just_did()
        if WHICH_TIMERS.fullmatch(words(text)):
            return self._each_timer()
        if NOTED_TODAY.fullmatch(words(text)) and self.app.memory is not None:
            kept = [str(each["content"]) for each in self.app.memory.list("user", include_sensitive=False) if datetime.fromisoformat(each["created_at"]).astimezone().date() == date.today()]
            return f"Today you noted: {' '.join(each if each[-1:] in '.!?' else each + '.' for each in kept)}" if kept else "There is no note from today. For everything else, ask: what did I do today?"
        return None

    def _just_did(self) -> str | None:
        """The newest change, and what was changed together with it. None when it left nothing to take back: then this would tell of an older one."""
        rows = [each for each in self.app.undo.list(8) if each["state"] == "active"]
        if not rows or self.app.undo.newest_without():
            return None
        newest = datetime.fromisoformat(rows[0]["created_at"])
        together = [each for each in rows if newest - datetime.fromisoformat(each["created_at"]) <= timedelta(seconds=3)]
        said_ = "; ".join(re.sub(r"(?<= )#\d+ (?=\w)| \([\w.-]+@sakura\.local\)", "", each["summary"]) for each in reversed(together))
        said_ = re.sub(r"(^|; )remind you ", r"\1set a reminder for you ", said_).replace("; ", ", and to ")
        lead = "My last change was" if datetime.now(timezone.utc) - newest <= JUST_NOW else f"Nothing just now. My last change, {_told(rows[0]['created_at'])}, was"
        return f"{lead} to {spoken(said_, whole=True).rstrip('.')}."

    def _last_change(self) -> int:
        return self.app.db.conn.execute("SELECT coalesce(max(id), 0) FROM undo_records").fetchone()[0]

    def _made_after(self, change: int) -> int:
        """How many changes were made since then that can be taken back."""
        return self.app.db.conn.execute("SELECT count(*) FROM undo_records WHERE id > ? AND state = 'active'", (change,)).fetchone()[0]

    def _means_that(self, summary: str) -> bool:
        """Nothing was changed just now, so "that" may be something else than what would be taken back."""
        summary = re.sub(r" \([\w.-]+@sakura\.local\)", "", summary)
        return self._really(f"The last change was: {spoken(summary, whole=True).rstrip('.')}. Shall I undo that?")

    def _really(self, question: str) -> bool:
        """Only a plain yes is one. Anything else is no, and what was said instead is the next request."""
        heard = self._heard(question)
        said = answer_of(heard) if heard is not None else False
        if said is None or told.spelled(heard or ""):
            self._next, said = tidy(heard or ""), False
        return bool(said)

    def _worn_out(self) -> str:
        """Somebody is tired. That is answered first; a number for the diary may follow, and need not."""
        kind = "I am sorry to hear that. Be easy on yourself today."
        if self.app.db.conn.execute("SELECT 1 FROM wellbeing_checkins WHERE date = ?", (city_today().isoformat(),)).fetchone():
            return kind
        heard = self._heard(f"{kind} If you like, I note how today is. From one to five?")
        if heard is None or answer_of(heard) is False:
            return "All right."
        if (mood := said.one_to_five(heard)) is None:
            if answer_of(heard) is None:
                self._next = tidy(heard)
            return "All right."
        return self._now("wellbeing.add", {"mood": mood}, f"Noted: {mood} of five for today.") or "That did not work."

    def _slept(self, hours: float) -> str | None:
        """How somebody feels is asked for once a day and never guessed. The sleep is kept without it, too."""
        args: dict[str, Any] = {"sleep_hours": f"{hours:g}"}
        told = f"{hours:g} {'hour' if hours == 1 else 'hours'}"
        if not self.app.db.conn.execute("SELECT 1 FROM wellbeing_checkins WHERE date = ?", (city_today().isoformat(),)).fetchone():
            heard = self._heard(f"{told[:1].upper()}{told[1:]} of sleep. And how do you feel, from one to five?")
            if heard and len(heard.split()) < 3 and said.one_to_five(heard) is None and answer_of(heard) is None and not STOP.fullmatch(words(heard)):
                heard = self._heard("Which number, from one to five?")  # a short word is easily misheard
            if heard is None or (mood := said.one_to_five(heard)) is None:
                if heard is not None and answer_of(heard) is None:
                    self._next = tidy(heard)
            else:
                args["mood"] = mood
        return self._now("wellbeing.add", args, f"Noted: {told} of sleep{', and you feel ' + str(args['mood']) + ' of five' if 'mood' in args else ''}.")

    def _heard(self, question: str) -> str | None:
        self.tell("sakura", question)
        if self.aloud:
            self.ears.say(pieces(question))
        heard = self.hear(ANSWER_WITHIN)
        if heard is None:
            return None
        self.tell("you", heard)
        return called(heard, self.name or "sakura") or heard

    def _brighter(self, text: str) -> tuple[str, dict[str, Any]] | None:
        """ "Turn the brightness down a bit": from what it is now."""
        if not (match := BRIGHTER.fullmatch(words(text))) or not self.app.registry.has("screen.set_brightness"):
            return None
        result = self.app.executor.execute("screen.brightness", {}, actor="user", source="deterministic", ctx=self.app.executor.context())
        now = [each["percent"] for each in (result.output or {}).get("displays", []) if each.get("internal")] if result.ok else []
        if not now:
            return None
        up = bool(match["up"] or match["up2"] or match["up3"])
        return "screen.set_brightness", {"percent": max(5, min(100, now[0] + (15 if up else -15)))}

    def _at_desk(self, text: str) -> str | None:
        """A window by the name of its program, and the computer itself. What closes something is asked for first, with its name. Without such a window it was perhaps about a door."""
        if (off := atdesk.off(text, datetime.now())) and self.app.registry.has("power.off"):
            return self._with_a_yes("power.off", {"how": off[0], "minutes": off[1]})
        if not (wanted := atdesk.window(text)) or not self.app.registry.has("windows.arrange"):
            return None
        action, program = wanted
        tool, args = ("windows.close", {}) if action == "close" else ("windows.arrange", {"action": action})
        args = {**args, **({"program": program} if program else {})}
        try:
            says = str(self.app.registry.get(tool).preview(args, self.app.executor.context()).get("effect", ""))
        except (CapabilityError, ValueError, OSError) as exc:
            return self._open(f"open {program}") if action == "show" and "no window of" in str(exc) and re.match(r"(?:please )?(?:switch|bring up)", text, re.I) else None
        found = says.rpartition(" of ")[2]
        if action == "close":
            return self._with_a_yes(tool, {"program": found}, {"program": found})  # the one that the question names, also when another window is in front by then
        return self._now(tool, args, f"{found[:1].upper()}{found[1:]} is {({'show': 'in front', 'minimize': 'out of the way', 'maximize': 'as large as it goes', 'restore': 'smaller again'})[action]}.")

    def _with_a_yes(self, wanted: str, args: dict[str, Any], output: dict[str, Any] | None = None) -> str:
        """Through the same approval as a request of the model's: read out, and done only after a yes to exactly that."""
        done = self.app.registry.get(wanted).answer_fn(self.app.executor.context(), args, output or {})  # what is said when it was done
        before, self._token = self._token, CancelToken()
        try:
            result = self.session.take_up(wanted, args, self._token, spoken(done))
        finally:
            self._token = before
        return result.answer if result.status == "succeeded" else "I left it as it is." if result.status == "denied" else result.error or "That did not work."

    def _open(self, text: str) -> str | None:
        """ "Open Firefox", when exactly that is a program in the menu. Files, pages and everything else are for the model."""
        if not (match := OPEN.fullmatch(words(text))) or not self.app.registry.has("programs.open"):
            return None
        args = {"program": match["program"]}
        try:
            name = str(self.app.registry.get("programs.open").preview(args, self.app.executor.context()).get("effect", "")).removeprefix("open ")
        except (CapabilityError, ValueError, OSError):
            return None
        return self._now("programs.open", args, "I have started it." if match["program"] in name.lower() else f"{name} is starting.")

    def _play(self, text: str) -> str | None:
        """ "Play Yellow by Coldplay", when such a song is there. "Play the music" goes on with what is paused, if something is."""
        if not (match := PLAY.fullmatch(words(text))) or not self.app.registry.has("player.play"):
            return None
        what, ctx = match["what"], self.app.executor.context()
        try:
            if what in ("music", "the music", "the song"):
                if self.app.registry.get("player.now").run(ctx, {})["players"]:
                    return None
                what = "music"
            args = {"what": what}
            self.app.registry.get("player.play").preview(args, ctx)
        except (CapabilityError, ValueError, OSError) as exc:
            return f"I found no music: {exc}." if music.ANY.fullmatch(what) else None  # a film, a game: the model looks further
        return self._now("player.play", args, "It plays.")

    def _last_said(self) -> str:
        """What she answered last, whatever it was."""
        history = getattr(self.session, "history", None)
        rows = [] if history is None else [each for each in history.get_messages(self.session.conversation_id) if each["role"] == "assistant"]
        return str(rows[-1]["content"]).strip() if rows else ""

    def _given(self) -> tuple[str, str] | None:
        """The question and the whole text of the last answer, also when it was saved or put back meanwhile."""
        if (history := getattr(self.session, "history", None)) is None:
            return None
        rows = [each for each in history.get_messages(self.session.conversation_id) if each["role"] in ("user", "assistant")][-8:]
        while len(rows) > 2 and any(each.fullmatch(words(rows[-2]["content"])) for each in (KEEPS, ALL_ON_LIST, UNDO)):
            rows = rows[:-2]
        if [each["role"] for each in rows[-2:]] != ["user", "assistant"] or len(rows[-1]["content"].split()) < 6:
            return None
        did = (rows[-1].get("metadata") or {}).get("tools") or []
        if any(self.app.registry.has(each) and not set(self.app.registry.get(each).risk) <= {"read", "external"} for each in did):
            return None
        return rows[-2]["content"], rows[-1]["content"].strip()

    def _all_on_list(self, name: str) -> str | None:
        """Every line of the list that was just given."""
        if (given := self._given()) is None:
            return None
        listed = [(re.match(r"\s*\d", each[0]) is not None, each["thing"]) for each in _ITEM.finditer(given[1])]
        things = [thing for step, thing in listed if not step] or [thing for _step, thing in listed]  # a recipe has its steps with numbers
        if not things:  # spoken answers have no signs before the lines
            lines = [each.strip() for each in given[1].splitlines() if each.strip() and not re.search(r":[*_]*$", each.strip())]  # "Vegetables:" is no thing
            things = [each for each in lines if len(each.split()) <= 8 and each[-1] not in ".!?:"]
            things = things if len(things) >= len(lines) - 2 else []  # with a sentence before and one behind
        things = [re.sub(r"[*_`]+", "", each)[:200] for each in things or (said.in_a_sentence(given[1]) if NEEDED.search(given[0]) else [])]
        if not 2 <= len(things) <= 40:
            return None
        name = name[:1].upper() + name[1:]
        if name.lower() != "shopping" and not board_of(self.app, name):
            return None
        for index, each in enumerate(things):
            if (answer := self._now("todo.board_add", {"what": each, "name": name}, "")) != "":
                return answer if index == 0 else f"Only the first {index} went on the list. {answer or 'The next one needs a yes on the screen.'}"
        self._steps = len(things)
        return f"{len(things)} things are on your {name} list now, from {things[0]} to {things[-1]}."

    def _as_file(self, name: str) -> str | None:
        """The answer that was just given, word for word: the model need not write it once more, and what is saved is what was shown."""
        if (given := self._given()) is None:
            return None  # nothing to keep, or it told of something that was done
        question, text = given
        if _REWORDED.match(words(question)):  # "make it shorter" is no name: the question before it is
            asked = [each["content"] for each in self.session.history.get_messages(self.session.conversation_id) if each["role"] == "user"]
            question = next((each for each in reversed(asked[-12:]) if not _REWORDED.match(words(each)) and not KEEPS.fullmatch(words(each))), "")
        called_ = _ASKED_FOR.sub("", f"{words(question)} ", count=1).split()[:7]
        while called_ and called_[-1] in ("on", "at", "in", "to", "of", "for", "with", "and", "or", "from", "by", "the", "a", "an", "my", "our", "that", "i"):
            called_.pop()  # cut in the middle of a sentence
        name = name or " ".join(called_) or "note"
        folder = Path.home() / "Documents"
        path = next(each for number in range(1, 100) if not (each := folder / f"{name}{f' {number}' if number > 1 else ''}.txt").exists())
        answer = self._now("files.write", {"path": str(path), "text": text + "\n"}, "")
        if answer != "":
            return answer
        self._made = str(path)
        return f"It is saved as {path.stem} in Documents."

    def _sentences(self) -> Any:
        """What is said from now on, piece by piece, up to "that's all" or a long silence. None at the end: it is to be thrown away."""
        before, self._all_mine = self._all_mine, True
        try:
            while (heard := self.hear(SILENT)) is not None:
                self.tell("you", heard)
                if DROPS.fullmatch(words(heard)):
                    yield None
                    return
                end = ENDS.fullmatch(heard.strip())
                if rest := (end["rest"] if end else heard).strip():
                    yield rest
                if end:
                    return
        finally:
            self._all_mine = before

    def _tell_first(self, first: str) -> None:
        self.tell("sakura", first)
        if self.aloud:
            self.ears.say([first])

    def _memo(self) -> str | None:
        self._tell_first("Go ahead. Say that's all when you are done.")
        began, parts = self.clock(), []
        for each in self._sentences():
            if each is None:
                return "I threw it away."
            parts.append(each if each[-1] in ".,!?;:" else f"{each}.")
        if not parts:
            return "I heard nothing, so no memo was made."
        text = " ".join(parts)
        count = len(text.split())
        done = self._now("voice.keep", {"text": text, "seconds": max(0, round(self.clock() - began))}, "")
        return done if done != "" else f"The voice memo is kept, {count} word{'s' if count != 1 else ''}."

    def _dictation(self) -> str | None:
        """Each sentence is written as it is said, into the window that is in front then."""
        self._tell_first("Click where it should go, and speak. Say that's all when you are done.")
        written = 0
        for each in self._sentences():
            if each is None:
                return "I stopped. What is written stays."
            if NEW_LINE.fullmatch(words(each)):
                self._tell_first("I never press Enter. Please do that yourself, and go on.")
                continue
            text = " ".join(each.split())
            answer = self._keys(keys.WRITE, {"text": f"{' ' if written else ''}{text}"})
            if answer == keys.ASKED:
                self._tell_first(answer)
            elif answer != "It is written.":
                return answer
            else:
                written += len(text.split())
        return f"{written} word{'s are' if written != 1 else ' is'} written." if written else "I heard nothing, so nothing was written."

    def _keys(self, wanted: str, args: dict[str, Any]) -> str | None:
        if not keys.allowed(self.app):
            self._tell_first("The desktop asks you first whether keys may be pressed. Please approve it at the screen.")
        return self._now(wanted, args, "Done." if wanted == keys.PRESS else "It is written.")

    def _now(self, wanted: str, args: dict[str, Any], done: str) -> str | None:
        self._did.append(wanted)
        if wanted == "camera.photo" and self.aloud:
            self.ears.say(["Look here. Three, two, one."])
        result = self.app.executor.execute(wanted, args, actor="user", source="deterministic", ctx=self.app.executor.context())
        if result.status == "approval_required":  # a rule of the owner's asks here too
            return None
        if result.ok and wanted in ("time.every", "voice.set", "focus.start", "focus.stop"):
            return spoken(self.app.registry.get(wanted).answer_fn(self.app.executor.context(), args, result.output))
        if result.ok and wanted == "power.stay":
            return "The computer stays on."
        if result.ok and wanted == "player.control" and args.get("action") in ("next", "previous") and (title := result.output["now"]["title"]):
            return f"{title}{' by ' + result.output['now']['by'] if result.output['now']['by'] else ''}."
        if result.ok and wanted in (keys.PRESS, keys.WRITE):
            return keys.told(result.output, done)
        if result.ok and wanted == stopwatch.ID:
            return stopwatch.told(result.output)
        if result.ok and wanted == "player.play":
            return music.told(result.output)
        if result.ok and wanted == "screen.shot":
            self._made = str((result.output or {}).get("file") or "")
            return "The picture is in Pictures, Screenshots."
        if result.ok and wanted == "camera.photo":
            self._made = str((result.output or {}).get("file") or "")
            return "The photo is in Pictures, Camera."
        return done if result.ok else result.error or "That did not work."

    def answer_all(self, text: str) -> None:
        if meant := self._stands_for(text):
            leaves, text = BYE.fullmatch(words(text)) is not None, meant
            self.tell("sakura", f"That means: {meant}")
        else:
            leaves = False
        while text and not BYE.fullmatch(words(text)):
            self._next = None
            self.answer(text)
            if self._next is None and self._after:
                self._next = self._after.pop(0)
            if self._next is None and self._unanswered:
                self._take_up()
            if self._next is None:
                self._leaving = self._leaving or leaves and self._all_mine
                return
            text = self._next or self._go_ahead()
        if text or leaves:
            self._leaving = self._all_mine  # said goodbye, also at a question

    def _take_up(self) -> None:
        """After the question that came between: what she had asked before, once. Not when it was done meanwhile."""
        (wanted, args, done), self._unanswered = self._unanswered, None  # type: ignore[misc]
        if self._agreed == wanted or wanted in self._did:
            return
        self._again, self._token = True, CancelToken()
        try:
            result = self.session.take_up(wanted, args, self._token, done)
        except (EOFError, EarsError):
            raise
        except Exception as exc:
            self.tell("sakura", f"That did not work: {type(exc).__name__}: {exc}")
            return
        finally:
            self._again, self._token = False, None
        said = result.answer or result.error or ""
        if result.status == "denied":
            said = "" if self._next else "Okay, I won't do that."
        if said:
            self.tell("sakura", said)
            self.say(said)

    def _go_ahead(self) -> str:
        """Called without a question: now it comes."""
        self.tell("sakura", "Yes?")
        before, self._all_mine = self._all_mine, True  # also what begins over her "Yes?", without her name again
        try:
            if self.aloud:
                self.ears.say(["Yes?"])
            else:
                self.ears.ring()
            heard = self.hear(8.0) or ""
        finally:
            self._all_mine = before
        if self.aloud:
            heard = re.sub(r"^yes[.,?!]+\s+(?=\w)", "", heard, flags=re.I)  # her own "Yes?", heard over music
            heard = heard[:1].upper() + heard[1:]
        text = self._called(heard)
        text = heard if text is None else text
        return "" if STOP.fullmatch(words(text)) else text

    def converse(self, *, once: bool = False, patience: float = 120.0) -> None:
        """Everything that is said is for Sakura, until a goodbye or a long silence."""
        self._all_mine = self.ears.attentive = True
        self._expects()
        while (heard := self.hear(patience)) is not None:
            text = called(heard, self.name or "sakura")
            text = heard if text is None else text
            if text and self._keeps_on(text):
                text = "Cancel the shutdown."
            text = self._taken_back(text)
            if not text:
                self.answer_all(self._go_ahead())
                continue
            if self._for_the_alarm(text):
                if once:
                    return
                continue
            if (not BYE.fullmatch(words(text)) or self._stands_for(text)) and not STOP.fullmatch(words(text)):
                self.answer_all(text)
            if self._leaving or BYE.fullmatch(words(text)):
                bye = "Good night." if re.search(r"good ?night", words(text)) or self._good_night else "Bye."
                self.tell("sakura", bye)
                if self.aloud:
                    self.ears.say([bye])
                return
            if once:
                return

    def wait_to_be_called(self) -> None:
        """Hands free. Only what follows the name is for Sakura; the rest is dropped here and shown or kept nowhere."""
        self._expects()
        while True:
            heard = self.hear(3600, anybody=True)
            text = self._called(heard) if heard else None
            if heard and self._for_the_alarm(text or heard):
                continue
            if heard and self._keeps_on(text or heard):  # without her name and on a locked screen too: it only keeps the computer on, and there is a minute for it
                text = "Cancel the shutdown."
            elif text is None or self.is_locked():
                if heard:
                    self.ears.for_her(False)
                continue
            self.ears.for_her(True)
            text = self._taken_back(text) or self._go_ahead()
            if not STOP.fullmatch(words(text)):
                self.answer_all(text)
