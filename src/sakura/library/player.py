"""What plays on this computer: music, videos and calls in any program that the media keys work with (MPRIS)."""

import json

from sakura import kit

NEEDS = {"busctl": "systemd"}
PREFIX = "org.mpris.MediaPlayer2."
PLACE = ("/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player")
METHOD = {"play": "Play", "pause": "Pause", "next": "Next", "previous": "Previous"}


def ask(ctx, player: str, name: str):
    return json.loads(kit.run(ctx, "busctl", "--user", "--json=short", "get-property", player, *PLACE, name))["data"]


def look(ctx, player: str) -> dict:
    about = {name: each.get("data") for name, each in ask(ctx, player, "Metadata").items()}
    by = about.get("xesam:artist") or []
    return {
        "program": player.removeprefix(PREFIX).split(".")[0],
        "state": str(ask(ctx, player, "PlaybackStatus")).lower(),
        "title": str(about.get("xesam:title") or "")[:200],
        "by": ", ".join(map(str, by if isinstance(by, list) else [by]))[:200],
        "track": str(about.get("mpris:trackid") or ""),
    }


def players(ctx) -> list[str]:
    """The one that plays comes first, then the ones that are paused."""
    names = [each["name"] for each in json.loads(kit.run(ctx, "busctl", "--user", "--json=short", "list")) if each["name"].startswith(PREFIX)]
    order = {"playing": 0, "paused": 1}
    return sorted(names, key=lambda name: order.get(str(ask(ctx, name, "PlaybackStatus")).lower(), 2))


def first(ctx) -> str:
    found = players(ctx)
    if not found:
        raise kit.Fail("nothing is open that plays music or videos")
    return found[0]


def in_words(facts: dict) -> str:
    what = facts["title"] or "something without a title"
    return f"{what}{' by ' + facts['by'] if facts['by'] else ''}, {facts['state']}, in {facts['program']}"


@kit.capability(
    "player.now",
    "Show what music or video is playing",
    says=["what is playing", "what song is this", "which song is playing", "what music is playing", "is music playing", "who sings this", "what am I listening to"],
    words={"track": "song"},
    needs=NEEDS,
)
def now(ctx):
    return {"players": [look(ctx, each) for each in players(ctx)]}


@now.check
def _(ctx, output):
    found = [look(ctx, each) for each in players(ctx)]
    return found == output["players"], "; ".join(map(in_words, found)) or "nothing is open that plays"


@now.answer
def _(ctx, output):
    if not output["players"]:
        return "Nothing is open that plays music or videos."
    facts = output["players"][0]
    return f"{in_words(facts)[:1].upper()}{in_words(facts)[1:]}."


@kit.capability(
    "player.control",
    "Play, pause or skip the music or video",
    says=[
        ("pause the music", {"action": "pause"}), ("pause", {"action": "pause"}), ("stop the music", {"action": "pause"}), ("pause the video", {"action": "pause"}),
        ("play the music", {"action": "play"}), ("resume the music", {"action": "play"}), ("continue the video", {"action": "play"}),
        ("next song", {"action": "next"}), ("skip this song", {"action": "next"}), ("play the next song", {"action": "next"}),
        ("previous song", {"action": "previous"}), ("play the last song again", {"action": "previous"}),
    ],
    args={"action": kit.choice("what to do", *METHOD)},
    risk="modify",
    undo="Run it again with the opposite action",
    needs=NEEDS,
)
def control(ctx, action):
    player = first(ctx)
    was = look(ctx, player)
    kit.run(ctx, "busctl", "--user", "call", player, *PLACE, METHOD[action])
    kit.wait(ctx, lambda: done(ctx, player, action, was), 3.0)
    return {"player": player, "was": was, "now": look(ctx, player)}


def done(ctx, player: str, action: str, was: dict) -> bool:
    facts = look(ctx, player)
    if action in ("play", "pause"):
        return (facts["state"] == "playing") == (action == "play")
    return (facts["track"], facts["title"]) != (was["track"], was["title"])


@control.preview
def _(ctx, action):
    does = f"play the {action} one" if action in ("next", "previous") else action
    return f"{does}. Now: {in_words(look(ctx, first(ctx)))}"


@control.check
def _(ctx, output, action):
    return done(ctx, output["player"], action, output["was"]), in_words(look(ctx, output["player"]))
