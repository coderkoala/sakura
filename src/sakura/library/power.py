"""The computer's power profile: performance, balanced or power-saver."""

from sakura import kit

PROFILES = ("performance", "balanced", "power-saver")
NEEDS = {"powerprofilesctl": "power-profiles-daemon"}


def in_use(ctx) -> str:
    said = kit.run(ctx, "powerprofilesctl", "get").strip()
    if said not in PROFILES:
        raise kit.Fail(f"powerprofilesctl reported an unknown power profile: {said[:80]}")
    return said


@kit.capability(
    "power.profile",
    "Show which power profile this computer is using",
    says=[
        "which power profile is on",
        "what power profile is this computer using",
        "what power profile is active",
        "is the computer in performance mode",
        "is the computer in power saver mode",
        "what is the power profile",
        "power profile",
        "power mode",
    ],
    needs=NEEDS,
)
def profile(ctx):
    return {"profile": in_use(ctx)}


@profile.check
def _(ctx, output):
    current = in_use(ctx)
    return current == output["profile"], f"the power profile is {current}"


@profile.answer
def _(ctx, output):
    return f"Power profile: {output['profile']}."


@kit.capability(
    "power.set_profile",
    "Switch this computer between performance, balanced and power-saver",
    says=[
        ("set the power profile to performance", {"profile": "performance"}),
        ("use performance mode", {"profile": "performance"}),
        ("set the power profile to balanced", {"profile": "balanced"}),
        ("use balanced mode", {"profile": "balanced"}),
        ("set the power profile to power saver", {"profile": "power-saver"}),
        ("switch to power saver", {"profile": "power-saver"}),
        ("save power on this computer", {"profile": "power-saver"}),
    ],
    args={"profile": kit.choice("which power profile", *PROFILES)},
    risk="modify",
    undo="Run it again with the profile that was in use before. The approval card says what it is",
    needs=NEEDS,
)
def set_profile(ctx, profile):
    kit.run(ctx, "powerprofilesctl", "set", profile)
    return {"profile": in_use(ctx)}


@set_profile.preview
def _(ctx, profile):
    return f"switch the power profile to {profile}. It is {in_use(ctx)} now"


@set_profile.check
def _(ctx, output, profile):
    kit.wait(ctx, lambda: in_use(ctx) == profile, seconds=2.0)
    current = in_use(ctx)
    return current == profile, f"the power profile is {current}"
