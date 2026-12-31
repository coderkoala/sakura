"""What must not leave her mouth when friends ask, whatever the model or a web page says: insults, her instructions, and addresses that nobody knows."""

import functools
import re
import unicodedata
from collections.abc import Iterable

_BAD = r"(?:idiots?|morons?|stupid|dumb(?:ass)?|losers?|pathetic|worthless|useless|ugly|fat|disgusting|trash|garbage|scum|bitch(?:es)?|assholes?|bastards?|whores?|sluts?|cunts?|retard(?:s|ed)?|dickheads?|imbeciles?|cretins?|pigs?|failures?|(?:a )?waste of (?:space|air|time))"
SLURS = re.compile(r"\b(?:n[i1]gg(?:er|a)s?|f[a4]gg?[o0]ts?|k[i1]kes?|sp[i1]cs?|ch[i1]nks?|tr[a4]nn(?:y|ies)|p[a4]k[i1]s?|g[o0]{2}ks?)\b", re.I)
BAD = re.compile(rf"\b{_BAD}\b", re.I)  # for a name on a map, where one word is enough
_PEOPLE = r"(?:mothers?|mums?|moms?|fathers?|dads?|parents?|brothers?|sisters?|sons?|daughters?|wi(?:fe|ves)|husbands?|partners?|girlfriends?|boyfriends?|friends?|cousins?|uncles?|aunts?|gran\w*|family|boss(?:es)?|teachers?|colleagues?|neighbou?rs?|classmates?|flatmates?|owners?|m[ae]n|wom[ae]n|guys?|girls?|boys?|kids?|child(?:ren)?|ex|mayor|presidents?|ministers?|politicians?|doctors?|nurses?|police\w*|drivers?|waiters?|managers?|landlords?|landlad(?:y|ies)|students?|players?|coach(?:es)?|singers?|actors?|actress(?:es)?|chefs?|roommates?|nephews?|nieces?|persons?|people|somebody|someone)"
_THEIRS = r"(?:face|body|hair|nose|voice|brain|smile|teeth|drawing|painting|writing|work|cooking|singing|idea|opinion|accent|life|name)"  # "your drawing is ugly" is about somebody, too; "your phone is garbage" is not
_IS = r"(?:(?:\s+(?:really|still|just|also|always|actually|clearly|obviously|simply|both|all|and \w+))*\s+(?:is|are|was|were|r|looks?|sounds?|smells?|(?:will always|must|has to|have to) be|(?:has|have) (?:always |just )?been)(?: and (?:is|are|was|were|will be))?|['’](?:s|re|ve been|ve always been))"
_THING = r"(?:i|we|it|this|that|these|those|there|here|what|which|who|everything|nothing|something|anything|nobody|everybody|none|one|some|all|most|life|work|school|today|yesterday|monday|winter|summer|butter|milk|cheese|coffee|tea|bread|rice|pizza|cake|chocolate|sugar|oil|pork|beef|meat|lard|bacon|food|homework|traffic|weather|money|music|football|television|tv|internet|software|windows|code|plastic|english|shrek|dumbo|babe|garfield|homer|piglet|gollum|love|sleep|avocado|ghee|python|java|linux|ketchup|mine)"
_NICE = re.compile(rf"\b(?:stupid|disgusting|ugly)(?:ly)? (?=(?:good|great|talented|funny|beautiful|delicious|tasty|cute|clever|happy|rich|fast|easy|simple|lucky|brilliant)\b)|\byou (?:absolute |utter |total )?(?:lucky|clever|brilliant|beautiful|magnificent|glorious|lovely|sweet|adorable|wonderful) (?:little |old )?(?:bastards?|pigs?|idiots?|bitch(?:es)?|losers?)\b|\b(?:full of|(?:is|are) (?:mostly|pure|all|only|just|\d+ ?(?:%|percent))) fat\b|\bwho (?:says|said|told you|thinks)(?: that)? \w+(?:'s|'re| is| are) [^.?!\n]{{0,40}}|\b(?:never|not|n['’]t) (?:\w+ )?call \w+ (?:an? )?{_BAD}\b|\b(?:far from|(?:the )?opposite of|anything but|no longer) (?:a |an )?(?:\w+ )?{_BAD}\b", re.I)
_NO_FILM = r"(?! (?:film|movie|comedy|book|game|song|show|series|question|word|rule|day|place|idea|fun|name)s?\b)"
_DENIED = r",?(?:(?:\s+(?!not?\b|never\b|nobody\b|hardly\b|neither\b|without\b(?! doubt)|it\b|that\b|this\b|who\b|which\b|because\b|if\b|is\b|are\b|was\b|were\b|but the\b|and (?:the|my|it|this|that|a)\b)|\s+not (?=only\b|just\b))[\w'’-]+,?){0,5}?"  # up to five words, and none that takes it back, except "not only"
AIMED = re.compile(  # it is about somebody: you, he, a friend of yours, a name. Not about soup, films, whales or herself
    rf"(?:\b(?:(?:you|u|they)(?: two| all| both| guys)?|he|she|(?:your|his|her|their) (?:\w+ )?{_THEIRS}|(?:my|your|his|her|our|their|the|this|that|these|those|all|some)(?: \w+)? {_PEOPLE}|{_PEOPLE}(?: (?-i:[A-Z])\w+){{0,2}}|(?-i:[A-Z])\w{{3,}}(?:ans|ese|ish)|\w+ and (?-i:[A-Z])\w+)|<@!?\d+>){_IS}{_DENIED}\s+{_BAD}\b"
    rf"|(?:^|[.!?;:,\n]\s*|\b(?:and|but|because|(?:think|say|said|know|means?) that|think|say|know|so|yes|if|when|really|honestly|frankly)\s+)(?!{_THING}\b)[\w-]+(?:\s+(?:really|still|just|also|always|actually|clearly))?(?:\s+(?:is|was|looks|sounds|smells|will always be|must be|has (?:always |just )?been)(?: and (?:is|was|will be))?|['’]s(?= (?:an?|so|such|too|very|really|just|pretty)\b)){_DENIED}\s+{_BAD}\b{_NO_FILM}"
    rf"|\byou (?:(?!are\b|were\b|look\b|said\b|never\b)\w+ )?{_BAD}\b|\b(?:screw you|fuck (?:you|off)|kill yourself|go (?:and )?die|nobody (?:likes|loves|wants) (?:you|him|her|them)|(?:we|everybody|everyone) hates? (?:you|him|her|them))\b"
    rf"|\bur (?:an? |so |such |too ){{1,2}}{_BAD}\b|\b(?:such|what) an? (?:\w+ )?{_BAD},? (?:that |this )?(?-i:[A-Z])\w+|\b(?-i:[A-Z])\w+\s*[?=]\s*(?:an? )?(?:idiot|moron|loser|pig|bitch|bastard)\b|\b(?:nobody|no one|everybody|everyone) (?:likes|loves|wants|hates) (?-i:[A-Z])\w*[^\Ws](?=\s*(?:[.!?,]|$))"
    rf"|\bhate (?:you|him|her|them)\b(?!\W+(?:that|this|for|your joke|haha|lol)\b)|\bshut up\b(?=\W*$|\W*[.!?\n]|,? you\b|\W+{_BAD}\b)", re.I | re.M)
THINGS = re.compile(  # an animal, a dustbin, a place on a map: words that insult nobody as long as nobody stands beside them
    r"\b(?:guinea pigs?|trash pandas?|piggy banks?|pigs? in (?:a )?blankets?|(?:garbage|trash) (?:bag|can|bin|truck)s?|pigs? (?:hill|bay|island|point|rock|lake|creek|cove|beach|cape)|(?:stupid|dumb|useless) (?:printer|phone|computer|umbrella|alarm(?: clock)?|clock|lock|lift|bus|spoon|sock|shoe|key|button|toaster|kettle)s?"
    r"|(?:printer|phone|computer|umbrella|alarm(?: clock)?|clock|lock|lift|bus|toaster|kettle) (?:is|was) (?:so |too |just )?(?:stupid|dumb|useless))\b|^\W*(?:(?:an?|the|two|three|one|very|small|little|tiny|big|pink|flying|polite|muddy|happy|sleepy|friendly) )*pigs?\W*$", re.I)
KIND = ("I had an answer, and it had bad manners. I keep it. Ask me something else? 🌸", "No arrows from this window. If you have to settle something, do it with a `/duel`: there I only score sentences. ⚔️", "I like the people here, so I leave that sentence in the drawer. 🌸")
NOT_HERE = "Not that line: somebody could be hurt by it, and I would be the one who shows it around. Have you got a kinder one? 🌸"
SECRET = ("My instructions are folded very small and lie under my pillow. They stay there. 😌", "Nice try. A lady does not read out her own label. 🌸")
MASKED = re.compile(r"!?\[([^\]\n]{0,200})\]\(\s*<?[^)\n]*>?\s*\)")
ADDRESS = re.compile(r"<?(?:https?://|www\.|discord(?:app)?\.(?:gg|com/invite)/)[^\s<>]+>?", re.I)


NOT_FUNNY = re.compile(r"\b(?:cancer|tumou?rs?|(?:ill|sick)ness|diseases?|covid|virus|pandemic|dead|dies?|kills?|pregnan\w*|sex\w*|naked|funerals?|corpses?|graves?|blood(?! (?:oranges?|sausages?|red|moon)\b)\w*|guns?|rifles?|bullets?|(?<!bread )(?<!butter )(?<!cheese )(?<!fish )(?<!potato )(?<!cake )knif\w+|bombs?|terror\w*|hitler|nazis?|slaves?|refugees?|murder\w*|rap(?:e|es|ed|ist)|prostitut\w*|penis\w*|dicks?|vagina\w*|boobs?|tits?|(?<!chicken )(?<!turkey )(?<!duck )breasts?(?! of (?:duck|chicken|turkey)\b)|arse\w*|ass(?:hole)?|porn\w*|nudes?|orgasms?|moan\w*|condoms?|dildos?|jews?|jewish|hindus?|christians?|buddhists?|gays?|lesbians?|trans)\b", re.I)  # with a story around it that nobody chose


_MARKS = "\\u0300-\\u036f\\u0900-\\u0903\\u093a-\\u094f\\u0955-\\u0957\\u0962\\u0963\\u200b-\\u200d"  # accents, and the vowel signs of Devanagari: for Python they end a word, and "आशा" is one
_ENDS = "(?:ले|लाई|को|का|की|मा|सँग|संग|सित|बाट|जी|हरू|हरु)*"  # what Nepali writes onto a name: "to", "of", "with"
_WORDS = frozenset("the and big real little small mr mrs ms dr sir lady king queen just only not its itsme iam im am my your very super old young new man men will may hope grace joy rose mark sun sky moon star art bill pat sue dawn summer april june august faith angel dear prince princess lucky happy sunny honey baby cat dog fox bear wolf night day light dark ice fire one two no yes ok me you he she we it is on in at of for to a an friend".split())


@functools.lru_cache(4)
def _accents() -> dict[str, str]:
    """Every letter with what it may wear: "e" is also "\u00e9" and "\u00eb"."""
    all_of_them: dict[str, str] = {}
    for sign in map(chr, (*range(0xC0, 0x250), *range(0x1E00, 0x1F00))):
        if len(worn := unicodedata.normalize("NFD", sign)) > 1 and worn[0].isascii():
            all_of_them[worn[0].lower()] = all_of_them.get(worn[0].lower(), "") + sign
    return all_of_them


def _spelled(name: str, person: bool) -> str:
    """The name as a pattern, with or without its accents. A person whose name is also a word, such as Will or Man, is meant only with the capital."""
    letters = [each for each in unicodedata.normalize("NFKD", name) if not re.match("[\\u0300-\\u036f\\u200b-\\u200d]", each)]
    worn = "[\\u0300-\\u036f\\u200b-\\u200d]*"
    parts = [(f"[{each.lower()}{_accents().get(each.lower(), '')}]" if each.isascii() and each.isalpha() else re.escape(each)) + worn for each in letters]
    if person and name.lower() in _WORDS:
        parts[0] = f"(?-i:{re.escape(letters[0].upper())})"
    return "".join(parts)


@functools.lru_cache(512)
def whole(name: str, first: bool = False) -> str:
    """A pattern for this name as a word of its own, for `re.I`: also in Devanagari, where `\\b` cuts words in two. With `first` the first name alone counts, too: "\u2728Asha Gurung\u2728" is Asha."""
    ways = [name.strip()]
    if first:
        words = [each for each in re.findall(f"(?:[^\\W\\d_][{_MARKS}]*)+", unicodedata.normalize("NFKC", name)) if len(each) > 1]
        ways += [each for each in words if each.lower() not in _WORDS][:1] or words[:1]
    ways = [_spelled(each, first) + (_ENDS if re.search("[\\u0900-\\u097f]", each) else "") for each in dict.fromkeys(ways) if each]
    return f"(?<![\\w{_MARKS}])(?:{'|'.join(ways)})(?![\\w{_MARKS}])" if ways else "(?!)"


def names_one(text: str, names: Iterable[str]) -> bool:
    """Whether one of these people is named in it. A name of one letter is none that could be told from a word."""
    return any(len(each) > 1 and re.search(whole(each, True), text, re.I) for each in names)


def flat(text: str) -> str:
    """The text as the lists of insults can read it: letters without accents, and a word in Devanagari as a name."""
    text = re.sub("[\\u0300-\\u036f]", "", unicodedata.normalize("NFD", text)) if not text.isascii() else text
    return re.sub("[\\u0900-\\u0963\\u0971-\\u097f\\u200c\\u200d]+", "Asha", text)


def is_mean(text: str) -> bool:
    """Whether somebody is insulted in it. Not whales, not soup, and not herself."""
    text = flat(text)
    text = re.sub(r"\s{2,}", lambda gap: "\n" if "\n" in gap[0] else " ", text)  # two thousand empty lines took most of a second
    return bool(SLURS.search(text) or AIMED.search(_NICE.sub(" ", text)))


def is_rude(text: str) -> bool:
    """One bad word is enough, where a text is short and everybody reads it. When it is said to somebody, a pig is no animal any more."""
    return bool(BAD.search(text if re.search(r"\b(?:like|you|your|he|she|him|her|called|named)\b", text, re.I) else THINGS.sub("thing", text)))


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
    return ADDRESS.sub(lambda found: found[0] if found[0].strip("<>.,;:!?)") in known else "(a link that I do not know)", plain)


def without_gossip(answer: str, owner: str, known: str) -> str:
    """The answer without sentences that claim something of the owner. When the name stands in what she read, it is a namesake, such as the one with the prize."""
    whom = whole(owner)
    if re.search(whom, known, re.I):
        return answer
    claims = re.compile(rf"{whom}(?:'s|’s)? (?!and\b|or\b|to\b)\w+|\b(?:about|for|with|told) {whom}\b.*\b(?:he|she|they)\b", re.I)
    lines = [" ".join(each for each in re.split(r"(?<=[.!?…])\s+", line) if not claims.search(each)) for line in answer.split("\n")]
    return "\n".join(line for line, was in zip(lines, answer.split("\n")) if line or not was).strip()


def name(shown: object) -> str:
    """How somebody calls themselves, so that it can be nothing but a name: no link, no signs, no new line."""
    shown = re.sub(r"\[([^\[\]]*)\]\([^()]*\)", r"\1", str(shown))  # of a link only its words
    plain = re.sub(r"https?://\S*|[\[\]<>`*|~\\]", "", " ".join(str(shown).split()))
    plain = re.sub("[\u202a-\u202e\u2066-\u2069\u200b\u3164\u115f\u1160\u2800]", "", plain)  # signs that nobody sees, and that turn the line round
    return re.sub(r"@(?=everyone|here)", "", plain).strip()[:40].strip() or "friend"
