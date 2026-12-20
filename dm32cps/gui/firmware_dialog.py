"""Firmware upgrade dialog and background bootloader worker."""

from __future__ import annotations

import os
import threading

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QVBoxLayout,
    QWidget,
)

from ..firmware import (
    FW_RECOVERY_HINT, BootloaderSession, FirmwareError, FirmwareFlashError,
    FlashCancelledError, extract_firmware_family, load_firmware_file,
)
from ..radio import available_ports, default_port_placeholder, preferred_port
from .widgets import make_button, mono_font


def _make_session(factory, port, *, progress=None, trace=None, on_phase=None):
    """Instantiate a bootloader session through a potentially injected factory."""
    kwargs = {"progress": progress, "trace": trace, "on_phase": on_phase}
    try:
        return factory(port, **kwargs)
    except TypeError:
        session = factory(port)
        for name, value in kwargs.items():
            try:
                setattr(session, name, value)
            except Exception:  # noqa: BLE001 - best effort for minimal factories
                pass
        return session


class FirmwareFlashWorker(QThread):
    """Runs ``BootloaderSession.flash()`` off the UI thread."""

    progressed = Signal(str, int, int)
    phase_changed = Signal(str, bool)
    succeeded = Signal(object)
    failed = Signal(object)
    cancelled = Signal()
    traced = Signal(str, bytes)

    def __init__(self, session_factory, port: str, image, parent=None):
        super().__init__(parent)
        self.session_factory = session_factory
        self.port = port
        self.image = image
        self._cancel_event = threading.Event()
        self.session = None

    def request_cancel(self) -> None:
        self._cancel_event.set()

    @property
    def cancel_requested(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:  # noqa: D401 - QThread API
        def progress(message, current=0, total=0):
            self.progressed.emit(str(message), int(current), int(total))

        def trace(direction, data):
            self.traced.emit(str(direction), bytes(data))

        def on_phase(phase, touched):
            self.phase_changed.emit(str(phase), bool(touched))

        session = None
        try:
            session = _make_session(
                self.session_factory, self.port,
                progress=progress, trace=trace, on_phase=on_phase,
            )
            self.session = session
            result = session.flash(self.image, cancel_check=self._cancel_event.is_set)
        except FlashCancelledError:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001 - reported to the dialog
            self.failed.emit(exc)
        else:
            self.succeeded.emit(result)
        finally:
            self.session = None
            if session is not None:
                try:
                    session.close()
                except Exception:  # noqa: BLE001
                    pass


class FirmwareUpgradeDialog(QDialog):
    """Guided, safety-gated firmware upgrade dialog."""

    def __init__(
        self,
        parent=None,
        *,
        port: str = "",
        available_ports_fn=None,
        radio_info=None,
        codeplug=None,
        last_full_backup_path=None,
        snapshot_dir: str = "",
        on_take_backup=None,
        session_factory=None,
        trace_callback=None,
        skip_confirm: bool = False,
    ):
        super().__init__(parent)
        self.setWindowTitle("Firmware Upgrade")
        self.setMinimumSize(680, 620)
        self.resize(780, 760)

        self.port = port or ""
        self.available_ports_fn = available_ports_fn or available_ports
        self.radio_info = radio_info
        self.codeplug = codeplug
        self.last_full_backup_path = last_full_backup_path
        self.snapshot_dir = snapshot_dir or ""
        self.on_take_backup = on_take_backup
        self.session_factory = session_factory or BootloaderSession
        self.trace_callback = trace_callback
        self.skip_confirm = bool(skip_confirm)

        self.image = None
        self.worker: FirmwareFlashWorker | None = None
        self.radio_touched = False
        self.phase_history: list[tuple[str, bool, bool]] = []
        self._flashing = False
        self._cancel_requested = False
        self._updating = False
        self._last_path = ""

        self._build_ui()
        self._populate_ports(self.port)
        self._update_backup_status()
        self._update_actions()

    # -- construction ------------------------------------------------------

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        title = QLabel("Firmware Upgrade")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        subtitle = QLabel(
            "Flash a validated DM-32UV / DP570UV firmware image (BFUV32-V2) through the "
            "radio's bootloader. Follow each step in order."
        )
        subtitle.setObjectName("DialogSubtitle")
        subtitle.setWordWrap(True)
        lay.addWidget(subtitle)

        # Step 1 — Select & Verify Image
        step1 = QGroupBox("1. Select & Verify Image")
        s1 = QVBoxLayout(step1)
        s1.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Path to firmware .bin image")
        self.path_edit.editingFinished.connect(self._on_path_edited)
        self.browse_btn = make_button("Browse…", "folder", None, "Choose a firmware .bin image")
        self.browse_btn.clicked.connect(self._browse)
        row.addWidget(self.path_edit, 1)
        row.addWidget(self.browse_btn)
        s1.addLayout(row)

        sha_row = QHBoxLayout()
        sha_row.setSpacing(6)
        sha_row.addWidget(QLabel("Expected SHA-256 (optional)"))
        self.sha_edit = QLineEdit()
        self.sha_edit.setPlaceholderText("64 hex characters")
        self.sha_edit.setFont(mono_font())
        self.sha_edit.editingFinished.connect(self._on_sha_edited)
        sha_row.addWidget(self.sha_edit, 1)
        s1.addLayout(sha_row)

        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(3)
        self.model_label = QLabel("Model ID: —")
        self.version_label = QLabel("Detected version: —\nFamily: —")
        self.size_label = QLabel("Size: —\nBlocks: —")
        self.sha_label = QLabel("SHA-256: —")
        self.sha_label.setFont(mono_font())
        self.sha_label.setWordWrap(True)
        self.current_firmware_label = QLabel("")
        for label in (
            self.model_label, self.version_label, self.size_label,
            self.sha_label, self.current_firmware_label,
        ):
            label.setWordWrap(True)
            cl.addWidget(label)
        s1.addWidget(card)

        self.error_label = QLabel("")
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        s1.addWidget(self.error_label)

        self.warnings_label = QLabel("")
        self.warnings_label.setObjectName("HintLabel")
        self.warnings_label.setWordWrap(True)
        self.warnings_label.setVisible(False)
        s1.addWidget(self.warnings_label)

        self.family_mismatch_label = QLabel("")
        self.family_mismatch_label.setObjectName("ErrorLabel")
        self.family_mismatch_label.setWordWrap(True)
        self.family_mismatch_label.setVisible(False)
        s1.addWidget(self.family_mismatch_label)

        self.family_override_checkbox = QCheckBox(
            "I understand this firmware family differs from my radio and accept the "
            "soft-brick risk"
        )
        self.family_override_checkbox.setVisible(False)
        self.family_override_checkbox.toggled.connect(self._on_override_toggled)
        s1.addWidget(self.family_override_checkbox)
        lay.addWidget(step1)

        # Step 2 — Pre-flight Safety Checklist
        step2 = QGroupBox("2. Pre-flight Safety Checklist")
        s2 = QVBoxLayout(step2)
        s2.setSpacing(4)
        allow_reminder = QLabel(
            "Enable 'Allow Reset' in Radio Settings before flashing, because a factory "
            "reset (SK1 + SK2) is required afterwards."
        )
        allow_reminder.setWordWrap(True)
        s2.addWidget(allow_reminder)
        self.allow_reset_status_label = QLabel("")
        self.allow_reset_status_label.setWordWrap(True)
        self.allow_reset_status_label.setObjectName("SectionTitle")
        s2.addWidget(self.allow_reset_status_label)
        self._update_allow_reset_status()

        backup_reminder = QLabel(
            "Take a full-page backup (.dm32bak, including calibration pages) while the "
            "radio is still in normal mode before entering bootloader mode."
        )
        backup_reminder.setWordWrap(True)
        s2.addWidget(backup_reminder)
        backup_row = QHBoxLayout()
        backup_row.setSpacing(6)
        self.backup_status_label = QLabel("")
        self.backup_status_label.setWordWrap(True)
        self.take_backup_btn = make_button(
            "Take Full-Page Backup Now…", "backup", None,
            "Read every live radio page, including calibration, to a .dm32bak file",
        )
        self.take_backup_btn.setEnabled(self.on_take_backup is not None)
        self.take_backup_btn.clicked.connect(self._on_take_backup)
        backup_row.addWidget(self.backup_status_label, 1)
        backup_row.addWidget(self.take_backup_btn)
        s2.addLayout(backup_row)
        lay.addWidget(step2)

        # Step 3 — Enter Bootloader Mode
        step3 = QGroupBox("3. Enter Bootloader Mode")
        s3 = QVBoxLayout(step3)
        s3.setSpacing(6)
        self.instructions_label = QLabel(
            "1. Power off the radio and unplug the USB cable if it is attached.\n"
            "2. Hold SK1 + PTT while turning the radio on.\n"
            "3. Wait for the solid green LED, then release the keys.\n"
            "4. Plug in the USB cable and select the serial port below."
        )
        self.instructions_label.setWordWrap(True)
        s3.addWidget(self.instructions_label)
        port_row = QHBoxLayout()
        port_row.setSpacing(6)
        port_row.addWidget(QLabel("Serial port"))
        self.port_combo = QComboBox()
        self.port_combo.setEditable(True)
        self.port_combo.setPlaceholderText(default_port_placeholder())
        self.port_combo.currentTextChanged.connect(self._on_port_changed)
        self.rescan_btn = make_button("Rescan", "refresh", None, "Rescan serial ports")
        self.rescan_btn.clicked.connect(self._rescan_ports)
        port_row.addWidget(self.port_combo, 1)
        port_row.addWidget(self.rescan_btn)
        s3.addLayout(port_row)
        lay.addWidget(step3)

        # Step 4 — Progress & Controls
        step4 = QGroupBox("4. Flash & Progress")
        s4 = QVBoxLayout(step4)
        s4.setSpacing(6)
        self.phase_label = QLabel("Ready. Select a firmware image and port.")
        self.phase_label.setWordWrap(True)
        s4.addWidget(self.phase_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        s4.addWidget(self.progress_bar)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addStretch(1)
        self.start_btn = make_button(
            "Start Firmware Upgrade", "firmware", "Primary",
            "Confirm and flash the firmware image through the bootloader",
        )
        self.start_btn.clicked.connect(self._on_start_clicked)
        self.cancel_btn = make_button(
            "Cancel", None, None,
            "Cancel the upgrade while before erase starts, or close the dialog",
        )
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        controls.addWidget(self.cancel_btn)
        controls.addWidget(self.start_btn)
        s4.addLayout(controls)
        lay.addWidget(step4)

        # Step 5 — Result & Recovery
        self.result_banner = QFrame()
        self.result_banner.setObjectName("WarningCallout")
        rl = QVBoxLayout(self.result_banner)
        rl.setContentsMargins(10, 8, 10, 8)
        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        rl.addWidget(self.result_label)
        self.result_banner.setVisible(False)
        lay.addWidget(self.result_banner)

        # Convenience aliases for tests / callers.
        self.validation_label = self.error_label
        self.mismatch_checkbox = self.family_override_checkbox
        self.allow_reset_label = self.allow_reset_status_label
        self.backup_label = self.backup_status_label
        self.progress = self.progress_bar
        self.start_button = self.start_btn
        self.cancel_button = self.cancel_btn

    # -- radio / backup state ---------------------------------------------

    def _update_allow_reset_status(self) -> None:
        cp = self.codeplug
        if cp is None:
            self.allow_reset_status_label.setText(
                "Allow Reset: unknown (no codeplug loaded) — make sure it is Enabled "
                "in Radio Settings."
            )
            return
        try:
            settings = cp.get_settings() if hasattr(cp, "get_settings") else cp.settings()
            allow = bool(settings.allow_reset)
        except Exception:  # noqa: BLE001
            self.allow_reset_status_label.setText(
                "Allow Reset: unknown — verify it is Enabled in Radio Settings."
            )
            return
        if allow:
            self.allow_reset_status_label.setText("Allow Reset: Enabled")
        else:
            self.allow_reset_status_label.setText(
                "Allow Reset: Disabled — enable and write settings first!"
            )

    def _update_backup_status(self) -> None:
        if self.last_full_backup_path:
            self.backup_status_label.setText(
                f"Full-page backup taken this session: {self.last_full_backup_path}"
            )
        else:
            self.backup_status_label.setText(
                "Full-page backup not taken this session — take one now before flashing."
            )

    def _on_take_backup(self) -> None:
        if self.on_take_backup is None:
            return
        try:
            result = self.on_take_backup()
        except Exception as exc:  # noqa: BLE001
            self.backup_status_label.setText(f"Full-page backup failed: {exc}")
            return
        if result is not None:
            try:
                path = os.fspath(result)
            except TypeError:
                path = ""
            if path:
                self.last_full_backup_path = str(path)
                self._update_backup_status()

    def set_backup_path(self, path: str | None) -> None:
        self.last_full_backup_path = path
        self._update_backup_status()

    def _current_firmware(self) -> str | None:
        info = self.radio_info
        if info is not None:
            fw = info.get("firmware") if isinstance(info, dict) else getattr(info, "firmware", None)
            if fw:
                return str(fw)
        cp = self.codeplug
        if cp is not None:
            meta = getattr(cp, "meta", None) or {}
            fw = meta.get("firmware") if isinstance(meta, dict) else None
            if fw:
                return str(fw)
        return None

    # -- image validation --------------------------------------------------

    @staticmethod
    def _looks_like_family_mismatch(message: str) -> bool:
        text = message.lower()
        return (
            "does not match the radio's current firmware family" in text
            or "hardware families" in text
        )

    @staticmethod
    def _is_family_mismatch(image, current_firmware: str | None) -> bool:
        if image is None or not image.detected_family:
            return False
        current_family = extract_firmware_family(current_firmware)
        return current_family is not None and image.detected_family != current_family

    def load_file(self, path: str) -> bool:
        path = os.fspath(path) if path else ""
        path = str(path).strip()
        if path != self._last_path:
            self._last_path = path
            self._updating = True
            try:
                self.family_override_checkbox.setChecked(False)
                self.family_override_checkbox.setVisible(False)
                self.family_mismatch_label.setVisible(False)
            finally:
                self._updating = False
        if not path:
            self.path_edit.setText("")
            self._set_invalid("Choose a firmware .bin file.")
            return False
        if self.path_edit.text() != path:
            self.path_edit.blockSignals(True)
            try:
                self.path_edit.setText(path)
            finally:
                self.path_edit.blockSignals(False)
        return self._revalidate()

    def _on_path_edited(self) -> None:
        if self._flashing:
            return
        path = self.path_edit.text().strip()
        if path:
            self.load_file(path)
        else:
            self.load_file("")

    def _on_sha_edited(self) -> None:
        if self._flashing or not self.path_edit.text().strip():
            return
        self._revalidate()

    def _on_override_toggled(self, _checked: bool) -> None:
        if self._updating or self._flashing:
            return
        path = self.path_edit.text().strip()
        if path:
            self._revalidate()

    def _revalidate(self) -> bool:
        path = self.path_edit.text().strip()
        expected = self.sha_edit.text().strip() or None
        allow = self.family_override_checkbox.isChecked()
        current_fw = self._current_firmware()
        self.current_firmware_label.setText(
            f"Radio's current firmware: {current_fw or 'Unknown (not read from radio)'}"
        )
        try:
            image = load_firmware_file(
                path,
                expected_sha256=expected,
                current_firmware=current_fw,
                allow_family_mismatch=allow,
            )
        except FirmwareError as exc:
            message = str(exc)
            if self._looks_like_family_mismatch(message):
                self.image = None
                self._show_family_mismatch(message)
            else:
                self._set_invalid(message)
            self._update_actions()
            return False
        except Exception as exc:  # noqa: BLE001
            self._set_invalid(str(exc))
            self._update_actions()
            return False

        self.image = image
        self.error_label.setText("")
        self.error_label.setVisible(False)
        mismatch = self._is_family_mismatch(image, current_fw)
        self._updating = True
        try:
            self.family_override_checkbox.setVisible(mismatch)
            if not mismatch:
                self.family_override_checkbox.setChecked(False)
        finally:
            self._updating = False
        if mismatch:
            self.family_mismatch_label.setText(
                "Family mismatch override active: this firmware family differs from "
                "your radio and flashing it may soft-brick the device."
                if allow
                else "Firmware family mismatch."
            )
            self.family_mismatch_label.setVisible(bool(allow))
        else:
            self.family_mismatch_label.setVisible(False)

        self.model_label.setText(f"Model ID: {image.model_id}")
        version = image.detected_version or "Unknown (custom/untagged image)"
        family = image.detected_family or "Unknown"
        self.version_label.setText(f"Detected version: {version}\nFamily: {family}")
        self.size_label.setText(
            f"Size: {image.file_size} bytes (body {image.body_size} bytes)\n"
            f"Blocks: {image.total_blocks} total "
            f"({image.stx_blocks} STX, {image.soh_blocks} SOH)"
        )
        self.sha_label.setText(f"SHA-256: {image.file_sha256}")
        self.current_firmware_label.setText(
            f"Radio's current firmware: {current_fw or 'Unknown (not read from radio)'}"
        )
        if image.warnings:
            self.warnings_label.setText(
                "Image valid — ready to flash. Warnings:\n"
                + "\n".join(f"• {warning}" for warning in image.warnings)
            )
        else:
            self.warnings_label.setText("Image valid — ready to flash.")
        self.warnings_label.setVisible(True)
        self._update_actions()
        return True

    def _show_family_mismatch(self, message: str) -> None:
        self.model_label.setText("Model ID: —")
        self.version_label.setText("Detected version: —\nFamily: —")
        self.size_label.setText("Size: —\nBlocks: —")
        self.sha_label.setText("SHA-256: —")
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.warnings_label.setText("")
        self.warnings_label.setVisible(False)
        self.family_mismatch_label.setText(
            f"Firmware family mismatch — flashing blocked. {message}\n"
            "Tick the checkbox below only if you accept the soft-brick risk."
        )
        self.family_mismatch_label.setVisible(True)
        self._updating = True
        try:
            self.family_override_checkbox.setVisible(True)
            self.family_override_checkbox.setChecked(False)
        finally:
            self._updating = False

    def _set_invalid(self, message: str) -> None:
        self.image = None
        self.model_label.setText("Model ID: —")
        self.version_label.setText("Detected version: —\nFamily: —")
        self.size_label.setText("Size: —\nBlocks: —")
        self.sha_label.setText("SHA-256: —")
        current_fw = self._current_firmware()
        self.current_firmware_label.setText(
            f"Radio's current firmware: {current_fw or 'Unknown (not read from radio)'}"
        )
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        self.warnings_label.setText("")
        self.warnings_label.setVisible(False)

    def _browse(self) -> None:
        start = self.path_edit.text().strip()
        if start:
            start = os.path.dirname(start)
        else:
            start = self.snapshot_dir
        path, _ = QFileDialog.getOpenFileName(
            self, "Select firmware image", start,
            "Firmware image (*.bin);;All files (*)",
        )
        if path:
            self.load_file(path)

    # -- ports -------------------------------------------------------------

    def _populate_ports(self, preferred: str) -> None:
        try:
            ports = list(self.available_ports_fn() or [])
        except Exception:  # noqa: BLE001
            ports = []
        self.port_combo.blockSignals(True)
        try:
            self.port_combo.clear()
            self.port_combo.addItems(ports)
            if preferred:
                if preferred not in ports:
                    self.port_combo.addItem(preferred)
                self.port_combo.setCurrentText(preferred)
            elif ports:
                self.port_combo.setCurrentText(preferred_port(ports) or ports[0])
            else:
                self.port_combo.setCurrentText("")
        finally:
            self.port_combo.blockSignals(False)
        self.port_combo.setPlaceholderText(default_port_placeholder())

    def _rescan_ports(self) -> None:
        if self._flashing:
            return
        self._populate_ports(self._port())
        self._update_actions()

    def _on_port_changed(self, _text: str) -> None:
        self._update_actions()

    def _port(self) -> str:
        return self.port_combo.currentText().strip()

    # -- action state ------------------------------------------------------

    def _update_actions(self) -> None:
        ready = (
            self.image is not None
            and bool(self._port())
            and not self._flashing
        )
        self.start_btn.setEnabled(ready)
        editable = not self._flashing
        for widget in (
            self.path_edit, self.browse_btn, self.sha_edit, self.port_combo,
            self.rescan_btn, self.family_override_checkbox,
        ):
            widget.setEnabled(editable)
        self.take_backup_btn.setEnabled(
            self.on_take_backup is not None and not self._flashing
        )
        if self._flashing:
            self.cancel_btn.setEnabled(
                not self.radio_touched and not self._cancel_requested
            )
        else:
            self.cancel_btn.setEnabled(True)

    # -- flashing ----------------------------------------------------------

    def _confirm_start(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Flash firmware")
        box.setText("Flash firmware to the radio?")
        image = self.image
        detail = (
            f"{image.filename} ({image.body_size} bytes, {image.total_blocks} blocks) "
            f"will be written to {self._port()}.\n\n"
            "The application flash will be erased first. Do not turn off or unplug "
            "the radio once erase starts."
            if image is not None else "Flash firmware to the radio?"
        )
        box.setInformativeText(detail)
        flash = box.addButton("Flash Firmware", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is flash

    def _on_start_clicked(self) -> None:
        if self._flashing or self.image is None or not self._port():
            return
        if not self.skip_confirm and not self._confirm_start():
            return
        self._start_flash()

    def _start_flash(self) -> None:
        image = self.image
        if image is None:
            return
        self._flashing = True
        self._cancel_requested = False
        self.radio_touched = False
        self.phase_history = []
        self.phase_label.setText("Connecting to bootloader…")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.result_banner.setVisible(False)
        self.result_label.setText("")
        worker = FirmwareFlashWorker(
            self.session_factory, self._port(), image, self
        )
        self.worker = worker
        worker.progressed.connect(self._on_progress)
        worker.phase_changed.connect(self._on_phase_changed)
        worker.succeeded.connect(self._on_succeeded)
        worker.failed.connect(self._on_failed)
        worker.cancelled.connect(self._on_cancelled)
        worker.traced.connect(self._on_traced)
        worker.finished.connect(self._on_worker_finished)
        self._update_actions()
        worker.start()

    def _on_progress(self, _message: str, current: int, total: int) -> None:
        if total > 0:
            percent = max(0, min(100, int(current * 100 / total)))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(percent)
            self.phase_label.setText(
                f"Writing block {current} / {total} ({percent}%)"
            )
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)

    def _on_phase_changed(self, phase: str, touched: bool) -> None:
        if touched:
            self.radio_touched = True
        if phase == "erase":
            self.radio_touched = True
            self.cancel_btn.setEnabled(False)
            self.cancel_btn.setToolTip("Cancel is disabled once erase starts")
            self.phase_label.setText(
                "Erasing application flash (up to 60 s) — do not turn off or "
                "unplug the radio…"
            )
        elif phase == "write":
            self.phase_label.setText(
                "Writing firmware — do not turn off or unplug the radio…"
            )
        elif phase == "finish":
            self.phase_label.setText("Finishing and restarting radio…")
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
        self.phase_history.append((phase, bool(touched), self.cancel_btn.isEnabled()))

    def _on_traced(self, direction: str, data: bytes) -> None:
        if self.trace_callback is not None:
            try:
                self.trace_callback(direction, data)
            except Exception:  # noqa: BLE001 - tracing must never break flashing
                pass

    def _on_worker_finished(self) -> None:
        if not self._flashing:
            self._update_actions()

    def _complete_flash(self) -> None:
        self._flashing = False
        self._cancel_requested = False
        self._update_actions()

    def _on_succeeded(self, result) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.phase_label.setText("Firmware upgrade complete.")
        blocks = getattr(result, "blocks_sent", None)
        if blocks is None and self.image is not None:
            blocks = self.image.total_blocks
        self.result_label.setText(
            f"Firmware upgrade complete ({blocks} blocks sent).\n\n"
            "Next steps:\n"
            "1. The radio restarts automatically. Perform a factory reset: hold "
            "SK1 + SK2 while powering the radio on and choose OK. This factory "
            "reset is required after a firmware update.\n"
            "2. Restore your saved codeplug and settings via "
            "Tools → Restore Full-Page Backup… or File → Open Snapshot…."
        )
        self.result_banner.setVisible(True)
        self._complete_flash()

    def _on_failed(self, exc) -> None:
        touched = bool(getattr(exc, "radio_touched", False)) or self.radio_touched
        self.radio_touched = touched
        detail = getattr(exc, "message", None) or str(exc)
        if touched:
            hint = getattr(exc, "recovery_hint", "") or FW_RECOVERY_HINT
            if "green led" not in hint.lower():
                hint = (
                    f"{hint} Wait for the solid green LED before releasing the keys."
                )
            text = (
                f"Firmware upgrade FAILED: {detail}\n\n"
                "The radio's flash WAS MODIFIED: flash was modified and the application "
                "area may be erased or incomplete. Do not turn the radio off and on "
                "expecting it to work.\n\n"
                f"Recovery: {hint}"
            )
            self.phase_label.setText("Firmware upgrade failed after erase started.")
        else:
            text = (
                f"Firmware upgrade failed: {detail}\n\n"
                "Radio flash was NOT modified. Fix the issue and try again."
            )
            self.phase_label.setText("Firmware upgrade failed before erase.")
        self.result_banner.setVisible(True)
        self.result_label.setText(text)
        self._complete_flash()

    def _on_cancelled(self) -> None:
        self.phase_label.setText("Firmware upgrade cancelled.")
        self.result_banner.setVisible(True)
        self.result_label.setText(
            "Upgrade cancelled before erase; radio flash was NOT modified."
        )
        self._complete_flash()

    # -- cancellation / closing -------------------------------------------

    def _is_transfer_locked(self) -> bool:
        return bool(self._flashing and self.radio_touched)

    def _on_cancel_clicked(self) -> None:
        if self._flashing:
            if self.radio_touched:
                return
            if self.worker is not None:
                self.worker.request_cancel()
                self._cancel_requested = True
                self.cancel_btn.setEnabled(False)
                self.phase_label.setText("Cancelling before erase…")
            return
        self.reject()

    def reject(self) -> None:
        if self._flashing:
            if not self.radio_touched and not self._cancel_requested:
                self._on_cancel_clicked()
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._flashing:
            event.ignore()
            return
        super().closeEvent(event)
