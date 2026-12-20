"""Editing dialogs and the reusable channel form for DM32-CPS."""

from __future__ import annotations

import copy

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QTabWidget, QVBoxLayout, QWidget,
)

from ..codec import Codeplug, MAX_RX_GROUPS, MAX_TALK_GROUPS
from ..encoding import (
    APRS_REPORT_MODES, CALL_TYPES, CHANNEL_MODES, CTCSS_TENTHS, DCS_CODES,
    ENCRYPTION_KEY_LENGTHS, ENCRYPTION_KEY_TYPES, POWER_LEVELS, PTT_ID_MODES,
    RX_SQUELCH_MODES, SIGNALING_TYPES, STEPS, TX_ADMIT_ANALOG,
    TX_ADMIT_DIGITAL, encode_tone, encryption_key_length, format_mhz,
    generate_encryption_key, name_bytes, parse_key_material, parse_mhz,
)
from ..model import (
    Channel, EncryptionKey, RadioId, RxGroup, ScanList, TalkGroup, Zone,
)
from . import fieldhelp
from .widgets import (
    Cell, Column, DataTable, SearchField, TableRow, make_button, mono_font,
)


def _combo(items: list[str], current: int = 0) -> QComboBox:
    cb = QComboBox()
    cb.addItems([str(x) for x in items])
    if 0 <= current < len(items):
        cb.setCurrentIndex(current)
    return cb


def _tone_values() -> list[str]:
    vals = ["None"]
    vals += [f"{t / 10:.1f}" for t in CTCSS_TENTHS]
    vals += [f"D{c}N" for c in DCS_CODES]
    vals += [f"D{c}I" for c in DCS_CODES]
    return vals


def _tone_combo(current: str) -> QComboBox:
    cb = QComboBox()
    cb.setEditable(True)
    cb.addItems(_tone_values())
    cb.setCurrentText(current or "None")
    cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    return cb


def _row(*widgets) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    for x in widgets:
        if isinstance(x, str):
            lay.addWidget(QLabel(x))
        else:
            lay.addWidget(x)
    lay.addStretch(1)
    return w


def _dialog_header(title: str, subtitle: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(3)
    head = QLabel(title)
    head.setObjectName("DialogTitle")
    lay.addWidget(head)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("DialogSubtitle")
        sub.setWordWrap(True)
        lay.addWidget(sub)
    return w


def _error_label() -> QLabel:
    label = QLabel("")
    label.setObjectName("ErrorLabel")
    label.setWordWrap(True)
    label.setVisible(False)
    return label


def _buttons(dialog: QDialog, ok_text: str, *, default_ok: bool = True) -> QDialogButtonBox:
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                           | QDialogButtonBox.StandardButton.Cancel)
    ok = box.button(QDialogButtonBox.StandardButton.Ok)
    ok.setText(ok_text)
    cancel = box.button(QDialogButtonBox.StandardButton.Cancel)
    cancel.setText("Cancel")
    if default_ok:
        ok.setDefault(True)
        cancel.setAutoDefault(False)
    else:
        cancel.setDefault(True)
        ok.setAutoDefault(False)
    box.rejected.connect(dialog.reject)
    return box


def _form_layout(widget: QWidget, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> QFormLayout:
    form = QFormLayout(widget)
    form.setContentsMargins(*margins)
    form.setHorizontalSpacing(12)
    form.setVerticalSpacing(8)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return form


def _fit_dialog(dialog: QDialog, width: int, height: int) -> None:
    screen = QGuiApplication.primaryScreen()
    if screen is not None:
        available = screen.availableGeometry()
        width = min(width, max(dialog.minimumWidth(), int(available.width() * 0.92)))
        height = min(height, max(dialog.minimumHeight(), int(available.height() * 0.90)))
    dialog.resize(width, height)


def _make_scrollable(content: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(content)
    return scroll


class FieldError(ValueError):
    """Validation error tied to the widget that needs correction."""

    def __init__(self, message: str, field: QWidget | None = None):
        super().__init__(message)
        self.field = field


class ChannelForm(QWidget):
    """Editable channel fields shared by the channel dialog and inspector."""

    edited = Signal()

    def __init__(self, cp: Codeplug, channel: Channel, parent: QWidget | None = None,
                 *, compact: bool = False, scrollable: bool = True):
        super().__init__(parent)
        self.cp = cp
        self.channel = copy.deepcopy(channel)
        self.compact = compact
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        lay.addWidget(self.tabs)
        if compact:
            tabs = (("General", "General"), ("Tones & Signaling", "Tones"),
                    ("DMR", "DMR"), ("APRS", "APRS"))
        else:
            tabs = (("General", "General"), ("Tones & Signaling", "Tones && Signaling"),
                    ("DMR", "DMR"), ("APRS", "APRS"))
        for key, label in tabs:
            builder = {
                "General": self._general_tab,
                "Tones & Signaling": self._tones_tab,
                "DMR": self._dmr_tab,
                "APRS": self._aprs_tab,
            }[key]
            content = builder()
            page = _make_scrollable(content) if scrollable else content
            self.tabs.addTab(page, label)
        self._mode_changed()
        self._connect_watchers()
        if compact:
            for combo in self.findChildren(QComboBox):
                combo.setSizeAdjustPolicy(
                    QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(4)
                combo.setMinimumWidth(56)
                combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            for widget_type in (QLineEdit, QSpinBox):
                for widget in self.findChildren(widget_type):
                    widget.setMinimumWidth(56)
        self.load(cp, channel)

    def _connect_watchers(self) -> None:
        for w in self.findChildren(QLineEdit):
            w.textEdited.connect(self._on_edited)
        for w in self.findChildren(QComboBox):
            w.currentIndexChanged.connect(self._on_edited)
            if w.isEditable():
                w.currentTextChanged.connect(self._on_edited)
        for w in self.findChildren(QCheckBox):
            w.toggled.connect(self._on_edited)
        for w in self.findChildren(QSpinBox):
            w.valueChanged.connect(self._on_edited)

    def _on_edited(self, *_args) -> None:
        if not self._loading:
            self.edited.emit()

    def _tab_widget(self) -> QWidget:
        w = QWidget()
        return w

    def _content_form(self, widget: QWidget) -> QFormLayout:
        if self.compact:
            form = QFormLayout(widget)
            form.setContentsMargins(8, 10, 8, 10)
            form.setHorizontalSpacing(8)
            form.setVerticalSpacing(7)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            return form
        return _form_layout(widget, (14, 14, 14, 14))

    def _general_tab(self) -> QWidget:
        w = self._tab_widget()
        form = self._content_form(w)
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(16)
        self.name_edit.setPlaceholderText("Name shown on the radio (16 chars)")
        self.rx_edit = QLineEdit()
        self.rx_edit.setPlaceholderText("e.g. 146.52000")
        self.tx_edit = QLineEdit()
        self.tx_edit.setPlaceholderText("Blank = no TX frequency")
        for edit in (self.rx_edit, self.tx_edit):
            edit.setFont(mono_font())
        self.mode_cb = _combo(CHANNEL_MODES)
        self.mode_cb.currentIndexChanged.connect(self._mode_changed)
        self.power_cb = _combo(POWER_LEVELS)
        self.bw_cb = _combo(["12.5", "25"])
        self.forbid_tx = QCheckBox("Forbid transmit")
        self.lone_work = QCheckBox("Lone worker")
        self.squelch = QSpinBox()
        self.squelch.setRange(0, 15)
        self.scan_cb = QComboBox()
        self.auto_scan = QCheckBox("Auto scan")
        self.talkaround = QCheckBox("Forbid talkaround")
        self.admit_cb = QComboBox()
        self.vfo_dir = _combo(["None", "+", "-"])
        fieldhelp.add_row(form, "Name", self.name_edit, "channel.name")
        fieldhelp.add_row(form, "RX freq (MHz)" if self.compact else "RX frequency (MHz)",
                          self.rx_edit, "channel.rx_freq")
        fieldhelp.add_row(form, "TX freq (MHz)" if self.compact else "TX frequency (MHz)",
                          self.tx_edit, "channel.tx_freq")
        fieldhelp.add_row(form, "Mode" if self.compact else "Channel type",
                          self.mode_cb, "channel.mode")
        fieldhelp.add_row(form, "Power", self.power_cb, "channel.power")
        fieldhelp.add_row(form, "Bandwidth (kHz)", self.bw_cb, "channel.bandwidth")
        fieldhelp.attach(self.forbid_tx, "channel.forbid_tx")
        form.addRow("", self.forbid_tx)
        fieldhelp.attach(self.lone_work, "channel.lone_worker")
        form.addRow("", self.lone_work)
        fieldhelp.add_row(form, "Squelch (0–15)", self.squelch, "channel.squelch")
        fieldhelp.add_row(form, "Scan list", self.scan_cb, "channel.scan_list")
        fieldhelp.attach(self.auto_scan, "channel.auto_scan")
        form.addRow("", self.auto_scan)
        fieldhelp.attach(self.talkaround, "channel.forbid_talkaround")
        form.addRow("", self.talkaround)
        fieldhelp.add_row(form, "TX admit", self.admit_cb, "channel.tx_admit")
        fieldhelp.add_row(form, "VFO offset" if self.compact else "VFO offset direction",
                          self.vfo_dir, "channel.vfo_offset")
        return w

    def _tones_tab(self) -> QWidget:
        w = self._tab_widget()
        form = self._content_form(w)
        self.rx_tone_cb = _tone_combo("None")
        self.tx_tone_cb = _tone_combo("None")
        self.step_cb = _combo(STEPS)
        self.ptt_id_cb = _combo(PTT_ID_MODES)
        self.ptt_display = QCheckBox("PTT ID display")
        self.squelch_mode_cb = _combo(RX_SQUELCH_MODES)
        self.sig_type_cb = _combo(SIGNALING_TYPES)
        self.rx_sig = QSpinBox()
        self.rx_sig.setRange(0, 8)
        self.tx_sig = QSpinBox()
        self.tx_sig.setRange(0, 8)
        self.compander = QCheckBox("Compander")
        self.vox = QCheckBox("VOX")
        fieldhelp.add_row(form, "RX tone", self.rx_tone_cb, "channel.rx_tone")
        fieldhelp.add_row(form, "TX tone", self.tx_tone_cb, "channel.tx_tone")
        fieldhelp.add_row(form, "Tuning step", self.step_cb, "channel.step")
        fieldhelp.add_row(form, "PTT ID", self.ptt_id_cb, "channel.ptt_id")
        fieldhelp.attach(self.ptt_display, "channel.ptt_id_display")
        form.addRow("", self.ptt_display)
        fieldhelp.add_row(form, "RX squelch" if self.compact else "RX squelch mode",
                          self.squelch_mode_cb, "channel.rx_squelch_mode")
        fieldhelp.add_row(form, "Signaling type", self.sig_type_cb, "channel.signaling_type")
        fieldhelp.add_row(form, "RX signaling" if self.compact else "RX signaling system",
                          self.rx_sig, "channel.rx_signal")
        fieldhelp.add_row(form, "TX signaling" if self.compact else "TX signaling system",
                          self.tx_sig, "channel.tx_signal")
        fieldhelp.attach(self.compander, "channel.compander")
        form.addRow("", self.compander)
        fieldhelp.attach(self.vox, "channel.vox")
        form.addRow("", self.vox)
        return w

    def _dmr_tab(self) -> QWidget:
        w = self._tab_widget()
        form = self._content_form(w)
        self.cc = QSpinBox()
        self.cc.setRange(0, 15)
        self.slot_cb = _combo(["Slot 1", "Slot 2"])
        self.tx_contact_cb = QComboBox()
        self.rx_group_cb = QComboBox()
        self.radio_id_cb = QComboBox()
        self.encryption = QCheckBox("Encryption enabled")
        self.enc_key = QComboBox()
        self.tdma = QCheckBox("TDMA direct mode")
        self.priv_confirm = QCheckBox("Private call confirm")
        self.sd_confirm = QCheckBox("Short data confirm")
        self.emerg_ind = QCheckBox("Emergency indicator")
        self.emerg_ack = QCheckBox("Emergency ACK")
        self.emerg_sys = QSpinBox()
        self.emerg_sys.setRange(0, 31)
        fieldhelp.add_row(form, "Color code", self.cc, "channel.color_code")
        fieldhelp.add_row(form, "Time slot", self.slot_cb, "channel.time_slot")
        fieldhelp.add_row(form, "TX contact", self.tx_contact_cb, "channel.tx_contact")
        fieldhelp.add_row(form, "RX group list", self.rx_group_cb, "channel.rx_group")
        fieldhelp.add_row(form, "Radio ID", self.radio_id_cb, "channel.radio_id")
        fieldhelp.attach(self.encryption, "channel.encryption")
        form.addRow("", self.encryption)
        fieldhelp.add_row(form, "Encryption key", self.enc_key, "channel.encryption_key")
        fieldhelp.attach(self.tdma, "channel.tdma_direct")
        form.addRow("", self.tdma)
        fieldhelp.attach(self.priv_confirm, "channel.private_confirm")
        form.addRow("", self.priv_confirm)
        fieldhelp.attach(self.sd_confirm, "channel.short_data_confirm")
        form.addRow("", self.sd_confirm)
        fieldhelp.attach(self.emerg_ind, "channel.emergency_indicator")
        form.addRow("", self.emerg_ind)
        fieldhelp.attach(self.emerg_ack, "channel.emergency_ack")
        form.addRow("", self.emerg_ack)
        fieldhelp.add_row(form, "Emergency system", self.emerg_sys, "channel.emergency_system")
        self._dmr_widgets = [self.cc, self.slot_cb, self.tx_contact_cb,
                             self.rx_group_cb, self.radio_id_cb, self.encryption,
                             self.enc_key, self.tdma, self.priv_confirm,
                             self.sd_confirm, self.emerg_ind, self.emerg_ack,
                             self.emerg_sys]
        return w

    def _aprs_tab(self) -> QWidget:
        w = self._tab_widget()
        form = self._content_form(w)
        self.aprs_rx = QCheckBox("APRS receive")
        self.aprs_report = _combo(APRS_REPORT_MODES)
        self.aprs_ptt_analog = QCheckBox("Analog APRS PTT mode")
        self.aprs_ptt_digital = QCheckBox("Digital APRS PTT mode")
        self.aprs_channel = QSpinBox()
        self.aprs_channel.setRange(0, 7)
        fieldhelp.attach(self.aprs_rx, "channel.aprs_rx")
        form.addRow("", self.aprs_rx)
        fieldhelp.add_row(form, "APRS report" if self.compact else "APRS report (DMR)",
                          self.aprs_report, "channel.aprs_report")
        fieldhelp.attach(self.aprs_ptt_analog, "channel.aprs_ptt_analog")
        form.addRow("", self.aprs_ptt_analog)
        fieldhelp.attach(self.aprs_ptt_digital, "channel.aprs_ptt_digital")
        form.addRow("", self.aprs_ptt_digital)
        fieldhelp.add_row(form, "APRS channel (0–7)" if self.compact
                          else "APRS report channel (0–7)",
                          self.aprs_channel, "channel.aprs_channel")
        return w

    @staticmethod
    def _fill_ref_combo(combo: QComboBox, items: list[tuple[str, object]],
                        current: object, missing_label: str) -> None:
        combo.blockSignals(True)
        combo.clear()
        for label, data in items:
            combo.addItem(label, data)
        idx = combo.findData(current)
        if idx < 0:
            combo.addItem(missing_label, current)
            idx = combo.count() - 1
        combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    def _populate_lookups(self, c: Channel) -> None:
        scan_items = [("None", 0)] + [
            (f"{sl.number}: {sl.name}", sl.number) for sl in self.cp.scan_lists()
        ]
        self._fill_ref_combo(self.scan_cb, scan_items, c.scan_list,
                             f"{c.scan_list}: (missing)")
        contact_items = [("None", 0)] + [
            (f"{slot}: {tg.name} ({tg.dmr_id})", slot)
            for slot, tg in sorted(self.cp.talkgroups().items())
        ]
        self._fill_ref_combo(self.tx_contact_cb, contact_items, c.tx_contact,
                             f"{c.tx_contact}: (missing)")
        rx_items = [("None", 0)] + [
            (f"{slot}: {rg.name}", slot)
            for slot, rg in sorted(self.cp.rxgroups().items())
        ]
        self._fill_ref_combo(self.rx_group_cb, rx_items, c.rx_group,
                             f"{c.rx_group}: (missing)")
        rid_items = [("Default", 0)] + [
            (f"{r.index}: {r.name} ({r.dmr_id})", r.index) for r in self.cp.radio_ids()
        ]
        self._fill_ref_combo(self.radio_id_cb, rid_items, c.radio_id,
                             f"{c.radio_id}: (missing)")
        enc_items: list[tuple[str, object]] = [("None", 0)]
        for key in self.cp.encryption_keys():
            if key.type == 0:
                continue
            label = f"{key.index}: {key.name or '(unnamed)'}"
            if key.type not in ENCRYPTION_KEY_LENGTHS:
                label += f" (unknown type {key.type})"
            enc_items.append((label, key.index))
        self._fill_ref_combo(self.enc_key, enc_items, c.encryption_key,
                             f"{c.encryption_key}: (missing)")

    def load(self, cp: Codeplug, channel: Channel) -> None:
        self._loading = True
        try:
            self.cp = cp
            self.channel = copy.deepcopy(channel)
            c = self.channel
            self._populate_lookups(c)
            self.name_edit.setText(c.name)
            self.rx_edit.setText(format_mhz(c.rx_hz))
            self.tx_edit.setText(format_mhz(c.tx_hz))
            self.mode_cb.setCurrentIndex(c.mode if c.mode < len(CHANNEL_MODES) else 0)
            self.power_cb.setCurrentIndex(c.power if c.power < 3 else 2)
            self.bw_cb.setCurrentIndex(1 if c.bandwidth == 25.0 else 0)
            self.forbid_tx.setChecked(c.forbid_tx)
            self.lone_work.setChecked(c.lone_work)
            self.squelch.setValue(min(15, c.squelch))
            self.auto_scan.setChecked(c.auto_scan)
            self.talkaround.setChecked(c.forbid_talkaround)
            self._mode_changed()
            self.admit_cb.setCurrentIndex(min(c.tx_admit, self.admit_cb.count() - 1))
            self.vfo_dir.setCurrentIndex(c.vfo_offset_dir if c.vfo_offset_dir < 3 else 0)
            self.rx_tone_cb.setCurrentText(c.rx_tone or "None")
            self.tx_tone_cb.setCurrentText(c.tx_tone or "None")
            self.step_cb.setCurrentIndex(min(c.step, len(STEPS) - 1))
            self.ptt_id_cb.setCurrentIndex(min(c.ptt_id, 3))
            self.ptt_display.setChecked(c.ptt_id_display)
            self.squelch_mode_cb.setCurrentIndex(min(c.rx_squelch_mode, 3))
            self.sig_type_cb.setCurrentIndex(min(c.signaling_type, 4))
            self.rx_sig.setValue(min(8, c.rx_signal))
            self.tx_sig.setValue(min(8, c.tx_signal))
            self.compander.setChecked(c.compander)
            self.vox.setChecked(c.vox)
            self.cc.setValue(c.color_code)
            self.slot_cb.setCurrentIndex(c.timeslot if c.timeslot in (0, 1) else 0)
            self.encryption.setChecked(c.encryption)
            self.tdma.setChecked(c.tdma_direct)
            self.priv_confirm.setChecked(c.private_confirm)
            self.sd_confirm.setChecked(c.short_data_confirm)
            self.emerg_ind.setChecked(c.emerg_indicator)
            self.emerg_ack.setChecked(c.emerg_ack)
            self.emerg_sys.setValue(c.emerg_system)
            self.aprs_rx.setChecked(c.aprs_rx)
            self.aprs_report.setCurrentIndex(min(c.aprs_report, 1))
            self.aprs_ptt_analog.setChecked(c.aprs_ptt_analog)
            self.aprs_ptt_digital.setChecked(c.aprs_ptt_digital)
            self.aprs_channel.setValue(min(7, c.aprs_channel))
        finally:
            self._loading = False

    def _mode_changed(self, *_args) -> None:
        digital = bool(self.mode_cb.currentIndex() & 1)
        for w in getattr(self, "_dmr_widgets", []):
            w.setEnabled(digital)
        if hasattr(self, "admit_cb"):
            previous = self.admit_cb.currentIndex()
            items = TX_ADMIT_DIGITAL if digital else TX_ADMIT_ANALOG
            self.admit_cb.blockSignals(True)
            self.admit_cb.clear()
            self.admit_cb.addItems(items)
            if self._loading:
                self.admit_cb.setCurrentIndex(0)
            else:
                self.admit_cb.setCurrentIndex(max(0, min(previous, len(items) - 1)))
            self.admit_cb.blockSignals(False)

    def validate_channel(self) -> Channel:
        c = copy.deepcopy(self.channel)
        name = self.name_edit.text().strip()
        if not name:
            raise FieldError("Channel name is required.", self.name_edit)
        if not name.isascii():
            raise FieldError("Channel name must use printable ASCII characters.", self.name_edit)
        try:
            name_bytes(name, 16)
        except Exception as exc:  # noqa: BLE001 - surface validation detail
            raise FieldError(str(exc), self.name_edit) from None
        c.name = name
        rx_txt = self.rx_edit.text().strip()
        if not rx_txt:
            raise FieldError("RX frequency is required. Enter a value such as 146.52000 MHz.",
                             self.rx_edit)
        try:
            c.rx_hz = parse_mhz(rx_txt)
        except Exception as exc:  # noqa: BLE001
            raise FieldError(f"RX frequency: {exc}", self.rx_edit) from None
        tx_txt = self.tx_edit.text().strip()
        if tx_txt:
            try:
                c.tx_hz = parse_mhz(tx_txt)
            except Exception as exc:  # noqa: BLE001
                raise FieldError(f"TX frequency: {exc}", self.tx_edit) from None
        else:
            c.tx_hz = None
        c.mode = self.mode_cb.currentIndex()
        c.power = self.power_cb.currentIndex()
        c.bandwidth = float(self.bw_cb.currentText())
        c.forbid_tx = self.forbid_tx.isChecked()
        c.lone_work = self.lone_work.isChecked()
        c.squelch = self.squelch.value()
        c.scan_list = int(self.scan_cb.currentData())
        c.auto_scan = self.auto_scan.isChecked()
        c.forbid_talkaround = self.talkaround.isChecked()
        c.tx_admit = self.admit_cb.currentIndex()
        c.vfo_offset_dir = self.vfo_dir.currentIndex()
        rx_tone = self.rx_tone_cb.currentText().strip() or "None"
        tx_tone = self.tx_tone_cb.currentText().strip() or "None"
        try:
            encode_tone(rx_tone)
        except Exception as exc:  # noqa: BLE001
            raise FieldError(f"RX tone: {exc}", self.rx_tone_cb) from None
        try:
            encode_tone(tx_tone)
        except Exception as exc:  # noqa: BLE001
            raise FieldError(f"TX tone: {exc}", self.tx_tone_cb) from None
        c.rx_tone = rx_tone
        c.tx_tone = tx_tone
        c.step = self.step_cb.currentIndex()
        c.ptt_id = self.ptt_id_cb.currentIndex()
        c.ptt_id_display = self.ptt_display.isChecked()
        c.rx_squelch_mode = self.squelch_mode_cb.currentIndex()
        c.signaling_type = self.sig_type_cb.currentIndex()
        c.rx_signal = self.rx_sig.value()
        c.tx_signal = self.tx_sig.value()
        c.compander = self.compander.isChecked()
        c.vox = self.vox.isChecked()
        c.color_code = self.cc.value()
        c.timeslot = self.slot_cb.currentIndex()
        c.tx_contact = int(self.tx_contact_cb.currentData())
        c.rx_group = int(self.rx_group_cb.currentData())
        c.radio_id = int(self.radio_id_cb.currentData())
        c.encryption = self.encryption.isChecked()
        c.encryption_key = int(self.enc_key.currentData())
        c.tdma_direct = self.tdma.isChecked()
        c.private_confirm = self.priv_confirm.isChecked()
        c.short_data_confirm = self.sd_confirm.isChecked()
        c.emerg_indicator = self.emerg_ind.isChecked()
        c.emerg_ack = self.emerg_ack.isChecked()
        c.emerg_system = self.emerg_sys.value()
        c.aprs_rx = self.aprs_rx.isChecked()
        c.aprs_report = self.aprs_report.currentIndex()
        c.aprs_ptt_analog = self.aprs_ptt_analog.isChecked()
        c.aprs_ptt_digital = self.aprs_ptt_digital.isChecked()
        c.aprs_channel = self.aprs_channel.value()
        if not c.digital:
            # Analog records keep whatever selector is stored on the radio;
            # the DMR selector below is disabled and not meaningful for them.
            c.tx_contact = self.cp._get_tx_contact(c.number)
        return c

    def focus_field(self, widget: QWidget) -> None:
        page = widget
        while page is not None and page.parentWidget() is not self.tabs:
            page = page.parentWidget()
        if page is not None:
            self.tabs.setCurrentWidget(page)
        scroll = self.tabs.currentWidget()
        if isinstance(scroll, QScrollArea):
            scroll.ensureWidgetVisible(widget)
        widget.setFocus(Qt.FocusReason.OtherFocusReason)
        if isinstance(widget, QLineEdit):
            widget.selectAll()


class ChannelDialog(QDialog):
    def __init__(self, parent, cp: Codeplug, channel: Channel, *, is_new: bool = False):
        super().__init__(parent)
        self._form = ChannelForm(cp, channel, self, compact=False, scrollable=True)
        self.setWindowTitle(f"Channel {channel.number} - {channel.display_name()}")
        self.setMinimumSize(560, 460)
        _fit_dialog(self, 700, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        title = "Add channel" if is_new else f"Channel {channel.number}"
        subtitle = f"New channel {channel.number}" if is_new else channel.display_name()
        lay.addWidget(_dialog_header(title, subtitle))
        lay.addWidget(self._form, 1)
        self.error_label = _error_label()
        lay.addWidget(self.error_label)
        self.buttons = _buttons(self, "Add channel" if is_new else "Save changes")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        form = self.__dict__.get("_form")
        if form is not None and hasattr(form, name):
            return getattr(form, name)
        raise AttributeError(name)

    @property
    def channel(self) -> Channel:
        return self._form.channel

    @channel.setter
    def channel(self, value: Channel) -> None:
        self._form.channel = value

    def _show_error(self, message: str, field: QWidget | None) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        if field is not None:
            self._form.focus_field(field)

    def _accept(self) -> None:
        try:
            channel = self._form.validate_channel()
        except FieldError as exc:
            self._show_error(str(exc), exc.field)
            return
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc), None)
            return
        self._form.channel = channel
        self.error_label.setVisible(False)
        self.accept()


class KeyMaterialEdit(QWidget):
    """Masked hex key-material entry with reveal and CSPRNG generation."""

    def __init__(self, key_type: int = 0, parent=None):
        super().__init__(parent)
        self._type = int(key_type)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setFont(mono_font())
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setAccessibleName("Key material")
        self.show_box = QCheckBox("Show")
        self.show_box.toggled.connect(self._toggle_echo)
        self.gen_btn = QPushButton("Generate random")
        self.gen_btn.setToolTip("Generate cryptographically random key material")
        self.gen_btn.clicked.connect(lambda _checked=False: self.generate())
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.show_box)
        lay.addWidget(self.gen_btn)
        self.set_type(key_type)

    def _toggle_echo(self, checked: bool):
        self.edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)

    def set_type(self, key_type: int):
        self._type = int(key_type)
        length = encryption_key_length(self._type) if self._type in ENCRYPTION_KEY_LENGTHS else 0
        enabled = length > 0
        self.edit.setEnabled(enabled)
        self.show_box.setEnabled(enabled)
        self.gen_btn.setEnabled(enabled)
        self.edit.setPlaceholderText(
            f"{length} bytes ({length * 2} hex digits)" if enabled else "No key material"
        )

    def set_text(self, text: str):
        self.edit.setText(text)

    def text(self) -> str:
        return self.edit.text()

    def set_material(self, data: bytes, key_type: int):
        self.set_type(key_type)
        self.edit.setText(bytes(data).hex())

    def material(self, key_type: int | None = None) -> bytes:
        kt = self._type if key_type is None else int(key_type)
        length = encryption_key_length(kt)
        if length == 0:
            if self.edit.text().strip():
                raise ValueError("Key material is not used for an Off key")
            return b""
        return parse_key_material(self.edit.text(), length)

    def generate(self, key_type: int | None = None) -> bytes:
        kt = self._type if key_type is None else int(key_type)
        self.set_type(kt)
        data = generate_encryption_key(kt)
        self.edit.setText(data.hex())
        return data


class EncryptionKeyDialog(QDialog):
    def __init__(self, parent, key: EncryptionKey, *, is_new: bool = False,
                 free_slots: list[int] | None = None):
        super().__init__(parent)
        self.key = copy.deepcopy(key)
        self.is_new = is_new
        self.setWindowTitle("Add encryption key" if is_new else f"Edit encryption key {key.index}")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)
        lay.addWidget(_dialog_header(
            "Add encryption key" if is_new else f"Edit encryption key {key.index}",
            "DMR encryption key slot stored in the codeplug.",
        ))
        form_widget = QWidget()
        form = _form_layout(form_widget)
        self._slot = key.index
        if is_new:
            self.slot_cb = QComboBox()
            for slot in (free_slots or [key.index]):
                self.slot_cb.addItem(str(slot), slot)
            idx = self.slot_cb.findData(key.index)
            if idx >= 0:
                self.slot_cb.setCurrentIndex(idx)
            self.slot_cb.currentIndexChanged.connect(self._slot_changed)
            fieldhelp.add_row(form, "Slot", self.slot_cb, "encryption.slot")
        else:
            self.slot_cb = None
            slot_value = QLabel(str(key.index))
            fieldhelp.add_row(form, "Slot", slot_value, "encryption.slot")
        self.name_edit = QLineEdit(key.name)
        self.name_edit.setMaxLength(10)
        fieldhelp.add_row(form, "Name (max 10 chars)", self.name_edit, "encryption.name")
        current_type = key.type if 0 <= key.type < len(ENCRYPTION_KEY_TYPES) else 0
        self.type_cb = _combo(ENCRYPTION_KEY_TYPES, current_type)
        fieldhelp.add_row(form, "Type", self.type_cb, "encryption.type")
        self.id_spin = QSpinBox()
        self.id_spin.setRange(1, 255)
        self.id_spin.setValue(key.key_id if 1 <= key.key_id <= 255 else key.index)
        fieldhelp.add_row(form, "Encryption ID (1–255)", self.id_spin, "encryption.key_id")
        self.material = KeyMaterialEdit(current_type)
        if current_type != 0 and key.key:
            self.material.set_material(key.key, current_type)
        fieldhelp.add_row(form, "Key material", self.material, "encryption.material")
        fieldhelp.attach(self.material.edit, "encryption.material")
        fieldhelp.attach(self.material.show_box, "encryption.show_material")
        lay.addWidget(form_widget)
        hint = QLabel("Key material is stored unencrypted in .data files and backups.")
        hint.setObjectName("HintLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.error_label = _error_label()
        lay.addWidget(self.error_label)
        self._last_type = current_type
        self.type_cb.currentIndexChanged.connect(self._type_changed)
        self.buttons = _buttons(self, "Add key" if is_new else "Save changes")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def _slot_changed(self, _index: int):
        new_slot = int(self.slot_cb.currentData())
        old_slot = self._slot
        if self.id_spin.value() == old_slot:
            self.id_spin.setValue(new_slot)
        if self.name_edit.text().strip() == f"Key {old_slot}":
            self.name_edit.setText(f"Key {new_slot}")
        self._slot = new_slot

    def _type_changed(self, index: int):
        if index == self._last_type:
            return
        self._last_type = index
        self.material.set_type(index)
        self.material.set_text("")

    def _show_error(self, message: str, field: QWidget | None) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        if field is not None:
            field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _accept(self):
        try:
            index = int(self.slot_cb.currentData()) if self.slot_cb is not None else self.key.index
            key_type = self.type_cb.currentIndex()
            if key_type == 0:
                if self.is_new:
                    raise FieldError("Choose a key type for the new key.", self.type_cb)
                self.key = EncryptionKey(index=index, key_id=0, name="", type=0, key=b"")
            else:
                name = self.name_edit.text().strip()
                if not name:
                    raise FieldError("Name is required.", self.name_edit)
                try:
                    name_bytes(name, 10)
                except Exception as exc:  # noqa: BLE001
                    raise FieldError(str(exc), self.name_edit) from None
                key_id = self.id_spin.value()
                if not 1 <= key_id <= 255:
                    raise FieldError("Encryption ID must be 1..255.", self.id_spin)
                try:
                    material = self.material.material(key_type)
                except Exception as exc:  # noqa: BLE001
                    raise FieldError(str(exc), self.material.edit) from None
                self.key = EncryptionKey(index=index, key_id=key_id, name=name,
                                         type=key_type, key=material)
        except FieldError as exc:
            self._show_error(str(exc), exc.field)
            return
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc), None)
            return
        self.accept()


class RotateKeyDialog(QDialog):
    def __init__(self, parent, key: EncryptionKey, used_by: list[str]):
        super().__init__(parent)
        self.key = copy.deepcopy(key)
        self.setWindowTitle(f"Rotate encryption key {key.index}")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)
        type_name = ENCRYPTION_KEY_TYPES[key.type]
        lay.addWidget(_dialog_header(
            f"Rotate encryption key {key.index}",
            f"Slot {key.index} · {key.name} · {type_name} (ID {key.key_id})",
        ))
        self.usage_label = QLabel(
            "Used by channels: " + (", ".join(used_by) if used_by else "none")
        )
        lay.addWidget(self.usage_label)
        warning = QLabel(
            "Replaces the key material in place. Channels using this slot switch to the "
            "new key; slot, name, type and ID stay unchanged."
        )
        warning.setWordWrap(True)
        warning.setObjectName("HintLabel")
        lay.addWidget(warning)
        form_widget = QWidget()
        form = _form_layout(form_widget)
        self.material = KeyMaterialEdit(key.type)
        self.material.generate(key.type)
        fieldhelp.add_row(form, "New key material", self.material, "encryption.new_material")
        fieldhelp.attach(self.material.edit, "encryption.new_material")
        fieldhelp.attach(self.material.show_box, "encryption.show_material")
        lay.addWidget(form_widget)
        self.error_label = _error_label()
        lay.addWidget(self.error_label)
        self.buttons = _buttons(self, "Rotate key")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def material_bytes(self) -> bytes:
        return self.material.material(self.key.type)

    def _accept(self):
        try:
            material = self.material_bytes()
            if not material:
                raise FieldError("Key material is required.", self.material.edit)
        except FieldError as exc:
            self.error_label.setText(str(exc))
            self.error_label.setVisible(True)
            if exc.field:
                exc.field.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        except Exception as exc:  # noqa: BLE001
            self.error_label.setText(str(exc))
            self.error_label.setVisible(True)
            self.material.edit.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.accept()


class _DualList(QWidget):
    """Left available items, right ordered selection with add/remove/up/down."""

    def __init__(self, parent=None, left_title="Available", right_title="Selected"):
        super().__init__(parent)
        self.left_title = left_title
        self.right_title = right_title
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        right_col = QVBoxLayout()
        right_col.setSpacing(6)
        l1 = QLabel(left_title)
        l1.setObjectName("SectionTitle")
        self.left_count = QLabel("")
        self.left_count.setObjectName("Muted")
        l1_row = QHBoxLayout()
        l1_row.addWidget(l1)
        l1_row.addStretch(1)
        l1_row.addWidget(self.left_count)
        l2 = QLabel(right_title)
        l2.setObjectName("SectionTitle")
        self.right_count = QLabel("")
        self.right_count.setObjectName("Muted")
        l2_row = QHBoxLayout()
        l2_row.addWidget(l2)
        l2_row.addStretch(1)
        l2_row.addWidget(self.right_count)
        self.filter_edit = SearchField("Filter available…")
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.filter_edit.returnPressed.connect(self._add_first_visible)
        fieldhelp.attach(self.filter_edit, "list.filter")
        self.left = QListWidget()
        self.left.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.left.setAccessibleName(left_title)
        fieldhelp.attach(self.left, "list.available")
        fieldhelp.attach(self.left.viewport(), "list.available")
        self.right = QListWidget()
        self.right.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.right.setAccessibleName(right_title)
        fieldhelp.attach(self.right, "list.selected")
        fieldhelp.attach(self.right.viewport(), "list.selected")
        left_col.addLayout(l1_row)
        left_col.addWidget(self.filter_edit)
        left_col.addWidget(self.left, 1)
        right_col.addLayout(l2_row)
        right_col.addSpacing(self.filter_edit.sizeHint().height() + 6)
        right_col.addWidget(self.right, 1)
        mid = QVBoxLayout()
        mid.setSpacing(6)
        mid.addStretch(1)
        self.add_btn = make_button("Add →", tooltip="Add selected items to the list")
        self.remove_btn = make_button("← Remove", tooltip="Move selected items back to available")
        self.up_btn = make_button("Move Up", tooltip="Move the selected item up")
        self.down_btn = make_button("Move Down", tooltip="Move the selected item down")
        for b in (self.add_btn, self.remove_btn, self.up_btn, self.down_btn):
            b.setMinimumWidth(104)
            mid.addWidget(b)
        mid.addStretch(1)
        lay.addLayout(left_col, 1)
        lay.addLayout(mid)
        lay.addLayout(right_col, 1)
        self.add_btn.clicked.connect(self._add)
        self.remove_btn.clicked.connect(self._remove)
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))
        self.left.itemDoubleClicked.connect(lambda _: self._add())
        self.right.itemDoubleClicked.connect(lambda _: self._remove())
        self.left.model().rowsInserted.connect(self._update_counts)
        self.left.model().rowsRemoved.connect(self._update_counts)
        self.right.model().rowsInserted.connect(self._update_counts)
        self.right.model().rowsRemoved.connect(self._update_counts)
        self.left.itemSelectionChanged.connect(self._update_counts)
        self.right.itemSelectionChanged.connect(self._update_counts)
        self.right.currentRowChanged.connect(self._update_counts)
        self._update_counts()

    @staticmethod
    def _make_item(label: str, data) -> QListWidgetItem:
        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, data)
        item.setToolTip(label)
        return item

    def set_items(self, available: list[tuple[str, object]], selected: list[tuple[str, object]]):
        self.left.clear()
        self.right.clear()
        for label, data in available:
            self.left.addItem(self._make_item(label, data))
        for label, data in selected:
            self.right.addItem(self._make_item(label, data))
        self._apply_filter()

    def add_right_item(self, label: str, data) -> None:
        self.right.addItem(self._make_item(label, data))
        self.right.setCurrentRow(self.right.count() - 1)
        self._update_counts()

    def _visible_left_items(self) -> list[QListWidgetItem]:
        return [self.left.item(i) for i in range(self.left.count())
                if not self.left.item(i).isHidden()]

    def _apply_filter(self, *_args) -> None:
        needle = self.filter_edit.text().strip().casefold()
        for i in range(self.left.count()):
            item = self.left.item(i)
            item.setHidden(bool(needle) and needle not in item.text().casefold())
        self._update_counts()

    def _update_counts(self, *_args) -> None:
        total = self.left.count()
        visible = len(self._visible_left_items())
        if self.filter_edit.text().strip():
            self.left_count.setText(f"{visible} of {total}")
        else:
            self.left_count.setText(str(total))
        self.right_count.setText(str(self.right.count()))
        has_left = bool(self.left.selectedItems())
        has_right = bool(self.right.selectedItems())
        self.add_btn.setEnabled(has_left)
        self.remove_btn.setEnabled(has_right)
        row = self.right.currentRow()
        self.up_btn.setEnabled(has_right and row > 0)
        self.down_btn.setEnabled(has_right and 0 <= row < self.right.count() - 1)

    def _add_first_visible(self) -> None:
        items = self._visible_left_items()
        if items:
            self.left.clearSelection()
            items[0].setSelected(True)
            self.left.setCurrentItem(items[0])
            self._add()

    def _add(self):
        selected = self.left.selectedItems()
        for item in selected:
            row = self.left.row(item)
            self.left.takeItem(row)
            self.right.addItem(item)
        if self.right.count():
            self.right.setCurrentRow(self.right.count() - 1)
        self._apply_filter()
        self._update_counts()
        self.right.setFocus(Qt.FocusReason.OtherFocusReason)

    def _remove(self):
        selected = self.right.selectedItems()
        for item in selected:
            row = self.right.row(item)
            self.right.takeItem(row)
            self.left.addItem(item)
        self._sort_left()
        self._apply_filter()
        self._update_counts()
        self.left.setFocus(Qt.FocusReason.OtherFocusReason)

    def _sort_left(self):
        items = []
        while self.left.count():
            items.append(self.left.takeItem(0))
        items.sort(key=lambda it: (it.data(Qt.ItemDataRole.UserRole)
                                   if isinstance(it.data(Qt.ItemDataRole.UserRole), (int, float))
                                   else 0, it.text().casefold()))
        for it in items:
            self.left.addItem(it)
        self._apply_filter()

    def _move(self, delta: int):
        row = self.right.currentRow()
        new = row + delta
        if row < 0 or not (0 <= new < self.right.count()):
            return
        item = self.right.takeItem(row)
        self.right.insertItem(new, item)
        self.right.setCurrentRow(new)
        self.right.setFocus(Qt.FocusReason.OtherFocusReason)
        self._update_counts()

    def selected_data(self) -> list:
        return [self.right.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.right.count())]


def _channel_choices(cp: Codeplug) -> list[tuple[str, int]]:
    return [(f"{c.number}: {c.name}" if c.name else f"{c.number}", c.number)
            for c in cp.channels()]


class ZoneDialog(QDialog):
    def __init__(self, parent, cp: Codeplug, zone: Zone | None = None):
        super().__init__(parent)
        self.cp = cp
        self.zone = copy.deepcopy(zone) if zone else Zone(number=cp.zone_count + 1, name="")
        self.is_new = zone is None
        self.setWindowTitle("Add zone" if self.is_new else f"Edit zone {zone.number}")
        self.setMinimumSize(540, 420)
        _fit_dialog(self, 740, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(_dialog_header(
            "Add zone" if self.is_new else f"Edit zone {zone.number}",
            "Zones group channels into ordered lists on the radio.",
        ))
        form_widget = QWidget()
        form = _form_layout(form_widget)
        self.name_edit = QLineEdit(self.zone.name or (f"Zone {self.zone.number}" if self.is_new else ""))
        self.name_edit.setMaxLength(16)
        self.name_edit.setPlaceholderText("Zone name (16 chars)")
        fieldhelp.add_row(form, "Zone name", self.name_edit, "zone.name")
        lay.addWidget(form_widget)
        self.dual = _DualList(left_title="Available channels", right_title="Channels in zone (ordered)")
        selected_ids = self.zone.members if not self.is_new else []
        choices = _channel_choices(cp)
        selected = [(label, num) for label, num in choices if num in selected_ids]
        selected.sort(key=lambda kv: selected_ids.index(kv[1]))
        available = [(label, num) for label, num in choices if num not in selected_ids]
        self.dual.set_items(available, selected)
        lay.addWidget(self.dual, 1)
        self.error_label = _error_label()
        lay.addWidget(self.error_label)
        self.buttons = _buttons(self, "Add zone" if self.is_new else "Save zone")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def _accept(self):
        name = self.name_edit.text().strip()
        if not name:
            self.error_label.setText("Zone name is required.")
            self.error_label.setVisible(True)
            self.name_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.zone.name = name
        self.zone.members = [int(x) for x in self.dual.selected_data()]
        self.accept()


class ScanDialog(QDialog):
    def __init__(self, parent, cp: Codeplug, scan: ScanList | None = None):
        super().__init__(parent)
        from ..encoding import SCAN_CTC_MODES, SCAN_TX_MODES
        self.cp = cp
        self.is_new = scan is None
        self.scan = copy.deepcopy(scan) if scan else ScanList(
            number=cp.scan_count + 1, name="", opts=bytes.fromhex("0306000100000000000a007f"))
        self.setWindowTitle("Add scan list" if self.is_new else f"Edit scan list {scan.number}")
        self.setMinimumSize(540, 440)
        _fit_dialog(self, 760, 590)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(_dialog_header(
            "Add scan list" if self.is_new else f"Edit scan list {scan.number}",
            "Scan lists select up to 16 channels the radio scans in order.",
        ))
        form_widget = QWidget()
        form = _form_layout(form_widget)
        self.name_edit = QLineEdit(self.scan.name or (f"Scan List {self.scan.number}" if self.is_new else ""))
        self.name_edit.setMaxLength(11)
        self.ctc_cb = _combo(SCAN_CTC_MODES, self.scan.ctc_mode if self.scan.ctc_mode < len(SCAN_CTC_MODES) else 0)
        self.tx_cb = _combo(SCAN_TX_MODES, self.scan.tx_mode if self.scan.tx_mode < len(SCAN_TX_MODES) else 0)
        self.hang = QSpinBox()
        self.hang.setRange(0, 255)
        self.hang.setValue(self.scan.hang_time)
        fieldhelp.add_row(form, "Scan list name", self.name_edit, "scan.name")
        fieldhelp.add_row(form, "CTC scan mode", self.ctc_cb, "scan.ctc_mode")
        fieldhelp.add_row(form, "Scan TX mode", self.tx_cb, "scan.tx_mode")
        fieldhelp.add_row(form, "Hang time (×5 units)", self.hang, "scan.hang_time")
        lay.addWidget(form_widget)
        self.dual = _DualList(left_title="Available channels",
                              right_title="Scan members (max 16, ordered)")
        choices = _channel_choices(cp)
        selected_ids = self.scan.members if not self.is_new else []
        selected = [(label, num) for label, num in choices if num in selected_ids]
        selected.sort(key=lambda kv: selected_ids.index(kv[1]))
        available = [(label, num) for label, num in choices if num not in selected_ids]
        self.dual.set_items(available, selected)
        lay.addWidget(self.dual, 1)
        self.error_label = _error_label()
        lay.addWidget(self.error_label)
        self.buttons = _buttons(self, "Add scan list" if self.is_new else "Save changes")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def _accept(self):
        name = self.name_edit.text().strip()
        if not name:
            self.error_label.setText("Scan list name is required.")
            self.error_label.setVisible(True)
            self.name_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        members = [int(x) for x in self.dual.selected_data()]
        if len(members) > 16:
            self.error_label.setText("A scan list can have at most 16 channels. "
                                     "Remove some members before saving.")
            self.error_label.setVisible(True)
            self.dual.right.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.scan.name = name
        self.scan.members = members
        opts = bytearray(self.scan.opts)
        opts[0] = ((self.tx_cb.currentIndex() & 0x0F) << 4) | (self.ctc_cb.currentIndex() & 0x0F)
        opts[1] = self.hang.value()
        self.scan.opts = bytes(opts)
        self.accept()


class TalkGroupDialog(QDialog):
    def __init__(self, parent, cp: Codeplug, tg: TalkGroup | None = None):
        super().__init__(parent)
        self.cp = cp
        self.is_new = tg is None
        if tg is None:
            used = set(cp.talkgroups())
            slot = next((k for k in range(1, MAX_TALK_GROUPS + 1) if k not in used), 1)
            tg = TalkGroup(slot=slot, name="", dmr_id=1, call_type=4)
        self.tg = copy.deepcopy(tg)
        self.setWindowTitle("Add talk group / contact" if self.is_new else f"Edit contact slot {tg.slot}")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(_dialog_header(
            "Add talk group / contact" if self.is_new else f"Edit contact slot {tg.slot}",
            "Digital contacts are used as TX contacts by DMR channels.",
        ))
        form_widget = QWidget()
        form = _form_layout(form_widget)
        self.slot = QSpinBox()
        self.slot.setRange(1, MAX_TALK_GROUPS)
        self.slot.setValue(self.tg.slot)
        self.slot.setEnabled(self.is_new)
        self.name_edit = QLineEdit(self.tg.name)
        self.name_edit.setMaxLength(16)
        self.id_spin = QSpinBox()
        self.id_spin.setRange(0, 16777215)
        self.id_spin.setValue(self.tg.dmr_id)
        self.type_cb = _combo(CALL_TYPES, max(0, min(2, self.tg.call_type - 3)))
        fieldhelp.add_row(form, "Slot (1–800)", self.slot, "contact.slot")
        fieldhelp.add_row(form, "Name", self.name_edit, "contact.name")
        fieldhelp.add_row(form, "DMR ID", self.id_spin, "contact.dmr_id")
        fieldhelp.add_row(form, "Call type", self.type_cb, "contact.call_type")
        lay.addWidget(form_widget)
        self.error_label = _error_label()
        lay.addWidget(self.error_label)
        self.buttons = _buttons(self, "Add contact" if self.is_new else "Save contact")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def _accept(self):
        name = self.name_edit.text().strip()
        if not name:
            self.error_label.setText("Name is required.")
            self.error_label.setVisible(True)
            self.name_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.tg.slot = self.slot.value()
        self.tg.name = name
        self.tg.dmr_id = self.id_spin.value()
        self.tg.call_type = self.type_cb.currentIndex() + 3
        self.accept()


class RxGroupDialog(QDialog):
    def __init__(self, parent, cp: Codeplug, rg: RxGroup | None = None):
        super().__init__(parent)
        self.cp = cp
        self.is_new = rg is None
        if rg is None:
            used = set(cp.rxgroups())
            slot = next((k for k in range(1, MAX_RX_GROUPS + 1) if k not in used), 1)
            rg = RxGroup(slot=slot, name="", members=[])
        self.rg = copy.deepcopy(rg)
        self.setWindowTitle("Add RX group list" if self.is_new else f"Edit RX group list {rg.slot}")
        self.setMinimumSize(540, 440)
        _fit_dialog(self, 760, 580)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(_dialog_header(
            "Add RX group list" if self.is_new else f"Edit RX group list {rg.slot}",
            "RX group lists store DMR IDs that a channel listens to.",
        ))
        form_widget = QWidget()
        form = _form_layout(form_widget)
        self.slot = QSpinBox()
        self.slot.setRange(1, MAX_RX_GROUPS)
        self.slot.setValue(self.rg.slot)
        self.slot.setEnabled(self.is_new)
        self.name_edit = QLineEdit(self.rg.name)
        self.name_edit.setMaxLength(11)
        fieldhelp.add_row(form, "Slot (1–32)", self.slot, "rxgroup.slot")
        fieldhelp.add_row(form, "Name", self.name_edit, "rxgroup.name")
        lay.addWidget(form_widget)
        self.dual = _DualList(left_title="Talk groups", right_title="Members (DMR IDs, ordered)")
        tgs = cp.talkgroups()
        by_id = {t.dmr_id: t.name for t in tgs.values()}
        member_ids = list(self.rg.members) if not self.is_new else []
        selected = []
        for mid in member_ids:
            label = f"{by_id[mid]} ({mid})" if mid in by_id else f"ID {mid}"
            selected.append((label, mid))
        available = [(f"{t.name} ({t.dmr_id})", t.dmr_id)
                     for t in sorted(tgs.values(), key=lambda x: x.name)
                     if t.dmr_id not in member_ids]
        self.dual.set_items(available, selected)
        lay.addWidget(self.dual, 1)
        raw_row = _row("Add custom DMR ID:", self._raw_edit(), self._raw_add_btn())
        lay.addWidget(raw_row)
        self.error_label = _error_label()
        lay.addWidget(self.error_label)
        self.buttons = _buttons(self, "Add RX group list" if self.is_new else "Save changes")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def _raw_edit(self):
        self.raw_id = QLineEdit()
        self.raw_id.setPlaceholderText("e.g. 3108")
        self.raw_id.setMaximumWidth(150)
        fieldhelp.attach(self.raw_id, "rxgroup.raw_id")
        return self.raw_id

    def _raw_add_btn(self):
        b = QPushButton("Add ID")
        b.clicked.connect(self._add_raw)
        return b

    def _add_raw(self):
        text = self.raw_id.text().strip()
        if not text.isdigit():
            self.error_label.setText("Enter a numeric DMR ID.")
            self.error_label.setVisible(True)
            self.raw_id.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        mid = int(text)
        if not 1 <= mid <= 16776415:
            self.error_label.setText("DMR ID must be 1..16776415.")
            self.error_label.setVisible(True)
            self.raw_id.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        if mid in self.dual.selected_data():
            self.error_label.setText(f"DMR ID {mid} is already in the member list.")
            self.error_label.setVisible(True)
            self.raw_id.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.error_label.setVisible(False)
        self.dual.add_right_item(f"ID {mid}", mid)
        self.raw_id.clear()

    def _accept(self):
        name = self.name_edit.text().strip()
        if not name:
            self.error_label.setText("Name is required.")
            self.error_label.setVisible(True)
            self.name_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        members = [int(x) for x in self.dual.selected_data()]
        if len(members) > 32:
            self.error_label.setText("At most 32 members are allowed per RX group.")
            self.error_label.setVisible(True)
            self.dual.right.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.rg.slot = self.slot.value()
        self.rg.name = name
        self.rg.members = members
        self.accept()


class RadioIdDialog(QDialog):
    def __init__(self, parent, rid: RadioId | None = None):
        super().__init__(parent)
        self.is_new = rid is None
        self.rid = copy.deepcopy(rid) if rid else RadioId()
        self.setWindowTitle("Add radio ID" if self.is_new else f"Edit radio ID {rid.index}")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(_dialog_header(
            "Add radio ID" if self.is_new else f"Edit radio ID {rid.index}",
            "Radio IDs identify this radio on the air.",
        ))
        form_widget = QWidget()
        form = _form_layout(form_widget)
        self.name_edit = QLineEdit(self.rid.name)
        self.name_edit.setMaxLength(12)
        self.id_spin = QSpinBox()
        self.id_spin.setRange(1, 16776415)
        self.id_spin.setValue(self.rid.dmr_id if self.rid.dmr_id else 1)
        fieldhelp.add_row(form, "Name", self.name_edit, "radio_id.name")
        fieldhelp.add_row(form, "DMR ID", self.id_spin, "radio_id.dmr_id")
        lay.addWidget(form_widget)
        self.error_label = _error_label()
        lay.addWidget(self.error_label)
        self.buttons = _buttons(self, "Add radio ID" if self.is_new else "Save radio ID")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def _accept(self):
        name = self.name_edit.text().strip()
        if not name:
            self.error_label.setText("Name is required.")
            self.error_label.setVisible(True)
            self.name_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.rid.name = name
        self.rid.dmr_id = self.id_spin.value()
        self.accept()


class WriteConfirmDialog(QDialog):
    def __init__(self, parent, plan):
        super().__init__(parent)
        self.plan = plan
        count = len(plan.items)
        self.setWindowTitle("Write codeplug to radio")
        self.setMinimumSize(520, 420)
        _fit_dialog(self, 620, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(_dialog_header(
            "Confirm write to radio",
            plan.summary(),
        ))
        info = QLabel(
            "Only pages that differ from the radio are written. Each page is read back "
            "and compared after writing; calibration pages are never touched."
        )
        info.setObjectName("HintLabel")
        info.setWordWrap(True)
        lay.addWidget(info)
        table = DataTable([
            Column("Tag", width=100, mono=True),
            Column("Address", width=130, mono=True),
            Column("Change", stretch=True),
        ])
        rows = [
            TableRow(key=i, cells=[
                Cell(f"0x{item.tag:02x}"),
                Cell(f"0x{item.address:06x}"),
                Cell("Update existing page" if item.kind == "update" else "Write new page"),
            ])
            for i, item in enumerate(plan.items)
        ]
        table.set_rows(rows, selected_key=None)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay.addWidget(table, 1)
        warning_frame = QFrame()
        warning_frame.setObjectName("WarningCallout")
        wl = QHBoxLayout(warning_frame)
        wl.setContentsMargins(10, 8, 10, 8)
        warn = QLabel(
            "Keep the radio powered on and the cable connected while writing. "
            "Do not disconnect or power off the radio until verification finishes. "
            "This program is unofficial and comes with no warranty. Each Read from "
            "Radio saves a snapshot you can restore with File → Open Snapshot."
        )
        warn.setWordWrap(True)
        wl.addWidget(warn)
        lay.addWidget(warning_frame)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(f"Write {count} page{'s' if count != 1 else ''}" if count else "Write")
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("Cancel")
        # Safe default: Enter cancels rather than starting a radio write.
        cancel.setDefault(True)
        ok.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
