"""Application entry point for the DM32-CPS desktop UI."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtCore import QSettings
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from .. import APP_NAME, __version__
from .main_window import MainWindow
from .theme import ThemeManager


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
    app.setDesktopFileName("dm32-cps")
    apply_theme(app)
    win = MainWindow(args.file)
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
