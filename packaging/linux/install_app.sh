#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC="$ROOT/dist/CTX Memory"
APP_ROOT="$HOME/.local/share/ctx-memory"
APP_DIR="$APP_ROOT/app"
EXEC="$APP_DIR/CTX Memory"
ENTRY_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"

if [[ ! -x "$SRC/CTX Memory" ]]; then
  echo "The desktop app has not been built. Run this first:" >&2
  echo "  cd \"$ROOT\" && .venv/bin/python packaging/build_app.py" >&2
  exit 1
fi

rm -rf "$APP_DIR"
mkdir -p "$APP_DIR" "$ENTRY_DIR" "$ICON_DIR"
cp -a "$SRC/." "$APP_DIR/"
cp "$ROOT/src/ctx_memory/static/favicon.svg" "$ICON_DIR/ctx-memory.svg"

sed -e "s|^Exec=.*|Exec=\"$EXEC\"|" -e "s|^Icon=.*|Icon=ctx-memory|" \
  "$ROOT/packaging/linux/ctx-memory.desktop" > "$ENTRY_DIR/ctx-memory.desktop"
chmod +x "$ENTRY_DIR/ctx-memory.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$ENTRY_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "Installed standalone CTX Memory at: $APP_DIR"
echo "Open CTX Memory from your application menu."
echo "The project folder is no longer needed to run it."
