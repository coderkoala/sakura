"""What this computer is connected to. It asks NetworkManager and the kernel, and sends nothing itself."""

import json

from sakura import kit

KINDS = {"wifi": "Wi-Fi", "ethernet": "cable", "tun": "VPN", "wireguard": "VPN", "gsm": "mobile"}  # not bridges of containers
ONLINE = {"full": "yes", "limited": "connected, but no internet", "portal": "a sign-in page is waiting", "none": "no"}


def signal(ctx) -> int | None:
    for row in kit.run(ctx, "nmcli", "-t", "-f", "IN-USE,SIGNAL", "device", "wifi", "list", "--rescan", "no").splitlines():
        if row.startswith("*:"):
            return int(row[2:])
    return None


@kit.capability(
    "network.status",
    "Show whether this computer is online, its network connections and its addresses",
    says=[
        "is the internet working",
        "is the internet up",
        "am i online",
        "which wifi network is this",
        "which network am i on",
        "what is my ip address",
        "what is my ip",
        "what is my ipv4 address",
        "how strong is the wifi",
        "is the vpn on",
        "is the vpn up",
        "is the internet down",
        "is the internet connected",
        "am i connected to the internet",
        "do i have internet",
        "is my internet working",
        "is wifi working",
        "is the wifi connected",
        "what is my local ip",
        "what is my ipv4",
        "what ip do i have",
        "what is my wifi",
        "what wifi am i on",
        "which wifi am i on",
        "what network am i connected to",
        "is wifi connected",
        "am i connected to wifi",
        "what is the wifi signal",
        "how strong is my signal",
        "is my vpn connected",
        "do i have internet access",
        "what ip address do i have",
        "what wifi am i connected to",
    ],
    words={"net": "internet", "web": "internet", "wifi": "wifi"},
    needs={"nmcli": "network-manager", "ip": "iproute2"},
)
def status(ctx):
    fields = "GENERAL.DEVICE,GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS"
    connections = []
    for block in kit.run(ctx, "nmcli", "-t", "-f", fields, "device", "show").split("\n\n"):
        facts = dict(row.partition(":")[::2] for row in block.splitlines())  # GENERAL.TYPE:wifi
        kind = KINDS.get(facts.get("GENERAL.TYPE", ""))
        if kind and facts["GENERAL.STATE"].startswith("100"):  # 100 (connected)
            address = facts.get("IP4.ADDRESS[1]", "").partition("/")[0]
            connections.append({"kind": kind, "name": facts["GENERAL.CONNECTION"], "device": facts["GENERAL.DEVICE"], "address": address})
            if kind == "Wi-Fi" and (strength := signal(ctx)) is not None:
                connections[-1]["signal_percent"] = strength
    online = kit.run(ctx, "nmcli", "networking", "connectivity").strip()
    return {"online": ONLINE.get(online, online), "connections": connections}


@status.check
def _(ctx, output):
    """The kernel has to know every address that NetworkManager reported."""
    known = {
        (device["ifname"], address["local"])
        for device in json.loads(kit.run(ctx, "ip", "-json", "-4", "address", "show"))
        for address in device["addr_info"]
    }
    missing = [each["device"] for each in output["connections"] if each["address"] and (each["device"], each["address"]) not in known]
    if missing:
        return False, f"the kernel does not know the address of {', '.join(missing)}"
    return True, f"online: {output['online']}, {len(output['connections'])} connections"


@status.answer
def _(ctx, output):
    lines = [f"Network: {output['online']}."]
    for item in output.get("connections", []):
        line = f"{item.get('kind', 'connection')}: {item.get('name', '?')} on {item.get('device', '?')}"
        if item.get("address"):
            line += f", {item['address']}"
        if item.get("signal_percent") is not None:
            line += f", signal {item['signal_percent']}%"
        lines.append(line + ".")
    if not output.get("connections"):
        lines.append("No active network connections.")
    return lines
