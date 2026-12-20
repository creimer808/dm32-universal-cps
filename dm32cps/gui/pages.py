"""Content pages shown in the DM32-CPS main window."""

from __future__ import annotations

import copy
import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QSplitter,
    QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from .. import protocol as p
from ..codec import Codeplug
from ..csvio import (
    export_channels_csv, export_talkgroups_csv, import_channels_csv,
    import_talkgroups_csv,
)
from ..encoding import (
    AUTO_POWER_OFF, CALL_TYPES, CHANNEL_MODES, COLORS, DATE_FORMATS,
    DISTANCE_UNITS, ENCRYPTION_KEY_LENGTHS, ENCRYPTION_KEY_TYPES, GPS_MODES,
    KEY_FUNCTIONS, POWER_LEVELS, POWER_ON_SCREENS, POWER_SAVE, SCAN_CTC_MODES,
    SCAN_TX_MODES, SPEED_UNITS, TAIL_MODES, TBST_TONES, UTC_ZONES,
)
from ..model import Channel, EncryptionKey
from . import fieldhelp, icons
from .channel_inspector import ChannelInspector
from .dialogs import (
    ChannelDialog, EncryptionKeyDialog, FieldError, RadioIdDialog,
    RotateKeyDialog, RxGroupDialog, ScanDialog, TalkGroupDialog, ZoneDialog,
)
from .theme import ThemeManager, ui_scale
from .widgets import (
    ApplyBar, Cell, Column, DataTable, EmptyState, NoticeBar, SearchField,
    TableRow, icon_button, make_button, mono_font, repolish,
)

_UNSET = object()


def _page_header(title: str) -> tuple[QWidget, QLabel]:
    w = QWidget()
    hl = QHBoxLayout(w)
    hl.setContentsMargins(0, 0, 0, 0)
    hl.setSpacing(8)
    title_label = QLabel(title)
    title_label.setObjectName("PageTitle")
    count_label = QLabel("")
    count_label.setObjectName("PageCount")
    hl.addWidget(title_label)
    hl.addWidget(count_label)
    hl.addStretch(1)
    return w, count_label


def _menu_action(menu, icon_name: str, text: str):
    act = menu.addAction(text)
    icons.bind_icon(act, icon_name)
    return act


def _menu_button(text: str, icon_name: str, menu, tooltip: str = "") -> QToolButton:
    btn = QToolButton()
    btn.setObjectName("MenuButton")
    btn.setText(text)
    icons.bind_icon(btn, icon_name)
    btn.setIconSize(QSize(16, 16))
    btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    btn.setMenu(menu)
    if tooltip:
        btn.setToolTip(tooltip)
    return btn


def _form_section(parent_layout: QVBoxLayout, title: str) -> QFormLayout:
    label = QLabel(title)
    label.setObjectName("FormSectionTitle")
    parent_layout.addWidget(label)
    body = QWidget()
    form = QFormLayout(body)
    form.setContentsMargins(0, 0, 0, 0)
    form.setHorizontalSpacing(12)
    form.setVerticalSpacing(8)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    parent_layout.addWidget(body)
    parent_layout.addSpacing(2)
    return form


def _checkbox_grid(pairs: list[tuple[str, QCheckBox]], columns: int = 2) -> QWidget:
    w = QWidget()
    grid = QGridLayout(w)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(16)
    grid.setVerticalSpacing(6)
    for i, (label, cb) in enumerate(pairs):
        cb.setText(label)
        grid.addWidget(cb, i // columns, i % columns)
    for c in range(columns):
        grid.setColumnStretch(c, 1)
    return w


def _scroll_tab(title: str) -> tuple[QWidget, QVBoxLayout]:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setContentsMargins(16, 14, 16, 16)
    lay.setSpacing(10)
    scroll.setWidget(body)
    return scroll, lay


class BasePage(QWidget):
    content_changed = Signal()

    page_name = "Page"
    noun_singular = "item"
    noun_plural = "items"
    add_title = None
    edit_title = None
    duplicate_title = None
    delete_title = None
    filter_title = None
    add_menu_label = None
    edit_menu_label = None
    duplicate_menu_label = None
    delete_menu_label = None
    filter_menu_label = None
    has_add = False
    has_edit = False
    has_duplicate = False
    has_delete = False
    has_filter = False

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.cp: Codeplug | None = None
        self._busy = False

    def set_codeplug(self, cp: Codeplug | None):
        self.cp = cp
        self.refresh()

    def refresh(self):
        pass

    def on_activated(self):
        pass

    def is_dirty(self) -> bool:
        return False

    def discard_pending_edits(self) -> None:
        pass

    def set_busy(self, busy: bool) -> None:
        self._busy = busy

    def focus_default(self) -> None:
        self.setFocus()

    def _notify_context(self) -> None:
        notify = getattr(self.ctx, "notify_context_changed", None)
        if notify:
            notify()

    # Shared empty-state handling for table pages.
    def _update_empty_state(self, rows: list[TableRow], total: int) -> None:
        if self.cp is None:
            primary = secondary = None
            read_radio = getattr(self.ctx, "read_radio", None)
            open_dialog = getattr(self.ctx, "open_dialog", None)
            if read_radio:
                primary = ("Read from radio", read_radio)
            if open_dialog:
                secondary = ("Open .data file…", open_dialog)
            self.empty.set_message(
                "No codeplug open",
                "Open a CPS .data file or read the radio to get started.",
                primary, secondary,
            )
            self.content_stack.setCurrentWidget(self.empty)
            return
        if not rows:
            query = self.search.text().strip() if self.search is not None else ""
            if query:
                self.empty.set_message(
                    f"No matching {self.noun_plural}",
                    f"No {self.noun_plural} match “{query}”.",
                    ("Clear filter", self.clear_filter),
                )
            else:
                primary = None
                if hasattr(self, "add_selected") and not self._busy:
                    primary = (getattr(self, "add_btn_text", "Add"), self.add_selected)
                self.empty.set_message(
                    f"No {self.noun_plural} yet",
                    getattr(self, "empty_help_text", f"Add a {self.noun_singular} to get started."),
                    primary,
                )
            self.content_stack.setCurrentWidget(self.empty)
        else:
            self.content_stack.setCurrentWidget(self.table)

    def clear_filter(self) -> None:
        search = getattr(self, "search", None)
        if search is not None:
            search.clear()
            search.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def focus_filter(self) -> None:
        search = getattr(self, "search", None)
        if search is not None:
            search.setFocus(Qt.FocusReason.ShortcutFocusReason)
            search.selectAll()

    def _confirm(self, title: str, text: str, *, confirm_label: str | None = None) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(text)
        label = confirm_label or title.split()[0]
        confirm = box.addButton(label, QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is confirm


class ListPage(BasePage):
    has_add = True
    has_edit = True
    has_delete = True
    add_btn_text = "Add"
    edit_btn_text = "Edit…"
    delete_btn_text = "Delete"
    columns: list[Column] = []
    empty_help_text = ""

    def __init__(self, ctx):
        super().__init__(ctx)
        self._refreshing = False
        self._pending_select = _UNSET
        self._pending_select_row: int | None = None
        self.search: SearchField | None = None
        self._last_total = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        self.header_widget, self.count_label = _page_header(self.page_title)
        lay.addWidget(self.header_widget)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self._build_controls(controls)
        lay.addLayout(controls)
        self.notice = NoticeBar()
        lay.addWidget(self.notice)
        self.content_stack = QStackedWidget()
        self.table = DataTable(self.columns)
        self.table.setAccessibleName(f"{self.page_title} table")
        self.table.set_context_menu_handler(self._context_menu)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.edit_requested.connect(self.edit_selected)
        self.table.delete_requested.connect(self._handle_delete_key)
        self.empty = EmptyState()
        self.content_stack.addWidget(self.table)
        self.content_stack.addWidget(self.empty)
        lay.addWidget(self.content_stack, 1)
        self._update_actions()

    @property
    def page_title(self) -> str:
        return self.page_name

    def _build_controls(self, controls: QHBoxLayout) -> None:
        raise NotImplementedError

    def _handle_delete_key(self) -> None:
        self.delete_selected()

    def _collect_rows(self) -> tuple[list[TableRow], int]:
        raise NotImplementedError

    def selected_key(self):
        if self.cp is None:
            return None
        return self.table.current_key()

    def has_selection(self) -> bool:
        return self.selected_key() is not None

    def _on_search_changed(self, *_args) -> None:
        self.notice.clear()
        self.refresh()

    def _selection_changed(self) -> None:
        if self._refreshing:
            return
        self._update_actions()
        self._notify_context()

    def _update_actions(self) -> None:
        busy = self._busy
        has_cp = self.cp is not None
        has_sel = has_cp and self.selected_key() is not None
        for attr, enabled in (("add_btn", has_cp and not busy),
                              ("edit_btn", has_sel and not busy),
                              ("dup_btn", has_sel and not busy),
                              ("del_btn", has_sel and not busy)):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setEnabled(enabled)
        self._update_extra_actions(busy, has_cp, has_sel)

    def _update_extra_actions(self, busy: bool, has_cp: bool, has_sel: bool) -> None:
        pass

    def set_busy(self, busy: bool) -> None:
        super().set_busy(busy)
        self._update_actions()

    def refresh(self) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        try:
            previous = self.table.current_key()
            rows, total = self._collect_rows()
            self._last_total = total
            key = previous
            if self._pending_select is not _UNSET:
                key = self._pending_select
                self._pending_select = _UNSET
            elif self._pending_select_row is not None:
                idx = self._pending_select_row
                self._pending_select_row = None
                key = rows[max(0, min(idx, len(rows) - 1))].key if rows else None
            if key is None and rows:
                key = rows[0].key
            self.table.set_rows(rows, selected_key=key)
            total_noun = self.noun_plural if total != 1 else self.noun_singular
            if self.search is not None and self.search.text().strip():
                self.count_label.setText(f"{len(rows)} of {total} {total_noun}")
            else:
                self.count_label.setText(f"{total} {total_noun}")
            self._update_empty_state(rows, total)
            self._update_actions()
        finally:
            self._refreshing = False
        self._notify_context()

    def _ensure_visible(self, key, description: str) -> None:
        if self.search is None or not self.search.text().strip():
            return
        if key in self.table.keys():
            return
        query = self.search.text().strip()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._pending_select = key
        self.refresh()
        self.notice.show_message(
            f"Cleared filter “{query}” so {description} stays visible."
        )

    def _apply_add(self, label: str, fn, key, description: str) -> bool:
        self._pending_select = key
        result = self.ctx.apply_change(label, fn)
        if result is False:
            self._pending_select = _UNSET
            return False
        self._ensure_visible(key, description)
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        self._notify_context()
        return True

    def _apply_edit(self, label: str, fn, key, description: str) -> bool:
        self._pending_select = key
        result = self.ctx.apply_change(label, fn)
        if result is False:
            self._pending_select = _UNSET
            return False
        self._ensure_visible(key, description)
        self._notify_context()
        return True

    def _apply_delete(self, label: str, fn, row: int | None) -> bool:
        self._pending_select_row = row
        result = self.ctx.apply_change(label, fn)
        if result is False:
            self._pending_select_row = None
            return False
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        self._notify_context()
        return True

    def _context_menu(self, table: DataTable, global_pos) -> None:
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        has_sel = self.selected_key() is not None and not self._busy and self.cp is not None
        if self.has_edit:
            act = _menu_action(menu, "edit", self.edit_btn_text)
            act.triggered.connect(self.edit_selected)
            act.setEnabled(has_sel)
        if self.has_duplicate:
            act = _menu_action(menu, "copy", f"Duplicate {self.noun_singular}")
            act.triggered.connect(self.duplicate_selected)
            act.setEnabled(has_sel)
        if self.has_edit or self.has_duplicate:
            menu.addSeparator()
        if self.has_delete:
            act = _menu_action(menu, "trash", f"Delete {self.noun_singular}…")
            act.triggered.connect(self.delete_selected)
            act.setEnabled(has_sel)
        self._extend_context_menu(menu)
        if menu.actions():
            menu.exec(global_pos)

    def _extend_context_menu(self, menu) -> None:
        pass

    def on_activated(self) -> None:
        pass

    def focus_default(self) -> None:
        if self.content_stack.currentWidget() is self.empty and self.empty._buttons:
            self.empty._buttons[0].setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.table.setFocus(Qt.FocusReason.OtherFocusReason)


# -- Overview --------------------------------------------------------------

class OverviewPage(BasePage):
    page_name = "Overview"

    def __init__(self, ctx):
        super().__init__(ctx)
        self._recent_files: list[str] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)
        header, self.count_label = _page_header("Overview")
        self.count_label.setVisible(False)
        lay.addWidget(header)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        # Welcome / first-run surface.
        self.welcome = QWidget()
        wl = QVBoxLayout(self.welcome)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(14)
        hero = QFrame()
        hero.setObjectName("HeroPanel")
        hl = QVBoxLayout(hero)
        hl.setContentsMargins(24, 22, 24, 22)
        hl.setSpacing(10)
        eyebrow = QLabel("Get started")
        eyebrow.setObjectName("SectionTitle")
        hl.addWidget(eyebrow)
        hero_title = QLabel("Program your DM-32UV codeplug")
        hero_title.setObjectName("HeroTitle")
        hero_title.setWordWrap(True)
        hl.addWidget(hero_title)
        hero_text = QLabel(
            "Connect the radio with its programming cable and switch it on, or open a "
            "CPS .data file from this computer."
        )
        hero_text.setWordWrap(True)
        hero_text.setObjectName("HeroText")
        hl.addWidget(hero_text)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.read_btn = make_button("Read from radio", "read", "Primary",
                                    "Download the codeplug from the connected radio (Ctrl+R)")
        self.open_btn = make_button("Open .data file…", "open",
                                    tooltip="Open a CPS .data codeplug file (Ctrl+O)")
        read_cb = getattr(ctx, "read_radio", None)
        open_cb = getattr(ctx, "open_dialog", None)
        if read_cb:
            self.read_btn.clicked.connect(read_cb)
        else:
            self.read_btn.setEnabled(False)
        if open_cb:
            self.open_btn.clicked.connect(open_cb)
        else:
            self.open_btn.setEnabled(False)
        buttons.addWidget(self.read_btn)
        buttons.addWidget(self.open_btn)
        buttons.addStretch(1)
        hl.addLayout(buttons)
        self.port_hint = QLabel("")
        self.port_hint.setObjectName("HintLabel")
        self.port_hint.setWordWrap(True)
        hl.addWidget(self.port_hint)
        steps = QGridLayout()
        steps.setHorizontalSpacing(10)
        steps.setVerticalSpacing(6)
        step_items = [
            "Connect the radio on the selected serial port and switch it on.",
            "Read from the radio to load its codeplug, or open a saved .data file.",
            "Edit channels and settings, then write with a diff preview and verification.",
        ]
        for i, text in enumerate(step_items, start=1):
            num = QLabel(str(i))
            num.setObjectName("StepNumber")
            num.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
            body = QLabel(text)
            body.setWordWrap(True)
            body.setObjectName("StepText")
            steps.addWidget(num, i - 1, 0)
            steps.addWidget(body, i - 1, 1)
        steps.setColumnStretch(1, 1)
        hl.addLayout(steps)
        wl.addWidget(hero)

        self.recent_section = QFrame()
        self.recent_section.setObjectName("Panel")
        rl = QVBoxLayout(self.recent_section)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(6)
        recent_title = QLabel("Recent files")
        recent_title.setObjectName("SectionTitle")
        rl.addWidget(recent_title)
        self.recent_rows = QVBoxLayout()
        self.recent_rows.setSpacing(2)
        rl.addLayout(self.recent_rows)
        self.recent_section.setVisible(False)
        wl.addWidget(self.recent_section)
        wl.addStretch(1)
        self.stack.addWidget(self.welcome)

        # Loaded codeplug summary.
        self.summary = QWidget()
        sl = QVBoxLayout(self.summary)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(12)

        source_panel = QFrame()
        source_panel.setObjectName("Panel")
        spl = QVBoxLayout(source_panel)
        spl.setContentsMargins(14, 12, 14, 12)
        spl.setSpacing(3)
        source_label = QLabel("Codeplug")
        source_label.setObjectName("SectionTitle")
        spl.addWidget(source_label)
        self.file_title = QLabel("")
        self.file_title.setObjectName("PanelTitle")
        self.file_title.setWordWrap(True)
        spl.addWidget(self.file_title)
        self.file_path = QLabel("")
        self.file_path.setObjectName("HintLabel")
        self.file_path.setWordWrap(True)
        self.file_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        spl.addWidget(self.file_path)
        sl.addWidget(source_panel)

        counts_panel = QFrame()
        counts_panel.setObjectName("Panel")
        cpl = QVBoxLayout(counts_panel)
        cpl.setContentsMargins(14, 12, 14, 12)
        cpl.setSpacing(8)
        counts_title = QLabel("Contents")
        counts_title.setObjectName("SectionTitle")
        cpl.addWidget(counts_title)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(4)
        self.stat_values: dict[str, QLabel] = {}
        self.stat_buttons: dict[str, QPushButton] = {}
        labels = [
            ("channels", "Channels", 1), ("zones", "Zones", 2),
            ("scans", "Scan lists", 3), ("talkgroups", "Contacts", 4),
            ("rxgroups", "RX group lists", 5), ("radioids", "Radio IDs", 6),
        ]
        for i, (key, text, page_index) in enumerate(labels):
            row = i % 3
            col_pair = (i // 3) * 2
            btn = QPushButton(text)
            btn.setObjectName("LinkButton")
            btn.setFlat(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"Open {text}")
            btn.clicked.connect(
                lambda _checked=False, idx=page_index: self._open_page(idx))
            val = QLabel("—")
            val.setObjectName("StatValue")
            val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(btn, row, col_pair)
            grid.addWidget(val, row, col_pair + 1)
            self.stat_buttons[key] = btn
            self.stat_values[key] = val
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        cpl.addLayout(grid)
        sl.addWidget(counts_panel)

        self.mid_host = QWidget()
        self.mid_layout = QHBoxLayout(self.mid_host)
        self.mid_layout.setContentsMargins(0, 0, 0, 0)
        self.mid_layout.setSpacing(12)

        self.radio_card = QFrame()
        self.radio_card.setObjectName("Panel")
        rcl = QVBoxLayout(self.radio_card)
        rcl.setContentsMargins(14, 12, 14, 12)
        rcl.setSpacing(8)
        radio_title = QLabel("Radio")
        radio_title.setObjectName("SectionTitle")
        rcl.addWidget(radio_title)
        radio_form = QFormLayout()
        radio_form.setContentsMargins(0, 0, 0, 0)
        radio_form.setHorizontalSpacing(12)
        radio_form.setVerticalSpacing(5)
        self.radio_labels: dict[str, QLabel] = {}
        self.radio_rows: dict[str, tuple[QLabel, QLabel]] = {}
        for key, label in [("port", "Port"), ("model", "Model"),
                           ("firmware", "Firmware"), ("build", "Build date"),
                           ("dsp", "DSP version"), ("codeplug", "Codeplug range"),
                           ("contacts", "Contact range"),
                           ("contact_limit", "Contact capacity")]:
            l = QLabel(label)
            l.setObjectName("Muted")
            v = QLabel("")
            v.setObjectName("FieldValue")
            v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            radio_form.addRow(l, v)
            self.radio_labels[key] = v
            self.radio_rows[key] = (l, v)
        rcl.addLayout(radio_form)
        self.radio_empty = QLabel("Read from a radio to see its details.")
        self.radio_empty.setObjectName("HintLabel")
        self.radio_empty.setWordWrap(True)
        self.radio_empty.setVisible(False)
        rcl.addWidget(self.radio_empty)
        rcl.addStretch(1)
        self.mid_layout.addWidget(self.radio_card, 1)

        val_card = QFrame()
        val_card.setObjectName("Panel")
        vl = QVBoxLayout(val_card)
        vl.setContentsMargins(14, 12, 14, 12)
        vl.setSpacing(8)
        val_title = QLabel("Validation")
        val_title.setObjectName("SectionTitle")
        vl.addWidget(val_title)
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.val_icon = QLabel()
        status_row.addWidget(self.val_icon)
        self.val_status = QLabel("")
        self.val_status.setObjectName("ValidationStatus")
        status_row.addWidget(self.val_status, 1)
        vl.addLayout(status_row)
        self.validation_view = QPlainTextEdit()
        self.validation_view.setReadOnly(True)
        self.validation_view.setMinimumHeight(140)
        self.validation_view.setVisible(False)
        vl.addWidget(self.validation_view, 1)
        val_note = QLabel(
            "Structural check of known fields only. It cannot tell whether a "
            "frequency or tone is right for your repeater."
        )
        val_note.setObjectName("HintSmall")
        val_note.setWordWrap(True)
        vl.addWidget(val_note)
        vl.addStretch(1)
        self.mid_layout.addWidget(val_card, 1)
        sl.addWidget(self.mid_host)
        sl.addStretch(1)
        self.summary_scroll = QScrollArea()
        self.summary_scroll.setWidgetResizable(True)
        self.summary_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.summary_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.summary_scroll.setWidget(self.summary)
        self.stack.addWidget(self.summary_scroll)
        self._port_text = ""
        self._sync_welcome_actions()

    def _open_page(self, index: int) -> None:
        go = getattr(self.ctx, "go_to_page", None)
        if callable(go):
            go(index, focus=False)

    def _sync_welcome_actions(self) -> None:
        if self._port_text:
            self.port_hint.setText(
                f"Selected port: {self._port_text} · change it in the sidebar or Radio ▸ Serial Port."
            )
        else:
            self.port_hint.setText("")

    def set_port_text(self, text: str) -> None:
        self._port_text = text
        self._sync_welcome_actions()

    def set_recent_files(self, paths: list[str]) -> None:
        self._recent_files = list(paths)
        while self.recent_rows.count():
            item = self.recent_rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        open_recent = getattr(self.ctx, "open_recent", None)
        for path in self._recent_files[:5]:
            base = os.path.basename(path) or path
            btn = QPushButton(base)
            btn.setObjectName("RecentFile")
            icons.bind_icon(btn, "folder")
            btn.setIconSize(QSize(16, 16))
            btn.setToolTip(path)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            if open_recent:
                btn.clicked.connect(lambda _checked=False, p=path: open_recent(p))
            self.recent_rows.addWidget(btn)
        self.recent_section.setVisible(bool(self._recent_files))

    def refresh(self):
        cp = self.cp
        if cp is None:
            self.stack.setCurrentWidget(self.welcome)
            self._sync_welcome_actions()
            return
        self.stack.setCurrentWidget(self.summary_scroll)
        info = self.ctx.radio_info
        meta = cp.meta
        fw = meta.get("firmware")
        fw_suffix = f" · firmware {fw}" if fw else ""
        if getattr(self.ctx, "path", None):
            self.file_title.setText(os.path.basename(self.ctx.path))
            self.file_path.setText(f"{self.ctx.path}{fw_suffix}")
        else:
            self.file_title.setText("Radio codeplug")
            port = (info.port if info else meta.get("port")) or "serial port"
            self.file_path.setText(f"Read from {port} · not saved to a .data file{fw_suffix}")
        self.stat_values["channels"].setText(str(cp.channel_count))
        self.stat_values["zones"].setText(str(cp.zone_count))
        self.stat_values["scans"].setText(str(cp.scan_count))
        self.stat_values["talkgroups"].setText(str(len(cp.talkgroups())))
        self.stat_values["rxgroups"].setText(str(len(cp.rxgroups())))
        self.stat_values["radioids"].setText(str(len(cp.radio_ids())))
        if info is None:
            for label_widget, value_widget in self.radio_rows.values():
                label_widget.setVisible(False)
                value_widget.setVisible(False)
                value_widget.setText("")
            self.radio_empty.setVisible(True)
        else:
            values = {
                "port": info.port or meta.get("port") or "",
                "model": info.model or meta.get("model") or "",
                "firmware": info.firmware or meta.get("firmware") or "",
                "build": info.build_date or meta.get("build_date") or "",
                "dsp": info.dsp_version or meta.get("dsp_version") or "",
            }
            rng = info.codeplug_range or meta.get("codeplug_range")
            values["codeplug"] = (
                f"{rng[0]:#08x} – {rng[1]:#08x}" if rng else "")
            crng = info.contacts_range or meta.get("contacts_range")
            values["contacts"] = (
                f"{crng[0]:#08x} – {crng[1]:#08x}" if crng else "")
            limit = (info.contact_limit if info.contact_limit is not None
                     else meta.get("contact_limit"))
            values["contact_limit"] = f"{limit:,}" if limit else ""
            any_known = False
            for key, (label_widget, value_widget) in self.radio_rows.items():
                text = values.get(key, "")
                known = bool(text)
                label_widget.setVisible(known)
                value_widget.setVisible(known)
                value_widget.setText(text)
                any_known = any_known or known
            self.radio_empty.setVisible(not any_known)
        issues = cp.validate()
        if issues:
            head = [f"{len(issues)} issue(s) found:"]
            self.validation_view.setPlainText("\n".join(head + [f"  • {x}" for x in issues[:80]]))
            self.validation_view.setVisible(True)
            self.val_status.setText(f"{len(issues)} issue(s) found")
            self.val_status.setProperty("state", "warning")
            icons.bind_pixmap(self.val_icon, "alert", "warning", 16)
        else:
            self.validation_view.setPlainText("No validation issues found.")
            self.validation_view.setVisible(False)
            self.val_status.setText("No validation issues found")
            self.val_status.setProperty("state", "ok")
            icons.bind_pixmap(self.val_icon, "validate", "success", 16)
        repolish(self.val_status)

    def on_activated(self) -> None:
        self.refresh()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        if hasattr(self, "mid_layout"):
            from PySide6.QtWidgets import QBoxLayout
            scale = ui_scale()
            direction = (QBoxLayout.Direction.TopToBottom
                         if self.width() < 660 * scale else QBoxLayout.Direction.LeftToRight)
            if self.mid_layout.direction() != direction:
                self.mid_layout.setDirection(direction)

    def on_activated(self) -> None:
        self.refresh()


# -- Channels --------------------------------------------------------------

class ChannelsPage(BasePage):
    page_name = "Channels"
    noun_singular = "channel"
    noun_plural = "channels"
    add_title = "Channel"
    edit_title = "Channel"
    duplicate_title = "Channel"
    delete_title = "Channel"
    filter_title = "Channels"
    add_menu_label = "Add Channel…"
    edit_menu_label = "Edit Selected"
    duplicate_menu_label = "Duplicate Channel"
    delete_menu_label = "Delete Channel…"
    filter_menu_label = "Filter Channels"
    has_add = True
    has_edit = True
    has_duplicate = True
    has_delete = True
    has_filter = True
    add_btn_text = "Add channel"
    empty_help_text = "Add a channel or import channels from a CSV file."

    COLUMNS = [
        Column("#", width=30, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Name", stretch=True),
        Column("Mode", width=64),
        Column("RX MHz", width=98, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("TX MHz", width=98, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Offset", width=86, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Power", width=68),
        Column("TX contact", width=90),
        Column("Tones", width=70),
    ]

    details_toggled = Signal(bool)

    def __init__(self, ctx):
        super().__init__(ctx)
        self._refreshing = False
        self._handling_selection = False
        self._pending_select: int | None = None
        self._pending_select_row: int | None = None
        self._last_cp = None
        self._last_inspector_width = 320
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        self.header_widget = QWidget()
        hl = QHBoxLayout(self.header_widget)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        title = QLabel("Channels")
        title.setObjectName("PageTitle")
        self.count_label = QLabel("")
        self.count_label.setObjectName("PageCount")
        hl.addWidget(title)
        hl.addWidget(self.count_label)
        hl.addStretch(1)
        self.details_btn = make_button("Details", "panelright", "Ghost",
                                       "Show or hide channel details (F6)")
        self.details_btn.setCheckable(True)
        self.details_btn.setChecked(True)
        self.details_btn.clicked.connect(self._details_button_clicked)
        hl.addWidget(self.details_btn)
        lay.addWidget(self.header_widget)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.search = SearchField("Filter channels by name or number…")
        self.search.textChanged.connect(self._on_search_changed)
        controls.addWidget(self.search, 1)
        self.add_btn = make_button("Add channel", "plus", "Primary",
                                   "Add a channel (copies the selected channel's settings)")
        self.dup_btn = make_button("Duplicate", "copy", tooltip="Duplicate selected channel")
        self.del_btn = make_button("Delete", "trash", "Danger", tooltip="Delete selected channel")
        self.more_btn = self._build_more_button()
        controls.addWidget(self.add_btn)
        controls.addWidget(self.dup_btn)
        controls.addWidget(self.del_btn)
        controls.addWidget(self.more_btn)
        lay.addLayout(controls)
        self.notice = NoticeBar()
        lay.addWidget(self.notice)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(5)
        self.splitter.setChildrenCollapsible(False)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        self.content_stack = QStackedWidget()
        self.table = DataTable(self.COLUMNS)
        self.table.setAccessibleName("Channels table")
        self.table.set_context_menu_handler(self._context_menu)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.edit_requested.connect(self.edit_selected)
        self.table.delete_requested.connect(self.delete_selected)
        self.empty = EmptyState()
        self.content_stack.addWidget(self.table)
        self.content_stack.addWidget(self.empty)
        ll.addWidget(self.content_stack)
        self.splitter.addWidget(left)
        self.inspector = ChannelInspector()
        self.inspector.setMinimumWidth(300)
        self._details_visible = True
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.splitterMoved.connect(self._splitter_moved)
        lay.addWidget(self.splitter, 1)

        self.add_btn.clicked.connect(self.add_selected)
        self.dup_btn.clicked.connect(self.duplicate_selected)
        self.del_btn.clicked.connect(self.delete_selected)
        self.inspector.apply_requested.connect(self._apply_inspector)
        self.inspector.revert_requested.connect(self._revert_inspector)
        self.inspector.hide_requested.connect(self._hide_details)
        self.inspector.dirty_changed.connect(self._inspector_dirty_changed)
        self._theme_manager = ThemeManager.instance()
        self._theme_manager.changed.connect(self._on_theme_changed)
        self._update_actions()

    def _on_theme_changed(self) -> None:
        self.refresh()

    def _build_more_button(self) -> QToolButton:
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        self.act_edit_dialog = _menu_action(menu, "edit", "Edit in dialog…")
        self.act_edit_dialog.triggered.connect(self.edit_in_dialog)
        menu.addSeparator()
        self.act_import = _menu_action(menu, "folder", "Import channels CSV…")
        self.act_import.triggered.connect(self.import_csv)
        self.act_export = _menu_action(menu, "save", "Export channels CSV…")
        self.act_export.triggered.connect(self.export_csv)
        return _menu_button("More", "more", menu, "Channel actions and CSV import/export")

    def _details_button_clicked(self, checked: bool) -> None:
        self.set_details_visible(checked, emit=True)

    def details_visible(self) -> bool:
        return self._details_visible

    def set_details_visible(self, visible: bool, *, emit: bool = False) -> None:
        visible = bool(visible)
        if visible == self._details_visible:
            self.details_btn.setChecked(visible)
            return
        self._details_visible = visible
        if not visible:
            sizes = self.splitter.sizes()
            if len(sizes) == 2 and sizes[1] > 150:
                self._last_inspector_width = sizes[1]
            self.inspector.setVisible(False)
        else:
            self.inspector.setVisible(True)
            total = max(400, self.splitter.width())
            width = min(self._last_inspector_width, max(260, total - 260))
            self.splitter.setSizes([total - width, width])
        self.details_btn.setChecked(visible)
        if emit:
            self.details_toggled.emit(visible)

    def _hide_details(self) -> None:
        self.set_details_visible(False, emit=True)

    def _splitter_moved(self, *_args) -> None:
        sizes = self.splitter.sizes()
        if len(sizes) == 2 and self._details_visible and sizes[1] > 150:
            self._last_inspector_width = sizes[1]

    def _inspector_dirty_changed(self, _dirty: bool) -> None:
        self._update_actions()
        self.content_changed.emit()

    def set_busy(self, busy: bool) -> None:
        super().set_busy(busy)
        self.inspector.set_busy(busy)
        self._update_actions()

    def is_dirty(self) -> bool:
        return self.inspector.is_dirty()

    def _selected_channel(self) -> int | None:
        if self.cp is None:
            return None
        key = self.table.current_key()
        return int(key) if isinstance(key, int) else None

    def has_selection(self) -> bool:
        return self._selected_channel() is not None

    def _collect_rows(self) -> tuple[list[TableRow], int]:
        cp = self.cp
        if cp is None:
            return [], 0
        channels = cp.channels()
        tgs = cp.talkgroups()
        needle = self.search.text().strip().casefold() if self.search is not None else ""
        rows: list[TableRow] = []
        colors = ThemeManager.instance().colors()
        for c in channels:
            if needle and needle not in c.name.casefold() and needle not in str(c.number):
                continue
            mode_label = CHANNEL_MODES[c.mode] if c.mode < len(CHANNEL_MODES) else str(c.mode)
            mode_color = colors["mode_digital"] if c.digital else colors["mode_analog"]
            if c.tx_hz is None or c.rx_hz is None or c.tx_hz == c.rx_hz:
                offset_label = "Simplex"
                offset_sort = None
            else:
                delta = c.tx_hz - c.rx_hz
                sign = "+" if delta > 0 else "\u2212"
                offset_label = f"{sign}{abs(delta) / 1e6:.3f}"
                offset_sort = delta
            tg = tgs.get(c.tx_contact)
            if c.digital and tg:
                contact_label = f"{c.tx_contact}: {tg.name}"
                contact_tip = f"Slot {c.tx_contact}: {tg.name} ({tg.dmr_id})"
            else:
                contact_label = "—"
                contact_tip = None
            if c.rx_tone == "None" and c.tx_tone == "None":
                tones_label = "—"
            elif c.tx_tone == "None":
                tones_label = f"RX {c.rx_tone}"
            elif c.rx_tone == "None":
                tones_label = f"TX {c.tx_tone}"
            else:
                tones_label = f"{c.rx_tone} / {c.tx_tone}"
            rows.append(TableRow(c.number, [
                Cell(str(c.number), sort=c.number),
                Cell(c.name or "—", sort=c.name.casefold(), tooltip=c.name or None),
                Cell(mode_label, sort=mode_label, color=mode_color),
                Cell(f"{c.rx_hz / 1e6:.5f}" if c.rx_hz else "—", sort=c.rx_hz or 0),
                Cell(f"{c.tx_hz / 1e6:.5f}" if c.tx_hz else "—", sort=c.tx_hz or 0),
                Cell(offset_label, sort=offset_sort),
                Cell(POWER_LEVELS[c.power] if c.power < 3 else "?", sort=c.power),
                Cell(contact_label, sort=c.tx_contact if c.digital else 0,
                     tooltip=contact_tip),
                Cell(tones_label, sort=tones_label,
                     tooltip=(f"RX {c.rx_tone} / TX {c.tx_tone}"
                              if tones_label != "—" else None)),
            ]))
        return rows, len(channels)

    def refresh(self) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        try:
            previous = self._selected_channel()
            rows, total = self._collect_rows()
            new_cp = self.cp is not self._last_cp
            if new_cp:
                self._last_cp = self.cp
            key = previous
            if self._pending_select is not None:
                key = self._pending_select
                self._pending_select = None
            elif self._pending_select_row is not None:
                idx = self._pending_select_row
                self._pending_select_row = None
                key = rows[max(0, min(idx, len(rows) - 1))].key if rows else None
            if new_cp and key is None and rows:
                key = rows[0].key
            row_keys = {row.key for row in rows}
            if (self.inspector.has_channel() and self.inspector.is_dirty()):
                dirty_num = self.inspector.channel_number()
                key = dirty_num if dirty_num in row_keys else None
            elif key is None and rows:
                key = rows[0].key
            self.table.set_rows(rows, selected_key=key)
            total_noun = "channel" if total == 1 else "channels"
            if self.search.text().strip():
                self.count_label.setText(f"{len(rows)} of {total} {total_noun}")
            else:
                self.count_label.setText(f"{total} {total_noun}")
            self._update_empty_state(rows, total)
            self._update_actions()
        finally:
            self._refreshing = False
        self._sync_inspector(rows, self.table.current_key())
        self._notify_context()

    def _sync_inspector(self, rows: list[TableRow], key) -> None:
        cp = self.cp
        if cp is None:
            self.inspector.set_empty("Channel details",
                                     "Open a codeplug to view and edit channels.")
            return
        if key is None or not rows:
            # Keep unapplied edits if a filter hides the edited channel.
            if (self.inspector.has_channel() and self.inspector.is_dirty()
                    and self.inspector._cp is cp):
                return
            self.inspector.set_empty()
            return
        try:
            channel = cp.get_channel(int(key))
        except Exception:  # noqa: BLE001
            self.inspector.set_empty()
            return
        self.inspector.load(cp, channel, preserve_if_dirty=True)

    def _update_actions(self) -> None:
        busy = self._busy
        has_cp = self.cp is not None
        has_sel = has_cp and self._selected_channel() is not None
        self.add_btn.setEnabled(has_cp and not busy)
        self.dup_btn.setEnabled(has_sel and not busy)
        self.del_btn.setEnabled(has_sel and not busy)
        self.more_btn.setEnabled(has_cp and not busy)
        self.act_edit_dialog.setEnabled(has_sel and not busy)
        self.act_import.setEnabled(has_cp and not busy)
        self.act_export.setEnabled(has_cp and not busy)
        self.details_btn.setEnabled(self.cp is not None)

    def _on_search_changed(self, *_args) -> None:
        if getattr(self, "notice", None) is not None:
            self.notice.clear()
        self.refresh()

    def _reselect_table(self, num: int | None) -> None:
        self._handling_selection = True
        try:
            if num is None:
                self.table.blockSignals(True)
                self.table.clearSelection()
                self.table.blockSignals(False)
            else:
                self.table.select_key(num, reveal=False)
        finally:
            self._handling_selection = False

    def _ask_dirty_choice(self, old_num: int) -> str:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Unapplied channel changes")
        box.setText(f"Channel {old_num} has unapplied changes.")
        box.setInformativeText("Apply them before selecting another channel?")
        apply_btn = box.addButton("Apply", QMessageBox.ButtonRole.AcceptRole)
        discard_btn = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.setEscapeButton(cancel_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is apply_btn:
            return "apply"
        if clicked is discard_btn:
            return "discard"
        return "cancel"

    def _selection_changed(self) -> None:
        if self._refreshing or self._handling_selection:
            return
        new_num = self._selected_channel()
        old_num = self.inspector.channel_number() if self.inspector.has_channel() else None
        if self.inspector.has_channel() and self.inspector.is_dirty() and new_num != old_num:
            choice = self._ask_dirty_choice(old_num)
            if choice == "cancel":
                self._reselect_table(old_num)
                return
            if choice == "discard":
                self._show_channel(new_num)
            elif choice == "apply":
                self._reselect_table(old_num)
                if not self._apply_inspector():
                    self._reselect_table(old_num)
                    return
                if new_num is not None:
                    self._handling_selection = True
                    found = self.table.select_key(new_num, reveal=True)
                    self._handling_selection = False
                    self._show_channel(new_num if found else self._selected_channel())
                else:
                    self._show_channel(None)
            self._update_actions()
            self._notify_context()
            return
        self._show_channel(new_num)
        self._update_actions()
        self._notify_context()

    def _show_channel(self, num: int | None) -> None:
        if self.cp is None or num is None:
            self.inspector.set_empty()
            return
        try:
            channel = self.cp.get_channel(num)
        except Exception:  # noqa: BLE001
            self.inspector.set_empty()
            return
        self.inspector.load(self.cp, channel, preserve_if_dirty=True)

    def _resolve_dirty_or_cancel(self) -> bool:
        if not self.inspector.is_dirty():
            return True
        old_num = self.inspector.channel_number()
        if old_num is None:
            return True
        choice = self._ask_dirty_choice(old_num)
        if choice == "cancel":
            return False
        if choice == "discard":
            self.inspector.reload()
            self._update_actions()
            return True
        return self._apply_inspector()

    def _ensure_visible(self, num: int, description: str) -> None:
        if not self.search.text().strip():
            return
        if num in self.table.keys():
            return
        query = self.search.text().strip()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._pending_select = num
        self.refresh()
        self.notice.show_message(f"Cleared filter “{query}” so {description} stays visible.")

    def _apply_inspector(self) -> bool:
        if self.cp is None or not self.inspector.has_channel():
            return False
        try:
            edited = self.inspector.validate_channel()
        except FieldError as exc:
            self.inspector.show_error(str(exc), exc.field)
            return False
        except Exception as exc:  # noqa: BLE001
            self.inspector.show_error(str(exc))
            return False
        num = edited.number
        self._pending_select = num
        result = self.ctx.apply_change(f"Edit channel {num}",
                                       lambda: self.cp.set_channel(edited))
        if result is False:
            self._pending_select = None
            return False
        self.inspector.mark_applied(edited)
        self._ensure_visible(num, f"channel {num}")
        self._update_actions()
        self._notify_context()
        return True

    def _revert_inspector(self) -> None:
        if not self.inspector.has_channel():
            return
        had_dirty = self.inspector.is_dirty()
        self.inspector.reload()
        self._update_actions()
        if had_dirty:
            status = getattr(self.ctx, "status", None)
            if status:
                status("Reverted unapplied channel changes.")

    def add_selected(self) -> None:
        if self.cp is None or self._busy:
            return
        if not self._resolve_dirty_or_cancel():
            return
        num = self._selected_channel()
        template = None
        if num is not None:
            try:
                template = self.cp.get_channel(num)
            except Exception:  # noqa: BLE001
                template = None
        if template is None:
            new_ch = Channel()
        else:
            new_ch = copy.deepcopy(template)
        new_ch.number = self.cp.channel_count + 1
        new_ch.name = f"NEW-{new_ch.number}"
        if not new_ch.digital:
            new_ch.tx_contact = 0
        dlg = ChannelDialog(self, self.cp, new_ch, is_new=True)
        if not dlg.exec():
            return
        edited = dlg.channel
        edited.number = self.cp.channel_count + 1

        def apply():
            self.cp.set_channel(edited)

        self._pending_select = edited.number
        result = self.ctx.apply_change(f"Add channel {edited.number}", apply)
        if result is False:
            self._pending_select = None
            return
        self._ensure_visible(edited.number, f"channel {edited.number}")
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        self._update_actions()
        self._notify_context()

    def edit_in_dialog(self) -> None:
        num = self._selected_channel()
        if num is None or self.cp is None or self._busy:
            return
        try:
            channel = self.cp.get_channel(num)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Cannot edit channel", str(exc))
            return
        if self.inspector.is_dirty() and self.inspector.channel_number() == num:
            if not self._resolve_dirty_or_cancel():
                return
            channel = self.cp.get_channel(num)
        dlg = ChannelDialog(self, self.cp, channel)
        if not dlg.exec():
            return
        edited = dlg.channel
        self._pending_select = num
        result = self.ctx.apply_change(f"Edit channel {num}",
                                       lambda: self.cp.set_channel(edited))
        if result is False:
            self._pending_select = None
            return
        self.inspector.load(self.cp, self.cp.get_channel(num))
        self._ensure_visible(num, f"channel {num}")
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        self._update_actions()
        self._notify_context()

    def edit_selected(self) -> None:
        num = self._selected_channel()
        if num is None or self.cp is None or self._busy:
            return
        if not self._details_visible:
            self.set_details_visible(True, emit=True)
        if self.inspector.is_dirty() and self.inspector.channel_number() != num:
            if not self._resolve_dirty_or_cancel():
                return
        if self.inspector.channel_number() != num or not self.inspector.has_channel():
            self._show_channel(num)
        self.inspector.focus_editor()

    def duplicate_selected(self) -> None:
        num = self._selected_channel()
        if num is None or self.cp is None or self._busy:
            return
        if not self._resolve_dirty_or_cancel():
            return
        if self.cp.channel_count >= 4000:
            QMessageBox.warning(self, "Channel limit", "Maximum 4000 channels reached.")
            return
        try:
            template = self.cp.get_channel(num)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Cannot duplicate channel", str(exc))
            return
        new_num = self.cp.channel_count + 1

        def apply():
            c = self.cp.add_channel(template)
            c.name = f"{template.name[:11]}-2" if len(template.name) > 11 else f"{template.name}-2"
            self.cp._write_channel(c)

        self._pending_select = new_num
        result = self.ctx.apply_change(f"Duplicate channel {num}", apply)
        if result is False:
            self._pending_select = None
            return
        self._ensure_visible(new_num, f"channel {new_num}")
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        self._update_actions()
        self._notify_context()

    def delete_selected(self) -> None:
        num = self._selected_channel()
        if num is None or self.cp is None or self._busy:
            return
        try:
            name = self.cp.get_channel(num).display_name()
        except Exception:  # noqa: BLE001
            name = ""
        if not self._confirm(
            "Delete channel",
            f"Delete channel {num} “{name}”?\n\nLater channels are renumbered and "
            "references in zones and scan lists are updated.",
        ):
            return
        row = self.table.current_row()
        self._pending_select_row = row
        result = self.ctx.apply_change(f"Delete channel {num}",
                                       lambda: self.cp.delete_channel(num))
        if result is False:
            self._pending_select_row = None
            return
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        self._update_actions()
        self._notify_context()

    def import_csv(self) -> None:
        if self.cp is None or self._busy:
            return
        if not self._resolve_dirty_or_cancel():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import channels from CSV", "",
                                              "CSV files (*.csv)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                text = fh.read()
        except OSError as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return

        def apply():
            n = import_channels_csv(self.cp, text)
            self.ctx.status(f"Imported {n} channel row(s) from {path}")

        result = self.ctx.apply_change("Import channels CSV", apply)
        if result is not False:
            self.table.setFocus(Qt.FocusReason.OtherFocusReason)
            self._update_actions()
            self._notify_context()

    def export_csv(self) -> None:
        if self.cp is None or self._busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export channels to CSV", "channels.csv",
                                              "CSV files (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(export_channels_csv(self.cp))
            self.ctx.status(f"Exported channels to {path}")
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))

    def _context_menu(self, table: DataTable, global_pos) -> None:
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        has_sel = self._selected_channel() is not None and not self._busy
        act = _menu_action(menu, "edit", "Edit in dialog…")
        act.triggered.connect(self.edit_in_dialog)
        act.setEnabled(has_sel)
        act = _menu_action(menu, "copy", "Duplicate channel")
        act.triggered.connect(self.duplicate_selected)
        act.setEnabled(has_sel)
        menu.addSeparator()
        act = _menu_action(menu, "trash", "Delete channel…")
        act.triggered.connect(self.delete_selected)
        act.setEnabled(has_sel)
        menu.exec(global_pos)

    def focus_filter(self) -> None:
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def focus_default(self) -> None:
        if self.content_stack.currentWidget() is self.empty and self.empty._buttons:
            self.empty._buttons[0].setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.table.setFocus(Qt.FocusReason.OtherFocusReason)


# -- Zones -----------------------------------------------------------------

class ZonesPage(ListPage):
    page_name = "Zones"
    noun_singular = "zone"
    noun_plural = "zones"
    add_title = "Zone"
    edit_title = "Zone"
    delete_title = "Zone"
    add_menu_label = "Add Zone…"
    edit_menu_label = "Edit Zone…"
    delete_menu_label = "Delete Zone…"
    add_btn_text = "Add zone"
    edit_btn_text = "Edit…"
    delete_btn_text = "Delete"
    empty_help_text = "Add a zone to group channels into ordered lists."
    columns = [
        Column("#", width=56, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Name", width=220),
        Column("Channels", width=88, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Members (channel numbers)", stretch=True),
    ]

    def _build_controls(self, controls):
        controls.addStretch(1)
        self.add_btn = make_button("Add zone", "plus", "Primary",
                                   "Add a zone (creates an ordered channel list)")
        self.edit_btn = make_button("Edit…", "edit", tooltip="Edit selected zone")
        self.del_btn = make_button("Delete", "trash", "Danger", tooltip="Delete selected zone")
        self.add_btn.clicked.connect(self.add_selected)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.del_btn.clicked.connect(self.delete_selected)
        controls.addWidget(self.add_btn)
        controls.addWidget(self.edit_btn)
        controls.addSpacing(4)
        controls.addWidget(self.del_btn)

    def _collect_rows(self):
        if self.cp is None:
            return [], 0
        zones = self.cp.zones()
        rows = []
        for z in zones:
            members = ", ".join(map(str, z.members))
            rows.append(TableRow(z.number, [
                Cell(str(z.number), sort=z.number),
                Cell(z.name or "—", sort=z.name.casefold()),
                Cell(str(len(z.members)), sort=len(z.members)),
                Cell(members or "—", sort=len(z.members), tooltip=members or None),
            ]))
        return rows, len(zones)

    def add_selected(self):
        if self.cp is None or self._busy:
            return
        dlg = ZoneDialog(self, self.cp, None)
        if not dlg.exec():
            return
        z = dlg.zone

        def apply():
            self.cp.add_zone(z.name)
            self.cp.set_zone(z)

        self._apply_add(f"Add zone {z.number}", apply, z.number, f"zone {z.number}")

    def edit_selected(self):
        idx = self.selected_key()
        if idx is None or self.cp is None or self._busy:
            return
        try:
            zone = self.cp.get_zone(idx)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Cannot edit zone", str(exc))
            return
        dlg = ZoneDialog(self, self.cp, zone)
        if not dlg.exec():
            return
        edited = dlg.zone
        self._apply_edit(f"Edit zone {idx}", lambda: self.cp.set_zone(edited),
                         idx, f"zone {idx}")

    def delete_selected(self):
        idx = self.selected_key()
        if idx is None or self.cp is None or self._busy:
            return
        if self.cp.zone_count <= 1:
            QMessageBox.warning(self, "Delete zone",
                                "At least one zone is required.\n\nThe radio must keep an active zone.")
            return
        name = self.cp.get_zone(idx).name
        if not self._confirm(
            "Delete zone",
            f"Delete zone {idx} “{name}”?\n\nChannels themselves are not deleted.",
        ):
            return
        row = self.table.current_row()
        self._apply_delete(f"Delete zone {idx}", lambda: self.cp.delete_zone(idx), row)


# -- Scan lists ------------------------------------------------------------

class ScansPage(ListPage):
    page_name = "Scan Lists"
    noun_singular = "scan list"
    noun_plural = "scan lists"
    add_title = "Scan List"
    edit_title = "Scan List"
    delete_title = "Scan List"
    add_menu_label = "Add Scan List…"
    edit_menu_label = "Edit Scan List…"
    delete_menu_label = "Delete Scan List…"
    add_btn_text = "Add scan list"
    edit_btn_text = "Edit…"
    delete_btn_text = "Delete"
    empty_help_text = "Add a scan list to choose up to 16 channels the radio scans in order."
    columns = [
        Column("#", width=56, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Name", width=200),
        Column("CTC mode", width=190),
        Column("TX mode", width=170),
        Column("Hang", width=70, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Members", stretch=True),
    ]

    def _build_controls(self, controls):
        controls.addStretch(1)
        self.add_btn = make_button("Add scan list", "plus", "Primary",
                                   "Add a scan list")
        self.edit_btn = make_button("Edit…", "edit", tooltip="Edit selected scan list")
        self.del_btn = make_button("Delete", "trash", "Danger",
                                   tooltip="Delete selected scan list")
        self.add_btn.clicked.connect(self.add_selected)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.del_btn.clicked.connect(self.delete_selected)
        controls.addWidget(self.add_btn)
        controls.addWidget(self.edit_btn)
        controls.addSpacing(4)
        controls.addWidget(self.del_btn)

    def _collect_rows(self):
        if self.cp is None:
            return [], 0
        lists = self.cp.scan_lists()
        rows = []
        for sl in lists:
            ctc = SCAN_CTC_MODES[sl.ctc_mode] if sl.ctc_mode < len(SCAN_CTC_MODES) else str(sl.ctc_mode)
            tx = SCAN_TX_MODES[sl.tx_mode] if sl.tx_mode < len(SCAN_TX_MODES) else str(sl.tx_mode)
            members = ", ".join(map(str, sl.members))
            rows.append(TableRow(sl.number, [
                Cell(str(sl.number), sort=sl.number),
                Cell(sl.name or "—", sort=sl.name.casefold()),
                Cell(ctc, sort=ctc),
                Cell(tx, sort=tx),
                Cell(str(sl.hang_time), sort=sl.hang_time),
                Cell(members or "—", sort=len(sl.members), tooltip=members or None),
            ]))
        return rows, len(lists)

    def add_selected(self):
        if self.cp is None or self._busy:
            return
        dlg = ScanDialog(self, self.cp, None)
        if not dlg.exec():
            return
        sl = dlg.scan

        def apply():
            page = self.cp.ensure_page(p.TAG_SCAN_LISTS, fill=0x00)
            page[p.PAGE - 1] = p.TAG_SCAN_LISTS
            self.cp.set_scan_list(sl)
            page[0] = max(page[0] if page[0] <= 32 else 0, sl.number)

        self._apply_add(f"Add scan list {sl.number}", apply, sl.number,
                        f"scan list {sl.number}")

    def edit_selected(self):
        idx = self.selected_key()
        if idx is None or self.cp is None or self._busy:
            return
        try:
            sl = self.cp.get_scan_list(idx)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Cannot edit scan list", str(exc))
            return
        dlg = ScanDialog(self, self.cp, sl)
        if not dlg.exec():
            return
        edited = dlg.scan
        self._apply_edit(f"Edit scan list {idx}", lambda: self.cp.set_scan_list(edited),
                         idx, f"scan list {idx}")

    def delete_selected(self):
        idx = self.selected_key()
        if idx is None or self.cp is None or self._busy:
            return
        if not self._confirm(
            "Delete scan list",
            f"Delete scan list {idx}? Channels referencing it are set to None.",
        ):
            return
        row = self.table.current_row()
        self._apply_delete(f"Delete scan list {idx}",
                           lambda: self.cp.delete_scan_list(idx), row)


# -- Talk groups -----------------------------------------------------------

class TalkGroupsPage(ListPage):
    page_name = "Talk Groups"
    noun_singular = "contact"
    noun_plural = "contacts"
    add_title = "Contact"
    edit_title = "Contact"
    delete_title = "Contact"
    filter_title = "Contacts"
    add_menu_label = "Add Contact…"
    edit_menu_label = "Edit Contact…"
    delete_menu_label = "Delete Contact…"
    filter_menu_label = "Filter Contacts"
    has_filter = True
    add_btn_text = "Add contact"
    edit_btn_text = "Edit…"
    delete_btn_text = "Delete"
    empty_help_text = "Add a digital contact or import contacts from a CSV file."
    columns = [
        Column("Slot", width=64, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Name", width=210),
        Column("DMR ID", width=120, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Call type", width=130),
        Column("Used by channels", stretch=True),
    ]

    def _build_controls(self, controls):
        from PySide6.QtWidgets import QMenu
        self.search = SearchField("Filter contacts by name, slot or DMR ID…")
        self.search.textChanged.connect(self._on_search_changed)
        controls.addWidget(self.search, 1)
        self.add_btn = make_button("Add contact", "plus", "Primary",
                                   "Add a talk group or digital contact")
        self.edit_btn = make_button("Edit…", "edit", tooltip="Edit selected contact")
        self.del_btn = make_button("Delete", "trash", "Danger",
                                   tooltip="Delete selected contact")
        menu = QMenu(self)
        self.act_import = _menu_action(menu, "folder", "Import contacts CSV…")
        self.act_import.triggered.connect(self.import_csv)
        self.act_export = _menu_action(menu, "save", "Export contacts CSV…")
        self.act_export.triggered.connect(self.export_csv)
        self.more_btn = _menu_button("More", "more", menu, "Contact actions and CSV import/export")
        self.add_btn.clicked.connect(self.add_selected)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.del_btn.clicked.connect(self.delete_selected)
        controls.addWidget(self.add_btn)
        controls.addWidget(self.edit_btn)
        controls.addSpacing(4)
        controls.addWidget(self.del_btn)
        controls.addWidget(self.more_btn)

    def _update_extra_actions(self, busy, has_cp, has_sel):
        more = getattr(self, "more_btn", None)
        if more is not None:
            more.setEnabled(has_cp and not busy)
            self.act_import.setEnabled(has_cp and not busy)
            self.act_export.setEnabled(has_cp and not busy)

    def _collect_rows(self):
        if self.cp is None:
            return [], 0
        tgs = self.cp.talkgroups()
        usage: dict[int, list[str]] = {}
        for c in self.cp.channels():
            if c.tx_contact and c.tx_contact in tgs:
                usage.setdefault(c.tx_contact, []).append(str(c.number))
        needle = self.search.text().strip().casefold() if self.search is not None else ""
        rows = []
        for slot, tg in sorted(tgs.items()):
            call = (CALL_TYPES[tg.call_type - 3]
                    if 3 <= tg.call_type <= 5 else str(tg.call_type))
            if needle and not any(needle in field for field in (
                    tg.name.casefold(), str(slot), str(tg.dmr_id), call.casefold())):
                continue
            used = ", ".join(usage.get(slot, []))
            rows.append(TableRow(slot, [
                Cell(str(slot), sort=slot),
                Cell(tg.name or "—", sort=tg.name.casefold()),
                Cell(str(tg.dmr_id), sort=tg.dmr_id),
                Cell(call, sort=call),
                Cell(used or "—", sort=len(usage.get(slot, [])), tooltip=used or None),
            ]))
        return rows, len(tgs)

    def add_selected(self):
        if self.cp is None or self._busy:
            return
        dlg = TalkGroupDialog(self, self.cp, None)
        if not dlg.exec():
            return
        tg = dlg.tg
        self._apply_add(f"Add contact slot {tg.slot}",
                        lambda: self.cp.set_talkgroup(tg), tg.slot,
                        f"contact slot {tg.slot}")

    def edit_selected(self):
        slot = self.selected_key()
        if slot is None or self.cp is None or self._busy:
            return
        tg = self.cp.talkgroups().get(slot)
        if tg is None:
            return
        dlg = TalkGroupDialog(self, self.cp, tg)
        if not dlg.exec():
            return
        edited = dlg.tg
        self._apply_edit(f"Edit contact slot {slot}",
                         lambda: self.cp.set_talkgroup(edited), slot,
                         f"contact slot {slot}")

    def delete_selected(self):
        slot = self.selected_key()
        if slot is None or self.cp is None or self._busy:
            return
        tg = self.cp.talkgroups().get(slot)
        name = tg.name if tg else ""
        if not self._confirm(
            "Delete contact",
            f"Delete contact slot {slot} “{name}”?\n\n"
            "Channels using it as TX contact are set to None.",
        ):
            return
        row = self.table.current_row()
        self._apply_delete(f"Delete contact slot {slot}",
                           lambda: self.cp.delete_talkgroup(slot), row)

    def import_csv(self):
        if self.cp is None or self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import contacts from CSV", "",
                                              "CSV files (*.csv)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                text = fh.read()
        except OSError as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return

        def apply():
            n = import_talkgroups_csv(self.cp, text)
            self.ctx.status(f"Imported {n} contact row(s) from {path}")

        result = self.ctx.apply_change("Import contacts CSV", apply)
        if result is not False:
            self.table.setFocus(Qt.FocusReason.OtherFocusReason)
            self._notify_context()

    def export_csv(self):
        if self.cp is None or self._busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export contacts to CSV",
                                              "talkgroups.csv", "CSV files (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(export_talkgroups_csv(self.cp))
            self.ctx.status(f"Exported contacts to {path}")
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))

    def _extend_context_menu(self, menu) -> None:
        menu.addSeparator()
        imp = _menu_action(menu, "folder", "Import contacts CSV…")
        imp.triggered.connect(self.import_csv)
        imp.setEnabled(self.cp is not None and not self._busy)
        exp = _menu_action(menu, "save", "Export contacts CSV…")
        exp.triggered.connect(self.export_csv)
        exp.setEnabled(self.cp is not None and not self._busy)


# -- RX groups -------------------------------------------------------------

class RxGroupsPage(ListPage):
    page_name = "RX Group Lists"
    noun_singular = "RX group"
    noun_plural = "RX group lists"
    add_title = "RX Group List"
    edit_title = "RX Group List"
    delete_title = "RX Group List"
    add_menu_label = "Add RX Group List…"
    edit_menu_label = "Edit RX Group List…"
    delete_menu_label = "Delete RX Group List…"
    add_btn_text = "Add RX group"
    edit_btn_text = "Edit…"
    delete_btn_text = "Delete"
    empty_help_text = "Add an RX group list to define which DMR IDs a channel listens to."
    columns = [
        Column("Slot", width=64, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Name", width=180),
        Column("Members", stretch=True),
        Column("Used by channels", width=150),
    ]

    def _build_controls(self, controls):
        controls.addStretch(1)
        self.add_btn = make_button("Add RX group", "plus", "Primary",
                                   "Add an RX group list")
        self.edit_btn = make_button("Edit…", "edit", tooltip="Edit selected RX group list")
        self.del_btn = make_button("Delete", "trash", "Danger",
                                   tooltip="Delete selected RX group list")
        self.add_btn.clicked.connect(self.add_selected)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.del_btn.clicked.connect(self.delete_selected)
        controls.addWidget(self.add_btn)
        controls.addWidget(self.edit_btn)
        controls.addSpacing(4)
        controls.addWidget(self.del_btn)

    def _collect_rows(self):
        if self.cp is None:
            return [], 0
        groups = self.cp.rxgroups()
        tgs = self.cp.talkgroups()
        names = {t.dmr_id: t.name for t in tgs.values()}
        usage: dict[int, list[str]] = {}
        for c in self.cp.channels():
            if c.rx_group:
                usage.setdefault(c.rx_group, []).append(str(c.number))
        rows = []
        for slot, rg in sorted(groups.items()):
            members = ", ".join(f"{names.get(m, 'ID')} ({m})" for m in rg.members)
            used = ", ".join(usage.get(slot, []))
            rows.append(TableRow(slot, [
                Cell(str(slot), sort=slot),
                Cell(rg.name or "—", sort=rg.name.casefold()),
                Cell(members or "—", sort=len(rg.members), tooltip=members or None),
                Cell(used or "—", sort=len(usage.get(slot, [])), tooltip=used or None),
            ]))
        return rows, len(groups)

    def add_selected(self):
        if self.cp is None or self._busy:
            return
        dlg = RxGroupDialog(self, self.cp, None)
        if not dlg.exec():
            return
        rg = dlg.rg
        self._apply_add(f"Add RX group {rg.slot}",
                        lambda: self.cp.set_rxgroup(rg), rg.slot,
                        f"RX group {rg.slot}")

    def edit_selected(self):
        slot = self.selected_key()
        if slot is None or self.cp is None or self._busy:
            return
        rg = self.cp.rxgroups().get(slot)
        if rg is None:
            return
        dlg = RxGroupDialog(self, self.cp, rg)
        if not dlg.exec():
            return
        edited = dlg.rg
        self._apply_edit(f"Edit RX group {slot}",
                         lambda: self.cp.set_rxgroup(edited), slot,
                         f"RX group {slot}")

    def delete_selected(self):
        slot = self.selected_key()
        if slot is None or self.cp is None or self._busy:
            return
        if not self._confirm(
            "Delete RX group",
            f"Delete RX group slot {slot}? Channels referencing it are set to None.",
        ):
            return
        row = self.table.current_row()
        self._apply_delete(f"Delete RX group {slot}",
                           lambda: self.cp.delete_rxgroup(slot), row)


# -- Radio IDs -------------------------------------------------------------

class RadioIdsPage(ListPage):
    page_name = "Radio IDs"
    noun_singular = "radio ID"
    noun_plural = "radio IDs"
    add_title = "Radio ID"
    edit_title = "Radio ID"
    delete_title = "Radio ID"
    add_menu_label = "Add Radio ID…"
    edit_menu_label = "Edit Radio ID…"
    delete_menu_label = "Delete Radio ID…"
    add_btn_text = "Add radio ID"
    edit_btn_text = "Edit…"
    delete_btn_text = "Delete"
    empty_help_text = "Add a radio ID to identify this radio on the air."
    columns = [
        Column("Index", width=70, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Name", width=180),
        Column("DMR ID", width=140, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Used by channels", stretch=True),
    ]

    def _build_controls(self, controls):
        controls.addStretch(1)
        self.add_btn = make_button("Add radio ID", "plus", "Primary",
                                   "Add a radio ID")
        self.edit_btn = make_button("Edit…", "edit", tooltip="Edit selected radio ID")
        self.del_btn = make_button("Delete", "trash", "Danger",
                                   tooltip="Delete selected radio ID")
        self.add_btn.clicked.connect(self.add_selected)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.del_btn.clicked.connect(self.delete_selected)
        controls.addWidget(self.add_btn)
        controls.addWidget(self.edit_btn)
        controls.addSpacing(4)
        controls.addWidget(self.del_btn)

    def _collect_rows(self):
        if self.cp is None:
            return [], 0
        ids = self.cp.radio_ids()
        usage: dict[int, list[str]] = {}
        for c in self.cp.channels():
            if c.radio_id:
                usage.setdefault(c.radio_id, []).append(str(c.number))
        rows = []
        for r in ids:
            used = ", ".join(usage.get(r.index, []))
            rows.append(TableRow(r.index, [
                Cell(str(r.index), sort=r.index),
                Cell(r.name or "—", sort=r.name.casefold()),
                Cell(str(r.dmr_id), sort=r.dmr_id),
                Cell(used or "—", sort=len(usage.get(r.index, [])), tooltip=used or None),
            ]))
        return rows, len(ids)

    def add_selected(self):
        if self.cp is None or self._busy:
            return
        ids = self.cp.radio_ids()
        if len(ids) >= 250:
            QMessageBox.warning(self, "Radio ID limit", "Maximum 250 radio IDs reached.")
            return
        dlg = RadioIdDialog(self, None)
        if not dlg.exec():
            return
        rid = dlg.rid
        rid.index = len(ids) + 1
        self._apply_add("Add radio ID",
                        lambda: self.cp.set_radio_ids(ids + [rid]), rid.index,
                        f"radio ID {rid.index}")

    def edit_selected(self):
        idx = self.selected_key()
        if idx is None or self.cp is None or self._busy:
            return
        ids = self.cp.radio_ids()
        if not 1 <= idx <= len(ids):
            return
        dlg = RadioIdDialog(self, ids[idx - 1])
        if not dlg.exec():
            return
        edited_ids = list(ids)
        edited_ids[idx - 1] = dlg.rid
        edited_ids[idx - 1].index = idx
        self._apply_edit(f"Edit radio ID {idx}",
                         lambda: self.cp.set_radio_ids(edited_ids), idx,
                         f"radio ID {idx}")

    def delete_selected(self):
        idx = self.selected_key()
        if idx is None or self.cp is None or self._busy:
            return
        if not self._confirm(
            "Delete radio ID",
            f"Delete radio ID {idx}? Later IDs are renumbered and channel references follow.",
        ):
            return
        row = self.table.current_row()
        self._apply_delete(f"Delete radio ID {idx}",
                           lambda: self.cp.delete_radio_id(idx), row)


# -- Encryption keys -------------------------------------------------------

class EncryptionPage(ListPage):
    page_name = "Encryption Keys"
    noun_singular = "key slot"
    noun_plural = "key slots"
    add_title = "Key"
    edit_title = "Key"
    delete_title = "Key"
    add_menu_label = "Add Key…"
    edit_menu_label = "Edit Key…"
    delete_menu_label = "Clear Key…"
    add_btn_text = "Add key…"
    edit_btn_text = "Edit…"
    delete_btn_text = "Clear"
    columns = [
        Column("Slot", width=60, align=Qt.AlignmentFlag.AlignRight, mono=True),
        Column("Name", width=150),
        Column("Type", width=100),
        Column("Key", width=290, mono=True),
        Column("Used by channels", stretch=True),
    ]

    def __init__(self, ctx):
        self._free_slots: list[int] = []
        super().__init__(ctx)

    def _build_controls(self, controls):
        self.show_material = QCheckBox("Show key material")
        fieldhelp.attach(self.show_material, "encryption.show_material")
        self.show_material.toggled.connect(self.refresh)
        controls.addWidget(self.show_material)
        controls.addStretch(1)
        self.add_btn = make_button("Add key…", "plus", "Primary",
                                   "Add an encryption key to a free slot")
        self.edit_btn = make_button("Edit…", "edit", tooltip="Edit selected key slot")
        self.rotate_btn = make_button("Rotate…", "refresh",
                                      tooltip="Replace the selected key's material in place")
        self.clear_btn = make_button("Clear", "trash", "Danger",
                                     tooltip="Clear the selected key slot")
        self.add_btn.clicked.connect(self.add_selected)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.rotate_btn.clicked.connect(self.rotate_selected)
        self.clear_btn.clicked.connect(self.clear_selected)
        for b in (self.add_btn, self.edit_btn, self.rotate_btn, self.clear_btn):
            controls.addWidget(b)

    def _update_actions(self):
        busy = self._busy
        has_cp = self.cp is not None
        slot = self.selected_key()
        key = None
        if has_cp and slot is not None:
            try:
                key = self.cp.encryption_key(int(slot))
            except Exception:  # noqa: BLE001
                key = None
        active = bool(key and key.type != 0)
        known = bool(key and key.type in ENCRYPTION_KEY_LENGTHS)
        self.add_btn.setEnabled(has_cp and bool(self._free_slots) and not busy)
        self.edit_btn.setEnabled(key is not None and known and not busy)
        self.rotate_btn.setEnabled(active and known and len(key.key) > 0 and not busy)
        self.clear_btn.setEnabled(active and not busy)

    def _update_extra_actions(self, busy, has_cp, has_sel):
        pass

    def _usage(self) -> dict[int, list[str]]:
        usage: dict[int, list[str]] = {}
        if self.cp is None:
            return usage
        for c in self.cp.channels():
            if c.encryption_key:
                usage.setdefault(c.encryption_key, []).append(str(c.number))
        return usage

    def _collect_rows(self):
        self._free_slots = []
        if self.cp is None:
            return [], 0
        keys = self.cp.encryption_keys()
        self._free_slots = [k.index for k in keys if k.type == 0]
        usage = self._usage()
        show = self.show_material.isChecked()
        rows = []
        for key in keys:
            if 0 <= key.type < len(ENCRYPTION_KEY_TYPES):
                type_label = ENCRYPTION_KEY_TYPES[key.type]
            else:
                type_label = f"Unknown ({key.type})"
            if key.type == 0:
                key_label = "—"
            elif show:
                key_label = key.key.hex() if key.key else "—"
            else:
                size = len(key.key)
                key_label = f"{'•' * min(max(size, 1), 16)} ({size} B)"
            used = ", ".join(usage.get(key.index, []))
            rows.append(TableRow(key.index, [
                Cell(str(key.index), sort=key.index),
                Cell(key.name or "—", sort=(key.name or "").casefold()),
                Cell(type_label, sort=type_label),
                Cell(key_label, sort=key_label),
                Cell(used or "—", sort=len(usage.get(key.index, [])), tooltip=used or None),
            ]))
        return rows, len(keys)

    def _handle_delete_key(self):
        self.clear_selected()

    def delete_selected(self):
        self.clear_selected()

    def add_selected(self):
        if self.cp is None or self._busy:
            return
        keys = self.cp.encryption_keys()
        free = [k.index for k in keys if k.type == 0]
        if not free:
            QMessageBox.warning(self, "Key limit", "All 32 encryption key slots are in use.")
            return
        first = free[0]
        template = EncryptionKey(index=first, key_id=first, name=f"Key {first}",
                                 type=4, key=b"")
        dlg = EncryptionKeyDialog(self, template, is_new=True, free_slots=free)
        if not dlg.exec():
            return
        key = dlg.key
        self._apply_add(f"Add encryption key {key.index}",
                        lambda: self.cp.set_encryption_key(key), key.index,
                        f"key slot {key.index}")

    def edit_selected(self):
        slot = self.selected_key()
        if slot is None or self.cp is None or self._busy:
            return
        key = self.cp.encryption_key(slot)
        if key.type not in ENCRYPTION_KEY_LENGTHS:
            QMessageBox.warning(
                self, "Unsupported key type",
                f"Key slot {slot} has unknown type {key.type}; only clearing is supported.",
            )
            return
        dlg = EncryptionKeyDialog(self, key, is_new=False)
        if not dlg.exec():
            return
        edited = dlg.key
        if edited.type == 0:
            self._apply_edit(f"Clear encryption key {slot}",
                             lambda: self.cp.clear_encryption_key(slot), slot,
                             f"key slot {slot}")
        else:
            self._apply_edit(f"Edit encryption key {slot}",
                             lambda: self.cp.set_encryption_key(edited), slot,
                             f"key slot {slot}")

    def rotate_selected(self):
        slot = self.selected_key()
        if slot is None or self.cp is None or self._busy:
            return
        key = self.cp.encryption_key(slot)
        if key.type == 0 or key.type not in ENCRYPTION_KEY_LENGTHS:
            return
        used_by = self._usage().get(slot, [])
        dlg = RotateKeyDialog(self, key, used_by)
        if not dlg.exec():
            return
        rotated = copy.deepcopy(key)
        rotated.key = dlg.material_bytes()
        self._apply_edit(f"Rotate encryption key {slot}",
                         lambda: self.cp.set_encryption_key(rotated), slot,
                         f"key slot {slot}")

    def clear_selected(self):
        slot = self.selected_key()
        if slot is None or self.cp is None or self._busy:
            return
        key = self.cp.encryption_key(slot)
        if key.type == 0:
            return
        used_by = self._usage().get(slot, [])
        msg = f"Clear encryption key {slot} ({key.name})?"
        if used_by:
            msg += (f"\n\nUsed by channel(s) {', '.join(used_by)}. "
                    "Those channels will reference an empty key until updated.")
        if not self._confirm("Clear encryption key", msg):
            return
        self._apply_edit(f"Clear encryption key {slot}",
                         lambda: self.cp.clear_encryption_key(slot), slot,
                         f"key slot {slot}")

    def _context_menu(self, table, global_pos):
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        has_sel = self.selected_key() is not None and not self._busy and self.cp is not None
        act = _menu_action(menu, "edit", "Edit…")
        act.triggered.connect(self.edit_selected)
        act.setEnabled(has_sel and self.edit_btn.isEnabled())
        act = _menu_action(menu, "refresh", "Rotate…")
        act.triggered.connect(self.rotate_selected)
        act.setEnabled(has_sel and self.rotate_btn.isEnabled())
        menu.addSeparator()
        act = _menu_action(menu, "trash", "Clear key…")
        act.triggered.connect(self.clear_selected)
        act.setEnabled(has_sel and self.clear_btn.isEnabled())
        menu.exec(global_pos)

    def on_activated(self):
        pass


# -- Settings --------------------------------------------------------------

class SettingsPage(BasePage):
    page_name = "Radio Settings"

    def __init__(self, ctx):
        super().__init__(ctx)
        self._loading = False
        self._dirty = False
        self._loaded_cp: Codeplug | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        header, self.count_label = _page_header("Radio Settings")
        self.count_label.setVisible(False)
        lay.addWidget(header)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self._build()
        for edit in self.findChildren(QLineEdit):
            edit.setMaximumWidth(440)
        for combo in self.findChildren(QComboBox):
            combo.setMaximumWidth(440)
        for spin in self.findChildren(QSpinBox):
            spin.setMaximumWidth(220)
        self.apply_bar = ApplyBar(apply_text="Apply changes", revert_text="Revert",
                                  idle_text="No unapplied changes")
        self.apply_bar.apply_clicked.connect(self.apply)
        self.apply_bar.revert_clicked.connect(self.revert)
        lay.addWidget(self.apply_bar)
        self._connect_watchers()
        self._update_bar()

    @staticmethod
    def _cb(items: list[str]) -> QComboBox:
        cb = QComboBox()
        cb.addItems(items)
        return cb

    @staticmethod
    def _spin(lo: int, hi: int) -> QSpinBox:
        sb = QSpinBox()
        sb.setRange(lo, hi)
        return sb

    @staticmethod
    def _section(parent_layout: QVBoxLayout, title: str) -> QFormLayout:
        return _form_section(parent_layout, title)

    def _build(self):
        # Tab 1: Display & Power
        scroll, body = _scroll_tab("Display & Power")
        f = self._section(body, "Startup & screen")
        self.power_on = self._cb(POWER_ON_SCREENS)
        self.line1 = QLineEdit()
        self.line1.setMaxLength(14)
        self.line2 = QLineEdit()
        self.line2.setMaxLength(14)
        self.allow_reset = QCheckBox("Allow reset via menu")
        self.auto_off = self._cb(AUTO_POWER_OFF)
        self.brightness = self._spin(1, 6)
        self.bl_duration = self._spin(0, 255)
        self.menu_exit = self._spin(0, 255)
        self.date_fmt = self._cb(DATE_FORMATS)
        self.time_show = QCheckBox("Show time")
        self.vol_prompt = QCheckBox("Volume change prompt")
        fieldhelp.add_row(f, "Power-on screen", self.power_on, "settings.power_on_screen")
        fieldhelp.add_row(f, "Power-on text line 1", self.line1, "settings.power_on_line1")
        fieldhelp.add_row(f, "Power-on text line 2", self.line2, "settings.power_on_line2")
        fieldhelp.attach(self.allow_reset, "settings.allow_reset")
        f.addRow("", self.allow_reset)
        fieldhelp.add_row(f, "Auto power off", self.auto_off, "settings.auto_power_off")
        fieldhelp.add_row(f, "Backlight brightness (1–6)", self.brightness,
                          "settings.backlight_brightness")
        fieldhelp.add_row(f, "Backlight duration (raw)", self.bl_duration,
                          "settings.backlight_duration")
        fieldhelp.add_row(f, "Menu exit time (raw)", self.menu_exit,
                          "settings.menu_exit_time")
        fieldhelp.add_row(f, "Date format", self.date_fmt, "settings.date_format")
        fieldhelp.attach(self.time_show, "settings.show_time")
        f.addRow("", self.time_show)
        fieldhelp.attach(self.vol_prompt, "settings.volume_prompt")
        f.addRow("", self.vol_prompt)
        f = self._section(body, "Display colours")
        self.colors = {}
        for key, label, help_key in [
                ("call_color", "Call display color", "settings.call_color"),
                ("standby_color", "Standby text color", "settings.standby_color"),
                ("ch_a_color", "Channel A color", "settings.ch_a_color"),
                ("ch_b_color", "Channel B color", "settings.ch_b_color"),
                ("zone_a_color", "Zone A color", "settings.zone_a_color"),
                ("zone_b_color", "Zone B color", "settings.zone_b_color")]:
            cb = self._cb(COLORS)
            self.colors[key] = cb
            fieldhelp.add_row(f, label, cb, help_key)
        f = self._section(body, "Backlight delays")
        self.tx_bl = self._spin(0, 30)
        self.rx_bl = self._spin(0, 30)
        fieldhelp.add_row(f, "TX backlight delay (raw)", self.tx_bl,
                          "settings.tx_backlight_delay")
        fieldhelp.add_row(f, "RX backlight delay (raw)", self.rx_bl,
                          "settings.rx_backlight_delay")
        body.addStretch(1)
        self.tabs.addTab(scroll, "Display && Power")

        # Tab 2: Audio & Tones
        scroll, body = _scroll_tab("Audio & Tones")
        f = self._section(body, "Alert tones & audio")
        self.tones = {}
        tone_boxes = []
        tone_help = {
            7: "settings.tone_radio_silent",
            6: "settings.tone_key",
            5: "settings.tone_sms",
            4: "settings.tone_group_call",
            3: "settings.tone_private_call",
            2: "settings.tone_call_end",
            1: "settings.tone_talk_permit",
            0: "settings.tone_startup",
        }
        for bit, label in [(7, "Radio silent"), (6, "Key tone"), (5, "SMS alert"),
                           (4, "Group call"), (3, "Private call"), (2, "Call end"),
                           (1, "Talk permit"), (0, "Startup sound")]:
            cb = QCheckBox(label)
            self.tones[bit] = cb
            fieldhelp.attach(cb, tone_help[bit])
            tone_boxes.append((label, cb))
        f.addRow("Tones", _checkbox_grid(tone_boxes, 2))
        self.voice_prompt = QCheckBox("Voice prompt")
        self.battery_low = QCheckBox("Battery low tone")
        self.tx_end_tone = self._cb(["Off", "Tone", "BDC"])
        fieldhelp.attach(self.voice_prompt, "settings.voice_prompt")
        f.addRow("", self.voice_prompt)
        fieldhelp.attach(self.battery_low, "settings.battery_low_tone")
        f.addRow("", self.battery_low)
        fieldhelp.add_row(f, "Analog TX end tone", self.tx_end_tone,
                          "settings.analog_tx_end_tone")
        self.power_save = self._cb(POWER_SAVE)
        self.weather_alarm = QCheckBox("Weather alarm")
        self.language = self._cb(["English", "Chinese"])
        self.disable_leds = QCheckBox("Disable LEDs")
        fieldhelp.add_row(f, "Power save", self.power_save, "settings.power_save")
        fieldhelp.attach(self.weather_alarm, "settings.weather_alarm")
        f.addRow("", self.weather_alarm)
        fieldhelp.add_row(f, "Language", self.language, "settings.language")
        fieldhelp.attach(self.disable_leds, "settings.disable_leds")
        f.addRow("", self.disable_leds)
        self.tbst = self._cb(TBST_TONES)
        self.tail_mode = self._cb(TAIL_MODES)
        fieldhelp.add_row(f, "TBST tone", self.tbst, "settings.tbst_tone")
        fieldhelp.add_row(f, "Tail noise reduction", self.tail_mode,
                          "settings.tail_noise_reduction")
        f = self._section(body, "Transmit & VOX")
        self.tot = self._cb(["Off"] + [f"{s} s" for s in range(15, 500, 5)])
        self.tot_prealert = self._spin(0, 10)
        self.vox_level = self._spin(0, 5)
        self.vox_delay = self._spin(0, 15)
        self.analog_mic = self._spin(0, 7)
        self.digital_mic = self._spin(0, 7)
        fieldhelp.add_row(f, "TX timeout timer (TOT)", self.tot, "settings.tot")
        fieldhelp.add_row(f, "TOT pre-alert (0=off, s)", self.tot_prealert,
                          "settings.tot_prealert")
        fieldhelp.add_row(f, "VOX level", self.vox_level, "settings.vox_level")
        fieldhelp.add_row(f, "VOX delay (raw)", self.vox_delay, "settings.vox_delay")
        fieldhelp.add_row(f, "Analog mic level", self.analog_mic, "settings.analog_mic")
        fieldhelp.add_row(f, "Digital mic level", self.digital_mic, "settings.digital_mic")
        body.addStretch(1)
        self.tabs.addTab(scroll, "Audio && Tones")

        # Tab 3: Calls & Signaling
        scroll, body = _scroll_tab("Calls & Signaling")
        f = self._section(body, "Call handling")
        self.match_group = QCheckBox("Group call match")
        self.match_private = QCheckBox("Private call match")
        fieldhelp.attach(self.match_group, "settings.group_call_match")
        fieldhelp.attach(self.match_private, "settings.private_call_match")
        self.call_hold = self._spin(1, 60)
        self.active_wait = self._spin(300, 4800)
        self.active_retries = self._spin(1, 8)
        self.pre_carrier = self._spin(0, 8640)
        f.addRow("Call match", _checkbox_grid(
            [("Group call match", self.match_group),
             ("Private call match", self.match_private)], 2))
        fieldhelp.add_row(f, "Call hold time (s)", self.call_hold,
                          "settings.call_hold_time")
        fieldhelp.add_row(f, "Active wait time (ms, step 30)", self.active_wait,
                          "settings.active_wait")
        fieldhelp.add_row(f, "Active retries", self.active_retries,
                          "settings.active_retries")
        fieldhelp.add_row(f, "Pre-carrier time (ms, step 120)", self.pre_carrier,
                          "settings.pre_carrier")
        f = self._section(body, "Decode & remote control")
        self.rm_decode = QCheckBox("Remote monitor decode")
        self.dis_decode = QCheckBox("Radio disable decode")
        self.chk_decode = QCheckBox("Radio check decode")
        self.en_decode = QCheckBox("Radio enable decode")
        self.ca_decode = QCheckBox("Call alert decode")
        fieldhelp.attach(self.rm_decode, "settings.decode_remote_monitor")
        fieldhelp.attach(self.dis_decode, "settings.decode_radio_disable")
        fieldhelp.attach(self.chk_decode, "settings.decode_radio_check")
        fieldhelp.attach(self.en_decode, "settings.decode_radio_enable")
        fieldhelp.attach(self.ca_decode, "settings.decode_call_alert")
        f.addRow("Decode", _checkbox_grid([
            ("Remote monitor decode", self.rm_decode),
            ("Radio disable decode", self.dis_decode),
            ("Radio check decode", self.chk_decode),
            ("Radio enable decode", self.en_decode),
            ("Call alert decode", self.ca_decode),
        ], 2))
        self.sms_format = self._cb(["H-SMS", "M-SMS", "D-SMS"])
        self.missed_alert = QCheckBox("Missed call alert")
        self.rm_time = self._spin(0, 120)
        fieldhelp.add_row(f, "SMS format", self.sms_format, "settings.sms_format")
        fieldhelp.attach(self.missed_alert, "settings.missed_call_alert")
        f.addRow("", self.missed_alert)
        fieldhelp.add_row(f, "Remote monitor time (s, step 10)", self.rm_time,
                          "settings.remote_monitor_time")
        body.addStretch(1)
        self.tabs.addTab(scroll, "Calls && Signaling")

        # Tab 4: GPS & Recording
        scroll, body = _scroll_tab("GPS & Recording")
        f = self._section(body, "GPS & APRS")
        self.gps_on = QCheckBox("GPS enabled")
        self.distance_unit = self._cb(DISTANCE_UNITS)
        self.gps_mode = self._cb(GPS_MODES)
        self.speed_unit = self._cb(SPEED_UNITS)
        self.gps_display = self._cb(["Degrees", "Degrees/Minutes/Seconds"])
        self.utc_zone = self._cb(UTC_ZONES)
        self.gps_period = self._spin(5, 255)
        fieldhelp.attach(self.gps_on, "settings.gps_enabled")
        f.addRow("", self.gps_on)
        fieldhelp.add_row(f, "Distance unit", self.distance_unit,
                          "settings.distance_unit")
        fieldhelp.add_row(f, "GPS mode", self.gps_mode, "settings.gps_mode")
        fieldhelp.add_row(f, "Speed unit", self.speed_unit, "settings.speed_unit")
        fieldhelp.add_row(f, "GPS display format", self.gps_display,
                          "settings.gps_display_format")
        fieldhelp.add_row(f, "UTC time zone", self.utc_zone, "settings.utc_time_zone")
        fieldhelp.add_row(f, "GPS measure period (s)", self.gps_period,
                          "settings.gps_period")
        f = self._section(body, "Voice recording")
        self.record_enabled = QCheckBox("Voice recording enabled")
        self.record_type = self._cb(["Receive", "Transmit", "Receive + Transmit"])
        fieldhelp.attach(self.record_enabled, "settings.recording_enabled")
        f.addRow("", self.record_enabled)
        fieldhelp.add_row(f, "Recording type", self.record_type,
                          "settings.recording_type")
        f = self._section(body, "Dual watch")
        self.dual_watch = self._cb(["Single", "Double Wait", "Single Wait"])
        self.only_channel = QCheckBox("Only channel mode")
        self.dual_hang = self._spin(0, 6500)
        fieldhelp.add_row(f, "Dual watch", self.dual_watch, "settings.dual_watch")
        fieldhelp.attach(self.only_channel, "settings.only_channel_mode")
        f.addRow("", self.only_channel)
        fieldhelp.add_row(f, "Dual watch hang time (ms, step 500)", self.dual_hang,
                          "settings.dual_watch_hang")
        body.addStretch(1)
        self.tabs.addTab(scroll, "GPS && Recording")

    def _connect_watchers(self):
        for w in self.findChildren(QLineEdit):
            w.textEdited.connect(self._on_edited)
        for w in self.findChildren(QComboBox):
            w.currentIndexChanged.connect(self._on_edited)
        for w in self.findChildren(QCheckBox):
            w.toggled.connect(self._on_edited)
        for w in self.findChildren(QSpinBox):
            w.valueChanged.connect(self._on_edited)

    def _on_edited(self, *_args):
        if self._loading:
            return
        if not self._dirty:
            self._dirty = True
            self._update_bar()
            self.content_changed.emit()

    def _update_bar(self):
        has_cp = self.cp is not None
        self.apply_bar.set_dirty(self._dirty, enabled=has_cp and not self._busy)

    def is_dirty(self) -> bool:
        return self._dirty

    def set_busy(self, busy: bool) -> None:
        super().set_busy(busy)
        self.tabs.setEnabled(self.cp is not None and not busy)
        self.apply_bar.set_busy(busy)
        if not busy and self.cp is not None:
            self.apply_bar.set_dirty(self._dirty, enabled=True)

    def focus_default(self) -> None:
        self.tabs.setFocus(Qt.FocusReason.OtherFocusReason)

    def refresh(self):
        if self.cp is None:
            self._dirty = False
            self._loaded_cp = None
            self.tabs.setEnabled(False)
            self.apply_bar.set_dirty(False, enabled=False)
            return
        if self._dirty and self.cp is self._loaded_cp:
            self.tabs.setEnabled(not self._busy)
            self.apply_bar.set_dirty(True, enabled=not self._busy)
            return
        self._load_from_codeplug()

    def _load_from_codeplug(self):
        self._loading = True
        try:
            s = self.cp.get_settings()
            self.power_on.setCurrentIndex(min(s.power_on_screen, len(POWER_ON_SCREENS) - 1))
            self.line1.setText(s.power_on_line1)
            self.line2.setText(s.power_on_line2)
            self.allow_reset.setChecked(s.allow_reset)
            self.auto_off.setCurrentIndex(min(s.auto_power_off, len(AUTO_POWER_OFF) - 1))
            self.brightness.setValue(s.backlight_brightness + 1)
            self.bl_duration.setValue(s.backlight_duration)
            self.menu_exit.setValue(s.menu_exit_time)
            self.date_fmt.setCurrentIndex(1 if s.display_flags & 0x08 else 0)
            self.time_show.setChecked(bool(s.display_flags & 0x01))
            self.vol_prompt.setChecked(bool(s.display_flags & 0x10))
            for key, cb in self.colors.items():
                cb.setCurrentIndex(min(getattr(s, key), len(COLORS) - 1))
            self.tx_bl.setValue(min(30, s.tx_backlight_delay))
            self.rx_bl.setValue(min(30, s.rx_backlight_delay))
            for bit, cb in self.tones.items():
                cb.setChecked(bool(s.tone_flags & (1 << bit)))
            self.voice_prompt.setChecked(bool(s.audio_flags & 0x80))
            self.battery_low.setChecked(bool(s.audio_flags & 0x40))
            self.tx_end_tone.setCurrentIndex(min(2, (s.audio_flags >> 4) & 0x03))
            self.power_save.setCurrentIndex(min(3, (s.power_flags >> 4) & 0x0F))
            self.weather_alarm.setChecked(bool(s.power_flags & 0x04))
            self.language.setCurrentIndex(1 if s.power_flags & 0x02 else 0)
            self.disable_leds.setChecked(bool(s.power_flags & 0x01))
            self.tbst.setCurrentIndex(min(3, (s.tone_flags2 >> 4) & 0x0F))
            self.tail_mode.setCurrentIndex(min(3, s.tone_flags2 & 0x03))
            if s.tot == 0:
                self.tot.setCurrentIndex(0)
            else:
                secs = 15 + (s.tot - 1) * 5
                idx = 1 + max(0, min(96, (secs - 15) // 5))
                self.tot.setCurrentIndex(idx)
            self.tot_prealert.setValue(s.tot_prealert)
            self.vox_level.setValue(s.vox_level)
            self.vox_delay.setValue(s.vox_delay)
            self.analog_mic.setValue(s.analog_mic)
            self.digital_mic.setValue(s.digital_mic)
            self.match_group.setChecked(bool(s.call_flags & 0x02))
            self.match_private.setChecked(bool(s.call_flags & 0x01))
            self.call_hold.setValue(max(1, s.call_hold_time))
            self.active_wait.setValue(max(300, min(4800, 300 + (max(1, s.active_wait) - 1) * 30)))
            self.active_retries.setValue(max(1, min(8, s.active_retries)))
            self.pre_carrier.setValue(min(8640, s.pre_carrier * 120))
            self.rm_decode.setChecked(bool(s.decode_flags & 0x80))
            self.dis_decode.setChecked(bool(s.decode_flags & 0x40))
            self.chk_decode.setChecked(bool(s.decode_flags & 0x20))
            self.en_decode.setChecked(bool(s.decode_flags & 0x10))
            self.ca_decode.setChecked(bool(s.decode_flags & 0x08))
            self.sms_format.setCurrentIndex(min(2, (s.decode_flags >> 1) & 0x03))
            self.missed_alert.setChecked(bool(s.decode_flags & 0x01))
            self.rm_time.setValue(min(120, s.remote_monitor_time * 10))
            self.gps_on.setChecked(bool(s.gps_flags & 0x01))
            self.distance_unit.setCurrentIndex(1 if s.gps_flags & 0x02 else 0)
            self.gps_mode.setCurrentIndex(min(2, (s.gps_flags >> 2) & 0x03))
            self.speed_unit.setCurrentIndex(min(2, (s.gps_flags >> 4) & 0x03))
            self.gps_display.setCurrentIndex(1 if s.gps_flags & 0x40 else 0)
            self.utc_zone.setCurrentIndex(min(s.utc_zone, len(UTC_ZONES) - 1))
            self.gps_period.setValue(min(255, s.gps_period + 5))
            self.record_enabled.setChecked(bool(s.record_flags & 0x01))
            self.record_type.setCurrentIndex(min(2, (s.record_flags >> 1) & 0x03))
            self.dual_watch.setCurrentIndex(min(2, (s.display_mode >> 6) & 0x03))
            self.only_channel.setChecked(bool(s.display_mode & 0x01))
            self.dual_hang.setValue(min(6500, s.dual_watch_hang * 500))
        finally:
            self._loading = False
        self._loaded_cp = self.cp
        self._dirty = False
        self.tabs.setEnabled(not self._busy)
        self.apply_bar.set_dirty(False, enabled=not self._busy)

    def apply(self):
        if self.cp is None or self._busy:
            return
        s = copy.deepcopy(self.cp.get_settings())
        s.power_on_screen = self.power_on.currentIndex()
        s.power_on_line1 = self.line1.text()
        s.power_on_line2 = self.line2.text()
        s.allow_reset = self.allow_reset.isChecked()
        s.auto_power_off = self.auto_off.currentIndex()
        s.backlight_brightness = self.brightness.value() - 1
        s.backlight_duration = self.bl_duration.value()
        s.menu_exit_time = self.menu_exit.value()
        df = s.display_flags & ~0x19
        df |= 0x08 if self.date_fmt.currentIndex() == 1 else 0
        df |= 0x01 if self.time_show.isChecked() else 0
        df |= 0x10 if self.vol_prompt.isChecked() else 0
        s.display_flags = df
        for key, cb in self.colors.items():
            setattr(s, key, cb.currentIndex())
        s.tx_backlight_delay = self.tx_bl.value()
        s.rx_backlight_delay = self.rx_bl.value()
        tf = 0
        for bit, cb in self.tones.items():
            if cb.isChecked():
                tf |= 1 << bit
        s.tone_flags = tf
        af = s.audio_flags & ~0xF0
        af |= 0x80 if self.voice_prompt.isChecked() else 0
        af |= 0x40 if self.battery_low.isChecked() else 0
        af |= (self.tx_end_tone.currentIndex() & 0x03) << 4
        s.audio_flags = af
        pf = s.power_flags & 0x0F
        pf |= (self.power_save.currentIndex() & 0x0F) << 4
        pf |= 0x04 if self.weather_alarm.isChecked() else 0
        pf |= 0x02 if self.language.currentIndex() == 1 else 0
        pf |= 0x01 if self.disable_leds.isChecked() else 0
        s.power_flags = pf
        t2 = (s.tone_flags2 & ~0xF3) | ((self.tbst.currentIndex() & 0x0F) << 4) | (self.tail_mode.currentIndex() & 0x03)
        s.tone_flags2 = t2
        s.tot = 0 if self.tot.currentIndex() == 0 else 1 + (self.tot.currentIndex() - 1)
        s.tot_prealert = self.tot_prealert.value()
        s.vox_level = self.vox_level.value()
        s.vox_delay = self.vox_delay.value()
        s.analog_mic = self.analog_mic.value()
        s.digital_mic = self.digital_mic.value()
        s.call_flags = (0x02 if self.match_group.isChecked() else 0) | (0x01 if self.match_private.isChecked() else 0)
        s.call_hold_time = self.call_hold.value()
        s.active_wait = (self.active_wait.value() - 300) // 30 + 1
        s.active_retries = self.active_retries.value()
        s.pre_carrier = self.pre_carrier.value() // 120
        d = s.decode_flags & 0x07
        d |= 0x80 if self.rm_decode.isChecked() else 0
        d |= 0x40 if self.dis_decode.isChecked() else 0
        d |= 0x20 if self.chk_decode.isChecked() else 0
        d |= 0x10 if self.en_decode.isChecked() else 0
        d |= 0x08 if self.ca_decode.isChecked() else 0
        d |= (self.sms_format.currentIndex() & 0x03) << 1
        d |= 0x01 if self.missed_alert.isChecked() else 0
        s.decode_flags = d
        s.remote_monitor_time = self.rm_time.value() // 10
        g = s.gps_flags & 0x80
        g |= 0x01 if self.gps_on.isChecked() else 0
        g |= 0x02 if self.distance_unit.currentIndex() == 1 else 0
        g |= (self.gps_mode.currentIndex() & 0x03) << 2
        g |= (self.speed_unit.currentIndex() & 0x03) << 4
        g |= 0x40 if self.gps_display.currentIndex() == 1 else 0
        s.gps_flags = g
        s.utc_zone = self.utc_zone.currentIndex()
        s.gps_period = max(0, self.gps_period.value() - 5)
        r = s.record_flags & 0xF8
        r |= 0x01 if self.record_enabled.isChecked() else 0
        r |= (self.record_type.currentIndex() & 0x03) << 1
        s.record_flags = r
        s.display_mode = (s.display_mode & 0x3F) | ((self.dual_watch.currentIndex() & 0x03) << 6)
        s.display_mode = (s.display_mode & 0xFE) | (1 if self.only_channel.isChecked() else 0)
        s.dual_watch_hang = (self.dual_hang.value() // 500) & 0xFF
        result = self.ctx.apply_change("Edit radio settings",
                                       lambda: self.cp.set_settings(s))
        if result is False:
            return
        self._dirty = False
        self._loaded_cp = self.cp
        self._update_bar()
        self.content_changed.emit()

    def revert(self):
        if self.cp is None or self._busy:
            return
        had_dirty = self._dirty
        self._load_from_codeplug()
        if had_dirty:
            status = getattr(self.ctx, "status", None)
            if status:
                status("Reverted unapplied settings changes.")
            self.content_changed.emit()


# -- Key functions ---------------------------------------------------------

class KeysPage(BasePage):
    page_name = "Key Functions"
    KEYS = ["SK1", "SK2", "TK", "P1", "P2", "P3"]

    def __init__(self, ctx):
        super().__init__(ctx)
        self._loading = False
        self._dirty = False
        self._loaded_cp: Codeplug | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)
        header, self.count_label = _page_header("Key Functions")
        self.count_label.setVisible(False)
        outer.addWidget(header)
        content = QVBoxLayout()
        content.setSpacing(12)
        panel = QFrame()
        panel.setObjectName("Panel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(14, 12, 14, 14)
        pl.setSpacing(8)
        title = QLabel("Programmable keys")
        title.setObjectName("PanelTitle")
        pl.addWidget(title)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        for col, text in enumerate(("Key", "Short press", "Long press")):
            lab = QLabel(text)
            lab.setObjectName("SectionTitle")
            grid.addWidget(lab, 0, col)
        self.key_cbs: list[tuple[QComboBox, QComboBox]] = []
        for i, name in enumerate(self.KEYS):
            lab = QLabel(name)
            lab.setObjectName("KeyName")
            short_cb = QComboBox()
            short_cb.addItems(KEY_FUNCTIONS)
            maybe_set_accessible = short_cb.setAccessibleName(f"{name} short press")
            fieldhelp.attach(short_cb, "keys.short_press")
            long_cb = QComboBox()
            long_cb.addItems(KEY_FUNCTIONS)
            long_cb.setAccessibleName(f"{name} long press")
            fieldhelp.attach(long_cb, "keys.long_press")
            grid.addWidget(lab, i + 1, 0)
            grid.addWidget(short_cb, i + 1, 1)
            grid.addWidget(long_cb, i + 1, 2)
            self.key_cbs.append((short_cb, long_cb))
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        pl.addLayout(grid)
        content.addWidget(panel)
        lock_panel = QFrame()
        lock_panel.setObjectName("Panel")
        ll = QVBoxLayout(lock_panel)
        ll.setContentsMargins(14, 12, 14, 14)
        ll.setSpacing(8)
        lock_title = QLabel("Keypad lock")
        lock_title.setObjectName("PanelTitle")
        ll.addWidget(lock_title)
        self.lock_auto = QCheckBox("Automatic keypad lock")
        self.lock_knob = QCheckBox("Knob lock")
        self.lock_side = QCheckBox("Side key lock")
        fieldhelp.attach(self.lock_auto, "keys.lock_auto")
        fieldhelp.attach(self.lock_knob, "keys.lock_knob")
        fieldhelp.attach(self.lock_side, "keys.lock_side")
        self.lock_delay = QSpinBox()
        self.lock_delay.setRange(5, 60)
        self.long_press = QSpinBox()
        self.long_press.setRange(1, 5)
        lock_form = QFormLayout()
        lock_form.setContentsMargins(0, 0, 0, 0)
        lock_form.setHorizontalSpacing(12)
        lock_form.setVerticalSpacing(8)
        lock_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lock_form.addRow("", _checkbox_grid([
            ("Automatic keypad lock", self.lock_auto),
            ("Knob lock", self.lock_knob),
            ("Side key lock", self.lock_side),
        ], 3))
        fieldhelp.add_row(lock_form, "Auto lock delay (s)", self.lock_delay,
                          "keys.lock_delay")
        fieldhelp.add_row(lock_form, "Long press time (1–5)", self.long_press,
                          "keys.long_press_time")
        ll.addLayout(lock_form)
        content.addWidget(lock_panel)
        content.addStretch(1)
        outer.addLayout(content, 1)
        self.apply_bar = ApplyBar(apply_text="Apply changes", revert_text="Revert",
                                  idle_text="No unapplied changes")
        self.apply_bar.apply_clicked.connect(self.apply)
        self.apply_bar.revert_clicked.connect(self.revert)
        outer.addWidget(self.apply_bar)
        for w in self.findChildren(QComboBox):
            w.currentIndexChanged.connect(self._on_edited)
        for w in self.findChildren(QCheckBox):
            w.toggled.connect(self._on_edited)
        for w in self.findChildren(QSpinBox):
            w.valueChanged.connect(self._on_edited)
        self._update_bar()

    def _on_edited(self, *_args):
        if self._loading:
            return
        if not self._dirty:
            self._dirty = True
            self._update_bar()
            self.content_changed.emit()

    def _update_bar(self):
        self.apply_bar.set_dirty(self._dirty, enabled=self.cp is not None and not self._busy)

    def is_dirty(self) -> bool:
        return self._dirty

    def set_busy(self, busy: bool) -> None:
        super().set_busy(busy)
        self._apply_enabled_widgets(self.cp is not None and not busy)
        self.apply_bar.set_busy(busy)
        if not busy and self.cp is not None:
            self.apply_bar.set_dirty(self._dirty, enabled=True)

    def focus_default(self) -> None:
        if self.key_cbs:
            self.key_cbs[0][0].setFocus(Qt.FocusReason.OtherFocusReason)

    def _apply_enabled_widgets(self, enabled: bool):
        for short_cb, long_cb in self.key_cbs:
            short_cb.setEnabled(enabled)
            long_cb.setEnabled(enabled)
        for w in (self.lock_auto, self.lock_knob, self.lock_side,
                  self.lock_delay, self.long_press):
            w.setEnabled(enabled)

    def refresh(self):
        if self.cp is None:
            self._dirty = False
            self._loaded_cp = None
            self._apply_enabled_widgets(False)
            self.apply_bar.set_dirty(False, enabled=False)
            return
        if self._dirty and self.cp is self._loaded_cp:
            self._apply_enabled_widgets(not self._busy)
            self.apply_bar.set_dirty(True, enabled=not self._busy)
            return
        self._loading = True
        try:
            s = self.cp.get_settings()
            for i, (short_cb, long_cb) in enumerate(self.key_cbs):
                sval = s.key_functions[2 * i] if 2 * i < len(s.key_functions) else 0
                lval = s.key_functions[2 * i + 1] if 2 * i + 1 < len(s.key_functions) else 0
                short_cb.setCurrentIndex(sval if 0 <= sval < len(KEY_FUNCTIONS) else 0)
                long_cb.setCurrentIndex(lval if 0 <= lval < len(KEY_FUNCTIONS) else 0)
            self.lock_auto.setChecked(bool(s.lock_flags & 0x01))
            self.lock_knob.setChecked(bool(s.lock_flags & 0x02))
            self.lock_side.setChecked(bool(s.lock_flags & 0x04))
            self.lock_delay.setValue(max(5, min(60, s.lock_delay)))
            self.long_press.setValue(max(1, min(5, s.long_press_time)))
        finally:
            self._loading = False
        self._loaded_cp = self.cp
        self._dirty = False
        self._apply_enabled_widgets(not self._busy)
        self.apply_bar.set_dirty(False, enabled=not self._busy)

    def apply(self):
        if self.cp is None or self._busy:
            return
        s = copy.deepcopy(self.cp.get_settings())
        funcs = []
        for short_cb, long_cb in self.key_cbs:
            funcs += [short_cb.currentIndex(), long_cb.currentIndex()]
        s.key_functions = funcs
        s.lock_flags = ((1 if self.lock_auto.isChecked() else 0)
                        | (2 if self.lock_knob.isChecked() else 0)
                        | (4 if self.lock_side.isChecked() else 0))
        s.lock_delay = self.lock_delay.value()
        s.long_press_time = self.long_press.value()
        result = self.ctx.apply_change("Edit key functions",
                                       lambda: self.cp.set_settings(s))
        if result is False:
            return
        self._dirty = False
        self._loaded_cp = self.cp
        self._update_bar()
        self.content_changed.emit()

    def revert(self):
        if self.cp is None or self._busy:
            return
        had_dirty = self._dirty
        self._dirty = False
        self.refresh()
        if had_dirty:
            status = getattr(self.ctx, "status", None)
            if status:
                status("Reverted unapplied key function changes.")
            self.content_changed.emit()


# -- Serial log ------------------------------------------------------------

class LogPage(BasePage):
    page_name = "Serial Log"

    def __init__(self, ctx):
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        header, self.count_label = _page_header("Serial Log")
        self.count_label.setVisible(False)
        lay.addWidget(header)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        hint = QLabel("Radio traffic, file events and operation traces")
        hint.setObjectName("HintLabel")
        bar.addWidget(hint, 1)
        self.copy_btn = make_button("Copy log", "copy", tooltip="Copy the entire log to the clipboard")
        clear_btn = make_button("Clear log", "trash", tooltip="Clear the log view")
        bar.addWidget(self.copy_btn)
        bar.addWidget(clear_btn)
        lay.addLayout(bar)
        self.view = QPlainTextEdit()
        self.view.setObjectName("LogView")
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setMaximumBlockCount(2000)
        self.view.setFont(mono_font())
        self.view.setPlaceholderText("Radio traffic and file events appear here.")
        lay.addWidget(self.view, 1)
        clear_btn.clicked.connect(self.view.clear)
        self.copy_btn.clicked.connect(self._copy)

    def _copy(self) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(self.view.toPlainText())

    def append(self, text: str):
        sb = self.view.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 4
        self.view.appendPlainText(text)
        if at_bottom:
            sb.setValue(sb.maximum())


class RadioLogPage(LogPage):
    pass
