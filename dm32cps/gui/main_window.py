"""Main window, command routing and background radio tasks for DM32-CPS."""

from __future__ import annotations

import datetime as _dt
import os
import traceback

from PySide6.QtCore import QSettings, QSize, QStandardPaths, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QDragEnterEvent, QDropEvent, QGuiApplication,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QStatusBar, QToolBar,
    QToolButton, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__, protocol as p
from ..backup import read_full_backup
from ..codec import Codeplug
from ..image import (
    execute_write_plan, load_data_file, plan_write, read_codeplug_from_radio,
    save_data_file, write_codeplug_to_radio,
)
from ..radio import (
    Dm32Radio, RadioInfo, available_ports, default_port_placeholder,
    is_hotplug_port, preferred_port,
)
from . import icons
from .backup_dialog import BackupRestoreDialog
from .dialogs import WriteConfirmDialog
from .fieldhelp import HelpController
from .firmware_dialog import FirmwareUpgradeDialog
from .glossary import GlossaryDialog
from .pages import (
    ChannelsPage, EncryptionPage, KeysPage, LogPage, OverviewPage,
    RadioIdsPage, RxGroupsPage, ScansPage, SettingsPage, TalkGroupsPage,
    ZonesPage,
)
from .preferences import PreferencesDialog
from .theme import ThemeManager, base_point_size, ui_scale
from .widgets import icon_button, make_button, mono_font, repolish


PAGE_SPECS = [
    ("Overview", "overview", OverviewPage, "Ctrl+1"),
    ("Channels", "channels", ChannelsPage, "Ctrl+2"),
    ("Zones", "zones", ZonesPage, "Ctrl+3"),
    ("Scan Lists", "scans", ScansPage, "Ctrl+4"),
    ("Talk Groups", "talkgroups", TalkGroupsPage, "Ctrl+5"),
    ("RX Group Lists", "rxgroups", RxGroupsPage, "Ctrl+6"),
    ("Radio IDs", "radioids", RadioIdsPage, "Ctrl+7"),
    ("Encryption Keys", "encryption", EncryptionPage, "Ctrl+8"),
    ("Radio Settings", "settings", SettingsPage, "Ctrl+9"),
    ("Key Functions", "keyfunctions", KeysPage, "Ctrl+0"),
    ("Serial Log", "seriallog", LogPage, "Ctrl+Shift+L"),
]

SHORTCUT_ROWS = [
    ("File", "Ctrl+O", "Open .data file"),
    ("File", "Ctrl+S", "Save"),
    ("File", "Ctrl+Shift+S", "Save As"),
    ("File", "Ctrl+Q", "Quit"),
    ("Edit", "Ctrl+Z", "Undo codeplug change (text fields keep text undo)"),
    ("Edit", "F2 / Enter", "Edit selected item (focus channel editor)"),
    ("Edit", "Delete", "Delete selected item in a list"),
    ("Edit", "Ctrl+C", "Copy selected table row as tab-separated text"),
    ("Edit", "Ctrl+F", "Filter the current list"),
    ("Edit", "Ctrl+,", "Open preferences"),
    ("Edit", "F7", "Validate codeplug"),
    ("Edit", "Ctrl+Enter", "Apply changes in channel editor"),
    ("Radio", "Ctrl+R", "Read from radio"),
    ("Radio", "Ctrl+W", "Write to radio (plan and confirm)"),
    ("Radio", "F5", "Rescan serial ports"),
    ("View", "F9", "Toggle navigation pane"),
    ("View", "F6", "Toggle channel details pane"),
    ("View", "Ctrl+1", "Overview"),
    ("View", "Ctrl+2", "Channels"),
    ("View", "Ctrl+3", "Zones"),
    ("View", "Ctrl+4", "Scan Lists"),
    ("View", "Ctrl+5", "Talk Groups"),
    ("View", "Ctrl+6", "RX Group Lists"),
    ("View", "Ctrl+7", "Radio IDs"),
    ("View", "Ctrl+8", "Encryption Keys"),
    ("View", "Ctrl+9", "Radio Settings"),
    ("View", "Ctrl+0", "Key Functions"),
    ("View", "Ctrl+Shift+L", "Serial Log"),
    ("Help", "F1", "Keyboard shortcuts"),
]


class TaskCancelled(Exception):
    pass


class Task(QThread):
    progressed = Signal(str, int, int)
    traced = Signal(str, bytes)
    done = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, fn, parent=None, *, cancellable: bool = False):
        super().__init__(parent)
        self.fn = fn
        self.cancellable = cancellable
        self._cancel_requested = False

    def cancel(self) -> None:
        self._cancel_requested = True

    def run(self):
        try:
            def progress(msg, cur=0, total=0):
                if self.cancellable and self._cancel_requested:
                    raise TaskCancelled()
                self.progressed.emit(str(msg), int(cur), int(total))

            def trace(direction, data):
                self.traced.emit(str(direction), bytes(data))

            result = self.fn(progress, trace)
            if self.cancellable and self._cancel_requested:
                raise TaskCancelled()
            self.done.emit(result)
        except TaskCancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001 - report to UI
            self.failed.emit(f"{exc}")


class MainWindow(QMainWindow):
    def __init__(self, initial_path: str | None = None, *, settings: QSettings | None = None):
        super().__init__()
        self._settings = settings if settings is not None else QSettings("dm32cps", "dm32cps")
        self.codeplug: Codeplug | None = None
        self.path: str | None = None
        self.radio_info: RadioInfo | None = None
        self.undo_stack: list[tuple[str, Codeplug]] = []
        self.task: Task | None = None
        self._trace_lines = 0
        self._task_title = ""
        self._recent_files: list[str] = []
        self._last_dir = ""
        self._nav_collapsed = False
        self._nav_collapsed_pref = False
        self._nav_auto_collapsed = False
        self._nav_manual_override = False
        self._nav_adjusting = False
        self._syncing_actions = False
        self._details_pref = True
        self._details_manual_override = False
        self._details_adjusting = False
        self._saved_page = 0
        self._saved_splitter_state = None
        self._saved_details = True
        self._saved_port = ""
        self._recent_actions: list[QAction] = []
        self.last_full_backup_path: str | None = None
        self.setWindowTitle(APP_NAME)
        icons.bind_icon(self, "channels", "accent")
        self.resize(1280, 820)
        self.setMinimumSize(680, 480)
        self.setAcceptDrops(True)

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_body()
        self._build_status()
        self._build_shortcuts()
        self._load_session_preferences()
        self.overview.set_recent_files(self._recent_files)
        ports_now = available_ports()
        preferred = None
        if self._saved_port:
            standard_hotplug = is_hotplug_port(self._saved_port)
            if self._saved_port in ports_now or not standard_hotplug or not ports_now:
                preferred = self._saved_port
        self._refresh_ports(preferred=preferred, announce=False)
        self._connect_signals()
        self.nav.setCurrentRow(self._nav_row_for_page(0))
        self.refresh_all()
        self._apply_loaded_session()
        if initial_path:
            self.open_path(initial_path)
        else:
            self._try_reopen_last_file()
        self._apply_responsive_nav()
        QTimer.singleShot(0, self._post_show_setup)

    def _post_show_setup(self) -> None:
        self._apply_responsive_nav()
        self._apply_responsive_toolbar()
        if self.codeplug is None and self.stack.currentIndex() == 0:
            self.overview.read_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    # -- actions, menus, toolbar -------------------------------------------

    def _make_action(self, text: str, shortcut: str | None, slot, icon_name: str | None = None,
                     tip: str = "", *, checkable: bool = False) -> QAction:
        act = QAction(text, self)
        if icon_name:
            icons.bind_icon(act, icon_name)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.setToolTip(tip or text.replace("…", ""))
        act.setStatusTip(tip or text.replace("…", ""))
        act.setCheckable(checkable)
        if slot is not None:
            act.triggered.connect(slot)
        return act

    def _build_actions(self) -> None:
        self.act_open = self._make_action("Open .data…", "Ctrl+O", self.open_dialog, "open",
                                          "Open a CPS .data codeplug file (Ctrl+O)")
        self.act_save = self._make_action("Save", "Ctrl+S", self.save, "save",
                                          "Save the codeplug to its .data file (Ctrl+S)")
        self.act_save_as = self._make_action("Save As…", "Ctrl+Shift+S", self.save_as, "save",
                                             "Save the codeplug to a new .data file (Ctrl+Shift+S)")
        self.act_quit = self._make_action("Quit", "Ctrl+Q", self.close, None,
                                          "Quit DM32-CPS (Ctrl+Q)")
        self.act_undo = self._make_action("Undo", "Ctrl+Z", self.undo, "undo",
                                          "Undo the last codeplug change (Ctrl+Z)")
        self.act_validate = self._make_action("Validate Codeplug", "F7", self.validate, "validate",
                                              "Check the codeplug for structural issues (F7)")
        self.act_add = self._make_action("Add…", None, self._context_add, "plus",
                                         "Add a new item to the current page")
        self.act_edit = self._make_action("Edit Selected", "F2", self._context_edit, "edit",
                                          "Edit the selected item (F2)")
        self.act_duplicate = self._make_action("Duplicate Selected", None, self._context_duplicate,
                                               "copy", "Duplicate the selected item")
        self.act_delete = self._make_action("Delete Selected", None, self._context_delete, "trash",
                                            "Delete the selected item")
        self.act_find = self._make_action("Filter List", "Ctrl+F", self._context_find, "search",
                                          "Focus the list filter (Ctrl+F)")
        self.act_preferences = self._make_action(
            "Preferences…", "Ctrl+,", self.show_preferences, None,
            "Change appearance and help settings (Ctrl+,)")
        self.act_read = self._make_action("Read from Radio", "Ctrl+R", self.read_radio, "read",
                                          "Download the codeplug from the connected radio (Ctrl+R)")
        self.act_write = self._make_action("Write to Radio…", "Ctrl+W", self.write_radio, "write",
                                           "Compare pages, confirm, then write and verify (Ctrl+W)")
        self.act_open_snapshot = self._make_action(
            "Open Snapshot…", None, self.open_snapshot_dialog, "backup",
            "Open a copy saved automatically when you read the radio; write it back to restore")
        self.act_full_backup = self._make_action(
            "Full-Page Backup…", None, self.full_page_backup, "backup",
            "Save every live radio page, including calibration pages (0x02/0x69), "
            "to a .dm32bak file")
        self.act_restore_backup = self._make_action(
            "Restore Full-Page Backup…", None, self.restore_backup_dialog, "restore",
            "Compare a full-page .dm32bak backup with the radio and restore pages safely")
        self.act_firmware_upgrade = self._make_action(
            "Firmware Upgrade…", None, self.firmware_upgrade_dialog, "firmware",
            "Flash a validated BFUV32-V2 firmware .bin image through the bootloader")
        self.act_rescan_ports = self._make_action("Rescan Serial Ports", "F5", self._rescan_ports,
                                                  "refresh", "Rescan serial ports (F5)")
        self.act_nav_pane = self._make_action("Navigation Pane", "F9", None, "panelleft",
                                              "Show or hide the navigation pane (F9)",
                                              checkable=True)
        self.act_nav_pane.setChecked(True)
        self.act_nav_pane.toggled.connect(self._on_nav_action_toggled)
        self.act_details = self._make_action("Channel Details", "F6", None, "panelright",
                                             "Show or hide channel details on the Channels page (F6)",
                                             checkable=True)
        self.act_details.setChecked(True)
        self.act_details.toggled.connect(self._on_details_action_toggled)
        self.act_shortcuts = self._make_action("Keyboard Shortcuts", "F1",
                                               self.show_shortcuts_dialog, "keyfunctions",
                                               "Show the keyboard shortcut reference (F1)")
        self.act_about = self._make_action("About DM32-CPS", None, self.show_about, "info",
                                           "About this application")
        help_controller = HelpController.instance(self._settings)
        self.act_field_help = self._make_action(
            "Show Field Help", None, None, None,
            "Show plain-English help tooltips for form fields", checkable=True)
        self.act_field_help.setChecked(help_controller.enabled())
        self.act_field_help.toggled.connect(help_controller.set_enabled)
        help_controller.changed.connect(self.act_field_help.setChecked)
        self.act_dmr_basics = self._make_action(
            "DMR Basics…", None, self.show_dmr_basics, "info",
            "Open the searchable DMR glossary")
        self.page_action_group = QActionGroup(self)
        self.page_action_group.setExclusive(True)
        self.page_actions: list[QAction] = []
        for i, (title, icon_name, _cls, shortcut) in enumerate(PAGE_SPECS):
            act = QAction(title, self)
            icons.bind_icon(act, icon_name)
            act.setCheckable(True)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            act.setToolTip(f"{title} ({shortcut})" if shortcut else title)
            act.triggered.connect(lambda _checked=False, idx=i: self.go_to_page(idx, focus=True))
            self.page_action_group.addAction(act)
            self.page_actions.append(act)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m_file = mb.addMenu("&File")
        m_file.addAction(self.act_open)
        self.recent_menu = m_file.addMenu("Open Recent")
        m_file.addAction(self.act_open_snapshot)
        m_file.addSeparator()
        m_file.addAction(self.act_save)
        m_file.addAction(self.act_save_as)
        m_file.addSeparator()
        m_file.addAction(self.act_quit)

        m_edit = mb.addMenu("&Edit")
        m_edit.addAction(self.act_undo)
        m_edit.addSeparator()
        m_edit.addAction(self.act_add)
        m_edit.addAction(self.act_edit)
        m_edit.addAction(self.act_duplicate)
        m_edit.addAction(self.act_delete)
        m_edit.addSeparator()
        m_edit.addAction(self.act_find)
        m_edit.addSeparator()
        m_edit.addAction(self.act_preferences)
        m_edit.addSeparator()
        m_edit.addAction(self.act_validate)

        m_radio = mb.addMenu("&Radio")
        m_radio.addAction(self.act_read)
        m_radio.addAction(self.act_write)
        m_radio.addSeparator()
        m_radio.addAction(self.act_validate)
        m_radio.addSeparator()
        m_radio.addAction(self.act_rescan_ports)
        self.port_menu = m_radio.addMenu("Serial Port")
        self.port_menu.aboutToShow.connect(self._populate_port_menu)

        m_tools = mb.addMenu("&Tools")
        m_tools.addAction(self.act_full_backup)
        m_tools.addAction(self.act_restore_backup)
        m_tools.addSeparator()
        m_tools.addAction(self.act_firmware_upgrade)
        self.tools_menu = m_tools

        m_view = mb.addMenu("&View")
        m_view.addAction(self.act_nav_pane)
        m_view.addAction(self.act_details)
        m_view.addSeparator()
        for act in self.page_actions:
            m_view.addAction(act)

        m_help = mb.addMenu("&Help")
        m_help.addAction(self.act_field_help)
        m_help.addAction(self.act_dmr_basics)
        m_help.addSeparator()
        m_help.addAction(self.act_shortcuts)
        m_help.addSeparator()
        m_help.addAction(self.act_about)

    def _build_toolbar(self) -> None:
        tb = QToolBar("Main")
        tb.setObjectName("MainToolBar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setIconSize(QSize(18, 18))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
        tb.addAction(self.act_open)
        tb.addAction(self.act_save)
        tb.addSeparator()
        tb.addAction(self.act_undo)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(self.act_read)
        tb.addAction(self.act_write)
        write_btn = tb.widgetForAction(self.act_write)
        if write_btn is not None:
            write_btn.setObjectName("PrimaryToolButton")
        self.toolbar = tb

    # -- body / sidebar ----------------------------------------------------

    def _build_body(self) -> None:
        central = QWidget()
        central.setObjectName("ContentRoot")
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = QWidget()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(212)
        sl = QVBoxLayout(self.sidebar)
        sl.setContentsMargins(10, 12, 10, 10)
        sl.setSpacing(10)

        brand_row = QWidget()
        bl = QHBoxLayout(brand_row)
        bl.setContentsMargins(2, 0, 0, 0)
        bl.setSpacing(8)
        self.brand_logo = QLabel()
        icons.bind_pixmap(self.brand_logo, "channels", "text_secondary", 20)
        self.brand_logo.setFixedSize(20, 20)
        self.brand_text = QWidget()
        btl = QHBoxLayout(self.brand_text)
        btl.setContentsMargins(0, 0, 0, 0)
        btl.setSpacing(0)
        title = QLabel("DM32-CPS")
        title.setObjectName("AppTitle")
        btl.addWidget(title)
        self.nav_toggle = icon_button("panelleft", "Collapse navigation (F9)",
                                      "Toggle navigation pane", size=28)
        bl.addWidget(self.brand_logo)
        bl.addWidget(self.brand_text, 1)
        bl.addWidget(self.nav_toggle)
        self._brand_row = brand_row
        self._brand_layout = bl
        sl.addWidget(brand_row)

        self.radio_section = QWidget()
        rl = QVBoxLayout(self.radio_section)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        radio_title = QLabel("Radio")
        radio_title.setObjectName("SectionTitle")
        rl.addWidget(radio_title)
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.radio_status_dot = QLabel()
        self.radio_status_dot.setObjectName("RadioStatusDot")
        self.radio_status_dot.setProperty("state", "offline")
        self.radio_status_dot.setFixedSize(8, 8)
        self.radio_status_dot.setAccessibleName("Radio status")
        repolish(self.radio_status_dot)
        self.radio_label = QLabel("Not connected")
        self.radio_label.setObjectName("HintSmall")
        self.radio_label.setWordWrap(True)
        status_row.addWidget(self.radio_status_dot, 0, Qt.AlignmentFlag.AlignTop)
        status_row.addWidget(self.radio_label, 1)
        rl.addLayout(status_row)
        port_row = QHBoxLayout()
        port_row.setSpacing(4)
        self.port_cb = QComboBox()
        self.port_cb.setEditable(True)
        self.port_cb.setMinimumWidth(80)
        self.port_cb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.port_cb.setPlaceholderText(default_port_placeholder())
        self.port_cb.setToolTip(
            f"Serial port of the programming cable (e.g. {default_port_placeholder()})"
        )
        self.port_cb.setAccessibleName("Serial port")
        self.port_refresh = icon_button("refresh", "Rescan serial ports (F5)",
                                        "Rescan serial ports", size=30)
        port_row.addWidget(self.port_cb, 1)
        port_row.addWidget(self.port_refresh)
        rl.addLayout(port_row)
        sl.addWidget(self.radio_section)

        self.nav = QListWidget()
        self.nav.setObjectName("NavList")
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setFrameShape(QFrame.Shape.NoFrame)
        self.nav.setAccessibleName("Codeplug sections")
        self._nav_titles: list[tuple[str, str | None]] = []
        self._nav_page_items: list[QListWidgetItem] = []
        self._nav_headers: list[tuple[str, QListWidgetItem]] = []
        self._nav_rows: list[int] = []
        self._nav_page_for_row: dict[int, int] = {}
        header_before = {0: "Codeplug", 8: "Radio", 10: "Tools"}
        for page_index, (title, icon_name, _cls, shortcut) in enumerate(PAGE_SPECS):
            if page_index in header_before:
                self._add_nav_header(header_before[page_index])
            item = QListWidgetItem(title)
            icons.bind_icon(item, icon_name)
            tip = f"{title} ({shortcut})" if shortcut else title
            item.setToolTip(tip)
            self.nav.addItem(item)
            row = self.nav.count() - 1
            self._nav_page_items.append(item)
            self._nav_titles.append((title, shortcut))
            self._nav_rows.append(row)
            self._nav_page_for_row[row] = page_index
        sl.addWidget(self.nav, 1)

        self.sidebar_footer = QWidget()
        fl = QVBoxLayout(self.sidebar_footer)
        fl.setContentsMargins(2, 0, 2, 0)
        fl.setSpacing(3)
        self.file_label = QLabel("No codeplug loaded")
        self.file_label.setObjectName("HintSmall")
        self.file_label.setWordWrap(True)
        self.version_label = QLabel(f"v{__version__} · unofficial")
        self.version_label.setObjectName("AppSubtitle")
        fl.addWidget(self.file_label)
        fl.addWidget(self.version_label)
        sl.addWidget(self.sidebar_footer)

        root.addWidget(self.sidebar)

        content = QWidget()
        content.setObjectName("ContentRoot")
        cly = QVBoxLayout(content)
        cly.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        cly.addWidget(self.stack)
        root.addWidget(content, 1)
        self.setCentralWidget(central)

        self.pages: list = []
        self.page_classes = {cls: i for i, (_t, _ic, cls, _s) in enumerate(PAGE_SPECS)}
        self.overview = self._add_page(OverviewPage)
        self.channels_page = self._add_page(ChannelsPage)
        self.zones_page = self._add_page(ZonesPage)
        self.scans_page = self._add_page(ScansPage)
        self.tg_page = self._add_page(TalkGroupsPage)
        self.rxg_page = self._add_page(RxGroupsPage)
        self.rid_page = self._add_page(RadioIdsPage)
        self.encryption_page = self._add_page(EncryptionPage)
        self.settings_page = self._add_page(SettingsPage)
        self.keys_page = self._add_page(KeysPage)
        self.log_page = self._add_page(LogPage)
        for page in self.pages:
            page.content_changed.connect(self._on_content_changed)
        self.channels_page.details_toggled.connect(self._on_details_toggled)
        self.channels_page._last_inspector_width = self._preferred_details_width()
        self.channels_page.splitter.setSizes([720, self._preferred_details_width()])

    def _add_nav_header(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable
                      & ~Qt.ItemFlag.ItemIsEnabled
                      & ~Qt.ItemFlag.ItemIsEditable)
        item.setData(Qt.ItemDataRole.UserRole, "nav-header")
        item.setSizeHint(QSize(0, int(round(24 * self._ui_scale()))))
        item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.nav.addItem(item)
        self._nav_headers.append((text, item))
        self._style_nav_header(item)

    def _style_nav_header(self, item: QListWidgetItem) -> None:
        colors = ThemeManager.instance().colors()
        font = item.font()
        font.setBold(True)
        font.setPointSizeF(max(7.5, base_point_size() - 1.0))
        item.setFont(font)
        item.setForeground(QColor(colors["muted"]))

    def _refresh_nav_headers(self) -> None:
        for _text, item in self._nav_headers:
            self._style_nav_header(item)

    def _add_page(self, cls):
        page = cls(self)
        self.stack.addWidget(page)
        self.pages.append(page)
        return page

    def _build_status(self) -> None:
        sb = QStatusBar()
        sb.setSizeGripEnabled(True)
        self.setStatusBar(sb)
        self.status_label = QLabel("Ready. Open a .data file or read from a radio.")
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.status_label.setMinimumWidth(0)
        sb.addWidget(self.status_label, 1)
        self.dirty_label = QLabel("")
        self.dirty_label.setObjectName("DirtyLabel")
        sb.addPermanentWidget(self.dirty_label)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(180)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%v/%m")
        self.progress.setVisible(False)
        sb.addPermanentWidget(self.progress)
        self.cancel_btn = make_button("Cancel", None, "Ghost",
                                      "Cancel the current radio operation")
        self.cancel_btn.setVisible(False)
        sb.addPermanentWidget(self.cancel_btn)

    def _build_shortcuts(self) -> None:
        # Actions live in the menu bar/toolbar; they are attached here so the
        # shortcut map is explicit for pages that are not menu-backed.
        for act in (self.act_open, self.act_save, self.act_save_as, self.act_quit,
                    self.act_undo, self.act_validate, self.act_edit, self.act_find,
                    self.act_read, self.act_write,
                    self.act_rescan_ports, self.act_nav_pane, self.act_details,
                    self.act_shortcuts, *self.page_actions):
            self.addAction(act)

    def _connect_signals(self) -> None:
        self.nav.currentRowChanged.connect(self._on_nav_row_changed)
        self.nav_toggle.clicked.connect(self._toggle_nav_user)
        self.port_refresh.clicked.connect(self._rescan_ports)
        self.port_cb.currentTextChanged.connect(self._on_port_changed)
        self.cancel_btn.clicked.connect(self._cancel_task)
        ThemeManager.instance().changed.connect(self._refresh_nav_headers)

    # -- session persistence ----------------------------------------------

    def _load_session_preferences(self) -> None:
        s = self._settings
        geom = s.value("window/geometry")
        if geom is not None:
            try:
                self.restoreGeometry(geom)
                self._ensure_window_on_screen()
            except Exception:  # noqa: BLE001
                pass
        recents = s.value("files/recent", [])
        if isinstance(recents, str):
            recents = [recents] if recents else []
        self._recent_files = [str(p) for p in recents if str(p)][:8]
        self._last_dir = str(s.value("files/lastDir", "") or "")
        self._saved_port = str(s.value("radio/lastPort", "") or "")
        self._nav_collapsed_pref = self._setting_bool(
            s.value("ui/navCollapsed", False), False)
        self._saved_details = self._setting_bool(
            s.value("ui/channelDetails", True), True)
        try:
            self._saved_page = int(s.value("ui/page", 0) or 0)
        except (TypeError, ValueError):
            self._saved_page = 0
        self._saved_splitter_state = s.value("ui/channelsSplitter")
        self._rebuild_recent_menu()

    @staticmethod
    def _setting_bool(value, default: bool) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "1", "yes")

    def _apply_loaded_session(self) -> None:
        self._details_pref = bool(self._saved_details)
        self._details_manual_override = False
        self._nav_collapsed_pref = self._setting_bool(
            self._settings.value("ui/navCollapsed", self._nav_collapsed_pref), False)
        if self._nav_collapsed_pref:
            self._set_nav_collapsed(True, user=True, persist=False)
        self._sync_nav_action()
        self._sync_details_visibility()
        if self._saved_splitter_state and self.channels_page.details_visible():
            try:
                self.channels_page.splitter.restoreState(self._saved_splitter_state)
            except Exception:  # noqa: BLE001
                pass

    def _save_session(self) -> None:
        s = self._settings
        if s is None:
            return
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("ui/page", self.stack.currentIndex())
        s.setValue("ui/navCollapsed", bool(self._nav_collapsed_pref))
        s.setValue("ui/channelDetails", bool(self._details_pref))
        s.setValue("ui/channelsSplitter", self.channels_page.splitter.saveState())
        s.setValue("files/recent", list(self._recent_files))
        s.setValue("files/lastDir", self._last_dir)
        s.setValue("radio/lastPort", self._port())
        s.sync()

    def _ensure_window_on_screen(self) -> None:
        screens = QGuiApplication.screens()
        if not screens:
            return
        frame = self.frameGeometry()
        visible = False
        for screen in screens:
            avail = screen.availableGeometry()
            inter = avail.intersected(frame)
            if inter.width() >= 80 and inter.height() >= 60:
                visible = True
                break
        primary = QGuiApplication.primaryScreen()
        avail = primary.availableGeometry() if primary else screens[0].availableGeometry()
        if not visible:
            w = min(max(self.minimumWidth(), self.width()), avail.width())
            h = min(max(self.minimumHeight(), self.height()), avail.height())
            self.resize(w, h)
            self.move(avail.x() + (avail.width() - w) // 2,
                      avail.y() + (avail.height() - h) // 2)
            return
        if self.width() > avail.width() or self.height() > avail.height():
            self.resize(min(self.width(), avail.width()), min(self.height(), avail.height()))

    def _try_reopen_last_file(self) -> None:
        last = str(self._settings.value("files/lastFile", "") or "")
        if last:
            if os.path.isfile(last):
                if self.open_path(last, silent=True, restore_page=self._saved_page):
                    return
                self._settings.remove("files/lastFile")
            else:
                self.status(f"Previous file not found: {last}")
                self._settings.remove("files/lastFile")
        self.go_to_page(0, focus=False)

    # -- recent files ------------------------------------------------------

    def _add_recent(self, path: str) -> None:
        path = os.path.abspath(path)
        self._recent_files = [p for p in self._recent_files if os.path.abspath(p) != path]
        self._recent_files.insert(0, path)
        self._recent_files = self._recent_files[:8]
        if self._settings is not None:
            self._settings.setValue("files/recent", list(self._recent_files))
            self._settings.setValue("files/lastFile", path)
        self._rebuild_recent_menu()
        self.overview.set_recent_files(self._recent_files)

    def _clear_recent(self) -> None:
        self._recent_files = []
        if self._settings is not None:
            self._settings.setValue("files/recent", [])
            self._settings.remove("files/lastFile")
        self._rebuild_recent_menu()
        self.overview.set_recent_files(self._recent_files)
        self.status("Recent files cleared.")

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        self._recent_actions = []
        if not self._recent_files:
            act = self.recent_menu.addAction("No Recent Files")
            act.setEnabled(False)
            return
        for path in self._recent_files:
            label = os.path.basename(path) or path
            label = label.replace("&", "&&")
            act = self.recent_menu.addAction(label)
            act.setToolTip(path)
            act.triggered.connect(lambda _checked=False, p=path: self.open_recent(p))
            self.recent_menu.addAction(act)
            self._recent_actions.append(act)
        self.recent_menu.addSeparator()
        clear = self.recent_menu.addAction("Clear Recent Files")
        clear.triggered.connect(lambda _checked=False: self._clear_recent())
        self._recent_actions.append(clear)

    def open_recent(self, path: str) -> None:
        if self._is_busy():
            return
        if not os.path.isfile(path):
            QMessageBox.warning(
                self, "File not found",
                f"{path}\n\nThe file may have been moved or deleted.",
            )
            self._recent_files = [p for p in self._recent_files
                                  if os.path.abspath(p) != os.path.abspath(path)]
            if self._settings is not None:
                self._settings.setValue("files/recent", list(self._recent_files))
            self._rebuild_recent_menu()
            self.overview.set_recent_files(self._recent_files)
            return
        if not self._confirm_discard():
            return
        self.open_path(path)

    # -- navigation --------------------------------------------------------

    NAV_BREAKPOINT = 1080
    DETAILS_BREAKPOINT = 1260

    def _ui_scale(self) -> float:
        return ui_scale()

    def _expanded_sidebar_width(self) -> int:
        scale = self._ui_scale()
        width = 212 * scale
        if scale > 1.0:
            width += 14 * scale
        return int(round(width))

    def _preferred_details_width(self) -> int:
        scale = self._ui_scale()
        return int(round(min(460, 316 * (1.0 + max(0.0, scale - 1.0) * 0.5))))

    def _set_nav_collapsed(self, collapsed: bool, *, user: bool = False,
                           persist: bool = False) -> None:
        if self._nav_adjusting:
            return
        self._nav_adjusting = True
        try:
            self._nav_collapsed = collapsed
            self.sidebar.setFixedWidth(52 if collapsed else self._expanded_sidebar_width())
            self.brand_logo.setVisible(not collapsed)
            self.brand_text.setVisible(not collapsed)
            self.radio_section.setVisible(not collapsed)
            self.sidebar_footer.setVisible(not collapsed)
            self.nav_toggle.setToolTip(
                "Expand navigation (F9)" if collapsed else "Collapse navigation (F9)")
            self.nav.setIconSize(QSize(20 if collapsed else 18, 20 if collapsed else 18))
            self.nav.setProperty("collapsed", collapsed)
            repolish(self.nav)
            for _text, item in self._nav_headers:
                item.setHidden(collapsed)
            for i, (title, shortcut) in enumerate(self._nav_titles):
                item = self._nav_page_items[i]
                item.setText("" if collapsed else title)
                tip = f"{title} ({shortcut})" if shortcut else title
                item.setToolTip(tip)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter if collapsed
                                      else (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))
            if user:
                self._nav_collapsed_pref = collapsed
                self._nav_auto_collapsed = False
            if persist and self._settings is not None:
                self._settings.setValue("ui/navCollapsed", bool(self._nav_collapsed_pref))
        finally:
            self._nav_adjusting = False
        self._sync_nav_action()

    def _sync_nav_action(self) -> None:
        self._syncing_actions = True
        self.act_nav_pane.setChecked(not self._nav_collapsed)
        self._syncing_actions = False

    def _toggle_nav_user(self) -> None:
        new_collapsed = not self._nav_collapsed
        self._nav_manual_override = (
            self._effective_width() < self.NAV_BREAKPOINT and not new_collapsed)
        self._set_nav_collapsed(new_collapsed, user=True, persist=True)

    def _effective_width(self) -> float:
        return self.width() / self._ui_scale()

    def _on_nav_action_toggled(self, checked: bool) -> None:
        if self._syncing_actions or self._nav_adjusting:
            return
        if checked == (not self._nav_collapsed):
            return
        self._nav_manual_override = (
            self._effective_width() < self.NAV_BREAKPOINT and checked)
        self._set_nav_collapsed(not checked, user=True, persist=True)

    def _apply_responsive_nav(self) -> None:
        if self._nav_adjusting:
            return
        width = self._effective_width()
        if width < self.NAV_BREAKPOINT:
            if (not self._nav_collapsed and not self._nav_collapsed_pref
                    and not self._nav_manual_override):
                self._nav_auto_collapsed = True
                self._set_nav_collapsed(True, user=False, persist=False)
        else:
            self._nav_manual_override = False
            if self._nav_auto_collapsed:
                self._nav_auto_collapsed = False
                self._set_nav_collapsed(self._nav_collapsed_pref, user=False, persist=False)

    def _sync_details_visibility(self) -> None:
        if self._details_adjusting or not hasattr(self, "channels_page"):
            return
        self._details_adjusting = True
        try:
            narrow = self._effective_width() < self.DETAILS_BREAKPOINT
            if not narrow:
                self._details_manual_override = False
            if narrow and self.channels_page.details_visible() and self.channels_page.is_dirty():
                self._details_manual_override = True
            want = bool(self._details_pref) and (
                not narrow or self._details_manual_override or self.channels_page.is_dirty()
            )
            if self.channels_page.details_visible() != want:
                self.channels_page.set_details_visible(want, emit=False)
            self._syncing_actions = True
            self.act_details.setChecked(want)
            self._syncing_actions = False
        finally:
            self._details_adjusting = False

    def _apply_responsive_toolbar(self) -> None:
        if not hasattr(self, "toolbar"):
            return
        width = self._effective_width()
        style = (Qt.ToolButtonStyle.ToolButtonIconOnly if width < 920
                 else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        if self.toolbar.toolButtonStyle() != style:
            self.toolbar.setToolButtonStyle(style)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._apply_responsive_nav()
        self._sync_details_visibility()
        self._apply_responsive_toolbar()

    def _nav_row_for_page(self, index: int) -> int | None:
        if 0 <= index < len(self._nav_rows):
            return self._nav_rows[index]
        return None

    def _on_nav_row_changed(self, row: int) -> None:
        index = self._nav_page_for_row.get(row)
        if index is None or not 0 <= index < len(self.pages):
            return
        self.stack.setCurrentIndex(index)
        self._syncing_actions = True
        try:
            for i, act in enumerate(self.page_actions):
                act.setChecked(i == index)
        finally:
            self._syncing_actions = False
        page = self.pages[index]
        if hasattr(page, "on_activated"):
            page.on_activated()
        self._update_context_actions()

    def go_to_page(self, index: int, *, focus: bool = False) -> None:
        if not 0 <= index < len(self.pages):
            return
        row = self._nav_row_for_page(index)
        if row is None:
            return
        if self.nav.currentRow() != row:
            self.nav.setCurrentRow(row)
        else:
            self._on_nav_row_changed(row)
        if focus:
            self.pages[index].focus_default()

    def _current_page(self):
        idx = self.stack.currentIndex()
        if 0 <= idx < len(self.pages):
            return self.pages[idx]
        return self.pages[0]

    def _on_details_toggled(self, visible: bool) -> None:
        self._details_pref = bool(visible)
        if self._effective_width() < self.DETAILS_BREAKPOINT and visible:
            self._details_manual_override = True
        elif not visible:
            self._details_manual_override = False
        self._syncing_actions = True
        self.act_details.setChecked(bool(visible))
        self._syncing_actions = False
        if self._settings is not None:
            self._settings.setValue("ui/channelDetails", bool(self._details_pref))

    def _on_details_action_toggled(self, checked: bool) -> None:
        if self._syncing_actions or self._details_adjusting:
            return
        self._details_pref = bool(checked)
        if self._effective_width() < self.DETAILS_BREAKPOINT and checked:
            self._details_manual_override = True
        elif not checked:
            self._details_manual_override = False
        self.channels_page.set_details_visible(bool(checked), emit=False)
        if self._settings is not None:
            self._settings.setValue("ui/channelDetails", bool(self._details_pref))
        if checked and self._current_page() is self.channels_page:
            self.channels_page.inspector.focus_editor()
        elif not checked and self._current_page() is self.channels_page:
            self.channels_page.table.setFocus(Qt.FocusReason.OtherFocusReason)

    # -- context actions ---------------------------------------------------

    def notify_context_changed(self) -> None:
        self._update_context_actions()

    def _context_add(self) -> None:
        page = self._current_page()
        if getattr(page, "has_add", False) and hasattr(page, "add_selected") and not self._is_busy():
            page.add_selected()

    def _context_edit(self) -> None:
        page = self._current_page()
        if getattr(page, "has_edit", False) and hasattr(page, "edit_selected") and not self._is_busy():
            page.edit_selected()

    def _context_duplicate(self) -> None:
        page = self._current_page()
        if (getattr(page, "has_duplicate", False) and hasattr(page, "duplicate_selected")
                and not self._is_busy()):
            page.duplicate_selected()

    def _context_delete(self) -> None:
        page = self._current_page()
        if getattr(page, "has_delete", False) and hasattr(page, "delete_selected") and not self._is_busy():
            page.delete_selected()

    def _context_find(self) -> None:
        page = self._current_page()
        if hasattr(page, "focus_filter") and getattr(page, "has_filter", False):
            page.focus_filter()

    def _update_context_actions(self) -> None:
        if not hasattr(self, "pages") or not self.pages:
            return
        page = self._current_page()
        busy = self._is_busy()
        has_cp = self.codeplug is not None
        has_sel = bool(getattr(page, "has_selection", lambda: False)())
        add_ok = (has_cp and not busy and getattr(page, "has_add", False)
                  and hasattr(page, "add_selected"))
        self.act_add.setEnabled(add_ok)
        label = getattr(page, "add_menu_label", None)
        if label:
            self.act_add.setText(label)
        edit_ok = has_cp and not busy and has_sel and getattr(page, "has_edit", False)
        self.act_edit.setEnabled(edit_ok)
        label = getattr(page, "edit_menu_label", None)
        if label:
            self.act_edit.setText(label)
        dup_ok = (has_cp and not busy and has_sel
                  and getattr(page, "has_duplicate", False))
        self.act_duplicate.setEnabled(dup_ok)
        label = getattr(page, "duplicate_menu_label", None)
        if label:
            self.act_duplicate.setText(label)
        del_ok = has_cp and not busy and has_sel and getattr(page, "has_delete", False)
        self.act_delete.setEnabled(del_ok)
        label = getattr(page, "delete_menu_label", None)
        if label:
            self.act_delete.setText(label)
        find_ok = getattr(page, "has_filter", False) and hasattr(page, "focus_filter")
        self.act_find.setEnabled(find_ok)
        label = getattr(page, "filter_menu_label", None)
        if label:
            self.act_find.setText(label)
        else:
            self.act_find.setText("Filter List")
        self.act_details.setEnabled(page is self.channels_page)

    # -- helpers -----------------------------------------------------------

    def status(self, message: str):
        self.status_label.setText(message)

    def _update_radio_status(self) -> None:
        if not hasattr(self, "radio_status_dot"):
            return
        state = "offline" if self.radio_info is None else "online"
        self.radio_status_dot.setProperty("state", state)
        self.radio_status_dot.setToolTip(
            "Radio not identified" if state == "offline" else "Radio identified")
        repolish(self.radio_status_dot)

    def _refresh_ports(self, preferred: str | None = None, *, announce: bool = True) -> None:
        current = preferred
        if current is None:
            current = self.port_cb.currentText().strip()
        ports = available_ports()
        self.port_cb.blockSignals(True)
        try:
            self.port_cb.clear()
            self.port_cb.addItems(ports)
            if current:
                if current not in ports:
                    self.port_cb.addItem(current)
                self.port_cb.setCurrentText(current)
            elif ports:
                self.port_cb.setCurrentText(preferred_port(ports) or ports[0])
            else:
                self.port_cb.setCurrentText("")
        finally:
            self.port_cb.blockSignals(False)
        self.port_cb.setPlaceholderText(default_port_placeholder())
        self.overview.set_port_text(self._port())
        if announce:
            found = len(ports)
            self.status(f"Serial ports rescanned — {found} port{'s' if found != 1 else ''} found.")

    def _rescan_ports(self) -> None:
        if self._is_busy():
            return
        self._refresh_ports(announce=True)

    def _on_port_changed(self, _text: str) -> None:
        self.overview.set_port_text(self._port())
        if self.radio_info is None:
            self.radio_label.setText("Not connected")

    def _set_port(self, port: str) -> None:
        port = port.strip()
        if not port:
            return
        if self.port_cb.findText(port) < 0:
            self.port_cb.addItem(port)
        self.port_cb.setCurrentText(port)
        self.overview.set_port_text(self._port())

    def _populate_port_menu(self) -> None:
        self.port_menu.clear()
        current = self._port()
        ports = available_ports()
        listed = list(ports)
        if current and current not in listed:
            listed.insert(0, current)
        group = QActionGroup(self.port_menu)
        group.setExclusive(True)
        if not listed:
            act = self.port_menu.addAction("No serial ports detected")
            act.setEnabled(False)
        for port in listed:
            act = QAction(port, self)
            act.setCheckable(True)
            act.setChecked(port == current)
            act.triggered.connect(lambda _checked=False, p=port: self._set_port(p))
            group.addAction(act)
            self.port_menu.addAction(act)
        self.port_menu.addSeparator()
        custom = self.port_menu.addAction("Custom port…")
        custom.triggered.connect(self._custom_port_dialog)

    def _custom_port_dialog(self) -> None:
        text, ok = QInputDialog.getText(
            self, "Serial port", "Serial port device:", QLineEdit.EchoMode.Normal, self._port())
        if ok and text.strip():
            self._set_port(text.strip())

    def _port(self) -> str:
        return self.port_cb.currentText().strip()

    def _is_busy(self) -> bool:
        return self.task is not None and self.task.isRunning()

    def _set_busy(self, busy: bool, *, cancellable: bool = False) -> None:
        for page in self.pages:
            page.set_busy(busy)
        self.port_cb.setEnabled(not busy)
        self.port_refresh.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)
            self.progress.setFormat("")
            self.cancel_btn.setVisible(bool(cancellable))
            self.cancel_btn.setEnabled(True)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
            self.progress.setVisible(False)
            self.cancel_btn.setVisible(False)
        self._update_action_states()

    def _update_actions(self) -> None:
        self._update_action_states()

    def _update_action_states(self) -> None:
        if not hasattr(self, "pages"):
            return
        busy = self._is_busy()
        has_cp = self.codeplug is not None
        for act, enabled in (
            (self.act_open, not busy),
            (self.act_save, has_cp and not busy),
            (self.act_save_as, has_cp and not busy),
            (self.act_undo, bool(self.undo_stack) and not busy),
            (self.act_validate, has_cp and not busy),
            (self.act_read, not busy),
            (self.act_write, has_cp and not busy),
            (self.act_open_snapshot, not busy),
            (self.act_full_backup, not busy),
            (self.act_restore_backup, not busy),
            (self.act_firmware_upgrade, not busy),
            (self.act_rescan_ports, not busy),
        ):
            act.setEnabled(enabled)
        for act in getattr(self, "_recent_actions", []):
            act.setEnabled(not busy)
        if self.undo_stack:
            self.act_undo.setToolTip(f"Undo: {self.undo_stack[-1][0]} (Ctrl+Z)")
        else:
            self.act_undo.setToolTip("Undo the last codeplug change (Ctrl+Z)")
        self._update_context_actions()

    def _task_finished(self, task: Task, on_done, result, error: str | None,
                       title: str, failure_note: str) -> None:
        if self.task is task:
            self.task = None
        self._set_busy(False)
        if error:
            self.status(f"{title} failed: {error}")
            self.log_page.append(f"!! {title}: {error}")
            self._show_task_error(title, error, failure_note)
            return
        try:
            on_done(result)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            QMessageBox.critical(self, "Error", f"{exc}")

    def _show_task_error(self, title: str, error: str, note: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(title)
        box.setText(f"{title} failed.")
        parts = [error]
        if note:
            parts.append(note)
        box.setInformativeText("\n\n".join(parts))
        box.setDetailedText(error)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _on_progress(self, message: str, current: int, total: int):
        self.status_label.setText(message)
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(current)
            self.progress.setFormat("%v/%m")
        else:
            self.progress.setRange(0, 0)
            self.progress.setFormat("")

    def _on_trace(self, direction: str, data: bytes):
        if direction == "TX" and len(data) > 16:
            shown = data[:16].hex(" ")
            self.log_page.append(f"TX ({len(data)} B) {shown} …")
        elif direction == "RX" and len(data) > 32:
            shown = data[:24].hex(" ")
            self.log_page.append(f"RX ({len(data)} B) {shown} …")
        else:
            self.log_page.append(f"{direction} {data.hex(' ')}")
        self._trace_lines += 1

    # -- document state ----------------------------------------------------

    def has_unsaved(self) -> bool:
        if self.codeplug is None:
            return False
        return bool(self.codeplug.changed_pages() or any(p.is_dirty() for p in self.pages))

    def _pending_page_names(self) -> list[str]:
        return [p.page_name for p in self.pages if p.is_dirty()]

    def _update_dirty_state(self) -> None:
        cp = self.codeplug
        pending = self._pending_page_names()
        changed = bool(cp.changed_pages()) if cp is not None else False
        dirty = changed or bool(pending)
        name = os.path.basename(self.path) if self.path else (
            "Radio codeplug" if cp is not None else APP_NAME)
        if cp is not None:
            self.setWindowTitle(f"{name}{' *' if dirty else ''} — {APP_NAME}")
            short = name + (" · modified" if dirty else "")
            self.file_label.setText(short)
            self.file_label.setToolTip(self.path or "Codeplug read from the radio (not saved)")
        else:
            self.setWindowTitle(APP_NAME)
            self.file_label.setText("No codeplug loaded")
            self.file_label.setToolTip("Open a .data file or read from a radio")
        if pending and not changed:
            text, state = "Unapplied edits", "dirty"
        elif dirty:
            text, state = "Unsaved changes", "dirty"
        elif cp is not None:
            text = "Saved" if self.path else "Not saved"
            state = "saved" if self.path else ""
        else:
            text, state = "", ""
        self.dirty_label.setText(text)
        self.dirty_label.setProperty("state", state)
        if pending:
            self.dirty_label.setToolTip("Unapplied form edits: " + ", ".join(pending))
        elif cp is not None:
            self.dirty_label.setToolTip("Codeplug has no unsaved changes")
        else:
            self.dirty_label.setToolTip("")
        repolish(self.dirty_label)

    def refresh_all(self):
        cp = self.codeplug
        for page in self.pages:
            page.cp = cp
            page.refresh()
        self._update_action_states()
        self._update_dirty_state()
        info = self.radio_info
        if info:
            text = f"{info.model or 'DM-32UV'} · {info.port or self._port()}"
            if info.firmware:
                text += f"\nFirmware {info.firmware}"
            self.radio_label.setText(text)
            self.radio_label.setToolTip(info.summary())
        elif cp is not None:
            self.radio_label.setText("No radio connected")
            self.radio_label.setToolTip("Read from the radio to identify it (Ctrl+R)")
        else:
            self.radio_label.setText("Not connected")
            self.radio_label.setToolTip("Read from the radio to identify it (Ctrl+R)")
        self._update_radio_status()
        self.overview.set_port_text(self._port())

    def _on_content_changed(self) -> None:
        self._sync_details_visibility()
        self._update_dirty_state()
        self._update_action_states()

    def push_undo(self, label: str, before: Codeplug):
        self.undo_stack.append((label, before))
        if len(self.undo_stack) > 40:
            self.undo_stack = self.undo_stack[-40:]

    def apply_change(self, label: str, fn) -> bool:
        if self.codeplug is None:
            return False
        if self._is_busy():
            self.status("A radio operation is in progress. Try again when it finishes.")
            return False
        target = self.codeplug
        before = target.copy()
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            # Restore in place so unapplied form edits survive a rejected change.
            target.pages = before.pages
            target.meta = before.meta
            self.refresh_all()
            QMessageBox.warning(self, "Change rejected", str(exc))
            return False
        self.push_undo(label, before)
        self.refresh_all()
        self.status(label)
        return True

    def undo(self):
        if self._is_busy():
            return
        if not self.undo_stack:
            return
        if any(p.is_dirty() for p in self.pages):
            QMessageBox.information(
                self, "Unapplied edits",
                "Apply or revert unapplied form edits before undoing a previous change.",
            )
            return
        label, cp = self.undo_stack.pop()
        self.codeplug = cp
        self.refresh_all()
        self.status(f"Undid: {label}")
        self.log_page.append(f"Undo: {label}")

    # -- file operations ---------------------------------------------------

    def _confirm_discard(self) -> bool:
        if not self.has_unsaved():
            return True
        changed = bool(self.codeplug and self.codeplug.changed_pages())
        pending = self._pending_page_names()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Unsaved changes")
        box.setText("Discard unsaved changes?")
        details = []
        if changed:
            details.append("The current codeplug has unapplied changes to its pages.")
        if pending:
            details.append("Unapplied form edits exist in: " + ", ".join(pending) + ".")
        box.setInformativeText(" ".join(details))
        discard = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is discard

    def _confirm_pending_save(self) -> bool:
        pending = self._pending_page_names()
        if not pending:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Unapplied edits")
        box.setText("Some edits have not been applied to the codeplug.")
        box.setInformativeText(
            "The saved file will not include unapplied edits in: " + ", ".join(pending) + "."
        )
        save_anyway = box.addButton("Save Without Them", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is save_anyway

    def open_dialog(self):
        if self._is_busy():
            return
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Open CPS .data file", self._last_dir or "",
            "CPS codeplug (*.data);;All files (*)",
        )
        if path:
            self._last_dir = os.path.dirname(os.path.abspath(path))
            self.open_path(path)

    def open_path(self, path: str, *, silent: bool = False,
                  restore_page: int | None = None) -> bool:
        try:
            cp = load_data_file(path)
        except Exception as exc:  # noqa: BLE001
            if silent:
                self.status(f"Could not reopen {os.path.basename(path)}: {exc}")
                self.log_page.append(f"Could not reopen {path}: {exc}")
            else:
                QMessageBox.critical(
                    self, "Cannot open codeplug",
                    f"Could not open {path}.\n\n{exc}\n\nThe file was not changed.",
                )
            return False
        self.codeplug = cp
        self.path = path
        self.undo_stack.clear()
        self.radio_info = None
        self._last_dir = os.path.dirname(os.path.abspath(path))
        self._add_recent(path)
        self.refresh_all()
        self.status(f"Opened {path} — {cp.channel_count} channels, {cp.zone_count} zones")
        self.log_page.append(f"Opened {path}")
        if restore_page is not None:
            self.go_to_page(restore_page, focus=False)
        return True

    def save(self):
        if self.codeplug is None or self._is_busy():
            return False
        if not self.path:
            return self.save_as()
        if not self._confirm_pending_save():
            return False
        return self._save_to(self.path)

    def save_as(self):
        if self.codeplug is None or self._is_busy():
            return False
        if not self._confirm_pending_save():
            return False
        default = self.path or os.path.join(self._last_dir or "", "codeplug.data")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save CPS .data file", default, "CPS codeplug (*.data);;All files (*)"
        )
        if not path:
            return False
        if not path.lower().endswith(".data"):
            path += ".data"
        return self._save_to(path)

    def _save_to(self, path: str) -> bool:
        try:
            save_data_file(self.codeplug, path)
        except Exception as exc:  # noqa: BLE001
            self.log_page.append(f"Save failed: {path}: {exc}")
            QMessageBox.critical(
                self, "Save failed",
                f"Could not save {os.path.basename(path)}.\n\n{exc}\n\nNo file was changed.",
            )
            return False
        self.path = path
        self.codeplug.original = {tag: bytes(page) for tag, page in self.codeplug.pages.items()}
        self._last_dir = os.path.dirname(os.path.abspath(path))
        self._add_recent(path)
        self.refresh_all()
        self.status(f"Saved {path}")
        self.log_page.append(f"Saved {path}")
        return True

    def validate(self):
        if self.codeplug is None or self._is_busy():
            return
        issues = self.codeplug.validate()
        if issues:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Validation issues")
            box.setText(f"{len(issues)} validation issue(s) found.")
            summary = "\n".join(issues[:12])
            if len(issues) > 12:
                summary += f"\n… and {len(issues) - 12} more"
            box.setInformativeText(summary)
            box.setDetailedText("\n".join(issues))
            box.setStandardButtons(QMessageBox.StandardButton.Ok)
            box.exec()
            self.status(f"Validation found {len(issues)} issue(s).")
            self.log_page.append(f"Validation found {len(issues)} issue(s).")
            self.overview.refresh()
        else:
            self.status("Validation passed: no issues found.")
            self.log_page.append("Validation passed: no issues found.")
            self.overview.refresh()

    def show_about(self):
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p>Unofficial Linux programmer for the Baofeng DM-32UV / DP570UV DMR radio.</p>"
            "<p>Protocol and codeplug layouts were reverse engineered from the official "
            "DMR CPS v1.60 (with REA/Ghidra) and cross-checked against hardware.</p>"
            "<p>This software is not affiliated with or endorsed by Baofeng. "
            "Writing a codeplug is at your own risk. Every read from the radio saves a "
            "snapshot you can restore with File → Open Snapshot.</p>",
        )

    def show_dmr_basics(self):
        dlg = GlossaryDialog(self)
        dlg.exec()

    def show_preferences(self):
        dlg = PreferencesDialog(self)
        dlg.exec()

    def show_shortcuts_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Keyboard Shortcuts")
        dlg.setMinimumSize(520, 560)
        dlg.resize(600, 660)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        title = QLabel("Keyboard Shortcuts")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        hint = QLabel("Press Esc to close. Text fields keep their normal editing shortcuts.")
        hint.setObjectName("HintLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(4, 4, 12, 4)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(5)
        row = 0
        last_section = None
        for section, shortcut, description in SHORTCUT_ROWS:
            if section != last_section:
                if last_section is not None:
                    row += 1
                sec = QLabel(section)
                sec.setObjectName("SectionTitle")
                grid.addWidget(sec, row, 0, 1, 2)
                row += 1
                last_section = section
            key = QLabel(shortcut)
            key.setObjectName("MonoValue")
            key.setFont(mono_font())
            key.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            desc = QLabel(description)
            desc.setWordWrap(True)
            grid.addWidget(key, row, 0)
            grid.addWidget(desc, row, 1)
            row += 1
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(row, 1)
        scroll.setWidget(body)
        lay.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Close")
        buttons.rejected.connect(dlg.reject)
        buttons.accepted.connect(dlg.accept)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(dlg.accept)
        lay.addWidget(buttons)
        dlg.exec()

    # -- radio operations --------------------------------------------------

    def _ask_password(self, writing: bool) -> str | None:
        text, ok = QInputDialog.getText(
            self, "Radio password",
            f"This radio requires a {'write' if writing else 'read'} password:",
            QLineEdit.EchoMode.Password,
        )
        return text if ok else None

    def _radio_worker(self, fn):
        """Wrap a worker that creates its own Dm32Radio session."""
        def inner(progress, trace):
            port = self._port()
            radio = Dm32Radio(port, trace=trace, progress=progress)
            try:
                result, info = fn(radio, progress)
                return result, info
            finally:
                radio.close()
        return inner

    def _run_task(self, fn, on_done, busy_message: str, *, operation_title: str,
                  failure_note: str = "", retry=None, cancellable: bool = False):
        if self._is_busy():
            return
        task = Task(fn, self, cancellable=cancellable)
        task.progressed.connect(self._on_progress)
        task.traced.connect(self._on_trace)

        def finished_ok(result):
            self._task_finished(task, on_done, result, None, operation_title, failure_note)

        def finished_err(msg):
            if retry and "password" in msg.lower():
                pw = self._ask_password(retry.get("writing", False))
                if pw is None:
                    if self.task is task:
                        self.task = None
                    self._set_busy(False)
                    self.status("Cancelled: radio password was not entered.")
                    self.log_page.append("Cancelled: radio password prompt dismissed")
                    return
                if self.task is task:
                    self.task = None
                self._set_busy(False)
                retry["fn"](pw)
                return
            self._task_finished(task, on_done, None, msg, operation_title, failure_note)

        def cancelled():
            if self.task is task:
                self.task = None
            self._set_busy(False)
            msg = f"{operation_title} cancelled."
            if failure_note:
                msg += f" {failure_note}"
            self.status(msg)
            self.log_page.append(f"Cancelled: {operation_title}")

        task.done.connect(finished_ok)
        task.failed.connect(finished_err)
        task.cancelled.connect(cancelled)
        task.finished.connect(task.deleteLater)
        self.task = task
        self._task_title = operation_title
        self._set_busy(True, cancellable=cancellable)
        self.status(busy_message)
        task.start()

    def _cancel_task(self) -> None:
        task = self.task
        if task is not None and getattr(task, "cancellable", False) and task.isRunning():
            task.cancel()
            self.cancel_btn.setEnabled(False)
            self.status(f"Cancelling {self._task_title.lower()}…")

    def read_radio(self):
        if self._is_busy() or not self._confirm_discard():
            return
        self._read_radio_start(None)

    @staticmethod
    def snapshot_dir() -> str:
        """Folder for the codeplug copies saved on every radio read."""
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
        if not base:
            base = os.path.join(os.path.expanduser("~"), ".local", "share")
        return os.path.join(base, "dm32cps", "snapshots")

    def _save_snapshot(self, cp: Codeplug) -> str | None:
        """Save a restorable .data copy of a codeplug just read from the radio."""
        folder = self.snapshot_dir()
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = os.path.join(folder, f"radio-read-{stamp}.data")
        try:
            os.makedirs(folder, exist_ok=True)
            save_data_file(cp, path)
        except Exception as exc:  # noqa: BLE001 - a snapshot must never fail the read
            self.log_page.append(f"Snapshot not saved: {exc}")
            return None
        return path

    def _on_read_done(self, cp: Codeplug, info: RadioInfo) -> None:
        self.codeplug = cp
        self.path = None
        self.radio_info = info
        self.undo_stack.clear()
        snap = self._save_snapshot(cp)
        self.refresh_all()
        msg = f"Read {cp.channel_count} channels from {info.model} ({info.firmware})."
        if snap:
            msg += f" Snapshot saved: {snap}"
        self.status(msg)
        self.log_page.append(msg)
        self.go_to_page(1, focus=True)

    def open_snapshot_dialog(self):
        if self._is_busy():
            return
        if not self._confirm_discard():
            return
        folder = self.snapshot_dir()
        path, _ = QFileDialog.getOpenFileName(
            self, "Open radio snapshot", folder if os.path.isdir(folder) else "",
            "CPS codeplug (*.data);;All files (*)",
        )
        if path:
            self.open_snapshot_path(path)

    # -- full-page backup / restore / firmware -----------------------------

    def _default_full_backup_path(self) -> str:
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        return os.path.join(self.snapshot_dir(), f"radio-full-{stamp}.dm32bak")

    def _prompt_full_backup_path(self) -> str | None:
        folder = self.snapshot_dir()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass
        path, _ = QFileDialog.getSaveFileName(
            self, "Save full-page radio backup", self._default_full_backup_path(),
            "DM32 Full Backup (*.dm32bak);;All files (*)",
        )
        if not path:
            return None
        if not path.lower().endswith(".dm32bak"):
            path += ".dm32bak"
        return path

    def full_page_backup(self, *, on_saved=None):
        if self._is_busy():
            return None
        path = self._prompt_full_backup_path()
        if not path:
            return None

        def work(progress, trace):
            port = self._port()
            radio = Dm32Radio(port, trace=trace, progress=progress)
            try:
                radio.open()
                radio.identify()
                radio.enter_program_mode()
                return read_full_backup(radio, progress=progress)
            finally:
                radio.close()

        def done(backup):
            try:
                folder = os.path.dirname(os.path.abspath(path))
                if folder:
                    os.makedirs(folder, exist_ok=True)
                backup.save(path)
            except Exception as exc:  # noqa: BLE001
                self.log_page.append(f"Full-page backup failed to save: {exc}")
                QMessageBox.critical(
                    self, "Full-page backup failed",
                    f"Could not save {path}.\n\n{exc}",
                )
                return
            self.last_full_backup_path = path
            cal = [tag for tag in (0x02, 0x69) if tag in backup.pages]
            cal_text = ", ".join(f"0x{tag:02x}" for tag in cal) or "none"
            msg = (
                f"Saved full-page backup to {path} ({len(backup.pages)} pages; "
                f"calibration pages captured: {cal_text})."
            )
            self.status(msg)
            self.log_page.append(msg)
            if on_saved is not None:
                try:
                    on_saved(path)
                except Exception:  # noqa: BLE001
                    pass

        self._run_task(
            work, done, f"Reading full-page backup from {self._port()}…",
            operation_title="Full-page backup",
            failure_note="No backup file was written.",
            cancellable=False,
        )
        return path

    def restore_backup_dialog(self):
        if self._is_busy():
            return
        dlg = BackupRestoreDialog(
            self,
            port=self._port(),
            snapshot_dir=self.snapshot_dir(),
            initial_path=self.last_full_backup_path,
            trace_callback=self._on_trace,
        )
        dlg.exec()

    def firmware_upgrade_dialog(self):
        if self._is_busy():
            return
        dlg_holder: list[FirmwareUpgradeDialog] = []

        def take_backup():
            target = dlg_holder[0] if dlg_holder else None
            self.full_page_backup(
                on_saved=target.set_backup_path if target is not None else None
            )
            return None

        dlg = FirmwareUpgradeDialog(
            self,
            port=self._port(),
            available_ports_fn=available_ports,
            radio_info=self.radio_info,
            codeplug=self.codeplug,
            last_full_backup_path=self.last_full_backup_path,
            snapshot_dir=self.snapshot_dir(),
            on_take_backup=take_backup,
            trace_callback=self._on_trace,
        )
        dlg_holder.append(dlg)
        dlg.exec()

    def open_snapshot_path(self, path: str) -> bool:
        """Open a snapshot as an unsaved codeplug so Save never overwrites it."""
        try:
            cp = load_data_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Cannot open snapshot",
                                 f"Could not open {path}.\n\n{exc}\n\nThe file was not changed.")
            return False
        self.codeplug = cp
        self.path = None
        self.radio_info = None
        self.undo_stack.clear()
        self.refresh_all()
        msg = (f"Opened snapshot {os.path.basename(path)} — {cp.channel_count} channels. "
               "Use Write to Radio to restore it.")
        self.status(msg)
        self.log_page.append(f"Opened snapshot {path}")
        return True

    def _read_radio_start(self, password):
        def work(progress, trace):
            port = self._port()
            radio = Dm32Radio(port, trace=trace, progress=progress)
            try:
                info = radio.identify(password=password)
                radio.enter_program_mode()
                cp, backup = read_codeplug_from_radio(radio, progress=progress, full_backup=False)
                return (cp, backup), info
            finally:
                radio.close()

        def done(result):
            (cp, _backup), info = result
            self._on_read_done(cp, info)

        self._run_task(
            work, done, f"Reading from {self._port()}…",
            operation_title="Read from radio",
            failure_note="The codeplug in this window was not changed.",
            retry={"writing": False, "fn": self._read_radio_start},
            cancellable=True,
        )

    def write_radio(self):
        if self.codeplug is None or self._is_busy():
            return
        pending = self._pending_page_names()
        if pending:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Unapplied edits")
            box.setText("Some edits have not been applied to the codeplug.")
            box.setInformativeText(
                "Unapplied form edits in " + ", ".join(pending)
                + " will not be written. Apply them by clicking Apply changes first."
            )
            proceed = box.addButton("Write Current Codeplug", QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel)
            box.setEscapeButton(cancel)
            box.exec()
            if box.clickedButton() is not proceed:
                self.status("Write cancelled; nothing was sent.")
                return
        self._write_plan_start(None)

    def _write_plan_start(self, password):
        cp = self.codeplug.copy()

        def work(progress, trace):
            port = self._port()
            radio = Dm32Radio(port, trace=trace, progress=progress)
            try:
                info = radio.identify(writing=True, password=password)
                radio.enter_program_mode()
                plan = plan_write(radio, cp, progress=progress)
                return plan, info
            finally:
                radio.close()

        def done(result):
            plan, info = result
            self.radio_info = info
            self.refresh_all()
            if not plan.items:
                QMessageBox.information(
                    self, "Write to radio",
                    "The radio already matches this codeplug. Nothing to write.",
                )
                self.status("Radio already matches the codeplug.")
                return
            if not WriteConfirmDialog(self, plan).exec():
                self.status("Write cancelled; nothing was sent.")
                self.log_page.append("Write cancelled after plan preview")
                return
            self._write_execute_start(password)

        self._run_task(
            work, done, f"Checking radio pages on {self._port()}…",
            operation_title="Check radio pages",
            failure_note="Nothing was written to the radio.",
            retry={"writing": True, "fn": self._write_plan_start},
            cancellable=True,
        )

    def _write_execute_start(self, password):
        cp = self.codeplug.copy()

        def work(progress, trace):
            port = self._port()
            radio = Dm32Radio(port, trace=trace, progress=progress)
            try:
                info = radio.identify(writing=True, password=password)
                radio.enter_program_mode()
                plan = plan_write(radio, cp, progress=progress)
                execute_write_plan(radio, plan, progress=progress)
                return plan, info
            finally:
                radio.close()

        def done(result):
            plan, info = result
            self.radio_info = info
            self.refresh_all()
            msg = f"Wrote and verified {len(plan.items)} page(s) to the radio."
            self.status(msg)
            self.log_page.append(msg)
            QMessageBox.information(
                self, "Write complete",
                f"{msg}\n\nPower-cycle the radio before use if it does not restart itself.",
            )

        self._run_task(
            work, done, f"Writing to {self._port()}…",
            operation_title="Write to radio",
            failure_note=(
                "The codeplug in this window is unchanged. The radio may be partially "
                "written — reconnect and use Write to Radio… again to compare pages "
                "and finish."
            ),
            retry={"writing": True, "fn": self._write_execute_start},
            cancellable=False,
        )

    # -- window lifecycle / drag and drop ----------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt API
        md = event.mimeData()
        if md.hasUrls() and any(
            url.isLocalFile() and url.toLocalFile().lower().endswith(".data")
            for url in md.urls()
        ):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt API
        paths = [
            url.toLocalFile() for url in event.mimeData().urls()
            if url.isLocalFile() and url.toLocalFile().lower().endswith(".data")
        ]
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        if self._is_busy():
            self.status("Cannot open a file while a radio operation is in progress.")
            return
        if not self._confirm_discard():
            return
        self.open_path(paths[0])

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._is_busy():
            QMessageBox.information(
                self, "Radio operation in progress",
                "Wait for the current radio operation to finish, or cancel it, before closing.",
            )
            event.ignore()
            return
        if self.has_unsaved():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Unsaved changes")
            box.setText("Save changes before closing?")
            details = []
            if self.codeplug is not None and self.codeplug.changed_pages():
                details.append("The codeplug has unsaved changes.")
            pending = self._pending_page_names()
            if pending:
                details.append("Unapplied form edits exist in: " + ", ".join(pending) + ".")
            box.setInformativeText(" ".join(details))
            save_btn = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
            discard_btn = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
            cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel_btn)
            box.setEscapeButton(cancel_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked is cancel_btn or clicked is None:
                event.ignore()
                return
            if clicked is save_btn:
                if not self.save():
                    event.ignore()
                    return
            elif clicked is not discard_btn:
                event.ignore()
                return
        self._save_session()
        event.accept()
