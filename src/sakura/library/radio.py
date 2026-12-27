"""Wi-Fi and Bluetooth: on and off, and the Bluetooth devices that this computer already knows."""

import re

from sakura import kit

NEEDS = {"nmcli": "network-manager", "bluetoothctl": "bluez"}
BLUETOOTH = {"bluetoothctl": "bluez"}
KIND = kit.choice("which one", "wifi", "bluetooth")


def is_on(ctx, kind: str) -> bool:
    if kind == "wifi":
        return kit.run(ctx, "nmcli", "radio", "wifi").strip() == "enabled"
    return re.search(r"^\s*Powered: yes", kit.run(ctx, "bluetoothctl", "show"), re.M) is not None


def devices(ctx) -> list[dict]:
    connected = {row.split()[1] for row in kit.run(ctx, "bluetoothctl", "devices", "Connected").splitlines() if row.startswith("Device ")}
    rows = [row.split(" ", 2) for row in kit.run(ctx, "bluetoothctl", "devices", "Paired").splitlines() if row.startswith("Device ")]
    return [{"name": row[2][:100], "address": row[1], "connected": row[1] in connected} for row in rows if len(row) == 3]


@kit.capability(
    "radio.status",
    "Show whether Wi-Fi and Bluetooth are on, and which Bluetooth devices are connected",
    says=["is bluetooth on", "is bluetooth connected", "which bluetooth devices are connected", "are my headphones connected", "what bluetooth devices do i have", "is the bluetooth on"],
    needs=NEEDS,
)
def status(ctx):
    return {"wifi": is_on(ctx, "wifi"), "bluetooth": is_on(ctx, "bluetooth"), "devices": devices(ctx)}


@status.check
def _(ctx, output):
    now = {"wifi": is_on(ctx, "wifi"), "bluetooth": is_on(ctx, "bluetooth"), "devices": devices(ctx)}
    return now == output, f"Wi-Fi is {'on' if now['wifi'] else 'off'}, Bluetooth is {'on' if now['bluetooth'] else 'off'}"


@status.answer
def _(ctx, output):
    if not output["bluetooth"]:
        return "Bluetooth is off."
    connected = [each["name"] for each in output["devices"] if each["connected"]]
    others = [each["name"] for each in output["devices"] if not each["connected"]]
    return ["Bluetooth is on. " + (f"Connected: {', '.join(connected)}." if connected else "Nothing is connected."), *([f"Known: {', '.join(others)}."] if others else [])]


@kit.capability(
    "radio.switch",
    "Turn Wi-Fi or Bluetooth on or off",
    says=[
        ("turn on bluetooth", {"kind": "bluetooth", "on": True}), ("turn bluetooth off", {"kind": "bluetooth", "on": False}), ("switch bluetooth on", {"kind": "bluetooth", "on": True}),
        ("turn off the wifi", {"kind": "wifi", "on": False}), ("turn wifi on", {"kind": "wifi", "on": True}), ("disable wifi", {"kind": "wifi", "on": False}),
    ],
    args={"kind": KIND, "on": kit.yes_no("true for on, false for off")},
    risk="modify",
    undo="Run it again with the other value",
    needs=NEEDS,
)
def turn(ctx, kind, on):
    word = "on" if on else "off"
    if kind == "wifi":
        kit.run(ctx, "nmcli", "radio", "wifi", word)
    else:
        kit.run(ctx, "bluetoothctl", "power", word)
    return {"kind": kind, "on": kit.wait(ctx, lambda: is_on(ctx, kind) == on) and on}


@turn.preview
def _(ctx, kind, on):
    name = "Wi-Fi" if kind == "wifi" else "Bluetooth"
    lost = "" if on else ". This computer may go offline" if kind == "wifi" else ". Headphones, mice and keyboards on it stop working"
    return f"turn {name} {'on' if on else 'off'}. It is {'on' if is_on(ctx, kind) else 'off'} now{lost}"


@turn.check
def _(ctx, output, kind, on):
    now = is_on(ctx, kind)
    return now == on, f"{kind} is {'on' if now else 'off'}"


def pick(ctx, name: str) -> dict:
    wanted, known = name.casefold(), devices(ctx)
    found = [each for each in known if each["name"].casefold() == wanted] or [each for each in known if wanted in each["name"].casefold()]
    if len(found) == 1:
        return found[0]
    names = ", ".join(each["name"] for each in (found or known)) or "none"
    raise kit.Fail(f"more than one device fits {name!r}: {names}" if found else f"no paired device is called {name!r}. Paired: {names}. A new one is paired in the settings of the desktop")


@kit.capability(
    "radio.device",
    "Connect or disconnect a Bluetooth device that is already paired, by its name",
    says=[
        ("connect the bluetooth device wh-1000", {"device": "wh-1000", "connect": True}), ("connect to my bluetooth speaker jbl", {"device": "jbl", "connect": True}),
        ("disconnect the bluetooth device wh-1000", {"device": "wh-1000", "connect": False}),
    ],
    args={"device": kit.text("its name or a part of it", 100), "connect": kit.yes_no("true to connect, false to disconnect")},
    risk="modify",
    undo="Run it again with the other value",
    needs=BLUETOOTH,
    timeout_s=40,
)
def device(ctx, device, connect):
    found = pick(ctx, device)
    kit.run(ctx, "bluetoothctl", "connect" if connect else "disconnect", found["address"], timeout_s=30)
    return {"name": found["name"], "address": found["address"], "connected": kit.wait(ctx, lambda: pick_address(ctx, found["address"]) == connect) and connect}


def pick_address(ctx, address: str) -> bool | None:
    return next((each["connected"] for each in devices(ctx) if each["address"] == address), None)


@device.preview
def _(ctx, device, connect):
    found = pick(ctx, device)
    return f"{'connect' if connect else 'disconnect'} {found['name']}. It is {'connected' if found['connected'] else 'not connected'} now"


@device.check
def _(ctx, output, device, connect):
    now = pick_address(ctx, output["address"])
    return now == connect, f"{output['name']} is {'connected' if now else 'not connected'}"
