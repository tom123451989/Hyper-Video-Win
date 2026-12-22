"""Shared WebEngine guard and standard workspace navigation-rail builder for v3.0 workspaces.

HostedWebViewport initializes lazily (deferred QWebEngineView creation) so zero
Chromium subprocesses or small temporary helper windows spawn at app startup.
"""

from __future__ import annotations

import os
import sys
from typing import Callable, Dict, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui.components import CollapsibleNavRail, SPACING, create_theme_selector, sync_theme_selector
from gui.theme import is_dark_theme


def is_webengine_supported() -> bool:
    """Return True when PySide6.QtWebEngineWidgets can safely initialize."""
    qpa = (os.environ.get("QT_QPA_PLATFORM") or "").strip().lower()
    if qpa == "offscreen":
        return False
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
        return True
    except Exception:
        return False


class WebEngineFallbackView(QFrame):
    """Lightweight placeholder shown before first media load or under offscreen CI."""

    def __init__(self, label: str = "WebEngine Viewport Ready", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.last_url: str = ""
        self.last_js_calls: list[str] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.addStretch()
        self.lbl = QLabel(label)
        self.lbl.setAlignment(Qt.AlignCenter)
        self.lbl.setWordWrap(True)
        layout.addWidget(self.lbl)
        layout.addStretch()

    def setUrl(self, url) -> None:
        self.last_url = url.toString() if hasattr(url, "toString") else str(url)
        self.lbl.setText(f"Loaded URL: {self.last_url}")

    def run_js(self, script: str) -> None:
        self.last_js_calls.append(script)


class HostedWebViewport(QWidget):
    """Lazy wrapper around QWebEngineView avoiding startup Chromium HWND flicker."""

    def __init__(self, fallback_label: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._fallback_label = fallback_label
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.layout_box.setSpacing(0)
        self.web_view = None
        self.fallback: Optional[WebEngineFallbackView] = WebEngineFallbackView(fallback_label, parent=self)
        self.layout_box.addWidget(self.fallback)

    def _ensure_web_view(self) -> bool:
        """Instantiate QWebEngineView on first real media load only."""
        if self.web_view is not None:
            return True
        if not is_webengine_supported():
            return False
        try:
            from PySide6.QtWebEngineCore import QWebEngineSettings
            from PySide6.QtWebEngineWidgets import QWebEngineView

            view = QWebEngineView(self)
            settings = view.settings()
            settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
            settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
            if self.fallback is not None:
                self.fallback.hide()
                self.layout_box.removeWidget(self.fallback)
                self.fallback.deleteLater()
                self.fallback = None
            self.web_view = view
            self.layout_box.addWidget(view)
            return True
        except Exception:
            self.web_view = None
            return False

    def load_url(self, url_str: str) -> None:
        from PySide6.QtCore import QUrl

        if self._ensure_web_view() and self.web_view is not None:
            self.web_view.setUrl(QUrl(url_str))
        elif self.fallback is not None:
            self.fallback.setUrl(url_str)

    def run_js(self, script: str, callback: Optional[Callable] = None) -> None:
        if self.web_view is not None:
            page = self.web_view.page()
            if callback is not None:
                page.runJavaScript(script, callback)
            else:
                page.runJavaScript(script)
        elif self.fallback is not None:
            self.fallback.run_js(script)

    def clear_blank(self, message: str = "") -> None:
        if self.web_view is not None:
            safe_msg = message.replace("<", "&lt;").replace(">", "&gt;")
            self.web_view.setHtml(
                f"<html><body style='background:#0E131F;color:#94a3b8;font-family:Segoe UI,sans-serif;"
                f"display:flex;align-items:center;justify-content:center;height:95vh;margin:0;'>"
                f"<div>{safe_msg}</div></body></html>"
            )
        elif self.fallback is not None:
            self.fallback.lbl.setText(message)

    def dispose(self) -> None:
        """Explicitly tear down QWebEngineView if initialized to free Chromium resources."""
        view = self.web_view
        self.web_view = None
        if view is not None:
            try:
                view.stop()
            except Exception:
                pass
            try:
                self.layout_box.removeWidget(view)
                view.hide()
                view.setParent(None)
                view.deleteLater()
            except Exception:
                pass


def create_compat_chrome_proxies(
    parent: QWidget,
    on_home: Callable[[], None],
    on_theme_selected: Callable[[str], None],
    on_theme_toggle: Callable[[], None],
) -> Tuple[QPushButton, QComboBox, QPushButton]:
    """Create hidden lightweight proxies preserving legacy btn_home / theme attribute callers."""
    btn_home = QPushButton("🏠  Switch App / Home", parent)
    btn_home.setObjectName("HomeSwitchBtn")
    btn_home.clicked.connect(on_home)
    btn_home.hide()

    combo_theme = create_theme_selector(on_theme_selected)
    combo_theme.setParent(parent)
    combo_theme.hide()

    btn_theme_toggle = QPushButton("☀️ Light Mode", parent)
    btn_theme_toggle.setObjectName("ThemeToggleBtn")
    btn_theme_toggle.clicked.connect(on_theme_toggle)
    btn_theme_toggle.hide()
    return btn_home, combo_theme, btn_theme_toggle


def sync_compat_theme_widgets(
    combo_theme: Optional[QComboBox],
    btn_theme_toggle: Optional[QPushButton],
    theme_name: str,
) -> None:
    """Keep hidden compatibility theme widgets synchronized with active studio theme."""
    key = (theme_name or "dark").lower()
    if combo_theme is not None:
        sync_theme_selector(combo_theme, key)
    if btn_theme_toggle is not None:
        is_light = not is_dark_theme(key)
        btn_theme_toggle.setText("🌙 Dark Mode" if is_light else "☀️ Light Mode")


def build_workspace_nav_rail(
    parent: QWidget,
    title: str,
    subtitle: str,
    active_pill_label: str,
    on_home: Callable[[], None],
    on_about: Callable[[], None],
    on_theme_selected: Callable[[str], None],
    on_theme_toggle: Callable[[], None],
    extra_sidebar_note: str = "",
) -> Tuple[CollapsibleNavRail, Dict[str, QWidget]]:
    """Create standard CollapsibleNavRail matching existing Hyper Set Tools workspaces."""
    rail = CollapsibleNavRail(
        expanded_width=SPACING["rail_expanded"],
        collapsed_width=SPACING["rail_collapsed"],
        parent=parent,
    )
    s_layout = QVBoxLayout(rail)
    s_layout.setContentsMargins(SPACING["sm"], SPACING["md"], SPACING["sm"], SPACING["md"])
    s_layout.setSpacing(SPACING["xs"])

    btn_home = QPushButton("🏠  Switch App / Home")
    btn_home.setObjectName("HomeSwitchBtn")
    btn_home.setCursor(Qt.PointingHandCursor)
    btn_home.setToolTip("Return to Welcome Screen")
    btn_home.clicked.connect(on_home)
    s_layout.addWidget(btn_home)

    brand_row = QHBoxLayout()
    brand_row.setContentsMargins(12, 6, 12, 4)
    brand_row.setSpacing(10)
    icon_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "icon.png")
    if hasattr(sys, "_MEIPASS"):
        icon_path = os.path.join(sys._MEIPASS, "resources", "icon.png")
    if os.path.exists(icon_path):
        lbl_icon = QLabel()
        lbl_icon.setPixmap(QPixmap(icon_path).scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand_row.addWidget(lbl_icon)
    lbl_brand = QLabel(title)
    lbl_brand.setObjectName("SidebarTitle")
    brand_row.addWidget(lbl_brand, 1)
    s_layout.addLayout(brand_row)

    lbl_sub = QLabel(subtitle)
    lbl_sub.setObjectName("SidebarSub")
    s_layout.addWidget(lbl_sub)

    nav_btn = QPushButton(active_pill_label)
    nav_btn.setObjectName("NavBtn")
    nav_btn.setCheckable(True)
    nav_btn.setChecked(True)
    s_layout.addWidget(nav_btn)

    s_layout.addStretch()

    lbl_note = QLabel(extra_sidebar_note)
    lbl_note.setWordWrap(True)
    lbl_note.setStyleSheet("color: #38BDF8; font-size: 11px; padding: 4px 12px; font-weight: 600;")
    lbl_note.setVisible(bool(extra_sidebar_note))
    s_layout.addWidget(lbl_note)

    btn_about = QPushButton("ℹ️  About & Docs")
    btn_about.setObjectName("ThemeToggleBtn")
    btn_about.setCursor(Qt.PointingHandCursor)
    btn_about.clicked.connect(on_about)
    s_layout.addWidget(btn_about)

    combo_theme = create_theme_selector(on_theme_selected)
    s_layout.addWidget(combo_theme)

    btn_theme_toggle = QPushButton("☀️ Light Mode")
    btn_theme_toggle.setObjectName("ThemeToggleBtn")
    btn_theme_toggle.setCursor(Qt.PointingHandCursor)
    btn_theme_toggle.clicked.connect(on_theme_toggle)
    s_layout.addWidget(btn_theme_toggle)

    lbl_ver = QLabel("v5.0.0 • Hyper Set Tools • By Chotu TPP")
    lbl_ver.setStyleSheet("color: #64748B; font-size: 10px; padding-left: 12px; padding-top: 6px;")
    s_layout.addWidget(lbl_ver)

    rail.auto_register_widgets()
    return rail, {
        "btn_home": btn_home,
        "lbl_note": lbl_note,
        "btn_about": btn_about,
        "combo_theme": combo_theme,
        "btn_theme_toggle": btn_theme_toggle,
    }
