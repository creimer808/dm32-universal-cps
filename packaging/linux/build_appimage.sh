#!/usr/bin/env bash
# Build a universal Linux AppImage from the PyInstaller dist/dm32-cps/ bundle.
# Usage: bash packaging/linux/build_appimage.sh "<version>"
set -euo pipefail

VERSION="${1:-${VERSION:-}}"
if [[ -z "$VERSION" ]]; then
    echo "usage: $0 <version>" >&2
    exit 1
fi

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

BUNDLE="dist/dm32-cps"
if [[ ! -x "$BUNDLE/dm32-cps" || ! -x "$BUNDLE/dm32cps-cli" ]]; then
    echo "error: expected PyInstaller bundle in $BUNDLE with dm32-cps and dm32cps-cli executables" >&2
    exit 1
fi

APPIMAGETOOL="${APPIMAGETOOL:-appimagetool}"
if ! command -v "$APPIMAGETOOL" >/dev/null 2>&1 && [[ ! -x "$APPIMAGETOOL" ]]; then
    echo "error: appimagetool not found (set APPIMAGETOOL=/path/to/appimagetool)" >&2
    exit 1
fi

APPDIR="build/AppDir"
rm -rf "$APPDIR"
mkdir -p \
    "$APPDIR/usr/lib" \
    "$APPDIR/usr/bin" \
    "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps" \
    "$APPDIR/usr/share/mime/packages" \
    "$APPDIR/usr/lib/udev/rules.d"

cp -a "$BUNDLE" "$APPDIR/usr/lib/dm32-cps"
ln -sfn ../lib/dm32-cps/dm32-cps "$APPDIR/usr/bin/dm32-cps"
ln -sfn ../lib/dm32-cps/dm32cps-cli "$APPDIR/usr/bin/dm32cps-cli"

cp packaging/linux/dm32-cps.desktop "$APPDIR/dm32-cps.desktop"
cp packaging/linux/dm32-cps.desktop "$APPDIR/usr/share/applications/dm32-cps.desktop"
cp assets/dm32-cps.svg "$APPDIR/dm32-cps.svg"
if [[ -f build/icons/dm32-cps.png ]]; then
    cp build/icons/dm32-cps.png "$APPDIR/.DirIcon"
else
    cp assets/dm32-cps.svg "$APPDIR/.DirIcon"
fi
cp assets/dm32-cps.svg "$APPDIR/usr/share/icons/hicolor/scalable/apps/dm32-cps.svg"
cp packaging/linux/dm32-cps.xml "$APPDIR/usr/share/mime/packages/dm32-cps.xml"
cp packaging/linux/99-dm32-cps.rules "$APPDIR/usr/lib/udev/rules.d/99-dm32-cps.rules"

cat > "$APPDIR/AppRun" <<'APPRUN'
#!/bin/sh
set -eu
HERE="$(dirname "$(readlink -f "$0")")"
BUNDLE="$HERE/usr/lib/dm32-cps"

# Invoked via dm32cps-cli symlink or with --cli: run the CLI.
case "$(basename "$0")" in
    *cli*)
        exec "$BUNDLE/dm32cps-cli" "$@"
        ;;
esac

if [ "${1:-}" = "--cli" ]; then
    shift
    exec "$BUNDLE/dm32cps-cli" "$@"
fi

exec "$BUNDLE/dm32-cps" "$@"
APPRUN
chmod +x "$APPDIR/AppRun"

OUTPUT="dist/dm32-cps-${VERSION}-linux-x86_64.AppImage"
ARCH=x86_64 "$APPIMAGETOOL" "$APPDIR" "$OUTPUT"

echo "Built $OUTPUT"
