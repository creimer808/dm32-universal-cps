"""Offscreen GUI tests for encryption key editing."""

from __future__ import annotations

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication, QDialog

from dm32cps.gui.dialogs import ChannelDialog, EncryptionKeyDialog, RotateKeyDialog
from dm32cps.gui.pages import EncryptionPage
from dm32cps.image import load_data_bytes
from dm32cps.model import EncryptionKey
from dm32cps.template import base_template


class _Ctx:
    def __init__(self):
        self.changes = []

    def apply_change(self, label, fn):
        self.changes.append(label)
        fn()
        return True

    def status(self, message):
        pass


class EncryptionGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.cp = load_data_bytes(bytes(base_template()))
        self.key = EncryptionKey(index=3, key_id=9, name="Working", type=3,
                                 key=bytes(range(16)))
        self.cp.set_encryption_key(self.key)
        ch = self.cp.get_channel(1)
        ch.mode = 1
        ch.encryption = True
        ch.encryption_key = 3
        self.cp.set_channel(ch)

    def test_page_lists_masks_and_reveals_keys(self):
        page = EncryptionPage(_Ctx())
        page.set_codeplug(self.cp)
        self.assertEqual(page.table.rowCount(), 32)
        row = 2
        self.assertEqual(page.table.item(row, 0).text(), "3")
        self.assertEqual(page.table.item(row, 1).text(), "Working")
        self.assertEqual(page.table.item(row, 2).text(), "AES128")
        self.assertIn("\u2022", page.table.item(row, 3).text())
        self.assertNotIn("00010203", page.table.item(row, 3).text())
        self.assertEqual(page.table.item(row, 4).text(), "1")
        page.show_material.setChecked(True)
        self.assertEqual(page.table.item(row, 3).text(), bytes(range(16)).hex())

    def test_channel_dialog_lists_named_key_and_missing(self):
        dlg = ChannelDialog(None, self.cp, self.cp.get_channel(1))
        self.assertEqual(dlg.enc_key.currentData(), 3)
        self.assertIn("Working", dlg.enc_key.currentText())
        # Missing/inactive references remain selectable.
        ch = self.cp.get_channel(1)
        ch.encryption_key = 12
        self.cp.set_channel(ch)
        dlg2 = ChannelDialog(None, self.cp, self.cp.get_channel(1))
        self.assertEqual(dlg2.enc_key.currentData(), 12)
        self.assertIn("missing", dlg2.enc_key.currentText())

    def test_key_dialog_accepts_edited_fields(self):
        dlg = EncryptionKeyDialog(None, self.key, is_new=False)
        dlg.name_edit.setText("New Name")
        dlg.id_spin.setValue(7)
        dlg.type_cb.setCurrentText("AES256")
        material = bytes(range(32))
        dlg.material.set_text(material.hex())
        dlg._accept()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(dlg.key, EncryptionKey(index=3, key_id=7, name="New Name",
                                                type=4, key=material))

    def test_key_dialog_add_generates_material(self):
        free = EncryptionKey(index=5, key_id=5, name="Key 5", type=4, key=b"")
        dlg = EncryptionKeyDialog(None, free, is_new=True, free_slots=[5, 6])
        dlg.material.generate(dlg.type_cb.currentIndex())
        dlg._accept()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(len(dlg.key.key), 32)
        self.assertNotEqual(dlg.key.key, b"\x00" * 32)

    def test_rotate_dialog_generates_replacement(self):
        dlg = RotateKeyDialog(None, self.key, used_by=["1"])
        self.assertEqual(len(dlg.material_bytes()), 16)
        self.assertIn("1", dlg.usage_label.text())
        new_material = bytes([0xAA]) * 16
        dlg.material.set_text(new_material.hex())
        dlg._accept()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(dlg.material_bytes(), new_material)


if __name__ == "__main__":
    unittest.main()
