"""Common phrases in Nepali, kept here because a small model makes them up. In letters for the eye, and said by the Nepali voice."""

import re

# What it is called in English, the Nepali, and how to read it.
PHRASES: tuple[tuple[str, str, str], ...] = (
    (r"hello|hi|greetings", "नमस्ते", "namaste"),
    (r"good ?bye|bye|see you(?: again| later)?", "फेरि भेटौंला", "pheri bhetaunla"),
    (r"good morning", "शुभ प्रभात", "shubha prabhat"),
    (r"good night", "शुभ रात्री", "shubha ratri"),
    (r"thank you(?: very much)?|thanks", "धन्यवाद", "dhanyabad"),
    (r"you(?:'re| are) welcome|no problem|it(?:'s| is) (?:ok|okay|nothing)", "केही छैन", "kehi chhaina"),
    (r"welcome", "स्वागत छ", "swagat chha"),
    (r"sorry|i(?:'m| am) sorry|excuse me|forgive me", "माफ गर्नुहोस्", "maaph garnuhos"),
    (r"yes", "हो", "ho"),
    (r"no", "होइन", "hoina"),
    (r"please", "कृपया", "kripaya"),
    (r"how are you(?: doing)?", "तपाईंलाई कस्तो छ?", "tapailai kasto chha?"),
    (r"i(?:'m| am) (?:fine|well|good|ok|okay)", "मलाई सन्चै छ", "malai sanchai chha"),
    (r"what(?:'s| is) your name", "तपाईंको नाम के हो?", "tapaiko naam ke ho?"),
    (r"how much (?:is (?:this|it|that)|does (?:this|it|that) cost)|what does (?:this|it) cost", "यसको कति हो?", "yasko kati ho?"),
    (r"(?:it(?:'s| is) |that(?:'s| is) )?too expensive", "धेरै महँगो भयो", "dherai mahango bhayo"),
    (r"(?:please )?help(?: me)?|i need help", "मलाई मद्दत गर्नुहोस्", "malai maddat garnuhos"),
    (r"i (?:don't|do not) understand", "मैले बुझिनँ", "maile bujhina"),
    (r"do you speak english", "तपाईं अङ्ग्रेजी बोल्नुहुन्छ?", "tapai angreji bolnuhunchha?"),
    (r"i (?:don't|do not) speak nepali", "म नेपाली बोल्दिनँ", "ma nepali boldina"),
    (r"(?:please )?speak (?:more )?slow(?:ly|er)", "बिस्तारै बोल्नुहोस्", "bistarai bolnuhos"),
    (r"water", "पानी", "pani"),
    (r"food|rice|a meal", "खाना", "khana"),
    (r"i(?:'m| am) hungry", "मलाई भोक लाग्यो", "malai bhok lagyo"),
    (r"i(?:'m| am) thirsty", "मलाई तिर्खा लाग्यो", "malai tirkha lagyo"),
    (r"(?:it(?:'s| is) |that(?:'s| is) )?(?:delicious|tasty|very good food)", "मिठो छ", "mitho chha"),
    (r"i love you", "म तिमीलाई माया गर्छु", "ma timilai maya garchhu"),
    (r"i(?:'m| am) (?:sick|ill)", "म बिरामी छु", "ma birami chhu"),
    (r"(?:please )?call the police", "प्रहरीलाई बोलाउनुहोस्", "prahari lai bolaunuhos"),
    (r"happy birthday", "जन्मदिनको शुभकामना", "janmadinko shubhakamana"),
    (r"congratulations", "बधाई छ", "badhai chha"),
    (r"(?:to the )?left", "बायाँ", "baya"),
    (r"(?:to the )?right", "दायाँ", "daya"),
    (r"straight(?: ahead| on)?", "सिधा", "sidha"),
    (r"today", "आज", "aaja"),
    (r"tomorrow", "भोलि", "bholi"),
    (r"yesterday", "हिजो", "hijo"),
)
PLACES = {
    "hospital": ("अस्पताल", "aspatal"), "toilet": ("शौचालय", "shauchalaya"), "bathroom": ("शौचालय", "shauchalaya"), "restroom": ("शौचालय", "shauchalaya"), "airport": ("विमानस्थल", "bimansthal"),
    "pharmacy": ("औषधि पसल", "aushadhi pasal"), "bus park": ("बसपार्क", "bas park"), "bus station": ("बसपार्क", "bas park"), "hotel": ("होटल", "hotel"), "bank": ("बैंक", "bank"),
    "market": ("बजार", "bajar"), "temple": ("मन्दिर", "mandir"), "school": ("विद्यालय", "bidyalaya"), "police station": ("प्रहरी चौकी", "prahari chauki"),
}
_ASKED = re.compile(r"(?:(?:sakura )?(?:how (?:do|would|can) (?:you|i|we) say|how to say|what(?:'s| is)|say|translate|tell me)) (?:the )?(?P<what>.+?) (?:in|to|into) nepali(?: please)?|what(?:'s| is) (?:the )?nepali (?:word |phrase )?for (?P<what2>.+)")


def asked(text: str) -> tuple[str, str, str] | None:
    """The English that was asked for, the Nepali and how to read it. None when it is not here: then the model says what it knows."""
    plain = " ".join(re.sub(r"[^\w' ]+", " ", text.lower().replace("’", "'")).split())
    if not (match := _ASKED.fullmatch(plain)):
        return None
    what = match["what"] or match["what2"]
    return _known(what) or _in_two(what)


def _in_two(what: str) -> tuple[str, str, str] | None:
    """ "Good morning, how are you": two phrases, when both are here."""
    said = what.split()
    for at in range(1, len(said)):
        first, second = " ".join(said[:at]), " ".join(said[at:]).removeprefix("and ")
        if (one := _known(first)) and (two := _known(second)):
            return f"{first}, {second}", f"{one[1]}, {two[1]}", f"{one[2]}, {two[2]}"
    return None


def _known(what: str) -> tuple[str, str, str] | None:
    if where := re.fullmatch(r"where(?:'s| is) (?:the |a |the nearest )?(?P<place>[a-z ]+)", what):
        if place := PLACES.get(where["place"]):
            return what, f"{place[0]} कहाँ छ?", f"{place[1]} kaha chha?"
        return None
    if place := PLACES.get(re.sub(r"^an? ", "", what)):
        return what, *place
    return next(((what, nepali, read) for says, nepali, read in PHRASES if re.fullmatch(says, what)), None)


def answer(found: tuple[str, str, str]) -> str:
    what, nepali, read = found
    return f"“{what[:1].upper()}{what[1:]}” in Nepali: {nepali} ({read})"

