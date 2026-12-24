#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APP="$ROOT/.venv/bin/ctx-app"
ENTRY_DIR="$HOME/.local/share/applications"

if [[ ! -x "$APP" ]]; then
  echo "ctx-app was not found. Run this first:" >&2
  echo "  cd \"$ROOT\" && .venv/bin/python -m pip install -e ." >&2
  exit 1
fi

mkdir -p "$ENTRY_DIR"
sed "s|^Exec=.*|Exec=\"$APP\"|" "$ROOT/packaging/linux/ctx-memory.desktop" > "$ENTRY_DIR/ctx-memory.desktop"
chmod +x "$ENTRY_DIR/ctx-memory.desktop"
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$ENTRY_DIR" >/dev/null 2>&1 || true
fi
echo "Installed CTX Memory in the application menu."
echo "Open it from your app menu, or run: $APP"
