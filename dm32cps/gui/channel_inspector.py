"""Persistent channel detail/editor panel for the Channels workspace."""

from __future__ import annotations

import copy

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget,
)

from ..codec import Codeplug
from ..encoding import CHANNEL_MODES
from ..model import Channel
from .dialogs import ChannelForm, FieldError
from .widgets import ApplyBar, icon_button


class ChannelInspector(QFrame):
    apply_requested = Signal()
    revert_requested = Signal()
    hide_requested = Signal()
    dirty_changed = Signal(bool)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("DetailPanel")
        self._form: ChannelForm | None = None
        self._cp: Codeplug | None = None
        self._number: int | None = None
        self._loaded = False
        self._dirty = False
        self._busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        header = QFrame()
        header.setObjectName("InspectorHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(12, 10, 8, 10)
        hl.setSpacing(8)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.title_label = QLabel("Channel details")
        self.title_label.setObjectName("PanelTitle")
        self.subtitle_label = QLabel("Select a channel to view and edit its settings.")
        self.subtitle_label.setObjectName("HintSmall")
        self.subtitle_label.setWordWrap(True)
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)
        hl.addLayout(titles, 1)
        self.hide_btn = icon_button("close", "Hide channel details (F6)", "Hide channel details")
        hl.addWidget(self.hide_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(header)

        self.stack = QStackedWidget()
        self.placeholder = QWidget()
        pl = QVBoxLayout(self.placeholder)
        pl.setContentsMargins(20, 24, 20, 24)
        pl.setSpacing(6)
        pl.addStretch(1)
        self.placeholder_title = QLabel("Select a channel")
        self.placeholder_title.setObjectName("EmptyTitle")
        self.placeholder_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder_title.setWordWrap(True)
        self.placeholder_text = QLabel(
            "Choose a channel from the list to view and edit its frequencies, "
            "mode and DMR settings here."
        )
        self.placeholder_text.setObjectName("EmptyText")
        self.placeholder_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder_text.setWordWrap(True)
        pl.addWidget(self.placeholder_title)
        pl.addWidget(self.placeholder_text)
        pl.addStretch(1)
        self.stack.addWidget(self.placeholder)

        self.editor = QWidget()
        el = QVBoxLayout(self.editor)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(0)
        self._form_host = QWidget()
        self._form_layout = QVBoxLayout(self._form_host)
        self._form_layout.setContentsMargins(10, 10, 10, 8)
        self._form_layout.setSpacing(0)
        el.addWidget(self._form_host, 1)
        self.error_label = QLabel("")
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.setWordWrap(True)
        self.error_label.setContentsMargins(12, 0, 12, 6)
        self.error_label.setVisible(False)
        el.addWidget(self.error_label)
        bar_host = QWidget()
        bl = QVBoxLayout(bar_host)
        bl.setContentsMargins(8, 0, 8, 8)
        self.apply_bar = ApplyBar(apply_text="Apply", revert_text="Revert",
                                  idle_text="No changes",
                                  dirty_text="Unapplied edits")
        bl.addWidget(self.apply_bar)
        el.addWidget(bar_host)
        self.stack.addWidget(self.editor)
        lay.addWidget(self.stack, 1)
        self.stack.setCurrentWidget(self.placeholder)

        self.hide_btn.clicked.connect(self.hide_requested)
        self.apply_bar.apply_clicked.connect(self.apply_requested)
        self.apply_bar.revert_clicked.connect(self.revert_requested)
        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(seq), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self._shortcut_apply)

    def _shortcut_apply(self) -> None:
        if self._loaded and self._dirty and not self._busy:
            self.apply_requested.emit()

    # -- state -------------------------------------------------------------

    def is_dirty(self) -> bool:
        return self._dirty

    def has_channel(self) -> bool:
        return self._loaded

    def channel_number(self) -> int | None:
        return self._number

    def _ensure_form(self, cp: Codeplug, channel: Channel) -> ChannelForm:
        if self._form is None:
            self._form = ChannelForm(cp, channel, self._form_host, compact=True, scrollable=True)
            self._form.edited.connect(self._on_edited)
            self._form_layout.addWidget(self._form)
        return self._form

    def _on_edited(self) -> None:
        if not self._dirty:
            self._dirty = True
            self.error_label.setVisible(False)
            self.apply_bar.set_dirty(True, enabled=not self._busy)
            self.dirty_changed.emit(True)

    def _set_clean(self) -> None:
        was_dirty = self._dirty
        self._dirty = False
        self.apply_bar.set_dirty(False, enabled=not self._busy)
        if was_dirty:
            self.dirty_changed.emit(False)

    def set_empty(self, title: str = "Channel details",
                  description: str = "Select a channel to view and edit its settings.") -> None:
        self.placeholder_title.setText(title)
        self.placeholder_text.setText(description)
        self.title_label.setText("Channel details")
        self.subtitle_label.setText("No channel selected")
        self.stack.setCurrentWidget(self.placeholder)
        self._loaded = False
        self._number = None
        self._cp = None
        self.error_label.setVisible(False)
        self._set_clean()

    def load(self, cp: Codeplug, channel: Channel, *, preserve_if_dirty: bool = False) -> None:
        if (preserve_if_dirty and self._loaded and self._dirty
                and self._number == channel.number and self._cp is cp):
            return
        form = self._ensure_form(cp, channel)
        form.load(cp, channel)
        self._cp = cp
        self._number = channel.number
        self._loaded = True
        self.error_label.setVisible(False)
        self._update_header(channel)
        self.stack.setCurrentWidget(self.editor)
        self._set_clean()

    def reload(self) -> None:
        if self._cp is None or self._number is None:
            return
        try:
            channel = self._cp.get_channel(self._number)
        except Exception:  # noqa: BLE001 - channel no longer exists
            self.set_empty("Channel no longer exists",
                           "The selected channel was removed or renumbered.")
            return
        self.load(self._cp, channel)

    def mark_applied(self, channel: Channel) -> None:
        if self._form is not None:
            self._form.channel = copy.deepcopy(channel)
        self._number = channel.number
        self.error_label.setVisible(False)
        self._update_header(channel)
        self._set_clean()

    def _update_header(self, channel: Channel) -> None:
        self.title_label.setText(f"Channel {channel.number}")
        mode = CHANNEL_MODES[channel.mode] if 0 <= channel.mode < len(CHANNEL_MODES) else "?"
        parts = [channel.name or "Unnamed", mode]
        if channel.rx_hz:
            parts.append(f"{channel.rx_hz / 1_000_000:.5f} MHz")
        self.subtitle_label.setText(" · ".join(parts))

    def show_error(self, message: str, field: QWidget | None = None) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        if field is not None and self._form is not None:
            self._form.focus_field(field)

    def clear_error(self) -> None:
        self.error_label.setVisible(False)

    def validate_channel(self) -> Channel:
        if self._form is None:
            raise FieldError("No channel selected.")
        return self._form.validate_channel()

    def focus_editor(self) -> None:
        if self._form is None or not self._loaded:
            return
        self._form.tabs.setCurrentIndex(0)
        self._form.focus_field(self._form.name_edit)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if self._form is not None:
            self._form.setEnabled(not busy)
        self.apply_bar.set_busy(busy)
        if not busy and self._form is not None:
            self._form.setEnabled(True)
            self.apply_bar.set_dirty(self._dirty, enabled=True)
