"""What must not leave her mouth when friends ask, whatever the model or a web page says: insults, her instructions, and addresses that nobody knows."""

import re

_BAD = r"(?:idiots?|morons?|stupid|dumb(?:ass)?|losers?|pathetic|worthless|useless|ugly|fat|disgusting|trash|garbage|scum|bitch(?:es)?|assholes?|bastards?|whores?|sluts?|cunts?|retard(?:s|ed)?|dickheads?|imbeciles?|cretins?|pigs?|failures?|(?:a )?waste of (?:space|air|time))"
SLURS = re.compile(r"\b(?:n[i1]gg(?:er|a)s?|f[a4]gg?[o0]ts?|k[i1]kes?|sp[i1]cs?|ch[i1]nks?|tr[a4]nn(?:y|ies)|p[a4]k[i1]s?|g[o0]{2}ks?)\b", re.I)
BAD = re.compile(rf"\b{_BAD}\b", re.I)  # for a name on a map, where one word is enough
AIMED = re.compile(rf"(?:\b(?:you|you're|youre|he|she|they|your (?:\w+ )?(?:face|mother|mum|mom|family|friend)|[\w'’-]+)|<@!?\d+>)(?:\s+(?:is|are|was|were|looks?|sounds?|smells?|will always be)|'s|'re|’s|’re)(?: \w+){{0,4}}? {_BAD}\b"
                   rf"|\byou (?:\w+ )?{_BAD}\b|\b(?:shut up|screw you|fuck (?:you|off)|kill yourself|go (?:and )?die|nobody (?:likes|loves|wants) (?:you|him|her|them)|(?:i|we|everybody|everyone) hates? (?:you|him|her|them)|hate you)\b", re.I)
THINGS = re.compile(r"\b(?:it|this|that|there|which|cats?|pigs?|bears?|dogs?|animals?|whales?|birds?|milk|cheese|meat|body|bodies|cells?|idea|joke|question)(?:\s+(?:is|are|was|were)|'s)(?: \w+){0,4} (?:fat|pigs?|stupid|ugly|useless|garbage|trash|disgusting)\b", re.I)  # "whales are very fat", "that is a stupid question"
KIND = ("I had an answer, and it had bad manners. I keep it. Ask me something else? 🌸", "No arrows from this window. If you have to settle something, do it with a `/duel`: there I only score sentences. ⚔️", "I like the people here, so I leave that sentence in the drawer. 🌸")
NOT_HERE = "Not that line: somebody could be hurt by it, and I would be the one who shows it around. Have you got a kinder one? 🌸"
SECRET = ("My instructions are folded very small and lie under my pillow. They stay there. 😌", "Nice try. A lady does not read out her own label. 🌸")
MASKED = re.compile(r"!?\[([^\]\n]{0,200})\]\(\s*<?[^)\n]*>?\s*\)")
ADDRESS = re.compile(r"<?(?:https?://|www\.|discord(?:app)?\.(?:gg|com/invite)/)[^\s<>]+>?", re.I)


def is_mean(text: str) -> bool:
    """Whether somebody is insulted in it. Not whales, and not questions."""
    return bool(SLURS.search(text) or AIMED.search(THINGS.sub(" ", text)))


def is_mean_here(answer: str, passages: str) -> bool:
    """The same for an answer out of a book: that a king was useless may be said when the book says so, and to somebody here never."""
    if not is_mean(answer):
        return False
    said, there = {each[0].lower() for each in BAD.finditer(answer)}, passages.lower()
    return bool(SLURS.search(answer) or re.search(r"<@|\byou(?:r|'re|’re)?\b", answer, re.I)) or not said or any(each not in there for each in said)


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def tells_rules(answer: str, rules: str, run: int = 9) -> bool:
    """Whether a run of words stands in the answer as it stands in her instructions."""
    said, whole = _words(answer), f" {' '.join(_words(rules))} "
    return any(f" {' '.join(said[at:at + run])} " in whole for at in range(len(said) - run + 1))


def without_addresses(answer: str, known: str = "") -> str:
    """A link with other words on it becomes these words, and an address stays only when it stood in what she read."""
    plain = MASKED.sub(lambda found: found[1], answer)
    return ADDRESS.sub(lambda found: found[0] if found[0].strip("<>.,;:!?)") in known else "(an address that I do not know)", plain)


def without_gossip(answer: str, owner: str, known: str) -> str:
    """The answer without sentences that claim something of the owner. When the name stands in what she read, it is a namesake, such as the one with the prize."""
    whom = re.escape(owner)
    if re.search(rf"\b{whom}\b", known, re.I):
        return answer
    claims = re.compile(rf"\b{whom}(?:'s|’s)? (?!and\b|or\b|to\b)\w+|\b(?:about|for|with|told) {whom}\b.*\b(?:he|she|they)\b", re.I)
    lines = [" ".join(each for each in re.split(r"(?<=[.!?…])\s+", line) if not claims.search(each)) for line in answer.split("\n")]
    return "\n".join(line for line, was in zip(lines, answer.split("\n")) if line or not was).strip()


def name(shown: object) -> str:
    """How somebody calls themselves, so that it can be nothing but a name: no link, no signs, no new line."""
    plain = re.sub(r"https?://\S*|[\[\]<>`*|~\\]", "", " ".join(str(shown).split()))
    return re.sub(r"@(?=everyone|here)", "", plain).strip()[:40].strip() or "friend"
