"""Shared desktop widgets and table helpers for DM32-CPS."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QFontMetrics, QGuiApplication, QKeySequence,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMenu, QPushButton, QSizePolicy, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from . import icons
from .theme import base_point_size

_KEEP = object()


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def mono_font(point_size: float | None = None) -> QFont:
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    if point_size is None:
        point_size = base_point_size()
    if point_size > 0:
        font.setPointSizeF(point_size)
    return font


def make_button(text: str, icon_name: str | None = None, object_name: str | None = None,
                tooltip: str | None = None) -> QPushButton:
    btn = QPushButton(text)
    if icon_name:
        icons.bind_icon(btn, icon_name)
        btn.setIconSize(QSize(16, 16))
    if object_name:
        btn.setObjectName(object_name)
    if tooltip:
        btn.setToolTip(tooltip)
    return btn


def icon_button(icon_name: str, tooltip: str, accessible_name: str | None = None,
                size: int = 30) -> QToolButton:
    btn = QToolButton()
    icons.bind_icon(btn, icon_name)
    btn.setIconSize(QSize(18, 18))
    btn.setFixedSize(size, size)
    btn.setAutoRaise(True)
    btn.setToolTip(tooltip)
    btn.setAccessibleName(accessible_name or tooltip)
    return btn


@dataclass
class Column:
    title: str
    width: int | None = None
    align: Qt.AlignmentFlag | None = None
    mono: bool = False
    stretch: bool = False


@dataclass
class Cell:
    text: str
    sort: Any = None
    tooltip: str | None = None
    mono: bool | None = None
    align: Qt.AlignmentFlag | None = None
    color: str | None = None


@dataclass
class TableRow:
    key: Any
    cells: list[Cell] = field(default_factory=list)


class DataTable(QTableWidget):
    """QTableWidget with stable-key selection, Python sorting and context menus."""

    edit_requested = Signal()
    delete_requested = Signal()

    def __init__(self, columns: list[Column], parent: QWidget | None = None):
        super().__init__(0, len(columns), parent)
        self._columns = columns
        self._rows: list[TableRow] = []
        self._view: list[TableRow] = []
        self._sort_col = -1
        self._sort_order = Qt.SortOrder.AscendingOrder
        self._context_menu_handler: Callable[[DataTable, QPoint], None] | None = None
        self._mono_font = mono_font()
        self._ui_scale = max(1.0, base_point_size() / 11.0)
        self.setHorizontalHeaderLabels([c.title for c in columns])
        for i, col in enumerate(columns):
            hitem = self.horizontalHeaderItem(i)
            if hitem is not None:
                align = col.align if col.align is not None else Qt.AlignmentFlag.AlignLeft
                hitem.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setSortingEnabled(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.verticalHeader().setVisible(False)
        base_height = max(30, QFontMetrics(QApplication.font()).height() + 11)
        # QFontMetrics uses the polished application font; scale by the
        # captured base point size when the system font size differs.
        if self._ui_scale > 1.0:
            base_height = max(base_height, int(round(19 * 1.4 * self._ui_scale)))
        self.verticalHeader().setDefaultSectionSize(base_height)
        self.verticalHeader().setMinimumSectionSize(24)
        header = self.horizontalHeader()
        header.setSectionsClickable(True)
        header.setHighlightSections(False)
        header.setSortIndicatorShown(False)
        header.setMinimumSectionSize(34)
        header.setStretchLastSection(False)
        for i, col in enumerate(columns):
            if col.stretch:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
                if col.width:
                    self.setColumnWidth(i, int(round(col.width * self._ui_scale)))
        header.sectionClicked.connect(self._header_clicked)
        self.doubleClicked.connect(lambda _idx: self.edit_requested.emit())
        self.customContextMenuRequested.connect(self._show_context_menu)

    # -- data -------------------------------------------------------------

    def set_context_menu_handler(self, handler: Callable[[DataTable, QPoint], None]) -> None:
        self._context_menu_handler = handler

    def keys(self) -> list[Any]:
        return [row.key for row in self._view]

    def current_row(self) -> int | None:
        rows = self.selectionModel().selectedRows() if self.selectionModel() else []
        if not rows:
            return None
        row = rows[0].row()
        return row if 0 <= row < len(self._view) else None

    def current_key(self) -> Any:
        row = self.current_row()
        return self._view[row].key if row is not None else None

    def _row_for_key(self, key: Any) -> int | None:
        for i, row in enumerate(self._view):
            if row.key == key:
                return i
        return None

    def _sort_key(self, row: TableRow):
        if self._sort_col < 0 or self._sort_col >= len(row.cells):
            return (1, "")
        cell = row.cells[self._sort_col]
        value = cell.sort if cell.sort is not None else (cell.text or "")
        if isinstance(value, bool):
            return (0, float(value))
        if isinstance(value, (int, float)):
            return (0, float(value))
        return (1, str(value).casefold())

    def _render(self, selected_key: Any, reveal: bool, restore_scroll: bool) -> bool:
        hpos = self.horizontalScrollBar().value()
        vpos = self.verticalScrollBar().value()
        view = list(self._rows)
        if 0 <= self._sort_col < len(self._columns):
            view = sorted(view, key=self._sort_key, reverse=self._sort_order == Qt.SortOrder.DescendingOrder)
        self._view = view
        updates = self.updatesEnabled()
        self.setUpdatesEnabled(False)
        self.blockSignals(True)
        try:
            self.setRowCount(0)
            self.setRowCount(len(view))
            for r, row in enumerate(view):
                for col_idx, cell in enumerate(row.cells[: len(self._columns)]):
                    col = self._columns[col_idx]
                    item = QTableWidgetItem(str(cell.text))
                    align = cell.align if cell.align is not None else col.align
                    if align is None:
                        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                    else:
                        align = align | Qt.AlignmentFlag.AlignVCenter
                    item.setTextAlignment(align)
                    mono = cell.mono if cell.mono is not None else col.mono
                    if mono:
                        item.setFont(self._mono_font)
                    tip = cell.tooltip if cell.tooltip is not None else (str(cell.text) if cell.text else None)
                    if tip:
                        item.setToolTip(tip)
                    if cell.color:
                        item.setForeground(QColor(cell.color))
                    self.setItem(r, col_idx, item)
            self.horizontalScrollBar().setValue(hpos)
            found = False
            target_row = self._row_for_key(selected_key) if selected_key is not None else None
            if target_row is not None:
                self.selectRow(target_row)
                self.setCurrentCell(target_row, 0)
                found = True
                if reveal:
                    self.scrollToItem(self.item(target_row, 0), QAbstractItemView.ScrollHint.EnsureVisible)
            else:
                self.clearSelection()
            if restore_scroll and not (found and reveal):
                self.verticalScrollBar().setValue(vpos)
            elif not found and restore_scroll:
                self.verticalScrollBar().setValue(min(vpos, max(0, self.verticalScrollBar().maximum())))
        finally:
            self.blockSignals(False)
            self.setUpdatesEnabled(updates)
        return found

    def set_rows(self, rows: list[TableRow], selected_key: Any = _KEEP,
                 *, reveal: bool = False) -> None:
        previous = self.current_key()
        target = previous if selected_key is _KEEP else selected_key
        auto_reveal = reveal or (target is not None and target != previous)
        self._rows = list(rows)
        self._render(target, reveal=auto_reveal, restore_scroll=True)

    def select_key(self, key: Any, *, reveal: bool = True) -> bool:
        row = self._row_for_key(key)
        if row is None:
            self.clearSelection()
            return False
        self.selectRow(row)
        self.setCurrentCell(row, 0)
        if reveal:
            self.scrollToItem(self.item(row, 0), QAbstractItemView.ScrollHint.EnsureVisible)
        return True

    def select_row_index(self, index: int, *, reveal: bool = True) -> bool:
        if not self._view:
            return False
        index = max(0, min(index, len(self._view) - 1))
        return self.select_key(self._view[index].key, reveal=reveal)

    # -- sorting ----------------------------------------------------------

    def _header_clicked(self, col: int) -> None:
        if col == self._sort_col:
            self._sort_order = (Qt.SortOrder.DescendingOrder
                                if self._sort_order == Qt.SortOrder.AscendingOrder
                                else Qt.SortOrder.AscendingOrder)
        else:
            self._sort_col = col
            self._sort_order = Qt.SortOrder.AscendingOrder
        header = self.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.setSortIndicator(col, self._sort_order)
        key = self.current_key()
        self._render(key, reveal=key is not None, restore_scroll=False)

    # -- interaction ------------------------------------------------------

    def _show_context_menu(self, pos: QPoint) -> None:
        row = self.rowAt(pos.y())
        if row < 0 or self._context_menu_handler is None:
            return
        if self.current_row() != row:
            self.selectRow(row)
            self.setCurrentCell(row, 0)
            if self.current_row() != row:
                return
        if self._context_menu_handler is not None:
            self._context_menu_handler(self, self.viewport().mapToGlobal(pos))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if event.key() == Qt.Key.Key_Delete:
                self.delete_requested.emit()
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2):
                self.edit_requested.emit()
                event.accept()
                return
        if (event.matches(QKeySequence.StandardKey.Copy)
                and self.current_row() is not None):
            row = self._view[self.current_row()]
            QGuiApplication.clipboard().setText("\t".join(c.text for c in row.cells))
            event.accept()
            return
        super().keyPressEvent(event)


class EmptyState(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._buttons: list[QWidget] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(10)
        lay.addStretch(1)
        self.title = QLabel("")
        self.title.setObjectName("EmptyTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.text = QLabel("")
        self.text.setObjectName("EmptyText")
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        self.buttons_row = QHBoxLayout()
        self.buttons_row.setSpacing(8)
        self.buttons_row.addStretch(1)
        self.buttons_row.addStretch(1)
        lay.addLayout(self.buttons_row)
        lay.addStretch(1)

    def set_message(self, title: str, description: str = "",
                    primary: tuple[str, Callable[[], None]] | None = None,
                    secondary: tuple[str, Callable[[], None]] | None = None) -> None:
        for btn in self._buttons:
            self.buttons_row.removeWidget(btn)
            btn.deleteLater()
        self._buttons.clear()
        self.title.setText(title)
        self.text.setText(description)
        self.text.setVisible(bool(description))
        for spec, obj in ((primary, "Primary"), (secondary, None)):
            if not spec:
                continue
            label, callback = spec
            btn = make_button(label, object_name=obj)
            btn.clicked.connect(callback)
            self.buttons_row.insertWidget(self.buttons_row.count() - 2, btn)
            self._buttons.append(btn)


class NoticeBar(QFrame):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("NoticeBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 8, 7)
        lay.setSpacing(8)
        self._icon = QLabel()
        icons.bind_pixmap(self._icon, "info", "info", 16)
        lay.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        lay.addWidget(self.label, 1)
        self.action_btn = QPushButton("")
        self.action_btn.setObjectName("Ghost")
        self.action_btn.setVisible(False)
        lay.addWidget(self.action_btn)
        self.close_btn = icon_button("close", "Dismiss message", size=24)
        lay.addWidget(self.close_btn)
        self.close_btn.clicked.connect(self.clear)
        self._callback: Callable[[], None] | None = None
        self.action_btn.clicked.connect(self._run_action)
        self.setVisible(False)

    def _run_action(self) -> None:
        cb = self._callback
        self.clear()
        if cb:
            cb()

    def show_message(self, text: str, action_text: str | None = None,
                     action_cb: Callable[[], None] | None = None,
                     icon_name: str = "info", color: str | None = None) -> None:
        self.label.setText(text)
        self._callback = action_cb
        self.action_btn.setVisible(bool(action_text and action_cb))
        if action_text:
            self.action_btn.setText(action_text)
        icons.bind_pixmap(self._icon, icon_name, color or "info", 16)
        self.setVisible(True)

    def clear(self) -> None:
        self._callback = None
        self.setVisible(False)


class SearchField(QLineEdit):
    def __init__(self, placeholder: str = "Filter…", parent: QWidget | None = None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self.setAccessibleName(placeholder.rstrip("…").strip())
        self.setMinimumWidth(150)
        search_action = self.addAction(
            icons.icon("search", "muted"), QLineEdit.ActionPosition.LeadingPosition)
        icons.bind_icon(search_action, "search", "muted")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() == Qt.Key.Key_Escape and self.text():
            self.clear()
            event.accept()
            return
        super().keyPressEvent(event)


class ApplyBar(QFrame):
    apply_clicked = Signal()
    revert_clicked = Signal()

    def __init__(self, parent: QWidget | None = None, *,
                 apply_text: str = "Apply changes", revert_text: str = "Revert",
                 idle_text: str = "No unapplied changes",
                 dirty_text: str = "Unapplied changes"):
        super().__init__(parent)
        self.setObjectName("ApplyBar")
        self._idle_text = idle_text
        self._dirty_text = dirty_text
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        self.state_label = QLabel(idle_text)
        self.state_label.setObjectName("ApplyState")
        self.state_label.setWordWrap(True)
        self.state_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.state_label.setMinimumWidth(0)
        lay.addWidget(self.state_label, 1)
        self.revert_btn = make_button(revert_text, tooltip="Discard unapplied form changes")
        self.apply_btn = make_button(apply_text, icon_name="check", object_name="Primary",
                                     tooltip=f"{apply_text} (Ctrl+Enter)")
        lay.addWidget(self.revert_btn)
        lay.addWidget(self.apply_btn)
        self.revert_btn.clicked.connect(self.revert_clicked)
        self.apply_btn.clicked.connect(self.apply_clicked)
        self._dirty = False
        self._enabled = True
        self._sync()

    def set_dirty(self, dirty: bool, *, enabled: bool = True,
                  apply_text: str | None = None) -> None:
        self._dirty = dirty
        self._enabled = enabled
        if apply_text:
            self.apply_btn.setText(apply_text)
            self.apply_btn.setToolTip(f"{apply_text} (Ctrl+Enter)")
        self.state_label.setText(self._dirty_text if dirty else self._idle_text)
        self.state_label.setProperty("state", "dirty" if dirty else "clean")
        repolish(self.state_label)
        self._sync()

    def _sync(self) -> None:
        self.apply_btn.setEnabled(self._dirty and self._enabled)
        self.revert_btn.setEnabled(self._dirty and self._enabled)
        if not self._enabled:
            self.state_label.setText("Editing unavailable while the radio is busy")
        elif self._dirty:
            self.state_label.setText(self._dirty_text)
        else:
            self.state_label.setText(self._idle_text)

    def set_busy(self, busy: bool) -> None:
        self._enabled = not busy
        self._sync()

    def is_dirty(self) -> bool:
        return self._dirty


def menu_with_actions(menu: QMenu, actions: list[tuple[Any, bool]]) -> None:
    """Add (action, enabled) pairs to a context menu."""
    for action, enabled in actions:
        menu.addAction(action)
        action.setEnabled(enabled)
