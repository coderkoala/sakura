#!/usr/bin/env bash
# Install Sakura for the current user from this checkout (no network download, no root).
# Idempotent: links the canonical `sakura` executable, installs Bash integration, and
# prints the line to add to your shell config. It never edits ~/dotfiles or shell rc
# files automatically.
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
BIN_DIR="${SAKURA_INSTALL_DIR:-$HOME/.local/bin}"
CONFIG_DIR="${SAKURA_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/sakura}"
DRY_RUN=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        -h|--help)
            sed -n '2,7p' "$0"
            exit 0
            ;;
        *)
            printf 'unknown option: %s\n' "$arg" >&2
            exit 2
            ;;
    esac
done

if ! command -v python3 >/dev/null 2>&1; then
    printf 'error: python3 is required (>= 3.11)\n' >&2
    exit 1
fi
if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    printf 'error: Python >= 3.11 is required\n' >&2
    exit 1
fi

if [ "$DRY_RUN" = 1 ]; then
    printf 'Would link %s -> %s/sakura\n' "$ROOT/bin/sakura" "$BIN_DIR"
    printf 'Would install shell integration to %s/sakura.bash\n' "$CONFIG_DIR"
    exit 0
fi

mkdir -p "$BIN_DIR" "$CONFIG_DIR"
TARGET="$BIN_DIR/sakura"
if [ -e "$TARGET" ] && [ ! -L "$TARGET" ]; then
    # Preserve a pre-existing non-symlink file rather than overwriting it.
    mv "$TARGET" "$TARGET.bak-$(date +%Y%m%d%H%M%S)"
fi
ln -sfn "$ROOT/bin/sakura" "$TARGET"
install -m 0644 "$ROOT/shell/sakura.bash" "$CONFIG_DIR/sakura.bash"

if ! "$TARGET" --version >/dev/null 2>&1; then
    printf 'error: installed sakura executable failed its version check\n' >&2
    exit 1
fi

printf 'Sakura installed: %s\n' "$TARGET"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) printf 'Note: add %s to PATH.\n' "$BIN_DIR" ;;
esac
printf 'Add this line to your Bash config (for example ~/.bashrc or a sourced file):\n'
printf '  source %s/sakura.bash\n' "$CONFIG_DIR"
printf 'Optional model servers: configure config.toml via "sakura config init" (defaults use local loopback llama.cpp/OpenAI-compatible endpoints).\n'
printf 'So that reminders and alarms come by themselves: sakura jobs on\nTo talk with Sakura instead of typing (900 MB to download): bash scripts/install-voice.sh\n'
