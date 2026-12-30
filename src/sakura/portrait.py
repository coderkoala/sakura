"""Teach the picture program somebody's looks from their own photos: `sakura portrait`.

Only the owner starts this, by a command; no tool of the model does. The photos are copied without their data about place and camera, stay in a
folder that only the owner can read, and the programs that see them have no network. Training needs the graphics card, so the language model pauses;
it is started again whatever happens, by this program and by a timer of the system.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from .paint import home as paint_home, sandbox as paint_sandbox
from .privacy import write_private_text
from .proc import run_process
from .nepali import data_dir
from .service import UNIT_NAME

INSTALL = "bash scripts/install-portrait.sh"
FEWEST, ENOUGH, MOST = 8, 15, 80  # photos
SAVE_EVERY = 100  # steps; a break costs at most these
SECONDS_A_STEP = 3.3  # measured with 20 parts in main memory on a card with 8 GB
START_S = 240  # loading, before the first step
GOOD_STEPS = (1500, 3000)
SCENES = ("standing in a park in the morning, upper body, looking at the camera", "sitting in a cafe with a cup of tea, soft window light", "a watercolour portrait, plain background")
STRENGTHS = (0.8, 1.1, 1.4)
REFUSED = re.compile(r"\b(?:nud\w*|naked|topless|bottomless|undress\w*|unclothed|strip(?:ping|tease)|sex\w*|porn\w*|erotic\w*|nsfw|lingerie|genital\w*|penis|vagina|nipples?|breasts?|orgasm\w*|fetish\w*|bondage|"
                     r"humiliat\w*|degrad\w*|corpse|behead\w*|tortur\w*|child|children|kid|toddler|baby|teen\w*|schoolgirl|schoolboy|little (?:girl|boy))\b", re.I)
WORDS = re.compile(r"[a-z][a-z0-9_-]{1,30}")


class PortraitError(ValueError):
    pass


def trainer() -> Path:
    return data_dir() / "trainer"


def folder() -> Path:
    return data_dir() / "portraits"


def missing() -> str:
    needed = ("env/bin/python", "src/.commit", "words.safetensors", "base.safetensors")
    if not all((trainer() / each).exists() for each in needed) or not (paint_home() / "vae.safetensors").is_file():
        return f"the trainer is not installed. Once, 26 GB: {INSTALL}"
    return "" if shutil.which("bwrap") else "bubblewrap is missing: sudo apt install bubblewrap"


def slug(name: str) -> str:
    made = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not WORDS.fullmatch(made):
        raise PortraitError("a name has 2 to 31 plain letters or digits and begins with a letter")
    return made


# ---------------------------------------------------------------------------
# what is kept


def load(name: str) -> dict[str, Any]:
    path = folder() / slug(name) / "portrait.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PortraitError(f"there is no portrait {name!r}. There are: {', '.join(each['name'] for each in everything()) or 'none yet'}") from None
    except ValueError as exc:
        raise PortraitError(f"{path} is damaged: {exc}") from exc


def save(portrait: dict[str, Any]) -> None:
    write_private_text(folder() / portrait["slug"] / "portrait.json", json.dumps(portrait, ensure_ascii=False, indent=2) + "\n")


def everything() -> list[dict[str, Any]]:
    out = []
    for each in sorted(folder().glob("*/portrait.json")) if folder().is_dir() else []:
        try:
            out.append(json.loads(each.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


def versions(portrait: dict[str, Any]) -> list[int]:
    """The step counts of which there is a file to draw with."""
    return sorted(int(each.stem) for each in (folder() / portrait["slug"] / "versions").glob("*.safetensors") if each.stem.isdigit())


# ---------------------------------------------------------------------------
# programs of the trainer


def sandbox(inner: list[str], writes: Path, reads: Path | None = None, card: bool = False) -> list[str]:
    """The trainer's Python without a network. It sees its own folder, `reads`, and writes only into `writes`."""
    python = (trainer() / "env/bin/python").resolve()
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr"]
    for name in ("/lib", "/lib64", "/bin"):
        argv += ["--symlink", os.readlink(name), name] if Path(name).is_symlink() else ["--ro-bind-try", name, name]
    argv += ["--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache"]
    if card:
        for name in ("/sys/dev/char", "/sys/devices", "/sys/bus/pci", "/sys/module/nvidia"):
            argv += ["--ro-bind-try", name, name]
        for each in sorted(Path("/dev").glob("nvidia*")):
            argv += ["--dev-bind-try", str(each), str(each)]
    link = trainer() / "env/bin/python"
    # uv's Python lies outside, and often behind a second link that has a shorter version number.
    for each in {python.parent.parent, *([Path(os.readlink(link)).parent.parent] if link.is_symlink() and os.path.isabs(os.readlink(link)) else [])}:
        if not each.is_relative_to("/usr"):
            argv += ["--ro-bind", str(each), str(each)]
    worker = Path(__file__).with_name("portrait_worker.py")
    for each in (trainer(), paint_home(), worker, *([reads] if reads else [])):
        argv += ["--ro-bind", str(each), str(each)]
    argv += ["--bind", str(writes), str(writes)]
    for name, value in {"HOME": "/tmp", "PATH": f"{trainer()}/env/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8", "HF_HOME": f"{trainer()}/hf", "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONDONTWRITEBYTECODE": "1",
                        "PYTHONPATH": f"{trainer()}/src/src", "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True", **({} if card else {"CUDA_VISIBLE_DEVICES": ""})}.items():
        argv += ["--setenv", name, value]
    return [*argv, "--chdir", f"{trainer()}/src", "--", f"{trainer()}/env/bin/python", *inner]


def _worker(what: str, start: Path, end: Path, writes: Path, reads: Path | None = None) -> Any:
    done = run_process(sandbox([str(Path(__file__).with_name("portrait_worker.py")), what, str(start), str(end)], writes, reads), timeout_s=900, max_output_chars=400_000)
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise PortraitError(f"that did not work: {(done.stderr.strip().splitlines() or ['the program said nothing'])[-1][:300]}") from None


# ---------------------------------------------------------------------------
# the photos


def look(photos: Path) -> list[dict[str, Any]]:
    """What is good and bad about the photos in a folder. Keeps nothing."""
    import tempfile

    if why := missing():
        raise PortraitError(why)
    photos = photos.expanduser().resolve()
    if not photos.is_dir():
        raise PortraitError(f"{photos} is no folder")
    if sum(1 for _each in photos.iterdir()) > 1000:
        raise PortraitError("that folder has more than 1000 files. Put the 15 to 40 best photos into one of their own")
    with tempfile.TemporaryDirectory(prefix="sakura-portrait-") as made:
        return _worker("photos", photos, Path(made), Path(made), photos)


def verdict(found: list[dict[str, Any]]) -> str:
    kept = sum(bool(each["kept"]) for each in found)
    if kept < FEWEST:
        return f"{kept} usable photos are too few: {ENOUGH} to 40 are good, {FEWEST} is the least."
    return f"{kept} usable photos." + (f" {ENOUGH} to 40 would be better." if kept < ENOUGH else " More than 40 seldom help." if kept > 40 else " That is a good number.")


def create(name: str, photos: Path, looks: str, kind: str, today: date) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    key, photos = slug(name), photos.expanduser().resolve()
    place = folder() / key
    if place.exists():
        raise PortraitError(f"there is already a portrait {key!r}. To begin again: sakura portrait forget {key}")
    if kept := sum(bool(each["kept"]) for each in look(photos)):
        if not FEWEST <= kept <= MOST:
            raise PortraitError(f"{kept} usable photos: it takes {FEWEST} to {MOST}")
    else:
        raise PortraitError("there is no usable photo in that folder")
    folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    folder().chmod(0o700)
    place.mkdir(mode=0o700)
    try:
        for each in ("set", "cache", "runs", "versions"):
            (place / each).mkdir()
        found = _worker("photos", photos, place / "set", place, photos)
        portrait = {"name": name.strip(), "slug": key, "word": f"{key.replace('-', '')}x7", "kind": kind, "looks": " ".join(looks.split()).rstrip("."), "photos": sum(bool(each["kept"]) for each in found),
                    "agreed": today.isoformat(), "steps": 0, "use": 0, "strength": 1.1}
        for each in (place / "set").glob("*.png"):
            each.with_suffix(".txt").write_text(caption(portrait) + "\n", encoding="utf-8")
        save(portrait)
    except BaseException:
        shutil.rmtree(place)
        raise
    return portrait, found


def who(portrait: dict[str, Any]) -> str:
    """The person in words: the made-up word that is learned, what they are, and their looks. The words help more than the training alone."""
    return f"{portrait['word']} {portrait['kind']}" + (f", {portrait['looks']}" if portrait["looks"] else "")


def caption(portrait: dict[str, Any]) -> str:
    return f"a photo of {who(portrait)}"


# ---------------------------------------------------------------------------
# training


def prepare(portrait: dict[str, Any], tell: Callable[[str], None]) -> None:
    """Photos and captions as numbers. On the processor, so the language model goes on."""
    place = folder() / portrait["slug"]
    texts = "".join(each.read_text(encoding="utf-8") for each in sorted((place / "set").glob("*.txt")))
    if portrait.get("prepared") == texts and any((place / "cache").iterdir()):
        return
    lines = ["[general]", "resolution = [512, 512]", 'caption_extension = ".txt"', "batch_size = 1", "enable_bucket = true", "bucket_no_upscale = true", "", "[[datasets]]",
             f"image_directory = {json.dumps(str(place / 'set'))}", f"cache_directory = {json.dumps(str(place / 'cache'))}", "num_repeats = 1"]
    (place / "data.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for says, script, more in (("Photos", "zimage_cache_latents.py", ["--vae", str(paint_home() / "vae.safetensors")]),
                               ("Captions", "zimage_cache_text_encoder_outputs.py", ["--text_encoder", str(trainer() / "words.safetensors"), "--batch_size", "1"])):
        tell(f"{says} are read, on the processor ...")
        done = run_process(sandbox([f"src/musubi_tuner/{script}", "--dataset_config", str(place / "data.toml"), "--device", "cpu", *more], place), timeout_s=5400, max_output_chars=20_000, tail_chars=20_000)
        if done.returncode:
            raise PortraitError(f"that did not work: {(done.stderr.strip().splitlines() or ['the program said nothing'])[-1][:300]}")
    portrait["prepared"] = texts
    save(portrait)


def free_on_card() -> int:
    done = run_process(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], timeout_s=10)
    return max([int(each) for each in done.stdout.split() if each.isdigit()], default=0) if done.returncode == 0 else 0


def swaps(free: int) -> list[int]:
    """How many parts of the model wait in main memory, the fastest that should fit first. 20 were measured to need 4.4 GB; more are tried when it does not fit."""
    return [20, 26, 28] if free < 12_000 else [8, 20, 28]


def order(portrait: dict[str, Any], steps: int, swap: int, state: Path | None) -> list[str]:
    place, home = folder() / portrait["slug"], trainer()
    return ["-m", "accelerate.commands.launch", "--num_processes", "1", "--num_cpu_threads_per_process", "1", "--mixed_precision", "bf16", "src/musubi_tuner/zimage_train_network.py",
            "--dit", f"{home}/base.safetensors", "--vae", str(paint_home() / "vae.safetensors"), "--text_encoder", f"{home}/words.safetensors", "--dataset_config", str(place / "data.toml"),
            "--sdpa", "--mixed_precision", "bf16", "--fp8_base", "--fp8_scaled", "--blocks_to_swap", str(swap), "--gradient_checkpointing", "--timestep_sampling", "shift", "--weighting_scheme", "none",
            "--discrete_flow_shift", "2.0", "--optimizer_type", "adamw8bit", "--learning_rate", "1e-4", "--max_data_loader_n_workers", "1", "--persistent_data_loader_workers",
            "--network_module", "networks.lora_zimage", "--network_dim", "16", "--network_alpha", "16", "--max_train_steps", str(steps), "--save_every_n_steps", str(SAVE_EVERY), "--save_state",
            "--save_last_n_steps_state", str(SAVE_EVERY), "--seed", str(42 + portrait["steps"]), "--output_dir", str(place / "runs"), "--output_name", "night", *(["--resume", str(state)] if state else [])]


def minutes_for(steps: int) -> int:
    return round((START_S + steps * SECONDS_A_STEP) / 60)


class Pause:
    """The language model rests while this lasts. A timer of the system starts it again even when this program or the terminal is gone."""

    def __init__(self, minutes: int, tell: Callable[[str], None]):
        self.minutes, self.tell, self.paused = minutes, tell, False
        self.before: dict[Any, Any] = {}

    @staticmethod
    def _systemctl(*words: str) -> bool:
        return run_process(["systemctl", "--user", *words], timeout_s=120).returncode == 0

    def __enter__(self) -> "Pause":
        if not self._systemctl("is-active", "--quiet", UNIT_NAME):
            return self
        self._systemctl("stop", "sakura-portrait-back.timer")
        made = run_process(["systemd-run", "--user", "--quiet", "--unit=sakura-portrait-back", f"--on-active={self.minutes + 5}min", "systemctl", "--user", "start", UNIT_NAME], timeout_s=30)
        if made.returncode:
            raise PortraitError("no timer could be set that starts the language model again, so nothing was done")
        self.paused = True
        self.tell("The language model rests now.")
        if not self._systemctl("stop", UNIT_NAME):
            self.__exit__()
            raise PortraitError("the language model could not be paused")
        # A closed terminal ends this like Ctrl+C, so that the language model comes back at once and not only with the timer.
        self.before = {each: signal.signal(each, signal.default_int_handler) for each in (signal.SIGHUP, signal.SIGTERM)}
        time.sleep(3)
        return self

    def __exit__(self, *_exc: Any) -> None:
        if self.paused:
            self.paused = False
            for each, handler in self.before.items():
                signal.signal(each, handler)
            if self._systemctl("start", UNIT_NAME):
                self._systemctl("stop", "sakura-portrait-back.timer")
                self.tell("The language model is back.")
            else:
                self.tell(f"The language model did not start. The timer tries again; by hand: systemctl --user start {UNIT_NAME}")


def progress(log: str) -> tuple[int, str]:
    """The step and the loss in what the trainer printed last."""
    lines = [line for line in re.split(r"[\r\n]", log[-4000:]) if re.match(r"steps:.*\d+/\d+ \[", line)]
    if not lines:
        return 0, ""
    loss = re.search(r"avr_loss=([\d.]+)", lines[-1])
    return int(re.findall(r"(\d+)/\d+ \[", lines[-1])[-1]), loss[1] if loss else ""


def run(argv: list[str], log: Path, until: float, tell: Callable[[str], None]) -> int:
    """Its exit code; -1 when the time was over."""
    with open(log, "w", encoding="utf-8") as out:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        told = 0
        try:
            while process.poll() is None:
                if time.monotonic() >= until:
                    return -1
                time.sleep(2)
                step, loss = progress(log.read_text(encoding="utf-8", errors="replace"))
                if step >= told + 25:
                    told = step
                    tell(f"  {step} steps" + (f", loss {loss}" if loss else ""))
            return process.returncode
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)  # bwrap takes the trainer with it; what was saved is whole
                process.wait()


def collect(portrait: dict[str, Any]) -> int:
    """Take what the night saved into the versions, and keep only the newest state. How many steps were gained."""
    place = folder() / portrait["slug"]
    before, gained, runs = portrait["steps"], 0, place / "runs"
    made = {int(match[1]): each for each in runs.glob("night-step*.safetensors") if (match := re.fullmatch(r"night-step(\d+)\.safetensors", each.name))}
    # The numbers of chance are written last: a state without them was cut off in the middle.
    states = {int(match[1]): each for each in runs.glob("night-step*-state") if (match := re.fullmatch(r"night-step(\d+)-state", each.name)) and (each / "random_states_0.pkl").is_file()}
    if last := max((each for each in states if each in made), default=0):
        for step in sorted(each for each in made if each <= last):
            done = _worker("convert", made[step], place / "versions" / f"{before + step}.safetensors", place)
            if done["unknown"]:
                raise PortraitError(f"{done['unknown']} parts of the trained file have names that I do not know")
        shutil.rmtree(place / "state", ignore_errors=True)
        states[last].rename(place / "state")
        portrait["steps"], gained = before + last, last
    portrait["use"] = portrait["use"] or max(versions(portrait), default=0)
    save(portrait)
    for each in [*runs.glob("night*")]:
        shutil.rmtree(each) if each.is_dir() else each.unlink()
    return gained


def train(portrait: dict[str, Any], steps: int, minutes: int, tell: Callable[[str], None]) -> int:
    if why := missing():
        raise PortraitError(why)
    place = folder() / portrait["slug"]
    prepare(portrait, tell)
    for each in (place / "runs").glob("night*"):
        shutil.rmtree(each) if each.is_dir() else each.unlink()
    state = place / "state"
    code, log = 1, place / "last-night.log"
    with Pause(minutes, tell):
        until, free = time.monotonic() + minutes * 60, free_on_card()
        if free < 5000:
            raise PortraitError(f"the graphics card has only {free} MB free, and training needs about 5000. Close what uses it")
        for swap in swaps(free):
            try:
                code = run(sandbox(order(portrait, steps, swap, state if state.is_dir() else None), place, card=True), log, until, tell)
            except KeyboardInterrupt:
                tell("Stopped. What was saved every 100 steps is kept.")
                code = -1
            if code in (0, -1) or "out of memory" not in log.read_text(encoding="utf-8", errors="replace").lower():
                break
            tell("It did not fit on the card. Once more, with more of it in main memory.")
    gained = collect(portrait)
    if not gained:
        lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if re.search(r"error|exception", line, re.I)]
        raise PortraitError(f"nothing was saved. {'It ended before the first 100 steps' if code == -1 else (lines or ['No reason was given'])[-1].strip()[:300]}. All of it: {log}")
    return gained


# ---------------------------------------------------------------------------
# drawing with it


def try_out(portrait: dict[str, Any], version: int, backend: str, target: Path, tell: Callable[[str], None]) -> list[Path]:
    """The same scenes at different strengths, to choose by eye."""
    if version not in versions(portrait):
        raise PortraitError(f"there is no version {version}. There are: {', '.join(map(str, versions(portrait))) or 'none yet'}")
    target.mkdir(parents=True, exist_ok=True)
    made = []
    for number, scene in enumerate(SCENES):
        for strength in STRENGTHS:
            name = f"{portrait['slug']}-{version}-scene{number + 1}-strength{strength}.png"
            words = f"A photo of {who(portrait)}, {scene}<lora:{version}:{strength}>"
            argv = paint_sandbox(["--backend", backend, "--offload-to-cpu", "--attn-type", "flash", "--diffusion-model", "/models/draws.gguf", "--llm", "/models/words.gguf", "--vae", "/models/vae.safetensors",
                                  "--cfg-scale", "1.0", "--steps", "8", "--seed", str(700 + number), "-W", "512", "-H", "512", "-o", f"/out/{name}", "--lora-model-dir", "/loras", "-p", words], str(target),
                                 loras=str(folder() / portrait["slug"] / "versions"))
            done = run_process(argv, timeout_s=600, max_output_chars=20_000, tail_chars=20_000)
            if done.returncode or not (target / name).is_file():
                raise PortraitError(f"no picture came of it: {(done.stderr.strip().splitlines() or ['nothing was said'])[-1][:200]}")
            applied = re.search(r"\((\d+) / (\d+)\) LoRA tensors", done.stdout + done.stderr)
            if applied and applied[1] != applied[2]:
                raise PortraitError(f"the drawing program took only {applied[1]} of {applied[2]} parts of the training")
            made.append(target / name)
            tell(f"  {name}")
    return made


def in_words(name: str, words: str) -> tuple[str, str]:
    """The words with a portrait in place of its name, and the folder of its trained file. It is a real person, so not everything is drawn."""
    each = load(name)
    if not each["use"] or each["use"] not in versions(each):
        raise PortraitError(f"{each['name']} has no version in use: sakura portrait use {each['slug']}")
    if REFUSED.search(words):
        raise PortraitError("a portrait is of a real person: nothing sexual, naked or degrading is drawn of them")
    words = re.sub(r"<[^<>]*>", "", words).strip()
    found = re.search(rf"\b{re.escape(each['name'])}\b", words, re.I)
    before, rest = (words[:found.start()], words[found.end():]) if found else ("A photo of ", f", {words}")
    comma = "," if each["looks"] and re.match(r" (?!is |are |was )[a-z]", rest) else ""
    return f"{before}{who(each)}{comma}{rest}<lora:{each['use']}:{each['strength']}>", str(folder() / each["slug"] / "versions")


def forget(portrait: dict[str, Any]) -> None:
    shutil.rmtree(folder() / portrait["slug"])
