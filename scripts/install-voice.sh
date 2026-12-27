#!/usr/bin/env bash
# What Sakura needs to hear and to speak, once per computer, for this user only: about 900 MB to download, 1.2 GB on the disk.
# After this nothing leaves the computer. Run it again to repair, or after an update. Nothing listens until `sakura talk` or `sakura listen on`.
#   sherpa-onnx (Apache-2.0)   the program, in an environment of its own
#   Silero VAD (MIT)           tells speech from silence
#   Parakeet TDT 0.6B (CC-BY-4.0, NVIDIA)   speech to text
#   Kokoro 82M (Apache-2.0)    the English voices
#   Piper google (CC-BY-SA-4.0)   the Nepali voice
set -euo pipefail

home=${SAKURA_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/sakura}/voice
from=https://github.com/k2-fsa/sherpa-onnx/releases/download

fetch() { # address, target, sha256
  if [ -f "$2" ] && echo "$3  $2" | sha256sum --check --status; then return 0; fi
  echo "Downloading ${1##*/}"
  [ -t 2 ] && seen=--progress-bar || seen=--silent
  curl --fail "$seen" --show-error --location --proto '=https' --retry 5 --retry-delay 2 --continue-at - --output "$2.part" "$1" || true
  echo "$3  $2.part" | sha256sum --check --status || { rm -f "$2.part"; echo "error: $1 is not the file that was expected, or it did not come whole. Run this again" >&2; exit 1; }
  mv "$2.part" "$2"
}

unpack() { # address, folder, sha256: the folder is there only when everything is in it
  if [ "$(cat "$home/$2/.sha256" 2>/dev/null)" = "$3" ]; then return 0; fi
  fetch "$1" "$home/$2.tar.bz2" "$3"
  rm -rf "$home/$2.new"
  mkdir "$home/$2.new"
  tar --extract --bzip2 --strip-components=1 --no-same-owner --exclude=test_wavs --file "$home/$2.tar.bz2" --directory "$home/$2.new"
  echo "$3" > "$home/$2.new/.sha256"
  rm -rf "${home:?}/$2"
  mv "$home/$2.new" "$home/$2"
  rm "$home/$2.tar.bz2"
}

missing=()
for tool in curl uv bwrap tar bzip2; do command -v "$tool" >/dev/null || missing+=("$tool"); done
if [ ${#missing[@]} -gt 0 ]; then
  echo "error: missing: ${missing[*]}" >&2
  echo "curl, tar, bzip2 and bwrap (the package is called bubblewrap) come from your distribution. uv: https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi
mkdir -p "$home"
chmod 700 "$home"
fetch "$from/asr-models/silero_vad.onnx" "$home/silero_vad.onnx" 9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6
unpack "$from/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-ultra-int8.tar.bz2" ears daf0c8a415d98707b4d0815387d9fce02449725710f7447062578a5dd823d50b
unpack "$from/tts-models/kokoro-en-v0_19.tar.bz2" voice-en 912804855a04745fa77a30be545b3f9a5d15c4d66db00b88cbcd4921df605ac7
unpack "$from/tts-models/vits-piper-ne_NP-google-medium.tar.bz2" voice-ne 73c1e093451867779ec2b55cc3666de2db058019a2e7760e8c8f294a42caca2a
[ -x "$home/env/bin/python" ] || uv venv --quiet --python /usr/bin/python3 "$home/env"
uv pip sync --quiet --python "$home/env/bin/python" --require-hashes --only-binary :all: "$(dirname "$0")/voice-requirements.txt"
echo "Done. To talk: sakura talk"
