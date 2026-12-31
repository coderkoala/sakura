"""The Petal Post, the newspaper of a server. The program writes every headline from what the bot has noted there anyway. The model only makes up the weather and an advertisement, and it never sees a name."""

import random
import re
import secrets
from datetime import date, datetime, timedelta
from typing import Any

import guard

from brain import Kept
from nudges import many

WEEK, WAITS = 7 * 86400, 12 * 3600  # seconds until there is a new edition; that a line waits, so that the owner can strike it
MOST_LINES, LONGEST, MOST_HEADLINES = 6, 120, 7
OLD = 60 * 86400  # seconds that a line waits for a newspaper that nobody asks for
ASKED = re.compile(r"\W*(?:(?:please|can (?:i|we) (?:see|read|have)|show(?: me| us)?|read(?: me| us)?|print|bring(?: me| us)?|give (?:me|us)|i want|we want|what(?: is|'?s) in) )*(?:(?:the|our|your|this week'?s|today'?s) )*(?:petal post|news ?paper)(?: (?:of the week|please|now|today))*\W*", re.I)
LEAVE = re.compile(r"\W*(?:please )?(?:(?:leave|keep|take) me out of (?:the |your )?(?:petal post|news ?paper)|(?:do not|don'?t) (?:write|print|put) (?:anything )?about me(?: in the (?:petal post|news ?paper))?|forget (?:about )?me)(?: please)?\W*", re.I)
BACK = re.compile(r"\W*(?:please )?(?:(?:put|let|take) me (?:back )?in(?:to)? (?:the |your )?(?:petal post|news ?paper)(?: again)?|(?:you (?:may|can) )?write about me again)(?: please)?\W*", re.I)
RULES = """You write two tiny pieces for the funny newspaper of a group of friends. Answer in exactly two lines:
WEATHER: the mood of the group as a weather report, one or two short sentences, at most 25 words. Dry, like a tired weatherman with one odd idea. The tone, not to be copied: "Mostly calm, with a stubborn little cloud over the sofa. Bring a biscuit for it." Only sky, wind, rain, temperature and what to wear or bring.
ADVERT: an advertisement for one absurd, harmless thing that one can picture at once, at most 25 words. The thing has a will of its own, and that shows in one silly thing that it does. The tone, not to be copied: "For sale: an alarm clock with manners. It waits until you are awake." No gloves and no bells. Begin with the thing itself, not with "Introducing". Nothing invisible, silent, empty or magic.
Plain words, commas and full stops, no dash. Never mention a person, a name, a number, a game or anything that happened. Nothing sexual, nothing about looks, bodies, origin, faith, illness or money troubles."""
WEATHER = {
    "quiet": ("Mild and very quiet, with a light breeze of nobody saying anything. Take a cushion.", "Still air, soft light, visibility up to the fridge. Slippers recommended.", "One cloud, and it has fallen asleep. Please close the sky quietly."),
    "lively": ("Sunny with gusts of ambition. Hold on to your hat and your opinions.", "Warm fronts from all sides, and a rainbow that arrived early. Leave the umbrella at home.", "Changeable, because everybody has an opinion. The wind agrees with all of them."),
    "festive": ("Clear sky, light confetti from the east, and a fresh wind from the new year. Wear something that glitters.", "Sparkling, with a chance of singing towards evening. Scarf optional, optimism advised.", "A warm front of cake from the south. The fog has been invited, and is bringing a salad."),
}
ADVERTS = ("For sale: an umbrella for indoor clouds. Hardly used, slightly damp, answers to Gerald.", "Learn to whistle in cursive! Evening classes for beginners. Bring your own ink.", "Pre-owned echo, still good. Says everything twice. Says everything twice.", "The self-buttering toast is here. It is a little smug about it.",
           "Ladder for short distances. One rung. Collect it yourself, it is afraid of vans.", "Found: a left glove that waves. Owner please wave back.", "Doormat with opinions. Says “welcome” to most people.")
QUIET = (  # she forgets a duel after a day, so she only speaks of her notes, and never says that nothing happened
    "**SHORT EDITION: MY NOTEBOOK IS EMPTY**\nOur whole staff (me) looked on every page. If something happened, I have it no longer, and I do not invent news about you. Please enjoy this white space.",
    "**NO NOTES, NO NEWS**\nI checked my notebook twice, and shook it. The editor recommends: water a tree today, and become a headline.",
    "**EXCLUSIVE: A BLANK PAGE**\nI have nothing in my notes that I could print, and I print it with pride. Games of today make the best headlines.",
)
GOODS = ("kitchen", "garden", "furniture", "clothing", "evening classes", "second-hand", "music", "travel", "pets that are not animals", "stationery", "tools", "weather accessories", "lost and found", "snacks")  # what the advertisement is about, so that it is not always the same
BAD = re.compile(r"\d|https?:|@|\b(?:duel\w*|tree|story|stories|box|won|wins?|winner|capsule|titles?|wish\w*|petal\w*|gardener\w*|he|she|his|her|sex\w*|naked|nude|fat|ugly|god|church|mosque|temple)\b", re.I)


def sound(name: str, one: dict[str, Any]) -> bool:
    if name == "out":
        return all(int(who) for who in one)
    lines = [*one["lines"].values(), *one["printed"].values()]
    return bool(int(name)) and one["number"] >= 0 and one["at"] >= 0 and all(isinstance(one[each], str) for each in ("day", "weather", "advert")) and all(isinstance(one[each], dict) for each in ("tree", "before")) and all(each["who"] > 0 and each["name"] and isinstance(each["text"], str) and each["at"] > 0 for each in lines)


class Post(Kept):
    """What is kept of the paper: its number, how the tree stood, and the lines that were handed in. The headlines are made anew each time, so nothing in them outlives the notes."""

    good = staticmethod(sound)

    def at(self, place: int) -> dict[str, Any]:
        return {"number": 0, "at": 0, "day": "", "weather": "", "advert": "", "tree": {}, "before": {}, "lines": {}, "printed": {}, **self.kept.get(str(place), {})}

    def out(self, who: int) -> bool:
        return str(who) in self.kept.get("out", {})

    def leave(self, who: int) -> None:
        """Nothing about them any more, in no server, and their lines are gone."""
        new = {name: one if name == "out" else {**one, **{part: {which: each for which, each in one[part].items() if each["who"] != who} for part in ("lines", "printed")}} for name, one in self.kept.items()}
        self.write({**new, "out": {**self.kept.get("out", {}), str(who): True}})

    def back(self, who: int) -> None:
        self.write({**self.kept, "out": {each: True for each in self.kept.get("out", {}) if each != str(who)}})

    def tidy(self, now: float) -> None:
        """Lines for a newspaper that nobody asks for any more, and those in an old edition."""
        self.only({place: one if place == "out" else {**one, "lines": {which: each for which, each in one.get("lines", {}).items() if now - each["at"] < OLD}, **({"printed": {}} if one.get("printed") and now - one.get("at", 0) >= OLD else {})} for place, one in self.kept.items()})

    def edition(self, place: int, now: float, tree: dict[str, Any], owner: int) -> dict[str, Any]:
        """The edition of this week. A new one takes the lines that have waited long enough."""
        one = self.at(place)
        if not one["number"] or now - one["at"] >= WEEK:
            ripe = {which: each for which, each in one["lines"].items() if each["who"] == owner or now - each["at"] >= WAITS}
            self.change(place, number=one["number"] + 1, at=now, day="", before=one["tree"], tree={"water": tree["water"], "bloomed": tree["bloomed"]},
                        printed={which: each for which, each in ripe.items() if each["text"]}, lines={which: each for which, each in one["lines"].items() if which not in ripe})
        return self.at(place)

    def hand_in(self, place: int, who: int, name: str, text: str, now: float) -> tuple[str, str]:
        """The number of the line, or why it is not taken. One for each person and edition, also when it was struck."""
        lines = self.at(place)["lines"]
        mine = next((each for each in lines.values() if each["who"] == who), None)
        if mine:
            return "", f"Your line for the next edition is here already: “{mine['text']}”" if mine["text"] else "The editor is strict and struck your line. New edition, new luck. 🌸"
        if len(lines) >= MOST_LINES:
            return "", "The next edition is full. The one after it has a lot of white space."
        which = secrets.token_hex(4)
        self.change(place, lines={**lines, which: {"who": who, "name": " ".join(name.split())[:40] or "?", "text": " ".join(text.split())[:LONGEST], "at": now}})
        return which, ""

    def strike(self, which: str) -> str:
        """The text that was taken out. A place where it was stays, without the words."""
        for place, one in self.kept.items():
            for part in ("lines", "printed"):
                if place != "out" and (line := one[part].get(which)) and line["text"]:
                    self.change(int(place), **{part: {**one[part], which: {**line, "text": ""}}})
                    return line["text"]
        return ""


def and_all(names: list[str]) -> str:
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def from_notes(seen: list[tuple[str, dict[int, str]]], shown: Any, clean: Any = str) -> list[tuple[str, str]]:
    """Kind and headline of what she saw of the games in the last day. Questions, talk, kisses and teasing are never in it. `shown(who)`: whether somebody may be named."""
    found: list[tuple[str, str]] = []
    gardeners: dict[int, str] = {}
    writers: dict[int, str] = {}
    for what, people in seen:
        if not all(shown(who) for who in people):
            continue
        name = next(iter(people.values()), "")
        if name and what.startswith(f"{name} watered our cherry tree"):
            gardeners |= people
        elif name and what == f"{name} wrote a line of our story.":
            writers |= people
        elif what == "Our story came to its end.":
            found.append(("story", "**THE END.** Our story is finished. The author's rooms are being aired."))
        elif " fought a duel about “" in what and what.partition(" and ")[0]:
            found += duelled(what, list(people.values()), clean)
        elif name and (word := re.fullmatch(re.escape(name) + r" guessed my word, “(\w+)”[.]", what)):
            found.append(("game", f"**{clean(name)} guesses “{word[1]}”.** I thought that it was a hard one."))
        elif word := re.fullmatch(r"Nobody guessed my word, “(\w+)”[.]", what):
            found.append(("game", f"**“{word[1]}” remains undefeated.** Nobody guessed my word, and I am being normal about it."))
        elif name and (word := re.fullmatch(re.escape(name) + r" found out in (\d+) questions that I was thinking of “([\w -]+)”[.]", what)):
            found.append(("game", f"**{clean(name)} finds the {word[2]}.** Questions needed: {word[1]}. I shall think more quietly."))
        elif word := re.fullmatch(r"Nobody found out that I was thinking of “([\w -]+)”[.]", what):
            found.append(("game", f"**The {word[1]} got away.** Nobody found out that I was thinking of it."))
        elif name and what.startswith(f"{name} found the gnome "):
            found.append(("gnome", f"**{clean(name)} finds the gnome.** He was {what.removeprefix(f'{name} found the gnome ').rstrip('.')}, and says that he was at work."))
        elif name and what.startswith(f"{name} opened the box under our tree"):
            found.append(("opened", f"**{clean(name)} opens the box, with help.** The lock has asked for a holiday."))
    if gardeners:
        found.append(("water", f"**Water reaches tree.** At the can in the last day: {and_all([clean(each) for each in gardeners.values()])}."))
    if writers:
        found.append(("story", f"**Fresh ink.** {and_all([clean(each) for each in writers.values()])} wrote on our story in the last day."))
    return list(dict.fromkeys(found))


def duelled(what: str, names: list[str], clean: Any = str) -> list[tuple[str, str]]:
    """Who won stands at the end of the note. When two have the same name, nobody is named as the winner."""
    if what.endswith(" I was the referee. Nobody won."):
        return [("duel", f"**Duel ends without a winner.** On the field: {and_all([clean(each) for each in names] if len(names) > 1 else [*map(clean, names), 'Sakura'])}. The referee was moved, but not enough.")]
    if len(names) == 1:
        if what.endswith(" I won."):
            return [("duel", f"**I beat {clean(names[0])} in a duel.** The referee, who is also me, saw nothing unusual.")]
        return [("duel", f"**{clean(names[0])} beats me in a duel.** I was the referee as well, and it still happened.")] if what.endswith(f" {names[0]} won.") else []
    if len(names) != 2 or names[0] == names[1]:
        return []
    won = [each for each in names if what.endswith(f" I was the referee. {each} won.")]
    return [("duel", f"**{clean(won[0])} wins a duel against {clean(next(each for each in names if each != won[0]))}.** The referee was not neutral, and stands by it.")] if len(won) == 1 else []


def of_the_week(now: datetime, tree: dict[str, Any], stage: str, before: dict[str, Any], box: dict[str, Any], find: str, titles: list[tuple[str, str]], capsules: list[int], burned: int, wishes: int) -> list[tuple[str, str]]:
    """Kind and headline of what the files of the games know for longer than a day."""
    def fresh(day: str) -> bool:
        return bool(day) and timedelta(0) <= now.date() - date.fromisoformat(day) < timedelta(days=7)

    found: list[tuple[str, str]] = []
    grown = tree["water"] - before["water"] if before and before["bloomed"] == tree["bloomed"] else 0
    if fresh(tree["since"]) and tree["bloomed"]:
        found.append(("bloom", f"**IT BLOOMED!** For the {'first time' if tree['bloomed'] == 1 else str(tree['bloomed']) + '. time'}, our cherry tree stood in full bloom. The editor was not crying, it was pollen."))
    elif grown > 0:
        found.append(("tree", f"**Tree larger than before.** {many(grown, 'watering')} since the last edition. It is now {stage}."))
    if fresh(box["opened"]) and find:
        found.append(("box", f"**Box opened.** In it was {find}."))
    found += [("title", f"**New at court: {name}, {title}.** The paper bows, as far as paper can.") for name, title in titles[:2]]
    if capsules:
        found.append(("capsule", f"**{'A time capsule is' if len(capsules) == 1 else many(len(capsules), 'time capsule') + ' are'} in the ground.** Buried this week, {many(sum(capsules), 'line')} so far. I know the contents and look extremely innocent."))
    if burned:
        found.append(("year", f"**{many(burned, 'thing')} stayed in the old year.** Burned, as agreed. I did not look."))
    if wishes:
        found.append(("year", f"**{many(wishes, 'wish')[:-1] + 'es' if wishes > 1 else '1 wish'} for {now.year + (now.month == 12)} in the tree.** The branches are holding."))
    return found


def mood(kinds: list[str]) -> str:
    return "festive" if {"year", "bloom"} & set(kinds) else "lively" if kinds else "quiet"


def pieces_in(answer: str, kind: str, names: list[str]) -> tuple[str, str]:
    """Weather and advertisement of the model. What speaks of people, numbers or events is replaced: that would be a claim."""
    found = []
    for head, usual in (("WEATHER", WEATHER[kind]), ("ADVERT", ADVERTS)):
        said = re.search(rf"^\W*{head}\W*[:.]\W*(.+)$", answer, re.M | re.I)
        text = said[1].strip(" *") if said else ""
        text = text.replace('"', "") if text.count('"') % 2 else text
        named = guard.names_one(text, names)
        found.append(text if 15 < len(text) <= 230 and not BAD.search(text) and not named else random.choice(usual))
    return found[0], found[1]


def page(one: dict[str, Any], day: date, found: list[tuple[str, str]], tree: dict[str, Any], shown: Any, clean: Any) -> str:
    """The whole paper, short enough for one message."""
    lines = [f"✍️ {clean(each['name'])}: {clean(each['text'])}" for each in one["printed"].values() if each["text"] and shown(each["who"])]
    head = f"📰 **THE PETAL POST**\n-# Edition {one['number']}, {day.day} {day:%B %Y}. All the news that fits under a cherry tree"
    rest = [f"🌦️ **The mood, as weather:** {one['weather']}", *(["**From our readers**\n" + "\n".join(lines)] if lines else []), f"🛍️ **Advertisement:** {one['advert']}"]
    news = [text for _kind, text in found][:MOST_HEADLINES] or [QUIET[one["number"] % len(QUIET)]]
    while len(whole := "\n\n".join([head, "\n".join(f"• {each}" for each in news) if found else news[0], *rest])) > 2000 and len(news) > 1:
        news.pop()
    return whole[:2000]
