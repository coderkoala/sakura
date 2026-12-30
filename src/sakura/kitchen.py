"""Recipes: for as many people as come, by what is there, and what a guest cannot eat.

A recipe is a record of the kind `recipe`, and an entry says that it was cooked. Amounts are worked out here and not by the model.
"""

import re
from datetime import date
from fractions import Fraction
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .records import RecordError
from .verify import VerificationResult

GLYPHS = {"¼": "1/4", "½": "1/2", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8"}
ONE = r"\d+ \d+/\d+|\d+/\d+|\d+(?:\.\d+)?"
AMOUNT = re.compile(rf"\s*({ONE})(?:\s*(?:-|–|to)\s*({ONE}))?(?=[^\d/.%]|$)")
METRIC = re.compile(r"\s*(?:g|kg|ml|l|gram|grams|litres?|liters?|dl|mg)\b", re.I)
EMPTY = frozenset("a an and the of or to for with some fresh large small medium big cup cups tbsp tsp tablespoon tablespoons teaspoon teaspoons g kg ml l gram grams pinch piece pieces clove cloves can tin pack bunch handful chopped sliced diced ground dried cooked raw "
                  "taste little bit optional water salt oil my i have got there is are left".split())
DIET = re.compile(r"\b(?:allerg\w*|intoleran\w*|cannot eat|can't eat|can not eat|(?:does not|doesn't|do not|don't|never) (?:eat|like|drink)s?|no|without|avoids?|hates?|vegan|vegetarian|halal|kosher|jain|celiac|coeliac|diabet\w*)\b", re.I)
MEAT = frozenset("meat beef pork chicken mutton lamb goat buff buffalo ham bacon sausage fish tuna salmon prawn prawns shrimp duck turkey keema gelatin gelatine".split())
FROM_ANIMALS = MEAT | frozenset("milk butter ghee cream cheese paneer curd yogurt yoghurt egg eggs honey mayonnaise".split())
ALSO = {"nuts": "nut peanut cashew almond walnut pistachio hazelnut pecan", "nut": "peanut cashew almond walnut pistachio hazelnut pecan", "dairy": "milk butter ghee cream cheese paneer curd yogurt yoghurt", "lactose": "milk butter cream cheese paneer curd yogurt yoghurt",
        "milk": "butter ghee cream cheese paneer curd yogurt yoghurt", "gluten": "wheat flour bread pasta noodle barley semolina maida atta", "wheat": "flour bread pasta noodle semolina maida atta", "seafood": "fish prawn shrimp crab tuna salmon", "shellfish": "prawn shrimp crab lobster",
        "meat": " ".join(MEAT), "egg": "eggs mayonnaise", "eggs": "egg mayonnaise"}


def _number(text: str) -> Fraction:
    return sum((Fraction(part) for part in text.split()), Fraction(0))


def _shown(value: Fraction, metric: bool) -> str:
    if metric or value >= 10:
        rounded = round(float(value), 0 if value >= 20 else 1)
        return f"{rounded:g}"
    whole, rest = divmod(value, 1)
    near = min((Fraction(0), *map(Fraction, ("1/8", "1/4", "1/3", "1/2", "2/3", "3/4")), Fraction(1)), key=lambda each: abs(each - rest))
    if near == 1:
        whole, near = whole + 1, Fraction(0)
    if not whole and not near:
        near = Fraction(1, 8)  # a pinch is not nothing
    return " ".join(each for each in (str(whole) if whole else "", str(near) if near else "") if each)


def scaled(line: str, factor: Fraction) -> str:
    """One ingredient for more or fewer people. What has no number in front stays as it is: salt to taste."""
    plain = re.sub(r"(\d?)([¼½¾⅓⅔⅛])", lambda each: f"{each[1]} {GLYPHS[each[2]]}".strip(), line)
    match = AMOUNT.match(plain)
    if not match or factor == 1:
        return line
    try:
        numbers = [_number(each) * factor for each in match.groups() if each]
    except ZeroDivisionError:
        return line
    metric = bool(METRIC.match(plain[match.end():]))
    return "-".join(_shown(each, metric) for each in numbers) + plain[match.end():]


def heads(text: str) -> set[str]:
    """The words that name food, one form for each: tomatoes and tomato."""
    out = set()
    for word in re.findall(r"[^\W\d_]+", text.lower()):
        if word not in EMPTY and len(word) > 2:
            out.add(re.sub(r"ies$", "y", word) if word.endswith("ies") else re.sub(r"(?<=[osxh])es$", "", word) if re.search(r"(?:to|ss|x|ch|sh)es$", word) else word.removesuffix("s") if not word.endswith("ss") else word)
    return out


def recipes(store: Any, name: str = "") -> list[dict[str, Any]]:
    found = store.list("recipe", today=city_today())
    if name:
        wanted = heads(name) or {name.lower()}
        found = [each for each in found if each["title"].lower() == name.strip().lower()] or [each for each in found if wanted <= heads(each["title"])]
    return found


def guests(ctx: Any, names: list[str], ingredients: list[str]) -> list[dict[str, Any]]:
    """What is written down about what these people eat, and the ingredients that it seems to speak of."""
    out = []
    for name in names:
        plain, notes = name.strip().lower(), []
        for each in ctx.records.list("gift", today=city_today()):
            if plain and plain in each["fields"]["who"].lower().split() + [each["fields"]["who"].lower()]:
                notes.append(each["fields"]["note"])
        for each in ctx.contacts.export_data() if ctx.contacts else []:
            if plain and plain in each["name"].lower().split() + [each["name"].lower()]:
                notes.append(str(each.get("notes") or ""))
        memory = getattr(ctx, "memory", None)
        for each in memory.list() if memory is not None else []:  # "remember that Asha is allergic to nuts"
            notes += [part for part in re.split(r"[.;\n]+", str(each["content"])) if re.search(r"\b(?:i|i'm|my|the owner|the user)\b" if plain in ("me", "myself") else rf"\b{re.escape(plain or '?')}\b", part, re.I)]
        if plain in ("me", "myself"):
            notes += [f"{each['title']}: {each['fields']['value']}" for each in ctx.records.list("emergency", today=city_today())]
        said = [part.strip() for note in notes for part in re.split(r"[.;\n]+", note) if DIET.search(part)]
        avoid = set()
        for part in said:
            for word in heads(part):
                avoid |= {word} | heads(ALSO.get(word, "") + " " + ALSO.get(word + "s", ""))
            avoid |= heads(" ".join(FROM_ANIMALS if re.search(r"\bvegan\b", part, re.I) else MEAT if re.search(r"\b(?:vegetarian|jain)\b", part, re.I) else ()))
        out.append({"who": name.strip(), "notes": said, "in_it": [each for each in ingredients if heads(each) & avoid]})
    return out


def for_table(ctx: Any, name: str, people: int | None, names: list[str]) -> dict[str, Any]:
    """One recipe, worked out for this many people."""
    found = recipes(ctx.records, name)
    if len(found) != 1:
        every = [each["title"] for each in (found or recipes(ctx.records))]
        raise RecordError((f"which one: {', '.join(every[:12])}?" if found else f"there is no recipe called {name!r}. " + (f"There are: {', '.join(every[:20])}" if every else "To keep one, use records.add with kind recipe")))
    recipe, fields = found[0], found[0]["fields"]
    serves = fields.get("serves")
    factor = Fraction(people) / Fraction(str(serves)) if people and serves else Fraction(1)
    lines = [scaled(each, factor) for each in fields["ingredients"]]
    return {"id": recipe["id"], "title": recipe["title"], "serves": people if people and serves else serves, "asked_for": people, "ingredients": lines, "steps": fields.get("steps") or [], "minutes": fields.get("minutes"),
            "source": fields.get("source", ""), "last": recipe["last"]["on_date"] if recipe["last"] else None, "guests": guests(ctx, names, lines)}


def table_lines(output: dict[str, Any]) -> list[str]:
    head = output["title"] + (f", for {output['serves']:g}" if output["serves"] else "") + (f", {output['minutes']:g} minutes" if output["minutes"] else "")
    lines = [head, *(["It does not say for how many it is, so the amounts are as written."] if output["asked_for"] and not output["serves"] else []), *(f"- {each}" for each in output["ingredients"]),
             *(f"{number}. {step}" for number, step in enumerate(output["steps"], 1))]
    for each in output["guests"]:
        if each["in_it"]:
            lines.append(f"Careful, {each['who']}: {'; '.join(each['notes'])}. In it: {', '.join(each['in_it'])}.")
        elif each["notes"]:
            lines.append(f"{each['who']}: {'; '.join(each['notes'])}. I see nothing of that in the list, but look yourself: a sauce can hide it.")
        else:
            lines.append(f"I have no note on what {each['who']} cannot eat. Ask.")
    return lines


def ideas(store: Any, have: list[str], minutes: int | None, today: date) -> dict[str, Any]:
    """What to cook: by what is there, else what was not on the table for longest."""
    there, out, every = heads(" ".join(have)), [], recipes(store)
    for each in every:
        fields = each["fields"]
        if minutes and fields.get("minutes") and fields["minutes"] > minutes:
            continue
        needs = [line for line in fields["ingredients"] if heads(line)]
        missing = [line for line in needs if not heads(line) & there]
        ago = (today - date.fromisoformat(each["last"]["on_date"])).days if each["last"] else None
        if have and len(missing) == len(needs):
            continue
        out.append({"title": each["title"], "minutes": fields.get("minutes"), "missing": missing if have else [], "uses": len(needs) - len(missing), "days_ago": ago})
    out.sort(key=lambda each: (len(each["missing"]), -each["uses"], -(100_000 if each["days_ago"] is None else each["days_ago"]), each["title"]))
    return {"recipes": len(every), "ideas": out[:6]}


def idea_lines(output: dict[str, Any]) -> list[str]:
    if not output["recipes"]:
        return ["You have no recipes yet. Say: save this recipe, and tell me what goes in."]
    lines = []
    for each in output["ideas"]:
        parts = [f"{each['minutes']:g} minutes" if each["minutes"] else "", f"you still need {', '.join(each['missing'])}" if each["missing"] else "",
                 "never cooked yet" if each["days_ago"] is None else "cooked today" if not each["days_ago"] else f"last cooked {each['days_ago']} day{'s' if each['days_ago'] != 1 else ''} ago"]
        lines.append(f"- {each['title']}: {'; '.join(part for part in parts if part)}")
    return lines or ["None of your recipes fits."]


def _guarded(work: Any) -> Any:
    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        if ctx.records is None:
            raise CapabilityError("your local records are not available here")
        try:
            return work(ctx, args)
        except RecordError as exc:
            raise CapabilityError(str(exc)) from exc
    return run


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "people", "minutes") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def kitchen_capabilities() -> list[Capability]:
    looks: dict[str, Any] = {"risk": frozenset({"read"}), "idempotency": "read-only; safe to retry", "rollback": "none needed (read-only)", "on_shelf": True, "timeout_s": 20.0, "log_fn": _quiet, "verify_fn": lambda ctx, args, output: VerificationResult(True, "worked out from your records")}
    return [
        Capability(id="records.recipe", description="One of the user's own recipes with its amounts worked out for a number of people, and what named guests cannot eat. Look here first when the user asks how they make a dish or whether somebody can eat it. Never work out the amounts yourself. A new recipe: `records.add`, kind recipe.",
                   args={"name": ArgSpec("str", "which recipe", required=True, max_length=200), "people": ArgSpec("int", "for how many", min_value=1, max_value=500), "guests": ArgSpec("list[str]", "names of the people who eat, when the user says them; me for the user")},
                   permission="read your recipes and what you noted about people", run_fn=_guarded(lambda ctx, args: for_table(ctx, args["name"], args.get("people"), args.get("guests") or [])), preview_fn=lambda args, ctx: {"mutates": False, "effect": "read a recipe"},
                   answer_fn=lambda ctx, args, output: table_lines(output), phrases=("recipe", "ingredients for", "cook for people", "how do I make my", "can she eat"), **looks),
        Capability(id="records.cook", description="Which of the user's own recipes to cook: with what is in the kitchen, in the time there is, else what was not cooked for longest.",
                   args={"have": ArgSpec("list[str]", "what is there, only what the user said"), "minutes": ArgSpec("int", "the time there is", min_value=1, max_value=1440)}, permission="read your recipes",
                   run_fn=_guarded(lambda ctx, args: ideas(ctx.records, args.get("have") or [], args.get("minutes"), city_today())), preview_fn=lambda args, ctx: {"mutates": False, "effect": "look through your recipes"}, answer_fn=lambda ctx, args, output: idea_lines(output),
                   examples=(("what should I cook", {}), ("what can I cook today", {}), ("what's for dinner", {}), ("show my recipes", {})), phrases=("cook", "dinner ideas", "what can I make with", "hungry"), **looks),
    ]
