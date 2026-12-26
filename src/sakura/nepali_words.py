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
_NEPALI = re.compile(r"[\u0900-\u097f]")

_WORD = re.compile(r"[\u0900-\u0963\u200c\u200d]+")


def split(text: str) -> tuple[str, list[str]]:
    """A text without its Nepali words, and those. Taken for letters like others they fall apart at each vowel sign."""
    return _WORD.sub(" ", text), _WORD.findall(text)


def in_english(text: str) -> str:
    """The English words for what a Nepali text asks, or nothing."""
    if not _NEPALI.search(text):
        return ""
    said = " " + " ".join(re.sub(r"[^\u0900-\u0963\u0966-\u097f\s]", " ", text).split())
    found = []
    for stem in _ORDER:
        if f" {stem}" in said:
            found.append(STEMS[stem])
            said = said.replace(f" {stem}", " ~")
    return " ".join(found)
