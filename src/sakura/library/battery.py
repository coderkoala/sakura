"""The battery, as the kernel sees it."""

from sakura import kit

SUPPLIES = "/sys/class/power_supply"


def battery() -> str:
    found = kit.find(f"{SUPPLIES}/BAT*")
    if not found:
        raise kit.Fail("this computer has no battery")
    return found[0]


def plugged_in() -> bool:
    return any(kit.read(file) == "1" for file in kit.find(f"{SUPPLIES}/*/online"))


def amount(*names: str) -> int:
    """The first of these numbers that the battery reports: some count energy, others charge."""
    for name in names:
        if kit.find(f"{battery()}/{name}"):
            return int(kit.read(f"{battery()}/{name}"))
    return 0


@kit.capability(
    "battery.status",
    "Show how full the battery is, whether it is charging and how long it lasts",
    says=[
        "how much battery is left",
        "how much battery do i have",
        "how full is the battery",
        "battery left",
        "is the laptop charging",
        "is it charging",
        "is the laptop plugged in",
        "is the power cable connected",
        "how long will the battery last",
        "how long does the battery last",
        "battery health",
        "battery level",
        "battery percentage",
        "what is my battery percentage",
        "what is the battery percentage",
        "how much charge is left",
        "what is the battery level",
        "is the battery full",
        "is the battery charging",
        "is it plugged in",
        "what is my battery at",
        "how much battery is remaining",
        "what is the battery status",
        "how is the battery",
        "how is my battery",
        "is my battery okay",
        "is the battery okay",
        "is my battery ok",
        "how healthy is my battery",
        "is my laptop plugged in",
        "is the charger connected",
    ],
    words={"charge": "charging", "charger": "power"},
)
def status(ctx):
    left, drain = amount("energy_now", "charge_now"), amount("power_now", "current_now")
    full, new = amount("energy_full", "charge_full"), amount("energy_full_design", "charge_full_design")
    state = kit.read(f"{battery()}/status").lower()
    facts = {"percent": int(kit.read(f"{battery()}/capacity")), "state": state, "plugged_in": plugged_in()}
    if state == "discharging" and drain:
        facts["hours_left"] = round(left / drain, 1)
    if full and new:
        facts["full_charge_compared_to_new_percent"] = round(100 * full / new)
    return facts


@status.check
def _(ctx, output):
    percent = int(kit.read(f"{battery()}/capacity"))
    same = abs(percent - output["percent"]) <= 1 and plugged_in() == output["plugged_in"]
    return same, f"the kernel says {percent}%, {'plugged in' if plugged_in() else 'not plugged in'}"


@status.answer
def _(ctx, output):
    text = f"Battery: {output['percent']}% ({output['state']})"
    if "hours_left" in output:
        text += f", about {output['hours_left']} hours left"
    if output.get("plugged_in"):
        text += ", plugged in"
    if "full_charge_compared_to_new_percent" in output:
        text += f", health {output['full_charge_compared_to_new_percent']}% of new"
    return text + "."
