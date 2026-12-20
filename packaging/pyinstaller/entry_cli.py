"""PyInstaller entry point for the DM32-CPS command line interface."""

from dm32cps.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
