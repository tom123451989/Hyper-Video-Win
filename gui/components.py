"""Reusable Windows 11 Fluent UI widgets with theme awareness (Dark & Light)
for Hyper Video Win.
"""

from __future__ import annotations
import math
from typing import Optional, Callable, Any
from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QWidget, QProgressBar, QSizePolicy, QComboBox
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QColor

from gui.theme import is_dark_theme, THEME_CHOICES

_ACTIVE_THEME = "dark"

def get_current_theme() -> str:
    return _ACTIVE_THEME

def set_current_theme(theme_name: str) -> None:
    global _ACTIVE_THEME
    _ACTIVE_THEME = (theme_name or "dark").lower()


def create_theme_selector(on_selected: Callable[[str], None], parent: Optional[QWidget] = None) -> QComboBox:
    """Create a shared GUI theme switcher dropdown (Dark, Light, Liquid Glass, Neumorphism)."""
    combo = QComboBox(parent)
    combo.setToolTip("Switch Suite GUI Style (Dark Fluent, Light Fluent, Liquid Glass, Neumorphism)")
    combo.setCursor(Qt.PointingHandCursor)
    for key, label in THEME_CHOICES:
        combo.addItem(label, key)
    sync_theme_selector(combo, _ACTIVE_THEME)
    combo.currentIndexChanged.connect(lambda _: on_selected(combo.currentData() or "dark"))
    return combo


def sync_theme_selector(combo: QComboBox, theme_name: str) -> None:
    """Synchronize a theme selector QComboBox without triggering signals."""
    key = (theme_name or "dark").lower()
    idx = combo.findData(key)
    if idx < 0:
        idx = 0
    combo.blockSignals(True)
    combo.setCurrentIndex(idx)
    combo.blockSignals(False)

class FluentCard(QFrame):
    """Modern Windows 11 elevated card panel."""
    def __init__(self, title: str = "", subtitle: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 14, 16, 16)
        self._layout.setSpacing(10)

        if title:
            self.title_label = QLabel(title)
            self.title_label.setObjectName("CardTitle")
            self.title_label.setWordWrap(True)
            self._layout.addWidget(self.title_label)

        if subtitle:
            self.sub_label = QLabel(subtitle)
            self.sub_label.setObjectName("CardSub")
            self.sub_label.setWordWrap(True)
            self._layout.addWidget(self.sub_label)

    def add_widget(self, widget: QWidget) -> None:
        self._layout.addWidget(widget)

    def add_layout(self, layout) -> None:
        self._layout.addLayout(layout)

class MetricGauge(QFrame):
    """Hardware or task telemetry metric gauge with progress bar."""
    def __init__(self, title: str, unit: str = "%", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.unit = unit
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(6)

        self.lbl_title = QLabel(title.upper())
        self.lbl_title.setObjectName("GaugeTitle")
        layout.addWidget(self.lbl_title)

        self.lbl_value = QLabel(f"0{unit}")
        self.lbl_value.setObjectName("GaugeValue")
        layout.addWidget(self.lbl_value)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)

        self.lbl_sub = QLabel("Idle")
        self.lbl_sub.setObjectName("GaugeSub")
        layout.addWidget(self.lbl_sub)

        self._current_pct = 0.0
        self.apply_theme(_ACTIVE_THEME)

    def apply_theme(self, theme: str) -> None:
        key = (theme or "dark").lower()
        if key in ("liquid_glass", "glass", "liquid"):
            bg = "rgba(8, 20, 42, 165)"
            chunk = "#3CEFFF"
        elif key in ("neumorphism", "neumorphic", "soft"):
            bg = "#D4DCE8"
            chunk = "#4D74F9"
        else:
            bg = "#1a1a1a" if key == "dark" else "#E5E5E5"
            chunk = "#0078D4" if key == "dark" else "#0067B8"

        if self._current_pct > 90:
            chunk = "#E81123"
        elif self._current_pct > 75:
            chunk = "#FFB900" if is_dark_theme(key) else "#C78500"

        self.progress.setStyleSheet(f"""
            QProgressBar {{ background-color: {bg}; border: none; border-radius: 3px; }}
            QProgressBar::chunk {{ background-color: {chunk}; border-radius: 3px; }}
        """)

    def set_value(self, val: float, max_val: float = 100.0, subtext: str = "") -> None:
        pct = (val / max_val * 100.0) if max_val > 0 else 0.0
        self._current_pct = pct
        self.lbl_value.setText(f"{val:.1f}{self.unit}")
        self.progress.setValue(int(min(100, max(0, pct))))
        if subtext:
            self.lbl_sub.setText(subtext)
        self.apply_theme(_ACTIVE_THEME)

class StatusBadge(QLabel):
    """Pill-shaped colored status indicator badge supporting Dark and Light palettes."""
    def __init__(self, status: str = "queued", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setFixedHeight(22)
        self._status = status
        self.set_status(status)

    def set_status(self, status: str) -> None:
        self._status = status
        status_lower = status.lower()

        is_dark = is_dark_theme(_ACTIVE_THEME)
        dark_colors = {
            "queued": ("#2b2b2b", "#A6A6A6"),
            "running": ("#004e8c", "#60CDFF"),
            "speeding_up": ("#004e8c", "#60CDFF"),
            "joining": ("#4a266a", "#c778dd"),
            "paused": ("#634c00", "#FFD700"),
            "completed": ("#0e5a2f", "#6CCB5F"),
            "failed": ("#6e121b", "#FF99A4"),
            "cancelled": ("#383838", "#888888"),
        }
        light_colors = {
            "queued": ("#EAEAEA", "#555555"),
            "running": ("#D0E8F9", "#005A9E"),
            "speeding_up": ("#D0E8F9", "#005A9E"),
            "joining": ("#EBD3F8", "#7B1FA2"),
            "paused": ("#FFF4CE", "#8A6100"),
            "completed": ("#DFF6DD", "#107C41"),
            "failed": ("#FDE7E9", "#A80000"),
            "cancelled": ("#EAEAEA", "#666666"),
        }

        palette = dark_colors if is_dark else light_colors
        bg, fg = palette.get(status_lower, ("#2b2b2b", "#FFFFFF") if is_dark else ("#EAEAEA", "#1C1C1C"))
        self.setText(f"  {status.upper()}  ")
        self.setStyleSheet(f"""
            background-color: {bg};
            color: {fg};
            border-radius: 11px;
            font-size: 11px;
            font-weight: 700;
            padding: 2px 8px;
        """)

    def refresh_theme(self) -> None:
        self.set_status(self._status)

class BannerAlert(QFrame):
    """Dismissable notification banner for recovery, warnings, and success."""
    action_clicked = Signal()
    dismissed = Signal()

    def __init__(
        self,
        title: str,
        message: str,
        level: str = "warning",
        action_text: Optional[str] = None,
        parent: Optional[QWidget] = None
    ):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(12)

        is_dark = is_dark_theme(_ACTIVE_THEME)
        if is_dark:
            border_color = "#FFB900" if level == "warning" else ("#0078D4" if level == "info" else "#E81123")
            bg_color = "#2a2415" if level == "warning" else ("#152433" if level == "info" else "#331619")
            title_color = "#FFFFFF"
            msg_color = "#CCCCCC"
            close_color = "#A0A0A0"
        else:
            border_color = "#FFB900" if level == "warning" else ("#0078D4" if level == "info" else "#D83B01")
            bg_color = "#FFF8E6" if level == "warning" else ("#EBF3FC" if level == "info" else "#FDE7E9")
            title_color = "#7A4D00" if level == "warning" else ("#005A9E" if level == "info" else "#A80000")
            msg_color = "#333333"
            close_color = "#666666"

        self.setStyleSheet(f"""
            QFrame {{
                background-color: {bg_color};
                border: 1px solid {border_color};
                border-radius: 6px;
            }}
        """)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)

        lbl_title = QLabel(f"⚠️ {title}" if level == "warning" else (f"ℹ️ {title}" if level == "info" else f"❌ {title}"))
        lbl_title.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {title_color}; background: transparent; border: none;")
        text_layout.addWidget(lbl_title)

        lbl_msg = QLabel(message)
        lbl_msg.setStyleSheet(f"font-size: 12px; color: {msg_color}; background: transparent; border: none;")
        text_layout.addWidget(lbl_msg)

        layout.addLayout(text_layout, 1)

        if action_text:
            self.btn_action = QPushButton(action_text)
            self.btn_action.setObjectName("DangerBtn" if level == "error" else "PrimaryBtn")
            self.btn_action.setFixedHeight(28)
            self.btn_action.setCursor(Qt.PointingHandCursor)
            self.btn_action.clicked.connect(self.action_clicked.emit)
            layout.addWidget(self.btn_action)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.setToolTip("Dismiss alert")
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setStyleSheet(f"""
            QPushButton {{
                background-color: transparent;
                border: 1px solid rgba(128, 128, 128, 0.35);
                border-radius: 13px;
                color: {close_color};
                font-size: 13px;
                font-weight: 700;
                padding: 0px;
                margin: 0px;
            }}
            QPushButton:hover {{
                background-color: {'rgba(255, 255, 255, 0.15)' if is_dark else 'rgba(0, 0, 0, 0.08)'};
                border-color: {title_color};
                color: {title_color};
            }}
        """)
        self.btn_close.clicked.connect(self._on_close)
        layout.addWidget(self.btn_close)

    def _on_close(self) -> None:
        self.setVisible(False)
        self.dismissed.emit()
        self.deleteLater()

def format_number_human(n: Any) -> str:
    """Format large numbers with commas or scientific notation safely (supports extreme numbers and arbitrary precision)."""
    try:
        if isinstance(n, (int, float)):
            if math.isinf(n) or math.isnan(n):
                return "∞"
            if n < 1_000_000:
                return f"{int(n):,}"
            if isinstance(n, int):
                s = str(n)
                if len(s) < 4000:
                    exp = len(s) - 1
                    mantissa = float(s[0] + "." + (s[1:4] if len(s) > 1 else "000"))
                    return f"{mantissa:.3f} × 10^{exp}"
            # Float or large fallback
            try:
                f = float(n)
                if math.isinf(f):
                    return "∞"
                exp = math.floor(math.log10(f))
                mantissa = f / (10 ** exp)
                return f"{mantissa:.3f} × 10^{exp}"
            except (OverflowError, ValueError):
                return "∞"
    except Exception:
        pass
    return str(n)
