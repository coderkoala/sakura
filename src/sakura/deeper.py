"""A second look into an article: the search brings its best passage, and the date or the number that was asked for often stands somewhere else in it."""

import re
from collections.abc import Callable
from typing import Any

IN_ARTICLE = (  # what is asked, and the article that says it, when none is called like the question
    (r"\b(?:big|larg)gest country\b|\blargest country\b", "Russia"), (r"\bsmallest country\b", "Vatican City"), (r"\bfastest (?:land )?animal\b", "Cheetah"), (r"\bfastest bird\b", "Peregrine falcon"),
    (r"\b(?:biggest|largest|heaviest) (?:animal|whale|mammal)\b", "Blue whale"), (r"\btallest animal\b", "Giraffe"), (r"\bcoldest (?:place|continent)\b", "Antarctica"), (r"\b(?:biggest|largest) (?:continent)\b", "Asia"),
    (r"\b(?:biggest|largest) island\b", "Greenland"), (r"\b(?:biggest|largest|deepest) ocean\b", "Pacific Ocean"), (r"\bdeepest (?:place|point|part)\b|\bhow deep is the (?:ocean|sea)\b", "Mariana Trench"), (r"\bdeepest lake\b", "Lake Baikal"), (r"\blongest river\b", "Nile"), (r"\b(?:biggest|largest) river\b", "Amazon River"),
    (r"\bhow many bones\b", "Human skeleton"), (r"\bromeo (?:and|&) juliet\b|\b(?:hamlet|macbeth)\b", "William Shakespeare"), (r"\bstarry night\b", "Vincent van Gogh"), (r"\bmona lisa\b", "Mona Lisa"), (r"\bking of pop\b", "Michael Jackson"),
    (r"\brom(?:e|an empire) (?:fall|fell|end|collapse)", "Fall of the Western Roman Empire"), (r"\b(?:do|does|can|how|when) (?:\w+ )?(?:fish|birds|cats|dogs|horses|animals|whales|dolphins|sharks|bees|insects) (?:\w+ )?sleep\b", "Sleep in animals"),
    (r"\blight ?bulbs?\b", "Incandescent light bulb"), (r"\b(?:football|soccer) (?:match|game)\b", "Association football"),
    (r"\bfirst (?:person|man|human|one) (?:to (?:walk|land|stand|step|set foot) )?on the moon\b", "Neil Armstrong"),
)
_NUMBER = r"\d[\d.,]*(?:[–-]\d[\d.,]*)?"
CUES = tuple((re.compile(asked, re.I), re.compile(says, re.I)) for asked, says in (  # what is asked, and how the sentence looks that says it
    (r"\bhow (?:hot|cold|warm)\b|\btemperature\b", rf"{_NUMBER} ?(?:°|degrees|kelvins?\b|K\b)"),
    (r"\bhow old\b|\bage of\b", r"\b(?:billion|million|thousand)s? years|\byears old\b|\bformed\b"),
    (r"\blife ?spans?\b", r"\d+ years"),
    (r"\bhow far\b|\bdistance\b", rf"{_NUMBER} (?:million |billion )?(?:km|kilomet|mi\b|light)(?!2|²)"), (r"\bhow deep\b|\bdeepest\b", rf"\b(?:deep|depth)\w*\b.*{_NUMBER}|{_NUMBER} (?:m|km|metres|meters)\b.*\bdeep"),
    (r"\bhow (?:tall|high)\b|\btallest\b|\bhighest\b", rf"\b(?:tall|high|height|elevation)\w*\b.*{_NUMBER}|{_NUMBER} ?(?:m|metres|meters|ft)\b.*\b(?:tall|high)"),
    (r"\bweigh\b|\bhow heavy\b|\bheaviest\b", rf"{_NUMBER} ?(?:kg|tonnes?|t|g|kilograms?|short tons)\b"), (r"\bhow fast\b|\bfastest\b|\bspeed\b", rf"{_NUMBER} ?(?:km/h|mph|m/s|km/s)"),
    (r"\bhow many people\b|\bpopulation\b", rf"\b(?:population|inhabitants|people)\b.*{_NUMBER}|{_NUMBER}.*\b(?:inhabitants|people)\b"),
    (r"\bwhen\b|\bwhat year\b", r"\b(?:1\d{3}|20\d\d)\b|\b\d+ (?:BC|AD|BCE|CE)\b|\bcentury\b"), (r"\bwho\b", r"(?-i:\b[A-Z]\w+)"),
    (r"\bhow (?:many|much|long|big|large)\b", r"\d|\b(?:two|three|four|five|six|seven|eight|nine|ten|dozen)\b"),
    (r"\b(?:big|larg|small|tall|long|short|cold|hot|old|deep|high)est\b", r"\b(?:biggest|largest|smallest|tallest|longest|shortest|coldest|hottest|oldest|deepest|highest)\b"),
    (r"\bwhere\b.*\b(?:from|made|grow|invented)\b", r"\b(?:origin\w*|native|domesticated|made (?:from|of)|seeds?|invented|first)\b"),
))
ALSO = {"sink": "sank|sunk|sinking", "built": "construct|build|complet", "invented": "invent|creat|develop|patent", "discovered": "discover", "won": "win|champion|victor", "win": "won|champion", "fall": "fell|collaps", "wrote": "writ|author|play", "written": "wrote|author", "painted": "paint", "born": "birth", "die": "died|death", "died": "death",
        "lifespan": "live up to|longevity|life expectancy|lifespans", "weigh": "weight", "hot": "temperature", "cold": "temperature", "old": "age|formed|ago", "far": "away|distance", "deep": "depth", "tall": "height", "high": "height|elevation", "fast": "speed", "come": "origin|native|seeds", "comes": "origin|native|seeds", "person": "man|human|people", "walk": "step|foot|walked", "fly": "flight|flew|flightless", "sleep": "sleep", "biggest": "largest", "largest": "biggest",
        "people": "population|inhabitants", "made": "make|ingredient|consist", "eat": "diet|feed|food", "started": "began|start"}
SMALL = frozenset("a an the of in on at to for from and or is are was were be do does did have has had can could will it its this that there you your we our i my me what when where who which how why many much long one some any get got take takes world earth ever really actually exactly live lives".split())
MOST = 750  # letters
_ENDS = re.compile(r"(?<=[.!?])(?<!\b[A-Z]\.)(?<!\bSt\.)(?<!\bDr\.)\s+(?=[A-Z\"“])|\n+")


FORMS = {"cry": "tears?", "sing": "songs?", "leaves": "leaf", "planes": "air(?:planes?|craft)"}  # what an article calls it
NUMBERED = 1_000_000_000  # from here on a number is that of an article: its passages have the last three digits


def like(word: str) -> str:
    """The word in its other forms: cats, purring."""
    root = re.sub(r"(?<=\w{3})(?:(?<=[sxz])es|(?<=[sc]h)es|(?<!s)s|ing|ed|y)$", "", word)
    ends = r"\w{0,4}" if len(root) > 4 else rf"(?:{root[-1]}?(?:s|es|ing|ings|ed|er|ers|y))?"  # sing, singing, but not single
    return rf"\b(?:{re.escape(root)}{ends}\b{'|' + FORMS[word] if word in FORMS else ''})"


def another(title: str, question: str) -> bool:
    """PANDAS is an illness, and BAD an airport. Nobody means them who writes "pandas"."""
    return title.isupper() and title not in question


def shared(title: str, question: str) -> float:
    """How much of a title the question names."""
    words = re.findall(r"\w{3,}", title.lower())
    if len(words) > 1 and re.search(like(words[-1]), question, re.I):  # Albert Einstein
        return 1.0
    return sum(bool(re.search(like(word), question, re.I)) for word in words) / len(words) if words else 0.0


def article_for(question: str) -> str:
    return next((title for asked, title in IN_ARTICLE if re.search(asked, question, re.I)), "")


def points(text: str, question: str, title: str, like: Callable[[str], str], known: str = "") -> str:
    """The two or three sentences of an article that look most like the answer. Empty when `known` has them already, or when none comes near."""
    asked = [word for word in dict.fromkeys(re.findall(r"[^\W_]+", question.lower())) if word not in SMALL and not re.search(like(word), title, re.I)]
    words = [re.compile(like(word) + (rf"|\b(?:{ALSO[word]})" if word in ALSO else ""), re.I) for word in asked]
    cue = next((says for wants, says in CUES if wants.search(question)), re.compile("") if article_for(question) else None)
    if cue is None or not text:
        return ""
    rated = []
    for at, each in enumerate(_ENDS.split(text)):
        row = re.match(r"\W*\|\s*(\w+)[^|]*\|", each)  # of the table beside an article: "| Population | 364 thousand (2019)"
        if not (15 if row else 40) < len(each) < 1000 or row and each.count("|") > 3 and len(each) < 100:  # a short row with many cells says nothing without its heading
            continue
        if at >= 12 and re.match(r"(?:He|She|It|They|This|These|His|Her|Its|Their)\b", each.strip()):  # who knows whom it means: "She was sunk in the Blitz" was another ship
            continue
        has = sum(bool(word.search(each)) for word in words)
        if has >= (len(words) + 1) // 2 and cue.search(each):  # one word of four says nothing
            same = sum(bool(re.search(rf"\b{word}\b", each, re.I)) for word in asked)  # "won" before "champion"
            beside = 3 * bool(row and row[1].lower() in asked)
            rated.append((-(2 * has + 2 * same + beside + (at < 12)), at, each.strip()[:MOST]))
    said, room = [], MOST
    for _, at, each in sorted(rated)[:3]:
        if each[:60] not in known and len(each) <= room:
            said.append((at, each))
            room -= len(each)
    return "\n".join(each for _at, each in sorted(said))


def closer(reference: Any, question: str, found: list[dict[str, Any]], known: str = "") -> list[dict[str, Any]]:
    """The sentences that look like the answer, out of at most two articles: a date, a number, a name. `found`: what the search brought, `known`: what of it is told already."""
    title = article_for(question)
    if not title and found and (found[0]["set"] == "repair" or found[0]["id"] < NUMBERED):
        return []
    articles = [each for each in reference.search(title, "", 6) if each["title"] == title] if title else []
    articles += sorted((each for each in reference.search(question, "", 4) if each.get("named") and not another(each["title"], question) and shared(each["title"], question) >= 0.7), key=lambda each: -len(each["title"].split()))
    near: dict[int, dict[str, Any]] = {}
    for each in articles:
        page = each["id"] - each["id"] % 1000
        if each["id"] < NUMBERED or page in near or len(near) == 2:
            continue
        near[page] = {"kind": "reference", "id": each["id"], "set": each["set"], "title": each["title"], "snippet": points(reference.page(page, 300_000)["text"], question, each["title"], like, known)}
    return [each for each in near.values() if each["snippet"]]
