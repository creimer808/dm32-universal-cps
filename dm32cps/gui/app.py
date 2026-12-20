"""Application entry point for the DM32-CPS desktop UI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import QApplication

from .. import APP_NAME, __version__
from .main_window import MainWindow
from .theme import ThemeManager, _resolve_assets_dir


def apply_theme(app: QApplication, settings: QSettings | None = None,
                manager: ThemeManager | None = None) -> None:
    if not app.property("dm32cps_fusion"):
        app.setStyle("Fusion")
        app.setProperty("dm32cps_fusion", True)
    font = app.font()
    base_pt = font.pointSizeF() if font.pointSizeF() > 0 else 10.0
    app.setProperty("dm32cps_base_pt", base_pt)
    ui_family = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
    if ui_family:
        font.setFamily(ui_family)
        app.setFont(font)
    if manager is None:
        if settings is None:
            settings = QSettings("dm32cps", "dm32cps")
        manager = ThemeManager(settings=settings)
    manager.apply(app)


def _resolve_icon_path() -> Path | None:
    """Find assets/dm32-cps.svg in a checkout, installed package or bundle."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            base = Path(meipass)
            candidates.extend([
                base / "assets" / "dm32-cps.svg",
                base / "dm32cps" / "gui" / "assets" / "dm32-cps.svg",
            ])
    here = Path(__file__).resolve()
    candidates.extend([
        here.parents[2] / "assets" / "dm32-cps.svg",
        here.parent / "assets" / "dm32-cps.svg",
        _resolve_assets_dir() / "dm32-cps.svg",
        Path(sys.prefix) / "share" / "dm32-cps" / "assets" / "dm32-cps.svg",
    ])
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _configure_platform_app(app: QApplication) -> None:
    if sys.platform.startswith("linux"):
        app.setDesktopFileName("dm32-cps")
    elif sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "dm32cps.DM32CPS"
            )
        except Exception:
            pass


def _apply_window_icon(app: QApplication) -> None:
    path = _resolve_icon_path()
    icon = QIcon(str(path)) if path is not None else QIcon.fromTheme("dm32-cps")
    if not icon.isNull():
        app.setWindowIcon(icon)


class _FileOpenHandler(QObject):
    """Route macOS QFileOpenEvent (Finder double-click) to a callback."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._callback = None
        self._pending: list[str] = []

    def set_open_callback(self, callback) -> None:
        self._callback = callback
        if callback is not None and self._pending:
            pending, self._pending = self._pending, []
            for path in pending:
                callback(path)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.FileOpen:
            try:
                path = event.file()
            except (AttributeError, TypeError):
                path = ""
            if path:
                if self._callback is None:
                    self._pending.append(str(path))
                else:
                    self._callback(str(path))
            return True
        return super().eventFilter(obj, event)


def open_file_in_window(win: MainWindow, path: str) -> bool:
    """Open *path* in *win*, respecting busy state and unsaved changes."""
    path = str(path or "").strip()
    if not path:
        return False
    if win._is_busy():
        win.status("Cannot open a file while a radio operation is in progress.")
        return False
    if not win._confirm_discard():
        return False
    return bool(win.open_path(path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dm32cps-gui",
                                     description=f"{APP_NAME} desktop programmer")
    parser.add_argument("file", nargs="?", help="optional .data file to open")
    parser.add_argument("--screenshot", help="save a screenshot of the main window to this path and exit")
    parser.add_argument("--page", type=int, default=0, help="page index to show with --screenshot")
    parser.add_argument("--size", help="optional screenshot window size, WIDTHxHEIGHT")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("dm32cps")
    _configure_platform_app(app)
    _apply_window_icon(app)
    file_open_handler = _FileOpenHandler(app)
    app.installEventFilter(file_open_handler)
    apply_theme(app)
    win = MainWindow(args.file)
    file_open_handler.set_open_callback(
        lambda path, window=win: open_file_in_window(window, path)
    )
    if args.screenshot and args.size:
        try:
            w, h = (int(x) for x in args.size.lower().split("x", 1))
            win.resize(max(win.minimumWidth(), w), max(win.minimumHeight(), h))
        except ValueError:
            pass
    win.show()
    if args.screenshot:
        from PySide6.QtCore import QTimer

        def shot():
            win.go_to_page(args.page, focus=False)
            app.processEvents()
            win.grab().save(args.screenshot)
            app.quit()

        QTimer.singleShot(500, shot)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
