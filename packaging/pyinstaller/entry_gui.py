"""PyInstaller entry point for the DM32-CPS desktop GUI."""

from dm32cps.gui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
