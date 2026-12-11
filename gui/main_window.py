"""Windows 11 Fluent Main Window for Hyper Video Win."""

from __future__ import annotations
import os
import sys
import datetime
from typing import Optional, List, Tuple, Callable
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QPushButton,
    QLabel, QStackedWidget, QFrame, QMessageBox, QApplication, QFileDialog,
    QDialog, QLineEdit, QListWidget, QListWidgetItem
)
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QEvent
from PySide6.QtGui import QIcon, QFont, QPixmap, QKeySequence, QShortcut

from core.database import JobDatabase
from core.hardware import HardwareManager
from core.scheduler import JobScheduler
from core.ffmpeg_engine import JobProgress, VideoEngine

from gui.theme import get_theme_stylesheet, apply_theme_effects
from gui.components import (
    BannerAlert, StatusBadge, set_current_theme, get_current_theme,
    create_theme_selector, sync_theme_selector,
)
from gui.tab_queue import TabQueue
from gui.tab_active import TabActive
from gui.tab_hardware import TabHardware
from gui.tab_history import TabHistory
from gui.tab_settings import TabSettings
from gui.welcome_screen import WelcomeScreen
from gui.tab_mp4auto import MP4AutoWorkspace
from gui.tab_renamer import RenamerWorkspace
from gui.tab_text_writer import TextWriterWorkspace
from gui.tab_mantra_jaap import MantraJaapWorkspace
from gui.tab_spreadsheet import SpreadsheetWorkspace
from gui.about_dialog import AboutDialog

class SchedulerBridge(QObject):
    """Thread-safe Qt signal bridge to marshal callbacks from background workers to the GUI thread."""
    job_started = Signal(str)
    job_progress = Signal(object)
    job_completed = Signal(str, str)
    job_failed = Signal(str, str)
    job_log = Signal(str, str)


class CommandPaletteDialog(QDialog):
    """Quick keyboard launcher (Ctrl+K) to switch workspaces, themes, or Global DB actions."""

    def __init__(self, actions: List[Tuple[str, str, Callable[[], None]]], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Quick Switcher & Command Palette (Ctrl+K)")
        self.resize(540, 380)
        self._all_actions = list(actions)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)

        lbl = QLabel("⌨️ Jump to App, Theme, or Command")
        lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        layout.addWidget(lbl)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Type to filter (e.g. HyperSheets, Mantra, Light, Global DB)...")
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
                nxt = (row + 1) % self.list_actions.count() if event.key() == Qt.Key_Down else (row - 1) % self.list_actions.count()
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
    def __init__(self, db_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("Hyper Set Tools - Production Edition")
        self.resize(1180, 780)
        self.setMinimumSize(960, 640)

        # Initialize core managers
        self.db = JobDatabase(db_path)
        saved_ff = (self.db.get_setting("ffmpeg_path", "") or "").strip() or None
        saved_fp = (self.db.get_setting("ffprobe_path", "") or "").strip() or None
        self.hardware_mgr = HardwareManager(ffmpeg_bin=saved_ff)
        self.video_engine = VideoEngine(ffmpeg_bin=saved_ff, ffprobe_bin=saved_fp)
        concurrency = int(self.db.get_setting("max_concurrent_jobs", "2") or "2")
        self.scheduler = JobScheduler(self.db, self.hardware_mgr, self.video_engine, max_concurrent_jobs=concurrency)

        self.current_theme = (self.db.get_setting("theme", "dark") or "dark").lower()

        # Build UI layout with App Switcher Stack (0: Welcome, 1: HyperVideo Win, 2: MP4Auto)
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        outer_layout = QVBoxLayout(central_widget)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self.app_stack = QStackedWidget()
        outer_layout.addWidget(self.app_stack)

        # Page 0: Welcome Screen
        self.welcome_screen = WelcomeScreen(self.hardware_mgr)
        self.welcome_screen.app_selected.connect(self.switch_app)
        self.welcome_screen.theme_toggle_requested.connect(self._toggle_theme)
        self.welcome_screen.theme_selected.connect(self.set_theme)
        self.welcome_screen.about_requested.connect(lambda: self.show_about_dialog("Hyper Set Tools"))
        self.welcome_screen.global_db_import_requested.connect(self.prompt_import_global_database)
        self.welcome_screen.global_db_export_db_requested.connect(lambda: self.prompt_export_global_database("db"))
        self.welcome_screen.global_db_export_json_requested.connect(lambda: self.prompt_export_global_database("json"))
        self.welcome_screen.global_db_open_dir_requested.connect(self._open_db_directory)
        self.app_stack.addWidget(self.welcome_screen)

        # Page 1: HyperVideo Win Workspace
        self.hypervideo_container = QWidget()
        self.root_layout = QHBoxLayout(self.hypervideo_container)
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        self.root_layout.setSpacing(0)

        self._build_sidebar()
        self._build_content_area()
        self.app_stack.addWidget(self.hypervideo_container)

        # Page 2: MP4Auto Processor Workspace
        self.mp4auto_workspace = MP4AutoWorkspace(self.hardware_mgr, db=self.db)
        self.mp4auto_workspace.switch_home_requested.connect(lambda: self.switch_app("welcome"))
        self.mp4auto_workspace.theme_toggle_requested.connect(self._toggle_theme)
        self.mp4auto_workspace.theme_selected.connect(self.set_theme)
        self.mp4auto_workspace.about_requested.connect(lambda: self.show_about_dialog("MP4Auto Processor"))
        self.app_stack.addWidget(self.mp4auto_workspace)

        # Page 3: HyperBatch Renamer Workspace
        self.renamer_workspace = RenamerWorkspace(db=self.db)
        self.renamer_workspace.switch_home_requested.connect(lambda: self.switch_app("welcome"))
        self.renamer_workspace.theme_toggle_requested.connect(self._toggle_theme)
        self.renamer_workspace.theme_selected.connect(self.set_theme)
        self.renamer_workspace.about_requested.connect(lambda: self.show_about_dialog("HyperBatch Renamer"))
        self.app_stack.addWidget(self.renamer_workspace)

        # Page 4: Text Writer Workspace
        self.textwriter_workspace = TextWriterWorkspace(db=self.db)
        self.textwriter_workspace.switch_home_requested.connect(lambda: self.switch_app("welcome"))
        self.textwriter_workspace.theme_toggle_requested.connect(self._toggle_theme)
        self.textwriter_workspace.theme_selected.connect(self.set_theme)
        self.textwriter_workspace.about_requested.connect(lambda: self.show_about_dialog("Text Writer"))
        self.app_stack.addWidget(self.textwriter_workspace)

        # Page 5: Mantra Jaap Workspace
        self.mantra_workspace = MantraJaapWorkspace(db=self.db)
        self.mantra_workspace.switch_home_requested.connect(lambda: self.switch_app("welcome"))
        self.mantra_workspace.theme_toggle_requested.connect(self._toggle_theme)
        self.mantra_workspace.theme_selected.connect(self.set_theme)
        self.mantra_workspace.about_requested.connect(lambda: self.show_about_dialog("Mantra Jaap"))
        self.app_stack.addWidget(self.mantra_workspace)

        # Page 6: HyperSheets Grid Workspace
        self.spreadsheet_workspace = SpreadsheetWorkspace(db=self.db)
        self.spreadsheet_workspace.switch_home_requested.connect(lambda: self.switch_app("welcome"))
        self.spreadsheet_workspace.theme_toggle_requested.connect(self._toggle_theme)
        self.spreadsheet_workspace.theme_selected.connect(self.set_theme)
        self.spreadsheet_workspace.about_requested.connect(lambda: self.show_about_dialog("HyperSheets Grid"))
        self.app_stack.addWidget(self.spreadsheet_workspace)

        # Apply startup workspace preference (defaults to Welcome Screen)
        self._apply_startup_target()

        # Apply initial theme
        self.set_theme(self.current_theme)

        # Global Command Palette shortcut (Ctrl+K)
        self.shortcut_palette = QShortcut(QKeySequence("Ctrl+K"), self)
        self.shortcut_palette.activated.connect(self.open_command_palette)

        # Connect scheduler callbacks to Qt thread-safe triggers
        self._wire_scheduler_callbacks()

        # Telemetry update timer
        self.telemetry_timer = QTimer(self)
        self.telemetry_timer.setInterval(1500)
        self.telemetry_timer.timeout.connect(self._poll_telemetry)
        self.telemetry_timer.start()

        # Check for crash recovery / interrupted jobs
        QTimer.singleShot(500, self._check_crash_recovery)

    def _build_sidebar(self) -> None:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(240)
        s_layout = QVBoxLayout(sidebar)
        s_layout.setContentsMargins(8, 14, 8, 14)
        s_layout.setSpacing(4)

        # Switch App / Home Button
        self.btn_home = QPushButton("🏠  Switch App / Home")
        self.btn_home.setObjectName("HomeSwitchBtn")
        self.btn_home.setCursor(Qt.PointingHandCursor)
        self.btn_home.setToolTip("Return to Welcome Screen to choose HyperVideo Win or MP4Auto Processor")
        self.btn_home.clicked.connect(lambda: self.switch_app("welcome"))
        s_layout.addWidget(self.btn_home)

        # Title / Branding with Icon
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(12, 6, 12, 4)
        brand_row.setSpacing(10)

        # Locate icon
        icon_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "icon.png")
        if hasattr(sys, "_MEIPASS"):
            icon_path = os.path.join(sys._MEIPASS, "resources", "icon.png")

        if os.path.exists(icon_path):
            lbl_icon = QLabel()
            pix = QPixmap(icon_path).scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            lbl_icon.setPixmap(pix)
            brand_row.addWidget(lbl_icon)

        lbl_brand = QLabel("Hyper Video")
        lbl_brand.setObjectName("SidebarTitle")
        lbl_brand.setStyleSheet("padding: 0px; font-size: 17px; font-weight: 700;")
        brand_row.addWidget(lbl_brand, 1)
        s_layout.addLayout(brand_row)

        lbl_sub = QLabel("Multi-Round Speed & Concat")
        lbl_sub.setObjectName("SidebarSub")
        s_layout.addWidget(lbl_sub)

        # Navigation Buttons
        self.nav_buttons: List[QPushButton] = []
        nav_items = [
            ("⚡  Queue & New Job", 0),
            ("🎬  Active Processing", 1),
            ("🎛️  Multi-GPU & Hardware", 2),
            ("📜  History & Analytics", 3),
            ("⚙️  Settings & Diagnostics", 4),
        ]

        for text, index in nav_items:
            btn = QPushButton(text)
            btn.setObjectName("NavBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _, idx=index: self._navigate_to(idx))
            self.nav_buttons.append(btn)
            s_layout.addWidget(btn)

        self.nav_buttons[0].setChecked(True)

        s_layout.addStretch()

        # About & Docs button
        self.btn_about = QPushButton("ℹ️  About & Docs")
        self.btn_about.setObjectName("ThemeToggleBtn")
        self.btn_about.setCursor(Qt.PointingHandCursor)
        self.btn_about.clicked.connect(lambda: self.show_about_dialog("HyperVideo Win"))
        s_layout.addWidget(self.btn_about)

        # Theme style selector + Dark/Light quick toggle
        self.combo_theme = create_theme_selector(self.set_theme)
        s_layout.addWidget(self.combo_theme)

        self.btn_theme_toggle = QPushButton("☀️ Light Mode")
        self.btn_theme_toggle.setObjectName("ThemeToggleBtn")
        self.btn_theme_toggle.clicked.connect(self._toggle_theme)
        s_layout.addWidget(self.btn_theme_toggle)

        # Hardware acceleration badge at bottom of sidebar
        lbl_hw_badge = QLabel("Engine: Multi-GPU Ready")
        best = self.hardware_mgr.select_best_device()
        if best.vendor == "NVIDIA":
            lbl_hw_badge.setText(f"🚀 NVENC GPU: {best.name[:20]}")
            lbl_hw_badge.setStyleSheet("color: #76B900; font-size: 11px; padding: 6px 12px; font-weight: 600;")
        elif best.vendor == "AMD":
            lbl_hw_badge.setText(f"🚀 AMD AMF: {best.name[:20]}")
            lbl_hw_badge.setStyleSheet("color: #ED1C24; font-size: 11px; padding: 6px 12px; font-weight: 600;")
        elif best.vendor == "Intel":
            lbl_hw_badge.setText(f"🚀 Intel QSV: {best.name[:20]}")
            lbl_hw_badge.setStyleSheet("color: #0071C5; font-size: 11px; padding: 6px 12px; font-weight: 600;")
        else:
            lbl_hw_badge.setText("💻 CPU Multi-Threaded Engine")
            lbl_hw_badge.setStyleSheet("color: #A6A6A6; font-size: 11px; padding: 6px 12px; font-weight: 600;")

        s_layout.addWidget(lbl_hw_badge)

        lbl_version = QLabel("v2.3 • Hyper Set Tools • By Chotu TPP")
        lbl_version.setStyleSheet("color: #666666; font-size: 10px; padding-left: 12px; padding-bottom: 4px;")
        s_layout.addWidget(lbl_version)

        self.root_layout.addWidget(sidebar)

    def _build_content_area(self) -> None:
        self.content_container = QWidget()
        c_layout = QVBoxLayout(self.content_container)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(0)

        # Notification / Banner Alert Area (Top)
        self.banner_area = QVBoxLayout()
        self.banner_area.setContentsMargins(16, 12, 16, 0)
        self.banner_area.setSpacing(8)
        c_layout.addLayout(self.banner_area)

        # Stacked Views
        self.stack = QStackedWidget()
        self.tab_queue = TabQueue(self.db, self.hardware_mgr)
        self.tab_active = TabActive(self.db)
        self.tab_hardware = TabHardware(self.hardware_mgr, self.db)
        self.tab_history = TabHistory(self.db)
        self.tab_settings = TabSettings(self.db)

        self.stack.addWidget(self.tab_queue)      # Index 0
        self.stack.addWidget(self.tab_active)     # Index 1
        self.stack.addWidget(self.tab_hardware)   # Index 2
        self.stack.addWidget(self.tab_history)    # Index 3
        self.stack.addWidget(self.tab_settings)   # Index 4

        c_layout.addWidget(self.stack, 1)
        self.root_layout.addWidget(self.content_container, 1)

        # Connect UI signals
        self.tab_queue.job_created.connect(self._on_job_created)
        self.tab_queue.pause_requested.connect(self.scheduler.pause_job)
        self.tab_queue.resume_requested.connect(self.scheduler.resume_job)
        self.tab_queue.cancel_requested.connect(self.scheduler.cancel_job)
        self.tab_queue.retry_requested.connect(self._retry_job)
        self.tab_queue.delete_requested.connect(self._delete_job)
        self.tab_queue.inspect_requested.connect(self._inspect_job)

        self.tab_active.pause_clicked.connect(self.scheduler.pause_job)
        self.tab_active.resume_clicked.connect(self.scheduler.resume_job)
        self.tab_active.cancel_clicked.connect(self.scheduler.cancel_job)
        self.tab_active.new_job_clicked.connect(lambda: self._navigate_to(0))
        self.tab_active.retry_clicked.connect(self._retry_job)

        self.tab_history.job_deleted.connect(self._on_history_job_deleted)
        self.tab_history.history_cleared.connect(self._on_history_cleared)

        self.tab_settings.theme_changed.connect(self.set_theme)
        self.tab_settings.settings_saved.connect(self._apply_saved_settings)
        self.tab_settings.global_db_import_requested.connect(self.prompt_import_global_database)
        self.tab_settings.global_db_export_requested.connect(lambda: self.prompt_export_global_database("db"))

    # ------------------------------------------------------------------
    # Global Database Backup, Import & Live Multi-App Reload
    # ------------------------------------------------------------------

    def _open_db_directory(self) -> None:
        from core.process_utils import open_path
        db_dir = os.path.dirname(self.db.db_path)
        if os.path.exists(db_dir):
            open_path(db_dir)

    def flush_all_workspaces_to_db(self) -> None:
        """Persist any pending edits across all 6 apps into SQLite before backup/export."""
        if hasattr(self, "mp4auto_workspace"):
            self.mp4auto_workspace._save_settings()
        if hasattr(self, "renamer_workspace"):
            self.renamer_workspace._save_settings()
        if hasattr(self, "textwriter_workspace"):
            self.textwriter_workspace._save_settings()
        if hasattr(self, "mantra_workspace"):
            self.mantra_workspace.save_now()
        if hasattr(self, "spreadsheet_workspace"):
            self.spreadsheet_workspace.save_now()

    def reload_all_from_db(self) -> None:
        """Reload theme, settings, queues, history, and all 6 app workspaces live from DB."""
        self._apply_saved_settings()
        saved_theme = (self.db.get_setting("theme", "dark") or "dark").lower()
        self.set_theme(saved_theme)
        if hasattr(self, "tab_settings"):
            self.tab_settings.reload_from_db()
        if hasattr(self, "tab_queue"):
            self.tab_queue.reload_from_db()
        if hasattr(self, "tab_history"):
            self.tab_history.refresh_history()
        if hasattr(self, "mp4auto_workspace"):
            self.mp4auto_workspace.reload_from_db()
        if hasattr(self, "renamer_workspace"):
            self.renamer_workspace.reload_from_db()
        if hasattr(self, "textwriter_workspace"):
            self.textwriter_workspace.reload_from_db()
        if hasattr(self, "mantra_workspace"):
            self.mantra_workspace.reload_from_db()
        if hasattr(self, "spreadsheet_workspace"):
            self.spreadsheet_workspace.reload_from_db()

    def export_global_database_file(self, dest_path: str) -> dict:
        """Flush all workspaces and export full SQLite .db or Global .json backup."""
        self.flush_all_workspaces_to_db()
        if dest_path.lower().endswith(".json"):
            self.db.export_global_json(dest_path)
            return self.db.get_table_counts()
        return self.db.export_global_db(dest_path)

    def import_global_database_file(self, src_path: str, merge_mode: str = "replace") -> dict:
        """Stop pending debounce saves, import DB/JSON atomically, and live-reload all 6 apps."""
        for attr in ("textwriter_workspace", "mantra_workspace", "spreadsheet_workspace"):
            w = getattr(self, attr, None)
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
        path, sel_flt = QFileDialog.getSaveFileName(self, "Export Global Database (All 6 Apps)", default_name, flt, sel_default)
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
                f"Exported complete backup for all 6 apps to:\n{path}\n\n"
                f"• Video Jobs: {counts.get('jobs', 0)}\n"
                f"• Spreadsheets: {counts.get('spreadsheets', 0)}\n"
                f"• App Settings / Drafts / Mantra Jaap States: {counts.get('app_settings', 0)}",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

    def prompt_import_global_database(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Global Database Backup (All 6 Apps)",
            "",
            "Hyper Set Tools Backups (*.db *.sqlite *.sqlite3 *.json);;SQLite Database (*.db *.sqlite *.sqlite3);;Global JSON Backup (*.json);;All Files (*.*)",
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
            f"• Settings / Text Writer / Mantra Jaap / Tools: {c.get('app_settings', 0)} records\n\n"
            "Choose how to import this database across all 6 apps "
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
                f"Successfully imported ({mode.upper()}) and reloaded all 6 apps!\n\n"
                f"• Video Jobs: {rc.get('jobs', 0)}\n"
                f"• Spreadsheets: {rc.get('spreadsheets', 0)}\n"
                f"• App Settings / States: {rc.get('app_settings', 0)}\n\n"
                f"Safety backup saved at:\n{res.get('safety_backup', '')}",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))

    def _apply_saved_settings(self) -> None:
        """Apply updated settings dynamically across scheduler, engines, and UI."""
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

        if hasattr(self, "mp4auto_workspace"):
            self.mp4auto_workspace.engine.ffmpeg_bin = ff
            self.mp4auto_workspace.engine.ffprobe_bin = fp
            self.mp4auto_workspace.engine.video_engine.ffmpeg_bin = ff
            self.mp4auto_workspace.engine.video_engine.ffprobe_bin = fp
            self.mp4auto_workspace.engine.video_engine.verifier.ffmpeg_bin = ff
            self.mp4auto_workspace.engine.video_engine.verifier.ffprobe_bin = fp

        if def_out and os.path.isdir(def_out) and not self.tab_queue.output_edit.text().strip():
            self.tab_queue.output_edit.setText(def_out)

    def _toggle_theme(self) -> None:
        new_theme = "dark" if self.current_theme in ("light", "neumorphism") else "light"
        self.set_theme(new_theme)

    def set_theme(self, theme_name: str) -> None:
        self.current_theme = (theme_name or "dark").lower()
        self.db.set_setting("theme", self.current_theme)
        set_current_theme(self.current_theme)
        self.setStyleSheet(get_theme_stylesheet(self.current_theme))
        apply_theme_effects(self, self.current_theme)

        # Update sidebar toggle button & combo selectors cleanly
        if self.current_theme in ("light", "neumorphism"):
            self.btn_theme_toggle.setText("🌙 Dark Mode")
        else:
            self.btn_theme_toggle.setText("☀️ Light Mode")

        if hasattr(self, "combo_theme"):
            sync_theme_selector(self.combo_theme, self.current_theme)
        if hasattr(self, "tab_settings") and hasattr(self.tab_settings, "combo_theme"):
            sync_theme_selector(self.tab_settings.combo_theme, self.current_theme)

        # Update badges and gauges
        if hasattr(self, "welcome_screen"):
            self.welcome_screen.update_theme_ui(self.current_theme)
        if hasattr(self, "mp4auto_workspace"):
            self.mp4auto_workspace.update_theme_ui(self.current_theme)
        if hasattr(self, "renamer_workspace"):
            self.renamer_workspace.update_theme_ui(self.current_theme)
        if hasattr(self, "textwriter_workspace"):
            self.textwriter_workspace.update_theme_ui(self.current_theme)
        if hasattr(self, "mantra_workspace"):
            self.mantra_workspace.update_theme_ui(self.current_theme)
        if hasattr(self, "spreadsheet_workspace"):
            self.spreadsheet_workspace.update_theme_ui(self.current_theme)
        if hasattr(self, "tab_queue"):
            self.tab_queue.reload_from_db()
            self.tab_queue._update_forecast()
        if hasattr(self, "tab_hardware"):
            self.tab_hardware.gauge_enc.apply_theme(self.current_theme)
            self.tab_hardware.gauge_gpu.apply_theme(self.current_theme)
            self.tab_hardware.gauge_vram.apply_theme(self.current_theme)
            self.tab_hardware.gauge_cpu.apply_theme(self.current_theme)
            self.tab_hardware.gauge_ram.apply_theme(self.current_theme)
            self.tab_hardware.refresh_devices_table()
        if hasattr(self, "tab_history"):
            self.tab_history.refresh_history()

    def _apply_startup_target(self) -> None:
        target = (self.db.get_setting("startup_target", "welcome") or "welcome").lower()
        if target == "last":
            target = (self.db.get_setting("last_active_app", "welcome") or "welcome").lower()
        if target in ("hypervideo", "mp4auto", "renamer", "textwriter", "mantrajaap", "mantra", "spreadsheet", "hypersheets", "sheets", "excel"):
            self.switch_app(target)
        else:
            self.app_stack.setCurrentIndex(0)

    def build_command_palette(self) -> CommandPaletteDialog:
        actions: List[Tuple[str, str, Callable[[], None]]] = [
            ("🏠 Welcome Screen / Home Portal", "home welcome switch", lambda: self.switch_app("welcome")),
            ("⚡ HyperVideo Win (Speed & Concat)", "video speedup gpu ffmpeg", lambda: self.switch_app("hypervideo")),
            ("🎬 MP4Auto Processor", "mp4 auto cumulative merge", lambda: self.switch_app("mp4auto")),
            ("📝 HyperBatch Renamer", "batch rename files undo", lambda: self.switch_app("renamer")),
            ("✍️ Text Writer (Rolling Markdown)", "notes markdown paste", lambda: self.switch_app("textwriter")),
            ("ॐ Mantra Jaap Counter", "mantra jaap mala", lambda: self.switch_app("mantrajaap")),
            ("📊 HyperSheets Grid", "spreadsheet excel sheets calc", lambda: self.switch_app("spreadsheet")),
            ("⚙️ Settings & Diagnostics", "settings preferences config", lambda: self._navigate_to(4)),
            ("🎨 Theme: Dark Fluent", "theme dark fluent", lambda: self.set_theme("dark")),
            ("☀️ Theme: Light Fluent", "theme light fluent", lambda: self.set_theme("light")),
            ("💎 Theme: Liquid Glass", "theme glass aero", lambda: self.set_theme("liquid_glass")),
            ("🫧 Theme: Neumorphism Soft-UI", "theme neumorphism soft", lambda: self.set_theme("neumorphism")),
            ("📤 Global DB: Export SQLite Backup (.db)", "backup export db global", lambda: self.prompt_export_global_database("db")),
            ("📄 Global DB: Export JSON Backup (.json)", "backup export json global", lambda: self.prompt_export_global_database("json")),
            ("📥 Global DB: Import Backup...", "restore import merge replace", self.prompt_import_global_database),
            ("ℹ️ About, Docs & Check Updates", "about help docs update", lambda: self.show_about_dialog("Hyper Set Tools")),
        ]
        dlg = CommandPaletteDialog(actions, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        return dlg

    def open_command_palette(self) -> None:
        dlg = self.build_command_palette()
        dlg.exec()

    def show_about_dialog(self, active_app: str = "Hyper Set Tools") -> None:
        dlg = AboutDialog(self.hardware_mgr, active_app=active_app, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec()

    def switch_app(self, app_key: str) -> None:
        key = (app_key or "").lower()
        persist_key = ""
        if key in ("welcome", "home"):
            self.app_stack.setCurrentIndex(0)
        elif key == "hypervideo":
            self.app_stack.setCurrentIndex(1)
            persist_key = "hypervideo"
        elif key == "mp4auto":
            self.app_stack.setCurrentIndex(2)
            persist_key = "mp4auto"
        elif key == "renamer":
            self.app_stack.setCurrentIndex(3)
            persist_key = "renamer"
        elif key == "textwriter":
            self.app_stack.setCurrentIndex(4)
            persist_key = "textwriter"
        elif key in ("mantrajaap", "mantra"):
            self.app_stack.setCurrentIndex(5)
            persist_key = "mantrajaap"
        elif key in ("spreadsheet", "hypersheets", "sheets", "excel"):
            self.app_stack.setCurrentIndex(6)
            persist_key = "spreadsheet"
        if persist_key and hasattr(self, "db"):
            self.db.set_setting("last_active_app", persist_key)

    def _navigate_to(self, index: int) -> None:
        if hasattr(self, "app_stack"):
            self.app_stack.setCurrentIndex(1)
        for idx, btn in enumerate(self.nav_buttons):
            btn.setChecked(idx == index)
        self.stack.setCurrentIndex(index)

    def _wire_scheduler_callbacks(self) -> None:
        """Connect scheduler thread callbacks to GUI via Qt Signals for guaranteed thread-safe dispatch."""
        self.bridge = SchedulerBridge(self)
        self.bridge.job_started.connect(self._handle_job_start)
        self.bridge.job_progress.connect(self._handle_job_progress)
        self.bridge.job_completed.connect(self._handle_job_done)
        self.bridge.job_failed.connect(self._handle_job_fail)
        self.bridge.job_log.connect(self.tab_active.append_log)

        self.scheduler.on_job_started = self.bridge.job_started.emit
        self.scheduler.on_job_progress = self.bridge.job_progress.emit
        self.scheduler.on_job_completed = self.bridge.job_completed.emit
        self.scheduler.on_job_failed = self.bridge.job_failed.emit
        self.scheduler.on_log = self.bridge.job_log.emit

    def _on_job_created(self, job_id: str, start_immediately: bool) -> None:
        self.scheduler.queue_job(job_id)
        if start_immediately:
            self._navigate_to(1)  # Switch to Active tab
            self.tab_active.set_active_job(job_id)
        else:
            self.tab_queue.refresh_queue()

    def _handle_job_start(self, job_id: str) -> None:
        self.tab_queue.refresh_queue()
        self.tab_active.set_active_job(job_id)

    def _handle_job_progress(self, prog: JobProgress) -> None:
        self.tab_active.update_progress(prog)
        self.tab_queue.refresh_queue()

    def _handle_job_done(self, job_id: str, out_file: str) -> None:
        self.tab_queue.refresh_queue()
        self.tab_active.set_job_completed(job_id, out_file)
        self.tab_history.refresh_history()

        banner = BannerAlert(
            title="Video Processing Completed!",
            message=f"Output verified and saved: {os.path.basename(out_file)}",
            level="info"
        )
        self.banner_area.addWidget(banner)

        pending = any(j.get("status") in ("queued", "running") for j in self.db.get_all_jobs())
        if not pending:
            post_action = (self.db.get_setting("post_queue_action", "none") or "none").lower()
            if post_action == "notify":
                QApplication.beep()
            elif post_action == "open_folder" and out_file:
                from core.process_utils import open_path
                folder = os.path.dirname(out_file)
                if os.path.isdir(folder):
                    open_path(folder)

    def _handle_job_fail(self, job_id: str, error_msg: str) -> None:
        self.tab_queue.refresh_queue()
        self.tab_active.set_job_failed(job_id, error_msg)
        self.tab_history.refresh_history()

        banner = BannerAlert(
            title="Job Failed",
            message=f"Transcoding error: {error_msg[:140]}",
            level="error"
        )
        self.banner_area.addWidget(banner)

    def _retry_job(self, job_id: str) -> None:
        self.scheduler.retry_job(job_id)
        self._navigate_to(1)
        self.tab_active.set_active_job(job_id)
        self.tab_queue.refresh_queue()

    def _delete_job(self, job_id: str) -> None:
        self.db.delete_job(job_id)
        if self.tab_active.active_job_id == job_id:
            self.tab_active.active_job_id = None
            self.tab_active.lbl_job_name.setText("No active job currently running")
            self.tab_active.badge_status.set_status("idle")
            self.tab_active.prog_bar.setValue(0)
            self.tab_active.lbl_round_info.setText("Rounds: 0/0 | Multiplier: 0x")
            self.tab_active._update_action_buttons("idle")
        self.tab_queue.refresh_queue()
        self.tab_history.refresh_history()

    def _on_history_job_deleted(self, job_id: str) -> None:
        if self.tab_active.active_job_id == job_id:
            self.tab_active.active_job_id = None
            self.tab_active.lbl_job_name.setText("No active job currently running")
            self.tab_active.badge_status.set_status("idle")
            self.tab_active.prog_bar.setValue(0)
            self.tab_active.lbl_round_info.setText("Rounds: 0/0 | Multiplier: 0x")
            self.tab_active._update_action_buttons("idle")
        self.tab_queue.refresh_queue()

    def _on_history_cleared(self) -> None:
        if self.tab_active.active_job_id:
            j = self.db.get_job(self.tab_active.active_job_id)
            if not j:
                self.tab_active.active_job_id = None
                self.tab_active.lbl_job_name.setText("No active job currently running")
                self.tab_active.badge_status.set_status("idle")
                self.tab_active.prog_bar.setValue(0)
                self.tab_active.lbl_round_info.setText("Rounds: 0/0 | Multiplier: 0x")
                self.tab_active._update_action_buttons("idle")
        self.tab_queue.refresh_queue()

    def _inspect_job(self, job_id: str) -> None:
        self._navigate_to(1)
        self.tab_active.set_active_job(job_id)

    def _poll_telemetry(self) -> None:
        telem = self.hardware_mgr.get_hardware_telemetry()
        self.tab_hardware.update_telemetry(telem)

        # Log metric to DB
        dev_id = "0"
        dev_name = "System"
        enc_u = 0.0
        gpu_u = 0.0
        vram_u = 0.0
        vram_t = 0.0
        temp = 0.0

        if telem.gpu_devices:
            first_gpu = telem.gpu_devices[0]
            dev_id = first_gpu.get("device_id", "0")
            dev_name = first_gpu.get("device_name", "GPU")
            enc_u = first_gpu.get("enc_util", 0.0)
            gpu_u = first_gpu.get("gpu_util", 0.0)
            vram_u = first_gpu.get("vram_used_mb", 0.0)
            vram_t = first_gpu.get("vram_total_mb", 0.0)
            temp = first_gpu.get("temp_c", 0.0)

        self.db.log_hardware_metric({
            "device_id": dev_id,
            "device_name": dev_name,
            "gpu_util": gpu_u,
            "enc_util": enc_u,
            "vram_used_mb": vram_u,
            "vram_total_mb": vram_t,
            "temp_c": temp,
            "cpu_util": telem.cpu_util,
            "ram_used_mb": telem.ram_used_mb,
            "ram_total_mb": telem.ram_total_mb
        })

    def _check_crash_recovery(self) -> None:
        recovered = self.scheduler.recover_interrupted_jobs()
        if recovered:
            first_id = recovered[0]
            job = self.db.get_job(first_id)
            name = job["name"] if job else first_id

            banner = BannerAlert(
                title="Crash Recovery Checkpoint Detected",
                message=f"Found interrupted job '{name}' from a prior session. Click Resume to continue from the last round.",
                level="warning",
                action_text="Resume Job"
            )
            banner.action_clicked.connect(lambda: self._resume_recovered_job(first_id, banner))
            self.banner_area.addWidget(banner)
            self.tab_queue.refresh_queue()

    def _resume_recovered_job(self, job_id: str, banner: BannerAlert) -> None:
        banner.setVisible(False)
        self.scheduler.resume_job(job_id)
        self._navigate_to(1)
        self.tab_active.set_active_job(job_id)

    def closeEvent(self, event) -> None:
        try:
            if hasattr(self, "telemetry_timer"):
                self.telemetry_timer.stop()
            if hasattr(self, "mp4auto_workspace"):
                self.mp4auto_workspace._elapsed_timer.stop()
                if hasattr(self.mp4auto_workspace, "_watch_timer"):
                    self.mp4auto_workspace._watch_timer.stop()
                self.mp4auto_workspace._save_settings()
                if self.mp4auto_workspace._cancel_event:
                    self.mp4auto_workspace._cancel_event.set()
                ctrl = (
                    self.mp4auto_workspace._process_holder[0]
                    if self.mp4auto_workspace._process_holder
                    else None
                )
                if ctrl:
                    ctrl.kill()
            if hasattr(self, "renamer_workspace"):
                self.renamer_workspace._save_settings()
            if hasattr(self, "textwriter_workspace"):
                self.textwriter_workspace.shutdown()
            if hasattr(self, "mantra_workspace"):
                self.mantra_workspace.shutdown()
            if hasattr(self, "spreadsheet_workspace"):
                self.spreadsheet_workspace.shutdown()
            if hasattr(self, "scheduler"):
                self.scheduler.shutdown()
            if hasattr(self, "db"):
                self.db.close()
        except Exception:
            pass
        super().closeEvent(event)
