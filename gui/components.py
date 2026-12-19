"""Reusable Windows 11 Fluent UI widgets with theme awareness (Dark & Light)
for Hyper Video Win.
"""

from __future__ import annotations
import math
import os
import sys
from typing import Optional, Callable, Any, List, Tuple
from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QWidget, QProgressBar, QSizePolicy, QComboBox
)
from PySide6.QtCore import (
    Qt, Signal, QObject, QRunnable, QThreadPool,
    QPropertyAnimation, QEasingCurve,
)
from PySide6.QtGui import QPixmap

from gui.theme import THEME_CHOICES, get_theme_tokens, is_dark_theme

# Strict 8px spacing & sizing tokens (synced with DESIGN.md + v4 Aurora Studio)
SPACING = {
    "xs": 4,
    "sm": 8,
    "md": 16,
    "lg": 24,
    "xl": 32,
    "header_height": 56,
    "rail_expanded": 240,
    "rail_collapsed": 64,
    "studio_topbar_height": 44,
    "studio_statusbar_height": 28,
    "studio_dock_expanded": 220,
    "studio_dock_collapsed": 52,
}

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
    """Modern Windows 11 elevated card panel on an 8px spacing grid."""
    def __init__(self, title: str = "", subtitle: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(SPACING["md"], SPACING["md"], SPACING["md"], SPACING["md"])
        self._layout.setSpacing(SPACING["sm"])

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


class _WorkerTaskSignals(QObject):
    """Typed Qt signals emitted safely from QRunnable worker threads onto the GUI thread."""
    finished = Signal(object)
    failed = Signal(str)
    completed_cleanup = Signal()


class _CallableWorker(QRunnable):
    """QRunnable executing a blocking callable off the GUI thread."""
    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any):
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self.signals = _WorkerTaskSignals()

    @staticmethod
    def _safe_emit(sig: Signal, *args: Any) -> None:
        try:
            sig.emit(*args)
        except RuntimeError:
            pass

    def run(self) -> None:
        try:
            res = self._fn(*self._args, **self._kwargs)
            self._safe_emit(self.signals.finished, res)
        except Exception as exc:
            self._safe_emit(self.signals.failed, str(exc))
        finally:
            self._safe_emit(self.signals.completed_cleanup)


class WorkerTaskRunner(QObject):
    """Manages non-blocking background workers on QThreadPool and reports busy state to the UI."""
    active_count_changed = Signal(int)

    def __init__(self, parent: Optional[QObject] = None, max_threads: Optional[int] = None):
        super().__init__(parent)
        self._pool = QThreadPool.globalInstance()
        if max_threads is not None and max_threads > 0:
            self._pool.setMaxThreadCount(max_threads)
        self._active_count = 0
        self._live_workers: List[_CallableWorker] = []

    @property
    def active_count(self) -> int:
        return self._active_count

    def submit(
        self,
        fn: Callable[..., Any],
        *args: Any,
        on_result: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        track_activity: bool = True,
        **kwargs: Any,
    ) -> _CallableWorker:
        """Schedule `fn(*args, **kwargs)` in the thread pool and marshal callbacks to the GUI thread."""
        worker = _CallableWorker(fn, *args, **kwargs)
        self._live_workers.append(worker)
        if on_result is not None:
            worker.signals.finished.connect(on_result)
        if on_error is not None:
            worker.signals.failed.connect(on_error)

        def _on_done() -> None:
            if worker in self._live_workers:
                self._live_workers.remove(worker)
            if track_activity:
                self._active_count = max(0, self._active_count - 1)
                self.active_count_changed.emit(self._active_count)

        worker.signals.completed_cleanup.connect(_on_done)
        if track_activity:
            self._active_count += 1
            self.active_count_changed.emit(self._active_count)
        self._pool.start(worker)
        return worker


class TopHeaderBar(QFrame):
    """Unified Windows 11 56px Top Header Bar with rail toggle, workspace title, worker status, and actions."""
    rail_toggle_requested = Signal()
    command_palette_requested = Signal()
    theme_toggle_requested = Signal()
    about_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("TopHeaderBar")
        self.setFixedHeight(SPACING["header_height"])

        lay = QHBoxLayout(self)
        lay.setContentsMargins(SPACING["md"], SPACING["sm"], SPACING["md"], SPACING["sm"])
        lay.setSpacing(SPACING["sm"])

        self.btn_rail_toggle = QPushButton("☰")
        self.btn_rail_toggle.setObjectName("RailToggleBtn")
        self.btn_rail_toggle.setFixedSize(36, 36)
        self.btn_rail_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_rail_toggle.setToolTip("Collapse or expand navigation rail (Ctrl+B)")
        self.btn_rail_toggle.clicked.connect(self.rail_toggle_requested.emit)
        lay.addWidget(self.btn_rail_toggle)

        icon_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "resources",
            "icon.png",
        )
        if hasattr(sys, "_MEIPASS"):
            icon_path = os.path.join(sys._MEIPASS, "resources", "icon.png")
        if os.path.exists(icon_path):
            lbl_icon = QLabel()
            lbl_icon.setPixmap(QPixmap(icon_path).scaled(24, 24, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            lbl_icon.setStyleSheet("background: transparent; border: none;")
            lay.addWidget(lbl_icon)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(SPACING["xs"], 0, 0, 0)
        title_col.setSpacing(0)
        self.lbl_title = QLabel("Hyper Set Tools")
        self.lbl_title.setObjectName("HeaderAppTitle")
        self.lbl_subtitle = QLabel("All 11 desktop suites on SQLite WAL storage")
        self.lbl_subtitle.setObjectName("HeaderSubtitle")
        title_col.addWidget(self.lbl_title)
        title_col.addWidget(self.lbl_subtitle)
        lay.addLayout(title_col, 1)

        self.lbl_worker_status = QLabel("Ready")
        self.lbl_worker_status.setObjectName("WorkerStatusPill")
        self.lbl_worker_status.setProperty("busy", False)
        self.lbl_worker_status.setToolTip("Background worker thread activity monitor")
        lay.addWidget(self.lbl_worker_status)

        self.btn_command_palette = QPushButton("⌘ Quick Jump (Ctrl+K)")
        self.btn_command_palette.setObjectName("HeaderPillBtn")
        self.btn_command_palette.setCursor(Qt.PointingHandCursor)
        self.btn_command_palette.setToolTip("Open Command Palette (Ctrl+K)")
        self.btn_command_palette.clicked.connect(self.command_palette_requested.emit)
        lay.addWidget(self.btn_command_palette)

        self.btn_theme_quick = QPushButton("☀️ Light")
        self.btn_theme_quick.setObjectName("HeaderPillBtn")
        self.btn_theme_quick.setCursor(Qt.PointingHandCursor)
        self.btn_theme_quick.setToolTip("Toggle between Dark Fluent and Light Fluent")
        self.btn_theme_quick.clicked.connect(self.theme_toggle_requested.emit)
        lay.addWidget(self.btn_theme_quick)

        self.btn_about = QPushButton("ℹ️ Docs")
        self.btn_about.setObjectName("HeaderPillBtn")
        self.btn_about.setCursor(Qt.PointingHandCursor)
        self.btn_about.setToolTip("Documentation, shortcuts, and release check")
        self.btn_about.clicked.connect(self.about_requested.emit)
        lay.addWidget(self.btn_about)

    def set_context(
        self,
        title: str,
        subtitle: str = "",
        rail_enabled: bool = True,
        show_docs: bool = True,
    ) -> None:
        self.lbl_title.setText(title)
        if subtitle:
            self.lbl_subtitle.setText(subtitle)
        self.btn_rail_toggle.setVisible(rail_enabled)
        self.btn_about.setVisible(show_docs)

    def set_worker_count(self, count: int) -> None:
        busy = count > 0
        self.lbl_worker_status.setProperty("busy", busy)
        self.lbl_worker_status.setText(
            f"⚡ Workers: {count}" if busy else "Ready"
        )
        self.lbl_worker_status.style().unpolish(self.lbl_worker_status)
        self.lbl_worker_status.style().polish(self.lbl_worker_status)

    def update_theme_ui(self, theme_name: str) -> None:
        dark = is_dark_theme(theme_name)
        self.btn_theme_quick.setText("☀️ Light" if dark else "🌙 Dark")


class CollapsibleNavRail(QFrame):
    """Collapsible Left Navigation Rail (240px <-> 64px) on the 8px spacing grid."""
    collapsed_changed = Signal(bool)

    def __init__(
        self,
        expanded_width: int = SPACING["rail_expanded"],
        collapsed_width: int = SPACING["rail_collapsed"],
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.expanded_width = expanded_width
        self.collapsed_width = collapsed_width
        self._is_collapsed = False
        self._tracked_buttons: List[Tuple[QPushButton, str, str]] = []
        self._hide_on_collapse: List[QWidget] = []

        self.setMinimumWidth(expanded_width)
        self.setMaximumWidth(expanded_width)
        self.setProperty("collapsed", False)

        self._anim_min = QPropertyAnimation(self, b"minimumWidth", self)
        self._anim_max = QPropertyAnimation(self, b"maximumWidth", self)
        for anim in (self._anim_min, self._anim_max):
            anim.setDuration(160)
            anim.setEasingCurve(QEasingCurve.OutCubic)

    @property
    def is_collapsed(self) -> bool:
        return self._is_collapsed

    def register_button(self, btn: QPushButton, icon_label: str, full_label: str) -> None:
        """Register a sidebar button so it swaps cleanly between full text and centered icon."""
        self._tracked_buttons.append((btn, icon_label, full_label))
        if not btn.toolTip():
            btn.setToolTip(full_label.strip())

    def register_hide_on_collapse(self, *widgets: QWidget) -> None:
        for w in widgets:
            if w is not None and w not in self._hide_on_collapse:
                self._hide_on_collapse.append(w)

    def auto_register_widgets(self) -> None:
        """Automatically classify sidebar buttons vs collapsible secondary widgets."""
        nav_obj_names = {"NavBtn", "HomeSwitchBtn", "ThemeToggleBtn"}
        tracked_set = {b for b, _, _ in self._tracked_buttons}
        for w in self.findChildren(QWidget):
            if w is self:
                continue
            if isinstance(w, QPushButton):
                if w.objectName() in nav_obj_names:
                    if w not in tracked_set:
                        full_txt = w.text()
                        icon_tok = full_txt.split(None, 1)[0] if full_txt.strip() else "•"
                        self.register_button(w, icon_tok, full_txt)
                        tracked_set.add(w)
                else:
                    self.register_hide_on_collapse(w)
            elif isinstance(w, (QComboBox, QFrame)):
                self.register_hide_on_collapse(w)
            elif isinstance(w, QLabel):
                pix = w.pixmap()
                if pix is None or pix.isNull():
                    self.register_hide_on_collapse(w)

    def sync_theme_button(self, btn: QPushButton, is_light: bool) -> None:
        """Keep a sidebar theme toggle button accurate whether rail is expanded or collapsed."""
        full_txt = "🌙 Dark Mode" if is_light else "☀️ Light Mode"
        icon_txt = "🌙" if is_light else "☀️"
        btn._dynamic_full = full_txt  # type: ignore[attr-defined]
        btn.setToolTip(full_txt)
        for idx, (b, _ic, _fl) in enumerate(self._tracked_buttons):
            if b is btn:
                self._tracked_buttons[idx] = (b, icon_txt, full_txt)
                break
        btn.setText(icon_txt if self._is_collapsed else full_txt)

    def set_collapsed(self, collapsed: bool, animate: bool = True) -> None:
        collapsed = bool(collapsed)
        if collapsed == self._is_collapsed:
            return
        self._is_collapsed = collapsed
        self.setProperty("collapsed", collapsed)

        for w in self._hide_on_collapse:
            w.setVisible(not collapsed)

        for btn, icon_txt, full_txt in self._tracked_buttons:
            if collapsed:
                btn.setText(icon_txt)
            else:
                # Re-sync theme toggle text cleanly if caller updated dynamic label
                btn.setText(full_txt if btn.objectName() != "ThemeToggleBtn" or not hasattr(btn, "_dynamic_full") else btn._dynamic_full)

        target_w = self.collapsed_width if collapsed else self.expanded_width
        self._anim_min.stop()
        self._anim_max.stop()
        if animate:
            start_w = self.width() or (self.expanded_width if collapsed else self.collapsed_width)
            for anim in (self._anim_min, self._anim_max):
                anim.setStartValue(start_w)
                anim.setEndValue(target_w)
                anim.start()
        else:
            self.setMinimumWidth(target_w)
            self.setMaximumWidth(target_w)

        self.style().unpolish(self)
        self.style().polish(self)
        self.collapsed_changed.emit(collapsed)

    def toggle_collapsed(self, animate: bool = True) -> bool:
        self.set_collapsed(not self._is_collapsed, animate=animate)
        return self._is_collapsed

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
        tokens = get_theme_tokens(theme)
        bg = tokens.progress_bg
        chunk = tokens.accent

        if self._current_pct > 90:
            chunk = tokens.toast_error
        elif self._current_pct > 75:
            chunk = tokens.toast_warning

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
