"""DM32-CPS: a Linux-native programming application for the Baofeng DM-32UV.

The radio speaks a small proprietary serial protocol (115200 8N1) and keeps
its codeplug in tagged 4 KiB flash pages.  This package provides the wire
protocol, the codeplug image/codec and a PySide6 desktop UI.
"""

__version__ = "1.0.0"
APP_NAME = "DM32-CPS"
