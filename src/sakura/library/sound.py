"""How loud this computer plays, out of what, and why nothing is heard."""

import re

from sakura import kit

SPEAKERS = "@DEFAULT_AUDIO_SINK@"  # whatever sound comes out of now
NEEDS = {"wpctl": "wireplumber"}


def now(ctx) -> dict:
    said = kit.run(ctx, "wpctl", "get-volume", SPEAKERS)  # Volume: 0.40 [MUTED]
    return {"percent": round(float(said.split()[1]) * 100), "muted": "[MUTED]" in said}


def in_words(facts: dict) -> str:
    return f"{facts['percent']}%" + (" and muted" if facts["muted"] else "")


@kit.capability(
    "sound.volume",
    "Show how loud this computer plays and whether it is muted",
    says=[
        "how loud is it",
        "how loud is the sound",
        "what is the volume at",
        "what is the volume",
        "volume level",
        "is it muted",
        "is the sound muted",
        "what is the current volume",
        "is the sound on",
        "is the volume muted",
        "what volume is it",
        "what is the volume level",
        "how loud is the volume",
        "is the volume on",
        "what is the sound level",
        "what volume is the sound at",
        "what is the audio volume",
    ],
    words={"volume": "sound", "audio": "sound"},
    needs=NEEDS,
)
def volume(ctx):
    return now(ctx)


@volume.check
def _(ctx, output):
    return now(ctx) == output, f"the sound is at {in_words(now(ctx))}"


@volume.answer
def _(ctx, output):
    if output.get("muted"):
        return f"Sound: {output['percent']}% and muted."
    return f"Sound: {output['percent']}%."


@kit.capability(
    "sound.set_volume",
    "Set how loud this computer plays",
    says=[
        ("set the volume to 40", {"percent": 40}),
        ("volume 75%", {"percent": 75}),
        ("turn the sound down to 10 percent", {"percent": 10}),
        ("play at full volume", {"percent": 100}),
        ("turn the volume down to 20%", {"percent": 20}),
        ("turn the volume up to 60 percent", {"percent": 60}),
    ],
    args={"percent": kit.number("0 is silent, 100 is full", 0, 100)},
    risk="modify",
    undo="Set the volume back. The approval card says what it was",
    needs=NEEDS,
)
def set_volume(ctx, percent):
    kit.run(ctx, "wpctl", "set-volume", SPEAKERS, f"{percent}%")
    return now(ctx)


@set_volume.preview
def _(ctx, percent):
    return f"set the volume to {percent}%. It is at {in_words(now(ctx))}"


@set_volume.check
def _(ctx, output, percent):
    return now(ctx)["percent"] == percent, f"the sound is at {in_words(now(ctx))}"


@kit.capability(
    "sound.mute",
    "Mute the sound, or turn it on again",
    says=[("mute", {"muted": True}), ("mute the sound", {"muted": True}), ("silence the computer", {"muted": True}), ("unmute", {"muted": False})],
    args={"muted": kit.yes_no("true for silence, false for sound")},
    risk="modify",
    undo="Run it again with the other value",
    needs=NEEDS,
)
def mute(ctx, muted):
    kit.run(ctx, "wpctl", "set-mute", SPEAKERS, int(muted))
    return now(ctx)


@mute.preview
def _(ctx, muted):
    return f"{'mute the sound' if muted else 'turn the sound on'}. It is at {in_words(now(ctx))}"


@mute.check
def _(ctx, output, muted):
    return now(ctx)["muted"] == muted, f"the sound is at {in_words(now(ctx))}"


STEP = 10


@kit.capability(
    "sound.step",
    "Turn the sound a little louder or quieter",
    says=[
        ("turn it up", {"direction": "up"}), ("louder", {"direction": "up"}), ("turn the volume up", {"direction": "up"}), ("make it louder", {"direction": "up"}),
        ("turn it down", {"direction": "down"}), ("quieter", {"direction": "down"}), ("turn the volume down", {"direction": "down"}), ("make it quieter", {"direction": "down"}),
    ],
    args={"direction": kit.choice("which way", "up", "down")},
    risk="modify",
    undo="Run it again with the other direction",
    needs=NEEDS,
)
def step(ctx, direction):
    was = now(ctx)["percent"]
    kit.run(ctx, "wpctl", "set-volume", SPEAKERS, f"{aim(was, direction)}%")
    return {"was": was, **now(ctx)}


def aim(was: int, direction: str) -> int:
    return max(0, min(100, was + (STEP if direction == "up" else -STEP)))


@step.preview
def _(ctx, direction):
    was = now(ctx)["percent"]
    return f"set the volume to {aim(was, direction)}%. It is at {in_words(now(ctx))}"


@step.check
def _(ctx, output, direction):
    return now(ctx)["percent"] == aim(output["was"], direction), f"the sound is at {in_words(now(ctx))}"


def outputs(ctx) -> list[dict]:
    """What sound can come out of: speakers, headphones, a screen."""
    block = re.search(r"Sinks:\n(.*?)\n [├└]─", kit.run(ctx, "wpctl", "status"), re.S)
    return [{"id": int(each[2]), "name": each[3].strip(), "used": bool(each[1])} for each in re.finditer(r"^[ │]*(\*)? +(\d+)\. (.+?) +\[vol:.*$", block[1] if block else "", re.M)]


def playing(ctx) -> list[str]:
    """Programs from which sound comes right now."""
    block = re.search(r"^Audio\n.*?Streams:.*?\n(.*?)(?:\n\n|\nVideo|\Z)", kit.run(ctx, "wpctl", "status"), re.S | re.M)
    out, name = [], ""
    for line in (block[1] if block else "").splitlines():
        if ">" not in line and (match := re.fullmatch(r" +\d+\. (.+?) *", line)):
            name = match[1]
        elif "[active]" in line and name and name not in out:
            out.append(name)
    return out


@kit.capability(
    "sound.why",
    "Why nothing is heard from this computer: muted, too quiet, another output, or nothing plays",
    says=["why is there no sound", "why can I not hear anything", "why can't I hear anything", "I can't hear anything", "there is no sound", "I have no sound", "the sound is not working", "the sound does not work", "why is the sound not working"],
    words={"hear": "sound", "audio": "sound"},
    needs=NEEDS,
)
def why(ctx):
    return {**now(ctx), "outputs": outputs(ctx), "playing": playing(ctx)}


@why.check
def _(ctx, output):
    again = {**now(ctx), "outputs": outputs(ctx)}  # what plays may have ended meanwhile
    return again == {key: output.get(key) for key in again}, f"the sound is at {in_words(again)}, with {len(again['outputs'])} outputs"


@why.answer
def _(ctx, output):
    used = next((each["name"] for each in output["outputs"] if each["used"]), "")
    others = [each["name"] for each in output["outputs"] if not each["used"] and each["name"]]
    if not output["outputs"]:
        return "This computer finds nothing that sound could come out of. Is a loudspeaker or headphones plugged in?"
    if output["muted"]:
        return "The sound is muted. To hear something, say: unmute."
    if output["percent"] < 10:
        return f"The volume is only at {output['percent']}%. Say: set the volume to 40."
    plays = f"{output['playing'][0]} is playing" if output["playing"] else "Nothing is playing right now"
    where = f" It would come out of {used}." if used else ""
    more = f" There is also {', '.join(others)}. To change it, say: play the sound through {others[0]}." if others else " That is the only output, so look at its cable and its own volume knob."
    return f"The sound is on, at {output['percent']}%. {plays}.{where}{more}"


def _output(ctx, name: str) -> dict:
    """The one output that a few words mean. "Headphones" is also a headset."""
    there, said = outputs(ctx), set(re.findall(r"[a-z0-9]+", name.lower())) - {"the", "my", "sound", "output"}
    alike = {"headphones": "headset", "headphone": "headset", "speakers": "analog", "speaker": "analog", "tv": "hdmi", "screen": "hdmi", "monitor": "hdmi", "television": "hdmi"}
    for words in (said, {alike.get(each, each) for each in said}):
        fits = [each for each in there if words and words <= set(re.findall(r"[a-z0-9]+", each["name"].lower()))]
        if len(fits) == 1:
            return fits[0]
    raise kit.Fail(f"{name} is not one of the outputs. There is: {', '.join(each['name'] for each in there) or 'none'}")


@kit.capability(
    "sound.output",
    "Choose what the sound comes out of: speakers, headphones, a screen",
    says=[
        ("play the sound through the headphones", {"name": "headphones"}), ("switch the sound to the speakers", {"name": "speakers"}),
        ("play the sound through HDMI", {"name": "hdmi"}), ("switch the sound to the headset", {"name": "headset"}),
    ],
    args={"name": kit.text("words of its name, such as headphones or HDMI", 80)},
    risk="modify",
    undo="Choose the other output again. The approval card says which it was",
    needs=NEEDS,
)
def output(ctx, name):
    chosen = _output(ctx, name)
    kit.run(ctx, "wpctl", "set-default", chosen["id"])
    return {"name": chosen["name"]}


@output.preview
def _(ctx, name):
    used = next((each["name"] for each in outputs(ctx) if each["used"]), "nothing")
    return f"play sound through {_output(ctx, name)['name']}. Now it is {used}"


@output.check
def _(ctx, output, name):
    used = next((each["name"] for each in outputs(ctx) if each["used"]), "nothing")
    return used == output["name"], f"sound comes out of {used}"


@output.answer
def _(ctx, output, name):
    return f"The sound comes out of {output['name']} now."
