"""Pure-Python procedural SVG vector icon renderer for Hyper Set Tools v4 (Aurora Studio).

Produces crisp, device-pixel-aware QPixmap and QIcon assets from 24x24 vector SVG
paths using QtSvg.QSvgRenderer, with a clean QPainter geometric fallback when QtSvg
is unavailable.
"""

from __future__ import annotations

from typing import Dict, Tuple

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

try:
    from PySide6.QtSvg import QSvgRenderer

    _HAS_QTSVG = True
except Exception:  # pragma: no cover - optional QtSvg fallback
    QSvgRenderer = None  # type: ignore[assignment]
    _HAS_QTSVG = False


# Canonical 17 app & studio chrome SVG definitions (24x24 viewBox, stroke-based)
APP_ICON_KEYS: Dict[str, str] = {
    "welcome": (
        '<rect x="3" y="3" width="8" height="8" rx="2"/>'
        '<rect x="13" y="3" width="8" height="8" rx="2"/>'
        '<rect x="3" y="13" width="8" height="8" rx="2"/>'
        '<path d="M17 13v8M13 17h8"/>'
    ),
    "hypervideo": (
        '<rect x="2" y="4" width="20" height="16" rx="2.5"/>'
        '<path d="M7 4v16M17 4v16M2 9h5M2 15h5M17 9h5M17 15h5"/>'
        '<polygon points="10.5,9 15.5,12 10.5,15"/>'
    ),
    "mp4auto": (
        '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
        '<path d="M13 10l-3 4h4l-2 4"/>'
    ),
    "renamer": (
        '<path d="M12 20h9"/>'
        '<path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>'
    ),
    "textwriter": (
        '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/>'
        '<polyline points="14,3 14,9 20,9"/>'
        '<path d="M8 13h8M8 17h5"/>'
    ),
    "mantrajaap": (
        '<circle cx="12" cy="12" r="9"/>'
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 3v3M12 18v3M3 12h3M18 12h3"/>'
    ),
    "spreadsheet": (
        '<rect x="3" y="3" width="18" height="18" rx="2"/>'
        '<path d="M3 9h18M3 15h18M9 3v18M15 9v12"/>'
    ),
    "mc6": (
        '<path d="M18.178 8c5.096 0 5.096 8 0 8-5.095 0-7.133-8-12.739-8-4.585 0-4.585 8 0 8 5.606 0 7.644-8 12.74-8z"/>'
    ),
    "vl1": (
        '<rect x="3" y="3" width="8" height="8" rx="1.5"/>'
        '<rect x="13" y="3" width="8" height="8" rx="1.5"/>'
        '<rect x="3" y="13" width="8" height="8" rx="1.5"/>'
        '<rect x="13" y="13" width="8" height="8" rx="1.5"/>'
    ),
    "pdfviewer4": (
        '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/>'
        '<path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>'
        '<path d="M9 7h6M9 11h6"/>'
    ),
    "500i": (
        '<rect x="3" y="5" width="14" height="14" rx="2"/>'
        '<path d="M7 3h12a2 2 0 0 1 2 2v12"/>'
        '<circle cx="8" cy="10" r="1.5"/>'
        '<path d="M4 17l4-4 3 3 2-2 4 3"/>'
    ),
    "loop100": (
        '<polyline points="17,2 21,6 17,10"/>'
        '<path d="M3 11V9a3 3 0 0 1 3-3h15"/>'
        '<polyline points="7,22 3,18 7,14"/>'
        '<path d="M21 13v2a3 3 0 0 1-3 3H3"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33'
        ' 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51'
        ' 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82'
        ' 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1'
        ' 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9'
        'a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51'
        ' 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9'
        'c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>'
    ),
    "split": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<path d="M12 4v16"/>'
    ),
    "cloud": (
        '<path d="M17.5 19H9a5 5 0 0 1-.4-9.98A6 6 0 0 1 20 11a4 4 0 0 1-2.5 8z"/>'
    ),
    "bell": (
        '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>'
        '<path d="M13.73 21a2 2 0 0 1-3.46 0"/>'
    ),
    "search": (
        '<circle cx="11" cy="11" r="7"/>'
        '<path d="M21 21l-4.35-4.35"/>'
    ),
}

# Supplementary chrome & utility icons
_EXTRA_SVG_PATHS: Dict[str, str] = {
    "home": '<path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "close": '<path d="M18 6L6 18M6 6l12 12"/>',
    "pin": '<path d="M12 17v5M9 4h6l-1 6 3 3v2H7v-2l3-3z"/>',
    "focus": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/>',
    "moon": '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "folder": '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "check": '<polyline points="20,6 9,17 4,12"/>',
    "warning": '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4M12 17h.01"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "chevron_left": '<polyline points="15,18 9,12 15,6"/>',
    "chevron_right": '<polyline points="9,18 15,12 9,6"/>',
    "popout": '<path d="M14 4h6v6M10 14L20 4"/><path d="M18 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5"/>',
    "palette": '<circle cx="13.5" cy="6.5" r=".8"/><circle cx="17.5" cy="10.5" r=".8"/><circle cx="8.5" cy="7.5" r=".8"/><circle cx="6.5" cy="12.5" r=".8"/><path d="M12 2a10 10 0 1 0 0 20c1.7 0 2.5-1 2.5-2 0-.6-.2-1.1-.6-1.5-.4-.4-.6-.9-.6-1.5a2 2 0 0 1 2-2H17a5 5 0 0 0 5-5c0-4.4-4.5-8-10-8z"/>',
    "minimize": '<path d="M5 12h14"/>',
    "maximize": '<rect x="5" y="5" width="14" height="14" rx="2"/>',
    "restore": '<rect x="7" y="7" width="11" height="11" rx="1.8"/><path d="M10 7V5a1.5 1.5 0 0 1 1.5-1.5h7A1.5 1.5 0 0 1 20 5v7a1.5 1.5 0 0 1-1.5 1.5H18"/>',
    "sparkle": '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8"/><path d="M12 3a13 13 0 0 1 0 18M12 3a13 13 0 0 0 0 18"/>',
    "sliders": '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M2 14h4M10 8h4M18 16h4"/>',
    "bolt": '<polygon points="13,2 4,14 11,14 10,22 20,10 13,10"/>',
    "layout_split_v": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<path d="M3 12h18"/>'
    ),
    "layout_cockpit": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<path d="M12 4v16M12 12h9"/>'
    ),
    "layout_quad": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<path d="M12 4v16M3 12h18"/>'
    ),
    "shelf": (
        '<path d="M3 7h18v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>'
        '<path d="M3 13h5l2 3h4l2-3h5M7 3h10"/>'
    ),
    "scene": (
        '<rect x="3" y="6" width="14" height="14" rx="2"/>'
        '<path d="M7 6V4.5A1.5 1.5 0 0 1 8.5 3h11A1.5 1.5 0 0 1 21 4.5v11a1.5 1.5 0 0 1-1.5 1.5H17"/>'
        '<path d="M7 11h6M7 15h4"/>'
    ),
}

_PIXMAP_CACHE: Dict[Tuple[str, str, int, float], QPixmap] = {}
_CACHE_MAX_ENTRIES = 512


def _build_svg_document(icon_name: str, color: str) -> str:
    key = (icon_name or "welcome").lower()
    body = APP_ICON_KEYS.get(key) or _EXTRA_SVG_PATHS.get(key) or APP_ICON_KEYS["welcome"]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="1.85" '
        'stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )


def _render_fallback_pixmap(icon_name: str, color: str, pixel_size: int, dpr: float) -> QPixmap:
    """Crisp QPainter geometric fallback used if QtSvg is unavailable or fails to parse."""
    pm = QPixmap(pixel_size, pixel_size)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(max(1.4, (pixel_size / dpr) * 0.085))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)

    logical = pixel_size / dpr
    m = logical * 0.2
    w = logical - 2 * m
    key = (icon_name or "").lower()
    if key in ("hypervideo", "loop100"):
        poly = QPolygonF([
            QPointF(m + w * 0.15, m),
            QPointF(m + w * 0.9, m + w * 0.5),
            QPointF(m + w * 0.15, m + w),
        ])
        painter.drawPolygon(poly)
    elif key in ("mantrajaap", "search", "settings", "mc6"):
        painter.drawEllipse(QRectF(m, m, w, w))
    elif key == "split":
        painter.drawRoundedRect(QRectF(m, m, w, w), 2.5, 2.5)
        painter.drawLine(QPointF(logical / 2.0, m), QPointF(logical / 2.0, m + w))
    else:
        painter.drawRoundedRect(QRectF(m, m, w, w), 3.0, 3.0)
        painter.drawLine(QPointF(m + w * 0.25, logical / 2.0), QPointF(m + w * 0.75, logical / 2.0))
    painter.end()
    return pm


def _render_scaled_pixmap(icon_name: str, color: str, size: int, scale: float) -> QPixmap:
    safe_size = max(8, int(size))
    safe_scale = max(1.0, float(scale))
    cache_key = ((icon_name or "welcome").lower(), color, safe_size, safe_scale)
    cached = _PIXMAP_CACHE.get(cache_key)
    if cached is not None:
        return cached

    pixel_size = max(8, int(round(safe_size * safe_scale)))
    if _HAS_QTSVG and QSvgRenderer is not None:
        svg_bytes = QByteArray(_build_svg_document(icon_name, color).encode("utf-8"))
        renderer = QSvgRenderer(svg_bytes)
        if renderer.isValid():
            pm = QPixmap(pixel_size, pixel_size)
            pm.fill(Qt.transparent)
            pm.setDevicePixelRatio(safe_scale)
            painter = QPainter(pm)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            renderer.render(painter, QRectF(0.0, 0.0, float(safe_size), float(safe_size)))
            painter.end()
            if len(_PIXMAP_CACHE) >= _CACHE_MAX_ENTRIES:
                _PIXMAP_CACHE.clear()
            _PIXMAP_CACHE[cache_key] = pm
            return pm

    pm = _render_fallback_pixmap(icon_name, color, pixel_size, safe_scale)
    if len(_PIXMAP_CACHE) >= _CACHE_MAX_ENTRIES:
        _PIXMAP_CACHE.clear()
    _PIXMAP_CACHE[cache_key] = pm
    return pm


def render_svg_pixmap(icon_name: str, color: str = "#F1F5F9", size: int = 20) -> QPixmap:
    """Render a named SVG icon into a crisp transparent QPixmap of ``size x size`` pixels."""
    return _render_scaled_pixmap(icon_name, color, size, scale=1.0)


def get_svg_icon(icon_name: str, color: str = "#F1F5F9", size: int = 20) -> QIcon:
    """Build a HiDPI-ready QIcon containing both 1x and 2x rendered SVG pixmaps."""
    icon = QIcon()
    icon.addPixmap(_render_scaled_pixmap(icon_name, color, size, scale=1.0))
    icon.addPixmap(_render_scaled_pixmap(icon_name, color, size, scale=2.0))
    return icon


def render_duotone_pixmap(
    icon_name: str,
    primary_color: str = "#38BDF8",
    secondary_color: str = "",
    size: int = 24,
) -> QPixmap:
    """Render a duotone rounded-squircle badge around a crisp centered SVG glyph."""
    safe_size = max(12, int(size))
    bg_hex = secondary_color or primary_color
    cache_key = (f"duotone:{(icon_name or 'welcome').lower()}", f"{primary_color}|{bg_hex}", safe_size, 1.0)
    cached = _PIXMAP_CACHE.get(cache_key)
    if cached is not None:
        return cached

    pm = QPixmap(safe_size, safe_size)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    bg_col = QColor(bg_hex)
    if not bg_col.isValid():
        bg_col = QColor("#38BDF8")
    fill_col = QColor(bg_col.red(), bg_col.green(), bg_col.blue(), 42)
    border_col = QColor(bg_col.red(), bg_col.green(), bg_col.blue(), 120)

    rect = QRectF(0.75, 0.75, float(safe_size) - 1.5, float(safe_size) - 1.5)
    radius = max(4.0, safe_size * 0.28)
    painter.setBrush(fill_col)
    painter.setPen(QPen(border_col, 1.1))
    painter.drawRoundedRect(rect, radius, radius)

    glyph_size = max(8, int(round(safe_size * 0.62)))
    glyph_pm = _render_scaled_pixmap(icon_name, primary_color, glyph_size, scale=1.0)
    offset = (safe_size - glyph_size) / 2.0
    painter.drawPixmap(QPointF(offset, offset), glyph_pm)
    painter.end()

    if len(_PIXMAP_CACHE) >= _CACHE_MAX_ENTRIES:
        _PIXMAP_CACHE.clear()
    _PIXMAP_CACHE[cache_key] = pm
    return pm


def get_duotone_svg_icon(
    icon_name: str,
    primary_color: str = "#38BDF8",
    secondary_color: str = "",
    size: int = 24,
) -> QIcon:
    """Build a duotone badge QIcon for Hub tiles, Dock pins, and v6 headers."""
    icon = QIcon()
    icon.addPixmap(render_duotone_pixmap(icon_name, primary_color, secondary_color, size))
    return icon
