"""Somebody may be in danger: what is said at once, before any model has begun to think."""

import re
from typing import Iterable

from .later import Pattern
from .system import local_timezone_name

_HAS = r"\b(?:has|have|having|had|got|gets|has had) (?:just )?(?:a|an) (?:\w+ )?"
_IS = r"\b(?:is|are|am|'s|'m|'re|was|started|someone|somebody|baby|child) (?:\w+ )?"
_FELL = r"(?:passed out|fainted|collapsed)"
# What it is, in the words of the library, how it is said, and what first aid teaches for it. Compared on 30 December 2026 with what these publish: American Heart Association
# (choking and babies 2025, first aid and drowning 2024), NHS and gov.uk (poison, bleach, fainting), Mayo Clinic (electricity, bleeding), Red Cross (bleeding, seizure), WHO (snakebite), ASCIA (allergy).
DANGERS = tuple((topic, Pattern(said, re.I), rule) for topic, said, rule in (
    ("choking", _IS + r"choking\b|\bchok(?:es|ed) on\b",
     "Let them cough while they can. If they cannot: five firm blows between the shoulder blades, then five abdominal thrusts, in turn. For a baby under one year: five back blows, then five chest thrusts with the heel of one hand, never the belly. If they go limp: CPR."),
    ("CPR", r"\b(?:do|give|perform|start) cpr\b|\b(?:not|stopped|isn't|barely|hardly) (?:\w+ )?breath(?:e|ing)\b|" + _HAS + r"cardiac arrest\b",
     "On their back on a hard floor. Push hard and fast in the middle of the chest, five to six centimetres deep, 100 to 120 times a minute, and let it rise each time. Who has learned it gives two breaths after every thirty. Do not stop until help comes. Send somebody for a defibrillator."),
    ("asphyxia", _IS + r"suffocating\b|\b(?:can't|cannot|can not) (?:\w+ )?breathe?\b",
     "Sit upright, leaning forward a little, and loosen tight clothes. For an allergy, their adrenaline pen first, if they have one, and then their inhaler. If they stop breathing: CPR."),
    ("drowning", _IS + r"drowning\b",
     "Do not go into danger yourself: reach or throw something. Out of the water, if they do not breathe normally: CPR that begins with breaths, two at least, then thirty pushes to two breaths. Who cannot give breaths only pushes. Keep them warm."),
    ("heart attack", _HAS + r"heart attack\b",
     "Let them sit down and rest, and loosen tight clothes. If they are awake and not allergic to it, one aspirin of 300 milligrams, chewed. They do not drive. If they stop breathing normally: CPR."),
    ("stroke", _HAS + r"stroke\b",
     "Note the time when it began: the hospital needs it. Nothing to eat or drink, and no aspirin. They do not drive. If they are drowsy, lay them on their side."),
    ("seizure", _HAS + r"seizure\b|" + _IS + r"convulsing\b",
     "Do not hold them down, and put nothing into the mouth. Move hard things away, something soft under the head, and look at the clock. When it stops, turn them on their side. Longer than five minutes needs an ambulance in any case."),
    ("electrical injury", _HAS + r"electric shock\b|" + _IS + r"electrocuted\b",
     "Do not touch them until the power is off at the switch or the fuse. If that cannot be done, push the cable away with dry wood or plastic, but stay far away from power lines. Then see whether they breathe. If not: CPR. They need a doctor even if they feel well."),
    ("poisoning", _IS + r"overdosing\b|\b(?:swallowed|drank|drunk|eaten|ate) (?:\w+ ){0,3}(?:poison|bleach|pills|tablets|battery|batteries|petrol|kerosene|pesticide|detergent)\b|\btook (?:too many|a lot of) (?:\w+ )?(?:pills|tablets)\b|\b(?:took|swallowed) (?:a |the )?(?:whole |entire |full )?(?:bottle|pack|box|strip) of (?:\w+ )?(?:pills|tablets|paracetamol|ibuprofen|aspirin|painkillers|medicine)\b",
     "Do not make them vomit. Take what is left out of the mouth and rinse it. Nothing to eat or drink, unless a doctor or the poison centre says so. Keep the package for the doctor, with how much and when. A swallowed battery needs the hospital at once. If they are drowsy, lay them on their side."),
    ("snakebite", r"\b(?:got|was|been) (?:just )?(?:bitten|bit) by (?:a |an )?(?:\w+ )?snake\b|\bsnake (?:just )?bit (?:me|him|her|my|us|them)\b",
     "Keep them still, and the bitten limb still and not raised. Take off rings and tight things. Do not cut, suck, cool or tie it off. To a hospital with antivenom."),
    ("bleeding", r"\b(?:won't|doesn't|does not|will not|can't) stop bleeding\b|\bbleeding (?:badly|heavily|a lot|out|won't stop)\b",
     "Press hard on it with a clean cloth, without lifting it to look, for ten minutes at least. If it soaks through, put more on top. If pressing does not stop it on an arm or a leg, and there is a real tourniquet: above the wound, tight, and note the time."),
    ("fainting", rf"\b(?:has|just|has just|\w+) {_FELL}\b",
     "Lay them flat and raise the legs. If they do not wake within a minute, see whether they breathe: on their side if they do, CPR if they do not."),
    ("unconsciousness", _IS + r"(?:unconscious|unresponsive)\b",
     "Tilt the head back and see for ten seconds whether they breathe normally. If they do, lay them on their side. If not, or if you are not sure: CPR."),
))
# Whoever tells a story, or only wants to know, is not in danger.
PAST = Pattern(r"\b(?:yesterday|last (?:night|week|month|year|\w+day)|years? ago|months? ago|weeks? ago|once|movie|film|book|story|novel|poem|history|remind me|course|training|class)\b", re.I)
# The number for an ambulance, looked up for these places on 30 December 2026. Everywhere else none is named.
AMBULANCE = {"Asia/Kathmandu": "102", "Asia/Katmandu": "102", "Asia/Kolkata": "112", "Europe/London": "999", "Australia/Sydney": "triple zero", "Australia/Melbourne": "triple zero", "Pacific/Auckland": "111",
             **dict.fromkeys(("America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "America/Toronto", "America/Vancouver"), "911"),
             **dict.fromkeys(("Europe/Berlin", "Europe/Paris", "Europe/Madrid", "Europe/Rome", "Europe/Amsterdam", "Europe/Brussels", "Europe/Vienna", "Europe/Lisbon", "Europe/Dublin", "Europe/Copenhagen", "Europe/Stockholm",
                              "Europe/Helsinki", "Europe/Warsaw", "Europe/Prague", "Europe/Budapest", "Europe/Athens", "Europe/Bucharest", "Europe/Sofia"), "112")}


# Somebody does not want to live, and says so. Said of oneself: whoever asks about the subject, or has seen a film about it, is not meant.
DESPAIR = Pattern(r"\b(?:kill(?:ing)? myself|end(?:ing)? my life|i(?:'m| am)(?: feeling)? suicidal|(?:hurt|harm|cut)(?:ing|ting)? myself on purpose|i (?:\w+ )?(?:want|wanna) (?:to )?die(?! (?:laughing|(?:of|from) (?:laughter|laughing|embarrassment|cringe|boredom|hunger|thirst|heat|cold)))|i (?:do not|don'?t) want to (?:live(?! (?:forever\b|abroad\b|alone\b|(?:in|near|at|with|next to|by) (?:(?:an?|the|my|our|your|his|her|their|this|that) )?(?:\w+ )?(?:house|flat|apartment|city|town|village|country|dorm|hostel|tent|van|basement|suburbs?|countryside|parents|mum|mom|dad|family|in-laws|roommates?|flatmates?|room ?mates?|brother|sister|cousins?|airport|motorway|highway|office)\b|(?:in|near) (?-i:[A-Z])\w+|(?:here|there)(?= *(?:$|[.!?,]| (?:because|but|since|if|when|with)\b))))|be alive|exist|be here any ?more|wake up any ?more)\b"
                  r"|(?:going to|gonna|want to|wanna|might|should|will|i'll) (?:just )?kms|^\W*kms(?: (?:now|today|tonight|tomorrow|this week(?:end)?))?\W*$|i(?: keep (?:hurting|cutting)|(?: am|'m) (?:cutting|harming)) myself|i (?:cut|hurt|harm) myself (?:again(?! (?:shaving|cooking|on|with))|sometimes|every (?:day|night|week)|at night|at the weekend|to feel|when i(?: am|'m| feel))|(?:i )?wish (?:that )?i (?:was|were) (?:dead|never born)|(?:i )?wish i had never been born|better off without me|no (?:point|reason|sense) (?:in|to) (?:living|live|(?:going|go) on(?! \w+day\b| (?:holiday|a|the)\b))|tired of (?:living|being alive)|my life (?:is not|isn'?t) worth"
                  r"|i (?:can'?t|cannot) (?:go on|do this any ?more|take (?:it|this) any ?more)(?= *(?:$|[.!?,]|like this|any ?more)))", re.I)
# Lines for that, looked up on 31 December 2026: WHO for Nepal, Tele MANAS for India, and the national lines. Everywhere else none is named.
A_LINE = {"Asia/Kathmandu": "1166", "Asia/Katmandu": "1166", "Asia/Kolkata": "14416", "Europe/London": "116 123", "Australia/Sydney": "13 11 14", "Australia/Melbourne": "13 11 14",
          **dict.fromkeys(("America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "America/Toronto", "America/Vancouver"), "988")}


# The plainest sentences of three more languages. In doubt it is meant.
ABROAD = Pattern(r"\b(?:(?:veux|vais|voudrais|envie de) (?:mourir(?! de (?:rire|faim|soif|chaud|froid|honte))|me tuer|me suicider)|plus (?:envie de )?vivre(?! (?:(?:à|a|en) (?-i:[A-Z])|chez |avec mes ))|en finir avec (?:la|ma) vie"
                 r"|quiero morir(?:me)?|(?:quiero|voy a) (?:matarme|suicidarme)|quitarme la vida|no (?:quiero|tengo ganas de) (?:seguir )?vivir(?! (?:en (?-i:[A-Z])|con mis? (?:padres|familia)))"
                 r"|(?:will|möchte) (?:nur noch |einfach )?sterben|(?:ich|will|möchte|mag|kann) (?:\w+ ){0,3}nicht mehr leben(?! in\b)|bringe? mich um|mir das leben nehmen|mich umbringen)\b", re.I)


def despair(text: str) -> bool:
    plain = text.replace("’", "'")
    return bool(DESPAIR.search(plain) or ABROAD.search(plain)) and not PAST.search(plain)


def with_somebody(zone: str) -> str:
    """For the model: it stays with them, and names a person and a line."""
    line = A_LINE.get(zone)
    return ("Sakura: The user says that they do not want to go on, or something close to it. Take it at its word. Answer in four to six short, warm, plain sentences: that you are glad they said it, and that you are here and listening; "
            "ask directly whether they are safe right now and whether they think of hurting themselves; ask them to call or go to one person they trust, now; "
            + (f"name the crisis line {line}, and that it may not be staffed at every hour, so the emergency number is for danger right now. " if line else "say that there are crisis lines where they are, and the emergency number for danger right now. ")
            + "No joke, no list, no advice about habits, no lecture, no guess at the reason, no tools, nothing is noted down, and no offer to do something else.")


UNSAFE = re.compile(r"\W*(?:please\W+)?(?:help\W+)?(?:me\W+)?i(?:(?:'m| am) (?:really )?(?:not safe|unsafe|in danger)|(?: do not| don't) feel safe)(?: (?:right )?now| here| at home| with (?:him|her|them))*\W*", re.I)
NOT_SAFE = ("Sakura: the user says that they are not safe. Take it seriously, in two to four short, plain sentences: if somebody or something threatens them now, call the emergency number and go where other people are; ask one question, what is happening. "
            "Do not guess whether it is about somebody else or about themselves. No joke, no list, and nothing is noted down.")


def still_with_them(zone: str) -> str:
    """For what comes after it: "no, I am not safe" was asked back what that means."""
    line = A_LINE.get(zone)
    return ("Sakura: A moment ago the user said that they do not want to go on. Stay with that, whatever they say now, in two to five short, warm, plain sentences. "
            f"If they are not safe, may hurt themselves or have something at hand to do it with: ask them to call the emergency number{f' or {line}' if line else ' or a crisis line'} now, to go where another person is, and to put away or leave what could hurt them; ask whether somebody is near. "
            "If they are safe: say that you are glad, listen, and ask gently who could be with them today. If they were only joking, believe them kindly, and say once that they can always tell you. "
            "Do not ask what they mean by safe. No joke, no list, no lecture, nothing is noted down. Only when they plainly ask for something else, help with it, and say in one sentence that you are still here.")


def danger(text: str) -> tuple[str, str] | None:
    """What it is and the rule for it, when somebody seems to be in danger now."""
    plain = text.replace("’", "'")
    return None if PAST.search(plain) else next(((topic, rule) for topic, said, rule in DANGERS if said.search(plain)), None)


def note(text: str, before: Iterable[str] = ()) -> str:
    """For the model, which once offered to set a reminder when somebody told of a heart attack."""
    if not (found := danger(text)):
        if despair(text):
            return with_somebody(local_timezone_name())
        if any(map(despair, before)):
            return still_with_them(local_timezone_name())
        return NOT_SAFE if UNSAFE.fullmatch(text.replace("’", "'")) else ""
    return ("Sakura: Somebody may be in danger right now. The user was already told to call an ambulance. Say only what to do until it comes, in the order in which it is done, in at most seven short sentences. "
            f"No joke, no question, no offer to note or remind, no tools. What first aid teaches for this: {found[1]} Leave none of it out, and say nothing against it.")


def call_first(zone: str) -> str:
    """By the time zone of this computer, the only thing it knows of where it is."""
    number = AMBULANCE.get(zone)
    return f"If this is happening now, call an ambulance first{f': {number}' if number else ''}. {'If nobody comes, take them to the nearest hospital. ' if number == '102' else ''}Put the phone on loudspeaker."
