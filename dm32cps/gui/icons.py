"""Inline SVG icon set for the DM32-CPS desktop UI.

Icons are rendered from a small, consistent 24x24 stroke family and tinted at
runtime so normal, selected and disabled states share one visual language.
"""

from __future__ import annotations

import re
import weakref
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .theme import ThemeManager

_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")

# Lucide-style 24x24 stroke paths (rounded caps/joins, 1.8 stroke width).
_PATHS: dict[str, str] = {
    "overview": (
        '<rect x="3" y="3" width="7" height="7" rx="1.5"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1.5"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1.5"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1.5"/>'
    ),
    "channels": (
        '<path d="M4 21v-7"/><path d="M4 10V3"/><path d="M12 21v-9"/>'
        '<path d="M12 8V3"/><path d="M20 21v-5"/><path d="M20 12V3"/>'
        '<path d="M2 14h4"/><path d="M10 8h4"/><path d="M18 16h4"/>'
    ),
    "zones": (
        '<path d="m12 2 9 5-9 5-9-5 9-5Z"/>'
        '<path d="m3 12 9 5 9-5"/>'
        '<path d="m3 17 9 5 9-5"/>'
    ),
    "scans": (
        '<path d="M3 7V5a2 2 0 0 1 2-2h2"/>'
        '<path d="M17 3h2a2 2 0 0 1 2 2v2"/>'
        '<path d="M21 17v2a2 2 0 0 1-2 2h-2"/>'
        '<path d="M7 21H5a2 2 0 0 1-2-2v-2"/>'
        '<path d="M7 12h10"/>'
    ),
    "talkgroups": (
        '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/>'
        '<circle cx="9" cy="7" r="4"/>'
        '<path d="M22 21v-2a4 4 0 0 0-3-3.87"/>'
        '<path d="M16 3.13a4 4 0 0 1 0 7.75"/>'
    ),
    "rxgroups": (
        '<path d="M22 12h-6l-2 3h-4l-2-3H2"/>'
        '<path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11Z"/>'
    ),
    "radioids": (
        '<rect x="2" y="5" width="20" height="14" rx="2"/>'
        '<circle cx="8" cy="12" r="2"/>'
        '<path d="M14 10h4"/><path d="M14 14h4"/>'
    ),
    "encryption": (
        '<rect x="4" y="11" width="16" height="10" rx="2"/>'
        '<path d="M8 11V7a4 4 0 0 1 8 0v4"/>'
        '<path d="M12 15v2"/>'
    ),
    "settings": (
        '<path d="M4 21v-7"/><path d="M4 10V3"/><path d="M12 21v-9"/>'
        '<path d="M12 8V3"/><path d="M20 21v-5"/><path d="M20 12V3"/>'
        '<path d="M2 14h4"/><path d="M10 8h4"/><path d="M18 16h4"/>'
    ),
    "keyfunctions": (
        '<rect x="2" y="5" width="20" height="14" rx="2"/>'
        '<path d="M6 9h.01"/><path d="M10 9h.01"/><path d="M14 9h.01"/><path d="M18 9h.01"/>'
        '<path d="M6 13h.01"/><path d="M18 13h.01"/><path d="M9 15h6"/>'
    ),
    "seriallog": (
        '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>'
    ),
    "open": (
        '<path d="M2 6a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2v1"/>'
        '<path d="M2 9h18a2 2 0 0 1 1.84 2.75l-2.3 6A2 2 0 0 1 17.69 19H4a2 2 0 0 1-2-2Z"/>'
    ),
    "save": (
        '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z"/>'
        '<path d="M17 21v-8H7v8"/><path d="M7 3v5h8"/>'
    ),
    "undo": (
        '<path d="M9 14 4 9l5-5"/>'
        '<path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>'
    ),
    "read": (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
        '<path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>'
    ),
    "write": (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
        '<path d="m17 8-5-5-5 5"/><path d="M12 3v12"/>'
    ),
    "backup": (
        '<rect x="2" y="3" width="20" height="5" rx="1"/>'
        '<path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/>'
        '<path d="M10 12h4"/>'
    ),
    "firmware": (
        '<rect x="4" y="4" width="16" height="16" rx="2"/>'
        '<rect x="9" y="9" width="6" height="6"/>'
        '<path d="M15 2v2"/><path d="M15 20v2"/>'
        '<path d="M2 15h2"/><path d="M2 9h2"/>'
        '<path d="M20 15h2"/><path d="M20 9h2"/>'
        '<path d="M9 2v2"/><path d="M9 20v2"/>'
    ),
    "restore": (
        '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>'
        '<path d="M3 3v5h5"/>'
    ),
    "validate": (
        '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/>'
        '<path d="m9 11 3 3L22 4"/>'
    ),
    "refresh": (
        '<path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/>'
        '<path d="M21 3v5h-5"/>'
    ),
    "search": (
        '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>'
    ),
    "plus": (
        '<path d="M12 5v14"/><path d="M5 12h14"/>'
    ),
    "copy": (
        '<rect x="9" y="9" width="12" height="12" rx="2"/>'
        '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'
    ),
    "trash": (
        '<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/>'
        '<path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>'
        '<path d="M10 11v6"/><path d="M14 11v6"/>'
    ),
    "edit": (
        '<path d="M12 20h9"/>'
        '<path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>'
    ),
    "chevrondown": '<path d="m6 9 6 6 6-6"/>',
    "chevronup": '<path d="m6 15 6-6 6 6"/>',
    "close": '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "panelleft": (
        '<rect x="3" y="3" width="18" height="18" rx="2"/>'
        '<path d="M9 3v18"/>'
    ),
    "panelright": (
        '<rect x="3" y="3" width="18" height="18" rx="2"/>'
        '<path d="M15 3v18"/>'
    ),
    "more": (
        '<circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/>'
        '<circle cx="19" cy="12" r="1.4"/>'
    ),
    "alert": (
        '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/>'
        '<path d="M12 9v4"/><path d="M12 17h.01"/>'
    ),
    "info": (
        '<circle cx="12" cy="12" r="10"/>'
        '<path d="M12 16v-4"/><path d="M12 8h.01"/>'
    ),
    "radio": (
        '<rect x="3" y="7" width="18" height="13" rx="2"/>'
        '<path d="m7 7 10-4"/>'
        '<circle cx="8" cy="13" r="2"/>'
        '<path d="M13 12h5"/><path d="M13 16h5"/>'
    ),
    "folder": (
        '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/>'
    ),
}


def _svg(name: str, color: str) -> bytes:
    body = _PATHS.get(name, _PATHS["info"])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    ).encode("utf-8")


def _resolve_color(role_or_hex: str) -> str:
    if _HEX_RE.fullmatch(role_or_hex):
        return role_or_hex
    colors = ThemeManager.instance().colors()
    if role_or_hex not in colors:
        raise KeyError(f"Unknown theme color role: {role_or_hex!r}")
    return colors[role_or_hex]


@lru_cache(maxsize=256)
def pixmap(name: str, color: str | None = None, size: int = 32) -> QPixmap:
    """Render an icon to a DPR-2 pixmap for crisp HiDPI display."""
    if color is None:
        color = ThemeManager.instance().colors()["text_secondary"]
    renderer = QSvgRenderer(QByteArray(_svg(name, color)))
    physical = size * 2
    pm = QPixmap(physical, physical)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, physical, physical))
    painter.end()
    pm.setDevicePixelRatio(2.0)
    return pm


@lru_cache(maxsize=256)
def icon(name: str, role: str | None = None) -> QIcon:
    """Return an icon with normal, selected and disabled variants."""
    colors = ThemeManager.instance().colors()
    role_color = _resolve_color(role) if role else None
    normal_color = role_color or colors["text_secondary"]
    selected_color = role_color or colors["text"]
    result = QIcon()
    result.addPixmap(pixmap(name, normal_color, 32), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(pixmap(name, selected_color, 32), QIcon.Mode.Selected, QIcon.State.Off)
    result.addPixmap(pixmap(name, selected_color, 32), QIcon.Mode.Active, QIcon.State.Off)
    result.addPixmap(pixmap(name, colors["disabled"], 32), QIcon.Mode.Disabled, QIcon.State.Off)
    return result


def colored_pixmap(name: str, role_or_hex: str, size: int = 16) -> QPixmap:
    """Render a single tinted pixmap (for status icons and inline labels)."""
    return pixmap(name, _resolve_color(role_or_hex), size)


# Live icon/pixmap bindings, re-applied whenever the theme changes.
_bindings: dict[int, tuple[weakref.ReferenceType, str, str | None, str, int | None]] = {}
_connected_managers: "weakref.WeakSet[ThemeManager]" = weakref.WeakSet()


def _remove_binding(key: int, ref) -> None:
    entry = _bindings.get(key)
    if entry is not None and entry[0] is ref:
        _bindings.pop(key, None)


def _on_theme_changed() -> None:
    pixmap.cache_clear()
    icon.cache_clear()
    dead: list[int] = []
    for key, (ref, name, role, kind, size) in list(_bindings.items()):
        obj = ref()
        if obj is None:
            dead.append(key)
            continue
        try:
            if kind == "icon":
                _apply_icon(obj, name, role)
            else:
                obj.setPixmap(colored_pixmap(name, role or "info", size or 16))
        except (RuntimeError, ReferenceError):
            dead.append(key)
    for key in dead:
        _bindings.pop(key, None)


def _connect_manager(manager: ThemeManager) -> None:
    try:
        if manager in _connected_managers:
            return
        manager.changed.connect(_on_theme_changed)
        _connected_managers.add(manager)
    except TypeError:
        manager.changed.connect(_on_theme_changed)


def _apply_icon(obj, name: str, role: str | None) -> None:
    result = icon(name, role)
    if hasattr(obj, "setIcon"):
        obj.setIcon(result)
    elif hasattr(obj, "setWindowIcon"):
        obj.setWindowIcon(result)
    else:
        raise TypeError(f"Object cannot hold an icon: {type(obj).__name__}")


def _register(obj, name: str, role: str | None, kind: str, size: int | None = None) -> None:
    key = id(obj)
    ref = weakref.ref(obj, lambda r, k=key: _remove_binding(k, r))
    _bindings[key] = (ref, name, role, kind, size)
    _connect_manager(ThemeManager.instance())
    if kind == "icon":
        _apply_icon(obj, name, role)
    else:
        obj.setPixmap(colored_pixmap(name, role or "info", size or 16))


def bind_icon(obj, name: str, role: str | None = None):
    """Bind an icon on a QAction/QAbstractButton/QWidget/item and re-tint it."""
    _register(obj, name, role, "icon")
    return obj


def bind_pixmap(label, name: str, role: str, size: int = 16):
    """Bind a tinted pixmap on a QLabel and re-tint it on theme changes."""
    _register(label, name, role, "pixmap", size)
    return label
