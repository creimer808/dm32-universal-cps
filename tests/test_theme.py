"""Tests for the theme engine, icon tinting and Preferences dialog."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QAction, QColor, QIcon
from PySide6.QtWidgets import QApplication

from dm32cps.gui import icons
from dm32cps.gui.preferences import PreferencesDialog
from dm32cps.gui.theme import (
    BUILTIN_SCHEMES, DARK, LIGHT, Scheme, ThemeManager, derive_colors,
    parse_scheme_json, scheme_to_json,
)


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


def _opaque_colors(icon: QIcon) -> set[str]:
    image = icon.pixmap(32, 32).toImage()
    colors: set[str] = set()
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() >= 200:
                colors.add(color.name().lower())
    return colors


class ThemeEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = QSettings(os.path.join(self.tmp.name, "settings.ini"),
                                  QSettings.Format.IniFormat)
        self.themes_dir = os.path.join(self.tmp.name, "themes")
        self.manager = ThemeManager(settings=self.settings, themes_dir=self.themes_dir)
        self.manager.apply(self.app)

    def tearDown(self):
        self.app.processEvents()
        # deleteLater() only runs from an event loop; flush it so windows are freed.
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.tmp.cleanup()

    def test_light_dark_keys_match(self):
        self.assertEqual(set(DARK), set(LIGHT))
        for key in ("warning_text", "mode_digital", "mode_analog"):
            self.assertIn(key, DARK)
            self.assertIn(key, LIGHT)
        for palette in (DARK, LIGHT):
            for key, value in palette.items():
                self.assertRegex(value, r"^#[0-9a-fA-F]{6}$", key)

    def test_contrast_floors_all_schemes(self):
        floors = [
            ("text", "window", 7.0),
            ("text", "surface", 7.0),
            ("text_secondary", "surface", 4.5),
            ("muted", "surface", 4.5),
            ("accent", "surface", 3.0),
            ("selection_text", "selection", 4.5),
            ("primary_text", "primary", 4.5),
            ("primary_text", "primary_hover", 4.5),
            ("danger_text", "danger_bg", 4.5),
            ("warning_text", "warning_bg", 4.5),
            ("focus", "input", 3.0),
            ("border_strong", "input", 3.0),
            ("mode_digital", "surface", 4.5),
            ("mode_analog", "surface", 4.5),
        ]
        for scheme in BUILTIN_SCHEMES:
            for base in ("light", "dark"):
                colors = derive_colors(scheme, base)
                for fg, bg, floor in floors:
                    with self.subTest(scheme=scheme.name, base=base, pair=f"{fg}/{bg}"):
                        self.assertGreaterEqual(
                            _contrast(colors[fg], colors[bg]), floor,
                            f"{fg}={colors[fg]} {bg}={colors[bg]}",
                        )

    def test_parse_rejects_injection(self):
        bad_payloads = [
            json.dumps({
                "name": "Evil", "base": "dark",
                "accent": "#fff; } QWidget { background: url(/etc/passwd)",
            }).encode("utf-8"),
            json.dumps({
                "name": "Evil", "base": "dark", "accent": "#112233",
                "overrides": {"window": "#fff; } QWidget { background: url(/etc/passwd)"},
            }).encode("utf-8"),
            json.dumps({
                "name": "Evil", "base": "dark", "accent": "#112233",
                "overrides": {"not_a_token": "#ffffff"},
            }).encode("utf-8"),
            b"not json at all",
            b"[]",
            b"x" * (64 * 1024 + 1),
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload[:60]):
                with self.assertRaises(ValueError) as caught:
                    parse_scheme_json(payload)
                self.assertTrue(str(caught.exception))

        # Importing a malicious file must fail cleanly and keep the theme.
        before_mode = self.manager.mode
        before_scheme = self.manager.scheme_name
        before_colors = dict(self.manager.colors())
        path = os.path.join(self.tmp.name, "evil.json")
        with open(path, "wb") as fh:
            fh.write(bad_payloads[0])
        with self.assertRaises(ValueError):
            self.manager.import_scheme(path)
        self.assertEqual(self.manager.mode, before_mode)
        self.assertEqual(self.manager.scheme_name, before_scheme)
        self.assertEqual(self.manager.colors(), before_colors)

    def test_roundtrip_json(self):
        scheme = Scheme(
            "My Scheme", "light", "#12ab34",
            {"accent": "#abcdef", "warning_text": "#102030"},
        )
        data = scheme_to_json(scheme)
        parsed = parse_scheme_json(data)
        self.assertEqual(parsed, scheme)
        payload = json.loads(data.decode("utf-8"))
        self.assertEqual(payload["name"], "My Scheme")

    def test_system_mode_follows_color_scheme(self):
        self.manager.set_scheme("Default")
        self.manager.set_mode("system")
        emitted: list[bool] = []
        self.manager.changed.connect(lambda: emitted.append(True))
        self.manager._on_color_scheme_changed(Qt.ColorScheme.Light)
        self.assertEqual(self.manager.effective_base(), "light")
        emitted.clear()
        self.manager._on_color_scheme_changed(Qt.ColorScheme.Dark)
        self.assertEqual(self.manager.effective_base(), "dark")
        self.assertEqual(len(emitted), 1)

    def test_theme_switch_clears_old_stylesheet_first(self):
        """Swapping one full app stylesheet for another makes Qt repolish every
        widget against both sheets (~1 s for the main window); clearing first
        is ~7x faster. The switch must also re-enable window updates."""
        from unittest import mock
        from PySide6.QtWidgets import QWidget
        self.manager.set_mode("dark")
        window = QWidget()
        window.show()
        self.app.processEvents()
        calls: list[str] = []
        real = QApplication.setStyleSheet

        def record(app, sheet):
            calls.append(sheet)
            real(app, sheet)

        with mock.patch.object(QApplication, "setStyleSheet", record), \
                mock.patch.object(QApplication, "setStyle") as set_style:
            self.manager.set_mode("light")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], "")
        self.assertIn(self.manager.colors()["window"], calls[1])
        set_style.assert_not_called()  # already Fusion; resetting it repolishes everything
        self.assertTrue(window.updatesEnabled())
        window.close()
        window.deleteLater()

    def test_icons_retint_on_change(self):
        self.manager.set_mode("dark")
        action = QAction("Test")
        icons.bind_icon(action, "channels", "text")
        dark_color = self.manager.colors()["text"].lower()
        dark_colors = _opaque_colors(action.icon())
        self.assertIn(dark_color, dark_colors)

        self.manager.set_mode("light")
        light_color = self.manager.colors()["text"].lower()
        light_colors = _opaque_colors(action.icon())
        self.assertNotEqual(dark_color, light_color)
        self.assertIn(light_color, light_colors)
        self.assertNotIn(dark_color, light_colors)

    def test_preferences_cancel_restores(self):
        self.manager.set_scheme("Default")
        self.manager.set_mode("dark")
        dlg = PreferencesDialog(manager=self.manager)
        self.assertEqual(dlg.field_help_check.objectName(), "fieldHelpCheck")
        self.assertEqual(dlg.field_help_check.text(), "Show field help tooltips")

        dlg.mode_radios["light"].click()
        self.app.processEvents()
        self.assertEqual(self.manager.mode, "light")
        teal_row = next(
            row for row in range(dlg.scheme_list.count())
            if dlg.scheme_list.item(row).text() == "Teal"
        )
        dlg.scheme_list.setCurrentRow(teal_row)
        self.app.processEvents()
        self.assertEqual(self.manager.scheme_name, "Teal")

        dlg.reject()
        self.app.processEvents()
        self.assertEqual(self.manager.mode, "dark")
        self.assertEqual(self.manager.scheme_name, "Default")
        self.assertEqual(self.manager.colors(), derive_colors(BUILTIN_SCHEMES[0], "dark"))
        dlg.deleteLater()

    def test_preferences_field_help_toggle_and_cancel(self):
        from dm32cps.gui.fieldhelp import HelpController
        helper = HelpController.instance(self.settings)
        helper.set_enabled(True)
        dlg = PreferencesDialog(manager=self.manager)
        self.assertTrue(dlg.field_help_check.isChecked())
        dlg.field_help_check.setChecked(False)
        self.assertFalse(helper.enabled())
        dlg.reject()
        self.assertTrue(helper.enabled())
        dlg = PreferencesDialog(manager=self.manager)
        dlg.field_help_check.setChecked(False)
        dlg.accept()
        self.assertFalse(helper.enabled())
        self.assertFalse(QSettings(self.settings.fileName(), QSettings.Format.IniFormat)
                         .value("help/fieldTips", True, type=bool))
        helper.set_enabled(True)
        dlg.deleteLater()

    def test_mode_persists(self):
        self.manager.set_mode("light")
        self.manager.set_scheme("Amber")
        second = ThemeManager(settings=self.settings, themes_dir=self.themes_dir)
        self.assertEqual(second.mode, "light")
        self.assertEqual(second.scheme_name, "Amber")

    def test_user_scheme_import_export_delete(self):
        scheme = Scheme("Ocean", "dark", "#0ea5e9", {"mode_analog": "#38bdf8"})
        path = os.path.join(self.tmp.name, "ocean.json")
        with open(path, "wb") as fh:
            fh.write(scheme_to_json(scheme))
        imported = self.manager.import_scheme(path)
        self.assertEqual(imported, scheme)
        self.assertIn("Ocean", [s.name for s in self.manager.schemes()])
        self.manager.set_scheme("Ocean")
        self.assertEqual(self.manager.colors()["mode_analog"], "#38bdf8")

        exported = os.path.join(self.tmp.name, "exported.json")
        self.manager.export_scheme("Ocean", exported)
        with open(exported, "rb") as fh:
            self.assertEqual(parse_scheme_json(fh.read()), scheme)

        self.assertTrue(self.manager.delete_user_scheme("Ocean"))
        self.assertNotIn("Ocean", [s.name for s in self.manager.schemes()])
        self.assertEqual(self.manager.scheme_name, "Default")
        self.assertFalse(self.manager.delete_user_scheme("Default"))

        # Delete is only enabled for user schemes.
        self.manager.import_scheme(path)
        dlg = PreferencesDialog(manager=self.manager)
        before = dlg.scheme_list.count()
        self.assertEqual(before, len(self.manager.schemes()))
        default_row = next(
            row for row in range(dlg.scheme_list.count())
            if dlg.scheme_list.item(row).text() == "Default"
        )
        dlg.scheme_list.setCurrentRow(default_row)
        self.assertFalse(dlg.delete_btn.isEnabled())
        ocean_row = next(
            row for row in range(dlg.scheme_list.count())
            if dlg.scheme_list.item(row).text() == "Ocean"
        )
        dlg.scheme_list.setCurrentRow(ocean_row)
        self.assertTrue(dlg.delete_btn.isEnabled())
        dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
