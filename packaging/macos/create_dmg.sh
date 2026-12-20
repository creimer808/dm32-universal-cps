#!/usr/bin/env bash
# Build a macOS DMG from the PyInstaller bundle.
#
# Usage: bash packaging/macos/create_dmg.sh <version> [arch]
#   version  e.g. 1.0.0
#   arch     defaults to the current machine architecture (uname -m)
#
# Output: dist/dm32-cps-<version>-macos-<arch>.dmg
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: bash packaging/macos/create_dmg.sh <version> [arch]" >&2
  exit 1
fi

VERSION="$1"
ARCH="${2:-$(uname -m)}"

case "$ARCH" in
  amd64) ARCH="x86_64" ;;
  aarch64|arm64) ARCH="arm64" ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
APP_PATH="$ROOT_DIR/dist/DM32-CPS.app"
OUT_DIR="$ROOT_DIR/dist"
OUTPUT="$OUT_DIR/dm32-cps-${VERSION}-macos-${ARCH}.dmg"
VOLUME_NAME="DM32-CPS ${VERSION}"

if [[ ! -d "$APP_PATH" ]]; then
  echo "error: app bundle not found: $APP_PATH" >&2
  echo "Build it first with: pyinstaller --noconfirm --clean packaging/pyinstaller/dm32-cps.spec" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
rm -f "$OUTPUT"

if command -v create-dmg >/dev/null 2>&1; then
  echo "Creating DMG with create-dmg: $OUTPUT"
  ICON_ARGS=()
  if [[ -f "$ROOT_DIR/build/icons/dm32-cps.icns" ]]; then
    ICON_ARGS=(--volicon "$ROOT_DIR/build/icons/dm32-cps.icns")
  fi
  create-dmg \
    "${ICON_ARGS[@]}" \
    --volname "$VOLUME_NAME" \
    --window-pos 200 120 \
    --window-size 600 360 \
    --icon-size 96 \
    --icon "DM32-CPS.app" 150 170 \
    --hide-extension "DM32-CPS.app" \
    --app-drop-link 450 170 \
    "$OUTPUT" \
    "$APP_PATH"
else
  echo "create-dmg not found; falling back to hdiutil"
  STAGING="$(mktemp -d "${TMPDIR:-/tmp}/dm32cps-dmg.XXXXXX")"
  cleanup() { rm -rf "$STAGING"; }
  trap cleanup EXIT
  cp -R "$APP_PATH" "$STAGING/DM32-CPS.app"
  ln -s /Applications "$STAGING/Applications"
  hdiutil create \
    -volname "$VOLUME_NAME" \
    -srcfolder "$STAGING" \
    -ov \
    -format UDZO \
    "$OUTPUT"
fi

if [[ ! -f "$OUTPUT" ]]; then
  echo "error: DMG was not created: $OUTPUT" >&2
  exit 1
fi

echo "Created $OUTPUT"
