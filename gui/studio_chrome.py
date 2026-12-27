"""Aurora Studio v4 shell chrome widgets for Hyper Set Tools.

Provides:
- ``StudioTopBar``: 44px unified top bar with Hub + closable workspace tabs, telemetry,
  active job badge, Command Palette, Split View, Focus Mode, Theme, About, and Activity Bell.
- ``StudioAppDock``: 52px collapsed / 220px expanded animated SVG icon dock with pinned favorites.
- ``WorkspaceTabHost``: Singleton workspace mount manager with safe QSplitter dual-pane support.
- ``ToastOverlay``: Bounded, non-blocking bottom-right toast stack with auto-dismiss & actions.
- ``ActivityDrawer``: Slide-over activity drawer for active queue, notifications & Cloud Backup.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QSize,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from gui.components import (
    SPACING,
    create_theme_selector,
    get_current_theme,
    sync_theme_selector,
)
from gui.icons import get_duotone_svg_icon, get_svg_icon, render_svg_pixmap
from gui.theme import ACCENT_PRESETS, effective_anim_ms, get_theme_tokens, is_dark_theme
from gui.workspace_registry import (
    WORKSPACE_SPECS,
    WorkspaceSpec,
    get_workspace_spec,
    resolve_workspace_key,
    route_path_to_workspaces,
)

LAYOUT_PANE_COUNTS: Dict[str, int] = {
    "single": 1,
    "split_h": 2,
    "split_v": 2,
    "cockpit_1_2": 3,
    "quad_2_2": 4,
}
_LAYOUT_MENU_ITEMS: Tuple[Tuple[str, str, str], ...] = (
    ("single", "1x1 Single", "focus"),
    ("split_h", "Split L|R", "split"),
    ("split_v", "Split T|B", "layout_split_v"),
    ("cockpit_1_2", "1+2 Cockpit", "layout_cockpit"),
    ("quad_2_2", "2x2 Quad", "layout_quad"),
)
_LAYOUT_ICONS: Dict[str, str] = {mode: icon for mode, _label, icon in _LAYOUT_MENU_ITEMS}
LAYOUT_LABELS: Dict[str, str] = {mode: label for mode, label, _icon in _LAYOUT_MENU_ITEMS}


def _repolish(widget: QWidget) -> None:
    """Refresh Qt QSS styling after dynamic property updates."""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)


def _transparent_label(
    text: str = "",
    object_name: str = "",
    word_wrap: bool = False,
) -> QLabel:
    """Create a label with transparent background so it blends cleanly inside cards/bars."""
    lbl = QLabel(text)
    if object_name:
        lbl.setObjectName(object_name)
    lbl.setWordWrap(word_wrap)
    lbl.setStyleSheet("background: transparent; border: none;")
    return lbl


class StudioTopBar(QFrame):
    """44px Aurora Studio top bar with open workspace tabs and studio controls."""

    tab_selected = Signal(str)
    tab_closed = Signal(str)
    home_requested = Signal()
    split_toggled = Signal()
    layout_mode_requested = Signal(str)
    save_scene_requested = Signal()
    popout_requested = Signal()
    focus_toggled = Signal()
    command_palette_requested = Signal()
    theme_selected = Signal(str)
    accent_selected = Signal(str)
    theme_toggle_requested = Signal()
    about_requested = Signal()
    drawer_toggled = Signal()
    minimize_requested = Signal()
    maximize_restore_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("StudioTopBar")
        top_h = SPACING["studio_topbar_height"]
        self.setFixedHeight(top_h)
        self.resize(1180, top_h)

        self._active_key: str = "welcome"
        self._split_keys: Tuple[str, ...] = ()
        self._layout_mode: str = "single"
        self._layout_actions: Dict[str, Any] = {}
        self._save_scene_action: Any = None
        self._open_keys: List[str] = []
        self._tab_buttons: Dict[str, QPushButton] = {}
        self._tab_close_buttons: Dict[str, QPushButton] = {}
        self._tab_containers: List[QWidget] = []
        self._current_theme: str = get_current_theme()
        self._is_maximized: bool = False
        self._drag_offset = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(SPACING["sm"], 4, SPACING["sm"], 4)
        lay.setSpacing(6)

        # Pinned Hub button
        self.btn_hub = QPushButton("Hub")
        self.btn_hub.setObjectName("StudioTabBtn")
        self.btn_hub.setCheckable(True)
        self.btn_hub.setChecked(True)
        self.btn_hub.setProperty("active", True)
        self.btn_hub.setFixedHeight(32)
        self.btn_hub.setCursor(Qt.PointingHandCursor)
        self.btn_hub.setToolTip("Return to Aurora Studio Hub")
        self.btn_hub.clicked.connect(self.home_requested.emit)
        lay.addWidget(self.btn_hub)

        # Scrollable open workspace tab strip
        self._tab_scroll = QScrollArea()
        self._tab_scroll.setObjectName("StudioTabStrip")
        self._tab_scroll.setWidgetResizable(True)
        self._tab_scroll.setFrameShape(QFrame.NoFrame)
        self._tab_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._tab_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._tab_scroll.setFixedHeight(34)
        self._tab_scroll.setStyleSheet("background: transparent; border: none;")

        self._tab_host = QWidget()
        self._tab_host.setStyleSheet("background: transparent;")
        self._tab_layout = QHBoxLayout(self._tab_host)
        self._tab_layout.setContentsMargins(0, 0, 0, 0)
        self._tab_layout.setSpacing(4)
        self._tab_layout.addStretch(1)
        self._tab_scroll.setWidget(self._tab_host)
        lay.addWidget(self._tab_scroll, 1)

        # Telemetry chip (static label updates only — zero pulsing animations)
        self.lbl_telemetry = QLabel("CPU --% --°C • RAM --% --°C • GPU --% --°C • HDD --% --°C")
        self.lbl_telemetry.setObjectName("WorkerStatusPill")
        self.lbl_telemetry.setFixedHeight(28)
        self.lbl_telemetry.setToolTip("Live CPU / RAM / GPU / HDD utilization and temperatures")
        lay.addWidget(self.lbl_telemetry)

        # Active tasks badge (opens ActivityDrawer)
        self.btn_jobs_badge = QPushButton("0 Tasks")
        self.btn_jobs_badge.setObjectName("HeaderPillBtn")
        self.btn_jobs_badge.setFixedHeight(28)
        self.btn_jobs_badge.setProperty("busy", False)
        self.btn_jobs_badge.setCursor(Qt.PointingHandCursor)
        self.btn_jobs_badge.setToolTip("Active background jobs and sync queue")
        self.btn_jobs_badge.clicked.connect(self.drawer_toggled.emit)
        lay.addWidget(self.btn_jobs_badge)

        # Command Palette (Ctrl+K)
        self.btn_palette = QPushButton("Ctrl+K")
        self.btn_palette.setObjectName("HeaderPillBtn")
        self.btn_palette.setFixedHeight(28)
        self.btn_palette.setCursor(Qt.PointingHandCursor)
        self.btn_palette.setToolTip("Open Command Palette (Ctrl+K)")
        self.btn_palette.clicked.connect(self.command_palette_requested.emit)
        lay.addWidget(self.btn_palette)

        # Split View toggle
        self.btn_split = QPushButton("Split")
        self.btn_split.setObjectName("HeaderPillBtn")
        self.btn_split.setCheckable(True)
        self.btn_split.setFixedHeight(28)
        self.btn_split.setCursor(Qt.PointingHandCursor)
        self.btn_split.setToolTip("Toggle side-by-side Split View")
        self.btn_split.clicked.connect(self.split_toggled.emit)
        lay.addWidget(self.btn_split)

        # Spatial Layout & Saved Scenes selector menu
        self.btn_layout = QToolButton()
        self.btn_layout.setObjectName("HeaderPillBtn")
        self.btn_layout.setFixedSize(30, 28)
        self.btn_layout.setPopupMode(QToolButton.InstantPopup)
        self.btn_layout.setCursor(Qt.PointingHandCursor)
        self.btn_layout.setToolTip("Spatial Layout (1x1, Split, 1+2 Cockpit, 2x2 Quad) & Scenes")
        layout_menu = QMenu(self)
        for mode_key, mode_label, _icon_name in _LAYOUT_MENU_ITEMS:
            act = layout_menu.addAction(
                mode_label,
                lambda _=False, m=mode_key: self.layout_mode_requested.emit(m),
            )
            act.setCheckable(True)
            act.setChecked(mode_key == self._layout_mode)
            self._layout_actions[mode_key] = act
        layout_menu.addSeparator()
        self._save_scene_action = layout_menu.addAction(
            "Save Current Scene...",
            self.save_scene_requested.emit,
        )
        self.btn_layout.setMenu(layout_menu)
        lay.addWidget(self.btn_layout)

        # Pop-Out workspace to dedicated multi-monitor window
        self.btn_popout = QPushButton()
        self.btn_popout.setObjectName("HeaderPillBtn")
        self.btn_popout.setFixedSize(30, 28)
        self.btn_popout.setCursor(Qt.PointingHandCursor)
        self.btn_popout.setToolTip("Pop out active workspace into an independent window (Multi-Monitor)")
        self.btn_popout.clicked.connect(self.popout_requested.emit)
        lay.addWidget(self.btn_popout)

        # Focus Mode (F11)
        self.btn_focus = QPushButton()
        self.btn_focus.setObjectName("HeaderPillBtn")
        self.btn_focus.setCheckable(True)
        self.btn_focus.setFixedSize(30, 28)
        self.btn_focus.setCursor(Qt.PointingHandCursor)
        self.btn_focus.setToolTip("Toggle Focus Mode (F11)")
        self.btn_focus.clicked.connect(self.focus_toggled.emit)
        lay.addWidget(self.btn_focus)

        # Theme picker + Dynamic Accent Menu + Quick Toggle
        self.combo_theme = create_theme_selector(self.theme_selected.emit, parent=self)
        self.combo_theme.setFixedHeight(28)
        self.combo_theme.setMaximumWidth(142)
        lay.addWidget(self.combo_theme)

        self.btn_accent = QToolButton()
        self.btn_accent.setObjectName("HeaderPillBtn")
        self.btn_accent.setFixedSize(30, 28)
        self.btn_accent.setPopupMode(QToolButton.InstantPopup)
        self.btn_accent.setCursor(Qt.PointingHandCursor)
        self.btn_accent.setToolTip("Customize Dynamic Accent Color")
        accent_menu = QMenu(self)
        for hex_col, label in ACCENT_PRESETS:
            accent_menu.addAction(f"{label} ({hex_col})", lambda _=False, c=hex_col: self.accent_selected.emit(c))
        accent_menu.addSeparator()
        accent_menu.addAction("Custom Hex Color...", self._pick_custom_accent)
        accent_menu.addAction("Reset Theme Default Accent", lambda: self.accent_selected.emit(""))
        self.btn_accent.setMenu(accent_menu)
        lay.addWidget(self.btn_accent)

        self.btn_theme_quick = QPushButton()
        self.btn_theme_quick.setObjectName("HeaderPillBtn")
        self.btn_theme_quick.setFixedSize(30, 28)
        self.btn_theme_quick.setCursor(Qt.PointingHandCursor)
        self.btn_theme_quick.setToolTip("Toggle Dark / Light theme")
        self.btn_theme_quick.clicked.connect(self.theme_toggle_requested.emit)
        lay.addWidget(self.btn_theme_quick)

        # About
        self.btn_about = QPushButton()
        self.btn_about.setObjectName("HeaderPillBtn")
        self.btn_about.setFixedSize(30, 28)
        self.btn_about.setCursor(Qt.PointingHandCursor)
        self.btn_about.setToolTip("About & Documentation")
        self.btn_about.clicked.connect(self.about_requested.emit)
        lay.addWidget(self.btn_about)

        # Activity Bell
        self.btn_drawer = QPushButton()
        self.btn_drawer.setObjectName("HeaderPillBtn")
        self.btn_drawer.setCheckable(True)
        self.btn_drawer.setFixedSize(30, 28)
        self.btn_drawer.setCursor(Qt.PointingHandCursor)
        self.btn_drawer.setToolTip("Open Activity & Sync Drawer")
        self.btn_drawer.clicked.connect(self.drawer_toggled.emit)
        lay.addWidget(self.btn_drawer)

        # Integrated Frameless Windows 11 Caption Buttons (Minimize / Maximize-Restore / Close)
        self.btn_win_min = QPushButton()
        self.btn_win_min.setObjectName("WindowCtrlBtn")
        self.btn_win_min.setFixedSize(32, 28)
        self.btn_win_min.setCursor(Qt.PointingHandCursor)
        self.btn_win_min.setToolTip("Minimize")
        self.btn_win_min.clicked.connect(self.minimize_requested.emit)
        lay.addWidget(self.btn_win_min)

        self.btn_win_max = QPushButton()
        self.btn_win_max.setObjectName("WindowCtrlBtn")
        self.btn_win_max.setFixedSize(32, 28)
        self.btn_win_max.setCursor(Qt.PointingHandCursor)
        self.btn_win_max.setToolTip("Maximize / Restore")
        self.btn_win_max.clicked.connect(self.maximize_restore_requested.emit)
        lay.addWidget(self.btn_win_max)

        self.btn_win_close = QPushButton()
        self.btn_win_close.setObjectName("WindowCloseBtn")
        self.btn_win_close.setFixedSize(32, 28)
        self.btn_win_close.setCursor(Qt.PointingHandCursor)
        self.btn_win_close.setToolTip("Close Window")
        self.btn_win_close.clicked.connect(self.close_requested.emit)
        lay.addWidget(self.btn_win_close)

        self.update_theme_ui(self._current_theme)

    def _pick_custom_accent(self) -> None:
        chosen = QColorDialog.getColor(parent=self.window(), title="Choose HyperNova Accent Color")
        if chosen.isValid():
            self.accent_selected.emit(chosen.name())

    def set_window_maximized_state(self, maximized: bool) -> None:
        self._is_maximized = bool(maximized)
        tokens = get_theme_tokens(self._current_theme)
        self.btn_win_max.setIcon(
            get_svg_icon("restore" if self._is_maximized else "maximize", tokens.text_secondary, 13)
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            child = self.childAt(event.position().toPoint())
            if not isinstance(child, (QPushButton, QToolButton)):
                win = self.window()
                if win is not None and win.windowHandle() is not None:
                    try:
                        if win.windowHandle().startSystemMove():
                            event.accept()
                            return
                    except Exception:
                        pass
                self._drag_offset = event.globalPosition().toPoint() - win.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            win = self.window()
            if win is not None and not win.isMaximized():
                win.move(event.globalPosition().toPoint() - self._drag_offset)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            child = self.childAt(event.position().toPoint())
            if not isinstance(child, (QPushButton, QToolButton)):
                self.maximize_restore_requested.emit()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def _clear_tab_strip(self) -> None:
        for container in self._tab_containers:
            container.hide()
            self._tab_layout.removeWidget(container)
            container.setParent(None)
            container.deleteLater()
        self._tab_containers.clear()
        self._tab_buttons.clear()
        self._tab_close_buttons.clear()

    @staticmethod
    def _style_tab_close_btn(btn: QPushButton, tokens) -> None:
        btn.setStyleSheet(
            f"QPushButton#StudioTabCloseBtn {{ background: transparent; border: none; "
            f"color: {tokens.text_muted}; padding: 0px; font-weight: 700; font-size: 13px; }}"
            f"QPushButton#StudioTabCloseBtn:hover {{ color: {tokens.danger_hover}; }}"
        )

    def sync_open_tabs(
        self,
        tabs: Sequence[Any],
        active_key: str = "welcome",
        split_keys: Tuple[str, ...] = (),
    ) -> None:
        """Rebuild or update open workspace tabs cleanly while keeping Hub pinned."""
        self._clear_tab_strip()
        self._active_key = resolve_workspace_key(active_key) or "welcome"
        self._split_keys = tuple(resolve_workspace_key(k) for k in split_keys)
        self._open_keys = []

        tokens = get_theme_tokens(self._current_theme)
        is_hub_active = self._active_key == "welcome"
        self.btn_hub.setChecked(is_hub_active)
        self.btn_hub.setProperty("active", is_hub_active)
        _repolish(self.btn_hub)

        for entry in tabs:
            if isinstance(entry, WorkspaceSpec):
                key, title, icon_name = entry.key, entry.short_title, entry.icon_name
            elif isinstance(entry, (tuple, list)) and len(entry) >= 2:
                key = resolve_workspace_key(str(entry[0]))
                title = str(entry[1])
                spec = get_workspace_spec(key)
                icon_name = spec.icon_name if spec else key
            else:
                key = resolve_workspace_key(str(entry))
                spec = get_workspace_spec(key)
                title = spec.short_title if spec else key
                icon_name = spec.icon_name if spec else key

            if not key or key == "welcome":
                continue
            self._open_keys.append(key)

            is_active = key == self._active_key or key in self._split_keys
            pill = QWidget(self._tab_host)
            pill.setStyleSheet("background: transparent;")
            pill_lay = QHBoxLayout(pill)
            pill_lay.setContentsMargins(0, 0, 0, 0)
            pill_lay.setSpacing(2)

            tab_btn = QPushButton(title, pill)
            tab_btn.setObjectName("StudioTabBtn")
            tab_btn.setCheckable(True)
            tab_btn.setChecked(is_active)
            tab_btn.setProperty("active", is_active)
            tab_btn.setFixedHeight(30)
            tab_btn.setCursor(Qt.PointingHandCursor)
            icon_color = tokens.accent if is_active else tokens.text_muted
            tab_btn.setIcon(get_svg_icon(icon_name, icon_color, 15))
            tab_btn.setIconSize(QSize(15, 15))
            tab_btn.clicked.connect(lambda _=False, k=key: self.tab_selected.emit(k))
            _repolish(tab_btn)

            close_btn = QPushButton("×", pill)
            close_btn.setObjectName("StudioTabCloseBtn")
            close_btn.setFixedSize(18, 24)
            close_btn.setCursor(Qt.PointingHandCursor)
            close_btn.setToolTip(f"Close {title}")
            self._style_tab_close_btn(close_btn, tokens)
            close_btn.clicked.connect(lambda _=False, k=key: self.tab_closed.emit(k))

            pill_lay.addWidget(tab_btn)
            pill_lay.addWidget(close_btn)
            insert_idx = max(0, self._tab_layout.count() - 1)
            self._tab_layout.insertWidget(insert_idx, pill)
            self._tab_containers.append(pill)
            self._tab_buttons[key] = tab_btn
            self._tab_close_buttons[key] = close_btn

    def open_tab_keys(self) -> List[str]:
        return list(self._open_keys)

    def set_telemetry(self, text: str, tooltip: str = "") -> None:
        self.lbl_telemetry.setText(text or "CPU --% --°C • RAM --% --°C • GPU --% --°C • HDD --% --°C")
        if tooltip:
            self.lbl_telemetry.setToolTip(tooltip)

    def set_active_jobs(self, count: int) -> None:
        n = max(0, int(count))
        busy = n > 0
        self.btn_jobs_badge.setProperty("busy", busy)
        self.btn_jobs_badge.setText(f"{n} Running" if n == 1 else f"{n} Tasks")
        _repolish(self.btn_jobs_badge)

    def set_split_active(self, active: bool) -> None:
        self.btn_split.setChecked(bool(active))

    def _sync_layout_menu_state(self, tokens=None) -> None:
        if tokens is None:
            tokens = get_theme_tokens(self._current_theme)
        layout_icon = _LAYOUT_ICONS.get(self._layout_mode, "layout_quad")
        layout_col = tokens.accent if self._layout_mode != "single" else tokens.text_secondary
        self.btn_layout.setIcon(get_svg_icon(layout_icon, layout_col, 14))
        self.btn_layout.setIconSize(QSize(14, 14))
        self.btn_layout.setToolTip(
            f"Spatial Layout: {LAYOUT_LABELS.get(self._layout_mode, '1x1 Single')} (Click to switch or save scene)"
        )
        for mode_key, _mode_label, icon_name in _LAYOUT_MENU_ITEMS:
            act = self._layout_actions.get(mode_key)
            if act is not None:
                is_active = mode_key == self._layout_mode
                act.setChecked(is_active)
                act.setIcon(get_svg_icon(icon_name, tokens.accent if is_active else tokens.text_secondary, 14))

    def set_layout_mode(self, mode: str) -> None:
        norm = (mode or "single").strip().lower()
        if norm not in LAYOUT_PANE_COUNTS:
            norm = "single"
        self._layout_mode = norm
        self.btn_split.setChecked(norm != "single")
        self._sync_layout_menu_state()

    def set_focus_active(self, active: bool) -> None:
        self.btn_focus.setChecked(bool(active))

    def set_drawer_open(self, opened: bool) -> None:
        self.btn_drawer.setChecked(bool(opened))

    def update_theme_ui(self, theme_name: str) -> None:
        self._current_theme = theme_name or "dark"
        tokens = get_theme_tokens(self._current_theme)
        dark = is_dark_theme(self._current_theme)

        sync_theme_selector(self.combo_theme, self._current_theme)
        self.btn_hub.setIcon(
            get_svg_icon("welcome", tokens.accent if self._active_key == "welcome" else tokens.text_muted, 15)
        )
        self.btn_palette.setIcon(get_svg_icon("search", tokens.text_secondary, 14))
        self.btn_split.setIcon(get_svg_icon("split", tokens.text_secondary, 14))
        self._sync_layout_menu_state(tokens)
        if self._save_scene_action is not None:
            self._save_scene_action.setIcon(get_svg_icon("scene", tokens.accent, 14))
        self.btn_popout.setIcon(get_svg_icon("popout", tokens.text_secondary, 14))
        self.btn_focus.setIcon(get_svg_icon("focus", tokens.text_secondary, 14))
        self.btn_accent.setIcon(get_svg_icon("palette", tokens.accent, 14))
        self.btn_theme_quick.setIcon(get_svg_icon("sun" if dark else "moon", tokens.text_secondary, 14))
        self.btn_about.setIcon(get_svg_icon("info", tokens.text_secondary, 14))
        self.btn_drawer.setIcon(get_svg_icon("bell", tokens.text_secondary, 14))
        self.btn_win_min.setIcon(get_svg_icon("minimize", tokens.text_secondary, 13))
        self.btn_win_max.setIcon(
            get_svg_icon("restore" if self._is_maximized else "maximize", tokens.text_secondary, 13)
        )
        self.btn_win_close.setIcon(get_svg_icon("close", tokens.text_secondary, 13))

        for btn in (
            self.btn_palette,
            self.btn_split,
            self.btn_layout,
            self.btn_popout,
            self.btn_focus,
            self.btn_accent,
            self.btn_theme_quick,
            self.btn_about,
            self.btn_drawer,
        ):
            btn.setIconSize(QSize(14, 14))
        for btn in (self.btn_win_min, self.btn_win_max, self.btn_win_close):
            btn.setIconSize(QSize(13, 13))

        # Re-tint currently displayed workspace tab icons & close buttons
        for key, btn in self._tab_buttons.items():
            spec = get_workspace_spec(key)
            icon_name = spec.icon_name if spec else key
            is_active = key == self._active_key or key in self._split_keys
            btn.setIcon(
                get_duotone_svg_icon(icon_name, tokens.accent, tokens.accent, 16)
                if is_active
                else get_svg_icon(icon_name, tokens.text_muted, 15)
            )
        for close_btn in self._tab_close_buttons.values():
            self._style_tab_close_btn(close_btn, tokens)


class StudioAppDock(QFrame):
    """Animated 52px <-> 220px left SVG application dock with pinned favorites."""

    app_requested = Signal(str)
    pin_toggled = Signal(str)
    collapsed_changed = Signal(bool)

    def __init__(
        self,
        expanded_width: int = SPACING["studio_dock_expanded"],
        collapsed_width: int = SPACING["studio_dock_collapsed"],
        collapsed: bool = True,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("StudioAppDock")
        self.expanded_width = int(expanded_width)
        self.collapsed_width = int(collapsed_width)
        self._is_collapsed = bool(collapsed)
        self._active_key: str = "welcome"
        self._pinned_keys: List[str] = []
        self._current_theme: str = get_current_theme()

        self._dock_buttons: Dict[str, QPushButton] = {}
        self._pin_buttons: Dict[str, QPushButton] = {}
        self._row_widgets: List[QWidget] = []

        initial_w = self.collapsed_width if self._is_collapsed else self.expanded_width
        self.setMinimumWidth(initial_w)
        self.setMaximumWidth(initial_w)
        self.setProperty("collapsed", self._is_collapsed)

        self._anim_min = QPropertyAnimation(self, b"minimumWidth", self)
        self._anim_max = QPropertyAnimation(self, b"maximumWidth", self)
        for anim in (self._anim_min, self._anim_max):
            anim.setDuration(160)
            anim.setEasingCurve(QEasingCurve.OutCubic)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 8)
        root.setSpacing(4)

        self.btn_toggle = QPushButton()
        self.btn_toggle.setObjectName("StudioDockBtn")
        self.btn_toggle.setFixedHeight(34)
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.setToolTip("Expand or collapse App Dock")
        self.btn_toggle.clicked.connect(lambda: self.toggle_collapsed(animate=True))
        root.addWidget(self.btn_toggle)

        self.btn_hub = QPushButton()
        self.btn_hub.setObjectName("StudioDockBtn")
        self.btn_hub.setCheckable(True)
        self.btn_hub.setChecked(True)
        self.btn_hub.setProperty("active", True)
        self.btn_hub.setFixedHeight(34)
        self.btn_hub.setCursor(Qt.PointingHandCursor)
        self.btn_hub.setToolTip("Aurora Studio Hub")
        self.btn_hub.clicked.connect(lambda: self.app_requested.emit("welcome"))
        root.addWidget(self.btn_hub)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("background: transparent; border: none;")

        self._list_host = QWidget()
        self._list_host.setStyleSheet("background: transparent;")
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 2, 0, 2)
        self._list_layout.setSpacing(2)
        self._list_layout.addStretch(1)
        self._scroll.setWidget(self._list_host)
        root.addWidget(self._scroll, 1)

        self._rebuild_rows()
        self._sync_labels_and_icons()

    @property
    def is_collapsed(self) -> bool:
        return self._is_collapsed

    def pinned_keys(self) -> List[str]:
        return list(self._pinned_keys)

    def set_pinned_keys(self, keys: Iterable[str]) -> None:
        cleaned: List[str] = []
        for raw in keys:
            k = resolve_workspace_key(str(raw))
            if k and get_workspace_spec(k) is not None and k not in cleaned:
                cleaned.append(k)
        self._pinned_keys = cleaned
        self._rebuild_rows()
        self._sync_labels_and_icons()

    def toggle_pin(self, key: str) -> bool:
        k = resolve_workspace_key(key)
        if get_workspace_spec(k) is None:
            return False
        if k in self._pinned_keys:
            self._pinned_keys.remove(k)
            pinned = False
        else:
            self._pinned_keys.append(k)
            pinned = True
        self._rebuild_rows()
        self._sync_labels_and_icons()
        self.pin_toggled.emit(k)
        return pinned

    def _ordered_specs(self) -> List[WorkspaceSpec]:
        pinned_set = set(self._pinned_keys)
        pinned = [s for s in WORKSPACE_SPECS if s.key in pinned_set]
        rest = [s for s in WORKSPACE_SPECS if s.key not in pinned_set]
        return pinned + rest

    def _clear_rows(self) -> None:
        for row in self._row_widgets:
            self._list_layout.removeWidget(row)
            row.setParent(None)
            row.deleteLater()
        self._row_widgets.clear()
        self._dock_buttons.clear()
        self._pin_buttons.clear()

    def _rebuild_rows(self) -> None:
        self._clear_rows()
        pinned_set = set(self._pinned_keys)
        specs = self._ordered_specs()
        divider_inserted = False

        for spec in specs:
            if pinned_set and not divider_inserted and spec.key not in pinned_set:
                sep = QFrame(self._list_host)
                sep.setFrameShape(QFrame.HLine)
                sep.setFixedHeight(1)
                sep.setStyleSheet("background: rgba(148, 163, 184, 0.22); margin: 4px 10px;")
                idx = max(0, self._list_layout.count() - 1)
                self._list_layout.insertWidget(idx, sep)
                self._row_widgets.append(sep)
                divider_inserted = True

            row = QWidget(self._list_host)
            row.setStyleSheet("background: transparent;")
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(2)

            btn = QPushButton(row)
            btn.setObjectName("StudioDockBtn")
            btn.setCheckable(True)
            btn.setFixedHeight(34)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"{spec.title}\n{spec.subtitle}")
            btn.clicked.connect(lambda _=False, k=spec.key: self.app_requested.emit(k))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, k=spec.key, b=btn: self._show_item_menu(k, b.mapToGlobal(pos))
            )
            row_lay.addWidget(btn, 1)

            pin_btn = QPushButton(row)
            pin_btn.setObjectName("StudioDockPinBtn")
            pin_btn.setFixedSize(24, 24)
            pin_btn.setCursor(Qt.PointingHandCursor)
            is_pinned = spec.key in pinned_set
            pin_btn.setToolTip("Unpin favorite" if is_pinned else "Pin favorite")
            pin_btn.setStyleSheet("background: transparent; border: none; padding: 0px;")
            pin_btn.clicked.connect(lambda _=False, k=spec.key: self.toggle_pin(k))
            row_lay.addWidget(pin_btn)

            idx = max(0, self._list_layout.count() - 1)
            self._list_layout.insertWidget(idx, row)
            self._row_widgets.append(row)
            self._dock_buttons[spec.key] = btn
            self._pin_buttons[spec.key] = pin_btn

    def _show_item_menu(self, key: str, global_pos) -> None:
        menu = QMenu(self)
        is_pinned = key in self._pinned_keys
        action_label = "Unpin from Top" if is_pinned else "Pin Favorite to Top"
        act = menu.addAction(action_label)
        act.triggered.connect(lambda: self.toggle_pin(key))
        menu.exec(global_pos)

    def set_active_app(self, key: str) -> None:
        self._active_key = resolve_workspace_key(key) or "welcome"
        self._sync_labels_and_icons()

    def set_collapsed(self, collapsed: bool, animate: bool = True) -> None:
        collapsed = bool(collapsed)
        if collapsed == self._is_collapsed:
            return
        self._is_collapsed = collapsed
        self.setProperty("collapsed", collapsed)
        self._sync_labels_and_icons()

        target_w = self.collapsed_width if collapsed else self.expanded_width
        self._anim_min.stop()
        self._anim_max.stop()
        dur = effective_anim_ms(160) if animate else 0
        if dur > 0:
            start_w = self.width() or (self.expanded_width if collapsed else self.collapsed_width)
            for anim in (self._anim_min, self._anim_max):
                anim.setDuration(dur)
                anim.setStartValue(start_w)
                anim.setEndValue(target_w)
                anim.start()
        else:
            self.setMinimumWidth(target_w)
            self.setMaximumWidth(target_w)

        _repolish(self)
        self.collapsed_changed.emit(collapsed)

    def toggle_collapsed(self, animate: bool = True) -> bool:
        self.set_collapsed(not self._is_collapsed, animate=animate)
        return self._is_collapsed

    def update_theme_ui(self, theme_name: str) -> None:
        self._current_theme = theme_name or "dark"
        self._sync_labels_and_icons()

    def _sync_labels_and_icons(self) -> None:
        tokens = get_theme_tokens(self._current_theme)
        collapsed = self._is_collapsed
        pinned_set = set(self._pinned_keys)

        self.btn_toggle.setText("" if collapsed else "  Studio Apps")
        self.btn_toggle.setIcon(
            get_svg_icon("chevron_right" if collapsed else "chevron_left", tokens.text_muted, 16)
        )
        self.btn_toggle.setIconSize(QSize(16, 16))
        _repolish(self.btn_toggle)

        hub_active = self._active_key == "welcome"
        self.btn_hub.setChecked(hub_active)
        self.btn_hub.setProperty("active", hub_active)
        self.btn_hub.setText("" if collapsed else "  Hub")
        self.btn_hub.setIcon(
            get_svg_icon("welcome", tokens.accent if hub_active else tokens.text_secondary, 18)
        )
        self.btn_hub.setIconSize(QSize(18, 18))
        _repolish(self.btn_hub)

        for key, btn in self._dock_buttons.items():
            spec = get_workspace_spec(key)
            active = key == self._active_key
            btn.setChecked(active)
            btn.setProperty("active", active)
            btn.setText("" if collapsed else f"  {spec.short_title if spec else key}")
            icon_color = tokens.accent if active else tokens.text_secondary
            btn.setIcon(get_svg_icon(spec.icon_name if spec else key, icon_color, 18))
            btn.setIconSize(QSize(18, 18))
            _repolish(btn)

            pin_btn = self._pin_buttons.get(key)
            if pin_btn is not None:
                pin_btn.setVisible(not collapsed)
                pin_color = tokens.accent if key in pinned_set else tokens.text_muted
                pin_btn.setIcon(get_svg_icon("pin", pin_color, 13))
                pin_btn.setIconSize(QSize(13, 13))


class WorkspaceTabHost(QWidget):
    """Singleton workspace lifecycle manager supporting 1x1, Split L|R, Split T|B, 1+2 Cockpit & 2x2 Quad."""

    active_changed = Signal(str)
    tabs_changed = Signal(list)
    split_changed = Signal(bool, tuple)
    layout_changed = Signal(str, tuple)

    def __init__(self, hub_widget: QWidget, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._hub_widget = hub_widget
        self._mounted: Dict[str, QWidget] = {}
        self._open_order: List[str] = []
        self._active_key: str = "welcome"
        self._layout_mode: str = "single"
        self._layout_keys: Tuple[str, ...] = ()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._mode_stack = QStackedWidget(self)
        self._single_stack = QStackedWidget(self._mode_stack)
        self._single_stack.addWidget(self._hub_widget)

        # Shared 2-pane splitter (orientation switches cleanly between split_h & split_v)
        self._splitter = QSplitter(Qt.Horizontal, self._mode_stack)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.setHandleWidth(4)

        # 1+2 Cockpit: outer horizontal [left_pane, right_vertical_splitter]
        self._cockpit_outer = QSplitter(Qt.Horizontal, self._mode_stack)
        self._cockpit_outer.setChildrenCollapsible(False)
        self._cockpit_outer.setHandleWidth(4)
        self._cockpit_right = QSplitter(Qt.Vertical, self._cockpit_outer)
        self._cockpit_right.setChildrenCollapsible(False)
        self._cockpit_right.setHandleWidth(4)

        # 2x2 Quad: outer vertical [top_horizontal_splitter, bottom_horizontal_splitter]
        self._quad_outer = QSplitter(Qt.Vertical, self._mode_stack)
        self._quad_outer.setChildrenCollapsible(False)
        self._quad_outer.setHandleWidth(4)
        self._quad_top = QSplitter(Qt.Horizontal, self._quad_outer)
        self._quad_top.setChildrenCollapsible(False)
        self._quad_top.setHandleWidth(4)
        self._quad_bottom = QSplitter(Qt.Horizontal, self._quad_outer)
        self._quad_bottom.setChildrenCollapsible(False)
        self._quad_bottom.setHandleWidth(4)

        self._internal_splitters = {self._cockpit_right, self._quad_top, self._quad_bottom}
        self._leaf_splitters = (
            self._splitter,
            self._cockpit_outer,
            self._cockpit_right,
            self._quad_top,
            self._quad_bottom,
        )

        self._mode_stack.addWidget(self._single_stack)
        self._mode_stack.addWidget(self._splitter)
        self._mode_stack.addWidget(self._cockpit_outer)
        self._mode_stack.addWidget(self._quad_outer)
        self._mode_stack.setCurrentWidget(self._single_stack)
        root.addWidget(self._mode_stack)

    def mounted_keys(self) -> List[str]:
        return list(self._open_order)

    def open_keys(self) -> List[str]:
        return list(self._open_order)

    def active_key(self) -> str:
        return self._active_key

    def is_mounted(self, key: str) -> bool:
        return resolve_workspace_key(key) in self._mounted

    def get_mounted(self, key: str) -> Optional[QWidget]:
        return self._mounted.get(resolve_workspace_key(key))

    def layout_mode(self) -> str:
        return self._layout_mode

    def layout_keys(self) -> Tuple[str, ...]:
        if self._layout_mode == "single":
            return (self._active_key,)
        return tuple(self._layout_keys)

    def is_split_active(self) -> bool:
        return self._layout_mode != "single" and len(self._layout_keys) >= 2

    def split_keys(self) -> Tuple[str, ...]:
        return tuple(self._layout_keys) if self.is_split_active() else ()

    def mount_singleton(self, key: str, factory_fn: Callable[[], QWidget]) -> QWidget:
        """Return the singleton widget for ``key``, creating it lazily on first access."""
        norm = resolve_workspace_key(key)
        existing = self._mounted.get(norm)
        if existing is not None:
            return existing
        widget = factory_fn()
        self._mounted[norm] = widget
        self._open_order.append(norm)
        self._single_stack.addWidget(widget)
        self.tabs_changed.emit(list(self._open_order))
        return widget

    def ensure_mounted(self, key: str, factory_fn: Callable[[], QWidget]) -> QWidget:
        """Alias for ``mount_singleton``."""
        return self.mount_singleton(key, factory_fn)

    def _restore_splitter_widgets_to_stack(self) -> None:
        """Return all workspace widgets back to _single_stack without moving internal sub-splitters."""
        for sp in self._leaf_splitters:
            for idx in range(sp.count() - 1, -1, -1):
                w = sp.widget(idx)
                if w is None or w in self._internal_splitters:
                    continue
                self._single_stack.addWidget(w)

    def _show_single_widget(self, key: str) -> Optional[QWidget]:
        if key == "welcome":
            target = self._hub_widget
        else:
            target = self._mounted.get(key)
        if target is None:
            return None
        if self._single_stack.indexOf(target) < 0:
            self._single_stack.addWidget(target)
        self._single_stack.setCurrentWidget(target)
        self._mode_stack.setCurrentWidget(self._single_stack)
        target.show()
        return target

    def _visible_workspace_widgets(self) -> List[QWidget]:
        if self.is_split_active():
            return [self._mounted[k] for k in self._layout_keys if k in self._mounted]
        if self._active_key != "welcome" and self._active_key in self._mounted:
            return [self._mounted[self._active_key]]
        return []

    def _resolve_layout_candidates(self, mode: str, keys: Optional[Sequence[str]]) -> List[str]:
        chosen: List[str] = []
        if keys is not None:
            for raw in keys:
                norm = resolve_workspace_key(str(raw))
                if norm == "home":
                    norm = "welcome"
                if mode == "single" and norm == "welcome":
                    if norm not in chosen:
                        chosen.append(norm)
                elif norm in self._mounted and norm not in chosen:
                    chosen.append(norm)
            return chosen

        for seed in (self._active_key, *self._layout_keys, *reversed(self._open_order)):
            if seed in self._mounted and seed not in chosen:
                chosen.append(seed)
        if mode == "single" and not chosen:
            chosen.append("welcome")
        return chosen

    def set_layout_mode(self, mode: str, keys: Optional[Sequence[str]] = None) -> bool:
        """Switch spatial layout between ``single``, ``split_h``, ``split_v``, ``cockpit_1_2``, and ``quad_2_2``."""
        norm_mode = (mode or "single").strip().lower()
        if norm_mode not in LAYOUT_PANE_COUNTS:
            return False

        needed = LAYOUT_PANE_COUNTS[norm_mode]
        candidates = self._resolve_layout_candidates(norm_mode, keys)
        if norm_mode == "single":
            target_key = candidates[0] if candidates else (
                self._active_key if self._active_key in self._mounted else "welcome"
            )
            was_split = self.is_split_active()
            prev_visible = self._visible_workspace_widgets()
            self._restore_splitter_widgets_to_stack()
            self._layout_mode = "single"
            self._layout_keys = ()
            self._active_key = target_key
            shown = self._show_single_widget(target_key)
            for w in prev_visible:
                if w is not shown and hasattr(w, "on_workspace_deactivated"):
                    w.on_workspace_deactivated()
            if target_key != "welcome" and shown is not None and hasattr(shown, "on_workspace_activated"):
                shown.on_workspace_activated()
            if was_split:
                self.split_changed.emit(False, ())
            self.layout_changed.emit(self._layout_mode, self.layout_keys())
            self.active_changed.emit(self._active_key)
            return True

        if len(candidates) < needed:
            return False
        selected = tuple(candidates[:needed])
        widgets = [self._mounted[k] for k in selected]
        prev_visible = self._visible_workspace_widgets()

        self._restore_splitter_widgets_to_stack()
        for w in widgets:
            self._single_stack.removeWidget(w)

        width = max(640, self.width() or 1200)
        height = max(480, self.height() or 800)

        if norm_mode in ("split_h", "split_v"):
            self._splitter.setOrientation(Qt.Horizontal if norm_mode == "split_h" else Qt.Vertical)
            self._splitter.addWidget(widgets[0])
            self._splitter.addWidget(widgets[1])
            half = (width if norm_mode == "split_h" else height) // 2
            self._splitter.setSizes([max(240, half), max(240, half)])
            self._mode_stack.setCurrentWidget(self._splitter)
        elif norm_mode == "cockpit_1_2":
            self._cockpit_outer.insertWidget(0, widgets[0])
            self._cockpit_right.addWidget(widgets[1])
            self._cockpit_right.addWidget(widgets[2])
            self._cockpit_right.show()
            left_w = max(320, int(width * 0.56))
            right_w = max(280, width - left_w)
            self._cockpit_outer.setSizes([left_w, right_w])
            self._cockpit_right.setSizes([max(200, height // 2), max(200, height // 2)])
            self._mode_stack.setCurrentWidget(self._cockpit_outer)
        elif norm_mode == "quad_2_2":
            self._quad_top.addWidget(widgets[0])
            self._quad_top.addWidget(widgets[1])
            self._quad_bottom.addWidget(widgets[2])
            self._quad_bottom.addWidget(widgets[3])
            self._quad_top.show()
            self._quad_bottom.show()
            self._quad_top.setSizes([max(240, width // 2), max(240, width // 2)])
            self._quad_bottom.setSizes([max(240, width // 2), max(240, width // 2)])
            self._quad_outer.setSizes([max(200, height // 2), max(200, height // 2)])
            self._mode_stack.setCurrentWidget(self._quad_outer)

        for w in widgets:
            w.show()

        self._layout_mode = norm_mode
        self._layout_keys = selected
        if self._active_key not in selected:
            self._active_key = selected[0]

        for w in prev_visible:
            if w not in widgets and hasattr(w, "on_workspace_deactivated"):
                w.on_workspace_deactivated()
        for w in widgets:
            if hasattr(w, "on_workspace_activated"):
                w.on_workspace_activated()

        self.split_changed.emit(True, self.split_keys())
        self.layout_changed.emit(self._layout_mode, self.layout_keys())
        self.active_changed.emit(self._active_key)
        return True

    def export_scene(self, name: str = "", scene_id: Optional[str] = None) -> Dict[str, Any]:
        """Export current spatial layout state as a serializable scene dict."""
        return {
            "id": str(scene_id or ""),
            "name": (name or "").strip(),
            "layout_mode": self._layout_mode,
            "keys": list(self.layout_keys()),
            "active_key": self._active_key,
        }

    def apply_scene(self, scene_dict: Dict[str, Any]) -> bool:
        """Apply a saved spatial scene onto currently mounted workspaces."""
        if not isinstance(scene_dict, dict):
            return False
        mode = str(scene_dict.get("layout_mode") or scene_dict.get("mode") or "single").strip().lower()
        raw_keys = scene_dict.get("keys")
        keys = [str(k) for k in raw_keys] if isinstance(raw_keys, (list, tuple)) else None
        ok = self.set_layout_mode(mode, keys)
        if ok:
            desired_active = resolve_workspace_key(str(scene_dict.get("active_key") or ""))
            if desired_active and desired_active in self.layout_keys() and desired_active != self._active_key:
                self._active_key = desired_active
                self.active_changed.emit(self._active_key)
        return ok

    def activate(self, key: str) -> Optional[QWidget]:
        """Activate Hub ('welcome') or a mounted workspace key."""
        norm = resolve_workspace_key(key) or "welcome"
        if norm == "home":
            norm = "welcome"

        if norm != "welcome" and norm not in self._mounted:
            return None

        if self.is_split_active():
            if norm in self._layout_keys:
                self._active_key = norm
                self.active_changed.emit(self._active_key)
                return self._mounted.get(norm)
            self.set_layout_mode("single", [norm])
            return self._hub_widget if norm == "welcome" else self._mounted.get(norm)

        prev_widget = self._mounted.get(self._active_key)
        target = self._show_single_widget(norm)
        if target is None:
            return None

        if prev_widget is not None and prev_widget is not target and hasattr(prev_widget, "on_workspace_deactivated"):
            prev_widget.on_workspace_deactivated()
        self._active_key = norm
        if norm != "welcome" and hasattr(target, "on_workspace_activated"):
            target.on_workspace_activated()
        self.layout_changed.emit(self._layout_mode, self.layout_keys())
        self.active_changed.emit(self._active_key)
        return target

    def enable_split(self, left_key: str, right_key: str) -> bool:
        """Pair two distinct mounted workspaces side-by-side inside a horizontal QSplitter."""
        l_key = resolve_workspace_key(left_key)
        r_key = resolve_workspace_key(right_key)
        if not l_key or not r_key or l_key == r_key:
            return False
        return self.set_layout_mode("split_h", (l_key, r_key))

    def disable_split(self) -> None:
        """Exit multi-pane layout cleanly, returning all widgets to single-stack ownership."""
        if not self.is_split_active():
            return
        fallback = self._active_key if self._active_key in self._mounted else self._layout_keys[0]
        self.set_layout_mode("single", [fallback])

    def swap_split(self) -> bool:
        """Swap pane order when a 2-pane split layout is active."""
        if self._layout_mode not in ("split_h", "split_v") or len(self._layout_keys) != 2:
            return False
        first_key, second_key = self._layout_keys
        return self.set_layout_mode(self._layout_mode, (second_key, first_key))

    def _apply_downgraded_layout(self, prev_mode: str, remaining: List[str]) -> None:
        """Promote surviving panes to the largest valid layout without leaving empty splitters."""
        survivors = [k for k in remaining if k in self._mounted]
        if len(survivors) >= 4:
            self.set_layout_mode("quad_2_2", survivors[:4])
        elif len(survivors) == 3:
            self.set_layout_mode("cockpit_1_2", survivors[:3])
        elif len(survivors) == 2:
            target_mode = "split_v" if prev_mode == "split_v" else "split_h"
            self.set_layout_mode(target_mode, survivors[:2])
        elif len(survivors) == 1:
            self.set_layout_mode("single", [survivors[0]])
        else:
            fallback = self._open_order[-1] if self._open_order else "welcome"
            self.set_layout_mode("single", [fallback])

    def close_tab(self, key: str) -> bool:
        """Flush, dispose, unmount, and schedule deletion for ``key`` cleanly."""
        norm = resolve_workspace_key(key)
        if norm not in self._mounted:
            return False

        in_layout = self.is_split_active() and norm in self._layout_keys
        prev_mode = self._layout_mode
        remaining = [k for k in self._layout_keys if k != norm] if in_layout else []

        # Rescue all surviving pane widgets back into _single_stack before removing/deleting norm
        if in_layout:
            self._restore_splitter_widgets_to_stack()

        widget = self._mounted.pop(norm)
        if norm in self._open_order:
            self._open_order.remove(norm)

        if hasattr(widget, "on_workspace_deactivated"):
            widget.on_workspace_deactivated()
        if hasattr(widget, "flush_state_to_db"):
            widget.flush_state_to_db()
        elif hasattr(widget, "flush_to_db"):
            widget.flush_to_db()
        if hasattr(widget, "dispose_workspace"):
            widget.dispose_workspace()

        self._single_stack.removeWidget(widget)
        widget.setParent(None)
        widget.deleteLater()

        if in_layout:
            self._apply_downgraded_layout(prev_mode, remaining)
        elif self._active_key == norm:
            next_key = self._open_order[-1] if self._open_order else "welcome"
            self._active_key = next_key
            self._show_single_widget(next_key)
            self.layout_changed.emit(self._layout_mode, self.layout_keys())
            self.active_changed.emit(self._active_key)

        self.tabs_changed.emit(list(self._open_order))
        return True

    def detach_workspace(self, key: str) -> Optional[QWidget]:
        """Detach a mounted workspace without disposing it (for PopoutWorkspaceWindow)."""
        norm = resolve_workspace_key(key)
        if norm not in self._mounted:
            return None

        in_layout = self.is_split_active() and norm in self._layout_keys
        prev_mode = self._layout_mode
        remaining = [k for k in self._layout_keys if k != norm] if in_layout else []

        if in_layout:
            self._restore_splitter_widgets_to_stack()

        widget = self._mounted.pop(norm)
        if norm in self._open_order:
            self._open_order.remove(norm)
        self._single_stack.removeWidget(widget)
        widget.setParent(None)

        if in_layout:
            self._apply_downgraded_layout(prev_mode, remaining)
        elif self._active_key == norm:
            next_key = self._open_order[-1] if self._open_order else "welcome"
            self._active_key = next_key
            self._show_single_widget(next_key)
            self.layout_changed.emit(self._layout_mode, self.layout_keys())
            self.active_changed.emit(self._active_key)

        self.tabs_changed.emit(list(self._open_order))
        return widget

    def reattach_workspace(self, key: str, widget: QWidget) -> None:
        """Re-attach a detached workspace widget back into WorkspaceTabHost."""
        norm = resolve_workspace_key(key)
        if not norm or widget is None:
            return
        self._mounted[norm] = widget
        if norm not in self._open_order:
            self._open_order.append(norm)
        if self._single_stack.indexOf(widget) < 0:
            self._single_stack.addWidget(widget)
        self.tabs_changed.emit(list(self._open_order))
        self.activate(norm)

    def flush_all_mounted(self) -> None:
        """Flush state for all currently mounted workspaces."""
        for widget in list(self._mounted.values()):
            if hasattr(widget, "flush_state_to_db"):
                widget.flush_state_to_db()
            elif hasattr(widget, "flush_to_db"):
                widget.flush_to_db()

    def dispose_all_mounted(self) -> None:
        """Close and dispose all mounted workspaces cleanly."""
        for key in list(self._open_order):
            self.close_tab(key)


class ToastOverlay(QWidget):
    """Non-blocking bottom-right toast stack with bounded depth and auto-dismiss."""

    toast_added = Signal(str, str, str)

    def __init__(self, parent: Optional[QWidget] = None, max_toasts: int = 4):
        super().__init__(parent)
        self.setObjectName("ToastOverlay")
        self._max_toasts = max(1, int(max_toasts))
        self._cards: List[QFrame] = []
        self._current_theme: str = get_current_theme()

        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setStyleSheet("background: transparent;")

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._layout.setAlignment(Qt.AlignBottom | Qt.AlignRight)

        if parent is not None:
            parent.installEventFilter(self)
        self.hide()

    def eventFilter(self, obj, event):
        if obj is self.parent() and event.type() == QEvent.Resize:
            self._reposition()
        return super().eventFilter(obj, event)

    def active_toast_count(self) -> int:
        return len(self._cards)

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        w = max(320, min(380, parent.width() - 32))
        h = self.sizeHint().height()
        x = max(12, parent.width() - w - 16)
        y = max(12, parent.height() - h - 38)
        self.setGeometry(x, y, w, h)
        self.raise_()

    def show_toast(
        self,
        title: str,
        message: str = "",
        level: str = "info",
        action_label: str = "",
        on_action: Optional[Callable[[], None]] = None,
        duration_ms: int = 4000,
    ) -> QFrame:
        lvl = (level or "info").lower()
        if lvl not in ("info", "success", "warning", "error"):
            lvl = "info"

        while len(self._cards) >= self._max_toasts:
            self.dismiss_toast(self._cards[0])

        tokens = get_theme_tokens(self._current_theme)
        level_colors = {
            "info": tokens.toast_info,
            "success": tokens.toast_success,
            "warning": tokens.toast_warning,
            "error": tokens.toast_error,
        }
        level_icons = {
            "info": "info",
            "success": "check",
            "warning": "warning",
            "error": "warning",
        }

        card = QFrame(self)
        card.setObjectName("ToastCard")
        card.setProperty("level", lvl)
        card.setMinimumWidth(310)
        card.setMaximumWidth(376)
        _repolish(card)

        card_lay = QHBoxLayout(card)
        card_lay.setContentsMargins(10, 8, 10, 8)
        card_lay.setSpacing(10)

        lbl_icon = _transparent_label()
        lbl_icon.setFixedSize(20, 20)
        lbl_icon.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        lbl_icon.setPixmap(render_svg_pixmap(level_icons[lvl], level_colors[lvl], 18))
        card_lay.addWidget(lbl_icon)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        lbl_title = _transparent_label(title)
        lbl_title.setStyleSheet(
            f"font-weight: 700; font-size: 12px; color: {tokens.text_primary}; background: transparent; border: none;"
        )
        text_col.addWidget(lbl_title)

        if message:
            lbl_msg = _transparent_label(message, word_wrap=True)
            lbl_msg.setStyleSheet(
                f"font-size: 11px; color: {tokens.text_secondary}; background: transparent; border: none;"
            )
            text_col.addWidget(lbl_msg)

        card_lay.addLayout(text_col, 1)

        if action_label:
            btn_action = QPushButton(action_label, card)
            btn_action.setObjectName("ToastActionBtn")
            btn_action.setCursor(Qt.PointingHandCursor)
            btn_action.setFixedHeight(24)
            btn_action.setStyleSheet(
                f"QPushButton#ToastActionBtn {{ background: {tokens.accent_soft_bg}; "
                f"border: 1px solid {tokens.accent_border}; border-radius: 6px; "
                f"color: {tokens.accent}; padding: 2px 8px; font-size: 11px; font-weight: 700; }}"
            )

            def _trigger_action() -> None:
                if callable(on_action):
                    on_action()
                self.dismiss_toast(card)

            btn_action.clicked.connect(_trigger_action)
            card_lay.addWidget(btn_action)

        btn_close = QPushButton("×", card)
        btn_close.setObjectName("ToastCloseBtn")
        btn_close.setFixedSize(20, 20)
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.setStyleSheet(
            f"QPushButton#ToastCloseBtn {{ background: transparent; border: none; "
            f"color: {tokens.text_muted}; padding: 0px; font-weight: 700; }}"
            f"QPushButton#ToastCloseBtn:hover {{ color: {tokens.text_primary}; }}"
        )
        btn_close.clicked.connect(lambda: self.dismiss_toast(card))
        card_lay.addWidget(btn_close, 0, Qt.AlignTop)

        self._cards.append(card)
        self._layout.addWidget(card)
        self.show()
        self._reposition()

        if duration_ms > 0:
            timer = QTimer(card)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda c=card: self.dismiss_toast(c))
            timer.start(int(duration_ms))

        self.toast_added.emit(title, message, lvl)
        return card

    def dismiss_toast(self, card: QFrame) -> None:
        if card not in self._cards:
            return
        self._cards.remove(card)
        self._layout.removeWidget(card)
        card.setParent(None)
        card.deleteLater()
        if not self._cards:
            self.hide()
        else:
            self._reposition()

    def clear_all(self) -> None:
        for card in list(self._cards):
            self.dismiss_toast(card)

    def update_theme_ui(self, theme_name: str) -> None:
        self._current_theme = theme_name or "dark"


class ActivityDrawer(QFrame):
    """Slide-over right panel showing active queue items, shared Asset Shelf, notifications, and Cloud Backup."""

    close_requested = Signal()
    cloud_backup_requested = Signal()
    job_selected = Signal(str)
    pin_asset_requested = Signal(str, str)
    open_asset_requested = Signal(str)

    def __init__(self, width: int = 320, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("ActivityDrawer")
        self.setAcceptDrops(True)
        self._drawer_width = int(width)
        self._is_open = False
        self._notifications: List[QFrame] = []
        self._job_cards: List[QFrame] = []
        self._shelf_cards: List[QFrame] = []
        self._asset_items: List[Dict[str, Any]] = []
        self._max_notifications = 40
        self._current_theme: str = get_current_theme()

        self.setMinimumWidth(0)
        self.setMaximumWidth(0)
        self.hide()

        self._anim_min = QPropertyAnimation(self, b"minimumWidth", self)
        self._anim_max = QPropertyAnimation(self, b"maximumWidth", self)
        for anim in (self._anim_min, self._anim_max):
            anim.setDuration(180)
            anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim_max.finished.connect(self._on_anim_finished)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_title = _transparent_label("Activity & Sync", "CardTitle")
        hdr.addWidget(self.lbl_title, 1)

        self.btn_clear = QPushButton("Clear")
        self.btn_clear.setObjectName("TableActionBtn")
        self.btn_clear.setCursor(Qt.PointingHandCursor)
        self.btn_clear.clicked.connect(self.clear_notifications)
        hdr.addWidget(self.btn_clear)

        self.btn_close = QPushButton("×")
        self.btn_close.setObjectName("TableActionBtn")
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.clicked.connect(self._handle_close)
        hdr.addWidget(self.btn_close)
        root.addLayout(hdr)

        # Active Queue Section
        lbl_q = _transparent_label("ACTIVE QUEUE", "ChipTitle")
        root.addWidget(lbl_q)

        self._queue_host = QWidget()
        self._queue_host.setStyleSheet("background: transparent;")
        self._queue_layout = QVBoxLayout(self._queue_host)
        self._queue_layout.setContentsMargins(0, 0, 0, 0)
        self._queue_layout.setSpacing(6)
        self.lbl_empty_queue = _transparent_label("No active background jobs.", "CardSub")
        self._queue_layout.addWidget(self.lbl_empty_queue)
        root.addWidget(self._queue_host)

        # Shared Asset Shelf Section
        shelf_hdr = QHBoxLayout()
        shelf_hdr.setSpacing(6)
        self._lbl_shelf_icon = _transparent_label()
        self._lbl_shelf_icon.setFixedSize(16, 16)
        shelf_hdr.addWidget(self._lbl_shelf_icon)
        lbl_shelf = _transparent_label("ASSET SHELF", "ChipTitle")
        shelf_hdr.addWidget(lbl_shelf, 1)
        self.btn_pin_asset = QPushButton("Pin File...")
        self.btn_pin_asset.setObjectName("TableActionBtn")
        self.btn_pin_asset.setCursor(Qt.PointingHandCursor)
        self.btn_pin_asset.setToolTip("Pin a file to the shared Asset Shelf")
        self.btn_pin_asset.clicked.connect(lambda: self.pin_asset_requested.emit("", ""))
        shelf_hdr.addWidget(self.btn_pin_asset)

        self.btn_pin_folder = QPushButton("Folder...")
        self.btn_pin_folder.setObjectName("TableActionBtn")
        self.btn_pin_folder.setCursor(Qt.PointingHandCursor)
        self.btn_pin_folder.setToolTip("Pin a folder to the shared Asset Shelf")
        self.btn_pin_folder.clicked.connect(lambda: self.pin_asset_requested.emit("", "__folder__"))
        shelf_hdr.addWidget(self.btn_pin_folder)
        root.addLayout(shelf_hdr)

        self._shelf_scroll = QScrollArea()
        self._shelf_scroll.setWidgetResizable(True)
        self._shelf_scroll.setFrameShape(QFrame.NoFrame)
        self._shelf_scroll.setMaximumHeight(170)
        self._shelf_scroll.setProperty("dragOver", False)
        self._shelf_scroll.setStyleSheet("background: transparent; border: none;")

        self._shelf_host = QWidget()
        self._shelf_host.setStyleSheet("background: transparent;")
        self._shelf_layout = QVBoxLayout(self._shelf_host)
        self._shelf_layout.setContentsMargins(0, 0, 0, 0)
        self._shelf_layout.setSpacing(4)
        self.lbl_empty_shelf = _transparent_label("Drop files/folders here or click Pin...", "CardSub")
        self._shelf_layout.addWidget(self.lbl_empty_shelf)
        self._shelf_layout.addStretch(1)
        self._shelf_scroll.setWidget(self._shelf_host)
        root.addWidget(self._shelf_scroll)

        # Notifications Section
        lbl_n = _transparent_label("RECENT NOTIFICATIONS", "ChipTitle")
        root.addWidget(lbl_n)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("background: transparent; border: none;")

        self._notif_host = QWidget()
        self._notif_host.setStyleSheet("background: transparent;")
        self._notif_layout = QVBoxLayout(self._notif_host)
        self._notif_layout.setContentsMargins(0, 0, 0, 0)
        self._notif_layout.setSpacing(6)
        self.lbl_empty_notif = _transparent_label("No recent notifications.", "CardSub")
        self._notif_layout.addWidget(self.lbl_empty_notif)
        self._notif_layout.addStretch(1)
        scroll.setWidget(self._notif_host)
        root.addWidget(scroll, 1)

        # Cloud Backup trigger
        self.btn_cloud_backup = QPushButton("  Cloud Backup & Retrieve")
        self.btn_cloud_backup.setObjectName("PrimaryBtn")
        self.btn_cloud_backup.setFixedHeight(36)
        self.btn_cloud_backup.setCursor(Qt.PointingHandCursor)
        self.btn_cloud_backup.clicked.connect(self.cloud_backup_requested.emit)
        root.addWidget(self.btn_cloud_backup)

        self.update_theme_ui(self._current_theme)

    def _handle_close(self) -> None:
        self.set_open(False, animate=True)
        self.close_requested.emit()

    def _on_anim_finished(self) -> None:
        if not self._is_open:
            self.hide()

    def is_open(self) -> bool:
        return self._is_open

    def set_open(self, opened: bool, animate: bool = True) -> None:
        opened = bool(opened)
        self._is_open = opened
        target_w = self._drawer_width if opened else 0
        if opened:
            self.show()
            self.raise_()
        self._anim_min.stop()
        self._anim_max.stop()
        dur = effective_anim_ms(180) if animate else 0
        if dur > 0:
            start_w = self.width() if self.isVisible() else (0 if opened else self._drawer_width)
            for anim in (self._anim_min, self._anim_max):
                anim.setDuration(dur)
                anim.setStartValue(start_w)
                anim.setEndValue(target_w)
                anim.start()
        else:
            self.setMinimumWidth(target_w)
            self.setMaximumWidth(target_w)
            self.setVisible(opened)

    def toggle_open(self, animate: bool = True) -> bool:
        self.set_open(not self._is_open, animate=animate)
        return self._is_open

    def set_active_jobs(self, jobs: Sequence[Dict[str, Any]]) -> None:
        for card in self._job_cards:
            self._queue_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self._job_cards.clear()

        if not jobs:
            self.lbl_empty_queue.setVisible(True)
            return
        self.lbl_empty_queue.setVisible(False)

        for job in jobs:
            job_id = str(job.get("id", ""))
            name = str(job.get("name", job_id or "Job"))
            status = str(job.get("status", "running")).upper()
            pct = job.get("progress", 0)
            card = QFrame(self._queue_host)
            card.setObjectName("Card")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(10, 8, 10, 8)
            lay.setSpacing(2)
            lbl_name = _transparent_label(name, "ActiveJobTitle")
            lbl_meta = _transparent_label(f"{status} • {pct}%", "CardSub")
            lay.addWidget(lbl_name)
            lay.addWidget(lbl_meta)
            self._queue_layout.addWidget(card)
            self._job_cards.append(card)

    def add_notification(self, title: str, message: str = "", level: str = "info") -> None:
        self.lbl_empty_notif.setVisible(False)
        while len(self._notifications) >= self._max_notifications:
            oldest = self._notifications.pop()
            self._notif_layout.removeWidget(oldest)
            oldest.setParent(None)
            oldest.deleteLater()

        card = QFrame(self._notif_host)
        card.setObjectName("ToastCard")
        card.setProperty("level", (level or "info").lower())
        _repolish(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(2)

        stamp = datetime.now().strftime("%H:%M")
        lbl_t = _transparent_label(f"{title}  •  {stamp}", "CardTitle")
        lbl_t.setStyleSheet("font-size: 12px; font-weight: 700; background: transparent; border: none;")
        lay.addWidget(lbl_t)
        if message:
            lbl_m = _transparent_label(message, "CardSub", word_wrap=True)
            lay.addWidget(lbl_m)

        self._notifications.insert(0, card)
        self._notif_layout.insertWidget(0, card)

    def notification_count(self) -> int:
        return len(self._notifications)

    def clear_notifications(self) -> None:
        for card in self._notifications:
            self._notif_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self._notifications.clear()
        self.lbl_empty_notif.setVisible(True)

    def asset_shelf_count(self) -> int:
        return len(self._shelf_cards)

    def set_asset_shelf(self, items: Sequence[Dict[str, Any]]) -> None:
        """Render pinned and recent cross-workspace assets inside the Asset Shelf."""
        self._asset_items = [dict(it) for it in items if isinstance(it, dict) and str(it.get("path") or "").strip()]
        for card in self._shelf_cards:
            self._shelf_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self._shelf_cards.clear()

        if not self._asset_items:
            self.lbl_empty_shelf.setVisible(True)
            return
        self.lbl_empty_shelf.setVisible(False)
        tokens = get_theme_tokens(self._current_theme)

        for entry in self._asset_items:
            path = str(entry.get("path") or "").strip()
            name = str(entry.get("name") or path)
            app_key = str(entry.get("app_key") or "").strip()
            is_pinned = bool(entry.get("pinned", False))
            is_dir = bool(entry.get("is_dir", False))
            spec = get_workspace_spec(app_key) if app_key else None
            icon_name = spec.icon_name if spec is not None else ("folder" if is_dir else "shelf")

            card = QFrame(self._shelf_host)
            card.setObjectName("Card")
            row = QHBoxLayout(card)
            row.setContentsMargins(6, 4, 6, 4)
            row.setSpacing(6)

            open_btn = QPushButton(name, card)
            open_btn.setObjectName("TableActionBtn")
            open_btn.setCursor(Qt.PointingHandCursor)
            open_btn.setToolTip(f"Open in {spec.short_title if spec else 'matching workspace'}\n{path}")
            open_btn.setIcon(get_svg_icon(icon_name, tokens.accent if is_pinned else tokens.text_secondary, 13))
            open_btn.setIconSize(QSize(13, 13))
            open_btn.setStyleSheet("text-align: left; border: none; background: transparent; padding: 2px 4px;")
            open_btn.clicked.connect(lambda _=False, p=path: self.open_asset_requested.emit(p))
            row.addWidget(open_btn, 1)

            pin_btn = QPushButton(card)
            pin_btn.setObjectName("TableActionBtn")
            pin_btn.setFixedSize(22, 22)
            pin_btn.setCursor(Qt.PointingHandCursor)
            pin_btn.setToolTip("Unpin asset" if is_pinned else "Pin asset to top")
            pin_btn.setIcon(get_svg_icon("pin", tokens.accent if is_pinned else tokens.text_muted, 12))
            pin_btn.setIconSize(QSize(12, 12))
            pin_btn.setStyleSheet("border: none; background: transparent; padding: 0px;")
            pin_btn.clicked.connect(lambda _=False, p=path, k=app_key: self.pin_asset_requested.emit(p, k))
            row.addWidget(pin_btn)

            insert_idx = max(0, self._shelf_layout.count() - 1)
            self._shelf_layout.insertWidget(insert_idx, card)
            self._shelf_cards.append(card)

    @staticmethod
    def _extract_local_paths(mime_data) -> List[str]:
        if mime_data is None or not mime_data.hasUrls():
            return []
        paths: List[str] = []
        for url in mime_data.urls():
            local = url.toLocalFile() if hasattr(url, "toLocalFile") else ""
            if local:
                paths.append(os.path.normpath(local))
        return paths

    def dragEnterEvent(self, event) -> None:
        if self._extract_local_paths(event.mimeData()):
            self._shelf_scroll.setProperty("dragOver", True)
            _repolish(self._shelf_scroll)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._shelf_scroll.setProperty("dragOver", False)
        _repolish(self._shelf_scroll)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._shelf_scroll.setProperty("dragOver", False)
        _repolish(self._shelf_scroll)
        paths = self._extract_local_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        for path in paths:
            matches = route_path_to_workspaces(path)
            app_key = matches[0].key if matches else ""
            self.pin_asset_requested.emit(path, app_key)
        event.acceptProposedAction()

    def update_theme_ui(self, theme_name: str) -> None:
        self._current_theme = theme_name or "dark"
        tokens = get_theme_tokens(self._current_theme)
        self._lbl_shelf_icon.setPixmap(render_svg_pixmap("shelf", tokens.accent, 14))
        self.btn_cloud_backup.setIcon(get_svg_icon("cloud", "#FFFFFF", 16))
        self.btn_cloud_backup.setIconSize(QSize(16, 16))
        if self._asset_items:
            self.set_asset_shelf(self._asset_items)


class PopoutWorkspaceWindow(QMainWindow):
    """Detached multi-monitor window hosting a single workspace cleanly until re-docked."""

    redock_requested = Signal(str)

    def __init__(
        self,
        app_key: str,
        title: str,
        workspace_widget: QWidget,
        stylesheet: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.app_key = app_key
        self._workspace_widget = workspace_widget
        self._redocked = False
        self.setWindowTitle(f"{title} — Detached Window (HyperNova Studio)")
        self.resize(1120, 740)
        if stylesheet:
            self.setStyleSheet(stylesheet)

        central = QWidget(self)
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame(central)
        bar.setObjectName("StudioTopBar")
        bar.setFixedHeight(36)
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(12, 4, 12, 4)
        bh.setSpacing(8)
        lbl = _transparent_label(f"Detached Workspace: {title}", "ChipTitle")
        bh.addWidget(lbl, 1)

        btn_dock = QPushButton("↙ Dock Back to Hub")
        btn_dock.setObjectName("HeaderPillBtn")
        btn_dock.setCursor(Qt.PointingHandCursor)
        btn_dock.clicked.connect(self.close)
        bh.addWidget(btn_dock)
        lay.addWidget(bar)

        workspace_widget.setParent(central)
        lay.addWidget(workspace_widget, 1)
        workspace_widget.show()

    def release_workspace(self) -> Optional[QWidget]:
        w = self._workspace_widget
        self._workspace_widget = None  # type: ignore[assignment]
        if w is not None:
            central = self.centralWidget()
            if central is not None and central.layout() is not None:
                central.layout().removeWidget(w)
            w.setParent(None)
        return w

    def closeEvent(self, event) -> None:
        if not self._redocked:
            self._redocked = True
            self.redock_requested.emit(self.app_key)
        super().closeEvent(event)
