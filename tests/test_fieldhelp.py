"""Offscreen tests for field help and the DMR Basics glossary."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPoint, QSettings, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QLabel, QLineEdit,
    QPushButton, QSpinBox, QWidget,
)

from dm32cps.gui import fieldhelp
from dm32cps.gui.dialogs import (
    ChannelDialog, EncryptionKeyDialog, RadioIdDialog, RotateKeyDialog,
    RxGroupDialog, ScanDialog, TalkGroupDialog, ZoneDialog,
)
from dm32cps.gui.fieldhelp import FIELD_HELP, HelpController, attach
from dm32cps.gui.glossary import GLOSSARY, GlossaryDialog
from dm32cps.gui.main_window import MainWindow
from dm32cps.gui.pages import KeysPage, SettingsPage
from dm32cps.image import load_data_bytes
from dm32cps.model import Channel, EncryptionKey
from dm32cps.template import base_template


class _Ctx:
    def apply_change(self, label, fn):
        fn()
        return True

    def status(self, message):
        pass


class _ProbeWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.tooltips = 0

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            self.tooltips += 1
            return True
        return super().event(event)


class _ProbeButton(QPushButton):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.tooltips = 0

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            self.tooltips += 1
            return True
        return super().event(event)


def _make_codeplug():
    cp = load_data_bytes(bytes(base_template()))
    ch = Channel(number=1, name="Test", rx_hz=146_520_000, tx_hz=146_520_000,
                 mode=1, tx_contact=1, color_code=1, timeslot=0)
    cp._write_channel(ch)
    key = EncryptionKey(index=3, key_id=9, name="Working", type=3,
                        key=bytes(range(16)))
    cp.set_encryption_key(key)
    return cp


def _send_tooltip(widget: QWidget) -> None:
    event = QHelpEvent(QEvent.Type.ToolTip, QPoint(1, 1), QPoint(1, 1))
    QApplication.sendEvent(widget, event)


class FieldHelpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.cp = _make_codeplug()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings_path = os.path.join(self.tmp.name, "settings.ini")
        self.settings = QSettings(self.settings_path, QSettings.Format.IniFormat)
        self.controller = HelpController.instance(self.settings)
        self.controller.set_enabled(True)

    def tearDown(self):
        self.controller.set_enabled(True)
        self.app.processEvents()
        # deleteLater() only runs from an event loop; flush it so windows are freed.
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.tmp.cleanup()

    def test_attach_unknown_key_raises(self):
        widget = QWidget()
        with self.assertRaises(KeyError):
            attach(widget, "no.such.field")

    def test_every_form_field_has_help(self):
        key = EncryptionKey(index=3, key_id=9, name="Working", type=3,
                            key=bytes(range(16)))
        cases = [
            ("channel", lambda: ChannelDialog(None, self.cp, self.cp.get_channel(1))),
            ("settings", lambda: SettingsPage(_Ctx())),
            ("keys", lambda: KeysPage(_Ctx())),
            ("zone", lambda: ZoneDialog(None, self.cp)),
            ("scan", lambda: ScanDialog(None, self.cp)),
            ("talkgroup", lambda: TalkGroupDialog(None, self.cp)),
            ("rxgroup", lambda: RxGroupDialog(None, self.cp)),
            ("radio_id", lambda: RadioIdDialog(None)),
            ("key_edit", lambda: EncryptionKeyDialog(None, key, is_new=False)),
            ("key_new", lambda: EncryptionKeyDialog(None, key, is_new=True, free_slots=[3, 4])),
            ("key_rotate", lambda: RotateKeyDialog(None, key, used_by=["1"])),
        ]
        for name, factory in cases:
            widget = factory()
            if hasattr(widget, "set_codeplug"):
                widget.set_codeplug(self.cp)
            widget.show()
            self.app.processEvents()
            try:
                with self.subTest(case=name):
                    self._assert_all_inputs_tagged(widget, name)
            finally:
                widget.hide()
                widget.deleteLater()
                self.app.processEvents()

    def _assert_all_inputs_tagged(self, root: QWidget, name: str):
        missing = []
        for cls in (QLineEdit, QComboBox, QSpinBox, QCheckBox):
            for widget in root.findChildren(cls):
                if isinstance(widget, QLineEdit):
                    parent = widget.parentWidget()
                    if isinstance(parent, (QComboBox, QAbstractSpinBox)):
                        continue
                if not widget.property("dm32HelpKey"):
                    missing.append(f"{type(widget).__name__}({widget.objectName() or widget.text() if isinstance(widget, (QPushButton, QCheckBox)) else widget.objectName()})")
        self.assertEqual(missing, [], f"{name} has untagged fields: {missing}")

    def test_toggle_blocks_tooltip_event(self):
        probe = _ProbeWidget()
        attach(probe, "channel.name")
        button = _ProbeButton("Toolbar")
        button.setToolTip("Normal button tooltip")

        self.controller.set_enabled(False)
        _send_tooltip(probe)
        self.assertEqual(probe.tooltips, 0)
        _send_tooltip(button)
        self.assertEqual(button.tooltips, 1)

        self.controller.set_enabled(True)
        _send_tooltip(probe)
        self.assertEqual(probe.tooltips, 1)
        _send_tooltip(button)
        self.assertEqual(button.tooltips, 2)

    def test_toggle_applies_to_widgets_created_later(self):
        self.controller.set_enabled(False)
        later = _ProbeWidget()
        attach(later, "settings.tot")
        _send_tooltip(later)
        self.assertEqual(later.tooltips, 0)

        button = _ProbeButton("Toolbar")
        button.setToolTip("Toolbar tooltip")
        _send_tooltip(button)
        self.assertEqual(button.tooltips, 1)

        self.controller.set_enabled(True)
        later_enabled = _ProbeWidget()
        attach(later_enabled, "settings.tot")
        _send_tooltip(later_enabled)
        self.assertEqual(later_enabled.tooltips, 1)

    def test_setting_persists(self):
        fresh_path = os.path.join(self.tmp.name, "fresh.ini")
        s1 = QSettings(fresh_path, QSettings.Format.IniFormat)
        c1 = HelpController.instance(s1)
        self.assertTrue(c1.enabled())
        c1.set_enabled(False)
        self.assertFalse(s1.value("help/fieldTips", True, type=bool))

        s2 = QSettings(fresh_path, QSettings.Format.IniFormat)
        c2 = HelpController.instance(s2)
        self.assertFalse(c2.enabled())
        c2.set_enabled(True)
        s3 = QSettings(fresh_path, QSettings.Format.IniFormat)
        c3 = HelpController.instance(s3)
        self.assertTrue(c3.enabled())

    def test_glossary_search_filters(self):
        titles = [title for title, _body in GLOSSARY]
        required = [
            "Analog vs Digital", "Codeplug", "Color code", "Time slot",
            "Talk group", "Private call", "All call", "Contacts",
            "RX group list", "Radio ID", "Zones", "Scan lists",
            "CTCSS/DCS tones", "Repeater offset", "TX admit criteria",
            "Bandwidth", "Power", "Squelch", "Talkaround", "Encryption",
            "APRS", "Read → Edit → Write workflow",
        ]
        for topic in required:
            self.assertIn(topic, titles)
        dlg = GlossaryDialog()
        dlg.show()
        self.app.processEvents()
        try:
            self.assertEqual(dlg.topic_list.count(), len(GLOSSARY))
            dlg.search.setText("Repeater offset")
            self.app.processEvents()
            visible = [dlg.topic_list.item(i).text()
                       for i in range(dlg.topic_list.count())
                       if not dlg.topic_list.item(i).isHidden()]
            self.assertEqual(visible, ["Repeater offset"])
            self.assertIn("Repeater offset", dlg.view.toPlainText())

            # Body text is searchable too.
            dlg.search.setText("97.113")
            self.app.processEvents()
            visible = [dlg.topic_list.item(i).text()
                       for i in range(dlg.topic_list.count())
                       if not dlg.topic_list.item(i).isHidden()]
            self.assertEqual(visible, ["Encryption"])
            self.assertIn("97.113", dlg.view.toPlainText())

            dlg.search.setText("no-such-topic-xyz")
            self.app.processEvents()
            visible = [dlg.topic_list.item(i).text()
                       for i in range(dlg.topic_list.count())
                       if not dlg.topic_list.item(i).isHidden()]
            self.assertEqual(visible, [])

            dlg.search.setText("")
            self.app.processEvents()
            visible = [dlg.topic_list.item(i).text()
                       for i in range(dlg.topic_list.count())
                       if not dlg.topic_list.item(i).isHidden()]
            self.assertEqual(len(visible), len(GLOSSARY))
        finally:
            dlg.hide()
            dlg.deleteLater()
            self.app.processEvents()

    def test_escaping(self):
        key = "test.escape"
        fieldhelp.FIELD_HELP[key] = ("A < B", "Use <script> & 5 > 3")
        try:
            widget = QLabel()
            attach(widget, key)
            tip = widget.toolTip()
            self.assertIn("<b>A &lt; B</b><br>", tip)
            self.assertIn("Use &lt;script&gt; &amp; 5 &gt; 3", tip)
            self.assertNotIn("<script>", tip)
        finally:
            fieldhelp.FIELD_HELP.pop(key, None)

    def test_main_window_help_menu_sync(self):
        w = MainWindow(settings=self.settings)
        try:
            self.assertTrue(w.act_field_help.isCheckable())
            self.assertEqual(w.act_field_help.text(), "Show Field Help")
            self.assertEqual(w.act_dmr_basics.text(), "DMR Basics…")
            self.assertTrue(w.act_field_help.isChecked())
            self.controller.set_enabled(False)
            self.assertFalse(w.act_field_help.isChecked())
            self.assertFalse(HelpController.instance().enabled())
            w.act_field_help.trigger()
            self.assertTrue(HelpController.instance().enabled())
            self.assertTrue(w.act_field_help.isChecked())
        finally:
            w.hide()
            w.deleteLater()
            self.app.processEvents()

    def test_needs_review_keys_exist(self):
        self.assertTrue(fieldhelp.NEEDS_REVIEW <= set(FIELD_HELP))


if __name__ == "__main__":
    unittest.main()
