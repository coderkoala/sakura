"""What is running, by how much it uses."""

import re

from sakura import kit

SHOWN = 5
UNITS = {"": 1 / 1024, "m": 1, "g": 1024, "t": 1024**2}  # top counts in KiB, and shortens large numbers to 1.2g
SCRIPTS = re.compile(r"(python|perl|ruby|bash|sh|dash)[\d.]*")  # here the process is named after the script


def by_process(ctx, what: str) -> dict[str, str]:
    """One fact about every process, by its number."""
    rows = (row.split(None, 1) for row in kit.run(ctx, "ps", "-eo", f"pid=,{what}=").splitlines())
    return {row[0]: row[1].strip() for row in rows if len(row) == 2}


def called(file: str) -> str:
    """The name of a program file. One that is only a version, as in ~/.local/share/tool/versions/2.1.3, is named after its folder."""
    parts = [each for each in file.split("/") if each]
    while len(parts) > 1 and (re.fullmatch(r"v?\d[\d.]*", parts[-1]) or parts[-1] in ("versions", "releases", "current")):
        parts.pop()
    return parts[-1] if parts else "-"


def names(ctx) -> dict[str, str]:
    """The program behind every process. Its file says more than its name: "Isolated Web Co" is firefox."""
    found = by_process(ctx, "comm")
    for process, file in by_process(ctx, "exe").items():
        program = called(file.removesuffix(" (deleted)"))
        if process in found and program != "-" and (not SCRIPTS.fullmatch(program) or found[process] == "MainThread"):
            found[process] = program
    return found


@kit.capability(
    "programs.running",
    "Show which running programs use the most processor time or memory right now",
    says=[
        ("which programs use the most memory", {"sort": "memory"}),
        ("which programs use the most cpu", {"sort": "cpu"}),
        ("what is using the most memory", {"sort": "memory"}),
        ("what is using memory", {"sort": "memory"}),
        ("what is using the cpu", {"sort": "cpu"}),
        ("what is using the processor", {"sort": "cpu"}),
        ("what is eating my memory", {"sort": "memory"}),
        ("why is the fan so loud", {"sort": "cpu"}),
        ("what takes up my ram", {"sort": "memory"}),
        ("show the running programs", {}),
        ("what programs are running", {"sort": "cpu"}),
        ("top processes", {"sort": "cpu"}),
        ("what is using cpu", {"sort": "cpu"}),
        ("what is using the most cpu", {"sort": "cpu"}),
        ("which process uses the most memory", {"sort": "memory"}),
        ("which process uses the most cpu", {"sort": "cpu"}),
        ("what is using all my ram", {"sort": "memory"}),
        ("what is using all my memory", {"sort": "memory"}),
        ("what is taking up memory", {"sort": "memory"}),
        ("show top processes", {"sort": "cpu"}),
        ("what programs are using memory", {"sort": "memory"}),
        ("which apps use the most memory", {"sort": "memory"}),
        ("what is using my memory", {"sort": "memory"}),
        ("what is using all of my memory", {"sort": "memory"}),
        ("what is taking up all my ram", {"sort": "memory"}),
        ("what is consuming memory", {"sort": "memory"}),
        ("what is eating all the memory", {"sort": "memory"}),
        ("which program is using the most ram", {"sort": "memory"}),
        ("top memory users", {"sort": "memory"}),
        ("top cpu users", {"sort": "cpu"}),
        ("what is hogging my cpu", {"sort": "cpu"}),
        ("what is maxing out my cpu", {"sort": "cpu"}),
        ("show the top processes", {"sort": "cpu"}),
        ("show the busiest programs", {"sort": "cpu"}),
    ],
    args={"sort": kit.choice("what to sort by", "cpu", "memory", default="cpu")},
    words={"ram": "memory", "eating": "using", "eats": "using", "takes": "using", "processor": "cpu", "processes": "programs", "apps": "programs", "uses": "using", "consuming": "using", "hogging": "using", "maxing": "using"},
    needs={"top": "procps", "ps": "procps"},
)
def running(ctx, sort):
    called, programs = names(ctx), {}
    table = kit.run(ctx, "top", "-b", "-n", "2", "-d", "1", "-w", "200").rpartition("COMMAND\n")[2]  # the second look counts
    for row in table.splitlines():
        cells = row.split(None, 11)  # PID USER PR NI VIRT RES SHR S %CPU %MEM TIME+ COMMAND
        if len(cells) < 12 or cells[0] not in called:
            continue
        size, unit = re.fullmatch(r"([\d.]+)([mgt]?)", cells[5]).groups()
        name = called[cells[0]]
        program = programs.setdefault(name, {"name": name, "cpu_percent": 0.0, "memory_mb": 0.0, "processes": 0})
        program["cpu_percent"] += float(cells[8])
        program["memory_mb"] += float(size) * UNITS[unit]
        program["processes"] += 1
    key = "memory_mb" if sort == "memory" else "cpu_percent"
    top = sorted(programs.values(), key=lambda program: -program[key])[:SHOWN]
    cores = len(kit.find("/sys/devices/system/cpu/cpu[0-9]*"))
    return {
        "programs": [{**program, "cpu_percent": round(program["cpu_percent"]), "memory_mb": round(program["memory_mb"])} for program in top],
        "note": f"cpu_percent 100 is one of {cores} cores. Memory that processes share is counted for each",
    }


@running.check
def _(ctx, output, sort):
    """A program may end at any time, so half of them have to be there still."""
    there = set(names(ctx).values())
    still = [program for program in output["programs"] if program["name"] in there]
    return 2 * len(still) >= len(output["programs"]) > 0, f"{len(still)} of {len(output['programs'])} are still running"


@running.answer
def _(ctx, output, sort):
    programs = output.get("programs") or []
    if not programs:
        return "No running programs stood out."
    if sort == "memory":
        text = ", ".join(f"{each['name']} {each['memory_mb']} MB" for each in programs[:3])
        return f"Most memory: {text}."
    text = ", ".join(f"{each['name']} {each['cpu_percent']}%" for each in programs[:3])
    return f"Most processor time: {text}."
