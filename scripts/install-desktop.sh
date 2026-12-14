#!/usr/bin/env bash
# Install the BlackBook desktop entry and official-logo icons.
#
#   scripts/install-desktop.sh                 # user-level (~/.local/share)
#   scripts/install-desktop.sh --system        # system-wide (/usr/share, root)
#   scripts/install-desktop.sh --exec /path/to/blackbook
#
# It never creates a GUI dependency: the entry opens a terminal running
# `blackbook launcher`. Headless installs simply do not run this script.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
MODE="user"
EXEC_PATH=""
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"

usage() {
    sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --system) MODE="system"; shift ;;
        --user) MODE="user"; shift ;;
        --exec) EXEC_PATH="${2:?--exec needs a path}"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

if [[ "$MODE" == "system" ]]; then
    DATA_HOME="/usr/share"
    if [[ "$(id -u)" -ne 0 ]]; then
        echo "system install needs root: sudo scripts/install-desktop.sh --system" >&2
        exit 1
    fi
fi

if [[ -z "$EXEC_PATH" ]]; then
    if command -v blackbook >/dev/null 2>&1; then
        EXEC_PATH="$(command -v blackbook)"
    elif [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/blackbook" ]]; then
        EXEC_PATH="$VIRTUAL_ENV/bin/blackbook"
    elif [[ -x "$REPO_ROOT/.venv/bin/blackbook" ]]; then
        EXEC_PATH="$REPO_ROOT/.venv/bin/blackbook"
    else
        echo "could not find the blackbook executable; pass --exec /path/to/blackbook" >&2
        exit 1
    fi
fi
if [[ ! -x "$EXEC_PATH" ]]; then
    echo "not executable: $EXEC_PATH" >&2
    exit 1
fi
EXEC_PATH="$(cd -- "$(dirname -- "$EXEC_PATH")" && pwd)/$(basename -- "$EXEC_PATH")"

ICON_SRC="$REPO_ROOT/assets/icons"
if [[ ! -f "$ICON_SRC/blackbook-256.png" ]]; then
    echo "icons missing; run: python scripts/generate-icons.py" >&2
    exit 1
fi

APPLICATIONS="$DATA_HOME/applications"
ICONS="$DATA_HOME/icons/hicolor"
mkdir -p "$APPLICATIONS"
install -m 0644 "$REPO_ROOT/packaging/linux/blackbook.desktop" \
    "$APPLICATIONS/blackbook.desktop"
sed -i "s|^Exec=.*|Exec=\"$EXEC_PATH\" launcher|" "$APPLICATIONS/blackbook.desktop"

for size in 16 24 32 48 64 128 256 512; do
    target="$ICONS/${size}x${size}/apps"
    mkdir -p "$target"
    install -m 0644 "$ICON_SRC/blackbook-$size.png" "$target/blackbook.png"
done
mkdir -p "$ICONS/scalable/apps"
install -m 0644 "$ICON_SRC/blackbook.svg" "$ICONS/scalable/apps/blackbook.svg"

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$APPLICATIONS/blackbook.desktop"
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "installed: $APPLICATIONS/blackbook.desktop"
echo "executable: $EXEC_PATH"
echo "icons: $ICONS"
if [[ "$MODE" == "system" ]]; then
    echo "uninstall: $SCRIPT_DIR/uninstall-desktop.sh --system"
else
    echo "uninstall: $SCRIPT_DIR/uninstall-desktop.sh"
fi
