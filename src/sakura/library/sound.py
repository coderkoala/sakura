"""How loud this computer plays."""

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
        "why is there no sound",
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
    says=[("mute the sound", {"muted": True}), ("silence the computer", {"muted": True}), ("unmute", {"muted": False})],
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
