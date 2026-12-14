#!/usr/bin/env bash
# Remove BlackBook desktop integration only.
#
# It never touches the knowledge database, user documents, caches or config.
set -euo pipefail

MODE="user"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --system) MODE="system"; shift ;;
        --user) MODE="user"; shift ;;
        -h|--help) sed -n '2,5p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

if [[ "$MODE" == "system" ]]; then
    DATA_HOME="/usr/share"
    if [[ "$(id -u)" -ne 0 ]]; then
        echo "system uninstall needs root: sudo scripts/uninstall-desktop.sh --system" >&2
        exit 1
    fi
fi

APPLICATIONS="$DATA_HOME/applications"
ICONS="$DATA_HOME/icons/hicolor"
rm -f "$APPLICATIONS/blackbook.desktop"
for size in 16 24 32 48 64 128 256 512; do
    rm -f "$ICONS/${size}x${size}/apps/blackbook.png"
done
rm -f "$ICONS/scalable/apps/blackbook.svg"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t "$ICONS" >/dev/null 2>&1 || true
fi

echo "removed BlackBook desktop entry and icons from $DATA_HOME"
echo "left untouched: database, documents, caches, configuration"
