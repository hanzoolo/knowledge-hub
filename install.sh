#!/usr/bin/env bash
# Put `kh` and `khreader` on your PATH and add the reader to the app launcher. No sudo.
#   ./install.sh [--dry-run]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
dry=0; [ "${1:-}" = "--dry-run" ] && dry=1
run() { if [ "$dry" = 1 ]; then echo "would: $*"; else "$@"; fi; }
for p in python-gobject gtk4 python-beautifulsoup4 poppler; do
  pacman -Qq "$p" >/dev/null 2>&1 || echo "Missing: $p  (sudo pacman -S --needed $p)"
done
run mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
run ln -sfn "$here/kh" "$HOME/.local/bin/kh"
run ln -sfn "$here/reader/khreader" "$HOME/.local/bin/khreader"
run cp "$here/reader/dev.knowledgehub.Reader.desktop" "$HOME/.local/share/applications/"
echo "Done. Packs are read from \$KH_PACKS (default ~/Obsidian/ObsidianMain/knowledge-hub/packs)."
echo "Research runs (kh new …) need the AI bridge from https://github.com/hanzoolo/uyanixus"
