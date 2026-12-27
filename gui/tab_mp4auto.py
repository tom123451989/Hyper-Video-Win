"""MP4Auto Processor Workspace View for Hyper Video Win Suite.
Native Windows 11 Fluent UI implementation of Cumulative Prefix MP4 Merging.
"""

from __future__ import annotations
import os
import threading
import time
from typing import Optional, List, Tuple, Dict, Any
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QFileDialog, QSpinBox, QDoubleSpinBox, QComboBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QScrollArea,
    QFrame, QProgressBar, QPlainTextEdit, QMessageBox, QCheckBox, QInputDialog
)
from PySide6.QtCore import Qt, Signal, QObject, QTimer, QRunnable, QThreadPool

from core.hardware import HardwareManager
from core.database import JobDatabase
from core.ffmpeg_engine import JobProgress, FFmpegProcessController
from core.mp4auto_engine import (
    MP4AutoEngine,
    MP4ScanResult,
    MP4CycleResult,
    MP4FolderWatcher,
    load_watch_profiles,
    save_watch_profiles,
)
from core.process_utils import open_path
from gui.components import FluentCard, SPACING, StatusBadge, BannerAlert
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets


class MP4AutoBridge(QObject):
    """Thread-safe Qt signal bridge for background scanning and cumulative processing."""
    scan_finished = Signal(object)       # MP4ScanResult
    scan_failed = Signal(str)
    log_received = Signal(str)
    progress_updated = Signal(int, int, object)  # cycle, total_cycles, JobProgress
    cycle_completed = Signal(object)     # MP4CycleResult
    run_finished = Signal(list)          # List[MP4CycleResult]
    run_failed = Signal(str)
    watch_trigger_ready = Signal(tuple)  # Stable file signature ready for GUI trigger
    diff_preview_ready = Signal(int, object)  # generation, List[Dict[str, Any]]
    diff_preview_failed = Signal(int, str)    # generation, error message


class _DiffPreviewWorker(QRunnable):
    """Background QRunnable computing MP4Auto live folder diff preview off the GUI thread."""

    def __init__(self, gen: int, bridge: MP4AutoBridge, fn: Any):
        super().__init__()
        self.setAutoDelete(True)
        self.gen = gen
        self.bridge = bridge
        self.fn = fn

    def run(self) -> None:
        try:
            plan = self.fn()
            try:
                self.bridge.diff_preview_ready.emit(self.gen, plan)
            except RuntimeError:
                pass
        except Exception as exc:
            try:
                self.bridge.diff_preview_failed.emit(self.gen, str(exc))
            except RuntimeError:
                pass


class MP4AutoWorker(QRunnable):
    """Background QRunnable executing MP4Auto cumulative merge and retention pruning."""

    def __init__(self, engine: MP4AutoEngine, bridge: MP4AutoBridge, run_kwargs: Dict[str, Any]):
        super().__init__()
        self.setAutoDelete(True)
        self.engine = engine
        self.bridge = bridge
        self.run_kwargs = dict(run_kwargs)

    def run(self) -> None:
        try:
            results = self.engine.run_cumulative_processing(
                **self.run_kwargs,
                on_log=self.bridge.log_received.emit,
                on_progress=self.bridge.progress_updated.emit,
                on_cycle_done=self.bridge.cycle_completed.emit,
            )
            self.bridge.run_finished.emit(results)
        except Exception as exc:
            self.bridge.run_failed.emit(str(exc))


class MP4AutoWorkspace(QWidget):
    """Complete Windows 11 Fluent Workspace for MP4Auto Processor."""
    switch_home_requested = Signal()
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    watch_status_changed = Signal(bool)

    def __init__(self, hardware_mgr: HardwareManager, db: Optional[JobDatabase] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.hardware_mgr = hardware_mgr
        self.db = db
        self.engine = MP4AutoEngine(hardware_mgr=hardware_mgr, db=self.db)

        self.bridge = MP4AutoBridge(self)
        self.bridge.scan_finished.connect(self._on_scan_finished)
        self.bridge.scan_failed.connect(self._on_scan_failed)
        self.bridge.log_received.connect(self._append_log)
        self.bridge.progress_updated.connect(self._on_progress_updated)
        self.bridge.cycle_completed.connect(self._on_cycle_completed)
        self.bridge.run_finished.connect(self._on_run_finished)
        self.bridge.run_failed.connect(self._on_run_failed)
        self.bridge.watch_trigger_ready.connect(self._on_watch_trigger_ready)
        self.bridge.diff_preview_ready.connect(self._on_diff_preview_ready)
        self.bridge.diff_preview_failed.connect(self._on_diff_preview_failed)

        self._is_running = False
        self._cancel_event: Optional[threading.Event] = None
        self._process_holder: List[Optional[FFmpegProcessController]] = [None]
        self._start_time: Optional[float] = None
        self._diff_preview_gen = 0
        self._diff_preview_busy = False

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._tick_elapsed)

        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(5000)
        self._watch_timer.timeout.connect(self._watch_tick)
        self._watch_last_signature: Tuple[str, ...] = ()
        self._watch_ignored_outputs: set[str] = set()
        self._watch_watcher = MP4FolderWatcher()
        self._watch_profiles: List[Dict[str, Any]] = []
        self._loading_settings = False
        self._disposed = False

        self._build_ui()
        self._load_saved_settings()

    def _build_ui(self) -> None:
        r_layout = QVBoxLayout(self)
        r_layout.setContentsMargins(0, 0, 0, 0)
        r_layout.setSpacing(0)

        self.btn_home, self.combo_theme, self.btn_theme_toggle = create_compat_chrome_proxies(
            parent=self,
            on_home=self.switch_home_requested.emit,
            on_theme_selected=self.theme_selected.emit,
            on_theme_toggle=self.theme_toggle_requested.emit,
        )

        # Compact single-row inline header strip (replaces 240px CollapsibleNavRail)
        hdr_strip = QFrame()
        hdr_strip.setObjectName("Card")
        hdr_l = QHBoxLayout(hdr_strip)
        hdr_l.setContentsMargins(16, 8, 16, 8)
        hdr_l.setSpacing(10)

        lbl_brand = QLabel("MP4Auto • Cumulative Prefix Merger")
        lbl_brand.setStyleSheet("font-size: 14px; font-weight: 800;")
        hdr_l.addWidget(lbl_brand)

        self.nav_setup = QPushButton("📂 Folder & Settings")
        self.nav_setup.setObjectName("NavBtn")
        self.nav_setup.setCheckable(True)
        self.nav_setup.setChecked(True)
        self.nav_setup.clicked.connect(lambda: self._scroll_to(0))
        hdr_l.addWidget(self.nav_setup)

        self.nav_logs = QPushButton("🎬 Progress & Outputs")
        self.nav_logs.setObjectName("NavBtn")
        self.nav_logs.setCheckable(True)
        self.nav_logs.clicked.connect(lambda: self._scroll_to(1))
        hdr_l.addWidget(self.nav_logs)

        hdr_l.addStretch(1)

        self.badge_watch_status = StatusBadge("queued")
        hdr_l.addWidget(self.badge_watch_status)

        lbl_cores = QLabel(f"🧠 {self.engine.cpu_cores} Cores")
        lbl_cores.setStyleSheet("color: #60CDFF; font-size: 11px; font-weight: 600;")
        hdr_l.addWidget(lbl_cores)

        best = self.hardware_mgr.select_best_device()
        if best.vendor == "NVIDIA":
            hw_txt, hw_color = f"🚀 NVENC: {best.name[:18]}", "#76B900"
        elif best.vendor == "AMD":
            hw_txt, hw_color = f"🚀 AMF: {best.name[:18]}", "#ED1C24"
        elif best.vendor == "Intel":
            hw_txt, hw_color = f"🚀 QSV: {best.name[:18]}", "#0071C5"
        else:
            hw_txt, hw_color = "💻 CPU Multi-Threaded", "#A6A6A6"
        lbl_hw_badge = QLabel(hw_txt)
        lbl_hw_badge.setStyleSheet(f"color: {hw_color}; font-size: 11px; font-weight: 600;")
        hdr_l.addWidget(lbl_hw_badge)

        r_layout.addWidget(hdr_strip)

        self.banner_area = QVBoxLayout()
        self.banner_area.setContentsMargins(20, 12, 20, 0)
        self.banner_area.setSpacing(8)
        r_layout.addLayout(self.banner_area)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(16)

        # --- Card 1: Source Folder & Prefix Matching ---
        self.card_source = FluentCard(
            "📂 Source Folder & Cumulative Prefix Scanner",
            "Scans a local or synced Google Drive folder for numbered MP4 clips matching your exact filename prefix."
        )

        # Saved Multi-Watch Profiles Row
        prof_row = QHBoxLayout()
        lbl_prof = QLabel("Watch Profile:")
        lbl_prof.setFixedWidth(120)
        lbl_prof.setStyleSheet("font-weight: 600;")
        self.combo_watch_profiles = QComboBox()
        self.combo_watch_profiles.addItem("-- Saved Watch Profiles --", -1)
        self.combo_watch_profiles.currentIndexChanged.connect(self._on_watch_profile_selected)
        self.btn_save_watch_profile = QPushButton("💾 Save Profile")
        self.btn_save_watch_profile.clicked.connect(self._save_watch_profile_dialog)
        self.btn_del_watch_profile = QPushButton("🗑️ Delete")
        self.btn_del_watch_profile.clicked.connect(self._delete_watch_profile)
        prof_row.addWidget(lbl_prof)
        prof_row.addWidget(self.combo_watch_profiles, 1)
        prof_row.addWidget(self.btn_save_watch_profile)
        prof_row.addWidget(self.btn_del_watch_profile)
        self.card_source.add_layout(prof_row)

        # Folder Row
        folder_row = QHBoxLayout()
        lbl_folder = QLabel("Target Folder:")
        lbl_folder.setFixedWidth(120)
        lbl_folder.setStyleSheet("font-weight: 600;")
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("Select folder containing numbered MP4 files (e.g. C:\\Videos\\Stotras or G:\\My Drive\\...)")
        self.folder_edit.textChanged.connect(lambda _t: self._watch_watcher.reset())
        btn_browse = QPushButton("Browse Folder...")
        btn_browse.clicked.connect(self._browse_folder)
        btn_open_dir = QPushButton("📁 Open Folder")
        btn_open_dir.clicked.connect(self._open_target_folder)

        folder_row.addWidget(lbl_folder)
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(btn_browse)
        folder_row.addWidget(btn_open_dir)
        self.card_source.add_layout(folder_row)

        # Prefix & Scan Button Row
        prefix_row = QHBoxLayout()
        lbl_prefix = QLabel("Filename Prefix:")
        lbl_prefix.setFixedWidth(120)
        lbl_prefix.setStyleSheet("font-weight: 600;")
        self.prefix_edit = QLineEdit("SSH")
        self.prefix_edit.setPlaceholderText("Exact prefix before numeric suffix (e.g. SSH)")
        self.prefix_edit.textChanged.connect(lambda _t: self._watch_watcher.reset())
        self.btn_scan = QPushButton("🔍 Scan MP4 Files")
        self.btn_scan.setFixedWidth(160)
        self.btn_scan.clicked.connect(self._start_scan)

        prefix_row.addWidget(lbl_prefix)
        prefix_row.addWidget(self.prefix_edit, 1)
        prefix_row.addWidget(self.btn_scan)
        self.card_source.add_layout(prefix_row)

        # Scan Status Box
        self.lbl_scan_status = QLabel("Click 'Scan MP4 Files' to preview matched files, durations, and numeric suffixes.")
        self.lbl_scan_status.setObjectName("ForecastBox")
        self.lbl_scan_status.setWordWrap(True)
        self.card_source.add_widget(self.lbl_scan_status)

        # Detected MP4 Files Table
        self.table_scan = QTableWidget(0, 3)
        self.table_scan.setHorizontalHeaderLabels(["Filename", "Duration (seconds)", "Numeric Suffix"])
        self.table_scan.setMinimumHeight(140)
        self.table_scan.setMaximumHeight(220)
        self.table_scan.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_scan.setSelectionBehavior(QTableWidget.SelectRows)
        shdr = self.table_scan.horizontalHeader()
        shdr.setSectionResizeMode(0, QHeaderView.Stretch)
        shdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        shdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.card_source.add_widget(self.table_scan)

        # Collapsible Live Folder Diff Preview toolbar + table
        diff_hdr_row = QHBoxLayout()
        diff_hdr_row.setSpacing(SPACING["sm"])
        self.btn_toggle_diff_preview = QPushButton("▸ Live Folder Diff Preview")
        self.btn_toggle_diff_preview.setObjectName("TableActionBtn")
        self.btn_toggle_diff_preview.setCheckable(True)
        self.btn_toggle_diff_preview.setChecked(False)
        self.btn_toggle_diff_preview.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_diff_preview.clicked.connect(self._toggle_diff_preview)

        self.btn_preview_diff = QPushButton("⚡ Preview Batch Diff")
        self.btn_preview_diff.setObjectName("TableActionBtnPrimary")
        self.btn_preview_diff.setCursor(Qt.PointingHandCursor)
        self.btn_preview_diff.setToolTip("Dry-run next cumulative merge output without modifying files on disk")
        self.btn_preview_diff.clicked.connect(self.refresh_diff_preview)

        self.lbl_diff_summary = QLabel("Dry-run next cumulative merge target without modifying files.")
        self.lbl_diff_summary.setObjectName("CardSub")

        diff_hdr_row.addWidget(self.btn_toggle_diff_preview)
        diff_hdr_row.addWidget(self.btn_preview_diff)
        diff_hdr_row.addWidget(self.lbl_diff_summary, 1)
        self.card_source.add_layout(diff_hdr_row)

        self.diff_preview_panel = QFrame()
        self.diff_preview_panel.setObjectName("NestedOptionsFrame")
        diff_panel_l = QVBoxLayout(self.diff_preview_panel)
        diff_panel_l.setContentsMargins(SPACING["sm"], SPACING["sm"], SPACING["sm"], SPACING["sm"])
        diff_panel_l.setSpacing(SPACING["xs"])

        self.table_diff_preview = QTableWidget(0, 4)
        self.table_diff_preview.setHorizontalHeaderLabels(
            ["Source Match", "Planned Output Name", "Cumulative Duration (s)", "Status"]
        )
        self.table_diff_preview.setMinimumHeight(105)
        self.table_diff_preview.setMaximumHeight(175)
        self.table_diff_preview.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_diff_preview.setSelectionBehavior(QTableWidget.SelectRows)
        dhdr = self.table_diff_preview.horizontalHeader()
        dhdr.setSectionResizeMode(0, QHeaderView.Stretch)
        dhdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        dhdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        dhdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        diff_panel_l.addWidget(self.table_diff_preview)

        self.diff_preview_panel.setVisible(False)
        self.card_source.add_widget(self.diff_preview_panel)

        layout.addWidget(self.card_source)

        # --- Card 2: Processing & Encoding Options ---
        card_opts = FluentCard(
            "⚙️ Cumulative Merging & Encoding Options",
            "Output suffix = sum of all merged files' numeric suffixes. Each cycle feeds back into the next cycle."
        )

        row_params = QHBoxLayout()
        row_params.setSpacing(14)

        # Target Duration
        td_box = QVBoxLayout()
        lbl_td = QLabel("Target Duration (sec, MM:SS, HH:MM:SS):")
        lbl_td.setStyleSheet("font-weight: 600;")
        self.target_edit = QLineEdit("30")
        self.target_edit.setPlaceholderText("e.g. 30, 01:30, or 00:05:00")
        td_box.addWidget(lbl_td)
        td_box.addWidget(self.target_edit)
        row_params.addLayout(td_box, 1)

        # Auto Process Count (Cycles)
        cy_box = QVBoxLayout()
        lbl_cy = QLabel("Auto Process Count (Cycles):")
        lbl_cy.setStyleSheet("font-weight: 600;")
        self.spin_cycles = QSpinBox()
        self.spin_cycles.setRange(1, 2147483647)
        self.spin_cycles.setValue(1)
        cy_box.addWidget(lbl_cy)
        cy_box.addWidget(self.spin_cycles)
        row_params.addLayout(cy_box, 1)

        # Audio Boost Multiplier
        ab_box = QVBoxLayout()
        lbl_ab = QLabel("Audio Boost Multiplier (1.0x = Original):")
        lbl_ab.setStyleSheet("font-weight: 600;")
        self.spin_audio_boost = QDoubleSpinBox()
        self.spin_audio_boost.setRange(0.001, 1000000000.0)
        self.spin_audio_boost.setValue(1.0)
        self.spin_audio_boost.setDecimals(2)
        self.spin_audio_boost.setSuffix("x")
        ab_box.addWidget(lbl_ab)
        ab_box.addWidget(self.spin_audio_boost)
        row_params.addLayout(ab_box, 1)

        card_opts.add_layout(row_params)

        # Hardware & Quality Row
        row_hw = QHBoxLayout()
        row_hw.setSpacing(14)

        enc_box = QVBoxLayout()
        lbl_enc = QLabel("Video Encoding Mode / Target GPU:")
        lbl_enc.setStyleSheet("font-weight: 600;")
        self.combo_encoder = QComboBox()
        self.combo_encoder.addItem("Auto (Best Available GPU / CPU)")
        for d in self.hardware_mgr.devices:
            if d.vendor != "CPU":
                self.combo_encoder.addItem(d.display_name)
        self.combo_encoder.addItem("CPU (All Available Cores)")
        enc_box.addWidget(lbl_enc)
        enc_box.addWidget(self.combo_encoder)
        row_hw.addLayout(enc_box, 2)

        crf_box = QVBoxLayout()
        lbl_crf = QLabel("Video Quality (CRF / CQ):")
        lbl_crf.setStyleSheet("font-weight: 600;")
        self.spin_crf = QSpinBox()
        self.spin_crf.setRange(0, 63)
        self.spin_crf.setValue(20)
        crf_box.addWidget(lbl_crf)
        crf_box.addWidget(self.spin_crf)
        row_hw.addLayout(crf_box, 1)

        pr_box = QVBoxLayout()
        lbl_pr = QLabel("Encoder Preset:")
        lbl_pr.setStyleSheet("font-weight: 600;")
        self.combo_preset = QComboBox()
        self.combo_preset.addItems(["ultrafast", "veryfast", "fast", "medium", "slow"])
        self.combo_preset.setCurrentText("veryfast")
        pr_box.addWidget(lbl_pr)
        pr_box.addWidget(self.combo_preset)
        row_hw.addLayout(pr_box, 1)

        card_opts.add_layout(row_hw)

        # Folder Retention Option Row (1 - 1000 max latest MP4s)
        retention_frame = QFrame()
        retention_frame.setObjectName("NestedOptionsFrame")
        ret_vbox = QVBoxLayout(retention_frame)
        ret_vbox.setContentsMargins(12, 8, 12, 8)
        ret_vbox.setSpacing(6)

        ret_layout = QHBoxLayout()
        ret_layout.setSpacing(12)

        self.chk_max_keep = QCheckBox("Auto-Keep Only Latest MP4s in Target Folder:")
        self.chk_max_keep.setChecked(False)
        self.chk_max_keep.setToolTip(
            "When enabled (e.g. set to 100), if the target folder has 101 or more MP4 files, "
            "only the latest N files are kept and older ones are pruned automatically."
        )

        self.spin_max_keep = QSpinBox()
        self.spin_max_keep.setRange(1, 1000)
        self.spin_max_keep.setValue(100)
        self.spin_max_keep.setSuffix(" MP4s")
        self.spin_max_keep.setEnabled(False)
        self.spin_max_keep.setFixedWidth(120)
        self.chk_max_keep.toggled.connect(self.spin_max_keep.setEnabled)

        self.chk_archive_pruned = QCheckBox("Move pruned to _pruned_archive/")
        self.chk_archive_pruned.setChecked(False)
        self.chk_archive_pruned.setEnabled(False)
        self.chk_max_keep.toggled.connect(self.chk_archive_pruned.setEnabled)

        self.btn_preview_prune = QPushButton("🔍 Preview Prune")
        self.btn_preview_prune.clicked.connect(self._preview_retention_prune)

        ret_layout.addWidget(self.chk_max_keep)
        ret_layout.addWidget(self.spin_max_keep)
        ret_layout.addWidget(self.chk_archive_pruned)
        ret_layout.addWidget(self.btn_preview_prune)
        ret_layout.addStretch()
        ret_vbox.addLayout(ret_layout)

        watch_layout = QHBoxLayout()
        watch_layout.setSpacing(12)
        self.chk_auto_watch = QCheckBox("Watch Auto-Pilot (Auto-Merge New Clips):")
        self.chk_auto_watch.toggled.connect(self._on_watch_toggled)
        self.spin_watch_interval_sec = QSpinBox()
        self.spin_watch_interval_sec.setRange(1, 300)
        self.spin_watch_interval_sec.setValue(5)
        self.spin_watch_interval_sec.setSuffix(" sec")
        self.spin_watch_interval_sec.valueChanged.connect(self._on_watch_interval_changed)
        self.spin_watch_interval = self.spin_watch_interval_sec
        lbl_watch_hint = QLabel("(Non-blocking poll; skips incomplete/locked MP4s before launching MP4AutoWorker)")
        lbl_watch_hint.setObjectName("CardSub")
        watch_layout.addWidget(self.chk_auto_watch)
        watch_layout.addWidget(self.spin_watch_interval_sec)
        watch_layout.addWidget(lbl_watch_hint, 1)
        ret_vbox.addLayout(watch_layout)

        card_opts.add_widget(retention_frame)

        # Action Buttons
        action_row = QHBoxLayout()
        action_row.addStretch()

        self.btn_stop = QPushButton("⏹ Stop / Cancel")
        self.btn_stop.setObjectName("DangerBtn")
        self.btn_stop.setVisible(False)
        self.btn_stop.setCursor(Qt.PointingHandCursor)
        self.btn_stop.clicked.connect(self._cancel_processing)

        self.btn_start = QPushButton("▶  START CUMULATIVE PROCESSING")
        self.btn_start.setObjectName("PrimaryBtn")
        self.btn_start.setMinimumWidth(260)
        self.btn_start.setMinimumHeight(38)
        self.btn_start.setCursor(Qt.PointingHandCursor)
        self.btn_start.clicked.connect(self._start_processing)

        action_row.addWidget(self.btn_stop)
        action_row.addWidget(self.btn_start)
        card_opts.add_layout(action_row)

        layout.addWidget(card_opts)

        # --- Card 3: Live Progress & Generated Outputs ---
        self.card_monitor = FluentCard(
            "🎬 Live Processing Monitor & Generated Outputs",
            "Real-time cumulative cycle progress, FFmpeg telemetry, and generated MP4 files."
        )

        hdr_row = QHBoxLayout()
        self.lbl_cycle_status = QLabel("Ready — Configure folder & prefix above, then click Start.")
        self.lbl_cycle_status.setObjectName("ActiveRoundInfo")
        hdr_row.addWidget(self.lbl_cycle_status, 1)

        self.badge_status = StatusBadge("idle")
        hdr_row.addWidget(self.badge_status)
        self.card_monitor.add_layout(hdr_row)

        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 100)
        self.prog_bar.setValue(0)
        self.prog_bar.setFixedHeight(20)
        self.card_monitor.add_widget(self.prog_bar)

        # Telemetry Chips
        chips_row = QHBoxLayout()
        chips_row.setSpacing(12)
        self.lbl_speed = self._make_chip(chips_row, "SPEED", "--")
        self.lbl_fps = self._make_chip(chips_row, "ENCODER FPS", "--")
        self.lbl_eta = self._make_chip(chips_row, "CYCLE ETA", "--:--")
        self.lbl_elapsed = self._make_chip(chips_row, "ELAPSED", "00:00")
        self.card_monitor.add_layout(chips_row)

        # Real-time Log Box
        self.txt_log = QPlainTextEdit()
        self.txt_log.setObjectName("LogView")
        self.txt_log.setReadOnly(True)
        self.txt_log.setMinimumHeight(180)
        self.txt_log.setMaximumBlockCount(3000)
        self.card_monitor.add_widget(self.txt_log)

        # Generated Outputs Table
        lbl_out_hdr = QLabel("Generated Cycle Outputs:")
        lbl_out_hdr.setStyleSheet("font-weight: 700; margin-top: 6px;")
        self.card_monitor.add_widget(lbl_out_hdr)

        self.table_results = QTableWidget(0, 6)
        self.table_results.setHorizontalHeaderLabels(
            ["Cycle", "Files Merged", "Output Filename", "Actual Duration (s)", "Speed Multiplier", "Actions"]
        )
        self.table_results.setMinimumHeight(140)
        self.table_results.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_results.setSelectionBehavior(QTableWidget.SelectRows)
        rhdr = self.table_results.horizontalHeader()
        rhdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        rhdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        rhdr.setSectionResizeMode(2, QHeaderView.Stretch)
        rhdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        rhdr.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        rhdr.setSectionResizeMode(5, QHeaderView.Fixed)
        self.table_results.setColumnWidth(5, 145)
        self.card_monitor.add_widget(self.table_results)

        layout.addWidget(self.card_monitor)
        layout.addStretch()

        self.scroll.setWidget(content)
        r_layout.addWidget(self.scroll, 1)
        self._sync_watch_status_badge(False)

    def _load_saved_settings(self) -> None:
        if not self.db:
            return
        self._loading_settings = True
        try:
            folder = self.db.get_setting("mp4auto_folder", "")
            if folder:
                self.folder_edit.setText(folder)
            prefix = self.db.get_setting("mp4auto_prefix", "")
            if prefix:
                self.prefix_edit.setText(prefix)
            target = self.db.get_setting("mp4auto_target", "")
            if target:
                self.target_edit.setText(target)
            cycles = self.db.get_setting("mp4auto_cycles", "")
            if cycles:
                self.spin_cycles.setValue(int(cycles))
            boost = self.db.get_setting("mp4auto_audio_boost", "")
            if boost:
                self.spin_audio_boost.setValue(float(boost))
            enc = self.db.get_setting("mp4auto_encoder", "")
            if enc:
                idx = self.combo_encoder.findText(enc)
                if idx >= 0:
                    self.combo_encoder.setCurrentIndex(idx)
            crf = self.db.get_setting("mp4auto_crf", "")
            if crf:
                self.spin_crf.setValue(int(crf))
            preset = self.db.get_setting("mp4auto_preset", "")
            if preset:
                self.combo_preset.setCurrentText(preset)
            mk_enabled = self.db.get_setting("mp4auto_max_keep_enabled", "0")
            self.chk_max_keep.setChecked(mk_enabled == "1")
            mk_val = self.db.get_setting("mp4auto_max_keep", "100")
            if mk_val:
                self.spin_max_keep.setValue(int(mk_val))
            self.chk_archive_pruned.setChecked(self.db.get_setting("mp4auto_archive_pruned", "0") == "1")
            wi = self.db.get_setting("mp4auto_watch_interval", "5")
            if wi:
                self.spin_watch_interval_sec.setValue(max(1, min(300, int(wi))))
            self.chk_auto_watch.setChecked(self.db.get_setting("mp4auto_watch_enabled", "0") == "1")
            self._watch_profiles = load_watch_profiles(self.db)
            self._refresh_watch_profiles_combo()
        except Exception:
            pass
        finally:
            self._loading_settings = False
        self._sync_watch_status_badge(self.chk_auto_watch.isChecked())

    def _refresh_watch_profiles_combo(self) -> None:
        if not hasattr(self, "combo_watch_profiles"):
            return
        self.combo_watch_profiles.blockSignals(True)
        self.combo_watch_profiles.clear()
        self.combo_watch_profiles.addItem("-- Saved Watch Profiles --", -1)
        for idx, p in enumerate(self._watch_profiles):
            label = f"{p.get('name', 'Profile')} [{p.get('prefix', 'SSH')}]"
            self.combo_watch_profiles.addItem(label, idx)
        self.combo_watch_profiles.blockSignals(False)

    def _on_watch_profile_selected(self, combo_idx: int) -> None:
        pidx = self.combo_watch_profiles.itemData(combo_idx)
        if pidx is None or int(pidx) < 0 or int(pidx) >= len(self._watch_profiles):
            return
        self.apply_watch_profile(self._watch_profiles[int(pidx)])

    def apply_watch_profile(self, prof: Dict[str, Any]) -> None:
        """Apply a saved MP4Auto Watch Profile cleanly."""
        if "folder" in prof:
            self.folder_edit.setText(str(prof["folder"]))
        if "prefix" in prof:
            self.prefix_edit.setText(str(prof["prefix"]))
        if "target" in prof:
            self.target_edit.setText(str(prof["target"]))
        if "cycles" in prof:
            self.spin_cycles.setValue(int(prof["cycles"]))
        if "audio_boost" in prof:
            self.spin_audio_boost.setValue(float(prof["audio_boost"]))
        if "max_keep_enabled" in prof:
            self.chk_max_keep.setChecked(bool(prof["max_keep_enabled"]))
        if "max_keep" in prof:
            self.spin_max_keep.setValue(int(prof["max_keep"]))
        if "watch_interval" in prof:
            self.spin_watch_interval_sec.setValue(max(1, min(300, int(prof["watch_interval"]))))
        self._watch_watcher.reset()
        self._save_settings()

    def save_current_watch_profile(self, name: str) -> Dict[str, Any]:
        """Save or overwrite a named MP4Auto Watch Profile and persist it."""
        clean = (name or "").strip() or "Watch Profile"
        prof = {
            "name": clean,
            "folder": self.folder_edit.text().strip(),
            "prefix": self.prefix_edit.text().strip(),
            "target": self.target_edit.text().strip(),
            "cycles": int(self.spin_cycles.value()),
            "audio_boost": float(self.spin_audio_boost.value()),
            "max_keep_enabled": bool(self.chk_max_keep.isChecked()),
            "max_keep": int(self.spin_max_keep.value()),
            "watch_interval": int(self.spin_watch_interval_sec.value()),
        }
        self._watch_profiles = [p for p in self._watch_profiles if p.get("name") != clean] + [prof]
        save_watch_profiles(self.db, self._watch_profiles)
        self._refresh_watch_profiles_combo()
        return prof

    def _save_watch_profile_dialog(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Watch Profile", "Profile name:")
        if not ok or not name.strip():
            return
        self.save_current_watch_profile(name.strip())

    def _delete_watch_profile(self) -> None:
        pidx = self.combo_watch_profiles.currentData()
        if pidx is not None and 0 <= int(pidx) < len(self._watch_profiles):
            self._watch_profiles.pop(int(pidx))
            save_watch_profiles(self.db, self._watch_profiles)
            self._refresh_watch_profiles_combo()

    def reload_from_db(self) -> None:
        self._load_saved_settings()

    def _save_settings(self) -> None:
        if not self.db:
            return
        try:
            self.db.set_setting("mp4auto_folder", self.folder_edit.text().strip())
            self.db.set_setting("mp4auto_prefix", self.prefix_edit.text().strip())
            self.db.set_setting("mp4auto_target", self.target_edit.text().strip())
            self.db.set_setting("mp4auto_cycles", str(self.spin_cycles.value()))
            self.db.set_setting("mp4auto_audio_boost", str(self.spin_audio_boost.value()))
            self.db.set_setting("mp4auto_encoder", self.combo_encoder.currentText())
            self.db.set_setting("mp4auto_crf", str(self.spin_crf.value()))
            self.db.set_setting("mp4auto_preset", self.combo_preset.currentText())
            self.db.set_setting("mp4auto_max_keep_enabled", "1" if self.chk_max_keep.isChecked() else "0")
            self.db.set_setting("mp4auto_max_keep", str(self.spin_max_keep.value()))
            self.db.set_setting("mp4auto_archive_pruned", "1" if self.chk_archive_pruned.isChecked() else "0")
            self.db.set_setting("mp4auto_watch_enabled", "1" if self.chk_auto_watch.isChecked() else "0")
            self.db.set_setting("mp4auto_watch_interval", str(self.spin_watch_interval_sec.value()))
        except Exception:
            pass

    def _sync_watch_status_badge(self, enabled: bool) -> None:
        if not hasattr(self, "badge_watch_status"):
            return
        self.badge_watch_status.set_status("completed" if enabled else "queued")
        self.badge_watch_status.setText("  WATCH: ON  " if enabled else "  WATCH: OFF  ")
        interval = int(self.spin_watch_interval_sec.value()) if hasattr(self, "spin_watch_interval_sec") else 5
        self.badge_watch_status.setToolTip(
            f"Watch Auto-Pilot is ON (polling every {interval}s) — synced with Hub"
            if enabled
            else "Watch Auto-Pilot is OFF — synced with Hub"
        )

    def set_watch_mode(self, enabled: bool) -> None:
        """Enable or disable Watch Auto-Pilot cleanly."""
        self.chk_auto_watch.setChecked(bool(enabled))

    def _on_watch_interval_changed(self, value: int) -> None:
        self._watch_timer.setInterval(max(1, int(value)) * 1000)
        self._sync_watch_status_badge(self.chk_auto_watch.isChecked())
        if not self._loading_settings and self.db:
            self.db.set_setting("mp4auto_watch_interval", str(int(value)))

    def _on_watch_toggled(self, enabled: bool) -> None:
        self._watch_timer.setInterval(max(1, int(self.spin_watch_interval_sec.value())) * 1000)
        if enabled:
            self._watch_watcher.reset()
            self._watch_timer.start()
        else:
            self._watch_timer.stop()
        self._sync_watch_status_badge(bool(enabled))
        if not self._loading_settings:
            self._save_settings()
        self.watch_status_changed.emit(bool(enabled))

    def _watch_tick(self) -> None:
        if getattr(self, "_disposed", False) or self._is_running:
            return
        folder = self.folder_edit.text().strip()
        prefix = self.prefix_edit.text().strip()
        if not folder or not prefix or not os.path.isdir(folder):
            return
        poll_res = self._watch_watcher.poll(
            folder=folder,
            prefix=prefix,
            ignore_names=self._watch_ignored_outputs,
        )
        if not poll_res.should_trigger:
            return
        exclude = set(poll_res.skipped_unstable) if poll_res.skipped_unstable else None
        self._start_processing(exclude_names=exclude)

    def _on_watch_trigger_ready(self, sig: tuple) -> None:
        if getattr(self, "_disposed", False) or self._is_running or sig == self._watch_last_signature:
            return
        self._watch_last_signature = sig
        self._start_processing()

    def _preview_retention_prune(self) -> None:
        folder = self.folder_edit.text().strip()
        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(self, "Invalid Folder", "Please select a valid folder first.")
            return
        limit = self.spin_max_keep.value()
        plan = MP4AutoEngine.plan_retention_prune(folder, max_keep=limit)
        keep_names = [p.name for p in plan["keep"]]
        prune_names = [p.name for p in plan["prune"]]
        if not prune_names:
            QMessageBox.information(
                self,
                "Retention Dry-Run",
                f"No files would be pruned (found {len(keep_names)} MP4s, limit is {limit}).",
            )
            return
        mode_txt = "moved to _pruned_archive/" if self.chk_archive_pruned.isChecked() else "deleted"
        sample = "\n".join(f"• {n}" for n in prune_names[:20])
        if len(prune_names) > 20:
            sample += f"\n... (+{len(prune_names) - 20} more)"
        QMessageBox.information(
            self,
            "Retention Dry-Run Preview",
            f"Keeping latest {len(keep_names)} MP4(s).\n"
            f"{len(prune_names)} older MP4(s) would be {mode_txt}:\n\n{sample}",
        )

    def _make_chip(self, parent_layout: QHBoxLayout, title: str, initial: str) -> QLabel:
        frame = QFrame()
        frame.setObjectName("TelemetryChip")
        vbox = QVBoxLayout(frame)
        vbox.setContentsMargins(10, 8, 10, 8)
        vbox.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setObjectName("ChipTitle")
        lbl_v = QLabel(initial)
        lbl_v.setObjectName("ChipValue")

        vbox.addWidget(lbl_t)
        vbox.addWidget(lbl_v)
        parent_layout.addWidget(frame, 1)
        return lbl_v

    def _scroll_to(self, section: int) -> None:
        self.nav_setup.setChecked(section == 0)
        self.nav_logs.setChecked(section == 1)
        bar = self.scroll.verticalScrollBar()
        if section == 0:
            bar.setValue(0)
        else:
            bar.setValue(bar.maximum())

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def update_theme_ui(self, theme_name: str) -> None:
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, theme_name)
        self._sync_watch_status_badge(self.chk_auto_watch.isChecked())

    def apply_theme(self, theme_name: str) -> None:
        self.update_theme_ui(theme_name)

    def flush_state_to_db(self) -> None:
        self._save_settings()

    def dispose_workspace(self) -> None:
        self._disposed = True
        self._diff_preview_gen += 1
        self._diff_preview_busy = False
        self._elapsed_timer.stop()
        self._watch_timer.stop()
        if self._cancel_event is not None:
            self._cancel_event.set()
        ctrl = self._process_holder[0] if self._process_holder else None
        if ctrl is not None:
            try:
                ctrl.kill()
            except Exception:
                pass

    def open_file(self, path: str) -> None:
        """Set target folder from a dropped directory or video file."""
        if not path:
            return
        folder = path if os.path.isdir(path) else (os.path.dirname(path) if os.path.isfile(path) else "")
        if folder and os.path.isdir(folder):
            self.folder_edit.setText(folder)
            self._save_settings()

    def _browse_folder(self) -> None:
        start_dir = self.folder_edit.text().strip()
        if not start_dir or not os.path.isdir(start_dir):
            start_dir = os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, "Select Source Folder with MP4 Files", start_dir)
        if d:
            self.folder_edit.setText(d)

    def _open_target_folder(self) -> None:
        d = self.folder_edit.text().strip()
        if d and os.path.isdir(d):
            open_path(d)
        else:
            QMessageBox.information(self, "Folder Not Found", "Please select a valid folder first.")

    def _start_scan(self) -> None:
        folder = self.folder_edit.text().strip()
        prefix = self.prefix_edit.text().strip()
        if not folder:
            QMessageBox.warning(self, "Missing Folder", "Please choose or enter a target folder.")
            return
        if not prefix:
            QMessageBox.warning(self, "Missing Prefix", "Please enter the filename prefix (e.g. SSH).")
            return

        self.btn_scan.setEnabled(False)
        self.btn_scan.setText("Scanning...")
        self.lbl_scan_status.setText("Probing matching MP4 files via ffprobe...")
        self._save_settings()

        def worker():
            try:
                res = self.engine.scan_folder(folder, prefix)
                self.bridge.scan_finished.emit(res)
            except Exception as exc:
                self.bridge.scan_failed.emit(str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _set_diff_preview_expanded(self, expanded: bool) -> None:
        self.diff_preview_panel.setVisible(bool(expanded))
        self.btn_toggle_diff_preview.blockSignals(True)
        self.btn_toggle_diff_preview.setChecked(bool(expanded))
        self.btn_toggle_diff_preview.setText("▾ Live Folder Diff Preview" if expanded else "▸ Live Folder Diff Preview")
        self.btn_toggle_diff_preview.blockSignals(False)

    def _toggle_diff_preview(self, checked: Optional[bool] = None) -> None:
        show = self.diff_preview_panel.isHidden() if checked is None else bool(checked)
        self._set_diff_preview_expanded(show)
        if show and self.table_diff_preview.rowCount() == 0:
            folder = self.folder_edit.text().strip()
            prefix = self.prefix_edit.text().strip()
            if folder and prefix and os.path.isdir(folder):
                self.refresh_diff_preview()

    def refresh_diff_preview(self) -> None:
        """Compute and populate the Live Folder Diff Preview table off the Qt GUI thread."""
        if getattr(self, "_disposed", False):
            return
        folder = self.folder_edit.text().strip()
        prefix = self.prefix_edit.text().strip()
        target_dur = self.target_edit.text().strip() or "30"
        cycles = int(self.spin_cycles.value())
        max_keep = self.spin_max_keep.value() if self.chk_max_keep.isChecked() else None

        self._diff_preview_gen += 1
        gen = self._diff_preview_gen
        self._set_diff_preview_expanded(True)

        if not folder or not prefix or not os.path.isdir(folder):
            self._diff_preview_busy = False
            self.table_diff_preview.setRowCount(0)
            self.lbl_diff_summary.setText("No matching MP4 batch ready in selected folder.")
            return

        self._diff_preview_busy = True
        self.lbl_diff_summary.setText("Calculating live folder diff preview...")
        worker = _DiffPreviewWorker(
            gen,
            self.bridge,
            lambda: self.engine.preview_next_batch(
                folder=folder,
                prefix=prefix,
                target_duration=target_dur,
                cycles=cycles,
                max_keep_mp4s=max_keep,
            ),
        )
        QThreadPool.globalInstance().start(worker)

    def _on_diff_preview_ready(self, gen: int, plan: Any) -> None:
        if getattr(self, "_disposed", False) or gen != self._diff_preview_gen:
            return
        self._diff_preview_busy = False
        rows = list(plan or [])
        self.table_diff_preview.setRowCount(0)
        for row_idx, item in enumerate(rows):
            self.table_diff_preview.insertRow(row_idx)
            sources = ", ".join(item.get("source_files") or [])
            out_name = str(item.get("planned_output_name") or "--")
            cum_sec = float(item.get("cumulative_seconds") or 0.0)
            status = str(item.get("status") or "")
            self.table_diff_preview.setItem(row_idx, 0, QTableWidgetItem(sources))
            self.table_diff_preview.setItem(row_idx, 1, QTableWidgetItem(out_name))
            self.table_diff_preview.setItem(row_idx, 2, QTableWidgetItem(f"{cum_sec:.3f}s"))
            self.table_diff_preview.setItem(row_idx, 3, QTableWidgetItem(status))

        if rows:
            last = rows[-1]
            target_lbl = last.get("planned_output_name") or last.get("status")
            self.lbl_diff_summary.setText(f"Planned {len(rows)} cycle(s) -> {target_lbl}")
        else:
            self.lbl_diff_summary.setText("No matching MP4 batch ready in selected folder.")

    def _on_diff_preview_failed(self, gen: int, err: str) -> None:
        if getattr(self, "_disposed", False) or gen != self._diff_preview_gen:
            return
        self._diff_preview_busy = False
        self.table_diff_preview.setRowCount(0)
        self.lbl_diff_summary.setText(f"Diff preview error: {err}")

    def _on_scan_finished(self, res: MP4ScanResult) -> None:
        if getattr(self, "_disposed", False):
            return
        self.btn_scan.setEnabled(True)
        self.btn_scan.setText("🔍 Scan MP4 Files")
        self.lbl_scan_status.setText(res.status_message)

        self.table_scan.setRowCount(0)
        for row_idx, row in enumerate(res.rows):
            self.table_scan.insertRow(row_idx)
            self.table_scan.setItem(row_idx, 0, QTableWidgetItem(str(row[0])))
            self.table_scan.setItem(row_idx, 1, QTableWidgetItem(f"{row[1]:.3f}"))
            self.table_scan.setItem(row_idx, 2, QTableWidgetItem(str(row[2])))

    def _on_scan_failed(self, err: str) -> None:
        if getattr(self, "_disposed", False):
            return
        self.btn_scan.setEnabled(True)
        self.btn_scan.setText("🔍 Scan MP4 Files")
        self.lbl_scan_status.setText(f"❌ Scan error: {err}")
        self.table_scan.setRowCount(0)

    def _start_processing(self, exclude_names: Optional[set[str]] = None) -> None:
        if getattr(self, "_disposed", False) or self._is_running:
            return

        folder = self.folder_edit.text().strip()
        prefix = self.prefix_edit.text().strip()
        target_dur = self.target_edit.text().strip()

        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(self, "Invalid Folder", "Please select a valid folder containing MP4 files.")
            return
        if not prefix:
            QMessageBox.warning(self, "Missing Prefix", "Please enter a filename prefix.")
            return

        self._is_running = True
        self._cancel_event = threading.Event()
        self._process_holder = [None]
        self._start_time = time.time()
        self._elapsed_timer.start()

        self.btn_start.setEnabled(False)
        self.btn_scan.setEnabled(False)
        self.btn_stop.setVisible(True)
        self.btn_stop.setEnabled(True)
        self.badge_status.set_status("running")
        self.prog_bar.setValue(0)
        self.lbl_speed.setText("--")
        self.lbl_fps.setText("--")
        self.lbl_eta.setText("--:--")
        self.lbl_elapsed.setText("00:00")
        self.txt_log.clear()
        self.table_results.setRowCount(0)
        self.lbl_cycle_status.setText("Initializing cumulative processing...")

        cycles = self.spin_cycles.value()
        audio_boost = self.spin_audio_boost.value()
        encoder_choice = self.combo_encoder.currentText()
        crf = self.spin_crf.value()
        preset = self.combo_preset.currentText()
        max_keep_mp4s = self.spin_max_keep.value() if self.chk_max_keep.isChecked() else None
        archive_pruned = self.chk_archive_pruned.isChecked()
        self._save_settings()

        run_kwargs: Dict[str, Any] = {
            "folder": folder,
            "prefix": prefix,
            "target_duration": target_dur,
            "cycles": cycles,
            "audio_boost": audio_boost,
            "encoder_choice": encoder_choice,
            "crf": crf,
            "preset": preset,
            "max_keep_mp4s": max_keep_mp4s,
            "archive_pruned": archive_pruned,
            "cancel_event": self._cancel_event,
            "process_holder": self._process_holder,
        }
        if exclude_names:
            run_kwargs["exclude_names"] = set(exclude_names)

        worker = MP4AutoWorker(self.engine, self.bridge, run_kwargs)
        QThreadPool.globalInstance().start(worker)

    def _cancel_processing(self) -> None:
        if not self._is_running:
            return
        if self._cancel_event:
            self._cancel_event.set()
        ctrl = self._process_holder[0] if self._process_holder else None
        if ctrl:
            ctrl.kill()
        self.btn_stop.setEnabled(False)
        self.lbl_cycle_status.setText("Cancelling active cycle...")

    def _append_log(self, line: str) -> None:
        if getattr(self, "_disposed", False):
            return
        self.txt_log.appendPlainText(line)
        sb = self.txt_log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_progress_updated(self, cycle: int, total_cycles: int, prog: JobProgress) -> None:
        if getattr(self, "_disposed", False):
            return
        overall = (((cycle - 1) + (prog.percent / 100.0)) / max(1, total_cycles)) * 100.0
        self.prog_bar.setValue(int(min(100, max(0, overall))))
        self.lbl_cycle_status.setText(
            f"Cycle {cycle}/{total_cycles} — Encoding ({prog.percent:.1f}%)"
        )
        self.lbl_speed.setText(prog.speed or "--")
        self.lbl_fps.setText(f"{prog.fps:.1f}" if prog.fps > 0 else "--")

        eta_s = int(max(0, prog.eta_sec))
        em, es = divmod(eta_s, 60)
        eh, em = divmod(em, 60)
        self.lbl_eta.setText(f"{eh:02d}:{em:02d}:{es:02d}" if eh > 0 else f"{em:02d}:{es:02d}")

    def _tick_elapsed(self) -> None:
        if getattr(self, "_disposed", False):
            return
        if self._start_time is not None and self._is_running:
            el = int(time.time() - self._start_time)
            em, es = divmod(el, 60)
            eh, em = divmod(em, 60)
            self.lbl_elapsed.setText(f"{eh:02d}:{em:02d}:{es:02d}" if eh > 0 else f"{em:02d}:{es:02d}")

    def _on_cycle_completed(self, res: MP4CycleResult) -> None:
        if getattr(self, "_disposed", False):
            return
        if res.output_filename:
            self._watch_ignored_outputs.add(res.output_filename)
        row_idx = self.table_results.rowCount()
        self.table_results.insertRow(row_idx)
        self.table_results.setItem(row_idx, 0, QTableWidgetItem(str(res.cycle)))
        self.table_results.setItem(row_idx, 1, QTableWidgetItem(str(res.files_merged)))
        self.table_results.setItem(row_idx, 2, QTableWidgetItem(res.output_filename))
        self.table_results.setItem(row_idx, 3, QTableWidgetItem(f"{res.actual_duration:.3f}"))
        self.table_results.setItem(row_idx, 4, QTableWidgetItem(f"{res.speed_multiplier:.6f}x"))

        # Action buttons
        act_w = QWidget()
        act_l = QHBoxLayout(act_w)
        act_l.setContentsMargins(4, 2, 4, 2)
        act_l.setSpacing(6)

        btn_open = QPushButton("🎬 Open")
        btn_open.setObjectName("TableActionBtnPrimary")
        btn_open.setFixedHeight(24)
        btn_open.clicked.connect(lambda _, p=res.output_path: self._open_file(p))

        btn_dir = QPushButton("📂 Folder")
        btn_dir.setObjectName("TableActionBtn")
        btn_dir.setFixedHeight(24)
        btn_dir.clicked.connect(lambda _, p=res.output_path: self._open_file_dir(p))

        act_l.addWidget(btn_open)
        act_l.addWidget(btn_dir)
        self.table_results.setCellWidget(row_idx, 5, act_w)

    def _open_file(self, path: str) -> None:
        if path and os.path.exists(path):
            open_path(path)

    def _open_file_dir(self, path: str) -> None:
        if path and os.path.exists(path):
            open_path(os.path.dirname(path))

    def _on_run_finished(self, results: List[MP4CycleResult]) -> None:
        if getattr(self, "_disposed", False):
            return
        self._is_running = False
        self._elapsed_timer.stop()
        self.btn_start.setEnabled(True)
        self.btn_scan.setEnabled(True)
        self.btn_stop.setVisible(False)
        self.badge_status.set_status("completed")
        self.prog_bar.setValue(100)
        self.lbl_eta.setText("00:00")
        self.lbl_cycle_status.setText(f"✅ Completed {len(results)} cumulative cycle(s).")

        banner = BannerAlert(
            title="MP4Auto Cumulative Processing Complete!",
            message=f"Generated {len(results)} merged MP4 file(s) in {self.folder_edit.text().strip()}",
            level="info",
        )
        self.banner_area.addWidget(banner)

    def _on_run_failed(self, err: str) -> None:
        if getattr(self, "_disposed", False):
            return
        self._is_running = False
        self._elapsed_timer.stop()
        self.btn_start.setEnabled(True)
        self.btn_scan.setEnabled(True)
        self.btn_stop.setVisible(False)

        is_cancelled = "cancelled" in err.lower()
        self.badge_status.set_status("cancelled" if is_cancelled else "failed")
        self.lbl_eta.setText("--:--")
        self.lbl_cycle_status.setText(
            "⏹ Processing cancelled." if is_cancelled else f"❌ Failed: {err.splitlines()[0][:120]}"
        )
        self._append_log(f"[ERROR] {err}")

        if not is_cancelled:
            banner = BannerAlert(
                title="MP4Auto Processing Failed",
                message=err.splitlines()[0][:140],
                level="error",
            )
            self.banner_area.addWidget(banner)
