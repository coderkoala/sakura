"""Works on photos and trained files in the trainer's own environment, in a sandbox without a network. See `portrait.py`.

portrait_worker.py photos IN OUT      upright, at most 1024 pixels, as PNG without any data about the camera or the place; says what it thinks of each
portrait_worker.py convert IN OUT     a trained file with the names and shapes that the drawing program reads
"""

import json
import re
import sys
from pathlib import Path

KINDS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
LARGEST, SMALL, TOO_SMALL, BLURRED, ALIKE = 1024, 640, 384, 45.0, 5


def photos(source: Path, target: Path) -> list[dict]:
    import numpy
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 150_000_000
    out, seen = [], []
    for path in sorted(each for each in source.iterdir() if each.is_file()):
        found: dict = {"name": path.name, "kept": "", "about": []}
        out.append(found)
        if path.suffix.lower() not in KINDS:
            found["about"].append("not a picture I can read" + (": save it as JPEG" if path.suffix.lower() in (".heic", ".heif", ".avif") else ""))
            continue
        try:
            with Image.open(path) as opened:
                picture = ImageOps.exif_transpose(opened).convert("RGB")
        except Exception as exc:  # broken files come in every sort
            found["about"].append(f"cannot be opened: {type(exc).__name__}")
            continue
        found["size"] = list(picture.size)
        if min(picture.size) < TOO_SMALL:
            found["about"].append("too small")
            continue
        if min(picture.size) < SMALL:
            found["about"].append("small")
        picture.thumbnail((LARGEST, LARGEST), Image.Resampling.LANCZOS)
        grey = picture.convert("L")
        grey.thumbnail((512, 512))
        field = numpy.asarray(grey, dtype=numpy.float32)
        edges = field[1:-1, :-2] + field[1:-1, 2:] + field[:-2, 1:-1] + field[2:, 1:-1] - 4 * field[1:-1, 1:-1]
        found["sharp"] = round(float(edges.var()), 1)
        if found["sharp"] < BLURRED:
            found["about"].append("blurred")
        light = float(field.mean())
        if not 35 < light < 225:
            found["about"].append("very dark" if light <= 35 else "very bright")
        tiny = numpy.asarray(picture.convert("L").resize((9, 8)), dtype=numpy.int16)
        print_ = (tiny[:, 1:] > tiny[:, :-1]).flatten()
        if twin := next((name for name, other in seen if int((print_ != other).sum()) <= ALIKE), ""):
            found["about"].append(f"nearly the same as {twin}")
            continue
        seen.append((path.name, print_))
        found["kept"] = f"{len(seen):03}.png"
        clean = Image.new("RGB", picture.size)
        clean.paste(picture)
        clean.save(target / found["kept"])
    return out


def names(old: str) -> str:
    """lora_unet_layers_3_attention_to_out_0.alpha -> diffusion_model.layers.3.attention.out.alpha"""
    match = re.fullmatch(r"lora_unet_layers_(\d+)_(attention|feed_forward)_(to_out_0|out|qkv|to_[qkv]|w\d)\.(.+)", old)
    if not match:
        return ""
    return f"diffusion_model.layers.{match[1]}.{match[2]}.{'out' if match[3] == 'to_out_0' else match[3]}.{match[4]}"


def convert(source: Path, target: Path) -> dict:
    import torch
    from safetensors.torch import load_file, save_file

    old = load_file(str(source))
    new = {name: value for each, value in old.items() if (name := names(each))}
    left = len(old) - len(new)
    for each in [name for name in new if name.endswith(".attention.to_q.lora_up.weight")]:
        stem = each.removesuffix("to_q.lora_up.weight")
        down, up, alpha = ([new.pop(f"{stem}to_{part}.{what}") for part in "qkv"] for what in ("lora_down.weight", "lora_up.weight", "alpha"))
        # The drawing program has the three as one: the same product, three times as wide.
        new[f"{stem}qkv.lora_down.weight"] = torch.cat(down, dim=0)
        new[f"{stem}qkv.lora_up.weight"] = torch.block_diag(*up)
        new[f"{stem}qkv.alpha"] = alpha[0] * 3
    save_file({name: value.contiguous().clone() for name, value in new.items()}, str(target))
    return {"parts": len(new), "unknown": left}


if __name__ == "__main__":
    what, start, end = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    print(json.dumps({"photos": photos, "convert": convert}[what](start, end)))
