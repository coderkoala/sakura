#!/usr/bin/env bash
# What Sakura needs to make pictures, once per computer, for this user only: 6.6 GB to download and on the disk.
# After this nothing leaves the computer. Run it again to go on after the connection broke off, or to repair.
#   stable-diffusion.cpp (MIT)      the program, for graphics chips with Vulkan
#   Z-Image-Turbo (Apache-2.0)      draws; and its VAE
#   Qwen3 4B (Apache-2.0)           reads the words for it
set -euo pipefail

home=${SAKURA_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/sakura}/paint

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
for tool in curl bwrap python3 sha256sum; do command -v "$tool" >/dev/null || missing+=("$tool"); done
if [ ${#missing[@]} -gt 0 ]; then
  echo "error: missing: ${missing[*]} (bwrap is in the package bubblewrap)" >&2
  exit 1
fi
[ "$(uname -m)" = x86_64 ] || { echo "error: the program is only offered for x86_64" >&2; exit 1; }
mkdir -p "$home"
chmod 700 "$home"
engine=62a5d3f3913ec80cda499c2d2bd52e6d2e49eff6aa021dfbb2a5aa2bb8193d61
if [ "$(cat "$home/engine/.sha256" 2>/dev/null)" != "$engine" ]; then
  fetch https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1352-400a530/sd-master-400a530-bin-Linux-Ubuntu-24.04-x86_64-vulkan.zip "$home/engine.zip" "$engine"
  rm -rf "$home/engine.new"
  python3 -I -m zipfile -e "$home/engine.zip" "$home/engine.new"
  chmod +x "$home/engine.new/sd-cli"
  echo "$engine" > "$home/engine.new/.sha256"
  rm -rf "${home:?}/engine"
  mv "$home/engine.new" "$home/engine"
  rm "$home/engine.zip"
fi
from=https://huggingface.co
fetch "$from/Tongyi-MAI/Z-Image-Turbo/resolve/f332072aa78be7aecdf3ee76d5c247082da564a6/vae/diffusion_pytorch_model.safetensors" "$home/vae.safetensors" f5b59a26851551b67ae1fe58d32e76486e1e812def4696a4bea97f16604d40a3
fetch "$from/unsloth/Qwen3-4B-GGUF/resolve/22c9fc8a8c7700b76a1789366280a6a5a1ad1120/Qwen3-4B-Q4_K_M.gguf" "$home/words.gguf" f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a
fetch "$from/leejet/Z-Image-Turbo-GGUF/resolve/c61c0e422dc8b541b7548cf33a4ef8302b0f8085/z_image_turbo-Q4_K.gguf" "$home/draws.gguf" 14b375ab4f226bc5378f68f37e899ef3c2242b8541e61e2bc1aff40976086fbd
echo 'Done. To try it: sakura paint "a wooden tea house on a green hill, watercolour"'
