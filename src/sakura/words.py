"""The words that say what a text is about, and a search that is content with some of them."""

import re
import sqlite3
import unicodedata
from collections import Counter

WEATHER = r"weather(?![ -](?:stations?|balloons?|apps?|widgets?|sensors?|vanes?|box|shield|project|script|bot|dashboard|displays?|clock|api|proof|records?|data)\b)"  # a weather station that somebody builds is no weather

STOP_WORDS = frozenset(
    "a about again all also am an and any are as at be been but by can could do does for from get give has have hello hey hi how i if in is it "
    "its just let like make me more most much my new no not now of off on only or other out please same show so some tell than that the their them "
    "then there these they this to too up us very want was we what whats when where which who why will with would you your".split()
)
RIGHT_NOW = re.compile(r"\bright (?=now\b|away\b)")  # about the time, and "right" alone is not
ENDINGS = ("ing", "ed", "es", "s", "e")
FOUND_SOME = "nothing has all of these words. These have some of them"
MOST_WORDS = 12  # of one search


def stem(word: str) -> str:
    """Without its ending: charging and charge are one word."""
    for ending in ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def words(text: str) -> list[str]:
    return [stem(word) for word in re.findall(r"[^\W_]+", RIGHT_NOW.sub("", text.lower())) if word not in STOP_WORDS and not word.isdigit()]


def visible(text: str) -> str:
    """Without the characters that nobody sees and a model reads. The two that join letters or keep them apart stay: Nepali is written with them."""
    return "".join(each for each in text if each in "\n\t\u200c\u200d" or unicodedata.category(each) not in ("Cc", "Cf", "Cn", "Co", "Cs"))


def nearest(conn: sqlite3.Connection, table: str, text: str, limit: int, among: set[int]) -> tuple[str, list[int]]:
    """For an FTS5 table where no row has all words of a text: the rows with most of them, the best first, and the query that finds them.
    Only the rows `among` count, so that one which may not be shown does not push another out."""
    wanted = {}
    for word in re.findall(r"[^\W_]+", text.lower()):
        if word not in STOP_WORDS:
            base = stem(word)
            wanted[base] = " OR ".join([f'"{word}" *', *(f'"{base}{ending}"' for ending in ("", *ENDINGS))])
    if not wanted:
        return "", []
    parts = list(wanted.values())[:MOST_WORDS]
    has = Counter(row[0] for part in parts for row in conn.execute(f"SELECT rowid FROM {table} WHERE {table} MATCH ? LIMIT 5000", (part,)) if row[0] in among)
    best, query = max(has.values(), default=0), " OR ".join(parts)
    ranked = [row[0] for row in conn.execute(f"SELECT rowid FROM {table} WHERE {table} MATCH ? ORDER BY bm25({table}), rowid LIMIT 5000", (query,))]
    good = [rowid for rowid in ranked if has[rowid] * 2 > best]
    return query, sorted(good, key=lambda rowid: -has[rowid])[:limit]
