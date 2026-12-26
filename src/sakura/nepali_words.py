"""Which tools a Nepali request is about.

The tools are described in English, so a Nepali sentence had no word in common with them and the model was not shown the
one that fits. This knows the words of everyday requests, by their beginning: सार stands for सारिदेऊ, सार्नु and सारेको.
It only helps to choose what is offered. The model reads the user's own words.
"""

import re

# Longer beginnings go first, so that सम्झाऊ (remind) is not taken for सम्झ (remember).
STEMS = {
    # doing
    "सम्झाउ": "remind me reminder", "सम्झाऊ": "remind me reminder", "सम्झाइ": "remind me reminder", "ब्युँझाउ": "remind me reminder", "उठाइदे": "remind me reminder",
    "याद राख": "remember save note", "याद गर": "remember save note", "सम्झिराख": "remember save note", "बिर्स": "forget delete note",
    "सारिदे": "move reschedule", "सारिदि": "move reschedule", "सार्न": "move reschedule", "सार्नु": "move reschedule", "सरा": "move reschedule",
    "रद्द": "cancel", "हटा": "delete remove cancel", "मेटा": "delete remove", "थप": "add", "लेख": "write", "खोज": "find search", "खोल": "open",
    "पठा": "send", "देखा": "show list", "गन": "count", "जोड": "add", "फर्का": "undo take back", "बनाइदे": "make create",
    # money
    "खर्च": "spent expense spending", "तिर": "paid bill due", "बिल": "bill due", "ऋण": "owed loan", "सापट": "owed loan", "तलब": "salary income", "बजेट": "budget",
    # time and plans
    "बैठक": "calendar meeting event", "मिटिङ": "calendar meeting event", "भेट": "calendar appointment event", "अपोइन्टमेन्ट": "calendar appointment event",
    "डेन्टिस्ट": "calendar appointment event", "डाक्टर": "calendar appointment event", "क्यालेन्डर": "calendar event", "पात्रो": "calendar event", "कार्यक्रम": "calendar event",
    "फुर्सद": "calendar free", "खाली छु": "calendar free", "हप्ता": "calendar this week", "चाड": "nepal calendar festival", "बिदा": "nepal calendar holiday",
    "कहाँ राख": "where did i put find", "लक्ष्य": "goal", "बानी": "habit",
    # things and people
    "औषधि": "medicine i took", "ओखती": "medicine i took", "तौल": "measure weight", "नम्बर": "contact phone number", "ठेगाना": "contact address", "सम्पर्क": "contact",
    "फोटो": "photo picture files", "तस्बिर": "photo picture files", "फाइल": "files", "कागज": "documents files", "डाउनलोड": "downloads files", "इमेल": "mail", "चिठी": "mail",
    "मौसम": "weather", "ब्याट्री": "battery", "डिस्क": "disk space", "ब्याकअप": "backup", "टिपोट": "notes", "काम": "todo tasks", "सूची": "list", "किनमेल": "shopping list",
}
_ORDER = sorted(STEMS, key=len, reverse=True)
# The same in Latin letters, where everyone spells as they like. Read only when a word shows that the text is Nepali.
LATIN = (
    (r"samjha\w*|samjhau\w*|uthai?de\w*", "remind me reminder"), (r"yaa?d (?:raa?kh|gar)\w*|samjhi ?raa?kh\w*", "remember save note"), (r"birsi?\w*", "forget delete note"),
    (r"saa?ri?\s?de\w*|saa?rnu\w*|saa?ra", "move reschedule"), (r"radd?a?", "cancel"), (r"hataa?\w*|metaa?\w*", "delete remove cancel"), (r"thapa?|thapi?de\w*|thapnu", "add"),
    (r"khoja?|khoji?de\w*|khojnu", "find search"), (r"khola?|kholi?de\w*|kholnu", "open"), (r"pathaa?\w*", "send"), (r"dekhaa?u\w*|dekhaa?i\w*", "show list"),
    (r"kharc?ha?|kharcha\w*", "spent expense spending"), (r"tir(?:e|en?|nu|ne|yo|eko)\w*", "paid bill due"), (r"bills?", "bill due"), (r"saa?pat\w*|rin", "owed loan"),
    (r"baithak\w*|meeting\w*|bhet\w*|dentist\w*|daktar\w*|doctor\w*|calendar\w*|patro\w*|karyakram\w*|call", "calendar event appointment"),
    (r"phursad\w*|fursad\w*|khaa?li ch?hu", "calendar free"), (r"hapta\w*", "calendar this week"), (r"bida\w*", "nepal calendar holiday"),
    (r"lakc?hs?h?ya\w*", "goal"), (r"baa?ni", "habit"), (r"aus?h?adhi\w*|okhati\w*", "medicine i took"), (r"taul\w*", "measure weight"),
    (r"number\w*|nambar\w*", "contact phone number"), (r"thegana\w*", "contact address"), (r"photo\w*|tasbir\w*", "photo picture files"), (r"file\w*", "files"), (r"mausam\w*", "weather"),
    (r"kaa?ha raa?kh\w*", "where did i put find"), (r"suchi\w*|kinmel\w*", "shopping list"),
)
_IS_NEPALI = re.compile(
    r"\b(?:malaa?i|mero|mera|maile|hamro|timro|tapaa?i\w*|kati|kahile|kaha|kasto|bholi\w*|hijo\w*|aa?ja|parsi|garnu|garna|gara|gardeu|garideu|garyo|gare|bhayo|chha|chhu|chhan|chaina|chhaina"
    r"|ho|hos|deu|\w{3,}(?:deu|dinu|laa?i))\b", re.I)
_NEPALI = re.compile(r"[\u0900-\u097f]")

_WORD = re.compile(r"[\u0900-\u0963\u200c\u200d]+")

_SURE = re.compile(r"\b(?:malaa?i|mero|maile|bholi\w*|hijo\w*|garideu|gardeu|bhayo|chhu|chhaina|kahile|\w{3,}ideu)\b")


def split(text: str) -> tuple[str, list[str]]:
    """A text without its Nepali words, and those. Taken for letters like others they fall apart at each vowel sign."""
    return _WORD.sub(" ", text), _WORD.findall(text)


def in_english(text: str) -> str:
    """The English words for what a Nepali text asks, or nothing."""
    if not _NEPALI.search(text):
        said = re.sub(r"[^a-z\s]", " ", text.lower())
        # One such word may be a name or another language.
        return " ".join(english for beginning, english in LATIN if re.search(rf"\b(?:{beginning})\b", said)) if len(_IS_NEPALI.findall(said)) >= 2 or _SURE.search(said) else ""
    said = " " + " ".join(re.sub(r"[^\u0900-\u0963\u0966-\u097f\s]", " ", text).split())
    found = []
    for stem in _ORDER:
        if f" {stem}" in said:
            found.append(STEMS[stem])
            said = said.replace(f" {stem}", " ~")
    return " ".join(found)


DAYS = (
    (r"aa?ita{0,2}baa?r|आइतबार|आइतवार", "Sunday"), (r"soma{0,2}baa?r|सोमबार|सोमवार", "Monday"), (r"mangala?baa?r|मङ्गलबार|मंगलबार|मंगलवार", "Tuesday"),
    (r"budha?baa?r|बुधबार|बुधवार", "Wednesday"), (r"bihi?baa?r|bihee?baa?r|बिहीबार|बिहिबार|बिहीवार", "Thursday"), (r"sh?ukra{0,2}baa?r|शुक्रबार|शुक्रवार", "Friday"),
    (r"sh?ani{0,2}baa?r|शनिबार|शनिवार", "Saturday"), (r"bholi|भोलि", "tomorrow"), (r"parsi\b|पर्सि", "the day after tomorrow"),
)


def days(text: str) -> str:
    """Which days a Nepali text names, for the model, which took bihibar for Tuesday. Nothing when it names none."""
    found = []
    for spelling, english in DAYS:
        if match := re.search(rf"(?<![\w\u0900-\u0963])(?:{spelling})", text, re.I):
            found.append(f"{match.group()} is {english}")
    return ", ".join(found)
