#!/usr/bin/env bash
# What it takes to train a portrait on your own photos (`sakura portrait`), once per computer, for this user only: about 26 GB.
# It needs an NVIDIA card with 8 GB or more. After this nothing leaves the computer. Run it again to go on after the connection broke off.
#   musubi-tuner (Apache-2.0)   the trainer, with PyTorch and what it needs, each package with its checksum
#   Z-Image (Apache-2.0)        the model that is trained on, 12 GB, and the one that reads the words, 7.5 GB
set -euo pipefail

home=${SAKURA_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/sakura}
paint=$home/paint
home=$home/trainer

fetch() { # address, target, sha256
  if [ -f "$2" ] && echo "$3  $2" | sha256sum --check --status; then return 0; fi
  echo "Downloading ${2##*/}"
  [ -t 2 ] && seen=--progress-bar || seen=--silent
  # What came so far stays when the connection breaks off, and the next try goes on from there.
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    curl --fail "$seen" --show-error --location --proto '=https' --connect-timeout 30 --speed-limit 2000 --speed-time 90 --continue-at - --output "$2.part" "$1" && break
    sleep 10
  done
  if ! echo "$3  $2.part" | sha256sum --check --status; then
    echo "error: ${2##*/} did not come whole. Run this again, it goes on from there. If that does not help, delete $2.part first" >&2
    exit 1
  fi
  mv "$2.part" "$2"
}

missing=()
for tool in curl bwrap uv sha256sum tar nvidia-smi; do command -v "$tool" >/dev/null || missing+=("$tool"); done
if [ ${#missing[@]} -gt 0 ]; then
  echo "error: missing: ${missing[*]}" >&2
  exit 1
fi
[ "$(uname -m)" = x86_64 ] || { echo "error: this is only made for x86_64" >&2; exit 1; }
[ -f "$paint/vae.safetensors" ] || { echo "error: first what draws the pictures: bash scripts/install-paint.sh" >&2; exit 1; }
mkdir -p "$home"
chmod 700 "$home"
free=$(df --output=avail -BG "$home" | tail -n 1 | tr -dc 0-9)
if [ ! -f "$home/base.safetensors" ] && [ "$free" -lt 32 ]; then
  echo "error: this needs 32 GB of free space, and there are $free" >&2
  exit 1
fi
commit=f8a1b03794a49239a3539015075f5123d6c07d66
if [ "$(cat "$home/src/.commit" 2>/dev/null)" != "$commit" ]; then
  fetch "https://github.com/kohya-ss/musubi-tuner/archive/$commit.tar.gz" "$home/src.tar.gz" 1bc83c3f1ae5d5eccbcddcbcce3561304bde8f3a76fa6f82569b806c8c14b991
  rm -rf "${home:?}/src.new" "${home:?}/src"
  mkdir "$home/src.new"
  tar -xzf "$home/src.tar.gz" -C "$home/src.new" --strip-components=1 --no-same-owner
  echo "$commit" > "$home/src.new/.commit"
  mv "$home/src.new" "$home/src"
  rm "$home/src.tar.gz"
fi
[ -x "$home/env/bin/python" ] || uv venv --quiet --python 3.12 "$home/env"
echo 'Installing the packages (6 GB)'
uv pip sync --quiet --python "$home/env/bin/python" --require-hashes --only-binary :all: --index-strategy unsafe-best-match "$(dirname "$0")/portrait-requirements.txt"
from=https://huggingface.co
rev=04cc4abb7c5069926f75c9bfde9ef43d49423021
cache=$home/hf/hub/models--Tongyi-MAI--Z-Image
mkdir -p "$cache/refs" "$cache/snapshots/$rev/tokenizer"
printf %s "$rev" > "$cache/refs/main"
while read -r name sum; do
  fetch "$from/Tongyi-MAI/Z-Image/resolve/$rev/tokenizer/$name" "$cache/snapshots/$rev/tokenizer/$name" "$sum"
done <<'END'
merges.txt 8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5
tokenizer.json aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4
tokenizer_config.json d5d09f07b48c3086c508b30d1c9114bd1189145b74e982a265350c923acd8101
vocab.json ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910
END
models=$from/Comfy-Org/z_image/resolve/94d47a468ec820d29a5dc09d4642539d76d49542/split_files
fetch "$models/text_encoders/qwen_3_4b.safetensors" "$home/words.safetensors" 6c671498573ac2f7a5501502ccce8d2b08ea6ca2f661c458e708f36b36edfc5a
fetch "$models/diffusion_models/z_image_bf16.safetensors" "$home/base.safetensors" 996a67d3ff666946b1c25cbc16d1b1918b6cc0ac166309e23fe3b3d830263dee
echo 'Done. Next: sakura portrait new NAME FOLDER-WITH-PHOTOS'
