"""Preferences dialog for appearance and field help."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QColorDialog, QDialog, QDialogButtonBox,
    QFileDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QRadioButton, QVBoxLayout,
)

from .fieldhelp import HelpController
from .theme import BUILTIN_SCHEMES, Scheme, ThemeManager

_BUILTIN_NAMES = frozenset(scheme.name for scheme in BUILTIN_SCHEMES)


def _swatch(accent: str) -> QIcon:
    pixmap = QPixmap(16, 16)
    pixmap.fill(QColor(accent))
    return QIcon(pixmap)


class PreferencesDialog(QDialog):
    """Appearance and help preferences with live theme preview."""

    def __init__(self, parent=None, *, manager: ThemeManager | None = None,
                 settings=None):
        if isinstance(parent, ThemeManager):
            manager = parent
            parent = None
        super().__init__(parent)
        if manager is not None:
            self._manager = manager
        elif settings is not None:
            self._manager = ThemeManager(settings=settings)
        else:
            self._manager = ThemeManager.instance()
        self._initial_mode = self._manager.mode
        self._initial_scheme = self._manager.scheme_name
        self._loading = True
        self._finished = False
        self.setWindowTitle("Preferences")
        self.setMinimumSize(480, 420)
        self.resize(540, 500)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        appearance_title = QLabel("Appearance")
        appearance_title.setObjectName("FormSectionTitle")
        layout.addWidget(appearance_title)

        mode_label = QLabel("Mode")
        mode_label.setObjectName("HintLabel")
        layout.addWidget(mode_label)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(16)
        self.mode_radios: dict[str, QRadioButton] = {}
        self.mode_group = QButtonGroup(self)
        for key, text in (("system", "System"), ("light", "Light"), ("dark", "Dark")):
            radio = QRadioButton(text)
            radio.setObjectName(f"mode{key.capitalize()}")
            self.mode_radios[key] = radio
            self.mode_group.addButton(radio)
            mode_row.addWidget(radio)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        scheme_label = QLabel("Color scheme")
        scheme_label.setObjectName("HintLabel")
        layout.addWidget(scheme_label)
        self.scheme_list = QListWidget()
        self.scheme_list.setObjectName("SchemeList")
        self.scheme_list.setMinimumHeight(160)
        layout.addWidget(self.scheme_list, 1)

        scheme_buttons = QHBoxLayout()
        scheme_buttons.setSpacing(8)
        self.new_btn = QPushButton("New…")
        self.import_btn = QPushButton("Import…")
        self.export_btn = QPushButton("Export…")
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("Danger")
        for btn in (self.new_btn, self.import_btn, self.export_btn):
            scheme_buttons.addWidget(btn)
        scheme_buttons.addStretch(1)
        scheme_buttons.addWidget(self.delete_btn)
        layout.addLayout(scheme_buttons)

        help_title = QLabel("Help")
        help_title.setObjectName("FormSectionTitle")
        layout.addWidget(help_title)
        self.field_help_check = QCheckBox("Show field help tooltips")
        self.field_help_check.setObjectName("fieldHelpCheck")
        self._help = HelpController.instance()
        self._initial_help = self._help.enabled()
        self.field_help_check.setChecked(self._initial_help)
        layout.addWidget(self.field_help_check)
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._load_controls()
        self._loading = False
        self._connect_signals()

    def _load_controls(self) -> None:
        radio = self.mode_radios.get(self._manager.mode)
        if radio is not None:
            radio.setChecked(True)
        self._refresh_schemes(select_name=self._manager.scheme_name)

    def _connect_signals(self) -> None:
        for key, radio in self.mode_radios.items():
            radio.toggled.connect(
                lambda checked, mode=key: self._mode_toggled(mode, checked))
        self.scheme_list.currentItemChanged.connect(self._scheme_changed)
        self.new_btn.clicked.connect(self._new_scheme)
        self.import_btn.clicked.connect(self._import_scheme)
        self.export_btn.clicked.connect(self._export_scheme)
        self.delete_btn.clicked.connect(self._delete_scheme)
        self.field_help_check.toggled.connect(self._help.set_enabled)

    def _refresh_schemes(self, select_name: str | None = None) -> None:
        previous = select_name or self._selected_scheme_name()
        self.scheme_list.blockSignals(True)
        self.scheme_list.clear()
        for scheme in self._manager.schemes():
            item = QListWidgetItem(_swatch(scheme.accent), scheme.name)
            item.setData(Qt.ItemDataRole.UserRole, scheme.name)
            self.scheme_list.addItem(item)
        selected = self._manager.scheme_name if previous is None else previous
        for row in range(self.scheme_list.count()):
            if self.scheme_list.item(row).data(Qt.ItemDataRole.UserRole) == selected:
                self.scheme_list.setCurrentRow(row)
                break
        self.scheme_list.blockSignals(False)
        self._update_delete_enabled()

    def _selected_scheme_name(self) -> str | None:
        item = self.scheme_list.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _update_delete_enabled(self) -> None:
        name = self._selected_scheme_name()
        self.delete_btn.setEnabled(name is not None and name not in _BUILTIN_NAMES)

    def _mode_toggled(self, mode: str, checked: bool) -> None:
        if self._loading or not checked:
            return
        try:
            self._manager.set_mode(mode)
        except ValueError as exc:
            QMessageBox.warning(self, "Appearance", str(exc))

    def _scheme_changed(self, current, _previous) -> None:
        if self._loading or current is None:
            return
        name = current.data(Qt.ItemDataRole.UserRole)
        try:
            self._manager.set_scheme(name)
        except ValueError as exc:
            QMessageBox.warning(self, "Color scheme", str(exc))
        self._update_delete_enabled()

    def _new_scheme(self) -> None:
        name, ok = QInputDialog.getText(self, "New scheme", "Scheme name:")
        if not ok:
            return
        name = name.strip()
        if not name:
            QMessageBox.warning(self, "New scheme", "Scheme name cannot be empty.")
            return
        current = self._manager.current_scheme()
        bases = ["Dark", "Light"]
        default_base = 1 if current.base == "light" else 0
        base_label, ok = QInputDialog.getItem(
            self, "New scheme", "Base:", bases, default_base, False)
        if not ok:
            return
        initial = QColor(self._manager.colors()["accent"])
        color = QColorDialog.getColor(initial, self, "Choose accent color")
        if not color.isValid():
            return
        scheme = Scheme(name, base_label.lower(), color.name(), {})
        try:
            self._manager.save_user_scheme(scheme)
        except ValueError as exc:
            QMessageBox.warning(self, "New scheme", str(exc))
            return
        self._refresh_schemes(select_name=name)
        try:
            self._manager.set_scheme(name)
        except ValueError as exc:
            QMessageBox.warning(self, "New scheme", str(exc))

    def _import_scheme(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import color scheme", "",
            "Color schemes (*.json);;All files (*)")
        if not path:
            return
        try:
            scheme = self._manager.import_scheme(path)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Import color scheme", str(exc))
            return
        self._refresh_schemes(select_name=scheme.name)
        try:
            self._manager.set_scheme(scheme.name)
        except ValueError as exc:
            QMessageBox.warning(self, "Import color scheme", str(exc))

    def _export_scheme(self) -> None:
        name = self._selected_scheme_name()
        if name is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export color scheme", f"{name}.json",
            "Color schemes (*.json);;All files (*)")
        if not path:
            return
        try:
            self._manager.export_scheme(name, path)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Export color scheme", str(exc))

    def _delete_scheme(self) -> None:
        name = self._selected_scheme_name()
        if name is None or name in _BUILTIN_NAMES:
            return
        self._manager.delete_user_scheme(name)
        self._refresh_schemes(select_name=self._manager.scheme_name)

    def _restore_initial(self) -> None:
        try:
            if self._manager.scheme_name != self._initial_scheme:
                self._manager.set_scheme(self._initial_scheme)
        except ValueError:
            pass
        if self._manager.mode != self._initial_mode:
            self._manager.set_mode(self._initial_mode)
        if self._help.enabled() != self._initial_help:
            self._help.set_enabled(self._initial_help)

    def done(self, result: int) -> None:
        if result != QDialog.DialogCode.Accepted and not self._finished:
            self._finished = True
            self._restore_initial()
        super().done(result)
