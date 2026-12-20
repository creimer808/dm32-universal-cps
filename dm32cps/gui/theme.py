"""Design tokens, palette and Qt stylesheet for DM32-CPS."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

ASSETS_DIR = Path(__file__).with_name("assets")


def base_point_size() -> float:
    """System point size captured before widget polish resets QApplication.font()."""
    app = QApplication.instance()
    if app is not None:
        value = app.property("dm32cps_base_pt")
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                pass
        point = app.font().pointSizeF()
        if point > 0:
            return point
    return 10.0


def ui_scale() -> float:
    return max(1.0, base_point_size() / 11.0)

# Semantic colour roles. Contrast for text roles against window/surface and
# input boundaries is checked in tests/test_gui_redesign.py.
DARK = {
    "window": "#0e1318",
    "surface": "#121921",
    "raised": "#17212b",
    "input": "#0a0f14",
    "hover": "#223140",
    "pressed": "#131c24",
    "border": "#273442",
    "border_strong": "#52687e",
    "text": "#e8eef5",
    "text_secondary": "#b6c3d1",
    "muted": "#8e9dad",
    "disabled": "#5f6e7e",
    "accent": "#2dd4bf",
    "primary": "#0f766e",
    "primary_hover": "#12746d",
    "primary_pressed": "#0b5f59",
    "primary_text": "#f0fdfa",
    "selection": "#173f57",
    "selection_inactive": "#1d2a36",
    "selection_text": "#eef8ff",
    "focus": "#7de3d6",
    "danger": "#f87171",
    "danger_text": "#fecaca",
    "danger_bg": "#3a1a1d",
    "danger_hover": "#4a2024",
    "danger_border": "#7f1d1d",
    "warning": "#fbbf24",
    "warning_bg": "#33280f",
    "warning_border": "#786022",
    "success": "#4ade80",
    "info": "#7dd3fc",
    "notice_bg": "#12303a",
    "notice_border": "#2a5d6c",
}

# Spacing rhythm shared by layouts (logical pixels).
SPACE = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24}


def _asset(name: str) -> str:
    return ASSETS_DIR.joinpath(name).as_posix()


def build_palette(colors: dict[str, str] | None = None) -> QPalette:
    c = colors or DARK
    p = QPalette()
    p.setColor(QPalette.ColorRole.Window, QColor(c["window"]))
    p.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Base, QColor(c["input"]))
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(c["surface"]))
    p.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["raised"]))
    p.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Button, QColor(c["raised"]))
    p.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.BrightText, QColor(c["danger"]))
    p.setColor(QPalette.ColorRole.Highlight, QColor(c["selection"]))
    p.setColor(QPalette.ColorRole.HighlightedText, QColor(c["selection_text"]))
    p.setColor(QPalette.ColorRole.Link, QColor(c["accent"]))
    p.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["muted"]))
    p.setColor(QPalette.ColorRole.Mid, QColor(c["border"]))
    p.setColor(QPalette.ColorRole.Dark, QColor(c["border"]))
    p.setColor(QPalette.ColorRole.Light, QColor(c["border_strong"]))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
                 QPalette.ColorRole.WindowText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["disabled"]))
    return p


def build_stylesheet(base_pt: float = 10.0,
                     ui_family: str = "Adwaita Sans",
                     mono_family: str = "monospace",
                     colors: dict[str, str] | None = None) -> str:
    c = colors or DARK
    small_pt = max(7.5, base_pt - 1.0)
    title_pt = base_pt + 4.0
    hero_pt = base_pt + 6.0
    dialog_title_pt = base_pt + 2.5
    check = _asset("check.svg")
    down = _asset("chevron-down.svg")
    up = _asset("chevron-up.svg")
    return f"""
* {{
    font-family: "{ui_family}", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: {base_pt}pt;
    color: {c["text"]};
}}
QMainWindow, QDialog {{ background: {c["window"]}; }}
QWidget#ContentRoot {{ background: {c["window"]}; }}
QStackedWidget {{ background: transparent; }}

QLabel {{ background: transparent; }}
QLabel#AppTitle {{ font-size: {base_pt + 4}pt; font-weight: 700; color: {c["accent"]}; }}
QLabel#AppSubtitle {{ color: {c["muted"]}; font-size: {small_pt}pt; }}
QLabel#PageTitle {{ font-size: {title_pt}pt; font-weight: 650; color: {c["text"]}; }}
QLabel#PageCount {{ font-size: {base_pt}pt; color: {c["muted"]}; padding-top: 5px; }}
QLabel#DialogTitle {{ font-size: {dialog_title_pt}pt; font-weight: 650; color: {c["text"]}; }}
QLabel#DialogSubtitle {{ color: {c["muted"]}; }}
QLabel#HeroTitle {{ font-size: {hero_pt}pt; font-weight: 650; color: {c["text"]}; }}
QLabel#SectionTitle {{ font-size: {small_pt}pt; font-weight: 700; color: {c["muted"]}; }}
QLabel#PanelTitle {{ font-size: {base_pt + 0.5}pt; font-weight: 650; color: {c["text"]}; }}
QLabel#FormSectionTitle {{ font-size: {base_pt}pt; font-weight: 650; color: {c["text"]}; padding-top: 4px; }}
QLabel#EmptyTitle {{ font-size: {base_pt + 2}pt; font-weight: 600; color: {c["text"]}; }}
QLabel#EmptyText {{ color: {c["muted"]}; }}
QLabel#Muted, QLabel#HintLabel {{ color: {c["muted"]}; }}
QLabel#HintSmall {{ color: {c["muted"]}; font-size: {small_pt}pt; }}
QLabel#ErrorLabel {{ color: {c["danger"]}; }}
QLabel#StatValue {{ font-size: {base_pt + 1.5}pt; font-weight: 650; color: {c["text"]}; }}
QLabel#StatLabel {{ color: {c["muted"]}; }}
QLabel#FieldValue {{ color: {c["text"]}; }}
QLabel#MonoValue {{ font-family: "{mono_family}"; color: {c["text_secondary"]}; }}
QLabel#KeyName {{ font-weight: 700; color: {c["accent"]}; }}
QLabel#StepNumber {{ color: {c["accent"]}; font-weight: 700; }}
QLabel#StepText {{ color: {c["text_secondary"]}; }}
QLabel#HeroText {{ color: {c["text_secondary"]}; font-size: {base_pt + 0.5}pt; }}
QLabel#ValidationStatus {{ font-weight: 600; }}
QLabel#ValidationStatus[state="ok"] {{ color: {c["success"]}; }}
QLabel#ValidationStatus[state="warning"] {{ color: {c["warning"]}; }}
QLabel#DirtyLabel {{ color: {c["muted"]}; padding: 0 6px; }}
QLabel#DirtyLabel[state="dirty"] {{ color: {c["warning"]}; font-weight: 600; }}
QLabel#DirtyLabel[state="saved"] {{ color: {c["muted"]}; }}
QLabel#ApplyState {{ color: {c["muted"]}; }}
QLabel#ApplyState[state="dirty"] {{ color: {c["warning"]}; font-weight: 600; }}
QLabel#LogView, QPlainTextEdit#LogView {{
    font-family: "{mono_family}";
    background: {c["input"]};
    border: 1px solid {c["border"]};
    border-radius: 8px;
    padding: 8px;
}}
QPlainTextEdit, QTextEdit {{
    background: {c["input"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: {c["selection"]};
    selection-color: {c["selection_text"]};
}}

QWidget#Sidebar {{ background: {c["surface"]}; border-right: 1px solid {c["border"]}; }}
QFrame#Panel, QFrame#Card, QFrame#StatCard, QFrame#RadioCard {{
    background: {c["surface"]};
    border: 1px solid {c["border"]};
    border-radius: 8px;
}}
QFrame#HeroPanel {{
    background: {c["surface"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 10px;
}}
QFrame#DetailPanel {{
    background: {c["surface"]};
    border: 1px solid {c["border"]};
    border-radius: 8px;
}}
QFrame#InspectorHeader {{ background: transparent; border-bottom: 1px solid {c["border"]}; }}
QFrame#ApplyBar {{
    background: {c["surface"]};
    border: 1px solid {c["border"]};
    border-radius: 8px;
}}
QFrame#NoticeBar {{
    background: {c["notice_bg"]};
    border: 1px solid {c["notice_border"]};
    border-radius: 6px;
}}
QFrame#WarningCallout {{
    background: {c["warning_bg"]};
    border: 1px solid {c["warning_border"]};
    border-radius: 6px;
}}
QFrame#WarningCallout QLabel {{ color: #fde68a; }}

QToolBar {{
    background: {c["surface"]};
    border: none;
    border-bottom: 1px solid {c["border"]};
    spacing: 2px;
    padding: 4px 8px;
}}
QToolBar::separator {{ background: {c["border"]}; width: 1px; margin: 6px 5px; }}
QToolBar QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 5px 8px;
    color: {c["text_secondary"]};
    font-weight: 600;
}}
QToolBar QToolButton:hover {{ background: {c["hover"]}; color: {c["text"]}; }}
QToolBar QToolButton:pressed {{ background: {c["pressed"]}; }}
QToolBar QToolButton:checked {{ background: {c["selection"]}; border-color: {c["accent"]}; color: {c["text"]}; }}
QToolBar QToolButton:focus {{ border-color: {c["focus"]}; }}
QToolBar QToolButton:disabled {{ color: {c["disabled"]}; }}
QToolBar QToolButton::menu-indicator {{ image: none; }}

QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px;
    color: {c["text_secondary"]};
}}
QToolButton:hover {{ background: {c["hover"]}; color: {c["text"]}; }}
QToolButton:pressed {{ background: {c["pressed"]}; }}
QToolButton:focus {{ border-color: {c["focus"]}; }}
QToolButton:disabled {{ color: {c["disabled"]}; }}
QToolButton::menu-indicator {{ image: none; }}

QToolButton#MenuButton {{
    background: {c["raised"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 6px;
    padding: 6px 10px;
    font-weight: 600;
    color: {c["text"]};
}}
QToolButton#MenuButton:hover {{ background: {c["hover"]}; }}
QToolButton#MenuButton:pressed {{ background: {c["pressed"]}; }}
QToolButton#MenuButton:focus {{ border-color: {c["focus"]}; }}
QToolButton#MenuButton:disabled {{ color: {c["disabled"]}; background: {c["surface"]}; border-color: {c["border"]}; }}
QToolButton#MenuButton::menu-indicator {{ image: none; }}

QPushButton {{
    background: {c["raised"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
    color: {c["text"]};
}}
QPushButton:hover {{ background: {c["hover"]}; border-color: {c["border_strong"]}; }}
QPushButton:pressed {{ background: {c["pressed"]}; }}
QPushButton:focus {{ border-color: {c["focus"]}; }}
QPushButton:disabled {{ color: {c["disabled"]}; background: {c["surface"]}; border-color: {c["border"]}; }}
QPushButton#Primary {{ background: {c["primary"]}; border-color: {c["primary"]}; color: {c["primary_text"]}; }}
QPushButton#Primary:hover {{ background: {c["primary_hover"]}; border-color: {c["accent"]}; }}
QPushButton#Primary:pressed {{ background: {c["primary_pressed"]}; }}
QPushButton#Primary:disabled {{ background: {c["surface"]}; border-color: {c["border"]}; color: {c["disabled"]}; }}
QPushButton#Primary:focus {{ border-color: {c["focus"]}; }}
QPushButton#Danger {{ background: {c["danger_bg"]}; border-color: {c["danger_border"]}; color: {c["danger_text"]}; }}
QPushButton#Danger:hover {{ background: {c["danger_hover"]}; border-color: {c["danger"]}; }}
QPushButton#Danger:disabled {{ background: {c["surface"]}; border-color: {c["border"]}; color: {c["disabled"]}; }}
QPushButton#Danger:focus {{ border-color: {c["focus"]}; }}
QPushButton#Ghost {{ background: transparent; border-color: transparent; color: {c["text_secondary"]}; }}
QPushButton#Ghost:hover {{ background: {c["hover"]}; color: {c["text"]}; border-color: {c["border"]}; }}
QPushButton#Ghost:checked {{ background: {c["selection"]}; border-color: {c["accent"]}; color: {c["text"]}; }}
QPushButton#RecentFile {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 6px 8px;
    text-align: left;
    font-weight: 500;
    color: {c["text_secondary"]};
}}
QPushButton#RecentFile:hover {{ background: {c["hover"]}; border-color: {c["border"]}; color: {c["text"]}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {c["input"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 6px;
    padding: 5px 8px;
    color: {c["text"]};
    selection-background-color: {c["selection"]};
    selection-color: {c["selection_text"]};
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {c["muted"]}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {c["focus"]}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    color: {c["disabled"]};
    background: {c["surface"]};
    border-color: {c["border"]};
}}
QLineEdit[echoMode="2"] {{ font-family: "{mono_family}"; }}
QComboBox {{ padding-right: 26px; }}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border: none;
    background: transparent;
}}
QComboBox::down-arrow {{ image: url("{down}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {c["raised"]};
    border: 1px solid {c["border_strong"]};
    outline: none;
    padding: 4px;
    selection-background-color: {c["selection"]};
    selection-color: {c["selection_text"]};
}}
QComboBox QAbstractItemView::item {{ padding: 4px 6px; }}
QSpinBox {{ padding-right: 24px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid {c["border"]};
    border-bottom: 1px solid {c["border"]};
    border-top-right-radius: 5px;
    background: {c["raised"]};
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border-left: 1px solid {c["border"]};
    border-bottom-right-radius: 5px;
    background: {c["raised"]};
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{ background: {c["hover"]}; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{up}"); width: 9px; height: 9px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{down}"); width: 9px; height: 9px; }}

QCheckBox, QRadioButton {{ spacing: 8px; color: {c["text"]}; background: transparent; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {c["disabled"]}; }}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {c["border_strong"]};
    border-radius: 4px;
    background: {c["input"]};
}}
QCheckBox::indicator:hover {{ border-color: {c["accent"]}; }}
QCheckBox::indicator:checked {{ background: {c["primary"]}; border-color: {c["accent"]}; image: url("{check}"); }}
QCheckBox::indicator:disabled {{ background: {c["surface"]}; border-color: {c["border"]}; }}
QCheckBox::indicator:checked:disabled {{ background: {c["border"]}; border-color: {c["border"]}; image: url("{check}"); }}

QTableWidget, QTableView {{
    background: {c["surface"]};
    alternate-background-color: {c["raised"]};
    border: 1px solid {c["border"]};
    border-radius: 8px;
    gridline-color: transparent;
    outline: none;
    selection-background-color: {c["selection"]};
    selection-color: {c["selection_text"]};
}}
QTableWidget:focus, QTableView:focus {{ border-color: {c["focus"]}; }}
QListWidget:focus {{ border-color: {c["focus"]}; }}
QListWidget#NavList:focus {{ border: none; }}
QCheckBox:focus, QRadioButton:focus {{ color: {c["focus"]}; }}
QTableWidget::item, QTableView::item {{ padding: 0 4px; border: none; }}
QTableWidget::item:selected, QTableView::item:selected {{ background: {c["selection"]}; color: {c["selection_text"]}; }}
QTableWidget::item:selected:!active, QTableView::item:selected:!active {{
    background: {c["selection_inactive"]};
    color: {c["text_secondary"]};
}}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: {c["raised"]};
    color: {c["muted"]};
    font-size: {small_pt}pt;
    font-weight: 600;
    padding: 6px 4px;
    border: none;
    border-bottom: 1px solid {c["border"]};
}}
QHeaderView::section:hover {{ color: {c["text_secondary"]}; }}
QHeaderView::up-arrow {{ image: url("{up}"); width: 10px; height: 10px; subcontrol-position: center right; }}
QHeaderView::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; subcontrol-position: center right; }}
QTableCornerButton::section {{ background: {c["raised"]}; border: none; }}

QListWidget {{
    background: {c["input"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 6px;
    padding: 4px;
    outline: none;
    selection-background-color: {c["selection"]};
    selection-color: {c["selection_text"]};
}}
QListWidget::item {{ padding: 5px 7px; border-radius: 4px; color: {c["text"]}; }}
QListWidget::item:hover {{ background: {c["raised"]}; }}
QListWidget::item:selected {{ background: {c["selection"]}; color: {c["selection_text"]}; }}
QListWidget#NavList {{
    background: transparent;
    border: none;
    border-radius: 0;
    padding: 0;
}}
QListWidget#NavList::item {{
    padding: 7px 9px;
    margin: 1px 0;
    border-left: 2px solid transparent;
    border-radius: 5px;
    color: {c["text_secondary"]};
}}
QListWidget#NavList::item:hover {{ background: {c["raised"]}; color: {c["text"]}; }}
QListWidget#NavList::item:selected {{
    background: {c["selection"]};
    border-left: 2px solid {c["accent"]};
    color: {c["text"]};
}}
QListWidget#NavList[collapsed="true"]::item {{
    padding: 7px 4px;
    border-left: 2px solid transparent;
}}
QListWidget#NavList[collapsed="true"]::item:selected {{
    border-left: 2px solid {c["accent"]};
}}

QTabWidget::pane {{
    border: 1px solid {c["border"]};
    border-radius: 8px;
    background: {c["surface"]};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {c["muted"]};
    padding: 7px 12px;
    margin-right: 2px;
    border: 1px solid transparent;
    border-bottom: 2px solid transparent;
    font-weight: 600;
}}
QTabBar::tab:hover {{ color: {c["text_secondary"]}; }}
QTabBar::tab:selected {{ color: {c["text"]}; border-bottom-color: {c["accent"]}; }}
QTabBar::tab:focus {{ border-color: {c["focus"]}; }}

QGroupBox {{
    border: 1px solid {c["border"]};
    border-radius: 8px;
    margin-top: 18px;
    padding: 16px 12px 10px 12px;
    background: {c["surface"]};
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    top: 2px;
    padding: 0 4px;
    color: {c["text_secondary"]};
    background: {c["window"]};
}}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QAbstractScrollArea::corner {{ background: {c["surface"]}; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c["border_strong"]}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {c["muted"]}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: transparent; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c["border_strong"]}; border-radius: 4px; min-width: 28px; }}
QScrollBar::handle:horizontal:hover {{ background: {c["muted"]}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; background: transparent; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

QProgressBar {{
    border: 1px solid {c["border"]};
    border-radius: 5px;
    background: {c["input"]};
    text-align: center;
    font-size: {small_pt}pt;
    color: {c["text_secondary"]};
    min-height: 14px;
    max-height: 14px;
}}
QProgressBar::chunk {{ background: {c["primary"]}; border-radius: 4px; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 5px; }}
QSplitter::handle:hover {{ background: {c["border_strong"]}; }}

QStatusBar {{
    background: {c["surface"]};
    border-top: 1px solid {c["border"]};
    color: {c["text_secondary"]};
}}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {c["text_secondary"]}; }}

QMenuBar {{
    background: {c["surface"]};
    border-bottom: 1px solid {c["border"]};
    padding: 2px 4px;
}}
QMenuBar::item {{ background: transparent; padding: 5px 9px; border-radius: 4px; color: {c["text_secondary"]}; }}
QMenuBar::item:selected {{ background: {c["hover"]}; color: {c["text"]}; }}
QMenuBar::item:pressed {{ background: {c["selection"]}; color: {c["text"]}; }}
QMenu {{
    background: {c["raised"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 28px 6px 12px;
    border-radius: 4px;
    color: {c["text"]};
}}
QMenu::item:selected {{ background: {c["selection"]}; color: {c["selection_text"]}; }}
QMenu::item:disabled {{ color: {c["disabled"]}; }}
QMenu::separator {{ height: 1px; background: {c["border"]}; margin: 4px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; margin-left: 7px; }}
QMenu::indicator:checked {{ image: url("{check}"); }}

QToolTip {{
    background: {c["raised"]};
    color: {c["text"]};
    border: 1px solid {c["border_strong"]};
    padding: 5px 7px;
}}
"""
