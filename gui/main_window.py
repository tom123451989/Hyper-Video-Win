"""Aurora Studio v4 Main Window shell for Hyper Set Tools.

Bootstraps only core DB/scheduler/hardware (deferred probe) and lightweight studio
chrome (`StudioTopBar`, `StudioAppDock`, `WorkspaceTabHost`, `ToastOverlay`,
`ActivityDrawer`, `WelcomeScreen`). All 11 heavy workspaces load lazily on demand
and unmount cleanly with full DB flush on tab close or shutdown.
"""

from __future__ import annotations

import datetime
import json
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.ffmpeg_engine import JobProgress, VideoEngine
from core.hardware import HardwareManager
from core.local_media_server import LocalMediaServer
from core.scheduler import JobScheduler
from gui.about_dialog import AboutDialog
from gui.components import (
    SPACING,
    BannerAlert,
    WorkerTaskRunner,
    set_current_theme,
    sync_theme_selector,
)
from gui.icons import get_svg_icon
from gui.studio_chrome import (
    ActivityDrawer,
    StudioAppDock,
    StudioTopBar,
    ToastOverlay,
    WorkspaceTabHost,
)
from gui.theme import apply_theme_effects, get_theme_stylesheet, get_theme_tokens, is_dark_theme
from gui.welcome_screen import WelcomeScreen
from gui.workspace_registry import (
    WORKSPACE_SPECS,
    WorkspaceSpec,
    get_workspace_spec,
    load_workspace_class,
    resolve_workspace_key,
)


class SchedulerBridge(QObject):
    """Thread-safe Qt signal bridge to marshal callbacks from background workers to the GUI thread."""

    job_started = Signal(str)
    job_progress = Signal(object)
    job_completed = Signal(str, str)
    job_failed = Signal(str, str)
    job_log = Signal(str, str)
    chain_completed = Signal(str, object)


class CommandPaletteDialog(QDialog):
    """Quick keyboard launcher (Ctrl+K) to switch workspaces, workbooks, presets, split pairs, and themes."""

    def __init__(self, actions: List[Tuple[str, str, Callable[[], None]]], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Quick Switcher & Command Palette (Ctrl+K)")
        self.resize(560, 400)
        self._all_actions = list(actions)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)

        lbl = QLabel("Jump to Workspace, Workbook, Preset, Split View, or Command")
        lbl.setStyleSheet("font-size: 14px; font-weight: 700; background: transparent; border: none;")
        layout.addWidget(lbl)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Type to filter (e.g. HyperSheets, Preset, Split, Light, Cloud)...")
        self.search_edit.textChanged.connect(self._populate_list)
        self.search_edit.returnPressed.connect(self.trigger_selected)
        self.search_edit.installEventFilter(self)
        layout.addWidget(self.search_edit)

        self.list_actions = QListWidget()
        self.list_actions.itemActivated.connect(lambda _item: self.trigger_selected())
        layout.addWidget(self.list_actions, 1)

        self._populate_list("")
        self.search_edit.setFocus()

    def eventFilter(self, obj, event):
        if obj is self.search_edit and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Down, Qt.Key_Up) and self.list_actions.count() > 0:
                row = self.list_actions.currentRow()
                nxt = (
                    (row + 1) % self.list_actions.count()
                    if event.key() == Qt.Key_Down
                    else (row - 1) % self.list_actions.count()
                )
                self.list_actions.setCurrentRow(nxt)
                return True
        return super().eventFilter(obj, event)

    def _populate_list(self, query: str) -> None:
        q = (query or "").strip().lower()
        self.list_actions.clear()
        for label, keywords, callback in self._all_actions:
            hay = f"{label} {keywords}".lower()
            if not q or all(part in hay for part in q.split()):
                item = QListWidgetItem(label)
                item.setData(Qt.UserRole, callback)
                self.list_actions.addItem(item)
        if self.list_actions.count() > 0:
            self.list_actions.setCurrentRow(0)

    def trigger_selected(self) -> None:
        item = self.list_actions.currentItem()
        if item is None and self.list_actions.count() > 0:
            item = self.list_actions.item(0)
        if item is None:
            return
        cb = item.data(Qt.UserRole)
        self.accept()
        if callable(cb):
            cb()


class MainWindow(QMainWindow):
    """Aurora Studio lazy-loading shell hosting all 11 workspaces inside `WorkspaceTabHost`."""

    def __init__(self, db_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("Hyper Set Tools - Production Edition")
        self.resize(1240, 800)
        self.setMinimumSize(960, 640)
        self._closing = False
        self._focus_mode = False
        self._telemetry_busy = False

        # Core managers (deferred hardware probe for <300ms boot)
        self.db = JobDatabase(db_path)
        self.local_media_server = LocalMediaServer(db=self.db)
        saved_ff = (self.db.get_setting("ffmpeg_path", "") or "").strip() or None
        saved_fp = (self.db.get_setting("ffprobe_path", "") or "").strip() or None
        self.hardware_mgr = HardwareManager(ffmpeg_bin=saved_ff, db=self.db, defer_probe=True)
        self.video_engine = VideoEngine(ffmpeg_bin=saved_ff, ffprobe_bin=saved_fp, db=self.db)
        concurrency = int(self.db.get_setting("max_concurrent_jobs", "2") or "2")
        self.scheduler = JobScheduler(self.db, self.hardware_mgr, self.video_engine, max_concurrent_jobs=concurrency)

        self.current_theme = (self.db.get_setting("theme", "dark") or "dark").lower()

        # Lazy HyperVideo internal state (allocated only when "hypervideo" is mounted)
        self._hypervideo_mounted = False
        self._hv_container: Optional[QWidget] = None
        self._hv_stack: Optional[QStackedWidget] = None
        self._hv_banner_area: Optional[QVBoxLayout] = None
        self._hv_sub_buttons: List[QPushButton] = []
        self._hv_tab_queue: Any = None
        self._hv_tab_active: Any = None
        self._hv_tab_hardware: Any = None
        self._hv_tab_history: Any = None
        self._hv_tab_settings: Any = None

        # Hidden compatibility theme button synced with current theme
        self._legacy_theme_btn = QPushButton("☀️ Light Mode", self)
        self._legacy_theme_btn.hide()
        self._legacy_theme_btn.clicked.connect(self._toggle_theme)

        self.worker_runner = WorkerTaskRunner(self)

        # Build Aurora Studio Shell Chrome (Zero heavy workspace imports/constructions)
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        outer_layout = QVBoxLayout(central_widget)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self.header_bar = StudioTopBar(self)
        outer_layout.addWidget(self.header_bar)

        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)

        self.dock = StudioAppDock(collapsed=True, parent=self)
        self._load_dock_pins()
        body_row.addWidget(self.dock)

        self.welcome_screen = WelcomeScreen(self.hardware_mgr, db=self.db, parent=self)
        self.tab_host = WorkspaceTabHost(self.welcome_screen, parent=self)
        body_row.addWidget(self.tab_host, 1)

        self.activity_drawer = ActivityDrawer(width=320, parent=self)
        body_row.addWidget(self.activity_drawer)

        outer_layout.addLayout(body_row, 1)

        # Compact 28px Studio Status Bar
        self.status_bar = QFrame(self)
        self.status_bar.setObjectName("StudioStatusBar")
        self.status_bar.setFixedHeight(SPACING["studio_statusbar_height"])
        sb_lay = QHBoxLayout(self.status_bar)
        sb_lay.setContentsMargins(12, 0, 12, 0)
        sb_lay.setSpacing(12)
        self.lbl_status_context = QLabel("Aurora Studio Hub • 11 Local Desktop Suites")
        self.lbl_status_context.setStyleSheet("background: transparent; border: none;")
        sb_lay.addWidget(self.lbl_status_context, 1)
        self.lbl_status_hint = QLabel("Ctrl+K Palette  •  F11 Focus Mode  •  Ctrl+B Toggle Dock")
        self.lbl_status_hint.setStyleSheet("background: transparent; border: none;")
        sb_lay.addWidget(self.lbl_status_hint)
        outer_layout.addWidget(self.status_bar)

        # Non-blocking bottom-right toast overlay
        self.toast_overlay = ToastOverlay(self.tab_host)

        self._wire_shell_signals()
        self._wire_scheduler_callbacks()

        # Global Shortcuts (Ctrl+K Palette, Ctrl+B Dock Toggle, F11 Focus Mode)
        self.shortcut_palette = QShortcut(QKeySequence("Ctrl+K"), self)
        self.shortcut_palette.activated.connect(self.open_command_palette)
        self.shortcut_rail = QShortcut(QKeySequence("Ctrl+B"), self)
        self.shortcut_rail.activated.connect(lambda: self.dock.toggle_collapsed(animate=True))
        self.shortcut_focus = QShortcut(QKeySequence("F11"), self)
        self.shortcut_focus.activated.connect(self.toggle_focus_mode)

        # Startup target & theme
        self._apply_startup_target()
        self.set_theme(self.current_theme)
        self._sync_chrome_state()
        self._update_active_jobs_ui()

        # Async background hardware probe (50ms after boot) + telemetry + crash recovery
        self._hw_boot_timer = QTimer(self)
        self._hw_boot_timer.setSingleShot(True)
        self._hw_boot_timer.timeout.connect(self._refresh_hardware_async)
        self._hw_boot_timer.start(50)

        self.telemetry_timer = QTimer(self)
        self.telemetry_timer.setInterval(2000)
        self.telemetry_timer.timeout.connect(self._poll_telemetry_async)
        self.telemetry_timer.start()
        QTimer.singleShot(350, self._poll_telemetry_async)

        self._recovery_timer = QTimer(self)
        self._recovery_timer.setSingleShot(True)
        self._recovery_timer.timeout.connect(self._check_crash_recovery)
        self._recovery_timer.start(500)

    # ------------------------------------------------------------------
    # Shell Signal Wiring & Chrome Synchronization
    # ------------------------------------------------------------------

    def _wire_shell_signals(self) -> None:
        self.header_bar.home_requested.connect(lambda: self.switch_app("welcome"))
        self.header_bar.tab_selected.connect(self.switch_app)
        self.header_bar.tab_closed.connect(self.close_workspace_tab)
        self.header_bar.split_toggled.connect(self.toggle_split_view)
        self.header_bar.focus_toggled.connect(self.toggle_focus_mode)
        self.header_bar.command_palette_requested.connect(self.open_command_palette)
        self.header_bar.theme_selected.connect(self.set_theme)
        self.header_bar.theme_toggle_requested.connect(self._toggle_theme)
        self.header_bar.about_requested.connect(self._open_context_about)
        self.header_bar.drawer_toggled.connect(self._toggle_activity_drawer)

        self.dock.app_requested.connect(self.switch_app)
        self.dock.pin_toggled.connect(lambda _k: self._save_dock_pins())

        self.welcome_screen.app_selected.connect(self.switch_app)
        self.welcome_screen.file_routed.connect(self._handle_routed_file)
        self.welcome_screen.theme_toggle_requested.connect(self._toggle_theme)
        self.welcome_screen.theme_selected.connect(self.set_theme)
        self.welcome_screen.about_requested.connect(lambda: self.show_about_dialog("Hyper Set Tools"))
        self.welcome_screen.global_db_import_requested.connect(self.prompt_import_global_database)
        self.welcome_screen.global_db_export_db_requested.connect(lambda: self.prompt_export_global_database("db"))
        self.welcome_screen.global_db_export_json_requested.connect(lambda: self.prompt_export_global_database("json"))
        self.welcome_screen.global_db_open_dir_requested.connect(self._open_db_directory)
        self.welcome_screen.cloud_backup_requested.connect(self.open_cloud_backup_dialog)

        self.tab_host.active_changed.connect(lambda _k: self._sync_chrome_state())
        self.tab_host.tabs_changed.connect(lambda _ks: self._sync_chrome_state())
        self.tab_host.split_changed.connect(lambda _on, _pair: self._sync_chrome_state())

        self.activity_drawer.close_requested.connect(lambda: self.header_bar.set_drawer_open(False))
        self.activity_drawer.cloud_backup_requested.connect(self.open_cloud_backup_dialog)
        self.worker_runner.active_count_changed.connect(self._update_active_jobs_ui)

    def _load_dock_pins(self) -> None:
        raw = (self.db.get_setting("studio_pinned_apps", "") or "").strip()
        if not raw:
            return
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                self.dock.set_pinned_keys([str(k) for k in parsed])
                return
        except Exception:
            pass
        self.dock.set_pinned_keys([p.strip() for p in raw.split(",") if p.strip()])

    def _save_dock_pins(self) -> None:
        self.db.set_setting_debounced("studio_pinned_apps", json.dumps(self.dock.pinned_keys()), delay_ms=200)

    def _sync_chrome_state(self) -> None:
        open_specs = [
            get_workspace_spec(k) or k
            for k in self.tab_host.mounted_keys()
        ]
        active_key = self.tab_host.active_key()
        split_keys = self.tab_host.split_keys()

        self.header_bar.sync_open_tabs(open_specs, active_key=active_key, split_keys=split_keys)
        self.header_bar.set_split_active(self.tab_host.is_split_active())
        self.dock.set_active_app(active_key)

        if self.tab_host.is_split_active() and len(split_keys) == 2:
            left_s = get_workspace_spec(split_keys[0])
            right_s = get_workspace_spec(split_keys[1])
            l_name = left_s.short_title if left_s else split_keys[0]
            r_name = right_s.short_title if right_s else split_keys[1]
            self.lbl_status_context.setText(f"Split View: {l_name}  |  {r_name}")
        elif active_key == "welcome":
            self.lbl_status_context.setText("Aurora Studio Hub • Choose a workspace or drop a file")
        else:
            spec = get_workspace_spec(active_key)
            self.lbl_status_context.setText(
                f"{spec.title} — {spec.subtitle}" if spec else active_key
            )

    def _open_context_about(self) -> None:
        active = self.tab_host.active_key()
        spec = get_workspace_spec(active)
        self.show_about_dialog(spec.title if spec else "Hyper Set Tools")

    def _toggle_activity_drawer(self) -> None:
        opened = self.activity_drawer.toggle_open(animate=True)
        self.header_bar.set_drawer_open(opened)

    # ------------------------------------------------------------------
    # Lazy Workspace Mounting & Compatibility @property Proxies
    # ------------------------------------------------------------------

    def _ensure_workspace(self, app_key: str) -> QWidget:
        key = resolve_workspace_key(app_key)
        existing = self.tab_host.get_mounted(key)
        if existing is not None:
            return existing

        if key == "hypervideo":
            return self.tab_host.mount_singleton("hypervideo", self._build_hypervideo_workspace)

        spec = get_workspace_spec(key)
        if spec is None:
            raise KeyError(f"Unknown workspace key: {app_key}")

        def _factory() -> QWidget:
            cls = load_workspace_class(key)
            if cls is None:
                raise RuntimeError(f"Failed to load workspace class for {key}")
            if key == "mp4auto":
                widget = cls(self.hardware_mgr, db=self.db)
            elif key in ("vl1", "loop100"):
                widget = cls(db=self.db, media_server=self.local_media_server)
            else:
                widget = cls(db=self.db)
            self._wire_workspace_signals(key, widget, spec)
            return widget

        return self.tab_host.mount_singleton(key, _factory)

    def _wire_workspace_signals(self, _key: str, widget: QWidget, spec: WorkspaceSpec) -> None:
        if hasattr(widget, "switch_home_requested"):
            widget.switch_home_requested.connect(lambda: self.switch_app("welcome"))
        if hasattr(widget, "switch_app_requested"):
            widget.switch_app_requested.connect(self.switch_app)
        if hasattr(widget, "theme_toggle_requested"):
            widget.theme_toggle_requested.connect(self._toggle_theme)
        if hasattr(widget, "theme_selected"):
            widget.theme_selected.connect(self.set_theme)
        if hasattr(widget, "about_requested"):
            widget.about_requested.connect(lambda t=spec.title: self.show_about_dialog(t))

        if hasattr(widget, "update_theme_ui"):
            widget.update_theme_ui(self.current_theme)
        elif hasattr(widget, "set_theme"):
            widget.set_theme(self.current_theme)

    def _build_hypervideo_workspace(self) -> QWidget:
        from gui.tab_active import TabActive
        from gui.tab_hardware import TabHardware
        from gui.tab_history import TabHistory
        from gui.tab_queue import TabQueue
        from gui.tab_settings import TabSettings

        container = QWidget()
        root = QVBoxLayout(container)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Compact segmented top pill bar (replaces v3 240px sidebar)
        seg_bar = QFrame(container)
        seg_bar.setObjectName("StudioTopBar")
        seg_bar.setFixedHeight(40)
        seg_lay = QHBoxLayout(seg_bar)
        seg_lay.setContentsMargins(12, 4, 12, 4)
        seg_lay.setSpacing(6)

        sub_items = [
            ("Queue & New Job", "hypervideo", 0),
            ("Active Processing", "check", 1),
            ("Multi-GPU & Hardware", "settings", 2),
            ("History & Analytics", "folder", 3),
            ("Settings & Diagnostics", "settings", 4),
        ]
        self._hv_sub_buttons.clear()
        tokens = get_theme_tokens(self.current_theme)
        for label, icon_name, idx in sub_items:
            btn = QPushButton(label, seg_bar)
            btn.setObjectName("CategoryPill")
            btn.setCheckable(True)
            btn.setChecked(idx == 0)
            btn.setProperty("active", idx == 0)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setIcon(get_svg_icon(icon_name, tokens.accent if idx == 0 else tokens.text_muted, 14))
            btn.setIconSize(QSize(14, 14))
            btn.clicked.connect(lambda _=False, i=idx: self._navigate_to(i))
            self._hv_sub_buttons.append(btn)
            seg_lay.addWidget(btn)
        seg_lay.addStretch(1)
        root.addWidget(seg_bar)

        self._hv_banner_area = QVBoxLayout()
        self._hv_banner_area.setContentsMargins(16, 10, 16, 0)
        self._hv_banner_area.setSpacing(8)
        root.addLayout(self._hv_banner_area)

        self._hv_stack = QStackedWidget(container)
        self._hv_tab_queue = TabQueue(self.db, self.hardware_mgr)
        self._hv_tab_active = TabActive(self.db)
        self._hv_tab_hardware = TabHardware(self.hardware_mgr, self.db)
        self._hv_tab_history = TabHistory(self.db)
        self._hv_tab_settings = TabSettings(self.db)

        self._hv_stack.addWidget(self._hv_tab_queue)
        self._hv_stack.addWidget(self._hv_tab_active)
        self._hv_stack.addWidget(self._hv_tab_hardware)
        self._hv_stack.addWidget(self._hv_tab_history)
        self._hv_stack.addWidget(self._hv_tab_settings)
        root.addWidget(self._hv_stack, 1)

        # Wire HyperVideo tab signals
        self._hv_tab_queue.job_created.connect(self._on_job_created)
        self._hv_tab_queue.pause_requested.connect(self.scheduler.pause_job)
        self._hv_tab_queue.resume_requested.connect(self.scheduler.resume_job)
        self._hv_tab_queue.cancel_requested.connect(self.scheduler.cancel_job)
        self._hv_tab_queue.retry_requested.connect(self._retry_job)
        self._hv_tab_queue.delete_requested.connect(self._delete_job)
        self._hv_tab_queue.inspect_requested.connect(self._inspect_job)

        self._hv_tab_active.pause_clicked.connect(self.scheduler.pause_job)
        self._hv_tab_active.resume_clicked.connect(self.scheduler.resume_job)
        self._hv_tab_active.cancel_clicked.connect(self.scheduler.cancel_job)
        self._hv_tab_active.new_job_clicked.connect(lambda: self._navigate_to(0))
        self._hv_tab_active.retry_clicked.connect(self._retry_job)

        self._hv_tab_history.job_deleted.connect(self._on_history_job_deleted)
        self._hv_tab_history.history_cleared.connect(self._on_history_cleared)

        self._hv_tab_settings.theme_changed.connect(self.set_theme)
        self._hv_tab_settings.settings_saved.connect(self._apply_saved_settings)
        self._hv_tab_settings.global_db_import_requested.connect(self.prompt_import_global_database)
        self._hv_tab_settings.global_db_export_requested.connect(lambda: self.prompt_export_global_database("db"))

        self._hv_tab_hardware.set_worker_runner(self.worker_runner)

        def _open_hv_file(path: str) -> None:
            if not path or not os.path.isfile(path):
                return
            self._navigate_to(0)
            if self._hv_tab_queue is not None:
                if hasattr(self._hv_tab_queue, "set_selected_input_files"):
                    self._hv_tab_queue.set_selected_input_files([path])
                else:
                    self._hv_tab_queue.input_edit.setText(path)
                    self._hv_tab_queue._on_file_selected(path)

        container.open_file = _open_hv_file  # type: ignore[attr-defined]
        self._hv_container = container
        self._hypervideo_mounted = True
        self._sync_hypervideo_theme()
        return container

    def _sync_hypervideo_theme(self) -> None:
        if not self._hypervideo_mounted:
            return
        tokens = get_theme_tokens(self.current_theme)
        icon_names = ("hypervideo", "check", "settings", "folder", "settings")
        active_idx = self._hv_stack.currentIndex() if self._hv_stack is not None else 0
        for idx, btn in enumerate(self._hv_sub_buttons):
            active = idx == active_idx
            btn.setChecked(active)
            btn.setProperty("active", active)
            btn.setIcon(get_svg_icon(icon_names[idx], tokens.accent if active else tokens.text_muted, 14))
            st = btn.style()
            if st is not None:
                st.unpolish(btn)
                st.polish(btn)

        if self._hv_tab_settings is not None and hasattr(self._hv_tab_settings, "combo_theme"):
            sync_theme_selector(self._hv_tab_settings.combo_theme, self.current_theme)
        if self._hv_tab_queue is not None:
            self._hv_tab_queue.reload_from_db()
            self._hv_tab_queue._update_forecast()
        if self._hv_tab_hardware is not None:
            for g in (
                self._hv_tab_hardware.gauge_enc,
                self._hv_tab_hardware.gauge_gpu,
                self._hv_tab_hardware.gauge_vram,
                self._hv_tab_hardware.gauge_cpu,
                self._hv_tab_hardware.gauge_ram,
            ):
                g.apply_theme(self.current_theme)
            self._hv_tab_hardware.refresh_devices_table()
        if self._hv_tab_history is not None:
            self._hv_tab_history.refresh_history()

    # Legacy compatibility lazy properties
    @property
    def hypervideo_container(self) -> QWidget:
        return self._ensure_workspace("hypervideo")

    @property
    def stack(self) -> QStackedWidget:
        self._ensure_workspace("hypervideo")
        return self._hv_stack

    @property
    def banner_area(self) -> QVBoxLayout:
        self._ensure_workspace("hypervideo")
        return self._hv_banner_area

    @property
    def tab_queue(self):
        self._ensure_workspace("hypervideo")
        return self._hv_tab_queue

    @property
    def tab_active(self):
        self._ensure_workspace("hypervideo")
        return self._hv_tab_active

    @property
    def tab_hardware(self):
        self._ensure_workspace("hypervideo")
        return self._hv_tab_hardware

    @property
    def tab_history(self):
        self._ensure_workspace("hypervideo")
        return self._hv_tab_history

    @property
    def tab_settings(self):
        self._ensure_workspace("hypervideo")
        return self._hv_tab_settings

    @property
    def mp4auto_workspace(self):
        return self._ensure_workspace("mp4auto")

    @property
    def renamer_workspace(self):
        return self._ensure_workspace("renamer")

    @property
    def textwriter_workspace(self):
        return self._ensure_workspace("textwriter")

    @property
    def mantra_workspace(self):
        return self._ensure_workspace("mantrajaap")

    @property
    def spreadsheet_workspace(self):
        return self._ensure_workspace("spreadsheet")

    @property
    def hyper_mantra_workspace(self):
        return self._ensure_workspace("mc6")

    @property
    def vl1_workspace(self):
        return self._ensure_workspace("vl1")

    @property
    def pdf_workspace(self):
        return self._ensure_workspace("pdfviewer4")

    @property
    def image_grid_workspace(self):
        return self._ensure_workspace("500i")

    @property
    def loop100_workspace(self):
        return self._ensure_workspace("loop100")

    @property
    def btn_theme_toggle(self) -> QPushButton:
        return self._legacy_theme_btn

    # ------------------------------------------------------------------
    # Navigation, Split View, Focus Mode & Drop Routing
    # ------------------------------------------------------------------

    def switch_app(self, app_key: str, initial_file: str = "") -> Optional[QWidget]:
        key = resolve_workspace_key(app_key) or "welcome"
        if key in ("welcome", "home"):
            w = self.tab_host.activate("welcome")
            self.welcome_screen.refresh_recent_strip(self.db)
            self._sync_chrome_state()
            return w

        if get_workspace_spec(key) is None:
            return None

        widget = self._ensure_workspace(key)
        if initial_file and hasattr(widget, "open_file"):
            widget.open_file(initial_file)
        self.tab_host.activate(key)
        self.db.set_setting("last_active_app", key)
        self._sync_chrome_state()
        return widget

    def _handle_routed_file(self, app_key: str, file_path: str) -> None:
        w = self.switch_app(app_key, initial_file=file_path)
        if w is not None:
            spec = get_workspace_spec(app_key)
            name = os.path.basename(file_path) if file_path else (spec.short_title if spec else app_key)
            self.toast_overlay.show_toast(
                f"Opened in {spec.short_title if spec else app_key}",
                name,
                level="info",
                duration_ms=2600,
            )

    def _reset_hypervideo_refs(self) -> None:
        self._hypervideo_mounted = False
        self._hv_container = None
        self._hv_stack = None
        self._hv_banner_area = None
        self._hv_sub_buttons.clear()
        self._hv_tab_queue = None
        self._hv_tab_active = None
        self._hv_tab_hardware = None
        self._hv_tab_history = None
        self._hv_tab_settings = None

    def close_workspace_tab(self, app_key: str) -> bool:
        key = resolve_workspace_key(app_key)
        widget = self.tab_host.get_mounted(key)
        if widget is None:
            return False
        closed = self.tab_host.close_tab(key)
        if closed and key == "hypervideo":
            self._reset_hypervideo_refs()
        self._sync_chrome_state()
        return closed

    def toggle_split_view(self) -> bool:
        if self.tab_host.is_split_active():
            self.tab_host.disable_split()
            self.header_bar.set_split_active(False)
            self._sync_chrome_state()
            return False

        mounted = self.tab_host.mounted_keys()
        if len(mounted) < 2:
            self.header_bar.set_split_active(False)
            self.toast_overlay.show_toast(
                "Split View",
                "Open at least two workspaces to view them side-by-side.",
                level="info",
                duration_ms=3000,
            )
            return False

        active = self.tab_host.active_key()
        right = active if active in mounted else mounted[-1]
        left = next((k for k in reversed(mounted) if k != right), mounted[0])
        ok = self.tab_host.enable_split(left, right)
        self.header_bar.set_split_active(ok)
        self._sync_chrome_state()
        return ok

    def open_split_pair(self, left_key: str, right_key: str) -> bool:
        l_key = resolve_workspace_key(left_key)
        r_key = resolve_workspace_key(right_key)
        self._ensure_workspace(l_key)
        self._ensure_workspace(r_key)
        ok = self.tab_host.enable_split(l_key, r_key)
        self.header_bar.set_split_active(ok)
        self._sync_chrome_state()
        return ok

    def toggle_focus_mode(self) -> bool:
        self._focus_mode = not self._focus_mode
        if self._focus_mode:
            self.dock.hide()
            self.status_bar.hide()
            if self.activity_drawer.is_open():
                self.activity_drawer.set_open(False, animate=False)
                self.header_bar.set_drawer_open(False)
        else:
            self.dock.show()
            self.status_bar.show()
        self.header_bar.set_focus_active(self._focus_mode)
        return self._focus_mode

    def _navigate_to(self, index: int) -> None:
        self.switch_app("hypervideo")
        if self._hv_stack is not None:
            self._hv_stack.setCurrentIndex(index)
        self._sync_hypervideo_theme()

    # ------------------------------------------------------------------
    # Global Database Backup, Import & Live Multi-App Reload
    # ------------------------------------------------------------------

    def _open_db_directory(self) -> None:
        from core.process_utils import open_path

        db_dir = os.path.dirname(self.db.db_path)
        if os.path.exists(db_dir):
            open_path(db_dir)

    def flush_all_workspaces_to_db(self) -> None:
        """Persist pending edits for currently mounted workspaces + debounced DB writes."""
        for key in list(self.tab_host.mounted_keys()):
            w = self.tab_host.get_mounted(key)
            if w is None:
                continue
            try:
                if key in ("mp4auto", "renamer", "textwriter") and hasattr(w, "_save_settings"):
                    w._save_settings()
                elif key in ("mantrajaap", "spreadsheet") and hasattr(w, "save_now"):
                    w.save_now()
                elif hasattr(w, "flush_state_to_db"):
                    w.flush_state_to_db()
                elif hasattr(w, "flush_to_db"):
                    w.flush_to_db()
            except Exception:
                pass
        if hasattr(self, "db"):
            self.db.flush_pending_settings()

    def reload_all_from_db(self) -> None:
        """Reload theme, settings, and currently mounted workspaces live from DB."""
        self._apply_saved_settings()
        saved_theme = (self.db.get_setting("theme", "dark") or "dark").lower()
        self.set_theme(saved_theme)
        if self._hypervideo_mounted:
            if self._hv_tab_settings is not None:
                self._hv_tab_settings.reload_from_db()
            if self._hv_tab_queue is not None:
                self._hv_tab_queue.reload_from_db()
            if self._hv_tab_history is not None:
                self._hv_tab_history.refresh_history()
        for key in list(self.tab_host.mounted_keys()):
            if key == "hypervideo":
                continue
            w = self.tab_host.get_mounted(key)
            if w is not None and hasattr(w, "reload_from_db"):
                w.reload_from_db()
        self.welcome_screen.refresh_recent_strip(self.db)
        self._update_active_jobs_ui()

    def export_global_database_file(self, dest_path: str) -> dict:
        self.flush_all_workspaces_to_db()
        if dest_path.lower().endswith(".json"):
            self.db.export_global_json(dest_path)
            return self.db.get_table_counts()
        return self.db.export_global_db(dest_path)

    def import_global_database_file(self, src_path: str, merge_mode: str = "replace") -> dict:
        for key in ("textwriter", "mantrajaap", "spreadsheet", "mc6"):
            w = self.tab_host.get_mounted(key)
            if w is not None and hasattr(w, "_save_timer"):
                w._save_timer.stop()
        res = self.db.import_global_database(src_path, merge_mode=merge_mode)
        self.reload_all_from_db()
        return res

    def prompt_export_global_database(self, default_ext: str = "db") -> None:
        stamp = datetime.date.today().isoformat()
        ext = "json" if default_ext == "json" else "db"
        default_name = f"HyperSetTools_GlobalBackup_{stamp}.{ext}"
        flt = "SQLite Database (*.db);;Global JSON Backup (*.json)"
        sel_default = "Global JSON Backup (*.json)" if ext == "json" else "SQLite Database (*.db)"
        path, sel_flt = QFileDialog.getSaveFileName(
            self, "Export Global Database (All 11 Apps)", default_name, flt, sel_default
        )
        if not path:
            return
        if "JSON" in sel_flt and not path.lower().endswith(".json"):
            path += ".json"
        elif "SQLite" in sel_flt and "." not in os.path.basename(path):
            path += ".db"
        try:
            counts = self.export_global_database_file(path)
            QMessageBox.information(
                self,
                "Global Database Exported",
                f"Exported complete backup for all 11 apps to:\n{path}\n\n"
                f"• Video Jobs: {counts.get('jobs', 0)}\n"
                f"• Spreadsheets: {counts.get('spreadsheets', 0)}\n"
                f"• App Settings / Drafts / States: {counts.get('app_settings', 0)}",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

    def prompt_import_global_database(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Global Database Backup (All 11 Apps)",
            "",
            "Hyper Set Tools Backups (*.db *.sqlite *.sqlite3 *.json);;"
            "SQLite Database (*.db *.sqlite *.sqlite3);;Global JSON Backup (*.json);;All Files (*.*)",
        )
        if not path:
            return
        try:
            info = self.db.inspect_global_backup(path)
        except Exception as exc:
            QMessageBox.warning(self, "Invalid Database File", str(exc))
            return

        c = info["counts"]
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Import Global Database")
        box.setText(
            f"Verified {info['format'].upper()} backup:\n\"{os.path.basename(path)}\"\n\n"
            f"• Video Jobs: {c.get('jobs', 0)}\n"
            f"• Spreadsheets (HyperSheets Grid): {c.get('spreadsheets', 0)}\n"
            f"• Settings / Mantra / Grid / Viewer States: {c.get('app_settings', 0)} records\n\n"
            "Choose how to import this database across all 11 apps "
            "(an automatic pre-import safety backup of your current DB will be created first):"
        )
        btn_replace = box.addButton("Replace All Apps Data", QMessageBox.AcceptRole)
        btn_merge = box.addButton("Merge With Existing Data", QMessageBox.ActionRole)
        btn_cancel = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(btn_replace)
        box.exec()

        clicked = box.clickedButton()
        if clicked == btn_cancel or clicked is None:
            return
        mode = "merge" if clicked == btn_merge else "replace"
        try:
            res = self.import_global_database_file(path, merge_mode=mode)
            rc = res["counts"]
            QMessageBox.information(
                self,
                "Global Database Imported",
                f"Successfully imported ({mode.upper()}) and reloaded all 11 apps!\n\n"
                f"• Video Jobs: {rc.get('jobs', 0)}\n"
                f"• Spreadsheets: {rc.get('spreadsheets', 0)}\n"
                f"• App Settings / States: {rc.get('app_settings', 0)}\n\n"
                f"Safety backup saved at:\n{res.get('safety_backup', '')}",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))

    def _apply_saved_settings(self) -> None:
        from core.process_utils import find_ffmpeg_binary

        ff = (self.db.get_setting("ffmpeg_path", "") or "").strip() or find_ffmpeg_binary("ffmpeg")
        fp = (self.db.get_setting("ffprobe_path", "") or "").strip() or find_ffmpeg_binary("ffprobe")
        conc = int(self.db.get_setting("max_concurrent_jobs", "2") or "2")
        def_out = (self.db.get_setting("default_output_dir", "") or "").strip()

        self.video_engine.ffmpeg_bin = ff
        self.video_engine.ffprobe_bin = fp
        self.video_engine.verifier.ffmpeg_bin = ff
        self.video_engine.verifier.ffprobe_bin = fp
        self.hardware_mgr.ffmpeg_bin = ff
        self.scheduler.set_max_concurrent_jobs(conc)

        mp4 = self.tab_host.get_mounted("mp4auto")
        if mp4 is not None and hasattr(mp4, "engine"):
            mp4.engine.ffmpeg_bin = ff
            mp4.engine.ffprobe_bin = fp
            mp4.engine.video_engine.ffmpeg_bin = ff
            mp4.engine.video_engine.ffprobe_bin = fp
            mp4.engine.video_engine.verifier.ffmpeg_bin = ff
            mp4.engine.video_engine.verifier.ffprobe_bin = fp

        if (
            self._hypervideo_mounted
            and self._hv_tab_queue is not None
            and def_out
            and os.path.isdir(def_out)
            and not self._hv_tab_queue.output_edit.text().strip()
        ):
            self._hv_tab_queue.output_edit.setText(def_out)

    # ------------------------------------------------------------------
    # Theme Management
    # ------------------------------------------------------------------

    def _toggle_theme(self) -> None:
        new_theme = "dark" if self.current_theme in ("light", "neumorphism") else "light"
        self.set_theme(new_theme)

    def set_theme(self, theme_name: str) -> None:
        self.current_theme = (theme_name or "dark").lower()
        self.db.set_setting("theme", self.current_theme)
        set_current_theme(self.current_theme)
        self.setStyleSheet(get_theme_stylesheet(self.current_theme))
        apply_theme_effects(self, self.current_theme)

        light = not is_dark_theme(self.current_theme)
        self._legacy_theme_btn.setText("🌙 Dark Mode" if light else "☀️ Light Mode")

        self.header_bar.update_theme_ui(self.current_theme)
        self.dock.update_theme_ui(self.current_theme)
        self.toast_overlay.update_theme_ui(self.current_theme)
        self.activity_drawer.update_theme_ui(self.current_theme)
        self.welcome_screen.update_theme_ui(self.current_theme)

        for key in list(self.tab_host.mounted_keys()):
            if key == "hypervideo":
                self._sync_hypervideo_theme()
                continue
            w = self.tab_host.get_mounted(key)
            if w is None:
                continue
            if hasattr(w, "update_theme_ui"):
                w.update_theme_ui(self.current_theme)
            elif hasattr(w, "set_theme"):
                w.set_theme(self.current_theme)

    def _apply_startup_target(self) -> None:
        target = (self.db.get_setting("startup_target", "welcome") or "welcome").lower()
        if target == "last":
            target = (self.db.get_setting("last_active_app", "welcome") or "welcome").lower()
        norm = resolve_workspace_key(target)
        if get_workspace_spec(norm) is not None:
            self.switch_app(norm)
        else:
            self.tab_host.activate("welcome")

    # ------------------------------------------------------------------
    # Command Palette, About & Cloud Backup Dialogs
    # ------------------------------------------------------------------

    def build_command_palette(self) -> CommandPaletteDialog:
        actions: List[Tuple[str, str, Callable[[], None]]] = [
            ("Welcome Hub (All 11 Apps)", "home welcome hub portal", lambda: self.switch_app("welcome")),
        ]
        for spec in WORKSPACE_SPECS:
            actions.append(
                (
                    f"{spec.title} ({spec.short_title})",
                    f"{spec.key} {spec.category} {spec.subtitle} {' '.join(spec.extensions)}",
                    lambda k=spec.key: self.switch_app(k),
                )
            )

        # Recent spreadsheets / workbooks
        try:
            from core.spreadsheet_engine import list_workbooks_from_db

            for wb in list_workbooks_from_db(self.db)[:8]:
                wb_name = wb.get("name", "Workbook")
                wb_id = wb.get("id", "")
                actions.append(
                    (
                        f"Workbook: {wb_name}",
                        f"spreadsheet hypersheets workbook recent {wb_name}",
                        lambda wid=wb_id: self._open_workbook_from_palette(wid),
                    )
                )
        except Exception:
            pass

        # Saved HyperVideo encoding presets & Renamer Auto-Chain presets
        try:
            for preset in self.db.list_video_presets()[:8]:
                p_name = preset.get("name", "Preset")
                p_id = preset.get("id", "")
                actions.append(
                    (
                        f"Video Preset: {p_name}",
                        f"hypervideo preset encoding speedup {p_name}",
                        lambda pid=p_id: self._apply_preset_from_palette(pid),
                    )
                )
        except Exception:
            pass

        try:
            from core.renamer_engine import RenamerEngine

            for r_preset in RenamerEngine.load_presets(self.db)[:8]:
                r_name = str(r_preset.get("name", "")).strip()
                if not r_name:
                    continue
                actions.append(
                    (
                        f"Auto-Chain Renamer Preset: {r_name}",
                        f"hypervideo chain renamer preset auto-rename {r_name}",
                        lambda rn=r_name: self._configure_chain_from_palette("renamer_preset", rn),
                    )
                )
        except Exception:
            pass

        actions.extend(
            [
                (
                    "HyperVideo Auto-Chain: Auto-Rename Output (Renamer)",
                    "hypervideo chain renamer auto-rename output",
                    lambda: self._configure_chain_from_palette("renamer_preset"),
                ),
                (
                    "HyperVideo Auto-Chain: Send to MP4Auto Folder",
                    "hypervideo chain mp4auto folder drop merge",
                    lambda: self._configure_chain_from_palette("mp4auto_drop"),
                ),
            ]
        )

        # Split View pairs & Studio actions
        actions.extend(
            [
                ("Toggle Split View (Active Tabs)", "split dual side by side", self.toggle_split_view),
                (
                    "Split View: HyperSheets + Text Writer",
                    "split pair sheets notes markdown",
                    lambda: self.open_split_pair("spreadsheet", "textwriter"),
                ),
                (
                    "Split View: HyperVideo + MP4Auto",
                    "split pair video ffmpeg mp4auto",
                    lambda: self.open_split_pair("hypervideo", "mp4auto"),
                ),
                (
                    "Split View: MP4 Grid + 100x Audio",
                    "split pair vl1 loop100 media",
                    lambda: self.open_split_pair("vl1", "loop100"),
                ),
                ("Toggle Focus Mode (F11)", "focus zen distraction free dock", self.toggle_focus_mode),
                ("HyperVideo Settings & Diagnostics", "settings preferences config", lambda: self._navigate_to(4)),
                ("Theme: Dark Fluent", "theme dark fluent", lambda: self.set_theme("dark")),
                ("Theme: Light Fluent", "theme light fluent", lambda: self.set_theme("light")),
                ("Theme: Liquid Glass", "theme glass aero", lambda: self.set_theme("liquid_glass")),
                ("Theme: Neumorphism Soft-UI", "theme neumorphism soft", lambda: self.set_theme("neumorphism")),
                ("Global DB: Export SQLite Backup (.db)", "backup export db global", lambda: self.prompt_export_global_database("db")),
                ("Global DB: Export JSON Backup (.json)", "backup export json global", lambda: self.prompt_export_global_database("json")),
                ("Global DB: Import Backup...", "restore import merge replace", self.prompt_import_global_database),
                (
                    "Cloud Backup & Retrieve (Google Drive / Dropbox / OneDrive)",
                    "cloud sync google drive dropbox onedrive webdav backup retrieve",
                    self.open_cloud_backup_dialog,
                ),
                ("About, Docs & Check Updates", "about help docs update", lambda: self.show_about_dialog("Hyper Set Tools")),
            ]
        )
        dlg = CommandPaletteDialog(actions, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        return dlg

    def _open_workbook_from_palette(self, workbook_id: str) -> None:
        ws = self.switch_app("spreadsheet")
        if ws is not None and workbook_id and hasattr(ws, "open_workbook_by_id"):
            ws.open_workbook_by_id(workbook_id)

    def _apply_preset_from_palette(self, preset_id: str) -> None:
        self._navigate_to(0)
        if self._hv_tab_queue is not None and preset_id:
            self._hv_tab_queue.apply_preset_by_id(preset_id)

    def _configure_chain_from_palette(self, action: str, preset_name: str = "") -> None:
        self._navigate_to(0)
        if self._hv_tab_queue is None:
            return
        self._hv_tab_queue.reload_chain_presets()
        idx = self._hv_tab_queue.combo_chain_action.findData(action)
        if idx >= 0:
            self._hv_tab_queue.combo_chain_action.setCurrentIndex(idx)
        if action == "renamer_preset" and preset_name:
            p_idx = self._hv_tab_queue.combo_chain_preset.findData(preset_name)
            if p_idx >= 0:
                self._hv_tab_queue.combo_chain_preset.setCurrentIndex(p_idx)

    def open_command_palette(self) -> None:
        dlg = self.build_command_palette()
        dlg.exec()

    def show_about_dialog(self, active_app: str = "Hyper Set Tools") -> None:
        dlg = AboutDialog(self.hardware_mgr, active_app=active_app, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec()

    def build_cloud_backup_dialog(self) -> "CloudBackupDialog":
        from gui.cloud_backup_dialog import CloudBackupDialog

        def _stage_export(dest_path: str, fmt: str) -> None:
            self.flush_all_workspaces_to_db()
            if (fmt or "db").lower() == "json":
                self.db.export_global_json(dest_path)
            else:
                self.db.export_global_db(dest_path)

        dlg = CloudBackupDialog(
            db=self.db,
            stage_export_fn=_stage_export,
            import_file_fn=self.import_global_database_file,
            worker_runner=self.worker_runner,
            parent=self,
        )
        dlg.setStyleSheet(self.styleSheet())
        return dlg

    def open_cloud_backup_dialog(self) -> None:
        dlg = self.build_cloud_backup_dialog()
        dlg.exec()

    # ------------------------------------------------------------------
    # Scheduler Callbacks, Active Jobs & Telemetry
    # ------------------------------------------------------------------

    def _wire_scheduler_callbacks(self) -> None:
        self.bridge = SchedulerBridge(self)
        self.bridge.job_started.connect(self._handle_job_start)
        self.bridge.job_progress.connect(self._handle_job_progress)
        self.bridge.job_completed.connect(self._handle_job_done)
        self.bridge.job_failed.connect(self._handle_job_fail)
        self.bridge.job_log.connect(self._handle_job_log)
        self.bridge.chain_completed.connect(self._handle_chain_completed)

        self.scheduler.on_job_started = self.bridge.job_started.emit
        self.scheduler.on_job_progress = self.bridge.job_progress.emit
        self.scheduler.on_job_completed = self.bridge.job_completed.emit
        self.scheduler.on_job_failed = self.bridge.job_failed.emit
        self.scheduler.on_log = self.bridge.job_log.emit
        self.scheduler.on_chain_completed = self.bridge.chain_completed.emit

    def _update_active_jobs_ui(self, worker_count: Optional[int] = None) -> None:
        try:
            jobs = [
                j
                for j in self.db.get_all_jobs()
                if j.get("status") in ("queued", "running", "speeding_up", "joining")
            ]
        except Exception:
            jobs = []
        w_cnt = self.worker_runner.active_count if worker_count is None else worker_count
        self.header_bar.set_active_jobs(len(jobs) + max(0, int(w_cnt)))
        self.activity_drawer.set_active_jobs(jobs)

    def _handle_job_log(self, job_id: str, line: str) -> None:
        if self._closing:
            return
        if self._hypervideo_mounted and self._hv_tab_active is not None:
            self._hv_tab_active.append_log(job_id, line)

    def _on_job_created(self, job_id: str, start_immediately: bool) -> None:
        if self._closing:
            return
        self.scheduler.queue_job(job_id)
        self._update_active_jobs_ui()
        if not self._hypervideo_mounted:
            return
        if start_immediately:
            self._navigate_to(1)
            self._hv_tab_active.set_active_job(job_id)
        else:
            self._hv_tab_queue.refresh_queue()

    def _handle_job_start(self, job_id: str) -> None:
        if self._closing:
            return
        self._update_active_jobs_ui()
        if self._hypervideo_mounted:
            self._hv_tab_queue.refresh_queue()
            self._hv_tab_active.set_active_job(job_id)

    def _handle_job_progress(self, prog: JobProgress) -> None:
        if self._closing:
            return
        if self._hypervideo_mounted:
            self._hv_tab_active.update_progress(prog)
            self._hv_tab_queue.refresh_queue()

    @staticmethod
    def _open_containing_folder(path: str) -> None:
        if not path:
            return
        from core.process_utils import open_path

        folder = path if os.path.isdir(path) else os.path.dirname(path)
        if folder and os.path.isdir(folder):
            open_path(folder)

    def _handle_job_done(self, job_id: str, out_file: str) -> None:
        if self._closing:
            return
        self._update_active_jobs_ui()
        base_name = os.path.basename(out_file) if out_file else job_id
        self.activity_drawer.add_notification("Video Completed", f"Saved {base_name}", level="success")

        self.toast_overlay.show_toast(
            "Video Processing Completed",
            f"Verified output: {base_name}",
            level="success",
            action_label="Open Folder" if out_file else "",
            on_action=(lambda p=out_file: self._open_containing_folder(p)) if out_file else None,
        )
        self.welcome_screen.refresh_recent_strip(self.db)

        if self._hypervideo_mounted:
            self._hv_tab_queue.refresh_queue()
            self._hv_tab_active.set_job_completed(job_id, out_file)
            self._hv_tab_history.refresh_history()
            banner = BannerAlert(
                title="Video Processing Completed!",
                message=f"Output verified and saved: {base_name}",
                level="info",
            )
            self._hv_banner_area.addWidget(banner)

        pending = any(j.get("status") in ("queued", "running") for j in self.db.get_all_jobs())
        if not pending:
            post_action = (self.db.get_setting("post_queue_action", "none") or "none").lower()
            if post_action == "notify":
                QApplication.beep()
            elif post_action == "open_folder" and out_file:
                self._open_containing_folder(out_file)

    def _handle_chain_completed(self, job_id: str, metadata: Any) -> None:
        if self._closing or not isinstance(metadata, dict):
            return
        action = str(metadata.get("action") or "")
        err = str(metadata.get("error") or "").strip()
        summary = str(metadata.get("summary") or err or "Auto-chain finished.").strip()
        target_path = str(metadata.get("renamed_to") or metadata.get("copied_to") or "").strip()

        if err:
            level = "warning"
            title = "Auto-Chain Warning"
        elif action == "renamer_preset":
            level = "success"
            title = "Auto-Chain: Renamed Output"
        elif action == "mp4auto_drop":
            level = "success"
            title = "Auto-Chain: Sent to MP4Auto"
        else:
            level = "info"
            title = "Auto-Chain Completed"

        self.activity_drawer.add_notification(title, summary, level=level)
        self.toast_overlay.show_toast(
            title,
            summary,
            level=level,
            action_label="Open Folder" if target_path else "",
            on_action=(lambda p=target_path: self._open_containing_folder(p)) if target_path else None,
        )

        if self._hypervideo_mounted:
            if self._hv_tab_queue is not None:
                self._hv_tab_queue.refresh_queue()
            if self._hv_tab_history is not None:
                self._hv_tab_history.refresh_history()

        mounted = self.tab_host.mounted_keys()
        if action == "renamer_preset" and "renamer" in mounted:
            rn = self.tab_host.get_mounted("renamer")
            if rn is not None:
                rn_folder = str(getattr(rn, "folder", "") or "").strip()
                same_folder = bool(
                    target_path
                    and rn_folder
                    and os.path.normcase(os.path.abspath(rn_folder))
                    == os.path.normcase(os.path.abspath(os.path.dirname(target_path)))
                )
                if hasattr(rn, "reload_from_db"):
                    rn.reload_from_db()
                if same_folder:
                    rn.folder = rn_folder
                    if hasattr(rn, "folder_edit"):
                        rn.folder_edit.setText(rn_folder)
                    if hasattr(rn, "reload_folder"):
                        rn.reload_folder()
        elif action == "mp4auto_drop" and "mp4auto" in mounted:
            mp4 = self.tab_host.get_mounted("mp4auto")
            if mp4 is not None:
                if hasattr(mp4, "reload_from_db"):
                    mp4.reload_from_db()
                if target_path and hasattr(mp4, "_append_log"):
                    mp4._append_log(f"[Auto-Chain] Received {os.path.basename(target_path)}")

    def _handle_job_fail(self, job_id: str, error_msg: str) -> None:
        if self._closing:
            return
        self._update_active_jobs_ui()
        snippet = (error_msg or "")[:140]
        self.activity_drawer.add_notification("Job Failed", snippet, level="error")
        self.toast_overlay.show_toast("Job Failed", snippet, level="error")

        if self._hypervideo_mounted:
            self._hv_tab_queue.refresh_queue()
            self._hv_tab_active.set_job_failed(job_id, error_msg)
            self._hv_tab_history.refresh_history()
            banner = BannerAlert(
                title="Job Failed",
                message=f"Transcoding error: {snippet}",
                level="error",
            )
            self._hv_banner_area.addWidget(banner)

    def _retry_job(self, job_id: str) -> None:
        self.scheduler.retry_job(job_id)
        self._update_active_jobs_ui()
        if self._hypervideo_mounted:
            self._navigate_to(1)
            self._hv_tab_active.set_active_job(job_id)
            self._hv_tab_queue.refresh_queue()

    def _delete_job(self, job_id: str) -> None:
        self.db.delete_job(job_id)
        self._update_active_jobs_ui()
        if not self._hypervideo_mounted:
            return
        if self._hv_tab_active.active_job_id == job_id:
            self._reset_active_tab_idle()
        self._hv_tab_queue.refresh_queue()
        self._hv_tab_history.refresh_history()

    def _reset_active_tab_idle(self) -> None:
        if not self._hypervideo_mounted or self._hv_tab_active is None:
            return
        self._hv_tab_active.active_job_id = None
        self._hv_tab_active.lbl_job_name.setText("No active job currently running")
        self._hv_tab_active.badge_status.set_status("idle")
        self._hv_tab_active.prog_bar.setValue(0)
        self._hv_tab_active.lbl_round_info.setText("Rounds: 0/0 | Multiplier: 0x")
        self._hv_tab_active._update_action_buttons("idle")

    def _on_history_job_deleted(self, job_id: str) -> None:
        if self._hypervideo_mounted:
            if self._hv_tab_active.active_job_id == job_id:
                self._reset_active_tab_idle()
            self._hv_tab_queue.refresh_queue()

    def _on_history_cleared(self) -> None:
        if self._hypervideo_mounted:
            if self._hv_tab_active.active_job_id:
                if not self.db.get_job(self._hv_tab_active.active_job_id):
                    self._reset_active_tab_idle()
            self._hv_tab_queue.refresh_queue()

    def _inspect_job(self, job_id: str) -> None:
        self._navigate_to(1)
        if self._hv_tab_active is not None:
            self._hv_tab_active.set_active_job(job_id)

    def _refresh_hardware_async(self) -> None:
        if self._closing:
            return
        self.worker_runner.submit(
            self.hardware_mgr.refresh_devices,
            on_result=lambda _devs: self._on_hardware_refreshed(),
            on_error=lambda _msg: None,
            track_activity=False,
        )

    def _on_hardware_refreshed(self) -> None:
        if self._closing:
            return
        self.welcome_screen.refresh_hardware_badge()
        if self._hypervideo_mounted and self._hv_tab_hardware is not None:
            self._hv_tab_hardware.refresh_devices_table()

    def _poll_telemetry_async(self) -> None:
        if self._closing or self._telemetry_busy:
            return
        self._telemetry_busy = True

        def _done(telem) -> None:
            self._telemetry_busy = False
            if not self._closing:
                self._apply_telemetry_snapshot(telem)

        def _err(_msg: str) -> None:
            self._telemetry_busy = False

        self.worker_runner.submit(
            self.hardware_mgr.get_hardware_telemetry,
            on_result=_done,
            on_error=_err,
            track_activity=False,
        )

    def _poll_telemetry(self) -> None:
        telem = self.hardware_mgr.get_hardware_telemetry()
        self._apply_telemetry_snapshot(telem)

    @staticmethod
    def _fmt_temp(temp_c) -> str:
        if temp_c is not None and float(temp_c) > 0.0:
            return f"{float(temp_c):.0f}°C"
        return "--°C"

    def _apply_telemetry_snapshot(self, telem) -> None:
        cpu_t = self._fmt_temp(getattr(telem, "cpu_temp_c", None))
        ram_t = self._fmt_temp(getattr(telem, "ram_temp_c", None))
        hdd_u = float(getattr(telem, "hdd_util", 0.0) or 0.0)
        hdd_t = self._fmt_temp(getattr(telem, "hdd_temp_c", None))
        hdd_used = float(getattr(telem, "hdd_used_gb", 0.0) or 0.0)
        hdd_tot = float(getattr(telem, "hdd_total_gb", 0.0) or 0.0)

        gpu_u = 0.0
        gpu_temp = None
        gpu_name = "System"
        if telem.gpu_devices:
            g0 = telem.gpu_devices[0]
            gpu_u = float(g0.get("gpu_util", 0.0) or 0.0)
            gpu_temp = g0.get("temp_c", None)
            gpu_name = str(g0.get("device_name", "GPU"))
        gpu_t = self._fmt_temp(gpu_temp)

        pill_text = (
            f"CPU {telem.cpu_util:.0f}% {cpu_t} • "
            f"RAM {telem.ram_percent:.0f}% {ram_t} • "
            f"GPU {gpu_u:.0f}% {gpu_t} • "
            f"HDD {hdd_u:.0f}% {hdd_t}"
        )
        ram_gb_used = float(getattr(telem, "ram_used_mb", 0.0) or 0.0) / 1024.0
        ram_gb_tot = float(getattr(telem, "ram_total_mb", 0.0) or 0.0) / 1024.0
        tip = (
            f"CPU: {telem.cpu_util:.1f}% | Temp: {cpu_t}\n"
            f"RAM: {ram_gb_used:.1f} / {ram_gb_tot:.1f} GB ({telem.ram_percent:.0f}%) | Temp: {ram_t}\n"
            f"GPU ({gpu_name}): {gpu_u:.0f}% | Temp: {gpu_t}\n"
            f"HDD/SSD: Busy {hdd_u:.0f}% | Used {hdd_used:.1f} / {hdd_tot:.1f} GB | Temp: {hdd_t}"
        )
        self.header_bar.set_telemetry(pill_text, tooltip=tip)

        if self._hypervideo_mounted and self._hv_tab_hardware is not None:
            self._hv_tab_hardware.update_telemetry(telem)

        dev_id = "0"
        dev_name = "System"
        enc_u = gpu_u = vram_u = vram_t = temp = 0.0
        if telem.gpu_devices:
            first_gpu = telem.gpu_devices[0]
            dev_id = first_gpu.get("device_id", "0")
            dev_name = first_gpu.get("device_name", "GPU")
            enc_u = first_gpu.get("enc_util", 0.0)
            gpu_u = first_gpu.get("gpu_util", 0.0)
            vram_u = first_gpu.get("vram_used_mb", 0.0)
            vram_t = first_gpu.get("vram_total_mb", 0.0)
            temp = first_gpu.get("temp_c", 0.0)

        self.db.log_hardware_metric(
            {
                "device_id": dev_id,
                "device_name": dev_name,
                "gpu_util": gpu_u,
                "enc_util": enc_u,
                "vram_used_mb": vram_u,
                "vram_total_mb": vram_t,
                "temp_c": temp,
                "cpu_util": telem.cpu_util,
                "ram_used_mb": telem.ram_used_mb,
                "ram_total_mb": telem.ram_total_mb,
            }
        )

    def _check_crash_recovery(self) -> None:
        if self._closing:
            return
        recovered = self.scheduler.recover_interrupted_jobs()
        if not recovered:
            return
        first_id = recovered[0]
        job = self.db.get_job(first_id)
        name = job["name"] if job else first_id

        self.activity_drawer.add_notification(
            "Crash Recovery Detected",
            f"Interrupted job '{name}' can be resumed from its last checkpoint.",
            level="warning",
        )
        self.toast_overlay.show_toast(
            "Interrupted Job Detected",
            f"Resume '{name}' from last checkpoint?",
            level="warning",
            action_label="Resume Job",
            on_action=lambda: self._resume_recovered_job(first_id, None),
            duration_ms=8000,
        )

        if self._hypervideo_mounted:
            banner = BannerAlert(
                title="Crash Recovery Checkpoint Detected",
                message=f"Found interrupted job '{name}' from a prior session. Click Resume to continue from the last round.",
                level="warning",
                action_text="Resume Job",
            )
            banner.action_clicked.connect(lambda: self._resume_recovered_job(first_id, banner))
            self._hv_banner_area.addWidget(banner)
            self._hv_tab_queue.refresh_queue()

    def _resume_recovered_job(self, job_id: str, banner: Optional[BannerAlert]) -> None:
        if banner is not None:
            banner.setVisible(False)
        self.scheduler.resume_job(job_id)
        self._navigate_to(1)
        if self._hv_tab_active is not None:
            self._hv_tab_active.set_active_job(job_id)

    # ------------------------------------------------------------------
    # Lifecycle Events
    # ------------------------------------------------------------------

    def showEvent(self, event) -> None:
        super().showEvent(event)
        try:
            apply_theme_effects(self, self.current_theme)
        except Exception:
            pass

    def closeEvent(self, event) -> None:
        self._closing = True
        try:
            for timer_attr in ("telemetry_timer", "_hw_boot_timer", "_recovery_timer"):
                tmr = getattr(self, timer_attr, None)
                if tmr is not None:
                    tmr.stop()

            if hasattr(self, "scheduler"):
                self.scheduler.shutdown()
            if hasattr(self, "local_media_server"):
                self.local_media_server.shutdown()
            QThreadPool.globalInstance().waitForDone(1500)
            if hasattr(self, "hardware_mgr"):
                self.hardware_mgr.close()

            self.tab_host.flush_all_mounted()
            self.tab_host.dispose_all_mounted()
            self._reset_hypervideo_refs()

            if hasattr(self, "db"):
                self.db.flush_pending_settings()
                self.db.close()
        except Exception:
            pass
        super().closeEvent(event)
