"""Read temperatures and fan speeds from the hardware monitoring files."""

from sakura import kit


def read_sensors(ctx) -> dict:
    temperatures, fans = [], []
    for folder in kit.find("/sys/class/hwmon/hwmon*"):
        try:
            source = kit.read(f"{folder}/name").strip()[:40] or "unknown"
        except kit.Fail:
            continue
        for path in kit.find(f"{folder}/temp*_input"):
            name = path.rsplit("/", 1)[-1].removesuffix("_input")
            label_path = path.removesuffix("_input") + "_label"
            try:
                label = kit.read(label_path).strip()[:60] or name
            except kit.Fail:
                label = name
            try:
                millidegrees = int(kit.read(path))
            except (kit.Fail, ValueError):
                continue
            celsius = millidegrees / 1000.0
            if -50.0 <= celsius <= 200.0:
                temperatures.append({"source": source, "label": label, "temperature_c": round(celsius, 1)})
        for path in kit.find(f"{folder}/fan*_input"):
            name = path.rsplit("/", 1)[-1].removesuffix("_input")
            label_path = path.removesuffix("_input") + "_label"
            try:
                label = kit.read(label_path).strip()[:60] or name
            except kit.Fail:
                label = name
            try:
                rpm = int(kit.read(path))
            except (kit.Fail, ValueError):
                continue
            if rpm >= 0:
                fans.append({"source": source, "label": label, "rpm": rpm})
    if not temperatures and not fans:
        raise kit.Fail("no temperature sensors were found on this computer")
    temperatures.sort(key=lambda item: (item["source"], item["label"]))
    fans.sort(key=lambda item: (item["source"], item["label"]))
    return {"temperatures": temperatures, "fans": fans}


@kit.capability(
    "temperature.now",
    "Show how hot the processor, graphics, disks and other sensors are, and the fan speed",
    says=[
        "how hot is it",
        "how hot is the computer",
        "how hot is my cpu",
        "what is the cpu temperature",
        "what is the temperature of the cpu",
        "how hot is my gpu",
        "what is the gpu temperature",
        "what is the temperature",
        "what are the temperatures",
        "how fast is the fan",
        "what is the fan speed",
        "temperature",
    ],
)
def now(ctx):
    return read_sensors(ctx)


DRIFT_C = 25.0  # between the two readings; a processor that starts to work gets warmer within a second


@now.check
def _(ctx, output):
    """The same sensors answer again with about the same. Exactly the same would be a coincidence."""
    current = read_sensors(ctx)
    for kind in ("temperatures", "fans"):
        if [(item["source"], item["label"]) for item in current[kind]] != [(item["source"], item["label"]) for item in output[kind]]:
            return False, "other sensors answered the second time"
    for before, after in zip(output["temperatures"], current["temperatures"]):
        if abs(before["temperature_c"] - after["temperature_c"]) > DRIFT_C:
            return False, f"{after['label']} said {before['temperature_c']:g}°C, and then {after['temperature_c']:g}°C"
    return True, "the same sensors answered again, with about the same temperatures"


@now.answer
def _(ctx, output):
    lines = []
    for item in output.get("temperatures", []):
        lines.append(f"Temperature {item['label']} ({item['source']}): {item['temperature_c']:g}°C.")
    for item in output.get("fans", []):
        lines.append(f"Fan {item['label']} ({item['source']}): {item['rpm']} rpm.")
    return lines
