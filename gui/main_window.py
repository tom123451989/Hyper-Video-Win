"""Windows 11 Fluent Main Window for Hyper Video Win."""

from __future__ import annotations
import os
import sys
from typing import Optional, List
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QPushButton,
    QLabel, QStackedWidget, QFrame, QMessageBox, QApplication
)
from PySide6.QtCore import Qt, QTimer, QObject, Signal
from PySide6.QtGui import QIcon, QFont, QPixmap

from core.database import JobDatabase
from core.hardware import HardwareManager
from core.scheduler import JobScheduler
from core.ffmpeg_engine import JobProgress, VideoEngine

from gui.theme import get_theme_stylesheet
from gui.components import BannerAlert, StatusBadge, set_current_theme, get_current_theme
from gui.tab_queue import TabQueue
from gui.tab_active import TabActive
from gui.tab_hardware import TabHardware
from gui.tab_history import TabHistory
from gui.tab_settings import TabSettings

class SchedulerBridge(QObject):
    """Thread-safe Qt signal bridge to marshal callbacks from background workers to the GUI thread."""
    job_started = Signal(str)
    job_progress = Signal(object)
    job_completed = Signal(str, str)
    job_failed = Signal(str, str)
    job_log = Signal(str, str)

class MainWindow(QMainWindow):
    def __init__(self, db_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("Hyper Video Win - Production Edition")
        self.resize(1180, 780)
        self.setMinimumSize(960, 640)

        # Initialize core managers
        self.db = JobDatabase(db_path)
        self.hardware_mgr = HardwareManager()
        self.video_engine = VideoEngine()
        concurrency = int(self.db.get_setting("max_concurrent_jobs", "2") or "2")
        self.scheduler = JobScheduler(self.db, self.hardware_mgr, self.video_engine, max_concurrent_jobs=concurrency)

        self.current_theme = (self.db.get_setting("theme", "dark") or "dark").lower()

        # Build UI layout
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        self.root_layout = QHBoxLayout(central_widget)
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        self.root_layout.setSpacing(0)

        self._build_sidebar()
        self._build_content_area()

        # Apply initial theme
        self.set_theme(self.current_theme)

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

        # Title / Branding with Icon
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(12, 10, 12, 4)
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
        lbl_brand.setStyleSheet("padding: 0px; font-size: 17px; font-weight: 700; color: #FFFFFF;")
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

        # Theme toggle button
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

        lbl_version = QLabel("v2.0 Production • Windows 11 Fluent")
        lbl_version.setStyleSheet("color: #555555; font-size: 10px; padding-left: 12px; padding-bottom: 4px;")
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

    def _toggle_theme(self) -> None:
        new_theme = "light" if self.current_theme == "dark" else "dark"
        self.set_theme(new_theme)

    def set_theme(self, theme_name: str) -> None:
        self.current_theme = theme_name.lower()
        self.db.set_setting("theme", self.current_theme)
        set_current_theme(self.current_theme)
        self.setStyleSheet(get_theme_stylesheet(self.current_theme))

        # Update sidebar toggle button
        if self.current_theme == "light":
            self.btn_theme_toggle.setText("🌙 Dark Mode")
            if hasattr(self, "tab_settings"):
                self.tab_settings.combo_theme.blockSignals(True)
                self.tab_settings.combo_theme.setCurrentIndex(1)
                self.tab_settings.combo_theme.blockSignals(False)
        else:
            self.btn_theme_toggle.setText("☀️ Light Mode")
            if hasattr(self, "tab_settings"):
                self.tab_settings.combo_theme.blockSignals(True)
                self.tab_settings.combo_theme.setCurrentIndex(0)
                self.tab_settings.combo_theme.blockSignals(False)

        # Update badges and gauges
        if hasattr(self, "tab_queue"):
            self.tab_queue.refresh_queue()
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

    def _navigate_to(self, index: int) -> None:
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
