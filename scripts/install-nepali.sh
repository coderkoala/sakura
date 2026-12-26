#!/usr/bin/env bash
# Nepali text recognition (tesseract) and speech recognition (whisper.cpp), once per computer, for this user only.
# Allowed by the owner on 27 December 2026. After this nothing leaves the computer. Run it again to repair.
set -euo pipefail

data=${SAKURA_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/sakura}
tess=$data/tessdata
whisper=$data/whisper
tag=v1.9.6
commit=96ec4d9823e9d0211944172da35f9f29134af990
model=ggml-large-v3-q5_0.bin
model_sum=d75795ecff3f83b5faa89d1900604ad8c780abd5739fae406de19f23ecd98ad1
# nepalgetonline/ngo-nepali-asr-v3, Apache-2.0: the general model gets most Nepali words wrong.
own=nepali-asr-v3-q4_k.bin
own_sum=c22e30e295d66c8270978a1eb20a9e5938845eae32bc8cdbb8b670130e314895
own_from=https://huggingface.co/nepalgetonline/ngo-nepali-asr-v3/resolve/d3cf2a1409b50e349a4f9e408fc5d768da2993c2/ggml/ngo-nepali-asr-v3-q4_k.bin
nep_sum=280ba9450b4f21afbf5985e0de87857b75a972577c50ef0603c141ddde4f1cb8

fetch() { # address, target, sha256
  if [ -f "$2" ] && echo "$3  $2" | sha256sum --check --status; then return 0; fi
  curl --fail --silent --show-error --location --proto '=https' --output "$2.part" "$1"
  echo "$3  $2.part" | sha256sum --check --status || { rm -f "$2.part"; echo "error: $1 is not the file that was expected" >&2; exit 1; }
  mv "$2.part" "$2"
}

for tool in curl git cmake g++ tesseract ffmpeg; do
  command -v "$tool" >/dev/null || { echo "error: $tool is missing: sudo apt install curl git cmake g++ tesseract-ocr ffmpeg" >&2; exit 1; }
done
mkdir -p "$tess" "$whisper"

echo "Text recognition ..."
fetch https://github.com/tesseract-ocr/tessdata_fast/raw/main/nep.traineddata "$tess/nep.traineddata" "$nep_sum"

# tesseract looks in one folder only, so English is linked in next to it.
system=$(tesseract --list-langs 2>/dev/null | sed -n '1s/.*"\(.*\)".*/\1/p')
[ -f "$system/eng.traineddata" ] || { echo "error: English is missing: sudo apt install tesseract-ocr-eng" >&2; exit 1; }
ln -sfn "$system/eng.traineddata" "$tess/eng.traineddata"

if [ "${1:-}" != "--text-only" ]; then
  echo "Speech recognition: two models, 2 GB ..."
  fetch "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/$model" "$whisper/$model" "$model_sum"
  fetch "$own_from" "$whisper/$own" "$own_sum"
  if [ ! -x "$whisper/whisper-cli" ]; then
    echo "Speech recognition: program ..."
    build=$(mktemp -d)
    trap 'rm -rf "$build"' EXIT
    git clone --quiet --depth 1 --branch "$tag" https://github.com/ggml-org/whisper.cpp "$build/src"
    [ "$(git -C "$build/src" rev-parse HEAD)" = "$commit" ] || { echo "error: whisper.cpp $tag is not the commit that was expected" >&2; exit 1; }
    # On the processor: the graphics memory belongs to the language model.
    cmake -S "$build/src" -B "$build/out" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF >/dev/null
    cmake --build "$build/out" --target whisper-cli --parallel "$(nproc)" >/dev/null
    install -m 0755 "$build/out/bin/whisper-cli" "$whisper/whisper-cli"
  fi
fi
echo "Done. $([ "${1:-}" = "--text-only" ] && echo "Text is" || echo "Text and speech are") recognised in Nepali on this computer now."
