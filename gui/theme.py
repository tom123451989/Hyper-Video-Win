"""Unified Multi-Theme Parameterized Design System for Hyper Set Tools v4 (Aurora Studio).

Supports Obsidian Dark, Alabaster Light, Liquid Glass, and Neumorphism Soft-UI
using compact compiled QSS from ``ThemeTokens`` with zero CPU drop-shadow rasterization.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import sys
import threading
from typing import Dict, List, Optional, Tuple

from PySide6.QtWidgets import QFrame, QWidget


THEME_CHOICES: List[Tuple[str, str]] = [
    ("dark", "🌑 Dark Fluent"),
    ("midnight_oled", "🌌 Midnight OLED"),
    ("light", "☀️ Light Fluent"),
    ("liquid_glass", "💎 Liquid Glass"),
    ("neumorphism", "🫧 Neumorphism"),
]

ACCENT_PRESETS: List[Tuple[str, str]] = [
    ("#38BDF8", "Cyber Cyan"),
    ("#818CF8", "Prism Violet"),
    ("#34D399", "Emerald Mint"),
    ("#F59E0B", "Saffron Ember"),
    ("#FB7185", "Crimson Rose"),
]


@dataclass(frozen=True)
class ThemeTokens:
    """Design tokens driving QSS compilation, DWM window frame, and custom widgets."""

    key: str
    is_dark: bool
    window_bg: str
    canvas_bg: str
    chrome_bg: str
    surface_bg: str
    surface_hover_bg: str
    surface_alt_bg: str
    input_bg: str
    input_focus_bg: str
    dropdown_bg: str
    text_primary: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_soft_bg: str
    accent_border: str
    selection_bg: str
    selection_fg: str
    primary_btn_bg: str
    primary_btn_hover: str
    primary_btn_pressed: str
    primary_btn_border: str
    secondary_btn_bg: str
    secondary_btn_hover: str
    secondary_btn_border: str
    danger_bg: str
    danger_hover: str
    danger_border: str
    border_subtle: str
    border_card: str
    border_card_hover: str
    border_input: str
    progress_bg: str
    progress_chunk: str
    log_bg: str
    log_fg: str
    toast_bg: str
    toast_info: str
    toast_success: str
    toast_warning: str
    toast_error: str
    scroll_bg: str
    scroll_handle: str
    scroll_handle_hover: str
    card_radius: int
    welcome_radius: int
    btn_radius: int
    input_radius: int
    card_bevel_css: str
    font_family: str
    dwm_caption: int
    dwm_border: int


THEME_TOKENS: Dict[str, ThemeTokens] = {
    "dark": ThemeTokens(
        key="dark",
        is_dark=True,
        window_bg="#0E131F",
        canvas_bg="#0E131F",
        chrome_bg="#0B0F1A",
        surface_bg="#161D2E",
        surface_hover_bg="#1B2438",
        surface_alt_bg="#131A2B",
        input_bg="#0B101B",
        input_focus_bg="#0E1525",
        dropdown_bg="#161D2E",
        text_primary="#F1F5F9",
        text_secondary="#CBD5E1",
        text_muted="#94A3B8",
        accent="#38BDF8",
        accent_soft_bg="rgba(56, 189, 248, 0.14)",
        accent_border="rgba(56, 189, 248, 0.42)",
        selection_bg="#0078D4",
        selection_fg="#FFFFFF",
        primary_btn_bg="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0078D4, stop:1 #0EA5E9)",
        primary_btn_hover="#0284C7",
        primary_btn_pressed="#0369A1",
        primary_btn_border="#38BDF8",
        secondary_btn_bg="#1E293B",
        secondary_btn_hover="#293548",
        secondary_btn_border="#334155",
        danger_bg="#A80000",
        danger_hover="#C41C1C",
        danger_border="#C41C1C",
        border_subtle="#1E293B",
        border_card="#28344B",
        border_card_hover="#384968",
        border_input="#334155",
        progress_bg="#1A2234",
        progress_chunk="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0078D4, stop:1 #38BDF8)",
        log_bg="#141414",
        log_fg="#60CDFF",
        toast_bg="#161D2E",
        toast_info="#38BDF8",
        toast_success="#22C55E",
        toast_warning="#F59E0B",
        toast_error="#EF4444",
        scroll_bg="#0E131F",
        scroll_handle="#28344B",
        scroll_handle_hover="#3B4D70",
        card_radius=12,
        welcome_radius=13,
        btn_radius=8,
        input_radius=7,
        card_bevel_css="",
        font_family="'Segoe UI Variable', 'Segoe UI', sans-serif",
        dwm_caption=0x001A0F0B,
        dwm_border=0x004B3628,
    ),
    "light": ThemeTokens(
        key="light",
        is_dark=False,
        window_bg="#F3F3F3",
        canvas_bg="#F3F3F3",
        chrome_bg="#EAECEF",
        surface_bg="#FFFFFF",
        surface_hover_bg="#F8FBFF",
        surface_alt_bg="#F8F8F8",
        input_bg="#FFFFFF",
        input_focus_bg="#FFFFFF",
        dropdown_bg="#FFFFFF",
        text_primary="#14181F",
        text_secondary="#27303F",
        text_muted="#525C6E",
        accent="#0067B8",
        accent_soft_bg="#EBF3FC",
        accent_border="#9BC6EE",
        selection_bg="#C7E0F4",
        selection_fg="#000000",
        primary_btn_bg="#0067B8",
        primary_btn_hover="#1075C6",
        primary_btn_pressed="#005A9E",
        primary_btn_border="#005A9E",
        secondary_btn_bg="#FFFFFF",
        secondary_btn_hover="#F4F6FA",
        secondary_btn_border="#CFD6E2",
        danger_bg="#C41C1C",
        danger_hover="#D32F2F",
        danger_border="#A80000",
        border_subtle="#DCE1EA",
        border_card="#DCE1EA",
        border_card_hover="#0067B8",
        border_input="#CECECE",
        progress_bg="#E6E6E6",
        progress_chunk="#0067B8",
        log_bg="#FAFAFA",
        log_fg="#004E8C",
        toast_bg="#FFFFFF",
        toast_info="#0067B8",
        toast_success="#107C41",
        toast_warning="#C78500",
        toast_error="#C41C1C",
        scroll_bg="#F3F3F3",
        scroll_handle="#C0C0C0",
        scroll_handle_hover="#A0A0A0",
        card_radius=8,
        welcome_radius=12,
        btn_radius=6,
        input_radius=6,
        card_bevel_css="",
        font_family="'Segoe UI Variable Text', 'Segoe UI', sans-serif",
        dwm_caption=0x00EFECE8,
        dwm_border=0x00EADCD2,
    ),
    "liquid_glass": ThemeTokens(
        key="liquid_glass",
        is_dark=True,
        window_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #061022, stop:0.42 #0D1E3B, stop:0.78 #0A2542, stop:1 #061326)",
        canvas_bg="transparent",
        chrome_bg="rgba(12, 24, 48, 210)",
        surface_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(255, 255, 255, 42), stop:0.35 rgba(185, 225, 255, 22), stop:1 rgba(110, 185, 255, 16))",
        surface_hover_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(255, 255, 255, 58), stop:0.4 rgba(190, 232, 255, 32), stop:1 rgba(110, 195, 255, 24))",
        surface_alt_bg="rgba(10, 24, 48, 155)",
        input_bg="rgba(8, 20, 42, 175)",
        input_focus_bg="rgba(10, 28, 56, 210)",
        dropdown_bg="#0D1E3B",
        text_primary="#F2F7FF",
        text_secondary="#DCEBFF",
        text_muted="#A6C4EA",
        accent="#3CEFFF",
        accent_soft_bg="rgba(62, 222, 255, 58)",
        accent_border="rgba(130, 235, 255, 165)",
        selection_bg="rgba(56, 210, 255, 190)",
        selection_fg="#031122",
        primary_btn_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(48, 224, 255, 228), stop:0.55 rgba(12, 165, 255, 232), stop:1 rgba(38, 102, 255, 238))",
        primary_btn_hover="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(95, 238, 255, 245), stop:1 rgba(58, 132, 255, 245))",
        primary_btn_pressed="#0EA5E9",
        primary_btn_border="rgba(160, 240, 255, 210)",
        secondary_btn_bg="rgba(255, 255, 255, 28)",
        secondary_btn_hover="rgba(255, 255, 255, 50)",
        secondary_btn_border="rgba(160, 215, 255, 95)",
        danger_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(255, 85, 110, 210), stop:1 rgba(195, 30, 62, 220))",
        danger_hover="#E11D48",
        danger_border="rgba(255, 195, 205, 175)",
        border_subtle="rgba(120, 200, 255, 85)",
        border_card="rgba(255, 255, 255, 110)",
        border_card_hover="#96F2FF",
        border_input="rgba(135, 210, 255, 80)",
        progress_bg="rgba(8, 20, 42, 165)",
        progress_chunk="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3CEFFF, stop:1 #2B7BFF)",
        log_bg="rgba(6, 16, 34, 180)",
        log_fg="#9EEFFF",
        toast_bg="rgba(10, 26, 54, 232)",
        toast_info="#3CEFFF",
        toast_success="#34D399",
        toast_warning="#FBBF24",
        toast_error="#FB7185",
        scroll_bg="rgba(255, 255, 255, 10)",
        scroll_handle="rgba(175, 230, 255, 95)",
        scroll_handle_hover="rgba(175, 230, 255, 155)",
        card_radius=14,
        welcome_radius=18,
        btn_radius=10,
        input_radius=9,
        card_bevel_css="border-top: 1.5px solid rgba(255, 255, 255, 175); border-left: 1px solid rgba(255, 255, 255, 120);",
        font_family="'Segoe UI Variable Text', 'SF Pro Text', 'Segoe UI', sans-serif",
        dwm_caption=0x0030180C,
        dwm_border=0x00885A34,
    ),
    "neumorphism": ThemeTokens(
        key="neumorphism",
        is_dark=False,
        window_bg="#E3E8F0",
        canvas_bg="#E3E8F0",
        chrome_bg="#DFE5EE",
        surface_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ECEFF5, stop:1 #DCE2EC)",
        surface_hover_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F3F6FB, stop:1 #E0E7F2)",
        surface_alt_bg="#DFE5EE",
        input_bg="#DCE3EE",
        input_focus_bg="#EAEEF6",
        dropdown_bg="#E8EDF4",
        text_primary="#1D2636",
        text_secondary="#39465B",
        text_muted="#526078",
        accent="#4D74F9",
        accent_soft_bg="#DCE6FB",
        accent_border="#8DA7E8",
        selection_bg="#4D74F9",
        selection_fg="#FFFFFF",
        primary_btn_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6E93FF, stop:1 #4169EE)",
        primary_btn_hover="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7DA0FF, stop:1 #4E76F5)",
        primary_btn_pressed="#3A60DB",
        primary_btn_border="#2D50C8",
        secondary_btn_bg="#E7ECF3",
        secondary_btn_hover="#F2F5FA",
        secondary_btn_border="#C0CAD8",
        danger_bg="qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FF6B7E, stop:1 #D9384F)",
        danger_hover="#E2465C",
        danger_border="#A82336",
        border_subtle="#C4CEDB",
        border_card="#B6C1D1",
        border_card_hover="#8DA7E8",
        border_input="#BCC6D6",
        progress_bg="#D4DCE8",
        progress_chunk="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6E93FF, stop:1 #3F68ED)",
        log_bg="#DCE3EE",
        log_fg="#1F449C",
        toast_bg="#ECEFF5",
        toast_info="#4D74F9",
        toast_success="#16A34A",
        toast_warning="#D97706",
        toast_error="#DC2626",
        scroll_bg="#DAE1EC",
        scroll_handle="#B4C0D2",
        scroll_handle_hover="#96A6BD",
        card_radius=14,
        welcome_radius=18,
        btn_radius=11,
        input_radius=9,
        card_bevel_css="border-top: 2px solid #FFFFFF; border-left: 2px solid #FFFFFF; border-right: 2px solid #C1CBD9; border-bottom: 2px solid #B6C1D1;",
        font_family="'Segoe UI Variable Text', 'SF Pro Text', 'Segoe UI', sans-serif",
        dwm_caption=0x00ECE2DC,
        dwm_border=0x00DBCEC4,
    ),
    "midnight_oled": ThemeTokens(
        key="midnight_oled",
        is_dark=True,
        window_bg="#05070C",
        canvas_bg="#05070C",
        chrome_bg="#030408",
        surface_bg="#0B101C",
        surface_hover_bg="#111829",
        surface_alt_bg="#080C16",
        input_bg="#03050A",
        input_focus_bg="#080D1A",
        dropdown_bg="#0B101C",
        text_primary="#F8FAFC",
        text_secondary="#CBD5E1",
        text_muted="#8A99B3",
        accent="#38BDF8",
        accent_soft_bg="rgba(56, 189, 248, 0.16)",
        accent_border="rgba(56, 189, 248, 0.48)",
        selection_bg="#0284C7",
        selection_fg="#FFFFFF",
        primary_btn_bg="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #6366F1)",
        primary_btn_hover="#38BDF8",
        primary_btn_pressed="#0369A1",
        primary_btn_border="#38BDF8",
        secondary_btn_bg="#0F172A",
        secondary_btn_hover="#1A243C",
        secondary_btn_border="#22304C",
        danger_bg="#991B1B",
        danger_hover="#DC2626",
        danger_border="#DC2626",
        border_subtle="#131C2E",
        border_card="#1D2A42",
        border_card_hover="#38BDF8",
        border_input="#24324E",
        progress_bg="#0C1322",
        progress_chunk="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #38BDF8, stop:1 #818CF8)",
        log_bg="#020306",
        log_fg="#7DD3FC",
        toast_bg="#0B101C",
        toast_info="#38BDF8",
        toast_success="#22C55E",
        toast_warning="#F59E0B",
        toast_error="#EF4444",
        scroll_bg="#05070C",
        scroll_handle="#1D2A42",
        scroll_handle_hover="#33476D",
        card_radius=13,
        welcome_radius=14,
        btn_radius=8,
        input_radius=7,
        card_bevel_css="border-top: 1px solid rgba(255, 255, 255, 0.08);",
        font_family="'Segoe UI Variable', 'Segoe UI', sans-serif",
        dwm_caption=0x00080403,
        dwm_border=0x002E1C13,
    ),
}

_COMPILED_QSS_CACHE: Dict[Tuple[str, str], str] = {}
_ACTIVE_ACCENT_HEX: Optional[str] = None
_RUNTIME_LOCK = threading.Lock()
_MICA_ENABLED: bool = False
_REDUCED_MOTION: bool = False


def is_windows_11_22h2() -> bool:
    """Return True when running on Windows 11 22H2 (build 22621) or newer."""
    if sys.platform != "win32":
        return False
    try:
        ver = sys.getwindowsversion()
        return ver.major == 10 and ver.build >= 22621
    except Exception:
        return False


def is_mica_enabled() -> bool:
    """Return True when Windows 11 DWM Mica/Acrylic backdrop is enabled."""
    with _RUNTIME_LOCK:
        return _MICA_ENABLED


def set_mica_enabled(enabled: bool) -> bool:
    """Set thread-safe runtime flag controlling Windows 11 Mica/Acrylic backdrop."""
    global _MICA_ENABLED
    flag = bool(enabled)
    with _RUNTIME_LOCK:
        _MICA_ENABLED = flag
        return _MICA_ENABLED


def is_reduced_motion() -> bool:
    """Return True when UI animations should be suppressed (0ms durations)."""
    with _RUNTIME_LOCK:
        return _REDUCED_MOTION


def set_reduced_motion(enabled: bool) -> bool:
    """Set thread-safe runtime flag suppressing non-essential UI animations."""
    global _REDUCED_MOTION
    flag = bool(enabled)
    with _RUNTIME_LOCK:
        _REDUCED_MOTION = flag
        return _REDUCED_MOTION


def effective_anim_ms(ms: int) -> int:
    """Return ``0`` when Reduce Motion is enabled or ``ms <= 0``, else ``int(ms)``."""
    if ms <= 0 or is_reduced_motion():
        return 0
    return int(ms)


def normalize_hex_color(value: Optional[str]) -> str:
    """Validate and normalize a ``#RRGGBB`` hex color string, or return empty string."""
    import re

    raw = (value or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", raw):
        return raw.upper()
    return ""


def _hex_to_rgb_tuple(hex_color: str) -> Tuple[int, int, int]:
    clean = hex_color.lstrip("#")
    return int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16)


def set_active_accent(hex_color: Optional[str]) -> str:
    """Set global dynamic accent override (empty string resets to theme default)."""
    global _ACTIVE_ACCENT_HEX
    norm = normalize_hex_color(hex_color)
    _ACTIVE_ACCENT_HEX = norm or None
    return norm


def get_active_accent() -> str:
    """Return active dynamic accent override or empty string."""
    return _ACTIVE_ACCENT_HEX or ""


def with_accent(tokens: ThemeTokens, accent_hex: Optional[str]) -> ThemeTokens:
    """Return a copy of ``tokens`` with dynamic accent colors applied cleanly."""
    norm = normalize_hex_color(accent_hex)
    if not norm or norm == tokens.accent.upper():
        return tokens
    from dataclasses import replace

    r, g, b = _hex_to_rgb_tuple(norm)
    r2 = max(0, min(255, int(r * 0.78)))
    g2 = max(0, min(255, int(g * 0.78)))
    b2 = max(0, min(255, int(b * 0.78)))
    darker = f"#{r2:02X}{g2:02X}{b2:02X}"
    soft_alpha = 0.16 if tokens.is_dark else 0.12
    return replace(
        tokens,
        accent=norm,
        accent_soft_bg=f"rgba({r}, {g}, {b}, {soft_alpha:.2f})",
        accent_border=f"rgba({r}, {g}, {b}, 0.55)",
        primary_btn_bg=f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {darker}, stop:1 {norm})",
        primary_btn_hover=norm,
        primary_btn_pressed=darker,
        primary_btn_border=norm,
        border_card_hover=norm,
        progress_chunk=f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {darker}, stop:1 {norm})",
        toast_info=norm,
    )


def normalize_theme_key(theme_name: str) -> str:
    """Resolve theme aliases to one of the five canonical theme keys."""
    key = (theme_name or "dark").lower().strip()
    if key in ("midnight_oled", "oled", "midnight", "hypernova"):
        return "midnight_oled"
    if key == "light":
        return "light"
    if key in ("liquid_glass", "glass", "liquid"):
        return "liquid_glass"
    if key in ("neumorphism", "neumorphic", "soft"):
        return "neumorphism"
    return "dark"


def get_theme_tokens(theme_name: str, accent_hex: Optional[str] = None) -> ThemeTokens:
    """Return the immutable ``ThemeTokens`` instance for ``theme_name`` (with optional accent)."""
    base = THEME_TOKENS[normalize_theme_key(theme_name)]
    eff_accent = accent_hex if accent_hex is not None else _ACTIVE_ACCENT_HEX
    return with_accent(base, eff_accent)


def is_dark_theme(theme_name: str) -> bool:
    """Return True when theme uses a dark / nocturnal canvas."""
    return get_theme_tokens(theme_name).is_dark


def _compile_qss(t: ThemeTokens) -> str:
    """Compile a compact, parameterized Aurora Studio + v3-compatible QSS stylesheet."""
    card_hover_bw = "2px" if t.key == "neumorphism" else "1px"
    return f"""
QMainWindow, QDialog {{
    background: {t.window_bg};
    color: {t.text_primary};
    font-family: {t.font_family};
    font-size: 13px;
}}
QWidget {{
    background-color: {t.canvas_bg};
    color: {t.text_primary};
    font-family: {t.font_family};
    font-size: 13px;
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_fg};
}}
QLabel {{
    background-color: transparent;
}}
QScrollArea, QScrollArea > QWidget > QWidget, QSplitter, QStackedWidget,
#WelcomeScroll, #WelcomeScrollHost, #SheetTabsScroll, #SheetTabsHost, #Mc6ScopedContainer {{
    background: transparent;
    border: none;
}}

/* v4 Aurora Studio Chrome */
#StudioTopBar {{
    background-color: {t.chrome_bg};
    border-bottom: 1px solid {t.border_subtle};
}}
QPushButton#StudioTabBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    color: {t.text_muted};
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#StudioTabBtn:hover {{
    background-color: {t.surface_bg};
    color: {t.text_primary};
    border-color: {t.border_card};
}}
QPushButton#StudioTabBtn:checked, QPushButton#StudioTabBtn[active="true"] {{
    background-color: {t.accent_soft_bg};
    border: 1px solid {t.accent_border};
    color: {t.accent};
    font-weight: 700;
}}
#StudioAppDock {{
    background-color: {t.chrome_bg};
    border-right: 1px solid {t.border_subtle};
}}
QPushButton#StudioDockBtn {{
    text-align: left;
    padding: 7px 10px;
    border: 1px solid transparent;
    border-radius: 8px;
    background-color: transparent;
    color: {t.text_secondary};
    font-size: 12px;
    font-weight: 600;
    margin: 1px 6px;
}}
QPushButton#StudioDockBtn:hover {{
    background-color: {t.surface_bg};
    border-color: {t.border_card};
    color: {t.text_primary};
}}
QPushButton#StudioDockBtn:checked, QPushButton#StudioDockBtn[active="true"] {{
    background-color: {t.accent_soft_bg};
    border: 1px solid {t.accent_border};
    border-left: 3px solid {t.accent};
    color: {t.accent};
}}
#StudioAppDock[collapsed="true"] QPushButton#StudioDockBtn {{
    text-align: center;
    padding: 7px 2px;
    margin: 1px 4px;
}}
#StudioStatusBar {{
    background-color: {t.chrome_bg};
    border-top: 1px solid {t.border_subtle};
    color: {t.text_muted};
    font-size: 11px;
}}
QFrame#ToastCard {{
    background: {t.toast_bg};
    border: 1px solid {t.border_card};
    border-left: 4px solid {t.toast_info};
    border-radius: {t.card_radius}px;
    padding: 10px 12px;
}}
QFrame#ToastCard[level="success"] {{ border-left: 4px solid {t.toast_success}; }}
QFrame#ToastCard[level="warning"] {{ border-left: 4px solid {t.toast_warning}; }}
QFrame#ToastCard[level="error"] {{ border-left: 4px solid {t.toast_error}; }}
QFrame#ActivityDrawer {{
    background-color: {t.chrome_bg};
    border-left: 1px solid {t.border_card};
}}
QFrame#DropZoneCard {{
    background: {t.surface_alt_bg};
    border: 1.5px dashed {t.border_card};
    border-radius: {t.card_radius}px;
    padding: 14px;
}}
QFrame#DropZoneCard:hover, QFrame#DropZoneCard[dragOver="true"] {{
    border-color: {t.accent};
    background: {t.accent_soft_bg};
}}
QPushButton#CategoryPill {{
    background-color: {t.secondary_btn_bg};
    border: 1px solid {t.secondary_btn_border};
    border-radius: 13px;
    color: {t.text_secondary};
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#CategoryPill:hover {{
    border-color: {t.accent};
    color: {t.text_primary};
}}
QPushButton#CategoryPill:checked, QPushButton#CategoryPill[active="true"] {{
    background-color: {t.accent_soft_bg};
    border-color: {t.accent};
    color: {t.accent};
    font-weight: 700;
}}

/* v3 Shell & Shared Selectors */
#Sidebar {{
    background-color: {t.chrome_bg};
    border-right: 1px solid {t.border_subtle};
}}
#SidebarTitle {{
    font-size: 16px;
    font-weight: 700;
    color: {t.text_primary};
    background: transparent;
}}
#SidebarSub {{
    font-size: 11px;
    color: {t.text_muted};
    padding-left: 12px;
    padding-bottom: 8px;
    background: transparent;
}}
QPushButton#NavBtn {{
    text-align: left;
    padding: 8px 14px;
    border: 1px solid transparent;
    border-radius: {t.btn_radius}px;
    background-color: transparent;
    color: {t.text_secondary};
    font-size: 13px;
    font-weight: 500;
    margin: 2px 8px;
}}
QPushButton#NavBtn:hover {{
    background-color: {t.surface_bg};
    border-color: {t.border_card};
    color: {t.text_primary};
}}
QPushButton#NavBtn:checked, QPushButton#NavBtn[active="true"] {{
    background-color: {t.surface_bg};
    color: {t.accent};
    border: 1px solid {t.border_card};
    border-left: 3px solid {t.accent};
    font-weight: 600;
}}
QPushButton#ThemeToggleBtn, QPushButton#HomeSwitchBtn {{
    text-align: left;
    background-color: {t.surface_bg};
    border: 1px solid {t.secondary_btn_border};
    border-radius: {t.btn_radius}px;
    color: {t.accent};
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
    margin: 4px 10px;
}}
QPushButton#ThemeToggleBtn {{ color: {t.text_secondary}; }}
QPushButton#ThemeToggleBtn:hover, QPushButton#HomeSwitchBtn:hover {{
    background-color: {t.surface_hover_bg};
    border-color: {t.accent};
    color: {t.text_primary};
}}
QFrame#TopHeaderBar {{
    background-color: {t.chrome_bg};
    border-bottom: 1px solid {t.border_subtle};
}}
QLabel#HeaderAppTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {t.text_primary};
    background: transparent;
    border: none;
}}
QLabel#HeaderSubtitle {{
    font-size: 12px;
    color: {t.text_muted};
    background: transparent;
    border: none;
}}
QPushButton#RailToggleBtn, QPushButton#HeaderPillBtn {{
    background-color: {t.secondary_btn_bg};
    border: 1px solid {t.secondary_btn_border};
    border-radius: 6px;
    color: {t.text_primary};
    font-size: 12px;
    font-weight: 600;
    padding: 6px 12px;
}}
QPushButton#RailToggleBtn {{ padding: 4px; font-size: 15px; }}
QPushButton#RailToggleBtn:hover, QPushButton#HeaderPillBtn:hover {{
    background-color: {t.secondary_btn_hover};
    border-color: {t.accent};
}}
QLabel#WorkerStatusPill {{
    background-color: {t.surface_alt_bg};
    border: 1px solid {t.secondary_btn_border};
    border-radius: 12px;
    color: {t.text_muted};
    font-size: 11px;
    font-weight: 600;
    padding: 4px 10px;
}}
QLabel#WorkerStatusPill[busy="true"] {{
    background-color: {t.accent_soft_bg};
    border-color: {t.accent};
    color: {t.accent};
}}
QFrame#Sidebar[collapsed="true"] QPushButton#NavBtn {{
    text-align: center;
    padding: 8px 4px;
    margin: 2px 6px;
    font-size: 15px;
}}
QFrame#Sidebar[collapsed="true"] QPushButton#HomeSwitchBtn,
QFrame#Sidebar[collapsed="true"] QPushButton#ThemeToggleBtn {{
    text-align: center;
    padding: 8px 4px;
    margin: 4px 6px;
    font-size: 14px;
}}

/* Cards, Chips & Labels */
QFrame#Card {{
    background: {t.surface_bg};
    border: 1px solid {t.border_card};
    {t.card_bevel_css}
    border-radius: {t.card_radius}px;
    padding: 14px;
}}
QFrame#Card:hover {{
    border: {card_hover_bw} solid {t.border_card_hover};
}}
QFrame#WelcomeCard, QFrame#BentoHeroCard {{
    background: {t.surface_bg};
    border: 1px solid {t.border_card};
    {t.card_bevel_css}
    border-radius: {t.welcome_radius}px;
    padding: 18px;
}}
QFrame#WelcomeCard:hover, QFrame#BentoHeroCard:hover {{
    background: {t.surface_hover_bg};
    border: {card_hover_bw} solid {t.accent};
}}
QLabel#CardTitle, QLabel#WelcomeCardTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {t.text_primary};
    background: transparent;
}}
QLabel#WelcomeCardTitle {{ font-size: 17px; }}
QLabel#CardSub, QLabel#HistoryJobMeta, QLabel#GaugeSub {{
    font-size: 12px;
    color: {t.text_muted};
    background: transparent;
}}
QLabel#WelcomeHeroTitle {{
    font-size: 26px;
    font-weight: 800;
    color: {t.text_primary};
    background: transparent;
}}
QLabel#WelcomeHeroSub {{
    font-size: 13px;
    color: {t.text_muted};
    background: transparent;
}}
QLabel#WelcomeVersionBadge {{
    background: {t.accent_soft_bg};
    color: {t.accent};
    border: 1px solid {t.accent_border};
    border-radius: 10px;
    padding: 3px 12px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#WelcomeCardTag {{
    font-size: 11px;
    font-weight: 700;
    color: {t.accent};
    background: transparent;
}}
QLabel#WelcomeCardDesc {{
    font-size: 13px;
    color: {t.text_secondary};
    background: transparent;
}}
QFrame#NestedOptionsFrame, QFrame#TelemetryChip {{
    background-color: {t.surface_alt_bg};
    border: 1px solid {t.border_card};
    border-radius: 8px;
    padding: 8px 10px;
}}
QLabel#ChipTitle, QLabel#GaugeTitle {{
    font-size: 10px;
    color: {t.text_muted};
    font-weight: 700;
    background: transparent;
}}
QLabel#ChipValue, QLabel#ActiveJobTitle, QLabel#HistoryJobTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {t.text_primary};
    background: transparent;
}}
QLabel#GaugeValue {{
    font-size: 22px;
    font-weight: 700;
    color: {t.text_primary};
    background: transparent;
}}
QLabel#ActiveRoundInfo {{
    color: {t.accent};
    font-weight: 600;
    font-size: 13px;
    background: transparent;
}}
QLabel#EffectiveMultiplierBanner {{
    background: {t.accent_soft_bg};
    border: 1px solid {t.accent_border};
    border-radius: 8px;
    color: {t.accent};
    padding: 8px 12px;
    font-weight: 600;
}}
QLabel#ForecastBox {{
    background-color: {t.surface_alt_bg};
    border: 1px solid {t.border_card};
    border-radius: 8px;
    color: {t.text_secondary};
    padding: 8px 12px;
    font-size: 12px;
}}

/* Buttons */
QPushButton, QPushButton#SecondaryBtn {{
    background: {t.secondary_btn_bg};
    border: 1px solid {t.secondary_btn_border};
    border-radius: {t.btn_radius}px;
    color: {t.text_primary};
    padding: 7px 15px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton:hover, QPushButton#SecondaryBtn:hover {{
    background: {t.secondary_btn_hover};
    border-color: {t.accent};
}}
QPushButton:pressed {{ background: {t.surface_alt_bg}; }}
QPushButton:disabled {{
    background-color: {t.surface_alt_bg};
    border-color: {t.border_subtle};
    color: {t.text_muted};
}}
QPushButton#PrimaryBtn {{
    background: {t.primary_btn_bg};
    border: 1px solid {t.primary_btn_border};
    border-radius: {t.btn_radius}px;
    color: #FFFFFF;
    font-weight: 700;
}}
QPushButton#PrimaryBtn:hover {{ background: {t.primary_btn_hover}; }}
QPushButton#PrimaryBtn:pressed {{ background: {t.primary_btn_pressed}; }}
QPushButton#DangerBtn, QPushButton#dangerBtn {{
    background: {t.danger_bg};
    border: 1px solid {t.danger_border};
    border-radius: {t.btn_radius}px;
    color: #FFFFFF;
    font-weight: 700;
}}
QPushButton#DangerBtn:hover, QPushButton#dangerBtn:hover {{ background: {t.danger_hover}; }}
QPushButton#TableActionBtn {{
    background-color: {t.secondary_btn_bg};
    border: 1px solid {t.secondary_btn_border};
    border-radius: 5px;
    color: {t.text_primary};
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#TableActionBtn:hover {{ border-color: {t.accent}; }}
QPushButton#TableActionBtnPrimary {{
    background: {t.primary_btn_bg};
    border: 1px solid {t.primary_btn_border};
    border-radius: 5px;
    color: #FFFFFF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#TableActionBtnDanger {{
    background: {t.danger_bg};
    border: 1px solid {t.danger_border};
    border-radius: 5px;
    color: #FFFFFF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}}

/* Inputs, Sliders & Progress */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit {{
    background-color: {t.input_bg};
    border: 1px solid {t.border_input};
    border-radius: {t.input_radius}px;
    color: {t.text_primary};
    padding: 6px 10px;
    font-size: 13px;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1.5px solid {t.accent};
    background-color: {t.input_focus_bg};
}}
QComboBox::drop-down {{ border: none; padding-right: 8px; }}
QComboBox QAbstractItemView {{
    background-color: {t.dropdown_bg};
    border: 1px solid {t.border_card};
    border-radius: 8px;
    selection-background-color: {t.selection_bg};
    selection-color: {t.selection_fg};
    color: {t.text_primary};
    padding: 4px;
}}
QSlider::groove:horizontal {{ height: 4px; background: {t.border_card}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.progress_chunk}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {t.accent};
    border: 2px solid #FFFFFF;
    width: 14px;
    margin-top: -6px;
    margin-bottom: -6px;
    border-radius: 8px;
}}
QProgressBar {{
    background-color: {t.progress_bg};
    border: 1px solid {t.border_card};
    border-radius: 6px;
    text-align: center;
    color: {t.text_primary};
    font-weight: 600;
    height: 14px;
}}
QProgressBar::chunk {{ background: {t.progress_chunk}; border-radius: 5px; }}

/* Tables, Scrollbars, Checkboxes, Log & Tabs */
QTableWidget, QTableView {{
    background-color: {t.surface_alt_bg};
    border: 1px solid {t.border_card};
    border-radius: 8px;
    gridline-color: {t.border_subtle};
    color: {t.text_primary};
    selection-background-color: {t.accent_soft_bg};
    selection-color: {t.text_primary};
}}
QHeaderView::section {{
    background-color: {t.chrome_bg};
    color: {t.text_muted};
    padding: 6px;
    border: none;
    border-bottom: 1px solid {t.border_card};
    font-weight: 700;
}}
QScrollBar:vertical {{ border: none; background: {t.scroll_bg}; width: 8px; margin: 0px; }}
QScrollBar::handle:vertical {{ background: {t.scroll_handle}; min-height: 20px; border-radius: 4px; }}
QScrollBar::handle:vertical:hover {{ background: {t.scroll_handle_hover}; }}
QScrollBar:horizontal {{ border: none; background: {t.scroll_bg}; height: 8px; margin: 0px; }}
QScrollBar::handle:horizontal {{ background: {t.scroll_handle}; min-width: 20px; border-radius: 4px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ height: 0px; width: 0px; }}
QCheckBox {{ spacing: 8px; font-size: 13px; color: {t.text_primary}; background: transparent; }}
QCheckBox::indicator {{
    width: 17px; height: 17px;
    border: 1px solid {t.border_input};
    border-radius: 4px;
    background-color: {t.input_bg};
}}
QCheckBox::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked {{ background-color: {t.accent}; border-color: {t.accent}; }}
QPlainTextEdit#LogView {{
    background-color: {t.log_bg};
    border: 1px solid {t.border_card};
    border-radius: 8px;
    color: {t.log_fg};
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 11px;
    padding: 8px;
}}
QTabWidget::pane {{
    border: 1px solid {t.border_card};
    border-radius: 8px;
    background-color: {t.surface_alt_bg};
    top: -1px;
}}
QTabBar::tab {{
    background-color: {t.chrome_bg};
    border: 1px solid {t.border_card};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 4px;
    color: {t.text_muted};
    font-weight: 600;
}}
QTabBar::tab:selected {{
    background-color: {t.surface_alt_bg};
    color: {t.accent};
    border-bottom: 2px solid {t.accent};
}}
QPushButton#WindowCtrlBtn, QPushButton#WindowCloseBtn {{
    background: transparent;
    border: none;
    border-radius: 6px;
    color: {t.text_secondary};
    padding: 0px;
}}
QPushButton#WindowCtrlBtn:hover {{ background: {t.surface_hover_bg}; color: {t.text_primary}; }}
QPushButton#WindowCloseBtn:hover {{ background: {t.danger_bg}; color: #FFFFFF; }}
QPushButton#AccentSwatchBtn {{ border-radius: 7px; border: 1.5px solid {t.border_card}; padding: 0px; }}
QPushButton#AccentSwatchBtn[active="true"] {{ border: 2px solid {t.text_primary}; }}
QTextBrowser {{ background: {t.surface_alt_bg}; border: none; color: {t.text_primary}; padding: 10px; }}
""".strip()


def _qss_disk_cache_path(cache_key: Tuple[str, str]) -> str:
    import hashlib
    import os
    import tempfile

    raw = f"v6|{cache_key[0]}|{cache_key[1]}".encode("utf-8")
    digest = hashlib.sha1(raw).hexdigest()[:16]
    d = os.path.join(tempfile.gettempdir(), "HyperSetTools_QSS_v6")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"theme_{digest}.qss")


def get_theme_stylesheet(theme_name: str, accent_hex: Optional[str] = None) -> str:
    """Return compiled compact QSS stylesheet for all 5 themes with dynamic accent + disk cache."""
    key = normalize_theme_key(theme_name)
    eff_accent = normalize_hex_color(accent_hex if accent_hex is not None else _ACTIVE_ACCENT_HEX)
    cache_key = (key, eff_accent)
    cached = _COMPILED_QSS_CACHE.get(cache_key)
    if cached is not None:
        return cached
    cache_path = ""
    try:
        import os

        cache_path = _qss_disk_cache_path(cache_key)
        if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 1000:
            disk_qss = open(cache_path, "r", encoding="utf-8").read()
            if "#BentoHeroCard" in disk_qss and "#StudioTopBar" in disk_qss:
                _COMPILED_QSS_CACHE[cache_key] = disk_qss
                return disk_qss
    except Exception:
        cache_path = ""
    raw_qss = _compile_qss(with_accent(THEME_TOKENS[key], eff_accent))
    # Compact QSS whitespace cleanly for faster startup parsing & <18KB budget
    compiled = "\n".join(line.strip() for line in raw_qss.splitlines() if line.strip())
    _COMPILED_QSS_CACHE[cache_key] = compiled
    if cache_path:
        try:
            with open(cache_path, "w", encoding="utf-8") as fh:
                fh.write(compiled)
        except Exception:
            pass
    return compiled


def compile_app_qss(theme_name: str, accent_hex: Optional[str] = None) -> str:
    """Compile and return the compact (<18KB) application QSS stylesheet."""
    return get_theme_stylesheet(theme_name, accent_hex)


def apply_dwm_window_frame(
    root: QWidget,
    theme_name: Optional[str] = None,
    mica_enabled: Optional[bool] = None,
) -> None:
    """Apply Windows 11 DWM frame attributes and optional Mica/Acrylic backdrop safely."""
    if sys.platform != "win32":
        return
    if (os.environ.get("QT_QPA_PLATFORM") or "").strip().lower() == "offscreen":
        return
    if root is None or not root.isWindow() or not root.isVisible():
        return
    try:
        import ctypes

        hwnd = int(root.winId())
        if not hwnd:
            return
        dwmapi = ctypes.windll.dwmapi
        eff_theme = theme_name or getattr(root, "current_theme", "dark") or "dark"
        tokens = get_theme_tokens(eff_theme)
        dark_val = ctypes.c_int(1 if tokens.is_dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33 -> DWMWCP_ROUND (2)
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
        # COLORREF format is 0x00BBGGRR
        caption_col = ctypes.c_uint32(tokens.dwm_caption)
        border_col = ctypes.c_uint32(tokens.dwm_border)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_col), ctypes.sizeof(caption_col))
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_col), ctypes.sizeof(border_col))

        # DWMWA_SYSTEMBACKDROP_TYPE = 38 (Win11 22H2+): 2=Mica, 3=Acrylic, 0=Auto
        if is_windows_11_22h2():
            use_mica = is_mica_enabled() if mica_enabled is None else bool(mica_enabled)
            if not use_mica:
                backdrop_val = 0
            elif tokens.key == "liquid_glass":
                backdrop_val = 3
            else:
                backdrop_val = 2
            backdrop = ctypes.c_int(backdrop_val)
            dwmapi.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(backdrop), ctypes.sizeof(backdrop))
    except Exception:
        pass


def _apply_windows_dwm_frame(root: QWidget, theme_name: str) -> None:
    """Backward-compatible wrapper around ``apply_dwm_window_frame``."""
    apply_dwm_window_frame(root, theme_name)


def apply_theme_effects(root: QWidget, theme_name: str) -> None:
    """Sync Windows DWM frame attributes and ensure zero CPU QGraphicsDropShadowEffect allocations."""
    apply_dwm_window_frame(root, theme_name)
    for frame in root.findChildren(QFrame):
        if frame.graphicsEffect() is not None:
            frame.setGraphicsEffect(None)
    if root.graphicsEffect() is not None:
        root.setGraphicsEffect(None)
