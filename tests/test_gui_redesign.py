"""Offscreen GUI tests for the redesigned DM32-CPS desktop experience."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QLabel, QMessageBox,
    QSizePolicy,
)

from dm32cps.encoding import parse_mhz
from dm32cps.gui.app import apply_theme
from dm32cps.gui.dialogs import ChannelDialog, WriteConfirmDialog
from dm32cps.gui.main_window import MainWindow, Task
from dm32cps.gui.pages import EncryptionPage
from dm32cps.gui.theme import DARK
from dm32cps.image import load_data_bytes, save_data_file
from dm32cps.image import WritePlan, WritePlanItem
from dm32cps.model import Channel, EncryptionKey, Zone
from dm32cps.template import base_template


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]

    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _make_codeplug():
    cp = load_data_bytes(bytes(base_template()))
    cp._set_channel_count(4)
    specs = [
        ("2M simplex", "146.52000", "146.52000", False, 0),
        ("BM CO 3108", "438.52500", "438.52500", True, 1),
        ("W0IKN", "147.37500", "147.97500", False, 0),
        ("EmFreq", "147.42000", "147.42000", True, 1),
    ]
    for number, (name, rx, tx, digital, contact) in enumerate(specs, start=1):
        c = cp.get_channel(number) if number == 1 else Channel(number=number)
        c.name = name
        c.rx_hz = parse_mhz(rx)
        c.tx_hz = parse_mhz(tx)
        c.mode = 1 if digital else 0
        c.power = 1 if number == 4 else 2
        c.bandwidth = 12.5
        c.tx_contact = contact if digital else 0
        c.rx_tone = "None"
        c.tx_tone = "None"
        cp._write_channel(c)
    tg = cp.talkgroups()[1]
    tg.name = "Simplex"
    tg.dmr_id = 9
    tg.call_type = 4
    cp.set_talkgroup(tg)
    cp.set_zone(Zone(number=1, name="All Channels", members=[1, 2, 3, 4]))
    cp.set_encryption_key(EncryptionKey(index=3, key_id=9, name="Working", type=3,
                                        key=bytes(range(16))))
    # Re-baseline so the test codeplug starts clean.
    cp.original = {tag: bytes(page) for tag, page in cp.pages.items()}
    return cp


class _WindowTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        apply_theme(self.app)
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = QSettings(os.path.join(self.tmp.name, "settings.ini"),
                                  QSettings.Format.IniFormat)
        self.windows: list[MainWindow] = []

    def tearDown(self):
        for w in self.windows:
            try:
                w._save_session()
                w.hide()
                w.deleteLater()
            except Exception:
                pass
        self.app.processEvents()
        # deleteLater() only runs from an event loop; flush it so windows are freed.
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.tmp.cleanup()

    def make_window(self, path=None, cp=None, width=1280, height=820) -> MainWindow:
        w = MainWindow(path, settings=self.settings)
        self.windows.append(w)
        w.resize(width, height)
        w.show()
        self.app.processEvents()
        if cp is not None:
            w.codeplug = cp
            w.path = None
            w.refresh_all()
            self.app.processEvents()
        return w


class WorkflowTests(_WindowTestCase):
    def test_channel_edit_preserves_selection_and_undo(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        page = w.channels_page
        insp = page.inspector
        self.assertEqual(page.table.current_key(), 1)
        self.assertEqual(insp.channel_number(), 1)

        page.table.select_key(2, reveal=True)
        self.app.processEvents()
        self.assertEqual(insp.channel_number(), 2)
        self.assertEqual(insp._form.name_edit.text(), "BM CO 3108")
        self.assertFalse(insp.is_dirty())
        self.assertFalse(insp.apply_bar.apply_btn.isEnabled())

        insp._form.name_edit.setFocus()
        QTest.keyClick(insp._form.name_edit, Qt.Key.Key_End)
        QTest.keyClicks(insp._form.name_edit, "X")
        self.app.processEvents()
        self.assertTrue(insp.is_dirty())
        self.assertTrue(insp.apply_bar.apply_btn.isEnabled())
        self.assertEqual(w.dirty_label.text(), "Unapplied edits")
        self.assertIn("*", w.windowTitle())

        insp.apply_bar.apply_btn.click()
        self.app.processEvents()
        self.assertFalse(insp.is_dirty())
        self.assertEqual(w.codeplug.get_channel(2).name, "BM CO 3108X")
        self.assertEqual(page.table.item(1, 1).text(), "BM CO 3108X")
        self.assertEqual(page.table.current_key(), 2)
        self.assertEqual(insp.channel_number(), 2)
        self.assertEqual(w.undo_stack[-1][0], "Edit channel 2")
        self.assertEqual(w.dirty_label.text(), "Unsaved changes")

        # Ctrl+Enter applies the focused form from the keyboard.
        insp._form.name_edit.setFocus()
        QTest.keyClick(insp._form.name_edit, Qt.Key.Key_End)
        QTest.keyClicks(insp._form.name_edit, "Y")
        self.app.processEvents()
        self.assertTrue(insp.is_dirty())
        QTest.keyClick(insp._form.name_edit, Qt.Key.Key_Return,
                       Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        self.assertFalse(insp.is_dirty())
        self.assertEqual(w.codeplug.get_channel(2).name, "BM CO 3108XY")

        w.undo()
        self.app.processEvents()
        self.assertEqual(w.codeplug.get_channel(2).name, "BM CO 3108X")
        w.undo()
        self.app.processEvents()
        self.assertEqual(w.codeplug.get_channel(2).name, "BM CO 3108")
        self.assertEqual(page.table.current_key(), 2)
        self.assertEqual(insp.channel_number(), 2)
        self.assertEqual(insp._form.name_edit.text(), "BM CO 3108")
        self.assertEqual(len(w.undo_stack), 0)

    def test_filter_hide_clears_filter_and_explains(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        page = w.channels_page
        insp = page.inspector
        page.table.select_key(2, reveal=True)
        self.app.processEvents()
        page.search.setText("BM CO")
        self.app.processEvents()
        self.assertEqual(page.table.rowCount(), 1)
        self.assertEqual(page.table.current_key(), 2)

        insp._form.name_edit.setFocus()
        insp._form.name_edit.selectAll()
        QTest.keyClicks(insp._form.name_edit, "Renamed Station")
        self.app.processEvents()
        insp.apply_bar.apply_btn.click()
        self.app.processEvents()
        self.assertEqual(page.search.text(), "")
        self.assertTrue(page.notice.isVisible())
        self.assertIn("Cleared filter", page.notice.label.text())
        self.assertEqual(page.table.current_key(), 2)
        self.assertEqual(page.table.item(1, 1).text(), "Renamed Station")

    def test_filter_empty_state_and_clear(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        page = w.channels_page
        page.search.setText("does-not-exist")
        self.app.processEvents()
        self.assertEqual(page.table.rowCount(), 0)
        self.assertIs(page.content_stack.currentWidget(), page.empty)
        self.assertIn("No matching", page.empty.title.text())
        page.clear_filter()
        self.app.processEvents()
        self.assertIs(page.content_stack.currentWidget(), page.table)
        self.assertEqual(page.table.rowCount(), 4)
        self.assertIsNotNone(page.table.current_key())

    def test_table_sort_keeps_selected_key(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        page = w.channels_page
        page.table.select_key(3, reveal=True)
        self.app.processEvents()
        page.table._header_clicked(1)
        self.app.processEvents()
        self.assertEqual(page.table.current_key(), 3)
        first_asc = page.table.item(0, 1).text()
        page.table._header_clicked(1)
        self.app.processEvents()
        first_desc = page.table.item(0, 1).text()
        self.assertNotEqual(first_asc, first_desc)
        self.assertEqual(page.table.current_key(), 3)

    def test_settings_and_keys_dirty_state(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(8, focus=False)
        self.app.processEvents()
        sp = w.settings_page
        self.assertFalse(sp.is_dirty())
        self.assertFalse(sp.apply_bar.apply_btn.isEnabled())
        self.assertFalse(sp.apply_bar.revert_btn.isEnabled())
        self.assertEqual(sp.tabs.tabText(0), "Display && Power")

        old_power = sp.power_on.currentIndex()
        sp.power_on.setCurrentIndex((old_power + 1) % sp.power_on.count())
        self.app.processEvents()
        self.assertTrue(sp.is_dirty())
        self.assertTrue(sp.apply_bar.apply_btn.isEnabled())
        self.assertEqual(sp.apply_bar.state_label.text(), "Unapplied changes")
        self.assertEqual(w.dirty_label.text(), "Unapplied edits")

        # A change on another page must not silently wipe unapplied settings edits.
        w.apply_change("Other edit", lambda: None)
        self.app.processEvents()
        self.assertTrue(sp.is_dirty())
        self.assertIs(sp._loaded_cp, w.codeplug)

        sp.revert()
        self.app.processEvents()
        self.assertFalse(sp.is_dirty())
        self.assertEqual(sp.power_on.currentIndex(), old_power)

        sp.power_on.setCurrentIndex((old_power + 1) % sp.power_on.count())
        self.app.processEvents()
        chosen = sp.power_on.currentIndex()
        sp.apply()
        self.app.processEvents()
        self.assertFalse(sp.is_dirty())
        self.assertEqual(w.codeplug.get_settings().power_on_screen, chosen)
        self.assertEqual(w.undo_stack[-1][0], "Edit radio settings")

        w.go_to_page(9, focus=False)
        self.app.processEvents()
        kp = w.keys_page
        self.assertFalse(kp.is_dirty())
        kp.key_cbs[0][0].setCurrentIndex(2)
        self.app.processEvents()
        self.assertTrue(kp.is_dirty())
        self.assertTrue(kp.apply_bar.apply_btn.isEnabled())
        kp.revert()
        self.app.processEvents()
        self.assertFalse(kp.is_dirty())
        self.assertEqual(kp.key_cbs[0][0].currentIndex(), 0)

    def test_invalid_inspector_apply_shows_inline_error(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        page = w.channels_page
        insp = page.inspector
        page.table.select_key(2, reveal=True)
        self.app.processEvents()
        insp._form.rx_edit.setFocus()
        insp._form.rx_edit.selectAll()
        QTest.keyClicks(insp._form.rx_edit, "not-a-frequency")
        self.app.processEvents()
        insp.apply_bar.apply_btn.click()
        self.app.processEvents()
        self.assertTrue(insp.is_dirty())
        self.assertFalse(insp.error_label.isHidden())
        self.assertIn("RX frequency", insp.error_label.text())
        self.assertEqual(w.codeplug.get_channel(2).rx_hz, parse_mhz("438.52500"))
        self.assertEqual(len(w.undo_stack), 0)
        insp._form.rx_edit.setText("438.52500")
        insp.apply_bar.apply_btn.click()
        self.app.processEvents()
        self.assertFalse(insp.is_dirty())
        self.assertTrue(insp.error_label.isHidden())
        self.assertEqual(w.codeplug.get_channel(2).rx_hz, parse_mhz("438.52500"))

    def test_encryption_reveal_preserves_selection(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(7, focus=False)
        self.app.processEvents()
        page = w.encryption_page
        self.assertEqual(page.table.rowCount(), 32)
        page.table.select_key(3, reveal=True)
        self.app.processEvents()
        self.assertEqual(page.selected_key(), 3)
        self.assertTrue(page.edit_btn.isEnabled())
        page.show_material.setChecked(True)
        self.app.processEvents()
        self.assertEqual(page.selected_key(), 3)
        self.assertEqual(page.table.item(2, 3).text(), bytes(range(16)).hex())

    def test_channel_offset_column(self):
        cp = _make_codeplug()
        channel = cp.get_channel(4)
        channel.rx_hz = parse_mhz("447.10000")
        channel.tx_hz = parse_mhz("442.10000")
        cp._write_channel(channel)
        cp.original = {tag: bytes(page) for tag, page in cp.pages.items()}
        w = self.make_window(cp=cp)
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        page = w.channels_page
        headers = [page.table.horizontalHeaderItem(i).text()
                   for i in range(page.table.columnCount())]
        offset_idx = headers.index("Offset")
        self.assertEqual(offset_idx, headers.index("TX MHz") + 1)
        self.assertEqual(page.table.editTriggers(),
                         QAbstractItemView.EditTrigger.NoEditTriggers)
        rows = {page.table.item(r, 1).text(): r for r in range(page.table.rowCount())}
        self.assertEqual(page.table.item(rows["2M simplex"], offset_idx).text(), "Simplex")
        self.assertEqual(page.table.item(rows["W0IKN"], offset_idx).text(), "+0.600")
        self.assertEqual(page.table.item(rows["EmFreq"], offset_idx).text(), "\u22125.000")

    def test_talk_group_selection_survives_refresh(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(4, focus=False)
        self.app.processEvents()
        page = w.tg_page
        page.table.select_key(1, reveal=True)
        self.app.processEvents()
        page.refresh()
        self.app.processEvents()
        self.assertEqual(page.selected_key(), 1)
        self.assertTrue(page.edit_btn.isEnabled())
        page.search.setText("simplex")
        self.app.processEvents()
        self.assertEqual(page.table.rowCount(), 1)
        self.assertEqual(page.selected_key(), 1)
        page.search.setText("no-such-contact")
        self.app.processEvents()
        self.assertIs(page.content_stack.currentWidget(), page.empty)


class DesktopConventionTests(_WindowTestCase):
    def test_menu_toolbar_share_actions_and_shortcuts(self):
        w = self.make_window(cp=_make_codeplug())
        self.assertEqual(w.act_open.shortcut(), QKeySequence("Ctrl+O"))
        self.assertEqual(w.act_undo.shortcut(), QKeySequence("Ctrl+Z"))
        self.assertEqual(w.act_read.shortcut(), QKeySequence("Ctrl+R"))
        self.assertEqual(w.act_write.shortcut(), QKeySequence("Ctrl+W"))
        # Backup Radio was replaced by read snapshots (design 2026-12-19).
        self.assertFalse(hasattr(w, "act_backup"))
        menu_titles = [a.text().replace("&", "") for a in w.menuBar().actions()]
        self.assertEqual(menu_titles, ["File", "Edit", "Radio", "Tools", "View", "Help"])
        toolbar_actions = w.toolbar.actions()
        self.assertIn(w.act_open, toolbar_actions)
        self.assertIn(w.act_read, toolbar_actions)
        self.assertIn(w.act_write, toolbar_actions)
        # Page context actions update labels and availability with navigation.
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        self.assertEqual(w.act_add.text(), "Add Channel…")
        self.assertTrue(w.act_details.isEnabled())
        self.assertTrue(w.act_find.isEnabled())
        self.assertEqual(w.act_delete.text(), "Delete Channel…")
        w.go_to_page(2, focus=False)
        self.app.processEvents()
        self.assertEqual(w.act_add.text(), "Add Zone…")
        self.assertFalse(w.act_details.isEnabled())
        self.assertFalse(w.act_duplicate.isEnabled())
        # Ctrl+1..0 / Shift+L page shortcuts exist.
        self.assertEqual(w.page_actions[1].shortcut(), QKeySequence("Ctrl+2"))
        self.assertEqual(w.page_actions[9].shortcut(), QKeySequence("Ctrl+0"))
        self.assertEqual(w.page_actions[10].shortcut(), QKeySequence("Ctrl+Shift+L"))

    def test_toolbar_groups(self):
        w = self.make_window(cp=_make_codeplug())
        actions = w.toolbar.actions()
        self.assertIs(actions[0], w.act_open)
        self.assertIs(actions[1], w.act_save)
        self.assertTrue(actions[2].isSeparator())
        self.assertIs(actions[3], w.act_undo)
        spacer_widget = w.toolbar.widgetForAction(actions[4])
        self.assertIsNotNone(spacer_widget)
        self.assertEqual(spacer_widget.sizePolicy().horizontalPolicy(),
                         QSizePolicy.Policy.Expanding)
        self.assertIs(actions[5], w.act_read)
        self.assertIs(actions[6], w.act_write)
        self.assertNotIn(w.act_validate, actions)
        self.assertIsNone(w.toolbar.widgetForAction(w.act_validate))
        write_btn = w.toolbar.widgetForAction(w.act_write)
        self.assertEqual(write_btn.objectName(), "PrimaryToolButton")

        menus = {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions()}
        self.assertIn(w.act_validate, menus["Edit"].actions())
        self.assertIn(w.act_validate, menus["Radio"].actions())
        self.assertEqual(w.act_validate.shortcut(), QKeySequence("F7"))

    def test_nav_groups(self):
        w = self.make_window(cp=_make_codeplug())
        items = [w.nav.item(i) for i in range(w.nav.count())]
        texts = [item.text() for item in items]
        for header in ("Codeplug", "Radio", "Tools"):
            item = items[texts.index(header)]
            self.assertFalse(bool(item.flags() & Qt.ItemFlag.ItemIsSelectable))
            self.assertFalse(bool(item.flags() & Qt.ItemFlag.ItemIsEnabled))
        self.assertLess(texts.index("Codeplug"), texts.index("Overview"))
        self.assertLess(texts.index("Radio"), texts.index("Radio Settings"))
        self.assertLess(texts.index("Tools"), texts.index("Serial Log"))
        expected_shortcuts = [
            "Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5",
            "Ctrl+6", "Ctrl+7", "Ctrl+8", "Ctrl+9", "Ctrl+0",
            "Ctrl+Shift+L",
        ]
        for index, shortcut in enumerate(expected_shortcuts):
            self.assertEqual(w.page_actions[index].shortcut(), QKeySequence(shortcut))
            w.go_to_page(index, focus=False)
            self.app.processEvents()
            self.assertEqual(w.stack.currentIndex(), index)
        for header in ("Codeplug", "Radio", "Tools"):
            row = texts.index(header)
            w.nav.setCurrentRow(row)
            self.app.processEvents()
            self.assertNotEqual(w._current_page().page_name, header)
        w.act_nav_pane.trigger()
        self.app.processEvents()
        for header in ("Codeplug", "Radio", "Tools"):
            self.assertTrue(w.nav.item(texts.index(header)).isHidden())
        w.act_nav_pane.trigger()
        self.app.processEvents()

    def test_overview_hides_unknown_radio_rows(self):
        w = self.make_window(cp=_make_codeplug())
        w.go_to_page(0, focus=False)
        self.app.processEvents()
        overview = w.overview
        visible_texts = [label.text() for label in overview.findChildren(QLabel)
                         if label.isVisible()]
        self.assertNotIn("—", visible_texts)
        self.assertIn("Read from a radio to see its details.", visible_texts)
        for label in overview.radio_labels.values():
            self.assertFalse(label.isVisible())
        self.assertIsNone(w.radio_info)
        contents = {btn.text(): btn for btn in overview.findChildren(type(w.overview.read_btn))
                    if btn.objectName() == "LinkButton"}
        contents["Channels"].click()
        self.app.processEvents()
        self.assertEqual(w.stack.currentIndex(), 1)

    def test_navigation_and_details_toggle(self):
        w = self.make_window(cp=_make_codeplug())
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        self.assertFalse(w._nav_collapsed)
        self.assertTrue(w.channels_page.details_visible())
        channels_row = next(
            row for row in range(w.nav.count())
            if w.nav.item(row).text() == "Channels"
        )
        w.act_nav_pane.trigger()
        self.app.processEvents()
        self.assertTrue(w._nav_collapsed)
        self.assertEqual(w.sidebar.width(), 52)
        self.assertEqual(w.nav.item(channels_row).text(), "")
        self.assertIn("Channels", w.nav.item(channels_row).toolTip())
        w.act_nav_pane.trigger()
        self.app.processEvents()
        self.assertFalse(w._nav_collapsed)
        self.assertEqual(w.sidebar.width(), 212)
        self.assertEqual(w.nav.item(channels_row).text(), "Channels")

        w.act_details.trigger()
        self.app.processEvents()
        self.assertFalse(w.channels_page.details_visible())
        w.act_details.trigger()
        self.app.processEvents()
        self.assertTrue(w.channels_page.details_visible())

    def test_narrow_window_collapses_navigation_and_details(self):
        w = self.make_window(cp=_make_codeplug(), width=800, height=700)
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        self.assertGreaterEqual(w.minimumWidth(), 0)
        self.assertLessEqual(w.minimumWidth(), 800)
        self.assertTrue(w._nav_collapsed)
        self.assertFalse(w.channels_page.details_visible())
        self.assertEqual(w.sidebar.width(), 52)
        # Widen again: the user's preferences are restored.
        w.resize(1400, 860)
        self.app.processEvents()
        self.assertFalse(w._nav_collapsed)
        self.assertTrue(w.channels_page.details_visible())
        self.assertEqual(w.sidebar.width(), 212)

    def test_port_menu_and_page_shortcuts(self):
        w = self.make_window(cp=_make_codeplug())
        w.page_actions[1].trigger()
        self.app.processEvents()
        self.assertEqual(w.stack.currentIndex(), 1)
        self.assertEqual(w._current_page().page_name, "Channels")
        w._set_port("/dev/ttyS9")
        self.app.processEvents()
        self.assertEqual(w._port(), "/dev/ttyS9")
        self.assertIn("/dev/ttyS9", w.overview.port_hint.text())
        w._populate_port_menu()
        texts = [a.text() for a in w.port_menu.actions() if not a.isSeparator()]
        self.assertIn("/dev/ttyS9", texts)
        self.assertTrue(any(a.text() == "/dev/ttyS9" and a.isChecked()
                            for a in w.port_menu.actions()))
        w._refresh_ports(preferred=w._port(), announce=False)
        self.assertEqual(w._port(), "/dev/ttyS9")

    def test_rejected_change_keeps_pending_form_edits(self):
        from unittest import mock
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(8, focus=False)
        self.app.processEvents()
        sp = w.settings_page
        sp.power_on.setCurrentIndex((sp.power_on.currentIndex() + 1) % sp.power_on.count())
        self.app.processEvents()
        self.assertTrue(sp.is_dirty())
        original_pages = {tag: bytes(page) for tag, page in w.codeplug.pages.items()}

        def fail():
            raise ValueError("no space")

        with mock.patch.object(QMessageBox, "warning", return_value=None):
            ok = w.apply_change("Broken edit", fail)
        self.assertFalse(ok)
        self.assertTrue(sp.is_dirty())
        self.assertIs(sp._loaded_cp, w.codeplug)
        self.assertEqual({tag: bytes(page) for tag, page in w.codeplug.pages.items()},
                         original_pages)
        self.assertEqual(len(w.undo_stack), 0)

    def test_undo_does_not_steal_text_undo(self):
        cp = _make_codeplug()
        w = self.make_window(cp=cp)
        w.go_to_page(1, focus=False)
        self.app.processEvents()
        page = w.channels_page
        insp = page.inspector
        page.table.select_key(1, reveal=True)
        self.app.processEvents()
        edit = insp._form.name_edit
        edit.setFocus()
        QTest.keyClick(edit, Qt.Key.Key_End)
        QTest.keyClicks(edit, "Z")
        self.app.processEvents()
        self.assertTrue(edit.text().endswith("Z"))
        self.assertEqual(len(w.undo_stack), 0)
        QTest.keyClick(edit, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        self.assertIsNone(self.app.activeModalWidget())
        self.assertEqual(len(w.undo_stack), 0)
        self.assertEqual(w.codeplug.get_channel(1).name, "2M simplex")
        edit.setText("2M simplex")
        insp.reload()

    def test_persistence_reopens_last_file_and_layout(self):
        cp = _make_codeplug()
        path = os.path.join(self.tmp.name, "sample.data")
        save_data_file(cp, path)
        w = MainWindow(path, settings=self.settings)
        self.windows.append(w)
        w.resize(1300, 820)
        w.show()
        self.app.processEvents()
        w.go_to_page(2, focus=False)
        self.app.processEvents()
        self.assertEqual(w.stack.currentIndex(), 2)
        self.assertFalse(w.has_unsaved())
        w.close()
        self.app.processEvents()
        self.assertIsNotNone(self.settings.value("window/geometry"))
        self.assertEqual(int(self.settings.value("ui/page")), 2)
        self.assertEqual(self.settings.value("files/lastFile"), os.path.abspath(path))

        w2 = MainWindow(settings=self.settings)
        self.windows.append(w2)
        w2.show()
        self.app.processEvents()
        self.assertEqual(os.path.abspath(w2.path or ""), os.path.abspath(path))
        self.assertEqual(w2.stack.currentIndex(), 2)
        self.assertEqual(w2._current_page().page_name, "Zones")
        self.assertEqual(w2.windowTitle(), "sample.data — DM32-CPS")
        w2.close()


class DialogAndTaskTests(_WindowTestCase):
    def test_channel_dialog_validates_inline_before_accepting(self):
        cp = _make_codeplug()
        dlg = ChannelDialog(None, cp, cp.get_channel(1))
        dlg.name_edit.setText("")
        dlg.buttons.button(dlg.buttons.StandardButton.Ok).click()
        self.app.processEvents()
        self.assertNotEqual(dlg.result(), QDialog.DialogCode.Accepted)
        self.assertFalse(dlg.error_label.isHidden())
        self.assertIn("name", dlg.error_label.text().lower())

        dlg.name_edit.setText("Test")
        dlg.rx_edit.setText("not-a-frequency")
        dlg.buttons.button(dlg.buttons.StandardButton.Ok).click()
        self.app.processEvents()
        self.assertNotEqual(dlg.result(), QDialog.DialogCode.Accepted)
        self.assertIn("RX frequency", dlg.error_label.text())
        self.assertEqual(dlg.tabs.tabText(1), "Tones && Signaling")

        dlg.rx_edit.setText("146.52000")
        dlg.buttons.button(dlg.buttons.StandardButton.Ok).click()
        self.app.processEvents()
        self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dlg.channel.name, "Test")

    def test_write_confirm_shows_source_pending_warning_and_defaults_to_cancel(self):
        dlg = WriteConfirmDialog(
            None,
            source_label="demo.data (modified)",
            port_label="/dev/ttyUSB0",
            pending_pages=["Channels"],
        )
        buttons = dlg.findChildren(QDialogButtonBox)
        self.assertTrue(buttons)
        box = buttons[0]
        ok_btn = box.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = box.button(QDialogButtonBox.StandardButton.Cancel)
        self.assertEqual(ok_btn.text(), "Write to Radio")
        self.assertTrue(cancel_btn.isDefault())
        self.assertFalse(ok_btn.isDefault())
        labels = [w.text() for w in dlg.findChildren(QLabel)]
        self.assertTrue(any("demo.data (modified)" in text and "/dev/ttyUSB0" in text for text in labels))
        self.assertTrue(any("Unapplied form edits in Channels" in text for text in labels))

    def test_write_radio_cancels_before_touching_radio(self):
        from unittest import mock

        w = self.make_window(cp=_make_codeplug())
        with (
            mock.patch.object(WriteConfirmDialog, "exec", return_value=0) as exec_mock,
            mock.patch("dm32cps.gui.main_window.Dm32Radio") as radio_cls,
        ):
            w.write_radio()
        exec_mock.assert_called_once()
        radio_cls.assert_not_called()
        self.assertIsNone(w.task)
        self.assertIn("cancelled", w.status_label.text().lower())

    def test_write_radio_confirms_once_and_writes_in_single_pass(self):
        from unittest import mock
        from dm32cps.radio import RadioInfo

        w = self.make_window(cp=_make_codeplug())
        fake_radio = mock.MagicMock()
        fake_radio.identify.return_value = RadioInfo(
            port="/dev/ttyUSB0", model="DP570UV", firmware="DM32.01.L01.048"
        )
        plan = WritePlan(items=[
            WritePlanItem(0x12, 0x1000, b"\x00" * 4096, "update"),
            WritePlanItem(0x44, 0x5000, b"\x00" * 4096, "new"),
        ])

        with (
            mock.patch.object(WriteConfirmDialog, "exec", return_value=1) as exec_mock,
            mock.patch("dm32cps.gui.main_window.Dm32Radio", return_value=fake_radio) as radio_cls,
            mock.patch("dm32cps.gui.main_window.write_codeplug_to_radio", return_value=plan) as write_fn,
            mock.patch.object(QMessageBox, "information") as info_box,
        ):
            w.write_radio()
            task = w.task
            self.assertIsNotNone(task)
            self.assertTrue(task.wait(5000))
            self.app.processEvents()

        exec_mock.assert_called_once()
        radio_cls.assert_called_once()
        fake_radio.identify.assert_called_once_with(writing=True, password=None)
        fake_radio.enter_program_mode.assert_called_once()
        write_fn.assert_called_once()
        fake_radio.close.assert_called_once()
        info_box.assert_called_once()
        self.assertIn("2 page(s)", info_box.call_args.args[2])

    def test_write_radio_reports_when_radio_already_matches(self):
        from unittest import mock
        from dm32cps.radio import RadioInfo

        w = self.make_window(cp=_make_codeplug())
        fake_radio = mock.MagicMock()
        fake_radio.identify.return_value = RadioInfo(port="/dev/ttyUSB0", model="DP570UV")
        empty_plan = WritePlan(items=[])

        with (
            mock.patch.object(WriteConfirmDialog, "exec", return_value=1),
            mock.patch("dm32cps.gui.main_window.Dm32Radio", return_value=fake_radio),
            mock.patch("dm32cps.gui.main_window.write_codeplug_to_radio", return_value=empty_plan),
            mock.patch.object(QMessageBox, "information") as info_box,
        ):
            w.write_radio()
            task = w.task
            self.assertIsNotNone(task)
            self.assertTrue(task.wait(5000))
            self.app.processEvents()

        info_box.assert_called_once()
        self.assertIn("already matches", info_box.call_args.args[2].lower())

    def test_task_cancellation_reports_cancelled_not_failed(self):
        events = []

        def work(progress, trace):
            for i in range(200):
                progress("Working", i + 1, 200)
                time.sleep(0.005)
            return "done"

        task = Task(work, cancellable=True)
        task.progressed.connect(lambda *a: None)
        task.done.connect(lambda _r: events.append("done"))
        task.failed.connect(lambda e: events.append(("failed", e)))
        task.cancelled.connect(lambda: events.append("cancelled"))
        task.start()
        QTest.qWait(25)
        task.cancel()
        self.assertTrue(task.wait(3000))
        self.app.processEvents()
        self.assertIn("cancelled", events)
        self.assertNotIn("done", events)
        self.assertFalse(any(isinstance(e, tuple) and e[0] == "failed" for e in events))

    def test_theme_contrast_ratios(self):
        self.assertGreaterEqual(_contrast(DARK["text"], DARK["window"]), 7.0)
        self.assertGreaterEqual(_contrast(DARK["text"], DARK["surface"]), 7.0)
        self.assertGreaterEqual(_contrast(DARK["text_secondary"], DARK["surface"]), 7.0)
        self.assertGreaterEqual(_contrast(DARK["muted"], DARK["surface"]), 4.5)
        self.assertGreaterEqual(_contrast(DARK["accent"], DARK["surface"]), 4.5)
        self.assertGreaterEqual(_contrast(DARK["selection_text"], DARK["selection"]), 4.5)
        self.assertGreaterEqual(_contrast(DARK["primary_text"], DARK["primary"]), 4.5)
        self.assertGreaterEqual(_contrast(DARK["primary_text"], DARK["primary_hover"]), 4.5)
        self.assertGreaterEqual(_contrast(DARK["danger_text"], DARK["danger_bg"]), 4.5)
        self.assertGreaterEqual(_contrast(DARK["focus"], DARK["input"]), 3.0)
        self.assertGreaterEqual(_contrast(DARK["border_strong"], DARK["input"]), 3.0)

    def test_read_saves_restorable_snapshot(self):
        from unittest import mock
        from dm32cps.image import load_data_file
        from dm32cps.radio import RadioInfo
        snap_dir = os.path.join(self.tmp.name, "snapshots")
        w = self.make_window()
        with mock.patch.object(MainWindow, "snapshot_dir", return_value=snap_dir):
            w._on_read_done(_make_codeplug(), RadioInfo(port="/dev/null", model="DP570UV",
                                                        firmware="DM32.01.L01.048"))
        files = [f for f in os.listdir(snap_dir) if f.startswith("radio-read-")]
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].endswith(".data"))
        restored = load_data_file(os.path.join(snap_dir, files[0]))
        self.assertEqual(restored.get_channel(2).name, "BM CO 3108")
        # The window's codeplug came from the radio, so Save must not overwrite the snapshot.
        self.assertIsNone(w.path)
        # Opening a snapshot keeps it unsaved too, ready to write back to the radio.
        w.open_snapshot_path(os.path.join(snap_dir, files[0]))
        self.assertIsNone(w.path)
        self.assertEqual(w.codeplug.get_channel(2).name, "BM CO 3108")

    def test_read_succeeds_when_snapshot_dir_unwritable(self):
        from unittest import mock
        from dm32cps.radio import RadioInfo
        blocker = os.path.join(self.tmp.name, "not-a-dir")
        with open(blocker, "w") as fh:
            fh.write("x")
        w = self.make_window()
        with mock.patch.object(MainWindow, "snapshot_dir", return_value=os.path.join(blocker, "snap")):
            w._on_read_done(_make_codeplug(), RadioInfo(model="DP570UV"))
        self.assertIsNotNone(w.codeplug)
        self.assertIn("Snapshot not saved", w.log_page.view.toPlainText())

    def test_codec_empty_channel_initialization_keeps_page_size(self):
        cp = load_data_bytes(bytes(base_template()))
        cp._set_channel_count(3)
        channel = cp.get_channel(3)
        channel.name = "Third"
        channel.rx_hz = parse_mhz("146.52000")
        channel.tx_hz = parse_mhz("146.52000")
        channel.mode = 0
        channel.bandwidth = 12.5
        channel.rx_tone = "None"
        channel.tx_tone = "None"
        cp._write_channel(channel)
        self.assertTrue(all(len(page) == 4096 for page in cp.pages.values()))
        path = os.path.join(self.tmp.name, "codec.data")
        save_data_file(cp, path)
        self.assertEqual(os.path.getsize(path), 161 * 4096)
        with open(path, "rb") as fh:
            loaded = load_data_bytes(fh.read())
        self.assertEqual(loaded.get_channel(3).name, "Third")


if __name__ == "__main__":
    unittest.main()
