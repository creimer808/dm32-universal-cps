"""Full-page backup comparison and calibration-guarded restore dialog."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .. import protocol as p
from ..backup import (
    CALIBRATION_CONFIRM_TOKEN, RadioBackup, compare_backup_with_radio,
    execute_backup_restore, plan_backup_restore,
)
from ..radio import Dm32Radio
from .widgets import make_button


def _create_radio(factory, port, *, trace=None, progress=None):
    try:
        return factory(port, trace=trace, progress=progress)
    except TypeError:
        radio = factory(port)
        if trace is not None:
            try:
                radio.trace = trace
            except Exception:  # noqa: BLE001
                pass
        if progress is not None:
            try:
                radio.progress = progress
            except Exception:  # noqa: BLE001
                pass
        return radio


class _CompareWorker(QThread):
    """Read-only live comparison of a backup against the radio."""

    progressed = Signal(str, int, int)
    traced = Signal(str, bytes)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, radio_factory, port: str, backup: RadioBackup, parent=None):
        super().__init__(parent)
        self.radio_factory = radio_factory
        self.port = port
        self.backup = backup

    def run(self) -> None:  # noqa: D401 - QThread API
        def progress(message, current=0, total=0):
            self.progressed.emit(str(message), int(current), int(total))

        def trace(direction, data):
            self.traced.emit(str(direction), bytes(data))

        radio = None
        try:
            radio = _create_radio(
                self.radio_factory, self.port, trace=trace, progress=progress
            )
            if hasattr(radio, "open"):
                radio.open()
            comparison = compare_backup_with_radio(
                radio, self.backup, progress=progress
            )
        except Exception as exc:  # noqa: BLE001 - reported to the dialog
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(comparison)
        finally:
            if radio is not None:
                try:
                    radio.close()
                except Exception:  # noqa: BLE001
                    pass


class _RestoreWorker(QThread):
    """Plans and executes a guarded backup restore off the UI thread."""

    progressed = Signal(str, int, int)
    traced = Signal(str, bytes)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        radio_factory,
        port: str,
        backup: RadioBackup,
        comparison,
        *,
        include_other: bool,
        include_calibration: bool,
        calibration_token: str,
        parent=None,
    ):
        super().__init__(parent)
        self.radio_factory = radio_factory
        self.port = port
        self.backup = backup
        self.comparison = comparison
        self.include_other = bool(include_other)
        self.include_calibration = bool(include_calibration)
        self.calibration_token = calibration_token

    def run(self) -> None:  # noqa: D401 - QThread API
        def progress(message, current=0, total=0):
            self.progressed.emit(str(message), int(current), int(total))

        def trace(direction, data):
            self.traced.emit(str(direction), bytes(data))

        radio = None
        try:
            radio = _create_radio(
                self.radio_factory, self.port, trace=trace, progress=progress
            )
            if hasattr(radio, "open"):
                radio.open()
            if getattr(radio, "info", None) is None and hasattr(radio, "identify"):
                try:
                    radio.identify(writing=True)
                except TypeError:
                    radio.identify()
            if not getattr(radio, "in_program_mode", False) and hasattr(
                radio, "enter_program_mode"
            ):
                radio.enter_program_mode()
            token = (
                self.calibration_token if self.include_calibration else ""
            )
            # Always re-scan pages inside the active write session because the
            # radio's FTL can relocate logical pages between sessions.
            plan = plan_backup_restore(
                radio,
                self.backup,
                comparison=None,
                include_other_pages=self.include_other,
                include_calibration=self.include_calibration,
                confirm_calibration_token=token,
                progress=progress,
            )
            written = execute_backup_restore(
                radio, plan, confirm_calibration_token=token, progress=progress
            )
        except Exception as exc:  # noqa: BLE001 - reported to the dialog
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit((plan, written))
        finally:
            if radio is not None:
                try:
                    radio.close()
                except Exception:  # noqa: BLE001
                    pass


class BackupRestoreDialog(QDialog):
    """Pick a .dm32bak, compare read-only, and restore with calibration guards."""

    CATEGORY_LABELS = {
        "codeplug": "Codeplug",
        "other": "Other",
        "calibration": "Calibration",
    }

    def __init__(
        self,
        parent=None,
        *,
        port: str = "",
        snapshot_dir: str = "",
        radio_factory=None,
        initial_path=None,
        trace_callback=None,
        skip_confirm: bool = False,
    ):
        super().__init__(parent)
        self.setWindowTitle("Restore Full-Page Backup")
        self.setMinimumSize(700, 640)
        self.resize(820, 740)

        self.port = port or ""
        self.snapshot_dir = snapshot_dir or ""
        self.radio_factory = radio_factory or Dm32Radio
        self.trace_callback = trace_callback
        self.skip_confirm = bool(skip_confirm)

        self.backup: RadioBackup | None = None
        self.comparison = None
        self.plan = None
        self.worker: QThread | None = None
        self._busy = False
        self._updating = False

        self._build_ui()
        self._update_actions()
        if initial_path:
            self.load_backup(initial_path)

    # -- construction ------------------------------------------------------

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        title = QLabel("Restore Full-Page Backup")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        subtitle = QLabel(
            "Compare a full-page .dm32bak backup with the connected radio (read-only) "
            "before restoring pages. Calibration pages (0x02/0x69) are never written "
            "unless you explicitly opt in after a live difference is shown."
        )
        subtitle.setObjectName("DialogSubtitle")
        subtitle.setWordWrap(True)
        lay.addWidget(subtitle)

        file_group = QGroupBox("Backup file")
        fg = QVBoxLayout(file_group)
        fg.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Path to full-page backup (.dm32bak)")
        self.path_edit.editingFinished.connect(self._on_path_edited)
        self.browse_btn = make_button(
            "Browse…", "folder", None, "Choose a .dm32bak full-page backup"
        )
        self.browse_btn.clicked.connect(self._browse)
        row.addWidget(self.path_edit, 1)
        row.addWidget(self.browse_btn)
        fg.addLayout(row)
        self.metadata_label = QLabel("No backup loaded.")
        self.metadata_label.setWordWrap(True)
        fg.addWidget(self.metadata_label)
        lay.addWidget(file_group)

        self.error_label = QLabel("")
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        lay.addWidget(self.error_label)

        compare_row = QHBoxLayout()
        compare_row.setSpacing(8)
        self.compare_btn = make_button(
            "Compare with Radio (Dry Run)", "refresh", None,
            "Read the radio and compare every page without writing anything",
        )
        self.compare_btn.clicked.connect(self._on_compare_clicked)
        self.status_label = QLabel(
            "Load a backup, then compare it with the radio."
        )
        self.status_label.setWordWrap(True)
        compare_row.addWidget(self.compare_btn)
        compare_row.addWidget(self.status_label, 1)
        lay.addLayout(compare_row)

        self.calibration_status_label = QLabel(
            "Calibration pages (0x02/0x69): not compared yet."
        )
        self.calibration_status_label.setObjectName("SectionTitle")
        self.calibration_status_label.setWordWrap(True)
        lay.addWidget(self.calibration_status_label)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Tag", "Category", "Status"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        self.include_other_checkbox = QCheckBox(
            "Include other non-codeplug pages"
        )
        self.include_other_checkbox.setChecked(True)
        self.include_other_checkbox.toggled.connect(self._on_include_other_toggled)
        lay.addWidget(self.include_other_checkbox)

        cal_group = QGroupBox("Calibration recovery")
        cg = QVBoxLayout(cal_group)
        cg.setSpacing(6)
        cal_hint = QLabel(
            "Writing calibration pages (0x02/0x69) is high risk and only intended as an "
            "emergency recovery path when the live dry-run comparison shows differences."
        )
        cal_hint.setObjectName("HintLabel")
        cal_hint.setWordWrap(True)
        cg.addWidget(cal_hint)
        self.calibration_opt_in = QCheckBox(
            "Include differing calibration pages (0x02/0x69) — HIGH RISK"
        )
        self.calibration_opt_in.setEnabled(False)
        self.calibration_opt_in.toggled.connect(self._on_calibration_opt_in_toggled)
        cg.addWidget(self.calibration_opt_in)
        self.calibration_token_edit = QLineEdit()
        self.calibration_token_edit.setPlaceholderText(
            f"Type {CALIBRATION_CONFIRM_TOKEN} exactly to confirm"
        )
        self.calibration_token_edit.setEnabled(False)
        self.calibration_token_edit.textChanged.connect(self._on_token_changed)
        cg.addWidget(self.calibration_token_edit)
        lay.addWidget(cal_group)

        self.plan_label = QLabel("")
        self.plan_label.setWordWrap(True)
        self.plan_label.setObjectName("HintLabel")
        lay.addWidget(self.plan_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self.close_btn = make_button("Close", None, None, "Close this dialog")
        self.close_btn.clicked.connect(self.reject)
        self.restore_btn = make_button(
            "Restore to Radio", "restore", "Danger",
            "Confirm, write, and verify the planned pages on the radio",
        )
        self.restore_btn.setEnabled(False)
        self.restore_btn.clicked.connect(self._on_restore_clicked)
        actions.addWidget(self.close_btn)
        actions.addWidget(self.restore_btn)
        lay.addLayout(actions)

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

        # Convenience aliases.
        self.calibration_checkbox = self.calibration_opt_in
        self.token_edit = self.calibration_token_edit
        self.calibration_label = self.calibration_status_label
        self.include_other = self.include_other_checkbox
        self.restore_button = self.restore_btn
        self.compare_button = self.compare_btn

    # -- file loading ------------------------------------------------------

    def _on_path_edited(self) -> None:
        if not self._is_busy():
            path = self.path_edit.text().strip()
            if path:
                self.load_backup(path)

    def _browse(self) -> None:
        if self._is_busy():
            return
        start = self.snapshot_dir
        if not start and self.path_edit.text().strip():
            start = os.path.dirname(self.path_edit.text().strip())
        path, _ = QFileDialog.getOpenFileName(
            self, "Open full-page backup", start,
            "DM32 Full Backup (*.dm32bak);;All files (*)",
        )
        if path:
            self.load_backup(path)

    def load_backup(self, path: str) -> bool:
        path = str(path).strip()
        self.path_edit.blockSignals(True)
        try:
            self.path_edit.setText(path)
        finally:
            self.path_edit.blockSignals(False)

        self.backup = None
        self.comparison = None
        self.plan = None
        self.table.setRowCount(0)
        self.calibration_status_label.setText(
            "Calibration pages (0x02/0x69): not compared yet."
        )
        self.result_banner.setVisible(False)
        self.result_label.setText("")
        self.plan_label.setText("")
        self._updating = True
        try:
            self.calibration_opt_in.setChecked(False)
            self.calibration_opt_in.setEnabled(False)
            self.calibration_token_edit.setText("")
            self.calibration_token_edit.setEnabled(False)
        finally:
            self._updating = False
        if not path:
            self.metadata_label.setText("No backup loaded.")
            self._show_error("Choose a .dm32bak backup file.")
            self._update_actions()
            return False
        try:
            backup = RadioBackup.load(path)
        except Exception as exc:  # noqa: BLE001
            self.metadata_label.setText("No backup loaded.")
            self._show_error(f"Could not open backup {path}: {exc}")
            self._update_actions()
            return False

        self.backup = backup
        self.error_label.setText("")
        self.error_label.setVisible(False)
        cal_tags = [tag for tag in sorted(backup.pages) if tag in p.CALIBRATION_TAGS]
        cal_text = ", ".join(f"0x{tag:02x}" for tag in cal_tags) or "none"
        self.metadata_label.setText(
            f"File: {os.path.basename(path)}\n"
            f"Created: {backup.created or 'unknown'}\n"
            f"Model: {backup.model or 'unknown'}\n"
            f"Firmware: {backup.firmware or 'unknown'}\n"
            f"Total pages: {len(backup.pages)}\n"
            f"Calibration pages present: {cal_text}"
        )
        self.status_label.setText("Backup loaded. Click Compare with Radio (Dry Run).")
        self._update_actions()
        return True

    # -- comparison --------------------------------------------------------

    def _on_compare_clicked(self) -> None:
        if self._is_busy() or self.backup is None:
            return
        self._busy = True
        self.comparison = None
        self.plan = None
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.result_banner.setVisible(False)
        self.result_label.setText("")
        self.table.setRowCount(0)
        self.plan_label.setText("")
        self.status_label.setText("Comparing with radio (read-only)…")
        self.calibration_status_label.setText("Calibration pages: comparing…")
        self._updating = True
        try:
            self.calibration_opt_in.setChecked(False)
            self.calibration_token_edit.setText("")
        finally:
            self._updating = False
        worker = _CompareWorker(
            self.radio_factory, self.port, self.backup, self
        )
        self.worker = worker
        worker.progressed.connect(self._on_progress)
        worker.traced.connect(self._on_traced)
        worker.succeeded.connect(self._on_compare_succeeded)
        worker.failed.connect(self._on_compare_failed)
        self._update_actions()
        worker.start()

    def _on_compare_succeeded(self, comparison) -> None:
        self.comparison = comparison
        self._busy = False
        self._populate_table(comparison)
        if comparison.calibration_differs:
            details = []
            for diff in comparison.calibration_pages:
                if diff.status == "different":
                    details.append(f"0x{diff.tag:02x} differs ({diff.diff_bytes} bytes)")
                elif diff.status == "missing_on_radio":
                    details.append(f"0x{diff.tag:02x} missing on radio")
            detail_text = "; ".join(details) or "differences found"
            self.calibration_status_label.setText(
                "Calibration pages DIFFER (0x02/0x69): " + detail_text
            )
        else:
            self.calibration_status_label.setText(
                "Calibration pages (0x02/0x69): Identical (0 bytes differ)"
            )
        self._updating = True
        try:
            self.calibration_opt_in.setEnabled(bool(comparison.calibration_differs))
            if not comparison.calibration_differs:
                self.calibration_opt_in.setChecked(False)
                self.calibration_token_edit.setText("")
            self.calibration_token_edit.setEnabled(False)
        finally:
            self._updating = False
        self.status_label.setText(
            "Comparison complete (read-only; nothing was written)."
        )
        self._update_actions()

    def _on_compare_failed(self, error: str) -> None:
        self.comparison = None
        self._busy = False
        self.calibration_status_label.setText(
            "Calibration pages (0x02/0x69): comparison failed."
        )
        self.status_label.setText("Comparison failed; nothing was written.")
        self._show_error(f"Comparison failed: {error}")
        self._update_actions()

    def _populate_table(self, comparison) -> None:
        self.table.setRowCount(0)
        for diff in comparison.pages:
            row = self.table.rowCount()
            self.table.insertRow(row)
            category = self.CATEGORY_LABELS.get(diff.category, diff.category.title())
            if diff.status == "same":
                status = "Identical"
            elif diff.status == "different":
                status = f"Differs ({diff.diff_bytes} bytes)"
            elif diff.status == "missing_on_radio":
                status = "Missing on radio"
            else:
                status = "Extra on radio"
            self.table.setItem(row, 0, QTableWidgetItem(f"0x{diff.tag:02x}"))
            self.table.setItem(row, 1, QTableWidgetItem(category))
            self.table.setItem(row, 2, QTableWidgetItem(status))

    # -- restore gating ----------------------------------------------------

    def _on_include_other_toggled(self, _checked: bool) -> None:
        if not self._updating:
            self._update_actions()

    def _on_calibration_opt_in_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        allowed = (
            self.comparison is not None
            and bool(self.comparison.calibration_differs)
        )
        if checked and not allowed:
            self._updating = True
            try:
                self.calibration_opt_in.setChecked(False)
            finally:
                self._updating = False
            checked = False
        self.calibration_token_edit.setEnabled(checked and allowed)
        if not checked:
            self._updating = True
            try:
                self.calibration_token_edit.setText("")
            finally:
                self._updating = False
        self._update_actions()

    def _on_token_changed(self, _text: str) -> None:
        if self._updating:
            return
        self._update_actions()

    def _refresh_restore_plan(self):
        self.plan = None
        if self.comparison is None or self.backup is None:
            self.plan_label.setText("")
            return None
        opt_in = self.calibration_opt_in.isChecked()
        token = self.calibration_token_edit.text().strip()
        if opt_in and token != CALIBRATION_CONFIRM_TOKEN:
            self.plan_label.setText(
                f"Calibration restore is checked — type {CALIBRATION_CONFIRM_TOKEN} "
                "exactly to enable it."
            )
            return None
        include_calibration = bool(
            opt_in
            and token == CALIBRATION_CONFIRM_TOKEN
            and self.comparison.calibration_differs
        )
        try:
            plan = plan_backup_restore(
                None,
                self.backup,
                comparison=self.comparison,
                include_other_pages=self.include_other_checkbox.isChecked(),
                include_calibration=include_calibration,
                confirm_calibration_token=(
                    token if include_calibration else ""
                ),
                preserve_live_vfo=True,
            )
        except Exception as exc:  # noqa: BLE001
            self.plan_label.setText(f"Cannot plan restore: {exc}")
            return None
        self.plan = plan
        self.plan_label.setText(plan.summary())
        return plan

    # -- action state ------------------------------------------------------

    def _is_busy(self) -> bool:
        return self._busy

    def _update_actions(self) -> None:
        busy = self._is_busy()
        self.path_edit.setEnabled(not busy)
        self.browse_btn.setEnabled(not busy)
        self.compare_btn.setEnabled(self.backup is not None and not busy)
        self.include_other_checkbox.setEnabled(not busy)
        differs = bool(
            self.comparison is not None and self.comparison.calibration_differs
        )
        self.calibration_opt_in.setEnabled(differs and not busy)
        if not differs or busy:
            self.calibration_token_edit.setEnabled(False)
        else:
            self.calibration_token_edit.setEnabled(
                self.calibration_opt_in.isChecked()
            )
        plan = None
        if self.comparison is not None and self.backup is not None and not busy:
            plan = self._refresh_restore_plan()
        elif self.comparison is None or self.backup is None:
            self.plan_label.setText("")
        self.plan = plan
        self.close_btn.setEnabled(not busy)
        self.restore_btn.setEnabled(
            plan is not None and bool(plan.items) and not busy
        )

    def _on_progress(self, message: str, current: int, total: int) -> None:
        if total > 0:
            self.status_label.setText(f"{message}: {current}/{total}")
        else:
            self.status_label.setText(message)

    def _on_traced(self, direction: str, data: bytes) -> None:
        if self.trace_callback is not None:
            try:
                self.trace_callback(direction, data)
            except Exception:  # noqa: BLE001
                pass

    # -- restore -----------------------------------------------------------

    def _confirm_restore(self, plan) -> bool:
        count = len(plan.items)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Restore full-page backup")
        box.setText(f"Restore {count} page{'s' if count != 1 else ''} to the radio?")
        detail = plan.summary()
        if plan.includes_calibration:
            detail += (
                "\n\nWARNING: This includes calibration pages (0x02/0x69). Writing "
                "calibration data is high risk and can leave the radio unusable."
            )
        detail += (
            "\n\nKeep the radio connected and powered on while pages are written "
            "and verified."
        )
        box.setInformativeText(detail)
        restore = box.addButton(
            f"Restore {count} page{'s' if count != 1 else ''}",
            QMessageBox.ButtonRole.DestructiveRole,
        )
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is restore

    def _on_restore_clicked(self) -> None:
        if self._is_busy() or self.comparison is None or self.backup is None:
            return
        plan = self._refresh_restore_plan()
        if plan is None or not plan.items:
            self._update_actions()
            return
        opt_in = self.calibration_opt_in.isChecked()
        token = self.calibration_token_edit.text().strip()
        if opt_in and token != CALIBRATION_CONFIRM_TOKEN:
            return
        include_calibration = bool(
            opt_in
            and token == CALIBRATION_CONFIRM_TOKEN
            and self.comparison.calibration_differs
        )
        if not self.skip_confirm and not self._confirm_restore(plan):
            return
        self._start_restore(include_calibration, token if include_calibration else "")

    def _start_restore(self, include_calibration: bool, token: str) -> None:
        if self.backup is None or self.comparison is None:
            return
        self._busy = True
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.result_banner.setVisible(False)
        self.result_label.setText("")
        self.status_label.setText("Restoring pages to the radio…")
        worker = _RestoreWorker(
            self.radio_factory,
            self.port,
            self.backup,
            self.comparison,
            include_other=self.include_other_checkbox.isChecked(),
            include_calibration=include_calibration,
            calibration_token=token,
            parent=self,
        )
        self.worker = worker
        worker.progressed.connect(self._on_progress)
        worker.traced.connect(self._on_traced)
        worker.succeeded.connect(self._on_restore_succeeded)
        worker.failed.connect(self._on_restore_failed)
        self._update_actions()
        worker.start()

    def _on_restore_succeeded(self, result) -> None:
        _plan, written = result
        self._busy = False
        self.status_label.setText(f"Restored and verified {written} page(s).")
        self.result_label.setText(
            f"Restored and verified {written} page(s) to the radio."
        )
        self.result_banner.setVisible(True)
        self._update_actions()

    def _on_restore_failed(self, error: str) -> None:
        self._busy = False
        self.status_label.setText("Restore failed.")
        self._show_error(f"Restore failed: {error}")
        self.result_label.setText(f"Restore failed: {error}")
        self.result_banner.setVisible(True)
        self._update_actions()

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    # -- closing -----------------------------------------------------------

    def reject(self) -> None:
        if self._is_busy():
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._is_busy():
            event.ignore()
            return
        super().closeEvent(event)
