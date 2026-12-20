"""Cross-platform port discovery, packaging and OS integration tests."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QSettings
from PySide6.QtGui import QFileOpenEvent
from PySide6.QtWidgets import QApplication

from dm32cps import cli
from dm32cps import protocol as p
from dm32cps import radio as radio_mod
from dm32cps.gui import app as app_mod
from dm32cps.gui import theme as theme_mod
from dm32cps.gui.firmware_dialog import FirmwareUpgradeDialog
from dm32cps.gui.main_window import MainWindow
from dm32cps.radio import (
    Dm32Radio, RadioInfo, available_ports, default_port_placeholder,
    is_hotplug_port, is_preferred_usb_port, port_permission_hint,
    preferred_port,
)
from tests.fake_bootloader import make_test_firmware_bin


def _port_info(device, vid=None, description=""):
    return SimpleNamespace(device=device, vid=vid, description=description)


class PortDiscoveryTests(unittest.TestCase):
    def test_known_usb_uart_vids_are_preferred(self):
        for vid in (0x1A86, 0x0403, 0x10C4, 0x067B):
            with self.subTest(vid=hex(vid)):
                self.assertTrue(is_preferred_usb_port("/dev/ttyS0", vid=vid, platform="linux"))
                self.assertTrue(is_preferred_usb_port("COM5", vid=vid, platform="win32"))

    def test_linux_patterns(self):
        self.assertTrue(is_preferred_usb_port("/dev/ttyUSB0", platform="linux"))
        self.assertTrue(is_preferred_usb_port("/dev/ttyACM0", platform="linux"))
        self.assertFalse(is_preferred_usb_port("/dev/ttyS0", platform="linux"))
        self.assertFalse(is_preferred_usb_port("/dev/fake", platform="linux"))

    def test_macos_patterns_prefer_cu_nodes(self):
        for device in (
            "/dev/cu.usbserial-0001",
            "/dev/cu.wchusbserial1410",
            "/dev/cu.SLAB_USBtoUART",
            "/dev/cu.usbmodem14201",
        ):
            with self.subTest(device=device):
                self.assertTrue(is_preferred_usb_port(device, platform="darwin"))
        self.assertFalse(
            is_preferred_usb_port("/dev/tty.usbserial-0001", platform="darwin")
        )
        self.assertFalse(
            is_preferred_usb_port("/dev/cu.Bluetooth-Incoming-Port", platform="darwin")
        )

    def test_windows_com_ports_exclude_non_usb_vids(self):
        self.assertTrue(is_preferred_usb_port("COM3", platform="win32"))
        self.assertTrue(is_preferred_usb_port(
            "COM3", vid=0x1A86, description="USB-SERIAL CH340", platform="win32"
        ))
        self.assertFalse(is_preferred_usb_port(
            "COM1", vid=0x1234, description="PCI Serial Port", platform="win32"
        ))
        self.assertFalse(is_preferred_usb_port(
            "COM1", description="Communications Port (COM1)", platform="win32"
        ))
        self.assertFalse(is_preferred_usb_port("/dev/ttyUSB0", platform="win32"))

    def test_available_ports_sorts_preferred_first_deterministically(self):
        fake_ports = [
            _port_info("/dev/ttyS0", None, "ttyS0"),
            _port_info("/dev/ttyUSB1", 0x1A86, "USB-SERIAL CH340"),
            _port_info("/dev/ttyUSB0", 0x10C4, "CP210x"),
        ]
        with mock.patch.object(radio_mod.list_ports, "comports", return_value=fake_ports):
            ports = available_ports(platform="linux")
        self.assertEqual(
            ports, ["/dev/ttyUSB0", "/dev/ttyUSB1", "/dev/ttyS0"]
        )
        # Repeated calls are deterministic.
        with mock.patch.object(radio_mod.list_ports, "comports", return_value=fake_ports):
            self.assertEqual(available_ports(platform="linux"), ports)

    def test_available_ports_windows_sorts_usb_first(self):
        fake_ports = [
            _port_info("COM1", None, "Communications Port (COM1)"),
            _port_info("COM4", 0x0403, "USB Serial Port"),
            _port_info("COM3", 0x1A86, "USB-SERIAL CH340"),
        ]
        with mock.patch.object(radio_mod.list_ports, "comports", return_value=fake_ports):
            ports = available_ports(platform="win32")
        self.assertEqual(ports, ["COM3", "COM4", "COM1"])

    def test_available_ports_macos_filters_tty_duplicates(self):
        fake_ports = [
            _port_info("/dev/tty.usbserial-1110", 0x1A86, "USB Serial"),
            _port_info("/dev/cu.usbserial-1110", 0x1A86, "USB Serial"),
            _port_info("/dev/cu.wchusbserial-2222", 0x1A86, "USB Serial"),
            _port_info("/dev/tty.Bluetooth-Incoming-Port", None, "Bluetooth"),
            _port_info("/dev/cu.Bluetooth-Incoming-Port", None, "Bluetooth"),
        ]
        with mock.patch.object(radio_mod.list_ports, "comports", return_value=fake_ports):
            ports = available_ports(platform="darwin")
        self.assertNotIn("/dev/tty.usbserial-1110", ports)
        self.assertNotIn("/dev/tty.Bluetooth-Incoming-Port", ports)
        self.assertIn("/dev/cu.usbserial-1110", ports)
        self.assertIn("/dev/cu.wchusbserial-2222", ports)
        self.assertIn("/dev/cu.Bluetooth-Incoming-Port", ports)
        self.assertLess(
            ports.index("/dev/cu.usbserial-1110"),
            ports.index("/dev/cu.Bluetooth-Incoming-Port"),
        )

    def test_preferred_port_chooses_preferred_or_falls_back(self):
        self.assertEqual(
            preferred_port(["/dev/ttyS0", "/dev/ttyUSB1"], platform="linux"),
            "/dev/ttyUSB1",
        )
        self.assertEqual(
            preferred_port(["/dev/ttyS1", "/dev/ttyS0"], platform="linux"),
            "/dev/ttyS1",
        )
        self.assertEqual(
            preferred_port(["COM1", "COM3"], platform="win32"), "COM1"
        )
        self.assertEqual(
            preferred_port(
                ["/dev/tty.usbserial-1", "/dev/cu.usbserial-1"], platform="darwin"
            ),
            "/dev/cu.usbserial-1",
        )
        self.assertIsNone(preferred_port([], platform="linux"))
        with mock.patch.object(radio_mod, "available_ports", return_value=[]):
            self.assertIsNone(preferred_port(platform="linux"))

    def test_default_port_placeholders(self):
        self.assertEqual(default_port_placeholder("win32"), "COM3")
        self.assertEqual(default_port_placeholder("linux"), "/dev/ttyUSB0")
        self.assertEqual(default_port_placeholder("darwin"), "/dev/cu.usbserial-0001")

    def test_is_hotplug_port_across_platforms(self):
        self.assertTrue(is_hotplug_port("/dev/ttyUSB0", platform="linux"))
        self.assertTrue(is_hotplug_port("/dev/ttyACM0", platform="linux"))
        self.assertFalse(is_hotplug_port("/dev/ttyS0", platform="linux"))
        self.assertTrue(is_hotplug_port("/dev/cu.usbserial-0001", platform="darwin"))
        self.assertTrue(is_hotplug_port("/dev/cu.wchusbserial1410", platform="darwin"))
        self.assertTrue(is_hotplug_port("/dev/cu.SLAB_USBtoUART", platform="darwin"))
        self.assertTrue(is_hotplug_port("/dev/cu.usbmodem14201", platform="darwin"))
        self.assertFalse(is_hotplug_port("/dev/cu.Bluetooth-Incoming-Port", platform="darwin"))
        self.assertFalse(is_hotplug_port("/dev/tty.usbserial-0001", platform="darwin"))
        self.assertTrue(is_hotplug_port("COM3", platform="win32"))
        self.assertTrue(is_hotplug_port("com12", platform="win32"))
        self.assertFalse(is_hotplug_port("COMX", platform="win32"))
        self.assertFalse(is_hotplug_port("/dev/ttyUSB0", platform="win32"))

    def test_port_permission_hint_per_platform(self):
        linux = port_permission_hint("/dev/ttyUSB0", platform="linux")
        self.assertIn("/dev/ttyUSB0", linux)
        self.assertIn("uucp", linux)
        self.assertIn("dialout", linux)
        self.assertIn("udev", linux)

        windows = port_permission_hint("COM3", platform="win32")
        self.assertIn("COM3", windows)
        self.assertIn("CPS", windows)
        self.assertIn("CH340", windows)
        self.assertIn("FTDI", windows)

        mac = port_permission_hint("/dev/cu.usbserial-1", platform="darwin")
        self.assertIn("/dev/cu.usbserial-1", mac)
        self.assertIn("/dev/cu.*", mac)
        self.assertIn("CH340", mac)
        self.assertIn("FTDI", mac)

    def test_radio_open_auto_detects_preferred_port(self):
        created_serial = SimpleNamespace(
            dtr=None, rts=None,
            reset_input_buffer=lambda: None,
            close=lambda: None,
        )
        old_last = radio_mod._last_close_time
        radio_mod._last_close_time = 0.0
        self.addCleanup(setattr, radio_mod, "_last_close_time", old_last)
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(radio_mod, "available_ports",
                                  return_value=["/dev/ttyS0", "/dev/ttyUSB0"]), \
                mock.patch.object(radio_mod.serial, "Serial",
                                  return_value=created_serial) as serial_ctor, \
                mock.patch.object(radio_mod.time, "sleep"):
            radio = Dm32Radio()
            radio.open()
        self.assertEqual(radio.port, "/dev/ttyUSB0")
        self.assertIs(radio.ser, created_serial)
        self.assertEqual(serial_ctor.call_args.args[0], "/dev/ttyUSB0")

    def test_radio_open_uses_platform_permission_hint(self):
        old_last = radio_mod._last_close_time
        radio_mod._last_close_time = 0.0
        self.addCleanup(setattr, radio_mod, "_last_close_time", old_last)
        with mock.patch.object(radio_mod.serial, "Serial",
                               side_effect=PermissionError("denied")):
            radio = Dm32Radio("/dev/ttyUSB0")
            with self.assertRaises(p.PortAccessError) as caught:
                radio.open()
        self.assertEqual(
            str(caught.exception),
            port_permission_hint("/dev/ttyUSB0", platform=sys.platform),
        )


class ThemePackagingTests(unittest.TestCase):
    def test_dev_assets_dir_exists(self):
        resolved = theme_mod._resolve_assets_dir()
        self.assertTrue((resolved / "check.svg").is_file())

    def test_frozen_bundle_uses_meipass_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundled = os.path.join(tmp, "dm32cps", "gui", "assets")
            os.makedirs(bundled)
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", tmp, create=True):
                resolved = theme_mod._resolve_assets_dir()
            self.assertEqual(str(resolved), str(theme_mod.Path(bundled)))

    def test_frozen_bundle_falls_back_to_local_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", tmp, create=True):
                resolved = theme_mod._resolve_assets_dir()
            self.assertEqual(resolved, theme_mod.Path(theme_mod.__file__).with_name("assets"))

    def test_icon_resolution_dev_and_frozen(self):
        with mock.patch.object(sys, "frozen", False, create=True):
            dev_icon = app_mod._resolve_icon_path()
        self.assertIsNotNone(dev_icon)
        self.assertEqual(dev_icon.name, "dm32-cps.svg")
        self.assertTrue(dev_icon.is_file())

        with tempfile.TemporaryDirectory() as tmp:
            assets = os.path.join(tmp, "assets")
            os.makedirs(assets)
            icon_path = os.path.join(assets, "dm32-cps.svg")
            with open(icon_path, "w", encoding="utf-8") as fh:
                fh.write("<svg xmlns='http://www.w3.org/2000/svg'/>")
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", tmp, create=True):
                frozen_icon = app_mod._resolve_icon_path()
            self.assertEqual(str(frozen_icon), icon_path)


class AppIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _flush_widgets(self):
        self.app.processEvents()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_linux_desktop_file_name_only_on_linux(self):
        calls = []
        fake_app = SimpleNamespace(setDesktopFileName=lambda name: calls.append(name))
        with mock.patch.object(sys, "platform", "linux"):
            app_mod._configure_platform_app(fake_app)
        self.assertEqual(calls, ["dm32-cps"])

        calls.clear()
        with mock.patch.object(sys, "platform", "darwin"):
            app_mod._configure_platform_app(fake_app)
        self.assertEqual(calls, [])

    def test_windows_app_user_model_id_is_set_safely(self):
        recorded = []
        fake_ctypes = SimpleNamespace(
            windll=SimpleNamespace(
                shell32=SimpleNamespace(
                    SetCurrentProcessExplicitAppUserModelID=recorded.append
                )
            )
        )
        fake_app = SimpleNamespace(
            setDesktopFileName=lambda name: self.fail("desktop file used on Windows")
        )
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.dict(sys.modules, {"ctypes": fake_ctypes}):
            app_mod._configure_platform_app(fake_app)
        self.assertEqual(recorded, ["dm32cps.DM32CPS"])

        # Missing/broken ctypes must not crash startup.
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.dict(sys.modules, {"ctypes": SimpleNamespace()}):
            app_mod._configure_platform_app(fake_app)

    def test_file_open_handler_routes_and_queues_paths(self):
        received = []
        handler = app_mod._FileOpenHandler()
        event = QFileOpenEvent("/tmp/example.data")
        self.assertTrue(handler.eventFilter(None, event))
        self.assertEqual(received, [])
        handler.set_open_callback(received.append)
        self.assertEqual(received, ["/tmp/example.data"])

        handler.eventFilter(None, QFileOpenEvent("/tmp/second.data"))
        self.assertEqual(received, ["/tmp/example.data", "/tmp/second.data"])

    def test_open_file_in_window_respects_busy_and_unsaved_changes(self):
        class DummyWindow:
            def __init__(self, *, busy=False, confirm=True, opened=True):
                self.busy = busy
                self.confirm = confirm
                self.opened = []
                self.answer = opened
                self.statuses = []
                self.confirm_calls = 0

            def _is_busy(self):
                return self.busy

            def _confirm_discard(self):
                self.confirm_calls += 1
                return self.confirm

            def status(self, text):
                self.statuses.append(text)

            def open_path(self, path):
                self.opened.append(path)
                return self.answer

        busy = DummyWindow(busy=True)
        self.assertFalse(app_mod.open_file_in_window(busy, "/tmp/a.data"))
        self.assertEqual(busy.opened, [])
        self.assertEqual(busy.confirm_calls, 0)
        self.assertTrue(busy.statuses)

        declined = DummyWindow(confirm=False)
        self.assertFalse(app_mod.open_file_in_window(declined, "/tmp/a.data"))
        self.assertEqual(declined.opened, [])
        self.assertEqual(declined.confirm_calls, 1)

        accepted = DummyWindow()
        self.assertTrue(app_mod.open_file_in_window(accepted, "/tmp/a.data"))
        self.assertEqual(accepted.opened, ["/tmp/a.data"])
        self.assertEqual(accepted.confirm_calls, 1)
        self.assertFalse(app_mod.open_file_in_window(accepted, "   "))

    def test_main_window_uses_platform_placeholders_and_preferred_port(self):
        settings = QSettings(
            os.path.join(self.tmp.name, "main.ini"), QSettings.Format.IniFormat
        )
        with mock.patch("dm32cps.gui.main_window.available_ports",
                        return_value=[]):
            win = MainWindow(settings=settings)
        try:
            self.assertEqual(win._port(), "")
            self.assertEqual(win.port_cb.placeholderText(), default_port_placeholder())
            self.assertIn(default_port_placeholder(), win.port_cb.toolTip())
        finally:
            win.close()
            win.deleteLater()
            self._flush_widgets()

        settings2 = QSettings(
            os.path.join(self.tmp.name, "main2.ini"), QSettings.Format.IniFormat
        )
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch("dm32cps.gui.main_window.available_ports",
                           return_value=["/dev/ttyS0", "/dev/ttyUSB0"]):
            win2 = MainWindow(settings=settings2)
        try:
            self.assertEqual(win2._port(), "/dev/ttyUSB0")
        finally:
            win2.close()
            win2.deleteLater()
            self._flush_widgets()

    def test_firmware_dialog_preferred_and_empty_ports(self):
        with mock.patch.object(sys, "platform", "linux"):
            dlg = FirmwareUpgradeDialog(
                None,
                available_ports_fn=lambda: ["/dev/ttyS0", "/dev/ttyUSB0"],
            )
            try:
                self.assertEqual(dlg._port(), "/dev/ttyUSB0")
            finally:
                dlg.deleteLater()
                self._flush_widgets()

        empty = FirmwareUpgradeDialog(None, available_ports_fn=lambda: [])
        try:
            self.assertEqual(empty._port(), "")
            self.assertEqual(
                empty.port_combo.placeholderText(), default_port_placeholder()
            )
        finally:
            empty.deleteLater()
            self._flush_widgets()


class CliCrossPlatformTests(unittest.TestCase):
    def test_info_default_port_is_auto_detected_none(self):
        created = []

        class FakeRadio:
            def __init__(self, port=None, **kwargs):
                created.append(port)
                self.port = port

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def identify(self, password=None):
                return RadioInfo(port=self.port or "/dev/ttyUSB0", model="DM-32UV")

        out = io.StringIO()
        with mock.patch.object(cli, "Dm32Radio", FakeRadio), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["info"]), 0)
        self.assertEqual(created, [None])

        created.clear()
        with mock.patch.object(cli, "Dm32Radio", FakeRadio), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["info", "--port", "/dev/fake"]), 0)
        self.assertEqual(created, ["/dev/fake"])

    def test_port_help_mentions_cross_platform_examples(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as caught:
                cli.main(["info", "--help"])
        self.assertEqual(caught.exception.code, 0)
        text = out.getvalue()
        for example in ("COM3", "/dev/ttyUSB0", "/dev/cu.usbserial"):
            self.assertIn(example, text)

    def test_firmware_without_port_resolves_preferred_port(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "fw.bin")
        with open(path, "wb") as fh:
            fh.write(make_test_firmware_bin(bytes((i * 37 + 17) & 0xFF for i in range(2248))))

        sessions = []

        class FakeSession:
            def __init__(self, port, *, progress=None, **kwargs):
                sessions.append(port)
                self.port = port

            def flash(self, image, **kwargs):
                return SimpleNamespace(
                    model_id=image.model_id, blocks_sent=1,
                    bytes_sent=image.body_size, total_seconds=0.1,
                )

        out = io.StringIO()
        with mock.patch.object(cli, "BootloaderSession", FakeSession), \
                mock.patch.object(cli, "preferred_port", return_value="/dev/auto"), \
                contextlib.redirect_stdout(out):
            rc = cli.main(["firmware", path, "--yes"])
        self.assertEqual(rc, 0)
        self.assertEqual(sessions, ["/dev/auto"])

    def test_firmware_without_port_or_cable_reports_error(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "fw.bin")
        with open(path, "wb") as fh:
            fh.write(make_test_firmware_bin(bytes((i * 37 + 17) & 0xFF for i in range(2248))))

        err = io.StringIO()
        with mock.patch.object(cli, "BootloaderSession") as session_cls, \
                mock.patch.object(cli, "preferred_port", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["firmware", path, "--yes"])
        self.assertEqual(rc, 1)
        session_cls.assert_not_called()
        self.assertIn("serial port", err.getvalue().lower())

    def test_firmware_dry_run_does_not_resolve_serial_port(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "fw.bin")
        with open(path, "wb") as fh:
            fh.write(make_test_firmware_bin(bytes((i * 37 + 17) & 0xFF for i in range(2248))))
        out = io.StringIO()
        with mock.patch.object(cli, "preferred_port",
                               side_effect=AssertionError("must not probe")), \
                contextlib.redirect_stdout(out):
            rc = cli.main(["firmware", path, "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("Dry run", out.getvalue())


if __name__ == "__main__":
    unittest.main()
