# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for DM32-CPS (GUI + CLI in one shared onedir bundle).

Invoke from the repository root:
    pyinstaller --noconfirm --clean packaging/pyinstaller/dm32-cps.spec
"""

import os
import re
import sys
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parents[1]


def read_version() -> str:
    env_version = os.environ.get("DM32_VERSION", "").strip()
    if env_version:
        return env_version
    init_py = ROOT / "dm32cps" / "__init__.py"
    try:
        text = init_py.read_text(encoding="utf-8")
    except OSError:
        return "0.1.0"
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    return match.group(1) if match else "0.1.0"


VERSION = read_version()
IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"

GUI_EXE_NAME = "DM32-CPS" if (IS_WINDOWS or IS_MACOS) else "dm32-cps"
CLI_EXE_NAME = "dm32cps-cli"

ICON_DIR = ROOT / "build" / "icons"
if IS_WINDOWS:
    ICON_FILE = ICON_DIR / "dm32-cps.ico"
elif IS_MACOS:
    ICON_FILE = ICON_DIR / "dm32-cps.icns"
else:
    ICON_FILE = ICON_DIR / "dm32-cps.png"

# Data files bundled alongside the executables.
datas = [
    (str(ROOT / "dm32cps" / "gui" / "assets" / "*.svg"), "dm32cps/gui/assets"),
    (str(ROOT / "assets" / "dm32-cps.svg"), "assets"),
    (str(ROOT / "examples" / "demo.data"), "examples"),
]
if ICON_FILE.is_file():
    datas.append((str(ICON_FILE), "icons"))

hiddenimports = [
    "PySide6.QtSvg",
    "serial.tools.list_ports",
]

# Trim unused Qt modules to keep the bundle lean while retaining
# QtCore, QtGui, QtWidgets and QtSvg.
excludes = [
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.Qt3D",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.QtQml",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSql",
    "PySide6.QtBluetooth",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtNfc",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtNetworkAuth",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtXml",
    "PySide6.QtDBus",
    "PySide6.QtPrintSupport",
    "tkinter",
]

common_opts = dict(
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

gui_analysis = Analysis(
    [str(SPEC_DIR / "entry_gui.py")],
    **common_opts,
)
cli_analysis = Analysis(
    [str(SPEC_DIR / "entry_cli.py")],
    **common_opts,
)

# Both executables are placed into one COLLECT below, which deduplicates
# shared binaries/datas (including PySide6/Qt) into a single _internal tree.

gui_pyz = PYZ(gui_analysis.pure)
cli_pyz = PYZ(cli_analysis.pure)

gui_exe = EXE(
    gui_pyz,
    gui_analysis.scripts,
    [],
    exclude_binaries=True,
    name=GUI_EXE_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_FILE) if ICON_FILE.is_file() else None,
)

cli_exe = EXE(
    cli_pyz,
    cli_analysis.scripts,
    [],
    exclude_binaries=True,
    name=CLI_EXE_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    gui_exe,
    cli_exe,
    gui_analysis.binaries,
    gui_analysis.datas,
    cli_analysis.binaries,
    cli_analysis.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="dm32-cps",
)

if IS_MACOS:
    app = BUNDLE(
        coll,
        name="DM32-CPS.app",
        icon=str(ICON_FILE) if ICON_FILE.is_file() else None,
        bundle_identifier="io.github.dm32cps.DM32CPS",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "DM32-CPS",
            "CFBundleName": "DM32-CPS",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
            "NSPrincipalClass": "NSApplication",
            "CFBundleDocumentTypes": [
                {
                    "CFBundleTypeName": "DM32-CPS Codeplug",
                    "CFBundleTypeRole": "Editor",
                    "LSHandlerRank": "Owner",
                    "LSItemContentTypes": ["io.github.dm32cps.data"],
                    "CFBundleTypeExtensions": ["data"],
                }
            ],
            "UTExportedTypeDeclarations": [
                {
                    "UTTypeIdentifier": "io.github.dm32cps.data",
                    "UTTypeDescription": "DM32-CPS Codeplug",
                    "UTTypeConformsTo": ["public.data"],
                    "UTTypeTagSpecification": {
                        "public.filename-extension": ["data"],
                    },
                }
            ],
        },
    )
