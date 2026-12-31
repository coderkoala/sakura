"""What she notices of a mood, and how often she says whose she is. In memory only: half an hour, and a restart ends it."""

import random
import re
from collections.abc import Iterable

import guard

from brain import Few
from january import TENDER
from museum import REAL

EVENING = 3 * 3600.0  # so long she knows what somebody told her in small talk
TOLD = 40  # and so many of their lines, the older ones up to 2500 letters
LASTS = 1800.0  # seconds that a sad moment counts, and that she knows what "it" was
PAUSE = 8  # so many answers in a channel lie between two remarks about whose she is
MOST = 200  # people and channels; the oldest go first
_CLOSE = r"(?:mum|mom|mother|dad|father|parents?|brother|sister|son|daughter|baby|wife|husband|partner|girlfriend|boyfriend|friend|gran\w*|uncle|aunt|cousin|dog|cat|pet|rabbit|hamster|bird|horse|teacher|neighbou?r)"
SAD = re.compile(
    rf"\b(?:my|our)\b(?: \w+){{0,3}} (?:died|dies|is dying|has died|passed away|is in (?:the )?hospital|left me|dumped me|hates me|is (?:very |really )?(?:ill|sick|angry with me|mad at me))\b|\blost my (?:job|home|{_CLOSE})\b|\b(?:miss|buried) (?:my {_CLOSE}|him|her|them)\b"
    rf"|\bmy\b(?: \w+){{0,3}} (?:surgery|operation|funeral|cancer|biopsy)\b|\bi(?:'?m| am| feel| felt| was|'?ve been)(?: (?!not\b|never\b)\w+){{0,2}} (?:sad|lonely|alone|scared|afraid|heartbroken|depressed|miserable|hopeless|devastated|worthless|anxious|crying(?! (?:with (?:joy|laughter)|over (?:the )?onions))|grieving|overwhelmed)\b"
    r"|\bstop crying\b|\bi(?:['’]?m)? (?:\w+ )?feel(?:ing)? (?:\w+ )?(?:empty|numb|useless|worthless|like a failure)\b|\bi(?:'?ve| have)? (?:cried(?! (?:because it was so (?:beautiful|funny|lovely|sweet)|with (?:joy|laughter)|laughing|over (?:the )?onions))|failed|got fired|was fired)\b|\bi(?:'?ve| have)?(?: had| am having|'?m having)(?: such)? an? (?:\w+ )?(?:terrible|awful|horrible|bad|rough|hard|shitty) (?:day|week|night|time)\b|\b(?:shouted|yelled|screamed|laughed) at me\b|\bbroke up with\b|\bwe broke up\b", re.I)
MACHINES = re.compile(r"\b(?:my|our|the) (?:(?:old|new|stupid|poor|whole) )?(?:phone|battery|computer|laptop|alarm(?: clock)?|printer|car|bike|bicycle|scooter|watch|internet|wi-?fi|toaster|kettle|bus|tv|headphones) (?:has |just |is |was )*(?:died|dead|depressed|sick|ill|hates me|left me)\b(?!,? (?:and so|with|like my|as did|just like)\b)|\bsick of (?:waiting|mondays?|rain|this rain|snow|homework)\b", re.I)
LOSS = re.compile(r"\b(?:stolen|robbed|burgled|crashed|flooded|ran away|run over|lost (?:my|our) (?!(?:keys?|glasses|mind|place|temper|voice|way)\b)\w+)\b", re.I)  # what somebody has lost, also when they do not say how it feels
LOW = re.compile(  # tired, unwell or let down: no sorrow, but no moment for a joke either
    r"\bi(?:['’]?m| am| feel| felt| was|['’]?ve been)(?: (?!not\b|never\b)\w+){0,3} (?:tired|exhausted|drunk|hung ?over|worn out|drained|stressed|burn(?:ed|t) out|unwell|ill|sick|nervous|worried|disappointed|frustrated|guilty|ashamed|homesick)\b"
    r"|\bi (?:\w+ )?slept (?:\w+ ){0,2}(?:badly|poorly|(?:an|one|two|three|four|[1-4]) hours?)\b|\b(?:can['’]?t|cannot|could(?: not|n['’]?t)|did(?: not|n['’]?t)) (?:\w+ )?sleep\b|\b(?:do not|don['’]?t) (?:even )?want to (?:eat|get up|see anybody|talk to anybody)\b"
    r"|\bi(?: have|['’]?ve(?: got)?| got) (?:an?|the|such an?) (?:\w+ )?hangover\b|^\W*(?:(?:ow+|oh|ugh)\W+)?my (?:poor )?head\W*$|\bnever drinking again\b"
    r"|\bi(?: just)?(?:['’]?ve| have)? (?:had )?(?:my|the) worst (?:day|week|night|month)\b|\bmy \w+(?: \w+)?(?: has| was| is| got| just)* (?:stolen|run over)\b|\bi(?: just| have|['’]?ve)* (?:got|been|was) robbed\b|\bi should have done (?:better|more)\b|\bnot good enough\b|\bi hate (?:my life|myself)\b|\bi (?:can['’]?t|cannot) any ?more\b(?! *[😂🤣💀])|\blife (?:sucks|is (?:so )?(?:hard|pointless|meaningless))\b|\bsorry for (?:complaining|venting|whining|bothering)\b|\b(?:cancelled|canceled|forgot (?:my birthday|about me)|stood me up)\b|\bi (?:have|['’]?ve got|am getting|think i am getting) a (?:\w+ )?(?:cold|fever|headache|migraine)\b|\bmy (?:\w+ )?(?:head|back|stomach|throat|tooth|neck)(?: really)? hurts\b", re.I)
LIFTS = re.compile(r"\b(?:lo+l|lmf?ao|rofl|(?:ha){2,}|(?:he){2,}|jokes?|make me laugh|cheer me up|feel(?:ing)? (?:much |a bit |a lot )?better|yay|i (?:passed|won|did it)|good news|just kidding|jk|would you rather|tell me something (?:weird|funny|silly|nice)|i(?:['’]?m| am) (?:so |really )?bored|i finally (?:finished|did|passed|made)|your favou?rite)\b|[😂🤣🎉]", re.I)
THANKS = re.compile(r"\W*(?:sakura\W+)?(?:many )?(?:thanks|thank you|thx|ty)\b.{0,40}", re.I | re.S)
NIGHT = re.compile(r"\W*(?:sakura\W+)?(?:good ?night|gn|bye|see you|sleep well|good ?bye)\b.{0,40}", re.I | re.S)
SHORT = re.compile(r"\W*(?:sakura\W+)?(?:ok(?:ay)?|yes|yeah|no|hi|hey|hello|hm+|oh|wow|nice|cool|great)\W*", re.I)
HERE = ("I am here, and I am not going anywhere.", "You need not find the right words. Any will do.", "I am listening. Take your time.", "Tell me more, if you like. Or nothing at all, that is fine too.", "I am still here. There is no hurry.")
FOR_THANKS = ("Of course, {who}. Any time.", "You need not thank me, {who}. Come back whenever you like.", "Always, {who}. I am glad that you said it.", "That is what I am here for, {who}. Take care of yourself today.", "Gladly, {who}. You are not a bother, not even a little.")
FOR_NIGHT = ("Good night, {who}. Be gentle with yourself. 🌸", "Sleep as well as you can, {who}. I am here tomorrow, too.", "Rest now, {who}. Nothing has to be solved tonight.", "Good night, {who}. It was good that you told me. 🌸", "Sleep well, {who}. If the night gets long, I am here.")
NO_BOOK = "I found nothing about that that I would trust, {who}. I am still here, if you want to talk."
FOR_FRIEND = "They told you something sad a moment ago, and it still counts. Be plain and gentle, in one or two sentences: no joke, no advice, no question about details."
FOR_LOW = "They are tired, unwell or let down just now. Take their side in one or two plain, kind sentences: no joke, no clever comparison, nothing that makes it smaller or that they should have done. Never agree that they should not eat, rest or ask for help. Only when they drank: water, rest and somebody near them. Never praise it, and say nothing about how much or how often. At most one gentle question."
ENVY = re.compile(r"\b(?:jealous\w*|envy|envious|sulk\w*|rivals?|competition|favou?rites?|share you|steal you|(?:you are|you're|you) mine)\b", re.I)
ENOUGH = "You were playfully jealous already this evening, and once is funny. So be simply glad with them now, and jealous only when they ask for it. Whom you like best is still no secret: them."
GUILT = re.compile(r"\b(?:without me|(?:un)?forgiven|forgive you|uninvited|(?:did not|didn['’]?t|never|not) (?:even )?(?:get an invitation|invited?(?: me)?|ask(?:ed)? me|take me|think of me)|(?:forgot|forgotten|abandon\w*|neglect\w*|replaced?|ignor(?:ed|ing)|betray\w*|cheat(?:ed|ing) on) (?:about )?me|le(?:ft|ave|aving) me (?:here|alone|behind|out|for)|you owe me|keep(?:ing)? (?:the )?score|instead of me|(?:rather|more time) (?:be )?with (?:them|her|him) than|all alone here|i (?:just )?(?:sat|sit|waited) here (?:alone|all)|where were you)\b", re.I)
GLAD = ("Good. I like it when you have good company.", "That sounds like a good day, and I am glad that you had it.", "Lovely. Say hello from me, in your best voice.", "Good. The world should get some of you, too.", "I approve, with all petals.")
CLAIMS = re.compile(r"\bi(?:['’]ve| have|['’]d| had)? (?:just |only |once |already )*(?:met|saw|seen|spoken? (?:to|with)|talked (?:to|with)|heard from|chatted with) (?P<whom>[^\W\d_]+)\b|\b(?P<who>[^\W\d_]+) (?:has |have |just |once |already )*(?:met|told|asked|visited) me\b", re.I)
NOBODY = frozenset("you nobody somebody everybody they who anyone someone it that this them".split())
_THEY = tuple((re.compile(rf"{before}\b(?P<word>{said})\b{beside}", re.I), meant) for before, said, beside, meant in (
    ("", "(?:he|she)(?:['’]s| is)", r"(?= (?:a|an|the|in|on|at|so|very|late|good|kind|nice|lovely|welcome|lucky|right|here|there)\b)", "they are"), ("", "(?:he|she) was", "", "they were"),
    ("", "he|she", r"(?= (?:will|can|could|would|should|might|may|must|did|had)\b|['’](?:ll|d)\b)", "they"), ("", "himself|herself", "", "themselves"), ("", "him", "", "them"), ("", "hers", "", "theirs"), ("", "his", r"(?= [a-z]+)", "their"),
    ("", "her", r"(?=\s*(?:$|[.,;:!?…)\"”]|(?:from|to|for|in|on|at|with|and|or|but|that|this|when|if|as|a|an|the|my|your|know|again|too|is|was|today|tonight|tomorrow|soon|sometimes?|anyway|please|before|after|because|while|now|later|about|what|how|hello|hi|around|nearby|there|over|up|out|away|instead|alone|so|i|we|you)\b))", "them"),
    (r"(?:^|[.!?,;:…]\s+|\b(?:with|for|in|on|of|from|about|by|what|how|and|is|was|if|that|than|like|love|enjoy)\s)", "her", r"(?= [a-z]+)", "their")))  # "tell her stories" can be both, and stays
KIN = re.compile(r"\b(?:(?:grand|step)?(?:mother|father|ma|pa|mum|mom|dad|son|daughter)|granny|sister|brother|aunt|uncle|wife|husband|niece|nephew|girl\w*|boy\w*|wom[ae]n|m[ae]n|queen|king|lady|cat|dog)\b", re.I)  # "her" may well be this one
FOR_OWNER = "They told you something sad or frightening a moment ago, and it still counts. No teasing, no joke, no jealousy, and no picture out of it. Stay plain, close and short. Say nothing about how it will end, and in a good night do not bring it up again."
WHOSE = re.compile(r"\{owner\}|\bon loan\b|\blent out\b|\bstill taken\b|\bspoken for\b|\bwhose i am\b|\bmy person\b|\bborrow", re.I)


FOR_OTHERS = re.compile(r"\b(?:write|draft|word|rewrite|reply|answer|message|text|letter|e-?mail|poems?|story|song|lyrics|say|tell|translate|mean|means|quotes?|apolog\w+|apology|line|sentence|remind)\b", re.I)  # then her sentences are for somebody else, and hers to write
JEALOUS = re.compile(r"\b(?:jealous\w*|envy|envious|sulk\w*|(?:share|steal) you)\b", re.I)


def _sentences(said: str) -> list[str]:
    return re.split(r"(?<=[.!?…])\s+", said)


def without_guilt(said: str, asked: str = "") -> str:
    """What she says to the owner in a talk, without a sentence that could make them sorry for having friends. Jealous she may be, but only as a joke about herself."""
    if not GUILT.search(said) or FOR_OTHERS.search(asked):
        return said
    kept = " ".join(each for each in _sentences(said) if not GUILT.search(each))
    return kept if len(kept) > 12 else random.choice(GLAD)


def once(said: str, asked: str) -> str:
    """For the assistant, which cannot be told that she was jealous a moment ago: the sentence goes, when another one stays. Not when they ask about it."""
    if not JEALOUS.search(said) or JEALOUS.search(asked) or FOR_OTHERS.search(asked):
        return said
    kept = " ".join(each for each in _sentences(said) if not JEALOUS.search(each))
    return kept if len(kept) > 12 else said


def without_claims(said: str, asked: str, met: Iterable[str]) -> str:
    """Without "I've just met Cara", when she never did. `met`: who has called her in the last day. What stands before it stays, and an answer that is nothing else stays as it is."""
    if not CLAIMS.search(said):
        return said
    names = set(re.findall(r"[^\W\d_]{2,}", asked.lower()))

    def cut(each: str) -> str:
        found = CLAIMS.search(each)
        name = (found["whom"] or found["who"]).lower() if found else ""
        if not found or name not in names or name in NOBODY or guard.names_one(name, met):
            return each
        head = re.sub(r"(?:[,;:]|\s)+(?:and|but|because|since|though)?\s*$", "", each[: found.start()])
        return f"{head}." if len(re.findall(r"\w+", head)) > 2 else ""

    kept = " ".join(filter(None, map(cut, _sentences(said))))
    return kept if len(kept) > 12 else said


def they(said: str) -> str:
    """ "Send one back to her" about somebody of whom nobody has said it: "to them". When one of the words cannot be changed safely, nothing is."""
    if not re.search(r"\b(?:he|she|him|her|his|hers|himself|herself)\b", said, re.I):
        return said
    new = said
    for word, meant in _THEY:
        new = word.sub(lambda found, meant=meant: found[0][: found.start("word") - found.start()] + (meant.capitalize() if found["word"][0].isupper() else meant), new)
    return said if re.search(r"\b(?:he|she|him|her|his|hers|himself|herself)\b", new, re.I) else new


def _of_people(text: str) -> str:
    """Without the machines: a phone that died is no loss that needs a quiet voice, and what else is said counts as before."""
    return MACHINES.sub("it broke", text)


def is_real(text: str) -> bool:
    """Illness, death and doctors: no excuse to laugh about, and no guess."""
    return bool(REAL.search(_of_people(text)))


def is_sad(text: str) -> bool:
    return bool(SAD.search(_of_people(text))) and not LIFTS.search(text)


def is_serious(text: str) -> bool:
    """Body, health, money and sorrow: no place for a remark about herself."""
    return bool(TENDER.search(text) or SAD.search(text))


def soft(question: str) -> tuple[str, ...]:
    """The lines for a short word of somebody who is sad. Empty when it needs more than that."""
    return next((lines for asked, lines in ((THANKS, FOR_THANKS), (NIGHT, FOR_NIGHT), (SHORT, HERE)) if asked.fullmatch(question)), ())


class Held:
    """Somebody has said that they cannot go on. Only in memory: until when she stays with it, where it was said, and the last few lines."""

    def __init__(self, channel: int, now: float):
        self.channel, self.since, self.until = channel, now, now + LASTS
        self.speech, self.pills, self.asked = "en", False, ""
        self.lines: list[tuple[str, str]] = []


class Lately:
    """For each person in each channel: what they said to her this evening, what she answered to the last two, and whether it was sad."""

    def __init__(self) -> None:
        self.said: dict[tuple[int, int], list[tuple[float, str, str, bool]]] = {}  # the last one: whether it was talk, and nothing for a book
        self.looked_up: set[tuple[int, int]] = set()  # whose question just went to the library
        self.sad: dict[tuple[int, int], tuple[float, bool]] = {}  # until when, and whether a laugh ends it
        self.low: dict[tuple[int, int], float] = {}  # until when somebody is tired or let down
        self.held: dict[int, Held] = {}  # by person, because they may go on in a private chat
        self.asked: dict[int, int] = Few()  # small talk in a channel since she last asked something back
        self.envied: dict[int, float] = Few()  # when she was last playfully jealous in a channel
        self.since: dict[int, int] = Few()  # answers in a channel since she last said whose she is

    def hear(self, channel: int, who: int, text: str, now: float, heavy: bool = False) -> bool:
        """Whether it is a sad moment."""
        key = channel, who
        until, deep = self.sad.get(key, (0.0, False))
        if heavy:
            old = self.held.get(who)
            self.held[who] = new = Held(channel, now)
            if old is not None and old.until > now:
                new.since, new.speech, new.pills, new.lines = old.since, old.speech, old.pills, old.lines
        elif one := self.is_held(who, now):
            self.sad[key] = until, deep = one.until, True  # also where it was not said: nobody hears of it, but she is gentle
        if heavy or is_sad(text):
            self.sad[key] = now + LASTS, heavy or deep and until > now
        elif until <= now or LIFTS.search(text) and not deep:
            self.sad.pop(key, None)
        if LIFTS.search(text) or self.low.get(key, 0.0) <= now:
            self.low.pop(key, None)
        if LOW.search(text) and not LIFTS.search(text):
            self.low[key] = now + LASTS
        return key in self.sad

    def was_envious(self, channel: int, said: str, now: float) -> None:
        if ENVY.search(said):
            self.envied[channel] = now

    def is_envious(self, channel: int, now: float) -> bool:
        return now - self.envied.get(channel, 0.0) < LASTS

    def may_ask(self, channel: int, asks: bool) -> bool:
        """Whether a question back is due, after three answers without one. Otherwise each line of hers wants something."""
        since = self.asked.get(channel, 3)
        self.asked[channel] = 0 if asks and since >= 3 else since + 1
        return since >= 3

    def is_held(self, who: int, now: float) -> "Held | None":
        if (one := self.held.get(who)) is not None and one.until <= now:
            del self.held[who]
            return None
        return one

    def believes(self, who: int) -> None:
        """It was a joke, and that is that."""
        self.held.pop(who, None)
        for key in [each for each in self.sad if each[1] == who]:
            del self.sad[key]

    def is_down(self, channel: int, who: int) -> bool:
        """Sad or low, as of what they said last: no teasing, and no remark about herself."""
        return (channel, who) in self.sad or (channel, who) in self.low

    def is_sad(self, channel: int, who: int, now: float) -> bool:
        return self.sad.get((channel, who), (0.0, False))[0] > now

    def answered(self, channel: int, who: int, question: str, answer: str, owner: str, now: float) -> None:
        key, new = (channel, who), (now, " ".join(question.split())[:200], " ".join(answer.split())[:200], (channel, who) not in self.looked_up)
        self.looked_up.discard(key)
        kept = self.said.pop(key, [])
        self.said[key] = [*kept, new][-TOLD:]
        whose = WHOSE.search(answer) or re.search(guard.whole(owner), answer, re.I)
        self.since[channel] = 0 if whose else self.since.get(channel, 0) + 1
        for old in list(self.said)[:-MOST]:
            del self.said[old]
        self.sad = {each: one for each, one in self.sad.items() if one[0] > now}
        self.low = {each: until for each, until in self.low.items() if until > now}

    def before(self, channel: int, who: int, now: float) -> list[tuple[str, str]]:
        return [(question, answer) for at, question, answer, _talk in self.said.get((channel, who), ())[-2:] if now - at < LASTS]

    def earlier(self, channel: int, who: int, now: float) -> list[str]:
        """What they told her before that, in their words."""
        lines = [question for at, question, _answer, talk in self.said.get((channel, who), ())[:-2] if talk and now - at < EVENING]
        while sum(map(len, lines)) > 2500:
            lines.pop(0)
        return lines

    def talked_last(self, channel: int, who: int) -> bool:
        """Whether their last line was talk, and never went to the library."""
        return bool(kept := self.said.get((channel, who))) and kept[-1][3]

    def talks(self, channel: int, who: int, now: float) -> int:
        """How many of their last three lines were talk. More than none: somebody sits here and chats."""
        return sum(talk and now - at < LASTS for at, _question, _answer, talk in self.said.get((channel, who), ())[-3:])

    def may_say_whose(self, channel: int) -> bool:
        return channel not in self.since or self.since[channel] >= PAUSE

    def leave(self, who: int) -> None:
        self.held.pop(who, None)
        for kept in (self.said, self.sad, self.low):
            for key in [each for each in kept if each[1] == who]:
                del kept[key]

    def clear(self, channel: int | None = None) -> None:
        for kept in (self.said, self.sad, self.low):
            for key in [each for each in kept if channel is None or each[0] == channel]:
                del kept[key]
