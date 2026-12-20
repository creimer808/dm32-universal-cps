"""Tests for the CLI firmware command and GUI Tools menu / dialogs."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QSettings
from PySide6.QtWidgets import QApplication, QLabel

from dm32cps import cli
from dm32cps import protocol as p
from dm32cps.backup import RadioBackup, read_full_backup
from dm32cps.firmware import (
    BootloaderSession, FlashCancelledError, load_firmware_file,
)
from dm32cps.gui.app import apply_theme
from dm32cps.gui.backup_dialog import BackupRestoreDialog
from dm32cps.gui.firmware_dialog import FirmwareUpgradeDialog
from dm32cps.gui.main_window import MainWindow
from dm32cps.image import load_data_bytes
from dm32cps.radio import Dm32Radio, RadioInfo
from dm32cps.template import base_template
from tests.fake_bootloader import (
    FakeBootloader, FakeBootloaderSerial, make_test_firmware_bin,
)
from tests.fake_radio import FakeRadio, FakeSerial


def pattern(length: int, seed: int = 17) -> bytes:
    return bytes((i * 37 + seed) & 0xFF for i in range(length))


def write_firmware(path: str, body: bytes, *, version=b"DM32.01.01.049", **kwargs) -> str:
    with open(path, "wb") as fh:
        fh.write(make_test_firmware_bin(body, version=version, **kwargs))
    return path


def make_page(tag: int, fill: int = 0x11) -> bytes:
    body = bytearray(bytes([fill]) * (p.PAGE - 1))
    body.append(tag)
    return bytes(body)


def template_pages() -> dict[int, bytes]:
    cp = load_data_bytes(bytes(base_template()))
    pages = {tag: bytes(data) for tag, data in cp.pages.items()}
    pages[0x02] = make_page(0x02, 0x22)
    pages[0x69] = make_page(0x69, 0x33)
    pages[0x0A] = make_page(0x0A, 0x44)
    pages[0x43] = make_page(0x43, 0x55)
    return pages


class FastRadio(Dm32Radio):
    """Dm32Radio without the per-frame pre-send delay (tests only)."""

    def _send(self, frame: bytes, *, delay: bool = False) -> None:
        super()._send(frame, delay=False)


def make_radio(fake: FakeRadio) -> FastRadio:
    radio = FastRadio("/dev/fake", min_copies=2, max_copies=5)
    radio.ser = FakeSerial(fake)
    radio.port = "/dev/fake"
    return radio


def find_addr(fake: FakeRadio, tag: int) -> int:
    for addr, page in fake.pages.items():
        if page[-1] == tag:
            return addr
    raise AssertionError(f"tag {tag:#x} not on fake radio")


def read_backup(pages: dict[int, bytes] | None = None) -> RadioBackup:
    fake = FakeRadio(template_pages() if pages is None else pages)
    radio = make_radio(fake)
    try:
        return read_full_backup(radio)
    finally:
        radio.close()


def _wait_until(app, predicate, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    app.processEvents()
    return bool(predicate())


def _wait_dialog_idle(test, dlg, timeout: float = 8.0) -> None:
    ok = _wait_until(
        test.app,
        lambda: (
            dlg.worker is not None
            and not dlg.worker.isRunning()
            and not getattr(dlg, "_flashing", False)
            and not getattr(dlg, "_busy", False)
        ),
        timeout,
    )
    test.assertTrue(ok, "worker did not finish in time")
    if dlg.worker is not None:
        test.assertTrue(dlg.worker.wait(2000))
    test.app.processEvents()


class CliFirmwareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.body = pattern(2048 + 200)
        self.valid = write_firmware(
            os.path.join(self.tmp.name, "DM32_L01_049.bin"), self.body
        )

    def run_cli(self, argv: list[str], session_patch=None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        patcher = mock.patch(
            "dm32cps.cli.BootloaderSession",
            session_patch or mock.Mock(side_effect=AssertionError("serial must not be used")),
        )
        with patcher as session_mock:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main(argv)
        result = (rc, out.getvalue(), err.getvalue())
        self.session_mock = session_mock
        return result

    def test_dry_run_valid_bin_prints_summary_and_plan_without_serial(self):
        image = load_firmware_file(self.valid)
        rc, out, err = self.run_cli(["firmware", self.valid, "--dry-run"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        self.assertIn("BFUV32-V2", out)
        self.assertIn("DM32.01.01.049", out)
        self.assertIn("DM32.01", out)
        self.assertIn(str(len(self.body)), out)
        self.assertIn("STX", out)
        self.assertIn("SOH", out)
        self.assertIn(image.file_sha256, out)
        self.assertIn("Block 0", out)
        self.assertIn("0x0300C000..0x03100000", out)
        self.assertIn("0x03000000-0x0300BFFF", out)
        self.assertIn("Total frames", out)
        self.assertIn("Dry run", out)
        self.session_mock.assert_not_called()

    def test_dry_run_invalid_bin_exits_nonzero(self):
        elf = os.path.join(self.tmp.name, "firmware.bin")
        with open(elf, "wb") as fh:
            fh.write(b"\x7fELF" + b"\x00" * 512)
        rc, out, err = self.run_cli(["firmware", elf, "--dry-run"])
        self.assertNotEqual(rc, 0)
        self.assertIn("ELF", err)
        self.session_mock.assert_not_called()

        bad_model = os.path.join(self.tmp.name, "bad_model.bin")
        with open(bad_model, "wb") as fh:
            fh.write(make_test_firmware_bin(pattern(512), model_id=b"BF1801-V1"))
        rc, out, err = self.run_cli(["firmware", bad_model, "--dry-run"])
        self.assertNotEqual(rc, 0)
        self.assertIn("BF1801-V1", err)
        self.session_mock.assert_not_called()

    def test_dry_run_sha256_mismatch_exits_nonzero(self):
        rc, out, err = self.run_cli(
            ["firmware", self.valid, "--dry-run", "--sha256", "0" * 64]
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("SHA-256 mismatch", err)
        self.session_mock.assert_not_called()

    def test_cross_family_blocked_by_default_and_allowed_with_override(self):
        cross = write_firmware(
            os.path.join(self.tmp.name, "DM32_00.bin"),
            self.body,
            version=b"DM32.00.01.048",
        )
        rc, out, err = self.run_cli(
            ["firmware", cross, "--dry-run", "--current-firmware", "DM32.01.L01.048"]
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("DM32.00", err)
        self.assertIn("family", err.lower())
        self.session_mock.assert_not_called()

        rc, out, err = self.run_cli(
            ["firmware", cross, "--dry-run",
             "--current-firmware", "DM32.01.L01.048", "--allow-family-mismatch"]
        )
        self.assertEqual(rc, 0, err)
        self.assertIn("WARNING", out)
        self.assertIn("DM32.00", out)
        self.session_mock.assert_not_called()

    def test_yes_flashes_against_fake_bootloader(self):
        fake = FakeBootloader()
        ser = FakeBootloaderSerial(fake)
        created = []

        def factory(port, *, progress=None, trace=None, on_phase=None, **kwargs):
            created.append(port)
            return BootloaderSession(
                port, step_timeout=0.05, ymodem_timeout=0.05,
                erase_timeout=0.05, block_timeout=0.05,
                open_settle=0.0, pre_send_delay=0.0, init_retries=1,
                ser=ser, progress=progress, trace=trace, on_phase=on_phase,
            )

        with mock.patch("dm32cps.cli.BootloaderSession", side_effect=factory):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main(
                    ["firmware", self.valid, "--port", "/dev/fake", "--yes"]
                )
        self.assertEqual(rc, 0, err.getvalue())
        self.assertTrue(fake.erased)
        self.assertEqual(fake.received_body, load_firmware_file(self.valid).body)
        text = out.getvalue()
        self.assertIn("Allow Reset", text)
        self.assertIn("SK1 + PTT", text)
        self.assertIn("SK1 + SK2", text)
        self.assertIn("Restore", text)

    def test_failed_flash_prints_recovery_hint_and_exits_nonzero(self):
        fake = FakeBootloader(nak_on_block=1)
        ser = FakeBootloaderSerial(fake)

        def factory(port, *, progress=None, trace=None, on_phase=None, **kwargs):
            return BootloaderSession(
                port, step_timeout=0.05, ymodem_timeout=0.05,
                erase_timeout=0.05, block_timeout=0.05,
                open_settle=0.0, pre_send_delay=0.0, init_retries=1,
                ser=ser, progress=progress, trace=trace, on_phase=on_phase,
            )

        with mock.patch("dm32cps.cli.BootloaderSession", side_effect=factory):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main(
                    ["firmware", self.valid, "--port", "/dev/fake", "--yes"]
                )
        self.assertNotEqual(rc, 0)
        self.assertIn("NAK", err.getvalue())
        self.assertIn("SK1 + PTT", err.getvalue())

    def test_prompt_default_cancels_without_flashing(self):
        with mock.patch("builtins.input", return_value="") as asked:
            rc, out, err = self.run_cli(["firmware", self.valid, "--port", "/dev/fake"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(asked.call_count, 1)
        self.assertIn("Cancelled", out)
        self.session_mock.assert_not_called()


class _WindowTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        apply_theme(self.app)
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = QSettings(
            os.path.join(self.tmp.name, "settings.ini"), QSettings.Format.IniFormat
        )
        self.windows: list[MainWindow] = []
        self.dialogs: list = []

    def tearDown(self):
        for dlg in self.dialogs:
            worker = getattr(dlg, "worker", None)
            if worker is not None:
                try:
                    if worker.isRunning():
                        worker.wait(3000)
                    worker.wait(1000)
                except Exception:
                    pass
            try:
                dlg.hide()
                dlg.deleteLater()
            except Exception:
                pass
        for w in self.windows:
            try:
                w._save_session()
                w.hide()
                w.deleteLater()
            except Exception:
                pass
        self.app.processEvents()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.tmp.cleanup()

    def make_window(self, cp=None) -> MainWindow:
        w = MainWindow(settings=self.settings)
        self.windows.append(w)
        w.show()
        self.app.processEvents()
        if cp is not None:
            w.codeplug = cp
            w.path = None
            w.refresh_all()
            self.app.processEvents()
        return w

    def track(self, dlg):
        self.dialogs.append(dlg)
        return dlg


class MainWindowToolsTests(_WindowTestCase):
    def test_tools_menu_order_actions_and_icons(self):
        w = self.make_window()
        menu_titles = [a.text().replace("&", "") for a in w.menuBar().actions()]
        self.assertEqual(menu_titles, ["File", "Edit", "Radio", "Tools", "View", "Help"])
        self.assertLess(menu_titles.index("Radio"), menu_titles.index("Tools"))
        self.assertLess(menu_titles.index("Tools"), menu_titles.index("View"))
        tools = w.tools_menu
        actions = list(tools.actions())
        self.assertEqual(actions[0], w.act_full_backup)
        self.assertEqual(actions[1], w.act_restore_backup)
        self.assertTrue(actions[2].isSeparator())
        self.assertEqual(actions[3], w.act_firmware_upgrade)
        self.assertEqual(w.act_full_backup.text(), "Full-Page Backup…")
        self.assertEqual(w.act_restore_backup.text(), "Restore Full-Page Backup…")
        self.assertEqual(w.act_firmware_upgrade.text(), "Firmware Upgrade…")
        for act in (w.act_full_backup, w.act_restore_backup, w.act_firmware_upgrade):
            self.assertFalse(act.icon().isNull())
        # Existing shortcuts and actions are untouched.
        self.assertEqual(w.act_read.shortcut().toString(), "Ctrl+R")
        self.assertEqual(w.act_write.shortcut().toString(), "Ctrl+W")
        self.assertEqual(w.act_open_snapshot.text(), "Open Snapshot…")

    def test_tools_actions_disabled_while_busy(self):
        w = self.make_window()
        actions = (w.act_full_backup, w.act_restore_backup, w.act_firmware_upgrade)
        for act in actions:
            self.assertTrue(act.isEnabled())

        class BusyStub:
            def __init__(self, running):
                self.running = running

            def isRunning(self):
                return self.running

        w.task = BusyStub(True)
        w._update_action_states()
        for act in actions:
            self.assertFalse(act.isEnabled())
        w.task = BusyStub(False)
        w._update_action_states()
        for act in actions:
            self.assertTrue(act.isEnabled())
        w.task = None

    def test_full_page_backup_saves_file_tracks_path_and_logs_calibration(self):
        w = self.make_window()
        w._set_port("/dev/fake")
        snap_dir = os.path.join(self.tmp.name, "snapshots")
        os.makedirs(snap_dir, exist_ok=True)
        target = os.path.join(snap_dir, "chosen.dm32bak")
        pages = {
            0x04: make_page(0x04, 0x10),
            0x02: make_page(0x02, 0x20),
            0x69: make_page(0x69, 0x30),
        }
        backup = RadioBackup(
            firmware="DM32.01.L01.048", model="DP570UV",
            codeplug_range=(0x001000, 0x0C8FFF),
            pages=pages, addresses={0x04: 0x001000, 0x02: 0x002000, 0x69: 0x003000},
        )

        class DummyRadio:
            def __init__(self, port=None, **kwargs):
                self.port = port

            def open(self):
                pass

            def identify(self):
                return RadioInfo(port="/dev/fake", model="DP570UV",
                                 firmware="DM32.01.L01.048")

            def enter_program_mode(self):
                pass

            def close(self):
                pass

        with mock.patch.object(MainWindow, "snapshot_dir", return_value=snap_dir), \
                mock.patch(
                    "dm32cps.gui.main_window.QFileDialog.getSaveFileName",
                    return_value=(target, "DM32 Full Backup (*.dm32bak)"),
                ), \
                mock.patch("dm32cps.gui.main_window.Dm32Radio", DummyRadio), \
                mock.patch("dm32cps.gui.main_window.read_full_backup", return_value=backup):
            path = w.full_page_backup()
            self.assertEqual(path, target)
            ok = _wait_until(
                self.app,
                lambda: w.task is None and w.last_full_backup_path == target,
            )
            self.assertTrue(ok)
        self.assertTrue(os.path.isfile(target))
        restored = RadioBackup.load(target)
        self.assertEqual(restored.pages[0x02], pages[0x02])
        self.assertEqual(restored.pages[0x69], pages[0x69])
        log_text = w.log_page.view.toPlainText()
        self.assertIn("3 pages", log_text)
        self.assertIn("0x02", log_text)
        self.assertIn("0x69", log_text)


class FirmwareDialogTests(_WindowTestCase):
    def _factory(self, fake: FakeBootloader):
        def factory(port, *, progress=None, trace=None, on_phase=None, **kwargs):
            ser = FakeBootloaderSerial(fake)
            return BootloaderSession(
                port, step_timeout=0.05, ymodem_timeout=0.05,
                erase_timeout=0.05, block_timeout=0.05,
                open_settle=0.0, pre_send_delay=0.0, init_retries=1,
                ser=ser, progress=progress, trace=trace, on_phase=on_phase,
            )
        return factory

    def _dialog(self, **kwargs):
        defaults = dict(
            port="/dev/fake",
            available_ports_fn=lambda: ["/dev/fake"],
            session_factory=self._factory(FakeBootloader()),
        )
        defaults.update(kwargs)
        return self.track(FirmwareUpgradeDialog(None, **defaults))

    def _valid_file(self, name="fw.bin", body=None, version=b"DM32.01.01.049"):
        body = body if body is not None else pattern(2048 + 200)
        return write_firmware(
            os.path.join(self.tmp.name, name), body, version=version
        ), body

    def test_invalid_bin_keeps_start_disabled_and_shows_error(self):
        dlg = self._dialog()
        bad = os.path.join(self.tmp.name, "bad.bin")
        with open(bad, "wb") as fh:
            fh.write(b"\x7fELF" + b"\x00" * 512)
        self.assertFalse(dlg.load_file(bad))
        self.assertIsNone(dlg.image)
        self.assertFalse(dlg.start_btn.isEnabled())
        self.assertFalse(dlg.error_label.isHidden())
        self.assertIn("ELF", dlg.error_label.text())

        wrong_model = os.path.join(self.tmp.name, "wrong.bin")
        with open(wrong_model, "wb") as fh:
            fh.write(make_test_firmware_bin(pattern(1024), model_id=b"BF1801-V1"))
        self.assertFalse(dlg.load_file(wrong_model))
        self.assertFalse(dlg.start_btn.isEnabled())
        self.assertIn("BF1801-V1", dlg.error_label.text())

    def test_valid_image_shows_metadata_allow_reset_and_backup_prompt(self):
        cp = load_data_bytes(bytes(base_template()))
        settings = cp.get_settings()
        settings.allow_reset = False
        cp.set_settings(settings)
        info = RadioInfo(port="/dev/fake", model="DP570UV",
                         firmware="DM32.01.L01.048")
        backup_calls = []

        def take_backup():
            backup_calls.append("called")
            return "/tmp/radio-full-test.dm32bak"

        dlg = self._dialog(
            radio_info=info, codeplug=cp, on_take_backup=take_backup
        )
        path, _body = self._valid_file()
        self.assertTrue(dlg.load_file(path))
        image = dlg.image
        self.assertIsNotNone(image)
        self.assertTrue(dlg.start_btn.isEnabled())
        self.assertTrue(dlg.error_label.isHidden())
        texts = "\n".join(label.text() for label in dlg.findChildren(QLabel))
        self.assertIn("BFUV32-V2", texts)
        self.assertIn("DM32.01.01.049", texts)
        self.assertIn(image.file_sha256, texts)
        self.assertIn("DM32.01.L01.048", texts)
        self.assertIn("Allow Reset", texts)
        self.assertIn("Disabled — enable and write settings first!", texts)
        self.assertIn("SK1 + PTT", texts)
        self.assertIn("Full-page backup not taken this session", texts)

        dlg.take_backup_btn.click()
        self.app.processEvents()
        self.assertEqual(len(backup_calls), 1)
        self.assertIn("/tmp/radio-full-test.dm32bak", dlg.backup_status_label.text())

    def test_cross_family_blocks_until_override_checkbox_checked(self):
        info = RadioInfo(port="/dev/fake", model="DP570UV",
                         firmware="DM32.01.L01.048")
        dlg = self._dialog(radio_info=info)
        path, _body = self._valid_file(
            "cross.bin", version=b"DM32.00.01.048"
        )
        self.assertFalse(dlg.load_file(path))
        self.assertIsNone(dlg.image)
        self.assertFalse(dlg.start_btn.isEnabled())
        self.assertFalse(dlg.family_mismatch_label.isHidden())
        self.assertIn("family mismatch", dlg.family_mismatch_label.text().lower())
        checkbox = dlg.family_override_checkbox
        self.assertFalse(checkbox.isHidden())
        self.assertFalse(checkbox.isChecked())
        self.assertIn("soft-brick risk", checkbox.text())

        checkbox.setChecked(True)
        self.app.processEvents()
        self.assertIsNotNone(dlg.image)
        self.assertTrue(checkbox.isChecked())
        self.assertTrue(dlg.start_btn.isEnabled())
        self.assertIn("WARNING", dlg.warnings_label.text())
        self.assertIn("DM32.00", dlg.warnings_label.text())

    def test_full_flash_success_progress_cancel_gate_and_guidance(self):
        fake = FakeBootloader()
        dlg = self._dialog(session_factory=self._factory(fake))
        path, _body = self._valid_file(body=pattern(2048 + 200))
        self.assertTrue(dlg.load_file(path))
        expected_body = dlg.image.body
        dlg.skip_confirm = True
        dlg.start_btn.click()
        _wait_dialog_idle(self, dlg)
        self.assertTrue(fake.erased)
        self.assertEqual(fake.received_body, expected_body)
        self.assertEqual(dlg.progress_bar.value(), 100)
        self.assertTrue(dlg.radio_touched)
        erase_events = [row for row in dlg.phase_history if row[0] == "erase"]
        self.assertTrue(erase_events)
        self.assertTrue(erase_events[0][1])
        self.assertFalse(erase_events[0][2])
        self.assertFalse(dlg.result_banner.isHidden())
        text = dlg.result_label.text()
        self.assertIn("SK1 + SK2", text)
        self.assertIn("factory reset", text.lower())
        self.assertIn("Restore Full-Page Backup", text)
        self.assertIn("Open Snapshot", text)
        self.assertTrue(dlg.cancel_btn.isEnabled())

    def test_nak_mid_transfer_shows_recovery_guidance(self):
        fake = FakeBootloader(nak_on_block=2)
        dlg = self._dialog(session_factory=self._factory(fake))
        path, _body = self._valid_file(body=pattern(3072))
        self.assertTrue(dlg.load_file(path))
        dlg.skip_confirm = True
        dlg.start_btn.click()
        _wait_dialog_idle(self, dlg)
        text = dlg.result_label.text()
        self.assertIn("NAK", text)
        self.assertIn("WAS MODIFIED", text)
        self.assertIn("SK1 + PTT", text)
        self.assertIn("green LED", text)
        self.assertIn("0x03000000-0x0300BFFF", text)

    def test_cable_disconnect_mid_transfer_shows_recovery_guidance(self):
        fake = FakeBootloader(disconnect_on_block=2)
        dlg = self._dialog(session_factory=self._factory(fake))
        path, _body = self._valid_file(body=pattern(3072))
        self.assertTrue(dlg.load_file(path))
        dlg.skip_confirm = True
        dlg.start_btn.click()
        _wait_dialog_idle(self, dlg)
        text = dlg.result_label.text()
        self.assertIn("Cable disconnected", text)
        self.assertIn("WAS MODIFIED", text)
        self.assertIn("SK1 + PTT", text)
        self.assertIn("green LED", text)

    def test_wrong_model_failure_states_flash_not_modified(self):
        fake = FakeBootloader(model_id=b"BF1801-V1")
        dlg = self._dialog(session_factory=self._factory(fake))
        path, _body = self._valid_file()
        self.assertTrue(dlg.load_file(path))
        dlg.skip_confirm = True
        dlg.start_btn.click()
        _wait_dialog_idle(self, dlg)
        self.assertFalse(dlg.radio_touched)
        text = dlg.result_label.text()
        self.assertIn("Radio flash was NOT modified", text)
        self.assertIn("model ID mismatch", text)

    def test_cancel_before_erase_reports_not_modified(self):
        class CancelSession:
            def __init__(self):
                self.started = threading.Event()
                self.closed = False

            def flash(self, image, *, cancel_check=None):
                self.started.set()
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if cancel_check is not None and cancel_check():
                        raise FlashCancelledError()
                    time.sleep(0.005)
                raise AssertionError("cancel was not requested")

            def close(self):
                self.closed = True

        sessions = []

        def factory(port, *, progress=None, trace=None, on_phase=None, **kwargs):
            session = CancelSession()
            sessions.append(session)
            return session

        dlg = self._dialog(session_factory=factory)
        path, _body = self._valid_file()
        self.assertTrue(dlg.load_file(path))
        dlg.skip_confirm = True
        dlg.start_btn.click()
        ok = _wait_until(self.app, lambda: bool(sessions) and sessions[0].started.is_set())
        self.assertTrue(ok)
        self.assertTrue(dlg.cancel_btn.isEnabled())
        dlg.cancel_btn.click()
        _wait_dialog_idle(self, dlg)
        text = dlg.result_label.text()
        self.assertIn("Upgrade cancelled before erase", text)
        self.assertIn("radio flash was NOT modified", text)
        self.assertFalse(dlg.radio_touched)


class BackupDialogTests(_WindowTestCase):
    def _radio_factory(self, fake: FakeRadio):
        def factory(port=None, *, trace=None, progress=None, **kwargs):
            radio = FastRadio(
                port or "/dev/fake", min_copies=2, max_copies=5,
                trace=trace, progress=progress,
            )
            radio.ser = FakeSerial(fake)
            radio.port = port or "/dev/fake"
            return radio
        return factory

    def _make_backup_file(self, pages=None) -> tuple[str, RadioBackup]:
        backup = read_backup(pages if pages is not None else template_pages())
        path = os.path.join(self.tmp.name, "radio-full-test.dm32bak")
        backup.save(path)
        return path, backup

    def _compare(self, dlg):
        dlg.compare_btn.click()
        ok = _wait_until(
            self.app,
            lambda: dlg.comparison is not None and not dlg._is_busy(),
            timeout=12,
        )
        self.assertTrue(ok, "comparison did not finish")
        if dlg.worker is not None:
            self.assertTrue(dlg.worker.wait(2000))
        self.app.processEvents()

    def test_identical_calibration_read_only_compare_and_normal_restore(self):
        backup_path, backup = self._make_backup_file()
        fake = FakeRadio(template_pages())
        addr04 = find_addr(fake, 0x04)
        addr0A = find_addr(fake, 0x0A)
        addr02 = find_addr(fake, 0x02)
        addr69 = find_addr(fake, 0x69)
        fake.pages[addr04][0x10] ^= 0xFF
        fake.pages[addr0A][0x15] ^= 0xFF
        before02 = bytes(fake.pages[addr02])
        before69 = bytes(fake.pages[addr69])

        dlg = self.track(BackupRestoreDialog(
            None, port="/dev/fake", snapshot_dir=self.tmp.name,
            radio_factory=self._radio_factory(fake), skip_confirm=True,
        ))
        self.assertTrue(dlg.load_backup(backup_path))
        meta = dlg.metadata_label.text()
        self.assertIn("DP570UV", meta)
        self.assertIn("DM32.01.L01.048", meta)
        self.assertIn(f"Total pages: {len(backup.pages)}", meta)
        self.assertIn("0x02", meta)
        self.assertIn("0x69", meta)
        self.assertFalse(dlg.calibration_opt_in.isEnabled())

        self._compare(dlg)
        self.assertEqual(fake.write_log, [])
        self.assertFalse(any(frame[:1] == b"W" for frame in fake.frames_seen))
        self.assertIn("Identical", dlg.calibration_status_label.text())
        self.assertIn("0 bytes differ", dlg.calibration_status_label.text())
        self.assertFalse(dlg.calibration_opt_in.isEnabled())
        self.assertFalse(dlg.calibration_opt_in.isChecked())
        self.assertTrue(dlg.include_other_checkbox.isChecked())
        self.assertTrue(dlg.restore_btn.isEnabled())

        rows = {}
        for row in range(dlg.table.rowCount()):
            tag = dlg.table.item(row, 0).text()
            category = dlg.table.item(row, 1).text()
            status = dlg.table.item(row, 2).text()
            rows[tag] = (category, status)
        self.assertEqual(rows["0x02"], ("Calibration", "Identical"))
        self.assertEqual(rows["0x69"], ("Calibration", "Identical"))
        self.assertEqual(rows["0x04"][0], "Codeplug")
        self.assertTrue(rows["0x04"][1].startswith("Differs ("))
        self.assertEqual(rows["0x0a"][0], "Other")
        self.assertTrue(rows["0x0a"][1].startswith("Differs ("))

        dlg.restore_btn.click()
        ok = _wait_until(
            self.app,
            lambda: not dlg._is_busy() and "Restored and verified" in dlg.result_label.text(),
            timeout=12,
        )
        self.assertTrue(ok, "restore did not finish")
        if dlg.worker is not None:
            self.assertTrue(dlg.worker.wait(2000))
        self.app.processEvents()
        written_tags = [tag for _addr, tag in fake.write_log]
        self.assertIn(0x04, written_tags)
        self.assertIn(0x0A, written_tags)
        self.assertNotIn(0x02, written_tags)
        self.assertNotIn(0x69, written_tags)
        self.assertEqual(bytes(fake.pages[addr02]), before02)
        self.assertEqual(bytes(fake.pages[addr69]), before69)
        self.assertIn(
            f"Restored and verified {len(written_tags)} page(s)",
            dlg.result_label.text(),
        )

    def test_differing_calibration_requires_opt_in_and_exact_token(self):
        backup_path, backup = self._make_backup_file()
        fake = FakeRadio(template_pages())
        addr02 = find_addr(fake, 0x02)
        addr69 = find_addr(fake, 0x69)
        fake.pages[addr02][0x40] ^= 0x0F
        before69 = bytes(fake.pages[addr69])

        dlg = self.track(BackupRestoreDialog(
            None, port="/dev/fake", snapshot_dir=self.tmp.name,
            radio_factory=self._radio_factory(fake), skip_confirm=True,
        ))
        self.assertTrue(dlg.load_backup(backup_path))
        self._compare(dlg)
        self.assertEqual(fake.write_log, [])
        self.assertIn("DIFFER", dlg.calibration_status_label.text())
        self.assertTrue(dlg.calibration_opt_in.isEnabled())
        self.assertFalse(dlg.calibration_opt_in.isChecked())
        self.assertFalse(dlg.calibration_token_edit.isEnabled())
        # Only calibration differs, and it is skipped by default.
        self.assertFalse(dlg.restore_btn.isEnabled())
        self.assertEqual(dlg.plan.items if dlg.plan is not None else [], [])

        dlg.calibration_opt_in.setChecked(True)
        self.app.processEvents()
        self.assertTrue(dlg.calibration_token_edit.isEnabled())
        self.assertFalse(dlg.restore_btn.isEnabled())

        dlg.calibration_token_edit.setText("restore calibration")
        self.app.processEvents()
        self.assertFalse(dlg.restore_btn.isEnabled())
        self.assertIn("RESTORE CALIBRATION", dlg.plan_label.text())

        dlg.calibration_token_edit.setText("RESTORE CALIBRATION")
        self.app.processEvents()
        self.assertTrue(dlg.restore_btn.isEnabled())
        self.assertIsNotNone(dlg.plan)
        self.assertIn(0x02, [item.tag for item in dlg.plan.items])

        dlg.restore_btn.click()
        ok = _wait_until(
            self.app,
            lambda: not dlg._is_busy() and "Restored and verified" in dlg.result_label.text(),
            timeout=12,
        )
        self.assertTrue(ok, "calibration restore did not finish")
        if dlg.worker is not None:
            self.assertTrue(dlg.worker.wait(2000))
        self.app.processEvents()
        self.assertEqual(bytes(fake.pages[addr02]), backup.pages[0x02])
        self.assertEqual(bytes(fake.pages[addr69]), before69)
        self.assertEqual([tag for _addr, tag in fake.write_log], [0x02])


if __name__ == "__main__":
    unittest.main()
