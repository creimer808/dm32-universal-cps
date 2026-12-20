"""Design tokens, palette and Qt stylesheet for DM32-CPS."""

from __future__ import annotations

import colorsys
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

def _resolve_assets_dir() -> Path:
    """Locate bundled GUI assets in source checkouts, installs and PyInstaller."""
    local = Path(__file__).with_name("assets")
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            bundled = Path(meipass) / "dm32cps" / "gui" / "assets"
            if bundled.is_dir():
                return bundled
            if not local.is_dir():
                return bundled
    return local


ASSETS_DIR = _resolve_assets_dir()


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
# input boundaries is checked in tests/test_gui_redesign.py and tests/test_theme.py.
DARK = {
    "window": "#141416",
    "surface": "#1c1c1f",
    "raised": "#27272b",
    "input": "#0f0f11",
    "hover": "#323236",
    "pressed": "#202024",
    "border": "#38383d",
    "border_strong": "#77777f",
    "text": "#f2f2f4",
    "text_secondary": "#c6c6cc",
    "muted": "#9a9aa2",
    "disabled": "#67676e",
    "accent": "#60a5fa",
    "primary": "#2563eb",
    "primary_hover": "#1d4ed8",
    "primary_pressed": "#1e40af",
    "primary_text": "#ffffff",
    "selection": "#253c5c",
    "selection_inactive": "#2a2a2f",
    "selection_text": "#f4f8ff",
    "focus": "#93c5fd",
    "danger": "#f87171",
    "danger_text": "#fecaca",
    "danger_bg": "#3a1a1d",
    "danger_hover": "#4a2024",
    "danger_border": "#7f1d1d",
    "warning": "#fbbf24",
    "warning_bg": "#33280f",
    "warning_text": "#fde68a",
    "warning_border": "#786022",
    "success": "#4ade80",
    "info": "#7dd3fc",
    "notice_bg": "#1e2c33",
    "notice_border": "#35515c",
    "mode_digital": "#c4b5fd",
    "mode_analog": "#67e8f9",
}

LIGHT = {
    "window": "#f4f4f1",
    "surface": "#fbfbf9",
    "raised": "#ffffff",
    "input": "#ffffff",
    "hover": "#ebebe7",
    "pressed": "#e1e1dc",
    "border": "#d4d4ce",
    "border_strong": "#767670",
    "text": "#1b1b1a",
    "text_secondary": "#3c3c39",
    "muted": "#5e5e59",
    "disabled": "#9a9a94",
    "accent": "#2563eb",
    "primary": "#1d4ed8",
    "primary_hover": "#1e40af",
    "primary_pressed": "#1e3a8a",
    "primary_text": "#ffffff",
    "selection": "#cfe0fb",
    "selection_inactive": "#e8e8e4",
    "selection_text": "#101828",
    "focus": "#2563eb",
    "danger": "#b91c1c",
    "danger_text": "#7f1d1d",
    "danger_bg": "#fee2e2",
    "danger_hover": "#fecaca",
    "danger_border": "#b91c1c",
    "warning": "#b45309",
    "warning_bg": "#fef3c7",
    "warning_text": "#78350f",
    "warning_border": "#d97706",
    "success": "#15803d",
    "info": "#0369a1",
    "notice_bg": "#e0f2fe",
    "notice_border": "#7dd3fc",
    "mode_digital": "#6d28d9",
    "mode_analog": "#0e7490",
}

_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")
_MAX_SCHEME_BYTES = 64 * 1024
_BASE_DICTS = {"light": LIGHT, "dark": DARK}


@dataclass(frozen=True)
class Scheme:
    name: str
    base: str  # "light" | "dark"
    accent: str
    overrides: dict[str, str] = field(default_factory=dict)


BUILTIN_SCHEMES: tuple[Scheme, ...] = (
    Scheme("Default", "dark", "#60a5fa"),
    Scheme("Teal", "dark", "#2dd4bf"),
    Scheme("Amber", "dark", "#f59e0b"),
    Scheme("Green", "dark", "#22c55e"),
    Scheme("Violet", "dark", "#a78bfa"),
    Scheme(
        "High contrast", "dark", "#f8fafc",
        {
            "danger_text": "#ffffff",
            "danger_bg": "#a4161a",
            "warning_text": "#111111",
            "warning_bg": "#facc15",
        },
    ),
)
_BUILTIN_NAMES = frozenset(s.name for s in BUILTIN_SCHEMES)
_VALID_MODES = frozenset({"system", "light", "dark"})


def _is_hex(value: object) -> bool:
    return isinstance(value, str) and _HEX_RE.fullmatch(value) is not None


def _validate_scheme(scheme: Scheme) -> None:
    if not isinstance(scheme, Scheme):
        raise ValueError("Scheme must be a Scheme value.")
    if (not isinstance(scheme.name, str) or not 1 <= len(scheme.name) <= 40
            or not all(ch.isprintable() for ch in scheme.name)):
        raise ValueError("Scheme name must be 1 to 40 printable characters.")
    if scheme.base not in _BASE_DICTS:
        raise ValueError("Scheme base must be 'light' or 'dark'.")
    if not _is_hex(scheme.accent):
        raise ValueError(f"Invalid accent color: {scheme.accent!r}. Use #rrggbb.")
    if not isinstance(scheme.overrides, dict):
        raise ValueError("Scheme overrides must be a JSON object.")
    for key, value in scheme.overrides.items():
        if not isinstance(key, str) or key not in DARK:
            raise ValueError(f"Unknown color override: {key!r}.")
        if not _is_hex(value):
            raise ValueError(f"Invalid color for override {key}: {value!r}. Use #rrggbb.")


def _parse_hex(value: str) -> tuple[float, float, float]:
    raw = value.lstrip("#")
    return tuple(int(raw[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _to_hex(r: float, g: float, b: float) -> str:
    return "#%02x%02x%02x" % tuple(
        max(0, min(255, round(channel * 255))) for channel in (r, g, b)
    )


def _luminance(value: str) -> float:
    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in _parse_hex(value))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _with_lightness(value: str, lightness: float) -> str:
    r, g, b = _parse_hex(value)
    hue, _old_l, sat = colorsys.rgb_to_hls(r, g, b)
    return _to_hex(*colorsys.hls_to_rgb(hue, max(0.0, min(1.0, lightness)), sat))


def _ensure_contrast(fg: str, bg: str, floor: float, prefer: str) -> str:
    """Nudge a color's lightness until it meets a contrast floor against bg."""
    if _contrast(fg, bg) >= floor:
        return fg
    r, g, b = _parse_hex(fg)
    _hue, lightness, _sat = colorsys.rgb_to_hls(r, g, b)
    step = 0.01
    for i in range(1, 101):
        offsets = (i * step, -i * step) if prefer == "lighter" else (-i * step, i * step)
        for delta in offsets:
            candidate_lightness = lightness + delta
            if 0.0 <= candidate_lightness <= 1.0:
                candidate = _with_lightness(fg, candidate_lightness)
                if _contrast(candidate, bg) >= floor:
                    return candidate
    return "#ffffff" if _contrast("#ffffff", bg) >= floor else "#000000"


def _shift_lightness(value: str, delta: float) -> str:
    r, g, b = _parse_hex(value)
    _hue, lightness, _sat = colorsys.rgb_to_hls(r, g, b)
    return _with_lightness(value, lightness + delta)


def _mix(a: str, b: str, weight: float) -> str:
    ra, ga, ba = _parse_hex(a)
    rb, gb, bb = _parse_hex(b)
    return _to_hex(
        ra * weight + rb * (1.0 - weight),
        ga * weight + gb * (1.0 - weight),
        ba * weight + bb * (1.0 - weight),
    )


def derive_colors(scheme: Scheme, base: str) -> dict[str, str]:
    """Derive a complete palette for a scheme on the requested base."""
    _validate_scheme(scheme)
    if base not in _BASE_DICTS:
        raise ValueError("Base must be 'light' or 'dark'.")
    colors = dict(_BASE_DICTS[base])
    light_base = base == "light"
    accent_pref = "darker" if light_base else "lighter"
    accent = _ensure_contrast(scheme.accent, colors["surface"], 3.0, accent_pref)
    focus = _ensure_contrast(accent, colors["input"], 3.0, accent_pref)

    primary_text = colors["primary_text"]
    primary_pref = "darker" if _luminance(primary_text) > 0.5 else "lighter"
    hover_delta = -0.05 if primary_pref == "darker" else 0.05
    primary = _ensure_contrast(accent, primary_text, 4.5, primary_pref)
    primary_hover = _ensure_contrast(
        _shift_lightness(primary, hover_delta), primary_text, 4.5, primary_pref)
    primary_pressed = _ensure_contrast(
        _shift_lightness(primary, hover_delta * 1.6), primary_text, 4.5, primary_pref)

    selection_text = colors["selection_text"]
    selection_pref = "darker" if _luminance(selection_text) > 0.5 else "lighter"
    selection = _mix(accent, colors["surface"], 0.30 if not light_base else 0.25)
    selection = _ensure_contrast(selection, selection_text, 4.5, selection_pref)

    colors.update({
        "accent": accent,
        "primary": primary,
        "primary_hover": primary_hover,
        "primary_pressed": primary_pressed,
        "selection": selection,
        "focus": focus,
        "link": accent,
    })
    for key, value in scheme.overrides.items():
        colors[key] = value
    for key in ("mode_digital", "mode_analog"):
        colors[key] = _ensure_contrast(
            colors[key], colors["surface"], 4.5, accent_pref)
    return colors


def parse_scheme_json(data: bytes) -> Scheme:
    """Strictly parse an imported scheme file; raises ValueError on bad input."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("Scheme file must be bytes.")
    if len(data) > _MAX_SCHEME_BYTES:
        raise ValueError("Scheme file is too large (limit 64 KiB).")
    try:
        text = bytes(data).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Scheme file is not valid UTF-8 text.") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Scheme file is not valid JSON: {exc.msg}.") from exc
    if not isinstance(payload, dict):
        raise ValueError("Scheme file must contain a JSON object.")
    unknown_fields = set(payload) - {"name", "base", "accent", "overrides"}
    if unknown_fields:
        raise ValueError(f"Unknown scheme field: {sorted(unknown_fields)[0]}.")
    name = payload.get("name")
    if (not isinstance(name, str) or not 1 <= len(name) <= 40
            or not all(ch.isprintable() for ch in name)):
        raise ValueError("Scheme name must be 1 to 40 printable characters.")
    base = payload.get("base")
    if base not in _BASE_DICTS:
        raise ValueError("Scheme base must be 'light' or 'dark'.")
    accent = payload.get("accent")
    if not _is_hex(accent):
        raise ValueError("Scheme accent must be a #rrggbb color.")
    raw_overrides = payload.get("overrides", {})
    if not isinstance(raw_overrides, dict):
        raise ValueError("Scheme overrides must be a JSON object.")
    overrides: dict[str, str] = {}
    for key, value in raw_overrides.items():
        if not isinstance(key, str) or key not in DARK:
            raise ValueError(f"Unknown color override: {key!r}.")
        if not _is_hex(value):
            raise ValueError(f"Invalid color for override {key}. Use #rrggbb.")
        overrides[key] = value
    return Scheme(name=name, base=base, accent=accent, overrides=overrides)


def scheme_to_json(scheme: Scheme) -> bytes:
    _validate_scheme(scheme)
    payload = {
        "name": scheme.name,
        "base": scheme.base,
        "accent": scheme.accent,
        "overrides": dict(scheme.overrides),
    }
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")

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
QLabel#AppTitle {{ font-size: {base_pt + 1}pt; font-weight: 600; color: {c["text"]}; }}
QLabel#AppSubtitle {{ color: {c["muted"]}; font-size: {small_pt}pt; }}
QLabel#PageTitle {{ font-size: {title_pt}pt; font-weight: 650; color: {c["text"]}; }}
QLabel#PageCount {{ font-size: {base_pt}pt; color: {c["muted"]}; padding-top: 5px; }}
QLabel#DialogTitle {{ font-size: {dialog_title_pt}pt; font-weight: 650; color: {c["text"]}; }}
QLabel#DialogSubtitle {{ color: {c["muted"]}; }}
QLabel#HeroTitle {{ font-size: {hero_pt}pt; font-weight: 650; color: {c["text"]}; }}
QLabel#SectionTitle {{ font-size: {base_pt}pt; font-weight: 600; color: {c["text_secondary"]}; }}
QLabel#RadioStatusDot {{
    min-width: 8px;
    max-width: 8px;
    min-height: 8px;
    max-height: 8px;
    border-radius: 4px;
    background: {c["muted"]};
}}
QLabel#RadioStatusDot[state="offline"] {{ background: {c["muted"]}; }}
QLabel#RadioStatusDot[state="online"] {{ background: {c["success"]}; }}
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
    border-radius: 6px;
    padding: 8px;
}}
QPlainTextEdit, QTextEdit {{
    background: {c["input"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 4px;
    padding: 6px 8px;
    selection-background-color: {c["selection"]};
    selection-color: {c["selection_text"]};
}}

QWidget#Sidebar {{ background: {c["surface"]}; border-right: 1px solid {c["border"]}; }}
QFrame#Panel, QFrame#Card, QFrame#StatCard, QFrame#RadioCard {{
    background: {c["surface"]};
    border: 1px solid {c["border"]};
    border-radius: 6px;
}}
QFrame#HeroPanel {{
    background: {c["surface"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 6px;
}}
QFrame#DetailPanel {{
    background: {c["surface"]};
    border: 1px solid {c["border"]};
    border-radius: 6px;
}}
QFrame#InspectorHeader {{ background: transparent; border-bottom: 1px solid {c["border"]}; }}
QFrame#ApplyBar {{
    background: {c["surface"]};
    border: 1px solid {c["border"]};
    border-radius: 6px;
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
QFrame#WarningCallout QLabel {{ color: {c["warning_text"]}; }}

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
    border-radius: 4px;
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
QToolBar QToolButton#PrimaryToolButton {{
    background: {c["primary"]};
    border: 1px solid {c["primary"]};
    border-radius: 4px;
    color: {c["primary_text"]};
}}
QToolBar QToolButton#PrimaryToolButton:hover {{
    background: {c["primary_hover"]};
    border-color: {c["accent"]};
    color: {c["primary_text"]};
}}
QToolBar QToolButton#PrimaryToolButton:pressed {{
    background: {c["primary_pressed"]};
    color: {c["primary_text"]};
}}
QToolBar QToolButton#PrimaryToolButton:focus {{
    border-color: {c["focus"]};
}}
QToolBar QToolButton#PrimaryToolButton:disabled {{
    background: {c["surface"]};
    border-color: {c["border"]};
    color: {c["disabled"]};
}}

QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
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
    border-radius: 4px;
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
    border-radius: 4px;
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
    border-radius: 4px;
    padding: 6px 8px;
    text-align: left;
    font-weight: 500;
    color: {c["text_secondary"]};
}}
QPushButton#RecentFile:hover {{ background: {c["hover"]}; border-color: {c["border"]}; color: {c["text"]}; }}
QPushButton#LinkButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 0;
    text-align: left;
    font-weight: 500;
    color: {c["accent"]};
}}
QPushButton#LinkButton:hover {{ color: {c["text"]}; }}
QPushButton#LinkButton:focus {{ border-color: {c["focus"]}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {c["input"]};
    border: 1px solid {c["border_strong"]};
    border-radius: 4px;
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
    border-top-right-radius: 3px;
    background: {c["raised"]};
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border-left: 1px solid {c["border"]};
    border-bottom-right-radius: 3px;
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
    border-radius: 6px;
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
    color: {c["text_secondary"]};
    font-size: {base_pt}pt;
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
    border-radius: 4px;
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
    padding: 5px 9px;
    margin: 0;
    border-left: 2px solid transparent;
    border-radius: 4px;
    color: {c["text_secondary"]};
}}
QListWidget#NavList::item:hover {{ background: {c["raised"]}; color: {c["text"]}; }}
QListWidget#NavList::item:selected {{
    background: {c["selection"]};
    border-left: 2px solid {c["accent"]};
    color: {c["text"]};
}}
QListWidget#NavList[collapsed="true"]::item {{
    padding: 5px 4px;
    border-left: 2px solid transparent;
}}
QListWidget#NavList[collapsed="true"]::item:selected {{
    border-left: 2px solid {c["accent"]};
}}

QTabWidget::pane {{
    border: 1px solid {c["border"]};
    border-radius: 6px;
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
    border-radius: 6px;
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
    border-radius: 4px;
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


class ThemeManager(QObject):
    """Owns the active color scheme and applies it to the application."""

    changed = Signal()
    _instance: "ThemeManager | None" = None

    def __init__(self, settings: QSettings | None = None,
                 themes_dir: str | Path | None = None,
                 parent: QObject | None = None):
        super().__init__(parent)
        previous = ThemeManager._instance
        if previous is not None and previous is not self:
            previous._detach()
        ThemeManager._instance = self
        self._settings = settings if settings is not None else QSettings("dm32cps", "dm32cps")
        if themes_dir is None:
            config_dir = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.AppConfigLocation)
            themes_dir = Path(config_dir or str(Path.home() / ".config")) / "themes"
        self._themes_dir = Path(themes_dir)
        self._user_schemes: dict[str, Scheme] = {}
        self._user_paths: dict[str, Path] = {}
        self._load_user_schemes()

        saved_mode = str(self._settings.value("appearance/mode", "system") or "system")
        self._mode = saved_mode if saved_mode in _VALID_MODES else "system"
        saved_scheme = str(self._settings.value("appearance/scheme", "Default") or "Default")
        if saved_scheme not in {scheme.name for scheme in self.schemes()}:
            saved_scheme = "Default"
        self._scheme_name = saved_scheme
        self._app: QApplication | None = None
        self._style_hints = None
        self._system_base: str | None = self._read_system_base()
        if QGuiApplication.instance() is not None:
            try:
                hints = QGuiApplication.styleHints()
                hints.colorSchemeChanged.connect(self._on_color_scheme_changed)
                self._style_hints = hints
            except (RuntimeError, TypeError):
                self._style_hints = None
        self._colors = derive_colors(self.current_scheme(), self.effective_base())

    @classmethod
    def instance(cls) -> "ThemeManager":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def _detach(self) -> None:
        hints = self._style_hints
        self._style_hints = None
        if hints is not None:
            try:
                hints.colorSchemeChanged.disconnect(self._on_color_scheme_changed)
            except (RuntimeError, TypeError):
                pass

    @staticmethod
    def _read_system_base() -> str | None:
        if QGuiApplication.instance() is None:
            return None
        try:
            color_scheme = QGuiApplication.styleHints().colorScheme()
        except (RuntimeError, AttributeError):
            return None
        if color_scheme == Qt.ColorScheme.Light:
            return "light"
        if color_scheme == Qt.ColorScheme.Dark:
            return "dark"
        return None

    def _load_user_schemes(self) -> None:
        self._user_schemes.clear()
        self._user_paths.clear()
        if not self._themes_dir.is_dir():
            return
        for path in sorted(self._themes_dir.glob("*.json")):
            try:
                with path.open("rb") as fh:
                    data = fh.read(_MAX_SCHEME_BYTES + 1)
                scheme = parse_scheme_json(data)
            except (OSError, ValueError):
                continue
            if scheme.name in _BUILTIN_NAMES:
                continue
            self._user_schemes[scheme.name] = scheme
            self._user_paths[scheme.name] = path

    @property
    def mode(self) -> str:
        return self._mode

    @mode.setter
    def mode(self, value: str) -> None:
        self.set_mode(value)

    @property
    def scheme_name(self) -> str:
        return self._scheme_name

    @scheme_name.setter
    def scheme_name(self, value: str) -> None:
        self.set_scheme(value)

    @property
    def scheme(self) -> Scheme:
        return self.current_scheme()

    def current_scheme(self) -> Scheme:
        for scheme in self.schemes():
            if scheme.name == self._scheme_name:
                return scheme
        return BUILTIN_SCHEMES[0]

    def schemes(self) -> list[Scheme]:
        user = sorted(self._user_schemes.values(), key=lambda s: s.name.lower())
        return [*BUILTIN_SCHEMES, *user]

    def effective_base(self) -> str:
        if self._mode == "light":
            return "light"
        if self._mode == "dark":
            return "dark"
        if self._system_base in ("light", "dark"):
            return self._system_base
        base = self.current_scheme().base
        return base if base in ("light", "dark") else "dark"

    def colors(self) -> dict[str, str]:
        return dict(self._colors)

    def set_mode(self, mode: str) -> None:
        if mode not in _VALID_MODES:
            raise ValueError(f"Unknown appearance mode: {mode!r}.")
        if mode == self._mode:
            return
        self._mode = mode
        if mode == "system":
            self._system_base = self._read_system_base()
        self._settings.setValue("appearance/mode", mode)
        self._settings.sync()
        self._refresh_theme()

    def set_scheme(self, name: str) -> None:
        names = {scheme.name for scheme in self.schemes()}
        if name not in names:
            raise ValueError(f"Unknown color scheme: {name!r}.")
        if name == self._scheme_name:
            return
        self._scheme_name = name
        self._settings.setValue("appearance/scheme", name)
        self._settings.sync()
        self._refresh_theme()

    def _on_color_scheme_changed(self, color_scheme) -> None:
        if color_scheme == Qt.ColorScheme.Light or color_scheme == "light":
            new_base = "light"
        elif color_scheme == Qt.ColorScheme.Dark or color_scheme == "dark":
            new_base = "dark"
        else:
            new_base = None
        if new_base is None:
            return
        old_base = self.effective_base() if self._mode == "system" else None
        self._system_base = new_base
        if self._mode == "system" and old_base != self.effective_base():
            self._refresh_theme()

    def _refresh_theme(self) -> None:
        self._colors = derive_colors(self.current_scheme(), self.effective_base())
        if self._app is not None:
            try:
                self.apply(self._app)
            except RuntimeError:
                self._app = None
        self.changed.emit()

    def apply(self, app: QApplication) -> None:
        self._app = app
        # Re-setting the style repolishes every widget; only do it once.
        # (With a stylesheet active, app.style() is Qt's stylesheet proxy, so
        # its name cannot tell us; remember that we set Fusion instead.)
        if not app.property("dm32cps_fusion"):
            app.setStyle("Fusion")
            app.setProperty("dm32cps_fusion", True)
        base_pt = base_point_size()
        if app.property("dm32cps_base_pt") is None:
            app.setProperty("dm32cps_base_pt", base_pt)
        ui_family = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
        mono_family = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
        sheet = build_stylesheet(
            base_pt=base_pt,
            ui_family=ui_family or "Adwaita Sans",
            mono_family=mono_family or "monospace",
            colors=self._colors,
        )
        # Replacing one app stylesheet with another makes Qt repolish every
        # widget against both sheets (~1 s for the main window). Clearing
        # first and then applying is ~7x faster. Window updates are paused
        # so the brief unstyled state is never painted.
        windows = [w for w in app.topLevelWidgets() if w.isVisible() and w.updatesEnabled()]
        for w in windows:
            w.setUpdatesEnabled(False)
        try:
            app.setPalette(build_palette(self._colors))
            if app.styleSheet():
                app.setStyleSheet("")
            app.setStyleSheet(sheet)
        finally:
            for w in windows:
                w.setUpdatesEnabled(True)

    def _path_for_name(self, name: str) -> Path:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "scheme"
        digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
        return self._themes_dir / f"{slug}-{digest}.json"

    def save_user_scheme(self, scheme: Scheme) -> None:
        _validate_scheme(scheme)
        if scheme.name in _BUILTIN_NAMES:
            raise ValueError(f"'{scheme.name}' is a built-in scheme name.")
        path = self._path_for_name(scheme.name)
        try:
            self._themes_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(scheme_to_json(scheme))
        except OSError as exc:
            raise ValueError(f"Could not save scheme: {exc}") from exc
        self._user_schemes[scheme.name] = scheme
        self._user_paths[scheme.name] = path
        if self._scheme_name == scheme.name:
            self._refresh_theme()

    def delete_user_scheme(self, name: str) -> bool:
        if name not in self._user_schemes:
            return False
        path = self._user_paths.pop(name, None)
        self._user_schemes.pop(name, None)
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        if self._scheme_name == name:
            self._scheme_name = "Default"
            self._settings.setValue("appearance/scheme", "Default")
            self._settings.sync()
            self._refresh_theme()
        return True

    def import_scheme(self, path: str | Path) -> Scheme:
        try:
            with Path(path).open("rb") as fh:
                data = fh.read(_MAX_SCHEME_BYTES + 1)
        except OSError as exc:
            raise ValueError(f"Could not read scheme file: {exc}") from exc
        scheme = parse_scheme_json(data)
        self.save_user_scheme(scheme)
        return scheme

    def export_scheme(self, name: str, path: str | Path) -> None:
        scheme = next((s for s in self.schemes() if s.name == name), None)
        if scheme is None:
            raise ValueError(f"Unknown color scheme: {name!r}.")
        try:
            Path(path).write_bytes(scheme_to_json(scheme))
        except OSError as exc:
            raise ValueError(f"Could not export scheme: {exc}") from exc
