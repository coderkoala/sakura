#!/usr/bin/env bash
# The program that finds faces in photos (OpenCV with two small models), once per computer, for this user only.
# Allowed by the owner on 27 December 2026. After this nothing leaves the computer. Run it again to repair.
set -euo pipefail

home=${SAKURA_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/sakura}/faces
zoo=https://github.com/opencv/opencv_zoo/raw/48b10fa505aeb51fbd127fc60a5c660040e823b7/models

fetch() { # address, target, sha256
  if [ -f "$2" ] && echo "$3  $2" | sha256sum --check --status; then return 0; fi
  curl --fail --silent --show-error --location --proto '=https' --output "$2.part" "$1"
  echo "$3  $2.part" | sha256sum --check --status || { rm -f "$2.part"; echo "error: $1 is not the file that was expected" >&2; exit 1; }
  mv "$2.part" "$2"
}

for tool in curl uv bwrap; do command -v "$tool" >/dev/null || { echo "error: $tool is missing" >&2; exit 1; }; done
mkdir -p "$home"
chmod 700 "$home"
fetch "$zoo/face_detection_yunet/face_detection_yunet_2023mar.onnx" "$home/face_detection_yunet_2023mar.onnx" 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
fetch "$zoo/face_recognition_sface/face_recognition_sface_2021dec.onnx" "$home/face_recognition_sface_2021dec.onnx" 0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79
[ -x "$home/env/bin/python" ] || uv venv --quiet --python /usr/bin/python3 "$home/env"
uv pip sync --quiet --python "$home/env/bin/python" --require-hashes --only-binary :all: "$(dirname "$0")/faces-requirements.txt"
echo "Done. To start: sakura faces look"
