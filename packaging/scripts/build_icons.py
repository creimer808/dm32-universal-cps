#!/usr/bin/env python3
"""Render the DM32-CPS SVG icon into PNG, ICO, iconset and (on macOS) ICNS.

Requires only PySide6 (already a project dependency).  No Pillow or other
image library is needed: the Windows ICO container is written directly with
``struct`` around PNG frames produced by Qt.

Usage:
    python3 packaging/scripts/build_icons.py --output-dir build/icons
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SVG = REPO_ROOT / "assets" / "dm32-cps.svg"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "build" / "icons"

ICO_SIZES = (16, 32, 48, 64, 128, 256)

# Standard macOS .iconset contents: filename -> pixel size.
ICONSET_FILES = {
    "icon_16x16.png": 16,
    "icon_16x16@2x.png": 32,
    "icon_32x32.png": 32,
    "icon_32x32@2x.png": 64,
    "icon_128x128.png": 128,
    "icon_128x128@2x.png": 256,
    "icon_256x256.png": 256,
    "icon_256x256@2x.png": 512,
    "icon_512x512.png": 512,
    "icon_512x512@2x.png": 1024,
}


def _import_qt():
    # Headless rendering: never require a display server.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
        from PySide6.QtGui import QGuiApplication, QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer
    except ImportError as exc:  # pragma: no cover - environment problem
        raise SystemExit(f"error: PySide6 (with QtSvg) is required: {exc}") from exc
    return QByteArray, QBuffer, QIODevice, Qt, QGuiApplication, QImage, QPainter, QSvgRenderer


def render_png(renderer, size: int, Qt, QImage, QPainter, QByteArray, QBuffer, QIODevice) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        renderer.render(painter)
    finally:
        painter.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def write_ico(path: Path, frames: dict[int, bytes]) -> None:
    """Write a multi-size Windows ICO embedding PNG-compressed frames."""
    sizes = sorted(frames)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = bytearray()
    payload = bytearray()
    for size in sizes:
        data = frames[size]
        width = 0 if size >= 256 else size
        height = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII",
            width,
            height,
            0,   # color palette count (0 = no palette)
            0,   # reserved
            1,   # color planes
            32,  # bits per pixel
            len(data),
            offset,
        )
        payload += data
        offset += len(data)
    path.write_bytes(header + bytes(entries) + bytes(payload))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--svg", type=Path, default=DEFAULT_SVG,
                        help=f"source SVG icon (default: {DEFAULT_SVG})")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR,
                        help=f"directory for generated icons (default: {DEFAULT_OUTPUT_DIR})")
    args = parser.parse_args(argv)

    svg_path = args.svg.resolve()
    out_dir = args.output_dir.resolve()
    if not svg_path.is_file():
        print(f"error: SVG not found: {svg_path}", file=sys.stderr)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)

    (QByteArray, QBuffer, QIODevice, Qt, QGuiApplication, QImage,
     QPainter, QSvgRenderer) = _import_qt()

    app = QGuiApplication.instance() or QGuiApplication(["build_icons"])
    del app  # keep reference alive for the process lifetime

    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        print(f"error: failed to load SVG: {svg_path}", file=sys.stderr)
        return 1

    def png_for(size: int) -> bytes:
        return render_png(renderer, size, Qt, QImage, QPainter, QByteArray, QBuffer, QIODevice)

    # 512x512 master PNG.
    (out_dir / "dm32-cps.png").write_bytes(png_for(512))

    # Multi-size Windows ICO with embedded PNG frames.
    ico_frames = {size: png_for(size) for size in ICO_SIZES}
    write_ico(out_dir / "dm32-cps.ico", ico_frames)

    # macOS .iconset directory.
    iconset_dir = out_dir / "dm32-cps.iconset"
    if iconset_dir.exists():
        shutil.rmtree(iconset_dir)
    iconset_dir.mkdir(parents=True)
    rendered: dict[int, bytes] = {}
    for name, size in ICONSET_FILES.items():
        if size not in rendered:
            rendered[size] = png_for(size)
        (iconset_dir / name).write_bytes(rendered[size])

    icns_path = out_dir / "dm32-cps.icns"
    if sys.platform == "darwin" and shutil.which("iconutil"):
        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset_dir), "-o", str(icns_path)],
            check=True,
        )
        print(f"generated {icns_path}")
    elif icns_path.exists():
        # Stale ICNS from a previous run would no longer match the iconset.
        icns_path.unlink()

    print(f"generated icons in {out_dir}")
    for name in ("dm32-cps.png", "dm32-cps.ico"):
        f = out_dir / name
        print(f"  {f.name}: {f.stat().st_size} bytes")
    print(f"  dm32-cps.iconset/: {len(ICONSET_FILES)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
