"""`pictures.make`: a picture from words, drawn on this computer.

stable-diffusion.cpp runs in bubblewrap: no network, no home folder, only its own models read-only and one empty folder for the result.
A graphics chip that shares the main memory is taken first, because a card of its own usually holds the language model.
"""

import fcntl
import os
import re
import secrets
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .nepali import data_dir
from .packing import size
from .proc import run_process
from .verify import VerificationResult

NOT_DRAWN = re.compile(r"\b(?:nudes?|nudity|naked|topless|bottomless|undress(?:ed|ing)|unclothed|without (?:any )?clothes|striptease|sexy|sexual\w*|sex|porn\w*|erotic\w*|nsfw|hentai|lingerie|genitals?|penis|vagina|nipples?|orgasm\w*|orgy|fetish\w*|bondage|bdsm)\b", re.I)

INSTALL = "bash scripts/install-paint.sh in Sakura's folder"
NEEDED = ("engine/sd-cli", "draws.gguf", "words.gguf", "vae.safetensors")
SIZES = {"small": 512, "medium": 768, "large": 1024}
LASTS = {"small": "half a minute", "medium": "a minute", "large": "two minutes"}  # about, on the graphics chip of a laptop
SHAPES = {"square": (1.0, 1.0), "wide": (1.25, 0.75), "tall": (0.75, 1.25)}
STEPS = 8  # what this model was made for
MOST_SECONDS = 600.0
CARD_NEEDS = 5500  # MB free on a card of its own: 4.8 GB were measured for a large picture
MEMORY_NEEDS = 8000  # MB of main memory: the models are 6.5 GB
PNG = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class Chip:
    name: str  # as the program calls it: Vulkan0
    title: str
    shares: bool  # uses the main memory


def home() -> Path:
    return data_dir() / "paint"


def missing() -> str:
    if not all((home() / name).is_file() for name in NEEDED):
        return f"the program for pictures is not installed. Once, 6.6 GB: {INSTALL}"
    return "" if shutil.which("bwrap") else "bubblewrap is missing: sudo apt install bubblewrap"


def sandbox(inner: list[str], out: str | None = None, loras: str = "") -> list[str]:
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr"]
    for name in ("/lib", "/lib64", "/bin"):
        argv += ["--symlink", os.readlink(name), name] if Path(name).is_symlink() else ["--ro-bind-try", name, name]
    for name in ("/etc/ld.so.cache", "/etc/vulkan", "/etc/glvnd", "/sys/dev/char", "/sys/devices", "/sys/bus/pci", "/sys/class/drm", "/sys/module/nvidia"):
        argv += ["--ro-bind-try", name, name]
    argv += ["--dev-bind-try", "/dev/dri", "/dev/dri"]
    for each in sorted(Path("/dev").glob("nvidia*")):
        argv += ["--dev-bind-try", str(each), str(each)]
    argv += ["--ro-bind", str(home()), "/models", "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8", "--setenv", "LD_LIBRARY_PATH", "/models/engine"]
    if out:
        argv += ["--bind", out, "/out"]
    if loras:
        argv += ["--ro-bind", loras, "/loras"]
    return [*argv, "--chdir", "/tmp", "--", "/models/engine/sd-cli", *inner]


def chips_in(said: str) -> list[Chip]:
    """The graphics chips in what `sd-cli --list-devices` prints. One that is only imitated by the processor is none."""
    found = []
    for number, title, shares in re.findall(r"^ggml_vulkan: (\d+) = (.+?) \| uma: ([01])", said, re.M):
        if not re.search(r"llvmpipe|lavapipe|swiftshader", title, re.I):
            found.append(Chip(f"Vulkan{number}", re.sub(r" \([^()]*\)", "", title).strip(), shares == "1"))
    return found


def _free_on_card() -> int | None:
    """MB free on the NVIDIA card, or nothing when nobody can say."""
    done = run_process(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], timeout_s=10)
    numbers = [int(each) for each in done.stdout.split() if each.isdigit()]
    return max(numbers) if done.returncode == 0 and numbers else None


def _free_memory() -> int:
    with open("/proc/meminfo", encoding="ascii") as lines:
        return next((int(line.split()[1]) // 1024 for line in lines if line.startswith("MemAvailable")), 0)


def _chip(ctx: CapabilityContext) -> Chip:
    done = run_process(sandbox(["--list-devices"]), timeout_s=60, cancel_token=ctx.cancel_token)
    chips = chips_in(done.stdout + "\n" + done.stderr)
    if shared := [each for each in chips if each.shares]:
        return shared[0]
    if not chips:
        raise CapabilityError("no graphics chip that can draw was found: it needs one with Vulkan")
    if "nvidia" in chips[0].title.lower() and (free := _free_on_card()) is not None and free < CARD_NEEDS:
        raise CapabilityError(f"the graphics card has only {free} MB free, and a picture needs {CARD_NEEDS}. Another program holds it, most likely the language model")
    return chips[0]


def _measure(args: dict[str, Any]) -> tuple[int, int]:
    wide, high = SHAPES[args["shape"]]
    return tuple(int(SIZES[args["size"]] * each) // 64 * 64 for each in (wide, high))  # type: ignore[return-value]


def _target(args: dict[str, Any]) -> Path:
    words = re.findall(r"[^\W_]+", str(args.get("name") or "") or args["words"])
    return Path.home() / "Pictures" / "Sakura" / f"{'-'.join(words[:6]).lower()[:60] or 'picture'}.png"


def _earlier(name: str) -> tuple[Path, int, int, int]:
    """A picture that was drawn before, its number, width and height, all from the file itself."""
    folder = Path.home() / "Pictures" / "Sakura"
    there = sorted((each for each in folder.glob("*.png") if each.is_file() and not each.is_symlink()), key=lambda each: each.stat().st_mtime, reverse=True)
    stem = Path(name.strip()).name.lower().removesuffix(".png")
    found = next((each for each in there if stem in ("last", each.stem.lower())), None)
    if found is None:
        raise CapabilityError(f"there is no picture {name!r} in Pictures/Sakura" + (f". The newest are: {', '.join(each.stem for each in there[:5])}" if there else ""))
    data = found.read_bytes()
    # The words come first in there and may say anything, so the last one counts.
    numbers = re.findall(rb"\bSeed: (\d{1,10}),", data[data.rfind(b"iTXtparameters"):]) if data.startswith(PNG) and b"iTXtparameters" in data else []
    if not numbers:
        raise CapabilityError(f"{found.name} does not say how it was drawn")
    return found, int(numbers[-1]), int.from_bytes(data[16:20]), int.from_bytes(data[20:24])


def _free(target: Path) -> Path:
    return next(each for each in (target, *(target.with_stem(f"{target.stem}-{number}") for number in range(2, 10_000))) if not each.exists() and not each.is_symlink())


def with_figures(ctx: CapabilityContext, words: str) -> str:
    """The words with what each figure of the owner's looks like in place of its name, so that it comes out alike in every picture."""
    for each in ctx.records.list("figure") if ctx.records is not None else []:
        name, looks = re.escape(each["title"].strip()), each["fields"]["looks"].strip().rstrip(".")
        if each["closed_at"] or not re.search(rf"\b{name}\b", words, re.I):
            continue
        words = re.sub(rf"(?<=\w)?,? *{re.escape(looks)}(?=[,. ]|$)", "", words, flags=re.I).strip(" ,") or each["title"]  # described as well as named: once is enough
        if not re.search(rf"\b{name}\b", words, re.I):
            words = f"{each['title']} {words}"
        plain = re.search(rf"(?<!['\"])\b(?:the )?{name}\b(?!['’]s\b)(?!['\"])", words, re.I)
        if plain is None:  # only "Tiko's house", or a sign that says "Tiko"
            words = f"{words.rstrip()} {each['title']} is {looks}."
            continue
        rest = re.sub(rf"\b{name}['’]s\b", "its", words[plain.end():], flags=re.I)
        rest = re.sub(rf"(?<!['\"])\b{name}\b(?!['\"])", "it", rest, flags=re.I)
        words = f"{words[:plain.start()]}{looks}{',' if re.match(r' (?!is |are |was )[a-z]', rest) else ''}{rest}"
    return words


def in_full(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[str, str]:
    """The words with figures and a trained portrait in place of their names, and the folder of the trained file, if one is wanted."""
    words = with_figures(ctx, args["words"].strip())
    if not args.get("portrait"):
        return words, ""
    from .portrait import PortraitError, in_words

    try:
        return in_words(args["portrait"], words)
    except PortraitError as exc:
        raise CapabilityError(str(exc)) from exc


def _effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if why := missing():
        raise CapabilityError(why)
    if not re.search(r"\w", args["words"]):
        raise CapabilityError("say what is to be seen in the picture")
    if NOT_DRAWN.search(in_full(ctx, args)[0]):
        raise CapabilityError("nothing sexual is drawn here. Offer the user something else")
    if args.get("like"):
        return {"mutates": True, "effect": f"draw {_earlier(args['like'])[0].name} once more into a new file, with these words: {in_full(ctx, args)[0]}"}
    return {"mutates": True, "effect": f"draw a {args['size']} {args['shape']} picture into Pictures/Sakura, in about {LASTS[args['size']]}: {in_full(ctx, args)[0]}"}


def _make(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    _effect(args, ctx)
    if (free := _free_memory()) < MEMORY_NEEDS:
        raise CapabilityError(f"only {free} MB of memory are free, and a picture needs {MEMORY_NEEDS}. Close something large first")
    folder = _target(args).parent
    if any(each.is_symlink() for each in (folder, folder.parent)) and not folder.resolve().is_relative_to(Path.home().resolve()):
        raise CapabilityError(f"{folder} leads out of the home folder")
    wide, high = _measure(args)
    number = args["number"] if args.get("number") is not None else secrets.randbelow(2**31)
    if args.get("like"):
        _file, number, wide, high = _earlier(args["like"])
        if max(wide, high) > 1280 or min(wide, high) < 64:
            raise CapabilityError(f"{_file.name} has a size that is not drawn here")
    with open(home() / ".busy", "w", encoding="ascii") as busy, tempfile.TemporaryDirectory(prefix="sakura-paint-") as made:
        try:
            fcntl.flock(busy, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise CapabilityError("another picture is being drawn. Ask again when it is there") from exc
        chip, started, (words, loras) = _chip(ctx), datetime.now(), in_full(ctx, args)
        done = run_process(sandbox([
            "--backend", chip.name, "--offload-to-cpu", "--attn-type", "flash", "--diffusion-model", "/models/draws.gguf", "--llm", "/models/words.gguf", "--vae", "/models/vae.safetensors",
            "--cfg-scale", "1.0", "--steps", str(STEPS), "--seed", str(number), "-W", str(wide), "-H", str(high), "-o", "/out/picture.png", *(["--lora-model-dir", "/loras"] if loras else []), "-p", words.lstrip("-")], made, loras),
            timeout_s=MOST_SECONDS, cancel_token=ctx.cancel_token, max_output_chars=4000, tail_chars=4000)
        picture = Path(made) / "picture.png"
        if done.cancelled or done.timed_out or done.returncode or picture.is_symlink() or not picture.is_file():
            why = [line for line in (done.stderr + "\n" + done.stdout).splitlines() if re.search(r"error|fail", line, re.I)]
            raise CapabilityError("it was stopped" if done.cancelled else "it took too long" if done.timed_out else f"no picture came of it: {(why or ['the program said nothing'])[-1].strip()[:200]}")
        folder.mkdir(parents=True, exist_ok=True)
        target = _free(_target(args))
        try:
            with target.open("xb") as out:
                out.write(picture.read_bytes())
        except OSError as exc:
            raise CapabilityError(f"{target.name} could not be written: {exc.strerror}") from exc
    return {"file": str(target), "bytes": target.stat().st_size, "width": wide, "height": high, "number": number, "chip": chip.title, "seconds": round((datetime.now() - started).total_seconds()),
            "_undo": [{"kind": "trash", "path": str(target)}], "_undo_summary": f"draw {target.name}"}


def _seen(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    with open(output["file"], "rb") as made:
        head = made.read(24)
    good = head.startswith(PNG) and (int.from_bytes(head[16:20]), int.from_bytes(head[20:24])) == (output["width"], output["height"])
    return VerificationResult(good, "the picture is there in the size that was asked for" if good else "the file is not the picture that was asked for")


def paint_capability() -> Capability:
    return Capability(
        id="pictures.make",
        description="Draw a new picture from words, on this computer: a painting, a drawing, an illustration, a logo, a photo of a thing or a place. It takes half a minute to two minutes and lands in Pictures/Sakura. "
                    "It cannot change a picture that is there, and it does not know what the user or their friends look like, except for a portrait that the user trained. Never draw another real person, living or dead, famous or not, and nothing sexual: say so and offer something else.",
        args={
            "words": ArgSpec("text", "what is to be seen, in English and in one to three sentences: the thing, the place, the light, and the style, such as watercolour or photo. Text that shall be in it goes in quotes. A figure that is kept (records kind=figure) goes by its name alone, never described", required=True, max_length=2000),
            "shape": ArgSpec("str", "its shape", default="square", choices=tuple(SHAPES)),
            "size": ArgSpec("str", "small takes half a minute, large two minutes", default="medium", choices=tuple(SIZES)),
            "name": ArgSpec("str", "a short name for the file", max_length=60),
            "like": ArgSpec("str", "when the user wants a picture of before with something changed (\"now make it night\"): its file name, or last. Its shape, size and figures stay much the same; say all of it again in words, with only that changed", max_length=100),
            "portrait": ArgSpec("str", "the name of a trained portrait (`sakura portrait list`), only when the user asks for a picture of that person by name", max_length=40),
            "number": ArgSpec("int", "the number of an earlier picture, to draw nearly the same one again with other words", min_value=0, max_value=2**31 - 1),
        },
        risk=frozenset({"modify"}),
        permission="write one new picture into Pictures/Sakura",
        idempotency="makes another picture each time",
        rollback="sakura undo",
        preview_fn=_effect,
        run_fn=_make,
        verify_fn=_seen,
        answer_fn=lambda ctx, args, output: f"The picture is there: {Path(output['file']).name} in Pictures/Sakura, {size(output['bytes'])}.",
        timeout_s=MOST_SECONDS + 90,
        phrases=("make me a picture", "draw a picture", "paint me", "generate an image", "create an image", "an illustration of", "make a drawing", "a logo for", "a wallpaper with"),
        on_shelf=True,
    )
