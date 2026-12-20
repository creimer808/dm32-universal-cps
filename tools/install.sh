#!/bin/sh
# Install DM32-CPS shortcuts for the current user (no root required).
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$BIN" "$APPS" "$ICONS"

cat > "$BIN/dm32cps" <<WRAP
#!/bin/sh
exec /usr/bin/python3 "$ROOT/tools/dm32-cps" "\$@"
WRAP
chmod +x "$BIN/dm32cps"

cat > "$BIN/dm32cps-cli" <<WRAP
#!/bin/sh
PYTHONPATH="$ROOT\${PYTHONPATH:+:\$PYTHONPATH}" exec /usr/bin/python3 -m dm32cps.cli "\$@"
WRAP
chmod +x "$BIN/dm32cps-cli"

install -m 644 "$ROOT/assets/dm32-cps.svg" "$ICONS/dm32-cps.svg"
sed "s#/home/creimer/Projects/dm32-cps#$ROOT#g" "$ROOT/tools/dm32-cps.desktop" > "$APPS/dm32-cps.desktop"
chmod 644 "$APPS/dm32-cps.desktop"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS" >/dev/null 2>&1 || true
fi
echo "Installed:"
echo "  $BIN/dm32cps       (GUI launcher)"
echo "  $BIN/dm32cps-cli   (CLI: info/read/write/backup/show/verify)"
echo "  $APPS/dm32-cps.desktop"
echo "Ensure ~/.local/bin is in your PATH, or launch DM32-CPS from the app launcher."
