"""A photo with the camera of this computer. Nothing here films or watches: one picture, when somebody asks for it."""

from datetime import datetime
from pathlib import Path

from sakura import kit


def _camera() -> str:
    """The first device that gives pictures. A camera has a second one, which only describes them."""
    for folder in sorted(kit.find("/sys/class/video4linux/video*"), key=lambda each: int("".join(filter(str.isdigit, Path(each).name)) or 0)):
        if kit.read(f"{folder}/index").strip() == "0":
            return f"/dev/{Path(folder).name}"
    raise kit.Fail("no camera was found on this computer")


@kit.capability(
    "camera.photo",
    "Take one photo with the webcam and keep it on this computer",
    says=[("take a photo", {}), ("take a picture of me", {}), ("take a photo of me", {}), ("take a photo with the webcam", {}), ("take a picture with the webcam", {}), ("take a picture with the camera", {}), ("take a photo with the camera", {}), ("take a selfie", {})],
    risk="modify",
    undo="Delete the photo; the answer says where it is",
    needs={"ffmpeg": "ffmpeg", "mkdir": "coreutils"},
)
def photo(ctx):
    folder = Path.home() / "Pictures" / "Camera"
    camera = _camera()
    kit.run(ctx, "mkdir", "-p", folder)
    name = f"Sakura {datetime.now():%Y-%m-%d %H-%M-%S}"
    file = next(each for number in range(1, 100) if not (each := folder / f"{name}{f' {number}' if number > 1 else ''}.jpg").exists())
    # The first pictures of a camera are dark: it is still finding the light.
    kit.run(ctx, "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-f", "v4l2", "-i", camera, "-vf", "select=gte(n\\,20)", "-frames:v", "1", "-update", "1", "-q:v", "2", file, timeout_s=20)
    return {"file": str(file)}


@photo.preview
def _(ctx):
    return "take one photo with the webcam and keep it in Pictures/Camera"


@photo.check
def _(ctx, output):
    file = Path(output["file"])
    whole = file.is_file() and file.read_bytes()[:2] == b"\xff\xd8"
    return whole, f"{file} is {'there' if whole else 'missing'}"
