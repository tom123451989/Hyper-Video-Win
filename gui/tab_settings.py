"""Settings & System Diagnostics tab for Hyper Video Win."""

from __future__ import annotations
import os
import sys
import shutil
import json
from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSpinBox, QDoubleSpinBox, QLineEdit, QFileDialog, QFrame,
    QMessageBox, QScrollArea, QComboBox, QCheckBox
)
from PySide6.QtCore import Qt, Signal, QTimer, QUrl
from PySide6.QtGui import QDesktopServices

from core.database import JobDatabase
from core.process_utils import find_ffmpeg_binary, open_path
from gui.components import FluentCard, sync_theme_selector
from gui.theme import THEME_CHOICES, set_mica_enabled, set_reduced_motion

STARTUP_CHOICES = [
    ("Welcome Screen (Default)", "welcome"),
    ("Reopen Last Used App", "last"),
    ("HyperVideo Win", "hypervideo"),
    ("MP4Auto Processor", "mp4auto"),
    ("HyperBatch Renamer", "renamer"),
    ("Text Writer", "textwriter"),
    ("Mantra Jaap", "mantrajaap"),
    ("HyperSheets Grid", "spreadsheet"),
    ("Hyper Mantra Counter (MC6)", "mc6"),
    ("MP4 Grid Player (VL1 1–10K)", "vl1"),
    ("PDF Thumbnail Viewer", "pdfviewer4"),
    ("500x Image Grid", "500i"),
    ("100x Audio Looper", "loop100"),
]

class TabSettings(QWidget):
    settings_saved = Signal()
    theme_changed = Signal(str)
    mica_changed = Signal(bool)
    reduce_motion_changed = Signal(bool)
    global_db_import_requested = Signal()
    global_db_export_requested = Signal()
    _update_checked = Signal(dict)

    def __init__(self, db: JobDatabase, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self._update_checked.connect(self._handle_update_result)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        scroll_layout = QVBoxLayout(content)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll_layout.setSpacing(16)

        # 1. Processing & Concurrency Card
        card_concurrency = FluentCard("⚙️ Worker Concurrency & Safety Headroom", "Configure multi-queue execution and disk safeguards")

        conc_row = QHBoxLayout()
        lbl_conc = QLabel("Max Concurrent Jobs:")
        lbl_conc.setStyleSheet("font-weight: 600;")
        self.spin_concurrency = QSpinBox()
        self.spin_concurrency.setRange(1, 8)
        val_conc = int(self.db.get_setting("max_concurrent_jobs", "2") or "2")
        self.spin_concurrency.setValue(val_conc)
        conc_row.addWidget(lbl_conc)
        conc_row.addWidget(self.spin_concurrency)
        conc_row.addStretch()
        card_concurrency.add_layout(conc_row)

        margin_row = QHBoxLayout()
        lbl_margin = QLabel("Disk Safety Margin:")
        lbl_margin.setStyleSheet("font-weight: 600;")
        self.spin_margin = QDoubleSpinBox()
        self.spin_margin.setRange(0.5, 50.0)
        val_margin = float(self.db.get_setting("disk_safety_margin_gb", "2.0") or "2.0")
        self.spin_margin.setValue(val_margin)
        self.spin_margin.setSuffix(" GB")
        margin_row.addWidget(lbl_margin)
        margin_row.addWidget(self.spin_margin)
        margin_row.addStretch()
        card_concurrency.add_layout(margin_row)

        def_out_row = QHBoxLayout()
        lbl_def_out = QLabel("Default Output Folder:")
        lbl_def_out.setStyleSheet("font-weight: 600;")
        self.edit_def_output = QLineEdit(self.db.get_setting("default_output_dir", ""))
        self.edit_def_output.setPlaceholderText("Leave empty to always default to input video folder...")
        btn_browse_def_out = QPushButton("Browse...")
        btn_browse_def_out.clicked.connect(self._browse_def_output)
        def_out_row.addWidget(lbl_def_out)
        def_out_row.addWidget(self.edit_def_output, 1)
        def_out_row.addWidget(btn_browse_def_out)
        card_concurrency.add_layout(def_out_row)

        scroll_layout.addWidget(card_concurrency)

        # 1b. System Tray & Thermal Guard Card
        card_tray_thermal = FluentCard(
            "🛡️ System Tray & Thermal Guard",
            "Minimize behavior to Windows/Desktop tray and automatic thermal encode protection",
        )
        self.chk_minimize_to_tray = QCheckBox("Minimize to System Tray when minimized or closing window")
        card_tray_thermal.add_widget(self.chk_minimize_to_tray)

        thermal_row = QHBoxLayout()
        self.chk_thermal_guard = QCheckBox("Enable Thermal Guard (auto-pause active encodes at limit)")
        thermal_row.addWidget(self.chk_thermal_guard)
        thermal_row.addSpacing(12)
        lbl_thermal = QLabel("Pause Threshold (5°C hysteresis):")
        lbl_thermal.setStyleSheet("font-weight: 600;")
        thermal_row.addWidget(lbl_thermal)
        self.spin_thermal_temp = QSpinBox()
        self.spin_thermal_temp.setRange(65, 105)
        self.spin_thermal_temp.setSuffix(" °C")
        thermal_row.addWidget(self.spin_thermal_temp)
        thermal_row.addStretch()
        card_tray_thermal.add_layout(thermal_row)
        self._load_tray_thermal_fields()

        scroll_layout.addWidget(card_tray_thermal)

        # 2. Appearance & Theme Card
        card_theme = FluentCard("🎨 Appearance & GUI Style", "Switch seamlessly between Fluent Dark, Light, Liquid Glass & Neumorphism")
        theme_row = QHBoxLayout()
        lbl_theme = QLabel("GUI Theme Style:")
        lbl_theme.setStyleSheet("font-weight: 600;")
        self.combo_theme = QComboBox()
        for key, label in THEME_CHOICES:
            self.combo_theme.addItem(label, key)

        current_saved_theme = (self.db.get_setting("theme", "dark") or "dark").lower()
        sync_theme_selector(self.combo_theme, current_saved_theme)

        self.combo_theme.currentIndexChanged.connect(self._on_theme_combo_changed)

        theme_row.addWidget(lbl_theme)
        theme_row.addWidget(self.combo_theme)
        theme_row.addStretch()
        card_theme.add_layout(theme_row)

        startup_row = QHBoxLayout()
        lbl_startup = QLabel("Startup Workspace:")
        lbl_startup.setStyleSheet("font-weight: 600;")
        self.combo_startup = QComboBox()
        for label, key in STARTUP_CHOICES:
            self.combo_startup.addItem(label, key)
        saved_startup = (self.db.get_setting("startup_target", "welcome") or "welcome").lower()
        idx_st = self.combo_startup.findData(saved_startup)
        self.combo_startup.setCurrentIndex(idx_st if idx_st >= 0 else 0)
        startup_row.addWidget(lbl_startup)
        startup_row.addWidget(self.combo_startup)
        startup_row.addStretch()
        card_theme.add_layout(startup_row)

        self.chk_mica_backdrop = QCheckBox("Enable Windows 11 Mica / Acrylic Backdrop")
        self.chk_mica_backdrop.setToolTip(
            "Applies native DWMWA_SYSTEMBACKDROP_TYPE (Mica / Acrylic) on Windows 11 22H2+ safely; no-op elsewhere."
        )
        self.chk_reduce_motion = QCheckBox("Reduce Motion (disable non-essential UI transition animations)")
        self._load_visual_prefs_fields()
        self.chk_mica_backdrop.toggled.connect(self._on_mica_toggled)
        self.chk_reduce_motion.toggled.connect(self._on_reduce_motion_toggled)
        card_theme.add_widget(self.chk_mica_backdrop)
        card_theme.add_widget(self.chk_reduce_motion)

        scroll_layout.addWidget(card_theme)

        # 3. FFmpeg Binaries Card
        card_ffmpeg = FluentCard("🎬 FFmpeg & FFprobe Integration", "Verify or specify custom paths to transcoding binaries")

        ff_row = QHBoxLayout()
        self.edit_ffmpeg = QLineEdit(self.db.get_setting("ffmpeg_path", "") or find_ffmpeg_binary("ffmpeg"))
        btn_ff_browse = QPushButton("Browse...")
        btn_ff_browse.clicked.connect(self._browse_ffmpeg)
        ff_row.addWidget(QLabel("FFmpeg:"))
        ff_row.addWidget(self.edit_ffmpeg, 1)
        ff_row.addWidget(btn_ff_browse)
        card_ffmpeg.add_layout(ff_row)

        probe_row = QHBoxLayout()
        self.edit_probe = QLineEdit(self.db.get_setting("ffprobe_path", "") or find_ffmpeg_binary("ffprobe"))
        btn_pr_browse = QPushButton("Browse...")
        btn_pr_browse.clicked.connect(self._browse_ffprobe)
        probe_row.addWidget(QLabel("FFprobe:"))
        probe_row.addWidget(self.edit_probe, 1)
        probe_row.addWidget(btn_pr_browse)
        card_ffmpeg.add_layout(probe_row)

        scroll_layout.addWidget(card_ffmpeg)

        # 3. Database Maintenance Card
        card_db = FluentCard("🗄️ Global Database & Storage Maintenance", "Backup, restore, and maintain unified SQLite storage for all 6 apps")

        lbl_db_path = QLabel(f"Database File: {self.db.db_path}")
        lbl_db_path.setObjectName("CardSub")
        card_db.add_widget(lbl_db_path)

        global_row = QHBoxLayout()
        btn_import_global = QPushButton("📥 Import Global Database (.db / .json)...")
        btn_import_global.setObjectName("PrimaryBtn")
        btn_import_global.setCursor(Qt.PointingHandCursor)
        btn_import_global.setToolTip(
            "Import a full Hyper Set Tools database (.db or .json) to restore or merge all 6 apps' data"
        )
        btn_import_global.clicked.connect(self.global_db_import_requested.emit)
        global_row.addWidget(btn_import_global)

        btn_export_global = QPushButton("📤 Export Global DB Backup (.db / .json)...")
        btn_export_global.setCursor(Qt.PointingHandCursor)
        btn_export_global.setToolTip(
            "Export one self-contained backup of all 6 apps (HyperVideo, MP4Auto, Renamer, Text Writer, Mantra Jaap & HyperSheets)"
        )
        btn_export_global.clicked.connect(self.global_db_export_requested.emit)
        global_row.addWidget(btn_export_global)
        global_row.addStretch()
        card_db.add_layout(global_row)

        db_btn_row = QHBoxLayout()
        btn_open_db = QPushButton("📂 Open DB Directory")
        btn_open_db.clicked.connect(self._open_db_dir)
        db_btn_row.addWidget(btn_open_db)

        btn_export_json = QPushButton("📄 Export Video History (JSON)")
        btn_export_json.clicked.connect(self._export_history_json)
        db_btn_row.addWidget(btn_export_json)

        btn_vacuum = QPushButton("🧹 Vacuum & Optimize DB")
        btn_vacuum.clicked.connect(self._vacuum_db)
        db_btn_row.addWidget(btn_vacuum)

        db_btn_row.addStretch()
        card_db.add_layout(db_btn_row)

        scroll_layout.addWidget(card_db)

        # 4. System Diagnostics Card
        card_diag = FluentCard("ℹ️ System Runtime Information", "Environment versions and system architecture")
        diag_lines = [
            f"• Suite: Hyper Set Tools v7.0.0 Prism Workspace OS (by Chotu TPP)",
            f"• Python Runtime: {sys.version.split()[0]} ({sys.platform})",
            f"• Operating System: Windows 11 Fluent UI Shell",
            f"• Database Engine: SQLite 3 (WAL Mode Active)",
        ]
        lbl_diag = QLabel("\n".join(diag_lines))
        lbl_diag.setObjectName("CardSub")
        card_diag.add_widget(lbl_diag)

        upd_row = QHBoxLayout()
        self.btn_check_updates = QPushButton("🔄 Check for Updates (GitHub Releases)")
        self.btn_check_updates.setCursor(Qt.PointingHandCursor)
        self.btn_check_updates.clicked.connect(self._check_updates)
        upd_row.addWidget(self.btn_check_updates)
        upd_row.addStretch()
        card_diag.add_layout(upd_row)

        scroll_layout.addWidget(card_diag)

        # Save settings button
        btn_save = QPushButton("💾 Save Preferences")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.setFixedHeight(34)
        btn_save.clicked.connect(self._save_settings)
        scroll_layout.addWidget(btn_save)

        scroll.setWidget(content)
        layout.addWidget(scroll)

    def _browse_def_output(self) -> None:
        p = QFileDialog.getExistingDirectory(self, "Select Default Output Directory", self.edit_def_output.text().strip())
        if p:
            self.edit_def_output.setText(p)

    def _browse_ffmpeg(self) -> None:
        flt = "Executables (*.exe);;All Files (*.*)" if os.name == "nt" else "All Files (*)"
        p, _ = QFileDialog.getOpenFileName(self, "Locate ffmpeg binary", "", flt)
        if p:
            self.edit_ffmpeg.setText(p)

    def _browse_ffprobe(self) -> None:
        flt = "Executables (*.exe);;All Files (*.*)" if os.name == "nt" else "All Files (*)"
        p, _ = QFileDialog.getOpenFileName(self, "Locate ffprobe binary", "", flt)
        if p:
            self.edit_probe.setText(p)

    def _open_db_dir(self) -> None:
        dir_path = os.path.dirname(self.db.db_path)
        if os.path.exists(dir_path):
            open_path(dir_path)

    def _export_history_json(self) -> None:
        save_path, _ = QFileDialog.getSaveFileName(self, "Export Job History", "hyper_video_history.json", "JSON (*.json)")
        if save_path:
            jobs = self.db.get_all_jobs()
            with open(save_path, "w", encoding="utf-8") as f:
                json.dump(jobs, f, indent=2)
            QMessageBox.information(self, "Export Successful", f"Saved {len(jobs)} job records to:\n{save_path}")

    def _vacuum_db(self) -> None:
        try:
            conn = self.db.get_connection()
            conn.execute("VACUUM;")
            QMessageBox.information(self, "Optimized", "SQLite database vacuum completed successfully.")
        except Exception as e:
            QMessageBox.warning(self, "Optimization Failed", str(e))

    @staticmethod
    def _parse_bool_setting(raw: Optional[str], default: bool = False) -> bool:
        if raw is None:
            return default
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    def _load_thermal_guard_fields(self) -> None:
        self.chk_thermal_guard.blockSignals(True)
        self.chk_thermal_guard.setChecked(
            self._parse_bool_setting(self.db.get_setting("thermal_guard_enabled", "0"), False)
        )
        self.chk_thermal_guard.blockSignals(False)
        raw_temp = (
            self.db.get_setting("thermal_pause_temp_c", None)
            or self.db.get_setting("thermal_guard_temp_c", None)
            or "85"
        )
        try:
            temp_val = int(float(raw_temp))
        except (TypeError, ValueError):
            temp_val = 85
        self.spin_thermal_temp.blockSignals(True)
        self.spin_thermal_temp.setValue(max(65, min(105, temp_val)))
        self.spin_thermal_temp.blockSignals(False)

    def reload_thermal_fields(self) -> None:
        """Refresh only Thermal Guard controls from SQLite without touching other unsaved edits."""
        self._load_thermal_guard_fields()

    def _load_tray_thermal_fields(self) -> None:
        self.chk_minimize_to_tray.setChecked(
            self._parse_bool_setting(self.db.get_setting("minimize_to_tray", "0"), False)
        )
        self._load_thermal_guard_fields()

    def _load_visual_prefs_fields(self) -> None:
        mica_on = self._parse_bool_setting(self.db.get_setting("app_mica_backdrop", "0"), False)
        reduce_on = self._parse_bool_setting(self.db.get_setting("app_reduce_motion", "0"), False)
        self.chk_mica_backdrop.blockSignals(True)
        self.chk_reduce_motion.blockSignals(True)
        self.chk_mica_backdrop.setChecked(mica_on)
        self.chk_reduce_motion.setChecked(reduce_on)
        self.chk_mica_backdrop.blockSignals(False)
        self.chk_reduce_motion.blockSignals(False)

    def reload_from_db(self) -> None:
        """Refresh UI fields cleanly from database without overwriting settings."""
        self.spin_concurrency.setValue(int(self.db.get_setting("max_concurrent_jobs", "2") or "2"))
        self.spin_margin.setValue(float(self.db.get_setting("disk_safety_margin_gb", "2.0") or "2.0"))
        self.edit_def_output.setText(self.db.get_setting("default_output_dir", "") or "")
        self.edit_ffmpeg.setText(self.db.get_setting("ffmpeg_path", "") or find_ffmpeg_binary("ffmpeg"))
        self.edit_probe.setText(self.db.get_setting("ffprobe_path", "") or find_ffmpeg_binary("ffprobe"))
        self._load_tray_thermal_fields()
        self._load_visual_prefs_fields()
        saved_theme = (self.db.get_setting("theme", "dark") or "dark").lower()
        self.combo_theme.blockSignals(True)
        sync_theme_selector(self.combo_theme, saved_theme)
        self.combo_theme.blockSignals(False)
        saved_startup = (self.db.get_setting("startup_target", "welcome") or "welcome").lower()
        idx_st = self.combo_startup.findData(saved_startup)
        self.combo_startup.setCurrentIndex(idx_st if idx_st >= 0 else 0)

    def _check_updates(self) -> None:
        import threading
        from gui.about_dialog import check_latest_github_release
        self.btn_check_updates.setEnabled(False)
        self.btn_check_updates.setText("Checking...")

        def _worker():
            res = check_latest_github_release()
            self._update_checked.emit(res)

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_update_result(self, res: dict) -> None:
        self.btn_check_updates.setEnabled(True)
        self.btn_check_updates.setText("🔄 Check for Updates (GitHub Releases)")
        if not res.get("ok"):
            QMessageBox.warning(self, "Update Check Failed", str(res.get("error") or "Network error"))
            return
        if res.get("has_update"):
            ans = QMessageBox.question(
                self,
                "Update Available",
                f"Version {res['latest']} is available (current: v{res['current']}).\nOpen the release page?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if ans == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl(res["url"]))
        else:
            QMessageBox.information(self, "Up to Date", f"You are running the latest version (v{res['current']}).")

    def _on_theme_combo_changed(self, index: int) -> None:
        theme = (self.combo_theme.itemData(index) or "dark").lower()
        self.db.set_setting("theme", theme)
        self.theme_changed.emit(theme)

    def _on_mica_toggled(self, checked: bool) -> None:
        self.db.set_setting("app_mica_backdrop", "1" if checked else "0")
        set_mica_enabled(checked)
        self.mica_changed.emit(bool(checked))

    def _on_reduce_motion_toggled(self, checked: bool) -> None:
        self.db.set_setting("app_reduce_motion", "1" if checked else "0")
        set_reduced_motion(checked)
        self.reduce_motion_changed.emit(bool(checked))

    def _save_settings(self, _checked: bool = False, silent: bool = False) -> None:
        self.db.set_setting("max_concurrent_jobs", str(self.spin_concurrency.value()))
        self.db.set_setting("disk_safety_margin_gb", str(self.spin_margin.value()))
        self.db.set_setting("default_output_dir", self.edit_def_output.text().strip())
        self.db.set_setting("ffmpeg_path", self.edit_ffmpeg.text().strip())
        self.db.set_setting("ffprobe_path", self.edit_probe.text().strip())
        self.db.set_setting("minimize_to_tray", "1" if self.chk_minimize_to_tray.isChecked() else "0")
        self.db.set_setting("thermal_guard_enabled", "1" if self.chk_thermal_guard.isChecked() else "0")
        self.db.set_setting("thermal_guard_temp_c", str(self.spin_thermal_temp.value()))
        self.db.set_setting("thermal_pause_temp_c", str(self.spin_thermal_temp.value()))
        self._on_mica_toggled(self.chk_mica_backdrop.isChecked())
        self._on_reduce_motion_toggled(self.chk_reduce_motion.isChecked())
        startup = (self.combo_startup.currentData() or "welcome").lower()
        self.db.set_setting("startup_target", startup)
        theme = (self.combo_theme.currentData() or "dark").lower()
        self.db.set_setting("theme", theme)
        self.theme_changed.emit(theme)
        if not silent:
            QMessageBox.information(self, "Saved", "Preferences have been updated successfully.")
        self.settings_saved.emit()
