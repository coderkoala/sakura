"""Bluetooth. This is the example of a capability that only looks."""

from sakura import kit

NEEDS = {"bluetoothctl": "bluez"}  # program: the Ubuntu package it comes from


def is_on(ctx) -> bool:
    return "Powered: yes" in kit.run(ctx, "bluetoothctl", "show")


@kit.capability(
    "bluetooth.connected",
    "List the Bluetooth devices that are connected",
    says=[
        "list the connected bluetooth devices",
        "show the bluetooth connections",
        "show what is connected over bluetooth",
    ],
    needs=NEEDS,
)
def connected(ctx):
    rows = kit.run(ctx, "bluetoothctl", "devices", "Connected").splitlines()
    devices = [row.split(None, 2) for row in rows if row.startswith("Device ")]  # Device 14:3F:A6:00:11:22 My headphones
    # An empty list alone would leave the user guessing, so say whether Bluetooth is on at all.
    return {"bluetooth_on": is_on(ctx), "devices": [{"name": name, "address": address} for _device, address, name in devices]}


@connected.check
def _(ctx, output):
    # Look again, and in another way where there is one: this asks each device, not the list.
    for device in output["devices"]:
        if "Connected: yes" not in kit.run(ctx, "bluetoothctl", "info", device["address"]):
            return False, f"{device['name']} is not connected"
    return is_on(ctx) == output["bluetooth_on"], f"{len(output['devices'])} connected"


@connected.answer
def _(ctx, output):
    if not output.get("bluetooth_on"):
        return "Bluetooth is off."
    devices = [device["name"] for device in output.get("devices", [])]
    return ("Connected: " + ", ".join(devices) + ".") if devices else "No Bluetooth devices are connected."
